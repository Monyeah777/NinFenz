"""combo_workbench 投影子域：把 selection 交给 pack_combo.combine，产出 union/dedupe/usage/gaps。"""
from __future__ import annotations

import copy
import hashlib
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Dict, List

from core.combo_workbench_base import (
    _combo_digest_of,
    _gap,
    _module_maps,
    _repo_path,
    canonical_selection,
    selection_digest,
)


def _project_resolution(sel: Dict[str, Any], all_mods: Dict[str, Any],
                        contracts: Dict[str, Any], by_stem: Dict[str, set]):
    unknown_modules: List[str] = []
    ambiguous_modules: List[Dict[str, Any]] = []
    resolved_modules: List[str] = []
    for mid in sel["modules"]:
        rec = all_mods.get(mid) or contracts.get(mid)
        if rec and str(rec.get("id") or mid) == mid:
            resolved_modules.append(mid)
            continue
        if ":" not in mid and by_stem.get(mid):
            ambiguous_modules.append({"input": mid, "candidates": sorted(by_stem[mid])})
        else:
            unknown_modules.append(mid)
    return sorted(set(resolved_modules)), unknown_modules, ambiguous_modules


def _module_doc_digest(repo: Path, pname: str, mid: str) -> str:
    # 注意：同名模块 id 在两个包里时 contract 表只留最后一份 rec（path 会串包）；必须按包目录
    # 扫 modules/*.md 找本包自己的定义文档，才能按内容判断「同 id 同内容 vs 不同内容」。
    from core import conformance_scan as _csc
    mdir = repo / "community" / pname / "modules"
    if not mdir.is_dir():
        return ""
    for p in sorted(mdir.glob("*.md")):
        try:
            text = p.read_text(encoding="utf-8")
        except OSError:  # 静默跳过理由：可选面/缺失即按缺省处理（调用方按缺失如实呈现，不改变判定）
            continue
        fenced = _csc._fence_yaml(text, "machine_contract") or {}
        mc = fenced.get("machine_contract") if isinstance(fenced, dict) else None
        rid = str((mc or {}).get("id") or p.stem.split("_")[0])
        if rid == mid:
            try:
                return hashlib.sha256(p.read_bytes()).hexdigest()
            except OSError:
                return ""
    return ""


def _source_conflicts(repo: Path, prof: Dict[str, Any], sel: Dict[str, Any]) -> List[Dict[str, Any]]:
    """同 id 冲突按**内容**判定（V6-15）：多包声明同一模块 id 时，模块文档字节摘要相同 = 同内容

    重复（去重为一份，不算冲突，交 V6-15 报告记 info）；不同内容/取不到定义摘要才是硬冲突 gap。
    """
    owners: Dict[str, List[str]] = defaultdict(list)
    for pname in sel["packs"]:
        pr = prof.get(pname)
        if not pr:
            continue
        for rec in pr.get("module_recs") or []:
            mid = str(rec.get("id") or "")
            if mid:
                owners[mid].append(pname)
    conflicts: List[Dict[str, Any]] = []
    for mid in sorted(owners):
        pack_owners = sorted(set(owners[mid]))
        if len(pack_owners) > 1:
            digs = [_module_doc_digest(repo, pn, mid) for pn in pack_owners]
            if any(not d for d in digs) or len(set(digs)) > 1:
                conflicts.append({"module": mid, "packs": pack_owners})
    return conflicts


