"""V7-37 交付规格包（delivery spec pack）：nf-delivery-spec/1 + nf-delivery-output/1。

存储（root 下，自有 store，不读写其它 V7/V6 store）：
- delivery-sources/<dsrc_id>.json       nf-delivery-source/1 真实源内容（fields + 卡片尺寸 width/height）
- delivery-specs/<ds_id>.v<version>.json nf-delivery-spec/1 版本化规格（update 写新版本文件，旧版本保留）
- delivery-spec-outputs/<dso_id>.json   nf-delivery-output/1 同源按规格各出一份交付结果（status + issues 定位）

写命令 add/update/generate 均须 --confirm（缺省零写）；只读 list/show/outputs/check/verify 不写任何文件。
纯 Python CLI/模块；不接 Rust/MCP/Studio。
"""
from __future__ import annotations

import copy
import json
import os
import re
import sys
import tempfile
from pathlib import Path
from typing import Any

from .canonical import canonical_bytes, digest, loads_strict, sha256_hex
from .errors import AppError

SOURCE_SCHEMA = "nf-delivery-source/1"
SPEC_SCHEMA = "nf-delivery-spec/1"
OUTPUT_SCHEMA = "nf-delivery-output/1"
SPEC_WRITE_SCHEMA = "nf-delivery-spec-write-result/1"
SPEC_SHOW_SCHEMA = "nf-delivery-spec-show/1"
SPEC_LIST_SCHEMA = "nf-delivery-spec-list/1"
GENERATE_SCHEMA = "nf-delivery-generate-result/1"
OUTPUTS_SCHEMA = "nf-delivery-outputs/1"
CHECK_SCHEMA = "nf-delivery-spec-check/1"
VERIFY_SCHEMA = "nf-delivery-spec-verify/1"

SOURCES_DIR = "delivery-sources"
SPECS_DIR = "delivery-specs"
OUTPUTS_DIR = "delivery-spec-outputs"

FORMS = ("card", "qa", "long")
FORM_FIELDS = {"card": ("title", "text"), "qa": ("question", "answer"), "long": ("title", "text")}
FORM_CONTENT_ORDER = {"card": ("title", "text", "width", "height"), "qa": ("question", "answer"),
                      "long": ("title", "text")}
RULE_KINDS = ("max_chars", "min_chars", "max_words", "max_lines", "required_field", "card_size")
LENGTH_KINDS = ("max_chars", "min_chars", "max_words", "max_lines")

SOURCE_ID_RE = re.compile(r"^dsrc_[a-z0-9][a-z0-9_-]{0,40}$")
SPEC_ID_RE = re.compile(r"^ds_[a-z0-9][a-z0-9_-]{0,40}$")
OUTPUT_ID_RE = re.compile(r"^dso_[0-9a-f]{16}$")
RULE_ID_RE = re.compile(r"^[a-z][a-z0-9_]{0,31}$")
FIELD_RE = re.compile(r"^[a-z][a-z0-9_]{0,31}$")
ISSUE_PATH_RE = re.compile(r"^/content/[a-z][a-z0-9_]{0,31}$")
SPEC_FILE_RE = re.compile(r"^(ds_[a-z0-9][a-z0-9_-]{0,40})\.v([1-9][0-9]{0,4})\.json$")
HEX64_RE = re.compile(r"^[0-9a-f]{64}$")

MAX_NAME = 120
MAX_FIELD_TEXT = 20000
MAX_FIELDS = 40
MAX_RULES = 20
MAX_LIMIT = 100000
MAX_DIM = 20000
MAX_VERSION = 99999
MAX_MESSAGE = 300

SOURCE_KEYS = {"schema", "id", "title", "fields", "width", "height", "source_digest"}
SPEC_KEYS = {"schema", "id", "name", "form", "version", "rules", "spec_digest"}
RULE_BASE_KEYS = {"rule_id", "kind", "message"}
OUTPUT_KEYS = {"schema", "id", "spec_id", "spec_version", "spec_digest", "source", "form", "content",
               "source_refs", "status", "issues", "output_digest"}
SOURCE_REF_KEYS = {"field", "path", "pointer", "digest", "value"}
ISSUE_KEYS = {"rule_id", "path", "actual", "limit", "message"}

STALE_REASONS = ("source_missing", "source_changed", "spec_missing", "spec_changed", "spec_superseded")
VERIFY_CHECKS = ["sources-closed", "source-digests", "specs-closed", "spec-digests", "spec-files-named",
                 "outputs-closed", "output-digests", "output-ids", "outputs-derived", "outputs-references"]


# --------------------------------------------------------------------------- errors / scalar helpers
def _tamper(msg: str):
    raise AppError("NF-DSP-003", message="交付规格包存档被篡改或损坏：" + msg)


def _err(code: str, message: str, *, path: str | None = None, result: Any = None):
    raise AppError(code, message=message, path=path, result=result)


def _dg(value: Any) -> str:
    return digest(value)


def _hex64(v: Any) -> bool:
    return isinstance(v, str) and bool(HEX64_RE.fullmatch(v))


def _is_int(v: Any) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def _valid_name(v: Any) -> bool:
    return (isinstance(v, str) and 1 <= len(v) <= MAX_NAME and v == v.strip()
            and not any(c in v for c in "\r\n\t\x00"))


def _valid_field_value(v: Any) -> bool:
    return isinstance(v, str) and 1 <= len(v) <= MAX_FIELD_TEXT and bool(v.strip()) and "\x00" not in v


def _valid_message(v: Any) -> bool:
    return isinstance(v, str) and 1 <= len(v) <= MAX_MESSAGE and bool(v.strip()) and "\x00" not in v


def _atomic_write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix="." + path.name + ".tmp-", dir=str(path.parent))
    tmp = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            tmp.unlink()
        except OSError:
            pass
        raise


def _canonical_file_bytes(obj: Any) -> bytes:
    return canonical_bytes(obj) + b"\n"


def _iter_dir_files(base: Path) -> list[Path]:
    if base.is_symlink():
        _tamper(base.name + "/ 不能是符号链接")
    if not base.exists():
        return []
    if not base.is_dir():
        _tamper(base.name + "/ 不是目录")
    out = []
    for p in sorted(base.glob("*.json")):
        if p.is_symlink():
            _tamper(base.name + "/" + p.name + " 不能是符号链接")
        if p.is_file():
            out.append(p)
    return out


def _json_pointer_get(doc: Any, pointer: str) -> tuple[bool, Any]:
    if pointer == "":
        return True, doc
    cur = doc
    for raw_tok in pointer[1:].split("/"):
        tok = raw_tok.replace("~1", "/").replace("~0", "~")
        if isinstance(cur, dict):
            if tok not in cur:
                return False, None
            cur = cur[tok]
        elif isinstance(cur, list):
            if not tok.isdigit() or (len(tok) > 1 and tok[0] == "0"):
                return False, None
            i = int(tok)
            if i >= len(cur):
                return False, None
            cur = cur[i]
        else:
            return False, None
    return True, cur


