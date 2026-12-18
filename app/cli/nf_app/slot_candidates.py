"""V7-17 槽位多候选比较（nf-slot-candidate-set/1 + selection ledger）纯 Python 引擎。

一个槽位（真实 slot task / slot_id / path / object_ref）下并列多个候选（asset/input/ai_task/manual），
每个候选带 source{kind,ref,digest}、value{text?,...}、summary、可选 notes/checks；
- create 只写 <root>/slot-candidate-sets/<scs_id>.json；至少 2 候选、至少 2 种来源 kind；
  asset/input 来源 ref 必须是 root 内真实文件且 digest=文件 bytes sha256；ai_task 必须声明 digest；manual digest 可选。
- add-candidates 只追加（不删旧候选、不改 current_selection/history、不改原来源）；重复 candidate id 拒。
- show/compare/history/verify/list 只读；compare 产出同一维度 columns + 逐对 old/new 字段差异 + 文本行 diff，
  no_scores=true/auto_select=false，不排名不评分，未选 state=tie。
- candidate-select 必须 --confirm + 具名 human by + 非空 reason + 存在 candidate_id；首次 previous=null；
  改选追加 selection（previous=旧 selection_digest，history 保留旧选，current 更新）；重选当前 id 幂等不写；
  其他候选永不删除。
- set_digest=sha256(canonical(set 去掉 set_digest))；selection_digest=sha256(canonical(record 去掉 selection_digest))；
  改候选/source/selection/history/set_digest 均被完整性校验拒绝（NF-SCS-003 exit 3），失败一律零写。
纯 Python CLI/模块：未接 Rust op / MCP / Studio。
"""
from __future__ import annotations

import copy
import difflib
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .canonical import CanonicalError, JsonParseError, digest, loads_strict, sha256_hex
from .errors import AppError
from .io_utils import json_bytes, write_json_atomic
from .paths import schema_dir

SET_SCHEMA = "nf-slot-candidate-set/1"
COMPARISON_SCHEMA = "nf-slot-candidate-comparison/1"
SHOW_SCHEMA = "nf-slot-candidate-show/1"
VERIFY_SCHEMA = "nf-slot-candidate-verify/1"
HISTORY_SCHEMA = "nf-slot-candidate-history/1"
LIST_SCHEMA = "nf-slot-candidate-list/1"
CREATE_SCHEMA = "nf-slot-candidate-create/1"
ADD_SCHEMA = "nf-slot-candidate-add/1"
SELECT_SCHEMA = "nf-slot-candidate-select/1"

SETS_DIR = "slot-candidate-sets"
SLOT_TASKS_DIR = "slot-tasks"
SOURCE_KINDS = ("asset", "input", "ai_task", "manual")
DIMENSIONS = ["label", "source", "summary", "text", "length", "word_count", "notes", "checks", "value"]

ID_RE = re.compile(r"^scs_[0-9a-f]{16}$")
CAND_RE = re.compile(r"^sc_[A-Za-z0-9][A-Za-z0-9._-]{0,47}$")
HEX64_RE = re.compile(r"^[0-9a-f]{64}$")
MACHINE_RE = re.compile(
    r"(^|[^a-z0-9])(ai|a\.i\.|bot|model|gpt|llm|agent|machine|auto|system|robot|assistant|claude|deepseek)([^a-z0-9]|$)"
)

SCHEMA_FILES = {
    "set": "nf-slot-candidate-set.schema.json",
    "comparison": "nf-slot-candidate-comparison.schema.json",
    "show": "nf-slot-candidate-show.schema.json",
    "verify": "nf-slot-candidate-verify.schema.json",
    "history": "nf-slot-candidate-history.schema.json",
    "list": "nf-slot-candidate-list.schema.json",
    "create": "nf-slot-candidate-create.schema.json",
    "add": "nf-slot-candidate-add.schema.json",
    "select": "nf-slot-candidate-select.schema.json",
}

_FIX = {
    "NF-SCS-001": "按 app/schema/slot-candidates/*.schema.json 修复文档结构；不要手改 slot-candidate-sets/ 记录",
    "NF-SCS-002": "候选/槽位输入非法：至少 2 候选且至少 2 种来源 kind；source 必填 ref+digest（asset/input 为 root 内真实文件字节 sha256）；值须为 canonical JSON（禁浮点）",
    "NF-SCS-003": "候选集合文件被改或摘要不符；不要手改 slot-candidate-sets/ 中的 JSON，从可信备份恢复或重新 create",
    "NF-SCS-004": "candidate id 必须唯一；追加时不与已有候选/同批候选重复；create id 冲突不覆盖（零写）",
    "NF-SCS-005": "检查 --root 与 set id/文件路径；set/candidate/slot task/来源文件不存在；nf slot-candidates list 查看已有 set id",
    "NF-SCS-006": "candidate-select/create 需显式 --confirm、具名人类 --by/--by-json 与非空 --reason；机器/模型身份拒绝；未写任何文件",
}


def _err(code: str, message: str, *, fix: str | None = None, path: str | None = None, result: Any = None) -> None:
    raise AppError(code, message=message, fix=fix or _FIX.get(code, "按 nf slot-candidates --help 使用"), path=path, result=result)


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _at_at(at: Any) -> str:
    if at is None:
        return now_iso()
    if not isinstance(at, str) or not at.strip() or len(at.strip()) > 64:
        _err("NF-SCS-002", "--at 必须是非空字符串（<=64，如 2026-12-19T01:30:00Z）", path="$.at")
    return at.strip()


