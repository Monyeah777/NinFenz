"""V7-79 做法包（nf-recipe-pack/1）纯 Python 包管理引擎。

- 包源 bundle 布局：<bundle>/<pack_id>/<version>/pack.json（也支持 --source 直接指向含 pack.json 的单包目录）；
  pack.json 必须是 canonical JSON + LF（UTF-8 无 BOM、无 CR、严格 JSON、不允许多余字段）。
- manifest nf-recipe-pack/1：{schema,id,name,version,description?,items[],dependencies[],created_at,by,pack_digest}。
  items：{id,kind recipe|template|constraint|sample,name,version,digest,payload|path,requires?}；
  同一 id 跨包共享仅当 digest 完全一致（同内容）才允许；同 id 异 digest → 冲突说明并原子零写。
- digest（所有摘要统一 LF 字节）：sha256(canonical JSON + "\n")。
  item.digest = digest({id,kind,name,version,payload})（payload=path 时取文件内 JSON 作为 payload）；
  pack_digest = digest(manifest 去 pack_digest)；state_digest = digest(store 去 state_digest)；
  结果 result_digest = digest(结果去 result_digest)。
- store：<root>/recipe-pack/store.json（单文件 canonical JSON+LF，原子 os.replace 写）：
  {schema:"nf-recipe-pack-store/1",installed[],items[],history[],state_digest}。
- install：解析依赖（SemVer 区间，支持 >= <= > < = ^ ~ * 空格 AND 与 || OR），自动安装依赖；全部预检通过才写一次；
  缺依赖/无匹配版本→NF-RPK-006，冲突/不兼容依赖约束/同 item 异内容→NF-RPK-005，均带冲突说明且零写。
- uninstall：有反向依赖→NF-RPK-007 并列出 dependant；否则整包移除自身，共享 item 仅移除本包 provider，
  最后一个 provider 移除时 item 才删除；无关 pack/items 字节与 digest 保持不变。
- run：确定性纯 Python dry-run/render/validate/analyze（不调用 AI、不做真实格式转换，结果中如实标记）。
- verify：篡改（store 非 canonical/摘要不符/items/dependency/history 语义不自洽）→NF-RPK-003 invalid；
  source bundle 变更或缺失、--expect-digest 过期→NF-RPK-004 stale（只读不修复）。
- 纯 Python 标准库 + canonical/errors；未接 Rust op / capability-registry / MCP / Studio / TUI（如实未做）。
"""
from __future__ import annotations

import copy
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .canonical import CanonicalError, JsonParseError, canonical_bytes, loads_strict, sha256_hex
from .errors import AppError

PACK_SCHEMA = "nf-recipe-pack/1"
STORE_SCHEMA = "nf-recipe-pack-store/1"
INSTALL_SCHEMA = "nf-recipe-pack-install/1"
LIST_SCHEMA = "nf-recipe-pack-list/1"
SHOW_SCHEMA = "nf-recipe-pack-show/1"
SEARCH_SCHEMA = "nf-recipe-pack-search/1"
RUN_SCHEMA = "nf-recipe-pack-run/1"
UNINSTALL_SCHEMA = "nf-recipe-pack-uninstall/1"
VERIFY_SCHEMA = "nf-recipe-pack-verify/1"
CONFLICT_SCHEMA = "nf-recipe-pack-conflict/1"
EXAMPLES_SCHEMA = "nf-recipe-pack-examples/1"

NL = chr(10)
NLB = bytes([10])
BOM = bytes([0xEF, 0xBB, 0xBF])
CR = bytes([13])

MAX_MANIFEST_BYTES = 4 * 1024 * 1024
MAX_STORE_BYTES = 8 * 1024 * 1024
MAX_ITEM_BYTES = 512 * 1024
MAX_VARS_BYTES = 1024 * 1024
MAX_RUN_TEXT = 200000
MAX_ITEMS = 64
MAX_DEPS = 32
MAX_STEPS = 32
MAX_PLACEHOLDERS = 32
MAX_REQUIRES = 32
MAX_PACKS = 64
MAX_PROVIDERS = 64
MAX_HISTORY = 2048
MAX_NAME = 120
MAX_DESCRIPTION = 1000
MAX_BY = 80
MAX_PATH = 300
MAX_RANGE = 200

HEX64_RE = re.compile(r"^[0-9a-f]{64}$")
SEMVER_RE = re.compile(r"^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)(?:-([0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?(?:\+([0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?$")
AT_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
PACK_ID_RE = re.compile(r"^rpk_[a-z0-9][a-z0-9_-]{0,47}$")
ITEM_ID_RE = re.compile(r"^[a-z][a-z0-9]*(?:[._-][a-z0-9]+)*$")
TOKEN_RE = re.compile(r"^[a-z][a-z0-9_]{0,31}$")
FIELD_RE = re.compile(r"^(?:[a-z][a-z0-9_]{0,31}|(?:/[A-Za-z0-9_-]+)+)$")
PLACEHOLDER_RE = re.compile(r"\{\{([a-z][a-z0-9_]{0,31})\}\}")
RANGE_TOKEN_RE = re.compile(r"^(>=|<=|>|<|=|\^|~)?(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)(?:-([0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?(?:\+([0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?$")

KINDS = ("recipe", "template", "constraint", "sample")
CONSTRAINT_KINDS = ("max_chars", "min_chars", "max_words", "min_words", "required_field", "pattern", "enum")
LENGTH_KINDS = ("max_chars", "min_chars", "max_words", "min_words")
STATUSES = ("ok", "passed", "failed")
MODES = ("dry_run", "render", "validate", "analyze")

MANIFEST_REQUIRED = {"schema", "id", "name", "version", "items", "dependencies", "created_at", "by", "pack_digest"}
MANIFEST_KEYS = MANIFEST_REQUIRED | {"description"}
ITEM_REQUIRED = {"id", "kind", "name", "version", "digest"}
ITEM_KEYS = ITEM_REQUIRED | {"payload", "path", "requires"}
DEP_KEYS = {"pack", "range"}
INSTALLED_KEYS = {"id", "name", "version", "pack_digest", "installed_at", "by", "source", "source_pack_sha256", "source_files", "dependencies", "item_ids"}
SOURCE_FILE_KEYS = {"path", "sha256"}
ITEM_STORE_KEYS = {"id", "kind", "name", "version", "digest", "payload", "requires", "providers"}
PROVIDER_KEYS = {"pack", "version", "pack_digest"}
INSTALL_HISTORY_KEYS = {"seq", "action", "pack", "version", "pack_digest", "at", "by", "dependencies", "items_added", "items_shared"}
UNINSTALL_HISTORY_KEYS = {"seq", "action", "pack", "version", "pack_digest", "at", "by", "items_removed", "items_retained_shared"}
STORE_KEYS = {"schema", "installed", "items", "history", "state_digest"}


# ---------------------------------------------------------------- 基础工具
def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _hex64(value: Any) -> bool:
    return isinstance(value, str) and bool(HEX64_RE.fullmatch(value))


def _err(code: str, message: str, *, path: str | None = None, result: Any = None) -> None:
    raise AppError(code, message=message, result=result, path=path)


def _clean_text(value: Any, lo: int = 1, hi: int = MAX_NAME, *, multiline: bool = False) -> bool:
    if not isinstance(value, str) or not (lo <= len(value) <= hi):
        return False
    for ch in value:
        o = ord(ch)
        if o < 0x20 and not (multiline and ch == NL):
            return False
        if o == 0x7F:
            return False
    return True


def _pack_id_valid(value: Any) -> bool:
    return isinstance(value, str) and len(value) <= 52 and bool(PACK_ID_RE.fullmatch(value))


def _item_id_valid(value: Any) -> bool:
    return isinstance(value, str) and len(value) <= 64 and bool(ITEM_ID_RE.fullmatch(value))


def _valid_at(value: Any) -> bool:
    if not isinstance(value, str) or not AT_RE.fullmatch(value):
        return False
    try:
        datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ")
    except ValueError:
        return False
    return True


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _norm_at(at: str | None) -> str:
    if at is None:
        return _now()
    if not _valid_at(at):
        _err("NF-RPK-001", "--at 必须是 UTC 时间 YYYY-MM-DDTHH:MM:SSZ，实际：%r" % (at,), path="$.at")
    return at


def _norm_by(by: str | None) -> str:
    if by is None:
        return "cli"
    if not _clean_text(by, 1, MAX_BY):
        _err("NF-RPK-001", "--by 必须是 1..80 字符且无控制字符，实际：%r" % (by,), path="$.by")
    return by


# ---------------------------------------------------------------- SemVer / range
def _semver_parts(value: Any) -> tuple[int, int, int, tuple | None] | None:
    if not isinstance(value, str) or len(value) > 128:
        return None
    m = SEMVER_RE.fullmatch(value)
    if m is None:
        return None
    pre = m.group(4)
    if pre is not None:
        for part in pre.split("."):
            if part.isdigit() and len(part) > 1 and part[0] == "0":
                return None
    return (int(m.group(1)), int(m.group(2)), int(m.group(3)), tuple(pre.split(".")) if pre is not None else None)


def semver_valid(value: Any) -> bool:
    return _semver_parts(value) is not None


def _pre_key(pre: tuple | None) -> tuple:
    if pre is None:
        return (1, ())
    items = []
    for part in pre:
        if part.isdigit():
            items.append((0, int(part), ""))
        else:
            items.append((1, 0, part))
    return (0, tuple(items))


def compare_versions(a: str, b: str) -> int:
    """SemVer 2.0.0 优先级比较（build metadata 忽略）；非法版本抛 ValueError。"""
    pa = _semver_parts(a)
    pb = _semver_parts(b)
    if pa is None or pb is None:
        raise ValueError("非法 SemVer: %r / %r" % (a, b))
    ka = (pa[0], pa[1], pa[2], _pre_key(pa[3]))
    kb = (pb[0], pb[1], pb[2], _pre_key(pb[3]))
    return (ka > kb) - (ka < kb)


def _parse_range_token(token: str) -> list[tuple[str, str]]:
    if token == "*":
        return []
    m = RANGE_TOKEN_RE.fullmatch(token)
    if m is None:
        raise ValueError("非法区间记号: %r" % (token,))
    op = m.group(1) or "="
    ver = token[len(m.group(1) or ""):]
    if not semver_valid(ver):
        raise ValueError("非法版本: %r" % (ver,))
    if op in ("=", ">=", "<=", ">", "<"):
        return [(op, ver)]
    major, minor, patch, _pre = _semver_parts(ver)  # type: ignore[misc]
    if op == "^":
        if major > 0:
            upper = "%d.0.0" % (major + 1)
        elif minor > 0:
            upper = "0.%d.0" % (minor + 1)
        else:
            upper = "0.0.%d" % (patch + 1)
        return [(">=", ver), ("<", upper)]
    if op == "~":
        return [(">=", ver), ("<", "%d.%d.0" % (major, minor + 1))]
    raise ValueError("非法区间操作符: %r" % (op,))


def parse_range(text: Any) -> list[list[tuple[str, str]]]:
    """解析 SemVer 区间：空格=AND，||=OR，支持 >= <= > < = ^ ~ *；非法抛 ValueError。"""
    if not isinstance(text, str) or not (1 <= len(text) <= MAX_RANGE):
        raise ValueError("range 必须是 1..%d 字符字符串" % MAX_RANGE)
    if text != text.strip():
        raise ValueError("range 不允许首尾空白")
    alternatives: list[list[tuple[str, str]]] = []
    for alt in text.split("||"):
        alt = alt.strip()
        if not alt:
            raise ValueError("range 的 || 两侧不能为空")
        tokens = alt.split()
        comps: list[tuple[str, str]] = []
        for token in tokens:
            comps.extend(_parse_range_token(token))
        alternatives.append(comps)
    if not alternatives:
        raise ValueError("range 为空")
    return alternatives


