"""V7-20 多做法并排对照（同一订单两套以上做法/运行结果）nf-recipe-standoff/1 纯 Python 引擎。

设计事实（如实）：
- 备选来源是 <root>/runs/ 下真实 nf-run/1 completed run，或 V7-19 <root>/replayed-runs/ 下
  nf-run-replay-child/1 child run；recipe 是 <root>/recipes/ 下真实 nf-recipe/1。全部只读校验摘要。
- 同一订单 + 同一 base inputs 才能并排；顺序按 draft 给出的顺序稳定，comparison 行按固定维度顺序。
- 只摆事实：scoring=false / ranking=false 是字面常量；没有分数/排名/自动选优字段。
- 每个 comparison row（含 equal 行）都有 source_refs：{alt,run_id,step,path,pointer,file_digest,value_digest}；
  pointer 为 JSON Pointer（"" 指整个 JSON 文档），文本文件 result.md 用 "$"。resolve_source_ref 可实际回查。
- selection 仅在 select 显式 --confirm + 具名人类 --by + 非空 --reason 后追加；previous 链保留历史；重选同 id 幂等。
- tamper（记录/摘要/比对行/来源证据不一致）→ NF-RSO-003；来源 run/recipe 已变化或缺失（stale）→ NF-RSO-004。
"""
from __future__ import annotations

import copy
import contextlib
import contextvars
import difflib
import os
import re
from datetime import datetime, timezone
from functools import lru_cache, wraps
from pathlib import Path
from typing import Any

from . import debug_session as dbg
from . import run_replay as rr
from .canonical import CanonicalError, JsonParseError, canonical_bytes, digest, loads_strict, sha256_hex
from .errors import AppError
from .io_utils import write_bytes_atomic
from .paths import schema_dir

STANDOFF_SCHEMA = "nf-recipe-standoff/1"
VERIFY_SCHEMA = "nf-recipe-standoff-verify/1"
SHOW_SCHEMA = "nf-recipe-standoff-show/1"
LIST_SCHEMA = "nf-recipe-standoff-list/1"
COMPARE_SCHEMA = "nf-recipe-standoff-compare/1"
SELECT_SCHEMA = "nf-recipe-standoff-select/1"
CREATE_SCHEMA = "nf-recipe-standoff-create/1"

STANDOFFS_DIR = "recipe-standoffs"
ID_RE = re.compile(r"^rso_[0-9a-f]{16}$")
ALT_ID_RE = re.compile(r"^[a-z][a-z0-9_-]{0,31}$")
HEX64_RE = re.compile(r"^[0-9a-f]{64}$")
MACHINE_RE = rr.MACHINE_RE
MAX_BY = 120
MAX_REASON = 1000
MAX_LABEL = 120
MAX_ALTS = 16

RUN_ROOTS = ("runs", "replayed-runs")
SOURCE_ROOTS = ("runs", "replayed-runs", "recipes")

SCHEMA_FILES = {
    "standoff": "nf-recipe-standoff.schema.json",
    "verify": "nf-recipe-standoff-verify.schema.json",
    "show": "nf-recipe-standoff-show.schema.json",
    "list": "nf-recipe-standoff-list.schema.json",
    "compare": "nf-recipe-standoff-compare.schema.json",
    "select": "nf-recipe-standoff-select.schema.json",
    "create": "nf-recipe-standoff-create.schema.json",
}

STEP_FIELDS = ["status", "node", "executor", "params", "inputs_digest", "params_digest", "result_digest", "artifact_digest"]

_FIX = {
    "NF-RSO-001": "按 app/schema/recipe-standoff/*.schema.json / nf recipe-standoff --help 修复输入（draft 为 {order_id?,alternatives:[{id,label,run,recipe}]}，JSON 禁浮点；未写任何文件）",
    "NF-RSO-002": "多做法对照必须同一订单、同一 base inputs、>=2 个不同备选（alt id 唯一、run 不重复）；备选来源须是有效 completed nf-run/1 或 V7-19 child run + nf-recipe/1；未写任何文件",
    "NF-RSO-003": "standoff 记录/备选/comparison 行/selection/history/source_ref 摘要被改或与当前来源重算不一致（tamper）；拒绝且零写、不自动修复",
    "NF-RSO-004": "来源 run 或 recipe 相对记录 digest 已变化或缺失（stale）；不得 verify/compare/select，先重新 create；未写任何文件",
    "NF-RSO-005": "目标不存在：standoff id/alt/run/recipe 文件找不到或 id 非法；检查 --root 与 nf recipe-standoff list（未写任何文件）",
    "NF-RSO-006": "recipe-standoff create/select 必须显式 --confirm + 具名人类 --by/--by-json + 非空 --reason；机器/模型/自动身份拒绝（未写任何文件）",
    "NF-RSO-007": "id/路径冲突：同 standoff id 已存在但内容不同、同名 recipe 文件 digest 冲突、run 引用匹配多个目录；拒绝覆盖、零写",
    "NF-RSO-008": "路径越界/不安全：来源路径必须是 <root>/runs、<root>/replayed-runs、<root>/recipes 内的 root 相对 POSIX 路径（禁 .. / 绝对路径 / symlink）；未写任何文件",
}


def _err(code: str, message: str, *, fix: str | None = None, path: str | None = None, result: Any = None) -> None:
    raise AppError(code, message=message, fix=fix or _FIX.get(code, "按 nf recipe-standoff --help 使用（未写任何文件）"), path=path, result=result)


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _at_at(at: Any) -> str:
    if at is None:
        return _now()
    if not isinstance(at, str) or not at.strip() or len(at.strip()) > 64:
        _err("NF-RSO-001", "--at 必须是非空字符串（<=64，如 2026-12-19T02:20:00Z）", path="$.at")
    return at.strip()


def _normalize_human(raw: Any, *, what: str = "by") -> dict:
    if isinstance(raw, str):
        text = raw.strip()
        if not text or len(text) > MAX_BY:
            _err("NF-RSO-006", "%s 必须是非空具名人类标识（<=120），缺/空/类型错拒绝" % what, path="$.by")
        if MACHINE_RE.search(text.lower()):
            _err("NF-RSO-006", "%s=%r 看起来是机器/模型/自动身份；只接受具名人类 principal" % (what, text), path="$.by")
        return {"id": text, "kind": "human", "name": text}
    if isinstance(raw, dict):
        allowed = {"id", "kind", "name", "role"}
        extra = set(raw) - allowed
        if extra:
            _err("NF-RSO-006", "%s 含未知字段：%s；只允许 id/kind/name/role" % (what, sorted(extra)), path="$.by")
        if raw.get("kind") != "human":
            _err("NF-RSO-006", "%s.kind 必须是 human（实际 %r）；机器/模型/自动身份拒绝" % (what, raw.get("kind")), path="$.by.kind")
        ident = raw.get("id")
        name = raw.get("name", ident)
        if not isinstance(ident, str) or not ident.strip() or len(ident) > MAX_BY:
            _err("NF-RSO-006", "%s.id 必须是非空具名人类标识（<=120）" % what, path="$.by.id")
        if not isinstance(name, str) or not name.strip() or len(name) > MAX_BY:
            _err("NF-RSO-006", "%s.name 必须是非空字符串（<=120）" % what, path="$.by.name")
        ident = ident.strip()
        name = name.strip()
        if MACHINE_RE.search((ident + " " + name).lower()):
            _err("NF-RSO-006", "%s 持有机器/模型/自动身份特征；只接受具名人类 principal" % what, path="$.by")
        out: dict[str, Any] = {"id": ident, "kind": "human", "name": name}
        role = raw.get("role")
        if role is not None:
            if not isinstance(role, str) or not role.strip() or len(role) > 80:
                _err("NF-RSO-006", "%s.role 必须是非空字符串（<=80）" % what, path="$.by.role")
            out["role"] = role.strip()
        return out
    _err("NF-RSO-006", "%s 缺失或类型非法（需具名人类字符串或 {id,kind:'human',name} 对象）" % what, path="$.by")
    raise AssertionError("unreachable")


# --------------------------------------------------------------------------- per-operation read cache

class _OpCache:
    """一次公开引擎调用内的短命读缓存。

    每次公开调用都仍从磁盘重新读取/重算每个来源文件的摘要：缓存只活在该调用内部，
    调用返回即丢弃，所以跨调用的 tamper/stale 检测完全不变。
    同一次调用里 _build_comparison 为每个 source_ref 与随后复算记录里的 source_ref
    会反复命中同一批文件（run.json/plan.json/inputs.json/artifact.json/result.md/recipe），
    这里只去掉同一次调用内的重复读盘、重复解析与重复路径安全检查。
    """

    __slots__ = ("roots", "rels", "sources", "bytes", "docs", "vdigests", "texts", "bundles")

    def __init__(self) -> None:
        self.roots: dict[str, Path] = {}
        self.rels: dict[tuple, Path] = {}
        self.sources: dict[tuple, Path] = {}
        self.bytes: dict[str, tuple[bytes, str]] = {}
        self.docs: dict[str, Any] = {}
        self.vdigests: dict[tuple[str, str], str] = {}
        self.texts: dict[str, str] = {}
        self.bundles: dict[str, tuple[str, dict[str, str]]] = {}


