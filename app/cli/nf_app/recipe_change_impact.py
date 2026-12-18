"""V7-16 改做法前的影响预演（nf-recipe-change-impact/1）纯 Python 引擎。

给出现有 recipe（id/from version）+ 拟议新 recipe 文件或字段 patch（merge patch 对象或 JSON Patch 数组）：
- 只读扫描真实 store：<root>/recipes/*.json（from pin 核对）、<root>/orders/*.json（order.recipe 钉住 from 的版本+digest）、
  <root>/recipe-compositions|recipe-variants|conditional-routes/*.json（引用目标 recipe 的定义 → 经订单全文引用链连到订单；
  连不到订单的定义如实进 unresolved，不虚构订单）、<root>/regression-suites/*.json（recipe_id+recipe_version 绑定的 cases）；
- 受影响订单的产物 = 订单 targets 声明 + runs[].run_dir 下真实文件（sha256 实测）；每个条目带 path/digest/reason/ref；
- sample_diffs：recipe 字段 before/after（复用 core recipe-diff）、每个受影响产物/样例的确定性 preview 摘要差异；
  preview_only=true：不执行新做法、不写新产物字节、不伪造新输出 digest；
- apply 需显式 --confirm + 非空 --reason/--by，且从嵌入式 proposal 对当前 store 重算的 impact 与 preview 完全一致才落改：
  只新增 <root>/recipes/<id>.<to_version>.json（canonical）并写 <root>/recipe-change-impacts/<rci_id>.json 记录；
  旧 recipe 文件与其它 store 零改；stale/tamper/未确认/冲突一律零写；同 preview 重复 apply 幂等 already；
- rerun-plan 只列受影响 orders/samples 及命令（样例命令可直接执行；订单命令需给 --plan），非受影响只给计数；
- verify 复算完整性 + 当前 store freshness；show/list 只读。纯 Python CLI/模块：不新增 Rust op/MCP/Studio。
"""
from __future__ import annotations

import copy
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from . import core
from .canonical import CanonicalError, digest, sha256_hex
from .errors import AppError
from .io_utils import json_bytes, read_json, sha256_file, write_json_atomic
from .paths import schema_dir

IMPACT_SCHEMA = "nf-recipe-change-impact/1"
APPLY_SCHEMA = "nf-recipe-change-impact-apply/1"
APPLY_RESULT_SCHEMA = "nf-recipe-change-impact-apply-result/1"
RERUN_SCHEMA = "nf-recipe-change-impact-rerun-plan/1"
VERIFY_SCHEMA = "nf-recipe-change-impact-verify/1"
SHOW_SCHEMA = "nf-recipe-change-impact-show/1"
LIST_SCHEMA = "nf-recipe-change-impact-list/1"
PREVIEW_SCHEMA_NAME = "nf-recipe-change-impact"
APPLY_SCHEMA_NAME = "nf-recipe-change-impact-apply"
RERUN_SCHEMA_NAME = "nf-recipe-change-impact-rerun-plan"
VERIFY_SCHEMA_NAME = "nf-recipe-change-impact-verify"

RECIPES_DIR = "recipes"
ORDERS_DIR = "orders"
COMPOSITIONS_DIR = "recipe-compositions"
VARIANTS_DIR = "recipe-variants"
ROUTES_DIR = "conditional-routes"
SUITES_DIR = "regression-suites"
IMPACTS_DIR = "recipe-change-impacts"

ID_RE = re.compile(r"^rci_[0-9a-f]{16}$")
HEX64_RE = re.compile(r"^[0-9a-f]{64}$")
VER_RE = re.compile(r"^(0|[1-9][0-9]*)\.([0-9]+)\.([0-9]+)$")

RECIPE_EFFECTIVE_KEYS = (
    "form", "output_presets", "parameter_schema", "constraint_packs", "provider_needs",
    "default_mapping", "style_id", "refs", "overrides", "compat",
)

PREVIEW_ONLY_NOTE = "preview_only：未执行新做法；旧产物文件与其它 store 未改，新输出 digest 需真实重跑后得到，本预演不伪造"


# --------------------------------------------------------------------------- helpers

def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _err(code: str, message: str, *, fix: str | None = None, path: str | None = None, result: Any = None) -> None:
    if fix is None:
        if code == "NF-RCI-001":
            fix = "按 app/schema/recipe-change-impact/*.schema.json 修复文档；不要手改预演/记录文件"
        elif code == "NF-RCI-002":
            fix = "检查 --recipe/--proposal/--patch/--to-version：proposal 必须是 nf-recipe/1 新版本（id 不变、version 大于 from 且不等于 from）"
        elif code == "NF-RCI-003":
            fix = "预演/记录文件被改或摘要不符；不要手改 recipe-change-impacts/；用 nf recipe-change-impact preview 重新生成"
        elif code == "NF-RCI-004":
            fix = "当前 store 已变化，旧预演不再有效；重新运行 nf recipe-change-impact preview 并审阅新的影响范围"
        elif code == "NF-RCI-005":
            fix = "检查 --root 与 ref/--file 路径；nf recipe-change-impact list 查看已落改记录 id"
        elif code == "NF-RCI-006":
            fix = "落改必须显式 --confirm 且 --reason 与 --by 非空；未写任何文件"
        elif code == "NF-RCI-007":
            fix = "目标版本/路径已被占用或与 store 冲突；换一个更高的 to_version 或处理占用文件；未写任何文件"
        elif code == "NF-RCI-008":
            fix = "落改后自检不符或状态冲突；检查 <root>/recipes 与 <root>/recipe-change-impacts 的完整性"
        else:
            fix = "按 nf recipe-change-impact --help 使用"
    raise AppError(code, message=message, fix=fix, path=path, result=result)


def schema_path(name: str) -> Path:
    return schema_dir() / "recipe-change-impact" / name


def _schema_errors(schema_file: str, doc: Any) -> list[dict]:
    try:
        from jsonschema import Draft202012Validator
    except ImportError:  # pragma: no cover
        return []
    try:
        schema = json.loads(schema_path(schema_file).read_text(encoding="utf-8"))
        validator = Draft202012Validator(schema)
    except (OSError, ValueError) as exc:  # pragma: no cover
        return [{"path": "$", "message": f"schema 不可读: {exc}"}]
    errors = sorted(validator.iter_errors(doc), key=lambda e: (list(map(str, e.absolute_path)), e.message))
    out: list[dict] = []
    for err in errors:
        ptr = "$"
        for part in err.absolute_path:
            ptr += f"[{part}]" if isinstance(part, int) else f".{part}"
        out.append({"path": ptr, "message": err.message})
    return out


def _recipe_schema_errors(doc: Any) -> list[str]:
    try:
        from jsonschema import Draft202012Validator
    except ImportError:  # pragma: no cover
        return []
    schema = json.loads((schema_dir() / "nf-recipe.schema.json").read_text(encoding="utf-8"))
    validator = Draft202012Validator(schema)
    errors = sorted(validator.iter_errors(doc), key=lambda e: (list(map(str, e.absolute_path)), e.message))
    out = []
    for err in errors:
        ptr = "$"
        for part in err.absolute_path:
            ptr += f"[{part}]" if isinstance(part, int) else f".{part}"
        out.append(f"{ptr}: {err.message}")
    return out


def _ver_tuple(version: Any) -> tuple[int, int, int] | None:
    if not isinstance(version, str):
        return None
    m = VER_RE.fullmatch(version)
    if not m:
        return None
    return int(m.group(1)), int(m.group(2)), int(m.group(3))


def _load_store(root: Path) -> dict:
    from .recipe_composition import _load_recipe_store
    return _load_recipe_store(Path(root))


def _classify(doc: Any) -> str:
    if not isinstance(doc, dict):
        _err("NF-RCI-001", "文档顶层必须是 JSON object", path="$")
    schema = doc.get("schema")
    if schema == IMPACT_SCHEMA:
        return "preview"
    if schema == APPLY_SCHEMA:
        return "record"
    _err("NF-RCI-001", f"未知文档 schema={schema!r}；只接受 {IMPACT_SCHEMA}（预演）或 {APPLY_SCHEMA}（落改记录）", path="$.schema")
    return ""  # pragma: no cover


def _digest_or_none(value: Any) -> str | None:
    try:
        return digest(value)
    except CanonicalError:
        return None


# --------------------------------------------------------------------------- JSON patch / merge patch

def _ptr_tokens(pointer: Any) -> list[str]:
    if pointer == "":
        return []
    if not isinstance(pointer, str) or not pointer.startswith("/"):
        raise ValueError(f"JSON Pointer 必须以 / 开头: {pointer!r}")
    return [tok.replace("~1", "/").replace("~0", "~") for tok in pointer[1:].split("/")]


def _ptr_get(doc: Any, tokens: list[str]) -> Any:
    cur = doc
    for tok in tokens:
        if isinstance(cur, dict):
            if tok not in cur:
                raise ValueError(f"路径不存在: {tok!r}")
            cur = cur[tok]
        elif isinstance(cur, list):
            if not tok.isdigit() or int(tok) >= len(cur):
                raise ValueError(f"数组下标不存在: {tok!r}")
            cur = cur[int(tok)]
        else:
            raise ValueError(f"路径不存在: {tok!r}")
    return cur


def _ptr_parent(doc: Any, tokens: list[str]) -> tuple[Any, str]:
    if not tokens:
        raise ValueError("空 pointer 没有父节点")
    return _ptr_get(doc, tokens[:-1]), tokens[-1]