def _normalize_human(raw: Any, *, what: str = "by") -> dict:
    if isinstance(raw, str):
        text = raw.strip()
        if not text or len(text) > 120:
            _err("NF-SCS-006", f"{what} 必须是非空具名人类标识（<=120），缺/空/类型错拒绝", path="$.by")
        if MACHINE_RE.search(text.lower()):
            _err("NF-SCS-006", f"{what}={text!r} 看起来是机器/模型/自动身份；candidate-select/create 只接受具名人类 principal", path="$.by")
        return {"id": text, "kind": "human", "name": text}
    if isinstance(raw, dict):
        allowed = {"id", "kind", "name", "role"}
        extra = set(raw) - allowed
        if extra:
            _err("NF-SCS-006", f"{what} 含未知字段：{sorted(extra)}；只允许 id/kind/name/role", path="$.by")
        if raw.get("kind") != "human":
            _err("NF-SCS-006", f"{what}.kind 必须是 human（实际 {raw.get('kind')!r}）；机器/模型/自动身份拒绝", path="$.by.kind")
        ident = raw.get("id")
        name = raw.get("name", ident)
        if not isinstance(ident, str) or not ident.strip() or len(ident) > 120:
            _err("NF-SCS-006", f"{what}.id 必须是非空具名人类标识（<=120）", path="$.by.id")
        if not isinstance(name, str) or not name.strip() or len(name) > 120:
            _err("NF-SCS-006", f"{what}.name 必须是非空字符串（<=120）", path="$.by.name")
        ident = ident.strip()
        name = name.strip()
        if MACHINE_RE.search((ident + " " + name).lower()):
            _err("NF-SCS-006", f"{what} 持有机器/模型/自动身份特征；只接受具名人类 principal", path="$.by")
        out: dict[str, Any] = {"id": ident, "kind": "human", "name": name}
        role = raw.get("role")
        if role is not None:
            if not isinstance(role, str) or not role.strip() or len(role) > 80:
                _err("NF-SCS-006", f"{what}.role 必须是非空字符串（<=80）", path="$.by.role")
            out["role"] = role.strip()
        return out
    _err("NF-SCS-006", f"{what} 缺失或类型非法（需具名人类字符串或 {{id,kind:'human',name}} 对象）", path="$.by")
    return {}  # pragma: no cover


# --------------------------------------------------------------------------- schema helpers

def schema_file_path(name: str) -> Path:
    return schema_dir() / "slot-candidates" / name


def _load_schema(name: str) -> dict:
    return json.loads(schema_file_path(name).read_text(encoding="utf-8"))


def _validator_errors(schema: dict, doc: Any) -> list[dict]:
    try:
        from jsonschema import Draft202012Validator
    except ImportError:  # pragma: no cover
        return []
    try:
        validator = Draft202012Validator(schema)
    except Exception as exc:  # pragma: no cover
        return [{"path": "$", "message": f"schema 不可读: {exc}"}]
    errors = sorted(validator.iter_errors(doc), key=lambda e: (list(map(str, e.absolute_path)), e.message))
    out: list[dict] = []
    for err in errors:
        ptr = "$"
        for part in err.absolute_path:
            ptr += f"[{part}]" if isinstance(part, int) else f".{part}"
        out.append({"path": ptr, "message": err.message})
    return out


def _schema_errors(key: str, doc: Any) -> list[dict]:
    return _validator_errors(_load_schema(SCHEMA_FILES[key]), doc)


def _def_errors(def_name: str, doc: Any) -> list[dict]:
    main = _load_schema(SCHEMA_FILES["set"])
    sub = {"$schema": "https://json-schema.org/draft/2020-12/schema", "$defs": main.get("$defs", {}), "$ref": "#/$defs/" + def_name}
    return _validator_errors(sub, doc)


def _first(errors: list[dict]) -> str:
    if not errors:
        return ""
    return f"{errors[0].get('path', '$')}: {errors[0].get('message', '')}"


def _canonical(value: Any, code: str, what: str) -> str:
    try:
        return digest(value)
    except CanonicalError as exc:
        _err(code, f"{what} 不能被 nf-canonical 编码（禁浮点/超深/非法类型）：{exc}")
    return ""  # pragma: no cover


# --------------------------------------------------------------------------- source / slot / candidate validation

def _source_file(root: Path, ref: Any) -> tuple[Path | None, str | None]:
    if not isinstance(ref, str) or not ref.strip():
        return None, "source.ref 为空"
    if "\\" in ref:
        return None, "source.ref 必须是 POSIX 相对路径（用 /）"
    if "://" in ref or ref.startswith("/") or re.match(r"^[A-Za-z]:", ref):
        return None, "source.ref 必须是 root 内相对路径（禁绝对路径/URL）"
    parts = ref.split("/")
    if any(p in ("", ".", "..") for p in parts):
        return None, "source.ref 不能含空段、. 或 .."
    base = Path(root).resolve()
    target = (base / ref).resolve()
    try:
        target.relative_to(base)
    except ValueError:
        return None, "source.ref 越出 root"
    if not target.is_file():
        return None, f"source.ref 指向的真实文件不存在: {ref}"
    return target, None


