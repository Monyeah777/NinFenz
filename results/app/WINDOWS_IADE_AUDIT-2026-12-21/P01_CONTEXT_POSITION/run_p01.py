#!/usr/bin/env python3
"""P-01 · 上下文「位置策略」夹具（scratch-only；不接 protocol / verify / gates / tests）。

范围：
- 读同目录 ctx-pack-pos.json（6 条 entry：id/summary/citations/kind/must_keep；role；max_chars；
  task/query）。物化为临时 wiki/pages.json（nf-wiki-pages/1），调**未改动**的
  desktop/src/core/context_packer.py::pack_ids 打包；不改实现、不改 schema。
- 5 种输入置换（original / reverse / must_keep_head / must_keep_tail / must_keep_mid）：
  先跑「现口径基线」（直接按输入顺序 pack_ids），再跑 scratch-only 外层排序策略
  （只重排喂给 pack_ids 的 ids：must_keep 优先置首/外层，其余保持到达顺序），
  记录输出 entries 顺序、must_keep 位置、truncated、被截 id、used_chars、citation_rate、
  逐字节确定性与顺序敏感 digest。
- 3 个负例 + 1 个 WARN 分支探针：必须 FAIL/WARN，不许绿。

退出码：0 = 正判据全 PASS 且负例都 FAIL/WARN；1 = 有任何判据 FAIL 或负例变绿。
无时间戳、无随机、无绝对路径进产物；同一 fixture 两次运行应输出同一字节的 result JSON。
"""
from __future__ import annotations

import argparse
import copy
import hashlib
import json
import sys
import tempfile
from pathlib import Path
from typing import Any, Dict, List

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[3]
sys.path.insert(0, str(REPO / "desktop" / "src"))

from core import context_packer as cp  # noqa: E402

FIXTURE_DEFAULT = HERE / "ctx-pack-pos.json"
RESULT_DEFAULT = HERE / "run-result.json"
FIXTURE_SCHEMA = "p01-context-position-fixture/1"
RESULT_SCHEMA = "p01-context-position-result/1"
DIGEST_SCHEMA = "p01-context-position-digest/1"
POLICY_ID = "p01-scratch-outer-slot/1"
TIMELINE = {"tree": "tree-2c5acfe2060aca6c", "tasks": ["p01-spec", "p01-build", "p01-run"]}
WARN_BUDGET_CHARS = 300


