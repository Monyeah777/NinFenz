"""V7-12 做法变体（nf-recipe-variant/1）纯 Python 引擎。

真实仓库事实：nf-recipe/1 的字段是 id/version/title/form/refs/output_presets/parameter_schema/
overrides/derived_from/...（见 app/schema/nf-recipe.schema.json）；recipe store 是 <root>/recipes/*.json。
变体只存 base{recipe_id,version,digest} + overrides{RFC6901 JSON Pointer -> 值} + history，不复制基础做法全文。
effective 把 overrides 套到 pinned base 上派生有效做法（只读视图，可复算 digest），不写回 base recipe。
impact 对照 store 最新版本，列出基础改动路径与 overrides 重叠冲突；decide 必须 --confirm --reason --by 且
逐冲突选择 keep_variant|take_base（或 keep_pin），未解决冲突零写拒绝；revert 清空 overrides 回落基础。
基础 recipe 与其它变体永不被本模块修改（只有 create/decide/revert 写 <root>/recipe-variants/<id>.json）。
纯 Python CLI，不新增 Rust op / MCP / Studio（如实，见方案 §10）。
"""
from __future__ import annotations

import copy
import datetime
import re
import secrets
from pathlib import Path
from typing import Any

from .canonical import CanonicalError, JsonParseError, digest, loads_strict
from .errors import AppError
from .io_utils import read_json, write_json_atomic
from .paths import schema_dir

SCHEMA = "nf-recipe-variant/1"
EFFECTIVE_SCHEMA = "nf-recipe-variant-effective/1"
IMPACT_SCHEMA = "nf-recipe-variant-impact/1"
DECISION_SCHEMA = "nf-recipe-variant-decision/1"
VERIFY_SCHEMA = "nf-recipe-variant-verify/1"
VALIDATION_SCHEMA = "nf-recipe-variant-validation/1"
RECIPE_SCHEMA = "nf-recipe/1"

ID_RE = re.compile(r"^rv_[a-z0-9][a-z0-9-]{1,62}$")
DECISION_ID_RE = re.compile(r"^dec_[0-9a-f]{12}$")
HEX64_RE = re.compile(r"^[0-9a-f]{64}$")
VER_RE = re.compile(r"^(0|[1-9][0-9]*)\.([0-9]+)\.([0-9]+)$")
POINTER_RE = re.compile(r"^(/(?:[^/~]|~[01])+)+$")
IMMUTABLE_TOKENS = ("schema", "id", "version")
CHOICE_VALUES = ("keep_variant", "take_base")
MAX_POINTER_LEN = 1024
MAX_NAME_LEN = 200
MAX_NOTES_LEN = 4000
MAX_REASON_LEN = 2000
MAX_ACTOR_LEN = 128

VALID_CODES = tuple(f"NF-RV-{i:03d}" for i in range(1, 11))


def now_iso() -> str:
    return datetime.datetime.now().astimezone().isoformat(timespec="seconds")


# --------------------------------------------------------------------------- paths/helpers

def variant_schema_path() -> Path:
    return schema_dir() / "recipe-variant" / "nf-recipe-variant.schema.json"


def effective_schema_path() -> Path:
    return schema_dir() / "recipe-variant" / "nf-recipe-variant-effective.schema.json"


def impact_schema_path() -> Path:
    return schema_dir() / "recipe-variant" / "nf-recipe-variant-impact.schema.json"


def decision_schema_path() -> Path:
    return schema_dir() / "recipe-variant" / "nf-recipe-variant-decision.schema.json"


def verify_schema_path() -> Path:
    return schema_dir() / "recipe-variant" / "nf-recipe-variant-verify.schema.json"


def validation_schema_path() -> Path:
    return schema_dir() / "recipe-variant" / "nf-recipe-variant-validation.schema.json"


def recipe_schema_path() -> Path:
    return schema_dir() / "nf-recipe.schema.json"


def variants_dir(root: Path) -> Path:
    return Path(root) / "recipe-variants"


def _issue(code: str, path: str, reason: str, fix: str) -> dict:
    return {"code": code, "path": path, "reason": reason, "fix": fix}


def _ver_tuple(version: str) -> tuple[int, int, int]:
    m = VER_RE.fullmatch(version) if isinstance(version, str) else None
    if not m:
        return (0, 0, 0)
    return (int(m.group(1)), int(m.group(2)), int(m.group(3)))


def variant_digest(doc: dict) -> str:
    """sha256(canonical(variant 去掉 variant_digest))。"""
    return digest({k: v for k, v in doc.items() if k != "variant_digest"})


def _safe_variant_digest(doc: Any) -> str | None:
    if not isinstance(doc, dict):
        return None
    try:
        return variant_digest(doc)
    except (CanonicalError, TypeError, ValueError):
        return None


def _json_path(error) -> str:
    path = "$"
    for p in error.absolute_path:
        if isinstance(p, int):
            path += f"[{p}]"
        else:
            path += f".{p}"
    if error.validator == "required":
        m = re.search(r"'([^']+)' is a required property", error.message)
        if m:
            path += "." + m.group(1)
    elif error.validator == "additionalProperties":
        m = re.search(r"\('([^']+)' was unexpected\)", error.message)
        if m:
            path += "." + m.group(1)
    return path


def _load_schema(path: Path, label: str) -> dict:
    return loads_strict(Path(path).read_bytes())


def _structural_issues(doc: Any) -> list[dict]:
    """用闭合 JSON Schema 做结构预检；返回 NF-RV-001 issues。"""
    try:
        from jsonschema import Draft202012Validator
    except ImportError:  # pragma: no cover
        return []
    try:
        schema = _load_schema(variant_schema_path(), "variant")
        validator = Draft202012Validator(schema)
    except (OSError, ValueError) as exc:  # pragma: no cover
        return [_issue("NF-RV-001", "$", f"variant schema 不可读: {exc}", "检查安装目录 app/schema/recipe-variant/")]
    errs = sorted(validator.iter_errors(doc), key=lambda e: (list(map(str, e.absolute_path)), e.message))
    out = []
    for e in errs:
        out.append(_issue("NF-RV-001", _json_path(e), f"schema 不合法: {e.message}",
                          "按 app/schema/recipe-variant/nf-recipe-variant.schema.json 修复该 path"))
    return out


def _recipe_validator():
    from jsonschema import Draft202012Validator
    return Draft202012Validator(_load_schema(recipe_schema_path(), "recipe"))


def _load_store(root: Path) -> dict:
    """扫 <root>/recipes/*.json（与 recipe_card/recipe-composition 同源真实 recipe store）。"""
    from .recipe_composition import _load_recipe_store
    return _load_recipe_store(Path(root))


def _raise_first(issues: list[dict], prefix: str, *, result: Any = None) -> None:
    first = issues[0]
    raise AppError(first["code"],
                   message=f"{prefix}：{first['reason']}（共 {len(issues)} 条，按 issues path 修复）",
                   fix=first["fix"], path=first["path"], result=result)


def _raise_priority(issues: list[dict], prefix: str, *, result: Any = None) -> None:
    """多个 issue 时按安全优先级挑首个抛错：digest(003) > base(004) > schema(001) > history(010) > override(002)。"""
    chosen = None
    for code in ("NF-RV-003", "NF-RV-004", "NF-RV-001", "NF-RV-010", "NF-RV-002"):
        chosen = next((i for i in issues if i["code"] == code), None)
        if chosen is not None:
            break
    if chosen is None:
        chosen = issues[0]
    raise AppError(chosen["code"],
                   message=f"{prefix}：{chosen['reason']}（共 {len(issues)} 条）",
                   fix=chosen["fix"], path=chosen["path"], result=result)


# --------------------------------------------------------------------------- JSON pointer / overrides

def _assign_type_name(v: Any) -> str:
    if v is None:
        return "null"
    if isinstance(v, bool):
        return "boolean"
    if isinstance(v, int):
        return "integer"
    if isinstance(v, float):
        return "number"
    if isinstance(v, str):
        return "string"
    if isinstance(v, list):
        return "array"
    if isinstance(v, dict):
        return "object"
    return type(v).__name__