def range_satisfies(version: Any, range_text: Any) -> bool:
    """版本是否满足 SemVer 区间（纯优先级比较；build metadata 忽略）。"""
    if not semver_valid(version):
        return False
    try:
        alts = parse_range(range_text)
    except ValueError:
        return False
    for comps in alts:
        ok = True
        for op, bound in comps:
            c = compare_versions(version, bound)
            if op == "=" and c != 0:
                ok = False
            elif op == ">=" and c < 0:
                ok = False
            elif op == "<=" and c > 0:
                ok = False
            elif op == ">" and c <= 0:
                ok = False
            elif op == "<" and c >= 0:
                ok = False
            if not ok:
                break
        if ok:
            return True
    return False


# ---------------------------------------------------------------- 摘要
def compute_item_digest(item_id: str, kind: str, name: str, version: str, payload: Any) -> str:
    core = {"id": item_id, "kind": kind, "name": name, "version": version, "payload": payload}
    return sha256_hex(canonical_bytes(core) + NLB)


def compute_pack_digest(manifest: dict) -> str:
    core = {k: v for k, v in manifest.items() if k != "pack_digest"}
    return sha256_hex(canonical_bytes(core) + NLB)


def compute_state_digest(state: dict) -> str:
    core = {k: v for k, v in state.items() if k != "state_digest"}
    return sha256_hex(canonical_bytes(core) + NLB)


def seal_result(body: dict) -> dict:
    out = {k: v for k, v in body.items() if k != "result_digest"}
    out["result_digest"] = sha256_hex(canonical_bytes(out) + NLB)
    return out


def _seal_state(state: dict) -> dict:
    out = {k: v for k, v in state.items() if k != "state_digest"}
    out["state_digest"] = sha256_hex(canonical_bytes(out) + NLB)
    return out


# ---------------------------------------------------------------- 校验异常
class _Bad(Exception):
    def __init__(self, message: str, path: str = "$") -> None:
        super().__init__(message)
        self.message = message
        self.path = path


class _StoreInvalid(Exception):
    def __init__(self, code: str, message: str, path: str = "/") -> None:
        super().__init__(message)
        self.issue = {"code": code, "kind": "invalid", "message": message, "path": path}


def _need(cond: bool, message: str, path: str = "$") -> None:
    if not cond:
        raise _Bad(message, path)


def _si(cond: bool, code: str, message: str, path: str = "/") -> None:
    if not cond:
        raise _StoreInvalid(code, message, path)


# ---------------------------------------------------------------- payload 语义（manifest 与 store 共用）
def _validate_item_payload(kind: Any, payload: Any, base: str = "$.payload") -> None:
    _need(isinstance(payload, dict), "payload 必须是 JSON 对象", base)
    try:
        size = len(canonical_bytes(payload))
    except (CanonicalError, ValueError) as exc:
        raise _Bad("payload 不可 canonical（禁浮点/非字符串键/超深）：%s" % str(exc)[:160], base)
    _need(size <= MAX_ITEM_BYTES, "payload canonical 字节数超过 %d" % MAX_ITEM_BYTES, base)
    if kind == "recipe":
        _need(set(payload) == {"steps"}, "recipe payload 只能且必须含 steps（实际 %s）" % sorted(payload), base)
        steps = payload["steps"]
        _need(isinstance(steps, list) and 1 <= len(steps) <= MAX_STEPS, "recipe.steps 必须是 1..%d 项数组" % MAX_STEPS, base + ".steps")
        for i, step in enumerate(steps):
            sp = "%s.steps[%d]" % (base, i)
            _need(isinstance(step, dict) and set(step) <= {"action", "detail"} and "action" in step, "step 必须为 {action,detail?}", sp)
            _need(isinstance(step["action"], str) and len(step["action"]) <= 64 and bool(TOKEN_RE.fullmatch(step["action"])), "step.action 必须匹配 ^[a-z][a-z0-9_]{0,31}$ 且 <=64", sp + ".action")
            if "detail" in step:
                _need(_clean_text(step["detail"], 1, 500), "step.detail 必须是 1..500 字符且无控制字符", sp + ".detail")
        return
    if kind == "template":
        allowed = {"template", "placeholders", "defaults", "validate_with"}
        _need(set(payload) <= allowed and {"template", "placeholders"} <= set(payload), "template payload 必填 template/placeholders，可选 defaults/validate_with", base)
        template = payload["template"]
        _need(_clean_text(template, 1, 20000, multiline=True), "template.template 必须是 1..20000 字符文本（仅 LF 换行）", base + ".template")
        names = PLACEHOLDER_RE.findall(template)
        rest = PLACEHOLDER_RE.sub("", template)
        _need("{{" not in rest and "}}" not in rest, "template.template 含畸形占位（只允许 {{name}}）", base + ".template")
        ph = payload["placeholders"]
        _need(isinstance(ph, list) and len(ph) <= MAX_PLACEHOLDERS, "template.placeholders 必须是 0..%d 项数组" % MAX_PLACEHOLDERS, base + ".placeholders")
        _need(all(isinstance(x, str) and bool(TOKEN_RE.fullmatch(x)) for x in ph), "placeholders 项须匹配 ^[a-z][a-z0-9_]{0,31}$", base + ".placeholders")
        _need(len(set(ph)) == len(ph), "placeholders 不能重复", base + ".placeholders")
        _need(sorted(set(names)) == sorted(ph), "placeholders 必须与 template 中 {{name}} 精确一致（声明 %s / 实际 %s）" % (sorted(ph), sorted(set(names))), base + ".placeholders")
        if "defaults" in payload:
            defaults = payload["defaults"]
            _need(isinstance(defaults, dict) and set(defaults) <= set(ph), "template.defaults 必须是对象且键属于 placeholders", base + ".defaults")
            for key, val in defaults.items():
                _need(_clean_text(val, 0, 2000, multiline=True), "defaults.%s 必须是 <=2000 字符文本" % key, base + ".defaults." + key)
        if "validate_with" in payload:
            vw = payload["validate_with"]
            _need(isinstance(vw, list) and 1 <= len(vw) <= 16, "template.validate_with 必须是 1..16 项 item id 数组", base + ".validate_with")
            _need(all(_item_id_valid(x) for x in vw), "validate_with 项必须是合法 item id", base + ".validate_with")
            _need(len(set(vw)) == len(vw), "validate_with 不能重复", base + ".validate_with")
        return
    if kind == "constraint":
        ckind = payload.get("kind")
        _need(ckind in CONSTRAINT_KINDS, "constraint.kind 必须是 " + "|".join(CONSTRAINT_KINDS), base + ".kind")
        field = payload.get("field")
        _need(isinstance(field, str) and len(field) <= 120 and bool(FIELD_RE.fullmatch(field)), "constraint.field 必须是顶层字段名或 /a/b JSON Pointer", base + ".field")
        if ckind in LENGTH_KINDS:
            _need(set(payload) <= {"kind", "field", "limit", "sample"}, ckind + " 约束只允许 kind/field/limit/sample", base)
            lim = payload.get("limit")
            _need(_is_int(lim) and 0 <= lim <= 1000000, "constraint.limit 必须是 0..1000000 整数", base + ".limit")
        elif ckind == "required_field":
            _need(set(payload) <= {"kind", "field", "sample"}, "required_field 约束只允许 kind/field/sample", base)
        elif ckind == "pattern":
            _need(set(payload) <= {"kind", "field", "pattern", "sample"}, "pattern 约束只允许 kind/field/pattern/sample", base)
            pat = payload.get("pattern")
            _need(_clean_text(pat, 1, 500), "constraint.pattern 必须是 1..500 字符", base + ".pattern")
            try:
                re.compile(pat)
            except re.error as exc:
                raise _Bad("constraint.pattern 不是合法正则：%s" % str(exc)[:120], base + ".pattern")
        else:
            _need(set(payload) <= {"kind", "field", "values", "sample"}, "enum 约束只允许 kind/field/values/sample", base)
            vals = payload.get("values")
            _need(isinstance(vals, list) and 1 <= len(vals) <= 50, "constraint.values 必须是 1..50 项数组", base + ".values")
            for v in vals:
                _need(v is None or isinstance(v, (bool, int, str)), "constraint.values 项只允许 null/bool/int/string", base + ".values")
                if isinstance(v, str):
                    _need(len(v) <= 200, "constraint.values 字符串 <=200", base + ".values")
            try:
                canonical_bytes(vals)
            except (CanonicalError, ValueError) as exc:
                raise _Bad("constraint.values 不可 canonical：%s" % str(exc)[:120], base + ".values")
        if "sample" in payload:
            sample = payload["sample"]
            if isinstance(sample, str):
                _need(_clean_text(sample, 0, 4000, multiline=True), "constraint.sample 字符串 <=4000 字符", base + ".sample")
            else:
                _need(isinstance(sample, dict), "constraint.sample 必须是字符串或对象", base + ".sample")
                try:
                    _need(len(canonical_bytes(sample)) <= 65536, "constraint.sample 对象过大", base + ".sample")
                except (CanonicalError, ValueError) as exc:
                    raise _Bad("constraint.sample 不可 canonical：%s" % str(exc)[:120], base + ".sample")
        return
    if kind == "sample":
        _need(set(payload) <= {"text", "note"} and "text" in payload, "sample payload 必填 text，可选 note", base)
        _need(_clean_text(payload["text"], 1, 20000, multiline=True), "sample.text 必须是 1..20000 字符文本", base + ".text")
        if "note" in payload:
            _need(_clean_text(payload["note"], 1, 500), "sample.note 必须是 1..500 字符且无控制字符", base + ".note")
        return
    raise _Bad("未知 kind: %r" % (kind,), base)


def _safe_item_path(value: Any) -> bool:
    if not isinstance(value, str) or not (1 <= len(value) <= MAX_PATH) or "\\" in value or value.startswith("/") or ":" in value:
        return False
    parts = value.split("/")
    if any(p in ("", ".", "..") for p in parts):
        return False
    if not parts[-1].endswith(".json"):
        return False
    for p in parts:
        if not re.fullmatch(r"[A-Za-z0-9_-][A-Za-z0-9_.-]*", p):
            return False
    return True


def _read_lf_json(path: Path, max_bytes: int, what: str) -> tuple[bytes, Any]:
    try:
        if not path.is_file():
            raise _Bad(what + " 不存在或不是普通文件: " + str(path))
        raw = path.read_bytes()
    except _Bad:
        raise
    except OSError as exc:
        raise _Bad("%s 不可读: %s（%s）" % (what, path, exc))
    _need(len(raw) <= max_bytes, "%s 超过 %d 字节" % (what, max_bytes))
    _need(not raw.startswith(BOM), what + " 禁止 UTF-8 BOM")
    _need(CR not in raw, what + " 禁止 CR（必须 LF）")
    _need(raw.endswith(NLB), what + " 必须以 LF 换行结尾")
    try:
        value = loads_strict(raw)
    except (JsonParseError, ValueError) as exc:
        raise _Bad("%s 不是严格 JSON：%s" % (what, str(exc)[:200]))
    try:
        canon = canonical_bytes(value)
    except (CanonicalError, ValueError) as exc:
        raise _Bad("%s 不可 canonical：%s" % (what, str(exc)[:160]))
    _need(canon + NLB == raw, what + " 必须是 canonical JSON + LF 原始字节（禁重排/改空白）")
    return raw, value