def _choice_gaps(cert: Dict[str, Any], unknown_modules: List[str],
                 ambiguous_modules: List[Dict[str, Any]],
                 conflicts: List[Dict[str, Any]]) -> List[Dict[str, str]]:
    gaps: List[Dict[str, str]] = []
    for p in cert.get("unknown_packs") or []:
        gaps.append(_gap("unknown_pack", str(p), "包 %s 不在已登记协议包中" % p,
                         "用 nf combine workbench catalog 查已登记包名并修正拼写；或改用 --modules/--assets 组件级选择"))
    for m in unknown_modules:
        gaps.append(_gap("unknown_module", m, "所选模块 id %s 未在模块契约中找到" % m,
                         "用 catalog 查全限定模块 id（包名:模块号）；未知 id 不会被静默丢掉"))
    for a in ambiguous_modules:
        gaps.append(_gap("module_ambiguous", a["input"],
                         "裸模块号 %s 在多个包中同名：%s" % (a["input"], ", ".join(a["candidates"])),
                         "改用全限定模块 id（包名:模块号）明确归属"))
    for c in conflicts:
        gaps.append(_gap("module_source_conflict", c["module"],
                         "多个所选包都声明模块 %s：%s" % (c["module"], ", ".join(c["packs"])),
                         "只保留一个拥有该模块 id 的源包，或去掉冲突包后重选"))
    for m in cert.get("module_missing_contract") or []:
        gaps.append(_gap("module_missing_contract", str(m), "模块 %s 缺机读契约（machine_contract）" % m,
                         "补齐源包模块契约，或去掉该包/模块"))
    return gaps


def _cert_gaps(cert: Dict[str, Any]) -> List[Dict[str, str]]:
    gaps: List[Dict[str, str]] = []
    dep = cert.get("dependency_closure") or {}
    for d in dep.get("dangling") or []:
        gaps.append(_gap("dependency_dangling", str(d.get("needs")),
                         "模块 %s 依赖 %s：组合内无此模块且不是官方核心 13 件" % (d.get("module"), d.get("needs")),
                         "选入提供依赖 %s 的域包或模块（--packs/--modules）后重算" % d.get("needs")))
    unpublished = set(cert.get("events_unpublished") or [])
    for e in (cert.get("event_closure") or {}).get("unbridged") or []:
        # 每个 unbridged 都列 event_unbridged（覆盖证书 event_closure.unbridged）；
        # 若全仓无发布方，再显式列 event_unpublished（覆盖证书 events_unpublished）。
        gaps.append(_gap("event_unbridged", str(e), "订阅的事件 %s 在组合内/官方核心中无发布方" % e,
                         "选入发布 %s 的域包/模块，或改用已桥事件" % e))
        if e in unpublished:
            gaps.append(_gap("event_unpublished", str(e), "订阅的事件 %s 在全仓没有任何发布方" % e,
                             "去掉订阅该事件的模块，或选入/实现发布该事件的模块"))
    for r in cert.get("references_unresolved") or []:
        gaps.append(_gap("reference_unresolved", str(r.get("module_id")),
                         "包 %s 的 references 指向 %s:%s 无法解析" % (r.get("by"), r.get("source_package"), r.get("module_id")),
                         "检查源包 references 或改选能解析该引用的源包"))
    for a in cert.get("assets_unresolved") or []:
        gaps.append(_gap("asset_unresolved", str(a), "资产 %s 未在任何源包 provenance 台账中找到" % a,
                         "用 catalog 查 包名:资产键；资产键须在源包 assets/provenance.json 登记"))
    return gaps


def _project_gaps(cert: Dict[str, Any], unknown_modules: List[str],
                  ambiguous_modules: List[Dict[str, Any]],
                  conflicts: List[Dict[str, Any]]) -> List[Dict[str, str]]:
    gaps = _choice_gaps(cert, unknown_modules, ambiguous_modules, conflicts) + _cert_gaps(cert)
    gaps.sort(key=lambda g: (g["kind"], g["target"], g["detail"]))
    return gaps


def _mention_module(mid: str, source: str, all_mods: Dict[str, Any], contracts: Dict[str, Any],
                    mention_counts: Counter, mention_sources: Dict[str, List[str]]) -> bool:
    rec = all_mods.get(mid)
    if rec is None and mid in contracts and str((contracts.get(mid) or {}).get("id")) == mid:
        rec = contracts[mid]
    if rec is None:
        return False
    full = str(rec.get("id") or mid)
    mention_counts[full] += 1
    mention_sources[full].append(source)
    return True


