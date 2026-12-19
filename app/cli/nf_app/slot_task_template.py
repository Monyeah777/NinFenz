"""V7-65 槽位任务模板 · nf-slot-task-template/1 + nf-slot-task-instance/1 纯 Python 引擎。

- 模板 = 可复用槽位任务定义（nf-slot-task-template/1）：id/name/template_version(SemVer)/
  slot_kind/prompt{version?,text,placeholders[]}/constraints[]/output_schema(真实 JSON Schema)/
  created_at/by/template_digest；只存任务定义：publish 的 closed 定义不接受文档正文/候选/旧输出字段。
- publish：读定义文件 nf-slot-task-template-publish/1 -> 校验 prompt 占位/约束/真实 Draft 2020-12
  object schema -> 写 slot-task-templates/<name>/<version>.json（canonical JSON+LF，原子写）。
  同 name@version 同内容幂等 already，异内容/损坏 -> NF-STT-005 不覆盖；新版本另写文件，旧版字节不动。
- list/show/diff：只读；多版本按 SemVer 排序可辨；diff 结构化列 prompt/constraints/output_schema/slot_kind 变化。
- instantiate：按 name@VERSION 取模板（先 verify），读 --root 内真实新文档 slot-task-docs/... 与 --variables
  JSON，用 --slot-id + 变量替换 prompt 占位（缺/未知/残留占位/非法值/坏 schema 拒绝），写
  slot-task-instances/<sti_id>.json；template_ref 钉 name/version/digest，constraints/output_schema 原样复制，
  doc_ref 只存新文档 path/digest（不存正文），不带旧文档正文/旧候选/旧输出。
- verify：独立复算 closed schema/id/digest/SemVer/prompt 占位/constraints/output_schema；实例还复算
  template_ref pin、模板文件（缺失/改/坏 -> stale）、doc_ref（缺失/改 -> stale）、variables/prompt/
  constraints/output_schema 与模板成套；tamper -> invalid NF-STT-003；--expect-digest 不符 -> stale NF-STT-004。
- 纯 Python CLI；未接 Rust op / capability-registry / MCP / Studio / TUI。
"""
from __future__ import annotations

import copy
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ._lazy_jsonschema import Draft202012Validator, schema_error

from .canonical import JsonParseError, canonical_bytes, digest, loads_strict, sha256_hex
from .errors import AppError
from .io_utils import write_bytes_atomic
from .paths import schema_dir

TEMPLATE_SCHEMA = "nf-slot-task-template/1"
DEFINITION_SCHEMA = "nf-slot-task-template-publish/1"
INSTANCE_SCHEMA = "nf-slot-task-instance/1"
PUBLISH_SCHEMA = "nf-slot-task-template-publish-result/1"
SHOW_SCHEMA = "nf-slot-task-template-show/1"
DIFF_SCHEMA = "nf-slot-task-template-diff/1"
VERIFY_SCHEMA = "nf-slot-task-template-verify/1"
LIST_SCHEMA = "nf-slot-task-template-list/1"
INSTANCES_SCHEMA = "nf-slot-task-instance-list/1"
INSTANTIATE_SCHEMA = "nf-slot-task-instance-create-result/1"

TEMPLATES_DIR = "slot-task-templates"
INSTANCES_DIR = "slot-task-instances"
DOCS_DIR = "slot-task-docs"
DRAFT = "https://json-schema.org/draft/2020-12/schema"
DRAFT_HASH = DRAFT + "#"

SCHEMA_FILES = {
    "template": "nf-slot-task-template.schema.json",
    "definition": "nf-slot-task-definition.schema.json",
    "instance": "nf-slot-task-instance.schema.json",
    "publish": "nf-slot-task-template-publish-result.schema.json",
    "show": "nf-slot-task-template-show.schema.json",
    "diff": "nf-slot-task-template-diff.schema.json",
    "verify": "nf-slot-task-template-verify.schema.json",
    "list": "nf-slot-task-template-list.schema.json",
    "instances": "nf-slot-task-instance-list.schema.json",
    "instantiate": "nf-slot-task-instance-create-result.schema.json",
}

NAME_RE = re.compile(r"^[a-z][a-z0-9-]{0,62}$")
SLOT_KIND_RE = re.compile(r"^[a-z][a-z0-9_]{0,39}$")
SLOT_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,47}$")
BY_RE = re.compile(r"^human:[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
AT_RE = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z$")
HEX_RE = re.compile(r"^[0-9a-f]{64}$")
TEMPLATE_ID_RE = re.compile(r"^stt_[0-9a-f]{16}$")
INSTANCE_ID_RE = re.compile(r"^sti_[0-9a-f]{16}$")
PROMPT_VERSION_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,31}$")
PLACEHOLDER_NAME_RE = re.compile(r"^[a-z][a-z0-9_]{0,31}$")
PLACEHOLDER_RE = re.compile(r"\{\{([a-z][a-z0-9_]{0,31})\}\}")
CONSTRAINT_ID_RE = re.compile(r"^[a-z][a-z0-9_]{0,31}$")
FIELD_RE = re.compile(r"^/[^\x00-\x1f]{0,119}$")
DOC_PATH_RE = re.compile(
    r"^slot-task-docs/[A-Za-z0-9][A-Za-z0-9._-]{0,62}(?:/[A-Za-z0-9][A-Za-z0-9._-]{0,62}){0,3}\.(?:md|txt)$"
)
SEMVER_RE = re.compile(
    r"^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)"
    r"(?:-((?:0|[1-9][0-9]*|[0-9]*[A-Za-z-][0-9A-Za-z-]*)(?:\.(?:0|[1-9][0-9]*|[0-9]*[A-Za-z-][0-9A-Za-z-]*))*))?"
    r"(?:\+([0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?$"
)

CONSTRAINT_KINDS = ("max_chars", "min_chars", "max_words", "min_words", "required_field", "pattern", "enum")
LENGTH_KINDS = ("max_chars", "min_chars", "max_words", "min_words")

MAX_PROMPT_CHARS = 8000
MAX_RESOLVED_PROMPT = 20000
MAX_PLACEHOLDERS = 20
MAX_CONSTRAINTS = 20
MAX_LIMIT = 100000
MAX_PATTERN = 200
MAX_VARIABLE_VALUE = 4000
MAX_DOC_BYTES = 1024 * 1024

_FIX = {
    "NF-STT-001": "按 nf slot-template --help 与 app/schema/slot_task_template/ closed schema 修正输入：publish 只接受 nf-slot-task-template-publish/1 定义（name 小写字母开头；template_version 合法 SemVer MAJOR.MINOR.PATCH，可带 -prerelease/+build，拒绝 v 前缀/前导零/缺段；slot_kind；prompt.version?+text+placeholders[] 与正文 {{name}} 精确一致且无畸形占位；constraints[] 复用 V7-56 7 类 kind+id+field 语义；output_schema 为 Draft 2020-12 合法 object schema 且 properties 非空；created_at UTC；by human:<name>）；instantiate 的模板引用 NAME@VERSION 合法、--slot-id 合法、--doc 为 slot-task-docs/...md|txt、--variables 为对象且键集恰好等于 prompt.placeholders（缺/未知变量、空值、含 {{ 或 }}、残留占位、slot_id 冲突均拒）；diff 仅两个不同版本；verify 目标为 NAME@VERSION 或 sti_<16hex>，--expect-digest 为 64 位小写 hex",
    "NF-STT-002": "核对 --root 与 root 相对路径：slot-task-templates/<name>/<version>.json、slot-task-instances/<sti_id>.json、slot-task-docs/<doc>.md|txt、发布定义/变量文件必须存在、是普通文件且可读；严格 JSON（禁 BOM/重复键/浮点）；缺失/坏文件不创建不编造；读取失败零写",
    "NF-STT-003": "不要手改 slot-task-templates/*/*.json 或 slot-task-instances/*.json；用 nf slot-template verify [NAME@VERSION|sti_id] 看 issues[].code/path 定位：closed schema/id 公式/template_digest 或 instance_digest/SemVer/prompt 占位/constraints/output_schema 任一被改都会 invalid；实例还要求 template_ref 钉住的版本与 digest 的模板存在且完整、variables 渲染出的 prompt 与实例 prompt 一致、constraints/output_schema 与模板原样一致；本工具不自动修复不重建",
    "NF-STT-004": "stale：--expect-digest 不符（expected_digest_mismatch），或实例 pin 的模板文件被外部改/坏/缺失（template_changed/template_missing），或 doc_ref 的新文档被外部改/缺失（doc_changed/doc_missing）；verify 报 stale、CLI exit3，零写；请人工核对后重新 instantiate 新实例（旧实例保留），stale 不自动重试不自动修复",
    "NF-STT-005": "冲突/覆盖拒绝（零写）：同一 name@version 的模板文件已存在但内容不同/损坏（同版本不可变，旧版字节不改），或同一 sti_ id 的实例文件已存在但内容不同/损坏；请提升 SemVer 版本（新版本另写文件）或换 --slot-id/--variables/--doc/--at 生成新实例；损坏文件从备份恢复",
}