_OP_CACHE: contextvars.ContextVar = contextvars.ContextVar("nf_recipe_standoff_op_cache", default=None)


def _oc() -> _OpCache | None:
    return _OP_CACHE.get()


@contextlib.contextmanager
def _op_scope():
    token = _OP_CACHE.set(_OpCache())
    try:
        yield
    finally:
        _OP_CACHE.reset(token)


def _cached_op(fn):
    """公开引擎调用包一层 per-call 读缓存；嵌套调用复用外层作用域。"""

    @wraps(fn)
    def wrapper(*args, **kwargs):
        if _oc() is not None:
            return fn(*args, **kwargs)
        with _op_scope():
            return fn(*args, **kwargs)

    return wrapper


def _resolve_root(root: Any) -> Path:
    cache = _oc()
    if cache is None:
        return Path(root).resolve()
    key = str(root)
    hit = cache.roots.get(key)
    if hit is not None:
        return hit
    resolved = Path(root).resolve()
    cache.roots[key] = resolved
    cache.roots[str(resolved)] = resolved
    return resolved


def _bundle_for(directory: Path):
    cache = _oc()
    if cache is None:
        return _rr_call(rr._bundle_digest, directory)
    key = os.path.normcase(os.path.abspath(str(directory)))
    hit = cache.bundles.get(key)
    if hit is not None:
        return hit[0], dict(hit[1])
    result_digest, files = _rr_call(rr._bundle_digest, directory)
    cache.bundles[key] = (result_digest, dict(files))
    return result_digest, files


# --------------------------------------------------------------------------- schema helpers

@lru_cache(maxsize=32)
def _validator_file(path_text: str):
    from jsonschema import Draft202012Validator  # noqa: PLC0415
    return Draft202012Validator(loads_strict(Path(path_text).read_bytes()))


def _validator(name: str):
    return _validator_file(str(schema_dir() / "recipe-standoff" / SCHEMA_FILES[name]))


def _recipe_validator():
    return _validator_file(str(schema_dir() / "nf-recipe.schema.json"))


def _child_validator():
    return _validator_file(str(schema_dir() / "run-replay" / "nf-run-replay-child.schema.json"))


def _ptr(parts: Any) -> str:
    out = ""
    for part in parts:
        out += "[%d]" % part if isinstance(part, int) else "/" + str(part)
    return "$" + out


def schema_errors(name: str, doc: Any) -> list[dict]:
    # schema 校验是 (schema, 文档内容) 的纯函数：按 canonical 内容摘要复用结果。
    # 每轮 verify/compare/show/list 都会校验同一批记录与视图；缓存只在内容逐字节相同
    # （canonical 摘要相同）时命中，tamper 改了内容必然 miss 并重新校验。
    key = _schema_cache_key(name, doc)
    if key is not None:
        hit = _SCHEMA_ERRORS_CACHE.get(key)
        if hit is not None:
            return [{"path": p, "message": m} for p, m in hit]
    out = []
    for err in _validator(name).iter_errors(doc):
        out.append({"path": _ptr(list(err.absolute_path)), "message": err.message})
    out.sort(key=lambda e: (e["path"], e["message"]))
    if key is not None:
        if len(_SCHEMA_ERRORS_CACHE) >= _SCHEMA_ERRORS_CACHE_MAX:
            _SCHEMA_ERRORS_CACHE.pop(next(iter(_SCHEMA_ERRORS_CACHE)))
        _SCHEMA_ERRORS_CACHE[key] = tuple((e["path"], e["message"]) for e in out)
    return out


_SCHEMA_ERRORS_CACHE: dict[tuple[str, str], tuple[tuple[str, str], ...]] = {}
_SCHEMA_ERRORS_CACHE_MAX = 64


def _schema_cache_key(name: str, doc: Any) -> tuple[str, str] | None:
    try:
        canon = canonical_bytes(doc)
    except CanonicalError:
        return None
    # canonical_bytes 把 tuple 当数组；jsonschema 只认 list。含 tuple 的文档不走摘要缓存。
    stack = [doc]
    while stack:
        cur = stack.pop()
        if isinstance(cur, tuple):
            return None
        if isinstance(cur, dict):
            stack.extend(cur.values())
        elif isinstance(cur, list):
            stack.extend(cur)
    return (name, sha256_hex(canon))


def _schema_check(name: str, doc: Any, what: str) -> None:
    errs = schema_errors(name, doc)
    if errs:
        _err("NF-RSO-003", "%s 未过 closed schema：%s @ %s" % (what, errs[0]["message"], errs[0]["path"]), path=errs[0]["path"])


def _first_validate(validator, doc: Any) -> str | None:
    errs = sorted(validator.iter_errors(doc), key=lambda e: (list(e.absolute_path), e.message))
    if not errs:
        return None
    e = errs[0]
    return "%s @ %s" % (e.message, _ptr(list(e.absolute_path)))


def _recipe_schema_check(doc: Any, code: str) -> None:
    bad = _first_validate(_recipe_validator(), doc)
    if bad:
        _err(code, "recipe 不满足 nf-recipe/1 closed schema：%s" % bad, path="$.recipe")


# --------------------------------------------------------------------------- paths / reading

def _read_json_file(path: Path, *, missing_code: str, bad_code: str, what: str) -> Any:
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


def _check_rel(root: Path, rel: Any, allowed: tuple, what: str = "来源") -> Path:
    cache = _oc()
    ckey = None
    if cache is not None and isinstance(rel, str) and isinstance(allowed, tuple):
        ckey = (str(root), rel, allowed)
        hit = cache.rels.get(ckey)
        if hit is not None:
            return hit
    if not isinstance(rel, str) or not rel or rel.startswith("/") or "\\" in rel or "\x00" in rel:
        _err("NF-RSO-008", "%s 路径非法（须 root 相对 POSIX 路径）：%r" % (what, rel), path="$.path")
    parts = rel.split("/")
    if any(p in ("", ".", "..") for p in parts) or ":" in parts[0]:
        _err("NF-RSO-008", "%s 路径非法（含空段/./../盘符）：%r" % (what, rel), path="$.path")
    if parts[0] not in allowed:
        _err("NF-RSO-008", "%s 路径越界（须在 %s 下）：%r" % (what, "/".join(allowed), rel), path="$.path")
    cur = root
    for p in parts:
        cur = cur / p
        if cur.is_symlink():
            _err("NF-RSO-008", "%s 路径含 symlink，拒绝：%s" % (what, rel), path="$.path")
    if ckey is not None:
        cache.rels[ckey] = cur
    return cur


def _source_file(root: Path, rel: Any, allowed: tuple, missing_code: str, what: str = "来源") -> Path:
    cache = _oc()
    ckey = None
    if cache is not None and isinstance(rel, str) and isinstance(allowed, tuple):
        ckey = (str(root), rel, allowed)
        hit = cache.sources.get(ckey)
        if hit is not None:
            return hit
    p = _check_rel(root, rel, allowed, what)
    if not p.is_file():
        _err(missing_code, "%s 文件缺失：%s" % (what, rel), path=str(rel))
    if ckey is not None:
        cache.sources[ckey] = p
    return p


def _dir_path(root: Path, rel: Any, allowed: tuple, missing_code: str, what: str = "run") -> Path:
    p = _check_rel(root, rel, allowed, what)
    if not p.is_dir():
        _err(missing_code, "%s 目录缺失：%s" % (what, rel), path=str(rel))
    return p


