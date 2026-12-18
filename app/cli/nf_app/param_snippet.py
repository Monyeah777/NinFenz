"""V7-23 带参片段库（nf-param-snippet/1，纯 Python CLI/模块）。

共享片段声明 params[{name,required,type,default?}] + body（{{name}} 占位与 {{>child key=val}} 嵌套调用）；
render/expand 给值后递归展开为最终文本；值一律按数据插入、绝不二次解析（含 {{ / }} 的值直接拒绝）；
缺参/未知参数/类型错逐条 path+missing+hint 且零写、无半成品输出；嵌套缺子片段/缺参/超深/循环（精确链
A -> B -> A）报错零写；update 以 --confirm + 可选 --revision 乐观锁追加新版本并保留旧版本文件/历史；
父片段只存对子片段 id 的引用，子片段更新后所有父片段下次 render/expand/export 自动取新内容；
export 写 <root>/snippet-exports/ 下的受控目录快照（manifest/expansion/sources/text），旧快照原样保留、
自包含 verify（含从 sources 重放展开）；--current 时源已更新→stale；任何 digest/文件/文本/重放不符→
tamper；insert 写 <root>/snippet-inserts/ 受控新文件。仅参数内建类型 string/integer/boolean，禁脚本/eval。
"""
from __future__ import annotations

import json
import os
import re
import shutil
import tempfile
from pathlib import Path
from typing import Any

from .canonical import canonical_bytes, digest, sha256_hex
from .errors import AppError

SCHEMA = "nf-param-snippet/1"
EXPANSION_SCHEMA = "nf-param-snippet-expansion/1"
SHOW_SCHEMA = "nf-param-snippet-show/1"
LIST_SCHEMA = "nf-param-snippet-list/1"
CREATE_SCHEMA = "nf-param-snippet-create/1"
UPDATE_SCHEMA = "nf-param-snippet-update/1"
REFERENCES_SCHEMA = "nf-param-snippet-references/1"
EXPORT_SCHEMA = "nf-param-snippet-export/1"
MANIFEST_SCHEMA = "nf-param-snippet-manifest/1"
SOURCES_SCHEMA = "nf-param-snippet-sources/1"
VERIFY_SCHEMA = "nf-param-snippet-verify/1"
INSERT_SCHEMA = "nf-param-snippet-insert/1"

SNIPPETS_DIR = "param-snippets"
VERSIONS_DIR = "versions"
EXPORTS_DIR = "snippet-exports"
INSERTS_DIR = "snippet-inserts"
MAX_DEPTH = 16
MAX_PARAMS = 32
MAX_REFS = 64
MAX_BODY = 65536
MAX_NAME = 80
MAX_BY = 80
PARAM_TYPES = ("string", "integer", "boolean")

ID_RE = re.compile(r"^snp_[0-9a-f]{16}$")
EXPORT_ID_RE = re.compile(r"^pex_[0-9a-f]{16}$")
PARAM_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,39}$")
INT_TEXT_RE = re.compile(r"^-?[0-9]+$")
RECORD_KEYS = {"schema", "id", "name", "revision", "params", "body", "references", "history", "snippet_digest"}
EXPANSION_KEYS = {"schema", "root", "values", "provided", "defaults_used", "missing", "unknown", "type_errors",
                  "text", "unresolved", "trace", "used", "depth", "node_count", "params_digest", "text_digest",
                  "expansion_digest"}
MANIFEST_KEYS = {"schema", "export_id", "root", "params", "expansion_digest", "text_digest", "text_bytes",
                 "files", "manifest_digest"}
VERIFY_KEYS = {"schema", "mode", "verified", "issues", "checks", "stale", "snippet_id", "revision",
               "snippet_digest", "export_id", "manifest_digest", "expansion_digest", "live", "missing_children",
               "verify_digest"}

_FIX_TAMPER = "不要手改 param-snippets/ 或 snippet-exports/ 下的文件；从可信副本恢复，或重新 create/update/export"
_FIX_INPUT = "按 nf param-snippet --help 与 app/schema/param-snippet/*.schema.json 修正输入；本次未写任何文件"


class _TemplateError(ValueError):
    pass


class _TamperError(ValueError):
    pass


def _err(code: str, message: str, *, fix: str | None = None, path: str | None = None, result: Any = None):
    raise AppError(code, message=message, fix=fix, path=path, result=result)


def _require(cond: bool, message: str):
    if not cond:
        raise _TamperError(message)


# --------------------------------------------------------------------------- JSON / paths


def _no_dup_pairs(pairs):
    obj: dict = {}
    for k, v in pairs:
        if k in obj:
            raise ValueError(f"重复键 {k!r}")
        obj[k] = v
    return obj


def _bad_const(token: str):
    raise ValueError(f"不允许的 JSON 常量 {token}")


def _parse_json_text(text: str, *, what: str, code: str, fix: str | None = None) -> Any:
    try:
        value = json.loads(text, object_pairs_hook=_no_dup_pairs, parse_constant=_bad_const)
    except (ValueError, TypeError) as exc:
        _err(code, f"{what} 不是合法 JSON: {exc}", fix=fix or _FIX_INPUT, result={"invalid_json": str(exc)})
    try:
        canonical_bytes(value)
    except Exception as exc:  # CanonicalError
        _err(code, f"{what} 含不可 canonical 的值（浮点/非法类型）: {exc}", fix=fix or _FIX_INPUT)
    return value


def _read_input_json(source: str, *, what: str, code: str) -> Any:
    if not isinstance(source, str) or not source:
        _err(code, f"{what} 路径不能为空", fix=_FIX_INPUT)
    if source == "-":
        import sys
        return _parse_json_text(sys.stdin.read(), what=what, code=code)
    raw = source[1:] if source.startswith("@") else source
    p = Path(raw).expanduser()
    if not p.is_file():
        _err(code, f"{what} 文件不存在: {raw}", fix=_FIX_INPUT)
    try:
        text = p.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        _err(code, f"{what} 读取失败: {exc}", fix=_FIX_INPUT)
    return _parse_json_text(text, what=what, code=code)


def _snippets_dir(root: Path) -> Path:
    return Path(root) / SNIPPETS_DIR


def _snippet_path(root: Path, sid: str) -> Path:
    return _snippets_dir(root) / (sid + ".json")


def _versions_dir(root: Path, sid: str) -> Path:
    return _snippets_dir(root) / VERSIONS_DIR / sid


def _rel(root: Path, path: Path) -> str:
    try:
        return path.relative_to(root).as_posix()
    except ValueError:
        return path.as_posix()