def _err(code: str, message: str, *, path: str | None = None, result: Any = None) -> None:
    raise AppError(code, message=message, fix=_FIX.get(code, "按 nf slot-template --help 使用"), path=path, result=result)


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _valid_at(value: Any) -> bool:
    if not isinstance(value, str) or not AT_RE.fullmatch(value):
        return False
    try:
        datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ")
    except ValueError:
        return False
    return True


# --------------------------------------------------------------------------- schema validation

_VALIDATORS: dict[str, Draft202012Validator] = {}


def _validator(key: str) -> Draft202012Validator:
    v = _VALIDATORS.get(key)
    if v is None:
        path = schema_dir() / "slot_task_template" / SCHEMA_FILES[key]
        v = Draft202012Validator(loads_strict(path.read_bytes()))
        _VALIDATORS[key] = v
    return v


def _epath(err: Any) -> str:
    out = "$"
    for part in list(err.absolute_path):
        out += "[" + str(part) + "]" if isinstance(part, int) else "." + str(part)
    return out


def _schema_issues(key: str, doc: Any, limit: int = 30) -> list[dict]:
    errs = sorted(_validator(key).iter_errors(doc), key=lambda e: (_epath(e), e.message))
    return [{"code": "schema_invalid", "path": _epath(e), "reason": str(e.message)[:300]} for e in errs[:limit]]


def _schema_check(key: str, doc: Any, what: str, code: str = "NF-STT-001") -> None:
    issues = _schema_issues(key, doc)
    if issues:
        f = issues[0]
        _err(code, "%s 不符合 closed schema：%s %s" % (what, f["path"], f["reason"]), path=f["path"])


# --------------------------------------------------------------------------- io helpers

def _read_file(path: Path, what: str, code: str = "NF-STT-002") -> bytes:
    p = Path(path)
    try:
        if p.is_symlink() or not p.is_file():
            _err(code, "%s 不存在或不是普通文件: %s" % (what, p), path=str(p))
        return p.read_bytes()
    except OSError as exc:
        _err(code, "%s 不可读: %s" % (what, exc), path=str(p))
    return b""  # pragma: no cover


def _parse_strict(raw: bytes, what: str, code: str = "NF-STT-002") -> Any:
    try:
        return loads_strict(raw)
    except JsonParseError as exc:
        _err(code, "%s 坏 JSON（严格模式禁 BOM/重复键/浮点）: %s" % (what, exc))
    return None  # pragma: no cover


def _input_path(rootp: Path, raw: Any, what: str) -> Path:
    if not isinstance(raw, str) or not raw.strip():
        _err("NF-STT-001", "%s 路径缺失或为空" % what)
    p = Path(raw).expanduser()
    return p if p.is_absolute() else (Path(rootp) / p)


def _read_json_input(rootp: Path, raw: Any, what: str) -> Any:
    p = _input_path(rootp, raw, what)
    rawb = _read_file(p, what, code="NF-STT-002")
    return _parse_strict(rawb, what, code="NF-STT-002")


def _template_rel(name: str, version: str) -> str:
    return TEMPLATES_DIR + "/" + name + "/" + version + ".json"


def _instance_rel(iid: str) -> str:
    return INSTANCES_DIR + "/" + iid + ".json"


def _parse_ref(ref: Any) -> tuple[str, str]:
    if not isinstance(ref, str) or ref.count("@") != 1:
        _err("NF-STT-001", "模板引用必须为 NAME@VERSION（如 outline-slot@1.1.0；实际 %r）" % (ref,), path="$.template")
    name, version = ref.split("@", 1)
    if not NAME_RE.fullmatch(name):
        _err("NF-STT-001", "模板 name 非法（须 ^[a-z][a-z0-9-]{0,62}$；实际 %r）" % (name,), path="$.template")
    if not SEMVER_RE.fullmatch(version):
        _err("NF-STT-001", "无效 SemVer 版本 %r：须 MAJOR.MINOR.PATCH，可带 -prerelease/+build；拒绝 v 前缀/前导零/缺段" % (version,), path="$.template")
    return name, version


def _check_version_arg(version: Any, what: str) -> str:
    if not isinstance(version, str) or not SEMVER_RE.fullmatch(version):
        _err("NF-STT-001", "%s 必须是合法 SemVer（MAJOR.MINOR.PATCH[-prerelease][+build]；实际 %r）" % (what, version), path="$." + what)
    return version


def _security_name(name: Any) -> str:
    if not isinstance(name, str) or not NAME_RE.fullmatch(name):
        _err("NF-STT-001", "模板 name 非法（须 ^[a-z][a-z0-9-]{0,62}$；实际 %r）" % (name,), path="$.name")
    return name


# --------------------------------------------------------------------------- prompt / constraints / output_schema

def _normalize_prompt(prompt: Any, base: str = "$.prompt") -> dict:
    if not isinstance(prompt, dict):
        _err("NF-STT-001", "prompt 必须是对象", path=base)
    if set(prompt) - {"version", "text", "placeholders"}:
        _err("NF-STT-001", "prompt 只允许 version/text/placeholders（实际键 %s）" % sorted(prompt), path=base)
    text = prompt.get("text")
    if not isinstance(text, str) or not text.strip() or len(text) > MAX_PROMPT_CHARS or "\r" in text or "\x00" in text:
        _err("NF-STT-001", "prompt.text 必须是非空 1..%d 字符且无 CR/NUL 的字符串" % MAX_PROMPT_CHARS, path=base + ".text")
    ph = prompt.get("placeholders")
    if not isinstance(ph, list) or not (1 <= len(ph) <= MAX_PLACEHOLDERS):
        _err("NF-STT-001", "prompt.placeholders 必须是 1..%d 个变量名的数组" % MAX_PLACEHOLDERS, path=base + ".placeholders")
    for i, name in enumerate(ph):
        if not isinstance(name, str) or not PLACEHOLDER_NAME_RE.fullmatch(name):
            _err("NF-STT-001", "prompt.placeholders[%d] 非法：须匹配 ^[a-z][a-z0-9_]{0,31}$（实际 %r）" % (i, name), path="%s.placeholders[%d]" % (base, i))
    if len(set(ph)) != len(ph):
        _err("NF-STT-001", "prompt.placeholders 不得重复", path=base + ".placeholders")
    found = PLACEHOLDER_RE.findall(text)
    rest = PLACEHOLDER_RE.sub("", text)
    if "{{" in rest or "}}" in rest:
        _err("NF-STT-001", "prompt.text 含畸形/残留占位；只允许 {{name}}（name 匹配 ^[a-z][a-z0-9_]{0,31}$）", path=base + ".text")
    if set(found) != set(ph):
        missing = sorted(set(found) - set(ph))
        unused = sorted(set(ph) - set(found))
        _err("NF-STT-001", "prompt.placeholders 与 prompt.text 中实际占位不一致：文本未声明 %s；声明未使用 %s" % (missing, unused), path=base + ".placeholders")
    out: dict = {"text": text, "placeholders": sorted(set(ph))}
    if "version" in prompt:
        ver = prompt["version"]
        if not isinstance(ver, str) or not PROMPT_VERSION_RE.fullmatch(ver):
            _err("NF-STT-001", "prompt.version 须匹配 ^[A-Za-z0-9][A-Za-z0-9._-]{0,31}$（实际 %r）" % (ver,), path=base + ".version")
        out["version"] = ver
    return out