# --------------------------------------------------------------------------- validation: spec / rules
def _bad_spec(where: str, msg: str, path: str | None, *, input_mode: bool):
    if input_mode:
        _err("NF-DSP-001", "交付规格草稿非法：" + where + "：" + msg, path=path or where)
    _tamper("规格存档非法：" + where + "：" + msg)


def _validate_rule(rule: Any, where: str, form: str, *, input_mode: bool) -> None:
    def bad(msg: str, path: str | None = None):
        _bad_spec(where, msg, path or where, input_mode=input_mode)

    if not isinstance(rule, dict):
        bad("规则必须是 JSON 对象")
    kind = rule.get("kind")
    if kind not in RULE_KINDS:
        bad("kind 必须为 " + "|".join(RULE_KINDS) + "，实际 " + repr(kind), where + "/kind")
    if kind in LENGTH_KINDS:
        expected = RULE_BASE_KEYS | {"field", "limit"}
    elif kind == "required_field":
        expected = RULE_BASE_KEYS | {"field"}
    else:  # card_size
        expected = RULE_BASE_KEYS | {"width", "height"}
    missing = sorted(expected - set(rule))
    extra = sorted(set(rule) - expected)
    if missing:
        bad("kind=" + kind + " 缺字段 " + str(missing), where)
    if extra:
        bad("kind=" + kind + " 多出未允许字段 " + str(extra) + "（closed）", where)
    rid = rule.get("rule_id")
    if not isinstance(rid, str) or not RULE_ID_RE.fullmatch(rid):
        bad("rule_id 必须匹配 ^[a-z][a-z0-9_]{0,31}$，实际 " + repr(rid), where + "/rule_id")
    if not _valid_message(rule.get("message")):
        bad("message 必须是 1.." + str(MAX_MESSAGE) + " 字符非空文本", where + "/message")
    if kind in LENGTH_KINDS or kind == "required_field":
        field = rule.get("field")
        if not isinstance(field, str) or not FIELD_RE.fullmatch(field):
            bad("field 必须匹配 ^[a-z][a-z0-9_]{0,31}$，实际 " + repr(field), where + "/field")
    if kind in LENGTH_KINDS:
        lim = rule.get("limit")
        if not _is_int(lim) or not (1 <= lim <= MAX_LIMIT):
            bad("limit 必须是 1.." + str(MAX_LIMIT) + " 的整数，实际 " + repr(lim), where + "/limit")
    if kind == "card_size":
        if form != "card":
            bad("card_size 只适用于 form=card，实际 form=" + repr(form), where + "/kind")
        for dim in ("width", "height"):
            v = rule.get(dim)
            if not _is_int(v) or not (1 <= v <= MAX_DIM):
                bad(dim + " 必须是 1.." + str(MAX_DIM) + " 的整数，实际 " + repr(v), where + "/" + dim)


def _spec_digest(doc: dict) -> str:
    return _dg({k: v for k, v in doc.items() if k != "spec_digest"})


def _validate_spec_doc(doc: Any, where: str, *, input_mode: bool, expect_id: str | None = None,
                       require_digest: bool = True) -> None:
    def bad(msg: str, path: str | None = None):
        _bad_spec(where, msg, path or where, input_mode=input_mode)

    if not isinstance(doc, dict):
        bad("顶层必须是 JSON 对象")
    keys = set(doc)
    required = {"schema", "id", "name", "form", "version", "rules"}
    if require_digest:
        required.add("spec_digest")
    missing = sorted(required - keys)
    if missing:
        bad("缺字段 " + str(missing))
    extra = sorted(keys - SPEC_KEYS)
    if extra:
        bad("多出未允许字段 " + str(extra) + "（closed）")
    if doc["schema"] != SPEC_SCHEMA:
        bad("schema 必须为 " + SPEC_SCHEMA, where + "/schema")
    if not isinstance(doc["id"], str) or not SPEC_ID_RE.fullmatch(doc["id"]):
        bad("id 必须为 ds_<小写标识符>，实际 " + repr(doc["id"]), where + "/id")
    if expect_id is not None and doc["id"] != expect_id:
        bad("id 与文件名/目标不符：" + repr(doc["id"]) + " vs " + repr(expect_id), where + "/id")
    if not _valid_name(doc["name"]):
        bad("name 必须是 1.." + str(MAX_NAME) + " 字符单行非空文本", where + "/name")
    form = doc["form"]
    if form not in FORMS:
        bad("form 必须为 card|qa|long，实际 " + repr(form), where + "/form")
    ver = doc["version"]
    if not _is_int(ver) or not (1 <= ver <= MAX_VERSION):
        bad("version 必须是 1.." + str(MAX_VERSION) + " 的整数，实际 " + repr(ver), where + "/version")
    rules = doc["rules"]
    if not isinstance(rules, list) or not (1 <= len(rules) <= MAX_RULES):
        bad("rules 必须是 1.." + str(MAX_RULES) + " 条规则的数组", where + "/rules")
    seen: set[str] = set()
    for i, rule in enumerate(rules):
        at = where + "/rules/" + str(i)
        _validate_rule(rule, at, form, input_mode=input_mode)
        rid = rule["rule_id"]
        if rid in seen:
            bad("rules 的 rule_id 重复：" + rid, at + "/rule_id")
        seen.add(rid)
    if "spec_digest" in doc:
        if not _hex64(doc["spec_digest"]):
            bad("spec_digest 必须为 64 位小写 hex", where + "/spec_digest")
        want = _spec_digest(doc)
        if doc["spec_digest"] != want:
            bad("spec_digest 复算不符（期望 " + want + "，实际 " + str(doc["spec_digest"]) + "）", where + "/spec_digest")