def _collect_module_mentions(cert: Dict[str, Any], sel: Dict[str, Any], prof: Dict[str, Any],
                             all_mods: Dict[str, Any], contracts: Dict[str, Any]):
    mention_counts: Counter = Counter()
    mention_sources: Dict[str, List[str]] = defaultdict(list)
    unknown_mentions = 0
    for pname in sel["packs"]:
        pr = prof.get(pname)
        if not pr:
            continue
        for mid in pr.get("modules") or []:
            if not _mention_module(str(mid), "pack:" + pname, all_mods, contracts,
                                   mention_counts, mention_sources):
                unknown_mentions += 1
    for mid in sel["modules"]:
        if not _mention_module(mid, "selection", all_mods, contracts, mention_counts, mention_sources):
            unknown_mentions += 1
    for b in cert.get("modules_borrowed") or []:
        mid = str(b.get("module") or "")
        mention_counts[mid] += 1
        mention_sources[mid].append("borrowed:" + str(b.get("from") or b.get("by") or ""))
    raw_module_mentions = sum(mention_counts.values()) + unknown_mentions
    dup_modules = [{"id": mid, "count": c, "sources": sorted(mention_sources[mid])}
                   for mid, c in sorted(mention_counts.items()) if c > 1]
    return mention_counts, mention_sources, unknown_mentions, raw_module_mentions, dup_modules


def _add_asset(asset_map: Dict[str, Dict[str, Any]], prof: Dict[str, Any],
               asset_index: Dict[Any, Any], pack: str, key: str, origin: str,
               for_module: str = "") -> None:
    spec = "%s:%s" % (pack, key)
    if spec not in asset_map:
        rec = None
        pr = prof.get(pack) or {}
        for a in pr.get("assets") or []:
            if str(a.get("key")) == key:
                rec = a
                break
        if rec is None:
            rec = asset_index.get((pack, key)) or {}
        asset_map[spec] = {"spec": spec, "pack": pack, "key": key,
                           "module": str((rec or {}).get("module") or ""),
                           "file": str((rec or {}).get("file") or ""),
                           "for_module": for_module or str((rec or {}).get("module") or ""),
                           "mode": "asset_readonly", "origin": origin}
    elif origin == "explicit" and asset_map[spec]["origin"] == "pack":
        asset_map[spec]["origin"] = "explicit"
    if for_module and not asset_map[spec].get("for_module"):
        asset_map[spec]["for_module"] = for_module


def _collect_assets(cert: Dict[str, Any], sel: Dict[str, Any], prof: Dict[str, Any],
                    asset_index: Dict[Any, Any]):
    asset_map: Dict[str, Dict[str, Any]] = {}
    asset_mentions: Dict[str, List[str]] = defaultdict(list)
    asset_unresolved_specs = list(cert.get("assets_unresolved") or [])
    for pname in sel["packs"]:
        pr = prof.get(pname)
        if not pr:
            continue
        for a in pr.get("assets") or []:
            key = str(a.get("key") or "")
            if not key:
                continue
            asset_mentions["%s:%s" % (pname, key)].append("pack:" + pname)
            _add_asset(asset_map, prof, asset_index, pname, key, "pack")
    for spec in sel["assets"]:
        pkg, sep, key = spec.partition(":")
        asset_mentions[spec].append("selection")
        if sep and key and (pkg, key) in asset_index:
            _add_asset(asset_map, prof, asset_index, pkg, key, "explicit")
    for b in cert.get("assets_borrowed") or []:
        src = str(b.get("from") or "")
        key = str(b.get("key") or "")
        if src and key:
            _add_asset(asset_map, prof, asset_index, src, key, "borrowed",
                       for_module=str(b.get("for_module") or ""))
    dup_assets = [{"spec": spec, "count": len(srcs), "sources": sorted(srcs)}
                  for spec, srcs in sorted(asset_mentions.items()) if len(srcs) > 1]
    raw_assets = sum(len(v) for v in asset_mentions.values())
    union_assets = sorted(asset_map.values(), key=lambda x: x["spec"])
    assets_by_pack = Counter(a["pack"] for a in asset_map.values())
    return (asset_map, dup_assets, raw_assets, union_assets, assets_by_pack,
            asset_unresolved_specs)