def _normalize_constraints(raw: Any, base: str = "$.constraints") -> list[dict]:
    if not isinstance(raw, list) or len(raw) > MAX_CONSTRAINTS:
        _err("NF-STT-001", "constraints 必须是 0..%d 项的数组" % MAX_CONSTRAINTS, path=base)
    out: list[dict] = []
    seen: set[str] = set()
    for i, item in enumerate(raw):
        where = "%s[%d]" % (base, i)
        if not isinstance(item, dict):
            _err("NF-STT-001", "%s 必须是对象" % where, path=where)
        cid = item.get("id")
        if not isinstance(cid, str) or not CONSTRAINT_ID_RE.fullmatch(cid):
            _err("NF-STT-001", "%s.id 须匹配 ^[a-z][a-z0-9_]{0,31}$（实际 %r）" % (where, cid), path=where + ".id")
        if cid in seen:
            _err("NF-STT-001", "constraint.id 重复: %r" % cid, path=where + ".id")
        seen.add(cid)
        kind = item.get("kind")
        if kind not in CONSTRAINT_KINDS:
            _err("NF-STT-001", "%s.kind 必须为 %s（实际 %r）" % (where, "|".join(CONSTRAINT_KINDS), kind), path=where + ".kind")
        field = item.get("field")
        if not isinstance(field, str) or not FIELD_RE.fullmatch(field):
            _err("NF-STT-001", "%s.field 必须是以 / 开头的 JSON Pointer 风格字段（<=120 字符、无控制字符；实际 %r）" % (where, field), path=where + ".field")
        keys = set(item)
        if kind in LENGTH_KINDS:
            if keys != {"id", "kind", "field", "limit"}:
                _err("NF-STT-001", "%s kind=%s 只允许 id/kind/field/limit" % (where, kind), path=where)
            lim = item.get("limit")
            if isinstance(lim, bool) or not isinstance(lim, int) or lim < 0 or lim > MAX_LIMIT:
                _err("NF-STT-001", "%s.limit 必须是 0..%d 的整数（实际 %r）" % (where, MAX_LIMIT, lim), path=where + ".limit")
            out.append({"id": cid, "kind": kind, "field": field, "limit": lim})
        elif kind == "required_field":
            if keys != {"id", "kind", "field"}:
                _err("NF-STT-001", "%s kind=required_field 只允许 id/kind/field" % where, path=where)
            out.append({"id": cid, "kind": kind, "field": field})
        elif kind == "pattern":
            if keys != {"id", "kind", "field", "pattern"}:
                _err("NF-STT-001", "%s kind=pattern 只允许 id/kind/field/pattern" % where, path=where)
            pat = item.get("pattern")
            if not isinstance(pat, str) or not pat or len(pat) > MAX_PATTERN:
                _err("NF-STT-001", "%s.pattern 必须是 1..%d 字符的字符串" % (where, MAX_PATTERN), path=where + ".pattern")
            try:
                re.compile(pat)
            except re.error as exc:
                _err("NF-STT-001", "%s.pattern 不是合法正则：%s" % (where, str(exc)[:160]), path=where + ".pattern")
            out.append({"id": cid, "kind": kind, "field": field, "pattern": pat})
        else:
            if keys != {"id", "kind", "field", "values"}:
                _err("NF-STT-001", "%s kind=enum 只允许 id/kind/field/values" % where, path=where)
            vals = item.get("values")
            if not isinstance(vals, list) or not (1 <= len(vals) <= 50):
                _err("NF-STT-001", "%s.values 必须是 1..50 项的数组" % where, path=where + ".values")
            for j, v in enumerate(vals):
                if not (v is None or isinstance(v, (str, int, bool))):
                    _err("NF-STT-001", "%s.values[%d] 只能是 string/integer/boolean/null" % (where, j), path="%s.values[%d]" % (where, j))
            out.append({"id": cid, "kind": kind, "field": field, "values": copy.deepcopy(vals)})
    return out


def _check_output_schema(sch: Any, base: str = "$.output_schema") -> None:
    if not isinstance(sch, dict):
        _err("NF-STT-001", "output_schema 必须是 JSON Schema 对象（真实可校验）", path=base)
    if sch.get("$schema") not in (DRAFT, DRAFT_HASH):
        _err("NF-STT-001", "output_schema.$schema 必须为 %s（Draft 2020-12）" % DRAFT, path=base + ".$schema")
    if sch.get("type") != "object":
        _err("NF-STT-001", "output_schema.type 必须为 object（槽位输出是 JSON 对象）", path=base + ".type")
    props = sch.get("properties")
    if not isinstance(props, dict) or not props:
        _err("NF-STT-001", "output_schema.properties 必须是非空对象", path=base + ".properties")
    try:
        Draft202012Validator.check_schema(sch)
    except schema_error() as exc:
        _err("NF-STT-001", "output_schema 不是合法 JSON Schema（Draft 2020-12）：%s" % str(getattr(exc, "message", exc))[:260], path=base)
    try:
        Draft202012Validator(sch)
    except Exception as exc:  # noqa: BLE001
        _err("NF-STT-001", "output_schema 无法构造 Draft 2020-12 校验器：%s" % str(exc)[:260], path=base)


# --------------------------------------------------------------------------- template build / issues

def _template_core(rec: dict) -> dict:
    return {k: v for k, v in rec.items() if k not in ("id", "template_digest")}


def _template_semantic_issues(rec: dict) -> list[dict]:
    out: list[dict] = []

    def add(code: str, path: str, reason: Any) -> None:
        out.append({"state": "invalid", "code": code, "path": path, "reason": str(reason)[:300]})

    name = rec.get("name")
    if not isinstance(name, str) or not NAME_RE.fullmatch(name):
        add("name_invalid", "$.name", "name 须匹配 ^[a-z][a-z0-9-]{0,62}$（实际 %r）" % (name,))
    tv = rec.get("template_version")
    if not isinstance(tv, str) or not SEMVER_RE.fullmatch(tv):
        add("semver_invalid", "$.template_version", "template_version 必须是合法 SemVer（实际 %r）" % (tv,))
    sk = rec.get("slot_kind")
    if not isinstance(sk, str) or not SLOT_KIND_RE.fullmatch(sk):
        add("slot_kind_invalid", "$.slot_kind", "slot_kind 须匹配 ^[a-z][a-z0-9_]{0,39}$（实际 %r）" % (sk,))
    by = rec.get("by")
    if not isinstance(by, str) or not BY_RE.fullmatch(by):
        add("by_invalid", "$.by", "by 必须是具名人类 human:<name>（实际 %r）" % (by,))
    if not _valid_at(rec.get("created_at")):
        add("created_at_invalid", "$.created_at", "created_at 必须是合法 UTC YYYY-MM-DDTHH:MM:SSZ（实际 %r）" % (rec.get("created_at"),))
    try:
        _normalize_prompt(rec.get("prompt"))
    except AppError as exc:
        add("prompt_invalid", getattr(exc, "path", None) or "$.prompt", exc.message)
    try:
        _normalize_constraints(rec.get("constraints"))
    except AppError as exc:
        add("constraint_invalid", getattr(exc, "path", None) or "$.constraints", exc.message)
    try:
        _check_output_schema(rec.get("output_schema"))
    except AppError as exc:
        add("output_schema_invalid", getattr(exc, "path", None) or "$.output_schema", exc.message)
    return out


def _build_template(defn: dict, created_at: str) -> dict:
    if not NAME_RE.fullmatch(defn["name"]):
        _err("NF-STT-001", "模板 name 非法（须 ^[a-z][a-z0-9-]{0,62}$；实际 %r）" % (defn["name"],), path="$.name")
    if not SEMVER_RE.fullmatch(defn["template_version"]):
        _err("NF-STT-001", "无效 SemVer 版本 %r：须 MAJOR.MINOR.PATCH，可带 -prerelease/+build；拒绝 v 前缀/前导零/缺段" % (defn["template_version"],), path="$.template_version")
    if not SLOT_KIND_RE.fullmatch(defn["slot_kind"]):
        _err("NF-STT-001", "slot_kind 非法（须 ^[a-z][a-z0-9_]{0,39}$；实际 %r）" % (defn["slot_kind"],), path="$.slot_kind")
    if not isinstance(defn["by"], str) or not BY_RE.fullmatch(defn["by"]):
        _err("NF-STT-001", "by 必须是具名人类 human:<name>（实际 %r）" % (defn["by"],), path="$.by")
    if not _valid_at(created_at):
        _err("NF-STT-001", "created_at 必须是合法 UTC YYYY-MM-DDTHH:MM:SSZ（实际 %r）" % (created_at,), path="$.created_at")
    prompt = _normalize_prompt(defn["prompt"])
    constraints = _normalize_constraints(defn["constraints"])
    output_schema = copy.deepcopy(defn["output_schema"])
    _check_output_schema(output_schema)
    core = {
        "schema": TEMPLATE_SCHEMA, "name": defn["name"], "template_version": defn["template_version"],
        "slot_kind": defn["slot_kind"], "prompt": prompt, "constraints": constraints,
        "output_schema": output_schema, "created_at": created_at, "by": defn["by"],
    }
    td = digest(core)
    rec: dict[str, Any] = {"schema": TEMPLATE_SCHEMA, "id": "stt_" + td[:16]}
    for k, v in core.items():
        if k != "schema":
            rec[k] = v
    rec["template_digest"] = td
    _schema_check("template", rec, "槽位任务模板（内部生成）")
    return rec