def _unescape_token(tok: str) -> str:
    return tok.replace("~1", "/").replace("~0", "~")


def _escape_token(tok: str) -> str:
    return str(tok).replace("~", "~0").replace("/", "~1")


def pointer_tokens(pointer: str) -> list[str]:
    if not isinstance(pointer, str) or not POINTER_RE.fullmatch(pointer) or len(pointer) > MAX_POINTER_LEN:
        raise ValueError(f"不是合法的 JSON Pointer（必须 / 开头、每段非空、~ 只能作为 ~0/~1）: {pointer!r}")
    return [_unescape_token(seg) for seg in pointer[1:].split("/")]


def _list_index(token: str) -> int | None:
    if token == "0":
        return 0
    if token.isdigit() and not token.startswith("0"):
        return int(token)
    return None


def _resolve_location(cur: Any, token: str) -> tuple[bool, Any, Any, Any]:
    """返回 (ok, parent, key, value)；parent[key] 即当前值。"""
    if isinstance(cur, dict):
        if token in cur:
            return True, cur, token, cur[token]
        return False, None, None, None
    if isinstance(cur, list):
        idx = _list_index(token)
        if idx is not None and idx < len(cur):
            return True, cur, idx, cur[idx]
        return False, None, None, None
    return False, None, None, None


def apply_overrides(base_doc: dict, overrides: dict) -> tuple[dict, list[dict], list[dict]]:
    """把 overrides（RFC6901 pointer -> 整值替换）套到 base recipe 深拷贝上。

    规则（按真实 nf-recipe/1 shape）：
    - 每个 pointer 必须解析到 base 已存在的位置（不新增未知字段、不追加数组项、不删字段）；
    - override 值 JSON 类型必须与 base 该位置的值类型完全一致（bool 与 int 不混）；
    - 不可覆盖 base 身份字段 /schema、/id、/version（变体继承基础 id/version，不造新 recipe id）；
    - 套用后必须仍满足 nf-recipe/1 闭合 schema（由 _validate_effective_recipe 另查，由调用方合并）。
    返回 (effective_doc, applied[{path,old,new}], issues[NF-RV-002])。
    """
    eff = copy.deepcopy(base_doc)
    applied: list[dict] = []
    issues: list[dict] = []
    if not isinstance(overrides, dict):
        return eff, applied, [_issue("NF-RV-002", "$.overrides", "overrides 必须是 JSON 对象（pointer -> 值）",
                                     "按 nf-recipe-variant/1 给出 overrides 对象")]
    for path in sorted(overrides):
        value = overrides[path]
        ipath = f'$.overrides["{path}"]'
        try:
            tokens = pointer_tokens(path)
        except ValueError as exc:
            issues.append(_issue("NF-RV-001", ipath, str(exc),
                                 "使用 RFC6901 JSON Pointer，如 /title、/parameter_schema/properties/tone/default；~ 写作 ~0，/ 写作 ~1"))
            continue
        if tokens[0] in IMMUTABLE_TOKENS:
            issues.append(_issue("NF-RV-002", ipath,
                                 f"不允许覆盖 base recipe 身份字段 '{tokens[0]}'（{path}）：变体继承 base 的 schema/id/version，只覆盖其余字段",
                                 "删除该 override；要换做法版本请发布新 base 或新建变体指向新 base"))
            continue
        cur: Any = eff
        parent: Any = None
        key: Any = None
        missing_at: str | None = None
        walked: list[str] = []
        for tok in tokens:
            ok, parent, key, cur = _resolve_location(cur, tok)
            if not ok:
                missing_at = "/" + "/".join(_escape_token(t) for t in walked + [tok])
                break
            walked.append(tok)
        if missing_at is not None:
            issues.append(_issue("NF-RV-002", ipath,
                                 f"override 路径不存在于 base recipe: {path}（在 {missing_at} 处缺失）；未知路径一律拒绝",
                                 "核对真实 base recipe 的字段路径（nf-recipe/1: /title /form /refs/... /output_presets /parameter_schema/...）；只覆盖 base 已存在的位置"))
            continue
        old = cur
        ot, nt = _assign_type_name(old), _assign_type_name(value)
        if ot != nt:
            issues.append(_issue("NF-RV-002", ipath,
                                 f"override 值类型不符: {path} 在 base 中是 {ot}，override 给的是 {nt}",
                                 f"给同类型值（{ot}）；整对象/整数组可整体替换，但不允许类型漂移"))
            continue
        try:
            digest(value)
        except (CanonicalError, TypeError, ValueError) as exc:
            issues.append(_issue("NF-RV-002", ipath,
                                 f"override 值不可 canonical: {exc}（禁浮点/非字符串键/超深）",
                                 "只使用整数/字符串/布尔/null/对象/数组；删掉浮点数后重试"))
            continue
        parent[key] = copy.deepcopy(value)
        applied.append({"path": path, "old": copy.deepcopy(old), "new": copy.deepcopy(value)})
    return eff, applied, issues


def _validate_effective_recipe(eff: Any) -> list[dict]:
    """套用 overrides 后必须仍是合法 nf-recipe/1；返回 NF-RV-002 issues。"""
    try:
        validator = _recipe_validator()
    except Exception as exc:  # pragma: no cover
        return [_issue("NF-RV-002", "$.overrides", f"nf-recipe/1 schema 不可读: {exc}", "检查安装目录 app/schema/nf-recipe.schema.json")]
    issues: list[dict] = []
    errs = sorted(validator.iter_errors(eff), key=lambda e: (list(map(str, e.absolute_path)), e.message))
    for e in errs:
        jp = _json_path(e)
        issues.append(_issue("NF-RV-002", "$.overrides->effective" + jp[1:],
                             f"套用 overrides 后 effective recipe 不满足 nf-recipe/1：{e.message}（effective 路径 {jp}）",
                             "按 nf-recipe/1 修正该 override 值（如合法 form 枚举、非空 title/output_presets、合法 refs digest）"))
    return issues


# --------------------------------------------------------------------------- base resolution

def _resolve_pinned(store: dict, base: dict) -> tuple[dict | None, list[dict]]:
    """校验钉住的 base 在真实 recipe store 中存在、可用且 canonical digest 与 pin 一致。"""
    rid, ver, pin = base["recipe_id"], base["version"], base["digest"]
    bucket = store["index"].get(rid)
    if bucket is None:
        return None, [_issue("NF-RV-004", "$.base.recipe_id",
                             f"钉住的 base recipe '{rid}' 不在 recipe store（检查了 {store['files']} 个 *.json；<root>/recipes）",
                             "恢复该 base recipe 文件，或新建变体指向 store 真实存在的 recipe；不要手改 pin 吞掉缺失")]
    if ver not in bucket:
        if (rid, ver) in store["invalid"]:
            probs = store["invalid"].get((rid, ver), [])
            detail = f"{probs[0]['path']} {probs[0]['reason']}" if probs else "store 文件不满足 nf-recipe/1"
            return None, [_issue("NF-RV-004", "$.base.version",
                                 f"钉住的 base '{rid}'@'{ver}' 在 store 中存在但不可用: {detail}",
                                 "按 nf-recipe/1 修复该 base recipe 文件（真实 recipe store）后重试")]
        versions = ", ".join(sorted(bucket.keys(), key=_ver_tuple)) or "无"
        return None, [_issue("NF-RV-004", "$.base.version",
                             f"钉住的 base recipe '{rid}' 没有 version '{ver}'（store 已有版本: {versions}）",
                             "恢复被钉住的旧版本文件（基础旧版本应保留可查）；或显式改版/新建变体指向存在的版本")]
    entry = bucket[ver]
    if entry.get("conflict"):
        return None, [_issue("NF-RV-004", "$.base.version",
                             f"recipe store 中 '{rid}'@'{ver}' 有多个内容不同的文件: {', '.join(entry.get('conflict', []))}",
                             "保证 store 里同一 id+version 唯一（移除冲突副本或给它新版本号）")]
    if entry["digest"] != pin:
        return None, [_issue("NF-RV-004", "$.base.digest",
                             f"钉住 base digest {pin} 与 store 文件 {entry['path']} 的 canonical digest {entry['digest']} 不符（base 被改或 pin 错）",
                             "先审查该 base recipe 文件是否被意外修改；恢复原内容，或发布新版本后显式 decide adopt；不要静默吞掉 pin 不符")]
    return entry, []


