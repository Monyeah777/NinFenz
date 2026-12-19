"""V7-59 多 provider 对照试跑 · nf-provider-trial/1 纯 Python 引擎。

同一槽位任务（task_id + slot_id + input_digest）下，为 >=2 个不同 provider 各记录一份试跑结果
（provider{id,name,model?,version?}, status done|failed, output{text?,structure?}|error, cost{...},
source_ref/source_digest/source_bytes, started_at?, duration_ms?, digest）。

- 只记录/对照，不调用任何 provider/LLM/网络；结果由调用方/受控 JSON 草稿录入。
- 并排比较只摆事实（columns/rows/cost_table/differences/text_diff），scoring=false、ranking=false，
  不评分、不排名、不自动选优，不删任何 trial。
- 成本每个 trial 照记（含 failed），summary 按 provider 与总计汇总 tokens / priced 金额（unpriced 计数如实）。
- choose 需显式 --confirm + 具名人类 --by + 非空 --reason，仅 status=done 的 trial；把选中 trial 作为真实
  V7-17 候选追加进同槽位且完整性通过的 slot-candidate-set（source.kind=ai_task，
  source.ref="provider-trial:<prt_id>:<trial_id>"，source.digest=trial.digest），不删其他候选/其他 trial，
  不调用 V7-17 select；chosen_trial_id/history 只记录显式 choose 的 receipt。同 trial 重复 choose 幂等。
- verify fail-closed：closed schema / trial_digest / id / 逐 trial digest / summary 复算 / history receipt /
  V7-17 候选链接 / source 工件字节摘要；source 或候选区漂移 -> stale，内容/摘要/历史被改 -> invalid。
- 纯 Python；未接 Rust op / MCP / Studio / TUI。
"""
from __future__ import annotations

import copy
import difflib
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ._lazy_jsonschema import Draft202012Validator

from . import slot_candidates as sc
from .canonical import CanonicalError, JsonParseError, canonical_bytes, digest, loads_strict, sha256_hex
from .errors import AppError
from .io_utils import write_bytes_atomic
from .paths import schema_dir

DOC_SCHEMA = "nf-provider-trial/1"
DRAFT_SCHEMA = "nf-provider-trial-draft/1"
OPERATION_SCHEMA = "nf-provider-trial-operation/1"
CHOOSE_SCHEMA = "nf-provider-trial-choose/1"
VERIFY_SCHEMA = "nf-provider-trial-verify/1"
SHOW_SCHEMA = "nf-provider-trial-show/1"
COMPARE_SCHEMA = "nf-provider-trial-compare/1"
LIST_SCHEMA = "nf-provider-trial-list/1"

TRIALS_DIR = "provider-trials"
SOURCES_DIR = "provider-trials/sources"
SETS_DIR = "slot-candidate-sets"

PRT_RE = re.compile(r"^prt_[0-9a-f]{16}$")
TRIAL_ID_RE = re.compile(r"^tr_[a-z0-9][a-z0-9_-]{0,23}$")
PROVIDER_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_.-]{0,47}$")
HEX_RE = re.compile(r"^[0-9a-f]{64}$")
TASK_RE = re.compile(r"^(att|st)_[0-9a-f]{16}$")
SLOT_RE = re.compile(r"^[a-z][a-z0-9_.-]{0,63}$")
AT_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
CAND_RE = re.compile(r"^sc_[A-Za-z0-9][A-Za-z0-9._-]{0,47}$")
MACHINE_RE = re.compile(
    r"(^|[^a-z0-9])(ai|a\.i\.|bot|model|gpt|llm|agent|machine|auto|system|robot|assistant|claude|deepseek)([^a-z0-9]|$)"
)

MAX_TRIALS = 16
MAX_HISTORY = 1000
MAX_TEXT = 200000
MAX_ERROR = 4000
MAX_TOKENS = 1000000000000
MAX_AMOUNT_MICRO = 1000000000000000
MAX_DURATION_MS = 86400000
MAX_SOURCE_BYTES = 1000000
MAX_CANDIDATES = 64
PREVIEW_CHARS = 120

SCHEMA_FILES = {
    "doc": "nf-provider-trial.schema.json",
    "draft": "nf-provider-trial-draft.schema.json",
    "operation": "nf-provider-trial-operation.schema.json",
    "choose": "nf-provider-trial-choose.schema.json",
    "verify": "nf-provider-trial-verify.schema.json",
    "show": "nf-provider-trial-show.schema.json",
    "compare": "nf-provider-trial-compare.schema.json",
    "list": "nf-provider-trial-list.schema.json",
}

STALE_CODES = {
    "source_missing", "source_changed", "expected_digest_mismatch", "candidate_set_missing",
    "candidate_set_invalid", "candidate_missing", "candidate_changed", "candidate_slot_mismatch",
}
CHECK_KEYS = ("schema", "trial_digest", "id", "trials", "summary", "history", "sources", "candidates", "expected_digest")
ROW_FIELDS = (
    "provider", "model", "version", "status", "text_chars", "text_bytes", "text_lines",
    "structure_fields", "input_tokens", "output_tokens", "total_tokens", "amount_micro", "currency",
)
DIFF_FIELDS = (
    "provider_id", "provider_name", "model", "version", "status", "error", "input_tokens",
    "output_tokens", "total_tokens", "amount_micro", "currency", "text_chars", "text_bytes",
    "text_lines", "structure_fields",
)

_FIX = {
    "NF-PTV-001": "按 nf provider-trial --help 与 app/schema/provider_trial/ closed schema 修正输入：record 草稿须为 nf-provider-trial-draft/1（task_id att_|st_<16hex>、slot_id、input_digest HEX64、trials>=2 且 >=2 个不同 provider）；--expect-digest 须为 64 位小写 hex；choose/verify 引用须合法",
    "NF-PTV-002": "核对 --root 与 PTR 引用（prt_<16hex> id 或 provider-trials/<id>.json 路径）：用 nf provider-trial list 查看已有记录；记录/候选集合不存在、不可读或不是合法严格 JSON 时不能继续",
    "NF-PTV-003": "不要手改 provider-trials/*.json 或 sources；用 nf provider-trial verify PTR 看 issues[].code/path 定位；trial_digest/id/逐 trial digest/summary/history receipt/来源内容任一被改都会被重算检出；本工具不自动修复",
    "NF-PTV-004": "记录已 stale：--expect-digest/--expect-set-digest 与当前存储摘要不符（调用方旧版本），或 provider-trials/sources/ 来源工件缺失/被改，或 V7-17 候选集合缺失/无效/被改/候选丢失/槽位或 provenance 不符；用 show/verify 取最新摘要，候选区重新走 V7-17 显式操作或重新 choose；勿手改",
    "NF-PTV-005": "策略/人工闸拒绝（零写）：choose 需显式 --confirm + 具名人类 --by + 非空 --reason；只能 choose status=done 的 trial（failed 不可选）；需存在同 task/slot 且完整性通过的 V7-17 候选集合（或用 --set 指定）；候选总数上限 64",
    "NF-PTV-006": "冲突（零写）：同一草稿内 provider.id 或 trial.id 重复（每 provider 一份、trial id 唯一）；同 prt id 已存在且 task/slot/input_digest/trials/summary 内容不同（同任务同输入只一份记录，不合并覆盖）；候选集合已有同 id 或同 provenance 但内容不一致的候选",
}

_VALIDATORS: dict[str, Draft202012Validator] = {}


def _err(code: str, message: str, *, path: str | None = None, result: Any = None) -> None:
    raise AppError(code, message=message, fix=_FIX.get(code, "按 nf provider-trial --help 使用"), path=path, result=result)


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _validator(key: str) -> Draft202012Validator:
    v = _VALIDATORS.get(key)
    if v is None:
        doc = json.loads((schema_dir() / "provider_trial" / SCHEMA_FILES[key]).read_text(encoding="utf-8"))
        v = Draft202012Validator(doc)
        _VALIDATORS[key] = v
    return v


def _epath(err: Any) -> str:
    out = ""
    for part in list(err.absolute_path):
        out += "/" + str(part).replace("~", "~0").replace("/", "~1")
    return out


def _schema_issues(key: str, doc: Any, limit: int = 30) -> list[dict]:
    errs = sorted(_validator(key).iter_errors(doc), key=lambda e: (_epath(e), e.message))
    return [{"code": "schema_invalid", "path": "$" + _epath(e), "reason": str(e.message)[:300]} for e in errs[:limit]]


def _schema_check(key: str, doc: Any, what: str, code: str = "NF-PTV-001") -> None:
    issues = _schema_issues(key, doc)
    if issues:
        f = issues[0]
        _err(code, "%s 不符合 closed schema：%s %s" % (what, f["path"], f["reason"]), path=f["path"])


def _is_int(v: Any) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def _at_at(at: Any, what: str = "--at") -> str:
    if at is None:
        return now_iso()
    if not isinstance(at, str) or not AT_RE.fullmatch(at.strip()):
        _err("NF-PTV-001", "%s 必须为 UTC ISO YYYY-MM-DDTHH:MM:SSZ" % what, path="$.at")
    return at.strip()


