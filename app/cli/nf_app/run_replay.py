"""V7-19 运行重放（改一处再跑）nf-run-replay/1 纯 Python 引擎。

设计事实（如实）：
- 源 run 取自真实 nf-run/1 目录形态：run.json + 关联 plan.json（nf-assembly-plan/2）+
  重建输入（inputs.json 或 rebuild-source/inputs.json）+ result.md/artifacts/provenance。
- 重放只允许 exactly-one change（slot 或 param path）；old 必须与源当前值严格一致。
- child run 写在 <root>/replayed-runs/<child_run_id>/，记录 parent_run_id/parent_digest/change/replay_id；
  步骤 artifact 复用 V7-14 debug_session.artifact_for / step_inputs_digest / step_produces 同一公式；
  slot 变化只注入消费该槽的步骤 effective inputs_digest（resolved slot values），其余步骤 artifact 不变。
- result.md 的 child 派生：slot change 对源 result 的 old→new 做确定性文本替换（occurrences 如实记录）；
  param change 不改文件内容渲染（结果文本不变，步骤 artifact 变化）。不调用 Rust 引擎/外部进程/LLM。
- 原 runs/<...> 目录只读；唯一写面：run-replays/、replayed-runs/、run-promotions/、official-runs/。
- tamper（记录/child 摘要不符）→ NF-RRP-003；源 run 相对 parent.digest 变化（stale）→ NF-RRP-004。
"""
from __future__ import annotations

import copy
import os
import re
import shutil
import tempfile
from datetime import datetime, timezone
from difflib import SequenceMatcher
from functools import lru_cache
from pathlib import Path
from typing import Any

from . import debug_session as dbg
from .canonical import CanonicalError, JsonParseError, canonical_bytes, digest, loads_strict, sha256_hex
from .errors import AppError
from .io_utils import write_bytes_atomic
from .paths import schema_dir

REPLAY_SCHEMA = "nf-run-replay/1"
PROMOTION_SCHEMA = "nf-run-promotion/1"
CHILD_SCHEMA = "nf-run-replay-child/1"
OFFICIAL_SCHEMA = "nf-official-run/1"
DIFF_SCHEMA = "nf-run-replay-diff/1"
VERIFY_SCHEMA = "nf-run-replay-verify/1"
LIST_SCHEMA = "nf-run-replay-list/1"
SHOW_SCHEMA = "nf-run-replay-show/1"
OP_SCHEMA = "nf-run-replay-operation/1"

REPLAYS_DIR = "run-replays"
CHILDREN_DIR = "replayed-runs"
PROMOTIONS_DIR = "run-promotions"
OFFICIALS_DIR = "official-runs"

REPLAY_ID_RE = re.compile(r"^rrp_[0-9a-f]{16}$")
CHILD_ID_RE = re.compile(r"^rr_[0-9a-f]{16}$")
PROMO_ID_RE = re.compile(r"^rpm_[0-9a-f]{16}$")
HEX64_RE = re.compile(r"^[0-9a-f]{64}$")
SCOPE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,119}$")
MACHINE_RE = re.compile(
    r"(^|[^a-z0-9])(ai|a\.i\.|bot|model|gpt|llm|agent|machine|auto|system|robot|assistant|claude|deepseek)([^a-z0-9]|$)"
)
SLOT_PATH_RE = re.compile(r"^\$\.slot_values\.([A-Za-z0-9_-]+)$")
PARAM_PATH_RE = re.compile(r"^\$\.steps\[(\d+)\]\.params((?:\.[A-Za-z0-9_-]+|\[\d+\])+)$")
SEG_RE = re.compile(r"\.([A-Za-z0-9_-]+)|\[(\d+)\]")
MAX_BY = 120
MAX_REASON = 500

_FIX = {
    "NF-RRP-001": "按 app/schema/run-replay/*.schema.json 与 nf run-replay --help 修复输入（change 仅 {kind,path,old,new}，JSON 禁浮点；未写任何文件）",
    "NF-RRP-002": "重放只允许 exactly-one change：kind=slot 时 path 须 $.slot_values.<plan.slots 中的槽>，old 须严格等于源当前值、new 须不同；kind=param 时 path 须 $.steps[i].params.<key> 且 old 等于当前值；源 run 须 completed 且步骤可由同源确定性投影执行（未写任何文件）",
    "NF-RRP-003": "重放记录/child bundle/步骤 artifact/摘要被改或源 run 内部不自洽（run.plan_digest、plan.digest、artifact_for、provenance、result 摘要）；tamper 拒绝且零写、不自动修复",
    "NF-RRP-004": "源 run 相对重放时的 parent.digest 已变化（stale），或当前 official 指针指向的 run 已变化；不得 promote，先用当前源重新 replay；未写任何文件",
    "NF-RRP-005": "目标不存在：run/replay id/promotion id/official 指针或相关文件不存在或 id 非法；检查 --root 与 nf run-replay list（未写任何文件）",
    "NF-RRP-006": "promote 必须显式 --confirm + 具名人类 --by <人>（或 --by-json {id,kind:'human',name}）+ 非空 --reason；机器/模型/自动身份拒绝（未写任何文件）",
    "NF-RRP-007": "id 冲突：同 replay id 已存在但内容不同，或 child 目录已存在但摘要不同，或 --run 匹配到多个 run；拒绝覆盖、零写",
    "NF-RRP-008": "路径越界/不安全：--run 或记录中的 path 必须是 <root>/runs/ 或 <root>/replayed-runs/ 内的真实目录（禁 .. / 绝对外部路径 / symlink）；未写任何文件",
}


def _err(code: str, message: str, *, path: str | None = None, result: Any = None, fix: str | None = None) -> None:
    raise AppError(code, message=message, fix=fix or _FIX.get(code, "按 nf run-replay --help 使用（未写任何文件）"), path=path, result=result)


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _at_at(at: Any) -> str:
    if at is None:
        return _now()
    if not isinstance(at, str) or not at.strip() or len(at.strip()) > 64:
        _err("NF-RRP-001", "--at 必须是非空字符串（<=64，如 2026-12-19T01:40:00Z）", path="$.at")
    return at.strip()


def _canon(value: Any, what: str) -> bytes:
    try:
        return canonical_bytes(value)
    except CanonicalError as exc:
        _err("NF-RRP-001", "%s 不能 canonical 化（禁浮点/非字符串键/过深）: %s" % (what, exc), path="$")
    raise AssertionError("unreachable")


def _same(a: Any, b: Any) -> bool:
    return _canon(a, "old/new") == _canon(b, "old/new")


def _normalize_human(raw: Any, *, what: str = "by") -> dict:
    if isinstance(raw, str):
        text = raw.strip()
        if not text or len(text) > MAX_BY:
            _err("NF-RRP-006", "%s 必须是非空具名人类标识（<=120），缺/空/类型错拒绝" % what, path="$.by")
        if MACHINE_RE.search(text.lower()):
            _err("NF-RRP-006", "%s=%r 看起来是机器/模型/自动身份；promote 只接受具名人类 principal" % (what, text), path="$.by")
        return {"id": text, "kind": "human", "name": text}
    if isinstance(raw, dict):
        allowed = {"id", "kind", "name", "role"}
        extra = set(raw) - allowed
        if extra:
            _err("NF-RRP-006", "%s 含未知字段：%s；只允许 id/kind/name/role" % (what, sorted(extra)), path="$.by")
        if raw.get("kind") != "human":
            _err("NF-RRP-006", "%s.kind 必须是 human（实际 %r）；机器/模型/自动身份拒绝" % (what, raw.get("kind")), path="$.by.kind")
        ident = raw.get("id")
        name = raw.get("name", ident)
        if not isinstance(ident, str) or not ident.strip() or len(ident) > MAX_BY:
            _err("NF-RRP-006", "%s.id 必须是非空具名人类标识（<=120）" % what, path="$.by.id")
        if not isinstance(name, str) or not name.strip() or len(name) > MAX_BY:
            _err("NF-RRP-006", "%s.name 必须是非空字符串（<=120）" % what, path="$.by.name")
        ident = ident.strip()
        name = name.strip()
        if MACHINE_RE.search((ident + " " + name).lower()):
            _err("NF-RRP-006", "%s 持有机器/模型/自动身份特征；只接受具名人类 principal" % what, path="$.by")
        out: dict[str, Any] = {"id": ident, "kind": "human", "name": name}
        role = raw.get("role")
        if role is not None:
            if not isinstance(role, str) or not role.strip() or len(role) > 80:
                _err("NF-RRP-006", "%s.role 必须是非空字符串（<=80）" % what, path="$.by.role")
            out["role"] = role.strip()
        return out
    _err("NF-RRP-006", "%s 缺失或类型非法（需具名人类字符串或 {id,kind:'human',name} 对象）" % what, path="$.by")
    raise AssertionError("unreachable")