def _latest_entry(store: dict, recipe_id: str) -> dict:
    bucket = store["index"][recipe_id]
    latest_v = max(bucket.keys(), key=_ver_tuple)
    return bucket[latest_v]


# --------------------------------------------------------------------------- history integrity (NF-RV-010)

def _history_issues(doc: dict) -> list[dict]:
    issues: list[dict] = []
    hist = doc["history"]
    cur_paths = sorted(doc["overrides"].keys())
    prev: dict | None = None
    for i, e in enumerate(hist):
        p = f"$.history[{i}]"
        if e["seq"] != i + 1:
            issues.append(_issue("NF-RV-010", p + ".seq",
                                 f"history seq 不连续：index {i} 的 seq={e['seq']}，应为 {i + 1}（append-only 顺序不可重排/删除）",
                                 "不要手改 history；从可信备份恢复，或新建变体"))
        if i == 0:
            if e["action"] != "created":
                issues.append(_issue("NF-RV-010", p + ".action",
                                     f"history[0] 必须是 'created'，实际 {e['action']!r}",
                                     "history 是 append-only：首条必须记录初始创建"))
            if e["base_before"] is not None:
                issues.append(_issue("NF-RV-010", p + ".base_before", "history[0].base_before 必须为 null（创建前无 base）", "恢复 history；不要手改已有变体"))
            if e["variant_digest_before"] is not None:
                issues.append(_issue("NF-RV-010", p + ".variant_digest_before", "history[0].variant_digest_before 必须为 null", "恢复 history；不要手改已有变体"))
        else:
            assert prev is not None
            if e["action"] == "created":
                issues.append(_issue("NF-RV-010", p + ".action", "只有 history[0] 可以是 'created'（append-only 动作只允许 adopted/kept_pin/reverted）",
                                     "不要手改 history；新动作只能追加"))
            if e["base_before"] != prev["base_after"]:
                issues.append(_issue("NF-RV-010", p + ".base_before",
                                     f"history 链接断裂：base_before {e['base_before']} != 上一条 base_after {prev['base_after']}",
                                     "不要手改 history；从可信备份恢复"))
            if e["overrides_before"] != prev["overrides_after"]:
                issues.append(_issue("NF-RV-010", p + ".overrides_before",
                                     f"history 链接断裂：overrides_before {e['overrides_before']} != 上一条 overrides_after {prev['overrides_after']}",
                                     "不要手改 history；从可信备份恢复"))
            if e["variant_digest_before"] is None:
                issues.append(_issue("NF-RV-010", p + ".variant_digest_before", f"{p}.variant_digest_before 不能为 null（变更前摘要须记录）", "恢复 history；不要手改已有变体"))
        if e["action"] == "adopted":
            if e["base_before"] == e["base_after"]:
                issues.append(_issue("NF-RV-010", p + ".base_after", "adopted 记录没有改变 base（base_before == base_after）", "adopt 必须把 base 改到新版本/digest"))
        if e["action"] == "kept_pin":
            if e["base_before"] != e["base_after"] or e["overrides_before"] != e["overrides_after"]:
                issues.append(_issue("NF-RV-010", p, "kept_pin 记录必须保持 base 与 overrides 完全不变", "kept_pin 只留痕不改变体；base/overrides 保持原值"))
            if e["choices"]:
                issues.append(_issue("NF-RV-010", p + ".choices", "kept_pin 记录不应携带 choices", "kept_pin 不接受冲突选择；移除 choices"))
        if e["action"] == "reverted":
            if e["overrides_after"]:
                issues.append(_issue("NF-RV-010", p + ".overrides_after", "reverted 记录的 overrides_after 必须为空（回落基础清空 overrides）", "revert 必须清空 overrides"))
            if e["choices"]:
                issues.append(_issue("NF-RV-010", p + ".choices", "reverted 记录不应携带 choices", "revert 不接受冲突选择；移除 choices"))
        if e["action"] == "created" and e["choices"]:
            issues.append(_issue("NF-RV-010", p + ".choices", "created 记录不应携带 choices", "choices 只属于 adopted 记录"))
        prev = e
    last = hist[-1]
    if last["base_after"] != doc["base"]:
        issues.append(_issue("NF-RV-010", "$.base",
                             f"当前 base {doc['base']} 与 history 最后一条 base_after {last['base_after']} 不一致",
                             "不要手改 base/overrides；它们只能通过带 history 的 decide/revert 变更"))
    if sorted(last["overrides_after"]) != cur_paths:
        issues.append(_issue("NF-RV-010", "$.overrides",
                             f"当前 overrides 路径 {cur_paths} 与 history 最后一条 overrides_after {sorted(last['overrides_after'])} 不一致",
                             "不要手改 base/overrides；它们只能通过带 history 的 decide/revert 变更"))
    return issues


# --------------------------------------------------------------------------- full check

def _check_doc(doc: Any, root: Path, store: dict | None = None) -> tuple[list[dict], dict, dict]:
    """返回 (issues, checks, ctx)。不抛错；供 validation/show/effective/impact/decide/revert/verify 共用。"""
    checks = {"schema": False, "digest": False, "history": False, "base_pin": False,
              "overrides": False, "effective_recipe": False}
    issues: list[dict] = []
    ctx: dict[str, Any] = {"store": None, "pinned": None, "latest": None, "upgrade_available": False,
                           "effective": None, "applied": [], "effective_digest": None}
    if not isinstance(doc, dict):
        issues.append(_issue("NF-RV-001", "$", "变体顶层必须是 JSON 对象",
                             "按 nf-recipe-variant/1 给出 {schema,id,name,base,overrides,history,variant_digest}"))
        return issues, checks, ctx
    structural = _structural_issues(doc)
    if structural:
        issues.extend(structural)
        return issues, checks, ctx
    checks["schema"] = True
    computed = _safe_variant_digest(doc)
    if computed is None:
        issues.append(_issue("NF-RV-001", "$", "变体不可 canonical（含浮点/非法键）",
                             "只用整数/字符串/布尔/null/对象/数组；不要把浮点写进 overrides"))
    elif computed != doc["variant_digest"]:
        issues.append(_issue("NF-RV-003", "$.variant_digest",
                             f"variant_digest 不符：声明 {doc['variant_digest']}，复算 {computed}（变体被改或未重算摘要）",
                             "以 canonical(变体去掉 variant_digest) 重算并写回；不要手改已存变体（应通过 create/decide/revert 产生）"))
    else:
        checks["digest"] = True
    hist_issues = _history_issues(doc)
    if hist_issues:
        issues.extend(hist_issues)
    else:
        checks["history"] = True
    if store is None:
        try:
            store = _load_store(root)
        except Exception as exc:  # noqa: BLE001
            issues.append(_issue("NF-RV-004", "$.base", f"recipe store 不可读: {exc}", "检查 <root>/recipes/*.json 与 app/schema/nf-recipe.schema.json"))
            return issues, checks, ctx
    ctx["store"] = store
    pinned_entry, base_issues = _resolve_pinned(store, doc["base"])
    if base_issues:
        issues.extend(base_issues)
    else:
        checks["base_pin"] = True
        ctx["pinned"] = pinned_entry
        latest = _latest_entry(store, doc["base"]["recipe_id"])
        ctx["latest"] = latest
        ctx["upgrade_available"] = _ver_tuple(latest["version"]) > _ver_tuple(doc["base"]["version"])
    if pinned_entry is not None:
        eff, applied, oissues = apply_overrides(pinned_entry["doc"], doc["overrides"])
        if oissues:
            issues.extend(oissues)
        else:
            checks["overrides"] = True
            sch_issues = _validate_effective_recipe(eff)
            if sch_issues:
                issues.extend(sch_issues)
            else:
                checks["effective_recipe"] = True
                ctx["effective"] = eff
                ctx["applied"] = applied
                try:
                    ctx["effective_digest"] = digest(eff)
                except CanonicalError as exc:  # pragma: no cover
                    issues.append(_issue("NF-RV-002", "$.overrides", f"effective recipe 不可 canonical: {exc}", "删除浮点/非法类型后重试"))
                    checks["effective_recipe"] = False
    return issues, checks, ctx