def _apply_json_patch(old: Any, ops: list) -> Any:
    cur = copy.deepcopy(old)
    for i, op in enumerate(ops):
        if not isinstance(op, dict):
            raise ValueError(f"patch[{i}] 必须是对象")
        kind = op.get("op")
        pointer = op.get("path")
        tokens = _ptr_tokens(pointer)
        if kind == "test":
            if "value" not in op:
                raise ValueError(f"patch[{i}] test 缺 value")
            try:
                actual = _ptr_get(cur, tokens)
            except ValueError:
                raise ValueError(f"patch[{i}] test 路径不存在: {pointer}")
            if actual != op["value"]:
                raise ValueError(f"patch[{i}] test 失败: {pointer}")
            continue
        if kind in ("add", "replace"):
            if "value" not in op:
                raise ValueError(f"patch[{i}] {kind} 缺 value")
            value = copy.deepcopy(op["value"])
            if not tokens:
                cur = value
                continue
            parent, key = _ptr_parent(cur, tokens)
            if isinstance(parent, dict):
                if kind == "replace" and key not in parent:
                    raise ValueError(f"patch[{i}] replace 目标不存在: {pointer}")
                parent[key] = value
            elif isinstance(parent, list):
                if key == "-":
                    if kind == "replace":
                        raise ValueError(f"patch[{i}] replace 不能用 '-'")
                    parent.append(value)
                elif key.isdigit():
                    idx = int(key)
                    if kind == "add":
                        if idx > len(parent):
                            raise ValueError(f"patch[{i}] add 数组越界: {pointer}")
                        parent.insert(idx, value)
                    else:
                        if idx >= len(parent):
                            raise ValueError(f"patch[{i}] replace 数组越界: {pointer}")
                        parent[idx] = value
                else:
                    raise ValueError(f"patch[{i}] 非法数组下标: {pointer}")
            else:
                raise ValueError(f"patch[{i}] 父节点不是容器: {pointer}")
            continue
        if kind == "remove":
            if not tokens:
                raise ValueError(f"patch[{i}] 不能 remove 根")
            parent, key = _ptr_parent(cur, tokens)
            if isinstance(parent, dict):
                if key not in parent:
                    raise ValueError(f"patch[{i}] remove 目标不存在: {pointer}")
                del parent[key]
            elif isinstance(parent, list):
                if not key.isdigit() or int(key) >= len(parent):
                    raise ValueError(f"patch[{i}] remove 数组越界: {pointer}")
                parent.pop(int(key))
            else:
                raise ValueError(f"patch[{i}] 父节点不是容器: {pointer}")
            continue
        raise ValueError(f"patch[{i}] 不支持的 op: {kind!r}（只接受 add/remove/replace/test）")
    return cur


def _merge_patch(base: Any, patch: Any) -> Any:
    if not isinstance(patch, dict):
        return copy.deepcopy(patch)
    out: dict = copy.deepcopy(base) if isinstance(base, dict) else {}
    for key, value in patch.items():
        if value is None:
            out.pop(key, None)
        elif isinstance(value, dict):
            out[key] = _merge_patch(out.get(key) if isinstance(out.get(key), dict) else {}, value)
        else:
            out[key] = copy.deepcopy(value)
    return out


def _apply_patch(old_doc: dict, patch_obj: Any) -> dict:
    if isinstance(patch_obj, list):
        result = _apply_json_patch(old_doc, patch_obj)
    elif isinstance(patch_obj, dict):
        result = _merge_patch(old_doc, patch_obj)
    else:
        raise ValueError("patch 必须是对象（RFC7386 merge patch）或数组（JSON Patch add/remove/replace/test）")
    if not isinstance(result, dict):
        raise ValueError("patch 结果必须是 recipe 对象")
    return result


# --------------------------------------------------------------------------- proposals

def _normalize_proposal(old_doc: dict, proposal_in: dict, from_version: str) -> tuple[dict, dict, str, str]:
    """→ (normalized_proposal, new_doc, to_version, to_digest)。语义非法 → NF-RCI-002。"""
    if not isinstance(proposal_in, dict):
        _err("NF-RCI-002", "proposal 必须是对象", path="$.proposal")
    kind = proposal_in.get("kind")
    source = proposal_in.get("source") or "inline"
    if source not in ("file", "inline"):
        _err("NF-RCI-002", f"proposal.source 非法: {source!r}", path="$.proposal.source")
    recipe_id = old_doc.get("id")
    if kind == "new-recipe":
        new_doc = copy.deepcopy(proposal_in.get("doc"))
        if not isinstance(new_doc, dict):
            _err("NF-RCI-002", "--proposal 顶层必须是 nf-recipe/1 JSON 对象", path="$.proposal")
        if new_doc.get("id") != recipe_id:
            _err("NF-RCI-002", f"proposal.id={new_doc.get('id')!r} 必须等于现有 recipe id {recipe_id!r}（改 id 是另一个做法，不支持）", path="$.recipe.id")
        to_version = new_doc.get("version")
        tup = _ver_tuple(to_version)
        if tup is None:
            _err("NF-RCI-002", f"proposal.version 非法: {to_version!r}（需 X.Y.Z）", path="$.recipe.to_version")
        if tup <= _ver_tuple(from_version):
            _err("NF-RCI-002", f"新版本必须大于 from_version：from={from_version} to={to_version}（旧版本保留，不允许同版/降级覆盖）", path="$.recipe.to_version")
        new_doc["version"] = to_version
        payload = new_doc
        normalized = {"kind": "new-recipe", "source": source, "digest": "", "doc": new_doc}
    elif kind == "patch":
        patch_obj = copy.deepcopy(proposal_in.get("patch"))
        try:
            new_doc = _apply_patch(old_doc, patch_obj)
        except ValueError as exc:
            _err("NF-RCI-002", f"patch 套用失败: {exc}", path="$.proposal.patch")
        inline_to = proposal_in.get("to_version")
        v = new_doc.get("version")
        if inline_to is None:
            if v == from_version:
                _err("NF-RCI-002", "patch 未改 version 且未给 --to-version；需要新版本 (X.Y.Z > from_version)", path="$.proposal.to_version")
            to_version = v
        else:
            if _ver_tuple(inline_to) is None:
                _err("NF-RCI-002", f"--to-version 非法: {inline_to!r}（需 X.Y.Z）", path="$.proposal.to_version")
            if v not in (from_version, inline_to):
                _err("NF-RCI-002", f"patch 内 version={v!r} 与 --to-version={inline_to!r} 冲突", path="$.proposal.to_version")
            new_doc["version"] = inline_to
            to_version = inline_to
        tup = _ver_tuple(to_version)
        if tup is None or tup <= _ver_tuple(from_version):
            _err("NF-RCI-002", f"新版本必须大于 from_version：from={from_version} to={to_version}（旧版本保留，不允许同版/降级覆盖）", path="$.recipe.to_version")
        if new_doc.get("id") != recipe_id:
            _err("NF-RCI-002", f"patch 不得改变 recipe id（当前 {new_doc.get('id')!r}，原 {recipe_id!r}）", path="$.recipe.id")
        payload = {"patch": patch_obj, "to_version": to_version}
        normalized = {"kind": "patch", "source": source, "digest": "", "patch": patch_obj, "to_version": to_version}
    else:
        _err("NF-RCI-002", f"proposal.kind 非法: {kind!r}（new-recipe 或 patch）", path="$.proposal.kind")
        raise AssertionError  # pragma: no cover
    schema_errors = _recipe_schema_errors(new_doc)
    if schema_errors:
        _err("NF-RCI-002", "拟议新 recipe 不满足 nf-recipe/1 closed schema: " + schema_errors[0], path="$.proposal", result={"schema_errors": schema_errors[:20]})
    if new_doc == old_doc:
        _err("NF-RCI-002", "拟议 recipe 与 from recipe 完全相同（无改动）；不生成空预演", path="$.proposal")
    try:
        to_digest = digest(new_doc)
        proposal_digest = digest(payload)
    except CanonicalError as exc:
        _err("NF-RCI-002", f"proposal 不可 canonical（禁浮点/非法键）: {exc}", path="$.proposal")
        raise AssertionError  # pragma: no cover
    normalized["digest"] = proposal_digest
    return normalized, new_doc, to_version, to_digest


def _extract_proposal(doc: dict) -> dict:
    p = doc["proposal"]
    if p.get("kind") == "new-recipe":
        return {"kind": "new-recipe", "source": p.get("source", "inline"), "doc": copy.deepcopy(p["doc"])}
    return {"kind": "patch", "source": p.get("source", "inline"), "patch": copy.deepcopy(p["patch"]), "to_version": p.get("to_version")}


# --------------------------------------------------------------------------- diff helpers

def _fallback_changes(old: Any, new: Any) -> list[dict]:
    out: list[dict] = []

    def walk(a: Any, b: Any, prefix: str) -> None:
        if isinstance(a, dict) and isinstance(b, dict):
            for key in sorted(set(a) | set(b)):
                p = f"{prefix}.{key}" if prefix else key
                if key not in a:
                    out.append({"path": p, "kind": "added", "old": None, "new": b[key]})
                elif key not in b:
                    out.append({"path": p, "kind": "removed", "old": a[key], "new": None})
                else:
                    walk(a[key], b[key], p)
        elif isinstance(a, list) and isinstance(b, list):
            if a != b:
                n = max(len(a), len(b))
                for i in range(n):
                    p = f"{prefix}.{i}" if prefix else str(i)
                    if i >= len(a):
                        out.append({"path": p, "kind": "added", "old": None, "new": b[i]})
                    elif i >= len(b):
                        out.append({"path": p, "kind": "removed", "old": a[i], "new": None})
                    else:
                        walk(a[i], b[i], p)
        elif a != b or type(a) is not type(b):
            out.append({"path": prefix, "kind": "changed", "old": a, "new": b})

    walk(old, new, "")
    return out


def _recipe_changes(old_doc: dict, new_doc: dict) -> list[dict]:
    try:
        rd = core.call_ok("recipe-diff", {"from": old_doc, "to": new_doc})
        raw = rd.get("changes") if isinstance(rd, dict) else None
        if isinstance(raw, list):
            return raw
    except Exception:  # noqa: BLE001 - core 不可用/失败时用本地确定性 diff 兜底
        pass
    return _fallback_changes(old_doc, new_doc)