def _source_check(root: Path, source: Any) -> dict:
    if not isinstance(source, dict):
        return {"status": "missing_ref", "resolved": False, "declared_digest": None, "resolved_digest": None, "matches": False, "note": "source 结构非法"}
    kind = source.get("kind")
    declared = source.get("digest") if isinstance(source.get("digest"), str) else None
    if kind in ("asset", "input"):
        target, why = _source_file(root, source.get("ref"))
        if target is None:
            return {"status": "missing_ref", "resolved": False, "declared_digest": declared, "resolved_digest": None, "matches": False, "note": f"源文件不可读：{why}"}
        try:
            actual = sha256_hex(target.read_bytes())
        except OSError as exc:
            return {"status": "missing_ref", "resolved": False, "declared_digest": declared, "resolved_digest": None, "matches": False, "note": f"源文件读取失败：{exc}"}
        ok = declared == actual
        return {
            "status": "verified" if ok else "mismatch",
            "resolved": True,
            "declared_digest": declared,
            "resolved_digest": actual,
            "matches": ok,
            "note": "来源文件存在且 source.digest == 文件 bytes sha256（只读核对，未改来源）" if ok else "source.digest 与当前真实文件 bytes sha256 不符（来源已变或声明错）",
        }
    if kind == "ai_task":
        return {"status": "declared", "resolved": False, "declared_digest": declared, "resolved_digest": None, "matches": None, "note": "ai_task 来源为声明摘要（本工具不调用 AI、不校验远端输出；来源 ref+digest 保留）"}
    if kind == "manual":
        return {"status": "declared" if declared else "unverified", "resolved": False, "declared_digest": declared, "resolved_digest": None, "matches": None, "note": "manual 来源为具名人工声明（digest 可选）"}
    return {"status": "unverified", "resolved": False, "declared_digest": declared, "resolved_digest": None, "matches": None, "note": "未知来源 kind"}


def _validate_candidate(root: Path, cand: Any, path: str = "$.candidates[]") -> dict:
    errs = _def_errors("candidate", cand)
    if errs:
        _err("NF-SCS-002", f"候选结构非法（{path}）：{_first(errs)}", path=path)
    assert isinstance(cand, dict)
    _canonical(cand, "NF-SCS-002", f"候选 {cand.get('id')}")
    src = cand["source"]
    kind = src["kind"]
    if kind in ("asset", "input"):
        target, why = _source_file(root, src["ref"])
        if target is None:
            _err("NF-SCS-002", f"候选 {cand['id']} 来源不可追（{kind}）：{why}", path=path + ".source.ref")
        try:
            actual = sha256_hex(target.read_bytes())
        except OSError as exc:
            _err("NF-SCS-002", f"候选 {cand['id']} 来源文件读取失败：{exc}", path=path + ".source.ref")
        if src["digest"] != actual:
            _err(
                "NF-SCS-002",
                f"候选 {cand['id']} 的 source.digest 与真实文件 bytes sha256 不符（声明 {src['digest'][:12]}…，实际 {actual[:12]}…）；拒绝不可追来源",
                path=path + ".source.digest",
            )
    # ai_task/manual digest shape enforced by schema; ai_task requires digest conditionally in schema.
    return copy.deepcopy(cand)


def _validate_candidate_list(root: Path, raw: Any, existing_ids: set[str] | None = None) -> list[dict]:
    if not isinstance(raw, list) or not raw:
        _err("NF-SCS-002", "candidates 必须是非空数组", path="$.candidates")
    if len(raw) > 64:
        _err("NF-SCS-002", "candidates 最多 64 个", path="$.candidates")
    seen = set(existing_ids or set())
    out: list[dict] = []
    for i, item in enumerate(raw):
        c = _validate_candidate(root, item, f"$.candidates[{i}]")
        cid = c["id"]
        if cid in seen:
            _err("NF-SCS-004", f"候选 id 重复：{cid}（同集合/同批候选 id 必须唯一；不自动覆盖）", path=f"$.candidates[{i}].id")
        seen.add(cid)
        out.append(c)
    return out


def _source_kinds(cands: list[dict]) -> list[str]:
    return sorted({c["source"]["kind"] for c in cands if isinstance(c, dict) and isinstance(c.get("source"), dict) and isinstance(c["source"].get("kind"), str)})


def _resolve_slot(root: Path, slot: Any) -> dict:
    errs = _def_errors("slot", slot)
    if errs:
        _err("NF-SCS-002", f"slot 结构非法：{_first(errs)}；slot 至少给出 task_id/slot_id/path/object_ref 之一", path="$.slot")
    assert isinstance(slot, dict)
    out = copy.deepcopy(slot)
    if "task_id" in out:
        tid = out["task_id"]
        p = Path(root) / SLOT_TASKS_DIR / f"{tid}.json"
        if not p.is_file():
            _err("NF-SCS-005", f"slot.task_id 绑定的真实 slot task 不存在：{SLOT_TASKS_DIR}/{tid}.json（root={root}）", path="$.slot.task_id")
        try:
            task = loads_strict(p.read_bytes())
        except (OSError, JsonParseError) as exc:
            _err("NF-SCS-002", f"slot.task_id 指向的 slot task 文件不是合法严格 JSON：{exc}", path="$.slot.task_id")
        if not isinstance(task, dict) or task.get("schema") != "nf-slot-task/1" or task.get("id") != tid:
            _err("NF-SCS-002", f"slot.task_id 指向的文件不是 nf-slot-task/1 且 id 匹配：{p}", path="$.slot.task_id")
        td = task.get("task_digest")
        if not isinstance(td, str) or not HEX64_RE.fullmatch(td):
            _err("NF-SCS-002", f"slot task {tid} 缺合法 task_digest，不能作为真实绑定", path="$.slot.task_id")
        if "task_digest" in out and out["task_digest"] != td:
            _err("NF-SCS-002", "slot.task_digest 与真实 slot task 的 task_digest 不符", path="$.slot.task_digest")
        out["task_digest"] = td
    elif "task_digest" in out:
        _err("NF-SCS-002", "slot.task_digest 只能由 engine 随 task_id 真实绑定写入，不能单独给", path="$.slot.task_digest")
    _canonical(out, "NF-SCS-002", "slot")
    return out


# --------------------------------------------------------------------------- set helpers

def _set_digest(doc: dict) -> str:
    body = {k: v for k, v in doc.items() if k != "set_digest"}
    return _canonical(body, "NF-SCS-001", "候选集合")


def _selection_digest(rec: dict) -> str:
    body = {k: v for k, v in rec.items() if k != "selection_digest"}
    return _canonical(body, "NF-SCS-001", "selection record")