def _validate_source_doc(doc: Any, where: str, expected_id: str | None = None) -> None:
    if not isinstance(doc, dict):
        _tamper(where + " 顶层必须是 JSON 对象")
    if set(doc) != SOURCE_KEYS:
        missing = sorted(SOURCE_KEYS - set(doc))
        extra = sorted(set(doc) - SOURCE_KEYS)
        _tamper(where + " 字段集合必须为 nf-delivery-source/1（缺 " + str(missing) + "，多 " + str(extra) + "）")
    if doc["schema"] != SOURCE_SCHEMA:
        _tamper(where + " schema 必须为 " + SOURCE_SCHEMA)
    if not isinstance(doc["id"], str) or not SOURCE_ID_RE.fullmatch(doc["id"]):
        _tamper(where + " id 必须为 dsrc_<小写标识符>")
    if expected_id is not None and doc["id"] != expected_id:
        _tamper(where + " id 与文件名不符：" + repr(doc["id"]) + " vs " + repr(expected_id))
    if not _valid_name(doc["title"]):
        _tamper(where + " title 必须是 1.." + str(MAX_NAME) + " 字符单行非空文本")
    fields = doc["fields"]
    if not isinstance(fields, dict) or not (1 <= len(fields) <= MAX_FIELDS):
        _tamper(where + " fields 必须是 1.." + str(MAX_FIELDS) + " 项的 {字段名:非空文本} 对象")
    for k, v in fields.items():
        if not isinstance(k, str) or not FIELD_RE.fullmatch(k):
            _tamper(where + " fields 键非法（须匹配 ^[a-z][a-z0-9_]{0,31}$）：" + repr(k))
        if not _valid_field_value(v):
            _tamper(where + " fields." + k + " 必须是 1.." + str(MAX_FIELD_TEXT) + " 字符非空文本（无 NUL）")
    for dim in ("width", "height"):
        v = doc[dim]
        if not _is_int(v) or not (1 <= v <= MAX_DIM):
            _tamper(where + " " + dim + " 必须是 1.." + str(MAX_DIM) + " 的整数")
    if not _hex64(doc["source_digest"]):
        _tamper(where + " source_digest 必须为 64 位小写 hex")
    if _dg({k: v for k, v in doc.items() if k != "source_digest"}) != doc["source_digest"]:
        _tamper(where + " source_digest 复算不符（源内容被改）")


# --------------------------------------------------------------------------- loaders: sources
def _load_source(rootp: Path, sid: Any) -> tuple[dict, bytes, str]:
    if not isinstance(sid, str) or not SOURCE_ID_RE.fullmatch(sid):
        _err("NF-DSP-001", "源 id 必须为 dsrc_<小写标识符>，实际 " + repr(sid), path="$.source")
    rel = SOURCES_DIR + "/" + sid + ".json"
    p = rootp / rel
    if p.is_symlink():
        _tamper("交付源不能是符号链接：" + rel)
    if not p.is_file():
        _err("NF-DSP-002", "交付源不存在：" + rel + "（按 nf-delivery-source/1 放入 " + rel + "）", path=rel)
    try:
        raw = p.read_bytes()
    except OSError as exc:
        _err("NF-DSP-002", "交付源无法读取：" + rel + "（" + str(exc)[:120] + "）", path=rel)
    try:
        doc = loads_strict(raw)
    except Exception as exc:  # noqa: BLE001
        _tamper("交付源不是合法 UTF-8 JSON（禁 BOM/重复键/浮点）：" + rel + "（" + str(exc)[:140] + "）")
    _validate_source_doc(doc, rel, sid)
    return doc, raw, rel


# --------------------------------------------------------------------------- loaders: specs
def _spec_rel(sid: str, version: int) -> str:
    return SPECS_DIR + "/" + sid + ".v" + str(version) + ".json"


def _spec_files_for_id(rootp: Path, sid: str) -> list[Path]:
    out = []
    for p in _iter_dir_files(rootp / SPECS_DIR):
        if p.name.startswith(sid + ".v") and p.name.endswith(".json"):
            out.append(p)
    return sorted(out)


def _load_spec_path(rootp: Path, p: Path) -> tuple[dict, str]:
    rel = SPECS_DIR + "/" + p.name
    m = SPEC_FILE_RE.fullmatch(p.name)
    if not m:
        _tamper("规格文件名非法（须 <ds_id>.v<version>.json）：" + rel)
    sid, ver = m.group(1), int(m.group(2))
    try:
        raw = p.read_bytes()
    except OSError as exc:
        _err("NF-DSP-002", "规格存档无法读取：" + rel + "（" + str(exc)[:120] + "）", path=rel)
    try:
        doc = loads_strict(raw)
    except Exception as exc:  # noqa: BLE001
        _tamper("规格存档不是合法 UTF-8 JSON（禁 BOM/重复键/浮点）：" + rel + "（" + str(exc)[:140] + "）")
    _validate_spec_doc(doc, rel, input_mode=False, expect_id=sid)
    if doc["version"] != ver:
        _tamper("规格文件名版本与 doc.version 不符：" + rel)
    return doc, rel


def _load_specs_for_id(rootp: Path, sid: Any) -> list[tuple[dict, str]]:
    if not isinstance(sid, str) or not SPEC_ID_RE.fullmatch(sid):
        _err("NF-DSP-001", "规格 id 必须为 ds_<小写标识符>，实际 " + repr(sid), path="$.spec")
    out: list[tuple[dict, str]] = []
    for p in _spec_files_for_id(rootp, sid):
        doc, rel = _load_spec_path(rootp, p)
        if doc["id"] != sid:
            _tamper("规格文件名与 id 不符：" + rel)
        out.append((doc, rel))
    out.sort(key=lambda x: x[0]["version"])
    return out


def _load_all_specs_strict(rootp: Path) -> list[tuple[dict, str]]:
    out: list[tuple[dict, str]] = []
    for p in _iter_dir_files(rootp / SPECS_DIR):
        doc, rel = _load_spec_path(rootp, p)
        out.append((doc, rel))
    out.sort(key=lambda x: (x[0]["id"], x[0]["version"]))
    return out


def _read_draft(file: Any) -> Any:
    if file == "-":
        raw = sys.stdin.buffer.read()
    else:
        try:
            raw = Path(str(file)).read_bytes()
        except OSError as exc:
            _err("NF-DSP-001", "无法读取规格草稿：" + str(file) + "（" + str(exc)[:120] + "）", path="$.file")
    try:
        return loads_strict(raw)
    except Exception as exc:  # noqa: BLE001
        _err("NF-DSP-001", "规格草稿不是合法 UTF-8 JSON（禁 BOM/重复键/浮点）：" + str(exc)[:140], path="$.file")


# --------------------------------------------------------------------------- projection / rules / outputs
def _compute_output_id(spec_id: str, spec_version: int, spec_digest: str, source_id: str, source_digest: str) -> str:
    body = {"schema": "nf-delivery-output-id/1", "spec_id": spec_id, "spec_version": spec_version,
            "spec_digest": spec_digest, "source_id": source_id, "source_digest": source_digest}
    return "dso_" + _dg(body)[:16]


def _project(source: dict, source_rel: str, raw: bytes, form: str) -> tuple[dict, list[dict]]:
    raw_dg = sha256_hex(raw)
    content: dict[str, Any] = {}
    refs: list[dict] = []
    for f in FORM_FIELDS[form]:
        if f in source["fields"]:
            val = source["fields"][f]
            content[f] = val
            refs.append({"field": f, "path": source_rel, "pointer": "/fields/" + f, "digest": raw_dg, "value": val})
    if form == "card":
        content["width"] = source["width"]
        content["height"] = source["height"]
        refs.append({"field": "width", "path": source_rel, "pointer": "/width", "digest": raw_dg,
                     "value": source["width"]})
        refs.append({"field": "height", "path": source_rel, "pointer": "/height", "digest": raw_dg,
                     "value": source["height"]})
    return content, refs