def _diff_items(raw_changes: list[dict]) -> list[dict]:
    out: list[dict] = []
    for ch in raw_changes:
        if not isinstance(ch, dict):
            continue
        path = ch.get("path")
        if not isinstance(path, str) or not path:
            path = "$"
        kind = ch.get("kind") if ch.get("kind") in ("added", "removed", "changed") else "changed"
        item: dict = {
            "path": path,
            "change": kind,
            "before": ch.get("old"),
            "after": ch.get("new"),
            "breaking": bool(ch.get("breaking", False)),
        }
        reason = ch.get("reason")
        if isinstance(reason, str) and reason:
            item["reason"] = reason
        out.append(item)
    return out


def _recipe_effective(doc: dict) -> dict:
    out: dict = {}
    for key in RECIPE_EFFECTIVE_KEYS:
        if key in doc:
            out[key] = copy.deepcopy(doc[key])
    return out


def _projection_diff(before: dict, after: dict) -> list[dict]:
    out: list[dict] = []

    def walk(a: Any, b: Any, prefix: str) -> None:
        if isinstance(a, dict) and isinstance(b, dict):
            for key in sorted(set(a) | set(b)):
                p = f"{prefix}.{key}" if prefix else key
                if key not in a:
                    out.append({"path": p, "change": "added", "before": None, "after": b[key], "breaking": True})
                elif key not in b:
                    out.append({"path": p, "change": "removed", "before": a[key], "after": None, "breaking": True})
                else:
                    walk(a[key], b[key], p)
        elif a != b or type(a) is not type(b):
            out.append({"path": prefix, "change": "changed", "before": a, "after": b, "breaking": True})

    walk(before, after, "recipe_effective")
    return out


def _diff_entry(*, kind: str, path: str, before: dict, after: dict, diff: list[dict], requires_rerun: bool,
                order_id: str | None = None, suite_id: str | None = None, example: str | None = None,
                artifact_id: str | None = None) -> dict:
    entry: dict = {
        "kind": kind,
        "path": path,
        "before": before,
        "after": after,
        "diff": diff,
        "preview_only": True,
        "requires_rerun": requires_rerun,
        "before_digest": digest(before),
        "after_digest": digest(after),
        "diff_digest": digest(diff),
    }
    if order_id is not None:
        entry["order_id"] = order_id
    if suite_id is not None:
        entry["suite_id"] = suite_id
    if example is not None:
        entry["example"] = example
    if artifact_id is not None:
        entry["artifact_id"] = artifact_id
    return entry


# --------------------------------------------------------------------------- scan helpers

def _find_string_pointer(value: Any, needle: str, path: str = "$") -> str | None:
    if isinstance(value, str):
        return path if value == needle else None
    if isinstance(value, dict):
        for key in sorted(value):
            found = _find_string_pointer(value[key], needle, f"{path}.{key}")
            if found is not None:
                return found
    elif isinstance(value, list):
        for i, item in enumerate(value):
            found = _find_string_pointer(item, needle, f"{path}[{i}]")
            if found is not None:
                return found
    return None


def _ref_obj(recipe_id: str, version: str, digest_: str, pointer: str, *, via_kind: str | None = None, via_id: str | None = None) -> dict:
    ref: dict = {"recipe_id": recipe_id, "version": version, "digest": digest_, "pointer": pointer}
    if via_kind:
        ref["via_kind"] = via_kind
    if via_id:
        ref["via_id"] = via_id
    return ref


def _unresolved(kind: str, ref: str, path: str, reason: str) -> dict:
    return {"kind": kind, "ref": ref, "path": path, "reason": reason}


def _scan_orders(root: Path, unresolved: list[dict]) -> list[dict]:
    records: list[dict] = []
    orders_dir = root / ORDERS_DIR
    files = sorted(orders_dir.glob("*.json")) if orders_dir.is_dir() else []
    for p in files:
        rel = f"{ORDERS_DIR}/{p.name}"
        try:
            doc = read_json(p)
        except Exception as exc:  # noqa: BLE001
            unresolved.append(_unresolved("store", "orders", rel, f"订单文件不可读/坏 JSON: {exc}"))
            continue
        if not isinstance(doc, dict):
            unresolved.append(_unresolved("store", "orders", rel, "订单文件顶层不是 JSON 对象"))
            continue
        oid = doc.get("id") if isinstance(doc.get("id"), str) and doc.get("id") else p.stem
        if oid != p.stem:
            unresolved.append(_unresolved("order_ref", str(oid), rel, f"订单文件名 {p.stem} 与订单 id {oid} 不符；不据此列受影响"))
            continue
        dg = _digest_or_none(doc)
        if dg is None:
            unresolved.append(_unresolved("store", str(oid), rel, "订单不可 canonical（浮点/非法键），无法给 digest 证据"))
            continue
        records.append({"order_id": oid, "path": rel, "doc": doc, "digest": dg})
    records.sort(key=lambda r: (r["order_id"], r["path"]))
    return records


def _scan_dependents(root: Path, recipe_id: str, from_version: str, from_digest: str,
                     unresolved: list[dict]) -> tuple[list[dict], dict[str, dict]]:
    dependents: list[dict] = []
    scanned = {"compositions": 0, "variants": 0, "routes": 0}

    def load_dir(dirname: str, schema_value: str) -> list[tuple[Path, str, dict]]:
        d = root / dirname
        files = sorted(d.glob("*.json")) if d.is_dir() else []
        out: list[tuple[Path, str, dict]] = []
        for p in files:
            rel = f"{dirname}/{p.name}"
            try:
                doc = read_json(p)
            except Exception as exc:  # noqa: BLE001
                unresolved.append(_unresolved("store", dirname, rel, f"文件不可读/坏 JSON: {exc}"))
                continue
            if not isinstance(doc, dict) or doc.get("schema") != schema_value:
                unresolved.append(_unresolved("store", dirname, rel, f"不是 {schema_value}，跳过（不据此判受影响）"))
                continue
            out.append((p, rel, doc))
        return out

    # --- compositions
    for _p, rel, doc in load_dir(COMPOSITIONS_DIR, "nf-recipe-composition/1"):
        scanned["compositions"] += 1
        cid = doc.get("id") if isinstance(doc.get("id"), str) else ""
        if not cid or not isinstance(doc.get("components"), list):
            unresolved.append(_unresolved("store", "composition", rel, "组合缺字符串 id 或 components 数组，无法核对引用"))
            continue
        hit = None
        partial = None
        for ci, comp in enumerate(doc["components"]):
            if not isinstance(comp, dict) or comp.get("recipe_id") != recipe_id:
                continue
            rv, rd = comp.get("recipe_version"), comp.get("recipe_digest")
            if rv == from_version:
                hit = (ci, comp)
                break
            if rd == from_digest:
                partial = (ci, comp)
        if hit:
            ci, comp = hit
            dm = comp.get("recipe_digest") == from_digest
            dependents.append({
                "kind": "composition", "id": cid, "path": rel, "digest": digest(doc),
                "reason": f"组合 {cid} 的 component step_id={comp.get('step_id')} 钉住目标 recipe {recipe_id}@{from_version}（" + ("digest 匹配" if dm else "version 相同但 component digest 与 store 旧版不同，需核对") + "）",
                "ref": _ref_obj(recipe_id, from_version, from_digest, f"$.components[{ci}]"),
                "linked_orders": [],
            })
        elif partial:
            ci, comp = partial
            unresolved.append(_unresolved("dependent_ref", f"composition:{cid}", rel,
                f"components[{ci}] 对 {recipe_id} 的 recipe_version/recipe_digest 与 from 引用仅部分相符（version={comp.get('recipe_version')}, digest={comp.get('recipe_digest')}）；不列受影响"))

    # --- variants
    for _p, rel, doc in load_dir(VARIANTS_DIR, "nf-recipe-variant/1"):
        scanned["variants"] += 1
        vid = doc.get("id") if isinstance(doc.get("id"), str) else ""
        base = doc.get("base")
        if not vid or not isinstance(base, dict):
            unresolved.append(_unresolved("store", "variant", rel, "变体缺字符串 id 或 base 对象，无法核对引用"))
            continue
        if base.get("recipe_id") != recipe_id:
            continue
        rv, rd = base.get("version"), base.get("digest")
        if rv == from_version:
            dm = rd == from_digest
            dependents.append({
                "kind": "variant", "id": vid, "path": rel, "digest": digest(doc),
                "reason": f"变体 {vid} 的 base 钉住目标 recipe {recipe_id}@{from_version}（" + ("digest 匹配" if dm else "version 相同但 base digest 与 store 旧版不同，需核对") + "）；变体 overrides 仍以旧基础派生",
                "ref": _ref_obj(recipe_id, from_version, from_digest, "$.base"),
                "linked_orders": [],
            })
        elif rd == from_digest:
            unresolved.append(_unresolved("dependent_ref", f"variant:{vid}", rel,
                f"base 的 digest 与 from 相同但 version={rv} 不同（pin 自相矛盾）；不列受影响"))

    # --- conditional routes (choose may be loose: recipe_id only)
    for _p, rel, doc in load_dir(ROUTES_DIR, "nf-conditional-route/1"):
        scanned["routes"] += 1
        rid = doc.get("id") if isinstance(doc.get("id"), str) else ""
        if not rid or not isinstance(doc.get("rules"), list):
            unresolved.append(_unresolved("store", "route", rel, "路由缺字符串 id 或 rules 数组，无法核对引用"))
            continue
        hit = None
        partial = None
        candidates: list[tuple[str, Any]] = [(f"$.rules[{i}].choose", r.get("choose")) for i, r in enumerate(doc["rules"]) if isinstance(r, dict)]
        candidates.append(("$.default", doc.get("default")))
        for pointer, choose in candidates:
            if not isinstance(choose, dict) or choose.get("recipe_id") != recipe_id:
                continue
            rv, rd = choose.get("recipe_version"), choose.get("recipe_digest")
            if rv is not None and rv != from_version:
                continue
            if rd is not None and rd != from_digest:
                if rv == from_version:
                    hit = hit or (pointer, choose)
                else:
                    partial = partial or (pointer, choose)
                continue
            hit = hit or (pointer, choose)
        if hit:
            pointer, choose = hit
            pinned = (choose.get("recipe_version") == from_version and choose.get("recipe_digest") == from_digest)
            how = "钉住 version+digest" if pinned else "未完整钉住 version/digest（loose 引用），目标 id 的改动可能影响该分支"
            dependents.append({
                "kind": "route", "id": rid, "path": rel, "digest": digest(doc),
                "reason": f"路由 {rid} 的 {pointer} 引用目标 recipe {recipe_id}@{from_version}（{how}）",
                "ref": _ref_obj(recipe_id, from_version, from_digest, pointer),
                "linked_orders": [],
            })
        elif partial:
            pointer, choose = partial
            unresolved.append(_unresolved("dependent_ref", f"route:{rid}", rel,
                f"{pointer} 对 {recipe_id} 的 recipe_digest 与 from 不符（version={choose.get('recipe_version')}, digest={choose.get('recipe_digest')}），无法确认受影响；不列受影响"))

    dependents.sort(key=lambda d: (d["kind"], d["id"], d["path"]))
    return dependents, scanned


