"""V7-18 空槽草稿（TBD）— nf-tbd-draft/1 纯 Python 引擎。

空槽草稿 = 从模板定义（nf-tbd-template/1：id/body/slots[{name,required}]）+ 部分值创建 draft：
- 未给值（省略或 null）的槽 state=tbd、value=null、placeholder="[TBD:<slot>]"；渲染稿明文可见 TBD 占位；
- 空字符串/纯空白/含保留字面 "[TBD:" 的值拒绝（NF-TBD-002），不能伪装 filled；
- draft=true/status=draft；missing_slots 列出全部 state=tbd 的槽；
- gate：任一 tbd / 仍 draft / 仍 finalized 但缺失（不可能）→ deliverable=false/blocked=true + reason/fix；
  finalized 且 draft=false 且 missing=[] → deliverable=true，附 delivery_manifest（V7-08 delivery-receipt 清单接口真实核对）；
- fill 一次只改一个槽：只重渲染目标槽的 token，其余槽值/渲染段不变，返回 incremental 证据；revision+1、history 追加；
- 全部 filled 后仍是 draft，必须显式 finalize（--confirm + 具名人类 --by + 非空 --reason）→ draft=false/status=finalized；
- finalized 后改值须先 reopen（保留 history，append-only），reopen 后仍是 draft，需再次显式 finalize；
- draft_digest=sha256(canonical(doc 去 draft_digest))；history entry_digest 逐个可复算并 previous 链；
  rendered_digest=sha256(rendered_text 的 UTF-8 bytes)；渲染产物 <root>/tbd-drafts/<id>.rendered.txt 必须与之一致；
  任一 tamper → NF-TBD-003 exit 3，拒绝且零写、不自动修复。
纯 Python CLI/模块：未接 Rust op / MCP / Studio / TUI。
"""
from __future__ import annotations

import copy
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .canonical import CanonicalError, JsonParseError, digest, loads_strict, sha256_hex
from .errors import AppError
from .io_utils import write_bytes_atomic, write_json_atomic
from .paths import schema_dir

DRAFT_SCHEMA = "nf-tbd-draft/1"
TEMPLATE_SCHEMA = "nf-tbd-template/1"
GATE_SCHEMA = "nf-tbd-draft-gate/1"
SHOW_SCHEMA = "nf-tbd-draft-show/1"
VERIFY_SCHEMA = "nf-tbd-draft-verify/1"
ACTION_SCHEMA = "nf-tbd-draft-action/1"

DRAFTS_DIR = "tbd-drafts"
TEMPLATES_DIR = "tbd-templates"

SLOT_PATTERN = r"^[A-Za-z_][A-Za-z0-9_.-]{0,39}$"
SLOT_RE = re.compile(SLOT_PATTERN)
TOKEN_RE = re.compile(r"\{\{([A-Za-z_][A-Za-z0-9_.-]{0,39})\}\}")
ID_RE = re.compile(r"^tbd_[0-9a-f]{16}$")
HEX64_RE = re.compile(r"^[0-9a-f]{64}$")
PLACEHOLDER_RE = re.compile(r"^\[TBD:[A-Za-z_][A-Za-z0-9_.-]{0,39}\]$")
MACHINE_RE = re.compile(
    r"(^|[^a-z0-9])(ai|a\.i\.|bot|model|gpt|llm|agent|machine|auto|system|robot|assistant|claude|deepseek)([^a-z0-9]|$)"
)
TBD_PREFIX = "[TBD:"
MAX_BODY = 20000
MAX_RENDERED = 200000
MAX_VALUE = 4000
MAX_SLOTS = 32
MAX_REASON = 500
MAX_BY = 120

SCHEMA_FILES = {
    "draft": "nf-tbd-draft.schema.json",
    "gate": "nf-tbd-draft-gate.schema.json",
    "show": "nf-tbd-draft-show.schema.json",
    "verify": "nf-tbd-draft-verify.schema.json",
    "action": "nf-tbd-draft-action.schema.json",
}

_FIX = {
    "NF-TBD-001": "按 app/schema/tbd-draft/*.schema.json 与 nf tbd-draft --help 修复输入：模板需 id/body/slots，body 只含 {{slot_name}} 且每个定义槽都必须出现；values 只接受模板已定义槽；坏值/未知槽/额外字段一律拒绝（未写任何文件）",
    "NF-TBD-002": "空槽必须保持 state=tbd（值省略或 null）；空字符串/纯空白/含保留字面 \"[TBD:\" 的值不能作为 filled 值，请给真实非空文本（未写任何文件）",
    "NF-TBD-003": "草稿文件/渲染产物被改或摘要/历史链不自洽；不要手改 <root>/tbd-drafts/ 中的 JSON 与 .rendered.txt，从可信备份恢复或重新 create；tamper 拒绝且零写、不自动修复",
    "NF-TBD-004": "仍有 state=tbd 空槽，禁止 finalize（交付门拦截）；先用 nf tbd-draft fill <id> --slot <name> --value <非空值> --by <具名人类> 补槽，全部 filled 后再显式 finalize（未写任何文件）",
    "NF-TBD-005": "状态转换非法：finalized 稿件改值/补槽前必须先 nf tbd-draft reopen <id> --confirm --by <人> --reason <原因>；只有 finalized 稿件可以 reopen；已是 draft 时 reopen 被拒；先 nf tbd-draft show <id> 查看状态（未写任何文件）",
    "NF-TBD-006": "finalize/reopen 必须显式 --confirm + 具名人类 --by <人>（或 --by-json {id,kind:'human',name}）+ 非空 --reason；create/fill 必须具名人类 --by；机器/模型/自动身份拒绝（未写任何文件）",
    "NF-TBD-007": "检查 --root、draft id/文件路径/模板 ref/渲染产物是否存在；nf tbd-draft show 只接受 tbd_<16hex> id 或草稿 JSON 路径；写操作只接受 store 中的 draft id（未写任何文件）",
    "NF-TBD-008": "id 冲突：目标草稿路径已存在且内容不同（拒绝覆盖、零写）；换 --at 或重新 create 得到新 id，不要复用或手改 store 文件",
}


def _err(code: str, message: str, *, fix: str | None = None, path: str | None = None, result: Any = None) -> None:
    raise AppError(code, message=message, fix=fix or _FIX.get(code, "按 nf tbd-draft --help 使用（未写任何文件）"), path=path, result=result)


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _at_at(at: Any) -> str:
    if at is None:
        return now_iso()
    if not isinstance(at, str) or not at.strip() or len(at.strip()) > 64:
        _err("NF-TBD-001", "--at 必须是非空字符串（<=64，如 2026-12-19T01:40:00Z）", path="$.at")
    return at.strip()


def _clean_reason(reason: Any, *, required: bool, code: str = "NF-TBD-001") -> str | None:
    if reason is None:
        if required:
            _err("NF-TBD-006", "缺少显式 --reason（必须是非空说明）", path="$.reason")
        return None
    if not isinstance(reason, str):
        _err(code, "reason 必须是字符串", path="$.reason")
    text = reason.strip()
    if not text:
        if required:
            _err("NF-TBD-006", "--reason 不能为空；finalize/reopen 必须给出显式原因", path="$.reason")
        return None
    if len(text) > MAX_REASON:
        _err(code, f"--reason 过长（>{MAX_REASON} 字符）", path="$.reason")
    return text