def build_validation(doc: Any, root: Path | str, *, store: dict | None = None) -> dict:
    root = Path(root)
    issues, _checks, ctx = _check_doc(doc, root, store)
    if isinstance(doc, dict):
        vid = doc.get("id") if isinstance(doc.get("id"), str) else None
        vdig = doc.get("variant_digest") if isinstance(doc.get("variant_digest"), str) else None
        n_over = len(doc["overrides"]) if isinstance(doc.get("overrides"), dict) else 0
        n_hist = len(doc["history"]) if isinstance(doc.get("history"), list) else 0
    else:
        vid = vdig = None
        n_over = n_hist = 0
    report = {
        "schema": VALIDATION_SCHEMA,
        "valid": not issues,
        "variant_id": vid,
        "variant_digest": vdig,
        "issues": issues,
        "summary": {
            "override_count": n_over,
            "history_count": n_hist,
            "error_count": len(issues),
            "codes": list(dict.fromkeys(i["code"] for i in issues)),
        },
    }
    report["validation_digest"] = digest(report)
    return report


def validate_variant(doc: Any, root: Path | str) -> list[dict]:
    return build_validation(doc, root)["issues"]


# --------------------------------------------------------------------------- targets (read-only)

def load_target(root: Path, ref: str | None = None, file_path: str | None = None) -> tuple[Any, dict]:
    """按位置参数(variant id 或 .json 路径) 或 --file 读取变体（只读，不建目录）。"""
    if ref and file_path:
        raise AppError("NF-RV-006", message="目标的 variant id/路径 与 --file 只能给一个",
                       fix="用 nf recipe-variant <cmd> <id|variant.json> 或 ... --file <variant.json>", path="$")
    if not ref and not file_path:
        raise AppError("NF-RV-006", message="需要 variant id 或 --file <variant.json>",
                       fix="给出 <root>/recipe-variants/ 里的变体 id，或 --file variant.json", path="$")
    if file_path:
        p = Path(file_path)
        if not p.is_file():
            raise AppError("NF-RV-007", message=f"变体文件不存在: {file_path}",
                           fix="检查 --file 路径；或先 nf recipe-variant create ... --confirm", path="$")
        try:
            doc = read_json(p)
        except Exception as exc:  # noqa: BLE001
            raise AppError("NF-RV-001", message=f"变体文件不是合法 JSON: {file_path}: {exc}",
                           fix="按 closed schema 修复 JSON 语法/重复键/浮点", path="$") from exc
        return doc, {"kind": "file", "path": str(p.resolve())}
    raw = str(ref)
    p = Path(raw)
    if p.is_file() or raw.lower().endswith(".json"):
        if not p.is_file():
            raise AppError("NF-RV-007", message=f"变体文件不存在: {raw}",
                           fix="检查路径；或给出 <root>/recipe-variants/ 中已保存的变体 id", path="$")
        try:
            doc = read_json(p)
        except Exception as exc:  # noqa: BLE001
            raise AppError("NF-RV-001", message=f"变体文件不是合法 JSON: {raw}: {exc}",
                           fix="按 closed schema 修复 JSON 语法/重复键/浮点", path="$") from exc
        return doc, {"kind": "file", "path": str(p.resolve())}
    if not ID_RE.fullmatch(raw):
        raise AppError("NF-RV-007", message=f"变体目标既不是已存在的 .json 文件，也不是合法 id（rv_...）: {raw!r}",
                       fix="用 nf recipe-variant list 查看已保存变体 id", path="$")
    sp = variants_dir(root) / f"{raw}.json"
    if not sp.is_file():
        raise AppError("NF-RV-007", message=f"做法变体不存在: {raw}（期望 {sp}）",
                       fix="用 nf recipe-variant list 查看已保存变体；或先 create", path=str(sp))
    try:
        doc = read_json(sp)
    except Exception as exc:  # noqa: BLE001
        raise AppError("NF-RV-001", message=f"已保存变体不是合法 JSON: {sp}: {exc}",
                       fix="从备份恢复或重新 create 合法变体；不要手改 store 文件", path=str(sp)) from exc
    return doc, {"kind": "store", "path": str(sp)}


# --------------------------------------------------------------------------- effective (S2)

def _effective_report(doc: dict, ctx: dict, source: dict) -> dict:
    eff = ctx["effective"]
    eff_dg = ctx["effective_digest"]
    report = {
        "schema": EFFECTIVE_SCHEMA,
        "variant_id": doc["id"],
        "variant_name": doc["name"],
        "variant_digest": doc["variant_digest"],
        "base": doc["base"],
        "base_recipe_digest": doc["base"]["digest"],
        "overrides": doc["overrides"],
        "override_paths": sorted(doc["overrides"]),
        "applied": ctx["applied"],
        "effective_recipe": eff,
        "effective_digest": eff_dg,
        "equals_base": eff_dg == doc["base"]["digest"],
        "source": source,
    }
    report["effective_report_digest"] = digest(report)
    return report


def build_effective_report(doc: Any, root: Path | str, *, source: dict | None = None,
                           store: dict | None = None) -> dict:
    root = Path(root)
    source = source or {"kind": "doc", "path": ""}
    issues, _checks, ctx = _check_doc(doc, root, store)
    if issues:
        _raise_priority(issues, "effective 需要合法变体",
                        result={"validation": build_validation(doc, root, store=store), "issues": issues})
    assert isinstance(doc, dict)
    return _effective_report(doc, ctx, source)


def effective_variant(root: Path, ref: str | None = None, file_path: str | None = None) -> dict:
    root = Path(root)
    doc, source = load_target(root, ref, file_path)
    return build_effective_report(doc, root, source=source)


# --------------------------------------------------------------------------- diff / impact (S3)

def _diff_paths(old: Any, new: Any, path: str = "", out: list[dict] | None = None) -> list[dict]:
    if out is None:
        out = []
    ot, nt = _assign_type_name(old), _assign_type_name(new)
    if ot != nt:
        out.append({"path": path or "/", "kind": "type_changed", "old": old, "new": new})
        return out
    if isinstance(old, dict):
        for key in sorted(set(old.keys()) | set(new.keys())):
            p = path + "/" + _escape_token(key)
            if key not in old:
                out.append({"path": p, "kind": "added", "new": new[key]})
            elif key not in new:
                out.append({"path": p, "kind": "removed", "old": old[key]})
            else:
                _diff_paths(old[key], new[key], p, out)
        return out
    if isinstance(old, list):
        for i in range(max(len(old), len(new))):
            p = path + "/" + str(i)
            if i >= len(old):
                out.append({"path": p, "kind": "added", "new": new[i]})
            elif i >= len(new):
                out.append({"path": p, "kind": "removed", "old": old[i]})
            else:
                _diff_paths(old[i], new[i], p, out)
        return out
    if old != new:
        out.append({"path": path or "/", "kind": "changed", "old": old, "new": new})
    return out


def _tokens_overlap(a: list[str], b: list[str]) -> bool:
    n = min(len(a), len(b))
    return a[:n] == b[:n]