def _template_issues(rootp: Path, rec: Any, rel: str) -> list[dict]:
    out: list[dict] = []

    def add(state: str, code: str, path: str, reason: Any) -> None:
        out.append({"state": state, "code": code, "path": path, "reason": str(reason)[:300]})

    if not isinstance(rec, dict):
        add("invalid", "schema_invalid", "$", "template record is not an object")
        return out
    for it in _schema_issues("template", rec):
        add("invalid", "schema_invalid", it["path"], it["reason"])
    if out:
        return out
    parts = rel.split("/")
    if len(parts) != 3 or parts[0] != TEMPLATES_DIR or not parts[2].endswith(".json"):
        add("invalid", "record_path_invalid", "$", "模板路径必须为 slot-task-templates/<name>/<version>.json（实际 %r）" % rel)
    else:
        want_name, want_ver = parts[1], parts[2][:-5]
        if rec["name"] != want_name:
            add("invalid", "path_mismatch", "$.name", "模板 name=%r 与文件路径 name=%r 不一致" % (rec["name"], want_name))
        if rec["template_version"] != want_ver:
            add("invalid", "path_mismatch", "$.template_version", "模板 template_version=%r 与文件路径 version=%r 不一致" % (rec["template_version"], want_ver))
    try:
        want_td = digest(_template_core(rec))
        if rec["template_digest"] != want_td:
            add("invalid", "template_digest_mismatch", "$.template_digest", "template_digest 与模板内容（除 id/template_digest 外）不符")
        if rec["id"] != "stt_" + want_td[:16]:
            add("invalid", "id_mismatch", "$.id", "id 公式不符（应为 stt_+digest(core)[:16]）")
    except Exception as exc:  # noqa: BLE001 - verify 必须 fail-closed 不崩溃
        add("invalid", "template_malformed", "$", "%s: %s" % (type(exc).__name__, exc))
    out.extend(_template_semantic_issues(rec))
    return out


def _load_template(rootp: Path, name: str, version: str) -> tuple[dict, str]:
    rel = _template_rel(name, version)
    tp = Path(rootp) / rel
    raw = _read_file(tp, "槽位任务模板 %s@%s" % (name, version), code="NF-STT-002")
    rec = _parse_strict(raw, "槽位任务模板 %s@%s" % (name, version), code="NF-STT-002")
    if not isinstance(rec, dict):
        _err("NF-STT-002", "槽位任务模板不是 JSON 对象: %s" % rel, path=rel)
    return rec, rel


# --------------------------------------------------------------------------- publish

def publish(root: Any, *, input: Any = None, at: Any = None) -> dict:
    rootp = Path(root)
    defn = _read_json_input(rootp, input, "模板发布定义")
    if not isinstance(defn, dict):
        _err("NF-STT-001", "模板发布定义必须是 JSON 对象（nf-slot-task-template-publish/1）", path="$")
    _schema_check("definition", defn, "模板发布定义（只接受任务定义字段，不接受文档正文/候选/旧输出字段）")
    created = defn.get("created_at")
    if created is None:
        created = at if at is not None else now_iso()
    elif at is not None and at != created:
        _err("NF-STT-001", "定义内 created_at=%r 与 --at=%r 冲突" % (created, at), path="$.created_at")
    if not _valid_at(created):
        _err("NF-STT-001", "created_at 必须是合法 UTC YYYY-MM-DDTHH:MM:SSZ（实际 %r）" % (created,), path="$.created_at")
    rec = _build_template(defn, created)
    rel = _template_rel(rec["name"], rec["template_version"])
    rp = rootp / rel
    already = False
    if rp.exists() or rp.is_symlink():
        try:
            old_raw = _read_file(rp, "已存在的槽位任务模板", code="NF-STT-002")
            old_obj = loads_strict(old_raw)
        except (AppError, JsonParseError):
            old_obj = None
        if old_obj != rec:
            _err("NF-STT-005", "同 name@version 模板已存在但内容不同/损坏，拒绝覆盖（旧版不可变）: %s" % rel, path=rel)
        already = True
    else:
        try:
            write_bytes_atomic(rp, canonical_bytes(rec))
        except AppError as exc:
            _err("NF-STT-002", "写入槽位任务模板失败: %s" % exc.message, path=rel)
    res: dict[str, Any] = {
        "schema": PUBLISH_SCHEMA, "action": "already" if already else "created", "already": already,
        "name": rec["name"], "version": rec["template_version"], "id": rec["id"], "path": rel,
        "template_digest": rec["template_digest"], "template": rec,
    }
    res["result_digest"] = digest(res)
    _schema_check("publish", res, "槽位任务模板发布结果（内部生成）")
    return res


# --------------------------------------------------------------------------- verification

def _state_of(issues: list[dict]) -> str:
    if any(i.get("state") == "invalid" for i in issues):
        return "invalid"
    if any(i.get("state") == "stale" for i in issues):
        return "stale"
    return "valid"


def _expect_arg(raw: Any) -> str | None:
    if raw is None:
        return None
    if not isinstance(raw, str) or not HEX_RE.fullmatch(raw.strip()):
        _err("NF-STT-001", "--expect-digest 必须是 64 位小写十六进制 sha256（实际 %r）" % (raw,), path="$.expect_digest")
    return raw.strip()