def _rr_call(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except AppError as exc:
        if exc.code.startswith("NF-RRP-"):
            _err("NF-RSO-" + exc.code[len("NF-RRP-"):], exc.message, fix=exc.fix, path=exc.path)
        raise


def _json_pointer(doc: Any, pointer: str) -> Any:
    if pointer == "":
        return doc
    if not isinstance(pointer, str) or not pointer.startswith("/"):
        raise ValueError("bad JSON pointer: %r" % (pointer,))
    cur = doc
    for tok in pointer[1:].split("/"):
        tok = tok.replace("~1", "/").replace("~0", "~")
        if isinstance(cur, dict):
            if tok not in cur:
                raise KeyError(tok)
            cur = cur[tok]
        elif isinstance(cur, list):
            if not tok.isdigit():
                raise ValueError("bad list index: %r" % (tok,))
            idx = int(tok)
            if idx >= len(cur):
                raise IndexError(tok)
            cur = cur[idx]
        else:
            raise TypeError("not a container at %r" % (tok,))
    return cur


# --------------------------------------------------------------------------- source refs

@_cached_op
def resolve_source_ref(root: Path, ref: Any) -> Any:
    """实际解析一个 source_ref：读 path（必须在 root/{runs,replayed-runs,recipes} 内）→ 核 file_digest
    → 按 pointer 取实际值（JSON Pointer；文本 result.md 用 "$"）→ 核 value_digest。失败抛 AppError。"""
    root = _resolve_root(root)
    if not isinstance(ref, dict):
        _err("NF-RSO-003", "source_ref 不是对象")
    rel = ref.get("path")
    if not isinstance(rel, str):
        _err("NF-RSO-003", "source_ref.path 缺失或非字符串")
    p = _source_file(root, rel, SOURCE_ROOTS, "NF-RSO-004", "source_ref 来源")
    cache = _oc()
    pkey = str(p)
    cached = cache.bytes.get(pkey) if cache is not None else None
    if cached is None:
        data = p.read_bytes()
        sha = sha256_hex(data)
        if cache is not None:
            cache.bytes[pkey] = (data, sha)
    else:
        data, sha = cached
    if sha != ref.get("file_digest"):
        _err("NF-RSO-004", "source_ref 来源文件已变化（stale）：%s 记录=%r 当前=%s" % (rel, ref.get("file_digest"), sha), path=rel)
    pointer = ref.get("pointer")
    if pointer == "$":
        if cache is not None and pkey in cache.texts:
            value = cache.texts[pkey]
        else:
            try:
                value = data.decode("utf-8")
            except UnicodeDecodeError as exc:
                _err("NF-RSO-003", "source_ref 文本文件不是 UTF-8：%s（%s）" % (rel, exc), path=rel)
            if cache is not None:
                cache.texts[pkey] = value
        vd = sha
    elif isinstance(pointer, str):
        if cache is not None and pkey in cache.docs:
            doc = cache.docs[pkey]
        else:
            try:
                doc = loads_strict(data)
            except JsonParseError as exc:
                _err("NF-RSO-003", "source_ref 目标不是合法严格 JSON：%s（%s）" % (rel, exc), path=rel)
            if cache is not None:
                cache.docs[pkey] = doc
        try:
            value = _json_pointer(doc, pointer)
        except (KeyError, IndexError, ValueError, TypeError) as exc:
            _err("NF-RSO-003", "source_ref pointer 不能解析：%s pointer=%r（%s）" % (rel, pointer, exc), path=rel)
        vdkey = (pkey, pointer)
        if cache is not None and vdkey in cache.vdigests:
            vd = cache.vdigests[vdkey]
        else:
            try:
                vd = digest(value)
            except CanonicalError as exc:
                _err("NF-RSO-003", "source_ref 解析值不可 canonical：%s %r（%s）" % (rel, pointer, exc), path=rel)
            if cache is not None:
                cache.vdigests[vdkey] = vd
    else:
        _err("NF-RSO-003", "source_ref.pointer 缺失或类型非法：%r" % (pointer,), path=rel)
    if vd != ref.get("value_digest"):
        _err("NF-RSO-003", "source_ref value_digest 不符（tamper）：%s pointer=%r 记录=%r 实际=%s" % (rel, pointer, ref.get("value_digest"), vd), path=rel)
    return value


def _make_ref(root: Path, info: dict, rel: str, pointer: str, value: Any, *, step: str | None = None) -> dict | None:
    """构造 source_ref 并立刻实际解析核验；解析失败返回 None（调用方标 unresolved，不伪造）。"""
    file_digest = info["shas"].get(rel)
    if file_digest is None:
        return None
    if pointer == "$":
        value_digest = file_digest
    else:
        try:
            value_digest = digest(value)
        except CanonicalError:
            return None
    ref = {
        "alt": info["id"],
        "run_id": str(info["run_doc"].get("run_id")),
        "step": step,
        "path": rel,
        "pointer": pointer,
        "file_digest": file_digest,
        "value_digest": value_digest,
    }
    try:
        resolve_source_ref(root, ref)
    except AppError:
        return None
    return ref


# --------------------------------------------------------------------------- recipe resolution

def _recipe_from_doc(rel: str, doc: Any, *, bad_code: str) -> dict:
    if not isinstance(doc, dict):
        _err(bad_code, "recipe 文件顶层必须是 JSON 对象：%s" % rel, path="$.recipe")
    _recipe_schema_check(doc, bad_code)
    try:
        dg = digest(doc)
    except CanonicalError as exc:
        _err(bad_code, "recipe 不可 canonical：%s（%s）" % (rel, exc), path="$.recipe")
    return {"id": doc["id"], "version": doc["version"], "path": rel, "digest": dg, "doc": doc}


def _recipe_by_rel(root: Path, rel: str, *, missing_code: str, bad_code: str) -> dict:
    p = _source_file(root, rel, ("recipes",), missing_code, "recipe")
    doc = _read_json_file(p, missing_code=missing_code, bad_code=bad_code, what="recipe")
    return _recipe_from_doc(rel, doc, bad_code=bad_code)


def _lookup_recipe(root: Path, rid: str, ver: str | None, *, bad_code: str) -> dict:
    base = root / "recipes"
    matches: list[tuple[str, dict]] = []
    if base.is_dir():
        for p in sorted(base.glob("*.json")):
            if p.is_symlink():
                continue
            try:
                doc = loads_strict(p.read_bytes())
            except (OSError, JsonParseError):
                continue
            if not isinstance(doc, dict) or doc.get("schema") != "nf-recipe/1" or doc.get("id") != rid:
                continue
            if ver is not None and doc.get("version") != ver:
                continue
            matches.append((p.relative_to(root).as_posix(), doc))
    if not matches:
        _err("NF-RSO-005", "recipes/ 中找不到 recipe %s%s" % (rid, ("@" + ver) if ver else ""), path="$.alternatives[].recipe")
    parsed = [_recipe_from_doc(rel, doc, bad_code=bad_code) for rel, doc in matches]
    digests = {p["digest"] for p in parsed}
    if len(digests) > 1:
        _err("NF-RSO-007", "recipe %s%s 在 recipes/ 中有多个不同 digest 的冲突副本：%s" % (rid, ("@" + ver) if ver else "", sorted(p["path"] for p in parsed)), path="$.alternatives[].recipe")
    return parsed[0]


def _resolve_recipe(root: Path, which: Any, *, bad_code: str = "NF-RSO-002") -> dict:
    if isinstance(which, dict):
        if set(which) != {"id", "version"}:
            _err("NF-RSO-001", "recipe 对象只允许 {id,version}", path="$.alternatives[].recipe")
        rid, ver = which.get("id"), which.get("version")
        if not isinstance(rid, str) or not rid.strip() or not isinstance(ver, str) or not ver.strip():
            _err("NF-RSO-002", "recipe 对象需非空 id/version", path="$.alternatives[].recipe")
        return _lookup_recipe(root, rid.strip(), ver.strip(), bad_code=bad_code)
    if not isinstance(which, str) or not which.strip():
        _err("NF-RSO-002", "alternative 缺 recipe（id@version、id、recipes/...json 或 {id,version}）", path="$.alternatives[].recipe")
    s = which.strip()
    if "/" in s or "\\" in s or s.endswith(".json"):
        return _recipe_by_rel(root, s.replace("\\", "/"), missing_code="NF-RSO-005", bad_code=bad_code)
    if "@" in s:
        rid, ver = s.rsplit("@", 1)
        if not rid.strip() or not ver.strip():
            _err("NF-RSO-002", "recipe 引用 %r 非法（须 id@version）" % s, path="$.alternatives[].recipe")
        return _lookup_recipe(root, rid.strip(), ver.strip(), bad_code=bad_code)
    return _lookup_recipe(root, s, None, bad_code=bad_code)


# --------------------------------------------------------------------------- run resolution / loading

def _resolve_run(root: Path, raw: Any) -> tuple[Path, str]:
    if not isinstance(raw, str) or not raw.strip():
        _err("NF-RSO-002", "alternative 缺 run（run_id 或 runs/... / replayed-runs/... 路径）", path="$.alternatives[].run")
    text = raw.strip()
    if "/" in text or "\\" in text or text.endswith(".json") or Path(text).is_absolute():
        cleaned = text.replace("\\", "/")
        if cleaned.endswith("/run.json"):
            cleaned = cleaned[: -len("/run.json")]
        d = _dir_path(root, cleaned, RUN_ROOTS, "NF-RSO-005", "run")
        return d, cleaned
    matches: list[tuple[str, Path]] = []
    for base_name in RUN_ROOTS:
        b = root / base_name
        if not b.is_dir():
            continue
        for rj in sorted(b.rglob("run.json")):
            if rj.is_symlink():
                continue
            d = rj.parent
            hit = d.name == text
            if not hit:
                try:
                    doc = loads_strict(rj.read_bytes())
                except Exception:  # noqa: BLE001 - 坏文件由后续检查报出
                    doc = None
                hit = isinstance(doc, dict) and doc.get("run_id") == text
            if hit:
                matches.append((d.relative_to(root).as_posix(), d))
    uniq = sorted(set(matches))
    if not uniq:
        _err("NF-RSO-005", "找不到 run %r（在 runs/ 或 replayed-runs/ 下按目录名或 run.json.run_id 查找）" % text, path="$.alternatives[].run")
    if len(uniq) > 1:
        _err("NF-RSO-007", "run %r 匹配到多个目录：%s；请改用显式路径" % (text, [m[0] for m in uniq]), path="$.alternatives[].run")
    return uniq[0][1], uniq[0][0]


def _load_run(root: Path, rel: str) -> dict:
    root = _resolve_root(root)
    d = root / rel
    bundle_digest, bundle_files = _bundle_for(d)
    run_path = d / "run.json"
    if not run_path.is_file():
        _err("NF-RSO-003", "run 目录缺 run.json：%s" % rel, path="$.run")
    run_doc = _read_json_file(run_path, missing_code="NF-RSO-003", bad_code="NF-RSO-003", what="run.json")
    if not isinstance(run_doc, dict):
        _err("NF-RSO-002", "run.json 顶层不是对象：%s" % rel, path="$.run")
    schema = run_doc.get("schema")
    shas = {rel + "/" + k: v for k, v in bundle_files.items()}

    if schema == "nf-run/1":
        info = _rr_call(rr._inspect_parent, root, d)
        run_doc = info["run"]
        plan = info["plan"]
        inputs = info["inputs"]
        inputs_rel = info["inputs_path"]
        result_text = info["result_text"]
        result_sha = info["result_sha"]
        artifacts = info["artifacts"]
        outputs_digest = info["outputs_digest"]
        order_id = info["order_id"]
    elif schema == "nf-run-replay-child/1":
        bad = _first_validate(_child_validator(), run_doc)
        if bad:
            _err("NF-RSO-003", "child run.json 未过 closed schema：%s：%s" % (bad, rel), path="$.run")
        if run_doc.get("status") != "completed":
            _err("NF-RSO-002", "child run 须 status=completed：%s" % rel, path="$.run.status")
        if run_doc.get("run_digest") != digest({k: v for k, v in run_doc.items() if k != "run_digest"}):
            _err("NF-RSO-003", "child run.run_digest 不能复算（tamper）：%s" % rel, path="$.run.run_digest")
        plan_path = d / "plan.json"
        inputs_path = d / "inputs.json"
        result_path = d / "result.md"
        for fp, what in ((plan_path, "plan.json"), (inputs_path, "inputs.json"), (result_path, "result.md")):
            if not fp.is_file():
                _err("NF-RSO-003", "child run 缺 %s：%s" % (what, rel), path="$.run")
        plan = _read_json_file(plan_path, missing_code="NF-RSO-003", bad_code="NF-RSO-003", what="child plan.json")
        if not isinstance(plan, dict) or plan.get("schema") != "nf-assembly-plan/2":
            _err("NF-RSO-003", "child plan.json 不是 nf-assembly-plan/2：%s" % rel, path="$.plan.schema")
        if digest(plan) != run_doc.get("plan_digest"):
            _err("NF-RSO-003", "child run.plan_digest 与 plan.json 重算不符（tamper）：%s" % rel, path="$.run.plan_digest")
        if plan.get("digest") != digest({k: v for k, v in plan.items() if k != "digest"}):
            _err("NF-RSO-003", "child plan.digest 不能复算（tamper）：%s" % rel, path="$.plan.digest")
        issues = dbg._plan_semantic_issues(plan)
        if issues:
            _err("NF-RSO-003", "child plan 形状非法（tamper）：%s @ %s" % (issues[0]["reason"], issues[0]["path"]), path=issues[0]["path"])
        inputs = _read_json_file(inputs_path, missing_code="NF-RSO-003", bad_code="NF-RSO-003", what="child inputs.json")
        if not isinstance(inputs, dict):
            _err("NF-RSO-003", "child inputs.json 顶层不是对象：%s" % rel, path="$.inputs")
        slots = plan.get("slots") or []
        if set(inputs.keys()) != set(slots):
            _err("NF-RSO-003", "child 槽位输入与 plan.slots 不一致（tamper）：%s" % rel, path="$.inputs")
        for k, v in inputs.items():
            if not isinstance(v, str):
                _err("NF-RSO-003", "child 槽位输入 %s 必须是字符串：%s" % (k, rel), path="$.inputs.%s" % k)
        if digest(inputs) != run_doc.get("inputs_digest"):
            _err("NF-RSO-003", "child run.inputs_digest 与 inputs.json 重算不符（tamper）：%s" % rel, path="$.run.inputs_digest")
        result_bytes = result_path.read_bytes()
        result_sha = sha256_hex(result_bytes)
        try:
            result_text = result_bytes.decode("utf-8")
        except UnicodeDecodeError as exc:
            _err("NF-RSO-003", "child result.md 不是 UTF-8：%s（%s）" % (rel, exc), path="$.result")
        inputs_rel = rel + "/inputs.json"
        plan_by_id0 = {str(ps.get("id")): ps for ps in (plan.get("steps") or []) if isinstance(ps, dict)}
        run_steps0 = run_doc.get("steps") or []
        if not isinstance(run_steps0, list) or not run_steps0 or len(run_steps0) != len(plan_by_id0):
            _err("NF-RSO-003", "child run.steps 与 plan.steps 数量/集合不一致（tamper）：%s" % rel, path="$.run.steps")
        artifacts = {}
        seen0: set[str] = set()
        for i, row in enumerate(run_steps0):
            if not isinstance(row, dict):
                _err("NF-RSO-003", "child run.steps[%d] 不是对象：%s" % (i, rel), path="$.run.steps")
            sid = str(row.get("id"))
            if sid not in plan_by_id0 or sid in seen0:
                _err("NF-RSO-003", "child run.steps[%d] 的 step id 不在 plan.steps 或重复（tamper）：%s" % (i, rel), path="$.run.steps")
            seen0.add(sid)
            if row.get("status") != "done":
                _err("NF-RSO-002", "child run 步骤 %s 非 done：%s" % (sid, rel), path="$.run.steps[%d].status" % i)
            art_rel = row.get("artifact")
            if art_rel != "%s/artifact.json" % sid:
                _err("NF-RSO-003", "child run.steps[%d].artifact 路径非法：%r" % (i, art_rel), path="$.run.steps[%d].artifact" % i)
            ap = d / str(art_rel)
            if not ap.is_file():
                _err("NF-RSO-003", "child 缺步骤 artifact：%s %s" % (rel, art_rel), path="$.run.steps[%d].artifact" % i)
            art = _read_json_file(ap, missing_code="NF-RSO-003", bad_code="NF-RSO-003", what="child %s" % art_rel)
            if digest(art) != row.get("artifact_digest"):
                _err("NF-RSO-003", "child 步骤 %s artifact 摘要与 run.json.artifact_digest 不符（tamper）：%s" % (sid, rel), path="$.run.steps[%d].artifact_digest" % i)
            eff = copy.deepcopy(plan_by_id0[sid])
            eff["inputs_digest"] = row.get("inputs_digest")
            expect_art = dbg.artifact_for(run_doc["plan_digest"], eff)
            if canonical_bytes(art) != canonical_bytes(expect_art):
                _err("NF-RSO-003", "child 步骤 %s artifact 与 artifact_for 重算不符（tamper）：%s" % (sid, rel), path="$.run.steps[%d]" % i)
            if row.get("inputs_digest") != art.get("inputs_digest") or row.get("params_digest") != art.get("params_digest"):
                _err("NF-RSO-003", "child 步骤 %s run.json 的 inputs_digest/params_digest 与 artifact 不符（tamper）：%s" % (sid, rel), path="$.run.steps[%d]" % i)
            artifacts[sid] = art
        outputs_meta = run_doc.get("outputs") or {}
        if outputs_meta.get("result") != "result.md" or outputs_meta.get("result_digest") != result_sha:
            _err("NF-RSO-003", "child run.outputs.result/result_digest 与 result.md 不符（tamper）：%s" % rel, path="$.run.outputs")
        outputs_digest = None
        order_id = run_doc.get("order_id")
    else:
        _err("NF-RSO-002", "run.json 须为 nf-run/1 或 nf-run-replay-child/1（实际 %r）：%s" % (schema, rel), path="$.run.schema")
        raise AssertionError("unreachable")

    plan_steps = plan.get("steps") or []
    plan_by_id: dict[str, dict] = {}
    plan_idx: dict[str, int] = {}
    for j, ps in enumerate(plan_steps):
        if not isinstance(ps, dict):
            _err("NF-RSO-003", "plan.steps[%d] 不是对象：%s" % (j, rel), path="$.plan.steps")
        sid = str(ps.get("id"))
        if sid in plan_by_id:
            _err("NF-RSO-003", "plan.steps 有重复 step id %s：%s" % (sid, rel), path="$.plan.steps")
        plan_by_id[sid] = ps
        plan_idx[sid] = j
    run_steps = run_doc.get("steps") or []
    run_idx: dict[str, int] = {}
    steps: list[dict] = []
    for i, row in enumerate(run_steps):
        sid = str(row.get("id"))
        run_idx[sid] = i
        art = artifacts[sid]
        pstep = plan_by_id[sid]
        steps.append({
            "id": sid,
            "node": row.get("node"),
            "executor": row.get("executor"),
            "status": row.get("status"),
            "params": copy.deepcopy(pstep.get("params", {})),
            "inputs_digest": art.get("inputs_digest"),
            "params_digest": art.get("params_digest"),
            "result_digest": art.get("result_digest"),
            "artifact_digest": row.get("artifact_digest"),
            "artifact": row.get("artifact"),
        })
    outputs_now = digest({"result": result_sha, "steps": {s["id"]: s["artifact_digest"] for s in steps}})
    if schema == "nf-run/1":
        if outputs_now != outputs_digest:
            _err("NF-RSO-003", "源 run 的 outputs_digest 不能复算（tamper）：%s" % rel, path="$.run.outputs_digest")
    else:
        if outputs_now != (run_doc.get("outputs") or {}).get("outputs_digest"):
            _err("NF-RSO-003", "child run.outputs.outputs_digest 与 result/artifacts 重算不符（tamper）：%s" % rel, path="$.run.outputs.outputs_digest")
        outputs_digest = outputs_now
    inputs_digest = digest(inputs)
    return {
        "rel": rel,
        "dir": d,
        "run_rel": rel + "/run.json",
        "plan_rel": rel + "/plan.json",
        "inputs_rel": inputs_rel,
        "result_rel": rel + "/result.md",
        "run_doc": run_doc,
        "plan": plan,
        "inputs": inputs,
        "artifacts": artifacts,
        "steps": steps,
        "run_step_index": run_idx,
        "plan_step_index": plan_idx,
        "result_text": result_text,
        "result_sha": result_sha,
        "outputs_digest": outputs_digest,
        "inputs_digest": inputs_digest,
        "bundle_digest": bundle_digest,
        "shas": shas,
        "order_id": order_id if isinstance(order_id, str) and order_id else None,
        "schema": schema,
        "run_id": run_doc.get("run_id"),
    }


# --------------------------------------------------------------------------- alt projection / comparison

def _alt_projection(info: dict) -> dict:
    return {
        "id": info["id"],
        "label": info["label"],
        "recipe": info["recipe"],
        "run": {"id": info["run_id"], "path": info["rel"], "digest": info["bundle_digest"], "schema": info["schema"]},
        "steps": info["steps"],
        "inputs_digest": info["inputs_digest"],
        "result_digest": info["result_sha"],
        "outputs_digest": info["outputs_digest"],
    }


def _collect_alt_source(root: Path, alt_id: str, label: str, run_raw: Any, recipe_raw: Any) -> dict:
    run_dir, run_rel = _resolve_run(root, run_raw)
    run_info = _load_run(root, run_rel)
    if not run_info["order_id"]:
        _err("NF-RSO-002", "run %s 缺 order_id，无法确认同一订单" % run_rel, path="$.alternatives[].run")
    recipe = _resolve_recipe(root, recipe_raw, bad_code="NF-RSO-002")
    recipe_abs = root / recipe["path"]
    shas = dict(run_info["shas"])
    shas[recipe["path"]] = sha256_hex(recipe_abs.read_bytes())
    info = dict(run_info)
    info.update({
        "id": alt_id,
        "label": label,
        "recipe": {"id": recipe["id"], "version": recipe["version"], "path": recipe["path"], "digest": recipe["digest"]},
        "recipe_rel": recipe["path"],
        "recipe_doc": recipe["doc"],
        "shas": shas,
    })
    info["alt"] = _alt_projection(info)
    return info


def _canon_eq(a: Any, b: Any) -> bool:
    try:
        return canonical_bytes(a) == canonical_bytes(b)
    except CanonicalError:
        return False


def _first_diff(a: Any, b: Any, path: str = "$") -> str | None:
    if isinstance(a, dict) and isinstance(b, dict):
        for k in sorted(set(a) | set(b)):
            if k not in a:
                return path + "." + k + "（重算缺失）"
            if k not in b:
                return path + "." + k + "（记录缺失）"
            d = _first_diff(a[k], b[k], path + "." + k)
            if d:
                return d
        return None
    if isinstance(a, list) and isinstance(b, list):
        if len(a) != len(b):
            return "%s（长度 重算=%d 记录=%d）" % (path, len(a), len(b))
        for i, (x, y) in enumerate(zip(a, b)):
            d = _first_diff(x, y, "%s[%d]" % (path, i))
            if d:
                return d
        return None
    if _canon_eq(a, b):
        return None
    return path


def _line_blocks(left: str, right: str) -> list[dict]:
    a = left.splitlines(keepends=True)
    b = right.splitlines(keepends=True)
    matcher = difflib.SequenceMatcher(None, a, b, autojunk=False)
    blocks: list[dict] = []
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            continue
        blocks.append({"op": tag, "old_lines": a[i1:i2], "new_lines": b[j1:j2]})
    if not blocks and left != right:
        blocks.append({"op": "replace", "old_lines": [left], "new_lines": [right]})
    return blocks


def _text_pairs(values: dict, cols: list[str]) -> list[dict]:
    pairs: list[dict] = []
    for i in range(len(cols)):
        for j in range(i + 1, len(cols)):
            left, right = cols[i], cols[j]
            if not _canon_eq(values[left], values[right]):
                pairs.append({"left": left, "right": right, "blocks": _line_blocks(values[left], values[right])})
    return pairs


def _build_comparison(root: Path, infos: list[dict]) -> dict:
    root = _resolve_root(root)
    cols = [i["id"] for i in infos]
    rows: list[dict] = []

    def add(path: str, dimension: str, value_fn, refs_fn, *, text_pair: bool = False, step: str | None = None) -> None:
        values = {i["id"]: value_fn(i) for i in infos}
        refs: list[dict] = []
        unresolved_alts: list[str] = []
        for i in infos:
            rl = refs_fn(i)
            if rl is None:
                rl = [None]
            good = [r for r in rl if r is not None]
            if not good or len(good) != len(rl):
                unresolved_alts.append(i["id"])
            refs.extend(good)
        present = [c for c in cols if values[c] is not None]
        miss = [c for c in cols if values[c] is None]
        equal_vals = len(present) >= 1 and all(_canon_eq(values[present[0]], values[c]) for c in present[1:])
        equal = bool(equal_vals and not miss and not unresolved_alts)
        status = "unresolved" if unresolved_alts else "resolved"
        row: dict[str, Any] = {
            "path": path,
            "dimension": dimension,
            "values": values,
            "equal": equal,
            "source_refs": refs,
            "status": status,
        }
        if not equal:
            if unresolved_alts:
                row["diff"] = {"kind": "unresolved", "unresolved_alts": unresolved_alts}
            elif miss:
                row["diff"] = {"kind": "missing", "present_alts": present, "missing_alts": miss}
            elif text_pair:
                row["diff"] = {"kind": "text", "pairs": _text_pairs(values, cols)}
            else:
                row["diff"] = {"kind": "value", "changed_alts": [c for c in cols if not _canon_eq(values[c], values[cols[0]])]}
        rows.append(row)

    # meta
    add("$.order_id", "meta", lambda i: i["order_id"],
        lambda i: [_make_ref(root, i, i["run_rel"], "/order_ref/order_id" if i["schema"] == "nf-run/1" else "/order_id", i["order_id"])])
    add("$.base_inputs_digest", "meta", lambda i: i["inputs_digest"],
        lambda i: [_make_ref(root, i, i["inputs_rel"], "", i["inputs"])])
    # recipe
    add("$.recipe.id", "recipe", lambda i: i["recipe"]["id"],
        lambda i: [_make_ref(root, i, i["recipe_rel"], "/id", i["recipe_doc"]["id"])])
    add("$.recipe.version", "recipe", lambda i: i["recipe"]["version"],
        lambda i: [_make_ref(root, i, i["recipe_rel"], "/version", i["recipe_doc"]["version"])])
    add("$.recipe.digest", "recipe", lambda i: i["recipe"]["digest"],
        lambda i: [_make_ref(root, i, i["recipe_rel"], "", i["recipe_doc"])])
    # run
    add("$.run.id", "run", lambda i: i["run_id"],
        lambda i: [_make_ref(root, i, i["run_rel"], "/run_id", i["run_doc"]["run_id"])])
    add("$.run.schema", "run", lambda i: i["schema"],
        lambda i: [_make_ref(root, i, i["run_rel"], "/schema", i["run_doc"]["schema"])])
    add("$.run.digest", "run", lambda i: i["bundle_digest"],
        lambda i: [_make_ref(root, i, i["run_rel"], "", i["run_doc"])])

    step_ids = sorted({s["id"] for i in infos for s in i["steps"]})

    def step_of(i: dict, sid: str):
        for s in i["steps"]:
            if s["id"] == sid:
                return s
        return None

    def sref(i: dict, sid: str, field: str):
        st = step_of(i, sid)
        if st is None:
            return [_make_ref(root, i, i["run_rel"], "", i["run_doc"], step=sid)]
        k = i["run_step_index"][sid]
        j = i["plan_step_index"][sid]
        art_rel = i["rel"] + "/" + str(st["artifact"])
        if field == "status":
            return [_make_ref(root, i, i["run_rel"], "/steps/%d/status" % k, st["status"], step=sid)]
        if field == "node":
            return [_make_ref(root, i, i["run_rel"], "/steps/%d/node" % k, st["node"], step=sid)]
        if field == "executor":
            return [_make_ref(root, i, i["run_rel"], "/steps/%d/executor" % k, st["executor"], step=sid)]
        if field == "params":
            return [_make_ref(root, i, i["plan_rel"], "/steps/%d/params" % j, st["params"], step=sid)]
        if field in ("inputs_digest", "params_digest", "result_digest"):
            return [_make_ref(root, i, art_rel, "/" + field, st[field], step=sid)]
        if field == "artifact_digest":
            return [_make_ref(root, i, i["run_rel"], "/steps/%d/artifact_digest" % k, st["artifact_digest"], step=sid)]
        raise AssertionError("unknown step field: %s" % field)

    for sid in step_ids:
        for field in STEP_FIELDS:
            add("$.steps.%s.%s" % (sid, field), "step",
                lambda i, sid=sid, field=field: (step_of(i, sid) or {}).get(field),
                lambda i, sid=sid, field=field: sref(i, sid, field), step=sid)

    # outputs
    add("$.outputs.result", "output", lambda i: i["result_text"],
        lambda i: [_make_ref(root, i, i["result_rel"], "$", i["result_text"])], text_pair=True)
    add("$.outputs.result_digest", "output", lambda i: i["result_sha"],
        lambda i: [_make_ref(root, i, i["result_rel"], "$", i["result_text"])])
    add("$.outputs_digest", "output", lambda i: i["outputs_digest"],
        lambda i: [_make_ref(root, i, i["run_rel"], "", i["run_doc"])])

    equal_count = sum(1 for r in rows if r["equal"])
    unresolved_count = sum(1 for r in rows if r["status"] == "unresolved")
    return {
        "columns": cols,
        "rows": rows,
        "row_count": len(rows),
        "equal_count": equal_count,
        "different_count": len(rows) - equal_count - unresolved_count,
        "unresolved_count": unresolved_count,
    }


# --------------------------------------------------------------------------- store / record loading

def _store_path(root: Path, standoff_id: str) -> Path:
    return root / STANDOFFS_DIR / (standoff_id + ".json")


def _standoff_id(order_id: str, base_inputs_digest: str, alternatives: list[dict]) -> str:
    seed = {
        "order_id": order_id,
        "base_inputs_digest": base_inputs_digest,
        "alternatives": [{"id": a["id"], "label": a["label"], "recipe": a["recipe"], "run": a["run"]} for a in alternatives],
    }
    return "rso_" + digest(seed)[:16]


def _load_record_file(path: Path, expected_id: str | None = None) -> dict:
    if not path.is_file():
        _err("NF-RSO-005", "找不到 standoff 记录文件：%s" % path, path=str(path))
    rec = _read_json_file(path, missing_code="NF-RSO-005", bad_code="NF-RSO-003", what="standoff 记录")
    errs = schema_errors("standoff", rec)
    if errs:
        _err("NF-RSO-003", "standoff 记录未过 closed schema：%s @ %s" % (errs[0]["message"], errs[0]["path"]), path=errs[0]["path"])
    if expected_id is not None and rec.get("id") != expected_id:
        _err("NF-RSO-003", "standoff 记录 id 与文件名不符：%r vs %r" % (rec.get("id"), expected_id), path="$.id")
    if rec.get("standoff_digest") != digest({k: v for k, v in rec.items() if k != "standoff_digest"}):
        _err("NF-RSO-003", "standoff_digest 不能复算（tamper）", path="$.standoff_digest")
    return rec


def _load_record(root: Path, standoff_id: Any) -> dict:
    if not isinstance(standoff_id, str) or not ID_RE.fullmatch(standoff_id):
        _err("NF-RSO-005", "standoff id 非法或不存在：%r（须 rso_<16hex>）" % (standoff_id,), path="$.id")
    path = _store_path(root, standoff_id)
    if not path.is_file():
        _err("NF-RSO-005", "找不到 standoff：%s" % standoff_id, path="$.id")
    return _load_record_file(path, standoff_id)


# --------------------------------------------------------------------------- verify core

def _verify_selection(rec: dict) -> None:
    hist = rec["history"]
    sel = rec["selection"]
    if sel is None and hist:
        _err("NF-RSO-003", "selection 为 null 但 history 非空（tamper）", path="$.selection")
    if sel is not None and not hist:
        _err("NF-RSO-003", "selection 非 null 但 history 为空（tamper）", path="$.history")
    if hist and not _canon_eq(sel, hist[-1]):
        _err("NF-RSO-003", "selection 不是 history 末条（tamper）", path="$.selection")
    alts = rec["alternatives"]
    ids = {a["id"] for a in alts}
    digests = {a["id"]: digest(a) for a in alts}
    prev = None
    for i, h in enumerate(hist):
        if h["alt_id"] not in ids:
            _err("NF-RSO-003", "history[%d].alt_id 不在 alternatives 中（tamper）：%r" % (i, h["alt_id"]), path="$.history[%d].alt_id" % i)
        if h["alt_digest"] != digests[h["alt_id"]]:
            _err("NF-RSO-003", "history[%d].alt_digest 与被选备选重算不符（tamper）" % i, path="$.history[%d].alt_digest" % i)
        if h["previous"] != prev:
            _err("NF-RSO-003", "history[%d].previous 与前一条 selection_digest 不衔接（tamper）" % i, path="$.history[%d].previous" % i)
        body = {k: v for k, v in h.items() if k != "selection_digest"}
        if h["selection_digest"] != digest(body):
            _err("NF-RSO-003", "history[%d].selection_digest 不能复算（tamper）" % i, path="$.history[%d].selection_digest" % i)
        by = h["by"]
        if by.get("kind") != "human" or MACHINE_RE.search((by.get("id", "") + " " + by.get("name", "")).lower()):
            _err("NF-RSO-003", "history[%d].by 不是具名人类 principal（tamper）" % i, path="$.history[%d].by" % i)
        if not isinstance(h["reason"], str) or not h["reason"].strip():
            _err("NF-RSO-003", "history[%d].reason 为空（tamper）" % i, path="$.history[%d].reason" % i)
        prev = h["selection_digest"]


def _verify_core(root: Path, rec: dict) -> dict:
    root = _resolve_root(root)
    checks: dict[str, bool] = {}
    _schema_check("standoff", rec, "standoff 记录")
    checks["schema"] = True
    if rec["standoff_digest"] != digest({k: v for k, v in rec.items() if k != "standoff_digest"}):
        _err("NF-RSO-003", "standoff_digest 不能复算（tamper）", path="$.standoff_digest")
    checks["standoff_digest"] = True
    if rec["scoring"] is not False:
        _err("NF-RSO-003", "scoring 必须为 false（只摆事实不评分）", path="$.scoring")
    if rec["ranking"] is not False:
        _err("NF-RSO-003", "ranking 必须为 false（没有排名）", path="$.ranking")
    checks["scoring_false"] = True
    checks["ranking_false"] = True
    alts = rec["alternatives"]
    if len(alts) < 2:
        _err("NF-RSO-003", "alternatives 少于 2 个（tamper）", path="$.alternatives")
    if len({a["id"] for a in alts}) != len(alts):
        _err("NF-RSO-003", "alternatives 的 alt id 不唯一（tamper）", path="$.alternatives")
    if len({a["run"]["path"] for a in alts}) != len(alts):
        _err("NF-RSO-003", "alternatives 重复使用同一 run（tamper）", path="$.alternatives")
    if rec["id"] != _standoff_id(rec["order_id"], rec["base_inputs_digest"], alts):
        _err("NF-RSO-003", "standoff id 与 order/base_inputs/alternatives 的确定性派生不符（tamper）", path="$.id")
    checks["id"] = True

    infos: list[dict] = []
    for idx, alt in enumerate(alts):
        base_path = "$.alternatives[%d]" % idx
        run_rel = alt["run"]["path"]
        run_dir = _check_rel(root, run_rel, RUN_ROOTS, "run")
        if not run_dir.is_dir():
            _err("NF-RSO-004", "来源 run 目录已不存在（stale）：%s" % run_rel, path=base_path + ".run.path")
        bundle_now, _ = _bundle_for(run_dir)
        if bundle_now != alt["run"]["digest"]:
            _err("NF-RSO-004", "来源 run 已变化（stale）：记录 digest=%s 当前=%s（%s）；请重新 create" % (alt["run"]["digest"], bundle_now, run_rel), path=base_path + ".run.digest")
        info = _load_run(root, run_rel)
        if info["run_id"] != alt["run"]["id"]:
            _err("NF-RSO-003", "run.json.run_id 与记录不符（tamper）：%s" % run_rel, path=base_path + ".run.id")
        if info["schema"] != alt["run"]["schema"]:
            _err("NF-RSO-003", "run.json.schema 与记录不符（tamper）：%s" % run_rel, path=base_path + ".run.schema")
        checks["run_sources"] = True

        rpath = alt["recipe"]["path"]
        recipe_p = _source_file(root, rpath, ("recipes",), "NF-RSO-004", "recipe")
        rdoc = _read_json_file(recipe_p, missing_code="NF-RSO-004", bad_code="NF-RSO-003", what="recipe")
        _recipe_schema_check(rdoc, "NF-RSO-003")
        try:
            rdg = digest(rdoc)
        except CanonicalError as exc:
            _err("NF-RSO-003", "recipe 不可 canonical：%s（%s）" % (rpath, exc), path=base_path + ".recipe")
        if rdoc.get("id") != alt["recipe"]["id"] or rdoc.get("version") != alt["recipe"]["version"]:
            _err("NF-RSO-003", "recipe 文件 id/version 与记录不符（tamper）：%s" % rpath, path=base_path + ".recipe")
        if rdg != alt["recipe"]["digest"]:
            _err("NF-RSO-004", "来源 recipe 已变化（stale）：记录 digest=%s 当前=%s（%s）；请重新 create" % (alt["recipe"]["digest"], rdg, rpath), path=base_path + ".recipe.digest")
        checks["recipe_sources"] = True
        shas = dict(info["shas"])
        shas[rpath] = sha256_hex(recipe_p.read_bytes())

        info.update({
            "id": alt["id"],
            "label": alt["label"],
            "recipe": copy.deepcopy(alt["recipe"]),
            "recipe_rel": rpath,
            "recipe_doc": rdoc,
            "shas": shas,
        })
        proj = _alt_projection(info)
        if not _canon_eq(proj, alt):
            where = _first_diff(proj, alt, base_path) or base_path
            _err("NF-RSO-003", "alternative %s 与当前来源重算不符（tamper）：%s" % (alt["id"], where), path=where)
        if info["order_id"] != rec["order_id"]:
            _err("NF-RSO-003", "alternative %s 的 order_id 与记录不符（tamper）" % alt["id"], path=base_path + ".run")
        if info["inputs_digest"] != rec["base_inputs_digest"]:
            _err("NF-RSO-003", "alternative %s 的 inputs_digest 与 base_inputs_digest 不符（tamper）" % alt["id"], path=base_path + ".inputs_digest")
        checks["steps"] = True
        checks["outputs_digest"] = True
        infos.append(info)

    if len({i["order_id"] for i in infos}) != 1:
        _err("NF-RSO-003", "alternatives 不是同一订单（tamper）", path="$.order_id")
    if len({i["inputs_digest"] for i in infos}) != 1:
        _err("NF-RSO-003", "alternatives 的 base inputs 不一致（tamper）", path="$.base_inputs_digest")

    expected_cmp = _build_comparison(root, infos)
    if not _canon_eq(expected_cmp, rec["comparison"]):
        where = _first_diff(expected_cmp, rec["comparison"], "$.comparison") or "$.comparison"
        _err("NF-RSO-003", "comparison 与当前来源重算不符（tamper）：%s" % where, path=where)
    checks["comparison"] = True

    for ri, row in enumerate(rec["comparison"]["rows"]):
        for sj, ref in enumerate(row["source_refs"]):
            try:
                resolve_source_ref(root, ref)
            except AppError as exc:
                _err(exc.code, "source_ref 不能解析（%s）：rows[%d] %s / %s" % (exc.message, ri, row["path"], ref.get("alt")), path="$.comparison.rows[%d].source_refs[%d]" % (ri, sj))
    checks["source_refs"] = True

    _verify_selection(rec)
    checks["selection_history"] = True
    return checks


# --------------------------------------------------------------------------- create / verify / show / compare / list / select

def _counts(rec: dict) -> dict:
    c = rec["comparison"]
    return {"row_count": c["row_count"], "equal_count": c["equal_count"], "different_count": c["different_count"], "unresolved_count": c["unresolved_count"]}


def _create_result(rec: dict, *, already: bool, written: bool, changed: bool) -> dict:
    return {
        "schema": CREATE_SCHEMA,
        "already": already,
        "written": written,
        "changed": changed,
        "id": rec["id"],
        "standoff_digest": rec["standoff_digest"],
        "path": "%s/%s.json" % (STANDOFFS_DIR, rec["id"]),
        "order_id": rec["order_id"],
        "base_inputs_digest": rec["base_inputs_digest"],
        "alternative_count": len(rec["alternatives"]),
        "alternative_ids": [a["id"] for a in rec["alternatives"]],
        "columns": list(rec["comparison"]["columns"]),
        "row_count": rec["comparison"]["row_count"],
        "equal_count": rec["comparison"]["equal_count"],
        "different_count": rec["comparison"]["different_count"],
        "unresolved_count": rec["comparison"]["unresolved_count"],
        "scoring": False,
        "ranking": False,
        "selection_status": "selected" if rec["selection"] else "unselected",
        "selected_alt_id": rec["selection"]["alt_id"] if rec["selection"] else None,
        "history_count": len(rec["history"]),
        "standoff": copy.deepcopy(rec),
    }


@_cached_op
def create_standoff(root: Path, draft: Any, *, by: Any = None, at: Any = None) -> dict:
    root = _resolve_root(root)
    principal = _normalize_human(by, what="by")
    at_text = _at_at(at)
    if not isinstance(draft, dict):
        _err("NF-RSO-001", "draft 顶层必须是 JSON 对象 {order_id?, alternatives:[...]}", path="$")
    extra_top = set(draft) - {"order_id", "alternatives"}
    if extra_top:
        _err("NF-RSO-001", "draft 含未知字段：%s（只允许 order_id/alternatives）" % sorted(extra_top), path="$")
    raw_alts = draft.get("alternatives")
    if not isinstance(raw_alts, list):
        _err("NF-RSO-002", "draft.alternatives 必须是数组（>=2 个备选）", path="$.alternatives")
    if len(raw_alts) < 2:
        _err("NF-RSO-002", "多做法对照至少需要 2 个备选（实际 %d）" % len(raw_alts), path="$.alternatives")
    if len(raw_alts) > MAX_ALTS:
        _err("NF-RSO-002", "备选数量超过上限 %d" % MAX_ALTS, path="$.alternatives")
    order_raw = draft.get("order_id")
    if order_raw is not None and (not isinstance(order_raw, str) or not order_raw.strip() or len(order_raw) > 120):
        _err("NF-RSO-001", "draft.order_id 必须是非空字符串（<=120）", path="$.order_id")
    parsed: list[tuple[str, str, Any, Any]] = []
    seen_ids: set[str] = set()
    seen_runs: set[str] = set()
    for i, item in enumerate(raw_alts):
        p = "$.alternatives[%d]" % i
        if not isinstance(item, dict):
            _err("NF-RSO-001", "%s 必须是对象 {id,label,run,recipe}" % p, path=p)
        ex = set(item) - {"id", "label", "run", "recipe"}
        if ex:
            _err("NF-RSO-001", "%s 含未知字段：%s（只允许 id/label/run/recipe）" % (p, sorted(ex)), path=p)
        aid = item.get("id")
        if not isinstance(aid, str) or not ALT_ID_RE.fullmatch(aid):
            _err("NF-RSO-001", "%s.id 非法：%r（须小写字母开头 [a-z0-9_-]{0,31}，如 alt_a）" % (p, aid), path=p + ".id")
        if aid in seen_ids:
            _err("NF-RSO-002", "备选 id 重复：%r（每个 alternative 必须唯一）" % aid, path=p + ".id")
        seen_ids.add(aid)
        label = item.get("label")
        if not isinstance(label, str) or not label.strip() or len(label.strip()) > MAX_LABEL:
            _err("NF-RSO-001", "%s.label 必须是非空字符串（<=%d）" % (p, MAX_LABEL), path=p + ".label")
        if item.get("run") in (None, "") or not isinstance(item.get("run"), (str, dict)):
            _err("NF-RSO-002", "%s 缺 run 来源（run_id 或 runs/... 路径）" % p, path=p + ".run")
        if item.get("recipe") in (None, "") or not isinstance(item.get("recipe"), (str, dict)):
            _err("NF-RSO-002", "%s 缺 recipe 来源（id@version、id、recipes/...json 或 {id,version}）" % p, path=p + ".recipe")
        parsed.append((aid, label.strip(), item.get("run"), item.get("recipe")))

    infos: list[dict] = []
    for aid, label, run_raw, recipe_raw in parsed:
        info = _collect_alt_source(root, aid, label, run_raw, recipe_raw)
        rp = info["rel"]
        if rp in seen_runs:
            _err("NF-RSO-002", "同一个 run 被重复作为备选：%s（重复 alt 拒绝；每个备选须是不同 run）" % rp, path="$.alternatives")
        seen_runs.add(rp)
        infos.append(info)

    orders = [i["order_id"] for i in infos]
    if len(set(orders)) != 1:
        _err("NF-RSO-002", "备选来自不同订单：%s（多做法对照须同一订单）" % orders, path="$.order_id")
    if order_raw is not None and orders[0] != order_raw.strip():
        _err("NF-RSO-002", "draft.order_id=%r 与备选 run 的 order_id=%r 不一致" % (order_raw, orders[0]), path="$.order_id")
    order_id = orders[0]
    base = infos[0]["inputs_digest"]
    if any(i["inputs_digest"] != base for i in infos[1:]):
        _err("NF-RSO-002", "备选的 base inputs 不一致（digest：%s）；同一对照基线的输入必须相同" % ", ".join("%s=%s" % (i["id"], i["inputs_digest"][:12]) for i in infos), path="$.base_inputs_digest")

    alts = [copy.deepcopy(i["alt"]) for i in infos]
    comparison = _build_comparison(root, infos)
    rec: dict[str, Any] = {
        "schema": STANDOFF_SCHEMA,
        "id": _standoff_id(order_id, base, alts),
        "order_id": order_id,
        "base_inputs_digest": base,
        "alternatives": alts,
        "comparison": comparison,
        "selection": None,
        "history": [],
        "scoring": False,
        "ranking": False,
        "by": principal,
        "at": at_text,
    }
    rec["standoff_digest"] = digest(rec)
    _schema_check("standoff", rec, "standoff 记录")
    _verify_core(root, rec)

    path = _store_path(root, rec["id"])
    rel = "%s/%s.json" % (STANDOFFS_DIR, rec["id"])
    if path.is_file():
        existing = _load_record_file(path, rec["id"])
        same = all(_canon_eq(existing[k], rec[k]) for k in ("order_id", "base_inputs_digest", "alternatives", "comparison", "scoring", "ranking"))
        if not same:
            _err("NF-RSO-007", "standoff id 已存在但内容不同：%s；拒绝覆盖（零写）" % rec["id"], path="$.id")
        _verify_core(root, existing)
        return _create_result(existing, already=True, written=False, changed=False)

    write_bytes_atomic(path, canonical_bytes(rec))
    try:
        back = _load_record_file(path, rec["id"])
    except AppError:
        raise
    if not _canon_eq(back, rec):
        _err("NF-RSO-003", "create 写入后读回自检不符：%s" % rel, path=rel)
    return _create_result(back, already=False, written=True, changed=True)


def _verify_result(rec: dict, checks: dict) -> dict:
    res: dict[str, Any] = {
        "schema": VERIFY_SCHEMA,
        "id": rec["id"],
        "verified": True,
        "issues": [],
        "checks": checks,
        "standoff_digest": rec["standoff_digest"],
        "order_id": rec["order_id"],
        "base_inputs_digest": rec["base_inputs_digest"],
        "alternative_count": len(rec["alternatives"]),
        "comparison_record_digest": digest(rec["comparison"]),
        "selection_digest": rec["selection"]["selection_digest"] if rec["selection"] else None,
        "history_count": len(rec["history"]),
    }
    res["verify_digest"] = digest(res)
    _schema_check("verify", res, "verify 结果")
    return res


@_cached_op
def verify_standoff(root: Path, standoff_id: Any) -> dict:
    root = _resolve_root(root)
    rec = _load_record(root, standoff_id)
    checks = _verify_core(root, rec)
    return _verify_result(rec, checks)


def _compare_view(rec: dict) -> dict:
    c = rec["comparison"]
    sel = rec["selection"]
    res: dict[str, Any] = {
        "schema": COMPARE_SCHEMA,
        "id": rec["id"],
        "order_id": rec["order_id"],
        "standoff_digest": rec["standoff_digest"],
        "columns": copy.deepcopy(c["columns"]),
        "rows": copy.deepcopy(c["rows"]),
        "row_count": c["row_count"],
        "equal_count": c["equal_count"],
        "different_count": c["different_count"],
        "unresolved_count": c["unresolved_count"],
        "scoring": False,
        "ranking": False,
        "selection_status": "selected" if sel else "unselected",
        "selected_alt_id": sel["alt_id"] if sel else None,
        "selection": copy.deepcopy(sel),
    }
    res["comparison_digest"] = digest(res)
    _schema_check("compare", res, "compare 视图")
    return res


@_cached_op
def compare_standoff(root: Path, standoff_id: Any) -> dict:
    root = _resolve_root(root)
    rec = _load_record(root, standoff_id)
    _verify_core(root, rec)
    return _compare_view(rec)


@_cached_op
def show_standoff(root: Path, standoff_id: Any) -> dict:
    root = _resolve_root(root)
    rec = _load_record(root, standoff_id)
    checks = _verify_core(root, rec)
    res: dict[str, Any] = {
        "schema": SHOW_SCHEMA,
        "id": rec["id"],
        "standoff_digest": rec["standoff_digest"],
        "standoff": copy.deepcopy(rec),
        "verify": _verify_result(rec, checks),
    }
    res["show_digest"] = digest(res)
    _schema_check("show", res, "show 结果")
    return res


@_cached_op
def list_standoffs(root: Path) -> dict:
    rootp = _resolve_root(root)
    base = rootp / STANDOFFS_DIR
    records: list[dict] = []
    invalid: list[dict] = []
    if base.is_dir():
        for path in sorted(base.glob("*.json"), key=lambda p: p.name):
            rel = "%s/%s" % (STANDOFFS_DIR, path.name)
            try:
                if path.is_symlink():
                    _err("NF-RSO-008", "store 文件是 symlink：%s" % rel)
                rec = _load_record_file(path, None)
                if path.stem != rec["id"]:
                    _err("NF-RSO-003", "文件名 %s 与 standoff.id %s 不一致" % (path.name, rec["id"]))
                _verify_core(rootp, rec)
            except AppError as exc:
                invalid.append({"path": rel, "code": exc.code, "reason": exc.message or ""})
                continue
            except (OSError, JsonParseError) as exc:
                invalid.append({"path": rel, "code": "NF-RSO-003", "reason": "坏 JSON/不可读：%s" % exc})
                continue
            sel = rec["selection"]
            records.append({
                "id": rec["id"],
                "path": rel,
                "order_id": rec["order_id"],
                "standoff_digest": rec["standoff_digest"],
                "alternative_count": len(rec["alternatives"]),
                "columns": list(rec["comparison"]["columns"]),
                "row_count": rec["comparison"]["row_count"],
                "different_count": rec["comparison"]["different_count"],
                "selection_status": "selected" if sel else "unselected",
                "selected_alt_id": sel["alt_id"] if sel else None,
                "history_count": len(rec["history"]),
                "by": copy.deepcopy(rec["by"]),
                "at": rec["at"],
            })
    res: dict[str, Any] = {
        "schema": LIST_SCHEMA,
        "root": str(rootp),
        "count": len(records),
        "invalid_count": len(invalid),
        "records": records,
        "invalid": invalid,
    }
    res["list_digest"] = digest(res)
    _schema_check("list", res, "list 结果")
    return res


def _select_result(rec: dict, *, already: bool, written: bool, changed: bool) -> dict:
    cur = rec["selection"]
    return {
        "schema": SELECT_SCHEMA,
        "written": written,
        "changed": changed,
        "already": already,
        "id": rec["id"],
        "standoff_digest": rec["standoff_digest"],
        "alt_id": cur["alt_id"],
        "alt_digest": cur["alt_digest"],
        "previous": cur["previous"],
        "selection": copy.deepcopy(cur),
        "history_count": len(rec["history"]),
        "alternative_count": len(rec["alternatives"]),
        "other_alternatives_count": len(rec["alternatives"]) - 1,
        "selection_status": "selected",
        "path": "%s/%s.json" % (STANDOFFS_DIR, rec["id"]),
        "standoff": copy.deepcopy(rec),
    }


@_cached_op
def select_standoff(root: Path, standoff_id: Any, alt_id: Any, *, confirm: Any = False, reason: Any = None, by: Any = None, at: Any = None) -> dict:
    root = _resolve_root(root)
    # 1) human gate first: missing confirm/reason/by -> exit 1, zero write
    if confirm is not True:
        _err("NF-RSO-006", "recipe-standoff select 必须显式 --confirm；未写任何文件（selection 零变更）", path="$.confirm")
    if not isinstance(reason, str) or not reason.strip() or len(reason.strip()) > MAX_REASON:
        _err("NF-RSO-006", "recipe-standoff select 必须给非空 --reason（<=%d）；未写任何文件" % MAX_REASON, path="$.reason")
    principal = _normalize_human(by, what="by")
    at_text = _at_at(at)
    if not isinstance(alt_id, str) or not alt_id.strip():
        _err("NF-RSO-001", "--alt 必须给出备选 id（如 alt_a）", path="$.alt_id")
    alt_id = alt_id.strip()
    rec = _load_record(root, standoff_id)
    _verify_core(root, rec)
    alts = rec["alternatives"]
    alt = next((a for a in alts if a["id"] == alt_id), None)
    if alt is None:
        _err("NF-RSO-005", "alternative %r 不存在于 standoff %s（可选：%s）；零写" % (alt_id, rec["id"], ", ".join(a["id"] for a in alts)), path="$.alt_id")
    current = rec["selection"]
    if isinstance(current, dict) and current.get("alt_id") == alt_id:
        return _select_result(rec, already=True, written=False, changed=False)
    record: dict[str, Any] = {
        "alt_id": alt_id,
        "alt_digest": digest(alt),
        "by": principal,
        "at": at_text,
        "reason": reason.strip(),
        "previous": current.get("selection_digest") if isinstance(current, dict) else None,
    }
    record["selection_digest"] = digest(record)
    new_doc = copy.deepcopy(rec)
    new_doc["history"] = copy.deepcopy(rec["history"]) + [record]
    new_doc["selection"] = record
    new_doc["standoff_digest"] = digest({k: v for k, v in new_doc.items() if k != "standoff_digest"})
    _schema_check("standoff", new_doc, "standoff 记录")
    _verify_core(root, new_doc)
    target = _store_path(root, rec["id"])
    write_bytes_atomic(target, canonical_bytes(new_doc))
    back = _load_record_file(target, rec["id"])
    if not _canon_eq(back, new_doc):
        _err("NF-RSO-003", "select 写入后读回自检不符：%s" % rec["id"])
    return _select_result(new_doc, already=False, written=True, changed=True)


__all__ = [
    "STANDOFF_SCHEMA", "VERIFY_SCHEMA", "SHOW_SCHEMA", "LIST_SCHEMA", "COMPARE_SCHEMA", "SELECT_SCHEMA", "CREATE_SCHEMA",
    "STANDOFFS_DIR", "SCHEMA_FILES", "create_standoff", "verify_standoff", "show_standoff", "compare_standoff",
    "list_standoffs", "select_standoff", "resolve_source_ref", "schema_errors",
]