def _artifact_entries(root: Path, order: dict, unresolved: list[dict]) -> list[dict]:
    oid = order["order_id"]
    order_rel = order["path"]
    doc = order["doc"]
    out: list[dict] = []

    targets = doc.get("targets")
    if isinstance(targets, list):
        for i, tgt in enumerate(targets):
            if not isinstance(tgt, dict):
                unresolved.append(_unresolved("artifact", f"{oid}:targets[{i}]", order_rel, f"targets[{i}] 不是对象，无法核对受影响产物"))
                continue
            dg = _digest_or_none(tgt)
            if dg is None:
                unresolved.append(_unresolved("artifact", f"{oid}:targets[{i}]", order_rel, f"targets[{i}] 不可 canonical，无法给 digest"))
                continue
            out.append({
                "kind": "target", "id": f"{oid}:target:{i}", "path": order_rel, "order_id": oid, "digest": dg,
                "reason": f"受影响订单 {oid} 的 targets[{i}] 声明产物（form={tgt.get('form')!r}, format={tgt.get('format')!r}, profile={tgt.get('profile')!r}）；recipe 改动后该交付物输出可能改变",
                "ref": f"$.targets[{i}]",
            })

    run_files = 0
    runs = doc.get("runs")
    if isinstance(runs, list):
        for k, run in enumerate(runs):
            if not isinstance(run, dict):
                unresolved.append(_unresolved("artifact", f"{oid}:runs[{k}]", order_rel, f"runs[{k}] 不是对象，无法核对产物"))
                continue
            run_id = run.get("run_id") if isinstance(run.get("run_id"), str) else f"runs[{k}]"
            run_dir = run.get("run_dir")
            if not isinstance(run_dir, str) or not run_dir.strip():
                unresolved.append(_unresolved("artifact", f"{oid}:run:{run_id}", order_rel, "run 缺字符串 run_dir，无法核对产物"))
                continue
            rd_path = Path(run_dir)
            if rd_path.is_absolute() or ".." in rd_path.parts:
                unresolved.append(_unresolved("artifact", f"{oid}:run:{run_id}", order_rel, f"run_dir 非 root 内相对路径: {run_dir!r}；不越界扫描"))
                continue
            rd_rel = rd_path.as_posix().rstrip("/")
            rd_abs = root / rd_path
            try:
                rd_abs.resolve().relative_to(root)
            except (ValueError, OSError):
                unresolved.append(_unresolved("artifact", f"{oid}:run:{run_id}", order_rel, f"run_dir 解析后越出 root: {run_dir!r}"))
                continue
            if not rd_abs.is_dir():
                unresolved.append(_unresolved("artifact", f"{oid}:run:{run_id}", rd_rel, "run_dir 不存在，无法核对产物文件（未伪造）"))
                continue
            files = sorted(f for f in rd_abs.rglob("*") if f.is_file())
            per_run = 0
            for f in files:
                sub = f.relative_to(rd_abs).as_posix()
                if sub in ("plan.json", "run.json"):
                    continue
                rel_file = f"{rd_rel}/{sub}"
                try:
                    sha = sha256_file(f)
                except OSError as exc:
                    unresolved.append(_unresolved("artifact", f"{oid}:run:{run_id}:{sub}", rel_file, f"产物文件不可读: {exc}"))
                    continue
                if sub == "result.md":
                    akind = "run_result"
                elif sub == "result.meta.json":
                    akind = "run_meta"
                elif sub == "provenance.json":
                    akind = "provenance"
                elif sub.startswith("result"):
                    akind = "run_output"
                else:
                    akind = "run_file"
                out.append({
                    "kind": akind, "id": f"{run_id}:{sub}", "path": rel_file, "order_id": oid, "digest": sha,
                    "reason": f"由受影响订单 {oid} 的 run {run_id}（run_dir={rd_rel}）产出/记录的真实文件（sha256 实测）；recipe 改动后需重跑才会得到新输出",
                    "ref": f"$.runs[{k}].run_dir/{sub}",
                })
                per_run += 1
                run_files += 1
            if per_run == 0:
                unresolved.append(_unresolved("artifact", f"{oid}:run:{run_id}", rd_rel, "run_dir 存在但仅有 plan.json/run.json 或无可核对产物文件；不虚构产物"))

    if not targets and not runs:
        unresolved.append(_unresolved("artifact", oid, order_rel, "受影响订单未声明 targets 且无 runs，无法定位受影响产物（未虚构）"))

    out.sort(key=lambda a: (a["order_id"], a["path"], a["ref"], a["id"]))
    return out


def _scan_suites(root: Path, recipe_id: str, from_version: str, unresolved: list[dict]) -> tuple[list[dict], dict[str, dict]]:
    samples: list[dict] = []
    meta: dict[tuple[str, str], dict] = {}
    suites_dir = root / SUITES_DIR
    files = sorted(suites_dir.glob("*.json")) if suites_dir.is_dir() else []
    scanned = 0
    for p in files:
        rel = f"{SUITES_DIR}/{p.name}"
        try:
            doc = read_json(p)
        except Exception as exc:  # noqa: BLE001
            unresolved.append(_unresolved("store", "regression-suites", rel, f"回归套件不可读/坏 JSON: {exc}"))
            continue
        if not isinstance(doc, dict) or doc.get("schema") != "nf-regression-suite/1":
            unresolved.append(_unresolved("store", "regression-suites", rel, "不是 nf-regression-suite/1，跳过（不据此判受影响）"))
            continue
        scanned += 1
        sid = doc.get("id") if isinstance(doc.get("id"), str) and doc.get("id") else p.stem
        if doc.get("recipe_id") != recipe_id:
            continue
        rv = doc.get("recipe_version")
        if rv != from_version:
            if rv is None:
                unresolved.append(_unresolved("sample_ref", f"suite:{sid}", rel, f"套件 recipe_id={recipe_id} 但缺 recipe_version，无法确认是否绑旧版；不列受影响"))
            continue
        full_digest = _digest_or_none(doc)
        suite_body_digest = _digest_or_none({k: v for k, v in doc.items() if k != "suite_digest"})
        if full_digest is None or suite_body_digest is None:
            unresolved.append(_unresolved("store", f"suite:{sid}", rel, "回归套件不可 canonical，无法给 digest 证据；不列受影响"))
            continue
        cases = doc.get("cases")
        if not isinstance(cases, list) or not cases:
            unresolved.append(_unresolved("sample_ref", f"suite:{sid}", rel, "套件绑定了旧 recipe 但没有任何 case；无受影响样例可列"))
            continue
        for i, case in enumerate(cases):
            if not isinstance(case, dict):
                unresolved.append(_unresolved("store", f"suite:{sid}:cases[{i}]", rel, f"cases[{i}] 不是对象，无法核对样例"))
                continue
            case_id = case.get("id") if isinstance(case.get("id"), str) and case.get("id") else f"cases[{i}]"
            cd = _digest_or_none(case)
            if cd is None:
                unresolved.append(_unresolved("sample_ref", f"suite:{sid}:{case_id}", rel, "case 不可 canonical，无法给 digest 证据；不列受影响"))
                continue
            sample = {
                "suite_id": sid, "example": case_id, "path": rel,
                "digest": full_digest, "suite_digest": suite_body_digest, "case_digest": cd, "case_index": i,
                "reason": f"回归套件 {sid}@{doc.get('version')} 绑定 recipe {recipe_id}@{from_version}；case {case_id} 的输入与期望摘要基于旧做法",
                "ref": f"$.cases[{i}]",
            }
            samples.append(sample)
            meta[(sid, case_id)] = {"suite_doc": doc, "case": case, "sample": sample}
    samples.sort(key=lambda s: (s["suite_id"], s["case_index"], s["example"]))
    return samples, {"scanned": scanned, "meta": meta}


# --------------------------------------------------------------------------- build impact