def _normalize_human(raw: Any, *, what: str = "by") -> dict:
    if isinstance(raw, str):
        text = raw.strip()
        if not text or len(text) > MAX_BY:
            _err("NF-TBD-006", f"{what} 必须是非空具名人类标识（<=120），缺/空/类型错拒绝", path="$.by")
        if MACHINE_RE.search(text.lower()):
            _err("NF-TBD-006", f"{what}={text!r} 看起来是机器/模型/自动身份；空槽草稿只接受具名人类 principal", path="$.by")
        return {"id": text, "kind": "human", "name": text}
    if isinstance(raw, dict):
        allowed = {"id", "kind", "name", "role"}
        extra = set(raw) - allowed
        if extra:
            _err("NF-TBD-006", f"{what} 含未知字段：{sorted(extra)}；只允许 id/kind/name/role", path="$.by")
        if raw.get("kind") != "human":
            _err("NF-TBD-006", f"{what}.kind 必须是 human（实际 {raw.get('kind')!r}）；机器/模型/自动身份拒绝", path="$.by.kind")
        ident = raw.get("id")
        name = raw.get("name", ident)
        if not isinstance(ident, str) or not ident.strip() or len(ident) > MAX_BY:
            _err("NF-TBD-006", f"{what}.id 必须是非空具名人类标识（<=120）", path="$.by.id")
        if not isinstance(name, str) or not name.strip() or len(name) > MAX_BY:
            _err("NF-TBD-006", f"{what}.name 必须是非空字符串（<=120）", path="$.by.name")
        ident = ident.strip()
        name = name.strip()
        if MACHINE_RE.search((ident + " " + name).lower()):
            _err("NF-TBD-006", f"{what} 持有机器/模型/自动身份特征；只接受具名人类 principal", path="$.by")
        out: dict[str, Any] = {"id": ident, "kind": "human", "name": name}
        role = raw.get("role")
        if role is not None:
            if not isinstance(role, str) or not role.strip() or len(role) > 80:
                _err("NF-TBD-006", f"{what}.role 必须是非空字符串（<=80）", path="$.by.role")
            out["role"] = role.strip()
        return out
    _err("NF-TBD-006", f"{what} 缺失或类型非法（需具名人类字符串或 {{id,kind:'human',name}} 对象）", path="$.by")
    return {}  # pragma: no cover


def _require_confirm(confirm: Any, by: Any, reason: Any) -> tuple[dict, str]:
    if confirm is not True:
        _err("NF-TBD-006", "缺显式 --confirm：finalize/reopen 是显式收尾/回退动作，必须确认（未写任何文件）", path="$.confirm")
    principal = _normalize_human(by, what="by")
    reason_clean = _clean_reason(reason, required=True)
    assert reason_clean is not None
    return principal, reason_clean


# --------------------------------------------------------------------------- schema helpers

def schema_file_path(name: str) -> Path:
    return schema_dir() / "tbd-draft" / name


def _load_schema(name: str) -> dict:
    import json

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
    main = _load_schema(SCHEMA_FILES["draft"])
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


# --------------------------------------------------------------------------- template

def _validate_template_obj(raw: Any, *, require_schema: bool, path: str = "$.template") -> dict:
    if not isinstance(raw, dict):
        _err("NF-TBD-001", f"模板必须是 JSON 对象（{path}）", path=path)
    allowed = {"schema", "id", "body", "slots"}
    extra = set(raw) - allowed
    if extra:
        _err("NF-TBD-001", f"模板含未知字段：{sorted(extra)}；只允许 schema/id/body/slots", path=path)
    if require_schema and raw.get("schema") != TEMPLATE_SCHEMA:
        _err("NF-TBD-001", f"引用模板文件必须是 schema={TEMPLATE_SCHEMA!r}（实际 {raw.get('schema')!r}）", path=path + ".schema")
    if "schema" in raw and raw.get("schema") != TEMPLATE_SCHEMA:
        _err("NF-TBD-001", f"模板 schema 只能是 {TEMPLATE_SCHEMA!r}", path=path + ".schema")
    tid = raw.get("id")
    if not isinstance(tid, str) or not tid.strip() or len(tid.strip()) > 80:
        _err("NF-TBD-001", "模板 id 必须是非空字符串（<=80）", path=path + ".id")
    tid = tid.strip()
    body = raw.get("body")
    if not isinstance(body, str) or not body.strip() or len(body) > MAX_BODY or "\x00" in body:
        _err("NF-TBD-001", f"模板 body 必须是非空文本（<= {MAX_BODY} 字符、无 NUL）", path=path + ".body")
    if TBD_PREFIX in body:
        _err("NF-TBD-001", "模板 body 不得含保留的 TBD 标记字面 \"[TBD:\"（该字面专用于空槽占位）", path=path + ".body")
    raw_slots = raw.get("slots")
    if not isinstance(raw_slots, list) or not (1 <= len(raw_slots) <= MAX_SLOTS):
        _err("NF-TBD-001", f"模板 slots 必须是 1..{MAX_SLOTS} 个槽位定义的数组", path=path + ".slots")
    slots: list[dict] = []
    seen: set[str] = set()
    for i, sd in enumerate(raw_slots):
        sp = f"{path}.slots[{i}]"
        if not isinstance(sd, dict):
            _err("NF-TBD-001", "槽位定义必须是对象 {name, required}", path=sp)
        extra = set(sd) - {"name", "required"}
        if extra:
            _err("NF-TBD-001", f"槽位定义含未知字段：{sorted(extra)}；只允许 name/required", path=sp)
        name = sd.get("name")
        if not isinstance(name, str) or not SLOT_RE.fullmatch(name):
            _err("NF-TBD-001", f"槽位名非法：{name!r}；需匹配 {SLOT_PATTERN}", path=sp + ".name")
        if name in seen:
            _err("NF-TBD-001", f"槽位名重复：{name}", path=sp + ".name")
        if not isinstance(sd.get("required"), bool):
            _err("NF-TBD-001", f"槽位 {name} 的 required 必须是布尔值", path=sp + ".required")
        seen.add(name)
        slots.append({"name": name, "required": sd["required"]})
    tokens = [m.group(1) for m in TOKEN_RE.finditer(body)]
    residue = TOKEN_RE.sub("", body)
    if "{{" in residue or "}}" in residue:
        _err("NF-TBD-001", "模板 body 含畸形占位符（只支持 {{slot_name}}，slot_name 匹配 " + SLOT_PATTERN + "）", path=path + ".body")
    if not tokens:
        _err("NF-TBD-001", "模板 body 至少必须包含一个 {{slot}} 占位符（否则空槽无法以 [TBD:<slot>] 可见）", path=path + ".body")
    undefined = sorted(set(tokens) - seen)
    if undefined:
        _err("NF-TBD-001", f"模板 body 占位符未在 slots 定义：{undefined}", path=path + ".body")
    unused = sorted(seen - set(tokens))
    if unused:
        _err("NF-TBD-001", f"模板 slots 定义了但 body 未出现占位符的槽：{unused}；每个槽必须在 body 中可见", path=path + ".slots")
    return {"id": tid, "body": body, "slots": slots}


def _template_digest(tpl: dict) -> str:
    return _canonical({"id": tpl["id"], "body": tpl["body"], "slots": tpl["slots"]}, "NF-TBD-001", "模板定义")


