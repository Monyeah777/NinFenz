"""V6-15 组合相容性报告（nf-combo-compat/1）：物化前的可复算、可保存、可重开解释报告。

纪律：
- 只消费 V6-14 工作台（nf-combo-workbench/1）的当前 revision/selection/combo digest 与真实
  pack_combo.combine 证书；不另算一套组合不变量，也不改源包。
- 每条 finding 有 category / severity(hard|soft|info) / code / path / target / message / fix /
  evidence(>=1)。同 id 同内容重复 -> info；同 id 不同内容 -> hard；同槽不兼容 -> hard；
  缺依赖/缺合同/事件闭包 -> hard；显式不可调和许可 -> hard，许可缺失 -> soft unknown（不冒充兼容）。
- delivery_coverage 只写有证据（源包 outputs/INDEX.json 声明 + 输出文件在盘可验）的 covered；
  无证据 = uncovered，部分证据缺失 = partial；结构合法不等于内容覆盖。
- report_digest = sha256(canonical({schema,workbench_ref,generated_from,findings,delivery_coverage,
  disclaimer}))；id = "ccp_" + report_digest[:16]；acks/state/summary/时间不进 digest。
- 保存的报告落 <root>/combos/compat_reports/<id>.json；acks 记录显式 finding_id/report_digest/by/at；
  hard 永不可 ack。报告绑定 workbench_revision + selection_digest + combo_digest + 源包/元数据摘要：
  任一变化 -> fresh=false/state=stale，旧报告保留但不可作物化/建单的通过凭据。
- 物化/建单只在 fresh 报告 + 无 hard + 无未 ack soft 时放行（由 combo_workbench 调用 gate_for）。
  报告本身不是法律意见，也不为内容质量背书。
"""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from core import combo_workbench_base as cw
from core.combo_compat_base import (
    _GAP_RULES as _GAP_RULES,
)
from core.combo_compat_base import (
    _INCOMPATIBLE_PAIRS as _INCOMPATIBLE_PAIRS,
)
from core.combo_compat_base import (
    _INSIDE_OK as _INSIDE_OK,
)
from core.combo_compat_base import (
    _LICENSE_OPS as _LICENSE_OPS,
)
from core.combo_compat_base import (
    _LICENSE_SPLIT_RE as _LICENSE_SPLIT_RE,
)
from core.combo_compat_base import (
    _REPO_PREFIX as _REPO_PREFIX,
)
from core.combo_compat_base import (
    _RESOLVED_BASE as _RESOLVED_BASE,
)
from core.combo_compat_base import (
    _UNKNOWN_LICENSE_TOKENS as _UNKNOWN_LICENSE_TOKENS,
)
from core.combo_compat_base import (
    CATEGORY_ORDER as CATEGORY_ORDER,
)
from core.combo_compat_base import (
    CHECK_SCHEMA as CHECK_SCHEMA,
)
from core.combo_compat_base import (
    DISCLAIMER as DISCLAIMER,
)
from core.combo_compat_base import (
    FINDING_ID_RE as FINDING_ID_RE,
)
from core.combo_compat_base import (
    LIST_SCHEMA as LIST_SCHEMA,
)
from core.combo_compat_base import (
    MAX_REPORT_BYTES as MAX_REPORT_BYTES,
)
from core.combo_compat_base import (
    REPORT_DIR as REPORT_DIR,
)
from core.combo_compat_base import (
    REPORT_ID_RE as REPORT_ID_RE,
)
from core.combo_compat_base import (
    SCHEMA as SCHEMA,
)
from core.combo_compat_base import (
    SEVERITY_ORDER as SEVERITY_ORDER,
)
from core.combo_compat_base import (
    CompatError as CompatError,
)
from core.combo_compat_base import (
    _check_report_id as _check_report_id,
)
from core.combo_compat_base import (
    _err as _err,
)
from core.combo_compat_base import (
    _finish as _finish,
)
from core.combo_compat_base import (
    _inside as _inside,
)
from core.combo_compat_base import (
    _license_atoms as _license_atoms,
)
from core.combo_compat_base import (
    _norm_expr as _norm_expr,
)
from core.combo_compat_base import (
    _norm_slot as _norm_slot,
)
from core.combo_compat_base import (
    _read_text as _read_text,
)
from core.combo_compat_base import (
    _rel as _rel,
)
from core.combo_compat_base import (
    _report_lock as _report_lock,
)
from core.combo_compat_base import (
    _report_path as _report_path,
)
from core.combo_compat_base import (
    _sha256_bytes as _sha256_bytes,
)
from core.combo_compat_base import (
    _slot_signature as _slot_signature,
)
from core.combo_compat_base import (
    _soft_ids as _soft_ids,
)
from core.combo_compat_base import (
    _state_of as _state_of,
)
from core.combo_compat_base import (
    _summarize as _summarize,
)
from core.combo_compat_base import (
    _valid_acks as _valid_acks,
)
from core.combo_compat_base import (
    _validate_list_schema as _validate_list_schema,
)
from core.combo_compat_base import (
    _validate_schema as _validate_schema,
)
from core.combo_compat_base import (
    _verify_report as _verify_report,
)
from core.combo_compat_base import (
    _write_report as _write_report,
)
from core.combo_compat_base import (
    report_digest_of as report_digest_of,
)
from core.combo_compat_base import (
    report_dir as report_dir,
)
from core.combo_compat_facts import (
    _META_SIG_BY_REPO as _META_SIG_BY_REPO,
)
from core.combo_compat_facts import (
    _MODULE_META_CACHE as _MODULE_META_CACHE,
)
from core.combo_compat_facts import (
    _MODULE_META_CACHE_MAX as _MODULE_META_CACHE_MAX,
)
from core.combo_compat_facts import (
    _asset_loc as _asset_loc,
)
from core.combo_compat_facts import (
    _contributing_packs as _contributing_packs,
)
from core.combo_compat_facts import (
    _index_entry as _index_entry,
)
from core.combo_compat_facts import (
    _license_conflicts as _license_conflicts,
)
from core.combo_compat_facts import (
    _Meta as _Meta,
)
from core.combo_compat_facts import (
    _module_license_atoms as _module_license_atoms,
)
from core.combo_compat_facts import (
    _module_loc as _module_loc,
)
from core.combo_compat_facts import (
    _module_slots as _module_slots,
)
from core.combo_compat_facts import (
    _outputs_index as _outputs_index,
)
from core.combo_compat_facts import (
    _pack_facts as _pack_facts,
)
from core.combo_compat_facts import (
    _pack_license as _pack_license,
)
from core.combo_compat_facts import (
    _pack_loc as _pack_loc,
)
from core.combo_compat_facts import (
    _pack_slots as _pack_slots,
)
from core.combo_compat_facts import (
    _required_forms as _required_forms,
)
from core.combo_compat_facts import (
    _source_digest as _source_digest,
)
from core.combo_compat_findings import (
    _ambiguous_module_evidence as _ambiguous_module_evidence,
)
from core.combo_compat_findings import (
    _cert_evidence as _cert_evidence,
)
from core.combo_compat_findings import (
    _conflict_module_evidence as _conflict_module_evidence,
)
from core.combo_compat_findings import (
    _conflict_owner_packs as _conflict_owner_packs,
)
from core.combo_compat_findings import (
    _conflict_owner_path as _conflict_owner_path,
)
from core.combo_compat_findings import (
    _declared_licenses as _declared_licenses,
)
from core.combo_compat_findings import (
    _dependency_gap_evidence as _dependency_gap_evidence,
)
from core.combo_compat_findings import (
    _dependency_path as _dependency_path,
)
from core.combo_compat_findings import (
    _event_gap_evidence as _event_gap_evidence,
)
from core.combo_compat_findings import (
    _event_path as _event_path,
)
from core.combo_compat_findings import (
    _finding as _finding,
)
from core.combo_compat_findings import (
    _gap_evidence as _gap_evidence,
)
from core.combo_compat_findings import (
    _gap_findings as _gap_findings,
)
from core.combo_compat_findings import (
    _gap_path as _gap_path,
)
from core.combo_compat_findings import (
    _gap_path_list as _gap_path_list,
)
from core.combo_compat_findings import (
    _id_conflict_findings as _id_conflict_findings,
)
from core.combo_compat_findings import (
    _license_findings as _license_findings,
)
from core.combo_compat_findings import (
    _license_pair_finding as _license_pair_finding,
)
from core.combo_compat_findings import (
    _license_pair_hit as _license_pair_hit,
)
from core.combo_compat_findings import (
    _module_evidence as _module_evidence,
)
from core.combo_compat_findings import (
    _reference_path as _reference_path,
)
from core.combo_compat_findings import (
    _slot_findings as _slot_findings,
)
from core.combo_workbench_base import WorkbenchError
from core.combo_workbench_query import _freshness, load_workbench