def _clean_reason(reason: Any) -> str:
    if not isinstance(reason, str) or not reason.strip():
        _err("NF-RRP-006", "缺少显式 --reason（必须是非空说明）", path="$.reason")
    text = reason.strip()
    if len(text) > MAX_REASON:
        _err("NF-RRP-001", "--reason 过长（>%d 字符）" % MAX_REASON, path="$.reason")
    return text


def _clean_by(by: Any) -> str:
    if by is None:
        return "user"
    if not isinstance(by, str) or not by.strip() or len(by.strip()) > MAX_BY:
        _err("NF-RRP-001", "replay --by 必须是非空字符串（<=120）", path="$.by")
    return by.strip()


# --------------------------------------------------------------------------- schema helpers

@lru_cache(maxsize=16)
def _validator(name: str):
    from jsonschema import Draft202012Validator  # noqa: PLC0415
    p = schema_dir() / "run-replay" / ("nf-run-replay-" + name + ".schema.json" if name not in ("replay", "promotion") else ("nf-run-" + ("replay" if name == "replay" else "promotion") + ".schema.json"))
    return Draft202012Validator(loads_strict(p.read_bytes()))


def _ptr(parts: Any) -> str:
    out = ""
    for part in parts:
        out += "[%d]" % part if isinstance(part, int) else "/" + str(part)
    return "$" + out


def schema_errors(name: str, doc: Any) -> list[dict]:
    out = []
    for err in _validator(name).iter_errors(doc):
        out.append({"path": _ptr(list(err.absolute_path)), "message": err.message})
    out.sort(key=lambda e: (e["path"], e["message"]))
    return out


def _schema_check(name: str, doc: Any, what: str) -> None:
    errs = schema_errors(name, doc)
    if errs:
        _err("NF-RRP-003", "%s 未过 closed schema：%s @ %s" % (what, errs[0]["message"], errs[0]["path"]), path=errs[0]["path"])


# --------------------------------------------------------------------------- disk / bundle helpers

def _read_doc(path: Path, *, missing_code: str = "NF-RRP-005", bad_code: str = "NF-RRP-003", what: str = "文件") -> Any:
    try:
        data = path.read_bytes()
    except OSError as exc:
        _err(missing_code, "%s 不存在或不可读：%s（%s）" % (what, path, exc), path=str(path))
    if data.startswith(b"\xef\xbb\xbf"):
        _err(bad_code, "%s 含 UTF-8 BOM，拒绝：%s" % (what, path), path=str(path))
    try:
        return loads_strict(data)
    except JsonParseError as exc:
        _err(bad_code, "%s 不是合法严格 JSON（禁浮点/重复键）：%s：%s" % (what, path, exc), path=str(path))
    raise AssertionError("unreachable")


def _bundle_digest(directory: Path) -> tuple[str, dict[str, str]]:
    files: dict[str, str] = {}
    if not directory.is_dir():
        _err("NF-RRP-005", "目录不存在：%s" % directory, path=str(directory))
    for p in sorted(directory.rglob("*"), key=lambda x: x.relative_to(directory).as_posix()):
        if p.is_symlink():
            _err("NF-RRP-008", "目录含 symlink，拒绝（不安全）：%s" % p, path=str(p))
        if p.is_file():
            files[p.relative_to(directory).as_posix()] = sha256_hex(p.read_bytes())
    return digest({"files": files}), files


def _is_under(path: Path, base: Path) -> bool:
    try:
        path.resolve().relative_to(base.resolve())
        return True
    except ValueError:
        return False


def _rel_to_root(root: Path, target: Path) -> str:
    try:
        return target.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        _err("NF-RRP-008", "路径不在 --root 下：%s" % target, path=str(target))
    raise AssertionError("unreachable")


# --------------------------------------------------------------------------- source run discovery / inspection

def _find_run(root: Path, run_arg: Any) -> Path:
    if not isinstance(run_arg, str) or not run_arg.strip():
        _err("NF-RRP-001", "replay 需要 --run <run_id|runs/... 路径>", path="$.run")
    raw = run_arg.strip()
    runs_base = (root / "runs").resolve()
    if ("/" in raw or "\\" in raw or raw.endswith(".json") or Path(raw).is_absolute()):
        cand = Path(raw)
        if not cand.is_absolute():
            cand = root / raw
        cand = cand.resolve()
        if cand.is_file():
            cand = cand.parent
        if not _is_under(cand, runs_base):
            _err("NF-RRP-008", "--run 路径必须位于 %s 内：%s" % (runs_base, raw), path="$.run")
        if not (cand / "run.json").is_file():
            _err("NF-RRP-005", "run 目录缺 run.json：%s" % cand, path="$.run")
        return cand
    matches: list[Path] = []
    if runs_base.is_dir():
        for rj in sorted(runs_base.rglob("run.json")):
            d = rj.parent
            hit = d.name == raw
            if not hit:
                try:
                    doc = loads_strict(rj.read_bytes())
                except Exception:  # noqa: BLE001 - 坏文件由后续检查报出
                    doc = None
                if isinstance(doc, dict) and doc.get("run_id") == raw:
                    hit = True
            if hit:
                matches.append(d)
    uniq = sorted(set(m.resolve() for m in matches))
    if not uniq:
        _err("NF-RRP-005", "找不到 run %r（在 %s 下按目录名或 run.json.run_id 查找）" % (raw, runs_base), path="$.run")
    if len(uniq) > 1:
        _err("NF-RRP-007", "run %r 匹配到多个目录：%s；请改用显式 runs/... 路径" % (raw, [str(x) for x in uniq]), path="$.run")
    return uniq[0]


def _inputs_path(run_dir: Path) -> Path:
    a = run_dir / "inputs.json"
    b = run_dir / "rebuild-source" / "inputs.json"
    if a.is_file():
        return a
    if b.is_file():
        return b
    _err("NF-RRP-002", "源 run 缺槽位输入（inputs.json 或 rebuild-source/inputs.json）：%s；无法重放" % run_dir, path="$.inputs")
    raise AssertionError("unreachable")