def _safe_rel(root: Path, ref: Any, what: str) -> Path:
    if not isinstance(ref, str) or not ref.strip():
        _err("NF-TBD-001", f"{what} 必须是非空 root 相对 POSIX 路径", path=what)
    if "\\" in ref or "://" in ref or ref.startswith("/") or re.match(r"^[A-Za-z]:", ref):
        _err("NF-TBD-001", f"{what}={ref!r} 必须是 root 内相对 POSIX 路径（禁绝对路径/URL/反斜杠）", path=what)
    parts = ref.split("/")
    if any(p in ("", ".", "..") for p in parts):
        _err("NF-TBD-001", f"{what}={ref!r} 不能含空段、. 或 ..", path=what)
    base = Path(root).resolve()
    target = (base / ref).resolve()
    try:
        target.relative_to(base)
    except ValueError:
        _err("NF-TBD-001", f"{what}={ref!r} 越出 root", path=what)
    if not target.is_file():
        _err("NF-TBD-007", f"{what} 指向的模板文件不存在：{ref}（root={root}）", path=what)
    return target


def _resolve_template_input(root: Path, raw: Any) -> tuple[dict, str | None]:
    if not isinstance(raw, dict):
        _err("NF-TBD-001", "create.template 必须是模板对象或 {ref: <root 相对路径>}", path="$.template")
    if "ref" in raw:
        if set(raw) != {"ref"}:
            _err("NF-TBD-001", "template 引用只能形如 {ref: <root 相对路径>}（不得混入内联字段）", path="$.template")
        ref = raw["ref"]
        target = _safe_rel(root, ref, "$.template.ref")
        try:
            data = target.read_bytes()
        except OSError as exc:
            _err("NF-TBD-007", f"模板文件不可读：{ref}: {exc}", path="$.template.ref")
        try:
            doc = loads_strict(data)
        except JsonParseError as exc:
            _err("NF-TBD-001", f"模板文件不是合法严格 JSON：{ref}: {exc}", path="$.template.ref")
        tpl = _validate_template_obj(doc, require_schema=True, path="$.template.ref")
        return tpl, ref
    tpl = _validate_template_obj(raw, require_schema=False, path="$.template")
    return tpl, None


# --------------------------------------------------------------------------- values / slots / rendering

def _validate_fill_value(v: Any, *, path: str = "$.value") -> str:
    if not isinstance(v, str):
        _err("NF-TBD-001", "槽值必须是字符串（数值/布尔/数组/对象拒）", path=path)
    if len(v) > MAX_VALUE:
        _err("NF-TBD-001", f"槽值过长（>{MAX_VALUE} 字符）", path=path)
    if "\x00" in v:
        _err("NF-TBD-001", "槽值不得含 NUL", path=path)
    if not v.strip():
        _err("NF-TBD-002", "槽值不能为空字符串/纯空白（空槽必须保持 state=tbd，不能伪装 filled）；未写任何文件", path=path)
    if TBD_PREFIX in v:
        _err("NF-TBD-002", "filled 槽值不能包含保留的 TBD 标记字面 \"[TBD:\"（会与空槽占位混淆）；未写任何文件", path=path)
    return v


def _normalize_values(template: dict, raw: Any) -> dict[str, str | None]:
    names = [sd["name"] for sd in template["slots"]]
    if raw is None:
        raw = {}
    if not isinstance(raw, dict):
        _err("NF-TBD-001", "values 必须是 {槽名: 非空字符串|null} 对象（省略=全部 TBD）", path="$.values")
    extra = sorted(set(raw) - set(names))
    if extra:
        _err("NF-TBD-001", f"values 含模板未定义的槽：{extra}；模板槽位为 {names}", path="$.values")
    out: dict[str, str | None] = {}
    for name in names:
        if name not in raw or raw[name] is None:
            out[name] = None
        else:
            out[name] = _validate_fill_value(raw[name], path=f"$.values.{name}")
    return out


def _values_from_slots(slots: list[dict]) -> dict[str, str | None]:
    return {s["name"]: (s["value"] if s["state"] == "filled" else None) for s in slots}


def _slots_from_values(template: dict, values: dict[str, str | None]) -> list[dict]:
    out: list[dict] = []
    for sd in template["slots"]:
        name = sd["name"]
        v = values.get(name)
        if v is None:
            out.append({"name": name, "required": sd["required"], "value": None, "state": "tbd", "placeholder": "[TBD:%s]" % name})
        else:
            out.append({"name": name, "required": sd["required"], "value": v, "state": "filled", "placeholder": None})
    return out


def _render_parts(body: str) -> list[dict]:
    parts: list[dict] = []
    pos = 0
    for m in TOKEN_RE.finditer(body):
        if m.start() > pos:
            parts.append({"kind": "literal", "text": body[pos:m.start()]})
        parts.append({"kind": "slot", "slot": m.group(1)})
        pos = m.end()
    if pos < len(body):
        parts.append({"kind": "literal", "text": body[pos:]})
    return parts


def _token_of(slot: dict) -> str:
    return slot["placeholder"] if slot["state"] == "tbd" else slot["value"]


def _render_text(body: str, slots: list[dict]) -> str:
    by_name = {s["name"]: s for s in slots}
    return TOKEN_RE.sub(lambda m: _token_of(by_name[m.group(1)]), body)


def _rendered_digest(text: str) -> str:
    return sha256_hex(text.encode("utf-8"))


def _slots_digest(slots: list[dict]) -> str:
    return _canonical(slots, "NF-TBD-001", "slots")


def _entry_digest(entry: dict) -> str:
    return _canonical({k: v for k, v in entry.items() if k != "entry_digest"}, "NF-TBD-001", "history entry")


def _draft_digest(doc: dict) -> str:
    return _canonical({k: v for k, v in doc.items() if k != "draft_digest"}, "NF-TBD-001", "草稿文档")


def _missing(slots: list[dict]) -> list[str]:
    return [s["name"] for s in slots if s["state"] == "tbd"]


def _make_entry(
    template: dict,
    values: dict[str, str | None],
    *,
    previous_entry_digest: str | None,
    revision: int,
    action: str,
    at: str,
    by: dict,
    reason: str | None,
    slot: str | None = None,
    old_value: str | None = None,
    new_value: str | None = None,
    changed_slots: list[str] | None = None,
    initial_values: dict[str, str | None] | None = None,
) -> dict:
    slots = _slots_from_values(template, values)
    rendered = _render_text(template["body"], slots)
    entry: dict[str, Any] = {
        "revision": revision,
        "action": action,
        "at": at,
        "by": by,
        "reason": reason,
        "slot": slot,
        "old_value": old_value,
        "new_value": new_value,
        "changed_slots": list(changed_slots or []),
        "initial_values": copy.deepcopy(initial_values) if initial_values is not None else None,
        "post_draft": action != "finalize",
        "post_status": "finalized" if action == "finalize" else "draft",
        "post_missing_count": len(_missing(slots)),
        "result_rendered_digest": _rendered_digest(rendered),
        "result_slots_digest": _slots_digest(slots),
        "previous_entry_digest": previous_entry_digest,
    }
    entry["entry_digest"] = _entry_digest(entry)
    return entry


# --------------------------------------------------------------------------- store paths / loading

def _drafts_dir(root: Path) -> Path:
    return Path(root) / DRAFTS_DIR


def _draft_path(root: Path, draft_id: str) -> Path:
    return _drafts_dir(root) / f"{draft_id}.json"


def _rendered_path(root: Path, draft_id: str) -> Path:
    return _drafts_dir(root) / f"{draft_id}.rendered.txt"


