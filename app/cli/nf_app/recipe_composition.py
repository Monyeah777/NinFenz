"""V7-11 做法组合器（nf-recipe-composition/1）纯 Python 引擎。

真实仓库事实：nf-recipe/1 没有 ports/steps 声明（字段为 id/version/title/form/refs/
output_presets/parameter_schema/...）。因此：
- 组件引用真实 recipe store（<root>/recipes/*.json）里的 nf-recipe/1，钉住 id+version+canonical digest；
- 组件端口/步骤是组合自身声明的契约（不写回、不复制、不改 recipe）；
- expand 把每个组件展成一个带 qualified_id 的扁平步骤，并附 recipe 真实派生元数据
  （title/form/output_presets/parameter_schema 属性；若 recipe.derived_from.steps 有录制步骤则也展开）。
- upgrades 按当前 recipe store 的最新版本对照，接口影响从真实 parameter_schema/output_presets/form 派生。
- 不执行任何做法（expand.executes=false）；无新执行引擎。

只读：validate/show/list/expand/upgrades/verify 不写任何文件；save 仅显式 --confirm 且校验通过时写
<root>/recipe-compositions/<id>.json；invalid save 零写。
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from .canonical import CanonicalError, digest
from .errors import AppError
from .io_utils import read_json, write_json_atomic
from .paths import schema_dir

SCHEMA = "nf-recipe-composition/1"
VALIDATION_SCHEMA = "nf-recipe-composition-validation/1"
EXPANDED_SCHEMA = "nf-recipe-composition-expanded/1"
UPGRADES_SCHEMA = "nf-recipe-composition-upgrades/1"
VERIFY_SCHEMA = "nf-recipe-composition-verify/1"
RECIPE_SCHEMA = "nf-recipe/1"

ID_RE = re.compile(r"^rcpcomp-[a-z0-9][a-z0-9-]{1,62}$")
STEP_RE = re.compile(r"^[a-z][a-z0-9_-]{0,31}$")
PORT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_.-]{0,63}$")
HEX64_RE = re.compile(r"^[0-9a-f]{64}$")
VER_RE = re.compile(r"^(0|[1-9][0-9]*)\.([0-9]+)\.([0-9]+)$")

PORT_TYPES = ("string", "number", "integer", "boolean", "object", "array", "file")
PORT_TYPE_SET = set(PORT_TYPES)
BASIS = ("nf-recipe/1 没有显式 ports/steps 声明；组件端口/步骤是组合声明的契约。"
         "升级接口影响按 recipe store 中真实 recipe 的 parameter_schema.properties/required、"
         "output_presets、form 派生对比；不自动改组件钉住值。")

VALID_CODES = tuple(f"NF-RCP-{i:03d}" for i in range(1, 13))


# --------------------------------------------------------------------------- paths/helpers

def comp_schema_path() -> Path:
    return schema_dir() / "recipe-composition" / "nf-recipe-composition.schema.json"


def validation_schema_path() -> Path:
    return schema_dir() / "recipe-composition" / "nf-recipe-composition-validation.schema.json"


def expanded_schema_path() -> Path:
    return schema_dir() / "recipe-composition" / "nf-recipe-composition-expanded.schema.json"


def upgrades_schema_path() -> Path:
    return schema_dir() / "recipe-composition" / "nf-recipe-composition-upgrades.schema.json"


def verify_schema_path() -> Path:
    return schema_dir() / "recipe-composition" / "nf-recipe-composition-verify.schema.json"


def recipe_schema_path() -> Path:
    return schema_dir() / "nf-recipe.schema.json"


def _issue(code: str, path: str, reason: str, fix: str) -> dict:
    return {"code": code, "path": path, "reason": reason, "fix": fix}


def _ver_tuple(version: str) -> tuple[int, int, int]:
    m = VER_RE.fullmatch(version)
    if not m:
        return (0, 0, 0)
    return (int(m.group(1)), int(m.group(2)), int(m.group(3)))


def composition_digest(doc: dict) -> str:
    """sha256(canonical(composition 去掉 composition_digest))。"""
    return digest({k: v for k, v in doc.items() if k != "composition_digest"})


def _safe_composition_digest(doc: Any) -> str | None:
    if not isinstance(doc, dict):
        return None
    try:
        return composition_digest(doc)
    except CanonicalError:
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


def _structural_issues(doc: Any) -> list[dict]:
    """用闭合 JSON Schema 做结构预检；返回 NF-RCP-001 issues。"""
    try:
        from jsonschema import Draft202012Validator
    except ImportError:  # pragma: no cover
        return []
    try:
        schema = json.loads(comp_schema_path().read_text(encoding="utf-8"))
        validator = Draft202012Validator(schema)
    except (OSError, ValueError) as exc:  # pragma: no cover
        return [_issue("NF-RCP-001", "$", f"composition schema 不可读: {exc}", "检查安装目录 app/schema/recipe-composition/")]
    errs = sorted(validator.iter_errors(doc), key=lambda e: (list(map(str, e.absolute_path)), e.message))
    out = []
    for e in errs:
        out.append(_issue("NF-RCP-001", _json_path(e), f"schema 不合法: {e.message}",
                          "按 app/schema/recipe-composition/nf-recipe-composition.schema.json 修复该 path"))
    return out


def _recipe_validator():
    from jsonschema import Draft202012Validator
    schema = json.loads(recipe_schema_path().read_text(encoding="utf-8"))
    return Draft202012Validator(schema)


def _load_recipe_store(root: Path) -> dict:
    """扫 <root>/recipes/*.json（与 recipe_card.load_recipe 同源 store）并验 nf-recipe/1。"""
    root = Path(root)
    recipes_dir = root / "recipes"
    index: dict[str, dict[str, dict]] = {}
    invalid: dict[tuple[str, str], list[dict]] = {}
    ids: set[str] = set()
    errors: list[dict] = []
    files = sorted(recipes_dir.glob("*.json")) if recipes_dir.is_dir() else []
    validator = _recipe_validator()
    for p in files:
        rel = p.relative_to(root).as_posix()
        try:
            doc = read_json(p)
        except Exception as exc:  # noqa: BLE001
            errors.append({"path": rel, "reason": f"recipe 文件不是合法 JSON: {exc}"})
            continue
        if not isinstance(doc, dict):
            errors.append({"path": rel, "reason": "recipe 顶层不是 JSON 对象"})
            continue
        rid = doc.get("id")
        ver = doc.get("version")
        if isinstance(rid, str):
            ids.add(rid)
        if not isinstance(rid, str) or not isinstance(ver, str):
            errors.append({"path": rel, "reason": "recipe 缺少字符串 id/version"})
            continue
        schema_err = None
        try:
            validator.validate(doc)
        except Exception as exc:  # noqa: BLE001 - jsonschema.ValidationError
            schema_err = str(getattr(exc, "message", exc))
        if schema_err is not None:
            invalid.setdefault((rid, ver), []).append({"path": rel, "reason": f"不满足 nf-recipe/1: {schema_err}"})
            continue
        try:
            dg = digest(doc)
        except CanonicalError as exc:
            invalid.setdefault((rid, ver), []).append({"path": rel, "reason": f"recipe 不可 canonical: {exc}"})
            continue
        entry = {"recipe_id": rid, "version": ver, "digest": dg, "path": rel, "doc": doc}
        bucket = index.setdefault(rid, {})
        if ver in bucket:
            prev = bucket[ver]
            if prev["digest"] != dg:
                prev.setdefault("conflict", [prev["path"]]).append(rel)
            else:
                prev.setdefault("duplicates", []).append(rel)
        else:
            bucket[ver] = entry
    return {"index": index, "invalid": invalid, "ids": ids, "files": len(files), "errors": errors}


def _lookup_recipe(store: dict, rid: str, ver: str) -> tuple[dict | None, str | None]:
    bucket = store["index"].get(rid)
    if bucket is None:
        return None, "no_id"
    if ver not in bucket:
        if (rid, ver) in store["invalid"]:
            return None, "invalid"
        return None, "no_version"
    entry = bucket[ver]
    if entry.get("conflict"):
        return None, "conflict"
    return entry, None


def _first_port_map(ports: list[dict]) -> dict[str, dict]:
    out: dict[str, dict] = {}
    for p in ports:
        nm = p.get("name")
        if isinstance(nm, str) and nm not in out:
            out[nm] = p
    return out


# --------------------------------------------------------------------------- validation (S2)

def _analyze(doc: Any, store: dict | None) -> tuple[list[dict], int]:
    if not isinstance(doc, dict):
        return [_issue("NF-RCP-001", "$", "composition 顶层必须是 JSON 对象",
                       "按 closed schema 给出 {schema,id,name,version,inputs,components,connections,outputs,composition_digest}")], 0
    structural = _structural_issues(doc)
    if structural:
        return structural, 0
    issues: list[dict] = []
    recipes_checked = 0
    # composition_digest
    computed = _safe_composition_digest(doc)
    if computed is None:
        issues.append(_issue("NF-RCP-001", "$", "composition 不可 canonical（含浮点/非法键）",
                             "只用整数/字符串/布尔/对象/数组；不要把浮点写进端口 schema 或默认值"))
    elif computed != doc["composition_digest"]:
        issues.append(_issue("NF-RCP-009", "$.composition_digest",
                             f"composition_digest 不符：声明 {doc['composition_digest']}，复算 {computed}（组合内容被改或未重算摘要）",
                             "以 canonical(composition 去掉 composition_digest) 重算并写回；不要手改已签名组合"))
    # top inputs duplicate
    seen_inputs: dict[str, int] = {}
    for i, inp in enumerate(doc["inputs"]):
        nm = inp["name"]
        if nm in seen_inputs:
            issues.append(_issue("NF-RCP-001", f"$.inputs[{i}].name",
                                 f"重复的 composition 输入端口名 '{nm}'（首次在 $.inputs[{seen_inputs[nm]}]）",
                                 "给每个 composition 输入端口唯一 name"))
        else:
            seen_inputs[nm] = i
    # components: duplicates + recipe binding
    seen_steps: dict[str, int] = {}
    for i, comp in enumerate(doc["components"]):
        sid = comp["step_id"]
        if sid in seen_steps:
            issues.append(_issue("NF-RCP-001", f"$.components[{i}].step_id",
                                 f"重复的 step_id '{sid}'（首次在 $.components[{seen_steps[sid]}]）",
                                 "给每个组件唯一 step_id；连线用 step_id 定位组件"))
        else:
            seen_steps[sid] = i
        for what in ("inputs", "outputs"):
            seen_ports: dict[str, int] = {}
            for j, p in enumerate(comp[what]):
                nm = p["name"]
                if nm in seen_ports:
                    issues.append(_issue("NF-RCP-001", f"$.components[{i}].{what}[{j}].name",
                                         f"组件 '{sid}' 的 {what} 端口名 '{nm}' 重复（首次在 {what}[{seen_ports[nm]}]）",
                                         "给同一组件同一方向的每个端口唯一 name"))
                else:
                    seen_ports[nm] = j
        if store is None:
            continue
        rid = comp["recipe_id"]
        ver = comp["recipe_version"]
        entry, err = _lookup_recipe(store, rid, ver)
        if entry is None:
            if err == "no_id":
                reason = (f"未知组件 recipe：recipes store 中不存在 recipe id '{rid}'"
                          f"（检查了 {store['files']} 个 *.json；store 路径 <root>/recipes）")
                fix = f"把真实 nf-recipe/1 放入 <root>/recipes/<file>.json，或修正 $.components[{i}].recipe_id 为已有 recipe id"
                issues.append(_issue("NF-RCP-002", f"$.components[{i}].recipe_id", reason, fix))
            elif err == "no_version":
                versions = ", ".join(sorted(store["index"].get(rid, {}).keys(), key=_ver_tuple))
                issues.append(_issue("NF-RCP-002", f"$.components[{i}].recipe_version",
                                     f"组件 recipe '{rid}' 没有 version '{ver}'（store 已有版本: {versions or '无'}）",
                                     "把 recipe_version 改成 store 真实存在的版本并更新 recipe_digest/composition_digest"))
            elif err == "invalid":
                probs = store["invalid"].get((rid, ver), [])
                issues.append(_issue("NF-RCP-002", f"$.components[{i}].recipe_id",
                                     f"组件 recipe '{rid}'@'{ver}' 在 store 中存在但不可用: {probs[0]['path']} {probs[0]['reason']}",
                                     "按 nf-recipe/1 修复该 recipe 文件（真实 recipe store），再重算 digest/组合"))
            else:
                bucket = store["index"].get(rid, {})
                conflict = bucket.get(ver, {}).get("conflict", [])
                issues.append(_issue("NF-RCP-002", f"$.components[{i}].recipe_id",
                                     f"recipe store 中 '{rid}'@'{ver}' 有多个内容不同的文件: {', '.join(conflict)}",
                                     "保证 store 里同一 id+version 唯一（移除冲突副本或给它新版本号），再重算钉住值"))
            continue
        recipes_checked += 1
        if comp["recipe_digest"] != entry["digest"]:
            issues.append(_issue("NF-RCP-003", f"$.components[{i}].recipe_digest",
                                 f"组件 recipe '{rid}'@'{ver}' 钉住的 digest {comp['recipe_digest']} 与 store 文件 {entry['path']} 的 canonical digest {entry['digest']} 不符（recipe 被改或 pin 错）",
                                 "先审查该 recipe 文件是否被意外修改；确认后用实际 canonical digest 更新 recipe_digest 并重算 composition_digest"))
    step_index: dict[str, int] = {}
    for i, comp in enumerate(doc["components"]):
        if comp["step_id"] not in step_index:
            step_index[comp["step_id"]] = i
    comp_inputs = {c["step_id"]: _first_port_map(c["inputs"]) for c in doc["components"]}
    comp_outputs = {c["step_id"]: _first_port_map(c["outputs"]) for c in doc["components"]}
    top_inputs = _first_port_map(doc["inputs"])
    written: dict[tuple[str, str], int] = {}
    adjacency: dict[str, list[tuple[str, int]]] = {sid: [] for sid in step_index}
    for i, conn in enumerate(doc["connections"]):
        frm = conn["from"]
        to = conn["to"]
        tstep, tport = to["step"], to["port"]
        to_ok = tstep in step_index
        to_port_ok = to_ok and tport in comp_inputs.get(tstep, {})
        if not to_ok:
            issues.append(_issue("NF-RCP-004", f"$.connections[{i}].to.step",
                                 f"未知目标组件 '{tstep}'（连线 to.step 必须引用 components 里的 step_id）",
                                 "把 to.step 改成已声明的 step_id，或补上对应组件"))
        elif not to_port_ok:
            issues.append(_issue("NF-RCP-004", f"$.connections[{i}].to.port",
                                 f"组件 '{tstep}' 没有输入端口 '{tport}'（已有输入: {', '.join(comp_inputs.get(tstep, {})) or '无'}）",
                                 f"在 $.components[step_id={tstep}].inputs 声明该端口，或把 to.port 改成已有输入端口"))
        src_ok = False
        src_type: str | None = None
        src_label = ""
        if "input" in frm:
            nm = frm["input"]
            if nm not in top_inputs:
                issues.append(_issue("NF-RCP-004", f"$.connections[{i}].from.input",
                                     f"未知 composition 输入端口 '{nm}'（已有: {', '.join(top_inputs) or '无'}）",
                                     "在 $.inputs 声明该外部输入端口，或把 from.input 改成已有输入名"))
            else:
                src_ok = True
                src_type = top_inputs[nm]["type"]
                src_label = f"composition.input '{nm}'"
        else:
            sstep, sport = frm["step"], frm["port"]
            if sstep not in step_index:
                issues.append(_issue("NF-RCP-004", f"$.connections[{i}].from.step",
                                     f"未知来源组件 '{sstep}'（from.step 必须引用 components 里的 step_id）",
                                     "把 from.step 改成已声明的 step_id，或补上对应组件"))
            elif sport not in comp_outputs.get(sstep, {}):
                issues.append(_issue("NF-RCP-004", f"$.connections[{i}].from.port",
                                     f"组件 '{sstep}' 没有输出端口 '{sport}'（已有输出: {', '.join(comp_outputs.get(sstep, {})) or '无'}）",
                                     f"在 $.components[step_id={sstep}].outputs 声明该端口，或把 from.port 改成已有输出端口"))
            else:
                src_ok = True
                src_type = comp_outputs[sstep][sport]["type"]
                src_label = f"{sstep}.{sport}"
        if to_port_ok and src_ok and src_type != comp_inputs[tstep][tport]["type"]:
            dst_type = comp_inputs[tstep][tport]["type"]
            issues.append(_issue("NF-RCP-005", f"$.connections[{i}]",
                                 f"端口类型不匹配：源 {src_label} 类型为 {src_type}，目标 {tstep}.{tport} 要求类型 {dst_type}（只有类型完全相同才兼容）",
                                 f"在来源端口/组件端声明同为 {dst_type} 的端口，或改用类型为 {dst_type} 的输出；不要假设隐式类型转换"))
        if to_port_ok:
            key = (tstep, tport)
            if key in written:
                issues.append(_issue("NF-RCP-007", f"$.connections[{i}].to",
                                     f"重复写入输入 {tstep}.{tport}：已由 $.connections[{written[key]}] 提供（一个输入只能有一个来源）",
                                     f"保留一条到 {tstep}.{tport} 的连线；需要合并先在组件内处理，不要多写"))
            else:
                written[key] = i
        if "step" in frm and frm["step"] in step_index and to_ok:
            if frm["step"] == tstep:
                issues.append(_issue("NF-RCP-008", f"$.connections[{i}].from.step",
                                     f"自环：组件 '{tstep}' 的输出 {frm['port']} 直接连回自身输入 {tport}",
                                     "删掉自环边；需要迭代/重试请在组件实现内处理，组合必须保持 DAG"))
            else:
                adjacency[frm["step"]].append((tstep, i))
    # cycle detection (deterministic DFS in component order)
    color: dict[str, int] = {sid: 0 for sid in step_index}
    stack: list[str] = []
    reported_cycles: set[int] = set()

    def dfs(u: str) -> None:
        color[u] = 1
        stack.append(u)
        for v, ei in sorted(adjacency.get(u, []), key=lambda t: (step_index.get(t[0], 10**6), t[1])):
            if color.get(v, 0) == 0:
                dfs(v)
            elif color.get(v, 0) == 1:
                try:
                    start = stack.index(v)
                except ValueError:
                    start = 0
                cyc = stack[start:] + [v]
                if ei not in reported_cycles:
                    reported_cycles.add(ei)
                    issues.append(_issue("NF-RCP-008", f"$.connections[{ei}].to.step",
                                         f"检测到环：{' -> '.join(cyc)}（环路闭合于 $.connections[{ei}]）",
                                         "删除/改写环路中的一条连线，使组件图成为有向无环图（DAG）"))
        stack.pop()
        color[u] = 2

    for sid in step_index:
        if color[sid] == 0:
            dfs(sid)
    # required inputs
    for i, comp in enumerate(doc["components"]):
        sid = comp["step_id"]
        for j, inp in enumerate(comp["inputs"]):
            if inp.get("required") is True and (sid, inp["name"]) not in written:
                issues.append(_issue("NF-RCP-006", f"$.components[{i}].inputs[{j}]",
                                     f"必填输入 {sid}.{inp['name']} 未连接（没有来自组件输出或 composition 输入的连线）",
                                     f"在 $.connections 增加一条 to={{step:'{sid}',port:'{inp['name']}'}} 的连线（from 指向兼容类型的输出或 $.inputs 中的输入），或把该端口 required 改为 false"))
    # exposed outputs
    seen_out: dict[str, int] = {}
    for i, out in enumerate(doc["outputs"]):
        nm = out["name"]
        if nm in seen_out:
            issues.append(_issue("NF-RCP-001", f"$.outputs[{i}].name",
                                 f"重复的暴露输出端口名 '{nm}'（首次在 $.outputs[{seen_out[nm]}]）",
                                 "给每个暴露输出唯一 name"))
        else:
            seen_out[nm] = i
        frm = out["from"]
        step, port = frm["step"], frm["port"]
        if step not in step_index:
            issues.append(_issue("NF-RCP-004", f"$.outputs[{i}].from.step",
                                 f"暴露输出 '{nm}' 的来源组件 '{step}' 未声明",
                                 "把 from.step 改成已声明的 step_id"))
        elif port not in comp_outputs.get(step, {}):
            issues.append(_issue("NF-RCP-004", f"$.outputs[{i}].from.port",
                                 f"暴露输出 '{nm}' 的来源组件 '{step}' 没有输出端口 '{port}'（已有输出: {', '.join(comp_outputs.get(step, {})) or '无'}）",
                                 "把 from.port 改成该组件已声明的输出端口"))
        elif comp_outputs[step][port]["type"] != out["type"]:
            issues.append(_issue("NF-RCP-005", f"$.outputs[{i}].type",
                                 f"暴露输出 '{nm}' 声明类型 {out['type']} 与来源 {step}.{port} 的输出类型 {comp_outputs[step][port]['type']} 不匹配",
                                 f"把输出 type 改成来源端口的 {comp_outputs[step][port]['type']}，或改接匹配类型的输出端口"))
    return issues, recipes_checked


def build_validation(doc: Any, root: Path | str) -> dict:
    root = Path(root)
    store = _load_recipe_store(root) if isinstance(doc, dict) else None
    issues, recipes_checked = _analyze(doc, store)
    if isinstance(doc, dict):
        cid = doc.get("id") if isinstance(doc.get("id"), str) else None
        cdig = doc.get("composition_digest") if isinstance(doc.get("composition_digest"), str) else None
        ncomp = len(doc["components"]) if isinstance(doc.get("components"), list) else 0
        nconn = len(doc["connections"]) if isinstance(doc.get("connections"), list) else 0
    else:
        cid = cdig = None
        ncomp = nconn = 0
    base = {
        "schema": VALIDATION_SCHEMA,
        "valid": not issues,
        "composition_id": cid,
        "composition_digest": cdig,
        "issues": issues,
        "summary": {
            "components": ncomp,
            "connections": nconn,
            "recipes_checked": recipes_checked,
            "error_count": len(issues),
            "codes": list(dict.fromkeys(i["code"] for i in issues)),
        },
    }
    base["validation_digest"] = digest(base)
    return base


def validate_composition(doc: Any, root: Path | str) -> list[dict]:
    return build_validation(doc, root)["issues"]


def _raise_first(validation: dict, prefix: str) -> None:
    first = validation["issues"][0]
    raise AppError(first["code"],
                   message=f"{prefix}：{first['reason']}（共 {len(validation['issues'])} 条，按 issues path 修复）",
                   fix=first["fix"], path=first["path"], result={"validation": validation})


# --------------------------------------------------------------------------- targets (read-only)

def compositions_dir(root: Path) -> Path:
    return Path(root) / "recipe-compositions"


def load_target(root: Path, ref: str | None = None, file_path: str | None = None) -> tuple[Any, dict]:
    """按位置参数(composition id 或 .json 路径) 或 --file 读取组合（只读，不建目录）。"""
    if ref and file_path:
        raise AppError("NF-RCP-011", message="目标的 composition id/路径 与 --file 只能给一个",
                       fix="用 nf recipe-composition <cmd> <id|composition.json> 或 ... --file <composition.json>", path="$")
    if not ref and not file_path:
        raise AppError("NF-RCP-011", message="需要 composition id 或 --file <composition.json>",
                       fix="给出 <root>/recipe-compositions/ 里的组合 id，或 --file composition.json", path="$")
    if file_path:
        p = Path(file_path)
        if not p.is_file():
            raise AppError("NF-RCP-010", message=f"组合文件不存在: {file_path}",
                           fix="检查 --file 路径；或先 nf recipe-composition save <file> --confirm", path="$")
        try:
            doc = read_json(p)
        except Exception as exc:  # noqa: BLE001
            raise AppError("NF-RCP-001", message=f"组合文件不是合法 JSON: {file_path}: {exc}",
                           fix="按 closed schema 修复 JSON 语法/重复键/浮点", path="$") from exc
        return doc, {"kind": "file", "path": str(p.resolve())}
    raw = str(ref)
    p = Path(raw)
    if p.is_file() or raw.lower().endswith(".json"):
        if not p.is_file():
            raise AppError("NF-RCP-010", message=f"组合文件不存在: {raw}",
                           fix="检查路径；或给出 <root>/recipe-compositions/ 中已保存的组合 id", path="$")
        try:
            doc = read_json(p)
        except Exception as exc:  # noqa: BLE001
            raise AppError("NF-RCP-001", message=f"组合文件不是合法 JSON: {raw}: {exc}",
                           fix="按 closed schema 修复 JSON 语法/重复键/浮点", path="$") from exc
        return doc, {"kind": "file", "path": str(p.resolve())}
    if not ID_RE.fullmatch(raw):
        raise AppError("NF-RCP-010", message=f"composition 目标既不是已存在的 .json 文件，也不是合法 id（rcpcomp-...）: {raw!r}",
                       fix="用 nf recipe-composition list 查看已保存组合 id", path="$")
    sp = compositions_dir(root) / f"{raw}.json"
    if not sp.is_file():
        raise AppError("NF-RCP-010", message=f"做法组合不存在: {raw}（期望 {sp}）",
                       fix="用 nf recipe-composition list 查看已保存组合；或先 save", path=str(sp))
    try:
        doc = read_json(sp)
    except Exception as exc:  # noqa: BLE001
        raise AppError("NF-RCP-001", message=f"已保存组合不是合法 JSON: {sp}: {exc}",
                       fix="从备份恢复或重新 save 合法组合；不要手改 store 文件", path=str(sp)) from exc
    return doc, {"kind": "store", "path": str(sp)}


# --------------------------------------------------------------------------- save (S2 zero-write)

def save_composition(root: Path, doc: Any, *, confirm: bool = False) -> dict:
    root = Path(root)
    if not confirm:
        raise AppError("NF-RCP-011", message="save 必须显式 --confirm；未写任何文件",
                       fix="确认内容后加 --confirm 再 save", path="$")
    validation = build_validation(doc, root)
    if not validation["valid"]:
        first = validation["issues"][0]
        raise AppError(first["code"],
                       message=f"保存被拒（零写）：{first['reason']}（共 {len(validation['issues'])} 条）",
                       fix=first["fix"], path=first["path"],
                       result={"validation": validation, "written": False})
    assert isinstance(doc, dict)
    target_dir = compositions_dir(root)
    path = target_dir / f"{doc['id']}.json"
    status = "saved"
    if path.exists():
        try:
            existing = read_json(path)
        except Exception:  # noqa: BLE001
            existing = None
        if existing == doc:
            status = "already"
        else:
            raise AppError("NF-RCP-012", message=f"做法组合 id 已存在且内容不同: {doc['id']}（{path}）；未覆盖任何文件",
                           fix="换一个新 id（不要覆盖旧组合）；需要改版请手工生成新 id/version 的完整组合并重算 composition_digest",
                           path=f"$.id")
    if status == "saved":
        write_json_atomic(path, doc, canonical=False)
    return {
        "schema": "nf-recipe-composition-save/1",
        "status": status,
        "composition_id": doc["id"],
        "version": doc["version"],
        "composition_digest": doc["composition_digest"],
        "path": str(path),
        "validation_digest": validation["validation_digest"],
    }


# --------------------------------------------------------------------------- list/show (read-only)

def list_compositions(root: Path) -> dict:
    root = Path(root)
    d = compositions_dir(root)
    entries: list[dict] = []
    files = sorted(d.glob("*.json")) if d.is_dir() else []
    for p in files:
        rel = p.relative_to(root).as_posix()
        try:
            doc = read_json(p)
            validation = build_validation(doc, root)
            if isinstance(doc, dict):
                entries.append({
                    "id": doc.get("id") if isinstance(doc.get("id"), str) else p.stem,
                    "name": doc.get("name") if isinstance(doc.get("name"), str) else None,
                    "version": doc.get("version") if isinstance(doc.get("version"), int) else None,
                    "composition_digest": doc.get("composition_digest") if isinstance(doc.get("composition_digest"), str) else None,
                    "component_count": validation["summary"]["components"],
                    "connection_count": validation["summary"]["connections"],
                    "valid": validation["valid"],
                    "issue_count": len(validation["issues"]),
                    "codes": validation["summary"]["codes"],
                    "path": rel,
                })
            else:
                entries.append({"id": p.stem, "name": None, "version": None, "composition_digest": None,
                                "component_count": 0, "connection_count": 0, "valid": False,
                                "issue_count": 1, "codes": ["NF-RCP-001"], "path": rel})
        except Exception as exc:  # noqa: BLE001
            entries.append({"id": p.stem, "name": None, "version": None, "composition_digest": None,
                            "component_count": 0, "connection_count": 0, "valid": False,
                            "issue_count": 1, "codes": ["NF-RCP-001"], "path": rel,
                            "reason": str(exc)[:200]})
    entries.sort(key=lambda e: (str(e.get("id") or ""), str(e.get("path") or ""), int(e.get("version") or 0)))
    base = {"schema": "nf-recipe-composition-list/1", "compositions": entries, "count": len(entries)}
    base["list_digest"] = digest(base)
    return base


def show_composition(root: Path, ref: str | None = None, file_path: str | None = None) -> dict:
    root = Path(root)
    doc, source = load_target(root, ref, file_path)
    validation = build_validation(doc, root)
    structural = _structural_issues(doc) if isinstance(doc, dict) else [_issue("NF-RCP-001", "$", "顶层不是对象", "按 schema 修复")]
    if structural:
        first = validation["issues"][0] if validation["issues"] else structural[0]
        raise AppError(first["code"], message=f"show 失败：{first['reason']}", fix=first["fix"],
                       path=first["path"], result={"validation": validation})
    digest_issue = next((i for i in validation["issues"] if i["code"] == "NF-RCP-009"), None)
    if digest_issue is not None:
        raise AppError("NF-RCP-009", message=f"show 失败（tamper）：{digest_issue['reason']}",
                       fix=digest_issue["fix"], path=digest_issue["path"], result={"validation": validation})
    return {
        "schema": "nf-recipe-composition-show/1",
        "source": source,
        "composition": doc,
        "composition_digest": doc["composition_digest"],
        "recomputed_digest": _safe_composition_digest(doc),
        "valid": validation["valid"],
        "issues": validation["issues"],
        "validation_digest": validation["validation_digest"],
    }


# --------------------------------------------------------------------------- upgrades (S4)

def _derived_interface(recipe: dict) -> dict:
    ps = recipe.get("parameter_schema")
    props = ps.get("properties") if isinstance(ps, dict) and isinstance(ps.get("properties"), dict) else {}
    req_raw = ps.get("required") if isinstance(ps, dict) and isinstance(ps.get("required"), list) else []
    required = {x for x in req_raw if isinstance(x, str)}
    params: dict[str, dict] = {}
    for name in sorted(props):
        sch = props[name]
        if not isinstance(sch, dict):
            sch = {}
        typ = sch.get("type")
        if isinstance(typ, str):
            t = typ
        elif isinstance(typ, list):
            t = "|".join(sorted(str(x) for x in typ))
        else:
            t = "any"
        enum = sch.get("enum")
        params[name] = {
            "type": t,
            "required": name in required,
            "enum": list(enum) if isinstance(enum, list) else None,
            "default": sch.get("default") if "default" in sch else None,
            "has_default": "default" in sch,
        }
    presets = recipe.get("output_presets") if isinstance(recipe.get("output_presets"), list) else []
    return {"form": recipe.get("form") if isinstance(recipe.get("form"), str) else "",
            "output_presets": [str(x) for x in presets], "parameters": params}


def _diff_interface(old_doc: dict, new_doc: dict) -> list[dict]:
    old = _derived_interface(old_doc)
    new = _derived_interface(new_doc)
    changes: list[dict] = []
    oldp, newp = old["parameters"], new["parameters"]
    for name in sorted(set(oldp) | set(newp)):
        path = f"$.parameter_schema.properties.{name}"
        if name in oldp and name not in newp:
            changes.append({"code": "param_removed", "path": path, "impact": "breaking",
                            "reason": f"升级移除了参数 '{name}'（旧类型 {oldp[name]['type']}）",
                            "old": oldp[name]["type"]})
        elif name not in oldp and name in newp:
            req = newp[name]["required"]
            changes.append({"code": "required_param_added" if req else "param_added",
                            "path": path, "impact": "breaking" if req else "compatible",
                            "reason": f"升级新增参数 '{name}'（{newp[name]['type']}，{'必填' if req else '可选'}）",
                            "new": newp[name]["type"]})
        else:
            o, n = oldp[name], newp[name]
            if o["type"] != n["type"]:
                changes.append({"code": "param_type_changed", "path": path, "impact": "breaking",
                                "reason": f"参数 '{name}' 类型 {o['type']} -> {n['type']}",
                                "old": o["type"], "new": n["type"]})
            if not o["required"] and n["required"]:
                changes.append({"code": "param_became_required", "path": path, "impact": "breaking",
                                "reason": f"参数 '{name}' 从可选变为必填", "old": False, "new": True})
            oe, ne = o["enum"], n["enum"]
            if oe is not None and ne is not None:
                removed = [v for v in oe if v not in ne]
                added = [v for v in ne if v not in oe]
                if removed:
                    changes.append({"code": "param_enum_narrowed", "path": path, "impact": "breaking",
                                    "reason": f"参数 '{name}' 枚举收窄，移除旧值 {removed}", "old": oe, "new": ne})
                if added and not removed:
                    changes.append({"code": "param_enum_widened", "path": path, "impact": "compatible",
                                    "reason": f"参数 '{name}' 枚举放宽，新增 {added}", "old": oe, "new": ne})
            elif oe is not None and ne is None:
                changes.append({"code": "param_enum_widened", "path": path, "impact": "compatible",
                                "reason": f"参数 '{name}' 移除枚举限制", "old": oe, "new": None})
            elif oe is None and ne is not None:
                changes.append({"code": "param_enum_restricted", "path": path, "impact": "breaking",
                                "reason": f"参数 '{name}' 新增枚举限制 {ne}", "old": None, "new": ne})
            if o["has_default"] != n["has_default"] or o["default"] != n["default"]:
                changes.append({"code": "param_default_changed", "path": path, "impact": "compatible",
                                "reason": f"参数 '{name}' 默认值变化", "old": o["default"] if o["has_default"] else None,
                                "new": n["default"] if n["has_default"] else None})
    oldset, newset = set(old["output_presets"]), set(new["output_presets"])
    for p in sorted(oldset - newset):
        changes.append({"code": "output_preset_removed", "path": "$.output_presets", "impact": "breaking",
                        "reason": f"升级移除了输出预设 '{p}'；依赖该预设的产物面需人工确认", "old": p})
    for p in sorted(newset - oldset):
        changes.append({"code": "output_preset_added", "path": "$.output_presets", "impact": "compatible",
                        "reason": f"升级新增输出预设 '{p}'", "new": p})
    if old["form"] != new["form"]:
        changes.append({"code": "form_changed", "path": "$.form", "impact": "breaking",
                        "reason": f"recipe form {old['form']} -> {new['form']}（交付形态契约变化）",
                        "old": old["form"], "new": new["form"]})
    changes.sort(key=lambda c: (c["path"], c["code"], json.dumps(c.get("old"), sort_keys=True, ensure_ascii=False),
                                json.dumps(c.get("new"), sort_keys=True, ensure_ascii=False)))
    return changes


def build_upgrades(doc: Any, root: Path | str, *, validation: dict | None = None,
                   store: dict | None = None) -> dict:
    root = Path(root)
    validation = validation or build_validation(doc, root)
    if not validation["valid"]:
        _raise_first(validation, "upgrades 需要合法组合")
    assert isinstance(doc, dict)
    store = store or _load_recipe_store(root)
    comps_out: list[dict] = []
    n_ok = n_up = n_break = 0
    for comp in doc["components"]:
        rid = comp["recipe_id"]
        pv = comp["recipe_version"]
        bucket = store["index"][rid]
        entry = bucket[pv]
        latest_v = max(bucket.keys(), key=_ver_tuple)
        latest = bucket[latest_v]
        upgrade_available = _ver_tuple(latest_v) > _ver_tuple(pv)
        pinned = {"version": pv, "digest": comp["recipe_digest"]}
        latest_ref = {"version": latest_v, "digest": latest["digest"]}
        if upgrade_available:
            n_up += 1
            changes = _diff_interface(entry["doc"], latest["doc"])
            breaking = any(c["impact"] == "breaking" for c in changes)
            if breaking:
                n_break += 1
            implementation_changed = entry["doc"].get("refs") != latest["doc"].get("refs")
            status = "upgrade_available"
        else:
            n_ok += 1
            changes = []
            breaking = False
            implementation_changed = False
            status = "ok"
        comps_out.append({
            "step_id": comp["step_id"],
            "recipe_id": rid,
            "pinned": pinned,
            "latest": latest_ref,
            "status": status,
            "upgrade_available": upgrade_available,
            "digest_changed": latest["digest"] != comp["recipe_digest"],
            "implementation_changed": implementation_changed,
            "interface": {
                "basis": BASIS,
                "compatible": not breaking,
                "breaking": breaking,
                "changes": changes,
            },
        })
    base = {
        "schema": UPGRADES_SCHEMA,
        "composition_id": doc["id"],
        "composition_version": doc["version"],
        "composition_digest": doc["composition_digest"],
        "components": comps_out,
        "summary": {
            "total": len(comps_out),
            "ok": n_ok,
            "upgrade_available": n_up,
            "breaking": n_break,
            "compatible": n_up - n_break,
        },
        "up_to_date": n_up == 0,
        "auto_upgrade": False,
    }
    base["upgrades_digest"] = digest(base)
    return base


# --------------------------------------------------------------------------- expand (S3)

def _norm_port(p: dict, *, with_required: bool) -> dict:
    out = {"name": p["name"], "type": p["type"]}
    if with_required:
        out["required"] = bool(p.get("required", False))
    if "schema" in p:
        out["schema"] = p["schema"]
    if "description" in p:
        out["description"] = p["description"]
    return out


def _recipe_params(recipe: dict) -> list[dict]:
    derived = _derived_interface(recipe)
    return [{"name": name, "type": info["type"], "required": bool(info["required"])}
            for name, info in derived["parameters"].items()]


def _recipe_steps(recipe: dict, qualified_id: str) -> tuple[list[dict], str]:
    df = recipe.get("derived_from")
    raw = df.get("steps") if isinstance(df, dict) and isinstance(df.get("steps"), list) else []
    out: list[dict] = []
    for k, s in enumerate(raw):
        if not isinstance(s, dict):
            continue
        sid = str(s.get("id") or f"step-{k + 1}")
        item: dict[str, Any] = {"qualified_id": f"{qualified_id}.{sid}"}
        for key in ("id", "action", "label", "status"):
            if isinstance(s.get(key), str):
                item[key] = s[key]
        out.append(item)
    return out, ("derived_from.steps" if out else "none")


def build_expansion(doc: Any, root: Path | str, *, validation: dict | None = None,
                    store: dict | None = None) -> dict:
    root = Path(root)
    validation = validation or build_validation(doc, root)
    if not validation["valid"]:
        _raise_first(validation, "expand 需要合法组合")
    assert isinstance(doc, dict)
    store = store or _load_recipe_store(root)
    cid = doc["id"]
    steps: list[dict] = []
    for i, comp in enumerate(doc["components"]):
        entry = store["index"][comp["recipe_id"]][comp["recipe_version"]]
        recipe = entry["doc"]
        sid = comp["step_id"]
        qid = f"{cid}.{sid}"
        rst, rsrc = _recipe_steps(recipe, qid)
        presets = recipe.get("output_presets") if isinstance(recipe.get("output_presets"), list) else []
        steps.append({
            "qualified_id": qid,
            "step_id": sid,
            "ordinal": i + 1,
            "path": f"$.components[{i}]",
            "recipe": {
                "id": comp["recipe_id"],
                "version": comp["recipe_version"],
                "digest": comp["recipe_digest"],
                "title": recipe.get("title") if isinstance(recipe.get("title"), str) else "",
                "form": recipe.get("form") if isinstance(recipe.get("form"), str) else "",
                "output_presets": [str(x) for x in presets],
                "parameters": _recipe_params(recipe),
            },
            "inputs": [_norm_port(p, with_required=True) for p in comp["inputs"]],
            "outputs": [_norm_port(p, with_required=False) for p in comp["outputs"]],
            "recipe_steps": rst,
            "recipe_steps_source": rsrc,
        })
    step_by_id = {c["step_id"]: c for c in doc["components"]}
    edges: list[dict] = []
    consumed: dict[str, list[dict]] = {inp["name"]: [] for inp in doc["inputs"]}
    for i, conn in enumerate(doc["connections"]):
        frm, to = conn["from"], conn["to"]
        tstep, tport = to["step"], to["port"]
        to_obj = {"step": tstep, "qualified_step": f"{cid}.{tstep}", "port": tport}
        if "input" in frm:
            from_obj = {"input": frm["input"]}
            kind = "composition_input"
            consumed.setdefault(frm["input"], []).append(dict(to_obj))
        else:
            from_obj = {"step": frm["step"], "qualified_step": f"{cid}.{frm['step']}", "port": frm["port"]}
            kind = "component_output"
        edges.append({"edge_id": f"edge-{i + 1}", "path": f"$.connections[{i}]", "kind": kind,
                      "from": from_obj, "to": to_obj})
    inputs_out: list[dict] = []
    for p in doc["inputs"]:
        np = _norm_port(p, with_required=True)
        np["consumed_by"] = consumed.get(p["name"], [])
        inputs_out.append(np)
    outputs_out: list[dict] = []
    for o in doc["outputs"]:
        frm = o["from"]
        comp = step_by_id[frm["step"]]
        item = _norm_port(o, with_required=False)
        item["from"] = {
            "step": frm["step"], "qualified_step": f"{cid}.{frm['step']}", "port": frm["port"],
            "recipe_id": comp["recipe_id"], "recipe_version": comp["recipe_version"],
        }
        outputs_out.append(item)
    base = {
        "schema": EXPANDED_SCHEMA,
        "composition_id": cid,
        "composition_name": doc["name"],
        "composition_version": doc["version"],
        "composition_digest": doc["composition_digest"],
        "steps": steps,
        "edges": edges,
        "inputs": inputs_out,
        "outputs": outputs_out,
        "recipe_interface_basis": BASIS,
        "executes": False,
    }
    base["expanded_digest"] = digest(base)
    return base


# --------------------------------------------------------------------------- verify (S5)

def verify_composition(root: Path, ref: str | None = None, file_path: str | None = None) -> dict:
    root = Path(root)
    doc, _source = load_target(root, ref, file_path)
    validation = build_validation(doc, root)
    issues = validation["issues"]
    structural_ok = isinstance(doc, dict) and not _structural_issues(doc)
    computed = _safe_composition_digest(doc)
    digest_ok = bool(structural_ok and isinstance(doc, dict) and computed == doc.get("composition_digest"))
    pinned_ok = not any(i["code"] in ("NF-RCP-002", "NF-RCP-003") for i in issues)
    report = {
        "schema": VERIFY_SCHEMA,
        "verified": not issues,
        "composition_id": validation["composition_id"],
        "composition_digest": validation["composition_digest"],
        "recomputed_digest": computed,
        "pinned_recipes_checked": validation["summary"]["recipes_checked"],
        "checks": {
            "schema": structural_ok,
            "digest": digest_ok,
            "semantics": not issues,
            "pinned_recipes": pinned_ok,
        },
        "issues": issues,
    }
    report["verify_digest"] = digest(report)
    if issues:
        first = None
        for code in ("NF-RCP-009", "NF-RCP-003", "NF-RCP-001"):
            first = next((i for i in issues if i["code"] == code), None)
            if first is not None:
                break
        if first is None:
            first = issues[0]
        raise AppError(first["code"],
                       message=f"做法组合 verify 失败：{first['reason']}（共 {len(issues)} 条）",
                       fix=first["fix"], path=first["path"], result=report)
    return report