def _build_impact(root: Path, recipe_id: str, from_version: str | None, proposal_in: dict,
                  *, allow_existing_target: bool = False) -> dict:
    root = Path(root).resolve()
    if not isinstance(recipe_id, str) or not recipe_id.strip():
        _err("NF-RCI-002", "--recipe 必须是非空 recipe id", path="$.recipe.id")
    store = _load_store(root)
    bucket = store["index"].get(recipe_id)
    if not bucket:
        _err("NF-RCI-005", f"recipe store 中不存在 recipe id {recipe_id!r}（扫描 {store.get('files', 0)} 个 recipes/*.json）", path="$.recipe.id")
    if from_version is None:
        candidates = [v for v in bucket if _ver_tuple(v) is not None]
        if not candidates:
            _err("NF-RCI-005", f"recipe {recipe_id} 在 store 中没有有效版本", path="$.recipe.from_version")
        from_version = max(candidates, key=_ver_tuple)
    if not isinstance(from_version, str) or _ver_tuple(from_version) is None:
        _err("NF-RCI-002", f"--from-version 非法: {from_version!r}（需 X.Y.Z）", path="$.recipe.from_version")
    entry = bucket.get(from_version)
    if entry is None:
        if (recipe_id, from_version) in store.get("invalid", {}):
            _err("NF-RCI-002", f"recipe {recipe_id}@{from_version} 文件存在但不满足 nf-recipe/1/被改坏；不据此预演", path="$.recipe.from_version")
        _err("NF-RCI-005", f"recipe {recipe_id} 在 store 中不存在版本 {from_version}（现有版本: {', '.join(sorted(bucket))}）", path="$.recipe.from_version")
    if entry.get("conflict"):
        _err("NF-RCI-002", f"recipe {recipe_id}@{from_version} 在 store 中有冲突副本（digest 不同）: {entry.get('conflict')}", path="$.recipe.from_version")
    old_doc = entry["doc"]
    from_digest = entry["digest"]
    from_path = entry["path"]

    normalized, new_doc, to_version, to_digest = _normalize_proposal(old_doc, proposal_in, from_version)
    proposal_digest = normalized["digest"]

    # target version/path existence
    existing = bucket.get(to_version)
    existing_target_used = False
    default_rel = f"{RECIPES_DIR}/{recipe_id}.{to_version}.json"
    if existing is not None:
        if existing.get("conflict"):
            _err("NF-RCI-007", f"目标版本 {recipe_id}@{to_version} 在 store 中有冲突副本: {existing.get('conflict')}", path="$.recipe.to_version")
        if allow_existing_target and existing["digest"] == to_digest and existing["doc"] == new_doc:
            to_path = existing["path"]
            existing_target_used = True
        elif existing["digest"] == to_digest and existing["doc"] == new_doc:
            _err("NF-RCI-007", f"目标版本 {recipe_id}@{to_version} 已存在于 {existing['path']}（同内容）；该改动已落库，无需再 preview/apply", path="$.recipe.to_version")
        else:
            _err("NF-RCI-007", f"目标版本 {recipe_id}@{to_version} 已被占用且内容不同（{existing['path']}, digest={existing['digest'][:12]}…）；拒绝覆盖/同版异内容", path="$.recipe.to_version")
    else:
        to_path = default_rel
        target_abs = root / default_rel
        if target_abs.exists():
            same = False
            if allow_existing_target:
                try:
                    existing_doc = read_json(target_abs)
                except Exception:  # noqa: BLE001
                    existing_doc = None
                same = isinstance(existing_doc, dict) and existing_doc == new_doc and _digest_or_none(existing_doc) == to_digest
            if not same:
                _err("NF-RCI-007", f"目标版本路径已存在不同内容/坏文件: {default_rel}；拒绝覆盖，保留旧原文", path="$.recipe.to_version")

    raw_changes = _recipe_changes(old_doc, new_doc)
    diff_items = _diff_items(raw_changes)
    changed_paths = sorted({it["path"] for it in diff_items})

    unresolved: list[dict] = []
    order_records = _scan_orders(root, unresolved)
    dependents, dep_scanned = _scan_dependents(root, recipe_id, from_version, from_digest, unresolved)
    suites, suite_meta = _scan_suites(root, recipe_id, from_version, unresolved)

    affected_orders: dict[str, dict] = {}
    for orec in order_records:
        ref = orec["doc"].get("recipe")
        if not isinstance(ref, dict) or ref.get("id") != recipe_id:
            continue
        rv, rd = ref.get("version"), ref.get("digest")
        if rv == from_version:
            pin_match = rd == from_digest
            reason = (f"order.recipe 引用目标 recipe {recipe_id}@{from_version}（version 与 digest 均匹配 store 旧版）"
                      if pin_match else
                      f"order.recipe 引用目标 recipe {recipe_id}@{from_version}（version 相同；pin digest={rd} 与 store 旧版 digest 不同，pin 需核对；仍按受影响列）")
            affected_orders[orec["order_id"]] = {
                "order_id": orec["order_id"], "path": orec["path"], "digest": orec["digest"],
                "reason": reason, "pin_digest_match": pin_match,
                "ref": _ref_obj(recipe_id, from_version, from_digest, "$.recipe"),
            }
        elif rd == from_digest:
            unresolved.append(_unresolved("order_ref", orec["order_id"], orec["path"],
                f"order.recipe 的 digest 与 from 相同但 version={rv} 不同（pin 自相矛盾）；未列 affected"))

    # dependent → orders linkage: scan order docs for the dependent id (real string reference anywhere in the order)
    order_by_id = {o["order_id"]: o for o in order_records}
    for dep in dependents:
        for orec in order_records:
            ptr = _find_string_pointer(orec["doc"], dep["id"])
            if ptr is None:
                continue
            dep["linked_orders"].append({"order_id": orec["order_id"], "pointer": ptr})
            if orec["order_id"] not in affected_orders:
                kind_cn = {"composition": "组合", "variant": "变体", "route": "路由"}[dep["kind"]]
                affected_orders[orec["order_id"]] = {
                    "order_id": orec["order_id"], "path": orec["path"], "digest": orec["digest"],
                    "reason": f"订单内嵌引用 {dep['kind']} {dep['id']}（{ptr}）；该{kind_cn}引用目标 recipe {recipe_id}@{from_version}（{dep['reason']}）",
                    "ref": _ref_obj(recipe_id, from_version, from_digest, ptr, via_kind=dep["kind"], via_id=dep["id"]),
                }
        if not dep["linked_orders"]:
            unresolved.append(_unresolved("dependent_order_link", f"{dep['kind']}:{dep['id']}", dep["path"],
                f"未发现引用该{dep['kind']}的订单（orders/*.json 全文扫描无此 id）；受影响定义列在 affected_dependents，不虚构受影响订单/产物/样例"))
    dependents.sort(key=lambda d: (d["kind"], d["id"], d["path"]))
    for dep in dependents:
        dep["linked_orders"].sort(key=lambda x: (x["order_id"], x["pointer"]))

    ordered_orders = sorted(affected_orders.values(), key=lambda o: (o["order_id"], o["path"]))

    affected_artifacts: list[dict] = []
    for ao in ordered_orders:
        orec = order_by_id[ao["order_id"]]
        affected_artifacts.extend(_artifact_entries(root, orec, unresolved))
    affected_artifacts.sort(key=lambda a: (a["order_id"], a["path"], a["ref"], a["id"]))

    # sample_diffs: recipe fields, then artifacts, then samples
    eff_old = _recipe_effective(old_doc)
    eff_new = _recipe_effective(new_doc)
    base_diff: list[dict] = [
        {"path": "recipe_ref.version", "change": "changed", "before": from_version, "after": to_version, "breaking": True},
        {"path": "recipe_ref.digest", "change": "changed", "before": from_digest, "after": to_digest, "breaking": True},
    ]
    projection_diff = _projection_diff(eff_old, eff_new)
    ref_from = {"id": recipe_id, "version": from_version, "digest": from_digest}
    ref_to = {"id": recipe_id, "version": to_version, "digest": to_digest}

    sample_diffs: list[dict] = []
    sample_diffs.append(_diff_entry(
        kind="recipe-fields", path=from_path,
        before={"recipe": old_doc}, after={"recipe": new_doc}, diff=diff_items, requires_rerun=False,
    ))
    for art in affected_artifacts:
        art_view = {k: art[k] for k in ("kind", "id", "path", "order_id", "digest", "ref")}
        produced_kind = "canonical_target_digest" if art["kind"] == "target" else "file_sha256"
        before = {
            "artifact": art_view, "recipe_ref": ref_from, "recipe_effective": copy.deepcopy(eff_old),
            "output_digest": art["digest"], "output_digest_kind": produced_kind,
        }
        after = {
            "artifact": art_view, "recipe_ref": ref_to, "recipe_effective": copy.deepcopy(eff_new),
            "output_digest": None, "requires_rerun": True, "note": PREVIEW_ONLY_NOTE,
        }
        diff = base_diff + projection_diff + [
            {"path": "output_digest", "change": "recompute_after_rerun", "before": art["digest"], "after": None, "breaking": True,
             "reason": "未执行新做法；新输出 digest 必须真实重跑后得到，预演不伪造"},
        ]
        sample_diffs.append(_diff_entry(
            kind="artifact-output", path=art["path"], before=before, after=after, diff=diff, requires_rerun=True,
            order_id=art["order_id"], artifact_id=art["id"],
        ))
    for sm in suites:
        m = suite_meta["meta"][(sm["suite_id"], sm["example"])]
        suite_doc = m["suite_doc"]
        case = m["case"]
        suite_view = {"id": sm["suite_id"], "version": suite_doc.get("version"), "digest": sm["suite_digest"], "path": sm["path"]}
        example_view = {
            "id": sm["example"], "kind": case.get("kind"), "case_digest": sm["case_digest"],
            "input_digest": case.get("input_digest"), "covers": case.get("covers", []),
        }
        before = {
            "suite": suite_view, "example": example_view, "recipe_ref": ref_from,
            "recipe_effective": copy.deepcopy(eff_old), "input": copy.deepcopy(case.get("input")),
            "expected": copy.deepcopy(case.get("expected")),
        }
        after = {
            "suite": suite_view, "example": example_view, "recipe_ref": ref_to,
            "recipe_effective": copy.deepcopy(eff_new), "input": copy.deepcopy(case.get("input")),
            "expected": None,
            "expected_preview": {
                "status": "recompute_after_rerun", "before_expected": copy.deepcopy(case.get("expected")),
                "new_expected_digest": None,
                "note": "preview_only：期望摘要基于旧做法；新 expected 必须真实重跑后重算，本预演不伪造新输出/新 digest",
            },
        }
        diff = base_diff + projection_diff + [
            {"path": "expected", "change": "recompute_after_rerun", "before": copy.deepcopy(case.get("expected")), "after": None, "breaking": True,
             "reason": "期望摘要需真实重跑后重算；预演不伪造"},
        ]
        sample_diffs.append(_diff_entry(
            kind="sample-expected", path=sm["path"], before=before, after=after, diff=diff, requires_rerun=True,
            suite_id=sm["suite_id"], example=sm["example"],
        ))

    unresolved.sort(key=lambda u: (u["kind"], u["path"], u["ref"], u["reason"]))

    impact: dict = {
        "schema": IMPACT_SCHEMA,
        "preview_only": True,
        "recipe": {
            "id": recipe_id, "from_version": from_version, "from_digest": from_digest, "from_path": from_path,
            "to_version": to_version, "to_digest": to_digest, "to_path": to_path,
        },
        "proposal": normalized,
        "proposal_digest": proposal_digest,
        "changed_paths": changed_paths,
        "affected_orders": ordered_orders,
        "affected_dependents": dependents,
        "affected_artifacts": affected_artifacts,
        "affected_samples": suites,
        "unresolved": unresolved,
        "sample_diffs": sample_diffs,
        "summary": {
            "changed_paths": len(changed_paths),
            "affected_orders": len(ordered_orders),
            "affected_dependents": len(dependents),
            "affected_artifacts": len(affected_artifacts),
            "affected_samples": len(suites),
            "unresolved": len(unresolved),
            "sample_diffs": len(sample_diffs),
            # 落改后复算/verify 时 store 多出刚写的新版本文件；扣掉它才能还原“改前”的扫描计数
            "scanned_recipes": max(0, store.get("files", 0) - (1 if existing_target_used else 0)),
            "scanned_orders": len(order_records),
            "scanned_compositions": dep_scanned["compositions"],
            "scanned_variants": dep_scanned["variants"],
            "scanned_routes": dep_scanned["routes"],
            "scanned_suites": suite_meta["scanned"],
        },
    }
    body = {k: v for k, v in impact.items() if k not in ("id", "impact_digest")}
    try:
        dg = digest(body)
    except CanonicalError as exc:
        _err("NF-RCI-002", f"预演内容不可 canonical（禁浮点/非法键）: {exc}")
        raise AssertionError  # pragma: no cover
    impact["impact_digest"] = dg
    impact["id"] = "rci_" + dg[:16]
    errs = _schema_errors(f"{PREVIEW_SCHEMA_NAME}.schema.json", impact)
    if errs:  # pragma: no cover - 内部不变量
        _err("NF-RCI-001", f"预演产物未过 {IMPACT_SCHEMA} closed schema 自检: {errs[0]['path']}: {errs[0]['message']}", result={"errors": errs[:20]})
    return impact