# ---------------------------------------------------------------- manifest
def _validate_manifest_data(data: Any, pack_dir: Path) -> dict:
    _need(isinstance(data, dict), "manifest 顶层必须是对象")
    _need(set(data) == MANIFEST_REQUIRED or set(data) == MANIFEST_KEYS, "manifest closed schema 不匹配：缺 %s / 多 %s" % (sorted(MANIFEST_REQUIRED - set(data)), sorted(set(data) - MANIFEST_KEYS)))
    _need(data["schema"] == PACK_SCHEMA, "schema 必须是 " + PACK_SCHEMA, "$.schema")
    _need(_pack_id_valid(data["id"]), "id 必须匹配 ^rpk_[a-z0-9][a-z0-9_-]*$（<=52）", "$.id")
    _need(_clean_text(data["name"], 1, MAX_NAME), "name 必须是 1..%d 字符且无控制字符" % MAX_NAME, "$.name")
    _need(semver_valid(data["version"]), "version 必须是 SemVer 2.0.0", "$.version")
    if "description" in data:
        _need(_clean_text(data["description"], 1, MAX_DESCRIPTION), "description 必须是 1..%d 字符且无控制字符" % MAX_DESCRIPTION, "$.description")
    _need(_valid_at(data["created_at"]), "created_at 必须是 UTC YYYY-MM-DDTHH:MM:SSZ", "$.created_at")
    _need(_clean_text(data["by"], 1, MAX_BY), "by 必须是 1..%d 字符" % MAX_BY, "$.by")
    _need(_hex64(data["pack_digest"]), "pack_digest 必须是 64 位小写 hex sha256", "$.pack_digest")

    items = data["items"]
    _need(isinstance(items, list) and 1 <= len(items) <= MAX_ITEMS, "items 必须是 1..%d 项数组" % MAX_ITEMS, "$.items")
    rec_items: dict[str, dict] = {}
    files: dict[str, str] = {}
    prev_id = ""
    root = pack_dir.resolve()
    for i, item in enumerate(items):
        base = "$.items[%d]" % i
        _need(isinstance(item, dict), "item 必须是对象", base)
        _need(ITEM_REQUIRED <= set(item) and set(item) <= ITEM_KEYS, "item closed schema 不匹配：缺 %s / 多 %s" % (sorted(ITEM_REQUIRED - set(item)), sorted(set(item) - ITEM_KEYS)), base)
        iid = item["id"]
        _need(_item_id_valid(iid), "item.id 必须匹配 ^[a-z][a-z0-9]*(?:[._-][a-z0-9]+)*$ 且 <=64", base + ".id")
        _need(prev_id == "" or prev_id < iid, "items 必须按 id 升序排列且不重复（%r 在 %r 之后）" % (iid, prev_id), base + ".id")
        prev_id = iid
        kind = item["kind"]
        _need(kind in KINDS, "item.kind 必须是 " + "|".join(KINDS), base + ".kind")
        _need(_clean_text(item["name"], 1, MAX_NAME), "item.name 必须是 1..%d 字符" % MAX_NAME, base + ".name")
        _need(semver_valid(item["version"]), "item.version 必须是 SemVer 2.0.0", base + ".version")
        _need(_hex64(item["digest"]), "item.digest 必须是 64 位小写 hex sha256", base + ".digest")
        _need(("payload" in item) != ("path" in item), "item 必须且只能有 payload 或 path 之一", base)
        if "requires" in item:
            req = item["requires"]
            _need(isinstance(req, list) and 1 <= len(req) <= MAX_REQUIRES, "item.requires 必须是 1..%d 项数组" % MAX_REQUIRES, base + ".requires")
            _need(all(_item_id_valid(x) for x in req), "item.requires 项必须是合法 item id", base + ".requires")
            _need(len(set(req)) == len(req) and req == sorted(req), "item.requires 必须无重复且升序", base + ".requires")
            _need(iid not in req, "item.requires 不能包含自身", base + ".requires")
            requires = list(req)
        else:
            requires = []
        if "payload" in item:
            payload = item["payload"]
            _need(isinstance(payload, dict), "item.payload 必须是 JSON 对象", base + ".payload")
        else:
            rel = item["path"]
            _need(_safe_item_path(rel), "item.path 必须是 bundle 内安全相对 .json 路径（禁绝对/反斜杠/../非 json）", base + ".path")
            _need(rel != "pack.json", "item.path 不能指向 pack.json", base + ".path")
            target = (pack_dir / rel).resolve()
            _need(target == root or root in target.parents, "item.path 越出 bundle 目录: %r" % (rel,), base + ".path")
            try:
                raw, payload = _read_lf_json(target, MAX_ITEM_BYTES, "item path " + rel)
            except _Bad as exc:
                raise _Bad(exc.message, base + ".path")
            _need(isinstance(payload, dict), "item.path 文件内容必须是 JSON 对象", base + ".path")
            files[rel] = sha256_hex(raw)
        _validate_item_payload(kind, payload, base + ".payload")
        expected = compute_item_digest(iid, kind, item["name"], item["version"], payload)
        _need(item["digest"] == expected, "item.digest 与内容摘要不符（期望 %s，实际 %s）" % (expected, item["digest"]), base + ".digest")
        rec_items[iid] = {"id": iid, "kind": kind, "name": item["name"], "version": item["version"],
                          "digest": item["digest"], "payload": copy.deepcopy(payload), "requires": requires}

    deps = data["dependencies"]
    _need(isinstance(deps, list) and len(deps) <= MAX_DEPS, "dependencies 必须是 0..%d 项数组" % MAX_DEPS, "$.dependencies")
    prev_pack = ""
    for i, dep in enumerate(deps):
        base = "$.dependencies[%d]" % i
        _need(isinstance(dep, dict) and set(dep) == DEP_KEYS, "dependency 必须恰好为 {pack,range}", base)
        pid = dep["pack"]
        _need(_pack_id_valid(pid), "dependency.pack 必须匹配 ^rpk_...$", base + ".pack")
        _need(pid != data["id"], "dependencies 不允许依赖自身", base + ".pack")
        _need(prev_pack == "" or prev_pack < pid, "dependencies 必须按 pack 升序且不重复", base + ".pack")
        prev_pack = pid
        try:
            parse_range(dep["range"])
        except ValueError as exc:
            raise _Bad("dependency.range 非法：%s" % str(exc)[:160], base + ".range")
    expected_pack = compute_pack_digest(data)
    _need(data["pack_digest"] == expected_pack, "pack_digest 与 manifest 内容摘要不符（期望 %s，实际 %s）" % (expected_pack, data["pack_digest"]), "$.pack_digest")
    return {"items": rec_items, "files": [{"path": p, "sha256": files[p]} for p in sorted(files)]}


def _read_pack_dir(pack_dir: Path, *, expect_id: str | None = None, expect_version: str | None = None) -> dict:
    path = pack_dir / "pack.json"
    try:
        raw, data = _read_lf_json(path, MAX_MANIFEST_BYTES, "pack.json")
    except _Bad as exc:
        raise _Bad(exc.message, exc.path)
    parsed = _validate_manifest_data(data, pack_dir)
    if expect_id is not None:
        _need(data["id"] == expect_id, "bundle 路径 pack id %r 与 manifest.id %r 不一致" % (expect_id, data["id"]), "$.id")
    if expect_version is not None:
        _need(data["version"] == expect_version, "bundle 路径 version %r 与 manifest.version %r 不一致" % (expect_version, data["version"]), "$.version")
    return {"id": data["id"], "version": data["version"], "manifest": data, "dir": pack_dir.resolve(),
            "raw_sha256": sha256_hex(raw), "files": parsed["files"], "items": parsed["items"]}


def load_bundle(source: str | Path) -> dict[tuple[str, str], dict]:
    """读取并校验本地 bundle 目录内全部多 pack manifest；任一非法→NF-RPK-001（零写）。"""
    src = Path(source).expanduser()
    if not src.is_dir():
        _err("NF-RPK-001", "bundle 目录不存在或不是目录：%s" % src, path="$.source")
    pack_dirs: list[tuple[Path, str | None, str | None]] = []
    if (src / "pack.json").is_file():
        pack_dirs.append((src, None, None))
    else:
        try:
            children = sorted([p for p in src.iterdir() if p.is_dir()], key=lambda p: p.name)
        except OSError as exc:
            _err("NF-RPK-001", "bundle 目录不可读：%s（%s）" % (src, exc), path="$.source")
        for child in children:
            try:
                versions = sorted([p for p in child.iterdir() if p.is_dir()], key=lambda p: p.name)
            except OSError:
                continue
            for vdir in versions:
                if (vdir / "pack.json").is_file():
                    pack_dirs.append((vdir, child.name, vdir.name))
    if not pack_dirs:
        _err("NF-RPK-001", "bundle 目录下没有 pack.json（布局 <bundle>/<pack_id>/<version>/pack.json 或单包目录）：%s" % src, path="$.source")
    out: dict[tuple[str, str], dict] = {}
    for d, pid, ver in pack_dirs:
        try:
            rec = _read_pack_dir(d, expect_id=pid, expect_version=ver)
        except _Bad as exc:
            _err("NF-RPK-001", "manifest 无效（%s）：%s（%s）" % (d, exc.message, exc.path), path=exc.path)
        key = (rec["id"], rec["version"])
        if key in out:
            _err("NF-RPK-001", "bundle 中同一 pack id@version 重复：%s@%s" % key, path="$.source")
        out[key] = rec
    return out


# ---------------------------------------------------------------- store 校验
def _check_dep_list(deps: Any, base: str, owner: str | None = None) -> None:
    _si(isinstance(deps, list) and len(deps) <= MAX_DEPS, "installed_dependency_invalid", "dependencies 必须是 0..%d 项数组" % MAX_DEPS, base)
    prev = ""
    for i, dep in enumerate(deps):
        p = "%s[%d]" % (base, i)
        _si(isinstance(dep, dict) and set(dep) == DEP_KEYS, "installed_dependency_invalid", "dependency 必须恰好为 {pack,range}", p)
        pid = dep.get("pack")
        _si(_pack_id_valid(pid) and (owner is None or pid != owner), "installed_dependency_invalid", "dependency.pack 非法或依赖自身", p + ".pack")
        _si(prev == "" or prev < pid, "installed_dependency_invalid", "dependencies 必须按 pack 升序且不重复", p + ".pack")
        prev = pid
        _si(isinstance(dep.get("range"), str) and _range_ok(dep["range"]), "installed_dependency_invalid", "dependency.range 不是合法 SemVer 区间", p + ".range")


def _range_ok(value: Any) -> bool:
    try:
        parse_range(value)
    except ValueError:
        return False
    return True


def _check_sorted_ids(value: Any, base: str, *, code: str, what: str, allow_empty: bool = True, max_len: int = MAX_ITEMS) -> None:
    _si(isinstance(value, list) and (allow_empty or len(value) >= 1) and len(value) <= max_len, code, "%s 必须是%s 0..%d 项数组" % (what, "" if allow_empty else " 1..", max_len), base)
    _si(all(_item_id_valid(x) for x in value), code, what + " 项必须是合法 item id", base)
    _si(len(set(value)) == len(value) and value == sorted(value), code, what + " 必须无重复且升序", base)