def _set_id(slot: dict, candidates: list[dict], created: str, by: dict) -> str:
    seed = _canonical({"slot": slot, "candidates": candidates, "created": created, "by": by}, "NF-SCS-001", "create seed")
    return "scs_" + seed[:16]


def _store_rel(set_id: str) -> str:
    return f"{SETS_DIR}/{set_id}.json"


def _store_path(root: Path, set_id: str) -> Path:
    return Path(root) / SETS_DIR / f"{set_id}.json"


def _build_set_doc(root: Path, draft: Any, *, by: Any, at: Any = None) -> dict:
    if not isinstance(draft, dict):
        _err("NF-SCS-002", "create 草稿必须是 JSON 对象 {slot,candidates}", path="$")
    extra = set(draft) - {"slot", "candidates"}
    if extra:
        _err("NF-SCS-002", f"create 草稿含未知字段：{sorted(extra)}；只接受 slot 与 candidates（id/schema/digest 由 engine 派生）", path="$")
    if "slot" not in draft or "candidates" not in draft:
        _err("NF-SCS-002", "create 草稿必须同时含 slot 与 candidates", path="$")
    slot = _resolve_slot(root, draft.get("slot"))
    cands = _validate_candidate_list(root, draft.get("candidates"))
    if len(cands) < 2:
        _err("NF-SCS-002", "create 至少需要 2 个候选（同槽位并列比较）", path="$.candidates")
    kinds = _source_kinds(cands)
    if len(kinds) < 2:
        _err("NF-SCS-002", f"create 至少需要 2 种不同来源 kind（asset/input/ai_task/manual），实际只有 {kinds or ['(none)']}", path="$.candidates")
    principal = _normalize_human(by, what="by")
    created = _at_at(at)
    doc: dict[str, Any] = {
        "schema": SET_SCHEMA,
        "id": _set_id(slot, cands, created, principal),
        "slot": slot,
        "candidates": cands,
        "current_selection": None,
        "history": [],
        "selection_status": "unselected",
        "created": created,
        "by": principal,
    }
    doc["set_digest"] = _set_digest(doc)
    errs = _schema_errors("set", doc)
    if errs:  # pragma: no cover - guard
        _err("NF-SCS-001", f"create 自检 schema 失败：{_first(errs)}")
    return doc


def _parse_set_bytes(data: bytes, what: str = "候选集合") -> Any:
    try:
        return loads_strict(data)
    except JsonParseError as exc:
        _err("NF-SCS-003", f"{what} 不是合法严格 JSON（或已被篡改/坏文件）：{exc}", path=what)
    return None  # pragma: no cover


def _load_set_path(path: Path) -> Any:
    p = Path(path)
    if not p.is_file():
        _err("NF-SCS-005", f"候选集合文件不存在：{p}", path=str(p))
    try:
        data = p.read_bytes()
    except OSError as exc:
        _err("NF-SCS-005", f"候选集合文件不可读：{p}: {exc}", path=str(p))
    return _parse_set_bytes(data, str(p))


def _load_set_id(root: Path, set_id: str) -> dict:
    if not isinstance(set_id, str) or not ID_RE.fullmatch(set_id):
        _err("NF-SCS-002", f"set id 非法：{set_id!r}；需 scs_<16 位小写 hex>（读文件请用 --file/路径）", path="$.id")
    return _load_set_path(_store_path(Path(root), set_id))


def load_set_ref(root: Path, target: Any = None, file: Any = None, stdin_bytes: bytes | None = None) -> Any:
    """只读解析 set id / 文件路径 / --file / -（stdin）。完整性由调用方的 verify/show/compare 等复算。"""
    if target is not None and file is not None:
        _err("NF-SCS-002", "位置参数 set 与 --file 不能同时给", path="$")
    if target is None and file is None:
        _err("NF-SCS-002", "缺 set id 或 --file", path="$")
    src = file if file is not None else target
    if src == "-":
        if stdin_bytes is None:
            _err("NF-SCS-002", "未收到 stdin 的候选集合 JSON", path="-")
        return _parse_set_bytes(stdin_bytes, "stdin")
    if file is not None:
        return _load_set_path(Path(str(file)))
    s = str(target)
    if ID_RE.fullmatch(s):
        return _load_set_path(_store_path(Path(root), s))
    if s.endswith(".json") or "/" in s or "\\" in s:
        return _load_set_path(Path(s))
    _err("NF-SCS-002", f"set 参数既不是 scs_<16hex> 也不是 JSON 文件路径：{s!r}", path="$")
    return None  # pragma: no cover