def build_impact_report(doc: Any, root: Path | str, *, store: dict | None = None) -> dict:
    """只读影响报告：对照 store 最新版本；不改变体/不写 base。"""
    root = Path(root)
    issues, checks, ctx = _check_doc(doc, root, store)
    if not checks["schema"]:
        _raise_priority(issues, "impact 需要合法变体（schema）")
    if not checks["digest"]:
        _raise_priority(issues, "impact 失败（tamper）", result={"issues": issues})
    if not checks["base_pin"]:
        # base 被改/缺失：仍然尽力给出报告（pinned/latest 可能可算），但 fail-closed exit 3 并携带 report
        report = _impact_report_body(doc, ctx, failed_pin_issues=[i for i in issues if i["code"] == "NF-RV-004"])
        raise AppError("NF-RV-004", message=f"impact 失败（base 完整性）：{next(i for i in issues if i['code'] == 'NF-RV-004')['reason']}",
                       fix=next(i for i in issues if i["code"] == "NF-RV-004")["fix"],
                       path=next(i for i in issues if i["code"] == "NF-RV-004")["path"], result=report)
    if any(i["code"] in ("NF-RV-001", "NF-RV-010", "NF-RV-002") for i in issues):
        _raise_priority(issues, "impact 需要合法变体", result={"issues": issues})
    return _impact_report_body(doc, ctx)


def _impact_report_body(doc: dict, ctx: dict, *, failed_pin_issues: list[dict] | None = None) -> dict:
    pinned = ctx["pinned"]
    latest = ctx["latest"]
    if pinned is not None and latest is not None:
        pinned_ref = {"recipe_id": doc["base"]["recipe_id"], "version": pinned["version"], "digest": pinned["digest"]}
        latest_ref = {"recipe_id": doc["base"]["recipe_id"], "version": latest["version"], "digest": latest["digest"]}
    elif isinstance(ctx.get("store"), dict) and doc["base"]["recipe_id"] in ctx["store"]["index"]:
        bucket = ctx["store"]["index"][doc["base"]["recipe_id"]]
        lv = max(bucket.keys(), key=_ver_tuple)
        latest = bucket[lv]
        pinned_ref = dict(doc["base"])
        latest_ref = {"recipe_id": doc["base"]["recipe_id"], "version": latest["version"], "digest": latest["digest"]}
    else:
        pinned_ref = dict(doc["base"])
        latest_ref = dict(doc["base"])
    upgrade = bool(pinned is not None and latest is not None
                   and (_ver_tuple(latest["version"]) > _ver_tuple(doc["base"]["version"])
                        or (latest["version"] == doc["base"]["version"] and latest["digest"] != doc["base"]["digest"])))
    override_paths = sorted(doc["overrides"].keys())
    changed: list[dict] = []
    conflicts: list[dict] = []
    unaffected: list[str] = []
    if upgrade and pinned is not None and latest is not None:
        changed = _diff_paths(pinned["doc"], latest["doc"])
        changed_tokens = [(c, pointer_tokens(c["path"])) for c in changed if c["path"].startswith("/")]
        for op in override_paths:
            try:
                ot = pointer_tokens(op)
            except ValueError:
                continue
            overlaps = [c for c, ct in changed_tokens if _tokens_overlap(ot, ct)]
            if overlaps:
                conflicts.append({
                    "path": op,
                    "override_value": doc["overrides"][op],
                    "base_changes": overlaps,
                    "resolution_options": list(CHOICE_VALUES),
                })
            else:
                unaffected.append(op)
    else:
        unaffected = list(override_paths)
    report = {
        "schema": IMPACT_SCHEMA,
        "variant_id": doc["id"],
        "variant_name": doc["name"],
        "variant_digest": doc["variant_digest"],
        "pinned": pinned_ref,
        "latest": latest_ref,
        "status": "upgrade_available" if upgrade else "ok",
        "upgrade_available": upgrade,
        "version_changed": latest_ref["version"] != pinned_ref["version"],
        "digest_changed": latest_ref["digest"] != pinned_ref["digest"],
        "changed_paths": changed,
        "conflicts": conflicts,
        "override_paths": override_paths,
        "unaffected_overrides": unaffected,
        "summary": {
            "changed_paths": len(changed),
            "conflicts": len(conflicts),
            "unaffected_overrides": len(unaffected),
        },
        "auto_applied": False,
        "base_modified": False,
    }
    report["impact_digest"] = digest(report)
    return report


def impact_variant(root: Path, ref: str | None = None, file_path: str | None = None) -> dict:
    root = Path(root)
    doc, _source = load_target(root, ref, file_path)
    if not isinstance(doc, dict) or _structural_issues(doc):
        validation = build_validation(doc, root)
        _raise_first(validation["issues"], "impact 需要结构合法变体", result={"validation": validation})
    computed = _safe_variant_digest(doc)
    if computed != doc.get("variant_digest"):
        issues = [_issue("NF-RV-003", "$.variant_digest",
                         f"variant_digest 不符：声明 {doc.get('variant_digest')}，复算 {computed}（变体被改或未重算摘要）",
                         "以 canonical(变体去掉 variant_digest) 重算并写回；不要手改已存变体")]
        raise AppError("NF-RV-003", message=f"impact 失败（tamper）：{issues[0]['reason']}", fix=issues[0]["fix"],
                       path=issues[0]["path"], result={"issues": issues})
    return build_impact_report(doc, root)


# --------------------------------------------------------------------------- create (S2)

def _lookup_base_for_create(store: dict, recipe_id: str, version: str | None) -> tuple[dict | None, dict | None]:
    bucket = store["index"].get(recipe_id)
    if bucket is None:
        return None, _issue("NF-RV-002", "$.base.recipe_id",
                            f"create 的 base recipe '{recipe_id}' 不在 recipe store（检查了 {store['files']} 个 *.json；<root>/recipes）",
                            "用 --from 指向 <root>/recipes 里真实存在的 nf-recipe/1 id；或先把 base recipe 放入 store")
    if version is None:
        lv = max(bucket.keys(), key=_ver_tuple)
        entry = bucket[lv]
        if entry.get("conflict"):
            return None, _issue("NF-RV-002", "$.base.version",
                                f"recipe store 中 '{recipe_id}'@'{lv}' 有多个内容不同的文件: {', '.join(entry.get('conflict', []))}",
                                "保证 store 里同一 id+version 唯一（移除冲突副本或给它新版本号）")
        return entry, None
    if version not in bucket:
        if (recipe_id, version) in store["invalid"]:
            probs = store["invalid"].get((recipe_id, version), [])
            detail = f"{probs[0]['path']} {probs[0]['reason']}" if probs else "store 文件不满足 nf-recipe/1"
            return None, _issue("NF-RV-002", "$.base.version",
                                f"create 的 base '{recipe_id}'@'{version}' 在 store 中存在但不可用: {detail}",
                                "按 nf-recipe/1 修复该 base recipe 文件（真实 recipe store）后重试")
        versions = ", ".join(sorted(bucket.keys(), key=_ver_tuple)) or "无"
        return None, _issue("NF-RV-002", "$.base.version",
                            f"create 的 base recipe '{recipe_id}' 没有 version '{version}'（store 已有版本: {versions}）",
                            "把 --version 改成 store 真实存在的版本，或省略 --version 使用最新版本")
    entry = bucket[version]
    if entry.get("conflict"):
        return None, _issue("NF-RV-002", "$.base.version",
                            f"recipe store 中 '{recipe_id}'@'{version}' 有多个内容不同的文件: {', '.join(entry.get('conflict', []))}",
                            "保证 store 里同一 id+version 唯一（移除冲突副本或给它新版本号）")
    return entry, None


def _new_decision_id() -> str:
    return "dec_" + secrets.token_hex(6)


def _new_variant_id() -> str:
    return "rv_" + secrets.token_hex(6)


def _require_text(value: Any, what: str, *, max_len: int, optional: bool = False, default: str = "") -> str:
    if value is None:
        value = default
    if not isinstance(value, str):
        raise AppError("NF-RV-006", message=f"{what} 必须是字符串；未写任何文件", fix=f"显式给出非空 {what}", path="$")
    value = value.strip()
    if not value and not optional:
        raise AppError("NF-RV-006", message=f"{what} 必须显式给出且非空；未写任何文件", fix=f"加 --{what} <非空文本> 后重试", path="$")
    if len(value) > max_len:
        raise AppError("NF-RV-006", message=f"{what} 过长（{len(value)} > {max_len}）；未写任何文件", fix=f"缩短 {what} 到 {max_len} 字符以内", path="$")
    return value