def _module_sources(cert: Dict[str, Any], sel: Dict[str, Any], contracts: Dict[str, Any],
                    all_mods: Dict[str, Any]):
    borrow_by_mod = {str(b.get("module") or ""): b for b in cert.get("modules_borrowed") or []}
    module_sources: Dict[str, Dict[str, Any]] = {}
    by_pack_counter: Counter = Counter()
    by_origin: Counter = Counter()
    for mid in cert.get("modules") or []:
        rec = contracts.get(mid) or all_mods.get(mid) or {}
        b = borrow_by_mod.get(mid)
        explicit = mid in sel["modules"] or (str(rec.get("stem") or "") in sel["modules"])
        origin = "borrowed" if b else ("explicit" if explicit else "pack")
        pack = str(rec.get("pack") or (b.get("from") if b else "") or "")
        module_sources[mid] = {"pack": pack, "layer": str(rec.get("layer") or ""),
                               "origin": origin, "explicit": bool(explicit),
                               "borrowed": bool(b), "borrow": copy.deepcopy(b) if b else None}
        by_pack_counter[pack] += 1
        by_origin[origin] += 1
    by_layer = {str(row.get("layer")): len(row.get("modules") or [])
                for row in cert.get("layer_stacks") or []}
    borrowed_details: List[Dict[str, Any]] = []
    for b in cert.get("modules_borrowed") or []:
        item = copy.deepcopy(b)
        if not item.get("why"):
            item["why"] = ("被 %s 的 references 只读借阅（asset_readonly 白名单）" % (b.get("by") or "<组件级>"))
        borrowed_details.append(item)
    borrowed_details.sort(key=lambda x: (str(x.get("by") or ""), str(x.get("module") or "")))
    return module_sources, by_pack_counter, by_origin, borrowed_details, by_layer


def _pack_usage(cert: Dict[str, Any], sel: Dict[str, Any], prof: Dict[str, Any],
                by_pack_counter: Counter, assets_by_pack: Counter):
    for p in sel["packs"]:
        by_pack_counter.setdefault(p, 0)
    owners_all = set(by_pack_counter) | set(assets_by_pack)
    for b in cert.get("modules_borrowed") or []:
        owners_all.add(str(b.get("from") or ""))
    owners_all.discard("")
    by_pack = {p: int(by_pack_counter.get(p, 0)) for p in sorted(owners_all)}
    assets_by_pack_out = {p: int(assets_by_pack.get(p, 0)) for p in sorted(owners_all)}
    selected_refs = 0
    pack_usage: List[Dict[str, Any]] = []
    for p in sorted(owners_all):
        pr = prof.get(p) or {}
        if p in sel["packs"]:
            selected_refs += len(pr.get("references") or [])
        pack_usage.append({"pack": p, "selected": p in sel["packs"],
                           "declared_modules": len(pr.get("modules") or []),
                           "declared_assets": len(pr.get("assets") or []),
                           "modules_in_union": int(by_pack_counter.get(p, 0)),
                           "assets_in_union": int(assets_by_pack.get(p, 0)),
                           "borrowed_from": sum(1 for b in cert.get("modules_borrowed") or []
                                                if str(b.get("from") or "") == p)})
    return by_pack, assets_by_pack_out, selected_refs, pack_usage


def _unresolved_count(asset_unresolved_specs: List[Any], sel: Dict[str, Any],
                      asset_index: Dict[Any, Any]) -> int:
    return len(asset_unresolved_specs) + sum(
        1 for spec in sel["assets"] if not (spec.partition(":")[1] and
                                            (spec.partition(":")[0], spec.partition(":")[2]) in asset_index))