def _issue(rule: dict, field: str, actual: Any, limit: Any) -> dict:
    return {"rule_id": rule["rule_id"], "path": "/content/" + field, "actual": actual, "limit": limit,
            "message": rule["message"]}


def _eval_rules(spec: dict, content: dict) -> list[dict]:
    issues: list[dict] = []
    for rule in spec["rules"]:
        kind = rule["kind"]
        rid = rule["rule_id"]
        if kind == "required_field":
            field = rule["field"]
            val = content.get(field) if field in content else None
            ok = field in content and isinstance(val, str) and bool(val.strip())
            if not ok:
                issues.append({"rule_id": rid, "path": "/content/" + field, "actual": val,
                               "limit": "present", "message": rule["message"]})
            continue
        if kind == "card_size":
            for dim in ("width", "height"):
                actual = content.get(dim)
                if actual != rule[dim]:
                    issues.append({"rule_id": rid, "path": "/content/" + dim, "actual": actual,
                                   "limit": rule[dim], "message": rule["message"]})
            continue
        field = rule["field"]
        val = content.get(field) if field in content else None
        lim = rule["limit"]
        if not isinstance(val, str):
            issues.append(_issue(rule, field, None, lim))
            continue
        if kind in ("max_chars", "min_chars"):
            actual = len(val)
            bad = actual > lim if kind == "max_chars" else actual < lim
        elif kind == "max_words":
            actual = len(val.split())
            bad = actual > lim
        else:  # max_lines
            actual = len(val.splitlines())
            bad = actual > lim
        if bad:
            issues.append(_issue(rule, field, actual, lim))
    return issues


def _build_output(spec: dict, source: dict, source_rel: str, raw: bytes) -> dict:
    form = spec["form"]
    content, refs = _project(source, source_rel, raw, form)
    issues = _eval_rules(spec, content)
    out: dict[str, Any] = {
        "schema": OUTPUT_SCHEMA,
        "id": _compute_output_id(spec["id"], spec["version"], spec["spec_digest"], source["id"],
                                 source["source_digest"]),
        "spec_id": spec["id"],
        "spec_version": spec["version"],
        "spec_digest": spec["spec_digest"],
        "source": {"id": source["id"], "digest": source["source_digest"]},
        "form": form,
        "content": content,
        "source_refs": refs,
        "status": "compliant" if not issues else "violated",
        "issues": issues,
        "output_digest": "",
    }
    out["output_digest"] = _dg({k: v for k, v in out.items() if k != "output_digest"})
    return out


def _validate_issue(it: Any, where: str) -> None:
    if not isinstance(it, dict) or set(it) != ISSUE_KEYS:
        _tamper(where + " 字段集合必须为 {rule_id,path,actual,limit,message}")
    if not isinstance(it["rule_id"], str) or not RULE_ID_RE.fullmatch(it["rule_id"]):
        _tamper(where + ".rule_id 非法")
    if not isinstance(it["path"], str) or not ISSUE_PATH_RE.fullmatch(it["path"]):
        _tamper(where + ".path 必须形如 /content/<field>（定位到具体字段）")
    actual = it["actual"]
    if not (actual is None or isinstance(actual, str)
            or (isinstance(actual, int) and not isinstance(actual, bool))):
        _tamper(where + ".actual 必须为整数/字符串/null")
    if isinstance(actual, str) and len(actual) > MAX_FIELD_TEXT:
        _tamper(where + ".actual 文本过长")
    limit = it["limit"]
    if not (isinstance(limit, str) or (isinstance(limit, int) and not isinstance(limit, bool))):
        _tamper(where + ".limit 必须为整数或字符串")
    if isinstance(limit, str) and not (1 <= len(limit) <= 64):
        _tamper(where + ".limit 字符串须 1..64 字符")
    if not _valid_message(it["message"]):
        _tamper(where + ".message 必须是 1.." + str(MAX_MESSAGE) + " 字符非空文本")


def _validate_output_doc(out: Any, where: str) -> None:
    def bad(msg: str):
        _tamper(where + "：" + msg)

    if not isinstance(out, dict):
        bad("顶层必须是 JSON 对象")
    if set(out) != OUTPUT_KEYS:
        bad("字段集合不是 nf-delivery-output/1（缺/多字段）")
    if out["schema"] != OUTPUT_SCHEMA:
        bad("schema 必须为 " + OUTPUT_SCHEMA)
    if not isinstance(out["id"], str) or not OUTPUT_ID_RE.fullmatch(out["id"]):
        bad("id 必须为 dso_<16hex>")
    if not isinstance(out["spec_id"], str) or not SPEC_ID_RE.fullmatch(out["spec_id"]):
        bad("spec_id 非法")
    if not _is_int(out["spec_version"]) or not (1 <= out["spec_version"] <= MAX_VERSION):
        bad("spec_version 非法")
    if not _hex64(out["spec_digest"]):
        bad("spec_digest 必须为 64 位小写 hex")
    src = out["source"]
    if not isinstance(src, dict) or set(src) != {"id", "digest"}:
        bad("source 必须恰含 {id,digest}")
    if not isinstance(src["id"], str) or not SOURCE_ID_RE.fullmatch(src["id"]):
        bad("source.id 非法")
    if not _hex64(src["digest"]):
        bad("source.digest 必须为 64 位小写 hex")
    form = out["form"]
    if form not in FORMS:
        bad("form 非法")
    content = out["content"]
    if not isinstance(content, dict):
        bad("content 必须是 JSON 对象")
    allowed = set(FORM_CONTENT_ORDER[form])
    extra = sorted(set(content) - allowed)
    if extra:
        bad("content 含形态 " + form + " 未允许字段 " + str(extra))
    for k, v in content.items():
        if k in ("width", "height"):
            if not _is_int(v) or not (1 <= v <= MAX_DIM):
                bad("content." + k + " 必须是 1.." + str(MAX_DIM) + " 的整数")
        elif not _valid_field_value(v):
            bad("content." + k + " 必须是 1.." + str(MAX_FIELD_TEXT) + " 字符非空文本")
    if form == "card":
        for k in ("width", "height"):
            if k not in content:
                bad("card content 缺 " + k)
    refs = out["source_refs"]
    if not isinstance(refs, list):
        bad("source_refs 必须是数组")
    order = [f for f in FORM_CONTENT_ORDER[form] if f in content]
    if len(refs) != len(order):
        bad("source_refs 数量必须等于 content 字段数（每个 content 字段一条来源 ref）")
    for i, r in enumerate(refs):
        if not isinstance(r, dict) or set(r) != SOURCE_REF_KEYS:
            bad("source_refs[" + str(i) + "] 字段集合必须为 {field,path,pointer,digest,value}")
        f = r["field"]
        if f != order[i]:
            bad("source_refs[" + str(i) + "].field 顺序/名称非法（期望 " + order[i] + "）")
        if r["path"] != SOURCES_DIR + "/" + src["id"] + ".json":
            bad("source_refs[" + str(i) + "].path 必须为 " + SOURCES_DIR + "/" + src["id"] + ".json")
        want_ptr = ("/" + f) if f in ("width", "height") else ("/fields/" + f)
        if r["pointer"] != want_ptr:
            bad("source_refs[" + str(i) + "].pointer 必须为 " + want_ptr)
        if not _hex64(r["digest"]):
            bad("source_refs[" + str(i) + "].digest 必须为 64 位小写 hex")
        if type(r["value"]) is not type(content[f]) or r["value"] != content[f]:
            bad("source_refs[" + str(i) + "].value 与 content." + f + " 不一致")
    status = out["status"]
    if status not in ("compliant", "violated"):
        bad("status 必须为 compliant|violated")
    issues = out["issues"]
    if not isinstance(issues, list):
        bad("issues 必须是数组")
    for i, it in enumerate(issues):
        _validate_issue(it, where + "/issues/" + str(i))
    if status == "compliant" and issues:
        bad("status=compliant 但 issues 非空（假 pass）")
    if status == "violated" and not issues:
        bad("status=violated 但 issues 为空")
    if not _hex64(out["output_digest"]):
        bad("output_digest 必须为 64 位小写 hex")
    if _dg({k: v for k, v in out.items() if k != "output_digest"}) != out["output_digest"]:
        bad("output_digest 复算不符（output 内容被改）")
    want_id = _compute_output_id(out["spec_id"], out["spec_version"], out["spec_digest"], src["id"], src["digest"])
    if out["id"] != want_id:
        bad("output id 与 spec/source 钉住摘要派生不符")