def _inspect_parent(root: Path, run_dir: Path) -> dict:
    run_dir = run_dir.resolve()
    run = _read_doc(run_dir / "run.json", missing_code="NF-RRP-005", bad_code="NF-RRP-003", what="源 run.json")
    if not isinstance(run, dict) or run.get("schema") != "nf-run/1":
        _err("NF-RRP-002", "源 run.json 不是 nf-run/1：%s" % run_dir, path="$.run.schema")
    if run.get("status") != "completed":
        _err("NF-RRP-002", "源 run 须 status=completed 才能重放（实际 %r）：%s" % (run.get("status"), run_dir), path="$.run.status")
    run_id = run.get("run_id")
    if not isinstance(run_id, str) or not run_id:
        _err("NF-RRP-002", "源 run.json 缺 run_id", path="$.run.run_id")
    plan_digest = run.get("plan_digest")
    if not isinstance(plan_digest, str) or not HEX64_RE.match(plan_digest):
        _err("NF-RRP-003", "源 run.json 的 plan_digest 非法", path="$.run.plan_digest")
    plan_path = run_dir / "plan.json"
    if not plan_path.is_file():
        _err("NF-RRP-002", "源 run 缺关联 plan.json：%s" % run_dir, path="$.plan")
    plan = _read_doc(plan_path, missing_code="NF-RRP-002", bad_code="NF-RRP-003", what="源 plan.json")
    if not isinstance(plan, dict) or plan.get("schema") != "nf-assembly-plan/2":
        _err("NF-RRP-002", "源 plan.json 不是 nf-assembly-plan/2", path="$.plan.schema")
    if digest(plan) != plan_digest:
        _err("NF-RRP-003", "源 run.plan_digest 与 plan.json 重算不符（tamper）；源=%s 重算=%s" % (plan_digest, digest(plan)), path="$.run.plan_digest")
    if plan.get("digest") != digest({k: v for k, v in plan.items() if k != "digest"}):
        _err("NF-RRP-003", "源 plan.digest 不能复算（tamper）", path="$.plan.digest")
    issues = dbg._plan_semantic_issues(plan)  # same V7-14/Rust plan shape contract
    if issues:
        _err("NF-RRP-002", "源 plan 不能由同源确定性步骤执行：%s @ %s" % (issues[0]["reason"], issues[0]["path"]), path=issues[0]["path"])
    steps = run.get("steps")
    if not isinstance(steps, list) or not steps:
        _err("NF-RRP-002", "源 run.json 缺步骤记录", path="$.run.steps")
    plan_steps = plan.get("steps") or []
    by_id = {str(s.get("id")): s for s in plan_steps if isinstance(s, dict)}
    artifacts: dict[str, dict] = {}
    if len(by_id) != len(plan_steps):
        _err("NF-RRP-002", "源 plan 有重复/非法 step id", path="$.plan.steps")
    for i, row in enumerate(steps):
        if not isinstance(row, dict):
            _err("NF-RRP-003", "源 run.json steps[%d] 不是对象" % i, path="$.run.steps[%d]" % i)
        sid = str(row.get("id"))
        pstep = by_id.get(sid)
        if pstep is None:
            _err("NF-RRP-003", "源 run.json 步骤 %s 不在 plan.steps" % sid, path="$.run.steps[%d]" % i)
        if row.get("status") != "done":
            _err("NF-RRP-002", "源 run 步骤 %s 非 done（status=%r）；只重放 completed run 的 done 步骤" % (sid, row.get("status")), path="$.run.steps[%d]" % i)
        art_rel = row.get("artifact")
        if not isinstance(art_rel, str) or art_rel != "%s/artifact.json" % sid:
            _err("NF-RRP-003", "源 run.json 步骤 %s 的 artifact 路径非法：%r" % (sid, art_rel), path="$.run.steps[%d].artifact" % i)
        art_path = run_dir / art_rel
        art = _read_doc(art_path, missing_code="NF-RRP-003", bad_code="NF-RRP-003", what="步骤 artifact %s" % art_rel)
        if digest(art) != row.get("artifact_digest"):
            _err("NF-RRP-003", "步骤 %s artifact 文件摘要与 run.json.artifact_digest 不符（tamper）" % sid, path="$.run.steps[%d].artifact_digest" % i)
        expect = dbg.artifact_for(plan_digest, pstep)
        if not _same(art, expect):
            _err("NF-RRP-003", "步骤 %s artifact 与 V7-14/Rust artifact_for 公式重算不符（tamper/不一致）" % sid, path="$.run.steps[%d]" % i)
        if row.get("inputs_digest") != art.get("inputs_digest"):
            _err("NF-RRP-003", "步骤 %s run.json.inputs_digest 与 artifact 不符（tamper）" % sid, path="$.run.steps[%d].inputs_digest" % i)
        artifacts[sid] = art
    if len(artifacts) != len(plan_steps):
        _err("NF-RRP-003", "源 run.json 步骤集合与 plan.steps 不一致（tamper）", path="$.run.steps")
    inputs_file = _inputs_path(run_dir)
    inputs = _read_doc(inputs_file, missing_code="NF-RRP-002", bad_code="NF-RRP-003", what="槽位输入 inputs.json")
    if not isinstance(inputs, dict):
        _err("NF-RRP-002", "槽位输入必须是 {slot: value} 对象", path="$.inputs")
    slots = plan.get("slots") or []
    if set(inputs.keys()) != set(slots):
        missing = sorted(set(slots) - set(inputs))
        extra = sorted(set(inputs) - set(slots))
        _err("NF-RRP-002", "源槽位输入与 plan.slots 不一致：missing=%s extra=%s；无法重放" % (missing, extra), path="$.inputs")
    for k, v in inputs.items():
        if not isinstance(v, str):
            _err("NF-RRP-002", "槽位输入 %s 必须是字符串（本版确定性投影）" % k, path="$.inputs.%s" % k)
    result_path = run_dir / "result.md"
    if not result_path.is_file():
        _err("NF-RRP-003", "源 run 缺 result.md（completed run 的输出）", path="$.result")
    result_bytes = result_path.read_bytes()
    result_sha = sha256_hex(result_bytes)
    try:
        result_text = result_bytes.decode("utf-8")
    except UnicodeDecodeError as exc:
        _err("NF-RRP-003", "源 result.md 不是 UTF-8：%s" % exc, path="$.result")
    prov_path = run_dir / "provenance.json"
    if prov_path.is_file():
        prov = _read_doc(prov_path, missing_code="NF-RRP-003", bad_code="NF-RRP-003", what="provenance.json")
        if not isinstance(prov, dict) or prov.get("artifact") != "result.md":
            _err("NF-RRP-003", "源 provenance.json 的 artifact 不是 result.md", path="$.provenance.artifact")
        if prov.get("artifact_digest") != result_sha:
            _err("NF-RRP-003", "源 provenance.artifact_digest 与 result.md 实际 sha256 不符（tamper）", path="$.provenance.artifact_digest")
        for k in ("provenance_digest", "prov_digest"):
            if k in prov and prov[k] != digest({kk: vv for kk, vv in prov.items() if kk != k}):
                _err("NF-RRP-003", "源 provenance.%s 不能复算（tamper）" % k, path="$.provenance.%s" % k)
    outputs_digest = digest({"result": result_sha, "steps": {sid: digest(artifacts[sid]) for sid in artifacts}})
    bundle_digest, bundle_files = _bundle_digest(run_dir)
    return {
        "dir": run_dir,
        "path": _rel_to_root(root, run_dir),
        "run": run,
        "run_id": run_id,
        "plan": plan,
        "inputs": inputs,
        "inputs_path": _rel_to_root(root, inputs_file),
        "result_bytes": result_bytes,
        "result_text": result_text,
        "result_sha": result_sha,
        "artifacts": artifacts,
        "outputs_digest": outputs_digest,
        "bundle_digest": bundle_digest,
        "bundle_files": bundle_files,
        "order_id": ((run.get("order_ref") or {}).get("order_id") if isinstance(run.get("order_ref"), dict) else None),
    }


# --------------------------------------------------------------------------- change gate

def _parse_param_path(path: str) -> tuple[int, list[tuple[str, Any]]]:
    m = PARAM_PATH_RE.match(path)
    if not m:
        _err("NF-RRP-002", "param change path 非法（须 $.steps[<idx>].params.<key>...）：%r" % path, path="$.change.path")
    idx = int(m.group(1))
    segs: list[tuple[str, Any]] = []
    for sm in SEG_RE.finditer(m.group(2)):
        if sm.group(1) is not None:
            segs.append(("key", sm.group(1)))
        else:
            segs.append(("index", int(sm.group(2))))
    if not segs:
        _err("NF-RRP-002", "param change path 必须指向 params 内的一个具体字段：%r" % path, path="$.change.path")
    return idx, segs


def _get_path(obj: Any, segs: list[tuple[str, Any]]) -> tuple[bool, Any]:
    cur = obj
    for typ, key in segs:
        if typ == "key":
            if not isinstance(cur, dict) or key not in cur:
                return False, None
            cur = cur[key]
        else:
            if not isinstance(cur, list) or key < 0 or key >= len(cur):
                return False, None
            cur = cur[key]
    return True, cur


def _set_path(obj: Any, segs: list[tuple[str, Any]], value: Any) -> None:
    cur = obj
    for n, (typ, key) in enumerate(segs):
        last = n == len(segs) - 1
        if typ == "key":
            if last:
                cur[key] = value
            else:
                cur = cur[key]
        else:
            if last:
                cur[key] = value
            else:
                cur = cur[key]


