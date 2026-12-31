"""combo_compat findings 层：gap/冲突/槽位/许可发现项构建（纯函数，依赖基础层与事实层）。"""
from __future__ import annotations

import json
from collections import defaultdict
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from core import combo_workbench_base as cw
from core.combo_compat_base import _GAP_RULES, _INCOMPATIBLE_PAIRS, _rel
from core.combo_compat_facts import (
    _asset_loc,
    _contributing_packs,
    _Meta,
    _module_loc,
    _module_slots,
    _pack_loc,
)


# ------------------------------------------------------------------ findings builders
def _finding(category: str, severity: str, code: str, message: str, fix: str, path: str,
             target: str, evidence: List[Dict[str, Any]],
             gaps: Optional[List[Dict[str, str]]] = None) -> Dict[str, Any]:
    ev = [e for e in evidence if isinstance(e, dict) and e.get("kind") and e.get("digest")]
    if not ev:  # 不变量：无空证据（这里兜底记 certificate 之外由调用方保证）
        raise AssertionError("finding 必须有至少一条带 digest 的 evidence")
    f: Dict[str, Any] = {"category": category, "severity": severity, "code": code,
                         "message": message, "fix": fix, "path": path, "target": target,
                         "evidence": ev}
    if gaps:
        f["gaps"] = [{"kind": g["kind"], "target": g["target"]} for g in gaps]
    return f


def _cert_evidence(doc: Dict[str, Any]) -> Dict[str, Any]:
    res = doc.get("result") or {}
    return {"kind": "certificate", "digest": str(res.get("combo_digest") or ""),
            "path": "result.certificate",
            "detail": "nf-combo/1 证书 digest=%s legal=%s" % (res.get("engine_certificate_digest"), res.get("legal"))}


def _module_evidence(meta: _Meta, mid: str, pack: Optional[str] = None) -> Optional[Dict[str, Any]]:
    mm = meta.module_meta(mid)
    if not mm.get("digest"):
        return None
    rec = mm.get("rec") or {}
    ev = {"kind": "module", "module": mid, "digest": str(mm["digest"]), "path": str(mm.get("rel") or ""),
          "pack": pack or str(rec.get("pack") or ""), "detail": "模块契约/文档（%s）" % (rec.get("stem") or mid)}
    return ev


def _conflict_module_evidence(meta: _Meta, doc: Dict[str, Any], target: str) -> List[Dict[str, Any]]:
    ev: List[Dict[str, Any]] = []
    for pname in _conflict_owner_packs(meta, doc, target):
        _, rel_s, d = meta.pack_module_doc(pname, target)
        if d:
            ev.append({"kind": "module", "pack": pname, "module": target, "digest": d,
                       "path": rel_s, "detail": "同 id 声明来源（另一源包）"})
    return ev


def _ambiguous_module_evidence(meta: _Meta, target: str) -> List[Dict[str, Any]]:
    ev: List[Dict[str, Any]] = []
    for pname in sorted(meta._profiles):
        for rec in (meta._profiles[pname].get("module_recs") or []):
            if str(rec.get("id") or "").split(":")[-1] == target:
                p = Path(str(rec.get("path") or ""))
                d = meta.file_sha(p) if p.is_file() else None
                if d:
                    ev.append({"kind": "module", "pack": pname, "module": str(rec.get("id")),
                               "digest": d, "path": _rel(meta.repo, p), "detail": "裸号候选"})
    return ev


def _dependency_gap_evidence(meta: _Meta, doc: Dict[str, Any], target: str) -> List[Dict[str, Any]]:
    ev: List[Dict[str, Any]] = []
    cert = (doc.get("result") or {}).get("certificate") or {}
    for drow in (cert.get("dependency_closure") or {}).get("dangling") or []:
        if str(drow.get("needs")) == target:
            me = _module_evidence(meta, str(drow.get("module")))
            if me:
                ev.append(me)
    return ev


def _event_gap_evidence(meta: _Meta, doc: Dict[str, Any], target: str) -> List[Dict[str, Any]]:
    ev: List[Dict[str, Any]] = []
    for mid in ((doc.get("result") or {}).get("union") or {}).get("modules") or []:
        rec = meta._contracts.get(mid) or {}
        if target in [str(x) for x in (rec.get("subscribe") or [])]:
            me = _module_evidence(meta, str(mid))
            if me:
                ev.append(me)
    return ev