def _load_output(rootp: Path, oid: Any) -> tuple[dict, str]:
    if not isinstance(oid, str) or not OUTPUT_ID_RE.fullmatch(oid):
        _err("NF-DSP-001", "输出 id 必须为 dso_<16hex>，实际 " + repr(oid), path="$.output")
    rel = OUTPUTS_DIR + "/" + oid + ".json"
    p = rootp / rel
    if p.is_symlink():
        _tamper("输出不能是符号链接：" + rel)
    if not p.is_file():
        _err("NF-DSP-002", "输出不存在：" + oid + "（先 nf delivery-spec generate <spec> <source> --confirm）", path=rel)
    try:
        raw = p.read_bytes()
    except OSError as exc:
        _err("NF-DSP-002", "输出无法读取：" + oid + "（" + str(exc)[:120] + "）", path=rel)
    try:
        out = loads_strict(raw)
    except Exception as exc:  # noqa: BLE001
        _tamper("输出不是合法 UTF-8 JSON（禁 BOM/重复键/浮点）：" + rel + "（" + str(exc)[:140] + "）")
    _validate_output_doc(out, rel)
    if out["id"] != oid:
        _tamper("输出文件名与 id 不符：" + rel)
    return out, rel


def _load_all_outputs_strict(rootp: Path) -> list[tuple[dict, str]]:
    out: list[tuple[dict, str]] = []
    for p in _iter_dir_files(rootp / OUTPUTS_DIR):
        rel = OUTPUTS_DIR + "/" + p.name
        if not OUTPUT_ID_RE.fullmatch(p.stem):
            _tamper("输出文件名非法（须 dso_<16hex>.json）：" + rel)
        o, rel2 = _load_output(rootp, p.stem)
        out.append((o, rel2))
    out.sort(key=lambda x: x[0]["id"])
    return out


# --------------------------------------------------------------------------- live output state (current / stale / tamper)
def _resolve_output(rootp: Path, out: dict) -> tuple[list[str], dict | None, dict | None, bytes | None]:
    """返回 (stale_reasons, source_doc, spec_doc, source_raw)。
    reasons 为空时校验 output 必须等于由当前 source+spec 重算的结果（防自洽重签伪造）；不等→003。
    """
    reasons: list[str] = []
    src_doc: dict | None = None
    raw: bytes | None = None
    sid = out["source"]["id"]
    src_rel = SOURCES_DIR + "/" + sid + ".json"
    sp = rootp / src_rel
    if sp.is_symlink():
        _tamper("交付源不能是符号链接：" + src_rel)
    if not sp.is_file():
        reasons.append("source_missing")
    else:
        src_doc, raw, _ = _load_source(rootp, sid)
        if src_doc["source_digest"] != out["source"]["digest"]:
            reasons.append("source_changed")
    spec_doc: dict | None = None
    srel = _spec_rel(out["spec_id"], out["spec_version"])
    spp = rootp / srel
    if spp.is_symlink():
        _tamper("规格存档不能是符号链接：" + srel)
    if not spp.is_file():
        reasons.append("spec_missing")
    else:
        spec_doc, _ = _load_spec_path(rootp, spp)
        if spec_doc["id"] != out["spec_id"] or spec_doc["version"] != out["spec_version"]:
            _tamper("规格文件名与 id/version 不符：" + srel)
        if spec_doc["spec_digest"] != out["spec_digest"]:
            reasons.append("spec_changed")
        all_specs = _load_specs_for_id(rootp, out["spec_id"])
        latest = max(d["version"] for d, _ in all_specs) if all_specs else out["spec_version"]
        if latest > out["spec_version"]:
            reasons.append("spec_superseded")
    if not reasons:
        assert src_doc is not None and spec_doc is not None and raw is not None
        expected = _build_output(spec_doc, src_doc, src_rel, raw)
        if expected != out:
            _tamper("输出与当前 source/spec 重算不一致（content/source_refs/issues/status 被改或自洽重签伪造）："
                    + out["id"])
    return reasons, src_doc, spec_doc, raw


def _issues_line(issues: list[dict]) -> str:
    parts = []
    for it in issues:
        parts.append(it["rule_id"] + "@" + it["path"] + "(actual=" + json.dumps(it["actual"], ensure_ascii=False)
                     + ",limit=" + json.dumps(it["limit"], ensure_ascii=False) + ")")
    return "；".join(parts)


# --------------------------------------------------------------------------- write commands: add / update / generate
def _spec_write_result(action: str, doc: dict, previous: int | None) -> dict:
    res: dict[str, Any] = {"schema": SPEC_WRITE_SCHEMA, "action": action, "spec": doc, "id": doc["id"],
                           "version": doc["version"], "previous_version": previous,
                           "spec_digest": doc["spec_digest"], "path": _spec_rel(doc["id"], doc["version"])}
    res["result_digest"] = _dg(res)
    return res