def project(repo_root: Any, raw_selection: Any, _canonical: bool = False) -> Dict[str, Any]:
    """把 selection 交给真实 pack_combo.combine，投影出 union/dedupe/usage/gaps。纯读。

    _canonical=True 表示 raw_selection 已由 canonical_selection 规范化（内部复用，避免重复源面 stat 签名）。
    """
    repo = _repo_path(repo_root)
    from core import pack_combo as pc
    sel = raw_selection if _canonical else canonical_selection(repo, raw_selection)
    prof = pc.profiles(str(repo))
    contracts = pc._module_contracts(str(repo))
    asset_index = pc._asset_index(str(repo))
    prof, all_mods, by_stem = _module_maps(repo)
    sel_digest = selection_digest(sel)
    resolved_modules, unknown_modules, ambiguous_modules = _project_resolution(
        sel, all_mods, contracts, by_stem)
    cert = pc.combine(str(repo), packs=sel["packs"], extra_modules=resolved_modules,
                      extra_assets=sel["assets"])
    conflicts = _source_conflicts(repo, prof, sel)
    gaps = _project_gaps(cert, unknown_modules, ambiguous_modules, conflicts)
    extra_blocking = bool(unknown_modules or ambiguous_modules or conflicts)
    legal = bool(cert.get("legal")) and not extra_blocking
    mention_counts, mention_sources, unknown_mentions, raw_module_mentions, dup_modules = (
        _collect_module_mentions(cert, sel, prof, all_mods, contracts))
    unique_modules = len(cert.get("modules") or [])
    module_sources, by_pack_counter, by_origin, borrowed_details, by_layer = _module_sources(
        cert, sel, contracts, all_mods)
    (asset_map, dup_assets, raw_assets, union_assets, assets_by_pack,
     asset_unresolved_specs) = _collect_assets(cert, sel, prof, asset_index)
    by_pack, assets_by_pack_out, selected_refs, pack_usage = _pack_usage(
        cert, sel, prof, by_pack_counter, assets_by_pack)
    unresolved_count = _unresolved_count(asset_unresolved_specs, sel, asset_index)
    result: Dict[str, Any] = {
        "legal": legal,
        "engine_legal": bool(cert.get("legal")),
        "combo_digest": _combo_digest_of(cert),
        "engine_certificate_digest": str(cert.get("digest") or ""),
        "unknown_packs": sorted(str(p) for p in (cert.get("unknown_packs") or [])),
        "union": {"modules": list(cert.get("modules") or []),
                  "assets": union_assets,
                  "counts": {"modules": len(cert.get("modules") or []),
                             "assets": len(union_assets)}},
        "dedupe": {"raw_module_mentions": int(raw_module_mentions),
                   "unique_modules": int(unique_modules),
                   "unknown_module_mentions": int(unknown_mentions),
                   "duplicates": dup_modules,
                   "raw_assets": int(raw_assets),
                   "unique_assets": len(union_assets),
                   "unresolved_asset_mentions": int(unresolved_count),
                   "duplicate_assets": dup_assets,
                   "borrowed_modules": len(cert.get("modules_borrowed") or []),
                   "borrowed_assets": len(cert.get("assets_borrowed") or [])},
        "usage": {"modules": len(cert.get("modules") or []),
                  "assets": len(union_assets),
                  "by_pack": by_pack,
                  "assets_by_pack": assets_by_pack_out,
                  "by_layer": by_layer,
                  "by_origin": {k: int(by_origin.get(k, 0)) for k in ("pack", "explicit", "borrowed")},
                  "borrowed": {"modules": len(cert.get("modules_borrowed") or []),
                               "assets": len(cert.get("assets_borrowed") or [])},
                  "references": int(selected_refs),
                  "modules_borrowed": borrowed_details,
                  "assets_borrowed": copy.deepcopy(cert.get("assets_borrowed") or []),
                  "pack_usage": pack_usage},
        "layer_stacks": copy.deepcopy(cert.get("layer_stacks") or []),
        "module_sources": module_sources,
        "gaps": gaps,
        "certificate": cert,
    }
    derived_from = {"source_packs": list(sel["packs"]),
                    "selected_modules": list(sel["modules"]),
                    "selected_assets": list(sel["assets"]),
                    "certificate_digest": result["combo_digest"],
                    "certificate_schema": "nf-combo/1",
                    "engine": "pack_combo.combine"}
    return {"selection": sel, "selection_digest": sel_digest, "result": result,
            "derived_from": derived_from}