def _instance_issues(rootp: Path, rec: Any, rel: str) -> list[dict]:
    out: list[dict] = []

    def add(state: str, code: str, path: str, reason: Any) -> None:
        out.append({"state": state, "code": code, "path": path, "reason": str(reason)[:300]})

    if not isinstance(rec, dict):
        add("invalid", "schema_invalid", "$", "instance record is not an object")
        return out
    schema_bad = _schema_issues("instance", rec)
    for it in schema_bad:
        add("invalid", "schema_invalid", it["path"], it["reason"])
    if schema_bad:
        return out
    try:
        core = {k: v for k, v in rec.items() if k not in ("id", "instance_digest")}
        want = digest(core)
        if rec["instance_digest"] != want:
            add("invalid", "instance_digest_mismatch", "$.instance_digest", "instance_digest 与实例内容（除 id/instance_digest 外）不符")
        if rec["id"] != "sti_" + want[:16]:
            add("invalid", "id_mismatch", "$.id", "id 公式不符（应为 sti_+digest(core)[:16]）")
    except Exception as exc:  # noqa: BLE001
        add("invalid", "instance_malformed", "$", "%s: %s" % (type(exc).__name__, exc))
    tref = rec["template_ref"]
    trel = _template_rel(tref["name"], tref["version"])
    tpath = Path(rootp) / trel
    tmpl: dict | None = None
    tmpl_ok = False
    if tpath.is_symlink() or not tpath.is_file():
        add("stale", "template_missing", "$.template_ref", "实例 pin 的模板文件缺失或不是普通文件: %s" % trel)
    else:
        traw: bytes | None
        try:
            traw = tpath.read_bytes()
        except OSError:
            traw = None
        if traw is None:
            add("stale", "template_missing", "$.template_ref", "实例 pin 的模板文件不可读: %s" % trel)
        else:
            try:
                trec = loads_strict(traw)
            except JsonParseError:
                trec = None
            if not isinstance(trec, dict):
                add("stale", "template_changed", "$.template_ref.digest", "模板文件坏 JSON/非对象（模板被外部改动）")
            else:
                try:
                    t_want: str | None = digest(_template_core(trec))
                except Exception:  # noqa: BLE001
                    t_want = None
                t_issues = _template_issues(rootp, trec, trel)
                try:
                    t_raw_canonical = canonical_bytes(trec) == traw
                except Exception:  # noqa: BLE001
                    t_raw_canonical = False
                if not t_raw_canonical:
                    add("stale", "template_changed", "$.template_ref.digest", "模板文件字节不是规范 canonical JSON（模板被外部改动）")
                elif (trec.get("name") != tref["name"] or trec.get("template_version") != tref["version"]
                        or trec.get("template_digest") != tref["digest"] or t_want != tref["digest"]):
                    add("stale", "template_changed", "$.template_ref.digest", "模板文件与实例 pin 的 name/version/digest 不一致（模板被外部改动）")
                elif t_issues:
                    add("stale", "template_changed", "$.template_ref.digest", "模板文件已不满足模板完整性/语义校验（模板被改动或损坏）")
                else:
                    tmpl = trec
                    tmpl_ok = True
    if tmpl_ok and tmpl is not None:
        tprompt = tmpl["prompt"]
        placeholders = set(tprompt["placeholders"])
        variables = rec["variables"]
        vkeys = set(variables)
        if vkeys != placeholders:
            add("invalid", "variables_mismatch", "$.variables", "variables 键集必须等于模板 prompt.placeholders（缺 %s；多 %s）" % (sorted(placeholders - vkeys), sorted(vkeys - placeholders)))
        for k, v in variables.items():
            if (not isinstance(v, str) or v == "" or len(v) > MAX_VARIABLE_VALUE or "\r" in v or "\x00" in v
                    or "{{" in v or "}}" in v):
                add("invalid", "variable_value_invalid", "$.variables." + str(k), "变量值须为 1..%d 字符、无 CR/NUL、且不得包含 {{ 或 }}" % MAX_VARIABLE_VALUE)
        if "slot_id" in placeholders and variables.get("slot_id") != rec["slot_id"]:
            add("invalid", "slot_id_mismatch", "$.slot_id", "slot_id 必须等于 variables.slot_id（模板含 {{slot_id}}）")
        try:
            resolved = PLACEHOLDER_RE.sub(lambda m: variables.get(m.group(1), m.group(0)), tprompt["text"])
            if "{{" in resolved or "}}" in resolved or PLACEHOLDER_RE.search(resolved):
                add("invalid", "residual_placeholder", "$.prompt.text", "按 variables 渲染模板 prompt.text 后仍残留占位符")
            if rec["prompt"]["text"] != resolved:
                add("invalid", "prompt_mismatch", "$.prompt.text", "实例 prompt.text 不等于按模板 prompt.text+variables 渲染的结果")
            if rec["prompt"].get("version") != tprompt.get("version"):
                add("invalid", "prompt_version_mismatch", "$.prompt.version", "实例 prompt.version 不等于所 pin 模板的 prompt.version")
        except Exception as exc:  # noqa: BLE001
            add("invalid", "prompt_mismatch", "$.prompt.text", "无法复算实例 prompt: %s" % exc)
        if rec["constraints"] != tmpl["constraints"]:
            add("invalid", "constraints_mismatch", "$.constraints", "实例 constraints 必须与所 pin 模板的 constraints 原样一致")
        if rec["output_schema"] != tmpl["output_schema"]:
            add("invalid", "output_schema_mismatch", "$.output_schema", "实例 output_schema 必须与所 pin 模板的 output_schema 原样一致")
    dref = rec["doc_ref"]
    dpath = Path(rootp) / dref["path"]
    inside = True
    try:
        rootr = Path(rootp).resolve()
        dpath.resolve().relative_to(rootr)
    except (ValueError, OSError):
        inside = False
    if not inside:
        add("invalid", "doc_path_escape", "$.doc_ref.path", "doc_ref.path 解析后越出 --root: %r" % dref["path"])
    elif dpath.is_symlink() or not dpath.is_file():
        add("stale", "doc_missing", "$.doc_ref.path", "doc_ref 新文档缺失或不是普通文件: %s" % dref["path"])
    else:
        try:
            draw: bytes | None = dpath.read_bytes()
        except OSError:
            draw = None
        if draw is None:
            add("stale", "doc_missing", "$.doc_ref.path", "doc_ref 新文档不可读: %s" % dref["path"])
        elif sha256_hex(draw) != dref["digest"]:
            add("stale", "doc_changed", "$.doc_ref.digest", "新文档 sha256 与 doc_ref.digest 不符（文档被外部改动）")
    return out


def _verify_result(rootp: Path, target: str | None, expect_digest: str | None) -> dict:
    items: list[dict] = []
    issues_all: list[dict] = []
    kind: str | None = None

    def finalize_item(k: str, iid: str, rel: str, rec: Any, issues: list[dict], dig: Any) -> dict:
        state = _state_of(issues)
        item = {"kind": k, "id": iid, "path": rel, "state": state, "valid": state == "valid", "issues": issues,
                "digest": dig if isinstance(dig, str) else None}
        items.append(item)
        issues_all.extend(issues)
        return item

    if target is not None:
        if not isinstance(target, str):
            _err("NF-STT-001", "verify 目标必须为 NAME@VERSION 或 sti_<16hex>", path="$.target")
        if INSTANCE_ID_RE.fullmatch(target):
            kind = "instance"
            rel = _instance_rel(target)
            raw = _read_file(rootp / rel, "槽位任务实例 %s" % target, code="NF-STT-002")
            rec = _parse_strict(raw, "槽位任务实例 %s" % target, code="NF-STT-002")
            if not isinstance(rec, dict):
                _err("NF-STT-002", "槽位任务实例不是 JSON 对象: %s" % rel, path=rel)
            issues = _instance_issues(rootp, rec, rel)
            if rec.get("id") != target:
                issues.append({"state": "invalid", "code": "id_file_mismatch", "path": "$.id", "reason": "实例 id 与文件名/目标 id %r 不一致" % target})
            if expect_digest is not None and rec.get("instance_digest") != expect_digest:
                issues.append({"state": "stale", "code": "expected_digest_mismatch", "path": "$.expect_digest", "reason": "--expect-digest 与当前 instance_digest 不符"})
            finalize_item("instance", target, rel, rec, issues, rec.get("instance_digest"))
        elif "@" in target:
            kind = "template"
            name, version = _parse_ref(target)
            rec, rel = _load_template(rootp, name, version)
            issues = _template_issues(rootp, rec, rel)
            if expect_digest is not None and rec.get("template_digest") != expect_digest:
                issues.append({"state": "stale", "code": "expected_digest_mismatch", "path": "$.expect_digest", "reason": "--expect-digest 与当前 template_digest 不符"})
            finalize_item("template", target, rel, rec, issues, rec.get("template_digest"))
        else:
            _err("NF-STT-001", "verify 目标必须为 NAME@VERSION 模板或 sti_<16hex> 实例（或省略校验全部；实际 %r）" % (target,), path="$.target")
    else:
        tdir = rootp / TEMPLATES_DIR
        tpaths = sorted([p for p in tdir.glob("*/*.json") if p.is_file() or p.is_symlink()]) if tdir.is_dir() else []
        tpaths.sort(key=lambda p: (p.parent.name, _order_key(p.stem)))
        for p in tpaths:
            rel = TEMPLATES_DIR + "/" + p.parent.name + "/" + p.name
            iid = p.parent.name + "@" + p.stem
            try:
                raw = p.read_bytes()
                rec = loads_strict(raw)
            except (OSError, JsonParseError) as exc:
                rec = None
                issues = [{"state": "invalid", "code": "record_unreadable", "path": "$", "reason": str(exc)[:300]}]
            else:
                if not isinstance(rec, dict):
                    issues = [{"state": "invalid", "code": "record_unreadable", "path": "$", "reason": "template record is not an object"}]
                    rec = None
                else:
                    issues = _template_issues(rootp, rec, rel)
            finalize_item("template", iid, rel, rec, issues, rec.get("template_digest") if isinstance(rec, dict) else None)
        idir = rootp / INSTANCES_DIR
        ipaths = sorted([p for p in idir.glob("*.json") if p.is_file() or p.is_symlink()]) if idir.is_dir() else []
        for p in ipaths:
            rel = _instance_rel(p.stem)
            try:
                raw = p.read_bytes()
                rec = loads_strict(raw)
            except (OSError, JsonParseError) as exc:
                rec = None
                issues = [{"state": "invalid", "code": "record_unreadable", "path": "$", "reason": str(exc)[:300]}]
            else:
                if not isinstance(rec, dict):
                    issues = [{"state": "invalid", "code": "record_unreadable", "path": "$", "reason": "instance record is not an object"}]
                    rec = None
                else:
                    issues = _instance_issues(rootp, rec, rel)
                    if rec.get("id") != p.stem:
                        issues.append({"state": "invalid", "code": "id_file_mismatch", "path": "$.id", "reason": "实例 id 与文件名 %r 不一致" % p.stem})
            finalize_item("instance", p.stem, rel, rec, issues, rec.get("instance_digest") if isinstance(rec, dict) else None)
    state = _state_of(issues_all)
    res: dict[str, Any] = {
        "schema": VERIFY_SCHEMA, "scope": "target" if target is not None else "all", "target": target, "kind": kind,
        "state": state, "valid": state == "valid",
        "counts": {
            "records": len(items),
            "templates": sum(1 for i in items if i["kind"] == "template"),
            "instances": sum(1 for i in items if i["kind"] == "instance"),
            "valid": sum(1 for i in items if i["state"] == "valid"),
            "invalid": sum(1 for i in items if i["state"] == "invalid"),
            "stale": sum(1 for i in items if i["state"] == "stale"),
        },
        "items": items, "issues": issues_all,
    }
    res["verify_digest"] = digest(res)
    _schema_check("verify", res, "槽位任务模板校验结果（内部生成）", code="NF-STT-001")
    return res