def _check_store(raw: bytes) -> dict:
    _si(isinstance(raw, (bytes, bytearray)), "store_invalid_bytes", "store 不是字节")
    raw = bytes(raw)
    _si(len(raw) <= MAX_STORE_BYTES, "store_too_large", "store 超过 %d 字节" % MAX_STORE_BYTES)
    _si(not raw.startswith(BOM), "store_bom", "store 禁止 UTF-8 BOM")
    _si(CR not in raw, "store_crlf", "store 禁止 CR（必须 LF）")
    _si(raw.endswith(NLB), "store_missing_lf", "store 必须以 LF 换行结尾")
    try:
        obj = loads_strict(raw)
    except (JsonParseError, ValueError) as exc:
        raise _StoreInvalid("store_invalid_json", "store 不是严格 JSON：%s" % str(exc)[:200])
    _si(isinstance(obj, dict), "store_schema_invalid", "store 顶层必须是对象")
    try:
        _si(canonical_bytes(obj) + NLB == raw, "store_not_canonical", "store 原始字节不是 canonical JSON + LF（被重排/改空白/非 canonical）")
    except (CanonicalError, ValueError) as exc:
        raise _StoreInvalid("store_not_canonical", "store 不可 canonical：%s" % str(exc)[:160])
    _si(set(obj) == STORE_KEYS, "store_schema_invalid", "store 顶层字段必须恰好为 %s（缺 %s / 多 %s）" % (sorted(STORE_KEYS), sorted(STORE_KEYS - set(obj)), sorted(set(obj) - STORE_KEYS)))
    _si(obj.get("schema") == STORE_SCHEMA, "store_schema_invalid", "store.schema 必须是 " + STORE_SCHEMA, "/schema")
    _si(_hex64(obj.get("state_digest")), "store_schema_invalid", "store.state_digest 必须是 64 位小写 hex", "/state_digest")
    installed = obj["installed"]
    items = obj["items"]
    history = obj["history"]
    _si(isinstance(installed, list) and len(installed) <= MAX_PACKS, "installed_invalid", "installed 必须是 0..%d 项数组" % MAX_PACKS, "/installed")
    _si(isinstance(items, list) and len(items) <= MAX_ITEMS * 4, "items_invalid", "items 必须是数组（<=%d）" % (MAX_ITEMS * 4), "/items")
    _si(isinstance(history, list) and len(history) <= MAX_HISTORY, "history_invalid", "history 必须是数组（<=%d）" % MAX_HISTORY, "/history")

    inst_by_id: dict[str, dict] = {}
    prev = ""
    for i, e in enumerate(installed):
        base = "/installed/%d" % i
        _si(isinstance(e, dict) and set(e) == INSTALLED_KEYS, "installed_entry_invalid", "installed 条目必须恰好含 %s" % sorted(INSTALLED_KEYS), base)
        pid = e["id"]
        _si(_pack_id_valid(pid), "installed_entry_invalid", "installed.id 非法", base + "/id")
        _si(prev == "" or prev < pid, "installed_not_sorted", "installed 必须按 id 升序且不重复", base + "/id")
        prev = pid
        _si(_clean_text(e["name"], 1, MAX_NAME), "installed_entry_invalid", "installed.name 非法", base + "/name")
        _si(semver_valid(e["version"]), "installed_entry_invalid", "installed.version 必须是 SemVer", base + "/version")
        _si(_hex64(e["pack_digest"]), "installed_entry_invalid", "installed.pack_digest 必须是 hex64", base + "/pack_digest")
        _si(_valid_at(e["installed_at"]), "installed_entry_invalid", "installed.installed_at 必须是 UTC 时间", base + "/installed_at")
        _si(_clean_text(e["by"], 1, MAX_BY), "installed_entry_invalid", "installed.by 非法", base + "/by")
        _si(_clean_text(e["source"], 1, 2000), "installed_entry_invalid", "installed.source 非法", base + "/source")
        _si(_hex64(e["source_pack_sha256"]), "installed_entry_invalid", "installed.source_pack_sha256 必须是 hex64", base + "/source_pack_sha256")
        sf = e["source_files"]
        _si(isinstance(sf, list) and len(sf) <= MAX_ITEMS, "installed_entry_invalid", "source_files 必须是数组", base + "/source_files")
        sp = ""
        for j, f in enumerate(sf):
            fp = "%s/source_files/%d" % (base, j)
            _si(isinstance(f, dict) and set(f) == SOURCE_FILE_KEYS, "installed_entry_invalid", "source_files 条目必须恰好含 path,sha256", fp)
            _si(_safe_item_path(f["path"]) and _hex64(f["sha256"]), "installed_entry_invalid", "source_files.path/sha256 非法", fp)
            _si(sp == "" or sp < f["path"], "installed_entry_invalid", "source_files 必须按 path 升序且不重复", fp + "/path")
            sp = f["path"]
        _check_dep_list(e["dependencies"], base + "/dependencies", owner=pid)
        _check_sorted_ids(e["item_ids"], base + "/item_ids", code="installed_entry_invalid", what="installed.item_ids", allow_empty=False)
        inst_by_id[pid] = e

    item_by_id: dict[str, dict] = {}
    prev = ""
    for i, it in enumerate(items):
        base = "/items/%d" % i
        _si(isinstance(it, dict) and set(it) == ITEM_STORE_KEYS, "item_entry_invalid", "item 条目必须恰好含 %s" % sorted(ITEM_STORE_KEYS), base)
        iid = it["id"]
        _si(_item_id_valid(iid), "item_entry_invalid", "item.id 非法", base + "/id")
        _si(prev == "" or prev < iid, "items_not_sorted", "items 必须按 id 升序且不重复", base + "/id")
        prev = iid
        _si(it["kind"] in KINDS, "item_entry_invalid", "item.kind 非法", base + "/kind")
        _si(_clean_text(it["name"], 1, MAX_NAME), "item_entry_invalid", "item.name 非法", base + "/name")
        _si(semver_valid(it["version"]), "item_entry_invalid", "item.version 必须是 SemVer", base + "/version")
        _si(_hex64(it["digest"]), "item_entry_invalid", "item.digest 必须是 hex64", base + "/digest")
        try:
            _validate_item_payload(it["kind"], it["payload"], base + "/payload")
        except _Bad as exc:
            raise _StoreInvalid("item_payload_invalid", exc.message, exc.path)
        _check_sorted_ids(it["requires"], base + "/requires", code="item_entry_invalid", what="item.requires", allow_empty=True, max_len=MAX_REQUIRES)
        _si(iid not in it["requires"], "item_entry_invalid", "item.requires 不能包含自身", base + "/requires")
        expected = compute_item_digest(iid, it["kind"], it["name"], it["version"], it["payload"])
        _si(it["digest"] == expected, "item_digest_mismatch", "item %s digest 与内容摘要不符（期望 %s，实际 %s）" % (iid, expected, it["digest"]), base + "/digest")
        provs = it["providers"]
        _si(isinstance(provs, list) and 1 <= len(provs) <= MAX_PROVIDERS, "item_entry_invalid", "providers 必须是 1..%d 项数组" % MAX_PROVIDERS, base + "/providers")
        prev_key: tuple[str, str] | None = None
        seen_packs: set[str] = set()
        for j, p in enumerate(provs):
            pp = "%s/providers/%d" % (base, j)
            _si(isinstance(p, dict) and set(p) == PROVIDER_KEYS, "item_entry_invalid", "provider 必须恰好含 pack,version,pack_digest", pp)
            pid = p["pack"]
            _si(_pack_id_valid(pid) and semver_valid(p["version"]) and _hex64(p["pack_digest"]), "item_entry_invalid", "provider 字段非法", pp)
            key = (pid, p["version"])
            _si(prev_key is None or prev_key < key, "item_entry_invalid", "providers 必须按 pack,version 升序且不重复", pp)
            prev_key = key
            _si(pid not in seen_packs, "item_entry_invalid", "providers 中同一 pack 不能重复", pp)
            seen_packs.add(pid)
            entry = inst_by_id.get(pid)
            _si(entry is not None and entry["version"] == p["version"] and entry["pack_digest"] == p["pack_digest"], "provider_unknown_pack", "item %s 的 provider %s 指向不存在/版本或摘要不符的已安装 pack" % (iid, pid), pp)
        item_by_id[iid] = it

    # requires 引用的 item 必须存在
    for iid, it in item_by_id.items():
        for req in it["requires"]:
            _si(req in item_by_id, "item_requires_missing", "item %s requires 的 item %s 未安装" % (iid, req), "/items/%s/requires" % iid)
    # installed.item_ids 与 item providers 双向一致
    for pid, e in inst_by_id.items():
        actual = sorted(iid for iid, it in item_by_id.items() if any(p["pack"] == pid for p in it["providers"]))
        _si(actual == e["item_ids"], "installed_items_mismatch", "installed %s 的 item_ids 与实际 items providers 不一致（installed=%s / actual=%s）" % (pid, e["item_ids"], actual), "/installed/%s/item_ids" % pid)
        _si(len(actual) >= 1, "installed_items_mismatch", "已安装 pack %s 必须至少提供一个 item" % pid, "/installed/%s/item_ids" % pid)

    # history 重放语义
    replay_installed: dict[str, dict] = {}
    replay_items: dict[str, set[tuple[str, str, str]]] = {}
    for i, h in enumerate(history):
        base = "/history/%d" % i
        _si(isinstance(h, dict) and h.get("action") in ("install", "uninstall"), "history_invalid", "history 条目必须为 install/uninstall 对象", base)
        _si(_is_int(h.get("seq")) and h["seq"] == i + 1, "history_seq_invalid", "history.seq 必须从 1 连续递增（第 %d 条期望 %d）" % (i, i + 1), base + "/seq")
        action = h["action"]
        expected_keys = INSTALL_HISTORY_KEYS if action == "install" else UNINSTALL_HISTORY_KEYS
        _si(set(h) == expected_keys, "history_entry_invalid", "history %s 条目必须恰好含 %s" % (action, sorted(expected_keys)), base)
        pid = h["pack"]
        _si(_pack_id_valid(pid), "history_entry_invalid", "history.pack 非法", base + "/pack")
        _si(semver_valid(h["version"]) and _hex64(h["pack_digest"]), "history_entry_invalid", "history.version/pack_digest 非法", base)
        _si(_valid_at(h["at"]) and _clean_text(h["by"], 1, MAX_BY), "history_entry_invalid", "history.at/by 非法", base)
        provider = (pid, h["version"], h["pack_digest"])
        if action == "install":
            _check_dep_list(h["dependencies"], base + "/dependencies", owner=pid)
            _check_sorted_ids(h["items_added"], base + "/items_added", code="history_entry_invalid", what="items_added")
            _check_sorted_ids(h["items_shared"], base + "/items_shared", code="history_entry_invalid", what="items_shared")
            _si(not (set(h["items_added"]) & set(h["items_shared"])), "history_entry_invalid", "items_added 与 items_shared 不能重叠", base)
            _si(pid not in replay_installed, "history_replay_invalid", "history 重放：pack %s 已在安装状态却被再次 install" % pid, base)
            all_ids = sorted(h["items_added"] + h["items_shared"])
            exp_added = sorted(x for x in all_ids if x not in replay_items)
            exp_shared = sorted(x for x in all_ids if x in replay_items)
            _si(h["items_added"] == exp_added and h["items_shared"] == exp_shared, "history_replay_invalid", "history 重放：%s 的 items_added/items_shared 划分与既有 providers 不一致" % pid, base)
            replay_installed[pid] = {"version": h["version"], "pack_digest": h["pack_digest"], "item_ids": all_ids, "dependencies": h["dependencies"]}
            for iid in all_ids:
                replay_items.setdefault(iid, set()).add(provider)
        else:
            _si(pid in replay_installed, "history_replay_invalid", "history 重放：pack %s 未安装却被 uninstall" % pid, base)
            prev_rec = replay_installed[pid]
            _si(h["version"] == prev_rec["version"] and h["pack_digest"] == prev_rec["pack_digest"], "history_replay_invalid", "history 重放：uninstall 的 version/pack_digest 与已安装记录不一致", base)
            _check_sorted_ids(h["items_removed"], base + "/items_removed", code="history_entry_invalid", what="items_removed")
            _check_sorted_ids(h["items_retained_shared"], base + "/items_retained_shared", code="history_entry_invalid", what="items_retained_shared")
            _si(not (set(h["items_removed"]) & set(h["items_retained_shared"])), "history_entry_invalid", "items_removed 与 items_retained_shared 不能重叠", base)
            all_ids = sorted(h["items_removed"] + h["items_retained_shared"])
            _si(all_ids == prev_rec["item_ids"], "history_replay_invalid", "history 重放：uninstall 的 item 集合与安装时 item_ids 不一致", base)
            exp_retained = sorted(x for x in prev_rec["item_ids"] if (replay_items.get(x, set()) - {provider}))
            exp_removed = sorted(x for x in prev_rec["item_ids"] if not (replay_items.get(x, set()) - {provider}))
            _si(h["items_retained_shared"] == exp_retained and h["items_removed"] == exp_removed, "history_replay_invalid", "history 重放：%s 的 removed/retained_shared 与共享 providers 不一致" % pid, base)
            for iid in prev_rec["item_ids"]:
                s = replay_items.get(iid, set())
                s.discard(provider)
                if not s:
                    replay_items.pop(iid, None)
            del replay_installed[pid]
    _si(set(replay_installed) == set(inst_by_id), "history_final_packs_mismatch", "history 重放终态的 packs 与 installed 不一致", "/history")
    for pid, e in inst_by_id.items():
        r = replay_installed[pid]
        _si(r["item_ids"] == e["item_ids"] and r["version"] == e["version"] and r["pack_digest"] == e["pack_digest"] and r["dependencies"] == e["dependencies"], "history_final_packs_mismatch", "history 重放终态的 pack %s 与 installed 不一致" % pid, "/history")
    _si(set(replay_items) == set(item_by_id), "history_final_items_mismatch", "history 重放终态的 items 与 items 列表不一致", "/history")
    for iid, it in item_by_id.items():
        actual = {(p["pack"], p["version"], p["pack_digest"]) for p in it["providers"]}
        _si(replay_items[iid] == actual, "history_final_items_mismatch", "history 重放终态的 item %s providers 与 items 不一致" % iid, "/history")

    # 已安装依赖必须被满足
    for pid, e in inst_by_id.items():
        for dep in e["dependencies"]:
            target = inst_by_id.get(dep["pack"])
            _si(target is not None and range_satisfies(target["version"], dep["range"]), "installed_dependency_unsatisfied", "已安装 pack %s 依赖 %s %s 未满足（已安装版本：%s）" % (pid, dep["pack"], dep["range"], target["version"] if target else "无"), "/installed/%s/dependencies" % pid)

    _si(obj["state_digest"] == compute_state_digest(obj), "state_digest_mismatch", "state_digest 与 store 内容摘要不符（store 被改且未正确重签）", "/state_digest")
    return obj