def _normalize_human(raw: Any, *, what: str = "by") -> dict:
    if isinstance(raw, str):
        text = raw.strip()
        if not text or len(text) > 120:
            _err("NF-PTV-005", "%s 必须是非空具名人类标识（<=120），缺/空/类型错拒绝；零写" % what, path="$.by")
        if MACHINE_RE.search(text.lower()):
            _err("NF-PTV-005", "%s=%r 看起来是机器/模型/自动身份；choose 只接受具名人类 principal；零写" % (what, text), path="$.by")
        return {"id": text, "kind": "human", "name": text}
    if isinstance(raw, dict):
        allowed = {"id", "kind", "name", "role"}
        extra = set(raw) - allowed
        if extra:
            _err("NF-PTV-005", "%s 含未知字段：%s；只允许 id/kind/name/role；零写" % (what, sorted(extra)), path="$.by")
        if raw.get("kind") != "human":
            _err("NF-PTV-005", "%s.kind 必须是 human（实际 %r）；机器/模型/自动身份拒绝；零写" % (what, raw.get("kind")), path="$.by.kind")
        ident = raw.get("id")
        name = raw.get("name", ident)
        if not isinstance(ident, str) or not ident.strip() or len(ident) > 120:
            _err("NF-PTV-005", "%s.id 必须是非空具名人类标识（<=120）；零写" % what, path="$.by.id")
        if not isinstance(name, str) or not name.strip() or len(name) > 120:
            _err("NF-PTV-005", "%s.name 必须是非空字符串（<=120）；零写" % what, path="$.by.name")
        ident = ident.strip()
        name = name.strip()
        if MACHINE_RE.search((ident + " " + name).lower()):
            _err("NF-PTV-005", "%s 持有机器/模型/自动身份特征；只接受具名人类 principal；零写" % what, path="$.by")
        out: dict[str, Any] = {"id": ident, "kind": "human", "name": name}
        role = raw.get("role")
        if role is not None:
            if not isinstance(role, str) or not role.strip() or len(role) > 80:
                _err("NF-PTV-005", "%s.role 必须是非空字符串（<=80）；零写" % what, path="$.by.role")
            out["role"] = role.strip()
        return out
    _err("NF-PTV-005", "%s 缺失或类型非法（需具名人类字符串或 {id,kind:'human',name} 对象）；零写" % what, path="$.by")
    return {}  # pragma: no cover


# --------------------------------------------------------------------------- ids / digests / derivation

def trial_record_id(task_id: str, slot_id: str, input_digest: str) -> str:
    return "prt_" + digest({"schema": "nf-provider-trial-id/1", "task_id": task_id, "slot_id": slot_id, "input_digest": input_digest})[:16]


def _trial_digest(trial: dict) -> str:
    return digest({k: v for k, v in trial.items() if k != "digest"})


def _doc_digest(doc: dict) -> str:
    return digest({k: v for k, v in doc.items() if k != "trial_digest"})


def _entry_digest(entry: dict) -> str:
    return digest({k: v for k, v in entry.items() if k != "entry_digest"})


def _raw_from_trial(trial: dict) -> dict:
    raw: dict[str, Any] = {"provider": copy.deepcopy(trial["provider"]), "status": trial["status"], "cost": copy.deepcopy(trial["cost"])}
    for k in ("output", "error", "started_at", "duration_ms"):
        if k in trial:
            raw[k] = copy.deepcopy(trial[k])
    return raw


def _trial_cost_total(cost: dict) -> int:
    return cost["input_tokens"] + cost["output_tokens"]


def _summary_from_trials(trials: list[dict]) -> dict:
    provs: list[dict] = []
    tin = tout = ttot = priced = unpriced = 0
    amount_total = 0
    currency: str | None = None
    for t in trials:
        cost = t["cost"]
        tin_i = cost["input_tokens"]
        tout_i = cost["output_tokens"]
        total = tin_i + tout_i
        p: dict[str, Any] = {
            "provider_id": t["provider"]["id"], "provider_name": t["provider"]["name"], "trial_id": t["id"],
            "status": t["status"], "input_tokens": tin_i, "output_tokens": tout_i, "total_tokens": total,
        }
        if "model" in t["provider"]:
            p["model"] = t["provider"]["model"]
        if "amount_micro" in cost:
            p["amount_micro"] = cost["amount_micro"]
            p["currency"] = cost["currency"]
            amount_total += cost["amount_micro"]
            priced += 1
            currency = cost["currency"]
        else:
            unpriced += 1
        provs.append(p)
        tin += tin_i
        tout += tout_i
        ttot += total
    total_obj: dict[str, Any] = {
        "input_tokens": tin, "output_tokens": tout, "total_tokens": ttot,
        "priced_trials": priced, "unpriced_trials": unpriced,
    }
    if priced:
        total_obj["amount_micro"] = amount_total
        total_obj["currency"] = currency
    return {
        "trial_count": len(trials),
        "done_count": sum(1 for t in trials if t.get("status") == "done"),
        "failed_count": sum(1 for t in trials if t.get("status") == "failed"),
        "providers": provs,
        "total": total_obj,
    }