def _rel_draft(draft_id: str) -> str:
    return f"{DRAFTS_DIR}/{draft_id}.json"


def _rel_rendered(draft_id: str) -> str:
    return f"{DRAFTS_DIR}/{draft_id}.rendered.txt"


def _load_doc_file(path: Path) -> dict:
    p = Path(path)
    if not p.is_file():
        _err("NF-TBD-007", f"草稿文件不存在：{p}", path=str(p))
    try:
        data = p.read_bytes()
    except OSError as exc:
        _err("NF-TBD-007", f"草稿文件不可读：{p}: {exc}", path=str(p))
    try:
        return loads_strict(data)
    except JsonParseError as exc:
        _err("NF-TBD-003", f"草稿文件不是合法严格 JSON（已被篡改或损坏）：{p}: {exc}", path=str(p))
    return {}  # pragma: no cover


def _load_draft_id(root: Path, draft_id: Any) -> dict:
    if not isinstance(draft_id, str) or not ID_RE.fullmatch(draft_id):
        _err("NF-TBD-001", f"draft id 非法：{draft_id!r}；需 tbd_<16 位小写 hex>（读文件请用 --file/路径）", path="$.id")
    p = _draft_path(Path(root), draft_id)
    if not p.is_file():
        _err("NF-TBD-007", f"草稿不存在：{draft_id}（{p}）", path=str(p))
    return _load_doc_file(p)


def load_draft_ref(root: Path, target: Any = None, file: Any = None, stdin_bytes: bytes | None = None) -> tuple[Any, dict]:
    """只读解析 draft id / 文件路径 / --file / -（stdin）。返回 (doc, source)；完整性由 verify_document 复算。"""
    if target is not None and file is not None:
        _err("NF-TBD-001", "位置参数 draft 与 --file 不能同时给", path="$")
    if target is None and file is None:
        _err("NF-TBD-001", "缺 draft id 或 --file（- 为 stdin）", path="$")
    src = file if file is not None else target
    if src == "-":
        if stdin_bytes is None:
            _err("NF-TBD-001", "未收到 stdin 的草稿 JSON", path="-")
        try:
            doc = loads_strict(stdin_bytes)
        except JsonParseError as exc:
            _err("NF-TBD-003", f"stdin 草稿不是合法严格 JSON（已被篡改或损坏）：{exc}", path="-")
        return doc, {"kind": "stdin", "path": None}
    if file is not None:
        p = Path(str(file))
        return _load_doc_file(p), {"kind": "file", "path": p}
    s = str(target)
    if ID_RE.fullmatch(s):
        return _load_draft_id(root, s), {"kind": "id", "path": _draft_path(root, s)}
    p = Path(s)
    return _load_doc_file(p), {"kind": "file", "path": p}


def _write_state(root: Path, doc: dict) -> None:
    data = doc["rendered_text"].encode("utf-8")
    write_bytes_atomic(_rendered_path(root, doc["id"]), data)
    write_json_atomic(_draft_path(root, doc["id"]), doc, canonical=True)


def _store_backed(root: Path, doc_id: str, source: dict) -> bool:
    if source["kind"] == "id":
        return True
    if source["kind"] == "file" and source.get("path") is not None:
        try:
            return Path(source["path"]).resolve() == _draft_path(root, doc_id).resolve()
        except OSError:
            return False
    return False


# --------------------------------------------------------------------------- verify

def _verify_history(doc: dict, tpl: dict, bad) -> None:
    hist = doc["history"]
    names = [sd["name"] for sd in tpl["slots"]]
    if len(hist) != doc["revision"]:
        bad(f"history 条数 {len(hist)} != revision {doc['revision']}", "$.history")
    assumed: dict[str, str | None] = {n: None for n in names}
    prev_digest: str | None = None
    prev_post: dict | None = None
    for i, e in enumerate(hist):
        p = f"$.history[{i}]"
        if e["revision"] != i + 1:
            bad("history.revision 必须从 1 连续递增", p + ".revision")
        if e["previous_entry_digest"] != prev_digest:
            bad("history previous_entry_digest 链断", p + ".previous_entry_digest")
        if _entry_digest(e) != e["entry_digest"]:
            bad("history entry_digest 复算不符（历史被改）", p + ".entry_digest")
        act = e["action"]
        if i == 0 and act != "create":
            bad("history 第一条必须是 create", p + ".action")
        if i > 0 and act == "create":
            bad("create 只能出现在 history 第一条", p + ".action")
        if act == "create":
            iv = e["initial_values"]
            if not isinstance(iv, dict) or set(iv) != set(names):
                bad("create 记录的 initial_values 必须恰覆盖全部槽名", p + ".initial_values")
            for n in names:
                v = iv.get(n)
                if v is not None and (not isinstance(v, str) or not v.strip() or TBD_PREFIX in v or len(v) > MAX_VALUE or "\x00" in v):
                    bad("create 记录的 initial_values 含非法 filled 值", p + ".initial_values")
                assumed[n] = v
            if e["slot"] is not None or e["old_value"] is not None or e["new_value"] is not None or e["changed_slots"] != []:
                bad("create 记录不得带 slot/old_value/new_value/changed_slots", p)
        elif act == "fill":
            if e["initial_values"] is not None:
                bad("只有 create 记录可有 initial_values", p + ".initial_values")
            if prev_post is None or prev_post["post_status"] != "draft":
                bad("finalized 之后必须先 reopen 才能 fill", p)
            slot = e["slot"]
            if slot not in assumed:
                bad("fill 记录的 slot 不在模板槽位中", p + ".slot")
            if e["changed_slots"] != [slot]:
                bad("fill 记录 changed_slots 必须恰为 [slot]", p + ".changed_slots")
            if e["old_value"] != assumed[slot]:
                bad("fill 记录 old_value 与上一 revision 的槽值不一致", p + ".old_value")
            nv = e["new_value"]
            if not isinstance(nv, str) or not nv.strip() or TBD_PREFIX in nv or len(nv) > MAX_VALUE or "\x00" in nv:
                bad("fill 记录 new_value 必须是非空真实值（不含 [TBD:）", p + ".new_value")
            assumed[slot] = nv
        elif act in ("finalize", "reopen"):
            if e["initial_values"] is not None or e["slot"] is not None or e["old_value"] is not None or e["new_value"] is not None or e["changed_slots"] != []:
                bad(f"{act} 记录不得改槽值/slot/changed_slots", p)
            if any(v is None for v in assumed.values()):
                bad(f"仍有 TBD 空槽时不允许 {act}（finalize 必须全部 filled）", p)
            if act == "finalize":
                if prev_post is not None and prev_post["post_status"] == "finalized":
                    bad("已 finalized 不能再次 finalize（幂等不追加 history）", p)
            else:
                if prev_post is None or prev_post["post_status"] != "finalized":
                    bad("只有 finalized 状态可以 reopen", p)
        else:
            bad(f"未知 action {act!r}", p + ".action")
        slots_now = _slots_from_values(tpl, assumed)
        rendered_now = _render_text(tpl["body"], slots_now)
        missing_now = _missing(slots_now)
        if e["post_missing_count"] != len(missing_now):
            bad("post_missing_count 与历史槽值重算不一致", p + ".post_missing_count")
        if e["result_slots_digest"] != _slots_digest(slots_now):
            bad("result_slots_digest 与历史槽值重算不一致", p + ".result_slots_digest")
        if e["result_rendered_digest"] != _rendered_digest(rendered_now):
            bad("result_rendered_digest 与历史槽值重算不一致", p + ".result_rendered_digest")
        want_status = "finalized" if act == "finalize" else "draft"
        want_draft = act != "finalize"
        if e["post_status"] != want_status or e["post_draft"] is not want_draft:
            bad(f"{act} 记录的 post_status/post_draft 与动作不符", p)
        if act == "finalize" and missing_now:
            bad("finalize 时仍有 TBD 空槽", p)
        prev_digest = e["entry_digest"]
        prev_post = e
    last = hist[-1]
    if last["revision"] != doc["revision"]:
        bad("history 末条 revision 与文档 revision 不符", "$.revision")
    if last["post_draft"] != doc["draft"] or last["post_status"] != doc["status"]:
        bad("文档 draft/status 与 history 末条不一致", "$.status")
    if last["result_rendered_digest"] != doc["rendered_digest"]:
        bad("文档 rendered_digest 与 history 末条不一致", "$.rendered_digest")
    if _slots_digest(doc["slots"]) != last["result_slots_digest"]:
        bad("文档 slots 与 history 末条不一致", "$.slots")
    if doc["created"] != hist[0]["at"] or doc["created_by"] != hist[0]["by"]:
        bad("created/created_by 与 history 首条不一致", "$.created")
    if doc["updated"] != last["at"] or doc["updated_by"] != last["by"]:
        bad("updated/updated_by 与 history 末条不一致", "$.updated")
    if _values_from_slots(doc["slots"]) != assumed:
        bad("文档槽值与 history 重算不一致", "$.slots")