def inspect_store_bytes(raw: bytes) -> tuple[dict | None, list[dict]]:
    """校验 store 原始字节；返回 (state|None, issues[])。只读零写。"""
    try:
        return _check_store(raw), []
    except _StoreInvalid as exc:
        return None, [exc.issue]
    except Exception as exc:  # 防御：任何意外解析错误都不静默
        return None, [{"code": "store_invalid", "kind": "invalid", "message": "store 校验异常：%s" % str(exc)[:200], "path": "/"}]


def _empty_state() -> dict:
    return {"schema": STORE_SCHEMA, "installed": [], "items": [], "history": []}


def store_path(root: str | Path) -> Path:
    return Path(root).expanduser() / "recipe-pack" / "store.json"


def _load_state(root: str | Path) -> dict | None:
    path = store_path(root)
    if not path.exists():
        return None
    if not path.is_file():
        issue = {"code": "store_not_regular_file", "kind": "invalid", "message": "store 路径不是普通文件：" + str(path), "path": "/"}
        raise AppError("NF-RPK-003", message="recipe-pack store 完整性无效：%s；零写不修复" % issue["message"],
                       result=_make_report(None, [issue]))
    try:
        raw = path.read_bytes()
    except OSError as exc:
        issue = {"code": "store_unreadable", "kind": "invalid", "message": "store 不可读：%s（%s）" % (path, exc), "path": "/"}
        raise AppError("NF-RPK-003", message="recipe-pack store 完整性无效：%s；零写不修复" % issue["message"],
                       result=_make_report(None, [issue]))
    state, issues = inspect_store_bytes(raw)
    if issues or state is None:
        first = issues[0] if issues else {"code": "store_invalid", "kind": "invalid", "message": "store 无效", "path": "/"}
        raise AppError("NF-RPK-003", message="recipe-pack store 完整性无效（%s：%s）；零写不修复，先 nf recipe-pack verify --json 查看" % (first["code"], first["message"]),
                       result=_make_report(None, issues))
    return state


def _write_state(root: str | Path, state: dict) -> dict:
    sealed = _seal_state(state)
    data = canonical_bytes(sealed) + NLB
    path = store_path(root)
    tmp = path.with_name(path.name + ".tmp")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            tmp.write_bytes(data)
            os.replace(tmp, path)
        except OSError:
            try:
                if tmp.exists():
                    tmp.unlink()
            except OSError:
                pass
            raise
    except OSError as exc:
        _err("NF-RPK-001", "写入 recipe-pack store 失败（失败时清理 .tmp，不留下半写文件）：%s" % exc, path=str(path))
    return sealed


# ---------------------------------------------------------------- verify / stale
def _make_report(state: dict | None, issues: list[dict], *, expect_mismatch: bool = False) -> dict:
    invalid = [i for i in issues if i.get("kind") == "invalid"]
    stale = [i for i in issues if i.get("kind") == "stale"]
    state_name = "invalid" if invalid else ("stale" if stale else "current")
    inst = state.get("installed") if isinstance(state, dict) and isinstance(state.get("installed"), list) else []
    itms = state.get("items") if isinstance(state, dict) and isinstance(state.get("items"), list) else []
    hist = state.get("history") if isinstance(state, dict) and isinstance(state.get("history"), list) else []
    sd = state.get("state_digest") if isinstance(state, dict) and _hex64(state.get("state_digest")) else None
    body = {
        "schema": VERIFY_SCHEMA,
        "scope": "recipe-pack-store",
        "state": state_name,
        "verified": state_name == "current",
        "counts": {"packs": len(inst), "items": len(itms), "history": len(hist),
                   "issues": len(issues), "invalid": len(invalid), "stale": len(stale)},
        "issues": issues,
        "state_digest": sd,
    }
    return seal_result(body)


def _source_issues(entry: dict) -> list[dict]:
    out: list[dict] = []
    source = entry.get("source")
    base = Path(source) if isinstance(source, str) else None
    if base is None or not base.is_dir():
        out.append({"code": "source_missing", "kind": "stale", "message": "已安装 pack %s 的 source bundle 目录缺失或不是目录：%s" % (entry["id"], source), "path": "/installed/%s/source" % entry["id"]})
        return out
    pack_file = base / "pack.json"
    try:
        if not pack_file.is_file():
            out.append({"code": "source_pack_missing", "kind": "stale", "message": "source bundle 缺少 pack.json：%s" % pack_file, "path": str(pack_file)})
        else:
            raw = pack_file.read_bytes()
            if sha256_hex(raw) != entry["source_pack_sha256"]:
                out.append({"code": "source_pack_changed", "kind": "stale", "message": "source bundle 的 pack.json 原始字节已变化（sha256 与安装时 pin 不符）：%s" % pack_file, "path": str(pack_file)})
    except OSError as exc:
        out.append({"code": "source_unreadable", "kind": "stale", "message": "source bundle 不可读：%s（%s）" % (base, exc), "path": str(base)})
        return out
    for sf in entry.get("source_files", []):
        f = base / sf["path"]
        try:
            if not f.is_file():
                out.append({"code": "source_item_missing", "kind": "stale", "message": "source bundle 缺少 item 文件：%s" % f, "path": str(f)})
                continue
            if sha256_hex(f.read_bytes()) != sf["sha256"]:
                out.append({"code": "source_item_changed", "kind": "stale", "message": "source bundle 的 item 文件原始字节已变化：%s" % f, "path": str(f)})
        except OSError as exc:
            out.append({"code": "source_unreadable", "kind": "stale", "message": "source item 文件不可读：%s（%s）" % (f, exc), "path": str(f)})
    return out


def _norm_expect(raw: Any) -> str | None:
    if raw is None:
        return None
    if not _hex64(raw):
        _err("NF-RPK-001", "--expect-digest 必须是 64 位小写十六进制 sha256（实际 %r）" % (raw,), path="$.expect_digest")
    return raw


def verify(root: str | Path, expect_digest: str | None = None) -> dict:
    """只读零写：校验 store 完整性 + source bundle 新鲜度 + expect-digest。"""
    expected = _norm_expect(expect_digest)
    path = store_path(root)
    if not path.exists():
        issues: list[dict] = []
        if expected is not None:
            issues.append({"code": "expected_digest_mismatch", "kind": "stale", "message": "--expect-digest 与当前 state_digest（空 store 为 null）不符", "path": "/state_digest"})
        report = _make_report(None, issues)
        if report["state"] == "stale":
            _err("NF-RPK-004", "recipe-pack store 已 stale：%s" % issues[0]["message"], result=report)
        return report
    if not path.is_file():
        issue = {"code": "store_not_regular_file", "kind": "invalid", "message": "store 路径不是普通文件：" + str(path), "path": "/"}
        report = _make_report(None, [issue])
        _err("NF-RPK-003", "recipe-pack store 完整性无效：%s" % issue["message"], result=report)
    try:
        raw = path.read_bytes()
    except OSError as exc:
        issue = {"code": "store_unreadable", "kind": "invalid", "message": "store 不可读：%s（%s）" % (path, exc), "path": "/"}
        report = _make_report(None, [issue])
        _err("NF-RPK-003", "recipe-pack store 完整性无效：%s" % issue["message"], result=report)
    state, issues = inspect_store_bytes(raw)
    if issues or state is None:
        first = issues[0] if issues else {"code": "store_invalid", "kind": "invalid", "message": "store 无效", "path": "/"}
        report = _make_report(None, issues)
        _err("NF-RPK-003", "recipe-pack store 完整性无效（%s：%s）；零写不修复" % (first["code"], first["message"]), result=report)
    stale: list[dict] = []
    for entry in state["installed"]:
        stale.extend(_source_issues(entry))
    if expected is not None and expected != state["state_digest"]:
        stale.append({"code": "expected_digest_mismatch", "kind": "stale", "message": "--expect-digest 与当前 state_digest 不符（旧摘要或 store 已变化）", "path": "/state_digest"})
    report = _make_report(state, stale)
    if report["state"] == "stale":
        first = stale[0]
        _err("NF-RPK-004", "recipe-pack store 已 stale（%s：%s）；只读不修复，先 nf recipe-pack verify --json 查看" % (first["code"], first["message"]), result=report)
    return report


# ---------------------------------------------------------------- 冲突文档
def _conflict_result(action: str, pack: str, reason: str, message: str, conflicts: list[dict], state_digest: str | None) -> dict:
    body = {"schema": CONFLICT_SCHEMA, "action": action, "pack": pack, "reason": reason, "message": message,
            "blocked": True, "conflicts": conflicts, "state_digest": state_digest}
    return seal_result(body)


def _state_digest_or_none(state: dict | None) -> str | None:
    return state.get("state_digest") if isinstance(state, dict) else None


# ---------------------------------------------------------------- install 解析
def _avail_versions(available: dict[tuple[str, str], dict], pid: str, descending: bool = True) -> list[str]:
    versions = [v for (p, v) in available if p == pid]
    versions.sort(key=lambda v: _semver_parts(v), reverse=descending)  # type: ignore[arg-type,return-value]
    return versions


def _cand_new(rec: dict) -> dict:
    return {"id": rec["id"], "version": rec["version"], "installed": False, "rec": rec}


def _cand_installed(entry: dict) -> dict:
    return {"id": entry["id"], "version": entry["version"], "installed": True, "entry": entry}


def _cand_deps(cand: dict) -> list[dict]:
    if cand["installed"]:
        return cand["entry"]["dependencies"]
    return cand["rec"]["manifest"]["dependencies"]


def _constraint_summary(constraints: list[dict]) -> str:
    return "、".join("%s 要求 %s" % (c["from"] if c.get("from") else "请求", c["range"]) for c in constraints)