def _gap_evidence(meta: _Meta, doc: Dict[str, Any], g: Dict[str, Any]) -> List[Dict[str, Any]]:
    ev: List[Dict[str, Any]] = [_cert_evidence(doc)]
    kind, target = g.get("kind"), g.get("target")
    target_s = str(target) if target is not None else ""
    if kind == "module_source_conflict":
        ev += _conflict_module_evidence(meta, doc, target_s)
    elif kind == "module_ambiguous":
        ev += _ambiguous_module_evidence(meta, target_s)
    elif kind == "dependency_dangling":
        ev += _dependency_gap_evidence(meta, doc, target_s)
    elif kind in ("event_unbridged", "event_unpublished"):
        ev += _event_gap_evidence(meta, doc, target_s)
    elif isinstance(target, str) and target in (meta._contracts or {}):
        me = _module_evidence(meta, target)
        if me:
            ev.append(me)
    return ev



def _conflict_owner_packs(meta: _Meta, doc: Dict[str, Any], mid: str) -> List[str]:
    packs: List[str] = []
    for pname in (doc.get("selection") or {}).get("packs") or []:
        pr = meta._profiles.get(pname) or {}
        if any(str(r.get("id")) == mid for r in (pr.get("module_recs") or [])):
            packs.append(pname)
    return sorted(set(packs))


def _gap_path_list(sel: Dict[str, Any], key: str, target: str) -> str:
    items = sel.get(key) or []
    return "selection.%s[%d]" % (key, items.index(target)) if target in items else "result.gaps"


def _conflict_owner_path(meta: _Meta, doc: Dict[str, Any], target: str) -> str:
    owners = _conflict_owner_packs(meta, doc, target)
    return _pack_loc(doc, owners[0]) if owners else "result.gaps"


def _dependency_path(doc: Dict[str, Any], target: str) -> str:
    cert = (doc.get("result") or {}).get("certificate") or {}
    for drow in (cert.get("dependency_closure") or {}).get("dangling") or []:
        if str(drow.get("needs")) == target:
            return _module_loc(doc, str(drow.get("module")))
    return "result.gaps"


def _event_path(meta: _Meta, doc: Dict[str, Any], target: str) -> str:
    cert = (doc.get("result") or {}).get("certificate") or {}
    for mid in ((doc.get("result") or {}).get("union") or {}).get("modules") or []:
        rec = meta._contracts.get(mid) or {}
        if target in [str(x) for x in (rec.get("subscribe") or [])]:
            return _module_loc(doc, str(mid))
    un = (cert.get("event_closure") or {}).get("unbridged") or []
    return ("result.certificate.event_closure.unbridged[%d]" % un.index(target)
            if target in un else "result.gaps")


def _reference_path(doc: Dict[str, Any], target: str) -> str:
    cert = (doc.get("result") or {}).get("certificate") or {}
    for r in cert.get("references_unresolved") or []:
        if str(r.get("module_id")) == target:
            return _pack_loc(doc, str(r.get("by") or ""))
    return "result.gaps"


def _gap_path(meta: _Meta, doc: Dict[str, Any], g: Dict[str, Any]) -> str:
    kind, target = g.get("kind"), str(g.get("target"))
    sel = doc.get("selection") or {}
    if kind == "unknown_pack":
        return _gap_path_list(sel, "packs", target)
    if kind in ("unknown_module", "module_ambiguous"):
        return _gap_path_list(sel, "modules", target)
    if kind == "module_source_conflict":
        return _conflict_owner_path(meta, doc, target)
    if kind == "module_missing_contract":
        return _module_loc(doc, target)
    if kind == "dependency_dangling":
        return _dependency_path(doc, target)
    if kind in ("event_unbridged", "event_unpublished"):
        return _event_path(meta, doc, target)
    if kind == "reference_unresolved":
        return _reference_path(doc, target)
    if kind == "asset_unresolved":
        return _asset_loc(doc, target)
    return "result.gaps"