def _candidate_for(prt_id: str, trial: dict) -> dict:
    tid = trial["id"]
    prov = trial["provider"]
    out = trial.get("output") if isinstance(trial.get("output"), dict) else {}
    text = out.get("text") if isinstance(out.get("text"), str) else None
    structure = out.get("structure") if "structure" in out else None
    value: dict[str, Any] = {
        "status": "done", "trial_id": tid, "provider_id": prov["id"], "provider_name": prov["name"],
        "output": copy.deepcopy(out),
    }
    if text is not None:
        value["text"] = text
    if structure is not None:
        value["structure"] = copy.deepcopy(structure)
    preview = text if text is not None else json.dumps(structure, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    preview = preview.replace("\r", " ").replace("\n", " ")
    if len(preview) > PREVIEW_CHARS:
        preview = preview[:PREVIEW_CHARS] + "…"
    model = prov.get("model")
    label = ("%s · %s%s · %s" % (prov["name"], prov["id"], (" · " + model) if model else "", tid))[:160]
    c = trial["cost"]
    ct = "input_tokens=%d output_tokens=%d" % (c["input_tokens"], c["output_tokens"])
    if "amount_micro" in c:
        ct += " amount_micro=%d %s" % (c["amount_micro"], c["currency"])
    summary = ("%s 的试跑输出：%s" % (label, preview))[:1000]
    notes = [
        "provider trial %s:%s · status=done · scoring=false/ranking=false（人工 choose 加入候选，未评分/未自动选优）" % (prt_id, tid),
        "来源 ref=provider-trial:%s:%s · digest=%s" % (prt_id, tid, trial["digest"]),
        "成本 %s · source_ref=%s" % (ct, trial["source_ref"]),
    ]
    cand_id = "sc_prt_" + prt_id[4:] + "_" + tid[3:]
    return {
        "id": cand_id,
        "label": label,
        "source": {"kind": "ai_task", "ref": "provider-trial:%s:%s" % (prt_id, tid), "digest": trial["digest"]},
        "value": value,
        "summary": summary,
        "notes": notes[:32],
    }


def _slot_matches(doc: dict, slot: Any) -> bool:
    if not isinstance(slot, dict):
        return False
    if slot.get("slot_id") != doc.get("slot_id"):
        return False
    tid = doc.get("task_id")
    if isinstance(tid, str) and tid.startswith("st_"):
        if slot.get("task_id") != tid:
            return False
    return True


# --------------------------------------------------------------------------- record

def record(root: Path, draft: Any) -> dict:
    """录入同一 task/slot/input_digest 下 >=2 个不同 provider 的试跑草稿 -> nf-provider-trial/1。"""
    root = Path(root)
    issues = _schema_issues("draft", draft)
    if issues:
        f = issues[0]
        _err("NF-PTV-001", "record 草稿不符合 nf-provider-trial-draft/1 closed schema：%s %s（另 %d 项）" % (f["path"], f["reason"], max(0, len(issues) - 1)), path=f["path"])
    assert isinstance(draft, dict)
    trials_in = draft["trials"]
    if len(trials_in) < 2:
        _err("NF-PTV-001", "record 至少需要 2 个 trial（同槽位任务对 >=2 个 provider 各跑一份）", path="$.trials")
    seen_t: set[str] = set()
    seen_p: set[str] = set()
    currencies: set[str] = set()
    for i, t in enumerate(trials_in):
        tid = t["id"]
        pid = t["provider"]["id"]
        if tid in seen_t:
            _err("NF-PTV-006", "trial.id 重复：%s（同 trial key 冲突，拒绝覆盖/合并；零写）" % tid, path="$.trials[%d].id" % i)
        seen_t.add(tid)
        if pid in seen_p:
            _err("NF-PTV-006", "provider.id 重复：%s（每个 provider 在本记录中只允许一份 trial；要比较同 provider 另一模型请用不同 provider.id 或另起输入；零写）" % pid, path="$.trials[%d].provider.id" % i)
        seen_p.add(pid)
        c = t["cost"]
        if "total_tokens" in c and c["total_tokens"] != _trial_cost_total(c):
            _err("NF-PTV-001", "trial %s cost.total_tokens 必须等于 input_tokens+output_tokens" % tid, path="$.trials[%d].cost.total_tokens" % i)
        if "amount_micro" in c:
            currencies.add(c["currency"])
    if len(seen_p) < 2:
        _err("NF-PTV-001", "record 至少需要 2 个不同 provider.id（实际 %d）" % len(seen_p), path="$.trials")
    if len(currencies) > 1:
        _err("NF-PTV-001", "同一记录内计价 currency 必须一致（实际 %s）；不同币种请分开记录/换算后录入" % sorted(currencies), path="$.trials")
    task_id = draft["task_id"]
    slot_id = draft["slot_id"]
    input_digest = draft["input_digest"]
    prt_id = trial_record_id(task_id, slot_id, input_digest)
    prepared: list[tuple[dict, bytes]] = []
    for i, raw in enumerate(trials_in):
        src_rel = "%s/%s/%s.json" % (SOURCES_DIR, prt_id, raw["id"])
        raw_doc = _raw_from_trial(raw)
        data = canonical_bytes(raw_doc)
        if len(data) > MAX_SOURCE_BYTES:
            _err("NF-PTV-001", "trial %s 的来源工件超过 %d bytes 上限" % (raw["id"], MAX_SOURCE_BYTES), path="$.trials[%d]" % i)
        tr = copy.deepcopy(raw)
        tr["source_ref"] = src_rel
        tr["source_digest"] = sha256_hex(data)
        tr["source_bytes"] = len(data)
        tr["digest"] = _trial_digest(tr)
        prepared.append((tr, data))
    trials = [p[0] for p in prepared]
    doc: dict[str, Any] = {
        "schema": DOC_SCHEMA, "id": prt_id, "task_id": task_id, "slot_id": slot_id, "input_digest": input_digest,
        "trials": trials, "scoring": False, "ranking": False, "chosen_trial_id": None, "history": [],
    }
    doc["summary"] = _summary_from_trials(trials)
    doc["trial_digest"] = _doc_digest(doc)
    _schema_check("doc", doc, "record 生成的 provider-trial 记录")

    target = root / TRIALS_DIR / (prt_id + ".json")
    rel = TRIALS_DIR + "/" + prt_id + ".json"
    if target.is_symlink():
        _err("NF-PTV-002", "目标记录路径是 symlink，拒绝写入：" + rel, path=rel)
    if target.is_file():
        rep = verify(root, prt_id)
        if rep["state"] == "invalid":
            f = rep["issues"][0] if rep["issues"] else {"path": "$", "reason": "完整性失败"}
            _err("NF-PTV-003", "已存在的记录完整性校验失败（invalid）：%s @ %s %s；零写" % (f.get("code"), f.get("path"), f.get("reason")), result=rep)
        if rep["state"] == "stale":
            f = rep["issues"][0] if rep["issues"] else {"path": "$", "reason": "stale"}
            _err("NF-PTV-004", "已存在的记录 stale：%s @ %s %s；零写" % (f.get("code"), f.get("path"), f.get("reason")), result=rep)
        existing = _load_doc(root, prt_id)[1]
        same = all(existing.get(k) == doc.get(k) for k in ("task_id", "slot_id", "input_digest", "trials", "summary", "scoring", "ranking"))
        if not same:
            _err("NF-PTV-006", "同 prt id 已存在且 trials/task/slot/input_digest 内容不同：%s（同任务同输入只一份记录；不合并、不覆盖；零写）" % rel, path=rel)
        return _operation("record", False, True, rel, existing)
    # write source artifacts first, then the record (no cross-file transaction; retry is idempotent)
    try:
        for tr, data in prepared:
            sp = root / tr["source_ref"]
            sp.parent.mkdir(parents=True, exist_ok=True)
            write_bytes_atomic(sp, data)
        target.parent.mkdir(parents=True, exist_ok=True)
        write_bytes_atomic(target, canonical_bytes(doc))
        back = target.read_bytes()
    except OSError as exc:
        _err("NF-PTV-002", "写入 provider-trial 记录/来源工件失败：%s" % str(exc)[:160], path=rel)
    if back != canonical_bytes(doc):
        _err("NF-PTV-003", "写入后字节/canonical 自检不符：" + rel, path=rel)
    rep = verify(root, prt_id)
    if rep["state"] != "valid":
        f = rep["issues"][0] if rep["issues"] else {"path": "$", "reason": "完整性失败"}
        _err("NF-PTV-003", "record 写入后自检未通过：%s @ %s %s" % (f.get("code"), f.get("path"), f.get("reason")), result=rep)
    return _operation("record", True, False, rel, doc)


def _operation(action: str, written: bool, already: bool, rel: str, doc: dict) -> dict:
    return {
        "schema": OPERATION_SCHEMA, "action": action, "written": written, "already": already, "changed": written,
        "id": doc["id"], "path": rel, "trial_digest": doc["trial_digest"], "doc": copy.deepcopy(doc),
        "summary": copy.deepcopy(doc["summary"]), "human": render_record(doc, written, already),
    }


# --------------------------------------------------------------------------- verify

def _rel_inside(root: Path, path: Path) -> str | None:
    try:
        return path.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        return None


def _doc_path(root: Path, ref: Any) -> Path:
    s = str(ref or "").strip()
    if PRT_RE.fullmatch(s):
        return root / TRIALS_DIR / (s + ".json")
    p = Path(s).expanduser()
    if not p.is_absolute():
        cand = root / s
        if cand.exists():
            p = cand
    return p


def _load_doc(root: Path, ref: Any) -> tuple[Path, Any, str]:
    p = _doc_path(root, ref)
    if p.is_symlink() or not p.is_file():
        _err("NF-PTV-002", "provider-trial 记录不存在或不是普通文件：%s（可用 nf provider-trial list 查看已有 prt_ id）" % str(p), path=str(ref))
    try:
        raw = p.read_bytes()
    except OSError as exc:
        _err("NF-PTV-002", "provider-trial 记录不可读：%s: %s" % (str(p), str(exc)), path=str(ref))
    try:
        doc = loads_strict(raw)
    except (JsonParseError, CanonicalError, ValueError) as exc:
        _err("NF-PTV-002", "provider-trial 记录不是合法严格 JSON（可能被改/坏文件）：%s" % str(exc)[:200], path=str(ref))
    rel = _rel_inside(root, p) or str(p.resolve())
    return p, doc, rel


def _report_state(issues: list[dict]) -> str:
    hard = sum(1 for i in issues if i["code"] not in STALE_CODES)
    stale = sum(1 for i in issues if i["code"] in STALE_CODES)
    return "invalid" if hard else ("stale" if stale else "valid")


def _verify_doc(root: Path, doc: Any, rel: str = "") -> tuple[list[dict], dict, list[dict]]:
    issues: list[dict] = []
    checks = {k: True for k in CHECK_KEYS}
    links: list[dict] = []

    def add(cat: str, code: str, path: str, reason: str) -> None:
        issues.append({"code": code, "path": path, "reason": reason[:300]})
        if cat in checks:
            checks[cat] = False

    if not isinstance(doc, dict):
        add("schema", "schema_invalid", "$", "provider-trial 顶层必须是 JSON 对象")
        return issues, checks, links
    for it in _schema_issues("doc", doc):
        add("schema", it["code"], it["path"], it["reason"])
    try:
        calc = digest({k: v for k, v in doc.items() if k != "trial_digest"})
    except (CanonicalError, TypeError, ValueError):
        calc = None
    if calc != doc.get("trial_digest"):
        add("trial_digest", "trial_digest_mismatch", "$.trial_digest", "trial_digest 复算不符（内容被改）")
    prt_id = doc.get("id")
    task_id = doc.get("task_id")
    slot_id = doc.get("slot_id")
    input_digest = doc.get("input_digest")
    if (not isinstance(prt_id, str) or not PRT_RE.fullmatch(prt_id) or not isinstance(task_id, str)
            or not TASK_RE.fullmatch(task_id) or not isinstance(slot_id, str) or not SLOT_RE.fullmatch(slot_id)
            or not isinstance(input_digest, str) or not HEX_RE.fullmatch(input_digest)):
        add("id", "id_mismatch", "$.id", "id/task_id/slot_id/input_digest 形态非法，无法复算 prt_ id")
    elif prt_id != trial_record_id(task_id, slot_id, input_digest):
        add("id", "id_mismatch", "$.id", "id 与 prt_+digest({task_id,slot_id,input_digest})[:16] 不符")
    trials = doc.get("trials")
    trial_list = trials if isinstance(trials, list) else []
    trial_by_id: dict[str, dict] = {}
    seen_pids: set[str] = set()
    currencies: set[str] = set()
    if not isinstance(trials, list) or len(trials) < 2 or len(trials) > MAX_TRIALS:
        add("trials", "trials_count_invalid", "$.trials", "trials 必须为 %d..%d 个（同任务 >=2 个不同 provider）" % (2, MAX_TRIALS))
    for i, t in enumerate(trial_list):
        p = "$.trials[%d]" % i
        if not isinstance(t, dict):
            add("trials", "trial_invalid", p, "trial 必须是对象")
            continue
        tid = t.get("id")
        if isinstance(tid, str):
            if tid in trial_by_id:
                add("trials", "trial_id_duplicate", p + ".id", "trial.id 重复：" + tid)
            trial_by_id[tid] = t
        else:
            add("trials", "trial_invalid", p + ".id", "trial.id 必须为字符串")
        prov = t.get("provider") if isinstance(t.get("provider"), dict) else {}
        pid = prov.get("id")
        if isinstance(pid, str):
            if pid in seen_pids:
                add("trials", "provider_duplicate", p + ".provider.id", "provider.id 重复（每 provider 只允许一份 trial）：" + pid)
            seen_pids.add(pid)
        try:
            want = digest({k: v for k, v in t.items() if k != "digest"})
        except (CanonicalError, TypeError, ValueError):
            want = None
        if want is None or t.get("digest") != want:
            add("trials", "trial_digest_mismatch", p + ".digest", "trial.digest 复算不符（trial 内容被改）")
        cost = t.get("cost") if isinstance(t.get("cost"), dict) else {}
        if _is_int(cost.get("input_tokens")) and _is_int(cost.get("output_tokens")):
            if "total_tokens" in cost and cost["total_tokens"] != cost["input_tokens"] + cost["output_tokens"]:
                add("trials", "trial_total_tokens_mismatch", p + ".cost.total_tokens", "cost.total_tokens 必须等于 input_tokens+output_tokens")
        if "amount_micro" in cost and isinstance(cost.get("currency"), str):
            currencies.add(cost["currency"])
        status = t.get("status")
        if status == "done" and not isinstance(t.get("output"), dict):
            add("trials", "trial_output_missing", p + ".output", "status=done 的 trial 必须有 output")
        if status == "failed" and not (isinstance(t.get("error"), str) and t["error"].strip()):
            add("trials", "trial_error_missing", p + ".error", "status=failed 的 trial 必须有非空 error（成本照记）")
        # source artifact
        if isinstance(prt_id, str) and PRT_RE.fullmatch(prt_id) and isinstance(tid, str) and TRIAL_ID_RE.fullmatch(tid):
            want_ref = "%s/%s/%s.json" % (SOURCES_DIR, prt_id, tid)
            if t.get("source_ref") != want_ref:
                add("trials", "source_ref_mismatch", p + ".source_ref", "source_ref 必须为 %s" % want_ref)
            sp = root / want_ref
            if sp.is_symlink() or not sp.is_file():
                add("sources", "source_missing", p + ".source_ref", "provider 来源工件缺失：%s（stale）" % want_ref)
            else:
                try:
                    raw = sp.read_bytes()
                except OSError:
                    add("sources", "source_missing", p + ".source_ref", "provider 来源工件不可读：%s（stale）" % want_ref)
                    raw = None
                if raw is not None:
                    if sha256_hex(raw) != t.get("source_digest") or len(raw) != t.get("source_bytes"):
                        add("sources", "source_changed", p + ".source_digest", "来源工件字节 sha256/长度与 source_digest/source_bytes 不符（被改/漂移，stale）")
                    else:
                        try:
                            raw_doc = loads_strict(raw)
                        except (JsonParseError, CanonicalError, ValueError):
                            raw_doc = None
                        try:
                            expect_raw = _raw_from_trial(t)
                        except Exception:
                            expect_raw = None
                        if raw_doc is None or expect_raw is None or raw_doc != expect_raw:
                            add("sources", "source_content_mismatch", p + ".source_ref", "来源工件内容与内嵌 trial(provider/status/output|error/cost/started_at/duration_ms) 不一致（trial 被改）")
        else:
            add("sources", "source_ref_uncheckable", p + ".source_ref", "id/trial id 非法，无法定位来源工件")
    if len(seen_pids) < 2:
        add("trials", "fewer_than_two_providers", "$.trials", "至少需要 2 个不同 provider.id（实际 %d）" % len(seen_pids))
    if len(currencies) > 1:
        add("trials", "currency_mixed", "$.trials", "同一记录内计价 currency 必须一致（实际 %s）" % sorted(currencies))
    # summary recompute
    expected_summary = None
    try:
        if isinstance(trials, list) and trials and all(isinstance(t, dict) for t in trials):
            expected_summary = _summary_from_trials(trials)
    except Exception:
        expected_summary = None
    if expected_summary is None:
        add("summary", "summary_uncomputable", "$.summary", "trials 结构不足，summary 无法复算")
    elif doc.get("summary") != expected_summary:
        add("summary", "summary_mismatch", "$.summary", "summary 与 trials 复算不符（被改）")
    # history / chosen / candidate links
    hist = doc.get("history")
    chosen = doc.get("chosen_trial_id")
    if not isinstance(hist, list):
        add("history", "history_invalid", "$.history", "history 必须是数组")
    else:
        if len(hist) > MAX_HISTORY:
            add("history", "history_too_long", "$.history", "history 超过 %d 条上限" % MAX_HISTORY)
        for i, h in enumerate(hist):
            hp = "$.history[%d]" % i
            if not isinstance(h, dict):
                add("history", "history_entry_invalid", hp, "history entry 必须是对象")
                continue
            if h.get("seq") != i + 1:
                add("history", "history_seq_mismatch", hp + ".seq", "history.seq 必须从 1 连续")
            tid = h.get("trial_id")
            t = trial_by_id.get(tid) if isinstance(tid, str) else None
            if t is None:
                add("history", "history_unknown_trial", hp + ".trial_id", "history 指向不存在的 trial：%r" % (tid,))
            else:
                if h.get("trial_digest") != t.get("digest"):
                    add("history", "history_trial_digest_mismatch", hp + ".trial_digest", "history.trial_digest 与当前 trial.digest 不符")
                if isinstance(prt_id, str):
                    try:
                        want_cand0 = _candidate_for(prt_id, t)
                        want_cid = want_cand0["id"]
                        want_cd = digest(want_cand0)
                    except Exception:
                        want_cid = None
                        want_cd = None
                    if want_cid is None:
                        add("history", "history_trial_uncomputable", hp + ".trial_id", "trial 结构不足，无法复算候选/候选摘要")
                    else:
                        if h.get("candidate_id") != want_cid:
                            add("history", "history_candidate_id_mismatch", hp + ".candidate_id", "candidate_id 必须为 %s" % want_cid)
                        if want_cd is None or h.get("candidate_digest") != want_cd:
                            add("history", "history_candidate_digest_mismatch", hp + ".candidate_digest", "candidate_digest 与按 trial 复算的 V7-17 候选不符")
            if not isinstance(h.get("at"), str) or not AT_RE.fullmatch(str(h.get("at"))):
                add("history", "history_at_invalid", hp + ".at", "history.at 必须为 UTC ISO")
            try:
                want_h = digest({k: v for k, v in h.items() if k != "entry_digest"})
            except (CanonicalError, TypeError, ValueError):
                want_h = None
            if want_h is None or h.get("entry_digest") != want_h:
                add("history", "history_entry_digest_mismatch", hp + ".entry_digest", "receipt entry_digest 复算不符（receipt 被改）")
            # candidate set linkage
            csid = h.get("candidate_set_id")
            cid = h.get("candidate_id")
            link = {"history_seq": h.get("seq"), "trial_id": tid, "candidate_set_id": csid, "candidate_id": cid,
                    "set_valid": False, "present": False, "content_ok": False, "source_ok": False, "slot_ok": False}
            links.append(link)
            if not isinstance(csid, str) or not sc.ID_RE.fullmatch(csid):
                add("candidates", "candidate_set_invalid", hp + ".candidate_set_id", "candidate_set_id 必须是 scs_<16hex>")
                continue
            sp = root / SETS_DIR / (csid + ".json")
            if sp.is_symlink() or not sp.is_file():
                add("candidates", "candidate_set_missing", hp + ".candidate_set_id", "V7-17 候选集合缺失：%s/%s.json（stale）" % (SETS_DIR, csid))
                continue
            try:
                sdoc = loads_strict(sp.read_bytes())
            except (OSError, JsonParseError, CanonicalError, ValueError) as exc:
                add("candidates", "candidate_set_invalid", hp + ".candidate_set_id", "V7-17 候选集合不可读/坏 JSON：%s（stale）" % str(exc)[:120])
                continue
            if not isinstance(sdoc, dict) or sdoc.get("id") != csid:
                add("candidates", "candidate_set_invalid", hp + ".candidate_set_id", "候选集合 id 与文件名/id 字段不符（stale）")
                continue
            try:
                srep = sc._integrity_report(root, sdoc)
            except Exception as exc:
                srep = None
                add("candidates", "candidate_set_invalid", hp + ".candidate_set_id", "V7-17 候选集合完整性复算异常：%s（stale）" % str(exc)[:120])
            if srep is None:
                continue
            link["set_valid"] = bool(srep.get("verified"))
            if not link["set_valid"]:
                add("candidates", "candidate_set_invalid", hp + ".candidate_set_id", "V7-17 候选集合完整性校验失败（tamper/stale）：%s" % str((srep.get("issues") or [{}])[0].get("reason", ""))[:120])
                continue
            clist = sdoc.get("candidates") if isinstance(sdoc.get("candidates"), list) else []
            cand = next((c for c in clist if isinstance(c, dict) and c.get("id") == cid), None)
            if cand is None:
                add("candidates", "candidate_missing", hp + ".candidate_id", "候选 %r 不在候选集合 %s 中（stale）" % (cid, csid))
                continue
            link["present"] = True
            if isinstance(prt_id, str) and PRT_RE.fullmatch(prt_id) and isinstance(t, dict):
                try:
                    want_cand = _candidate_for(prt_id, t)
                except Exception:
                    want_cand = None
                link["content_ok"] = want_cand is not None and cand == want_cand
                if not link["content_ok"]:
                    add("candidates", "candidate_changed", hp + ".candidate_id", "候选内容与选中 trial 复算的候选不符（候选被改，stale），或 trial 结构不足无法复算候选")
                ref_ok = isinstance(cand.get("source"), dict) and cand["source"].get("ref") == "provider-trial:%s:%s" % (prt_id, tid) and cand["source"].get("kind") == "ai_task"
                digest_ok = isinstance(cand.get("source"), dict) and cand["source"].get("digest") == t.get("digest")
                link["source_ok"] = bool(ref_ok and digest_ok)
                if not link["source_ok"]:
                    add("candidates", "candidate_provenance_mismatch", hp + ".candidate_id", "候选 source 必须为 kind=ai_task/ref=provider-trial:%s:%s/digest=trial.digest（stale）" % (prt_id, tid))
            link["slot_ok"] = _slot_matches(doc, sdoc.get("slot"))
            if not link["slot_ok"]:
                add("candidates", "candidate_slot_mismatch", hp + ".candidate_set_id", "候选集合 slot 与 trial 记录 task_id/slot_id 不匹配（stale）")
        if not hist:
            if chosen is not None:
                add("history", "chosen_without_history", "$.chosen_trial_id", "history 为空时 chosen_trial_id 必须为 null")
        else:
            last = hist[-1] if isinstance(hist[-1], dict) else {}
            if chosen != last.get("trial_id"):
                add("history", "chosen_trial_mismatch", "$.chosen_trial_id", "chosen_trial_id 必须等于 history 末条的 trial_id（历史 append-only）")
    if chosen is not None and (not isinstance(chosen, str) or chosen not in trial_by_id):
        add("history", "chosen_unknown_trial", "$.chosen_trial_id", "chosen_trial_id 指向不存在的 trial：%r" % (chosen,))
    return issues, checks, links


def _verify_report(root: Path, doc: Any, rel: str, expect_digest: Any = None) -> dict:
    exp = None
    if expect_digest is not None:
        if not isinstance(expect_digest, str) or not HEX_RE.fullmatch(expect_digest):
            _err("NF-PTV-001", "--expect-digest 必须为 64 位小写 hex", path="$.expect_digest")
        exp = expect_digest
    issues, checks, links = _verify_doc(root, doc, rel)
    target_digest = doc.get("trial_digest") if isinstance(doc, dict) and isinstance(doc.get("trial_digest"), str) else ""
    if exp is not None and exp != target_digest:
        issues = list(issues) + [{"code": "expected_digest_mismatch", "path": "$.trial_digest", "reason": "--expect-digest 与当前存储 trial_digest 不一致（调用方旧版本，stale）"}]
        checks["expected_digest"] = False
    state = _report_state(issues)
    hard = sum(1 for i in issues if i["code"] not in STALE_CODES)
    rep: dict[str, Any] = {
        "schema": VERIFY_SCHEMA, "trial_path": rel,
        "id": doc.get("id") if isinstance(doc, dict) and isinstance(doc.get("id"), str) else None,
        "task_id": doc.get("task_id") if isinstance(doc, dict) and isinstance(doc.get("task_id"), str) else None,
        "slot_id": doc.get("slot_id") if isinstance(doc, dict) and isinstance(doc.get("slot_id"), str) else None,
        "input_digest": doc.get("input_digest") if isinstance(doc, dict) and isinstance(doc.get("input_digest"), str) else None,
        "trial_digest": target_digest, "state": state, "valid": state == "valid", "stale": state == "stale",
        "summary": copy.deepcopy(doc["summary"]) if isinstance(doc, dict) and isinstance(doc.get("summary"), dict) else {},
        "counts": {"errors": hard, "stale": len(issues) - hard, "issues": len(issues)},
        "checks": checks, "issues": issues, "candidate_links": links,
    }
    rep["verify_digest"] = digest(rep)
    return rep


def verify(root: Path, ref: Any, *, expect_digest: Any = None) -> dict:
    root = Path(root)
    _p, doc, rel = _load_doc(root, ref)
    return _verify_report(root, doc, rel, expect_digest)


# --------------------------------------------------------------------------- compare / show / list

def _safe_text(trial: dict) -> str | None:
    out = trial.get("output")
    if isinstance(out, dict) and isinstance(out.get("text"), str):
        return out["text"]
    return None


def _preview(trial: dict) -> str:
    if trial.get("status") == "failed":
        return ("failed: " + str(trial.get("error", "")))[:PREVIEW_CHARS]
    out = trial.get("output") if isinstance(trial.get("output"), dict) else {}
    if isinstance(out.get("text"), str):
        text = out["text"].replace("\r", " ").replace("\n", " ")
        return (text[:PREVIEW_CHARS] + "…") if len(text) > PREVIEW_CHARS else text
    if "structure" in out:
        s = json.dumps(out["structure"], ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        return (s[:PREVIEW_CHARS] + "…") if len(s) > PREVIEW_CHARS else s
    return ""


def _line_diff(left: str | None, right: str | None) -> list[dict]:
    a = (left or "").splitlines()
    b = (right or "").splitlines()
    if left is None and right is None:
        return []
    matcher = difflib.SequenceMatcher(None, a, b, autojunk=False)
    return [{"op": tag, "old_lines": a[i1:i2], "new_lines": b[j1:j2]} for tag, i1, i2, j1, j2 in matcher.get_opcodes()]


def _comparison_view(doc: dict, state: str = "valid", issues: list[dict] | None = None) -> dict:
    trials = doc["trials"]
    columns: list[dict] = []
    for t in trials:
        out = t.get("output") if isinstance(t.get("output"), dict) else {}
        text = out.get("text") if isinstance(out.get("text"), str) else None
        structure = out.get("structure") if "structure" in out else None
        status = t["status"]
        if status != "done":
            kind = "none"
        elif text is not None and structure is not None:
            kind = "text+structure"
        elif text is not None:
            kind = "text"
        else:
            kind = "structure"
        if isinstance(structure, dict):
            sfields: int | None = len(structure)
        elif isinstance(structure, list):
            sfields = len(structure)
        else:
            sfields = None
        c = t["cost"]
        total = c["input_tokens"] + c["output_tokens"]
        prov = t["provider"]
        columns.append({
            "trial_id": t["id"], "provider_id": prov["id"], "provider_name": prov["name"],
            "model": prov.get("model"), "version": prov.get("version"), "status": status, "output_kind": kind,
            "text": text, "structure": copy.deepcopy(structure), "summary": _preview(t),
            "text_chars": len(text) if text is not None else None,
            "text_bytes": len(text.encode("utf-8")) if text is not None else None,
            "text_lines": len(text.splitlines()) if text is not None else None,
            "structure_fields": sfields,
            "error": t.get("error") if isinstance(t.get("error"), str) else None,
            "cost": {"input_tokens": c["input_tokens"], "output_tokens": c["output_tokens"], "total_tokens": total,
                     "amount_micro": c.get("amount_micro"), "currency": c.get("currency")},
            "source_ref": t["source_ref"], "source_digest": t["source_digest"], "digest": t["digest"],
        })

    def row_values(name: str) -> list[Any]:
        vals: list[Any] = []
        for col in columns:
            if name == "provider":
                vals.append(col["provider_id"] + "/" + col["provider_name"])
            elif name in ("model", "version", "status", "text_chars", "text_bytes", "text_lines", "structure_fields"):
                vals.append(col[name])
            elif name in ("input_tokens", "output_tokens", "total_tokens", "amount_micro", "currency"):
                vals.append(col["cost"][name])
            else:  # pragma: no cover
                vals.append(None)
        return vals

    rows: list[dict] = []
    agreement: list[str] = []
    for f in ROW_FIELDS:
        vals = row_values(f)
        all_eq = all(v == vals[0] for v in vals[1:])
        if all_eq:
            agreement.append(f)
        rows.append({"field": f, "values": vals, "all_equal": all_eq})
    cost_table = [
        {"trial_id": c["trial_id"], "provider_id": c["provider_id"], "provider_name": c["provider_name"],
         "model": c["model"], "status": c["status"], "input_tokens": c["cost"]["input_tokens"],
         "output_tokens": c["cost"]["output_tokens"], "total_tokens": c["cost"]["total_tokens"],
         "amount_micro": c["cost"]["amount_micro"], "currency": c["cost"]["currency"],
         "priced": c["cost"]["amount_micro"] is not None}
        for c in columns
    ]
    pairs: list[dict] = []
    for i in range(len(columns)):
        for j in range(i + 1, len(columns)):
            left, right = columns[i], columns[j]
            fields: list[dict] = []
            for f in DIFF_FIELDS:
                if f in ("input_tokens", "output_tokens", "total_tokens", "amount_micro", "currency"):
                    old, new = left["cost"][f], right["cost"][f]
                else:
                    old, new = left[f], right[f]
                if old != new:
                    fields.append({"path": f, "old": old, "new": new})
            pairs.append({
                "left": left["trial_id"], "right": right["trial_id"], "field_count": len(fields), "fields": fields,
                "text_changed": left["text"] != right["text"],
                "structure_changed": left["structure"] != right["structure"],
                "status_changed": left["status"] != right["status"],
                "text_diff": _line_diff(left["text"], right["text"]),
            })
    res: dict[str, Any] = {
        "schema": COMPARE_SCHEMA, "id": doc["id"], "task_id": doc["task_id"], "slot_id": doc["slot_id"],
        "input_digest": doc["input_digest"], "trial_digest": doc["trial_digest"], "state": state,
        "issues": copy.deepcopy(issues or []), "scoring": False, "ranking": False,
        "chosen_trial_id": doc.get("chosen_trial_id"), "trial_count": len(columns),
        "row_count": len(rows), "pair_count": len(pairs), "columns": columns, "rows": rows,
        "cost_table": cost_table,
        "status_counts": {"done": sum(1 for c in columns if c["status"] == "done"),
                          "failed": sum(1 for c in columns if c["status"] == "failed"), "total": len(columns)},
        "differences": pairs, "agreement_fields": agreement, "summary": copy.deepcopy(doc["summary"]),
    }
    res["comparison_digest"] = digest(res)
    return res


def compare(root: Path, ref: Any, *, expect_digest: Any = None) -> dict:
    """只读零写：并排事实（不评分/不排名/不自动选优）；invalid -> NF-PTV-003；stale 返回 state=stale 与 issues。"""
    root = Path(root)
    _p, doc, rel = _load_doc(root, ref)
    rep = _verify_report(root, doc, rel, expect_digest)
    if rep["state"] == "invalid":
        f = rep["issues"][0] if rep["issues"] else {"code": "invalid", "path": "$", "reason": "完整性失败"}
        _err("NF-PTV-003", "provider-trial 记录完整性校验失败（invalid）：%s @ %s %s" % (f.get("code"), f.get("path"), f.get("reason")), result=rep)
    return _comparison_view(doc, rep["state"], rep["issues"])


def show(root: Path, ref: Any) -> dict:
    root = Path(root)
    _p, doc, rel = _load_doc(root, ref)
    rep = _verify_report(root, doc, rel)
    is_dict = isinstance(doc, dict)
    res: dict[str, Any] = {
        "schema": SHOW_SCHEMA, "id": doc.get("id") if is_dict and isinstance(doc.get("id"), str) else None,
        "trial_path": rel, "state": rep["state"], "valid": rep["valid"], "stale": rep["stale"],
        "issues": rep["issues"], "checks": rep["checks"], "verify_digest": rep["verify_digest"],
        "trial_digest": rep["trial_digest"], "chosen_trial_id": None, "history_count": 0,
        "summary": copy.deepcopy(rep["summary"]),
    }
    if rep["state"] != "invalid" and is_dict:
        cmp = _comparison_view(doc, rep["state"], rep["issues"])
        res.update({
            "trial_digest": doc.get("trial_digest"), "task_id": doc.get("task_id"), "slot_id": doc.get("slot_id"),
            "input_digest": doc.get("input_digest"), "chosen_trial_id": doc.get("chosen_trial_id"),
            "history_count": len(doc.get("history") or []), "summary": copy.deepcopy(doc.get("summary")),
            "doc": copy.deepcopy(doc), "comparison": cmp,
            "human": render_compare(cmp) + ("\n[stale] " + rep["issues"][0]["reason"] if rep["stale"] else ""),
        })
    else:
        res["human"] = "provider-trial 记录 %s 完整性校验失败（invalid）：%s @ %s %s" % (
            rel, (rep["issues"][0]["code"] if rep["issues"] else "invalid"),
            (rep["issues"][0]["path"] if rep["issues"] else "$"), (rep["issues"][0]["reason"] if rep["issues"] else ""))
    res["show_digest"] = digest(res)
    return res


def list_records(root: Path) -> dict:
    root = Path(root)
    base = root / TRIALS_DIR
    records: list[dict] = []
    invalid: list[dict] = []
    if base.is_dir() and not base.is_symlink():
        for p in sorted(base.glob("*.json")):
            rel = TRIALS_DIR + "/" + p.name
            row: dict[str, Any] = {
                "id": p.stem, "path": rel, "task_id": None, "slot_id": None, "input_digest": None,
                "state": "invalid", "valid": False, "trial_count": 0, "done_count": 0, "failed_count": 0,
                "trial_digest": "", "chosen_trial_id": None, "history_count": 0, "providers": [],
                "issues_count": 0, "error": None,
            }
            if p.is_symlink() or not p.is_file():
                row["error"] = "not_regular_file"
                row["issues_count"] = 1
                invalid.append({"path": rel, "code": "NF-PTV-002", "reason": "not a regular file"})
                records.append(row)
                continue
            try:
                doc = loads_strict(p.read_bytes())
            except (OSError, JsonParseError, CanonicalError, ValueError) as exc:
                row["error"] = ("unreadable: " if isinstance(exc, OSError) else "bad_json: ") + str(exc)[:160]
                row["issues_count"] = 1
                invalid.append({"path": rel, "code": "NF-PTV-002", "reason": row["error"]})
                records.append(row)
                continue
            issues, _checks, _links = _verify_doc(root, doc, rel)
            state = _report_state(issues)
            if isinstance(doc, dict) and doc.get("id") != p.stem:
                state = "invalid"
                issues = list(issues) + [{"code": "filename_id_mismatch", "path": "$.id", "reason": "文件名 %s 与记录 id %r 不一致" % (p.stem, doc.get("id"))}]
            row.update({"state": state, "valid": state == "valid", "issues_count": len(issues)})
            if isinstance(doc, dict):
                row["task_id"] = doc.get("task_id") if isinstance(doc.get("task_id"), str) else None
                row["slot_id"] = doc.get("slot_id") if isinstance(doc.get("slot_id"), str) else None
                row["input_digest"] = doc.get("input_digest") if isinstance(doc.get("input_digest"), str) else None
                row["trial_digest"] = doc.get("trial_digest") if isinstance(doc.get("trial_digest"), str) else ""
                row["chosen_trial_id"] = doc.get("chosen_trial_id") if isinstance(doc.get("chosen_trial_id"), str) else None
                ts = doc.get("trials") if isinstance(doc.get("trials"), list) else []
                row["trial_count"] = len(ts)
                row["done_count"] = sum(1 for t in ts if isinstance(t, dict) and t.get("status") == "done")
                row["failed_count"] = sum(1 for t in ts if isinstance(t, dict) and t.get("status") == "failed")
                row["providers"] = [t["provider"]["id"] for t in ts if isinstance(t, dict) and isinstance(t.get("provider"), dict) and isinstance(t["provider"].get("id"), str)]
                row["history_count"] = len(doc.get("history") or []) if isinstance(doc.get("history"), list) else 0
            if state == "invalid":
                first = issues[0] if issues else {"code": "invalid", "reason": "完整性失败"}
                invalid.append({"path": rel, "code": "NF-PTV-003", "reason": "%s @ %s %s" % (first.get("code"), first.get("path"), first.get("reason"))})
            records.append(row)
    res: dict[str, Any] = {
        "schema": LIST_SCHEMA, "root": str(root), "count": len(records),
        "invalid_count": sum(1 for r in records if r["state"] == "invalid"),
        "records": records, "invalid": invalid,
    }
    res["list_digest"] = digest(res)
    return res


# --------------------------------------------------------------------------- choose

def _load_set_for_choose(root: Path, doc: dict, set_id: Any) -> tuple[str, dict]:
    if set_id is None:
        base = root / SETS_DIR
        matches: list[tuple[str, dict]] = []
        if base.is_dir() and not base.is_symlink():
            for p in sorted(base.glob("*.json")):
                if p.is_symlink() or not p.is_file() or not sc.ID_RE.fullmatch(p.stem):
                    continue
                try:
                    sd = loads_strict(p.read_bytes())
                except (OSError, JsonParseError, CanonicalError, ValueError):
                    continue
                if not isinstance(sd, dict) or sd.get("id") != p.stem:
                    continue
                try:
                    rp = sc._integrity_report(root, sd)
                except Exception:
                    continue
                if rp.get("verified") and _slot_matches(doc, sd.get("slot")):
                    matches.append((p.stem, sd))
        if not matches:
            _err("NF-PTV-005", "未找到与 task_id/slot_id 匹配且完整性通过的 V7-17 slot-candidate-set；先用 nf slot-candidates create 建立同槽位候选集合并用 --set 指定（零写）", path="$.set")
        if len(matches) > 1:
            _err("NF-PTV-001", "找到多个匹配的 V7-17 候选集合，请用 --set 显式指定：%s（零写）" % ", ".join(m[0] for m in matches), path="$.set")
        return matches[0]
    if not isinstance(set_id, str) or not sc.ID_RE.fullmatch(set_id):
        _err("NF-PTV-001", "--set 必须是 scs_<16hex> id：%r（零写）" % (set_id,), path="$.set")
    sp = root / SETS_DIR / (set_id + ".json")
    if sp.is_symlink() or not sp.is_file():
        _err("NF-PTV-002", "V7-17 候选集合不存在：%s/%s.json（零写）" % (SETS_DIR, set_id), path="$.set")
    try:
        sd = loads_strict(sp.read_bytes())
    except (OSError, JsonParseError, CanonicalError, ValueError) as exc:
        _err("NF-PTV-004", "V7-17 候选集合不是合法严格 JSON（坏文件，stale）：%s（零写）" % str(exc)[:120], path="$.set")
    if not isinstance(sd, dict) or sd.get("id") != set_id:
        _err("NF-PTV-004", "候选集合 id 与文件名不符（stale）；零写", path="$.set")
    rp = sc._integrity_report(root, sd)
    if not rp.get("verified"):
        f = (rp.get("issues") or [{}])[0]
        _err("NF-PTV-004", "V7-17 候选集合完整性校验失败（tamper/stale）：%s @ %s %s；零写" % (f.get("code"), f.get("path"), f.get("reason")), path="$.set", result=rp)
    return set_id, sd


def choose(root: Path, ref: Any, trial_ref: Any, *, set_id: Any = None, confirm: Any = False, reason: Any = None, by: Any = None,
           at: Any = None, expect_digest: Any = None, expect_set_digest: Any = None) -> dict:
    root = Path(root)
    # 1) explicit human gate first: missing confirm/reason/by -> NF-PTV-005 exit1, zero write.
    if confirm is not True:
        _err("NF-PTV-005", "provider-trial choose 必须显式 --confirm；未写任何文件（trial/候选集合零变更）", path="$.confirm")
    if not isinstance(reason, str) or not reason.strip() or len(reason.strip()) > 1000:
        _err("NF-PTV-005", "provider-trial choose 必须给非空 --reason（<=1000）；未写任何文件", path="$.reason")
    principal = _normalize_human(by, what="by")
    at_text = _at_at(at, "--at")
    if not isinstance(trial_ref, str) or not TRIAL_ID_RE.fullmatch(trial_ref.strip()):
        _err("NF-PTV-001", "choose 的 TRIAL 必须为 tr_<a-z0-9_-> id：%r；零写" % (trial_ref,), path="$.trial_id")
    trial_id = trial_ref.strip()
    for nm, val in (("--expect-digest", expect_digest), ("--expect-set-digest", expect_set_digest)):
        if val is not None and (not isinstance(val, str) or not HEX_RE.fullmatch(val)):
            _err("NF-PTV-001", "%s 必须为 64 位小写 hex；零写" % nm, path="$.expect_digest")
    # 2) load + verify trial record (invalid -> 003, stale -> 004, zero write)
    _p, doc, rel = _load_doc(root, ref)
    rep = _verify_report(root, doc, rel, expect_digest)
    if rep["state"] == "invalid":
        f = rep["issues"][0] if rep["issues"] else {"code": "invalid", "path": "$", "reason": "完整性失败"}
        _err("NF-PTV-003", "choose 前 provider-trial 记录完整性校验失败（invalid）：%s @ %s %s；零写" % (f.get("code"), f.get("path"), f.get("reason")), result=rep)
    if rep["state"] == "stale":
        f = rep["issues"][0] if rep["issues"] else {"code": "stale", "path": "$", "reason": "stale"}
        _err("NF-PTV-004", "choose 前 provider-trial 记录 stale：%s @ %s %s；零写（重新 verify/show 取最新状态）" % (f.get("code"), f.get("path"), f.get("reason")), result=rep)
    trial = next((t for t in doc["trials"] if t["id"] == trial_id), None)
    if trial is None:
        _err("NF-PTV-001", "trial %r 不存在于记录 %s（可选：%s）；零写" % (trial_id, doc["id"], ", ".join(t["id"] for t in doc["trials"])), path="$.trial_id")
    if trial["status"] != "done":
        _err("NF-PTV-005", "只能 choose status=done 的 trial；trial %s status=%s 不能进入候选区（failed 不删、成本照记；零写）" % (trial_id, trial["status"]), path="$.trial_id")
    # 3) real V7-17 candidate set: integrity verified, slot matched
    set_id_s, sdoc = _load_set_for_choose(root, doc, set_id)
    if expect_set_digest is not None and expect_set_digest != sdoc["set_digest"]:
        _err("NF-PTV-004", "--expect-set-digest 与当前 V7-17 候选集合 set_digest 不一致（调用方旧版本，stale）；零写", path="$.expect_set_digest")
    if not _slot_matches(doc, sdoc.get("slot")):
        _err("NF-PTV-005", "V7-17 候选集合 %s 的 slot 与 trial 记录不匹配（要求 slot.slot_id=%s%s）；零写" % (
            set_id_s, doc["slot_id"], ("；task_id=%s 为 st_ 任务时还要求 slot.task_id 相同" % doc["task_id"]) if str(doc["task_id"]).startswith("st_") else ""), path="$.set")
    cand = _candidate_for(doc["id"], trial)
    cid = cand["id"]
    cand_digest = digest(cand)
    set_before = sdoc["set_digest"]
    existing = next((c for c in sdoc["candidates"] if isinstance(c, dict) and c.get("id") == cid), None)
    already_in_set = existing is not None
    if existing is not None:
        if existing != cand:
            _err("NF-PTV-006", "候选 id %s 已在候选集合 %s 中但内容与选中 trial 不一致（冲突，不覆盖；零写）" % (cid, set_id_s), path="$.candidates")
    else:
        same_ref = next((c for c in sdoc["candidates"] if isinstance(c, dict) and isinstance(c.get("source"), dict) and c["source"].get("ref") == cand["source"]["ref"]), None)
        if same_ref is not None:
            _err("NF-PTV-006", "候选集合已有候选 %s 指向同一 provenance %s（冲突，拒绝重复；零写）" % (same_ref.get("id"), cand["source"]["ref"]), path="$.candidates")
        if len(sdoc["candidates"]) >= MAX_CANDIDATES:
            _err("NF-PTV-005", "候选集合 %s 已有 %d 个候选，达到上限 %d；零写" % (set_id_s, len(sdoc["candidates"]), MAX_CANDIDATES), path="$.candidates")
    hist = doc["history"]
    chosen = doc.get("chosen_trial_id")
    same_receipt = bool(hist and chosen == trial_id and isinstance(hist[-1], dict) and hist[-1].get("trial_id") == trial_id
                        and hist[-1].get("candidate_set_id") == set_id_s)
    # 4) add the candidate to the real V7-17 set (only when missing). V7-17 add keeps other candidates and selection/history untouched.
    set_written = False
    set_after_doc = sdoc
    if not already_in_set:
        try:
            add_res = sc.add_candidates(root, set_id_s, [cand])
        except AppError as exc:
            if exc.code == "NF-SCS-004":
                _err("NF-PTV-006", "V7-17 候选集合追加冲突：%s（零写；若集合已被其他写入者改动请重读后重试）" % (exc.message or "")[:200], path="$.candidates", result=exc.result)
            _err("NF-PTV-004", "V7-17 候选集合更新失败（tamper/stale）：%s（%s）；若尚未写入则零写" % ((exc.message or "")[:200], exc.code), path="$.set", result=exc.result)
        set_written = True
        set_after_doc = add_res["set"]
        srep = sc._integrity_report(root, set_after_doc)
        if not srep.get("verified"):
            _err("NF-PTV-003", "追加候选后 V7-17 候选集合自检未通过：" + str((srep.get("issues") or [{}])[0].get("reason", ""))[:160], path="$.set")
    # 5) trial doc receipt / chosen_trial_id
    trial_written = False
    final_doc = doc
    if same_receipt:
        receipt = hist[-1]
    else:
        entry: dict[str, Any] = {
            "seq": len(hist) + 1, "trial_id": trial_id, "trial_digest": trial["digest"],
            "candidate_id": cid, "candidate_set_id": set_id_s, "candidate_digest": cand_digest,
            "by": principal, "at": at_text, "reason": reason.strip(),
        }
        entry["entry_digest"] = _entry_digest(entry)
        new_doc = copy.deepcopy(doc)
        new_doc["history"] = copy.deepcopy(hist) + [entry]
        new_doc["chosen_trial_id"] = trial_id
        new_doc["trial_digest"] = _doc_digest(new_doc)
        _schema_check("doc", new_doc, "choose 生成的 provider-trial 记录", code="NF-PTV-003")
        v_issues, _vc, _vl = _verify_doc(root, new_doc, rel)
        if v_issues:
            f = v_issues[0]
            _err("NF-PTV-003", "choose 写入前自检未通过：%s @ %s %s" % (f.get("code"), f.get("path"), f.get("reason")), path=f.get("path"))
        target = _doc_path(root, doc["id"]) if PRT_RE.fullmatch(str(doc.get("id"))) else root / rel
        try:
            write_bytes_atomic(target, canonical_bytes(new_doc))
            back_raw = target.read_bytes()
        except OSError as exc:
            _err("NF-PTV-002", "写入 provider-trial 记录失败：%s" % str(exc)[:160], path=rel)
        if back_raw != canonical_bytes(new_doc):
            _err("NF-PTV-003", "choose 写入后字节/canonical 自检不符：" + rel, path=rel)
        final_doc = new_doc
        receipt = entry
        trial_written = True
    # 6) read-back verify (whole record incl. candidate links)
    rep2 = verify(root, doc["id"])
    if rep2["state"] != "valid":
        f = rep2["issues"][0] if rep2["issues"] else {"code": "invalid", "path": "$", "reason": "完整性失败", "stale": False}
        code = "NF-PTV-004" if rep2["state"] == "stale" else "NF-PTV-003"
        _err(code, "choose 写入后自检未通过：%s @ %s %s" % (f.get("code"), f.get("path"), f.get("reason")), result=rep2)
    set_digest_after = set_after_doc["set_digest"]
    written = bool(set_written or trial_written)
    res: dict[str, Any] = {
        "schema": CHOOSE_SCHEMA, "written": written, "set_written": set_written, "trial_written": trial_written,
        "already": not written, "changed": trial_written, "id": doc["id"], "trial_id": trial_id,
        "trial_digest": trial["digest"], "trial_path": rel, "doc_digest": final_doc["trial_digest"],
        "candidate_id": cid, "candidate_digest": cand_digest, "candidate_set_id": set_id_s,
        "candidate_set_path": "%s/%s.json" % (SETS_DIR, set_id_s), "candidate_added": bool(set_written),
        "candidate_already_in_set": already_in_set, "set_digest_before": set_before, "set_digest_after": set_digest_after,
        "history_count": len(final_doc["history"]), "chosen_trial_id": final_doc["chosen_trial_id"],
        "receipt": copy.deepcopy(receipt), "doc": copy.deepcopy(final_doc), "candidate": copy.deepcopy(cand),
    }
    res["human"] = render_choose(res)
    res["choose_digest"] = digest(res)
    return res


# --------------------------------------------------------------------------- renderers

def _fmt_cost(cost: dict) -> str:
    total = cost["input_tokens"] + cost["output_tokens"]
    s = "tokens in=%d out=%d total=%d" % (cost["input_tokens"], cost["output_tokens"], total)
    if cost.get("amount_micro") is not None:
        s += " · amount_micro=%d %s" % (cost["amount_micro"], cost["currency"])
    else:
        s += " · amount=(未记)"
    return s


def render_record(doc: dict, written: bool = True, already: bool = False) -> str:
    s = doc["summary"]
    lines = [
        "record → %s · id=%s · task=%s · slot=%s · input_digest=%s" % (
            "already（幂等，未重写）" if already else "created", doc["id"], doc["task_id"], doc["slot_id"], doc["input_digest"]),
        "trial_digest=%s · trials=%d (done=%d failed=%d) · scoring=false · ranking=false（不评分/不排名/不自动选优）" % (
            doc["trial_digest"], len(doc["trials"]), s["done_count"], s["failed_count"]),
    ]
    for t in doc["trials"]:
        p = t["provider"]
        model = p.get("model", "-")
        if t["status"] == "done":
            out = "done"
            txt = _safe_text(t)
            if txt is not None:
                out += " · text(%d字)" % len(txt)
            if isinstance(t.get("output"), dict) and "structure" in t["output"]:
                out += " · structure"
        else:
            out = "failed · error=%s" % json.dumps(t.get("error", ""), ensure_ascii=False)[:120]
        lines.append("  [%s] provider=%s · %s · model=%s · %s · cost(%s) · source=%s · source_digest=%s" % (
            t["id"], p["id"], p["name"], model, out, _fmt_cost(t["cost"]), t["source_ref"], t["source_digest"][:16]))
    tot = s["total"]
    amount = (" · amount_micro=%d %s（priced=%d, unpriced=%d，unpriced 未计金额）" % (tot["amount_micro"], tot["currency"], tot["priced_trials"], tot["unpriced_trials"])) if "amount_micro" in tot else " · amount=(全部未记)"
    lines.append("总成本（含 failed）: tokens in=%d out=%d total=%d%s" % (tot["input_tokens"], tot["output_tokens"], tot["total_tokens"], amount))
    for p in s["providers"]:
        lines.append("  按 provider [%s] %s/%s · status=%s · in=%d out=%d total=%d%s" % (
            p["provider_id"], p["provider_name"], p.get("model", "-"), p["status"], p["input_tokens"], p["output_tokens"], p["total_tokens"],
            (" · amount_micro=%d %s" % (p["amount_micro"], p["currency"])) if "amount_micro" in p else ""))
    lines.append("下一步：nf provider-trial show %s / compare %s（只读并排，不评分）" % (doc["id"], doc["id"]))
    return "\n".join(lines)


def render_compare(cmp: dict) -> str:
    cols = cmp["columns"]
    ids = [c["trial_id"] for c in cols]
    lines = [
        "compare %s · task=%s · slot=%s · trials=%d · state=%s · scoring=false · ranking=false · chosen_trial_id=%s" % (
            cmp["id"], cmp["task_id"], cmp["slot_id"], cmp["trial_count"], cmp["state"], cmp.get("chosen_trial_id") or "-"),
        "并排事实（不评分、不排名、不自动选优；未删任何 trial；comparison_digest=%s）" % cmp["comparison_digest"],
        "列: " + " | ".join("[%s] %s / %s / model=%s [%s]" % (c["trial_id"], c["provider_id"], c["provider_name"], c["model"] or "-", c["status"]) for c in cols),
    ]
    # rows table: field + values aligned per trial
    for r in cmp["rows"]:
        vals = []
        for v in r["values"]:
            s = "-" if v is None else str(v)
            vals.append(s[:60])
        lines.append("  %-18s %s" % (r["field"] + ":", " | ".join(vals)))
    lines.append("成本表（含 failed 已花成本）:")
    for c in cmp["cost_table"]:
        amt = ("amount_micro=%d %s" % (c["amount_micro"], c["currency"])) if c["priced"] else "amount=(未记)"
        lines.append("  [%s] provider=%s status=%s · in=%d out=%d total=%d · %s" % (
            c["trial_id"], c["provider_id"], c["status"], c["input_tokens"], c["output_tokens"], c["total_tokens"], amt))
    tot = cmp["summary"]["total"]
    lines.append("  总成本（含 failed）: tokens in=%d out=%d total=%d · priced=%d unpriced=%d%s" % (
        tot["input_tokens"], tot["output_tokens"], tot["total_tokens"], tot["priced_trials"], tot["unpriced_trials"],
        (" · amount_micro=%d %s（未计 unpriced）" % (tot["amount_micro"], tot["currency"])) if "amount_micro" in tot else ""))
    lines.append("按 provider 成本汇总:")
    for p in cmp["summary"]["providers"]:
        lines.append("  [%s] %s / %s · status=%s · in=%d out=%d total=%d%s" % (
            p["provider_id"], p["provider_name"], p.get("model", "-"), p["status"], p["input_tokens"], p["output_tokens"], p["total_tokens"],
            (" · amount_micro=%d %s" % (p["amount_micro"], p["currency"])) if "amount_micro" in p else " · amount=(未记)"))
    lines.append("并排输出:")
    for c in cols:
        lines.append("── [%s] %s / %s / model=%s · %s · output_kind=%s · text_chars=%s text_bytes=%s text_lines=%s structure_fields=%s · %s" % (
            c["trial_id"], c["provider_id"], c["provider_name"], c["model"] or "-", c["status"], c["output_kind"],
            c["text_chars"], c["text_bytes"], c["text_lines"], c["structure_fields"], _fmt_cost(c["cost"])))
        lines.append("   digest=%s · source=%s · source_digest=%s" % (c["digest"], c["source_ref"], c["source_digest"]))
        if c["status"] == "done":
            if c["text"] is not None:
                for ln in c["text"].splitlines() or [""]:
                    lines.append("   │ " + ln)
            if c["structure"] is not None:
                st = json.dumps(c["structure"], ensure_ascii=False, sort_keys=True, separators=(",", ":"))
                lines.append("   structure: " + (st if len(st) <= 1200 else st[:1200] + "…"))
        else:
            lines.append("   error: " + str(c["error"]))
    lines.append("逐对差异:")
    for pair in cmp["differences"]:
        lines.append("  差异 [%s ↔ %s]: fields=%d %s; text_changed=%s structure_changed=%s status_changed=%s" % (
            pair["left"], pair["right"], pair["field_count"],
            ", ".join(f["path"] for f in pair["fields"]) or "(none)",
            str(pair["text_changed"]).lower(), str(pair["structure_changed"]).lower(), str(pair["status_changed"]).lower()))
        for op in pair["text_diff"]:
            if op["op"] == "equal":
                continue
            for ln in op["old_lines"] or []:
                lines.append("    - " + ln[:200])
            for ln in op["new_lines"] or []:
                lines.append("    + " + ln[:200])
    if cmp["state"] == "stale":
        lines.append("[stale] " + (cmp["issues"][0]["reason"] if cmp["issues"] else "外部来源/候选区已漂移"))
    lines.append("显式选入候选：nf provider-trial choose %s <TRIAL> --set <scs_id> --confirm --by <具名人类> --reason <原因>（本命令只读，不写任何文件）" % cmp["id"])
    return "\n".join(lines)


def render_list(res: dict) -> str:
    lines = ["provider-trials: count=%d invalid=%d root=%s list_digest=%s" % (res["count"], res["invalid_count"], res["root"], res["list_digest"])]
    for r in res["records"]:
        lines.append("  %s [%s] task=%s slot=%s trials=%d(done=%d,failed=%d) providers=%s history=%d chosen=%s digest=%s%s" % (
            r["id"], r["state"], r["task_id"], r["slot_id"], r["trial_count"], r["done_count"], r["failed_count"],
            ",".join(r["providers"]) or "-", r["history_count"], r["chosen_trial_id"] or "-", (r["trial_digest"] or "-")[:16],
            (" error=" + str(r["error"])) if r["error"] else ""))
    for bad in res["invalid"]:
        lines.append("  INVALID %s · %s · %s" % (bad["path"], bad["code"], bad["reason"]))
    if not res["records"]:
        lines.append("  （空）")
    lines.append("只读零写：未建目录未改任何记录；坏文件列 invalid 不静默跳过")
    return "\n".join(lines)


def render_choose(res: dict) -> str:
    rec = res["receipt"]
    by = rec["by"]
    if res["already"]:
        head = "choose → already（当前 chosen_trial_id 已是该 trial 且候选已在集合中；幂等：未追加 receipt、未写文件）"
    elif res["changed"] and res["candidate_added"]:
        head = "choose → chosen（已追加 receipt；已把 done trial 作为新候选加入真实 V7-17 slot-candidate-set）"
    elif res["changed"]:
        head = "choose → chosen（已追加 receipt；该 trial 的候选此前已在集合中，候选集合未变）"
    elif res["candidate_added"]:
        head = "choose → repaired（chosen_trial_id 未变；补回集合中缺失的候选，未追加 receipt）"
    else:  # pragma: no cover
        head = "choose → noop"
    lines = [
        head,
        "record=%s · chosen_trial_id=%s · history=%d · receipt seq=%d · trial_digest=%s · doc_digest=%s" % (
            res["id"], res["chosen_trial_id"], res["history_count"], rec["seq"], res["trial_digest"], res["doc_digest"]),
        "receipt: by=%s(%s) at=%s · reason=%s · entry_digest=%s" % (by.get("id"), by.get("kind"), rec["at"], rec["reason"], rec["entry_digest"]),
        "V7-17 候选: set=%s · candidate=%s · candidate_digest=%s · added=%s already_in_set=%s" % (
            res["candidate_set_id"], res["candidate_id"], res["candidate_digest"], str(res["candidate_added"]).lower(), str(res["candidate_already_in_set"]).lower()),
        "set_digest: %s → %s · 其他候选/其他 trial 全部保留；未调用 V7-17 select（候选区当前选择状态未改）" % (res["set_digest_before"], res["set_digest_after"]),
        "written=%s set_written=%s trial_written=%s changed=%s path=%s · candidate_set_path=%s" % (
            str(res["written"]).lower(), str(res["set_written"]).lower(), str(res["trial_written"]).lower(), str(res["changed"]).lower(), res["trial_path"], res["candidate_set_path"]),
        "回看：nf provider-trial show %s · nf slot-candidates show %s（并排/候选区仍保留全部结果，不自动选优）" % (res["id"], res["candidate_set_id"]),
    ]
    return "\n".join(lines)


__all__ = [
    "DOC_SCHEMA", "DRAFT_SCHEMA", "OPERATION_SCHEMA", "CHOOSE_SCHEMA", "VERIFY_SCHEMA", "SHOW_SCHEMA", "COMPARE_SCHEMA", "LIST_SCHEMA",
    "TRIALS_DIR", "SOURCES_DIR", "SETS_DIR", "SCHEMA_FILES", "trial_record_id", "record", "verify", "show", "compare", "list_records", "choose",
    "render_record", "render_compare", "render_list", "render_choose",
]