def validate_change(change: Any, plan: dict, inputs: dict) -> dict:
    if not isinstance(change, dict):
        _err("NF-RRP-002", "change 必须是对象 {kind,path,old,new}（只允许一个 change）", path="$.change")
    extra = set(change) - {"kind", "path", "old", "new"}
    if extra:
        code = "NF-RRP-002"
        _err(code, "只允许一个 change {kind,path,old,new}；多余字段/多 change（如 changes）一律拒绝：%s" % sorted(extra), path="$.change")
    missing = [k for k in ("kind", "path", "old", "new") if k not in change]
    if missing:
        _err("NF-RRP-002", "change 缺字段：%s；需要 kind/path/old/new" % missing, path="$.change")
    kind = change["kind"]
    path = change["path"]
    old = change["old"]
    new = change["new"]
    if kind not in ("slot", "param"):
        _err("NF-RRP-002", "change.kind 必须是 slot|param（收到 %r）" % kind, path="$.change.kind")
    if not isinstance(path, str) or not path:
        _err("NF-RRP-002", "change.path 必须是非空字符串", path="$.change.path")
    _canon(old, "change.old")
    _canon(new, "change.new")
    if _same(old, new):
        _err("NF-RRP-002", "change 是 no-op（old 与 new 相同）；重放必须真的改一处", path="$.change.new")
    if kind == "slot":
        m = SLOT_PATH_RE.match(path)
        if not m:
            _err("NF-RRP-002", "slot change path 须是 $.slot_values.<槽名>（收到 %r）" % path, path="$.change.path")
        slot = m.group(1)
        if slot not in (plan.get("slots") or []):
            _err("NF-RRP-002", "未知槽 %r（plan.slots：%s）" % (slot, plan.get("slots")), path="$.change.path")
        if slot not in inputs:
            _err("NF-RRP-002", "源 run 的槽位输入缺 %r，无法验证 old" % slot, path="$.change.path")
        if not isinstance(old, str) or not isinstance(new, str):
            _err("NF-RRP-002", "slot change 的 old/new 必须是字符串", path="$.change")
        if old == "":
            _err("NF-RRP-002", "slot change 的 old 不能是空串（无法做确定性替换/校验）", path="$.change.old")
        if new == "":
            _err("NF-RRP-002", "slot change 的 new 不能是空串", path="$.change.new")
        if old != inputs[slot]:
            _err("NF-RRP-002", "change.old 与源当前槽值不一致（slot=%s）：old=%r 源当前=%r；拒绝重放" % (slot, old, inputs[slot]), path="$.change.old")
    else:
        idx, segs = _parse_param_path(path)
        psteps = plan.get("steps") or []
        if idx < 0 or idx >= len(psteps):
            _err("NF-RRP-002", "param change 的步骤索引越界：%d（steps=%d）" % (idx, len(psteps)), path="$.change.path")
        params = psteps[idx].get("params")
        if not isinstance(params, dict):
            _err("NF-RRP-002", "步骤 %d 没有 params 对象，不能 param change" % idx, path="$.change.path")
        found, actual = _get_path(params, segs)
        if not found:
            _err("NF-RRP-002", "param change path 在源 plan 中不存在：%s" % path, path="$.change.path")
        if not _same(old, actual):
            _err("NF-RRP-002", "change.old 与源当前参数值不一致（path=%s）：old=%s 源当前=%s" % (path, canonical_bytes(old).decode(), canonical_bytes(actual).decode()), path="$.change.old")
    return {"kind": kind, "path": path, "old": copy.deepcopy(old), "new": copy.deepcopy(new)}


# --------------------------------------------------------------------------- deterministic child projection

def _apply_change(plan: dict, inputs: dict, change: dict) -> tuple[dict, dict]:
    child_inputs = copy.deepcopy(inputs)
    child_plan = copy.deepcopy(plan)
    if change["kind"] == "slot":
        slot = SLOT_PATH_RE.match(change["path"]).group(1)  # type: ignore[union-attr]
        child_inputs[slot] = change["new"]
        return child_plan, child_inputs
    idx, segs = _parse_param_path(change["path"])
    _set_path(child_plan["steps"][idx]["params"], segs, copy.deepcopy(change["new"]))
    child_plan["digest"] = digest({k: v for k, v in child_plan.items() if k != "digest"})
    return child_plan, child_inputs


def _child_artifacts(child_plan: dict, child_inputs: dict, change: dict) -> tuple[list[dict], str]:
    plan_digest = digest(child_plan)
    out: list[dict] = []
    slot_changed = SLOT_PATH_RE.match(change["path"]).group(1) if change["kind"] == "slot" else None
    for pstep in child_plan.get("steps") or []:
        st = copy.deepcopy(pstep)
        if slot_changed is not None and slot_changed in (pstep.get("inputs") or []):
            resolved = {name: child_inputs.get(name) for name in (pstep.get("inputs") or [])}
            st["inputs_digest"] = digest({"definition_inputs_digest": dbg.step_inputs_digest(pstep), "resolved_inputs": resolved})
        art = dbg.artifact_for(plan_digest, st)
        out.append({"id": str(pstep.get("id")), "node": pstep.get("node"), "executor": pstep.get("executor"), "artifact": art, "artifact_digest": digest(art)})
    return out, plan_digest


def _replay_id(parent: dict, change: dict) -> str:
    return "rrp_" + digest({"parent_run_id": parent["run_id"], "parent_digest": parent["bundle_digest"], "change": change})[:16]


def _compute_child(root: Path, parent: dict, change: dict, replay_id: str) -> dict:
    root = root.resolve()
    child_plan, child_inputs = _apply_change(parent["plan"], parent["inputs"], change)
    artifacts_info, child_plan_digest = _child_artifacts(child_plan, child_inputs, change)
    inputs_digest = digest(child_inputs)
    child_id = "rr_" + digest({"replay_id": replay_id, "parent_run_id": parent["run_id"], "plan_digest": child_plan_digest, "inputs_digest": inputs_digest})[:16]
    if change["kind"] == "slot":
        old, new = change["old"], change["new"]
        occurrences = parent["result_text"].count(old)
        new_text = parent["result_text"].replace(old, new)
    else:
        occurrences = 0
        new_text = parent["result_text"]
    result_bytes = new_text.encode("utf-8")
    result_sha = sha256_hex(result_bytes)
    steps_rows = []
    for a in artifacts_info:
        art = a["artifact"]
        steps_rows.append({
            "id": a["id"], "node": a["node"], "executor": a["executor"], "status": "done",
            "inputs_digest": art["inputs_digest"], "params_digest": art["params_digest"],
            "artifact": "%s/artifact.json" % a["id"], "artifact_digest": a["artifact_digest"],
        })
    outputs_digest = digest({"result": result_sha, "steps": {a["id"]: a["artifact_digest"] for a in artifacts_info}})
    run_doc: dict[str, Any] = {
        "schema": CHILD_SCHEMA,
        "run_id": child_id,
        "parent_run_id": parent["run_id"],
        "parent_run_digest": parent["bundle_digest"],
        "parent_path": parent["path"],
        "replay_id": replay_id,
        "change": copy.deepcopy(change),
        "mode": "all",
        "status": "completed",
        "plan_digest": child_plan_digest,
        "inputs_digest": inputs_digest,
        "steps": steps_rows,
        "outputs": {"result": "result.md", "result_digest": result_sha, "outputs_digest": outputs_digest},
        "changes_applied": {"count": 1, "kind": change["kind"], "path": change["path"], "occurrences": occurrences},
    }
    if parent.get("order_id"):
        run_doc["order_id"] = parent["order_id"]
    run_doc["run_digest"] = digest({k: v for k, v in run_doc.items() if k != "run_digest"})
    files: dict[str, bytes] = {
        "run.json": canonical_bytes(run_doc),
        "plan.json": canonical_bytes(child_plan),
        "inputs.json": canonical_bytes(child_inputs),
        "result.md": result_bytes,
    }
    for a in artifacts_info:
        files["%s/artifact.json" % a["id"]] = canonical_bytes(a["artifact"])
    files_sha = {rel: sha256_hex(data) for rel, data in sorted(files.items())}
    bundle_digest = digest({"files": files_sha})
    artifacts_list = [{"path": "result.md", "digest": result_sha, "bytes": len(result_bytes)}]
    artifacts_list += [{"path": "%s/artifact.json" % a["id"], "digest": files_sha["%s/artifact.json" % a["id"]], "bytes": len(files["%s/artifact.json" % a["id"]])} for a in artifacts_info]
    return {
        "id": child_id,
        "path": "%s/%s" % (CHILDREN_DIR, child_id),
        "dir": root / CHILDREN_DIR / child_id,
        "digest": bundle_digest,
        "outputs_digest": outputs_digest,
        "files": files,
        "files_sha": files_sha,
        "run": run_doc,
        "plan": child_plan,
        "inputs": child_inputs,
        "artifacts_info": artifacts_info,
        "result_bytes": result_bytes,
        "occurrences": occurrences,
        "artifacts_list": artifacts_list,
    }


def _write_child_dir(child_dir: Path, files: dict[str, bytes]) -> None:
    base = child_dir.parent
    base.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix="." + child_dir.name + ".tmp-", dir=str(base)))
    try:
        for rel, data in sorted(files.items()):
            fp = tmp / rel
            fp.parent.mkdir(parents=True, exist_ok=True)
            fp.write_bytes(data)
        if child_dir.exists():
            _err("NF-RRP-007", "child 目录已存在且摘要不同，拒绝覆盖：%s" % child_dir, path="$.child.path")
        os.replace(tmp, child_dir)
    except AppError:
        shutil.rmtree(tmp, ignore_errors=True)
        raise
    except OSError as exc:
        shutil.rmtree(tmp, ignore_errors=True)
        _err("NF-RRP-001", "写 child run 失败：%s（%s）" % (child_dir, exc), path="$.child.path")