def _integrity_report(root: Path, doc: Any) -> dict:
    """复算 closed schema/set_digest/候选 id/selection 链/current 一致性；返回 verify 报告（不抛）。"""
    issues: list[dict] = []
    checks = {
        "schema_valid": False,
        "set_digest": False,
        "candidate_ids_unique": False,
        "selection_digest_chain": False,
        "current_matches_history": False,
        "selections_point_to_candidates": False,
        "history_order": False,
    }
    schema_errs = _schema_errors("set", doc)
    checks["schema_valid"] = not schema_errs
    for e in schema_errs[:12]:
        issues.append({"code": "NF-SCS-001", "path": e["path"], "reason": e["message"]})
    if not isinstance(doc, dict):
        doc = {}

    sd_ok = False
    if isinstance(doc.get("set_digest"), str):
        try:
            sd_ok = digest({k: v for k, v in doc.items() if k != "set_digest"}) == doc["set_digest"]
        except CanonicalError as exc:
            issues.append({"code": "NF-SCS-003", "path": "$.set_digest", "reason": f"不可 canonical：{exc}"})
    checks["set_digest"] = sd_ok
    if not sd_ok:
        issues.append({"code": "NF-SCS-003", "path": "$.set_digest", "reason": "set_digest 复算不符：候选/来源/选择/历史/元数据被改"})

    cands = doc.get("candidates") if isinstance(doc.get("candidates"), list) else []
    cand_map: dict[str, str] = {}
    unique_ok = bool(cands)
    for i, cand in enumerate(cands):
        if not isinstance(cand, dict) or not isinstance(cand.get("id"), str):
            unique_ok = False
            issues.append({"code": "NF-SCS-001", "path": f"$.candidates[{i}]", "reason": "候选不是带字符串 id 的对象"})
            continue
        cid = cand["id"]
        if cid in cand_map:
            unique_ok = False
            issues.append({"code": "NF-SCS-004", "path": f"$.candidates[{i}].id", "reason": f"候选 id 重复：{cid}"})
            continue
        try:
            cand_map[cid] = digest(cand)
        except CanonicalError as exc:
            unique_ok = False
            issues.append({"code": "NF-SCS-001", "path": f"$.candidates[{i}]", "reason": f"候选不可 canonical：{exc}"})
    checks["candidate_ids_unique"] = unique_ok

    hist = doc.get("history") if isinstance(doc.get("history"), list) else []
    chain_ok = True
    point_ok = True
    prev: Any = None
    for i, rec in enumerate(hist):
        if not isinstance(rec, dict):
            chain_ok = False
            point_ok = False
            issues.append({"code": "NF-SCS-001", "path": f"$.history[{i}]", "reason": "selection record 不是对象"})
            continue
        try:
            want = digest({k: v for k, v in rec.items() if k != "selection_digest"})
        except CanonicalError as exc:
            want = None
            issues.append({"code": "NF-SCS-001", "path": f"$.history[{i}]", "reason": f"selection 不可 canonical：{exc}"})
        if want is None or rec.get("selection_digest") != want:
            chain_ok = False
            issues.append({"code": "NF-SCS-003", "path": f"$.history[{i}].selection_digest", "reason": "selection_digest 复算不符（选择记录被改）"})
        if rec.get("previous") != prev:
            chain_ok = False
            issues.append({"code": "NF-SCS-003", "path": f"$.history[{i}].previous", "reason": "previous 未指向紧邻的上一条 selection_digest（历史链断）"})
        cid = rec.get("candidate_id")
        if cid not in cand_map:
            point_ok = False
            issues.append({"code": "NF-SCS-003", "path": f"$.history[{i}].candidate_id", "reason": f"selection 指向不存在的候选：{cid!r}"})
        elif rec.get("candidate_digest") != cand_map.get(cid):
            point_ok = False
            issues.append({"code": "NF-SCS-003", "path": f"$.history[{i}].candidate_digest", "reason": "selection.candidate_digest 与当前候选内容不符（候选被改）"})
        prev = rec.get("selection_digest")

    checks["selection_digest_chain"] = chain_ok and len(hist) < 1001
    checks["selections_point_to_candidates"] = point_ok

    current = doc.get("current_selection")
    status = doc.get("selection_status")
    current_ok = True
    if status == "unselected":
        if current is not None:
            current_ok = False
            issues.append({"code": "NF-SCS-003", "path": "$.current_selection", "reason": "selection_status=unselected 时 current_selection 必须为 null（未选/并列状态）"})
        if hist:
            current_ok = False
            issues.append({"code": "NF-SCS-003", "path": "$.history", "reason": "selection_status=unselected 时 history 必须为空"})
    elif status == "selected":
        if not isinstance(current, dict):
            current_ok = False
            issues.append({"code": "NF-SCS-003", "path": "$.current_selection", "reason": "selection_status=selected 时 current_selection 不能为 null"})
        else:
            if not hist or hist[-1] != current:
                current_ok = False
                issues.append({"code": "NF-SCS-003", "path": "$.current_selection", "reason": "current_selection 必须等于 history 最后一条（历史 append-only，不能改旧选/抽换 current）"})
            cid = current.get("candidate_id")
            if cid not in cand_map:
                current_ok = False
                issues.append({"code": "NF-SCS-003", "path": "$.current_selection.candidate_id", "reason": f"当前选中的候选不存在：{cid!r}"})
            elif current.get("candidate_digest") != cand_map.get(cid):
                current_ok = False
                issues.append({"code": "NF-SCS-003", "path": "$.current_selection.candidate_digest", "reason": "当前选中的 candidate_digest 与候选内容不符"})
    else:
        current_ok = False
        issues.append({"code": "NF-SCS-001", "path": "$.selection_status", "reason": "selection_status 必须是 unselected|selected"})
    checks["current_matches_history"] = current_ok
    checks["history_order"] = bool(chain_ok and current_ok and (not hist if status == "unselected" else (len(hist) >= 1 and hist[-1] == current)))

    source_rows: list[dict] = []
    for cand in cands:
        if isinstance(cand, dict) and isinstance(cand.get("id"), str) and isinstance(cand.get("source"), dict):
            sc = _source_check(root, cand["source"])
            source_rows.append({
                "candidate_id": cand["id"],
                "status": sc["status"],
                "declared_digest": sc["declared_digest"],
                "resolved_digest": sc["resolved_digest"],
                "matches": sc["matches"],
            })
    source_mismatch_count = sum(1 for r in source_rows if r["status"] in ("mismatch", "missing_ref"))
    current_id = current.get("candidate_id") if isinstance(current, dict) and isinstance(current.get("candidate_id"), str) else None
    report: dict[str, Any] = {
        "schema": VERIFY_SCHEMA,
        "set_id": doc.get("id") if isinstance(doc.get("id"), str) else "",
        "verified": bool(all(checks.values()) and not issues),
        "issues": issues,
        "checks": checks,
        "candidate_count": len(cands),
        "selection_history_count": len(hist),
        "current_candidate_id": current_id,
        "selection_status": status if status in ("unselected", "selected") else "unselected",
        "source_checks": source_rows,
        "source_mismatch_count": source_mismatch_count,
        "set_digest": doc.get("set_digest") if isinstance(doc.get("set_digest"), str) else "",
    }
    report["verify_digest"] = digest(report)
    return report