def add(root: Any, file: Any, *, confirm: bool = False) -> dict:
    if not confirm:
        _err("NF-DSP-004", "add 会写 delivery-specs/<spec>.v<version>.json，须显式 --confirm（缺省零写）",
             path="$.confirm")
    draft = _read_draft(file)
    if not isinstance(draft, dict):
        _err("NF-DSP-001", "交付规格草稿非法：顶层必须是 JSON 对象", path="$.file")
    doc = copy.deepcopy(draft)
    if "version" not in doc:
        doc["version"] = 1
    if "spec_digest" not in doc:
        _validate_spec_doc(doc, "draft", input_mode=True, require_digest=False)
        doc["spec_digest"] = _spec_digest(doc)
    _validate_spec_doc(doc, "draft", input_mode=True)
    rootp = Path(root)
    sid = doc["id"]
    existing = _spec_files_for_id(rootp, sid)
    if existing:
        _err("NF-DSP-007", "spec id 已存在（" + str(len(existing)) + " 个版本）：" + sid
             + "；修改请用 update（写新版本，保留旧版本与旧输出）", path="$.id")
    path = rootp / _spec_rel(sid, doc["version"])
    if path.is_symlink():
        _tamper("目标规格路径是符号链接")
    if path.exists():
        _err("NF-DSP-007", "目标规格版本文件已存在：" + _spec_rel(sid, doc["version"]), path="$.spec")
    _atomic_write(path, _canonical_file_bytes(doc))
    return _spec_write_result("add", doc, None)


def update(root: Any, spec_id: Any, file: Any, *, confirm: bool = False) -> dict:
    if not isinstance(spec_id, str) or not SPEC_ID_RE.fullmatch(spec_id):
        _err("NF-DSP-001", "规格 id 必须为 ds_<小写标识符>，实际 " + repr(spec_id), path="$.spec")
    if not confirm:
        _err("NF-DSP-004", "update 会写 delivery-specs/<spec>.v<新版本>.json，须显式 --confirm（缺省零写）",
             path="$.confirm")
    rootp = Path(root)
    current = _load_specs_for_id(rootp, spec_id)
    if not current:
        _err("NF-DSP-002", "规格不存在：" + spec_id + "（新增请用 add）", path="$.spec")
    draft = _read_draft(file)
    if not isinstance(draft, dict):
        _err("NF-DSP-001", "交付规格草稿非法：顶层必须是 JSON 对象", path="$.file")
    if draft.get("id") != spec_id:
        _err("NF-DSP-001", "update 草稿的 id 必须等于目标规格 id：草稿 " + repr(draft.get("id")) + " vs " + repr(spec_id),
             path="$.file")
    latest = current[-1][0]["version"]
    new_version = latest + 1
    if new_version > MAX_VERSION:
        _err("NF-DSP-001", "规格版本已达上限 " + str(MAX_VERSION), path="$.spec")
    d = copy.deepcopy(draft)
    d.pop("version", None)
    d.pop("spec_digest", None)
    d["version"] = new_version
    _validate_spec_doc(d, "draft", input_mode=True, require_digest=False)
    d["spec_digest"] = _spec_digest(d)
    _validate_spec_doc(d, "draft", input_mode=True)
    path = rootp / _spec_rel(spec_id, new_version)
    if path.is_symlink():
        _tamper("目标规格路径是符号链接")
    if path.exists():
        _err("NF-DSP-007", "目标规格版本文件已存在：" + _spec_rel(spec_id, new_version), path="$.spec")
    _atomic_write(path, _canonical_file_bytes(d))
    return _spec_write_result("update", d, latest)


def generate(root: Any, spec_id: Any, source_id: Any, *, confirm: bool = False) -> dict:
    if not isinstance(spec_id, str) or not SPEC_ID_RE.fullmatch(spec_id):
        _err("NF-DSP-001", "规格 id 必须为 ds_<小写标识符>，实际 " + repr(spec_id), path="$.spec")
    if not isinstance(source_id, str) or not SOURCE_ID_RE.fullmatch(source_id):
        _err("NF-DSP-001", "源 id 必须为 dsrc_<小写标识符>，实际 " + repr(source_id), path="$.source")
    if not confirm:
        _err("NF-DSP-004", "generate 会写 delivery-spec-outputs/<output_id>.json，须显式 --confirm（缺省零写）",
             path="$.confirm")
    rootp = Path(root)
    specs = _load_specs_for_id(rootp, spec_id)
    if not specs:
        _err("NF-DSP-002", "规格不存在：" + spec_id + "（先 nf delivery-spec add <draft> --confirm）", path="$.spec")
    spec = specs[-1][0]
    source, raw, srel = _load_source(rootp, source_id)
    out = _build_output(spec, source, srel, raw)
    oid = out["id"]
    rel = OUTPUTS_DIR + "/" + oid + ".json"
    path = rootp / rel
    if path.is_symlink():
        _tamper("目标输出路径是符号链接")
    idempotent = False
    written = False
    if path.exists():
        existing, _ = _load_output(rootp, oid)
        if existing != out:
            _err("NF-DSP-007", "output id 已存在但内容不同（异常碰撞/被改），不覆盖：" + oid, path=rel)
        idempotent = True
    else:
        _atomic_write(path, _canonical_file_bytes(out))
        written = True
    res: dict[str, Any] = {"schema": GENERATE_SCHEMA, "action": "generate", "output_id": oid,
                           "idempotent": idempotent, "written": written, "path": rel, "output": out}
    res["result_digest"] = _dg(res)
    return res


# --------------------------------------------------------------------------- read: list / show / outputs
def list_specs(root: Any) -> dict:
    rootp = Path(root)
    specs: list[dict] = []
    invalid: list[dict] = []
    for p in _iter_dir_files(rootp / SPECS_DIR):
        rel = SPECS_DIR + "/" + p.name
        try:
            doc, _ = _load_spec_path(rootp, p)
            specs.append({"id": doc["id"], "version": doc["version"], "name": doc["name"], "form": doc["form"],
                          "rules_count": len(doc["rules"]), "spec_digest": doc["spec_digest"], "path": rel,
                          "latest": False})
        except AppError as exc:
            invalid.append({"path": rel, "code": exc.code, "message": exc.message or ""})
    latest_by: dict[str, int] = {}
    for s in specs:
        latest_by[s["id"]] = max(latest_by.get(s["id"], 0), s["version"])
    for s in specs:
        s["latest"] = s["version"] == latest_by[s["id"]]
    specs.sort(key=lambda s: (s["id"], s["version"]))
    sources: list[dict] = []
    for p in _iter_dir_files(rootp / SOURCES_DIR):
        rel = SOURCES_DIR + "/" + p.name
        try:
            raw = p.read_bytes()
            doc = loads_strict(raw)
            _validate_source_doc(doc, rel, p.stem)
            sources.append({"id": doc["id"], "title": doc["title"], "fields_count": len(doc["fields"]),
                            "source_digest": doc["source_digest"], "path": rel})
        except AppError as exc:
            invalid.append({"path": rel, "code": exc.code, "message": exc.message or ""})
        except Exception as exc:  # noqa: BLE001
            invalid.append({"path": rel, "code": "NF-DSP-003",
                            "message": "交付源不是合法 JSON：" + str(exc)[:120]})
    sources.sort(key=lambda x: x["id"])
    invalid.sort(key=lambda x: (x["path"], x["code"]))
    res: dict[str, Any] = {"schema": SPEC_LIST_SCHEMA, "specs": specs, "sources": sources, "invalid": invalid,
                           "counts": {"specs": len(latest_by), "versions": len(specs), "sources": len(sources),
                                      "invalid": len(invalid)}}
    res["list_digest"] = _dg(res)
    return res