def verify_document(root: Path, doc: Any, *, source_kind: str | None = None, source_path: Path | None = None) -> dict:
    """复算 closed schema / 摘要 / 渲染 / 槽状态 / 历史链 / 渲染产物。任一失败 → NF-TBD-003 exit 3。"""
    checks: dict[str, bool | None] = {
        "schema_valid": None,
        "draft_id": None,
        "template": None,
        "slots_state": None,
        "missing_slots": None,
        "rendered_text": None,
        "rendered_digest": None,
        "draft_status": None,
        "history_chain": None,
        "draft_digest": None,
        "rendered_artifact": None,
    }

    def bad(msg: str, path: str = "$") -> None:
        did = doc.get("id") if isinstance(doc, dict) else None
        _err(
            "NF-TBD-003",
            f"草稿完整性/tamper 校验失败：{msg}；拒绝且零写（不自动修复）",
            path=path,
            result={"verified": False, "draft_id": did, "issues": [{"path": path, "message": msg}], "checks": dict(checks)},
        )

    if not isinstance(doc, dict):
        bad("草稿文档不是 JSON 对象")
    errs = _schema_errors("draft", doc)
    if errs:
        bad(f"closed schema 不符：{_first(errs)}", errs[0].get("path", "$"))
    checks["schema_valid"] = True

    did = doc["id"]
    if not ID_RE.fullmatch(did):
        bad("draft id 形态非法（需 tbd_<16hex>）", "$.id")
    if source_path is not None and Path(source_path).stem != did:
        bad("草稿文件名 stem 与 id 不一致", "$.id")
    checks["draft_id"] = True

    tpl = doc["template"]
    if _canonical({k: v for k, v in tpl.items() if k != "digest"}, "NF-TBD-003", "模板定义") != tpl["digest"]:
        bad("template.digest 与模板定义不符", "$.template.digest")
    try:
        norm = _validate_template_obj({k: v for k, v in tpl.items() if k != "digest"}, require_schema=False, path="$.template")
    except AppError as exc:
        bad(f"模板定义非法：{exc.message}", "$.template")
        norm = {}  # pragma: no cover
    if norm != {k: v for k, v in tpl.items() if k != "digest"}:
        bad("模板定义不是规范化结构", "$.template")
    checks["template"] = True

    tpl_slots = tpl["slots"]
    slots = doc["slots"]
    if [s["name"] for s in slots] != [sd["name"] for sd in tpl_slots]:
        bad("slots 名称/顺序与模板定义不一致", "$.slots")
    for s, sd in zip(slots, tpl_slots):
        if s["required"] != sd["required"]:
            bad(f"槽 {s['name']} 的 required 与模板定义不一致", "$.slots")
        if s["state"] == "tbd":
            if s["value"] is not None or s["placeholder"] != "[TBD:%s]" % s["name"]:
                bad(f"tbd 槽 {s['name']} 必须 value=null 且 placeholder='[TBD:{s['name']}]'", "$.slots")
        else:
            v = s["value"]
            if not isinstance(v, str) or not v.strip() or len(v) > MAX_VALUE or "\x00" in v or TBD_PREFIX in v or s["placeholder"] is not None:
                bad(f"filled 槽 {s['name']} 必须是真实非空值（空字符串/纯空白/含 [TBD: 的值不能伪装 filled），placeholder=null", "$.slots")
    checks["slots_state"] = True

    expected_missing = _missing(slots)
    if doc["missing_slots"] != expected_missing:
        bad("missing_slots 与 state=tbd 的槽不一致", "$.missing_slots")
    checks["missing_slots"] = True

    rendered = _render_text(tpl["body"], slots)
    if rendered != doc["rendered_text"]:
        bad("rendered_text 与模板+槽值重算不一致", "$.rendered_text")
    checks["rendered_text"] = True
    if _rendered_digest(doc["rendered_text"]) != doc["rendered_digest"]:
        bad("rendered_digest 与 rendered_text 的 UTF-8 bytes sha256 不符", "$.rendered_digest")
    checks["rendered_digest"] = True

    if doc["status"] == "draft":
        if doc["draft"] is not True:
            bad("status=draft 时 draft 必须为 true", "$.draft")
    elif doc["status"] == "finalized":
        if doc["draft"] is not False:
            bad("status=finalized 时 draft 必须为 false", "$.draft")
        if expected_missing:
            bad("status=finalized 时不允许存在 tbd 空槽", "$.status")
    else:  # pragma: no cover - schema guards
        bad("未知 status", "$.status")
    checks["draft_status"] = True

    _verify_history(doc, tpl, bad)
    checks["history_chain"] = True

    if _draft_digest(doc) != doc["draft_digest"]:
        bad("draft_digest 复算不符（文档被改）", "$.draft_digest")
    checks["draft_digest"] = True

    artifact: dict[str, Any] = {"checked": False, "path": None, "exists": False, "digest_matches": None, "bytes": None}
    if source_kind in ("id", "file"):
        if source_kind == "id":
            apath = _rendered_path(Path(root), did)
        else:
            assert source_path is not None
            apath = Path(source_path).parent / f"{did}.rendered.txt"
        try:
            display = apath.resolve().relative_to(Path(root).resolve()).as_posix()
        except ValueError:
            display = str(apath)
        artifact["path"] = display
        exists = apath.is_file()
        artifact["exists"] = exists
        if exists:
            try:
                data = apath.read_bytes()
            except OSError as exc:
                bad(f"渲染产物不可读：{exc}", display)
                data = b""  # pragma: no cover
            artifact["bytes"] = len(data)
            digest_ok = sha256_hex(data) == doc["rendered_digest"]
            try:
                text_ok = data.decode("utf-8") == doc["rendered_text"]
            except UnicodeDecodeError:
                text_ok = False
            artifact["digest_matches"] = bool(digest_ok and text_ok)
            if not (digest_ok and text_ok):
                bad("渲染产物文件与 rendered_digest/rendered_text 不符（渲染稿被改）", display)
            artifact["checked"] = True
            checks["rendered_artifact"] = True
        elif source_kind == "id":
            bad("渲染产物文件缺失（store 内草稿必须伴随 <id>.rendered.txt）", display)

    res: dict[str, Any] = {
        "schema": VERIFY_SCHEMA,
        "draft_id": did,
        "verified": True,
        "issues": [],
        "checks": checks,
        "draft_digest": doc["draft_digest"],
        "rendered_digest": doc["rendered_digest"],
        "revision": doc["revision"],
        "draft": doc["draft"],
        "status": doc["status"],
        "missing_slots": list(doc["missing_slots"]),
        "history_count": len(doc["history"]),
        "rendered_artifact": artifact,
    }
    res["verify_digest"] = _canonical(res, "NF-TBD-003", "verify result")
    return res