# --------------------------------------------------------------------------- stored record loading

def _record_path(root: Path, replay_id: str) -> Path:
    return root / REPLAYS_DIR / (replay_id + ".json")


def _load_record_file(path: Path, expected_id: str | None = None) -> dict:
    rec = _read_doc(path, missing_code="NF-RRP-005", bad_code="NF-RRP-003", what="replay 记录")
    errs = schema_errors("replay", rec)
    if errs:
        _err("NF-RRP-003", "replay 记录未过 closed schema：%s @ %s" % (errs[0]["message"], errs[0]["path"]), path=errs[0]["path"])
    if expected_id is not None and rec.get("id") != expected_id:
        _err("NF-RRP-003", "replay 记录 id 与文件名不符：%r vs %r" % (rec.get("id"), expected_id), path="$.id")
    body = {k: v for k, v in rec.items() if k != "replay_digest"}
    if rec.get("replay_digest") != digest(body):
        _err("NF-RRP-003", "replay_digest 不能复算（tamper）：%s" % path, path="$.replay_digest")
    return rec


def _load_replay(root: Path, replay_id: Any) -> dict:
    if not isinstance(replay_id, str) or not REPLAY_ID_RE.match(replay_id):
        _err("NF-RRP-005", "replay id 非法或不存在：%r（须 rrp_<16hex>）" % (replay_id,), path="$.replay_id")
    path = _record_path(root, replay_id)
    if not path.is_file():
        _err("NF-RRP-005", "找不到 replay：%s" % replay_id, path="$.replay_id")
    return _load_record_file(path, replay_id)


def _load_promotion(root: Path, promo_id: Any) -> dict:
    if not isinstance(promo_id, str) or not PROMO_ID_RE.match(promo_id):
        _err("NF-RRP-005", "promotion id 非法：%r" % (promo_id,), path="$.promotion_id")
    path = root / PROMOTIONS_DIR / (promo_id + ".json")
    if not path.is_file():
        _err("NF-RRP-005", "找不到 promotion：%s" % promo_id, path="$.promotion_id")
    promo = _read_doc(path, missing_code="NF-RRP-005", bad_code="NF-RRP-003", what="promotion 记录")
    errs = schema_errors("promotion", promo)
    if errs:
        _err("NF-RRP-003", "promotion 记录未过 closed schema：%s @ %s" % (errs[0]["message"], errs[0]["path"]), path=errs[0]["path"])
    if promo.get("id") != promo_id:
        _err("NF-RRP-003", "promotion id 与文件名不符", path="$.id")
    if promo.get("promotion_digest") != digest({k: v for k, v in promo.items() if k != "promotion_digest"}):
        _err("NF-RRP-003", "promotion_digest 不能复算（tamper）", path="$.promotion_digest")
    return promo


def _official_path(root: Path, scope: str) -> Path:
    return root / OFFICIALS_DIR / (scope + ".json")


def _load_official_file(path: Path) -> dict:
    ptr = _read_doc(path, missing_code="NF-RRP-005", bad_code="NF-RRP-003", what="official 指针")
    errs = schema_errors("official", ptr)
    if errs:
        _err("NF-RRP-003", "official 指针未过 closed schema：%s @ %s" % (errs[0]["message"], errs[0]["path"]), path=errs[0]["path"])
    if ptr.get("official_digest") != digest({k: v for k, v in ptr.items() if k != "official_digest"}):
        _err("NF-RRP-003", "official_digest 不能复算（tamper）", path="$.official_digest")
    if path.stem != ptr.get("scope"):
        _err("NF-RRP-003", "official 指针文件名与 scope 不符", path="$.scope")
    return ptr


def _scope_of(rec: dict) -> str:
    scope = rec.get("order_id") or rec["parent"]["run_id"]
    if not isinstance(scope, str) or not SCOPE_RE.match(scope):
        _err("NF-RRP-001", "scope 非法（order_id/parent run_id 含不安全字符）：%r" % (scope,), path="$.order_id")
    return scope


# --------------------------------------------------------------------------- core verification

def _verify_core(root: Path, rec: dict) -> dict:
    """Full read-only verification of record + parent bundle + child bundle. Raises on tamper/stale."""
    root = root.resolve()
    checks: dict[str, bool] = {}
    # record already schema+digest checked by _load_replay; expose check
    _schema_check("replay", rec, "replay 记录")
    checks["schema"] = True
    if rec["replay_digest"] != digest({k: v for k, v in rec.items() if k != "replay_digest"}):
        _err("NF-RRP-003", "replay_digest 不能复算（tamper）", path="$.replay_digest")
    checks["replay_digest"] = True
    # parent path must stay under <root>/runs and match recorded relative path
    p_read = root / rec["parent"]["path"]
    if not _is_under(p_read, root / "runs"):
        _err("NF-RRP-008", "记录中的 parent.path 越界（须 <root>/runs 内）：%s" % rec["parent"]["path"], path="$.parent.path")
    p_dir = p_read.resolve()
    if not p_dir.is_dir():
        _err("NF-RRP-004", "源 run 目录已不存在（stale）：%s" % rec["parent"]["path"], path="$.parent.path")
    if _rel_to_root(root, p_dir) != rec["parent"]["path"]:
        _err("NF-RRP-003", "parent.path 不规范（非 root 相对 POSIX）：%s" % rec["parent"]["path"], path="$.parent.path")
    bundle_now, _ = _bundle_digest(p_dir)
    if bundle_now != rec["parent"]["digest"]:
        _err("NF-RRP-004", "源 run 已变化（stale）：parent.digest 记录=%s 当前=%s；请基于当前源重新 replay，禁止在旧源上 promote" % (rec["parent"]["digest"], bundle_now), path="$.parent.digest")
    checks["parent_digest"] = True
    parent = _inspect_parent(root, p_dir)
    if parent["run_id"] != rec["parent"]["run_id"]:
        _err("NF-RRP-003", "源 run.json.run_id 与记录 parent.run_id 不符（tamper）", path="$.parent.run_id")
    checks["parent_run"] = True
    # child path must stay under <root>/replayed-runs and equal recorded relative path
    c_read = root / rec["child"]["path"]
    if not _is_under(c_read, root / CHILDREN_DIR):
        _err("NF-RRP-008", "记录中的 child.path 越界（须 <root>/replayed-runs 内）：%s" % rec["child"]["path"], path="$.child.path")
    c_dir = c_read.resolve()
    if not c_dir.is_dir():
        _err("NF-RRP-003", "child run 目录缺失（tamper）：%s" % rec["child"]["path"], path="$.child.path")
    if _rel_to_root(root, c_dir) != rec["child"]["path"]:
        _err("NF-RRP-003", "child.path 不规范：%s" % rec["child"]["path"], path="$.child.path")
    child_bundle, child_files = _bundle_digest(c_dir)
    if child_bundle != rec["child"]["digest"]:
        _err("NF-RRP-003", "child bundle 摘要与记录 child.digest 不符（tamper）：记录=%s 当前=%s" % (rec["child"]["digest"], child_bundle), path="$.child.digest")
    checks["child_digest"] = True
    # recompute expected projection from parent + change
    change = rec["change"]
    # validate change against parent now (also guarantees exactly-one closed change)
    try:
        norm = validate_change(change, parent["plan"], parent["inputs"])
    except AppError as exc:
        _err("NF-RRP-003", "replay 记录的 change 对当前源不成立（tamper/不一致）：%s" % exc.message, path="$.change")
    if norm != change:
        _err("NF-RRP-003", "replay.change 非规范化（tamper）", path="$.change")
    if _replay_id(parent, change) != rec["id"]:
        _err("NF-RRP-003", "replay id 与 parent+change 的确定性派生不符（tamper）", path="$.id")
    expected = _compute_child(root, parent, change, rec["id"])
    child_run = _read_doc(c_dir / "run.json", missing_code="NF-RRP-003", bad_code="NF-RRP-003", what="child run.json")
    errs = schema_errors("child", child_run)
    if errs:
        _err("NF-RRP-003", "child run.json 未过 closed schema：%s @ %s" % (errs[0]["message"], errs[0]["path"]), path=errs[0]["path"])
    if child_run.get("run_digest") != digest({k: v for k, v in child_run.items() if k != "run_digest"}):
        _err("NF-RRP-003", "child run.run_digest 不能复算（tamper）", path="$.child.run_digest")
    checks["child_run_digest"] = True
    if child_run != expected["run"]:
        _err("NF-RRP-003", "child run.json 与 parent+change 的确定性投影不一致（tamper）", path="$.child.run")
    if child_run.get("run_id") != rec["child"]["run_id"] or child_run.get("replay_id") != rec["id"]:
        _err("NF-RRP-003", "child run 的 run_id/replay_id 与记录不符（tamper）", path="$.child.run_id")
    for k, v in (("parent_run_id", rec["parent"]["run_id"]), ("parent_run_digest", rec["parent"]["digest"]), ("parent_path", rec["parent"]["path"]), ("change", change)):
        if not _same(child_run.get(k), v):
            _err("NF-RRP-003", "child run 的 %s 与父链/change 不符（tamper）" % k, path="$.child.%s" % k)
    checks["child_lineage"] = True
    c_plan = _read_doc(c_dir / "plan.json", missing_code="NF-RRP-003", bad_code="NF-RRP-003", what="child plan.json")
    c_inputs = _read_doc(c_dir / "inputs.json", missing_code="NF-RRP-003", bad_code="NF-RRP-003", what="child inputs.json")
    if not _same(c_plan, expected["plan"]):
        _err("NF-RRP-003", "child plan.json 与源 plan+change 不一致（tamper）", path="$.child.plan")
    if not _same(c_inputs, expected["inputs"]):
        _err("NF-RRP-003", "child inputs.json 与源 inputs+change 不一致（tamper）", path="$.child.inputs")
    if child_run.get("plan_digest") != digest(c_plan) or child_run.get("inputs_digest") != digest(c_inputs):
        _err("NF-RRP-003", "child plan_digest/inputs_digest 不能复算（tamper）", path="$.child.plan_digest")
    checks["child_plan"] = True
    # artifact files + steps rows
    for a in expected["artifacts_info"]:
        rel = "%s/artifact.json" % a["id"]
        fp = c_dir / rel
        if not fp.is_file():
            _err("NF-RRP-003", "child 缺步骤 artifact：%s" % rel, path="$.child.artifacts")
        art = _read_doc(fp, missing_code="NF-RRP-003", bad_code="NF-RRP-003", what="child %s" % rel)
        if not _same(art, a["artifact"]):
            _err("NF-RRP-003", "child 步骤 %s artifact 不能由 artifact_for 重算（tamper）" % a["id"], path="$.child.artifacts.%s" % a["id"])
    checks["child_artifacts"] = True
    result_path = c_dir / "result.md"
    if not result_path.is_file():
        _err("NF-RRP-003", "child 缺 result.md（tamper）", path="$.child.result")
    c_result = result_path.read_bytes()
    if c_result != expected["result_bytes"]:
        _err("NF-RRP-003", "child result.md 与源 result+change 确定性派生不一致（tamper）", path="$.child.result")
    checks["child_result"] = True
    outputs_now = digest({"result": sha256_hex(c_result), "steps": {a["id"]: a["artifact_digest"] for a in expected["artifacts_info"]}})
    if outputs_now != rec["child"]["outputs_digest"] or outputs_now != expected["outputs_digest"] or child_run["outputs"]["outputs_digest"] != outputs_now:
        _err("NF-RRP-003", "outputs_digest 不能复算（tamper）", path="$.child.outputs_digest")
    checks["outputs_digest"] = True
    if rec["child"]["artifacts"] != expected["artifacts_list"]:
        _err("NF-RRP-003", "child.artifacts 清单与真实文件不一致（tamper）", path="$.child.artifacts")
    checks["outputs_manifest"] = True
    if rec["lineage"] != [rec["parent"]["run_id"], rec["child"]["run_id"]]:
        _err("NF-RRP-003", "lineage 与 parent/child 不符（tamper）", path="$.lineage")
    checks["lineage"] = True
    # bundle must equal expected files exactly (no extra/missing files in child dir)
    expected_sha = expected["files_sha"]
    if child_files != expected_sha:
        _err("NF-RRP-003", "child bundle 文件集合/字节与确定性投影不一致（tamper/extra）", path="$.child.digest")
    checks["child_bundle_files"] = True
    if rec["child"]["status"] != "completed" or rec["child"]["run_id"] != expected["id"]:
        _err("NF-RRP-003", "child.status/run_id 与预期不符（tamper）", path="$.child")
    checks["child_id"] = True
    return {"checks": checks, "parent": parent, "child_run": child_run, "child_plan": c_plan, "child_inputs": c_inputs, "child_result": c_result, "expected": expected}