def show_spec(root: Any, spec_id: Any, version: Any = None) -> dict:
    rootp = Path(root)
    if not isinstance(spec_id, str) or not SPEC_ID_RE.fullmatch(spec_id):
        _err("NF-DSP-001", "规格 id 必须为 ds_<小写标识符>，实际 " + repr(spec_id), path="$.spec")
    if version is not None:
        if isinstance(version, str) and version.isdigit():
            version = int(version)
        if not _is_int(version) or not (1 <= version <= MAX_VERSION):
            _err("NF-DSP-001", "version 必须是 1.." + str(MAX_VERSION) + " 的整数，实际 " + repr(version),
                 path="$.version")
    files = _spec_files_for_id(rootp, spec_id)
    if not files:
        _err("NF-DSP-002", "规格不存在：" + spec_id, path="$.spec")
    loaded: list[tuple[dict, str]] = []
    for p in files:
        doc, rel = _load_spec_path(rootp, p)
        if doc["id"] != spec_id:
            _tamper("规格文件名与 id 不符：" + rel)
        loaded.append((doc, rel))
    loaded.sort(key=lambda x: x[0]["version"])
    latest = loaded[-1][0]["version"]
    want = latest if version is None else int(version)
    target = next((x for x in loaded if x[0]["version"] == want), None)
    if target is None:
        _err("NF-DSP-002", "规格 " + spec_id + " 不存在版本 " + str(want), path="$.version")
    doc, rel = target
    res: dict[str, Any] = {"schema": SPEC_SHOW_SCHEMA, "id": spec_id, "version": doc["version"],
                           "latest_version": latest, "is_latest": doc["version"] == latest,
                           "versions": [x[0]["version"] for x in loaded], "spec": doc, "path": rel}
    res["show_digest"] = _dg(res)
    return res


def outputs(root: Any, source_id: Any = None) -> dict:
    rootp = Path(root)
    if source_id is not None and (not isinstance(source_id, str) or not SOURCE_ID_RE.fullmatch(source_id)):
        _err("NF-DSP-001", "源 id 必须为 dsrc_<小写标识符>，实际 " + repr(source_id), path="$.source")
    all_outputs = _load_all_outputs_strict(rootp)
    if source_id is not None:
        selected = [(o, rel) for o, rel in all_outputs if o["source"]["id"] == source_id]
    else:
        selected = all_outputs
    source_info: dict | None = None
    if source_id is not None:
        sp = rootp / SOURCES_DIR / (source_id + ".json")
        if sp.is_symlink():
            _tamper("交付源不能是符号链接：" + SOURCES_DIR + "/" + source_id + ".json")
        if sp.is_file():
            sdoc, sraw, srel = _load_source(rootp, source_id)
            source_info = {"id": sdoc["id"], "source_digest": sdoc["source_digest"],
                           "raw_digest": sha256_hex(sraw), "path": srel, "state": "current"}
        else:
            if not selected:
                _err("NF-DSP-002", "交付源不存在且没有任何输出：" + source_id, path="$.source")
            source_info = {"id": source_id, "source_digest": None, "raw_digest": None,
                           "path": SOURCES_DIR + "/" + source_id + ".json", "state": "missing"}
    spec_cache: dict[str, list[tuple[dict, str]]] = {}
    entries: list[dict] = []
    spec_agg: dict[tuple[str, int, str], dict] = {}
    for o, rel in selected:
        sid = o["spec_id"]
        if sid not in spec_cache:
            spec_cache[sid] = _load_specs_for_id(rootp, sid)
        specs_all = spec_cache[sid]
        latest_v = specs_all[-1][0]["version"] if specs_all else None
        reasons, _src_doc, spec_doc, _raw = _resolve_output(rootp, o)
        entry = {
            "output_id": o["id"], "output_digest": o["output_digest"], "path": rel,
            "source_id": o["source"]["id"],
            "spec_id": sid, "spec_version": o["spec_version"], "spec_digest": o["spec_digest"],
            "spec_name": spec_doc["name"] if spec_doc is not None else None,
            "form": o["form"], "status": o["status"],
            "compliant": (not reasons) and o["status"] == "compliant",
            "issues": copy.deepcopy(o["issues"]),
            "state": "stale" if reasons else "current", "stale": bool(reasons), "stale_reasons": list(reasons),
        }
        entries.append(entry)
        key = (sid, o["spec_version"], o["spec_digest"])
        if key not in spec_agg:
            spec_agg[key] = {
                "spec_id": sid, "spec_version": o["spec_version"],
                "name": spec_doc["name"] if spec_doc is not None else None,
                "form": spec_doc["form"] if spec_doc is not None else o["form"],
                "spec_digest": o["spec_digest"], "resolved": spec_doc is not None,
                "latest_version": latest_v, "is_latest": latest_v == o["spec_version"], "output_ids": [],
            }
        spec_agg[key]["output_ids"].append(o["id"])
    entries.sort(key=lambda e: e["output_id"])
    specs_out = sorted((dict(v, output_ids=sorted(v["output_ids"])) for v in spec_agg.values()),
                       key=lambda s: (s["spec_id"], s["spec_version"]))
    counts = {
        "outputs": len(entries),
        "compliant": sum(1 for e in entries if e["status"] == "compliant"),
        "violated": sum(1 for e in entries if e["status"] == "violated"),
        "current": sum(1 for e in entries if e["state"] == "current"),
        "stale": sum(1 for e in entries if e["state"] == "stale"),
        "specs": len(specs_out),
    }
    res: dict[str, Any] = {"schema": OUTPUTS_SCHEMA, "source_id": source_id, "source": source_info,
                           "outputs": entries, "specs": specs_out, "counts": counts}
    res["outputs_digest"] = _dg(res)
    return res