def _gap_findings(meta: _Meta, doc: Dict[str, Any]) -> List[Dict[str, Any]]:
    res = doc.get("result") or {}
    gaps = [g for g in (res.get("gaps") or []) if isinstance(g, dict)]
    event_gaps: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    rest: List[Dict[str, Any]] = []
    for g in gaps:
        if g.get("kind") in ("event_unbridged", "event_unpublished"):
            event_gaps[str(g.get("target"))].append(g)
        else:
            rest.append(g)
    out: List[Dict[str, Any]] = []
    # 事件：V6-14 对同一事件可能同时列 event_unbridged 与 event_unpublished（同一问题）-> 合并为一条
    for ev in sorted(event_gaps):
        gs = sorted(event_gaps[ev], key=lambda x: (str(x.get("kind")), str(x.get("detail"))))
        kinds = sorted({str(g.get("kind")) for g in gs})
        primary = next((g for g in gs if g.get("kind") == "event_unbridged"), gs[0])
        detail = str(primary.get("detail") or "")
        if "event_unpublished" in kinds and "event_unpublished" not in detail:
            detail += "；全仓没有任何发布方（event_unpublished）"
        fix = str(primary.get("fix") or "") or "选入发布该事件的模块，或去掉订阅该事件的模块后重算"
        if "event_unpublished" in kinds:
            fix = "去掉订阅该事件的模块，或选入/补齐发布该事件的模块后重算（不修改源包）"
        code = _GAP_RULES["event_unbridged"][0]
        out.append(_finding("dependency", "hard", code, detail, fix,
                            _gap_path(meta, doc, primary), ev, _gap_evidence(meta, doc, primary), gaps=gs))
    for g in rest:
        kind = str(g.get("kind"))
        rule = _GAP_RULES.get(kind)
        if rule is None:
            continue  # 未知 gap kind：工作台 schema 已封闭枚举，不会到这里
        code, category, severity, fix_override = rule
        fix = fix_override or str(g.get("fix") or "") or "按 V6-14 gaps 的修复指引改选择后重算"
        out.append(_finding(category, severity, code, str(g.get("detail") or ""), fix,
                            _gap_path(meta, doc, g), str(g.get("target")), _gap_evidence(meta, doc, g), gaps=[g]))
    return out


def _id_conflict_findings(meta: _Meta, doc: Dict[str, Any], existing_targets: set) -> List[Dict[str, Any]]:
    """同 id 冲突按内容判定：不同内容 hard（通常已由 module_source_conflict gap 覆盖）；同内容重复 info。"""
    out: List[Dict[str, Any]] = []
    dd = ((doc.get("result") or {}).get("dedupe") or {})
    cert_ev = _cert_evidence(doc)
    for dup in dd.get("duplicates") or []:
        mid = str(dup.get("id") or "")
        pack_srcs = sorted({str(s)[5:] for s in (dup.get("sources") or []) if str(s).startswith("pack:")})
        if len(pack_srcs) < 2:
            continue
        digs: List[Tuple[str, str, str]] = []
        for pname in pack_srcs:
            _, rel_s, d = meta.pack_module_doc(pname, mid)
            if d:
                digs.append((pname, d, rel_s))
        digests = {d for _, d, _ in digs}
        if digs and len(digs) == len(pack_srcs) and len(digests) == 1:
            ev = [{"kind": "module", "pack": pn, "module": mid, "digest": d, "path": rel,
                   "detail": "同 id 同内容（模块文档字节摘要相同）"} for pn, d, rel in digs]
            out.append(_finding("id_conflict", "info", "NF-CC-102",
                                "所选多个源包都声明模块 %s，且定义摘要相同（sha256=%s…）：视为同内容重复，去重为一份，不构成硬冲突"
                                % (mid, sorted(digests)[0][:16]),
                                "无需修改：工作台已去重为一份；若想消除重复来源，只保留一个声明该模块的源包后重算",
                                _pack_loc(doc, pack_srcs[0]), mid, ev + [cert_ev]))
        elif "module_source_conflict" not in existing_targets and (digs or len(pack_srcs) > 1):
            ev = [{"kind": "module", "pack": pn, "module": mid, "digest": d, "path": rel,
                   "detail": "同 id 不同内容"} for pn, d, rel in digs] + [cert_ev]
            out.append(_finding("id_conflict", "hard", "NF-CC-101",
                                "多个所选源包声明同 id 模块 %s 但定义内容不同（摘要不同）：同 id 不同内容 = 硬冲突"
                                % mid,
                                "只保留一个声明该模块 id 的源包（或移除冲突包）后重选；不修改源包",
                                _pack_loc(doc, pack_srcs[0]), mid, ev))
    # 同内容重复但 duplicates 未记录（极端受损工作台）不补造；不同内容必由 gap/上述分支出 hard。
    return out