def create_variant(root: Path | str, *, base_recipe_id: str, name: str, base_version: str | None = None,
                   overrides: dict | None = None, variant_id: str | None = None, notes: str | None = None,
                   by: str | None = None, reason: str | None = None, at: str | None = None,
                   confirm: bool = False, store: dict | None = None) -> dict:
    """创建变体（只写 <root>/recipe-variants/<id>.json；base recipe 零改）。invalid→零写。"""
    root = Path(root)
    if not confirm:
        raise AppError("NF-RV-006", message="create 必须显式 --confirm；未写任何文件",
                       fix="确认 base/overrides 后加 --confirm 再 create", path="$")
    if not isinstance(base_recipe_id, str) or not base_recipe_id.strip():
        raise AppError("NF-RV-006", message="create 缺 --from <recipe_id>；未写任何文件", fix="给出 --from <真实 recipe_id>", path="$")
    base_recipe_id = base_recipe_id.strip()
    nm = _require_text(name, "name", max_len=MAX_NAME_LEN)
    actor = _require_text(by, "by", max_len=MAX_ACTOR_LEN, optional=True, default="user") or "user"
    why = _require_text(reason, "reason", max_len=MAX_REASON_LEN, optional=True, default="")
    ts = _require_text(at, "at", max_len=64, optional=True, default=now_iso()) or now_iso()
    if notes is not None:
        if not isinstance(notes, str) or len(notes) > MAX_NOTES_LEN:
            raise AppError("NF-RV-006", message=f"notes 必须是字符串且不超过 {MAX_NOTES_LEN} 字符；未写任何文件", fix="缩短/去掉 --notes", path="$")
    if overrides is None:
        overrides = {}
    if not isinstance(overrides, dict):
        raise AppError("NF-RV-006", message="overrides 必须是 JSON 对象（JSON Pointer -> 值）；未写任何文件",
                       fix='传 --overrides \'{"\/title":"..."}\' 或 @overrides.json；省略表示零 override', path="$.overrides")
    overrides = copy.deepcopy(overrides)
    for k in overrides:
        if not isinstance(k, str):
            raise AppError("NF-RV-006", message="overrides 的键必须是 JSON Pointer 字符串；未写任何文件", fix="只给字符串键", path="$.overrides")
    if variant_id is not None:
        if not isinstance(variant_id, str) or not ID_RE.fullmatch(variant_id):
            raise AppError("NF-RV-001", message=f"variant id 非法: {variant_id!r}（期望 rv_[a-z0-9-]{{2,63}}）",
                           fix="省略 --id 自动生成，或给合法 rv_... id；未写任何文件", path="$.id")
    store = store if store is not None else _load_store(root)
    entry, base_issue = _lookup_base_for_create(store, base_recipe_id, base_version)
    if base_issue is not None:
        raise AppError(base_issue["code"], message=base_issue["reason"] + "；未写任何文件", fix=base_issue["fix"],
                       path=base_issue["path"], result={"issues": [base_issue], "written": False})
    assert entry is not None
    base_ref = {"recipe_id": base_recipe_id, "version": entry["version"], "digest": entry["digest"]}
    target_dir = variants_dir(root)
    if variant_id is None:
        for _ in range(16):
            candidate = _new_variant_id()
            if not (target_dir / f"{candidate}.json").exists():
                variant_id = candidate
                break
        else:  # pragma: no cover
            raise AppError("NF-RV-008", message="无法生成唯一 variant id；未写任何文件", fix="显式给 --id", path="$.id")
    doc: dict[str, Any] = {
        "schema": SCHEMA,
        "id": variant_id,
        "name": nm,
        "base": base_ref,
        "overrides": overrides,
        "history": [{
            "seq": 1, "at": ts, "by": actor, "action": "created", "reason": why,
            "base_before": None, "base_after": base_ref,
            "overrides_before": [], "overrides_after": sorted(overrides.keys()),
            "choices": [], "variant_digest_before": None,
        }],
    }
    if notes is not None:
        doc["notes"] = notes
    # 摘要覆盖不含 variant_digest 的完整文档（base 引用 + overrides + history，不含基础全文）
    body = {k: v for k, v in doc.items() if k != "variant_digest"}
    doc["variant_digest"] = digest(body)
    issues, checks, ctx = _check_doc(doc, root, store)
    if issues:
        validation = build_validation(doc, root, store=store)
        _raise_priority(issues, "create 被拒（零写）", result={"validation": validation, "issues": issues, "written": False})
    assert checks["digest"] and checks["effective_recipe"]
    path = target_dir / f"{doc['id']}.json"
    status = "created"
    if path.exists():
        try:
            existing = read_json(path)
        except Exception:  # noqa: BLE001
            existing = None
        if existing == doc:
            status = "already"
        else:
            raise AppError("NF-RV-008", message=f"变体 id 已存在且内容不同: {doc['id']}（{path}）；未覆盖任何文件",
                           fix="换一个新 id（或新名称/overrides 生成新 id）；不要覆盖旧变体", path="$.id")
    if status == "created":
        write_json_atomic(path, doc, canonical=False)
    return {
        "schema": "nf-recipe-variant-create/1",
        "status": status,
        "variant_id": doc["id"],
        "variant_digest": doc["variant_digest"],
        "base": base_ref,
        "override_paths": sorted(overrides.keys()),
        "effective_digest": ctx["effective_digest"],
        "equals_base": ctx["effective_digest"] == base_ref["digest"],
        "history_seq": 1,
        "path": str(path),
        "base_modified": False,
    }


# --------------------------------------------------------------------------- list/show (read-only)

def list_variants(root: Path | str) -> dict:
    root = Path(root)
    d = variants_dir(root)
    entries: list[dict] = []
    store = None
    try:
        store = _load_store(root)
    except Exception:  # noqa: BLE001
        store = None
    files = sorted(d.glob("*.json")) if d.is_dir() else []
    for p in files:
        rel = p.relative_to(root).as_posix()
        try:
            doc = read_json(p)
        except Exception as exc:  # noqa: BLE001
            entries.append({"id": p.stem, "name": None, "base": None, "variant_digest": None,
                            "override_count": 0, "override_paths": [], "history_count": 0,
                            "upgrade_available": None, "valid": False, "issue_count": 1,
                            "codes": ["NF-RV-001"], "path": rel, "reason": str(exc)[:200]})
            continue
        if store is None:
            validation = build_validation(doc, root)
        else:
            validation = build_validation(doc, root, store=store)
        upgrade = None
        if validation["valid"]:
            try:
                _, _checks, ctx = _check_doc(doc, root, store)
                upgrade = bool(ctx["upgrade_available"])
            except Exception:  # noqa: BLE001
                upgrade = None
        entries.append({
            "id": doc.get("id") if isinstance(doc, dict) and isinstance(doc.get("id"), str) else p.stem,
            "name": doc.get("name") if isinstance(doc, dict) and isinstance(doc.get("name"), str) else None,
            "base": doc.get("base") if isinstance(doc, dict) and isinstance(doc.get("base"), dict) else None,
            "variant_digest": doc.get("variant_digest") if isinstance(doc, dict) and isinstance(doc.get("variant_digest"), str) else None,
            "override_count": validation["summary"]["override_count"],
            "override_paths": sorted(doc["overrides"].keys()) if isinstance(doc, dict) and isinstance(doc.get("overrides"), dict) else [],
            "history_count": validation["summary"]["history_count"],
            "upgrade_available": upgrade,
            "valid": validation["valid"],
            "issue_count": len(validation["issues"]),
            "codes": validation["summary"]["codes"],
            "path": rel,
        })
    entries.sort(key=lambda e: (str(e.get("id") or ""), str(e.get("path") or "")))
    report = {"schema": "nf-recipe-variant-list/1", "variants": entries, "count": len(entries)}
    report["list_digest"] = digest(report)
    return report