def _leaf_reason(leaf: dict) -> str:
    t = leaf["type"]
    if t == "missing_pack":
        return "依赖 %s 缺失（%s）；bundle 中不存在且未安装" % (leaf["pack"], _constraint_summary(leaf["constraints"]))
    if t == "version_unavailable":
        return "%s 没有满足 %s 的可用版本（bundle 候选：%s）" % (leaf["pack"], _constraint_summary(leaf["constraints"]), ", ".join(leaf["available_versions"]) or "无")
    if t == "installed_conflict":
        return "已安装 %s@%s 不满足依赖约束：%s" % (leaf["pack"], leaf.get("installed_version"), _constraint_summary(leaf["constraints"]))
    if t == "constraint_conflict":
        return "依赖约束冲突：%s 无版本同时满足 %s（候选：%s）" % (leaf["pack"], _constraint_summary(leaf["constraints"]), ", ".join(leaf["available_versions"]) or "无")
    return str(leaf.get("reason", t))


def _leaf_conflict_entry(leaf: dict) -> dict:
    t = leaf["type"]
    kind = {
        "missing_pack": "dependency_missing",
        "version_unavailable": "dependency_version_unavailable",
        "installed_conflict": "dependency_installed_conflict",
        "constraint_conflict": "dependency_constraint_conflict",
    }.get(t, t)
    entry: dict = {"kind": kind, "reason": _leaf_reason(leaf), "pack": leaf["pack"],
                   "constraints": [{"from": c.get("from"), "range": c["range"]} for c in leaf["constraints"]],
                   "available_versions": list(leaf["available_versions"])}
    if leaf.get("installed_version"):
        entry["installed_version"] = leaf["installed_version"]
    return entry


def _topo_new(order_ids: list[str], assigned: dict[str, dict]) -> list[str]:
    new_ids = [pid for pid in order_ids if not assigned[pid]["installed"]]
    new_set = set(new_ids)
    indeg = {pid: 0 for pid in new_ids}
    adj: dict[str, list[str]] = {pid: [] for pid in new_ids}
    for pid in new_ids:
        for dep in assigned[pid]["rec"]["manifest"]["dependencies"]:
            if dep["pack"] in new_set:
                indeg[pid] += 1
                adj[dep["pack"]].append(pid)
    ready = sorted([pid for pid in new_ids if indeg[pid] == 0])
    out: list[str] = []
    while ready:
        pid = ready.pop(0)
        out.append(pid)
        for nxt in sorted(adj[pid]):
            indeg[nxt] -= 1
            if indeg[nxt] == 0:
                ready.append(nxt)
                ready.sort()
    if len(out) != len(new_ids):
        out.extend(sorted(new_set - set(out)))
    return out


def install(root: str | Path, pack_id: str, source: str | Path, *, version: str | None = None,
            at: str | None = None, by: str | None = None) -> dict:
    """安装 pack 及依赖：全部预检通过才一次原子写；缺依赖/冲突→明确错误零写。"""
    if not _pack_id_valid(pack_id):
        _err("NF-RPK-001", "PACK 必须匹配 ^rpk_[a-z0-9][a-z0-9_-]{0,47}$，实际：%r" % (pack_id,), path="$.pack")
    if version is not None and not semver_valid(version):
        _err("NF-RPK-001", "--version 必须是 SemVer 2.0.0，实际：%r" % (version,), path="$.version")
    at_s = _norm_at(at)
    by_s = _norm_by(by)
    state = _load_state(root)
    installed_map = {e["id"]: e for e in state["installed"]} if state else {}
    sd0 = _state_digest_or_none(state)

    available = load_bundle(source)
    # root 候选
    root_candidates: list[dict] = []
    if pack_id in installed_map:
        ent = installed_map[pack_id]
        if version is not None and version != ent["version"]:
            entry = {"kind": "pack_version_conflict", "reason": "pack %s 已安装版本 %s，不能再安装不同版本 %s（做法包 store 同一 pack 只保留一个版本）" % (pack_id, ent["version"], version),
                     "pack": pack_id, "installed_version": ent["version"], "requested_version": version,
                     "existing": {"pack": pack_id, "version": ent["version"], "digest": ent["pack_digest"]}}
            msg = entry["reason"] + "；零写"
            _err("NF-RPK-005", msg, result=_conflict_result("install", pack_id, "pack_version_conflict", msg, [entry], sd0))
        if (pack_id, ent["version"]) not in available:
            _err("NF-RPK-002", "bundle 中不存在已安装的 %s@%s；无法重复安装或确认来源（先卸载或用含该版本的 bundle）" % (pack_id, ent["version"]), path="$.source")
        rec = available[(pack_id, ent["version"])]
        if rec["manifest"]["pack_digest"] != ent["pack_digest"]:
            entry = {"kind": "pack_digest_conflict", "reason": "pack %s@%s 已安装内容摘要 %s 与 bundle 中同版本 manifest 摘要 %s 不同（同版本不同内容）" % (pack_id, ent["version"], ent["pack_digest"], rec["manifest"]["pack_digest"]),
                     "pack": pack_id, "installed_version": ent["version"], "requested_version": ent["version"],
                     "existing": {"pack": pack_id, "version": ent["version"], "digest": ent["pack_digest"]},
                     "new": {"pack": pack_id, "version": rec["version"], "digest": rec["manifest"]["pack_digest"]}}
            msg = entry["reason"] + "；零写"
            _err("NF-RPK-005", msg, result=_conflict_result("install", pack_id, "pack_digest_conflict", msg, [entry], sd0))
        root_candidates = [_cand_installed(ent)]
    else:
        avail_versions = _avail_versions(available, pack_id)
        if not avail_versions:
            _err("NF-RPK-002", "bundle 中找不到 pack：%s（可用 pack：%s）" % (pack_id, ", ".join(sorted({p for (p, _v) in available})) or "无"), path="$.pack")
        if version is not None:
            if version not in avail_versions:
                _err("NF-RPK-002", "bundle 中找不到 %s@%s（可用版本：%s）" % (pack_id, version, ", ".join(avail_versions)), path="$.version")
            root_candidates = [_cand_new(available[(pack_id, version)])]
        else:
            root_candidates = [_cand_new(available[(pack_id, v)]) for v in avail_versions]

    root_id = pack_id

    def dfs(assigned: dict[str, dict], cons: dict[str, list[dict]]) -> tuple[tuple[dict[str, dict], dict[str, list[dict]]] | None, list[dict]]:
        # 已分配者必须满足全部已积累约束
        for pid, cs in cons.items():
            if pid in assigned:
                cand = assigned[pid]
                for c in cs:
                    if not range_satisfies(cand["version"], c["range"]):
                        avail_v = _avail_versions(available, pid)
                        if cand["installed"]:
                            leaf = {"type": "installed_conflict", "pack": pid, "constraints": cs, "available_versions": avail_v, "installed_version": cand["version"]}
                        else:
                            leaf = {"type": "constraint_conflict", "pack": pid, "constraints": cs, "available_versions": avail_v}
                        return None, [leaf]
        pending = sorted(pid for pid in cons if pid not in assigned)
        if not pending:
            return (assigned, cons), []
        pid = pending[0]
        if pid == root_id:
            cands = root_candidates
        elif pid in installed_map:
            cands = [_cand_installed(installed_map[pid])]
        else:
            cands = [_cand_new(available[(pid, v)]) for v in _avail_versions(available, pid)]
        if not cands:
            leaf = {"type": "missing_pack", "pack": pid, "constraints": cons[pid], "available_versions": []}
            return None, [leaf]
        satisfying = [c for c in cands if all(range_satisfies(c["version"], r["range"]) for r in cons[pid])]
        if not satisfying:
            avail_v = _avail_versions(available, pid)
            if pid in installed_map or all(c["installed"] for c in cands):
                leaf = {"type": "installed_conflict", "pack": pid, "constraints": cons[pid], "available_versions": avail_v,
                        "installed_version": installed_map[pid]["version"]}
            else:
                ranges = {r["range"] for r in cons[pid]}
                if len(cons[pid]) > 1 and len(ranges) > 1:
                    leaf = {"type": "constraint_conflict", "pack": pid, "constraints": cons[pid], "available_versions": avail_v}
                else:
                    leaf = {"type": "version_unavailable", "pack": pid, "constraints": cons[pid], "available_versions": avail_v}
            return None, [leaf]
        fails: list[dict] = []
        for cand in satisfying:
            new_assigned = dict(assigned)
            new_assigned[pid] = cand
            new_cons = {k: list(v) for k, v in cons.items()}
            for dep in _cand_deps(cand):
                new_cons.setdefault(dep["pack"], []).append({"from": pid, "range": dep["range"]})
            res, leafs = dfs(new_assigned, new_cons)
            if res is not None:
                return res, []
            fails.extend(leafs)
        return None, fails

    result, leaves = dfs({}, {root_id: []})
    if result is None:
        if not leaves:
            leaves = [{"type": "version_unavailable", "pack": root_id, "constraints": [], "available_versions": _avail_versions(available, root_id)}]
        unique: list[dict] = []
        seen_keys: set[str] = set()
        for leaf in leaves:
            key = canonical_bytes({"t": leaf["type"], "p": leaf["pack"], "c": leaf["constraints"], "v": leaf["installed_version"] if "installed_version" in leaf else None}).decode("utf-8")
            if key not in seen_keys:
                seen_keys.add(key)
                unique.append(leaf)
        conflicts = [_leaf_conflict_entry(x) for x in unique]
        conflict_types = {"installed_conflict", "constraint_conflict"}
        chosen = next((x for x in unique if x["type"] in conflict_types), unique[0])
        code = "NF-RPK-005" if chosen["type"] in conflict_types else "NF-RPK-006"
        reason = {"installed_conflict": "dependency_installed_conflict", "constraint_conflict": "dependency_constraint_conflict",
                  "missing_pack": "dependency_missing", "version_unavailable": "dependency_version_unavailable"}.get(chosen["type"], chosen["type"])
        msg = "安装 %s 被阻止（零写）：%s" % (pack_id, _leaf_reason(chosen))
        _err(code, msg, result=_conflict_result("install", pack_id, reason, msg, conflicts, sd0))

    assigned, _cons = result
    order = _topo_new(sorted(assigned), assigned)
    new_ids = set(order)
    existing_items: dict[str, dict] = {it["id"]: copy.deepcopy(it) for it in state["items"]} if state else {}
    candidate_items = copy.deepcopy(existing_items)
    conflicts_items: list[dict] = []
    per_added: dict[str, list[str]] = {}
    per_shared: dict[str, list[str]] = {}
    for pid in order:
        rec = assigned[pid]["rec"]
        prov = {"pack": pid, "version": rec["version"], "pack_digest": rec["manifest"]["pack_digest"]}
        added: list[str] = []
        shared: list[str] = []
        for iid in sorted(rec["items"]):
            it = rec["items"][iid]
            if iid in candidate_items:
                ex = candidate_items[iid]
                if ex["digest"] != it["digest"]:
                    ex_prov = ex["providers"][0]
                    entry = {
                        "kind": "item_digest_conflict",
                        "reason": "同一 item id 被不同内容提供（digest 不同），拒绝覆盖",
                        "item": iid,
                        "existing_pack": ex_prov["pack"], "existing_version": ex_prov["version"], "existing_digest": ex["digest"],
                        "new_pack": pid, "new_version": rec["version"], "new_digest": it["digest"],
                        "existing": {"pack": ex_prov["pack"], "version": ex_prov["version"], "digest": ex["digest"]},
                        "new": {"pack": pid, "version": rec["version"], "digest": it["digest"]},
                    }
                    conflicts_items.append(entry)
                    continue
                shared.append(iid)
                ex["providers"] = sorted(ex["providers"] + [prov], key=lambda p: (p["pack"], p["version"]))
            else:
                added.append(iid)
                candidate_items[iid] = {"id": iid, "kind": it["kind"], "name": it["name"], "version": it["version"],
                                        "digest": it["digest"], "payload": copy.deepcopy(it["payload"]),
                                        "requires": list(it["requires"]), "providers": [prov]}
        per_added[pid] = added
        per_shared[pid] = shared
    if conflicts_items:
        msg = "安装 %s 被冲突阻止（零写）：%d 个 item id 与已有/同批内容摘要不同（首个：%s，existing %s@%s / new %s@%s）" % (
            pack_id, len(conflicts_items), conflicts_items[0]["item"], conflicts_items[0]["existing_pack"], conflicts_items[0]["existing_version"], conflicts_items[0]["new_pack"], conflicts_items[0]["new_version"])
        _err("NF-RPK-005", msg, result=_conflict_result("install", pack_id, "item_digest_conflict", msg, conflicts_items, sd0))

    # item.requires 必须在最终候选 item 集中存在
    all_item_ids = set(candidate_items)
    req_conflicts: list[dict] = []
    for pid in order:
        rec = assigned[pid]["rec"]
        for iid in sorted(per_added[pid] + per_shared[pid]):
            for req in rec["items"][iid]["requires"]:
                if req not in all_item_ids:
                    entry = {"kind": "item_requires_missing", "reason": "item %s requires 的 item %s 未在已安装/本次安装的 items 中提供" % (iid, req),
                             "item": iid, "requires_item": req, "pack": pid, "version": rec["version"]}
                    req_conflicts.append(entry)
    if req_conflicts:
        msg = "安装 %s 被阻止（零写）：%s" % (pack_id, req_conflicts[0]["reason"])
        _err("NF-RPK-006", msg, result=_conflict_result("install", pack_id, "item_requires_missing", msg, req_conflicts, sd0))

    already = len(order) == 0
    if not already:
        new_state = copy.deepcopy(state) if state else _empty_state()
        new_state.pop("state_digest", None)
        for pid in order:
            rec = assigned[pid]["rec"]
            manifest = rec["manifest"]
            item_ids = sorted(x["id"] for x in manifest["items"])
            entry = {"id": pid, "name": manifest["name"], "version": rec["version"], "pack_digest": manifest["pack_digest"],
                     "installed_at": at_s, "by": by_s, "source": str(rec["dir"]), "source_pack_sha256": rec["raw_sha256"],
                     "source_files": copy.deepcopy(rec["files"]), "dependencies": copy.deepcopy(manifest["dependencies"]),
                     "item_ids": item_ids}
            new_state["installed"].append(entry)
            new_state["history"].append({"seq": len(new_state["history"]) + 1, "action": "install", "pack": pid, "version": rec["version"],
                                         "pack_digest": manifest["pack_digest"], "at": at_s, "by": by_s,
                                         "dependencies": copy.deepcopy(manifest["dependencies"]),
                                         "items_added": sorted(per_added[pid]), "items_shared": sorted(per_shared[pid])})
        new_state["installed"] = sorted(new_state["installed"], key=lambda e: e["id"])
        new_state["items"] = [candidate_items[iid] for iid in sorted(candidate_items)]
        sealed = _write_state(root, new_state)
        state_digest = sealed["state_digest"]
        installed_total = len(sealed["installed"])
        items_total = len(sealed["items"])
        history_count = len(sealed["history"])
    else:
        state_digest = state["state_digest"]  # type: ignore[index]
        installed_total = len(state["installed"])  # type: ignore[index]
        items_total = len(state["items"])  # type: ignore[index]
        history_count = len(state["history"])  # type: ignore[index]

    new_packs = []
    added_all: list[str] = []
    shared_all: list[str] = []
    for pid in order:
        rec = assigned[pid]["rec"]
        new_packs.append({"id": pid, "version": rec["version"], "pack_digest": rec["manifest"]["pack_digest"],
                          "role": "requested" if pid == pack_id else "dependency",
                          "dependencies": copy.deepcopy(rec["manifest"]["dependencies"])})
        added_all.extend(per_added[pid])
        shared_all.extend(per_shared[pid])
    already_installed = [{"id": pid, "version": assigned[pid]["version"],
                          "pack_digest": assigned[pid]["entry"]["pack_digest"] if assigned[pid]["installed"] else assigned[pid]["rec"]["manifest"]["pack_digest"]}
                         for pid in sorted(assigned) if assigned[pid]["installed"]]
    root_cand = assigned[pack_id]
    body = {
        "schema": INSTALL_SCHEMA, "action": "install", "changed": not already, "already": already, "written": not already,
        "pack": pack_id, "version": root_cand["version"],
        "pack_digest": root_cand["entry"]["pack_digest"] if root_cand["installed"] else root_cand["rec"]["manifest"]["pack_digest"],
        "source": str(Path(source).expanduser().resolve()),
        "new_packs": new_packs, "already_installed": already_installed,
        "items": {"added": sorted(added_all), "shared": sorted(shared_all)},
        "installed_total": installed_total, "items_total": items_total, "history_count": history_count,
        "state_digest": state_digest, "at": at_s, "by": by_s,
    }
    return seal_result(body)