def verify(root: Any, target: Any = None, *, expect_digest: Any = None) -> dict:
    exp = _expect_arg(expect_digest)
    if target is None and exp is not None:
        _err("NF-STT-001", "--expect-digest 只能与指定目标（NAME@VERSION 或 sti_id）一起使用", path="$.expect_digest")
    return _verify_result(Path(root), target, exp)


def _verified_template(rootp: Path, ref: Any, expect_digest: Any = None) -> dict:
    _parse_ref(ref)
    res = verify(rootp, ref, expect_digest=expect_digest)
    first = (res.get("issues") or [{}])[0]
    if res["state"] == "invalid":
        _err("NF-STT-003", "槽位任务模板校验未通过（invalid）：%s @ %s %s" % (first.get("code"), first.get("path"), first.get("reason")), result=res)
    if res["state"] == "stale":
        _err("NF-STT-004", "槽位任务模板已 stale：%s @ %s %s" % (first.get("code"), first.get("path"), first.get("reason")), result=res)
    name, version = _parse_ref(ref)
    rec, _rel = _load_template(rootp, name, version)
    return rec


# --------------------------------------------------------------------------- show / diff

def show(root: Any, ref: Any, *, expect_digest: Any = None) -> dict:
    rootp = Path(root)
    exp = _expect_arg(expect_digest)
    rec = _verified_template(rootp, ref, exp)
    res: dict[str, Any] = {
        "schema": SHOW_SCHEMA, "name": rec["name"], "version": rec["template_version"],
        "template_digest": rec["template_digest"], "template": rec,
    }
    res["show_digest"] = digest(res)
    _schema_check("show", res, "槽位任务模板 show（内部生成）")
    return res


def _diff_output_schema(a: dict, b: dict) -> dict:
    ap = a.get("properties") if isinstance(a.get("properties"), dict) else {}
    bp = b.get("properties") if isinstance(b.get("properties"), dict) else {}
    ar = a.get("required") if isinstance(a.get("required"), list) else []
    br = b.get("required") if isinstance(b.get("required"), list) else []
    a_rest = {k: v for k, v in a.items() if k not in ("properties", "required")}
    b_rest = {k: v for k, v in b.items() if k not in ("properties", "required")}
    return {
        "changed": a != b,
        "from": copy.deepcopy(a), "to": copy.deepcopy(b),
        "added_properties": sorted(k for k in bp if k not in ap),
        "removed_properties": sorted(k for k in ap if k not in bp),
        "changed_properties": sorted(k for k in ap if k in bp and ap[k] != bp[k]),
        "required_added": sorted(set(br) - set(ar)),
        "required_removed": sorted(set(ar) - set(br)),
        "other_changes": a_rest != b_rest,
    }


def diff(root: Any, name: Any, old: Any, new: Any) -> dict:
    rootp = Path(root)
    _security_name(name)
    _check_version_arg(old, "old")
    _check_version_arg(new, "new")
    if old == new:
        _err("NF-STT-001", "diff 需要两个不同的版本（old=%r，new=%r）" % (old, new), path="$.new")
    a = _verified_template(rootp, name + "@" + old)
    b = _verified_template(rootp, name + "@" + new)
    prompt_changes = {
        "changed": a["prompt"] != b["prompt"],
        "text_changed": a["prompt"]["text"] != b["prompt"]["text"],
        "version_changed": a["prompt"].get("version") != b["prompt"].get("version"),
        "placeholders_changed": a["prompt"]["placeholders"] != b["prompt"]["placeholders"],
        "from": copy.deepcopy(a["prompt"]), "to": copy.deepcopy(b["prompt"]),
    }
    a_map = {c["id"]: c for c in a["constraints"]}
    b_map = {c["id"]: c for c in b["constraints"]}
    constraint_changes = {
        "changed": a["constraints"] != b["constraints"],
        "from": copy.deepcopy(a["constraints"]), "to": copy.deepcopy(b["constraints"]),
        "added": [c["id"] for c in b["constraints"] if c["id"] not in a_map],
        "removed": [c["id"] for c in a["constraints"] if c["id"] not in b_map],
        "modified": [c["id"] for c in b["constraints"] if c["id"] in a_map and a_map[c["id"]] != c],
    }
    schema_changes = _diff_output_schema(a["output_schema"], b["output_schema"])
    slot_changes = {"changed": a["slot_kind"] != b["slot_kind"], "from": a["slot_kind"], "to": b["slot_kind"]}
    changes = {"slot_kind": slot_changes, "prompt": prompt_changes, "constraints": constraint_changes, "output_schema": schema_changes}
    changed_fields = [f for f in ("slot_kind", "prompt", "constraints", "output_schema") if changes[f]["changed"]]
    res: dict[str, Any] = {
        "schema": DIFF_SCHEMA, "name": name,
        "from": {"version": a["template_version"], "template_digest": a["template_digest"], "id": a["id"]},
        "to": {"version": b["template_version"], "template_digest": b["template_digest"], "id": b["id"]},
        "same": not changed_fields, "changed_fields": changed_fields, "changes": changes,
    }
    res["diff_digest"] = digest(res)
    _schema_check("diff", res, "槽位任务模板 diff（内部生成）")
    return res


# --------------------------------------------------------------------------- instantiate