def preview_impact(root: Any, recipe_id: str, *, from_version: str | None = None, proposal: Any = None, patch: Any = None,
                   to_version: str | None = None, source: str = "inline") -> dict:
    if (proposal is None) == (patch is None):
        _err("NF-RCI-002", "必须且只能给 --proposal（完整新 recipe）或 --patch（字段 patch）之一", path="$.proposal")
    if proposal is not None:
        pin = {"kind": "new-recipe", "source": source, "doc": proposal}
    else:
        pin = {"kind": "patch", "source": source, "patch": patch, "to_version": to_version}
    return _build_impact(Path(root), recipe_id, from_version, pin)


# --------------------------------------------------------------------------- integrity

def _verify_preview_integrity(doc: Any) -> None:
    if not isinstance(doc, dict):
        _err("NF-RCI-001", "预演文档顶层必须是 JSON object", path="$")
    declared = doc.get("impact_digest")
    computed = _digest_or_none({k: v for k, v in doc.items() if k not in ("id", "impact_digest")})
    if computed is None:
        _err("NF-RCI-001", "预演文档不可 canonical（含浮点/非法键）", path="$")
    if declared != computed:
        _err("NF-RCI-003", f"impact_digest / 预演内容 tamper：声明={declared!r} 复算={computed}", path="$.impact_digest")
    errs = _schema_errors(f"{PREVIEW_SCHEMA_NAME}.schema.json", doc)
    if errs:
        _err("NF-RCI-001", f"预演不满足 {IMPACT_SCHEMA} closed schema: {errs[0]['path']}: {errs[0]['message']}", path=errs[0]["path"], result={"errors": errs[:20]})
    if doc.get("id") != "rci_" + str(declared)[:16]:
        _err("NF-RCI-003", f"预演 id 与 impact_digest 派生不符：id={doc.get('id')!r} 期望 rci_{str(declared)[:16]}", path="$.id")
    prop = doc["proposal"]
    if prop["kind"] == "new-recipe":
        payload: Any = prop["doc"]
        if doc["proposal_digest"] != prop["digest"] or _digest_or_none(payload) != prop["digest"]:
            _err("NF-RCI-003", "proposal_digest 与嵌入的 proposal 文档不一致（被改/不自洽）", path="$.proposal_digest")
        if (prop["doc"].get("id") != doc["recipe"]["id"] or prop["doc"].get("version") != doc["recipe"]["to_version"]
                or _digest_or_none(payload) != doc["recipe"]["to_digest"]):
            _err("NF-RCI-003", "嵌入 proposal 的 id/version/digest 与 recipe.to_* 不一致（被改/不自洽）", path="$.proposal")
    else:
        payload = {"patch": prop["patch"], "to_version": prop["to_version"]}
        if doc["proposal_digest"] != prop["digest"] or _digest_or_none(payload) != prop["digest"]:
            _err("NF-RCI-003", "proposal_digest 与嵌入的 patch/to_version 不一致（被改/不自洽）", path="$.proposal_digest")
        if prop["to_version"] != doc["recipe"]["to_version"]:
            _err("NF-RCI-003", "proposal.to_version 与 recipe.to_version 不一致（被改/不自洽）", path="$.proposal.to_version")


def _verify_record_integrity(record: Any) -> None:
    if not isinstance(record, dict):
        _err("NF-RCI-001", "落改记录顶层必须是 JSON object", path="$")
    declared = record.get("receipt_digest")
    computed = _digest_or_none({k: v for k, v in record.items() if k != "receipt_digest"})
    if computed is None:
        _err("NF-RCI-001", "落改记录不可 canonical", path="$")
    if declared != computed:
        _err("NF-RCI-003", f"receipt_digest / 记录 tamper：声明={declared!r} 复算={computed}", path="$.receipt_digest")
    errs = _schema_errors(f"{APPLY_SCHEMA_NAME}.schema.json", record)
    if errs:
        _err("NF-RCI-001", f"落改记录不满足 {APPLY_SCHEMA} closed schema: {errs[0]['path']}: {errs[0]['message']}", path=errs[0]["path"], result={"errors": errs[:20]})
    try:
        _verify_preview_integrity(record["impact"])
    except AppError as exc:
        if exc.code == "NF-RCI-003":
            raise
        _err("NF-RCI-003", f"记录内嵌 impact 不自洽: {exc.code}: {exc.message}", path="$.impact")
    impact = record["impact"]
    if record.get("impact_digest") != impact.get("impact_digest") or record.get("impact_id") != impact.get("id"):
        _err("NF-RCI-003", "记录的 impact_id/impact_digest 与内嵌 impact 不一致（被改/不自洽）", path="$.impact_digest")
    if record.get("recipe") != impact.get("recipe"):
        _err("NF-RCI-003", "记录的 recipe 引用与内嵌 impact.recipe 不一致（被改/不自洽）", path="$.recipe")
    if record.get("schema") != APPLY_SCHEMA or record.get("status") != "applied":
        _err("NF-RCI-001", "落改记录 schema/status 非法", path="$.status")


def _fresh_impact(root: Path, impact: dict) -> dict:
    return _build_impact(Path(root), impact["recipe"]["id"], impact["recipe"]["from_version"],
                         _extract_proposal(impact), allow_existing_target=True)


def _replay_target(root: Path, preview: dict) -> tuple[dict, dict]:
    """从当前 store 的 from 版本 + 嵌入 proposal 复算拟议新 recipe → (old_doc, new_doc)。"""
    rec = preview["recipe"]
    store = _load_store(Path(root))
    entry = store["index"].get(rec["id"], {}).get(rec["from_version"])
    if entry is None or entry.get("conflict") or entry["digest"] != rec["from_digest"]:
        _err("NF-RCI-004", f"当前 store 中 from recipe {rec['id']}@{rec['from_version']} 缺失或 digest 已变（期望 {rec['from_digest'][:12]}…）", path="$.recipe.from_digest")
    old_doc = entry["doc"]
    prop = preview["proposal"]
    if prop["kind"] == "new-recipe":
        new_doc = copy.deepcopy(prop["doc"])
    else:
        try:
            new_doc = _apply_patch(old_doc, prop["patch"])
        except ValueError as exc:
            _err("NF-RCI-003", f"嵌入 patch 无法在 from recipe 上复算: {exc}", path="$.proposal.patch")
        if new_doc.get("version") in (None, rec["from_version"]):
            new_doc["version"] = rec["to_version"]
        elif new_doc.get("version") != rec["to_version"]:
            _err("NF-RCI-003", "嵌入 patch 的 version 结果与 recipe.to_version 不一致", path="$.proposal.patch")
    if (not isinstance(new_doc, dict) or new_doc.get("id") != rec["id"] or new_doc.get("version") != rec["to_version"]
            or _digest_or_none(new_doc) != rec["to_digest"] or new_doc == old_doc):
        _err("NF-RCI-003", "嵌入 proposal 复算出的 recipe 与 recipe.to_digest/to_version 不一致（被改/不自洽）", path="$.proposal")
    return old_doc, new_doc


# --------------------------------------------------------------------------- apply