# ---------------------------------------------------------------- 查询
def _item_summary(it: dict) -> dict:
    return {"id": it["id"], "kind": it["kind"], "name": it["name"], "version": it["version"], "digest": it["digest"],
            "requires": list(it["requires"]), "providers": copy.deepcopy(it["providers"])}


def _item_full(it: dict) -> dict:
    return {"id": it["id"], "kind": it["kind"], "name": it["name"], "version": it["version"], "digest": it["digest"],
            "payload": copy.deepcopy(it["payload"]), "requires": list(it["requires"]), "providers": copy.deepcopy(it["providers"])}


def _pack_summary(e: dict) -> dict:
    return {"id": e["id"], "name": e["name"], "version": e["version"], "pack_digest": e["pack_digest"],
            "installed_at": e["installed_at"], "by": e["by"], "source": e["source"],
            "dependencies": copy.deepcopy(e["dependencies"]), "item_ids": list(e["item_ids"]),
            "item_count": len(e["item_ids"])}


def _validate_kind_filter(kind: str | None) -> str | None:
    if kind is None:
        return None
    if kind not in KINDS:
        _err("NF-RPK-001", "--kind 必须是 " + "|".join(KINDS) + "，实际：%r" % (kind,), path="$.kind")
    return kind


def list_packs(root: str | Path, *, pack: str | None = None, kind: str | None = None) -> dict:
    if pack is not None and not _pack_id_valid(pack):
        _err("NF-RPK-001", "--pack 必须匹配 ^rpk_...$，实际：%r" % (pack,), path="$.pack")
    kind_f = _validate_kind_filter(kind)
    state = _load_state(root)
    packs_all = state["installed"] if state else []
    items_all = state["items"] if state else []
    packs = [e for e in packs_all if pack is None or e["id"] == pack]
    items = []
    for it in items_all:
        if kind_f is not None and it["kind"] != kind_f:
            continue
        if pack is not None and not any(p["pack"] == pack for p in it["providers"]):
            continue
        items.append(_item_summary(it))
    body = {"schema": LIST_SCHEMA, "count": len(packs), "packs": [_pack_summary(e) for e in packs],
            "items": items, "item_count": len(items), "filters": {"pack": pack, "kind": kind_f},
            "state_digest": _state_digest_or_none(state)}
    return seal_result(body)


def show(root: str | Path, target: str) -> dict:
    if not isinstance(target, str) or not (1 <= len(target) <= 120) or any(ord(c) < 0x20 for c in target):
        _err("NF-RPK-001", "show 目标必须是 1..120 字符 pack id 或 item id", path="$.target")
    state = _load_state(root)
    if state is None:
        _err("NF-RPK-002", "recipe-pack store 为空：未安装任何 pack/item（%s）" % (target,), path="$.target")
    sd = state["state_digest"]
    entry = next((e for e in state["installed"] if e["id"] == target), None)
    if entry is not None:
        items = [_item_full(it) for it in state["items"] if any(p["pack"] == target for p in it["providers"])]
        body = {"schema": SHOW_SCHEMA, "target_kind": "pack", "target": target,
                "pack": _pack_summary(entry), "items": items, "state_digest": sd}
        return seal_result(body)
    it = next((x for x in state["items"] if x["id"] == target), None)
    if it is not None:
        body = {"schema": SHOW_SCHEMA, "target_kind": "item", "target": target, "item": _item_full(it), "state_digest": sd}
        return seal_result(body)
    _err("NF-RPK-002", "未找到已安装的 pack 或 item：%s（用 nf recipe-pack list 查看）" % target, path="$.target")


def search(root: str | Path, query: str, *, kind: str | None = None) -> dict:
    if not isinstance(query, str) or not (1 <= len(query.strip()) <= 100) or any(ord(c) < 0x20 for c in query):
        _err("NF-RPK-001", "search QUERY 必须是 1..100 字符且无控制字符", path="$.query")
    kind_f = _validate_kind_filter(kind)
    q = query.strip().lower()
    state = _load_state(root)
    items_all = state["items"] if state else []
    matches = []
    for it in items_all:
        if kind_f is not None and it["kind"] != kind_f:
            continue
        fields: dict[str, str] = {
            "id": it["id"], "name": it["name"], "kind": it["kind"], "version": it["version"],
            "payload": canonical_bytes(it["payload"]).decode("utf-8"),
        }
        for p in it["providers"]:
            fields["pack:" + p["pack"]] = p["pack"]
        hit = sorted(k for k, v in fields.items() if q in v.lower())
        if hit:
            matches.append({"item": _item_summary(it), "matched_fields": hit})
    matches.sort(key=lambda m: m["item"]["id"])
    body = {"schema": SEARCH_SCHEMA, "query": query, "kind": kind_f, "count": len(matches), "matches": matches,
            "state_digest": _state_digest_or_none(state)}
    return seal_result(body)


# ---------------------------------------------------------------- run（确定性纯 Python）
def _field_value(candidate: Any, field: str) -> tuple[bool, Any]:
    if field.startswith("/"):
        cur: Any = candidate
        for raw in field.split("/")[1:]:
            key = raw.replace("~1", "/").replace("~0", "~")
            if isinstance(cur, dict) and key in cur:
                cur = cur[key]
            elif isinstance(cur, list) and key.isdigit() and int(key) < len(cur):
                cur = cur[int(key)]
            else:
                return False, None
        return True, cur
    if isinstance(candidate, dict) and field in candidate:
        return True, candidate[field]
    return False, None


def _eval_constraint(payload: dict, candidate: Any, cid: str) -> list[dict]:
    kind = payload["kind"]
    field = payload["field"]
    present, val = _field_value(candidate, field)
    issues: list[dict] = []

    def issue(rule: str, expected: Any, actual: Any, message: str, hint: str) -> None:
        issues.append({"constraint_id": cid, "rule": rule, "path": field, "expected": expected, "actual": actual,
                       "message": message[:500], "hint": hint[:300]})

    if kind == "required_field":
        bad = (not present) or val is None or (isinstance(val, str) and not val.strip()) or (isinstance(val, (list, dict)) and len(val) == 0)
        if bad:
            issue(kind, "present", val if present else None, "必填约束 %s 未满足：字段 %s 缺失或为空" % (cid, field), "提供非空字段 " + field)
        return issues
    if kind in LENGTH_KINDS:
        lim = payload["limit"]
        if not present or not isinstance(val, str):
            issue(kind, lim, val if present else None, "约束 %s 未满足：%s 不是可计数的字符串" % (cid, field), "字段 %s 应为字符串" % field)
            return issues
        actual = len(val) if kind in ("max_chars", "min_chars") else len(val.split())
        unit = "字符" if kind in ("max_chars", "min_chars") else "词"
        bad = actual > lim if kind.startswith("max_") else actual < lim
        if bad:
            issue(kind, lim, actual, "约束 %s（%s）未满足：%s 当前 %d 个%s，要求%s %d" % (cid, kind, field, actual, unit, "不超过" if kind.startswith("max_") else "至少", lim), "当前 %d %s vs 限制 %d" % (actual, unit, lim))
        return issues
    if kind == "pattern":
        pat = payload["pattern"]
        if not present or not isinstance(val, str) or re.search(pat, val) is None:
            issue(kind, pat, val if present else None, "约束 %s（pattern）未满足：%s 不匹配 %s" % (cid, field, pat), "让 %s 匹配正则 %s" % (field, pat))
        return issues
    if kind == "enum":
        vals = payload["values"]
        if not present or val not in vals:
            issue(kind, vals, val if present else None, "约束 %s（enum）未满足：%s 不在允许枚举内" % (cid, field), "让 %s 取允许值之一" % field)
        return issues
    return issues