def instantiate(root: Any, ref: Any, *, doc: Any = None, slot_id: Any = None, variables: Any = None,
                by: Any = None, at: Any = None) -> dict:
    rootp = Path(root)
    name, version = _parse_ref(ref)
    if not isinstance(slot_id, str) or not SLOT_ID_RE.fullmatch(slot_id):
        _err("NF-STT-001", "--slot-id 必须匹配 ^[A-Za-z0-9][A-Za-z0-9._:-]{0,47}$（实际 %r）" % (slot_id,), path="$.slot_id")
    if not isinstance(by, str) or not BY_RE.fullmatch(by):
        _err("NF-STT-001", "--by 必须是具名人类 human:<name>（实际 %r）" % (by,), path="$.by")
    if at is None:
        created_at = now_iso()
    elif _valid_at(at):
        created_at = at
    else:
        _err("NF-STT-001", "--at 必须是合法 UTC YYYY-MM-DDTHH:MM:SSZ（实际 %r）" % (at,), path="$.at")
    # 模板必须存在且完整（invalid -> 003，missing -> 002，stale 不适用于无 expect）
    trec = _verified_template(rootp, name + "@" + version)
    # 新文档：root 相对 slot-task-docs/...，真实存在、UTF-8/LF/无 BOM、非空；只记 path/digest 不存正文
    if not isinstance(doc, str) or not DOC_PATH_RE.fullmatch(doc) or ".." in doc.split("/"):
        _err("NF-STT-001", "--doc 必须是 --root 相对的 slot-task-docs/<name>.md|txt 路径（实际 %r）" % (doc,), path="$.doc")
    rootr = rootp.resolve()
    dpath = (rootr / doc).resolve()
    try:
        dpath.relative_to(rootr)
    except ValueError:
        _err("NF-STT-001", "--doc 解析后越出 --root: %r" % (doc,), path="$.doc")
    draw = _read_file(dpath, "新文档 %s" % doc, code="NF-STT-002")
    if draw.startswith(b"\xef\xbb\xbf"):
        _err("NF-STT-001", "新文档禁止 UTF-8 BOM: %s" % doc, path="$.doc")
    if b"\r" in draw:
        _err("NF-STT-001", "新文档必须是 LF（禁止 CR）: %s" % doc, path="$.doc")
    if b"\x00" in draw:
        _err("NF-STT-001", "新文档禁止 NUL: %s" % doc, path="$.doc")
    if len(draw) > MAX_DOC_BYTES:
        _err("NF-STT-001", "新文档超过 %d 字节: %s" % (MAX_DOC_BYTES, doc), path="$.doc")
    try:
        dtext = draw.decode("utf-8")
    except UnicodeDecodeError as exc:
        _err("NF-STT-001", "新文档必须是 UTF-8: %s" % exc, path="$.doc")
    if not dtext.strip():
        _err("NF-STT-001", "新文档为空: %s" % doc, path="$.doc")
    doc_ref = {"path": doc, "digest": sha256_hex(draw)}
    # 变量：对象，键必须在模板占位里，值 1..4000 字符、无 CR/NUL、不得含 {{ 或 }}
    vobj = _read_json_input(rootp, variables, "--variables 变量文件")
    if not isinstance(vobj, dict):
        _err("NF-STT-001", "--variables 文件必须是 JSON 对象 {变量名: 字符串}（实际 %s）" % type(vobj).__name__, path="$.variables")
    placeholders = set(trec["prompt"]["placeholders"])
    provided: dict[str, str] = {}
    for k, v in vobj.items():
        if not isinstance(k, str) or not PLACEHOLDER_NAME_RE.fullmatch(k):
            _err("NF-STT-001", "变量名非法: %r（须匹配 ^[a-z][a-z0-9_]{0,31}$）" % (k,), path="$.variables")
        if not isinstance(v, str) or v == "" or len(v) > MAX_VARIABLE_VALUE or "\r" in v or "\x00" in v or "{{" in v or "}}" in v:
            _err("NF-STT-001", "变量 %r 的值必须是 1..%d 字符、无 CR/NUL、且不得包含 {{ 或 }}" % (k, MAX_VARIABLE_VALUE), path="$.variables." + k)
        provided[k] = v
    if "slot_id" in provided and provided["slot_id"] != slot_id:
        _err("NF-STT-001", "variables.slot_id=%r 与 --slot-id=%r 冲突（slot_id 只能由 --slot-id 给出）" % (provided["slot_id"], slot_id), path="$.variables.slot_id")
    if "slot_id" in placeholders:
        provided["slot_id"] = slot_id
    unknown = sorted(set(provided) - placeholders)
    if unknown:
        _err("NF-STT-001", "未知变量 %s：模板 %s@%s 只声明 placeholders=%s" % (unknown, name, version, sorted(placeholders)), path="$.variables")
    missing = sorted(placeholders - set(provided))
    if missing:
        _err("NF-STT-001", "缺少变量 %s：模板 %s@%s 的 prompt.placeholders=%s 全部必须提供（slot_id 由 --slot-id 提供）" % (missing, name, version, sorted(placeholders)), path="$.variables")
    resolved = PLACEHOLDER_RE.sub(lambda m: provided[m.group(1)], trec["prompt"]["text"])
    if "{{" in resolved or "}}" in resolved or PLACEHOLDER_RE.search(resolved):
        _err("NF-STT-001", "替换后 prompt 仍残留占位符（变量值不得含 {{ 或 }}）", path="$.variables")
    if not resolved.strip() or len(resolved) > MAX_RESOLVED_PROMPT:
        _err("NF-STT-001", "替换后 prompt 必须非空且不超过 %d 字符" % MAX_RESOLVED_PROMPT, path="$.variables")
    inst_prompt: dict = {"text": resolved}
    if "version" in trec["prompt"]:
        inst_prompt["version"] = trec["prompt"]["version"]
    core: dict[str, Any] = {
        "schema": INSTANCE_SCHEMA,
        "template_ref": {"name": name, "version": version, "digest": trec["template_digest"]},
        "doc_ref": doc_ref,
        "slot_id": slot_id,
        "variables": {k: provided[k] for k in sorted(provided)},
        "prompt": inst_prompt,
        "constraints": copy.deepcopy(trec["constraints"]),
        "output_schema": copy.deepcopy(trec["output_schema"]),
        "created_at": created_at,
        "by": by,
    }
    iid_digest = digest(core)
    inst: dict[str, Any] = {"schema": INSTANCE_SCHEMA, "id": "sti_" + iid_digest[:16]}
    for k, v in core.items():
        if k != "schema":
            inst[k] = v
    inst["instance_digest"] = iid_digest
    _schema_check("instance", inst, "槽位任务实例（内部生成）")
    rel = _instance_rel(inst["id"])
    rp = rootp / rel
    already = False
    if rp.exists() or rp.is_symlink():
        try:
            old_raw = _read_file(rp, "已存在的槽位任务实例", code="NF-STT-002")
            old_obj = loads_strict(old_raw)
        except (AppError, JsonParseError):
            old_obj = None
        if old_obj != inst:
            _err("NF-STT-005", "同一实例 id 文件已存在但内容不同/损坏，拒绝覆盖: %s" % rel, path=rel)
        already = True
    else:
        try:
            write_bytes_atomic(rp, canonical_bytes(inst))
        except AppError as exc:
            _err("NF-STT-002", "写入槽位任务实例失败: %s" % exc.message, path=rel)
    res: dict[str, Any] = {
        "schema": INSTANTIATE_SCHEMA, "action": "already" if already else "created", "already": already,
        "id": inst["id"], "path": rel, "instance_digest": inst["instance_digest"],
        "template_ref": inst["template_ref"], "doc_ref": doc_ref, "instance": inst,
    }
    res["result_digest"] = digest(res)
    _schema_check("instantiate", res, "槽位任务实例创建结果（内部生成）")
    return res


# --------------------------------------------------------------------------- list / instances

def _order_key(version: Any) -> tuple:
    m = SEMVER_RE.fullmatch(version) if isinstance(version, str) else None
    if not m:
        return (1, 0, 0, 0, (0, ()), str(version))
    major, minor, patch = int(m.group(1)), int(m.group(2)), int(m.group(3))
    pre = m.group(4)
    if pre is None:
        prekey: tuple = (1, ())
    else:
        parts = [(0, int(ident)) if ident.isdigit() else (1, ident) for ident in pre.split(".")]
        prekey = (0, tuple(parts))
    return (0, major, minor, patch, prekey, str(version))


def list_templates(root: Any, name: Any = None) -> dict:
    rootp = Path(root)
    if name is not None and (not isinstance(name, str) or not NAME_RE.fullmatch(name)):
        _err("NF-STT-001", "--name 必须匹配 ^[a-z][a-z0-9-]{0,62}$（实际 %r）" % (name,), path="$.name")
    tdir = rootp / TEMPLATES_DIR
    paths = [p for p in sorted(tdir.glob("*/*.json")) if p.is_file() or p.is_symlink()] if tdir.is_dir() else []
    entries: list[dict] = []
    for p in paths:
        pname, pver = p.parent.name, p.stem
        if name is not None and pname != name:
            continue
        rel = _template_rel(pname, pver)
        rec: Any = None
        try:
            raw = p.read_bytes()
            rec = loads_strict(raw)
        except (OSError, JsonParseError) as exc:
            issues = [{"state": "invalid", "code": "record_unreadable", "path": "$", "reason": str(exc)[:300]}]
        else:
            if not isinstance(rec, dict):
                issues = [{"state": "invalid", "code": "record_unreadable", "path": "$", "reason": "template record is not an object"}]
                rec = None
            else:
                issues = _template_issues(rootp, rec, rel)
        state = _state_of(issues)
        entry: dict[str, Any] = {"name": pname, "version": pver, "path": rel, "state": state, "valid": state == "valid", "issues": issues}
        if isinstance(rec, dict):
            if isinstance(rec.get("id"), str):
                entry["id"] = rec["id"]
            if isinstance(rec.get("template_digest"), str):
                entry["template_digest"] = rec["template_digest"]
            if isinstance(rec.get("slot_kind"), str):
                entry["slot_kind"] = rec["slot_kind"]
            if isinstance(rec.get("prompt"), dict) and isinstance(rec["prompt"].get("version"), str):
                entry["prompt_version"] = rec["prompt"]["version"]
            if isinstance(rec.get("created_at"), str):
                entry["created_at"] = rec["created_at"]
            if isinstance(rec.get("by"), str):
                entry["by"] = rec["by"]
        entries.append(entry)
    entries.sort(key=lambda e: (e["name"], _order_key(e["version"])))
    grouped: dict[str, list[str]] = {}
    for e in entries:
        if e["state"] == "valid":
            grouped.setdefault(e["name"], []).append(e["version"])
    names = []
    for n in sorted(grouped):
        vers = sorted(set(grouped[n]), key=_order_key)
        names.append({"name": n, "versions": vers, "latest": vers[-1]})
    invalid_ids = [e["name"] + "@" + e["version"] for e in entries if e["state"] == "invalid"]
    res: dict[str, Any] = {
        "schema": LIST_SCHEMA, "filter": {"name": name}, "templates": entries, "names": names,
        "count": len(entries), "counts": {"valid": len(entries) - len(invalid_ids), "invalid": len(invalid_ids)},
        "invalid": invalid_ids,
    }
    res["list_digest"] = digest(res)
    _schema_check("list", res, "槽位任务模板 list（内部生成）")
    return res