def apply_impact(root: Any, doc: Any, *, confirm: bool = False, reason: str | None = None, by: str | None = None,
                 at: str | None = None) -> dict:
    root = Path(root).resolve()
    kind = _classify(doc)
    if kind == "record":
        _verify_record_integrity(doc)
        if not confirm:
            _err("NF-RCI-006", "apply 需要显式 --confirm；未写任何文件", path="$.confirm")
        if not isinstance(reason, str) or not reason.strip():
            _err("NF-RCI-006", "apply 需要非空 --reason；未写任何文件", path="$.reason")
        if not isinstance(by, str) or not by.strip():
            _err("NF-RCI-006", "apply 需要非空 --by；未写任何文件", path="$.by")
        preview = doc["impact"]
        try:
            fresh = _fresh_impact(root, preview)
        except AppError as exc:
            _err("NF-RCI-004", f"当前 store 已不能复算该 preview，记录过期：{exc.code}: {exc.message}", path="$.impact")
        if fresh != preview:
            _err("NF-RCI-004", f"当前 store 重算的 impact_digest={fresh['impact_digest']} 与记录 {preview['impact_digest']} 不符；记录已过期", path="$.impact")
        rec_rel = f"{IMPACTS_DIR}/{doc['impact_id']}.json"
        if not (root / rec_rel).is_file():
            _err("NF-RCI-005", f"记录文件不存在: {rec_rel}", path=rec_rel)
        return {
            "schema": APPLY_RESULT_SCHEMA, "status": "already", "already": True, "written": False, "written_paths": [],
            "impact_id": doc["impact_id"], "impact_digest": doc["impact_digest"], "record_path": rec_rel,
            "record": doc, "receipt_digest": doc["receipt_digest"], "recipe": copy.deepcopy(doc["recipe"]),
            "old_preserved": True, "checks": {"preview_current": True, "already_applied": True},
        }

    preview = doc
    _verify_preview_integrity(preview)
    if not confirm:
        _err("NF-RCI-006", "apply 需要显式 --confirm；未写任何文件", path="$.confirm")
    if not isinstance(reason, str) or not reason.strip():
        _err("NF-RCI-006", "apply 需要非空 --reason；未写任何文件", path="$.reason")
    if not isinstance(by, str) or not by.strip():
        _err("NF-RCI-006", "apply 需要非空 --by；未写任何文件", path="$.by")
    if at is not None and (not isinstance(at, str) or not at.strip()):
        _err("NF-RCI-006", "--at 必须是非空字符串", path="$.at")
    at = at.strip() if isinstance(at, str) else now_iso()

    # 1) current store must still produce exactly this preview
    try:
        fresh = _fresh_impact(root, preview)
    except AppError as exc:
        if exc.code == "NF-RCI-007":
            raise
        _err("NF-RCI-004", f"当前 store 与 preview 不再相符，拒绝落改（零写）：{exc.code}: {exc.message}", path="$.impact")
    if fresh != preview:
        _err("NF-RCI-004", f"preview 已过期：当前 store 重算 impact_digest={fresh['impact_digest']} 与 preview {preview['impact_digest']} 不符；拒绝落改（零写）", path="$.impact")

    old_doc, new_doc = _replay_target(root, preview)
    rec = preview["recipe"]
    to_rel = rec["to_path"]
    to_abs = root / to_rel
    rec_rel = f"{IMPACTS_DIR}/{preview['id']}.json"
    rec_abs = root / rec_rel

    # 2) target file state
    target_exists_same = False
    if to_abs.exists():
        try:
            existing_doc = read_json(to_abs)
        except Exception:  # noqa: BLE001
            existing_doc = None
        if isinstance(existing_doc, dict) and existing_doc == new_doc and _digest_or_none(existing_doc) == rec["to_digest"]:
            target_exists_same = True
        else:
            _err("NF-RCI-007", f"目标版本路径已存在但与拟议新 recipe 不同（或坏文件）: {to_rel}；拒绝覆盖，旧原文保留（零写）", path="$.recipe.to_path")

    # 3) record existence → idempotent already (don't overwrite)
    if rec_abs.exists():
        try:
            existing_record = read_json(rec_abs)
        except Exception as exc:  # noqa: BLE001
            _err("NF-RCI-003", f"已有落改记录不可读/坏 JSON: {exc}", path=rec_rel)
        _verify_record_integrity(existing_record)
        if existing_record.get("impact_digest") != preview["impact_digest"]:
            _err("NF-RCI-008", f"同 impact id 已存在不同内容的落改记录（{rec_rel}），拒绝覆盖；先 verify", path=rec_rel)
        return {
            "schema": APPLY_RESULT_SCHEMA, "status": "already", "already": True, "written": False, "written_paths": [],
            "impact_id": existing_record["impact_id"], "impact_digest": existing_record["impact_digest"],
            "record_path": rec_rel, "record": existing_record, "receipt_digest": existing_record["receipt_digest"],
            "recipe": copy.deepcopy(existing_record["recipe"]), "old_preserved": True,
            "checks": {"preview_current": True, "already_applied": True, "target_recipe_present": target_exists_same},
        }

    # 4) capture old file bytes/digest before any write (must be untouched afterwards)
    from_rel = rec["from_path"]
    from_abs = root / from_rel
    if not from_abs.is_file():
        _err("NF-RCI-004", f"from recipe 文件缺失: {from_rel}；拒绝落改", path="$.recipe.from_path")
    from_bytes = from_abs.read_bytes()
    from_file_sha = sha256_hex(from_bytes)
    old_now = _digest_or_none(read_json(from_abs))
    if old_now != rec["from_digest"] or old_doc.get("id") != rec["id"]:
        _err("NF-RCI-004", f"from recipe 文件内容 digest 已变（期望 {rec['from_digest'][:12]}…）；拒绝落改", path="$.recipe.from_digest")

    # 5) writes: new recipe version file first, then record
    written: list[str] = []
    if not target_exists_same:
        write_json_atomic(to_abs, new_doc, canonical=True)
        written.append(to_rel)
    expected_new_bytes = json_bytes(new_doc, canonical=True)
    try:
        new_bytes = to_abs.read_bytes()
    except OSError as exc:
        _err("NF-RCI-008", f"落改后新 recipe 文件不可读: {exc}", path=to_rel)
    new_doc_after = _digest_or_none(read_json(to_abs)) if to_abs.is_file() else None
    if (sha256_hex(new_bytes) != sha256_hex(expected_new_bytes) or new_doc_after != rec["to_digest"]):
        _err("NF-RCI-008", "落改后新 recipe 文件自检不符（字节/digest）", path=to_rel)
    if from_abs.read_bytes() != from_bytes:
        _err("NF-RCI-008", "落改后旧 recipe 文件字节发生变化（必须保留旧原文）", path=from_rel)

    record: dict = {
        "schema": APPLY_SCHEMA,
        "impact_id": preview["id"],
        "impact_digest": preview["impact_digest"],
        "impact": preview,
        "decision": {"confirm": True, "reason": reason.strip(), "by": by.strip(), "at": at},
        "recipe": copy.deepcopy(rec),
        "old_preserved": True,
        "from_file_sha256": from_file_sha,
        "to_file_sha256": sha256_hex(new_bytes),
        "status": "applied",
    }
    record["receipt_digest"] = digest(record)
    errs = _schema_errors(f"{APPLY_SCHEMA_NAME}.schema.json", record)
    if errs:  # pragma: no cover - 内部不变量
        _err("NF-RCI-008", f"落改记录未过 closed schema 自检: {errs[0]['path']}: {errs[0]['message']}", result={"errors": errs[:20]})
    write_json_atomic(rec_abs, record, canonical=True)
    written.append(rec_rel)
    # readback self-check
    rec_after = read_json(rec_abs)
    if _digest_or_none({k: v for k, v in rec_after.items() if k != "receipt_digest"}) != rec_after.get("receipt_digest"):
        _err("NF-RCI-008", "落改记录写入后 receipt_digest 自检失败", path=rec_rel)
    if from_abs.read_bytes() != from_bytes:
        _err("NF-RCI-008", "落改后旧 recipe 文件字节发生变化（必须保留旧原文）", path=from_rel)

    status_value = "already" if target_exists_same else "applied"
    return {
        "schema": APPLY_RESULT_SCHEMA, "status": status_value, "already": target_exists_same, "written": True,
        "written_paths": written, "impact_id": preview["id"], "impact_digest": preview["impact_digest"],
        "record_path": rec_rel, "record": record, "receipt_digest": record["receipt_digest"],
        "recipe": copy.deepcopy(rec), "old_preserved": True,
        "checks": {"preview_current": True, "from_recipe_present": True, "old_file_unchanged": True, "to_recipe_digest": True},
    }


# --------------------------------------------------------------------------- show / list / verify / rerun-plan

def show_document(root: Any, doc: Any) -> dict:
    kind = _classify(doc)
    if kind == "preview":
        _verify_preview_integrity(doc)
        out: dict = {"schema": SHOW_SCHEMA, "kind": "preview", "id": doc["id"], "impact_digest": doc["impact_digest"], "impact": doc}
    else:
        _verify_record_integrity(doc)
        out = {"schema": SHOW_SCHEMA, "kind": "applied-record", "id": doc["impact_id"], "impact_digest": doc["impact_digest"],
               "receipt_digest": doc["receipt_digest"], "impact": doc["impact"], "record": doc}
    out["show_digest"] = digest({k: v for k, v in out.items() if k != "show_digest"})
    return out