# --------------------------------------------------------------------------- diff

def _compute_diff(rec: dict, data: dict, score_only: bool = False) -> dict:
    parent = data["parent"]
    child_run = data["child_run"]
    change = rec["change"]
    slot_changes: list[dict] = []
    param_changes: list[dict] = []
    if change["kind"] == "slot":
        slot_changes.append({"path": change["path"], "old": change["old"], "new": change["new"]})
    else:
        param_changes.append({"path": change["path"], "old": change["old"], "new": change["new"]})
    old_result = parent["result_bytes"]
    new_result = data["child_result"]
    old_text = parent["result_text"]
    new_text = new_result.decode("utf-8")
    old_lines = old_text.splitlines(keepends=True)
    new_lines = new_text.splitlines(keepends=True)
    text_diff: list[dict] = []
    if not score_only:
        sm = SequenceMatcher(None, old_lines, new_lines)
        for tag, i1, i2, j1, j2 in sm.get_opcodes():
            if tag == "equal":
                continue
            text_diff.append({"op": tag, "old_lines": old_lines[i1:i2], "new_lines": new_lines[j1:j2]})
    result_diff = {
        "path": "result.md",
        "old_digest": sha256_hex(old_result),
        "new_digest": sha256_hex(new_result),
        "changed": old_result != new_result,
        "occurrences": data["expected"]["occurrences"],
        "text_diff": text_diff,
    }
    changed_steps: list[dict] = []
    all_steps = [str(s.get("id")) for s in child_run.get("steps") or []]
    for sid in all_steps:
        old_art = parent["artifacts"].get(sid)
        new_art = data["expected"]["artifacts_info"]
        new_a = next((a["artifact"] for a in new_art if a["id"] == sid), None)
        if old_art is None or new_a is None:
            continue
        fields: list[dict] = []
        for k in sorted(set(old_art) | set(new_a)):
            ov = old_art.get(k)
            nv = new_a.get(k)
            if not _same(ov, nv):
                fields.append({"path": "$.steps.%s.%s" % (sid, k), "old": copy.deepcopy(ov), "new": copy.deepcopy(nv)})
        if fields:
            changed_steps.append({"step": sid, "artifact": "%s/artifact.json" % sid, "fields": fields})
    steps_diff = {
        "changed": changed_steps,
        "changed_count": len(changed_steps),
        "unchanged_count": len(all_steps) - len(changed_steps),
        "total": len(all_steps),
    }
    outputs = {
        "result": result_diff,
        "steps": steps_diff,
        "old_outputs_digest": parent["outputs_digest"],
        "new_outputs_digest": rec["child"]["outputs_digest"],
    }
    doc: dict[str, Any] = {
        "schema": DIFF_SCHEMA,
        "replay_id": rec["id"],
        "replay_digest": rec["replay_digest"],
        "change": copy.deepcopy(change),
        "slot_changes": slot_changes,
        "param_changes": param_changes,
        "outputs": outputs,
        "changed": bool(slot_changes or param_changes or result_diff["changed"] or changed_steps),
    }
    doc["diff_digest"] = digest(doc)
    return doc


# --------------------------------------------------------------------------- public: replay