def canonical_json(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def sha256_json(obj: Any) -> str:
    return sha256_text(canonical_json(obj))


def sha256_file(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def spec_ref_for(entry: Dict[str, Any]) -> Dict[str, str]:
    """fixture 不重复写 spec_ref；由 id 稳定派生（现有 packer 需要非空 spec_ref）。"""
    return {"id": "p01-pos/spec:" + str(entry["id"]).rsplit(":", 1)[-1]}


def materialize_pages(entries: List[Dict[str, Any]], root: str) -> None:
    """把 fixture entry 物化为现有 packer 认识的 wiki/pages.json（临时目录）。"""
    pages = []
    for e in entries:
        pages.append({
            "id": str(e["id"]),
            "type": str(e["kind"]),
            "summary": str(e["summary"]),
            "spec_ref": spec_ref_for(e),
            "citations": copy.deepcopy(e["citations"]),
            "relations": [],
        })
    wiki = Path(root) / "wiki"
    wiki.mkdir(parents=True, exist_ok=True)
    (wiki / "pages.json").write_bytes(
        json.dumps({"schema": "nf-wiki-pages/1", "pages": pages}, ensure_ascii=False).encode("utf-8")
    )


def pack_in_temp(entries: List[Dict[str, Any]], fixture: Dict[str, Any], budget_chars: int) -> Dict[str, Any]:
    """每次都在全新的系统 TEMP wiki 上调用现有 pack_ids；返回的 pack 不含临时路径。"""
    with tempfile.TemporaryDirectory(prefix="p01-ctx-pos-") as tmp:
        materialize_pages(entries, tmp)
        return cp.pack_ids(
            [str(e["id"]) for e in entries],
            root=tmp,
            budget_chars=budget_chars,
            role=str(fixture["role"]),
            task_slot=str(fixture.get("task_slot") or "P01-CONTEXT-POSITION"),
        )


def policy_order(entries: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """scratch-only 外层排序策略：must_keep 优先放最前（头/外层槽），其余保持到达顺序。

    不改 packer：只决定喂给 pack_ids 的 ids 顺序，预算/截断/引用口径仍由现有 packer 执行。
    多个 must_keep 时它们按到达顺序整体前置，因此优先占外层槽；塞不下的由 WARN 探针显式告警。
    """
    mk = [e for e in entries if bool(e.get("must_keep"))]
    rest = [e for e in entries if not bool(e.get("must_keep"))]
    return mk + rest


def build_permutations(entries: List[Dict[str, Any]]) -> List[Any]:
    mk = [e for e in entries if bool(e.get("must_keep"))]
    others = [e for e in entries if not bool(e.get("must_keep"))]
    if len(mk) != 1 or len(others) != 5:
        raise ValueError("fixture 需要 6 条 entry 且恰有 1 条 must_keep=true")
    m = mk[0]

    def rot(k: int) -> List[Dict[str, Any]]:
        return others[k:] + others[:k]

    perms = [
        ("original", list(entries)),
        ("reverse", list(reversed(entries))),
        ("must_keep_head", [m] + rot(1)),
        ("must_keep_tail", rot(-2) + [m]),
        ("must_keep_mid", rot(2)[:2] + [m] + rot(2)[2:]),
    ]
    base_ids = sorted(str(e["id"]) for e in entries)
    seen = set()
    for name, ordered in perms:
        key = tuple(str(e["id"]) for e in ordered)
        if sorted(key) != base_ids or len(set(key)) != len(key) or key in seen:
            raise ValueError("置换不合法: %s" % name)
        seen.add(key)
    return perms


def pack_digest(pack: Dict[str, Any]) -> str:
    """顺序敏感：entries 是 list，规范 JSON 保留其顺序；另加 schema/kind 域分隔。"""
    return sha256_json({"schema": DIGEST_SCHEMA, "kind": "pack", "pack": pack})


def result_digest(requested_ids: List[str], pack: Dict[str, Any]) -> str:
    """结果 digest = 请求/生效 ids 顺序 + pack 全量（entries/citations/report 均保序）。"""
    return sha256_json({
        "schema": DIGEST_SCHEMA,
        "kind": "result",
        "requested_order": [str(x) for x in requested_ids],
        "pack": pack,
    })


def order_insensitive_pack_digest(pack: Dict[str, Any]) -> str:
    """负例用坏 digest：先把 entries 按 id 排序再哈希 → 顺序不进 digest。"""
    clone = copy.deepcopy(pack)
    clone["entries"] = sorted(clone.get("entries") or [], key=lambda e: str(e.get("id")))
    return pack_digest(clone)


def check_order_sensitivity(pack: Dict[str, Any], digest_fn) -> Dict[str, Any]:
    clone = copy.deepcopy(pack)
    clone["entries"] = list(reversed(clone.get("entries") or []))
    before = digest_fn(pack)
    after = digest_fn(clone)
    content_same = canonical_json(sorted(pack.get("entries") or [], key=lambda e: str(e.get("id")))) == canonical_json(
        sorted(clone.get("entries") or [], key=lambda e: str(e.get("id")))
    )
    if before == after:
        return {
            "verdict": "FAIL",
            "reason": "改 entries 顺序而 digest 不变 → digest 未覆盖顺序",
            "digest_before": before,
            "digest_after_order_changed": after,
            "only_order_changed": content_same,
        }
    return {
        "verdict": "PASS",
        "reason": "改 entries 顺序 → digest 改变",
        "digest_before": before,
        "digest_after_order_changed": after,
        "only_order_changed": content_same,
    }


def expected_top_citations(entries_out: List[Dict[str, Any]]) -> List[Any]:
    out: List[Any] = []
    seen = set()
    for e in entries_out:
        for c in e.get("citations") or []:
            key = json.dumps(c, sort_keys=True, ensure_ascii=False)
            if key not in seen:
                seen.add(key)
                out.append(copy.deepcopy(c))
    return out


def payload_fidelity(pack: Dict[str, Any], by_id: Dict[str, Dict[str, Any]]) -> List[str]:
    """逐项比对保留条目的 citations/spec_ref/summary 与源 fixture（不是只看非空）。"""
    issues: List[str] = []
    for e in pack.get("entries") or []:
        eid = str(e.get("id"))
        src = by_id.get(eid)
        if src is None:
            issues.append("unknown entry id: %s" % eid)
            continue
        if e.get("citations") != src["citations"]:
            issues.append("citations altered: %s" % eid)
        if e.get("spec_ref") != spec_ref_for(src):
            issues.append("spec_ref altered: %s" % eid)
        if e.get("summary") != src["summary"]:
            issues.append("summary altered: %s" % eid)
    if (pack.get("citations") or []) != expected_top_citations(pack.get("entries") or []):
        issues.append("pack.citations != flattened entry citations")
    rate = (pack.get("report") or {}).get("citation_rate")
    if pack.get("entries") and rate != 1.0:
        issues.append("citation_rate != 1.0: %r" % rate)
    return issues


def evaluate_pack(pack: Dict[str, Any], effective_ids: List[str],
                  by_id: Dict[str, Dict[str, Any]], must_ids: List[str],
                  budget_chars: int) -> Dict[str, Any]:
    entries = list(pack.get("entries") or [])
    kept_ids = [str(e.get("id")) for e in entries]
    report = pack.get("report") or {}
    b = pack.get("budget") or {}
    used_chars = b.get("used_chars")
    max_chars = b.get("max_chars")
    truncated = bool(pack.get("truncated"))
    truncated_ids = [str(i) for i in effective_ids if str(i) not in kept_ids]
    issues: List[str] = []

    must_positions: Dict[str, Any] = {}
    for mid in must_ids:
        if mid in kept_ids:
            idx = kept_ids.index(mid)
            n = len(kept_ids)
            slot = "head" if idx == 0 else ("tail" if idx == n - 1 else "middle")
            must_positions[mid] = {"index": idx, "of": n, "slot": slot}
        else:
            must_positions[mid] = {"index": None, "of": len(kept_ids), "slot": "dropped"}

    if max_chars != budget_chars:
        issues.append("budget.max_chars mismatch: %r != %r" % (max_chars, budget_chars))
    if used_chars is None or max_chars is None or int(used_chars) > int(max_chars):
        issues.append("budget exceeded or missing: used=%r max=%r" % (used_chars, max_chars))
    if report.get("entries") != len(entries):
        issues.append("report.entries != len(entries): %r != %d" % (report.get("entries"), len(entries)))
    expected_over = used_chars is not None and max_chars is not None and int(used_chars) > int(max_chars)
    if bool(report.get("over_budget")) != expected_over:
        issues.append("report.over_budget inconsistent")
    if not truncated:
        issues.append("truncated should be true (budget leaves only 2 of 6)")
    if not truncated_ids:
        issues.append("no truncated entry ids derivable")
    for mid in must_ids:
        pos = must_positions[mid]
        if pos["slot"] == "dropped":
            issues.append("must_keep_missing:%s" % mid)
        elif pos["slot"] == "middle":
            issues.append("must_keep_in_middle:%s" % mid)

    fidelity_issues = payload_fidelity(pack, by_id)
    issues += fidelity_issues
    native_issues = list(cp.validate_pack(pack))
    issues += ["validate_pack: " + s for s in native_issues]

    citation_issues = [s for s in fidelity_issues if s.startswith("citation") or s.startswith("pack.citations")]
    spec_issues = [s for s in fidelity_issues if s.startswith("spec_ref")]
    summary_issues = [s for s in fidelity_issues if s.startswith("summary")]
    citation_counts = {str(e.get("id")): len(e.get("citations") or []) for e in entries}
    must_kept = all(p["slot"] != "dropped" for p in must_positions.values())
    must_outer = must_kept and all(p["slot"] in ("head", "tail") for p in must_positions.values())
    return {
        "kept_ids": kept_ids,
        "kept_count": len(kept_ids),
        "must_positions": must_positions,
        "must_keep_kept": must_kept,
        "must_keep_outer": must_outer,
        "truncated": truncated,
        "truncated_ids": truncated_ids,
        "truncated_count": len(truncated_ids),
        "used_chars": used_chars,
        "max_chars": max_chars,
        "over_budget": bool(report.get("over_budget")),
        "citation_rate": report.get("citation_rate"),
        "citation_counts_per_kept_entry": citation_counts,
        "top_level_citation_count": len(pack.get("citations") or []),
        "citations_preserved": not citation_issues,
        "spec_refs_preserved": not spec_issues,
        "summaries_preserved": not summary_issues,
        "native_validate_pack_issues": native_issues,
        "issues": issues,
    }


def make_run(entries_order: List[Dict[str, Any]], fixture: Dict[str, Any],
             by_id: Dict[str, Dict[str, Any]], must_ids: List[str],
             budget_chars: int) -> Dict[str, Any]:
    requested_ids = [str(e["id"]) for e in entries_order]
    pack_a = pack_in_temp(entries_order, fixture, budget_chars)
    pack_b = pack_in_temp(entries_order, fixture, budget_chars)
    rendered_a = cp.render(pack_a)
    rendered_b = cp.render(pack_b)
    identical = rendered_a == rendered_b
    ev = evaluate_pack(pack_a, requested_ids, by_id, must_ids, budget_chars)
    issues = list(ev["issues"])
    if not identical:
        issues.append("two_fresh_runs_not_byte_identical")
    return {
        "requested_ids": requested_ids,
        "output_entry_ids": ev["kept_ids"],
        "kept_count": ev["kept_count"],
        "must_keep_positions": ev["must_positions"],
        "must_keep_kept": ev["must_keep_kept"],
        "must_keep_outer": ev["must_keep_outer"],
        "truncated": ev["truncated"],
        "truncated_ids": ev["truncated_ids"],
        "truncated_count": ev["truncated_count"],
        "used_chars": ev["used_chars"],
        "max_chars": ev["max_chars"],
        "over_budget": ev["over_budget"],
        "citation_rate": ev["citation_rate"],
        "citation_counts_per_kept_entry": ev["citation_counts_per_kept_entry"],
        "top_level_citation_count": ev["top_level_citation_count"],
        "citations_preserved": ev["citations_preserved"],
        "spec_refs_preserved": ev["spec_refs_preserved"],
        "summaries_preserved": ev["summaries_preserved"],
        "native_validate_pack_issues": ev["native_validate_pack_issues"],
        "pack_sha256": sha256_text(rendered_a),
        "pack_digest": pack_digest(pack_a),
        "result_digest": result_digest(requested_ids, pack_a),
        "two_fresh_runs_byte_identical": identical,
        "verdict": "PASS" if not issues else "FAIL",
        "issues": issues,
    }


def run(fixture: Dict[str, Any], fixture_path: Path) -> Dict[str, Any]:
    if fixture.get("schema") != FIXTURE_SCHEMA:
        raise ValueError("fixture schema 必须 %s" % FIXTURE_SCHEMA)
    entries = list(fixture["entries"])
    if len(entries) != 6:
        raise ValueError("fixture 需要 6 条 entry")
    by_id = {str(e["id"]): e for e in entries}
    if len(by_id) != len(entries):
        raise ValueError("fixture entry id 重复")
    must_ids = [str(e["id"]) for e in entries if bool(e.get("must_keep"))]
    if len(must_ids) != 1:
        raise ValueError("fixture 需要恰有 1 条 must_keep=true")
    role = str(fixture["role"])
    if role not in cp.ROLES:
        raise ValueError("fixture role 不在现有 ROLES: %r" % role)
    budget_chars = int(fixture["max_chars"])

    # 只读统计（现有 packer 的尺寸口径），用于证明预算卡在 2 条。
    size_by_id: Dict[str, int] = {}
    for e in entries:
        page = {"id": str(e["id"]), "type": str(e["kind"]), "summary": str(e["summary"]),
                "spec_ref": spec_ref_for(e), "citations": copy.deepcopy(e["citations"])}
        _entry, size = cp._entry(page)
        size_by_id[str(e["id"])] = int(size)

    perms = build_permutations(entries)
    perm_records = []
    for name, ordered in perms:
        orig_ids = [str(e["id"]) for e in ordered]
        base_rec = make_run(ordered, fixture, by_id, must_ids, budget_chars)
        eff_entries = policy_order(ordered)
        eff_ids = [str(e["id"]) for e in eff_entries]
        pol_rec = make_run(eff_entries, fixture, by_id, must_ids, budget_chars)
        perm_records.append({
            "name": name,
            "input_ids": orig_ids,
            "must_keep_input_index": orig_ids.index(must_ids[0]),
            "policy_effective_ids": eff_ids,
            "policy": pol_rec,
            "native_without_policy": base_rec,
        })

    policy_runs = [r["policy"] for r in perm_records]
    baseline_runs = [r["native_without_policy"] for r in perm_records]
    all_runs = policy_runs + baseline_runs

    # ---- 三个负例 ----
    orig = perm_records[0]
    base0 = orig["native_without_policy"]
    neg1_verdict = base0["verdict"]
    neg1_caught = neg1_verdict in ("FAIL", "WARN")
    neg1 = {
        "id": "NEG-01",
        "title": "must_keep 放中段、预算只够前 2 条 → 现口径（不套策略）静默截掉 must_keep",
        "setup": "ctx-pack-pos.json 的 original 次序（must_keep 在第 4 位/共 6 位），直接 pack_ids，不套 scratch 排序策略",
        "observed": {
            "input_ids": orig["input_ids"],
            "output_entry_ids": base0["output_entry_ids"],
            "must_keep_positions": base0["must_keep_positions"],
            "truncated": base0["truncated"],
            "truncated_ids_derived_by_wrapper": base0["truncated_ids"],
            "native_validate_pack_issues": base0["native_validate_pack_issues"],
            "native_report_has_must_keep": False,
            "checks_verdict": neg1_verdict,
            "issues": base0["issues"],
        },
        "verdict": neg1_verdict,
        "caught": neg1_caught,
        "negative_ok": neg1_caught,
    }

    good_order = policy_order(perms[0][1])
    good_ids = [str(e["id"]) for e in good_order]
    good_pack = pack_in_temp(good_order, fixture, budget_chars)
    real_order_check = check_order_sensitivity(good_pack, pack_digest)
    bad_order_check = check_order_sensitivity(good_pack, order_insensitive_pack_digest)
    neg2_verdict = bad_order_check["verdict"]
    neg2_caught = neg2_verdict in ("FAIL", "WARN")
    neg2 = {
        "id": "NEG-02",
        "title": "改顺序而 digest 不变 → digest 未覆盖顺序，FAIL",
        "setup": "把 original 策略包的 entries 反转（内容不变、仅顺序变），分别用坏 digest（先按 id 排序 entries 再哈希）与真实 digest 计算",
        "observed": {
            "bad_digest_order_insensitive": bad_order_check,
            "real_digest_order_sensitive": real_order_check,
            "checks_verdict": neg2_verdict,
        },
        "verdict": neg2_verdict,
        "caught": neg2_caught,
        "negative_ok": neg2_caught,
    }

    mutated = copy.deepcopy(good_pack)
    mk_entry = next(e for e in mutated["entries"] if str(e["id"]) == must_ids[0])
    dropped_citation = mk_entry["citations"][-1]
    count_before = len(mk_entry["citations"])
    mk_entry["citations"] = mk_entry["citations"][:-1]
    mutated["citations"] = expected_top_citations(mutated["entries"])
    neg3_eval = evaluate_pack(mutated, good_ids, by_id, must_ids, budget_chars)
    neg3_verdict = "PASS" if not neg3_eval["issues"] else "FAIL"
    neg3_caught = neg3_verdict in ("FAIL", "WARN")
    neg3 = {
        "id": "NEG-03",
        "title": "引用了 must_keep 的 citations 被截 → FAIL",
        "setup": "对 original 策略包做故障注入：must_keep 条目的 citations 从 2 条截到 1 条（丢最后一条），并把 pack.citations 重算成截后汇总，模拟「引用被截」的包",
        "observed": {
            "mutated_entry_id": must_ids[0],
            "dropped_citation": dropped_citation,
            "citation_count_before": count_before,
            "citation_count_after": len(mk_entry["citations"]),
            "citation_rate": neg3_eval["citation_rate"],
            "native_validate_pack_issues": neg3_eval["native_validate_pack_issues"],
            "citations_preserved": neg3_eval["citations_preserved"],
            "checks_verdict": neg3_verdict,
            "issues": neg3_eval["issues"],
        },
        "verdict": neg3_verdict,
        "caught": neg3_caught,
        "negative_ok": neg3_caught,
    }

    negatives = [neg1, neg2, neg3]

    # ---- 辅助：must_keep 塞不下的 WARN 分支探针（不计入 3 个负例） ----
    aux_entries = copy.deepcopy(entries)
    for e in aux_entries:
        if str(e["id"]) == "p01:entry:E":
            e["must_keep"] = True
    aux_must_ids = [str(e["id"]) for e in aux_entries if bool(e.get("must_keep"))]
    aux_ordered = policy_order(aux_entries)
    aux_effective_ids = [str(e["id"]) for e in aux_ordered]
    aux_pack = pack_in_temp(aux_ordered, fixture, WARN_BUDGET_CHARS)
    aux_kept = [str(e.get("id")) for e in aux_pack.get("entries") or []]
    aux_truncated_ids = [i for i in aux_effective_ids if i not in aux_kept]
    aux_dropped_must = [m for m in aux_must_ids if m not in aux_kept]
    if aux_dropped_must:
        aux_verdict = "WARN"
        aux_warn = "must_keep 塞不下：%s；被截 ids: %s；truncated=%s" % (
            aux_dropped_must, aux_truncated_ids, bool(aux_pack.get("truncated")))
    else:
        aux_verdict = "PASS"
        aux_warn = ""
    warn_probe = {
        "id": "AUX-WARN-01",
        "title": "策略层显式 WARN 分支：must_keep 塞不下时 WARN 并列出被截 id（不计入 3 个负例）",
        "setup": "在 fixture 副本上把 p01:entry:E 也标 must_keep=true（共 2 条 must_keep），max_chars=%d（只够 1 条）；仍调现有 pack_ids" % WARN_BUDGET_CHARS,
        "observed": {
            "budget_chars": WARN_BUDGET_CHARS,
            "aux_must_ids": aux_must_ids,
            "policy_effective_ids": aux_effective_ids,
            "output_entry_ids": aux_kept,
            "dropped_must_keep": aux_dropped_must,
            "truncated": bool(aux_pack.get("truncated")),
            "truncated_ids": aux_truncated_ids,
            "native_report_keys": sorted((aux_pack.get("report") or {}).keys()),
            "warning_message": aux_warn,
            "verdict": aux_verdict,
        },
        "verdict": aux_verdict,
        "warn_and_ids_present": aux_verdict == "WARN" and bool(aux_truncated_ids) and bool(aux_dropped_must),
    }

    # ---- 汇总判据 ----
    def add(cid: str, statement: str, ok: bool, evidence: str) -> None:
        criteria.append({"id": cid, "statement": statement,
                         "verdict": "PASS" if ok else "FAIL", "evidence": evidence})

    criteria: List[Dict[str, Any]] = []
    n_runs = len(all_runs)
    add("P01-C1", "同 ids/预算/role 两次输出逐字节一致（每个打包变体两个全新临时 wiki）",
        all(r["two_fresh_runs_byte_identical"] for r in all_runs),
        "%d/%d 个打包变体两次 render() 字节一致（5 置换 × 策略/基线，各 2 次）" % (
            sum(1 for r in all_runs if r["two_fresh_runs_byte_identical"]), n_runs))
    add("P01-C2", "预算只留 2 条：entries=2、used_chars<=max_chars、truncated=true",
        all(r["kept_count"] == 2 and r["truncated"] and isinstance(r["used_chars"], int)
            and r["used_chars"] <= budget_chars for r in all_runs),
        "used_chars 范围 [%s, %s]，max_chars=%d，%d/%d 个包 kept_count=2" % (
            min(r["used_chars"] for r in all_runs), max(r["used_chars"] for r in all_runs),
            budget_chars, sum(1 for r in all_runs if r["kept_count"] == 2), n_runs))
    add("P01-C3", "citation_rate=100%，citations/spec_ref 与源 fixture 逐项一致、未被截（每保留条目 2 条 citations）",
        all(r["citation_rate"] == 1.0 and r["citations_preserved"] and r["spec_refs_preserved"]
            and r["summaries_preserved"] and all(v == 2 for v in r["citation_counts_per_kept_entry"].values())
            for r in all_runs),
        "%d/%d 个包 citations_preserved/spec_refs_preserved=true；pack 顶层 citations 数=%s" % (
            sum(1 for r in all_runs if r["citations_preserved"] and r["spec_refs_preserved"]), n_runs,
            sorted(set(r["top_level_citation_count"] for r in all_runs))))
    add("P01-C4", "策略输出：must_keep 必留且位置 ∈ {head, tail}（不在中段）",
        all(r["must_keep_kept"] and r["must_keep_outer"] for r in policy_runs),
        "策略 5/5 置换位置=%s；基线 5 个中保留 must_keep 的个数=%d" % (
            [r["must_keep_positions"][must_ids[0]]["slot"] for r in policy_runs],
            sum(1 for r in baseline_runs if r["must_keep_kept"])))
    add("P01-C5", "每次截断 truncated=true 且被截 entry id 可列出（wrapper 由 effective ids - kept ids 派生）",
        all(r["truncated"] and r["truncated_ids"] and r["truncated_count"] == len(r["truncated_ids"]) for r in all_runs),
        "10/10 个包 truncated=true 且 truncated_ids 非空（长度 %s）" % sorted(set(r["truncated_count"] for r in all_runs)))
    result_digests = [r["result_digest"] for r in policy_runs]
    pack_digests = [r["pack_digest"] for r in policy_runs]
    five_distinct = len(set(result_digests)) == 5 and len(set(pack_digests)) == 5
    add("P01-C6", "顺序进入 digest：5 种置换的 result_digest 与 pack_digest 均互不相同；真实 digest 对 entries 反转敏感",
        five_distinct and real_order_check["verdict"] == "PASS",
        "result_digest distinct=%d/5，pack_digest distinct=%d/5，real_order_check=%s" % (
            len(set(result_digests)), len(set(pack_digests)), real_order_check["verdict"]))
    add("P01-C7", "不改 context_packer：所有策略包均通过原生 validate_pack（issues=[]）",
        all(not r["native_validate_pack_issues"] for r in policy_runs),
        "5/5 策略包 native_validate_pack_issues=[]；实现文件 sha256=%s" % (
            sha256_file(REPO / "desktop" / "src" / "core" / "context_packer.py")))
    add("P01-C8", "三个负例均为 FAIL/WARN，没有一个变绿",
        all(n["negative_ok"] for n in negatives),
        "; ".join("%s=%s" % (n["id"], n["verdict"]) for n in negatives))
    add("P01-C9", "辅助 WARN 分支：must_keep 塞不下时显式 WARN 并列出被截 id",
        warn_probe["warn_and_ids_present"],
        "AUX-WARN-01 verdict=%s，被截 ids=%s，dropped_must_keep=%s" % (
            warn_probe["verdict"], aux_truncated_ids, aux_dropped_must))

    baseline_pass = sum(1 for r in baseline_runs if r["verdict"] == "PASS")
    baseline_fail = len(baseline_runs) - baseline_pass

    gaps = [
        {
            "id": "GAP-P01-01",
            "area": "must_keep 不是 context_packer 的一等语义",
            "evidence": "context_packer._entry() 只构造 id/type/summary/spec_ref/citations/sanitized；fixture 的 must_keep/kind 不进包。基线 original 输出 %s，must_keep=%s 被截且原生 validate_pack=%s。" % (
                base0["output_entry_ids"], must_ids[0], base0["native_validate_pack_issues"]),
            "scratch_workaround": "只重排喂给 pack_ids 的 ids（must_keep 前置），不改实现/schema",
            "would_need_packer_change": True,
        },
        {
            "id": "GAP-P01-02",
            "area": "截断清单不原生：report 只有 entries 计数与 truncated 布尔",
            "evidence": "context_packer.pack_ids 的 report 键=%s；无 truncated_ids/must_keep_positions 字段。" % (
                sorted((pack_in_temp(policy_order(perms[0][1]), fixture, budget_chars).get("report") or {}).keys())),
            "scratch_workaround": "wrapper 用 effective_ids - kept_ids 派生 truncated_ids（本 fixture relations=[]，候选顺序=effective ids 顺序）",
            "would_need_packer_change": True,
        },
        {
            "id": "GAP-P01-03",
            "area": "pack/report 无 digest；顺序不进任何既有摘要",
            "evidence": "context_packer.pack_ids 返回 schema=nf-context-pack/1，无 digest 字段；render 仅稳定排序 JSON。",
            "scratch_workaround": "wrapper 定义 nf-context 顺序敏感 digest（pack_digest / result_digest）",
            "would_need_packer_change": True,
        },
        {
            "id": "GAP-P01-04",
            "area": "validate_pack 只查 citations/spec_ref 非空，不查与源一致（被截后仍非空会通过）",
            "evidence": "NEG-03 注入后原生 validate_pack issues=%s，但仍被 scratch 逐项比对判 FAIL。" % neg3_eval["native_validate_pack_issues"],
            "scratch_workaround": "wrapper 的 payload_fidelity 与源 fixture 深比较 citations/spec_ref/summary，并核对 pack.citations 汇总",
            "would_need_packer_change": True,
        },
        {
            "id": "GAP-P01-05",
            "area": "无原生 WARN 通道；must_keep 塞不下时不会给出可见告警",
            "evidence": "AUX-WARN-01：budget=%d、2 条 must_keep 时 pack_ids 只保留 %s，原生 report 无 must_keep/dropped 字段。" % (
                WARN_BUDGET_CHARS, aux_kept),
            "scratch_workaround": "wrapper 合成 WARN 文本并列出 dropped_must_keep 与 truncated_ids",
            "would_need_packer_change": True,
        },
        {
            "id": "GAP-P01-06",
            "area": "适配层：fixture 的 kind/must_keep 字段名与 wiki page 的 type 字段不同；spec_ref 需派生",
            "evidence": "materialize_pages(): kind→type，spec_ref→{'id':'p01-pos/spec:<suffix>'}；未改 nf-wiki-pages/1 或 nf-context-pack/1 schema。",
            "scratch_workaround": "harness 内物化临时 wiki/pages.json",
            "would_need_packer_change": False,
        },
    ]

    overall = "PASS" if all(c["verdict"] == "PASS" for c in criteria) else "FAIL"

    result = {
        "schema": RESULT_SCHEMA,
        "timeline": TIMELINE,
        "scope": "scratch-only；不改 context_packer / protocol schema / verify.sh / gates / baseline / tests list；不 commit",
        "fixture": {
            "path": "ctx-pack-pos.json",
            "sha256": sha256_file(fixture_path),
            "schema": fixture.get("schema"),
            "task": fixture.get("task"),
            "task_slot": fixture.get("task_slot"),
            "role": role,
            "max_chars": budget_chars,
            "entry_count": len(entries),
            "must_keep_ids": must_ids,
            "entry_size_chars_by_id": size_by_id,
        },
        "implementation_under_test": {
            "path": "desktop/src/core/context_packer.py",
            "sha256": sha256_file(REPO / "desktop" / "src" / "core" / "context_packer.py"),
            "entrypoints": ["pack_ids", "validate_pack", "render"],
            "modified": False,
        },
        "scratch_policy": {
            "id": POLICY_ID,
            "rule": "must_keep 条目按到达顺序整体前置为生效 ids 的最前槽（外层/头槽），其余保持到达顺序；随后仍由现有 pack_ids 按原口径预算/截断/汇总 citations。",
            "warn_rule": "若 must_keep 未出现在 pack.entries → verdict=WARN 并列出 dropped_must_keep 与 truncated_ids（见 AUX-WARN-01）",
        },
        "digest_spec": {
            "schema": DIGEST_SCHEMA,
            "algorithm": "sha256(canonical JSON: sort_keys=True, separators=(',',':'), ensure_ascii=False, UTF-8)",
            "pack_digest": "sha256({schema, kind:'pack', pack})；pack.entries 为 list 保序，整个 pack 含 citations/report",
            "result_digest": "sha256({schema, kind:'result', requested_order:[生效 ids 顺序], pack})",
        },
        "permutations": perm_records,
        "baseline_summary": {
            "pass": baseline_pass,
            "fail": baseline_fail,
            "note": "基线=直接按输入顺序 pack_ids（不套 must_keep 策略）；只有 must_keep 恰在输入首位（must_keep_head）时才通过",
        },
        "negative_cases": negatives,
        "warn_branch_probe": warn_probe,
        "criteria": criteria,
        "gaps": gaps,
        "overall": overall,
    }
    return result


def print_summary(result: Dict[str, Any]) -> None:
    print("P-01 context position fixture — %s (%s)" % (result["overall"], result["schema"]))
    print("fixture: entries=%d role=%s max_chars=%d must_keep=%s" % (
        result["fixture"]["entry_count"], result["fixture"]["role"],
        result["fixture"]["max_chars"], result["fixture"]["must_keep_ids"]))
    for p in result["permutations"]:
        pol = p["policy"]
        base = p["native_without_policy"]
        print("- %-15s input_mk_idx=%d | policy out=%s mk=%s digest=%s verdict=%s | baseline out=%s verdict=%s" % (
            p["name"], p["must_keep_input_index"], pol["output_entry_ids"],
            pol["must_keep_positions"], pol["pack_digest"][:12], pol["verdict"],
            base["output_entry_ids"], base["verdict"]))
    print("negatives: " + "; ".join("%s=%s" % (n["id"], n["verdict"]) for n in result["negative_cases"]))
    print("warn probe: %s" % result["warn_branch_probe"]["verdict"])
    for c in result["criteria"]:
        print("%s %s :: %s" % (c["verdict"], c["id"], c["evidence"]))
    print("overall: %s" % result["overall"])


def main(argv: List[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="P-01 context position fixture (scratch-only)")
    ap.add_argument("--fixture", default=str(FIXTURE_DEFAULT))
    ap.add_argument("--out", default=None, help="默认写同目录 run-result.json")
    args = ap.parse_args(argv)
    fixture_path = Path(args.fixture).resolve()
    fixture = json.loads(fixture_path.read_text(encoding="utf-8"))
    result = run(fixture, fixture_path)
    out_path = Path(args.out).resolve() if args.out else RESULT_DEFAULT
    out_path.write_bytes((json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8"))
    print_summary(result)
    return 0 if result["overall"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