def _load_verified(root: Path, draft_id: Any) -> tuple[dict, dict, dict]:
    doc = _load_draft_id(root, draft_id)
    ver = verify_document(root, doc, source_kind="id", source_path=_draft_path(root, doc["id"]))
    return doc, ver, {"kind": "id", "path": _draft_path(root, doc["id"])}


# --------------------------------------------------------------------------- gate

def _gate_texts(doc: dict, missing: list[str], deliverable: bool) -> tuple[str, str]:
    did = doc["id"]
    if missing:
        reason = "draft 仍有 %d 个 TBD 空槽：%s；空槽以明文占位可见，不能冒充成品，不可交付" % (len(missing), ", ".join(missing))
        fix = "用 nf tbd-draft fill %s --slot <槽名> --value <非空真实值> --by <具名人类> 逐槽补全空槽：[%s]（每次一槽）；全部 filled 后仍需显式 nf tbd-draft finalize %s --confirm --by <具名人类> --reason <原因>" % (did, ", ".join(missing), did)
        return reason, fix
    if not deliverable:
        reason = "全部槽已 filled，但稿件仍是 draft（draft=true/status=draft，尚未显式 finalize）；草稿不能当成品交付"
        fix = "nf tbd-draft finalize %s --confirm --by <具名人类> --reason <原因>（显式收尾后才可交付）" % did
        return reason, fix
    reason = "finalized：draft=false/status=finalized 且无 TBD 空槽（revision %d）；gate 判定可交付" % doc["revision"]
    fix = "交付衔接 V7-08：把 delivery_manifest 写成清单 JSON，nf delivery-receipt deliver <已 released/closed 生产单> --manifest <清单> --base-dir <root>/tbd-drafts --by <具名人类> --reason <原因> --confirm（本 gate 只读，不签发回执）"
    return reason, fix


def build_gate(root: Path, doc: dict, *, check_manifest: bool) -> dict:
    missing = list(doc["missing_slots"])
    required_missing = [s["name"] for s in doc["slots"] if s["state"] == "tbd" and s["required"]]
    optional_missing = [s["name"] for s in doc["slots"] if s["state"] == "tbd" and not s["required"]]
    deliverable = bool(doc["status"] == "finalized" and doc["draft"] is False and not missing)
    blocked = not deliverable
    reason, fix = _gate_texts(doc, missing, deliverable)
    manifest: dict | None = None
    receipt: dict[str, Any] = {
        "compatible_with": "nf-delivery-receipt/1",
        "manifest_interface_checked": False,
        "receipt_issued": False,
        "note": "blocked：草稿未 finalized 或仍有 TBD 空槽，不提供交付清单；不得签发交付回执（V7-08 delivery-receipt 仍需 released/closed 生产单）。",
    }
    if deliverable:
        nbytes = len(doc["rendered_text"].encode("utf-8"))
        files = [{"path": f"{doc['id']}.rendered.txt", "digest": doc["rendered_digest"], "bytes": nbytes, "role": "tbd-draft-rendered"}]
        manifest = {"files": files, "base_dir": DRAFTS_DIR}
        if check_manifest:
            from . import delivery_receipt as _delivery

            try:
                _base, parsed = _delivery._collect_manifest_files(copy.deepcopy(files), _drafts_dir(Path(root)))
            except AppError as exc:
                _err("NF-TBD-003", f"delivery_manifest 未经 V7-08 清单解析器核对（渲染产物与摘要不符？）：{exc.message}", path="$.delivery_manifest")
                parsed = []
            if parsed != files:
                _err("NF-TBD-003", "delivery_manifest 经 V7-08 清单解析器核对后与声明不一致", path="$.delivery_manifest")
            receipt["manifest_interface_checked"] = True
            receipt["note"] = (
                "delivery_manifest 已用 V7-08 delivery_receipt 清单解析器按 <root>/tbd-drafts 下真实渲染产物 bytes 核对（path/digest/bytes/role 一致）；"
                "可直接作为 nf delivery-receipt deliver 的 --manifest 清单（--base-dir <root>/tbd-drafts）。gate 只读、不签发回执；"
                "V7-08 仍需 released/closed 生产单与显式 --confirm/--by/--reason。"
            )
        else:
            receipt["note"] = (
                "delivery_manifest 按文档 rendered_text 计算（path/digest/bytes/role）；本次来源不是 store 中的 draft id（或未核对 store 渲染产物），"
                "manifest_interface_checked=false。要交付请对 store 中该 draft id 运行 gate/finalize 后再取清单；gate 只读、不签发回执。"
            )
    gate: dict[str, Any] = {
        "schema": GATE_SCHEMA,
        "draft_id": doc["id"],
        "draft_digest": doc["draft_digest"],
        "revision": doc["revision"],
        "draft": doc["draft"],
        "status": doc["status"],
        "deliverable": deliverable,
        "blocked": blocked,
        "missing_slots": missing,
        "required_missing": required_missing,
        "optional_missing": optional_missing,
        "reason": reason,
        "fix": fix,
        "delivery_manifest": manifest,
        "delivery_receipt": receipt,
    }
    gate["gate_digest"] = _canonical(gate, "NF-TBD-003", "gate report")
    return gate


# --------------------------------------------------------------------------- incremental evidence

def _incremental_evidence(before_slots: list[dict], after_slots: list[dict], body: str, target: str) -> dict:
    parts = _render_parts(body)
    before_by = {s["name"]: s for s in before_slots}
    after_by = {s["name"]: s for s in after_slots}
    all_changes: list[dict] = []
    unchanged_segments = 0
    literal_segments = 0
    for i, part in enumerate(parts):
        if part["kind"] == "literal":
            literal_segments += 1
            continue
        n = part["slot"]
        b = _token_of(before_by[n])
        a = _token_of(after_by[n])
        if a == b:
            unchanged_segments += 1
        else:
            all_changes.append({"segment": i, "slot": n, "before": b, "after": a})
    changed_names = [s["name"] for s in after_slots if before_by[s["name"]] != s]
    unchanged_names = [s["name"] for s in after_slots if before_by[s["name"]] == s]
    limited = len(all_changes) > 32
    return {
        "target_slot": target,
        "changed_slots": changed_names,
        "unchanged_slots": unchanged_names,
        "literal_segments": literal_segments,
        "literal_segments_unchanged": True,
        "non_target_slots_unchanged": all(c["slot"] == target for c in all_changes) and changed_names == [target],
        "changed_render_segments": len(all_changes),
        "unchanged_render_segments": unchanged_segments,
        "changes_truncated": limited,
        "changes": all_changes[:32],
        "slots_digest_before": _slots_digest(before_slots),
        "slots_digest_after": _slots_digest(after_slots),
        "rendered_digest_before": _rendered_digest(_render_text(body, before_slots)),
        "rendered_digest_after": _rendered_digest(_render_text(body, after_slots)),
    }