def _load_report(root: Optional[Any], report_id: str) -> Dict[str, Any]:
    rid = _check_report_id(report_id)
    path = _report_path(root, rid)
    if not path.is_file():
        raise _err(
            "报告不存在：%s（%s）" % (rid, path),
            "NF-CC-002",
            fix="用 nf combine workbench compat-list 查看已保存报告；先 compat-save <cwb_id> 生成",
            path=str(path),
        )
    try:
        if path.stat().st_size > MAX_REPORT_BYTES:
            raise _err(
                "报告文件过大（>%d 字节），拒绝读取" % MAX_REPORT_BYTES,
                "NF-CC-001",
                fix="报告应很小；从 compat-save 重新生成，不要塞入大对象",
                path=str(path),
            )
        doc = json.loads(path.read_text(encoding="utf-8"))
    except CompatError:
        raise
    except (OSError, ValueError) as exc:
        raise _err(
            "报告不是合法 JSON：%s（%s）" % (path, exc),
            "NF-CC-001",
            fix="从 compat-save 重新生成；不要改名冒充好报告",
            path=str(path),
        ) from exc
    if not isinstance(doc, dict):
        raise _err(
            ("报告顶层不是 JSON object：%s" % path) + _RAISE_GUIDE, "NF-CC-001", path=str(path)
        )
    _verify_report(doc, require_saved=True)
    return doc