def _slot_findings(meta: _Meta, doc: Dict[str, Any]) -> List[Dict[str, Any]]:
    res = doc.get("result") or {}
    union_mods = list((res.get("union") or {}).get("modules") or [])
    contrib = _contributing_packs(meta, doc)
    decls: List[Dict[str, Any]] = []
    for pack in contrib:
        pf = meta.facts(pack)
        for s in pf["slots"]:
            decls.append({**s, "path": _pack_loc(doc, pack)})
    for mid in union_mods:
        for s in _module_slots(meta, mid):
            decls.append({**s, "path": _module_loc(doc, mid)})
    groups: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for d in decls:
        groups[d["key"]].append(d)
    out: List[Dict[str, Any]] = []
    for key in sorted(groups):
        ds = groups[key]
        owners = {(d["pack"], d["module"]) for d in ds}
        if len(owners) < 2:
            continue
        conflicts: List[str] = []
        unknown_attrs: List[str] = []
        for attr, label in (("type", "类型"), ("required", "必填"), ("constraints", "约束")):
            vals = sorted({json.dumps(d[attr], ensure_ascii=False, sort_keys=True) for d in ds if d[attr] is not None})
            if len(vals) > 1:
                conflicts.append("%s 不一致（%s）" % (label, " vs ".join(vals)))
            elif len(vals) == 0 or any(d[attr] is None for d in ds):
                unknown_attrs.append(label)
        ev: List[Dict[str, Any]] = []
        for d in ds:
            kind = "module" if d["module"] else "pack"
            e: Dict[str, Any] = {"kind": kind, "pack": d["pack"], "digest": d["digest"] or cw.canonical_digest(ds),
                                 "path": d["rel"] or "", "detail": "slot=%s type=%s required=%s constraints=%s"
                                 % (key, d["type"], d["required"], d["constraints"])}
            if d["module"]:
                e["module"] = d["module"]
            ev.append(e)
        first = sorted(ds, key=lambda x: (x["pack"], x["module"], x["path"]))[0]
        path = first["path"]
        target = "slot:" + key
        if conflicts:
            out.append(_finding("slot_conflict", "hard", "NF-CC-120",
                                "槽 %s 被多个来源声明且不兼容：%s" % (key, "；".join(conflicts)),
                                "改选只保留一种槽声明（去掉冲突模块/源包）后重算；不修改源包。槽 %s 的类型/必填/约束只能有一种"
                                % key, path, target, ev))
        elif unknown_attrs:
            out.append(_finding("slot_conflict", "soft", "NF-CC-121",
                                "槽 %s 被多个来源声明，但 %s 在部分声明中缺失，无法判定兼容（unknown，不当作兼容）"
                                % (key, "、".join(unknown_attrs)),
                                "改选只保留一个声明该槽的来源后重算，或显式 ack 该 unknown 后继续（不把缺元数据当兼容）",
                                path, target, ev))
        else:
            out.append(_finding("slot_conflict", "info", "NF-CC-122",
                                "槽 %s 被多个来源以完全一致的声明（类型/必填/约束相同）共享：视为兼容重合，不阻断" % key,
                                "无需修改；如需消除重合，可只保留一个声明来源后重算", path, target, ev))
    return out