# --------------------------------------------------------------------------- action result

def _action_result(
    root: Path,
    action: str,
    doc: dict,
    *,
    already: bool,
    written: bool,
    previous_revision: int | None,
    previous_draft_digest: str | None,
    changed_slots: list[str],
    incremental: dict | None,
    check_manifest: bool,
    by: dict,
    at: str,
    reason: str | None,
) -> dict:
    gate = build_gate(root, doc, check_manifest=check_manifest)
    res: dict[str, Any] = {
        "schema": ACTION_SCHEMA,
        "action": action,
        "already": bool(already),
        "written": bool(written),
        "changed": bool(written),
        "draft_id": doc["id"],
        "revision": doc["revision"],
        "previous_revision": previous_revision,
        "previous_draft_digest": previous_draft_digest,
        "draft_digest": doc["draft_digest"],
        "rendered_digest": doc["rendered_digest"],
        "rendered_text": doc["rendered_text"],
        "draft": doc["draft"],
        "status": doc["status"],
        "missing_slots": list(doc["missing_slots"]),
        "slots": copy.deepcopy(doc["slots"]),
        "changed_slots": list(changed_slots),
        "path": _rel_draft(doc["id"]),
        "rendered_path": _rel_rendered(doc["id"]),
        "by": by,
        "at": at,
        "reason": reason,
        "incremental": incremental,
        "gate": gate,
    }
    return res


def _self_check_draft(doc: dict) -> None:
    errs = _schema_errors("draft", doc)
    if errs:  # pragma: no cover - engine guard
        _err("NF-TBD-001", f"写入前自检 closed schema 失败：{_first(errs)}")
    verify_document(Path("."), doc, source_kind=None, source_path=None)


# --------------------------------------------------------------------------- create

def create_draft(root: Path, payload: Any, *, by: Any = None, at: Any = None) -> dict:
    root = Path(root)
    if not isinstance(payload, dict):
        _err("NF-TBD-001", "create 草稿必须是 JSON 对象 {template, values?}", path="$")
    extra = set(payload) - {"template", "values"}
    if extra:
        _err("NF-TBD-001", f"create 草稿含未知字段：{sorted(extra)}；只接受 template 与 values（id/schema/slots/digest 由 engine 派生）", path="$")
    if "template" not in payload:
        _err("NF-TBD-001", "create 草稿必须含 template（内联模板对象或 {ref: <root 相对路径>}）", path="$")
    principal = _normalize_human(by, what="by")
    created = _at_at(at)
    tpl, template_ref = _resolve_template_input(root, payload.get("template"))
    values = _normalize_values(tpl, payload.get("values"))
    tpl_digest = _template_digest(tpl)
    tpl_stored = {"id": tpl["id"], "digest": tpl_digest, "body": tpl["body"], "slots": tpl["slots"]}
    slots = _slots_from_values(tpl, values)
    rendered = _render_text(tpl["body"], slots)
    if len(rendered) > MAX_RENDERED:
        _err("NF-TBD-001", f"渲染结果超长（{len(rendered)} > {MAX_RENDERED} 字符）；缩短模板/值", path="$.template.body")
    doc: dict[str, Any] = {
        "schema": DRAFT_SCHEMA,
        "id": "tbd_pending",
        "template": tpl_stored,
        "template_ref": template_ref,
        "slots": slots,
        "rendered_text": rendered,
        "rendered_digest": _rendered_digest(rendered),
        "draft": True,
        "status": "draft",
        "missing_slots": _missing(slots),
        "revision": 1,
        "history": [],
        "created": created,
        "created_by": principal,
        "updated": created,
        "updated_by": principal,
    }
    seed = {"template_digest": tpl_digest, "template_ref": template_ref, "slots": slots, "created": created, "by": principal}
    did = "tbd_" + _canonical(seed, "NF-TBD-001", "create seed")[:16]
    doc["id"] = did
    entry = _make_entry(
        tpl,
        values,
        previous_entry_digest=None,
        revision=1,
        action="create",
        at=created,
        by=principal,
        reason=None,
        initial_values={n: values.get(n) for n in [sd["name"] for sd in tpl["slots"]]},
    )
    doc["history"] = [entry]
    doc["draft_digest"] = _draft_digest(doc)
    errs = _schema_errors("draft", doc)
    if errs:  # pragma: no cover - engine guard
        _err("NF-TBD-001", f"create 自检 closed schema 失败：{_first(errs)}")
    verify_document(root, doc, source_kind=None, source_path=None)

    dest = _draft_path(root, did)
    if dest.exists():
        existing = _load_doc_file(dest)
        if existing == doc:
            return _action_result(
                root, "create", existing, already=True, written=False, previous_revision=1,
                previous_draft_digest=existing["draft_digest"], changed_slots=[], incremental=None,
                check_manifest=True, by=principal, at=created, reason=None,
            )
        _err("NF-TBD-008", f"目标草稿文件已存在且内容不同：{dest}（拒绝覆盖，未写任何文件）", path=str(dest))
    _write_state(root, doc)
    return _action_result(
        root, "create", doc, already=False, written=True, previous_revision=None, previous_draft_digest=None,
        changed_slots=[], incremental=None, check_manifest=True, by=principal, at=created, reason=None,
    )


# --------------------------------------------------------------------------- fill

def fill_draft(root: Path, draft_id: Any, slot: Any, value: Any, *, by: Any = None, reason: Any = None, at: Any = None) -> dict:
    root = Path(root)
    principal = _normalize_human(by, what="by")
    ts = _at_at(at)
    reason_clean = _clean_reason(reason, required=False)
    if not isinstance(slot, str) or not SLOT_RE.fullmatch(slot):
        _err("NF-TBD-001", f"槽名非法：{slot!r}；需匹配 {SLOT_PATTERN}（一次只填一个槽）", path="$.slot")
    value = _validate_fill_value(value, path="$.value")
    doc, _ver, _src = _load_verified(root, draft_id)
    names = [sd["name"] for sd in doc["template"]["slots"]]
    if slot not in names:
        _err("NF-TBD-001", f"未知槽：{slot!r}；模板 {doc['template']['id']} 的槽为 {names}（未写任何文件）", path="$.slot")
    if doc["status"] == "finalized" or doc["draft"] is not True:
        _err(
            "NF-TBD-005",
            f"稿件 {doc['id']} 已 finalized（draft=false）；不能直接 fill 改值，必须先 nf tbd-draft reopen {doc['id']} --confirm --by <人> --reason <原因>（未写任何文件）",
            path="$.status",
            result={"draft_id": doc["id"], "written": False, "draft": doc["draft"], "status": doc["status"], "revision": doc["revision"], "draft_digest": doc["draft_digest"]},
        )
    cur = next(s for s in doc["slots"] if s["name"] == slot)
    if cur["state"] == "filled" and cur["value"] == value:
        return _action_result(
            root, "fill", doc, already=True, written=False, previous_revision=doc["revision"],
            previous_draft_digest=doc["draft_digest"], changed_slots=[], incremental=None,
            check_manifest=True, by=principal, at=ts, reason=reason_clean,
        )
    new = copy.deepcopy(doc)
    before_slots = copy.deepcopy(doc["slots"])
    old_value = cur["value"] if cur["state"] == "filled" else None
    for s in new["slots"]:
        if s["name"] == slot:
            s["value"] = value
            s["state"] = "filled"
            s["placeholder"] = None
    new["rendered_text"] = _render_text(new["template"]["body"], new["slots"])
    if len(new["rendered_text"]) > MAX_RENDERED:
        _err("NF-TBD-001", f"渲染结果超长（>{MAX_RENDERED} 字符）；缩短该槽值（未写任何文件）", path="$.value")
    new["rendered_digest"] = _rendered_digest(new["rendered_text"])
    new["missing_slots"] = _missing(new["slots"])
    new["revision"] = doc["revision"] + 1
    new["updated"] = ts
    new["updated_by"] = principal
    values_after = _values_from_slots(new["slots"])
    entry = _make_entry(
        new["template"], values_after, previous_entry_digest=doc["history"][-1]["entry_digest"], revision=new["revision"],
        action="fill", at=ts, by=principal, reason=reason_clean, slot=slot, old_value=old_value, new_value=value, changed_slots=[slot],
    )
    new["history"].append(entry)
    new["draft_digest"] = _draft_digest(new)
    _self_check_draft(new)
    incremental = _incremental_evidence(before_slots, new["slots"], new["template"]["body"], slot)
    _write_state(root, new)
    return _action_result(
        root, "fill", new, already=False, written=True, previous_revision=doc["revision"],
        previous_draft_digest=doc["draft_digest"], changed_slots=[slot], incremental=incremental,
        check_manifest=True, by=principal, at=ts, reason=reason_clean,
    )