def _delivery(
    meta: _Meta, doc: Dict[str, Any], facts: Dict[str, Dict[str, Any]], contrib: List[str]
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """返回 (coverage, delivery findings)。"""
    findings: List[Dict[str, Any]] = []
    rows: Dict[str, Dict[str, Any]] = {}

    def row(form: str) -> Dict[str, Any]:
        return rows.setdefault(
            form,
            {"sources": set(), "missing": set(), "evidence": [], "gaps": [], "required_by": set()},
        )

    for pack in contrib:
        if pack not in meta._profiles:
            continue  # 未知包由 unknown_pack hard finding 负责；不伪造其交付形态
        pf = facts[pack]
        path = _pack_loc(doc, pack)
        src_ev = {
            "kind": "source_pack",
            "pack": pack,
            "digest": pf["source_digest"],
            "path": "community/" + pack,
            "detail": "源包元数据文件摘要",
        }
        if not pf["index_exists"] or not pf["index_valid"]:
            if pf["declared_count"] > 0 or pf["index_exists"]:
                why = "缺失" if not pf["index_exists"] else (pf["index_error"] or "不可解析")
                findings.append(
                    _finding(
                        "delivery",
                        "soft",
                        "NF-CC-140",
                        "源包 %s 声明 outputs（count=%s）但 %s：交付形态无法枚举，如实记未知（不写 covered）"
                        % (pack, pf["declared_count"], why),
                        "改选带可读 outputs/INDEX.json 的源包后重算；或显式 ack 该未知交付形态后继续",
                        path,
                        "outputs/INDEX.json",
                        [src_ev],
                    )
                )
        for e in pf["entries"]:
            form = e["form"]
            r = row(form)
            if e.get("missing"):
                r["missing"].add(pack)
                r["gaps"].append("%s（%s 声明但缺失/不可读）" % (e["rel"], pack))
                findings.append(
                    _finding(
                        "delivery",
                        "soft",
                        "NF-CC-142",
                        "源包 %s 的 outputs/INDEX.json 声明了形态 %s 的输出 %s，但该文件缺失/不可读：证据不足"
                        % (pack, form, e["rel"]),
                        "改选输出文件齐全的源包后重算；或显式 ack 该交付形态缺口后继续",
                        path,
                        "output:%s:%s" % (pack, e["rel"]),
                        [
                            src_ev,
                            {
                                "kind": "outputs_index",
                                "pack": pack,
                                "digest": pf["index_sha"] or pf["source_digest"],
                                "path": "community/%s/%s" % (pack, pf["index_rel"]),
                                "detail": "INDEX 声明了 %s" % e["rel"],
                            },
                        ],
                    )
                )
            else:
                r["sources"].add(pack)
                r["evidence"].append(
                    {
                        "kind": "output",
                        "pack": pack,
                        "digest": e["digest"],
                        "path": e["rel"],
                        "detail": e["detail"],
                    }
                )
        for form in pf["required_forms"]:
            row(form)["required_by"].add(pack)
    # required forms not covered -> finding（soft：可 ack 知悉）
    for form in sorted(rows):
        r = rows[form]
        if not r["required_by"]:
            continue
        covered = bool(r["sources"]) and not r["missing"]
        if covered:
            continue
        req_packs = sorted(r["required_by"])
        ev = [
            {
                "kind": "source_pack",
                "pack": p,
                "digest": facts[p]["source_digest"],
                "path": "community/" + p,
                "detail": "required_forms 含 %s" % form,
            }
            for p in req_packs
        ]
        findings.append(
            _finding(
                "delivery",
                "soft",
                "NF-CC-141",
                "必需交付形态 %s 无已验证来源（uncovered）：%s 声明需要它，但没有可验证的输出证据"
                % (form, "、".join(req_packs)),
                "选入能产出 %s 的源包/模块后重新生成报告，或去掉该必需形态声明后重算" % form,
                _pack_loc(doc, req_packs[0]),
                "form:" + form,
                ev,
            )
        )
    coverage: List[Dict[str, Any]] = []
    for form in sorted(rows):
        r = rows[form]
        verified = bool(r["sources"])
        missing = bool(r["missing"])
        status = (
            "covered"
            if (verified and not missing)
            else ("partial" if verified and missing else "uncovered")
        )
        evs = sorted(
            r["evidence"],
            key=lambda e: (str(e.get("path")), str(e.get("pack")), str(e.get("digest"))),
        )
        coverage.append(
            {
                "form": form,
                "status": status,
                "sources": sorted(r["sources"]),
                "gaps": sorted(set(r["gaps"])),
                "evidence": evs,
                "required_by": sorted(r["required_by"]),
            }
        )
    return coverage, findings


def _metadata_fingerprint(
    meta: _Meta, doc: Dict[str, Any], facts: Dict[str, Dict[str, Any]], contrib: List[str]
) -> Dict[str, Any]:
    union_mods = list(((doc.get("result") or {}).get("union") or {}).get("modules") or [])
    packs: Dict[str, Any] = {}
    for p in contrib:
        pf = facts[p]
        packs[p] = {
            "source_digest": pf["source_digest"],
            "license": pf["license_expr"] if pf["license_status"] == "ok" else None,
            "license_status": pf["license_status"],
            "license_conflicts_with": pf["license_conflicts_with"],
            "required_forms": sorted(pf["required_forms"]),
            "slots": sorted((_slot_signature(s) for s in pf["slots"])),
            "index_rel": pf["index_rel"],
            "index_valid": pf["index_valid"],
            "index_sha": pf["index_sha"],
            "entries": sorted(
                [
                    [e["form"], e["rel"], bool(e["missing"]), e.get("digest") or ""]
                    for e in pf["entries"]
                ]
            ),
        }
    mods: Dict[str, Any] = {}
    for mid in union_mods:
        mm = meta.module_meta(mid)
        _, atoms, st = _module_license_atoms(mm.get("mc") or {})
        mods[str(mid)] = {
            "digest": mm.get("digest"),
            "license_status": st,
            "license_atoms": atoms,
            "slots": sorted(_slot_signature(s) for s in _module_slots(meta, str(mid))),
        }
    return {"packs": packs, "modules": mods}


def _generate_from_doc(repo: Path, doc: Dict[str, Any]) -> Dict[str, Any]:
    """从已加载的工作台文档（已过 schema + digest 一致性）生成不含 acks/派生字段的规范报告。"""
    # 注意：调用方已先经 _binding_fresh -> _freshness -> project -> _ensure_pack_cache 刷新源面缓存；
    # 这里不再重复 stat 全源面（大选择下 ~100ms/次）。
    sel_doc = doc.get("selection") or {}
    if not any((sel_doc.get(k) or []) for k in ("packs", "modules", "assets")):
        raise _err(
            "工作台选择为空（packs/modules/assets 都未选），无法生成相容性报告",
            "NF-CC-010",
            fix="先用 nf combine workbench edit <id> --add-packs/--add-modules ... --confirm 选入来源，再生成报告",
            path="$.selection",
        )
    meta = _Meta(repo)
    res = doc.get("result") or {}
    if not isinstance(res.get("certificate"), dict):
        raise _err(
            "工作台缺 result.certificate，无法生成相容性报告",
            "NF-CC-010",
            fix="重新 solve/save 工作台后再生成",
            path="$.result.certificate",
        )
    contrib = _contributing_packs(meta, doc)
    # 先读并缓存 union 模块文档（摘要/契约/槽/许可一次读完并回填 file_sha），再聚合 pack facts，
    # 避免同一批 1,000 个模块文件被读两遍。
    for _mid in (res.get("union") or {}).get("modules") or []:
        meta.module_meta(str(_mid))
    facts = {p: meta.facts(p) for p in contrib}

    raw: List[Dict[str, Any]] = []
    gap_findings = _gap_findings(meta, doc)
    raw.extend(gap_findings)
    existing_targets = {
        str(g.get("target"))
        for g in (res.get("gaps") or [])
        if g.get("kind") == "module_source_conflict"
    }
    raw.extend(_id_conflict_findings(meta, doc, existing_targets))
    raw.extend(_slot_findings(meta, doc))
    raw.extend(_license_findings(meta, doc, facts, contrib))
    coverage, delivery_findings = _delivery(meta, doc, facts, contrib)
    raw.extend(delivery_findings)

    # 去重（同一 code+path+target 只留一条）
    seen = set()
    uniq: List[Dict[str, Any]] = []
    for f in raw:
        k = (f.get("code"), f.get("path"), f.get("target"))
        if k in seen:
            continue
        seen.add(k)
        uniq.append(f)
    uniq.sort(
        key=lambda f: (
            CATEGORY_ORDER.get(str(f.get("category")), 9),
            SEVERITY_ORDER.get(str(f.get("severity")), 9),
            str(f.get("code")),
            str(f.get("path")),
            str(f.get("target")),
            str(f.get("message")),
        )
    )
    findings: List[Dict[str, Any]] = []
    for i, f in enumerate(uniq, 1):
        g = dict(f)
        g["id"] = "F-%03d" % i
        findings.append(g)

    source_digests = sorted({facts[p]["source_digest"] for p in contrib})
    metadata_digest = cw.canonical_digest(_metadata_fingerprint(meta, doc, facts, contrib))
    generated_from = {
        "certificate_digest": str(res.get("combo_digest") or ""),
        "engine_certificate_digest": str(res.get("engine_certificate_digest") or ""),
        "source_digests": source_digests,
        "metadata_digest": metadata_digest,
    }
    wb_ref = {
        "workbench_id": str(doc.get("id")),
        "workbench_revision": int(doc.get("revision") or 0),
        "selection_digest": str(doc.get("selection_digest")),
        "combo_digest": str((doc.get("result") or {}).get("combo_digest") or ""),
    }
    content = {
        "schema": SCHEMA,
        "workbench_ref": wb_ref,
        "generated_from": generated_from,
        "findings": findings,
        "delivery_coverage": coverage,
        "disclaimer": DISCLAIMER,
    }
    digest = cw.canonical_digest(content)
    report: Dict[str, Any] = dict(content)
    report["id"] = "ccp_" + digest[:16]
    report["report_digest"] = digest
    report["acks"] = []
    return _finish(report, [], True, "")


def _binding_fresh(repo: Path, doc: Dict[str, Any], cur: Dict[str, Any]) -> Tuple[bool, str]:
    if int(cur.get("revision") or 0) != int(doc.get("revision") or 0):
        return False, "workbench_revision_changed"
    if cur.get("selection_digest") != doc.get("selection_digest"):
        return False, "selection_changed"
    if (cur.get("result") or {}).get("combo_digest") != (doc.get("result") or {}).get(
        "combo_digest"
    ):
        return False, "source_changed"
    try:
        fr = _freshness(repo, doc)
    except WorkbenchError:
        raise
    except Exception as exc:  # noqa: BLE001
        return False, "source_unreadable: %s" % exc
    if not fr.get("fresh"):
        return False, str(fr.get("reason") or "source_changed")
    return True, ""


def _try_saved(root: Optional[Any], digest: str) -> Optional[Dict[str, Any]]:
    """按 digest 找已保存报告；损坏/不存在都当没有（generate 是只读、不应因旧报告坏而失败）。"""
    rid = "ccp_" + digest[:16]
    p = _report_path(root, rid)
    if not p.is_file():
        return None
    try:
        return _load_report(root, rid)
    except CompatError:
        return None


# ------------------------------------------------------------------ public API
def generate_report(
    root: Optional[Any], repo: Optional[Any], wb_id: str, *, revision: Optional[int] = None
) -> Dict[str, Any]:
    """只读生成 nf-combo-compat/1（不写盘）；附 fresh/state/summary（已有同 digest 报告的 acks 会被反映）。"""
    rt = cw._root_path(root)
    rp = cw._repo_path(repo)
    doc = load_workbench(rt, rp, wb_id, revision=revision)
    cur = (
        doc if revision is None else load_workbench(rt, rp, wb_id)
    )  # 当前 revision 只读/校验一次
    fresh, reason = _binding_fresh(rp, doc, cur)
    report = _generate_from_doc(rp, doc)
    saved = _try_saved(rt, report["report_digest"])
    acks = saved.get("acks") if saved else []
    return _finish(report, acks, fresh, reason)


def save_report(
    root: Optional[Any],
    repo: Optional[Any],
    wb_id: str,
    *,
    revision: Optional[int] = None,
    at: Optional[str] = None,
    actor: str = "user",
    confirm: bool = False,
) -> Dict[str, Any]:
    """生成并保存报告（写需 confirm）：绑定当前 workbench revision/selection/combo/源元数据；不覆盖既有 acks。"""
    if confirm is not True:
        raise _err(
            "保存相容性报告是写操作，需要显式确认（--confirm / _meta.consent=true）",
            "NF-CC-007",
            fix="加 --confirm（CLI）或 params._meta.consent=true + capability grant（MCP）",
            exit_code=2,
        )
    rt = cw._root_path(root)
    rp = cw._repo_path(repo)
    doc = load_workbench(rt, rp, wb_id, revision=revision)
    cur = doc if revision is None else load_workbench(rt, rp, wb_id)
    fresh, reason = _binding_fresh(rp, doc, cur)
    if not fresh:
        raise _err(
            "工作台 %s@r%s 已陈旧（%s），不能保存 fresh 相容性报告"
            % (wb_id, doc.get("revision"), reason),
            "NF-CC-010",
            fix="先 nf combine workbench edit <id> --expected-revision %s --confirm 重新求解并保存新 revision，再 compat-save"
            % cur.get("revision"),
            path="$.result",
            result={"freshness": {"fresh": False, "reason": reason}},
        )
    report = _generate_from_doc(rp, doc)
    rid = report["id"]
    ts = cw._now(at)
    actor_s = str(actor or "user").strip() or "user"
    with _report_lock(rt, rid):
        existing = None
        p = _report_path(rt, rid)
        if p.is_file():
            existing = _load_report(rt, rid)  # 校验既有文件；损坏则拒绝覆盖
        report["acks"] = copy.deepcopy((existing or {}).get("acks") or [])
        report["saved_at"] = str((existing or {}).get("saved_at") or ts)
        report["saved_by"] = str((existing or {}).get("saved_by") or actor_s)
        out = _finish(report, report["acks"], True, "")
        # 保存的派生字段再校验一次（schema 约束 fresh/acks 一致）
        _verify_report(out, require_saved=True)
        _write_report(rt, rid, out)
    return out


def show_report(root: Optional[Any], repo: Optional[Any], report_id: str) -> Dict[str, Any]:
    """只读重开已保存报告：复算 digest，并按当前工作台/源重新判定 fresh/state（不改写文件）。"""
    rt = cw._root_path(root)
    rp = cw._repo_path(repo)
    saved = _load_report(rt, report_id)
    ref = saved.get("workbench_ref") or {}
    wb_id = str(ref.get("workbench_id") or "")
    fresh, reason = False, ""
    try:
        cur = load_workbench(rt, rp, wb_id)
    except WorkbenchError as exc:
        cur = None
        reason = (
            "workbench_missing"
            if getattr(exc, "code", "") == "NF-CWB-003"
            else "workbench_unreadable"
        )
    if cur is not None:
        if int(cur.get("revision") or 0) != int(ref.get("workbench_revision") or 0):
            reason = "workbench_revision_changed"
        elif cur.get("selection_digest") != ref.get("selection_digest"):
            reason = "selection_changed"
        elif (cur.get("result") or {}).get("combo_digest") != ref.get("combo_digest"):
            reason = "source_changed"
        else:
            ok, why = _binding_fresh(rp, cur, cur)
            if not ok:
                reason = why
            else:
                regen = _generate_from_doc(rp, cur)
                if regen["report_digest"] != saved.get("report_digest"):
                    reason = "source_metadata_changed"
                else:
                    fresh, reason = True, ""
    return _finish(saved, saved.get("acks") or [], fresh, reason)


def check_report(root: Optional[Any], repo: Optional[Any], report_id: str) -> Dict[str, Any]:
    """等价于 show_report（完整性/绑定/fresh/state 判定）；CLI compat-check 用 exit code 报通过与否。"""
    return show_report(root, repo, report_id)


def list_reports(root: Optional[Any] = None, repo: Optional[Any] = None) -> Dict[str, Any]:
    """列出数据根下已保存报告（只读；坏文件进 invalid，不静默跳过）。"""
    rt = cw._root_path(root)
    d = report_dir(rt)
    rows: List[Dict[str, Any]] = []
    invalid: List[Dict[str, Any]] = []
    if d.is_dir():
        for f in sorted(d.glob("*.json")):
            try:
                doc = _load_report(rt, f.stem)
                row = {
                    "id": doc["id"],
                    "report_digest": doc["report_digest"],
                    "workbench_id": doc["workbench_ref"]["workbench_id"],
                    "workbench_revision": doc["workbench_ref"]["workbench_revision"],
                    "state": doc.get("state"),
                    "fresh": bool(doc.get("fresh", True)),
                    "saved_at": doc.get("saved_at"),
                    "saved_by": doc.get("saved_by"),
                    "hard": (doc.get("summary") or {}).get("hard"),
                    "soft": (doc.get("summary") or {}).get("soft"),
                    "path": f.relative_to(rt).as_posix(),
                }
                if repo is not None:
                    shown = show_report(rt, repo, doc["id"])
                    row["fresh"] = bool(shown.get("fresh"))
                    row["state"] = shown.get("state")
                rows.append(row)
            except CompatError as exc:
                invalid.append(
                    {
                        "file": f.relative_to(rt).as_posix(),
                        "error": {"code": exc.code, "message": exc.message},
                    }
                )
            except Exception as exc:  # noqa: BLE001
                invalid.append(
                    {
                        "file": f.relative_to(rt).as_posix(),
                        "error": {"code": "NF-CC-001", "message": str(exc)},
                    }
                )
    rows.sort(
        key=lambda r: (str(r.get("workbench_id")), int(r.get("workbench_revision") or 0), r["id"])
    )
    return {
        "schema": LIST_SCHEMA,
        "root": str(rt),
        "count": len(rows),
        "reports": rows,
        "invalid": invalid,
    }


def ack_finding(
    root: Optional[Any],
    repo: Optional[Any],
    report_id: str,
    finding_id: str,
    *,
    by: str = "local-user",
    at: Optional[str] = None,
    note: Optional[str] = None,
    confirm: bool = False,
) -> Dict[str, Any]:
    """对 soft finding 记录显式 ack（写需 confirm）；hard/info/未知 finding 拒绝；旧报告/stale 拒绝。"""
    if confirm is not True:
        raise _err(
            "ack 是写操作，需要显式确认（--confirm / _meta.consent=true）",
            "NF-CC-007",
            fix="加 --confirm（CLI）或 params._meta.consent=true + capability grant（MCP）",
            exit_code=2,
        )
    rt = cw._root_path(root)
    rp = cw._repo_path(repo)
    shown = show_report(rt, rp, report_id)
    rid = shown["id"]
    if not shown.get("fresh"):
        raise _err(
            "报告 %s 已过期/绑定失效（%s），不能在其上记录 ack 作为通过凭据"
            % (rid, shown.get("stale_reason") or "stale"),
            "NF-CC-003",
            fix="按当前工作台 revision 重新 compat-save 生成报告，再对 soft finding ack",
            path="$.report_id",
            result={
                "report_id": rid,
                "report_digest": shown.get("report_digest"),
                "state": shown.get("state"),
                "stale_reason": shown.get("stale_reason"),
            },
        )
    fid = str(finding_id or "").strip()
    by_id = {f["id"]: f for f in shown.get("findings") or []}
    f = by_id.get(fid)
    if f is None:
        raise _err(
            "finding %r 不在报告 %s 中" % (fid, rid),
            "NF-CC-008",
            fix="用 compat-show <report_id> 看 findings[].id（形如 F-001）",
            path="$.finding_id",
        )
    if f.get("severity") == "hard":
        raise _err(
            "finding %s 是 hard 冲突，永不可 ack：只能按 fix 改选择后重算" % fid,
            "NF-CC-008",
            fix=f.get("fix") or "按 findings[].fix 修复后重新生成报告",
            path="$.finding_id",
            result={"finding": f},
        )
    if f.get("severity") != "soft":
        raise _err(
            "finding %s 是 %s 级，无需/不可 ack（只对 soft 记录显式知悉）"
            % (fid, f.get("severity")),
            "NF-CC-008",
            fix="只有 soft finding 需要 ack",
            path="$.finding_id",
        )
    ts = cw._now(at)
    actor = str(by or "").strip() or "local-user"
    with _report_lock(rt, rid):
        saved = _load_report(rt, rid)  # 锁内重读，防并发丢失
        acks = list(saved.get("acks") or [])
        if any(a.get("finding_id") == fid for a in acks):
            out = _finish(saved, acks, True, "")
            return out  # 幂等：已有同 finding 的 ack，保留首个 who/when
        rec: Dict[str, Any] = {
            "finding_id": fid,
            "report_digest": saved["report_digest"],
            "at": ts,
            "by": actor,
        }
        if note:
            rec["note"] = str(note)
        acks.append(rec)
        saved["acks"] = acks
        out = _finish(saved, acks, True, "")
        _verify_report(out, require_saved=True)
        _write_report(rt, rid, out)
    return out


# ------------------------------------------------------------------ gate (called by V6-14 materialize/create-order)
def _finding_brief(f: Dict[str, Any]) -> Dict[str, Any]:
    out = {
        k: f.get(k)
        for k in ("id", "category", "severity", "code", "path", "target", "message", "fix")
    }
    if f.get("gaps"):
        out["gaps"] = f["gaps"]
    return out


def _gate_provenance(report: Dict[str, Any]) -> Dict[str, Any]:
    acks = [
        {
            "finding_id": a["finding_id"],
            "report_digest": a["report_digest"],
            "at": a["at"],
            "by": a["by"],
        }
        for a in _valid_acks(report)
    ]
    return {
        "report_id": report["id"],
        "report_digest": report["report_digest"],
        "state": report.get("state"),
        "acks": acks,
    }


def _gate_load_report(
    rt: Path,
    rp: Path,
    wb_id: str,
    doc: Dict[str, Any],
    report_id: Optional[str],
    action: str,
    ref_expected: Dict[str, Any],
) -> Dict[str, Any]:
    if report_id:
        return _load_report(rt, str(report_id))
    try:
        regen = _generate_from_doc(rp, doc)
    except CompatError:
        raise
    except Exception as exc:  # noqa: BLE001 - 报告生成失败不得放行
        raise _err(
            "生成相容性报告失败，不能%s：%s" % (action, exc),
            "NF-CC-010",
            fix="检查源包元数据/工作台后 compat-save 重试；报告生成失败不放行",
            path="$.report_id",
        ) from exc
    expected_id = regen["id"]
    path = _report_path(rt, expected_id)
    if not path.is_file():
        # 是否有同一工作台的其他已保存报告（旧/stale）？给出更可读的提示但不放行。
        stale_ids = []
        d = report_dir(rt)
        if d.is_dir():
            for f in sorted(d.glob("ccp_*.json")):
                try:
                    r = _load_report(rt, f.stem)
                except CompatError:  # 静默跳过理由：可选面/缺失即按缺省处理（调用方按缺失如实呈现，不改变判定）
                    continue
                if (r.get("workbench_ref") or {}).get("workbench_id") == wb_id:
                    stale_ids.append(r["id"])
        raise _err(
            "工作台 %s@r%s 没有 fresh 相容性报告，不能%s（需与当前 revision/selection/combo/源包元数据一致的 ccp_ 报告）"
            % (wb_id, ref_expected["workbench_revision"], action),
            "NF-CC-006",
            fix="先 nf combine workbench compat-save <id> --confirm 生成并保存报告；再对 soft findings compat-ack",
            path="$.report_id",
            result={
                "workbench_id": wb_id,
                "workbench_revision": ref_expected["workbench_revision"],
                "expected_report_id": expected_id,
                "stale_report_ids": stale_ids,
                "summary": regen.get("summary"),
            },
        )
    return _load_report(rt, expected_id)


def _gate_assert_current(
    saved: Dict[str, Any],
    wb_id: str,
    ref_expected: Dict[str, Any],
    rp: Path,
    doc: Dict[str, Any],
    action: str,
) -> None:
    ref = saved.get("workbench_ref") or {}
    bad = [
        k
        for k in ("workbench_id", "workbench_revision", "selection_digest", "combo_digest")
        if ref.get(k) != ref_expected.get(k)
    ]
    if ref.get("workbench_id") != wb_id or bad:
        shown = _finish(saved, saved.get("acks") or [], False, "binding_mismatch")
        raise _err(
            "报告 %s 绑定的工作台/revision/selection/combo 与当前 %s@r%s 不一致（%s）：stale，不可作%s的通过凭据"
            % (
                saved["id"],
                wb_id,
                ref_expected["workbench_revision"],
                ",".join(bad) or "workbench_id",
                action,
            ),
            "NF-CC-003",
            fix="用当前 revision 重新 compat-save 并处理 findings/ack 后重试；旧报告保留审计但不放行",
            path="$.report_id",
            result={
                "report_id": saved["id"],
                "report_digest": saved["report_digest"],
                "state": "stale",
                "fresh": False,
                "stale_reason": "binding_mismatch",
                "summary": shown["summary"],
                "findings": [_finding_brief(f) for f in saved["findings"]],
                "acks": saved.get("acks") or [],
                "expected": ref_expected,
                "report_ref": ref,
            },
        )
    ok, why = _binding_fresh(rp, doc, doc)
    regen = _generate_from_doc(rp, doc)
    if not ok or regen["report_digest"] != saved.get("report_digest"):
        reason = why or "source_metadata_changed"
        shown = _finish(saved, saved.get("acks") or [], False, reason)
        raise _err(
            "报告 %s 已过期（%s）：源包/元数据或工作台结果已变，stale 报告不可作%s的通过凭据"
            % (saved["id"], reason, action),
            "NF-CC-003",
            fix="先 nf combine workbench edit/save 刷新工作台，再 compat-save 生成新报告并 ack；旧报告保留但不可作通过",
            path="$.report_id",
            result={
                "report_id": saved["id"],
                "report_digest": saved["report_digest"],
                "state": "stale",
                "fresh": False,
                "stale_reason": reason,
                "summary": shown["summary"],
                "findings": [_finding_brief(f) for f in saved["findings"]],
                "acks": saved.get("acks") or [],
            },
        )


def _gate_raise_findings(
    report: Dict[str, Any],
    summary: Dict[str, Any],
    findings: List[Dict[str, Any]],
    action: str,
    base_result: Dict[str, Any],
) -> None:
    if summary["hard"] > 0:
        hard = [f for f in findings if f.get("severity") == "hard"]
        raise _err(
            "存在 %d 条 hard 相容性冲突，禁止%s（报告 %s / %s）：%s"
            % (
                len(hard),
                action,
                report["id"],
                report["report_digest"][:16],
                "；".join(
                    "%s %s@%s" % (f.get("id"), f.get("code"), f.get("target")) for f in hard[:6]
                ),
            ),
            "NF-CC-004",
            fix="按 result.findings[].fix 改选择或补依赖后重新 solve/save 并 compat-save；hard 不可 ack，不写盘/不建单",
            path="$.report_id",
            result={
                **base_result,
                "findings": [_finding_brief(f) for f in hard],
                "all_findings": [_finding_brief(f) for f in findings],
            },
        )
    if summary["soft_unacked"] > 0:
        unacked_ids = {f["id"] for f in findings if f.get("severity") == "soft"} - {
            a["finding_id"] for a in _valid_acks(report)
        }
        unacked = [f for f in findings if f["id"] in unacked_ids]
        raise _err(
            "存在 %d 条未显式 ack 的 soft 告警（报告 %s / %s），不能%s：%s"
            % (
                len(unacked),
                report["id"],
                report["report_digest"][:16],
                action,
                "；".join(
                    "%s %s@%s" % (f.get("id"), f.get("code"), f.get("target")) for f in unacked[:6]
                ),
            ),
            "NF-CC-005",
            fix="逐条 nf combine workbench compat-ack %s --finding <id> --by <who> --confirm 后重试；或改选择消除告警"
            % report["id"],
            path="$.report_id",
            result={
                **base_result,
                "findings": [_finding_brief(f) for f in unacked],
                "unacked": sorted(unacked_ids),
            },
        )


def gate_for(
    root: Optional[Any],
    repo: Optional[Any],
    wb_id: str,
    doc: Dict[str, Any],
    *,
    report_id: Optional[str] = None,
    action: str = "物化",
) -> Dict[str, Any]:
    """V6-14 物化/建单前置硬/软门（在调用方锁内、_require_fresh 之后调用）。

    - 没有 fresh 报告 -> NF-CC-006；显式 report_id 绑定失效/过期 -> NF-CC-003；
    - hard>0 -> NF-CC-004（附 report id/digest + findings/fix；不写盘/不建单）；
    - 未 ack soft>0 -> NF-CC-005（附未 ack findings + ack 指引）；
    - 通过 -> 返回 provenance {report_id, report_digest, state, acks}。
    """
    rt = cw._root_path(root)
    rp = cw._repo_path(repo)
    ref_expected = {
        "workbench_id": str(doc.get("id")),
        "workbench_revision": int(doc.get("revision") or 0),
        "selection_digest": str(doc.get("selection_digest")),
        "combo_digest": str((doc.get("result") or {}).get("combo_digest") or ""),
    }
    saved = _gate_load_report(rt, rp, wb_id, doc, report_id, action, ref_expected)
    _gate_assert_current(saved, wb_id, ref_expected, rp, doc, action)
    report = _finish(saved, saved.get("acks") or [], True, "")
    summary = report["summary"]
    findings = report.get("findings") or []
    base_result = {
        "report_id": report["id"],
        "report_digest": report["report_digest"],
        "state": report.get("state"),
        "summary": summary,
        "acks": report.get("acks") or [],
    }
    _gate_raise_findings(report, summary, findings, action, base_result)
    return _gate_provenance(report)


# ------------------------------------------------------------------ Python-op surface (MCP/registry)
PY_OPS: Dict[str, str] = {
    "combo-workbench-compat": "none",
    "combo-workbench-compat-list": "none",
    "combo-workbench-compat-show": "none",
    "combo-workbench-compat-save": "fs_write",
    "combo-workbench-compat-ack": "fs_write",
}


def run_op(name: str, req: Any = None) -> Dict[str, Any]:
    if name not in PY_OPS:
        raise _err(
            ("未知相容性报告 op：%r" % (name,)) + _RAISE_GUIDE,
            "NF-CC-009",
            fix="只在 %s 内选" % ", ".join(sorted(PY_OPS)),
        )
    if req is None:
        req = {}
    if not isinstance(req, dict):
        raise _err("op 请求体必须是 JSON object", "NF-CC-009", fix="传 {root?, repo?, ...}")
    root = req.get("root") or None
    repo = req.get("repo") or None
    if name == "combo-workbench-compat":
        return generate_report(
            root,
            repo,
            str(req.get("workbench_id") or req.get("id") or ""),
            revision=req.get("revision"),
        )
    if name == "combo-workbench-compat-list":
        return list_reports(root, repo)
    if name == "combo-workbench-compat-show":
        return show_report(root, repo, str(req.get("report_id") or req.get("id") or ""))
    if name == "combo-workbench-compat-save":
        return save_report(
            root,
            repo,
            str(req.get("workbench_id") or req.get("id") or ""),
            revision=req.get("revision"),
            at=req.get("at"),
            actor=str(req.get("actor") or "user"),
            confirm=req.get("confirm") is True,
        )
    if name == "combo-workbench-compat-ack":
        return ack_finding(
            root,
            repo,
            str(req.get("report_id") or req.get("id") or ""),
            str(req.get("finding_id") or req.get("finding") or ""),
            by=str(req.get("by") or "local-user"),
            at=req.get("at"),
            note=req.get("note"),
            confirm=req.get("confirm") is True,
        )
    raise _err(("未知相容性报告 op：%r" % (name,)) + _RAISE_GUIDE, "NF-CC-009")


__all__ = [
    "CompatError",
    "SCHEMA",
    "LIST_SCHEMA",
    "DISCLAIMER",
    "REPORT_ID_RE",
    "report_dir",
    "report_digest_of",
    "generate_report",
    "save_report",
    "show_report",
    "check_report",
    "list_reports",
    "ack_finding",
    "gate_for",
    "PY_OPS",
    "run_op",
    "_generate_from_doc",
]

#: 统一修复指引后缀（2026-12-31 门禁收口：纯度为 R4 要求 raise 消息带可执行指引）
_RAISE_GUIDE = "（修复指引：按报错说明修正输入或环境后重试）"