def _read_vars(vars_path: str | Path | None) -> dict | None:
    if vars_path is None:
        return None
    p = Path(vars_path).expanduser()
    try:
        if not p.is_file():
            _err("NF-RPK-001", "--vars 文件不存在或不是普通文件：%s" % p, path="$.vars")
        raw = p.read_bytes()
    except AppError:
        raise
    except OSError as exc:
        _err("NF-RPK-001", "--vars 文件不可读：%s（%s）" % (p, exc), path="$.vars")
    if len(raw) > MAX_VARS_BYTES:
        _err("NF-RPK-001", "--vars 文件超过 %d 字节" % MAX_VARS_BYTES, path="$.vars")
    try:
        value = loads_strict(raw)
    except (JsonParseError, ValueError) as exc:
        _err("NF-RPK-001", "--vars 不是严格 JSON（禁 BOM/重复键/浮点）：%s" % str(exc)[:200], path="$.vars")
    if not isinstance(value, dict):
        _err("NF-RPK-001", "--vars 顶层必须是 JSON 对象", path="$.vars")
    return value


def run(root: str | Path, item_id: str, *, text: str | None = None, vars_path: str | Path | None = None) -> dict:
    """确定性纯 Python 运行已安装 item：recipe→dry-run 计划；template→render+约束校验；constraint→validate；sample→analyze。"""
    if not _item_id_valid(item_id):
        _err("NF-RPK-001", "ITEM 必须是合法 item id（^[a-z][a-z0-9]*(?:[._-][a-z0-9]+)*$），实际：%r" % (item_id,), path="$.item")
    if text is not None and (not isinstance(text, str) or len(text) > MAX_RUN_TEXT):
        _err("NF-RPK-001", "--text 必须是 <=%d 字符字符串" % MAX_RUN_TEXT, path="$.text")
    vars_in = _read_vars(vars_path)
    state = _load_state(root)
    it = next((x for x in state["items"] if x["id"] == item_id), None) if state else None
    if state is None or it is None:
        _err("NF-RPK-002", "未安装 item：%s（先 nf recipe-pack install，或 nf recipe-pack list 查看）" % item_id, path="$.item")
    by_id = {x["id"]: x for x in state["items"]}
    kind = it["kind"]
    payload = it["payload"]
    body: dict = {
        "schema": RUN_SCHEMA,
        "item": {"id": it["id"], "kind": kind, "name": it["name"], "version": it["version"], "digest": it["digest"]},
        "providers": copy.deepcopy(it["providers"]),
        "dry_run": True, "real_ai": False, "real_conversion": False,
    }
    passed: bool | None = None
    if kind == "recipe":
        if text is not None or vars_in is not None:
            _err("NF-RPK-001", "recipe item 的 dry-run 不接受 --text/--vars", path="$.item")
        steps = [{"index": i, "action": s["action"], "detail": s.get("detail"), "would_execute": False} for i, s in enumerate(payload["steps"])]
        mode = "dry_run"
        status = "ok"
        summary = "dry-run：%d 步计划（未执行任何步骤、未调用 AI、无副作用）" % len(steps)
        output = {"steps": steps, "step_count": len(steps), "executed": False}
    elif kind == "template":
        if text is not None:
            _err("NF-RPK-001", "template item 用 --vars 提供占位变量，不接受 --text", path="$.text")
        given = dict(vars_in or {})
        placeholders = list(payload["placeholders"])
        unknown = sorted(set(given) - set(placeholders))
        if unknown:
            _err("NF-RPK-001", "--vars 含未知占位变量：%s（模板占位：%s）" % (", ".join(unknown), ", ".join(placeholders) or "无"), path="$.vars")
        defaults = payload.get("defaults", {})
        for p in placeholders:
            if p in given and not isinstance(given[p], str):
                _err("NF-RPK-001", "--vars.%s 必须是字符串（模板只做纯文本替换）" % p, path="$.vars." + p)
        missing = [p for p in placeholders if p not in given and p not in defaults]
        if missing:
            _err("NF-RPK-001", "模板缺少占位变量：%s（用 --vars 提供或由 payload.defaults 给默认值）" % ", ".join(missing), path="$.vars")
        values = {p: (given[p] if p in given else defaults[p]) for p in placeholders}
        rendered = PLACEHOLDER_RE.sub(lambda m: values[m.group(1)], payload["template"])
        checks: list[dict] = []
        for wid in payload.get("validate_with", []):
            target = by_id.get(wid)
            if target is None:
                _err("NF-RPK-002", "模板 validate_with 引用的约束 item 未安装：%s" % wid, path="$.item")
            if target["kind"] != "constraint":
                _err("NF-RPK-001", "模板 validate_with 只能引用 constraint item：%s 实际 kind=%s" % (wid, target["kind"]), path="$.item")
            candidate = dict(given)
            candidate["text"] = rendered
            issues = _eval_constraint(target["payload"], candidate, wid)
            checks.append({"item": wid, "kind": target["payload"]["kind"], "passed": not issues, "issues": issues})
        passed = all(c["passed"] for c in checks)
        mode = "render"
        status = "passed" if passed else "failed"
        failed_checks = [c["item"] for c in checks if not c["passed"]]
        summary = "render：%d 个占位变量 → %d 字符；约束校验 %d 项，通过 %d 项%s（未调用 AI、非真实格式转换）" % (
            len(placeholders), len(rendered), len(checks), sum(1 for c in checks if c["passed"]),
            "" if passed else "，未通过：" + ", ".join(failed_checks))
        output = {"rendered": rendered, "variables": values, "placeholders": placeholders, "rendered_chars": len(rendered), "checks": checks}
    elif kind == "constraint":
        if vars_in is not None:
            candidate = dict(vars_in)
            if text is not None:
                candidate["text"] = text
        elif text is not None:
            candidate = {"text": text}
        elif "sample" in payload:
            sample = payload["sample"]
            candidate = {"text": sample} if isinstance(sample, str) else copy.deepcopy(sample)
        else:
            _err("NF-RPK-001", "constraint item 需要 --text / --vars，或在 payload.sample 提供默认输入", path="$.item")
        try:
            canonical_bytes(candidate)
        except (CanonicalError, ValueError) as exc:
            _err("NF-RPK-001", "--vars 不可 canonical：%s" % str(exc)[:160], path="$.vars")
        issues = _eval_constraint(payload, candidate, item_id)
        passed = not issues
        mode = "validate"
        status = "passed" if passed else "failed"
        summary = "validate：约束 %s（%s）%s%s" % (item_id, payload["kind"], "通过" if passed else "未通过（%d 条问题）" % len(issues), "；确定性纯 Python，无 AI")
        output = {"candidate": candidate, "passed": passed, "issues": issues, "constraint": copy.deepcopy(payload)}
    else:  # sample
        if vars_in is not None:
            _err("NF-RPK-001", "sample item 的 analyze 不接受 --vars（用 --text 提供待分析文本）", path="$.vars")
        text_in = text if text is not None else payload["text"]
        mode = "analyze"
        status = "ok"
        summary = "analyze：样例 %d 字符 / %d 词 / %d 行；sha256=%s（纯文本统计，无 AI）" % (
            len(text_in), len(text_in.split()), len(text_in.splitlines()), sha256_hex(text_in.encode("utf-8")))
        output = {"chars": len(text_in), "words": len(text_in.split()), "lines": len(text_in.splitlines()),
                  "non_whitespace_chars": sum(1 for ch in text_in if not ch.isspace()),
                  "text_digest": sha256_hex(text_in.encode("utf-8")), "excerpt": text_in[:80], "full_text_included": False}
    body.update({"mode": mode, "status": status, "summary": summary, "output": output})
    if passed is not None:
        body["passed"] = passed
    return seal_result(body)


# ---------------------------------------------------------------- uninstall
def uninstall(root: str | Path, pack_id: str, *, at: str | None = None, by: str | None = None) -> dict:
    """整包卸载：有反向依赖→NF-RPK-007 并列出 dependant；共享 item 只摘除本包 provider。"""
    if not _pack_id_valid(pack_id):
        _err("NF-RPK-001", "PACK 必须匹配 ^rpk_...$，实际：%r" % (pack_id,), path="$.pack")
    at_s = _norm_at(at)
    by_s = _norm_by(by)
    state = _load_state(root)
    if state is None:
        _err("NF-RPK-002", "recipe-pack store 为空：未安装 %s" % pack_id, path="$.pack")
    entry = next((e for e in state["installed"] if e["id"] == pack_id), None)
    if entry is None:
        _err("NF-RPK-002", "未安装 pack：%s（已安装：%s）" % (pack_id, ", ".join(e["id"] for e in state["installed"]) or "无"), path="$.pack")
    sd = state["state_digest"]
    reverse: list[dict] = []
    for e in state["installed"]:
        if e["id"] == pack_id:
            continue
        for dep in e["dependencies"]:
            if dep["pack"] == pack_id:
                reverse.append({"kind": "reverse_dependency", "reason": "已安装 pack %s@%s 依赖 %s（%s）；先卸载依赖方再卸载本包" % (e["id"], e["version"], pack_id, dep["range"]),
                                "dependant_pack": e["id"], "dependant_version": e["version"], "requires_range": dep["range"]})
    if reverse:
        msg = "无法卸载 %s（零写）：仍有 %d 个已安装 pack 依赖它：%s" % (pack_id, len(reverse), ", ".join(x["dependant_pack"] for x in reverse))
        _err("NF-RPK-007", msg, result=_conflict_result("uninstall", pack_id, "reverse_dependency", msg, reverse, sd))

    new_state = copy.deepcopy(state)
    new_state["installed"] = [e for e in new_state["installed"] if e["id"] != pack_id]
    removed: list[str] = []
    retained: list[dict] = []
    new_items: list[dict] = []
    for it in new_state["items"]:
        provs = it["providers"]
        if any(p["pack"] == pack_id for p in provs):
            remaining = [p for p in provs if p["pack"] != pack_id]
            if remaining:
                it["providers"] = remaining
                new_items.append(it)
                retained.append({"item": it["id"], "remaining_providers": copy.deepcopy(remaining)})
            else:
                removed.append(it["id"])
        else:
            new_items.append(it)
    new_state["items"] = new_items
    history_entry = {"seq": len(new_state["history"]) + 1, "action": "uninstall", "pack": pack_id,
                     "version": entry["version"], "pack_digest": entry["pack_digest"], "at": at_s, "by": by_s,
                     "items_removed": sorted(removed), "items_retained_shared": sorted(x["item"] for x in retained)}
    new_state["history"].append(history_entry)
    sealed = _write_state(root, new_state)
    body = {"schema": UNINSTALL_SCHEMA, "action": "uninstall", "pack": pack_id, "version": entry["version"],
            "pack_digest": entry["pack_digest"], "changed": True, "written": True, "blocked": False,
            "removed_items": sorted(removed), "retained_shared_items": sorted(retained, key=lambda x: x["item"]),
            "remaining_packs": sorted(e["id"] for e in sealed["installed"]),
            "history_count": len(sealed["history"]), "state_digest": sealed["state_digest"], "at": at_s, "by": by_s}
    return seal_result(body)