def show_variant(root: Path | str, ref: str | None = None, file_path: str | None = None) -> dict:
    root = Path(root)
    doc, source = load_target(root, ref, file_path)
    if not isinstance(doc, dict) or _structural_issues(doc):
        validation = build_validation(doc, root)
        _raise_first(validation["issues"], "show 需要结构合法变体", result={"validation": validation})
    computed = _safe_variant_digest(doc)
    if computed != doc["variant_digest"]:
        validation = build_validation(doc, root)
        issue = next((i for i in validation["issues"] if i["code"] == "NF-RV-003"), None) or _issue(
            "NF-RV-003", "$.variant_digest", f"variant_digest 不符：声明 {doc['variant_digest']}，复算 {computed}（变体被改或未重算摘要）",
            "以 canonical(变体去掉 variant_digest) 重算并写回；不要手改已存变体")
        raise AppError("NF-RV-003", message=f"show 失败（tamper）：{issue['reason']}", fix=issue["fix"],
                       path=issue["path"], result={"validation": validation})
    validation = build_validation(doc, root)
    return {
        "schema": "nf-recipe-variant-show/1",
        "source": source,
        "variant": doc,
        "variant_digest": doc["variant_digest"],
        "recomputed_digest": computed,
        "valid": validation["valid"],
        "issues": validation["issues"],
        "validation_digest": validation["validation_digest"],
    }


# --------------------------------------------------------------------------- decide / revert (S4)

def _load_stored_variant(root: Path, variant_id: str) -> tuple[Path, dict]:
    if not isinstance(variant_id, str) or not ID_RE.fullmatch(variant_id):
        raise AppError("NF-RV-007", message=f"变体 id 非法: {variant_id!r}（期望 rv_...）；未写任何文件",
                       fix="用 nf recipe-variant list 查看已保存变体 id；写操作只接受 store 中变体 id", path="$.id")
    p = variants_dir(root) / f"{variant_id}.json"
    if not p.is_file():
        raise AppError("NF-RV-007", message=f"做法变体不存在: {variant_id}（期望 {p}）；未写任何文件",
                       fix="用 nf recipe-variant list 查看已保存变体；或先 create", path=str(p))
    try:
        doc = read_json(p)
    except Exception as exc:  # noqa: BLE001
        raise AppError("NF-RV-001", message=f"已保存变体不是合法 JSON: {p}: {exc}；未写任何文件",
                       fix="从备份恢复或重新 create 合法变体；不要手改 store 文件", path=str(p)) from exc
    return p, doc


def _load_current_valid(root: Path, variant_id: str) -> tuple[Path, dict, dict, dict]:
    p, doc = _load_stored_variant(root, variant_id)
    issues, checks, ctx = _check_doc(doc, root)
    if issues:
        _raise_priority(issues, "变体校验失败（零写）", result={"issues": issues, "written": False})
    assert isinstance(doc, dict)
    return p, doc, checks, ctx


def _decision_report(*, doc_before: dict, doc_after: dict, action: str, status: str, decision_id: str,
                     at: str, by: str, reason: str, choices: list[dict], conflict_paths: list[str],
                     effective_before: str, effective_after: str, history_seq: int, fallback: bool,
                     removed: list[str]) -> dict:
    report = {
        "schema": DECISION_SCHEMA,
        "variant_id": doc_after["id"],
        "decision_id": decision_id,
        "action": action,
        "status": status,
        "at": at,
        "by": by,
        "reason": reason,
        "base_before": doc_before["base"],
        "base_after": doc_after["base"],
        "overrides_before": sorted(doc_before["overrides"].keys()),
        "overrides_after": sorted(doc_after["overrides"].keys()),
        "removed_overrides": removed,
        "choices": choices,
        "conflict_paths": conflict_paths,
        "variant_digest_before": doc_before["variant_digest"],
        "variant_digest_after": doc_after["variant_digest"],
        "effective_digest_before": effective_before,
        "effective_digest_after": effective_after,
        "history_seq": history_seq,
        "written": True,
        "fallback_to_base": fallback,
    }
    report["decision_digest"] = digest(report)
    return report