def replay_run(root: Path, *, run: Any, change: Any, by: Any = "user", at: Any = None, parent_digest: Any = None) -> dict:
    root = Path(root).expanduser().resolve()
    by_c = _clean_by(by)
    ts = _at_at(at)
    if parent_digest is not None:
        if not isinstance(parent_digest, str) or not HEX64_RE.match(parent_digest):
            _err("NF-RRP-001", "--parent-digest 须是 64 位小写十六进制", path="$.parent_digest")
    run_dir = _find_run(root, run)
    parent = _inspect_parent(root, run_dir)
    if parent_digest is not None and parent_digest != parent["bundle_digest"]:
        _err("NF-RRP-003", "--parent-digest 与源 run bundle 实际摘要不符（拒绝重放，零写）：给=%s 实际=%s" % (parent_digest, parent["bundle_digest"]), path="$.parent_digest")
    norm_change = validate_change(change, parent["plan"], parent["inputs"])
    replay_id = _replay_id(parent, norm_change)
    expected = _compute_child(root, parent, norm_change, replay_id)
    record: dict[str, Any] = {
        "schema": REPLAY_SCHEMA,
        "id": replay_id,
        "parent": {"run_id": parent["run_id"], "path": parent["path"], "digest": parent["bundle_digest"]},
        "change": norm_change,
        "child": {
            "run_id": expected["id"],
            "path": expected["path"],
            "digest": expected["digest"],
            "outputs_digest": expected["outputs_digest"],
            "status": "completed",
            "artifacts": expected["artifacts_list"],
        },
        "lineage": [parent["run_id"], expected["id"]],
        "at": ts,
        "by": by_c,
    }
    if parent.get("order_id"):
        record["order_id"] = parent["order_id"]
    _schema_check("replay", {**record, "replay_digest": "0" * 64}, "replay 记录")
    record["replay_digest"] = digest(record)
    if schema_errors("replay", record):  # pragma: no cover - internal self-check
        _err("NF-RRP-001", "内部错误：新建 replay 记录未过 closed schema：%s" % schema_errors("replay", record)[0], path="$")
    rec_path = _record_path(root, replay_id)
    if rec_path.exists():
        existing = _load_record_file(rec_path, replay_id)
        same = all(_same(existing.get(k), record.get(k)) for k in ("parent", "change", "child", "lineage", "order_id"))
        if not same:
            _err("NF-RRP-007", "replay id %s 已存在但内容不同；拒绝覆盖（零写）" % replay_id, path="$.id")
        try:
            _verify_core(root, existing)
        except AppError as exc:
            raise
        return {"schema": OP_SCHEMA, "action": "replay", "already": True, "written": False, "changed": False,
                "id": replay_id, "replay_id": replay_id, "replay": existing, "parent": existing["parent"],
                "change": existing["change"], "child": existing["child"], "by": existing["by"], "at": existing["at"]}
    child_dir = expected["dir"]
    if child_dir.exists():
        now_digest, _ = _bundle_digest(child_dir)
        if now_digest != expected["digest"]:
            _err("NF-RRP-007", "child 目录已存在且摘要与期望不同，拒绝覆盖（零写）：%s" % expected["path"], path="$.child.path")
    else:
        _write_child_dir(child_dir, expected["files"])
    # final bundle self-check before record write
    now_digest, _ = _bundle_digest(child_dir)
    if now_digest != expected["digest"]:  # pragma: no cover
        _err("NF-RRP-001", "内部错误：child bundle 写后摘要不符", path="$.child.digest")
    write_bytes_atomic(rec_path, canonical_bytes(record))
    return {"schema": OP_SCHEMA, "action": "replay", "already": False, "written": True, "changed": True,
            "id": replay_id, "replay_id": replay_id, "replay": record, "parent": record["parent"],
            "change": record["change"], "child": record["child"], "by": by_c, "at": ts, "occurrences": expected["occurrences"]}


# --------------------------------------------------------------------------- public: verify / show / diff

def _promotion_matches(ptr: dict, promo: dict, rec: dict | None = None) -> None:
    if promo["id"] != ptr["promotion_id"]:
        _err("NF-RRP-003", "official.promotion_id 与 promotion 记录不符（tamper）", path="$.official.promotion_id")
    if promo["replay_id"] != ptr["replay_id"] or promo["new_run_id"] != ptr["run_id"]:
        _err("NF-RRP-003", "promotion 记录与 official 指针的 replay/run 不符（tamper）", path="$.promotion")
    if not _same(promo["by"], ptr["by"]) or promo["at"] != ptr["at"] or promo["reason"] != ptr["reason"]:
        _err("NF-RRP-003", "promotion 记录与 official 指针的 by/at/reason 不符（tamper）", path="$.promotion")
    if promo.get("previous_run_id") != ptr.get("previous_run_id"):
        _err("NF-RRP-003", "promotion.previous_run_id 与 official 指针不符（tamper）", path="$.promotion.previous_run_id")
    if rec is not None and promo["replay_id"] != rec["id"]:
        _err("NF-RRP-003", "promotion.replay_id 与 replay 不符（tamper）", path="$.promotion.replay_id")
    if len(ptr.get("history") or []) == 0 or ptr["history"][-1].get("promotion_id") != promo["id"]:
        _err("NF-RRP-003", "official.history 末项与当前 promotion 不符（tamper）", path="$.official.history")


def _load_official_for_scope(root: Path, scope: str) -> dict | None:
    p = _official_path(root, scope)
    if not p.is_file():
        return None
    return _load_official_file(p)


def _collect_promotions(root: Path, rec: dict) -> list[dict]:
    out: list[dict] = []
    pd = root / PROMOTIONS_DIR
    if not pd.is_dir():
        return out
    for p in sorted(pd.glob("*.json")):
        try:
            raw = loads_strict(p.read_bytes())
        except Exception as exc:  # noqa: BLE001
            # only fail if the file claims to be for this replay (or is the official promotion)
            _err("NF-RRP-003", "promotion 文件不是合法 JSON：%s（%s）" % (p.name, exc), path=str(p))
        if isinstance(raw, dict) and raw.get("replay_id") == rec["id"]:
            promo = _load_promotion(root, raw.get("id"))
            out.append(promo)
    out.sort(key=lambda x: (x["at"], x["id"]))
    return out


def _official_view(root: Path, rec: dict) -> dict:
    scope = _scope_of(rec)
    ptr = _load_official_for_scope(root, scope)
    if ptr is None:
        return {"is_official": False, "scope": scope, "pointer": None}
    if ptr.get("promotion_id"):
        promo = _load_promotion(root, ptr["promotion_id"])
        if ptr["replay_id"] == rec["id"]:
            _promotion_matches(ptr, promo, rec)
    return {"is_official": bool(ptr["replay_id"] == rec["id"] and ptr["run_id"] == rec["child"]["run_id"]), "scope": scope, "pointer": ptr}


def verify_replay(root: Path, replay_id: Any) -> dict:
    root = Path(root).expanduser().resolve()
    rec = _load_replay(root, replay_id)
    data = _verify_core(root, rec)
    checks = dict(data["checks"])
    diff_doc = _compute_diff(rec, data)
    if diff_doc["diff_digest"] != digest({k: v for k, v in diff_doc.items() if k != "diff_digest"}):  # pragma: no cover
        _err("NF-RRP-003", "diff_digest 不能复算", path="$.diff_digest")
    # official pointer: validate whenever present for this scope (stale/tamper fail-closed)
    off = _official_view(root, rec)
    checks["official_pointer"] = True
    promos = _collect_promotions(root, rec)
    for promo in promos:
        if promo["promotion_digest"] != digest({k: v for k, v in promo.items() if k != "promotion_digest"}):  # pragma: no cover
            _err("NF-RRP-003", "promotion_digest 不能复算", path="$.promotion_digest")
    checks["promotions"] = True
    res: dict[str, Any] = {
        "schema": VERIFY_SCHEMA,
        "replay_id": rec["id"],
        "verified": True,
        "issues": [],
        "checks": checks,
        "replay_digest": rec["replay_digest"],
        "parent_digest": rec["parent"]["digest"],
        "child_digest": rec["child"]["digest"],
        "outputs_digest": rec["child"]["outputs_digest"],
        "diff_digest": diff_doc["diff_digest"],
        "promotions_checked": len(promos),
        "is_official": off["is_official"],
    }
    errs = schema_errors("verify", {**res, "verify_digest": "0" * 64})
    if errs:  # pragma: no cover
        _err("NF-RRP-001", "内部错误：verify 结果未过 schema：%s" % errs[0], path="$")
    res["verify_digest"] = digest(res)
    return res


def show_replay(root: Path, replay_id: Any) -> dict:
    root = Path(root).expanduser().resolve()
    rec = _load_replay(root, replay_id)
    data = _verify_core(root, rec)
    ver = verify_replay(root, rec["id"])
    off = _official_view(root, rec)
    promos = _collect_promotions(root, rec)
    res: dict[str, Any] = {
        "schema": SHOW_SCHEMA,
        "replay_id": rec["id"],
        "document": rec,
        "parent": {"run_id": rec["parent"]["run_id"], "path": rec["parent"]["path"], "digest": rec["parent"]["digest"], "verified": True},
        "child": {"run_id": rec["child"]["run_id"], "path": rec["child"]["path"], "digest": rec["child"]["digest"], "status": rec["child"]["status"], "verified": True, "run": data["child_run"]},
        "change": rec["change"],
        "lineage": rec["lineage"],
        "official": off,
        "promotions": promos,
        "verify": ver,
    }
    res["show_digest"] = digest(res)
    return res