# --------------------------------------------------------------------------- read: check / verify
def _check_result(mode: str, out: dict, state: str, reasons: list[str], compliant: bool, status: str) -> dict:
    res: dict[str, Any] = {
        "schema": CHECK_SCHEMA, "mode": mode, "output_id": out["id"], "state": state, "stale": state == "stale",
        "stale_reasons": list(reasons), "compliant": compliant, "status": status, "issues": copy.deepcopy(out["issues"]),
        "output": out,
        "spec": {"id": out["spec_id"], "version": out["spec_version"], "digest": out["spec_digest"]},
        "source": {"id": out["source"]["id"], "digest": out["source"]["digest"]},
        "check_digest": "",
    }
    res["check_digest"] = _dg({k: v for k, v in res.items() if k != "check_digest"})
    return res


def check(root: Any, target: Any, source_id: Any = None) -> dict:
    rootp = Path(root)
    if source_id is not None:
        if not isinstance(target, str) or not SPEC_ID_RE.fullmatch(target):
            _err("NF-DSP-001", "check 预览的规格 id 必须为 ds_<小写标识符>，实际 " + repr(target), path="$.spec")
        if not isinstance(source_id, str) or not SOURCE_ID_RE.fullmatch(source_id):
            _err("NF-DSP-001", "源 id 必须为 dsrc_<小写标识符>，实际 " + repr(source_id), path="$.source")
        specs = _load_specs_for_id(rootp, target)
        if not specs:
            _err("NF-DSP-002", "规格不存在：" + target, path="$.spec")
        spec = specs[-1][0]
        source, raw, srel = _load_source(rootp, source_id)
        out = _build_output(spec, source, srel, raw)
        compliant = out["status"] == "compliant"
        res = _check_result("live", out, "current", [], compliant, out["status"])
        if not compliant:
            _err("NF-DSP-005", "交付预览不合规（violated，" + str(len(out["issues"])) + " 项）："
                 + _issues_line(out["issues"]), result=res)
        return res
    if not isinstance(target, str) or not OUTPUT_ID_RE.fullmatch(target):
        _err("NF-DSP-001", "check 目标必须为输出 id（dso_<16hex>），或 check <SPEC> <SOURCE> 做实时预览；实际 "
             + repr(target), path="$.target")
    out, _rel = _load_output(rootp, target)
    reasons, _src_doc, _spec_doc, _raw = _resolve_output(rootp, out)
    if reasons:
        res = _check_result("stored", out, "stale", reasons, False, "stale")
        _err("NF-DSP-006", "交付输出已 stale（" + ",".join(reasons) + "），不再对当前规格/源承诺合规：" + out["id"]
             + "；请 nf delivery-spec generate <spec> <source> --confirm 重新生成新输出", result=res)
    compliant = out["status"] == "compliant"
    res = _check_result("stored", out, "current", [], compliant, out["status"])
    if not compliant:
        _err("NF-DSP-005", "交付输出不合规（violated，" + str(len(out["issues"])) + " 项）："
             + _issues_line(out["issues"]), result=res)
    return res


def verify(root: Any, output_id: Any = None) -> dict:
    rootp = Path(root)
    if output_id is not None and (not isinstance(output_id, str) or not OUTPUT_ID_RE.fullmatch(output_id)):
        _err("NF-DSP-001", "verify 目标必须为输出 id（dso_<16hex>），实际 " + repr(output_id), path="$.output")
    specs = _load_all_specs_strict(rootp)
    sources: list[tuple[dict, bytes, str]] = []
    for p in _iter_dir_files(rootp / SOURCES_DIR):
        rel = SOURCES_DIR + "/" + p.name
        if not SOURCE_ID_RE.fullmatch(p.stem):
            _tamper("交付源文件名非法（须 dsrc_<...>.json）：" + rel)
        doc, raw, rel2 = _load_source(rootp, p.stem)
        if rel2 != rel:
            _tamper("交付源文件名与 id 不符：" + rel)
        sources.append((doc, raw, rel2))
    sources.sort(key=lambda x: x[0]["id"])
    all_outputs = _load_all_outputs_strict(rootp)
    states: dict[str, list[str]] = {}
    for o, _rel in all_outputs:
        reasons, _src, _spec, _raw = _resolve_output(rootp, o)
        states[o["id"]] = reasons
    if output_id is not None:
        target = next((o for o, _ in all_outputs if o["id"] == output_id), None)
        if target is None:
            _err("NF-DSP-002", "输出不存在：" + output_id, path="$.output")
        assert target is not None
        sel_specs = [(d, r) for d, r in specs if d["id"] == target["spec_id"]]
        sel_sources = [(d, r, rel) for d, r, rel in sources if d["id"] == target["source"]["id"]]
        sel_outputs = [(o, r) for o, r in all_outputs if o["id"] == output_id]
        scope = {"kind": "output", "output_id": output_id}
    else:
        sel_specs, sel_sources, sel_outputs = specs, sources, all_outputs
        scope = {"kind": "all", "output_id": None}
    latest_by: dict[str, int] = {}
    for d, _ in sel_specs:
        latest_by[d["id"]] = max(latest_by.get(d["id"], 0), d["version"])
    items: list[dict] = []
    for doc, _raw, _rel in sel_sources:
        items.append({"kind": "source", "id": doc["id"], "digest": doc["source_digest"], "version": None,
                      "state": "current"})
    for doc, _rel in sel_specs:
        items.append({"kind": "spec", "id": doc["id"], "digest": doc["spec_digest"], "version": doc["version"],
                      "state": "current" if doc["version"] == latest_by[doc["id"]] else "superseded"})
    for o, _rel in sel_outputs:
        items.append({"kind": "output", "id": o["id"], "digest": o["output_digest"], "version": o["spec_version"],
                      "state": "stale" if states[o["id"]] else "current"})
    stale_outputs = sorted(o["id"] for o, _ in sel_outputs if states[o["id"]])
    counts = {
        "sources": len(sel_sources), "spec_ids": len(latest_by), "spec_versions": len(sel_specs),
        "outputs": len(sel_outputs),
        "compliant": sum(1 for o, _ in sel_outputs if o["status"] == "compliant"),
        "violated": sum(1 for o, _ in sel_outputs if o["status"] == "violated"),
        "stale": len(stale_outputs), "invalid": 0,
    }
    verified = not (scope["kind"] == "output" and stale_outputs)
    res: dict[str, Any] = {"schema": VERIFY_SCHEMA, "verified": verified, "scope": scope, "counts": counts,
                           "items": items, "stale_outputs": stale_outputs, "checks": list(VERIFY_CHECKS)}
    res["verify_digest"] = _dg(res)
    if scope["kind"] == "output" and stale_outputs:
        o = sel_outputs[0][0]
        _err("NF-DSP-006", "verify 目标输出已 stale（" + ",".join(states[o["id"]]) + "）：" + o["id"]
             + "；请重新 generate 新输出（旧输出保留，不覆盖）", result=res)
    return res