def _declared_licenses(meta: _Meta, doc: Dict[str, Any], facts: Dict[str, Dict[str, Any]],
                       contrib: List[str], out: List[Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    declared: Dict[str, Dict[str, Any]] = {}
    for pack in contrib:
        if pack not in meta._profiles:
            continue  # 未知包由 unknown_pack hard finding 负责；不对不存在的源包编造许可/交付结论
        pf = facts[pack]
        src_ev = {"kind": "source_pack", "pack": pack, "digest": pf["source_digest"],
                  "path": "community/" + pack, "detail": "源包元数据文件摘要"}
        proto_ev = {"kind": "protocol", "pack": pack, "digest": pf["protocol_sha"] or pf["source_digest"],
                    "path": "community/%s/protocol.yaml" % pack,
                    "detail": "license=%s" % (pf["license_raw"] if pf["license_raw"] is not None else "(缺失)")}
        path = _pack_loc(doc, pack)
        if pf["license_status"] == "unknown":
            raw_txt = "缺失" if pf["license_raw"] is None else "声明不可判定（%r）" % (pf["license_raw"],)
            out.append(_finding("license", "soft", "NF-CC-130",
                                "源包 %s 的许可声明 unknown（%s）：不视为兼容，也不断言冲突" % (pack, raw_txt),
                                "换选已声明许可的源包后重算；或理解未知许可风险后对 finding 显式 ack 再继续（非法律意见）",
                                path, "license:" + pack, [src_ev, proto_ev]))
        elif pf["license_status"] == "invalid":
            out.append(_finding("license", "soft", "NF-CC-130",
                                "源包 %s 的许可声明无法解析（%r）→ unknown（不视为兼容）" % (pack, pf["license_raw"]),
                                "改用可解析的 SPDX 风格 license 声明（改选择或换源包）后重算；或显式 ack 该 unknown",
                                path, "license:" + pack, [src_ev, proto_ev]))
        elif pf["license_status"] == "ok":
            declared[pack] = {"expr": pf["license_expr"], "atoms": set(pf["license_atoms"]),
                              "conflicts_with": set(pf.get("license_conflicts_with") or []),
                              "src_ev": src_ev, "proto_ev": proto_ev, "path": path}
    return declared


def _license_pair_hit(da: Dict[str, Any], db: Dict[str, Any]):
    for x in sorted(da["atoms"]):
        for y in sorted(db["atoms"]):
            if frozenset({x, y}) in _INCOMPATIBLE_PAIRS:
                return (x, y)
    for x in sorted(da["atoms"]):
        if x in db["conflicts_with"]:
            return (x, sorted(db["atoms"])[0] if db["atoms"] else x)
    for y in sorted(db["atoms"]):
        if y in da["conflicts_with"]:
            return (sorted(da["atoms"])[0] if da["atoms"] else y, y)
    return None


def _license_pair_finding(out: List[Dict[str, Any]], a: str, b: str, declared: Dict[str, Dict[str, Any]]) -> None:
    da, db = declared[a], declared[b]
    hit = _license_pair_hit(da, db)
    target = "license:%s|%s" % (a, b)
    ev = [da["src_ev"], da["proto_ev"], db["src_ev"], db["proto_ev"]]
    if hit is not None:
        out.append(_finding("license", "hard", "NF-CC-131",
                            "源包 %s 声明 %s 与源包 %s 声明 %s 命中显式不兼容（%s × %s）——声明级比对，非法律意见"
                            % (a, da["expr"], b, db["expr"], hit[0], hit[1]),
                            "改选不冲突的源包/模块或去掉其中一个后重算；不修改源包。报告不做法律结论",
                            da["path"], target, ev))
    elif da["atoms"] != db["atoms"]:
        out.append(_finding("license", "info", "NF-CC-132",
                            "源包 %s 声明 %s 与源包 %s 声明 %s 不同；未命中显式不兼容规则，报告不做兼容/可再分发结论"
                            % (a, da["expr"], b, db["expr"]),
                            "无需修改；如需许可法律判断请人工复核（本报告不是法律意见）",
                            da["path"], target, ev))


def _license_findings(meta: _Meta, doc: Dict[str, Any], facts: Dict[str, Dict[str, Any]],
                      contrib: List[str]) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    declared = _declared_licenses(meta, doc, facts, contrib, out)
    packs = sorted(declared)
    for i in range(len(packs)):
        for j in range(i + 1, len(packs)):
            _license_pair_finding(out, packs[i], packs[j], declared)
    return out