def diff_replay(root: Path, replay_id: Any) -> dict:
    root = Path(root).expanduser().resolve()
    rec = _load_replay(root, replay_id)
    data = _verify_core(root, rec)
    doc = _compute_diff(rec, data)
    errs = schema_errors("diff", doc)
    if errs:  # pragma: no cover
        _err("NF-RRP-001", "内部错误：diff 未过 schema：%s" % errs[0], path="$")
    return doc


# --------------------------------------------------------------------------- public: list

def list_replays(root: Path, order: Any = None) -> dict:
    root = Path(root).expanduser().resolve()
    replays: list[dict] = []
    invalid: list[dict] = []
    rd = root / REPLAYS_DIR
    if rd.is_dir():
        for p in sorted(rd.glob("*.json")):
            try:
                rec = _load_record_file(p, p.stem if REPLAY_ID_RE.match(p.stem) else None)
                _verify_core(root, rec)
                if order is not None and rec.get("order_id") != order:
                    continue
                item = {"id": rec["id"], "parent_run_id": rec["parent"]["run_id"], "child_run_id": rec["child"]["run_id"],
                        "change": rec["change"], "status": rec["child"]["status"], "at": rec["at"], "by": rec["by"],
                        "replay_digest": rec["replay_digest"]}
                if rec.get("order_id"):
                    item["order_id"] = rec["order_id"]
                replays.append(item)
            except AppError as exc:
                invalid.append({"file": p.name, "code": exc.code, "message": exc.message})
            except Exception as exc:  # noqa: BLE001
                invalid.append({"file": p.name, "code": "NF-RRP-003", "message": str(exc)})
    officials: list[dict] = []
    invalid_officials: list[dict] = []
    od = root / OFFICIALS_DIR
    if od.is_dir():
        for p in sorted(od.glob("*.json")):
            try:
                ptr = _load_official_file(p)
                if order is not None and ptr.get("order_id") != order and ptr.get("scope") != order:
                    continue
                item = {"scope": ptr["scope"], "run_id": ptr["run_id"], "run_path": ptr["run_path"], "run_digest": ptr["run_digest"],
                        "replay_id": ptr["replay_id"], "promotion_id": ptr["promotion_id"], "previous_run_id": ptr.get("previous_run_id"),
                        "by": ptr["by"], "at": ptr["at"], "reason": ptr["reason"], "history_count": len(ptr["history"]),
                        "official_digest": ptr["official_digest"]}
                if ptr.get("order_id"):
                    item["order_id"] = ptr["order_id"]
                officials.append(item)
            except AppError as exc:
                invalid_officials.append({"file": p.name, "code": exc.code, "message": exc.message})
            except Exception as exc:  # noqa: BLE001
                invalid_officials.append({"file": p.name, "code": "NF-RRP-003", "message": str(exc)})
    res: dict[str, Any] = {"schema": LIST_SCHEMA, "replays": replays, "invalid": invalid, "officials": officials,
                           "invalid_officials": invalid_officials, "count": len(replays), "invalid_count": len(invalid)}
    res["list_digest"] = digest(res)
    errs = schema_errors("list", res)
    if errs:  # pragma: no cover
        _err("NF-RRP-001", "内部错误：list 未过 schema：%s" % errs[0], path="$")
    return res


# --------------------------------------------------------------------------- public: promote

def promote_replay(root: Path, replay_id: Any, *, confirm: Any = False, by: Any = None, reason: Any = None, at: Any = None) -> dict:
    root = Path(root).expanduser().resolve()
    if confirm is not True:
        _err("NF-RRP-006", "缺显式 --confirm：promote 把 child run 升为正式，必须确认（未写任何文件）", path="$.confirm")
    principal = _normalize_human(by, what="by")
    reason_clean = _clean_reason(reason)
    ts = _at_at(at)
    rec = _load_replay(root, replay_id)
    data = _verify_core(root, rec)
    scope = _scope_of(rec)
    ptr = _load_official_for_scope(root, scope)
    if ptr is not None:
        # current official target must still be intact (stale/tamper fail-closed)
        run_path = ptr.get("run_path")
        if not isinstance(run_path, str):
            _err("NF-RRP-003", "现有 official 指针缺 run_path（tamper）", path="$.run_path")
        rp = root / run_path
        if not _is_under(rp, root / CHILDREN_DIR) and not _is_under(rp, root / "runs"):
            _err("NF-RRP-008", "现有 official 指针 run_path 越界：%s" % run_path, path="$.run_path")
        if not rp.is_dir():
            _err("NF-RRP-004", "当前 official 指向的 run 目录不存在（stale）：%s" % run_path, path="$.run_path")
        now_digest, _ = _bundle_digest(rp)
        if now_digest != ptr.get("run_digest"):
            _err("NF-RRP-004", "当前 official 指向的 run 已变化（stale）；先重新 replay/promote，未写任何文件", path="$.run_digest")
        if ptr.get("promotion_id"):
            cur_promo = _load_promotion(root, ptr["promotion_id"])
            _promotion_matches(ptr, cur_promo)
        if ptr["replay_id"] == rec["id"] and ptr["run_id"] == rec["child"]["run_id"]:
            promo = _load_promotion(root, ptr["promotion_id"])
            return {"schema": OP_SCHEMA, "action": "promote", "already": True, "written": False, "changed": False,
                    "replay_id": rec["id"], "promotion_id": promo["id"], "promotion": promo, "official": ptr,
                    "previous_run_id": ptr.get("previous_run_id"), "new_run_id": ptr["run_id"], "by": ptr["by"], "at": ptr["at"]}
    previous = ptr["run_id"] if ptr is not None else None
    promo_id = "rpm_" + digest({"scope": scope, "replay_id": rec["id"], "previous_run_id": previous, "new_run_id": rec["child"]["run_id"]})[:16]
    promo: dict[str, Any] = {
        "schema": PROMOTION_SCHEMA,
        "id": promo_id,
        "replay_id": rec["id"],
        "previous_run_id": previous,
        "new_run_id": rec["child"]["run_id"],
        "by": principal,
        "at": ts,
        "reason": reason_clean,
    }
    if rec.get("order_id"):
        promo["order_id"] = rec["order_id"]
    promo["promotion_digest"] = digest(promo)
    _schema_check("promotion", promo, "promotion 记录")
    promo_path = root / PROMOTIONS_DIR / (promo_id + ".json")
    if promo_path.exists():
        existing_promo = _load_promotion(root, promo_id)
        if any(existing_promo.get(k) != promo.get(k) for k in ("replay_id", "previous_run_id", "new_run_id", "promotion_digest")):
            _err("NF-RRP-007", "promotion id %s 已存在且内容不同，拒绝覆盖（零写）" % promo_id, path="$.id")
        promo = existing_promo
    history = copy.deepcopy(ptr["history"]) if ptr is not None else []
    history.append({"promotion_id": promo["id"], "replay_id": rec["id"], "new_run_id": rec["child"]["run_id"],
                    "previous_run_id": previous, "at": promo["at"]})
    newptr: dict[str, Any] = {
        "schema": OFFICIAL_SCHEMA,
        "scope": scope,
        "run_id": rec["child"]["run_id"],
        "run_path": rec["child"]["path"],
        "run_digest": rec["child"]["digest"],
        "replay_id": rec["id"],
        "replay_digest": rec["replay_digest"],
        "promotion_id": promo["id"],
        "previous_run_id": previous,
        "by": promo["by"],
        "at": promo["at"],
        "reason": promo["reason"],
        "history": history,
    }
    if rec.get("order_id"):
        newptr["order_id"] = rec["order_id"]
    elif ptr is not None and ptr.get("order_id"):
        newptr["order_id"] = ptr["order_id"]
    _schema_check("official", {**newptr, "official_digest": "0" * 64}, "official 指针")
    newptr["official_digest"] = digest(newptr)
    if schema_errors("official", newptr):  # pragma: no cover
        _err("NF-RRP-001", "内部错误：official 指针未过 closed schema：%s" % schema_errors("official", newptr)[0], path="$")
    # write promotion first, then pointer (atomic replace each); both validations done before any write
    if not promo_path.exists():
        write_bytes_atomic(promo_path, canonical_bytes(promo))
    write_bytes_atomic(_official_path(root, scope), canonical_bytes(newptr))
    return {"schema": OP_SCHEMA, "action": "promote", "already": False, "written": True, "changed": True,
            "replay_id": rec["id"], "promotion_id": promo["id"], "promotion": promo, "official": newptr,
            "previous_run_id": previous, "new_run_id": rec["child"]["run_id"], "by": promo["by"], "at": promo["at"]}


__all__ = [
    "validate_change", "replay_run", "verify_replay", "show_replay", "diff_replay", "list_replays", "promote_replay", "schema_errors",
]