def _ensure_valid_set(root: Path, doc: Any) -> dict:
    report = _integrity_report(root, doc)
    if not report["verified"]:
        first = report["issues"][0] if report["issues"] else {"path": "$", "reason": "完整性校验失败"}
        code = "NF-SCS-003"
        _err(code, f"候选集合完整性校验失败（tamper/摘要不符）：{first.get('path')}: {first.get('reason')}", path=first.get("path"), result=report)
    return report


# --------------------------------------------------------------------------- create / add / select

def create_set(root: Path, draft: Any, *, by: Any, at: Any = None) -> dict:
    root = Path(root)
    doc = _build_set_doc(root, draft, by=by, at=at)
    _ensure_valid_set(root, doc)
    target = _store_path(root, doc["id"])
    rel = _store_rel(doc["id"])
    if target.exists():
        existing = _load_set_path(target)
        _ensure_valid_set(root, existing)
        if existing == doc:
            return {"schema": CREATE_SCHEMA, "written": False, "already": True, "path": rel, "set_id": doc["id"], "set_digest": doc["set_digest"], "set": existing}
        _err("NF-SCS-004", f"目标 set 路径已存在不同内容（id 冲突）：{rel}；拒绝覆盖（零写）", path=rel)
    try:
        write_json_atomic(target, doc)
    except AppError as exc:
        _err(exc.code, f"写入候选集合失败（零写）：{exc.message}", path=exc.path, result=exc.result)
    try:
        raw = target.read_bytes()
        back = loads_strict(raw)
    except (OSError, JsonParseError) as exc:
        _err("NF-SCS-003", f"create 写入后读回自检失败：{exc}", path=rel)
    if back != doc or raw != json_bytes(doc, canonical=True):
        _err("NF-SCS-003", f"create 写入后字节/digest 自检不符：{rel}", path=rel)
    return {"schema": CREATE_SCHEMA, "written": True, "already": False, "path": rel, "set_id": doc["id"], "set_digest": doc["set_digest"], "set": doc}


def add_candidates(root: Path, set_id: str, raw: Any) -> dict:
    root = Path(root)
    if not isinstance(set_id, str) or not ID_RE.fullmatch(set_id):
        _err("NF-SCS-002", f"add-candidates 的 set 参数必须是 scs_<16hex> id（写操作不接受外部文件）：{set_id!r}", path="$.set_id")
    doc = _load_set_id(root, set_id)
    _ensure_valid_set(root, doc)
    if isinstance(raw, dict) and set(raw) == {"candidates"}:
        raw = raw["candidates"]
    if isinstance(raw, dict):
        raw = [raw]
    existing_ids = {c["id"] for c in doc["candidates"] if isinstance(c, dict) and isinstance(c.get("id"), str)}
    added = _validate_candidate_list(root, raw, existing_ids)
    all_cands = copy.deepcopy(doc["candidates"]) + added
    if len(all_cands) > 64:
        _err("NF-SCS-002", "追加后候选总数超过 64", path="$.candidates")
    if len(_source_kinds(all_cands)) < 2:  # pragma: no cover - existing valid set already has >=2
        _err("NF-SCS-002", "追加后仍至少需要 2 种不同来源 kind", path="$.candidates")
    old_digest = doc["set_digest"]
    new_doc = copy.deepcopy(doc)
    new_doc["candidates"] = all_cands
    new_doc["set_digest"] = _set_digest(new_doc)
    errs = _schema_errors("set", new_doc)
    if errs:  # pragma: no cover
        _err("NF-SCS-001", f"add-candidates 自检 schema 失败：{_first(errs)}")
    _ensure_valid_set(root, new_doc)
    target = _store_path(root, set_id)
    rel = _store_rel(set_id)
    try:
        write_json_atomic(target, new_doc)
        raw_back = target.read_bytes()
        back = loads_strict(raw_back)
    except (AppError, OSError, JsonParseError) as exc:
        _err("NF-SCS-003", f"add-candidates 写入/读回自检失败：{exc}", path=rel)
    if back != new_doc or raw_back != json_bytes(new_doc, canonical=True):
        _err("NF-SCS-003", f"add-candidates 写入后字节/digest 自检不符：{rel}", path=rel)
    return {
        "schema": ADD_SCHEMA,
        "written": True,
        "added_count": len(added),
        "added_ids": [c["id"] for c in added],
        "set_id": set_id,
        "old_set_digest": old_digest,
        "set_digest": new_doc["set_digest"],
        "selection_status": new_doc["selection_status"],
        "path": rel,
        "set": new_doc,
    }