def _write_new_file(path: Path, data: bytes) -> None:
    """写新文件；已存在则不覆盖（失败时只清理本次临时文件）。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix="." + path.name + ".tmp-", dir=str(path.parent))
    tmp = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except Exception:
        try:
            if tmp.exists():
                tmp.unlink()
        except OSError:
            pass
        raise


# --------------------------------------------------------------------------- ids / scalars


def _valid_name(name: Any) -> bool:
    if not isinstance(name, str) or not (1 <= len(name) <= MAX_NAME):
        return False
    if name != name.strip() or any(ch in name for ch in "\r\n\t\x00"):
        return False
    return True


def _valid_by(value: Any) -> bool:
    return isinstance(value, str) and 1 <= len(value) <= MAX_BY and value == value.strip() and not any(
        ch in value for ch in "\r\n\t\x00")


def snippet_id_for_name(name: str) -> str:
    return "snp_" + digest({"kind": SCHEMA, "name": name})[:16]


def _resolve_id(ref: Any) -> str:
    if not isinstance(ref, str) or not ref.strip():
        _err("NF-PSN-009", "片段 id/name 不能为空", fix="给 snp_<16hex> 或片段 name；nf param-snippet list 查看", path="$.target")
    ref = ref.strip()
    if ID_RE.fullmatch(ref):
        return ref
    if _valid_name(ref):
        return snippet_id_for_name(ref)
    _err("NF-PSN-009", f"片段目标不存在或 id/name 非法: {ref!r}",
         fix="给 snp_<16hex> 或合法片段 name（1..80 字符，首尾无空白）；nf param-snippet list 查看", path="$.target")


def _is_int(v: Any) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def _type_ok(value: Any, typ: str) -> bool:
    if typ == "string":
        return isinstance(value, str)
    if typ == "integer":
        return _is_int(value)
    if typ == "boolean":
        return isinstance(value, bool)
    return False


def _actual_type(value: Any) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, int):
        return "integer"
    if isinstance(value, float):
        return "number"
    if isinstance(value, str):
        return "string"
    if isinstance(value, list):
        return "array"
    if isinstance(value, dict):
        return "object"
    return type(value).__name__


def _format_scalar(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    return value


# --------------------------------------------------------------------------- template parser


def _parse_include(body: str, i: int, start: int) -> tuple[dict, int]:
    n = len(body)
    while i < n and body[i].isspace():
        i += 1
    t0 = i
    while i < n and not body[i].isspace() and body[i] not in '{}':
        i += 1
    target = body[t0:i]
    if not target:
        raise _TemplateError(f"位置 {start}: 嵌套调用 {{>...}} 缺少子片段 id/name")
    if ID_RE.fullmatch(target):
        child_id = target
    elif _valid_name(target) and not any(ch in target for ch in "{}='\""):
        child_id = snippet_id_for_name(target)
    else:
        raise _TemplateError(f"位置 {start}: 子片段目标 {target!r} 既不是 snp_<16hex> 也不是合法 name")
    args: list[dict] = []
    seen: set[str] = set()
    while True:
        while i < n and body[i].isspace():
            i += 1
        if i >= n:
            raise _TemplateError(f"位置 {start}: 嵌套调用 {{>...}} 未闭合（缺 }}}}）")
        if body.startswith("}}", i):
            return {"kind": "include", "child_id": child_id, "target": target, "args": args, "offset": start}, i + 2
        k0 = i
        while i < n and body[i] not in " \t\r\n=}{":
            i += 1
        key = body[k0:i]
        if not PARAM_NAME_RE.fullmatch(key):
            raise _TemplateError(f"位置 {k0}: 嵌套调用参数名非法: {key!r}（需 [A-Za-z_][A-Za-z0-9_]{{0,39}}）")
        if key in seen:
            raise _TemplateError(f"位置 {k0}: 嵌套调用重复传参 {key}")
        seen.add(key)
        while i < n and body[i].isspace():
            i += 1
        if i >= n or body[i] != "=":
            raise _TemplateError(f"位置 {k0}: 嵌套调用参数 {key} 缺少 =<值>")
        i += 1
        while i < n and body[i].isspace():
            i += 1
        if i >= n:
            raise _TemplateError(f"位置 {start}: 嵌套调用 {{>...}} 未闭合")
        if body.startswith("{{", i):
            j = body.find("}}", i + 2)
            if j < 0:
                raise _TemplateError(f"位置 {i}: 参数转发占位未闭合")
            inner = body[i + 2:j].strip()
            if not PARAM_NAME_RE.fullmatch(inner):
                raise _TemplateError(f"位置 {i}: 参数转发只支持 {{{{param}}}}，实际 {{{{{inner}}}}}")
            args.append({"name": key, "kind": "param", "value": inner})
            i = j + 2
        elif body[i] in "\"'":
            quote = body[i]
            i += 1
            j = body.find(quote, i)
            if j < 0:
                raise _TemplateError(f"位置 {i}: 嵌套调用参数字符串未闭合")
            value = body[i:j]
            if "{{" in value or "}}" in value:
                raise _TemplateError(f"位置 {i}: 嵌套调用字面量不得含模板定界符 {{{{ 或 }}}}")
            args.append({"name": key, "kind": "literal", "value": value})
            i = j + 1
        else:
            v0 = i
            while i < n and not body[i].isspace() and not body.startswith("}}", i) and body[i] not in "{}":
                i += 1
            value = body[v0:i]
            if not value:
                raise _TemplateError(f"位置 {v0}: 嵌套调用参数 {key} 缺值")
            if "{{" in value or "}}" in value:
                raise _TemplateError(f"位置 {v0}: 嵌套调用字面量不得含模板定界符 {{{{ 或 }}}}")
            args.append({"name": key, "kind": "literal", "value": value})


def parse_body(body: str) -> list[dict]:
    if not isinstance(body, str):
        raise _TemplateError("body 必须是字符串")
    if not body:
        raise _TemplateError("body 不能为空")
    if len(body) > MAX_BODY:
        raise _TemplateError(f"body 超过 {MAX_BODY} 字符上限")
    tokens: list[dict] = []
    lit: list[str] = []
    n = len(body)
    i = 0

    def flush() -> None:
        if lit:
            tokens.append({"kind": "text", "text": "".join(lit)})
            lit.clear()

    while i < n:
        j_open = body.find("{{", i)
        j_close = body.find("}}", i)
        if j_close >= 0 and (j_open < 0 or j_close < j_open):
            raise _TemplateError(f"位置 {j_close}: 出现未配对的 }}}}（字面文本不得含模板定界符）")
        if j_open < 0:
            lit.append(body[i:])
            break
        if j_open > i:
            lit.append(body[i:j_open])
        flush()
        k = j_open + 2
        while k < n and body[k].isspace():
            k += 1
        if k < n and body[k] == ">":
            tok, i = _parse_include(body, k + 1, j_open)
            tokens.append(tok)
            continue
        j = body.find("}}", k)
        if j < 0:
            raise _TemplateError(f"位置 {j_open}: 占位符未闭合（缺 }}}}）")
        inner = body[k:j].strip()
        if not PARAM_NAME_RE.fullmatch(inner):
            raise _TemplateError(f"位置 {j_open}: 占位符名非法: {{{{ {inner} }}}}（只支持 {{{{param}}}} 或 {{{{>child ...}}}}）")
        tokens.append({"kind": "param", "name": inner})
        i = j + 2
    flush()
    return tokens


def _references(tokens: list[dict]) -> list[str]:
    out: list[str] = []
    for t in tokens:
        if t["kind"] == "include" and t["child_id"] not in out:
            out.append(t["child_id"])
    return out


def _used_param_names(tokens: list[dict]) -> set[str]:
    used: set[str] = set()
    for t in tokens:
        if t["kind"] == "param":
            used.add(t["name"])
        elif t["kind"] == "include":
            for a in t["args"]:
                if a["kind"] == "param":
                    used.add(a["value"])
    return used


# --------------------------------------------------------------------------- record validation


def _norm_params(params: Any, *, code: str) -> list[dict]:
    fix = _FIX_INPUT if code == "NF-PSN-001" else _FIX_TAMPER
    if params is None:
        params = []
    if not isinstance(params, list):
        _err(code, "params 必须是数组", fix=fix, path="$.params")
    if len(params) > MAX_PARAMS:
        _err(code, f"params 超过 {MAX_PARAMS} 个上限", fix=fix, path="$.params")
    out: list[dict] = []
    seen: set[str] = set()
    for idx, p in enumerate(params):
        pp = f"$.params[{idx}]"
        if not isinstance(p, dict):
            _err(code, f"{pp} 必须是对象", fix=fix, path=pp)
        extra = set(p) - {"name", "required", "type", "default"}
        if extra:
            _err(code, f"{pp} 含未知字段: {sorted(extra)}（只允许 name/required/type/default）", fix=fix, path=pp)
        name = p.get("name")
        if not isinstance(name, str) or not PARAM_NAME_RE.fullmatch(name):
            _err(code, f"{pp}.name 非法: {name!r}（需 [A-Za-z_][A-Za-z0-9_]{{0,39}}）", fix=fix, path=pp + ".name")
        if name in seen:
            _err(code, f"{pp}.name 重复: {name}", fix=fix, path=pp + ".name")
        seen.add(name)
        required = p.get("required")
        if not isinstance(required, bool):
            _err(code, f"{pp}.required 必须是 boolean", fix=fix, path=pp + ".required")
        typ = p.get("type", "string")
        if typ not in PARAM_TYPES:
            _err(code, f"{pp}.type 非法: {typ!r}（只支持 string|integer|boolean）", fix=fix, path=pp + ".type")
        item: dict = {"name": name, "required": required, "type": typ}
        if "default" in p:
            val = p["default"]
            if required:
                _err(code, f"{pp}: required=true 的参数不得声明 default（去掉 default 或改 required=false）", fix=fix, path=pp)
            if not _type_ok(val, typ):
                _err(code, f"{pp}.default 类型不符: 需要 {typ}，实际 {_actual_type(val)}", fix=fix, path=pp + ".default")
            if isinstance(val, str) and ("{{" in val or "}}" in val):
                _err(code, f"{pp}.default 不得含模板定界符 {{{{ 或 }}}}", fix=fix, path=pp + ".default")
            item["default"] = val
        out.append(item)
    return out


def _validate_history_shape(history: Any, revision: int, *, code: str) -> None:
    fix = _FIX_INPUT if code == "NF-PSN-001" else _FIX_TAMPER
    if not isinstance(history, list) or len(history) != revision:
        _err(code, f"history 必须恰有 {revision} 条（与 revision 一致）", fix=fix, path="$.history")
    for idx, e in enumerate(history):
        ep = f"$.history[{idx}]"
        if not isinstance(e, dict) or set(e) != {"revision", "by", "changed", "previous_digest"}:
            _err(code, f"{ep} 必须恰含 revision/by/changed/previous_digest", fix=fix, path=ep)
        if e["revision"] != idx + 1 or not _is_int(e["revision"]):
            _err(code, f"{ep}.revision 必须为 {idx + 1}", fix=fix, path=ep)
        if not _valid_by(e["by"]):
            _err(code, f"{ep}.by 非法", fix=fix, path=ep)
        ch = e["changed"]
        if not isinstance(ch, list) or not ch or any(x not in ("params", "body") for x in ch) or len(set(ch)) != len(ch):
            _err(code, f"{ep}.changed 必须是非空且不重复的 params/body 子集", fix=fix, path=ep)
        prev = e["previous_digest"]
        if idx == 0:
            if prev is not None:
                _err(code, f"{ep}.previous_digest 首版必须为 null", fix=fix, path=ep)
        elif not isinstance(prev, str) or not re.fullmatch(r"[0-9a-f]{64}", prev):
            _err(code, f"{ep}.previous_digest 必须为 64hex", fix=fix, path=ep)


def _validate_record(rec: Any, *, code: str) -> dict:
    """严格 closed 校验 nf-param-snippet/1 + snippet_digest/id/body/references/history 形状。"""
    fix = _FIX_INPUT if code == "NF-PSN-001" else _FIX_TAMPER
    if not isinstance(rec, dict):
        _err(code, "片段记录必须是 JSON 对象", fix=fix, result={"tamper": "record not object"})
    keys = set(rec)
    if keys != RECORD_KEYS:
        _err(code, f"片段记录字段不合法: 多出 {sorted(keys - RECORD_KEYS)} 缺少 {sorted(RECORD_KEYS - keys)}",
             fix=fix, result={"tamper": "record keys"})
    if rec["schema"] != SCHEMA:
        _err(code, f"schema 必须为 {SCHEMA}", fix=fix, result={"tamper": "schema"})
    name = rec["name"]
    if not _valid_name(name):
        _err(code, "name 非法（1..80 字符、首尾无空白、无控制符）", fix=fix, result={"tamper": "name"})
    sid = rec["id"]
    if not isinstance(sid, str) or sid != snippet_id_for_name(name):
        _err(code, f"id 与 name 派生不一致（需 {snippet_id_for_name(name)}）", fix=fix, result={"tamper": "id"})
    rev = rec["revision"]
    if not _is_int(rev) or rev < 1:
        _err(code, "revision 必须是 >=1 的整数", fix=fix, result={"tamper": "revision"})
    params = _norm_params(rec["params"], code=code)
    if params != rec["params"]:
        _err(code, "params 未按规范形态存储（type/字段集不一致）", fix=fix, result={"tamper": "params"})
    body = rec["body"]
    if not isinstance(body, str):
        _err(code, "body 必须是字符串", fix=fix, result={"tamper": "body"})
    try:
        tokens = parse_body(body)
    except _TemplateError as exc:
        _err(code, f"body 模板非法: {exc}", fix=fix, result={"tamper": "body template"})
    refs = _references(tokens)
    if rec["references"] != refs:
        _err(code, "references 与 body 实际嵌套引用不一致", fix=fix, result={"tamper": "references"})
    _validate_history_shape(rec["history"], rev, code=code)
    body_digest = digest({k: v for k, v in rec.items() if k != "snippet_digest"})
    if rec["snippet_digest"] != body_digest:
        _err(code, f"snippet_digest 不符（应为 {body_digest}）", fix=fix, result={"tamper": "snippet_digest"})
    return rec


# --------------------------------------------------------------------------- storage load / verify


def _parse_stored_record(raw: bytes, *, what: str) -> dict:
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        _err("NF-PSN-008", f"{what} 不是合法 UTF-8: {exc}", fix=_FIX_TAMPER, result={"tamper": what})
    try:
        rec = json.loads(text, object_pairs_hook=_no_dup_pairs, parse_constant=_bad_const)
    except (ValueError, TypeError) as exc:
        _err("NF-PSN-008", f"{what} 不是合法 JSON: {exc}", fix=_FIX_TAMPER, result={"tamper": what})
    try:
        if canonical_bytes(rec) != raw:
            _err("NF-PSN-008", f"{what} 不是 canonical JSON 字节（可能被重写/改动）", fix=_FIX_TAMPER,
                 result={"tamper": what})
    except AppError:
        raise
    except Exception as exc:
        _err("NF-PSN-008", f"{what} 不可 canonical: {exc}", fix=_FIX_TAMPER, result={"tamper": what})
    _validate_record(rec, code="NF-PSN-008")
    return rec


def _verify_history(root: Path, sid: str, rec: dict, raw_current: bytes) -> list[dict]:
    rev = rec["revision"]
    vdir = _versions_dir(root, sid)
    versions: list[dict] = []
    prev_digest: str | None = None
    for i in range(1, rev + 1):
        vp = vdir / f"v{i}.json"
        if not vp.is_file() or vp.is_symlink():
            _err("NF-PSN-008", f"版本历史缺失或非法: {_rel(root, vp)}（revision {i}）", fix=_FIX_TAMPER,
                 result={"tamper": "version file missing", "revision": i})
        try:
            vraw = vp.read_bytes()
        except OSError as exc:
            _err("NF-PSN-008", f"版本文件读取失败: {exc}", fix=_FIX_TAMPER)
        vrec = _parse_stored_record(vraw, what=f"版本 {i}")
        if vrec["id"] != sid or vrec["revision"] != i or vrec["name"] != rec["name"]:
            _err("NF-PSN-008", f"版本文件 {i} 的 id/revision/name 与当前记录不一致", fix=_FIX_TAMPER,
                 result={"tamper": "version identity", "revision": i})
        if vrec["history"] != rec["history"][:i]:
            _err("NF-PSN-008", f"版本文件 {i} 的 history 不是当前 history 的前缀", fix=_FIX_TAMPER,
                 result={"tamper": "history prefix", "revision": i})
        if i == 1:
            if vrec["history"][0]["previous_digest"] is not None:
                _err("NF-PSN-008", "首版 history.previous_digest 必须为 null", fix=_FIX_TAMPER)
        elif vrec["history"][i - 1]["previous_digest"] != prev_digest:
            _err("NF-PSN-008", f"revision {i} 的 previous_digest 与 revision {i - 1} 的 snippet_digest 不符",
                 fix=_FIX_TAMPER, result={"tamper": "history chain", "revision": i})
        prev_digest = vrec["snippet_digest"]
        versions.append({"revision": i, "snippet_digest": vrec["snippet_digest"], "current": i == rev})
    if vdir.is_dir():
        allowed = {f"v{i}.json" for i in range(1, rev + 1)}
        for p in vdir.iterdir():
            if p.name not in allowed:
                _err("NF-PSN-008", f"版本目录多余文件: {_rel(root, p)}", fix=_FIX_TAMPER,
                     result={"tamper": "extra version file"})
    if prev_digest != rec["snippet_digest"]:
        _err("NF-PSN-008", "当前记录 snippet_digest 与最新版本文件不一致", fix=_FIX_TAMPER,
             result={"tamper": "current vs latest version"})
    latest = vdir / f"v{rev}.json"
    try:
        if latest.read_bytes() != raw_current:
            _err("NF-PSN-008", "当前记录字节与最新版本文件不一致", fix=_FIX_TAMPER,
                 result={"tamper": "current bytes"})
    except OSError:
        _err("NF-PSN-008", "最新版本文件读取失败", fix=_FIX_TAMPER)
    return versions


def _load_by_id(root: Path, sid: str) -> tuple[dict, list[dict], bytes]:
    if not ID_RE.fullmatch(sid):
        _err("NF-PSN-009", f"片段 id 非法: {sid!r}", fix="snp_<16hex>")
    path = _snippet_path(root, sid)
    if path.is_symlink():
        _err("NF-PSN-008", f"片段文件不得为符号链接: {_rel(root, path)}", fix=_FIX_TAMPER)
    if not path.is_file():
        _err("NF-PSN-009", f"片段不存在: {sid}", fix="nf param-snippet list 查看已有片段；先 create", path="$.target")
    try:
        raw = path.read_bytes()
    except OSError as exc:
        _err("NF-PSN-008", f"片段文件读取失败: {exc}", fix=_FIX_TAMPER)
    rec = _parse_stored_record(raw, what=f"片段 {sid}")
    if rec["id"] != sid:
        _err("NF-PSN-008", f"片段文件 {sid}.json 内 id 不一致", fix=_FIX_TAMPER,
             result={"tamper": "filename id"})
    versions = _verify_history(root, sid, rec, raw)
    return rec, versions, raw


def load_snippet(root: Path, ref: Any) -> dict:
    sid = _resolve_id(ref)
    rec, _versions, _raw = _load_by_id(root, sid)
    return rec


# --------------------------------------------------------------------------- cycle detection


def _detect_cycle(root: Path, start_id: str, start_refs: list[str]) -> list[str] | None:
    stack: list[str] = []
    done: set[str] = set()

    def refs_of(sid: str) -> list[str]:
        if sid == start_id:
            return start_refs
        try:
            return load_snippet(root, sid)["references"]
        except AppError as exc:
            if exc.code == "NF-PSN-009":
                return []
            raise

    def dfs(sid: str) -> list[str] | None:
        stack.append(sid)
        for child in refs_of(sid):
            if child in stack:
                return stack[stack.index(child):] + [child]
            if child in done:
                continue
            found = dfs(child)
            if found:
                return found
        stack.pop()
        done.add(sid)
        return None

    return dfs(start_id)


def _reject_cycle(chain: list[str], *, sid: str, action: str):
    text = " -> ".join(chain)
    _err("NF-PSN-005", f"片段嵌套循环（{action}被拒，零写）: {text}",
         fix="打破循环引用（去掉其中一处 {{>...}}），再重新提交；循环检测先于任何写入",
         path="$.body", result={"cycle": chain, "cycle_path": text, "snippet_id": sid})


# --------------------------------------------------------------------------- create / update


def _build_record(name: str, params: list[dict], body: str, tokens: list[dict], refs: list[str],
                  revision: int, history: list[dict]) -> dict:
    rec = {
        "schema": SCHEMA, "id": snippet_id_for_name(name), "name": name, "revision": revision,
        "params": params, "body": body, "references": refs, "history": history,
    }
    rec["snippet_digest"] = digest(rec)
    return rec


def _check_body_and_refs(body: Any, params: list[dict]) -> tuple[list[dict], list[str]]:
    if not isinstance(body, str):
        _err("NF-PSN-001", "body 必须是字符串", fix=_FIX_INPUT, path="$.body")
    try:
        tokens = parse_body(body)
    except _TemplateError as exc:
        _err("NF-PSN-001", f"body 模板语法非法: {exc}",
             fix="只支持 {{param}} 与 {{>child key=value ...}}；值可用 '引号' 或 {{parent_param}} 转发；不得出现未配对 {{ / }}",
             path="$.body", result={"template_error": str(exc)})
    refs = _references(tokens)
    if len(refs) > MAX_REFS:
        _err("NF-PSN-001", f"同一片段嵌套引用不同子片段超过 {MAX_REFS} 个上限", fix=_FIX_INPUT, path="$.body")
    declared = {p["name"] for p in params}
    bad: list[str] = []
    for t in tokens:
        if t["kind"] == "param":
            if t["name"] not in declared:
                bad.append(t["name"])
        elif t["kind"] == "include":
            for a in t["args"]:
                if a["kind"] == "param" and a["value"] not in declared:
                    bad.append(a["value"])
    if bad:
        names = sorted(set(bad))
        _err("NF-PSN-001", f"body 使用了未声明参数: {', '.join(names)}",
             fix=f"在 params 中声明这些参数（name/required/type[/default]），或改正 body 占位拼写；已声明: {sorted(declared)}",
             path="$.body", result={"undeclared_params": names})
    return tokens, refs


def _create_result(rec: dict, *, already: bool, written: bool, path: str) -> dict:
    res = {
        "schema": CREATE_SCHEMA, "already": already, "written": written, "changed": written,
        "path": path, "snippet": rec, "references": rec["references"],
        "snippet_digest": rec["snippet_digest"],
    }
    res["create_digest"] = digest(res)
    return res


def create_snippet(root: Path, doc: Any, *, by: str = "user") -> dict:
    root = Path(root)
    if not isinstance(doc, dict):
        _err("NF-PSN-001", "create 输入必须是 JSON 对象 {name, params?, body}", fix=_FIX_INPUT)
    extra = set(doc) - {"schema", "name", "params", "body"}
    if extra:
        _err("NF-PSN-001", f"create 输入含未允许字段: {sorted(extra)}（只接受 schema/name/params/body；id/revision/history/references/digest 由系统派生）",
             fix=_FIX_INPUT, result={"extra": sorted(extra)})
    if "schema" in doc and doc["schema"] != SCHEMA:
        _err("NF-PSN-001", f"create 输入 schema 必须为 {SCHEMA}", fix=_FIX_INPUT, path="$.schema")
    if not _valid_by(by):
        _err("NF-PSN-001", "by 非法（1..80 字符、首尾无空白）", fix=_FIX_INPUT, path="$.by")
    name = doc.get("name")
    if not _valid_name(name):
        _err("NF-PSN-001", "name 非法（必填，1..80 字符、首尾无空白、无控制符）", fix=_FIX_INPUT, path="$.name")
    params = _norm_params(doc.get("params", []), code="NF-PSN-001")
    body = doc.get("body")
    tokens, refs = _check_body_and_refs(body, params)
    history = [{"revision": 1, "by": by, "changed": ["params", "body"], "previous_digest": None}]
    rec = _build_record(name, params, body, tokens, refs, 1, history)
    sid = rec["id"]
    path = _snippet_path(root, sid)
    if path.exists() or path.is_symlink():
        cur = load_snippet(root, sid)
        if cur == rec:
            return _create_result(cur, already=True, written=False, path=_rel(root, path))
        _err("NF-PSN-010", f"同名片段已存在且内容不同: {name} ({sid})；拒绝覆盖/零写",
             fix=f"用 nf param-snippet update {sid} --file <patch.json> --revision {cur['revision']} --confirm 生成新版本",
             result={"existing_revision": cur["revision"], "existing_digest": cur["snippet_digest"], "written": False})
    chain = _detect_cycle(root, sid, refs)
    if chain:
        _reject_cycle(chain, sid=sid, action="create")
    vp = _versions_dir(root, sid) / "v1.json"
    if vp.exists():
        _err("NF-PSN-010", f"版本文件已存在但当前记录缺失: {_rel(root, vp)}；拒绝覆盖",
             fix="检查数据根是否被不完整复制；从可信副本恢复", result={"written": False})
    _write_new_file(vp, canonical_bytes(rec))
    _write_new_file(path, canonical_bytes(rec))
    return _create_result(rec, already=False, written=True, path=_rel(root, path))


def _update_result(rec: dict, *, already: bool, written: bool, path: str, prev_rev: int, prev_digest: str) -> dict:
    res = {
        "schema": UPDATE_SCHEMA, "already": already, "written": written, "changed": written,
        "path": path, "revision": rec["revision"], "previous_revision": prev_rev,
        "previous_digest": prev_digest, "snippet": rec, "references": rec["references"],
        "snippet_digest": rec["snippet_digest"],
    }
    res["update_digest"] = digest(res)
    return res


def update_snippet(root: Path, ref: Any, patch: Any, *, revision: int | None = None, confirm: bool = False,
                   by: str = "user") -> dict:
    root = Path(root)
    if confirm is not True:
        _err("NF-PSN-010", "update 是写操作，必须显式 --confirm；未写任何文件",
             fix="确认 patch/--revision 后加 --confirm（可先 show/render 预览）", result={"written": False})
    if not _valid_by(by):
        _err("NF-PSN-001", "by 非法（1..80 字符、首尾无空白）", fix=_FIX_INPUT, path="$.by")
    if not isinstance(patch, dict):
        _err("NF-PSN-001", "update patch 必须是 JSON 对象（params 和/或 body）", fix=_FIX_INPUT)
    allowed = {"params", "body"}
    extra = set(patch) - allowed
    if extra:
        _err("NF-PSN-001", f"update patch 含未允许字段: {sorted(extra)}（只接受 params 和/或 body；改写用 update，不支持改名）",
             fix=_FIX_INPUT, result={"extra": sorted(extra)})
    if not patch:
        _err("NF-PSN-001", "update patch 至少给出 params 或 body", fix=_FIX_INPUT)
    sid = _resolve_id(ref)
    cur, _versions, _raw = _load_by_id(root, sid)
    if revision is not None:
        if not _is_int(revision) or revision < 1:
            _err("NF-PSN-001", "--revision 必须是 >=1 的整数", fix=_FIX_INPUT)
        if revision != cur["revision"]:
            _err("NF-PSN-007", f"update stale：期望 revision {revision}，当前已是 revision {cur['revision']}（零写）",
                 fix=f"先 nf param-snippet show {sid} 看当前内容，再基于 revision {cur['revision']} 重新提交 update",
                 result={"stale": True, "snippet_id": sid, "requested_revision": revision,
                         "current_revision": cur["revision"], "current_digest": cur["snippet_digest"], "written": False})
    new_params = _norm_params(patch["params"], code="NF-PSN-001") if "params" in patch else cur["params"]
    new_body = patch["body"] if "body" in patch else cur["body"]
    tokens, refs = _check_body_and_refs(new_body, new_params)
    changed: list[str] = []
    if new_params != cur["params"]:
        changed.append("params")
    if new_body != cur["body"]:
        changed.append("body")
    path = _snippet_path(root, sid)
    if not changed:
        return _update_result(cur, already=True, written=False, path=_rel(root, path),
                              prev_rev=cur["revision"], prev_digest=cur["snippet_digest"])
    chain = _detect_cycle(root, sid, refs)
    if chain:
        _reject_cycle(chain, sid=sid, action="update")
    new_rev = cur["revision"] + 1
    history = list(cur["history"]) + [{"revision": new_rev, "by": by, "changed": changed,
                                       "previous_digest": cur["snippet_digest"]}]
    rec = _build_record(cur["name"], new_params, new_body, tokens, refs, new_rev, history)
    vp = _versions_dir(root, sid) / f"v{new_rev}.json"
    if vp.exists():
        _err("NF-PSN-010", f"目标版本文件已存在: {_rel(root, vp)}；拒绝覆盖", fix=_FIX_TAMPER,
             result={"written": False})
    _write_new_file(vp, canonical_bytes(rec))
    _write_new_file(path, canonical_bytes(rec))
    return _update_result(rec, already=False, written=True, path=_rel(root, path),
                          prev_rev=cur["revision"], prev_digest=cur["snippet_digest"])


# --------------------------------------------------------------------------- show / list / references


def _missing_children(root: Path, rec: dict) -> list[str]:
    return [sid for sid in rec["references"] if not _snippet_path(root, sid).is_file()]


def show_snippet(root: Path, ref: Any, *, revision: int | None = None) -> dict:
    root = Path(root)
    sid = _resolve_id(ref)
    cur, versions, _raw = _load_by_id(root, sid)
    if revision is not None:
        if not _is_int(revision) or revision < 1:
            _err("NF-PSN-001", "--revision 必须是 >=1 的整数", fix=_FIX_INPUT)
        if revision > cur["revision"]:
            _err("NF-PSN-009", f"片段 {sid} 不存在 revision {revision}（当前 {cur['revision']}）",
                 fix=f"用 nf param-snippet show {sid} 看当前 revision 与 history", path="$.revision")
        vp = _versions_dir(root, sid) / f"v{revision}.json"
        if revision == cur["revision"]:
            rec = cur
        else:
            if not vp.is_file():
                _err("NF-PSN-009", f"版本文件不存在: {_rel(root, vp)}", fix="从可信副本恢复")
            rec = _parse_stored_record(vp.read_bytes(), what=f"版本 {revision}")
            if rec["id"] != sid or rec["revision"] != revision:
                _err("NF-PSN-008", f"版本文件 {revision} 身份不符", fix=_FIX_TAMPER)
    else:
        rec = cur
    res = {
        "schema": SHOW_SCHEMA, "snippet": rec, "requested_revision": revision,
        "current_revision": cur["revision"], "history": rec["history"], "versions": versions,
        "checks": {"schema": True, "snippet_digest": True, "id": True, "history": True,
                   "current_version": True, "references_consistent": True},
        "missing_children": _missing_children(root, cur),
    }
    res["show_digest"] = digest(res)
    return res


def list_snippets(root: Path) -> dict:
    root = Path(root)
    d = _snippets_dir(root)
    rows: list[dict] = []
    invalid: list[dict] = []
    files = sorted(d.glob("*.json")) if d.is_dir() else []
    for p in files:
        if not p.is_file() or p.is_symlink():
            invalid.append({"file": _rel(root, p), "code": "NF-PSN-008", "message": "不是普通片段文件"})
            continue
        sid = p.stem
        if not ID_RE.fullmatch(sid):
            invalid.append({"file": _rel(root, p), "code": "NF-PSN-008", "message": "文件名不是合法片段 id"})
            continue
        try:
            rec, _v, _raw = _load_by_id(root, sid)
        except AppError as exc:
            invalid.append({"file": _rel(root, p), "code": exc.code, "message": exc.message or ""})
            continue
        rows.append({"id": rec["id"], "name": rec["name"], "revision": rec["revision"],
                     "param_count": len(rec["params"]), "reference_count": len(rec["references"]),
                     "snippet_digest": rec["snippet_digest"]})
    rows.sort(key=lambda r: r["id"])
    invalid.sort(key=lambda r: r["file"])
    res = {"schema": LIST_SCHEMA, "snippets": rows, "invalid": invalid, "count": len(rows),
           "invalid_count": len(invalid)}
    res["list_digest"] = digest(res)
    return res


def references_snippet(root: Path, ref: Any) -> dict:
    root = Path(root)
    sid = _resolve_id(ref)
    rec, _v, _raw = _load_by_id(root, sid)
    by_id: dict[str, dict] = {}
    invalid: list[dict] = []
    d = _snippets_dir(root)
    if d.is_dir():
        for p in sorted(d.glob("*.json")):
            if p.stem == sid:
                continue
            if not p.is_file() or p.is_symlink() or not ID_RE.fullmatch(p.stem):
                invalid.append({"file": _rel(root, p), "code": "NF-PSN-008", "message": "不是合法片段文件"})
                continue
            try:
                r2, _vv, _rr = _load_by_id(root, p.stem)
            except AppError as exc:
                invalid.append({"file": _rel(root, p), "code": exc.code, "message": exc.message or ""})
                continue
            by_id[r2["id"]] = r2

    def item(r2: dict) -> dict:
        return {"snippet_id": r2["id"], "name": r2["name"], "revision": r2["revision"],
                "snippet_digest": r2["snippet_digest"]}

    children = []
    missing: list[str] = []
    for cid in rec["references"]:
        if cid in by_id:
            children.append({**item(by_id[cid]), "exists": True})
        elif cid == sid:
            children.append({**item(rec), "exists": True})
        else:
            children.append({"snippet_id": cid, "name": None, "revision": None, "snippet_digest": None,
                             "exists": False})
            missing.append(cid)
    rev_edges: dict[str, list[str]] = {}
    for r2 in by_id.values():
        for cid in r2["references"]:
            rev_edges.setdefault(cid, []).append(r2["id"])
    if rec["references"]:
        rev_edges.setdefault(sid, [])
        for cid in rec["references"]:
            if cid in by_id and sid not in rev_edges.setdefault(cid, []):
                rev_edges[cid].append(sid)
    direct_ids = sorted(set(rev_edges.get(sid, [])))
    transitive: list[str] = []
    queue = list(direct_ids)
    seen: set[str] = set(direct_ids)
    while queue:
        cur = queue.pop(0)
        for parent in sorted(rev_edges.get(cur, [])):
            if parent not in seen:
                seen.add(parent)
                transitive.append(parent)
                queue.append(parent)
    direct = [item(by_id[i]) for i in direct_ids if i in by_id]
    trans = [item(by_id[i]) for i in sorted(transitive) if i in by_id and i != sid]
    res = {
        "schema": REFERENCES_SCHEMA, "target": item(rec), "children": children,
        "missing_children": missing, "direct_parents": direct, "transitive_parents": trans,
        "invalid": invalid,
        "count": {"direct_parents": len(direct), "transitive_parents": len(trans),
                  "children": len(children), "missing_children": len(missing)},
    }
    res["references_digest"] = digest(res)
    return res


# --------------------------------------------------------------------------- expansion


def _collect_errors(errors: dict, *, where: str):
    missing = errors["missing"]
    unknown = errors["unknown"]
    types = errors["type_errors"]
    if not (missing or unknown or types):
        return
    code = "NF-PSN-002" if missing else ("NF-PSN-003" if unknown else "NF-PSN-004")
    parts: list[str] = []
    hints: list[str] = []
    if missing:
        names = []
        for d in missing:
            label = f"{d['name']}（片段 {d['snippet_id']}，路径 {d['path']}）"
            if label not in names:
                names.append(label)
            if d["hint"] not in hints:
                hints.append(d["hint"])
        parts.append("缺少必填/无默认值参数: " + ", ".join(names))
    if unknown:
        names = []
        for d in unknown:
            label = f"{d['name']}（片段 {d['snippet_id']}，路径 {d['path']}）"
            if label not in names:
                names.append(label)
        parts.append("未知参数（未在 params 声明）: " + ", ".join(names))
    if types:
        names = []
        for d in types:
            label = f"{d['name']}（片段 {d['snippet_id']}，期望 {d['expected']}，实际 {d['actual']}）"
            if label not in names:
                names.append(label)
        parts.append("参数类型不符: " + ", ".join(names))
    hint = hints[0] if hints else ("去掉未声明参数，只传片段 params 中声明的参数名" if unknown else
                                  "按 params 声明的 type 给值（integer 用 JSON 整数，boolean 用 true/false，string 用字符串）")
    _err(code, f"{where}参数校验失败（零写、不输出半成品）: " + "；".join(parts),
         fix=hint + "；可用 nf param-snippet show <id> 查看 params 声明",
         result={
             "error_kind": "params", "text": None, "missing": [d["name"] for d in missing],
             "missing_details": missing, "unknown": [d["name"] for d in unknown],
             "unknown_details": unknown, "type_errors": types, "hint": hint,
         })


def _check_value_safety(provided: dict):
    for k, v in provided.items():
        if isinstance(v, str) and ("{{" in v or "}}" in v):
            _err("NF-PSN-001", f"参数 {k} 的值含模板定界符 {{{{ 或 }}}}：值只按数据插入、绝不二次解析；拒绝注入（零写）",
                 fix="去掉值里的 {{ / }}（如需字面展示大括号请改写为单个 { }）；不会把值当模板/子片段执行",
                 path=f"$.values.{k}", result={"param": k, "reason": "template_delimiter", "text": None})


def _merge_values(values: Any, cli_params: dict[str, str] | None, params: list[dict]) -> dict:
    if values is None:
        values = {}
    if not isinstance(values, dict):
        _err("NF-PSN-001", "--values 必须是 JSON 对象 {name: value}", fix=_FIX_INPUT, path="$.values")
    provided: dict[str, Any] = {}
    for k, v in values.items():
        if not isinstance(k, str):
            _err("NF-PSN-001", "--values 的键必须是参数名", fix=_FIX_INPUT, path="$.values")
        provided[k] = v
    if cli_params:
        declared = {p["name"]: p for p in params}
        for k, raw in cli_params.items():
            if k in provided:
                _err("NF-PSN-001", f"参数 {k} 同时出现在 --values 与 --param（重复传参）", fix=_FIX_INPUT,
                     result={"duplicate": k})
            if k in declared:
                typ = declared[k]["type"]
                if typ == "integer" and isinstance(raw, str) and INT_TEXT_RE.fullmatch(raw):
                    provided[k] = int(raw)
                elif typ == "boolean" and raw in ("true", "false"):
                    provided[k] = raw == "true"
                else:
                    provided[k] = raw
            else:
                provided[k] = raw
    _check_value_safety(provided)
    return provided


def _type_error_details(sid: str, chain: list[str], name: str, expected: str, value: Any) -> dict:
    return {"snippet_id": sid, "name": name, "path": " -> ".join(chain), "expected": expected,
            "actual": _actual_type(value)}


def _expand(root: Path | None, root_id: str, provided: dict, *, library: dict[str, dict] | None = None):
    trace: list[dict] = []
    used_map: dict[str, dict] = {}
    records_used: dict[str, dict] = {}
    errors: dict[str, list] = {"missing": [], "unknown": [], "type_errors": []}

    def get_record(sid: str, chain: list[str], is_root_node: bool) -> dict:
        if library is not None:
            rec = library.get(sid)
            if rec is None:
                if is_root_node:
                    _err("NF-PSN-009", f"片段不存在: {sid}")
                _err("NF-PSN-006", f"嵌套片段未定义: {sid}（调用链 {' -> '.join(chain)}）",
                     fix="先用 create 定义该子片段，或改正父片段 body 的 {{>child}} 目标 id/name",
                     result={"missing_child": sid, "chain": chain})
            return rec
        assert root is not None
        try:
            rec = load_snippet(root, sid)
        except AppError as exc:
            if exc.code == "NF-PSN-009":
                if is_root_node:
                    raise
                _err("NF-PSN-006", f"嵌套片段未定义: {sid}（调用链 {' -> '.join(chain)}）",
                     fix="先用 create 定义该子片段，或改正父片段 body 的 {{>child}} 目标 id/name",
                     result={"missing_child": sid, "chain": chain, "path": " -> ".join(chain)})
            raise
        return rec

    def walk(sid: str, arg_specs: dict[str, tuple[str, Any]], depth: int, parent_seq: int | None,
             chain: list[str], is_root_node: bool) -> tuple[int, str]:
        call_chain = chain + [sid]
        if sid in chain:
            cyc = chain[chain.index(sid):] + [sid]
            text = " -> ".join(cyc)
            _err("NF-PSN-005", f"展开时检测到片段循环: {text}",
                 fix="打破循环引用（去掉其中一处 {{>...}}）后重新 create/update；循环零写、不输出半成品",
                 result={"cycle": cyc, "cycle_path": text, "text": None})
        if depth > MAX_DEPTH:
            _err("NF-PSN-006", f"嵌套展开超过最大深度 {MAX_DEPTH}: {' -> '.join(call_chain)}",
                 fix=f"把嵌套层级压到 <= {MAX_DEPTH}（当前调用链 {len(call_chain)} 层），或拆平中间片段",
                 result={"max_depth": MAX_DEPTH, "depth": depth, "chain": call_chain, "text": None})
        rec = get_record(sid, call_chain, is_root_node)
        if sid not in records_used:
            records_used[sid] = rec
        try:
            tokens = parse_body(rec["body"])
        except _TemplateError as exc:
            _err("NF-PSN-008", f"片段 {sid} 存储的 body 模板非法: {exc}", fix=_FIX_TAMPER)
        params = rec["params"]
        declared = {p["name"]: p for p in params}
        before_total = len(errors["missing"]) + len(errors["unknown"]) + len(errors["type_errors"])
        path = " -> ".join(call_chain)
        unknown_keys = sorted(k for k in arg_specs if k not in declared)
        for k in unknown_keys:
            errors["unknown"].append({"snippet_id": sid, "name": k, "path": path})
        values: dict[str, Any] = {}
        arg_sources: dict[str, dict] = {}
        defaults: list[str] = []
        used_names = _used_param_names(tokens)
        for p in params:
            n = p["name"]
            typ = p["type"]
            if n in arg_specs:
                kind, raw = arg_specs[n]
                value: Any = raw
                origin = "provided" if kind == "given" else ("forward" if kind == "forward" else "literal")
                if kind == "literal":
                    if typ == "integer":
                        if isinstance(raw, str) and INT_TEXT_RE.fullmatch(raw):
                            value = int(raw)
                        elif _is_int(raw):
                            value = raw
                    elif typ == "boolean":
                        if raw == "true":
                            value = True
                        elif raw == "false":
                            value = False
                    elif typ == "string":
                        if not isinstance(raw, str):
                            value = None
                if kind != "literal" and isinstance(value, str) and ("{{" in value or "}}" in value):
                    _err("NF-PSN-001", f"参数 {n} 的值含模板定界符 {{{{ 或 }}}}，拒绝二次解析/注入（零写）",
                         fix="去掉值里的 {{ / }}", result={"param": n, "reason": "template_delimiter", "text": None})
                if not _type_ok(value, typ):
                    errors["type_errors"].append(_type_error_details(sid, call_chain, n, typ, value))
                    continue
                values[n] = value
                arg_sources[n] = {"source": origin, "value": value}
            elif "default" in p:
                values[n] = p["default"]
                arg_sources[n] = {"source": "default", "value": p["default"]}
                defaults.append(n)
            elif n in used_names:
                expected = typ
                hint = (f"缺少必填参数 {n}（片段 {rec['name']}（{sid}），类型 {expected}，调用链 {path}）：在 --values JSON 中给 \"{n}\": <{expected}> 或 --param {n}=<值>"
                        if p["required"] else
                        f"参数 {n} 为可选但未声明 default 且 body 使用了它（片段 {rec['name']}（{sid}），调用链 {path}）：给 {n} 传值，或 update 该片段为它声明 default；不会静默空串")
                errors["missing"].append({"snippet_id": sid, "name": n, "path": path, "expected": expected,
                                          "hint": hint})
        if len(errors["missing"]) + len(errors["unknown"]) + len(errors["type_errors"]) > before_total:
            _collect_errors(errors, where=f"片段 {sid} ")
        seq = len(trace) + 1
        entry = {
            "seq": seq, "snippet_id": sid, "name": rec["name"], "revision": rec["revision"],
            "snippet_digest": rec["snippet_digest"], "depth": depth, "parent_seq": parent_seq,
            "call_path": call_chain, "values": values, "args": arg_sources,
            "defaults_used": defaults,
            "unused_params": [p["name"] for p in params if p["name"] not in used_names],
            "output_digest": "", "children": [],
        }
        trace.append(entry)
        if sid not in used_map:
            used_map[sid] = {"snippet_id": sid, "name": rec["name"], "revision": rec["revision"],
                             "snippet_digest": rec["snippet_digest"], "count": 0, "first_seq": seq}
        used_map[sid]["count"] += 1
        parts: list[str] = []
        child_seqs: list[int] = []
        for t in tokens:
            if t["kind"] == "text":
                parts.append(t["text"])
            elif t["kind"] == "param":
                parts.append(_format_scalar(values[t["name"]]))
            else:
                child_args: dict[str, tuple[str, Any]] = {}
                for a in t["args"]:
                    if a["kind"] == "param":
                        if a["value"] not in values:
                            hint = (f"缺少必填参数 {a['value']}（片段 {sid}，被嵌套调用 {a['name']} 转发）：给 {a['value']} 传值")
                            _err("NF-PSN-002", f"嵌套参数转发缺值: {a['value']}（片段 {sid}，链 {path}）",
                                 fix=hint, result={"error_kind": "params", "text": None,
                                                   "missing": [a["value"]],
                                                   "missing_details": [{"snippet_id": sid, "name": a["value"],
                                                                        "path": path, "hint": hint}],
                                                   "unknown": [], "type_errors": [], "hint": hint})
                        child_args[a["name"]] = ("forward", values[a["value"]])
                    else:
                        child_args[a["name"]] = ("literal", a["value"])
                cseq, ctext = walk(t["child_id"], child_args, depth + 1, seq, call_chain, False)
                child_seqs.append(cseq)
                parts.append(ctext)
        text = "".join(parts)
        entry["children"] = child_seqs
        entry["output_digest"] = sha256_hex(text.encode("utf-8"))
        return seq, text

    root_specs: dict[str, tuple[str, Any]] = {k: ("given", v) for k, v in provided.items()}
    _seq, text = walk(root_id, root_specs, 0, None, [], True)
    if "{{" in text or "}}" in text:
        _err("NF-PSN-001", "内部自检失败：展开文本仍含模板定界符（拒绝输出半成品）", fix="请报告该缺陷；本次未写任何文件",
             result={"text": None})
    root_rec = records_used[root_id]
    used = list(used_map.values())
    root_defaults = trace[0]["defaults_used"]
    expansion = {
        "schema": EXPANSION_SCHEMA,
        "root": {"snippet_id": root_id, "name": root_rec["name"], "revision": root_rec["revision"],
                 "snippet_digest": root_rec["snippet_digest"]},
        "values": trace[0]["values"], "provided": provided, "defaults_used": root_defaults,
        "missing": [], "unknown": [], "type_errors": [], "text": text, "unresolved": [],
        "trace": trace, "used": used, "depth": max(e["depth"] for e in trace), "node_count": len(trace),
        "params_digest": digest(trace[0]["values"]), "text_digest": sha256_hex(text.encode("utf-8")),
    }
    expansion["expansion_digest"] = digest(expansion)
    return expansion, records_used


def render_snippet(root: Path, ref: Any, *, values: Any = None,
                   cli_params: dict[str, str] | None = None) -> dict:
    root = Path(root)
    sid = _resolve_id(ref)
    rec, _versions, _raw = _load_by_id(root, sid)
    provided = _merge_values(values, cli_params, rec["params"])
    expansion, _records = _expand(root, sid, provided)
    return expansion


# --------------------------------------------------------------------------- out path control / export / insert


def _normalize_out(root: Path, out: Any, *, base_name: str) -> tuple[str, Path]:
    if not isinstance(out, str) or not out.strip():
        _err("NF-PSN-010", "--out 必填且不能为空（相对数据根、受控目录 " + base_name + "/ 之下）",
             fix=f"例如 --out {base_name}/demo-output；不得为绝对路径、盘符、.. 或符号链接", result={"written": False})
    raw = out.strip()
    if "\\" in raw or raw.startswith("/") or re.match(r"^[A-Za-z]:", raw):
        _err("NF-PSN-010", f"--out 必须是数据根内相对 POSIX 路径: {raw!r}", fix=f"--out {base_name}/<name>",
             result={"written": False, "out": raw})
    parts = raw.split("/")
    if any(x in ("", ".", "..") for x in parts):
        _err("NF-PSN-010", f"--out 含空段/./.. 穿越: {raw!r}", fix=f"--out {base_name}/<name>",
             result={"written": False, "out": raw})
    if len(parts) == 1:
        parts = [base_name] + parts
    if parts[0] != base_name or len(parts) < 2:
        _err("NF-PSN-010", f"--out 必须位于受控目录 {base_name}/ 之下: {raw!r}",
             fix=f"改成 --out {base_name}/<name>（不能写出数据根或受控目录）", result={"written": False, "out": raw})
    root = Path(root)
    base = root / base_name
    cur = root
    for part in parts:
        cur = cur / part
        if cur.is_symlink():
            _err("NF-PSN-010", f"--out 路径含符号链接: {_rel(root, cur)}", fix="换一个不含符号链接的受控路径",
                 result={"written": False, "out": raw})
    try:
        cur.parent.resolve(strict=False).relative_to(base.resolve(strict=False))
    except ValueError:
        _err("NF-PSN-010", f"--out 逃出受控目录 {base_name}/: {raw!r}", fix=f"--out {base_name}/<name>",
             result={"written": False, "out": raw})
    return "/".join(parts), cur


def _export_result(manifest: dict, out_rel: str, expansion: dict, *, already: bool, written: bool) -> dict:
    res = {
        "schema": EXPORT_SCHEMA, "export_id": manifest["export_id"], "out": out_rel,
        "snippet_id": expansion["root"]["snippet_id"], "revision": expansion["root"]["revision"],
        "snippet_digest": expansion["root"]["snippet_digest"],
        "params_digest": expansion["params_digest"], "expansion_digest": expansion["expansion_digest"],
        "manifest_digest": manifest["manifest_digest"], "text_digest": expansion["text_digest"],
        "text_bytes": manifest["text_bytes"], "files": manifest["files"], "already": already,
        "written": written, "changed": written, "stale": False, "verified": True,
    }
    res["export_digest"] = digest(res)
    return res


def export_snippet(root: Path, ref: Any, out: Any, *, values: Any = None,
                   cli_params: dict[str, str] | None = None, confirm: bool = False) -> dict:
    root = Path(root)
    if confirm is not True:
        _err("NF-PSN-010", "export 是写操作，必须显式 --confirm；未写任何文件",
             fix="确认片段/参数/--out 后加 --confirm（可先 render/expand 预览）", result={"written": False})
    out_rel, full = _normalize_out(root, out, base_name=EXPORTS_DIR)
    sid = _resolve_id(ref)
    rec, _versions, _raw = _load_by_id(root, sid)
    provided = _merge_values(values, cli_params, rec["params"])
    expansion, records = _expand(root, sid, provided)
    sources = {"schema": SOURCES_SCHEMA, "root_id": sid, "sources": list(records.values())}
    exp_bytes = canonical_bytes(expansion)
    src_bytes = canonical_bytes(sources)
    text_bytes = expansion["text"].encode("utf-8")
    data_files = [("expansion.json", "expansion", exp_bytes), ("sources.json", "sources", src_bytes),
                  ("text.txt", "text", text_bytes)]
    export_id = "pex_" + digest({"snippet_id": sid, "revision": rec["revision"],
                                 "snippet_digest": rec["snippet_digest"],
                                 "params_digest": expansion["params_digest"],
                                 "expansion_digest": expansion["expansion_digest"]})[:16]
    manifest = {
        "schema": MANIFEST_SCHEMA, "export_id": export_id, "root": expansion["root"],
        "params": {"values": expansion["values"], "defaults_used": expansion["defaults_used"],
                   "params_digest": expansion["params_digest"]},
        "expansion_digest": expansion["expansion_digest"], "text_digest": expansion["text_digest"],
        "text_bytes": len(text_bytes),
        "files": [{"path": p, "role": role, "sha256": sha256_hex(data), "bytes": len(data)}
                  for p, role, data in data_files],
    }
    manifest["manifest_digest"] = digest(manifest)
    expected = {"manifest.json": canonical_bytes(manifest),
                "expansion.json": exp_bytes, "sources.json": src_bytes, "text.txt": text_bytes}
    if full.exists():
        if not full.is_dir():
            _err("NF-PSN-010", f"--out 已存在且不是目录: {out_rel}；拒绝覆盖", fix="换一个新受控路径",
                 result={"written": False, "out": out_rel})
        existing = {p.relative_to(full).as_posix(): p for p in full.rglob("*") if p.is_file()}
        same = set(existing) == set(expected) and all(existing[k].read_bytes() == expected[k] for k in expected)
        if not same:
            _err("NF-PSN-010", f"--out 已存在且内容与本次导出不同: {out_rel}；拒绝覆盖（旧 export 保留）",
                 fix="换一个新 --out 路径；旧快照用 verify 校验，不覆盖", result={"written": False, "out": out_rel})
        already = True
    else:
        full.parent.mkdir(parents=True, exist_ok=True)
        tmp = Path(tempfile.mkdtemp(prefix="." + full.name + ".tmp-", dir=str(full.parent)))
        try:
            for name, data in expected.items():
                (tmp / name).write_bytes(data)
            if full.exists():
                _err("NF-PSN-010", f"--out 在导出期间被创建: {out_rel}；拒绝覆盖", result={"written": False})
            os.replace(tmp, full)
        finally:
            if tmp.exists():
                shutil.rmtree(tmp, ignore_errors=True)
        already = False
    ver = _verify_export_at(root, full, require_current=False)
    if not ver["verified"]:
        _err("NF-PSN-008", "导出后自验失败", fix=_FIX_TAMPER, result=ver)
    res = _export_result(manifest, out_rel, expansion, already=already, written=not already)
    res["stale"] = ver["stale"]
    res["verified"] = ver["verified"]
    res["export_digest"] = digest({k: v for k, v in res.items() if k != "export_digest"})
    return res


def insert_snippet(root: Path, ref: Any, out: Any, *, values: Any = None,
                   cli_params: dict[str, str] | None = None, confirm: bool = False) -> dict:
    root = Path(root)
    if confirm is not True:
        _err("NF-PSN-010", "insert 是写操作，必须显式 --confirm；未写任何文件",
             fix="确认目标与参数后加 --confirm（render 可只读预览）", result={"written": False})
    out_rel, full = _normalize_out(root, out, base_name=INSERTS_DIR)
    sid = _resolve_id(ref)
    rec, _versions, _raw = _load_by_id(root, sid)
    provided = _merge_values(values, cli_params, rec["params"])
    expansion, _records = _expand(root, sid, provided)
    data = expansion["text"].encode("utf-8")
    already = False
    if full.exists():
        if not full.is_file():
            _err("NF-PSN-010", f"--out 已存在且不是文件: {out_rel}；拒绝覆盖", fix="换一个新受控文件路径",
                 result={"written": False, "out": out_rel})
        if full.read_bytes() != data:
            _err("NF-PSN-010", f"--out 已存在且内容不同: {out_rel}；拒绝覆盖（旧插入结果保留）",
                 fix="换一个新 --out 路径；片段更新后要写入新内容请用新的受控文件名", result={"written": False, "out": out_rel})
        already = True
    else:
        _write_new_file(full, data)
    res = {"schema": INSERT_SCHEMA, "snippet_id": sid, "name": rec["name"], "revision": rec["revision"],
           "snippet_digest": rec["snippet_digest"], "out": out_rel, "text_digest": expansion["text_digest"],
           "text_bytes": len(data), "expansion_digest": expansion["expansion_digest"],
           "params_digest": expansion["params_digest"], "already": already, "written": not already,
           "changed": not already}
    res["insert_digest"] = digest(res)
    return res


# --------------------------------------------------------------------------- export verification


def _first_diff(a: Any, b: Any, path: str = "$") -> str | None:
    if type(a) is not type(b):
        return f"{path}: {type(a).__name__} != {type(b).__name__}"
    if isinstance(a, dict):
        if set(a) != set(b):
            return f"{path}: keys {sorted(set(a) - set(b))} / {sorted(set(b) - set(a))}"
        for k in sorted(a):
            d = _first_diff(a[k], b[k], f"{path}/{k}")
            if d:
                return d
        return None
    if isinstance(a, list):
        if len(a) != len(b):
            return f"{path}: len {len(a)} != {len(b)}"
        for i, (x, y) in enumerate(zip(a, b)):
            d = _first_diff(x, y, f"{path}/{i}")
            if d:
                return d
        return None
    if a != b:
        return f"{path}: {str(a)[:80]!r} != {str(b)[:80]!r}"
    return None


def _validate_manifest(manifest: Any) -> None:
    _require(isinstance(manifest, dict), "manifest 不是对象")
    _require(set(manifest) == MANIFEST_KEYS, "manifest 字段集不合法")
    _require(manifest["schema"] == MANIFEST_SCHEMA, "manifest.schema 非法")
    _require(isinstance(manifest["export_id"], str) and EXPORT_ID_RE.fullmatch(manifest["export_id"]) is not None,
             "manifest.export_id 非法")
    _require(isinstance(manifest["root"], dict) and set(manifest["root"]) == {"snippet_id", "name", "revision", "snippet_digest"},
             "manifest.root 非法")
    _require(isinstance(manifest["params"], dict) and set(manifest["params"]) == {"values", "defaults_used", "params_digest"},
             "manifest.params 非法")
    for key in ("expansion_digest", "text_digest", "manifest_digest"):
        _require(isinstance(manifest[key], str) and re.fullmatch(r"[0-9a-f]{64}", manifest[key]) is not None,
                 f"manifest.{key} 非 64hex")
    _require(_is_int(manifest["text_bytes"]) and manifest["text_bytes"] >= 0, "manifest.text_bytes 非法")
    files = manifest["files"]
    _require(isinstance(files, list) and len(files) == 3, "manifest.files 必须恰有 3 项")
    roles = {"expansion.json": "expansion", "sources.json": "sources", "text.txt": "text"}
    for f in files:
        _require(isinstance(f, dict) and set(f) == {"path", "role", "sha256", "bytes"}, "manifest.files 项字段非法")
        _require(f["path"] in roles and f["role"] == roles[f["path"]], "manifest.files path/role 非法")
        _require(isinstance(f["sha256"], str) and re.fullmatch(r"[0-9a-f]{64}", f["sha256"]) is not None,
                 "manifest.files sha256 非法")
        _require(_is_int(f["bytes"]) and f["bytes"] >= 0, "manifest.files bytes 非法")
    _require([f["path"] for f in files] == ["expansion.json", "sources.json", "text.txt"],
             "manifest.files 顺序/集合非法")


def _verify_export_at(root: Path, outdir: Path, *, require_current: bool) -> dict:
    root = Path(root)
    outdir = Path(outdir)
    if not outdir.exists():
        _err("NF-PSN-009", f"导出目录不存在: {outdir}", fix="给 export id、导出目录或 manifest.json 路径")
    if not outdir.is_dir() or outdir.is_symlink():
        _err("NF-PSN-008", f"导出目标不是普通目录: {outdir}", fix=_FIX_TAMPER)
    try:
        entries = sorted(outdir.iterdir(), key=lambda p: p.name)
        _require(all(p.is_file() and not p.is_symlink() for p in entries), "导出目录含子目录或符号链接")
        names = [p.name for p in entries]
        expected_names = ["expansion.json", "manifest.json", "sources.json", "text.txt"]
        _require(names == expected_names, f"导出目录文件集合不符: {names}")
        raw = {p.name: p.read_bytes() for p in entries}
        manifest = json.loads(raw["manifest.json"].decode("utf-8"), object_pairs_hook=_no_dup_pairs,
                              parse_constant=_bad_const)
        _require(canonical_bytes(manifest) == raw["manifest.json"], "manifest.json 不是 canonical 字节")
        _validate_manifest(manifest)
        _require(digest({k: v for k, v in manifest.items() if k != "manifest_digest"}) == manifest["manifest_digest"],
                 "manifest_digest 不符")
        for f in manifest["files"]:
            _require(f["path"] in raw, f"缺文件 {f['path']}")
            _require(sha256_hex(raw[f["path"]]) == f["sha256"] and len(raw[f["path"]]) == f["bytes"],
                     f"文件摘要/字节数不符: {f['path']}")
        expansion = json.loads(raw["expansion.json"].decode("utf-8"), object_pairs_hook=_no_dup_pairs,
                               parse_constant=_bad_const)
        _require(isinstance(expansion, dict) and set(expansion) == EXPANSION_KEYS, "expansion.json 字段集不合法")
        _require(canonical_bytes(expansion) == raw["expansion.json"], "expansion.json 不是 canonical 字节")
        _require(digest({k: v for k, v in expansion.items() if k != "expansion_digest"}) == expansion["expansion_digest"],
                 "expansion_digest 不符")
        _require(expansion["missing"] == [] and expansion["unknown"] == [] and expansion["type_errors"] == []
                 and expansion["unresolved"] == [], "expansion 仍有 missing/unknown/type_errors/unresolved")
        _require(expansion["root"] == manifest["root"], "manifest.root 与 expansion.root 不一致")
        eid = "pex_" + digest({"snippet_id": expansion["root"]["snippet_id"],
                               "revision": expansion["root"]["revision"],
                               "snippet_digest": expansion["root"]["snippet_digest"],
                               "params_digest": expansion["params_digest"],
                               "expansion_digest": expansion["expansion_digest"]})[:16]
        _require(manifest["export_id"] == eid, "export_id 与内容派生不一致")
        _require(expansion["expansion_digest"] == manifest["expansion_digest"], "manifest.expansion_digest 不一致")
        _require(expansion["text_digest"] == manifest["text_digest"], "manifest.text_digest 不一致")
        _require(expansion["params_digest"] == manifest["params"]["params_digest"], "manifest.params_digest 不一致")
        _require(expansion["values"] == manifest["params"]["values"]
                 and expansion["defaults_used"] == manifest["params"]["defaults_used"], "manifest.params 与 expansion 不一致")
        try:
            text = raw["text.txt"].decode("utf-8")
        except UnicodeDecodeError:
            raise _TamperError("text.txt 不是合法 UTF-8")
        _require(text == expansion["text"], "text.txt 与 expansion.text 不一致")
        _require(sha256_hex(text.encode("utf-8")) == expansion["text_digest"], "text_digest 与文本不一致")
        _require("{{" not in text and "}}" not in text, "text.txt 仍含模板定界符 {{ 或 }}")
        _require(len(text.encode("utf-8")) == manifest["text_bytes"], "manifest.text_bytes 不一致")
        sources_doc = json.loads(raw["sources.json"].decode("utf-8"), object_pairs_hook=_no_dup_pairs,
                                 parse_constant=_bad_const)
        _require(canonical_bytes(sources_doc) == raw["sources.json"], "sources.json 不是 canonical 字节")
        _require(isinstance(sources_doc, dict) and set(sources_doc) == {"schema", "root_id", "sources"},
                 "sources.json 字段集不合法")
        _require(sources_doc["schema"] == SOURCES_SCHEMA, "sources.schema 非法")
        _require(sources_doc["root_id"] == expansion["root"]["snippet_id"], "sources.root_id 不一致")
        src_list = sources_doc["sources"]
        _require(isinstance(src_list, list) and len(src_list) >= 1, "sources 为空/非法")
        library: dict[str, dict] = {}
        for s in src_list:
            _validate_record(s, code="NF-PSN-008")
            _require(s["id"] not in library, f"sources 重复 id {s['id']}")
            library[s["id"]] = s
        used_order: list[str] = []
        for t in expansion.get("trace", []):
            if t.get("snippet_id") not in used_order:
                used_order.append(t.get("snippet_id"))
        _require(used_order == [s["id"] for s in src_list], "sources 不是 trace 的首次使用顺序/含多余源")
        exp2, _records = _expand(None, expansion["root"]["snippet_id"], expansion["provided"], library=library)
        _require(exp2 == expansion, "按冻结 sources 重放展开与 expansion.json 不一致: " + str(_first_diff(exp2, expansion)))
    except _TamperError as exc:
        _err("NF-PSN-008", f"导出快照被篡改/不自洽: {exc}", fix=_FIX_TAMPER, result={"tamper": str(exc)})
    except AppError as exc:
        if exc.code == "NF-PSN-008":
            raise
        _err("NF-PSN-008", f"导出快照重放失败（被篡改或结构非法）: {exc.message}", fix=_FIX_TAMPER,
             result={"tamper": exc.message, "source_code": exc.code})
    except (ValueError, KeyError, TypeError, IndexError) as exc:
        _err("NF-PSN-008", f"导出快照结构非法/被篡改: {exc}", fix=_FIX_TAMPER, result={"tamper": str(exc)})
    live: list[dict] = []
    for s in sources_doc["sources"]:
        sid = s["id"]
        cur_rev = None
        cur_dig = None
        current = False
        try:
            live_rec = load_snippet(root, sid)
            cur_rev = live_rec["revision"]
            cur_dig = live_rec["snippet_digest"]
            current = cur_rev == s["revision"] and cur_dig == s["snippet_digest"]
        except AppError:
            current = False
        live.append({"snippet_id": sid, "frozen_revision": s["revision"], "frozen_digest": s["snippet_digest"],
                     "current_revision": cur_rev, "current_digest": cur_dig, "current": current})
    stale = any(not x["current"] for x in live)
    checks = {"schema": True, "export_id": True, "manifest_digest": True, "files": True, "file_digests": True,
              "expansion_digest": True, "text": True, "text_clean": True, "sources": True,
              "reexpand": True, "root_digest": True, "source_current": not stale}
    verified = all(v for k, v in checks.items() if k != "source_current")
    res = {
        "schema": VERIFY_SCHEMA, "mode": "export", "verified": verified, "issues": [], "checks": checks,
        "stale": stale, "snippet_id": expansion["root"]["snippet_id"], "revision": expansion["root"]["revision"],
        "snippet_digest": expansion["root"]["snippet_digest"], "export_id": manifest["export_id"],
        "manifest_digest": manifest["manifest_digest"], "expansion_digest": expansion["expansion_digest"],
        "live": live, "missing_children": [],
    }
    res["verify_digest"] = digest(res)
    if require_current and stale:
        _err("NF-PSN-007", f"导出快照 stale：源片段已更新或缺失（export {manifest['export_id']}）",
             fix="旧快照仍可用 verify 自包含校验（stale=true）；要当前内容请重新 export 生成新 export_id；不自动改写旧快照",
             result={"stale": True, "export_id": manifest["export_id"], "live": live,
                     "stale_sources": [x["snippet_id"] for x in live if not x["current"]], "written": False})
    return res


def _find_export_dir(root: Path, export_id: str) -> Path:
    base = Path(root) / EXPORTS_DIR
    if not base.is_dir():
        _err("NF-PSN-009", f"导出不存在: {export_id}", fix="nf param-snippet export ... 生成，或 verify 给目录路径")
    matches: list[Path] = []
    for m in sorted(base.rglob("manifest.json")):
        try:
            doc = json.loads(m.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(doc, dict) and doc.get("export_id") == export_id:
            matches.append(m.parent)
    if not matches:
        _err("NF-PSN-009", f"导出不存在: {export_id}", fix="确认 export id / --root；或直接 verify 导出目录路径")
    return matches[0]


def verify_target(root: Path, target: Any, *, require_current: bool = False) -> dict:
    root = Path(root)
    if not isinstance(target, str) or not target.strip():
        _err("NF-PSN-001", "verify 需要目标：snp id/name、pex_<16hex> 或导出目录/manifest.json 路径", fix=_FIX_INPUT)
    t = target.strip()
    if EXPORT_ID_RE.fullmatch(t):
        return _verify_export_at(root, _find_export_dir(root, t), require_current=require_current)
    # live snippet first（id 或已存在的 name 派生记录）
    try:
        sid = _resolve_id(t)
    except AppError:
        sid = None
    if sid is not None and _snippet_path(root, sid).is_file():
        if require_current:
            _err("NF-PSN-001", "--current 只用于导出快照（verify 导出时要求仍与当前源一致）；live verify 本身即当前", fix=_FIX_INPUT)
        rec, _versions, _raw = _load_by_id(root, sid)
        chain = _detect_cycle(root, sid, rec["references"])
        if chain:
            _err("NF-PSN-008", f"片段存储含循环引用: {' -> '.join(chain)}（写入闸本应拒绝，疑似手改）", fix=_FIX_TAMPER,
                 result={"tamper": "stored cycle", "cycle": chain})
        res = {
            "schema": VERIFY_SCHEMA, "mode": "live", "verified": True, "issues": [],
            "checks": {"schema": True, "snippet_digest": True, "id": True, "history": True,
                       "current_version": True, "references_consistent": True, "acyclic": True},
            "stale": False, "snippet_id": sid, "revision": rec["revision"],
            "snippet_digest": rec["snippet_digest"], "export_id": None, "manifest_digest": None,
            "expansion_digest": None, "live": None, "missing_children": _missing_children(root, rec),
        }
        res["verify_digest"] = digest(res)
        return res
    # 受控导出目录下的简单目录名（与 export --out <简单名> 对称）
    if "/" not in t and "\\" not in t:
        d = root / EXPORTS_DIR / t
        if d.is_dir():
            return _verify_export_at(root, d, require_current=require_current)
    # 目录 / manifest.json 路径
    p = Path(t).expanduser()
    cands = [p] if p.is_absolute() else [Path.cwd() / p, root / p]
    for c in cands:
        if c.is_file() and c.name == "manifest.json":
            c = c.parent
        if c.is_dir():
            return _verify_export_at(root, c, require_current=require_current)
        if c.is_file():
            _err("NF-PSN-009", f"verify 目标不是导出目录/manifest.json: {t}", fix="给导出的目录或其 manifest.json")
    _err("NF-PSN-009", f"verify 目标不存在: {t}", fix="给 snp id/name、pex_<16hex>、导出目录或 manifest.json 路径")