# --------------------------------------------------------------------------- finalize / reopen

def finalize_draft(root: Path, draft_id: Any, *, confirm: Any = False, by: Any = None, reason: Any = None, at: Any = None) -> dict:
    root = Path(root)
    principal, reason_clean = _require_confirm(confirm, by, reason)
    ts = _at_at(at)
    doc, _ver, _src = _load_verified(root, draft_id)
    if doc["status"] == "finalized" and doc["draft"] is False and not doc["missing_slots"]:
        return _action_result(
            root, "finalize", doc, already=True, written=False, previous_revision=doc["revision"],
            previous_draft_digest=doc["draft_digest"], changed_slots=[], incremental=None,
            check_manifest=True, by=principal, at=ts, reason=reason_clean,
        )
    if doc["missing_slots"]:
        _err(
            "NF-TBD-004",
            f"不能 finalize：{doc['id']} 仍有 {len(doc['missing_slots'])} 个 TBD 空槽：{doc['missing_slots']}；空槽未填满的草稿不能标成品/交付（未写任何文件）",
            path="$.missing_slots",
            result={
                "action": "finalize", "failed": True, "finalized": False, "written": False, "draft_id": doc["id"],
                "draft": doc["draft"], "status": doc["status"], "revision": doc["revision"],
                "draft_digest": doc["draft_digest"], "missing_slots": list(doc["missing_slots"]),
                "required_missing": [s["name"] for s in doc["slots"] if s["state"] == "tbd" and s["required"]],
            },
        )
    new = copy.deepcopy(doc)
    new["draft"] = False
    new["status"] = "finalized"
    new["missing_slots"] = []
    new["revision"] = doc["revision"] + 1
    new["updated"] = ts
    new["updated_by"] = principal
    values = _values_from_slots(new["slots"])
    entry = _make_entry(
        new["template"], values, previous_entry_digest=doc["history"][-1]["entry_digest"], revision=new["revision"],
        action="finalize", at=ts, by=principal, reason=reason_clean, changed_slots=[],
    )
    new["history"].append(entry)
    new["draft_digest"] = _draft_digest(new)
    _self_check_draft(new)
    _write_state(root, new)
    return _action_result(
        root, "finalize", new, already=False, written=True, previous_revision=doc["revision"],
        previous_draft_digest=doc["draft_digest"], changed_slots=[], incremental=None,
        check_manifest=True, by=principal, at=ts, reason=reason_clean,
    )


def reopen_draft(root: Path, draft_id: Any, *, confirm: Any = False, by: Any = None, reason: Any = None, at: Any = None) -> dict:
    root = Path(root)
    principal, reason_clean = _require_confirm(confirm, by, reason)
    ts = _at_at(at)
    doc, _ver, _src = _load_verified(root, draft_id)
    if doc["status"] != "finalized" or doc["draft"] is not False:
        _err(
            "NF-TBD-005",
            f"只有 finalized 稿件可以 reopen；{doc['id']} 当前 status={doc['status']!r}/draft={doc['draft']}（已是 draft，无需 reopen；未写任何文件）",
            path="$.status",
            result={"draft_id": doc["id"], "action": "reopen", "failed": True, "written": False, "draft": doc["draft"], "status": doc["status"], "revision": doc["revision"], "draft_digest": doc["draft_digest"]},
        )
    new = copy.deepcopy(doc)
    new["draft"] = True
    new["status"] = "draft"
    new["revision"] = doc["revision"] + 1
    new["updated"] = ts
    new["updated_by"] = principal
    values = _values_from_slots(new["slots"])
    entry = _make_entry(
        new["template"], values, previous_entry_digest=doc["history"][-1]["entry_digest"], revision=new["revision"],
        action="reopen", at=ts, by=principal, reason=reason_clean, changed_slots=[],
    )
    new["history"].append(entry)
    new["draft_digest"] = _draft_digest(new)
    _self_check_draft(new)
    _write_state(root, new)
    return _action_result(
        root, "reopen", new, already=False, written=True, previous_revision=doc["revision"],
        previous_draft_digest=doc["draft_digest"], changed_slots=[], incremental=None,
        check_manifest=True, by=principal, at=ts, reason=reason_clean,
    )


# --------------------------------------------------------------------------- read commands

def _prepare_read(root: Path, target: Any, file: Any, stdin_bytes: bytes | None) -> tuple[dict, dict, dict]:
    doc, source = load_draft_ref(root, target, file, stdin_bytes=stdin_bytes)
    ver = verify_document(root, doc, source_kind=source["kind"], source_path=source.get("path"))
    return doc, source, ver


def show_draft(root: Path, target: Any = None, file: Any = None, stdin_bytes: bytes | None = None) -> dict:
    root = Path(root)
    doc, source, ver = _prepare_read(root, target, file, stdin_bytes)
    gate = build_gate(root, doc, check_manifest=_store_backed(root, doc["id"], source) and ver["rendered_artifact"]["checked"] is True)
    res: dict[str, Any] = {
        "schema": SHOW_SCHEMA,
        "draft_id": doc["id"],
        "draft_digest": doc["draft_digest"],
        "revision": doc["revision"],
        "document": copy.deepcopy(doc),
        "gate": gate,
        "verify": ver,
    }
    res["show_digest"] = _canonical(res, "NF-TBD-003", "show result")
    return res


def gate_draft(root: Path, target: Any = None, file: Any = None, stdin_bytes: bytes | None = None) -> dict:
    root = Path(root)
    doc, source, _ver = _prepare_read(root, target, file, stdin_bytes)
    return build_gate(root, doc, check_manifest=_store_backed(root, doc["id"], source) and _ver["rendered_artifact"]["checked"] is True)


def verify_draft(root: Path, target: Any = None, file: Any = None, stdin_bytes: bytes | None = None) -> dict:
    root = Path(root)
    _doc, _source, ver = _prepare_read(root, target, file, stdin_bytes)
    return ver

