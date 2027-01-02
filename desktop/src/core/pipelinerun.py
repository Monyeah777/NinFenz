"""管线抽象执行（dry-run）→ 执行图（机制借鉴 Pipelex `dry_run_pipeline` → GraphSpec）。

NF 此前只能回答「管线**声明**自洽吗」（静态 check），回答不了「这条管线**跑得通**吗」。
本模块补这一层：**不调模型、不动状态、不写盘**，只用声明跑一遍。

判决分层（关键：把「真错」与「NF 执行模型决定的待裁决项」分开，避免噪声门禁）：

- **hard**（真缺陷）：模块在仓库找不到；依赖落在**严格更后的层**。
- **advisory**（不判死，据实标注）：同层内依赖序（NF 的 I5 明确「最终执行顺序以注册表
  合并为准，禁止硬编码」）；事件订阅方在本执行集内无发布方（可能由 references 跨包
  闭包或外部域包提供）。

执行集 = 官方核心基座（registry.json `modules[]`，随每次装配恒执行）∪ 管线各层模块。
纪律：纯标准库；只读；不执行任何生成。
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from core import json_doc
from core.models import fid_key
from core.pipeline_graph_index import (
    _core_ids,
    _index_records,
    _module_files as _scan_module_files,
    _ModuleIndex,
    _resolve,
)
from core.pipeline_loader import load_pipeline_file


def _module_files(root: str = ".") -> Dict[str, Dict[str, Any]]:
    from core import conformance_scan, io_types
    return _scan_module_files(root, conformance_scan._fence_yaml, io_types.parse_io_types)


def graph(pipeline_path: str, root: str = ".",
          overrides: Optional[Dict[str, List[str]]] = None,
          index: Optional[Dict[str, Dict[str, Any]]] = None,
          core: Optional[List[str]] = None) -> Dict[str, Any]:
    """跑一遍管线声明 → 执行图 JSON（hard/issues 与 advisory/notes 分列）。

    index / core 可由调用方注入：全仓 sweep 下二者对每条管线都是同一份，逐条重建即
    重复读盘（见 sweep）。缺省仍各自现算，单条调用与既有测试行为不变。
    """
    abs_path = (pipeline_path if os.path.isabs(pipeline_path)
                else os.path.join(root, pipeline_path))
    pl = load_pipeline_file(abs_path)
    if pl is None:
        raise ValueError("管线解析失败：%s（修复指引：检查 frontmatter 与代码围栏闭合）"
                         % pipeline_path)
    if index is None:
        index = _module_files(root)
    if not isinstance(index, _ModuleIndex):
        index = _index_records(list(index.values()))
    if core is None:
        core = _core_ids(root)
    st: Dict[str, Any] = {"issues": [], "notes": [], "steps": [], "edges": [],
                          "tokens": [], "published": {}, "subscribed": {},
                          "layer_of": {}, "executed": [], "done": set()}
    _prepare_graph(overrides, pl, index, core, st)
    _execute_plans(_plan_layers(pl, overrides, index, st), index, st)
    _event_notes(st)
    # 类型面（io_types）：仅在本执行集内判**可证**事项（未收窄不判死）
    type_issues_before = len(st["issues"])
    kind_of_token = _collect_kinds(st["executed"], index, st["issues"])
    _check_input_types(st["executed"], index, st["issues"])
    return _graph_result(pl, pipeline_path, core, st, kind_of_token, type_issues_before)


def _prepare_graph(overrides, pl, index, core, st):
    _validate_overrides(overrides, pl, st["issues"])
    for key in sorted(index.ambiguous):
        st["issues"].append(f"模块身份歧义：{key}（修复指引：修正重复规范身份或使用唯一限定 ID）")
    _base_pool(core, index, st)


def _plan_layers(pl, overrides, index, st):
    plans = []
    for idx, layer in enumerate(pl.layers, 1):
        refs = _layer_selection(overrides, layer, st["issues"])
        lctx = _plan_layer(idx, layer, refs, index, st)
        lctx["strict_order"] = pl.structure_type in {"linear", "techdoc"}
        plans.append(lctx)
        for rec in lctx["records"]:
            st["layer_of"].setdefault(rec["cat_id"], []).append(idx)
    return plans


def _layer_selection(overrides, layer, issues):
    overridden = overrides is not None and layer.id in overrides
    refs = list(overrides[layer.id] if overridden else (layer.default_modules or []))
    if overridden and not refs and not layer.optional and layer.default_modules:
        issues.append(f"非可选层不能清空：{layer.id}（修复指引：保留允许集中的有效模块）")
    return refs


def _execute_plans(plans, index, st):
    for lctx in plans:
        for rec in lctx["records"]:
            _run_layer_record(rec, lctx, index, st)
        st["steps"].append(lctx["step"])


def _graph_result(pl, pipeline_path, core, st, kind_of_token, type_issues_before):
    stats = _graph_stats(st, pl, core, kind_of_token, type_issues_before)
    return {"schema": "nf-graphspec/1",
            "pipeline": {"id": pl.id, "name": pl.name,
                         "structure_type": pl.structure_type,
                         "path": str(pipeline_path).replace("\\\\", "/")},
            "steps": st["steps"], "edges": st["edges"], "tokens": st["tokens"],
            "events": {"published": sorted(st["published"])},
            "issues": st["issues"], "notes": st["notes"], "stats": stats}


def _validate_overrides(overrides, pl, issues: list[str]) -> None:
    if overrides is None:
        return
    if not isinstance(overrides, dict):
        raise ValueError("overrides 必须为层 ID 到模块 ID 列表的映射（修复指引：传入对象）")
    layers = {layer.id for layer in pl.layers}
    for key, refs in overrides.items():
        if not isinstance(key, str) or not isinstance(refs, list) or not all(
                isinstance(ref, str) and ref for ref in refs):
            raise ValueError(
                "overrides 的层 ID 与模块 ID 必须为字符串、值必须为列表（修复指引：检查参数）")
        if key not in layers:
            issues.append(f"未知覆盖层：{key}（修复指引：使用管线声明的层 ID）")


def _base_pool(core: List[str], index: Dict[str, Dict[str, Any]],
               st: Dict[str, Any]) -> None:
    """基座先跑：已解析的核心件进入池，不以裸号代替身份。"""
    for ref in core:
        rec = _resolve(ref, index)
        if rec:
            st["done"].add(rec["cat_id"])
            _record_events(rec["cat_id"], rec, st)
        else:
            st["issues"].append(
                f"核心基座模块未在仓库找到：{ref}（修复指引：核对 registry.json 与模块身份）")


def _plan_layer(idx: int, layer, refs: list[str],
                index: dict[str, dict[str, Any]], st: dict[str, Any]) -> dict[str, Any]:
    """先准入，再执行；非法声明不能将允许集退化为不限。"""
    step = {"index": idx, "layer": layer.id, "layer_name": layer.name,
            "optional": bool(layer.optional), "modules": [], "missing": []}
    allowed, valid_allowed = _allowed_members(layer, index, st)
    records = []
    for ref in refs:
        rec = _resolve(str(ref), index)
        if rec is None:
            step["missing"].append(str(ref))
            st["issues"].append(
                f"模块未在仓库找到：{ref}（层 {layer.id}）"
                "（修复指引：核对 04_模块库/community/*/modules 的文件名与类别限定）")
        elif not valid_allowed or (layer.allowed_modules and rec["cat_id"] not in allowed):
            step["missing"].append(str(ref))
            st["issues"].append(
                f"模块不在允许集：{ref}（层 {layer.id}）（修复指引：核对 allowed_modules）")
        else:
            records.append(rec)
    return {"idx": idx, "step": step, "records": records,
            "same_layer": {rec["cat_id"] for rec in records}}


def _allowed_members(layer, index, st):
    allowed = set()
    valid_allowed = True
    for ref in layer.allowed_modules:
        rec = _resolve(ref, index)
        if rec is None:
            st["issues"].append(
                f"允许集引用无效：{ref}（层 {layer.id}）（修复指引：核对 allowed_modules 的身份）")
            valid_allowed = False
        else:
            allowed.add(rec["cat_id"])
    return allowed, valid_allowed


def _run_layer_record(rec: Dict[str, Any], lctx: Dict[str, Any],
                      index: Dict[str, Dict[str, Any]], st: Dict[str, Any]) -> None:
    mid = rec["cat_id"]
    st["executed"].append(mid)
    lctx["step"]["modules"].append({"id": mid, "path": rec["path"],
                                    "has_contract": rec["has_contract"]})
    for dep in rec["inputs"]:
        _dep_edge(dep, mid, lctx, index, st)
    st["done"].add(mid)
    _record_events(mid, rec, st)


def _dep_edge(dep: str, mid: str, lctx: Dict[str, Any],
              index: Dict[str, Dict[str, Any]], st: Dict[str, Any]) -> None:
    """判一条依赖：已执行 / 同层 / 违约 / 跨包外部。"""
    done = st["done"]
    rec_dep = _resolve(dep, index)
    ambiguous: set[str] = getattr(index, "ambiguous", set())
    if dep in ambiguous or fid_key(dep) in ambiguous:
        st["issues"].append(f"依赖身份歧义：{mid} ← {dep}（修复指引：使用唯一规范身份）")
        return
    dep_id = rec_dep["cat_id"] if rec_dep else dep
    if rec_dep is not None and dep_id in done:
        st["edges"].append({"from": dep_id, "to": mid, "kind": "input"})
        return
    if rec_dep is not None and dep_id in lctx["same_layer"]:
        st["notes"].append({"category": "同层依赖序",
                            "detail": f"{mid} ← {dep_id}（以注册表合并顺序为准）"})
        st["edges"].append({"from": dep_id, "to": mid, "kind": "input"})
        return
    _unmet_dependency(mid, dep_id, lctx, st)


def _unmet_dependency(mid, dep_id, lctx, st):
    dep_layers = st["layer_of"].get(dep_id, [])
    if dep_layers and min(dep_layers) > lctx["idx"]:
        if lctx["strict_order"]:
            st["issues"].append(
                f"依赖序违约：{mid} 依赖 {dep_id}，但 {dep_id} 未在其之前执行"
                "（修复指引：前移提供方层位，或把该模块移出本层 default）")
        else:
            st["notes"].append({"category": "非线性依赖序待裁决",
                                "detail": f"{mid} ← {dep_id}（声明层序不足以证明运行顺序）"})
        return
    # 既不在本执行集、也不在更后层：可能由 references 跨包闭包或外部域包提供
    st["notes"].append({"category": "跨包/外部依赖",
                        "detail": f"{mid} ← {dep_id}（可能由 references 闭包或外部域包提供）"})


def _record_events(mid: str, rec: Dict[str, Any], st: Dict[str, Any]) -> None:
    """模块的产出 token 与发布/订阅事件进入池。"""
    for tok in rec["outputs"]:
        if tok not in st["tokens"]:
            st["tokens"].append(tok)
    for ev in rec["publish"]:
        st["published"].setdefault(ev, mid)
    for ev in rec["subscribe"]:
        st["subscribed"].setdefault(ev, []).append(mid)


def _event_notes(st: Dict[str, Any]) -> None:
    """订阅了但无人发布的事件 → advisory note。"""
    for ev, subs in sorted(st["subscribed"].items()):
        if ev not in st["published"]:
            st["notes"].append({"category": "跨包/外部事件",
                                "detail": "%s ← %s（可能由 references 跨包闭包或外部域包提供）"
                                          % ("、".join(sorted(set(subs))), ev)})


def _io_map(rec: Dict[str, Any], side: str) -> Dict[str, str]:
    """模块 io_types 的某一面（inputs/outputs）。"""
    return (rec.get("io_types") or {}).get(side) or {}


def _merge_kind(kind_of_token: Dict[str, str], tok: str, kind: str,
                issues: List[str]) -> None:
    """登记 token 的输出类型；冲突记 issue。"""
    if kind == "untyped":
        return
    prev = kind_of_token.get(tok)
    if prev and prev != kind:
        issues.append("类型冲突：token %s 同时被声明为 %s 与 %s"
                      "（修复指引：对齐各模块 io_types.outputs）"
                      % (tok, prev, kind))
    kind_of_token.setdefault(tok, kind)


def _collect_kinds(executed: List[str], index: Dict[str, Dict[str, Any]],
                   issues: List[str]) -> Dict[str, str]:
    """收集执行集内各 token 的输出类型。"""
    kind_of_token: Dict[str, str] = {}
    for mid in executed:
        rec = _resolve(mid, index)
        if not rec:
            continue
        for tok, kind in _io_map(rec, "outputs").items():
            _merge_kind(kind_of_token, tok, kind, issues)
    return kind_of_token


def _got_types(dep: str, index: Dict[str, Dict[str, Any]]) -> List[str]:
    """依赖方声明可提供的输出类型集合。"""
    dep_rec = _resolve(dep, index)
    if not dep_rec:
        return []
    return sorted({v for v in _io_map(dep_rec, "outputs").values() if v != "untyped"})


def _check_input_types(executed: List[str], index: Dict[str, Dict[str, Any]],
                       issues: List[str]) -> None:
    """输入类型面：期望类型是否被依赖方声明。"""
    for mid in executed:
        rec = _resolve(mid, index)
        if not rec:
            continue
        for dep, want in _io_map(rec, "inputs").items():
            if want in ("untyped", "state"):
                continue
            got = _got_types(dep, index)
            if got and want not in got:
                issues.append("类型不匹配：%s 期望 %s 提供 %s，而 %s 声明输出类型 %s"
                              "（修复指引：对齐 io_types 或调整依赖）"
                              % (mid, dep, want, dep, got))


def _graph_stats(st: Dict[str, Any], pl, core: List[str],
                 kind_of_token: Dict[str, str], type_issues_before: int) -> Dict[str, Any]:
    """执行图统计段。"""
    steps = st["steps"]
    issues = st["issues"]
    return {"layers": len(pl.layers),
            "modules": sum(len(s["modules"]) for s in steps),
            "missing": sum(len(s["missing"]) for s in steps), "core_base": len(core),
            "tokens": len(st["tokens"]), "events_published": len(st["published"]),
            "typed_tokens": len(kind_of_token),
            "issues": len(issues), "type_issues": len(issues) - type_issues_before,
            "notes": len(st["notes"])}


def discover(root: str = ".") -> List[str]:
    """仓库内全部管线文件（03_管线库 + community/*/pipelines）。"""
    hits: List[str] = []
    for pat in ("03_管线库/*.md", "community/*/pipelines/*.md"):
        hits += [Path(p).as_posix() for p in sorted(Path(root).glob(pat))]
    return hits


def sweep(root: str = ".") -> Tuple[List[str], Dict[str, Any]]:
    """全仓管线扫一遍 → (hard issues, stats)（供门禁聚合）。

    效率（实测）：228 条管线若各自建索引，就是 228 × 248 份模块文档的 glob + 读 + YAML
    解析（约 5.6 万次读盘），`nf conformance` 里这一项独占 **40 s**。模块索引在一次 sweep
    内**只建一次**、逐条复用。刻意**不做进程级常驻**：同进程里「先写模块再扫描」会读到
    陈旧索引，故共享范围只在本函数这一次调用内。
    """
    issues: List[str] = []
    total: Dict[str, Any] = {"pipelines": 0, "notes": 0, "modules": 0, "core_base": 0}
    buckets: Dict[str, int] = {}
    items: List[Dict[str, str]] = []
    index = _module_files(root)
    core = _core_ids(root)
    for p in discover(root):
        g = graph(p, root, index=index, core=core)
        total["pipelines"] += 1
        total["notes"] += g["stats"]["notes"]
        total["modules"] += g["stats"]["modules"]
        total["core_base"] = max(total["core_base"], g["stats"]["core_base"])
        issues += ["%s：%s" % (g["pipeline"]["id"], i) for i in g["issues"]]
        for n in g["notes"]:
            cat = n.get("category", "未分类") if isinstance(n, dict) else "未分类"
            buckets[cat] = buckets.get(cat, 0) + 1
            items.append({"pipeline": g["pipeline"]["id"], "category": cat,
                          "detail": n.get("detail", "") if isinstance(n, dict) else str(n)})
    total["advisory_buckets"] = buckets
    total["advisory_items"] = items
    return issues, total


def advisory_report(root: str = ".", write: bool = False) -> Dict[str, Any]:
    """advisory 分类台账：把「不判死的提示」按类别计数落盘（可归档、可追踪收敛）。"""
    issues, total = sweep(root)
    doc = {"schema": "nf-pipeline-advisory/1",
           "note": ("管线抽象执行的 advisory（同层顺序 / 跨包依赖 / 跨包事件）——"
                    "不判死，但需分类可见；类别计数下降即缺口收敛。"),
           "pipelines": total["pipelines"], "counts": total["advisory_buckets"],
           "total": total["notes"], "items": total["advisory_items"]}
    if write:
        from core import atomic_write  # 在仓协议件：原子落盘（2026-10-01）
        p = Path(root) / "protocol" / "pipeline_advisory.json"
        atomic_write.write_text(p, json.dumps(doc, ensure_ascii=False, indent=2,
                                              sort_keys=True) + "\n")
    return doc


def verify_advisory(root: str = ".") -> Tuple[List[str], Dict[str, Any]]:
    """台账与实时重算一致（类别计数不得悄悄变）。"""
    live = advisory_report(root)
    issues: List[str] = []
    p = Path(root) / "protocol" / "pipeline_advisory.json"
    if not p.is_file():
        issues.append("缺 advisory 台账 protocol/pipeline_advisory.json"
                      "（修复指引：nf pipeline dryrun --all --write-advisory）")
        return issues, {"total": live["total"]}
    try:
        committed = json_doc.load(p, dict, what=p.name)
        if committed.get("counts") != live["counts"]:
            issues.append("advisory 台账过期：记录 %s ≠ 实测 %s"
                          "（修复指引：重建台账）"
                          % (committed.get("counts"), live["counts"]))
    except ValueError:
        issues.append("advisory 台账 JSON 不可解析")
    return issues, {"total": live["total"], "counts": live["counts"]}