def decide_variant(root: Path | str, variant_id: str, *, action: str, choices: dict | None = None,
                   confirm: bool = False, reason: str | None = None, by: str | None = None,
                   at: str | None = None) -> dict:
    """显式决定基础升级：adopt（逐冲突 keep_variant|take_base，更新 pin/overrides/history）或 keep_pin（留痕不改 pin）。"""
    root = Path(root)
    if not confirm:
        raise AppError("NF-RV-006", message="decide 必须显式 --confirm；未写任何文件",
                       fix="确认决定后加 --confirm --reason <原因> --by <决定人> 再 decide", path="$")
    if action not in ("adopt", "keep_pin"):
        raise AppError("NF-RV-006", message=f"decide --action 必须是 adopt 或 keep_pin，实际 {action!r}；未写任何文件",
                       fix="用 --action adopt（接受新 base + 逐冲突选择）或 --action keep_pin（保持旧 pin 留痕）", path="$")
    why = _require_text(reason, "reason", max_len=MAX_REASON_LEN)
    actor = _require_text(by, "by", max_len=MAX_ACTOR_LEN)
    ts = _require_text(at, "at", max_len=64, optional=True, default=now_iso()) or now_iso()
    if choices is None:
        choices = {}
    if not isinstance(choices, dict):
        raise AppError("NF-RV-006", message="choices 必须是 JSON 对象（冲突 override 路径 -> keep_variant|take_base）；未写任何文件",
                       fix='传 --choices \'{"\/title":"keep_variant"}\' 或 @choices.json', path="$")
    if action == "keep_pin" and choices:
        raise AppError("NF-RV-006", message="keep_pin 不接受 --choices（保持旧 pin 不需要解决冲突）；未写任何文件",
                       fix="去掉 --choices；keep_pin 只留痕，base/overrides 保持不变", path="$")
    path, doc, _checks, ctx = _load_current_valid(root, variant_id)
    store = ctx["store"]
    effective_before = ctx["effective_digest"]
    if not ctx["upgrade_available"]:
        raise AppError("NF-RV-009", message=f"没有待决定的基础升级：base 已是 store 最新版本（{doc['base']['version']}）；未写任何文件",
                       fix="先看 nf recipe-variant impact <id>；无升级时无需 decide", path="$.base", result={"written": False, "impact": _impact_report_body(doc, ctx)})
    impact = _impact_report_body(doc, ctx)
    conflict_paths = [c["path"] for c in impact["conflicts"]]
    decision_id = _new_decision_id()
    at_ts = ts
    if action == "keep_pin":
        new_doc = copy.deepcopy(doc)
        entry = {
            "seq": len(doc["history"]) + 1, "at": at_ts, "by": actor, "action": "kept_pin", "reason": why,
            "decision_id": decision_id,
            "base_before": copy.deepcopy(doc["base"]), "base_after": copy.deepcopy(doc["base"]),
            "overrides_before": sorted(doc["overrides"].keys()), "overrides_after": sorted(doc["overrides"].keys()),
            "choices": [], "variant_digest_before": doc["variant_digest"],
        }
        new_doc["history"].append(entry)
        body = {k: v for k, v in new_doc.items() if k != "variant_digest"}
        new_doc["variant_digest"] = digest(body)
        nissues, nchecks, nctx = _check_doc(new_doc, root, store)
        if nissues:
            _raise_priority(nissues, "keep_pin 被拒（零写）", result={"issues": nissues, "written": False})
        write_json_atomic(path, new_doc, canonical=False)
        return _decision_report(doc_before=doc, doc_after=new_doc, action="keep_pin", status="pinned_kept",
                                decision_id=decision_id, at=at_ts, by=actor, reason=why, choices=[],
                                conflict_paths=conflict_paths, effective_before=effective_before,
                                effective_after=nctx["effective_digest"], history_seq=entry["seq"],
                                fallback=False, removed=[])
    # ---------------- action == adopt
    for k in sorted(choices.keys()):
        if k not in conflict_paths:
            raise AppError("NF-RV-005", message=f"choices 指了非冲突/未知的 override 路径: {k!r}（冲突路径: {', '.join(conflict_paths) or '无'}）；未写任何文件",
                           fix="choices 的键必须正好是 impact.conflicts[].path；非冲突 overrides 自动保留", path="$", result={
                               "written": False, "conflict_paths": conflict_paths, "unknown": sorted(set(choices.keys()) - set(conflict_paths)),
                               "impact": impact})
        if choices[k] not in CHOICE_VALUES:
            raise AppError("NF-RV-005", message=f"冲突 {k!r} 的选择 {choices[k]!r} 非法（只允许 keep_variant|take_base）；未写任何文件",
                           fix="每个冲突路径给 keep_variant（保留变体 override）或 take_base（采用新 base 值并移除该 override）", path="$",
                           result={"written": False, "conflict_paths": conflict_paths, "invalid": k})
    missing = sorted(set(conflict_paths) - set(choices.keys()))
    if missing:
        raise AppError("NF-RV-005", message=f"冲突未解决（零写）：还有 {len(missing)} 个冲突路径没有显式选择: {', '.join(missing)}",
                       fix="对每个冲突路径给 keep_variant 或 take_base；不自动选择、不部分写入", path="$", result={
                           "written": False, "missing": missing, "conflict_paths": conflict_paths, "impact": impact})
    latest = ctx["latest"]
    new_overrides: dict[str, Any] = {}
    removed: list[str] = []
    for op in sorted(doc["overrides"].keys()):
        if op in choices and choices[op] == "take_base":
            removed.append(op)
            continue
        new_overrides[op] = copy.deepcopy(doc["overrides"][op])
    new_base = {"recipe_id": doc["base"]["recipe_id"], "version": latest["version"], "digest": latest["digest"]}
    eff, _applied, oissues = apply_overrides(latest["doc"], new_overrides)
    all_issues = list(oissues)
    if not all_issues:
        all_issues.extend(_validate_effective_recipe(eff))
    if all_issues:
        raise AppError("NF-RV-005", message=f"决定被拒（零写）：按所选 choices 保留的 overrides 无法套用到新 base：{all_issues[0]['reason']}",
                       fix="对失效的冲突路径选择 take_base（放弃该 override，采用新 base 值）；未写任何文件", path=all_issues[0]["path"],
                       result={"written": False, "issues": all_issues, "conflict_paths": conflict_paths, "choices": choices})
    new_doc = copy.deepcopy(doc)
    new_doc["base"] = new_base
    new_doc["overrides"] = new_overrides
    entry = {
        "seq": len(doc["history"]) + 1, "at": at_ts, "by": actor, "action": "adopted", "reason": why,
        "decision_id": decision_id,
        "base_before": copy.deepcopy(doc["base"]), "base_after": new_base,
        "overrides_before": sorted(doc["overrides"].keys()), "overrides_after": sorted(new_overrides.keys()),
        "choices": [{"path": k, "choice": choices[k]} for k in sorted(choices.keys())],
        "variant_digest_before": doc["variant_digest"],
    }
    new_doc["history"].append(entry)
    body = {k: v for k, v in new_doc.items() if k != "variant_digest"}
    new_doc["variant_digest"] = digest(body)
    nissues, nchecks, nctx = _check_doc(new_doc, root, store)
    if nissues:
        _raise_priority(nissues, "adopt 被拒（零写）", result={"issues": nissues, "written": False})
    write_json_atomic(path, new_doc, canonical=False)
    return _decision_report(doc_before=doc, doc_after=new_doc, action="adopt", status="adopted",
                            decision_id=decision_id, at=at_ts, by=actor, reason=why,
                            choices=[{"path": k, "choice": choices[k]} for k in sorted(choices.keys())],
                            conflict_paths=conflict_paths, effective_before=effective_before,
                            effective_after=nctx["effective_digest"], history_seq=entry["seq"],
                            fallback=False, removed=removed)


def revert_variant(root: Path | str, variant_id: str, *, confirm: bool = False, reason: str | None = None,
                   by: str | None = None, at: str | None = None) -> dict:
    """回落基础：清空 overrides（保留当前 pinned base 与全部 history/旧 decision 留痕），有效=base。"""
    root = Path(root)
    if not confirm:
        raise AppError("NF-RV-006", message="revert 必须显式 --confirm；未写任何文件",
                       fix="确认放弃全部 overrides 后加 --confirm --reason <原因> --by <决定人> 再 revert", path="$")
    why = _require_text(reason, "reason", max_len=MAX_REASON_LEN)
    actor = _require_text(by, "by", max_len=MAX_ACTOR_LEN)
    ts = _require_text(at, "at", max_len=64, optional=True, default=now_iso()) or now_iso()
    path, doc, _checks, ctx = _load_current_valid(root, variant_id)
    store = ctx["store"]
    effective_before = ctx["effective_digest"]
    if not doc["overrides"]:
        raise AppError("NF-RV-009", message=f"变体 {variant_id} 的 overrides 已为空（有效=base），无需 revert；未写任何文件",
                       fix="用 nf recipe-variant effective <id> 查看；已回落基础", path="$.overrides", result={"written": False})
    decision_id = _new_decision_id()
    new_doc = copy.deepcopy(doc)
    new_doc["overrides"] = {}
    entry = {
        "seq": len(doc["history"]) + 1, "at": ts, "by": actor, "action": "reverted", "reason": why,
        "decision_id": decision_id,
        "base_before": copy.deepcopy(doc["base"]), "base_after": copy.deepcopy(doc["base"]),
        "overrides_before": sorted(doc["overrides"].keys()), "overrides_after": [],
        "choices": [], "variant_digest_before": doc["variant_digest"],
    }
    new_doc["history"].append(entry)
    body = {k: v for k, v in new_doc.items() if k != "variant_digest"}
    new_doc["variant_digest"] = digest(body)
    nissues, nchecks, nctx = _check_doc(new_doc, root, store)
    if nissues:
        _raise_priority(nissues, "revert 被拒（零写）", result={"issues": nissues, "written": False})
    assert nctx["effective_digest"] == new_doc["base"]["digest"], "回落基础后 effective 必须等于 base"
    write_json_atomic(path, new_doc, canonical=False)
    return _decision_report(doc_before=doc, doc_after=new_doc, action="revert", status="reverted",
                            decision_id=decision_id, at=ts, by=actor, reason=why, choices=[],
                            conflict_paths=[], effective_before=effective_before,
                            effective_after=nctx["effective_digest"], history_seq=entry["seq"],
                            fallback=True, removed=sorted(doc["overrides"].keys()))


# --------------------------------------------------------------------------- verify (S5)

def verify_variant(root: Path | str, ref: str | None = None, file_path: str | None = None) -> dict:
    root = Path(root)
    doc, _source = load_target(root, ref, file_path)
    issues, checks, ctx = _check_doc(doc, root)
    structural_ok = isinstance(doc, dict) and not _structural_issues(doc)
    computed = _safe_variant_digest(doc)
    digest_ok = bool(structural_ok and isinstance(doc, dict) and computed == doc.get("variant_digest"))
    report = {
        "schema": VERIFY_SCHEMA,
        "verified": not issues,
        "variant_id": doc.get("id") if isinstance(doc, dict) and isinstance(doc.get("id"), str) else None,
        "variant_digest": doc.get("variant_digest") if isinstance(doc, dict) and isinstance(doc.get("variant_digest"), str) else None,
        "recomputed_digest": computed,
        "pinned_base": doc.get("base") if isinstance(doc, dict) and isinstance(doc.get("base"), dict) else None,
        "checks": checks,
        "issues": issues,
    }
    report["verify_digest"] = digest(report)
    if issues:
        _raise_priority(issues, "做法变体 verify 失败", result=report)
    assert digest_ok
    return report