def select_candidate(
    root: Path,
    set_id: str,
    candidate_id: Any,
    *,
    confirm: Any,
    reason: Any,
    by: Any,
    at: Any = None,
) -> dict:
    root = Path(root)
    # 1) explicit human gate first: missing confirm/reason/by -> exit 1, zero write.
    if confirm is not True:
        _err("NF-SCS-006", "candidate-select 必须显式 --confirm；未写任何文件（selection 零变更）", path="$.confirm")
    if not isinstance(reason, str) or not reason.strip() or len(reason.strip()) > 1000:
        _err("NF-SCS-006", "candidate-select 必须给非空 --reason（<=1000）；未写任何文件", path="$.reason")
    principal = _normalize_human(by, what="by")
    at_text = _at_at(at)
    if not isinstance(candidate_id, str) or not CAND_RE.fullmatch(candidate_id):
        _err("NF-SCS-002", f"--candidate 非法：{candidate_id!r}；需 sc_<字母数字...>", path="$.candidate_id")
    if not isinstance(set_id, str) or not ID_RE.fullmatch(set_id):
        _err("NF-SCS-002", f"set 参数必须是 scs_<16hex> id：{set_id!r}", path="$.set_id")
    # 2) load + verify (tamper -> 003, zero write)
    doc = _load_set_id(root, set_id)
    _ensure_valid_set(root, doc)
    cands = doc["candidates"]
    cand = next((c for c in cands if c.get("id") == candidate_id), None)
    if cand is None:
        _err("NF-SCS-005", f"candidate_id 不存在于候选集合 {set_id}：{candidate_id}（可选：{', '.join(c['id'] for c in cands)}）；零写", path="$.candidate_id")
    current = doc["current_selection"]
    rel = _store_rel(set_id)
    target = _store_path(root, set_id)
    if isinstance(current, dict) and current.get("candidate_id") == candidate_id:
        return {
            "schema": SELECT_SCHEMA,
            "written": False,
            "changed": False,
            "already": True,
            "set_id": set_id,
            "candidate_id": candidate_id,
            "candidate_label": cand["label"],
            "previous": current.get("previous"),
            "selection": current,
            "current_selection": current,
            "history_count": len(doc["history"]),
            "candidates_count": len(cands),
            "other_candidates_count": len(cands) - 1,
            "selection_status": "selected",
            "set_digest": doc["set_digest"],
            "path": rel,
            "set": doc,
        }
    prev_digest = current.get("selection_digest") if isinstance(current, dict) else None
    record: dict[str, Any] = {
        "candidate_id": candidate_id,
        "candidate_digest": _canonical(cand, "NF-SCS-001", "候选"),
        "by": principal,
        "at": at_text,
        "reason": reason.strip(),
        "previous": prev_digest,
    }
    record["selection_digest"] = _selection_digest(record)
    new_doc = copy.deepcopy(doc)
    new_doc["history"] = copy.deepcopy(doc["history"]) + [record]
    new_doc["current_selection"] = record
    new_doc["selection_status"] = "selected"
    new_doc["set_digest"] = _set_digest(new_doc)
    errs = _schema_errors("set", new_doc)
    if errs:  # pragma: no cover
        _err("NF-SCS-001", f"candidate-select 自检 schema 失败：{_first(errs)}")
    _ensure_valid_set(root, new_doc)
    try:
        write_json_atomic(target, new_doc)
        raw_back = target.read_bytes()
        back = loads_strict(raw_back)
    except (AppError, OSError, JsonParseError) as exc:
        _err("NF-SCS-003", f"candidate-select 写入/读回自检失败：{exc}", path=rel)
    if back != new_doc or raw_back != json_bytes(new_doc, canonical=True):
        _err("NF-SCS-003", f"candidate-select 写入后字节/digest 自检不符：{rel}", path=rel)
    return {
        "schema": SELECT_SCHEMA,
        "written": True,
        "changed": True,
        "already": False,
        "set_id": set_id,
        "candidate_id": candidate_id,
        "candidate_label": cand["label"],
        "previous": prev_digest,
        "selection": record,
        "current_selection": record,
        "history_count": len(new_doc["history"]),
        "candidates_count": len(cands),
        "other_candidates_count": len(cands) - 1,
        "selection_status": "selected",
        "set_digest": new_doc["set_digest"],
        "path": rel,
        "set": new_doc,
    }


# --------------------------------------------------------------------------- read-only derived views

def _line_diff(left: str | None, right: str | None) -> list[dict]:
    a = (left or "").splitlines()
    b = (right or "").splitlines()
    if left is None and right is None:
        return []
    matcher = difflib.SequenceMatcher(None, a, b, autojunk=False)
    out: list[dict] = []
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        out.append({"op": tag, "old_lines": a[i1:i2], "new_lines": b[j1:j2]})
    return out


def compare_set_doc(root: Path, doc: Any) -> dict:
    """只读：同一维度 columns + 逐对 old/new 差异；no_scores=true，auto_select=false；不写任何文件。"""
    _ensure_valid_set(root, doc)
    cands = doc["candidates"]
    current = doc["current_selection"]
    selected_id = current.get("candidate_id") if isinstance(current, dict) else None
    columns: list[dict] = []
    for cand in cands:
        value = cand["value"]
        text = value.get("text") if isinstance(value.get("text"), str) else None
        checks = cand.get("checks") or []
        passed = sum(1 for c in checks if isinstance(c, dict) and c.get("passed") is True)
        columns.append({
            "id": cand["id"],
            "label": cand["label"],
            "selected": cand["id"] == selected_id,
            "candidate_digest": _canonical(cand, "NF-SCS-001", "候选"),
            "value_digest": _canonical(value, "NF-SCS-001", "候选 value"),
            "source": copy.deepcopy(cand["source"]),
            "source_check": _source_check(root, cand["source"]),
            "summary": cand["summary"],
            "text": text,
            "length": len(text) if text is not None else None,
            "word_count": len(text.split()) if text is not None else None,
            "value": copy.deepcopy(value),
            "notes": list(cand.get("notes") or []),
            "checks": copy.deepcopy(checks),
            "checks_summary": {"total": len(checks), "passed": passed, "failed": len(checks) - passed},
        })

    def dim(col: dict, name: str) -> Any:
        return col[name]

    agreement = [name for name in DIMENSIONS if all(dim(c, name) == dim(columns[0], name) for c in columns[1:])]
    pairs: list[dict] = []
    for i in range(len(columns)):
        for j in range(i + 1, len(columns)):
            left, right = columns[i], columns[j]
            fields = [{"path": name, "old": dim(left, name), "new": dim(right, name)} for name in DIMENSIONS if dim(left, name) != dim(right, name)]
            pairs.append({
                "left": left["id"],
                "right": right["id"],
                "field_count": len(fields),
                "fields": fields,
                "text_diff": _line_diff(left["text"], right["text"]),
            })
    result: dict[str, Any] = {
        "schema": COMPARISON_SCHEMA,
        "set_id": doc["id"],
        "set_digest": doc["set_digest"],
        "slot": copy.deepcopy(doc["slot"]),
        "candidate_count": len(columns),
        "selection_status": doc["selection_status"],
        "state": "selected" if current is not None else "tie",
        "selected_candidate_id": selected_id,
        "no_scores": True,
        "auto_select": False,
        "dimensions": list(DIMENSIONS),
        "columns": columns,
        "differences": pairs,
        "agreement_fields": agreement,
    }
    result["comparison_digest"] = digest(result)
    errs = _schema_errors("comparison", result)
    if errs:  # pragma: no cover
        _err("NF-SCS-001", f"comparison 自检 schema 失败：{_first(errs)}")
    return result