def list_impacts(root: Any) -> dict:
    root = Path(root).resolve()
    d = root / IMPACTS_DIR
    records: list[dict] = []
    invalid: list[dict] = []
    files = sorted(d.glob("*.json")) if d.is_dir() else []
    for p in files:
        rel = f"{IMPACTS_DIR}/{p.name}"
        try:
            try:
                doc = read_json(p)
            except Exception as exc:  # noqa: BLE001
                _err("NF-RCI-003", f"记录文件不可读/坏 JSON: {exc}", path=rel)
            _verify_record_integrity(doc)
            if doc["impact_id"] != p.stem:
                _err("NF-RCI-003", f"记录文件名 {p.stem} 与 impact_id {doc['impact_id']} 不符", path=rel)
            impact = doc["impact"]
            records.append({
                "path": rel, "impact_id": doc["impact_id"], "impact_digest": doc["impact_digest"],
                "receipt_digest": doc["receipt_digest"],
                "recipe_id": impact["recipe"]["id"], "from_version": impact["recipe"]["from_version"],
                "to_version": impact["recipe"]["to_version"], "from_digest": impact["recipe"]["from_digest"],
                "to_digest": impact["recipe"]["to_digest"], "affected_orders": len(impact["affected_orders"]),
                "affected_artifacts": len(impact["affected_artifacts"]), "affected_samples": len(impact["affected_samples"]),
                "by": doc["decision"]["by"], "at": doc["decision"]["at"], "reason": doc["decision"]["reason"],
                "status": doc["status"], "valid": True,
            })
        except AppError as exc:
            invalid.append({"path": rel, "code": exc.code, "reason": exc.message})
    out: dict = {
        "schema": LIST_SCHEMA, "root": str(root), "count": len(records), "invalid_count": len(invalid),
        "records": records, "invalid": invalid,
    }
    out["list_digest"] = digest({k: v for k, v in out.items() if k != "list_digest"})
    return out


def verify_document(root: Any, doc: Any) -> dict:
    root = Path(root).resolve()
    kind = _classify(doc)
    checks: dict[str, bool] = {}
    issues: list[dict] = []
    if kind == "preview":
        _verify_preview_integrity(doc)
        impact = doc
        checks.update({"schema": True, "digest": True, "id": True, "proposal_digest": True})
    else:
        _verify_record_integrity(doc)
        impact = doc["impact"]
        checks.update({"schema": True, "digest": True, "id": True, "proposal_digest": True, "receipt_digest": True})
    current = False
    store_match = False
    old_ok: bool | None = None
    to_ok: bool | None = None
    stale_reason: str | None = None
    if kind == "record":
        # 先独立核对旧/新 recipe 版本是否仍在 store（即使 fresh 重算失败也要如实给这两个 check）
        try:
            store = _load_store(root)
            bucket = store["index"].get(impact["recipe"]["id"], {})
            frm = bucket.get(impact["recipe"]["from_version"])
            to = bucket.get(impact["recipe"]["to_version"])
            old_ok = bool(frm and not frm.get("conflict") and frm["digest"] == impact["recipe"]["from_digest"]
                          and frm["path"] == impact["recipe"]["from_path"])
            to_ok = bool(to and not to.get("conflict") and to["digest"] == impact["recipe"]["to_digest"]
                         and to["path"] == impact["recipe"]["to_path"])
        except AppError as exc:
            old_ok = False
            to_ok = False
            stale_reason = f"{exc.code}: {exc.message}"
        checks["old_preserved"] = bool(old_ok)
        checks["to_recipe_present"] = bool(to_ok)
    try:
        fresh = _fresh_impact(root, impact)
        store_match = fresh == impact
        if kind == "record":
            current = bool(store_match and old_ok and to_ok)
            if not store_match:
                stale_reason = f"当前 store 重算 impact_digest={fresh['impact_digest']} 与记录 {impact['impact_digest']} 不符"
            elif not old_ok:
                stale_reason = "旧版本 recipe 文件缺失或 digest 已变（旧版本未保留）"
            elif not to_ok:
                stale_reason = f"新版本 recipe {impact['recipe']['id']}@{impact['recipe']['to_version']} 缺失、digest 不符或路径不符"
        else:
            current = bool(store_match)
            if not store_match:
                stale_reason = f"当前 store 重算 impact_digest={fresh['impact_digest']} 与预演 {impact['impact_digest']} 不符"
    except AppError as exc:
        stale_reason = f"{exc.code}: {exc.message}"
    checks["current_store"] = bool(store_match)
    stale = not current
    if stale_reason:
        issues.append({"code": "NF-RCI-004", "path": "$", "reason": stale_reason})
    out: dict = {
        "schema": VERIFY_SCHEMA, "verified": True, "kind": kind, "impact_id": impact["id"],
        "impact_digest": impact["impact_digest"], "current": current, "stale": stale,
        "checks": checks, "issues": issues,
    }
    out["verify_digest"] = digest({k: v for k, v in out.items() if k != "verify_digest"})
    return out


def _scan_totals(root: Path) -> tuple[list[str], list[str]]:
    orders_dir = root / ORDERS_DIR
    order_ids: list[str] = []
    if orders_dir.is_dir():
        for p in sorted(orders_dir.glob("*.json")):
            try:
                d = read_json(p)
            except Exception:  # noqa: BLE001
                continue
            if isinstance(d, dict) and isinstance(d.get("id"), str) and d.get("id") == p.stem:
                order_ids.append(d["id"])
    suite_dir = root / SUITES_DIR
    sample_keys: list[str] = []
    if suite_dir.is_dir():
        for p in sorted(suite_dir.glob("*.json")):
            try:
                d = read_json(p)
            except Exception:  # noqa: BLE001
                continue
            if not isinstance(d, dict) or d.get("schema") != "nf-regression-suite/1":
                continue
            sid = d.get("id") if isinstance(d.get("id"), str) and d.get("id") else p.stem
            for c in d.get("cases") or []:
                if isinstance(c, dict) and isinstance(c.get("id"), str):
                    sample_keys.append(f"{sid}/{c['id']}")
    return order_ids, sample_keys


def rerun_plan(root: Any, doc: Any) -> dict:
    root = Path(root).resolve()
    kind = _classify(doc)
    if kind == "preview":
        _verify_preview_integrity(doc)
        impact = doc
    else:
        _verify_record_integrity(doc)
        impact = doc["impact"]
        if not (root / IMPACTS_DIR / f"{doc['impact_id']}.json").is_file():
            _err("NF-RCI-005", f"记录文件不存在: {IMPACTS_DIR}/{doc['impact_id']}.json")
    try:
        fresh = _fresh_impact(root, impact)
    except AppError as exc:
        _err("NF-RCI-004", f"当前 store 已不能复算该影响的 preview，过期：{exc.code}: {exc.message}", path="$.impact")
    if fresh != impact:
        _err("NF-RCI-004", f"影响范围已过期：当前 store 重算 impact_digest={fresh['impact_digest']} 与 {impact['impact_digest']} 不符；请重新 preview", path="$.impact")
    if kind == "record":
        store = _load_store(root)
        ent = store["index"].get(impact["recipe"]["id"], {}).get(impact["recipe"]["to_version"])
        if ent is None or ent.get("conflict") or ent["digest"] != impact["recipe"]["to_digest"]:
            _err("NF-RCI-004", "记录对应的新 recipe 版本不在 store 中（未落改或已变）；rerun-plan 只对已落改且当前的影响出计划", path="$.recipe.to_digest")

    all_orders, all_samples = _scan_totals(root)
    order_set = set(all_orders)
    sample_set = set(all_samples)
    orders_entries: list[dict] = []
    listed_orders: set[str] = set()
    for ao in impact["affected_orders"]:
        art_ids = sorted(a["id"] for a in impact["affected_artifacts"] if a["order_id"] == ao["order_id"])
        orders_entries.append({
            "kind": "order", "order_id": ao["order_id"], "path": ao["path"], "digest": ao["digest"], "reason": ao["reason"],
            "affected_artifact_ids": art_ids,
            "command": f"nf order run {ao['order_id']} --plan <plan.json>",
            "requires_plan": True, "rerun_required": True,
        })
        listed_orders.add(ao["order_id"])
    samples_entries: list[dict] = []
    listed_samples: set[str] = set()
    for sm in impact["affected_samples"]:
        key = f"{sm['suite_id']}/{sm['example']}"
        samples_entries.append({
            "kind": "sample", "suite_id": sm["suite_id"], "example": sm["example"], "path": sm["path"],
            "digest": sm["digest"], "reason": sm["reason"],
            "command": f"nf regression run {sm['suite_id']} --case {sm['example']}",
            "rerun_required": True,
        })
        listed_samples.add(key)
    sample_entries_all = [f"{s['suite_id']}/{s['example']}" for s in impact["affected_samples"]]
    listed_samples = set(sample_entries_all)
    excluded = {
        "orders_total": len(all_orders),
        "orders_not_listed": len([o for o in all_orders if o not in listed_orders]),
        "samples_total": len(all_samples),
        "samples_not_listed": len([s for s in all_samples if s not in listed_samples]),
        "artifacts_total": len(impact["affected_artifacts"]),
        "dependents_total": len(impact["affected_dependents"]),
    }
    out: dict = {
        "schema": RERUN_SCHEMA, "impact_id": impact["id"], "impact_digest": impact["impact_digest"],
        "only_affected": True,
        "to_rerun": {"orders": orders_entries, "samples": samples_entries},
        "excluded": excluded,
        "pending": {"written": False, "mechanism": "none",
                    "note": "只读计划：未写 V7-05 watch-pending、未执行任何重跑；按 to_rerun 的命令逐条触发（order run 需另给 --plan；样例命令可直接执行）"},
        "note": "只列受影响 orders/samples；非受影响只给计数不列 id。产物随受影响订单重跑再生成，本计划不写产物。",
    }
    out["rerun_digest"] = digest({k: v for k, v in out.items() if k != "rerun_digest"})
    errs = _schema_errors(f"{RERUN_SCHEMA_NAME}.schema.json", out)
    if errs:  # pragma: no cover - 内部不变量
        _err("NF-RCI-001", f"rerun_plan 未过 closed schema 自检: {errs[0]['path']}: {errs[0]['message']}", result={"errors": errs[:20]})
    return out