def list_instances(root: Any) -> dict:
    rootp = Path(root)
    idir = rootp / INSTANCES_DIR
    paths = [p for p in sorted(idir.glob("*.json")) if p.is_file() or p.is_symlink()] if idir.is_dir() else []
    entries: list[dict] = []
    for p in paths:
        iid = p.stem
        rel = _instance_rel(iid)
        rec: Any = None
        try:
            raw = p.read_bytes()
            rec = loads_strict(raw)
        except (OSError, JsonParseError) as exc:
            issues = [{"state": "invalid", "code": "record_unreadable", "path": "$", "reason": str(exc)[:300]}]
        else:
            if not isinstance(rec, dict):
                issues = [{"state": "invalid", "code": "record_unreadable", "path": "$", "reason": "instance record is not an object"}]
                rec = None
            else:
                issues = _instance_issues(rootp, rec, rel)
                if rec.get("id") != iid:
                    issues.append({"state": "invalid", "code": "id_file_mismatch", "path": "$.id", "reason": "实例 id 与文件名 %r 不一致" % iid})
        state = _state_of(issues)
        entry: dict[str, Any] = {"id": iid, "path": rel, "state": state, "valid": state == "valid", "issues": issues}
        if isinstance(rec, dict):
            tref = rec.get("template_ref")
            if isinstance(tref, dict):
                if isinstance(tref.get("name"), str):
                    entry["name"] = tref["name"]
                if isinstance(tref.get("version"), str):
                    entry["version"] = tref["version"]
                if isinstance(tref.get("digest"), str):
                    entry["template_digest"] = tref["digest"]
            if isinstance(rec.get("slot_id"), str):
                entry["slot_id"] = rec["slot_id"]
            dref = rec.get("doc_ref")
            if isinstance(dref, dict) and isinstance(dref.get("path"), str) and isinstance(dref.get("digest"), str):
                entry["doc_ref"] = {"path": dref["path"], "digest": dref["digest"]}
            if isinstance(rec.get("instance_digest"), str):
                entry["instance_digest"] = rec["instance_digest"]
        entries.append(entry)
    entries.sort(key=lambda e: e["id"])
    invalid_ids = [e["id"] for e in entries if e["state"] == "invalid"]
    stale_ids = [e["id"] for e in entries if e["state"] == "stale"]
    res: dict[str, Any] = {
        "schema": INSTANCES_SCHEMA, "instances": entries, "count": len(entries),
        "counts": {"valid": sum(1 for e in entries if e["state"] == "valid"), "invalid": len(invalid_ids), "stale": len(stale_ids)},
        "invalid": invalid_ids, "stale": stale_ids,
    }
    res["list_digest"] = digest(res)
    _schema_check("instances", res, "槽位任务实例 list（内部生成）")
    return res


# --------------------------------------------------------------------------- human output

def human_publish(res: dict) -> str:
    t = res["template"]
    return "slot-template publish action=%s name=%s@%s id=%s path=%s template_digest=%s prompt_version=%s constraints=%d output_schema_type=%s\nprompt: %s" % (
        res["action"], res["name"], res["version"], res["id"], res["path"], res["template_digest"],
        t["prompt"].get("version", "-"), len(t["constraints"]), t["output_schema"].get("type", "?"), t["prompt"]["text"])


def human_list(res: dict) -> str:
    lines = ["slot-template list count=%d valid=%d invalid=%d" % (res["count"], res["counts"]["valid"], res["counts"]["invalid"])]
    for e in res["templates"]:
        lines.append("- %s@%s state=%s prompt_version=%s id=%s template_digest=%s path=%s" % (
            e["name"], e["version"], e["state"], e.get("prompt_version", "-"), e.get("id", "-"), e.get("template_digest", "-"), e["path"]))
    for n in res["names"]:
        lines.append("name=%s versions=%s latest=%s" % (n["name"], ",".join(n["versions"]), n["latest"]))
    lines.append("list_digest=" + res["list_digest"])
    return "\n".join(lines)


def human_show(res: dict) -> str:
    t = res["template"]
    lines = ["slot-template show %s@%s state=valid id=%s template_digest=%s slot_kind=%s prompt_version=%s" % (
        res["name"], res["version"], t["id"], t["template_digest"], t["slot_kind"], t["prompt"].get("version", "-")),
        "prompt: " + t["prompt"]["text"], "placeholders=" + ",".join(t["prompt"]["placeholders"]),
        "constraints=" + ",".join(c["id"] + ":" + c["kind"] for c in t["constraints"]),
        "output_schema.required=" + ",".join(str(x) for x in t["output_schema"].get("required", [])),
        "output_schema.properties=" + ",".join(sorted(t["output_schema"].get("properties", {}).keys())),
        "show_digest=" + res["show_digest"]]
    return "\n".join(lines)


def human_diff(res: dict) -> str:
    lines = ["slot-template diff %s %s -> %s same=%s changed_fields=%s" % (
        res["name"], res["from"]["version"], res["to"]["version"], str(res["same"]).lower(), ",".join(res["changed_fields"]) or "-")]
    p = res["changes"]["prompt"]
    lines.append("prompt: changed=%s text_changed=%s version_changed=%s placeholders_changed=%s" % (
        str(p["changed"]).lower(), str(p["text_changed"]).lower(), str(p["version_changed"]).lower(), str(p["placeholders_changed"]).lower()))
    c = res["changes"]["constraints"]
    lines.append("constraints: changed=%s added=%s removed=%s modified=%s" % (
        str(c["changed"]).lower(), ",".join(c["added"]) or "-", ",".join(c["removed"]) or "-", ",".join(c["modified"]) or "-"))
    s = res["changes"]["output_schema"]
    lines.append("output_schema: changed=%s added_properties=%s removed_properties=%s changed_properties=%s required_added=%s required_removed=%s other_changes=%s" % (
        str(s["changed"]).lower(), ",".join(s["added_properties"]) or "-", ",".join(s["removed_properties"]) or "-", ",".join(s["changed_properties"]) or "-",
        ",".join(s["required_added"]) or "-", ",".join(s["required_removed"]) or "-", str(s["other_changes"]).lower()))
    lines.append("diff_digest=" + res["diff_digest"])
    return "\n".join(lines)


def human_instantiate(res: dict) -> str:
    inst = res["instance"]
    return "slot-template instantiate action=%s id=%s path=%s name=%s@%s template_digest=%s instance_digest=%s slot_id=%s doc_ref=%s\nprompt: %s" % (
        res["action"], res["id"], res["path"], res["template_ref"]["name"], res["template_ref"]["version"], res["template_ref"]["digest"],
        res["instance_digest"], inst["slot_id"], res["doc_ref"]["path"], inst["prompt"]["text"])


def human_instances(res: dict) -> str:
    lines = ["slot-template instances count=%d valid=%d invalid=%d stale=%d" % (
        res["count"], res["counts"]["valid"], res["counts"]["invalid"], res["counts"]["stale"])]
    for e in res["instances"]:
        lines.append("- %s state=%s template=%s@%s slot_id=%s doc=%s instance_digest=%s path=%s" % (
            e["id"], e["state"], e.get("name", "-"), e.get("version", "-"), e.get("slot_id", "-"),
            (e.get("doc_ref") or {}).get("path", "-"), e.get("instance_digest", "-"), e["path"]))
    lines.append("list_digest=" + res["list_digest"])
    return "\n".join(lines)


def human_verify(res: dict) -> str:
    lines = ["slot-template verify scope=%s target=%s kind=%s state=%s valid=%s records=%d templates=%d instances=%d" % (
        res["scope"], res["target"] or "all", res["kind"] or "-", res["state"], str(res["valid"]).lower(),
        res["counts"]["records"], res["counts"]["templates"], res["counts"]["instances"])]
    for it in res["items"]:
        lines.append("- [%s] %s state=%s path=%s" % (it["kind"], it["id"], it["state"], it["path"]))
        for iss in it["issues"]:
            lines.append("  ! [%s] %s @ %s %s" % (iss["state"], iss["code"], iss["path"], iss["reason"]))
    lines.append("verify_digest=" + res["verify_digest"])
    return "\n".join(lines)