def show_set_doc(root: Path, doc: Any) -> dict:
    _ensure_valid_set(root, doc)
    comparison = compare_set_doc(root, doc)
    result: dict[str, Any] = {
        "schema": SHOW_SCHEMA,
        "set_id": doc["id"],
        "set_digest": doc["set_digest"],
        "set": copy.deepcopy(doc),
        "comparison": comparison,
    }
    result["show_digest"] = digest(result)
    errs = _schema_errors("show", result)
    if errs:  # pragma: no cover
        _err("NF-SCS-001", f"show 自检 schema 失败：{_first(errs)}")
    return result


def history_set_doc(root: Path, doc: Any) -> dict:
    _ensure_valid_set(root, doc)
    cands = doc["candidates"]
    labels = {c["id"]: c["label"] for c in cands if isinstance(c, dict) and isinstance(c.get("id"), str)}
    hist = doc["history"]
    current = doc["current_selection"]
    current_digest = current.get("selection_digest") if isinstance(current, dict) else None
    entries: list[dict] = []
    for i, rec in enumerate(hist):
        nxt = hist[i + 1]["selection_digest"] if i + 1 < len(hist) and isinstance(hist[i + 1], dict) else None
        cid = rec.get("candidate_id")
        entries.append({
            "sequence": i + 1,
            "selection_digest": rec["selection_digest"],
            "candidate_id": cid,
            "candidate_label": labels.get(cid, ""),
            "candidate_present": cid in labels,
            "is_current": rec.get("selection_digest") == current_digest,
            "superseded_by": nxt,
        })
    result: dict[str, Any] = {
        "schema": HISTORY_SCHEMA,
        "set_id": doc["id"],
        "set_digest": doc["set_digest"],
        "selection_status": doc["selection_status"],
        "candidate_count": len(cands),
        "current_selection_id": current.get("candidate_id") if isinstance(current, dict) else None,
        "current_selection": copy.deepcopy(current),
        "history": copy.deepcopy(hist),
        "entries": entries,
    }
    result["history_digest"] = digest(result)
    errs = _schema_errors("history", result)
    if errs:  # pragma: no cover
        _err("NF-SCS-001", f"history 自检 schema 失败：{_first(errs)}")
    return result


def verify_set_doc(root: Path, doc: Any) -> dict:
    report = _ensure_valid_set(root, doc)
    errs = _schema_errors("verify", report)
    if errs:  # pragma: no cover
        _err("NF-SCS-001", f"verify 自检 schema 失败：{_first(errs)}")
    return report


def list_sets(root: Path) -> dict:
    rootp = Path(root)
    base = rootp / SETS_DIR
    records: list[dict] = []
    invalid: list[dict] = []
    if base.is_dir():
        for path in sorted(base.glob("*.json"), key=lambda p: p.name):
            rel = f"{SETS_DIR}/{path.name}"
            try:
                raw = path.read_bytes()
                doc = loads_strict(raw)
            except (OSError, JsonParseError) as exc:
                invalid.append({"path": rel, "code": "NF-SCS-003", "reason": f"坏 JSON/不可读：{exc}"})
                continue
            report = _integrity_report(rootp, doc)
            if not report["verified"]:
                first = report["issues"][0] if report["issues"] else {"path": "$", "reason": "完整性校验失败"}
                invalid.append({"path": rel, "code": "NF-SCS-003", "reason": f"{first.get('path')}: {first.get('reason')}"})
                continue
            if path.stem != doc["id"]:
                invalid.append({"path": rel, "code": "NF-SCS-003", "reason": f"文件名 {path.stem} 与 set.id {doc['id']} 不一致"})
                continue
            current = doc["current_selection"]
            records.append({
                "set_id": doc["id"],
                "path": rel,
                "set_digest": doc["set_digest"],
                "candidate_count": len(doc["candidates"]),
                "source_kinds": _source_kinds(doc["candidates"]),
                "selection_status": doc["selection_status"],
                "current_candidate_id": current.get("candidate_id") if isinstance(current, dict) else None,
                "history_count": len(doc["history"]),
                "created": doc["created"],
                "by": copy.deepcopy(doc["by"]),
                "valid": True,
            })
    result: dict[str, Any] = {
        "schema": LIST_SCHEMA,
        "root": str(rootp),
        "count": len(records),
        "invalid_count": len(invalid),
        "records": records,
        "invalid": invalid,
    }
    result["list_digest"] = digest(result)
    errs = _schema_errors("list", result)
    if errs:  # pragma: no cover
        _err("NF-SCS-001", f"list 自检 schema 失败：{_first(errs)}")
    return result
