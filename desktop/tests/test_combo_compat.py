"""V6-15 组合相容性报告 S1–S5：schema/digest、五类 findings 分级、交付覆盖、保存/重开/stale/ack、
V6-14 物化/建单硬软门与 provenance、三面同 digest、失败/并发/权限矩阵、性能与 14 道检验。

真实路径：报告消费 V6-14 工作台（真实 pack_combo.combine 证书）与源包元数据；不另写五条不变量。
"""
from __future__ import annotations

import copy
import hashlib
import json
import os
import shutil
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import jsonschema
import pytest
import yaml

REPO = Path(__file__).resolve().parents[2]
if str(REPO / "desktop" / "src") not in sys.path:
    sys.path.insert(0, str(REPO / "desktop" / "src"))

from core import combo_compat as cc  # noqa: E402
from core import combo_workbench as cw  # noqa: E402
from core import pack_combo as pc  # noqa: E402

SCHEMA_DIR = REPO / "app" / "schema"
FENCE = chr(96) * 3


def _schema(name: str):
    return jsonschema.Draft202012Validator(
        json.loads((SCHEMA_DIR / (name + ".schema.json")).read_text(encoding="utf-8")))


def _ok_schema(name: str, doc) -> None:
    _schema(name).validate(doc)


def _tree(root: Path) -> dict:
    out = {}
    if not root.exists():
        return out
    for p in sorted(root.rglob("*")):
        if p.is_file():
            out[p.relative_to(root).as_posix()] = hashlib.sha256(p.read_bytes()).hexdigest()
    return out


def _q(s: str) -> str:
    return json.dumps(s, ensure_ascii=False)


def _write_pack(root, name, mid, *, inputs=(), publish=(), subscribe=(), references=None,
                contract=True, license=None, license_conflicts_with=None, required_forms=None,
                slots=None, module_slots=None, module_license=None,
                outputs=None, missing_outputs=(), outputs_count_override=None,
                index_missing=False):
    """合成最小源包（protocol.yaml 与真实同形：protocol: 与 package: 顶层兄弟；模块 machine_contract 围栏）。"""
    d = Path(root, "community", name)
    (d / "modules").mkdir(parents=True, exist_ok=True)
    lines = [
        "protocol:",
        '  schema_version: "2"',
        "package:",
        "  id: " + name,  # pack_combo._parse_protocol 按行取 id（无引号）；quoted 会被当成 id 的一部分
        "  pipeline: P90",
        "  module_id_range:",
        "    - " + _q(mid),
        "  mount_layers:",
        "    P40 行为决策: {default: [" + _q(mid) + "], available: []}",
    ]
    if references:
        lines.append("  references:")
        for r in references:
            lines.append("    - source_package: %s" % _q(r["source_package"]))
            lines.append("      module_id: %s" % _q(r["module_id"]))
            lines.append('      source_schema_version: "2"')
            lines.append("      asset_readonly: true")
    if license is not None:
        lines.append("  license: " + _q(license))
    if license_conflicts_with:
        lines.append("  license_conflicts_with: " + json.dumps(list(license_conflicts_with), ensure_ascii=False))
    if required_forms:
        lines.append("  required_forms: " + json.dumps(list(required_forms), ensure_ascii=False))
    if slots:
        lines.append("  slots: " + json.dumps(list(slots), ensure_ascii=False))
    miss = list(missing_outputs or ())
    if outputs is not None or miss or outputs_count_override is not None or index_missing:
        cnt = outputs_count_override if outputs_count_override is not None else (len(outputs or []) + len(miss))
        lines.append("  outputs:")
        lines.append('    index: "outputs/INDEX.json"')
        lines.append("    count: %d" % cnt)
    (d / "protocol.yaml").write_text("\n".join(lines) + "\n", encoding="utf-8")
    if contract:
        mc = {"id": mid, "layer": "P40", "inputs": list(inputs), "outputs": ["x"],
              "events": {"publish": list(publish), "subscribe": list(subscribe)}}
        if module_slots is not None:
            mc["slots"] = module_slots
        if module_license is not None:
            mc["license"] = module_license
        stem = mid.split(":")[-1]
        body = FENCE + "yaml\n" + yaml.safe_dump({"machine_contract": mc}, allow_unicode=True,
                                                  sort_keys=False) + FENCE + "\n"
        (d / "modules" / (stem + "_x.md")).write_text(body, encoding="utf-8")
    if not index_missing and (outputs is not None or miss or outputs_count_override is not None):
        entries = []
        (d / "outputs").mkdir(parents=True, exist_ok=True)
        for form, rel, content in (outputs or []):
            p = d / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(content, encoding="utf-8")
            entries.append({"path": rel, "form": form, "tier": "T2", "role": "data"})
        for form, rel in miss:
            entries.append({"path": rel, "form": form, "tier": "T2", "role": "data"})
        (d / "outputs" / "INDEX.json").write_text(
            json.dumps({"schema": "nf-output-index/1", "package": name, "outputs": entries},
                       ensure_ascii=False, indent=2), encoding="utf-8")


def _finish_repo(repo: Path) -> Path:
    for rel in ("02_联动注册表.md", "verify.sh"):
        dst = repo / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(REPO / rel, dst)
    reg = repo / "desktop" / "src" / "core" / "registry.json"
    reg.parent.mkdir(parents=True, exist_ok=True)
    reg.write_text(json.dumps({"protocols": []}), encoding="utf-8")
    return repo


def _make_repo(base: Path, specs) -> Path:
    repo = base / "repo"
    repo.mkdir(parents=True, exist_ok=True)
    for spec in specs:
        kw = {k: v for k, v in spec.items() if k not in ("name", "mid")}
        _write_pack(repo, spec["name"], spec["mid"], **kw)
    return _finish_repo(repo)


def _new_wb(data: Path, repo: Path, sel, nonce="wb1", name="相容性测试"):
    return cw.new_workbench(data, repo, name, sel, at="2026-12-17T00:00:00Z", confirm=True, nonce=nonce)


def _codes(rep, severity=None):
    return [f for f in rep["findings"] if severity is None or f["severity"] == severity]


def _ack_all(data, repo, rid, *, at="2026-12-17T00:01:00Z", by="tester"):
    rep = cc.show_report(data, repo, rid)
    for f in rep["findings"]:
        if f["severity"] == "soft":
            rep = cc.ack_finding(data, repo, rid, f["id"], by=by, at=at, confirm=True)
    return rep


def _two_packs(base: Path, **extra_a):
    """合法两包（包甲 发布 ev_a，包乙 订阅 ev_a）；默认无 license -> 2 条 soft unknown。"""
    a = {"name": "包甲", "mid": "包甲:M01", "publish": ["ev_a"]}
    a.update(extra_a)
    return _make_repo(base, [a, {"name": "包乙", "mid": "包乙:M01", "subscribe": ["ev_a"]}])


# ------------------------------------------------------------------ S1/S2: 报告生成
def test_generate_report_schema_digest_summary_determinism_readonly(tmp_path):
    repo = _two_packs(tmp_path)
    data = tmp_path / "data"
    doc = _new_wb(data, repo, {"packs": ["包甲", "包乙"]})
    before = _tree(data)
    rep = cc.generate_report(data, repo, doc["id"])
    assert _tree(data) == before, "generate_report 只读：不写盘"
    _ok_schema("nf-combo-compat", rep)
    assert rep["schema"] == "nf-combo-compat/1"
    assert rep["id"] == "ccp_" + rep["report_digest"][:16]
    assert rep["report_digest"] == cc.report_digest_of(rep)
    assert len(rep["report_digest"]) == 64
    wb = rep["workbench_ref"]
    assert wb == {"workbench_id": doc["id"], "workbench_revision": 1,
                  "selection_digest": doc["selection_digest"], "combo_digest": doc["result"]["combo_digest"]}
    gf = rep["generated_from"]
    assert gf["certificate_digest"] == doc["result"]["combo_digest"]
    assert gf["engine_certificate_digest"] == doc["result"]["engine_certificate_digest"]
    assert gf["source_digests"] == sorted(gf["source_digests"]) and len(gf["source_digests"]) == 2
    assert all(len(x) == 64 for x in gf["source_digests"]) and len(gf["metadata_digest"]) == 64
    # 两条源包都无 license 声明 -> 2 条 soft unknown（不当作兼容）
    assert rep["summary"]["hard"] == 0 and rep["summary"]["soft"] == 2 and rep["summary"]["info"] == 0
    assert rep["summary"]["acked"] == 0 and rep["summary"]["soft_unacked"] == 2
    assert rep["summary"]["can_materialize"] is False and rep["summary"]["can_create_order"] is False
    assert rep["state"] == "warn" and rep["fresh"] is True
    for f in rep["findings"]:
        assert f["category"] == "license" and f["code"] == "NF-CC-130" and f["severity"] == "soft"
        assert f["path"].startswith("selection.packs[") and f["target"].startswith("license:")
        assert f["message"] and f["fix"] and f["evidence"] and all(e["digest"] for e in f["evidence"])
    assert "不构成法律意见" in rep["disclaimer"]
    # 同一输入 -> 同 digest/id（时间不进报告；generate 不接受 at）
    rep2 = cc.generate_report(data, repo, doc["id"])
    assert rep2["report_digest"] == rep["report_digest"] and rep2["id"] == rep["id"]
    # 篡改任一 finding 即复算不符
    bad = copy.deepcopy(rep)
    bad["findings"][0]["message"] += "!"
    assert cc.report_digest_of(bad) != bad["report_digest"]


def test_report_schema_rejects_bad_finding_and_empty_evidence(tmp_path):
    repo = _two_packs(tmp_path)
    data = tmp_path / "data"
    doc = _new_wb(data, repo, {"packs": ["包甲"]})
    rep = cc.generate_report(data, repo, doc["id"])
    for mutate in (lambda d: d["findings"][0].__setitem__("severity", "fatal"),
                   lambda d: d["findings"][0].__setitem__("fix", ""),
                   lambda d: d["findings"][0].__setitem__("evidence", []),
                   lambda d: d["findings"][0].__setitem__("category", "sync_conflict"),
                   lambda d: d.__setitem__("report_digest", "x")):
        bad = copy.deepcopy(rep)
        mutate(bad)
        assert list(_schema("nf-combo-compat").iter_errors(bad)), "非法报告必须被 schema 拒绝"


# ------------------------------------------------------------------ 同 id 冲突
def test_id_conflict_same_content_info_vs_different_content_hard(tmp_path):
    # 同 id 同内容（两份模块文档字节摘要相同）-> info、不阻断
    repo = _make_repo(tmp_path / "same", [
        {"name": "包同甲", "mid": "同名:M01"},
        {"name": "包同乙", "mid": "同名:M01"},
    ])
    data = tmp_path / "same" / "data"
    doc = _new_wb(data, repo, {"packs": ["包同甲", "包同乙"]})
    assert doc["result"]["legal"] is True, doc["result"]["gaps"]
    assert not any(g["kind"] == "module_source_conflict" for g in doc["result"]["gaps"]), \
        "同 id 同内容不得误报 module_source_conflict"
    rep = cc.generate_report(data, repo, doc["id"])
    infos = [f for f in rep["findings"] if f["code"] == "NF-CC-102"]
    assert len(infos) == 1 and infos[0]["severity"] == "info" and infos[0]["category"] == "id_conflict"
    assert infos[0]["target"] == "同名:M01"
    mev = [e for e in infos[0]["evidence"] if e["kind"] == "module"]
    assert {e["pack"] for e in mev} == {"包同甲", "包同乙"} and len({e["digest"] for e in mev}) == 1
    assert rep["summary"]["hard"] == 0 and rep["state"] == "warn"  # 只有 license soft，不是 blocked

    # 同 id 不同内容 -> hard，含双方来源/位置 + fix + gap
    repo2 = _make_repo(tmp_path / "diff", [
        {"name": "包异甲", "mid": "同名:M02"},
        {"name": "包异乙", "mid": "同名:M02", "publish": ["ev_x"]},
    ])
    data2 = tmp_path / "diff" / "data"
    doc2 = _new_wb(data2, repo2, {"packs": ["包异甲", "包异乙"]})
    gaps = doc2["result"]["gaps"]
    assert doc2["result"]["legal"] is False and any(g["kind"] == "module_source_conflict" for g in gaps)
    rep2 = cc.generate_report(data2, repo2, doc2["id"])
    hard = [f for f in rep2["findings"] if f["code"] == "NF-CC-101"]
    assert len(hard) == 1 and hard[0]["severity"] == "hard" and hard[0]["category"] == "id_conflict"
    h = hard[0]
    assert h["target"] == "同名:M02" and h["path"].startswith("selection.packs[")
    assert h["message"] and h["fix"] and "源包" in h["fix"]
    mev = [e for e in h["evidence"] if e["kind"] == "module"]
    assert {e["pack"] for e in mev} == {"包异甲", "包异乙"} and len({e["digest"] for e in mev}) == 2
    assert [g["kind"] for g in h["gaps"]] == ["module_source_conflict"]
    assert rep2["summary"]["hard"] >= 1 and rep2["state"] == "blocked"
    assert rep2["summary"]["can_materialize"] is False


# ------------------------------------------------------------------ 同槽冲突
@pytest.mark.parametrize("case,expect", [
    ("type", ("hard", "NF-CC-120", "类型")),
    ("required", ("hard", "NF-CC-120", "必填")),
    ("constraints", ("hard", "NF-CC-120", "约束")),
    ("same", ("info", "NF-CC-122", "")),
    ("unknown", ("soft", "NF-CC-121", "")),
])
def test_slot_conflicts_type_required_constraints_compatible_unknown(tmp_path, case, expect):
    base = {"id": "SLT-01", "type": "text", "required": True, "constraints": ["max_len:80"]}
    other = copy.deepcopy(base)
    if case == "type":
        other["type"] = "number"
    elif case == "required":
        other["required"] = False
    elif case == "constraints":
        other["constraints"] = ["max_len:120"]
    elif case == "unknown":
        other = {"id": "SLT-01", "type": "text"}
    repo = _make_repo(tmp_path, [
        {"name": "槽甲", "mid": "槽甲:M01", "module_slots": [base]},
        {"name": "槽乙", "mid": "槽乙:M01", "module_slots": [other]},
    ])
    data = tmp_path / "data"
    doc = _new_wb(data, repo, {"packs": ["槽甲", "槽乙"]})
    rep = cc.generate_report(data, repo, doc["id"])
    found = [f for f in rep["findings"] if f["category"] == "slot_conflict"]
    assert len(found) == 1, found
    f = found[0]
    assert f["severity"] == expect[0] and f["code"] == expect[1], f
    assert f["target"] == "slot:SLT-01" and f["path"].startswith(("selection.packs[", "result.union.modules["))
    assert f["fix"] and f["message"]
    if expect[2]:
        assert expect[2] in f["message"]
    mev = [e for e in f["evidence"] if e["kind"] == "module"]
    assert {e["pack"] for e in mev} == {"槽甲", "槽乙"}
    if case in ("type", "required", "constraints"):
        assert rep["summary"]["hard"] >= 1 and rep["state"] == "blocked"
    elif case == "unknown":
        assert rep["summary"]["hard"] == 0 and "unknown" in f["message"]
    else:
        assert rep["summary"]["hard"] == 0 and f["severity"] == "info"
    # 单个来源声明同名槽不算冲突
    single = cc.generate_report(data, repo, _new_wb(data, repo, {"packs": ["槽甲"]}, nonce="s1")["id"])
    assert not [x for x in single["findings"] if x["category"] == "slot_conflict"]


def test_pack_level_slots_and_missing_metadata_unknown(tmp_path):
    repo = _make_repo(tmp_path, [
        {"name": "包槽甲", "mid": "包槽甲:M01", "slots": [{"id": "TITLE", "type": "text", "required": True}]},
        {"name": "包槽乙", "mid": "包槽乙:M01", "slots": [{"id": "TITLE", "type": "text", "required": False}]},
    ])
    data = tmp_path / "data"
    doc = _new_wb(data, repo, {"packs": ["包槽甲", "包槽乙"]})
    rep = cc.generate_report(data, repo, doc["id"])
    hard = [f for f in rep["findings"] if f["category"] == "slot_conflict" and f["severity"] == "hard"]
    assert len(hard) == 1 and hard[0]["target"] == "slot:TITLE" and "必填" in hard[0]["message"]
    assert all(e["kind"] == "pack" for e in hard[0]["evidence"] if e["kind"] != "certificate")


# ------------------------------------------------------------------ 依赖/事件闭包：gap 全映射、去重合并
def _gaps_repo(base: Path) -> Path:
    return _make_repo(base, [
        {"name": "包甲", "mid": "包甲:M01", "inputs": ["缺的模块"], "publish": ["ev_used"]},
        {"name": "包乙", "mid": "包乙:M01", "subscribe": ["ev_never"]},
        {"name": "包丙", "mid": "包丙:M03", "contract": False},
        {"name": "包丁", "mid": "包丁:M01",
         "references": [{"source_package": "不存在源", "module_id": "不存在:M1"}]},
        {"name": "包戊", "mid": "共享:M01"},
        {"name": "包己", "mid": "共享:M01", "publish": ["ev_other"]},
    ])


def test_dependency_event_gaps_all_mapped_no_duplicate_count(tmp_path):
    repo = _gaps_repo(tmp_path)
    data = tmp_path / "data"
    sel = {"packs": ["包甲", "包乙", "包丙", "包丁", "包戊", "包己", "不存在的包"],
           "modules": ["M01", "不存在:M99"], "assets": ["不存在:KEY"]}
    doc = _new_wb(data, repo, sel)
    gaps = doc["result"]["gaps"]
    kinds = {g["kind"] for g in gaps}
    assert {"unknown_pack", "unknown_module", "module_ambiguous", "module_source_conflict",
            "module_missing_contract", "dependency_dangling", "event_unbridged",
            "event_unpublished", "reference_unresolved", "asset_unresolved"} <= kinds
    rep = cc.generate_report(data, repo, doc["id"])
    _ok_schema("nf-combo-compat", rep)
    findings = rep["findings"]
    # 1) 每条 finding 字段齐全、evidence 非空且 digest 合法
    for f in findings:
        assert f["id"] and f["category"] and f["severity"] in ("hard", "soft", "info")
        assert f["code"].startswith("NF-CC-") and f["message"] and f["fix"] and f["path"] and f["target"]
        assert f["evidence"] and all(len(e["digest"]) == 64 for e in f["evidence"])
    # 2) 与 V6-14 gaps 对账：每个 gap 都被某条 finding 的 gaps[] 覆盖；没有额外编造 gap
    fg = {(g["kind"], g["target"]) for f in findings for g in f.get("gaps", [])}
    wg = {(g["kind"], g["target"]) for g in gaps}
    assert fg == wg, (fg ^ wg)
    # 3) 同一事件的 event_unbridged + event_unpublished 合并为一条（不重复计数）
    ev_findings = [f for f in findings if any(g["kind"].startswith("event_") for g in f.get("gaps", []))]
    assert len(ev_findings) == 1
    assert {g["kind"] for g in ev_findings[0]["gaps"]} == {"event_unbridged", "event_unpublished"}
    assert ev_findings[0]["target"] == "ev_never" and ev_findings[0]["severity"] == "hard"
    mapped = [f for f in findings if f.get("gaps")]
    assert len(mapped) == len(gaps) - 1, "只有事件双报被合并，其余 gap 一条 finding；新增类别不带 gaps"
    assert len([f for f in findings if f["category"] == "license" and f["severity"] == "soft"]) == 6
    # 4) 全 hard（该组合 license unknown 也是 soft，但 hard 计数与映射一致）
    hard_codes = {f["code"] for f in findings if f["severity"] == "hard"}
    assert {"NF-CC-101", "NF-CC-103", "NF-CC-110", "NF-CC-111", "NF-CC-112", "NF-CC-113",
            "NF-CC-114", "NF-CC-116", "NF-CC-117"} <= hard_codes
    assert rep["state"] == "blocked" and rep["summary"]["hard"] == len([f for f in findings if f["severity"] == "hard"])
    # 5) 每类都有可定位 path（不是全部 result.gaps 兜底）
    for code in ("NF-CC-101", "NF-CC-103", "NF-CC-111", "NF-CC-112", "NF-CC-113", "NF-CC-114"):
        f = next(x for x in findings if x["code"] == code)
        assert f["path"] not in ("", "result.gaps"), (code, f["path"])


# ------------------------------------------------------------------ 许可
def _lic_repo(base: Path, lic_a, lic_b, **kw_b) -> Path:
    return _make_repo(base, [
        {"name": "许甲", "mid": "许甲:M01", "license": lic_a},
        {"name": "许乙", "mid": "许乙:M01", "license": lic_b, **kw_b},
    ])


def test_license_unknown_soft_explicit_conflict_hard_differ_info(tmp_path):
    # MIT vs Apache-2.0：声明不同但未命中显式不兼容 -> info，不是 hard，也不是 unknown
    repo = _lic_repo(tmp_path / "a", "MIT", "Apache-2.0")
    data = tmp_path / "a" / "data"
    doc = _new_wb(data, repo, {"packs": ["许甲", "许乙"]})
    rep = cc.generate_report(data, repo, doc["id"])
    assert not [f for f in rep["findings"] if f["category"] == "license" and f["severity"] in ("hard", "soft")]
    info = [f for f in rep["findings"] if f["code"] == "NF-CC-132"]
    assert len(info) == 1 and info[0]["severity"] == "info" and info[0]["category"] == "license"
    assert rep["summary"]["hard"] == 0 and rep["state"] == "ok"
    assert rep["summary"]["can_materialize"] is True
    assert "不构成法律意见" in rep["disclaimer"]
    # GPL-2.0-only vs Apache-2.0：显式不可调和 -> hard
    repo2 = _lic_repo(tmp_path / "b", "GPL-2.0-only", "Apache-2.0")
    data2 = tmp_path / "b" / "data"
    doc2 = _new_wb(data2, repo2, {"packs": ["许甲", "许乙"]})
    rep2 = cc.generate_report(data2, repo2, doc2["id"])
    hard = [f for f in rep2["findings"] if f["code"] == "NF-CC-131"]
    assert len(hard) == 1 and hard[0]["severity"] == "hard" and hard[0]["category"] == "license"
    assert hard[0]["target"].startswith("license:") and "非法律意见" in hard[0]["message"]
    assert hard[0]["fix"] and len([e for e in hard[0]["evidence"] if e["kind"] in ("source_pack", "protocol")]) == 4
    assert rep2["state"] == "blocked" and rep2["summary"]["can_materialize"] is False
    # 源包显式声明 license_conflicts_with -> hard
    repo3 = _lic_repo(tmp_path / "c", "MIT", "GPL-3.0-only", license_conflicts_with=["MIT"])
    data3 = tmp_path / "c" / "data"
    doc3 = _new_wb(data3, repo3, {"packs": ["许甲", "许乙"]})
    rep3 = cc.generate_report(data3, repo3, doc3["id"])
    assert [f for f in rep3["findings"] if f["code"] == "NF-CC-131"], rep3["findings"]
    # 缺 license -> soft unknown（不冒充兼容）；NOASSERTION 同样 unknown
    repo4 = _lic_repo(tmp_path / "d", "MIT", None)
    data4 = tmp_path / "d" / "data"
    doc4 = _new_wb(data4, repo4, {"packs": ["许甲", "许乙"]})
    rep4 = cc.generate_report(data4, repo4, doc4["id"])
    soft = [f for f in rep4["findings"] if f["code"] == "NF-CC-130"]
    assert len(soft) == 1 and soft[0]["severity"] == "soft" and soft[0]["target"] == "license:许乙"
    assert rep4["summary"]["hard"] == 0 and rep4["state"] == "warn"
    assert not [f for f in rep4["findings"] if f["code"] == "NF-CC-132"], "只有一方声明时没有差异可比"
    repo5 = _lic_repo(tmp_path / "e", "NOASSERTION", "MIT")
    data5 = tmp_path / "e" / "data"
    doc5 = _new_wb(data5, repo5, {"packs": ["许甲", "许乙"]})
    rep5 = cc.generate_report(data5, repo5, doc5["id"])
    soft5 = [f for f in rep5["findings"] if f["code"] == "NF-CC-130"]
    assert len(soft5) == 1 and soft5[0]["target"] == "license:许甲"


# ------------------------------------------------------------------ 交付形态覆盖
def _delivery_repo(base: Path) -> Path:
    return _make_repo(base, [
        {"name": "包甲", "mid": "包甲:M01", "license": "MIT", "outputs": [
            ("domain-report", "outputs/REPORT.json", '{"a": 1}'),
            ("csv", "outputs/CASES.csv", "a,b\n1,2\n")]},
        {"name": "包乙", "mid": "包乙:M01", "license": "MIT",
         "outputs": [("domain-report", "outputs/REPORT.json", '{"b": 2}')],
         "missing_outputs": [("mermaid", "outputs/X.mmd")]},
        {"name": "包丙", "mid": "包丙:M01", "license": "MIT", "required_forms": ["docx"]},
        {"name": "包丁", "mid": "包丁:M01", "license": "MIT", "outputs_count_override": 3, "index_missing": True},
    ])


def test_delivery_coverage_covered_partial_uncovered_and_unknown(tmp_path):
    repo = _delivery_repo(tmp_path)
    data = tmp_path / "data"
    doc = _new_wb(data, repo, {"packs": ["包甲", "包乙", "包丙", "包丁"]})
    rep = cc.generate_report(data, repo, doc["id"])
    _ok_schema("nf-combo-compat", rep)
    cov = {c["form"]: c for c in rep["delivery_coverage"]}
    assert cov["domain-report"]["status"] == "covered"
    assert cov["domain-report"]["sources"] == ["包乙", "包甲"] or cov["domain-report"]["sources"] == sorted(["包甲", "包乙"])
    assert cov["csv"]["status"] == "covered" and cov["csv"]["sources"] == ["包甲"]
    assert cov["mermaid"]["status"] == "uncovered" and cov["mermaid"]["sources"] == []
    assert cov["mermaid"]["gaps"] and "包乙" in cov["mermaid"]["gaps"][0]
    assert cov["docx"]["status"] == "uncovered" and cov["docx"]["required_by"] == ["包丙"]
    # covered 必须有在盘证据（digest 与真实输出文件字节一致）
    for c in cov.values():
        if c["status"] == "covered":
            assert c["sources"] and c["evidence"]
            for e in c["evidence"]:
                p = repo / e["path"]
                assert p.is_file() and hashlib.sha256(p.read_bytes()).hexdigest() == e["digest"]
        if c["status"] == "partial":
            assert c["sources"] and c["gaps"]
    # 无证据不能 covered：包丁 声明了 outputs（count=3）却无可读 INDEX -> 不产生任何 covered 形态
    assert not any("包丁" in c["sources"] for c in cov.values())
    soft = {f["code"]: f for f in rep["findings"] if f["category"] == "delivery"}
    assert set(soft) == {"NF-CC-140", "NF-CC-141", "NF-CC-142"}
    assert soft["NF-CC-140"]["target"] == "outputs/INDEX.json" and "包丁" in soft["NF-CC-140"]["message"]
    assert soft["NF-CC-141"]["target"] == "form:docx" and soft["NF-CC-141"]["severity"] == "soft"
    assert soft["NF-CC-142"]["target"].startswith("output:包乙:") and soft["NF-CC-142"]["target"].endswith("outputs/X.mmd")
    assert rep["summary"]["hard"] == 0 and rep["state"] == "warn"
    assert rep["summary"]["soft"] == len(_codes(rep, "soft"))


def test_delivery_partial_when_some_evidence_missing(tmp_path):
    repo = _make_repo(tmp_path, [
        {"name": "包甲", "mid": "包甲:M01", "license": "MIT",
         "outputs": [("mermaid", "outputs/A.mmd", "graph TD;A-->B;")]},
        {"name": "包乙", "mid": "包乙:M01", "license": "MIT",
         "missing_outputs": [("mermaid", "outputs/B.mmd")]},
    ])
    data = tmp_path / "data"
    doc = _new_wb(data, repo, {"packs": ["包甲", "包乙"]})
    rep = cc.generate_report(data, repo, doc["id"])
    cov = {c["form"]: c for c in rep["delivery_coverage"]}
    assert cov["mermaid"]["status"] == "partial"
    assert cov["mermaid"]["sources"] == ["包甲"] and cov["mermaid"]["gaps"]
    assert [f["code"] for f in rep["findings"]] == ["NF-CC-142"]


# ------------------------------------------------------------------ 保存/重开/过期/ack
def test_save_reopen_ack_stale_on_revision_source_and_tamper(tmp_path):
    repo = _two_packs(tmp_path)
    data = tmp_path / "data"
    doc = _new_wb(data, repo, {"packs": ["包甲", "包乙"]})
    # 生成不保存；保存需 --confirm
    gen = cc.generate_report(data, repo, doc["id"])
    with pytest.raises(cw.WorkbenchError) as ei:
        cc.save_report(data, repo, doc["id"], confirm=False)
    assert ei.value.code == "NF-CC-007" and ei.value.exit_code == 2
    assert not cc.report_dir(data).exists()
    saved = cc.save_report(data, repo, doc["id"], at="2026-12-17T00:01:00Z", actor="alice", confirm=True)
    _ok_schema("nf-combo-compat", saved)
    assert saved["id"] == gen["id"] and saved["report_digest"] == gen["report_digest"]
    assert saved["saved_at"] == "2026-12-17T00:01:00Z" and saved["saved_by"] == "alice"
    assert (cc.report_dir(data) / (saved["id"] + ".json")).is_file()
    # 重开一致
    shown = cc.show_report(data, repo, saved["id"])
    assert shown["report_digest"] == saved["report_digest"] and shown["fresh"] is True and shown["state"] == "warn"
    # ack 需 confirm；只接受 soft
    softs = _codes(shown, "soft")
    with pytest.raises(cw.WorkbenchError) as ei:
        cc.ack_finding(data, repo, saved["id"], softs[0]["id"], by="alice", confirm=False)
    assert ei.value.code == "NF-CC-007"
    with pytest.raises(cw.WorkbenchError) as ei:
        cc.ack_finding(data, repo, saved["id"], "F-999", by="alice", confirm=True)
    assert ei.value.code == "NF-CC-008"
    a1 = cc.ack_finding(data, repo, saved["id"], softs[0]["id"], by="alice", at="2026-12-17T00:02:00Z", confirm=True)
    assert a1["state"] == "warn" and a1["summary"]["acked"] == 1 and a1["summary"]["soft_unacked"] == 1
    assert a1["acks"] == [{"finding_id": softs[0]["id"], "report_digest": saved["report_digest"],
                           "at": "2026-12-17T00:02:00Z", "by": "alice"}]
    # ack 不改 report_digest；幂等（已有 ack 保留首个 who/when）
    assert a1["report_digest"] == saved["report_digest"] and a1["id"] == saved["id"]
    again = cc.ack_finding(data, repo, saved["id"], softs[0]["id"], by="mallory", at="2026-12-17T09:00:00Z", confirm=True)
    assert again["acks"] == a1["acks"] and again["report_digest"] == saved["report_digest"]
    a2 = cc.ack_finding(data, repo, saved["id"], softs[1]["id"], by="bob", at="2026-12-17T00:03:00Z", confirm=True)
    assert a2["state"] == "ok" and a2["summary"]["can_materialize"] is True and a2["summary"]["acked"] == 2
    assert cc.show_report(data, repo, saved["id"])["state"] == "ok"
    lst = cc.list_reports(data, repo)
    _ok_schema("nf-combo-compat-list", lst)
    assert lst["count"] == 1 and lst["reports"][0]["id"] == saved["id"] and lst["reports"][0]["fresh"] is True
    # 改名（新 revision，同 selection）→ 旧报告 stale（绑定 revision）
    d2 = cw.save_workbench(data, repo, doc["id"], 1, name="改名也让旧报告过期", confirm=True)
    assert d2["selection_digest"] == doc["selection_digest"] and d2["result"]["combo_digest"] == doc["result"]["combo_digest"]
    st = cc.show_report(data, repo, saved["id"])
    assert st["fresh"] is False and st["state"] == "stale" and st["stale_reason"] == "workbench_revision_changed"
    assert st["summary"]["can_materialize"] is False and st["summary"]["can_create_order"] is False
    assert st["report_digest"] == saved["report_digest"], "旧报告保留原 digest 供审计"
    with pytest.raises(cw.WorkbenchError) as ei:
        cc.ack_finding(data, repo, saved["id"], softs[0]["id"], by="alice", confirm=True)
    assert ei.value.code == "NF-CC-003"
    # 新 revision 重新保存/ack -> fresh
    s2 = cc.save_report(data, repo, doc["id"], at="2026-12-17T00:04:00Z", confirm=True)
    assert s2["id"] != saved["id"] and s2["workbench_ref"]["workbench_revision"] == 2
    acked2 = _ack_all(data, repo, s2["id"])
    assert acked2["state"] == "ok" and cc.show_report(data, repo, s2["id"])["fresh"] is True
    # 改选择（+包）→ r3：旧 r2 报告 stale
    d3 = cw.save_workbench(data, repo, doc["id"], 2, add={"packs": ["包甲"]}, confirm=True)
    assert d3["revision"] == 3
    assert cc.show_report(data, repo, s2["id"])["state"] == "stale"
    # 源包变（改模块文档）→ 工作台 stale -> 保存 fresh 报告被拒 NF-CC-010，ack 被拒 NF-CC-003
    s3 = cc.save_report(data, repo, doc["id"], confirm=True)
    _ack_all(data, repo, s3["id"])
    mod = repo / "community" / "包甲" / "modules" / "M01_x.md"
    mod.write_text(mod.read_text(encoding="utf-8").replace("publish:", "publish:\n  - ev_new_extra\n  - dummy:"), encoding="utf-8")
    with pytest.raises(cw.WorkbenchError) as ei:
        cc.save_report(data, repo, doc["id"], confirm=True)
    assert ei.value.code == "NF-CC-010"
    st3 = cc.show_report(data, repo, s3["id"])
    assert st3["fresh"] is False and st3["state"] == "stale"
    with pytest.raises(cw.WorkbenchError) as ei:
        cc.ack_finding(data, repo, s3["id"], _codes(st3, "soft")[0]["id"], confirm=True)
    assert ei.value.code == "NF-CC-003"
    # 篡改报告文件 -> NF-CC-001（digest 复算不符）；坏 acks 也拒
    path = cc.report_dir(data) / (s2["id"] + ".json")
    raw = json.loads(path.read_text(encoding="utf-8"))
    bad = copy.deepcopy(raw)
    bad["findings"][0]["message"] += " tampered"
    path.write_text(json.dumps(bad, ensure_ascii=False), encoding="utf-8")
    with pytest.raises(cw.WorkbenchError) as ei:
        cc.show_report(data, repo, s2["id"])
    assert ei.value.code == "NF-CC-001"
    # 手改 acks：不存在的 finding -> NF-CC-001
    bad2 = copy.deepcopy(raw)
    bad2["acks"] = [{"finding_id": "F-999", "report_digest": raw["report_digest"],
                     "at": "2026-12-17T00:00:00Z", "by": "mallory"}]
    path.write_text(json.dumps(bad2, ensure_ascii=False), encoding="utf-8")
    with pytest.raises(cw.WorkbenchError) as ei:
        cc.show_report(data, repo, s2["id"])
    assert ei.value.code == "NF-CC-001"
    # 旧 report_digest 的 ack 混入当前报告 -> NF-CC-001（ack 绑定摘要）
    bad3 = copy.deepcopy(raw)
    bad3["acks"] = [{"finding_id": _codes(raw, "soft")[0]["id"], "report_digest": "0" * 64,
                     "at": "2026-12-17T00:00:00Z", "by": "mallory"}]
    path.write_text(json.dumps(bad3, ensure_ascii=False), encoding="utf-8")
    with pytest.raises(cw.WorkbenchError) as ei:
        cc.show_report(data, repo, s2["id"])
    assert ei.value.code == "NF-CC-001"
    # 坏 id / 不存在
    with pytest.raises(cw.WorkbenchError) as ei:
        cc.show_report(data, repo, "../evil")
    assert ei.value.code == "NF-CC-009"
    with pytest.raises(cw.WorkbenchError) as ei:
        cc.show_report(data, repo, "ccp_" + "0" * 16)
    assert ei.value.code == "NF-CC-002"
    assert cc.list_reports(data, repo)["invalid"], "损坏报告在 list 的 invalid 中显式出现"


# ------------------------------------------------------------------ 门：hard / soft / 缺报告 / stale / provenance
def test_gate_hard_blocks_materialize_and_create_order_without_side_effects(tmp_path):
    repo = _make_repo(tmp_path / "lic", [
        {"name": "硬甲", "mid": "硬甲:M01", "license": "GPL-2.0-only"},
        {"name": "硬乙", "mid": "硬乙:M01", "license": "Apache-2.0"},
    ])
    data = tmp_path / "lic" / "data"
    doc = _new_wb(data, repo, {"packs": ["硬甲", "硬乙"]})
    assert doc["result"]["legal"] is True, "V6-14 结构合法；hard 来自 V6-15 许可声明冲突"
    snap_repo, snap_data = _tree(repo), _tree(data)
    # 无报告 -> NF-CC-006（不写盘/不建单）
    with pytest.raises(cw.WorkbenchError) as ei:
        cw.materialize_workbench(data, repo, doc["id"], package_name="组合包-硬", confirm=True)
    assert ei.value.code == "NF-CC-006" and _tree(repo) == snap_repo and _tree(data) == snap_data
    with pytest.raises(cw.WorkbenchError) as ei:
        cw.create_order(data, repo, doc["id"], order_id="po_hard-0001", confirm=True)
    assert ei.value.code == "NF-CC-006" and not (data / "orders").exists()
    # 保存报告（hard -> blocked）
    rep = cc.save_report(data, repo, doc["id"], confirm=True)
    assert rep["state"] == "blocked" and rep["summary"]["hard"] >= 1
    hard = [f for f in rep["findings"] if f["severity"] == "hard"]
    assert any(f["code"] == "NF-CC-131" and f["category"] == "license" for f in hard)
    snap_data = _tree(data)
    for fn in (lambda: cw.materialize_workbench(data, repo, doc["id"], package_name="组合包-硬", confirm=True,
                                               report_id=rep["id"]),
               lambda: cw.create_order(data, repo, doc["id"], order_id="po_hard-0001", confirm=True, report_id=rep["id"])):
        with pytest.raises(cw.WorkbenchError) as ei:
            fn()
        e = ei.value
        assert e.code == "NF-CC-004", e.code
        assert e.result["report_id"] == rep["id"] and e.result["report_digest"] == rep["report_digest"]
        hard_r = [f for f in e.result["findings"] if f["severity"] == "hard"]
        assert hard_r and all(f["fix"] and f["path"] and f["target"] for f in hard_r)
        assert any(f["code"] == "NF-CC-131" for f in hard_r)
        assert "findings" in e.result and "改选择" in (e.fix or "")
    assert _tree(repo) == snap_repo, "hard 被拒不得写盘（无半成品包/登记）"
    assert _tree(data) == snap_data, "hard 被拒不得改工作台 revision 或写订单"
    assert not (data / "orders").exists() and not (repo / "community" / "组合包-硬").exists()
    # hard 永不可 ack
    hard_id = next(f["id"] for f in hard)
    with pytest.raises(cw.WorkbenchError) as ei:
        cc.ack_finding(data, repo, rep["id"], hard_id, by="alice", confirm=True)
    assert ei.value.code == "NF-CC-008"
    # V6-14 结构非法的工作台 + 已保存 fresh 报告 -> 也走 NF-CC-004 带 report id/findings（而不是只有 NF-CWB-004）
    repo2 = _make_repo(tmp_path / "bad", [
        {"name": "坏甲", "mid": "同:M01", "inputs": ["不存在依赖"], "publish": ["ev_a"]},
        {"name": "坏乙", "mid": "同:M01", "subscribe": ["ev_a"]},
    ])
    data2 = tmp_path / "bad" / "data"
    d2 = _new_wb(data2, repo2, {"packs": ["坏甲", "坏乙"]}, nonce="badhard")
    assert d2["result"]["legal"] is False
    with pytest.raises(cw.WorkbenchError) as ei:
        cw.materialize_workbench(data2, repo2, d2["id"], package_name="组合包-坏", confirm=True)
    assert ei.value.code == "NF-CWB-004", "没有报告时保持 V6-14 NF-CWB-004（带 gaps/fix）"
    r2 = cc.save_report(data2, repo2, d2["id"], confirm=True)
    assert r2["state"] == "blocked" and any(f["code"] == "NF-CC-101" for f in r2["findings"])
    snap2 = _tree(repo2)
    with pytest.raises(cw.WorkbenchError) as ei:
        cw.materialize_workbench(data2, repo2, d2["id"], package_name="组合包-坏", confirm=True, report_id=r2["id"])
    assert ei.value.code == "NF-CC-004" and any(f["code"] == "NF-CC-101" for f in ei.value.result["findings"])
    assert ei.value.result["report_id"] == r2["id"] and _tree(repo2) == snap2
    assert not (repo2 / "community" / "组合包-坏").exists()
    with pytest.raises(cw.WorkbenchError) as ei:
        cw.create_order(data2, repo2, d2["id"], order_id="po_bad-0001", confirm=True, report_id=r2["id"])
    assert ei.value.code == "NF-CC-004" and not (data2 / "orders").exists()


def test_gate_soft_requires_explicit_ack_then_materialize_and_order_with_provenance(tmp_path):
    repo = _two_packs(tmp_path)
    data = tmp_path / "data"
    doc = _new_wb(data, repo, {"packs": ["包甲", "包乙"]}, nonce="soft1")
    snap_repo = _tree(repo)
    # 没有报告
    with pytest.raises(cw.WorkbenchError) as ei:
        cw.materialize_workbench(data, repo, doc["id"], package_name="组合包-软", confirm=True)
    assert ei.value.code == "NF-CC-006" and _tree(repo) == snap_repo
    rep = cc.save_report(data, repo, doc["id"], at="2026-12-17T00:01:00Z", confirm=True)
    assert rep["state"] == "warn" and rep["summary"]["soft_unacked"] == 2
    snap_data = _tree(data)
    with pytest.raises(cw.WorkbenchError) as ei:
        cw.materialize_workbench(data, repo, doc["id"], package_name="组合包-软", confirm=True)
    assert ei.value.code == "NF-CC-005"
    assert ei.value.result["report_id"] == rep["id"] and len(ei.value.result["findings"]) == 2
    assert all(f["severity"] == "soft" and f["fix"] for f in ei.value.result["findings"])
    assert "compat-ack" in ei.value.fix
    assert _tree(repo) == snap_repo and _tree(data) == snap_data, "soft 未 ack 被拒不得写盘/改 revision"
    with pytest.raises(cw.WorkbenchError) as ei:
        cw.create_order(data, repo, doc["id"], order_id="po_soft-0001", confirm=True)
    assert ei.value.code == "NF-CC-005" and not (data / "orders").exists()
    # ack 一条仍不够；两条都 ack 才过
    softs = _codes(rep, "soft")
    cc.ack_finding(data, repo, rep["id"], softs[0]["id"], by="alice", at="2026-12-17T00:02:00Z", confirm=True)
    with pytest.raises(cw.WorkbenchError) as ei:
        cw.materialize_workbench(data, repo, doc["id"], package_name="组合包-软", confirm=True)
    assert ei.value.code == "NF-CC-005" and len(ei.value.result["findings"]) == 1
    acked = cc.ack_finding(data, repo, rep["id"], softs[1]["id"], by="bob", at="2026-12-17T00:03:00Z", confirm=True)
    assert acked["state"] == "ok"
    # 物化成功：provenance 带 report_id/report_digest/acks；源包字节不变
    res = cw.materialize_workbench(data, repo, doc["id"], package_name="组合包-软",
                                   at="2026-12-17T00:04:00Z", confirm=True)
    assert res["dry_run"] is False and (repo / "community" / "组合包-软").is_dir()
    cp = res["compat"]
    assert cp["report_id"] == rep["id"] and cp["report_digest"] == rep["report_digest"]
    assert {a["finding_id"] for a in cp["acks"]} == {softs[0]["id"], softs[1]["id"]}
    assert all(a["by"] and a["at"] and a["report_digest"] == rep["report_digest"] for a in cp["acks"])
    assert res["materialized"]["compat"] == cp and res["materialized"]["compat"]["report_digest"] == rep["report_digest"]
    wb = res["workbench"]
    _ok_schema("nf-combo-workbench", wb)
    assert wb["revision"] == 2 and wb["materialized"]["compat"]["report_id"] == rep["id"]
    src_before = {k: v for k, v in _tree(repo).items() if k.startswith("community/包甲/") or k.startswith("community/包乙/")}
    assert src_before == {k: v for k, v in snap_repo.items() if k.startswith("community/包甲/") or k.startswith("community/包乙/")}
    # 物化后 r2：旧报告 stale；旧 report_id 显式传被 NF-CC-003 拒；自动找也因无 r2 报告 NF-CC-006
    with pytest.raises(cw.WorkbenchError) as ei:
        cw.create_order(data, repo, wb["id"], order_id="po_soft-0002", report_id=rep["id"], confirm=True)
    assert ei.value.code == "NF-CC-003" and not (data / "orders").exists()
    with pytest.raises(cw.WorkbenchError) as ei:
        cw.create_order(data, repo, wb["id"], order_id="po_soft-0002", confirm=True)
    assert ei.value.code == "NF-CC-006"
    # 为 r2 生成新报告并 ack -> create-order 成功，order.combo_workbench.compat / order_ref.compat 有来源
    rep2 = cc.save_report(data, repo, wb["id"], at="2026-12-17T00:05:00Z", confirm=True)
    assert rep2["workbench_ref"]["workbench_revision"] == 2 and rep2["id"] != rep["id"]
    _ack_all(data, repo, rep2["id"], at="2026-12-17T00:06:00Z")
    order = cw.create_order(data, repo, wb["id"], order_id="po_soft-0002", at="2026-12-17T00:07:00Z", confirm=True)
    assert order["order"]["state"] == "draft" and order["links"]["order"] == "nf://order/po_soft-0002@1"
    oc = order["combo_workbench"]["compat"]
    assert oc["report_digest"] == rep2["report_digest"] and oc["report_id"] == rep2["id"] and len(oc["acks"]) == 2
    assert order["order_ref"]["compat"] == oc
    _ok_schema("nf-production-order", order["order"])
    _ok_schema("nf-combo-workbench", order["workbench"])
    assert order["workbench"]["revision"] == 3 and order["workbench"]["state"] == "ordered"
    assert (data / "orders" / "po_soft-0002.json").is_file()


def test_fix_by_reselection_removes_dependency_finding_and_unblocks(tmp_path):
    repo = _make_repo(tmp_path, [
        {"name": "依赖甲", "mid": "依赖甲:M01", "inputs": ["完全不存在:M09"], "license": "MIT"},
        {"name": "好包", "mid": "好包:M01", "license": "MIT"},
    ])
    data = tmp_path / "data"
    doc = _new_wb(data, repo, {"packs": ["依赖甲"]})
    rep = cc.generate_report(data, repo, doc["id"])
    hard = [f for f in rep["findings"] if f["severity"] == "hard"]
    assert len(hard) == 1 and hard[0]["code"] == "NF-CC-113" and hard[0]["category"] == "dependency"
    assert hard[0]["path"] == "result.union.modules[0]" and hard[0]["target"] == "完全不存在:M09"
    assert hard[0]["evidence"] and hard[0]["fix"]
    assert "选入提供依赖" in hard[0]["fix"] or "去掉" in hard[0]["fix"]
    # 改选择前先存报告：hard 门拒绝物化（不写盘）
    saved = cc.save_report(data, repo, doc["id"], confirm=True)
    assert saved["state"] == "blocked"
    snap = _tree(repo)
    with pytest.raises(cw.WorkbenchError) as ei:
        cw.materialize_workbench(data, repo, doc["id"], package_name="组合包-依赖", confirm=True)
    assert ei.value.code == "NF-CC-004" and _tree(repo) == snap and not (repo / "community" / "组合包-依赖").exists()
    # 按 fix 改选择（换成不含悬空依赖的选择）→ 新 revision 的新报告里 finding 消失；不修改源包
    src_before = {k: v for k, v in _tree(repo).items()}
    d2 = cw.save_workbench(data, repo, doc["id"], 1, selection={"packs": ["好包"], "modules": [], "assets": []},
                           at="2026-12-17T00:01:00Z", confirm=True)
    assert d2["revision"] == 2 and d2["result"]["legal"] is True and d2["result"]["gaps"] == []
    rep2 = cc.generate_report(data, repo, doc["id"])
    assert not [f for f in rep2["findings"] if f["code"] == "NF-CC-113"]
    assert rep2["summary"]["hard"] == 0 and rep2["state"] == "ok"
    assert {k: v for k, v in _tree(repo).items()} == src_before, "修法只改选择，不改源包"
    # 旧报告（r1）仍 stale、不可作通过；新报告可过门并物化
    assert cc.show_report(data, repo, saved["id"])["state"] == "stale"
    with pytest.raises(cw.WorkbenchError) as ei:
        cw.materialize_workbench(data, repo, doc["id"], package_name="组合包-修复", confirm=True, report_id=saved["id"])
    assert ei.value.code == "NF-CC-003" and not (repo / "community" / "组合包-修复").exists()
    saved2 = cc.save_report(data, repo, doc["id"], confirm=True)
    assert saved2["state"] == "ok" and saved2["id"] != saved["id"]
    res = cw.materialize_workbench(data, repo, doc["id"], package_name="组合包-修复", confirm=True)
    assert res["dry_run"] is False and res["compat"]["report_digest"] == saved2["report_digest"]
    # 拼错包名 -> NF-CC-111；改成正确包名后 finding 消失
    d3 = cw.new_workbench(data, repo, "拼错包", {"packs": ["不存在的包名"]}, at="2026-12-17T00:02:00Z", confirm=True, nonce="typo")
    rep3 = cc.generate_report(data, repo, d3["id"])
    assert any(f["code"] == "NF-CC-111" and f["target"] == "不存在的包名" for f in rep3["findings"])
    cw.save_workbench(data, repo, d3["id"], 1, selection={"packs": ["好包"], "modules": [], "assets": []}, confirm=True)
    rep4 = cc.generate_report(data, repo, d3["id"])
    assert not [f for f in rep4["findings"] if f["code"] == "NF-CC-111"] and rep4["state"] == "ok"



# ------------------------------------------------------------------ 权限/并发/失败矩阵
def test_failure_matrix_bad_ids_empty_selection_lock_write_fail_oversize_bad_source(tmp_path, monkeypatch):
    repo = _two_packs(tmp_path)
    data = tmp_path / "data"
    doc = _new_wb(data, repo, {"packs": ["包甲", "包乙"]})
    # 空选择：可读错误，不产出 ok 报告、不放行
    empty = cw.new_workbench(data, repo, "空选择", {}, at="2026-12-17T00:00:00Z", confirm=True, nonce="empty")
    with pytest.raises(cw.WorkbenchError) as ei:
        cc.generate_report(data, repo, empty["id"])
    assert ei.value.code == "NF-CC-010" and "选择为空" in ei.value.message
    with pytest.raises(cw.WorkbenchError) as ei:
        cc.save_report(data, repo, empty["id"], confirm=True)
    assert ei.value.code == "NF-CC-010"
    # 不存在的 workbench / 坏 id -> 可读错误
    with pytest.raises(cw.WorkbenchError) as ei:
        cc.generate_report(data, repo, "cwb_" + "0" * 16)
    assert ei.value.code == "NF-CWB-003"
    with pytest.raises(cw.WorkbenchError) as ei:
        cc.generate_report(data, repo, "not-an-id")
    assert ei.value.code == "NF-CWB-011"
    # 报告 id 非法 / op 非法
    with pytest.raises(cw.WorkbenchError) as ei:
        cc.show_report(data, repo, "ccp_short")
    assert ei.value.code == "NF-CC-009"
    with pytest.raises(cw.WorkbenchError) as ei:
        cc.run_op("combo-workbench-compat-nope", {})
    assert ei.value.code == "NF-CC-009"
    with pytest.raises(cw.WorkbenchError) as ei:
        cc.run_op("combo-workbench-compat", ["not", "dict"])
    assert ei.value.code == "NF-CC-009"
    # 写锁被占用（并发 ack/save）-> NF-CC-011，释放后可写
    rep = cc.save_report(data, repo, doc["id"], confirm=True)
    soft = _codes(rep, "soft")[0]["id"]
    with cc._report_lock(data, rep["id"]):
        with pytest.raises(cw.WorkbenchError) as ei:
            cc.ack_finding(data, repo, rep["id"], soft, by="alice", confirm=True)
        assert ei.value.code == "NF-CC-011"
        with pytest.raises(cw.WorkbenchError) as ei:
            cc.save_report(data, repo, doc["id"], confirm=True)
        assert ei.value.code == "NF-CC-011"
    acked = cc.ack_finding(data, repo, rep["id"], soft, by="alice", confirm=True)
    assert acked["summary"]["acked"] == 1
    # 写盘失败 -> NF-CC-012；不留半截
    def boom(*a, **k):
        raise OSError("injected disk failure")
    monkeypatch.setattr(cw, "_atomic_write_text", boom)
    with pytest.raises(cw.WorkbenchError) as ei:
        cc.save_report(data, repo, doc["id"], confirm=True)
    assert ei.value.code == "NF-CC-012"
    with pytest.raises(cw.WorkbenchError) as ei:
        cc.ack_finding(data, repo, rep["id"], _codes(rep, "soft")[1]["id"], by="bob", confirm=True)
    assert ei.value.code == "NF-CC-012"
    monkeypatch.undo()
    # 读损坏/超大报告 -> NF-CC-001（list 进 invalid，不静默跳过）
    d = cc.report_dir(data)
    (d / ("ccp_" + "1" * 16 + ".json")).write_text("not json", encoding="utf-8")
    (d / ("ccp_" + "2" * 16 + ".json")).write_text(json.dumps({"schema": "nf-combo-compat/1"}), encoding="utf-8")
    lst = cc.list_reports(data, repo)
    assert len(lst["invalid"]) == 2 and all(x["error"]["code"] == "NF-CC-001" for x in lst["invalid"])
    monkeypatch.setattr(cc, "MAX_REPORT_BYTES", 10)
    with pytest.raises(cw.WorkbenchError) as ei:
        cc.show_report(data, repo, rep["id"])
    assert ei.value.code == "NF-CC-001" and "过大" in ei.value.message
    monkeypatch.undo()
    # 坏源元数据：坏 YAML protocol / 坏 INDEX JSON / 路径逃逸条目 -> 可读 finding，不崩、不越界读
    repo_bad = _make_repo(tmp_path / "bad", [
        {"name": "坏源甲", "mid": "坏源甲:M01"},
        {"name": "坏源乙", "mid": "坏源乙:M01", "outputs": [("csv", "outputs/A.csv", "a\n")]},
    ])
    data_bad = tmp_path / "bad" / "data"
    doc_bad = _new_wb(data_bad, repo_bad, {"packs": ["坏源甲", "坏源乙"]}, nonce="bad1")
    # 坏 YAML：给 protocol.yaml 追加无法解析的片段
    p = repo_bad / "community" / "坏源甲" / "protocol.yaml"
    p.write_text(p.read_text(encoding="utf-8") + "  license: [unterminated\n", encoding="utf-8")
    # 坏 INDEX：非法 JSON，但 protocol 声明 count>0
    (repo_bad / "community" / "坏源乙" / "outputs" / "INDEX.json").write_text("{not json", encoding="utf-8")
    # 路径逃逸：源码包目录外的文件存在也不得被当作 covered
    outside = repo_bad / "evil.txt"
    outside.write_text("secret", encoding="utf-8")
    rep_bad = cc.generate_report(data_bad, repo_bad, doc_bad["id"])
    _ok_schema("nf-combo-compat", rep_bad)
    assert not any(c["status"] == "covered" for c in rep_bad["delivery_coverage"])
    assert any(f["code"] == "NF-CC-130" and "坏源甲" in f["target"] for f in rep_bad["findings"])
    assert any(f["code"] == "NF-CC-140" and "坏源乙" in f["message"] for f in rep_bad["findings"])
    # 路径逃逸条目：单独在好包里写 INDEX 指向 ../../
    repo_esc = _make_repo(tmp_path / "esc", [{"name": "逃逸包", "mid": "逃逸包:M01", "license": "MIT"}])
    (repo_esc / "evil.txt").write_text("secret", encoding="utf-8")
    (repo_esc / "community" / "逃逸包" / "outputs").mkdir(parents=True, exist_ok=True)
    (repo_esc / "community" / "逃逸包" / "outputs" / "INDEX.json").write_text(json.dumps(
        {"schema": "nf-output-index/1", "outputs": [{"form": "evil", "path": "../../evil.txt"}]}), encoding="utf-8")
    data_esc = tmp_path / "esc" / "data"
    doc_esc = _new_wb(data_esc, repo_esc, {"packs": ["逃逸包"]}, nonce="esc1")
    rep_esc = cc.generate_report(data_esc, repo_esc, doc_esc["id"])
    cov_esc = {c["form"]: c for c in rep_esc["delivery_coverage"]}
    assert cov_esc["evil"]["status"] == "uncovered" and cov_esc["evil"]["sources"] == []
    assert any(f["code"] == "NF-CC-142" for f in rep_esc["findings"])


def test_concurrent_acks_do_not_lose_updates(tmp_path):
    repo = _two_packs(tmp_path)
    data = tmp_path / "data"
    doc = _new_wb(data, repo, {"packs": ["包甲", "包乙"]})
    rep = cc.save_report(data, repo, doc["id"], confirm=True)
    softs = [f["id"] for f in rep["findings"] if f["severity"] == "soft"]
    assert len(softs) == 2
    errors = []

    def one(fid):
        try:
            return cc.ack_finding(data, repo, rep["id"], fid, by="worker-" + fid, at="2026-12-17T00:02:00Z", confirm=True)
        except cw.WorkbenchError as exc:
            errors.append(exc.code)
            return None

    with ThreadPoolExecutor(max_workers=2) as ex:
        futs = [ex.submit(one, fid) for fid in softs]
        results = [f.result() for f in futs]
    # O_EXCL 写锁：撞锁的一方可被 NF-CC-011 拒（不丢更新）；落败者重试即可
    for fid in softs:
        shown = cc.show_report(data, repo, rep["id"])
        if fid not in {a["finding_id"] for a in shown["acks"]}:
            cc.ack_finding(data, repo, rep["id"], fid, by="retry-" + fid, at="2026-12-17T00:03:00Z", confirm=True)
    final = cc.show_report(data, repo, rep["id"])
    assert {a["finding_id"] for a in final["acks"]} == set(softs)
    assert final["summary"]["acked"] == 2 and final["state"] == "ok"
    assert final["report_digest"] == rep["report_digest"]
    assert all(code == "NF-CC-011" for code in errors), errors


# ------------------------------------------------------------------ 三面一致 + MCP/consent
def _run_nf_cli(*args):
    env = os.environ.copy()
    env["PYTHONUTF8"] = "1"
    proc = subprocess.run([sys.executable, "scripts/nf.py", *args], cwd=str(REPO), env=env,
                          capture_output=True, text=True, timeout=300, encoding="utf-8", errors="replace")
    out = (proc.stdout or "").strip()
    try:
        js = json.loads(out) if out else None
    except ValueError:
        js = None
    return proc.returncode, js, proc.stderr or ""


def test_three_surfaces_same_report_digest_and_mcp_readonly_consent(tmp_path, monkeypatch):
    repo = _two_packs(tmp_path)
    data = tmp_path / "data"
    doc = _new_wb(data, repo, {"packs": ["包甲", "包乙"]})
    py = cc.generate_report(data, repo, doc["id"])
    rc, cli, err = _run_nf_cli("combine", "workbench", "compat", doc["id"], "--repo", str(repo), "--root", str(data), "--json")
    assert cli is not None and cli["report_digest"] == py["report_digest"] and cli["summary"] == py["summary"], (rc, cli, err)
    assert rc == 1, "state=warn 时 compat 命令 exit 1（仍输出报告 JSON）"
    # MCP / registry / consent：同一 Python 核心
    sys.path.insert(0, str(REPO / "desktop" / "tests"))
    from core import mcp_ingress as ing
    from core import mcp_ops
    policy = {"require_consent_for_effects": True}
    gate = ing.Ingress(policy, side_effects=dict(mcp_ops.SIDE_EFFECTS))
    rt = mcp_ops.OpsRuntime({}, schema_check=None, ingress=gate)

    def call(name, args, meta=None):
        params = {"name": name, "arguments": args}
        if meta:
            params["_meta"] = meta
        return rt.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": params})

    got = call("combo-workbench-compat", {"root": str(data), "repo": str(repo), "workbench_id": doc["id"]})
    assert "result" in got, got
    mcp_rep = got["result"]["structuredContent"]
    assert mcp_rep["report_digest"] == py["report_digest"] and mcp_rep["summary"] == py["summary"]
    assert mcp_rep["state"] == py["state"] == "warn"
    # nf_op 只读面可调 compat 生成/show/list；写 op 不能经 nf_op 绕
    nop = call("nf_op", {"op": "combo-workbench-compat", "payload": {"root": str(data), "repo": str(repo),
                                                                    "workbench_id": doc["id"]}})
    assert nop["result"]["structuredContent"]["ok"] is True
    assert nop["result"]["structuredContent"]["result"]["report_digest"] == py["report_digest"]
    for write_op, payload in (("combo-workbench-compat-save", {"root": str(data), "workbench_id": doc["id"], "confirm": True}),
                              ("combo-workbench-compat-ack", {"root": str(data), "report_id": py["id"], "finding_id": "F-001", "confirm": True})):
        w = call("nf_op", {"op": write_op, "payload": payload})
        assert w["error"]["code"] == -32602 and "side_effect" in w["error"]["message"], w
    # 无 consent 的写被 ingress 拒；有 consent 无 grant -> NF-AUTH-001；有 grant -> 成功且同 digest
    save_args = {"root": str(data), "repo": str(repo), "workbench_id": doc["id"], "confirm": True,
                 "at": "2026-12-17T00:01:00Z"}
    denied = call("combo-workbench-compat-save", save_args)
    assert denied["error"]["code"] == -32602 and "consent" in denied["error"]["message"]
    monkeypatch.delenv("NF_CAPABILITY_GRANT", raising=False)
    nogrant = call("combo-workbench-compat-save", save_args, meta={"consent": True})
    assert nogrant["error"]["code"] == -32602 and "NF-AUTH-001" in nogrant["error"]["message"]
    assert not (data / "combos" / "compat_reports").exists()
    grant = tmp_path / "grant.json"
    grant.write_text(json.dumps({"schema": "nf-capability-grant/1", "session": "mcp-test",
                                 "actor": {"kind": "human", "id": "tester"},
                                 "granted": ["edit"], "denied": []}), encoding="utf-8")
    monkeypatch.setenv("NF_CAPABILITY_GRANT", str(grant))
    ok = call("combo-workbench-compat-save", save_args, meta={"consent": True})
    assert "result" in ok, ok
    saved = ok["result"]["structuredContent"]
    assert saved["report_digest"] == py["report_digest"] and saved["id"] == py["id"]
    cred = call("combo-workbench-compat-ack", {"root": str(data), "repo": str(repo), "report_id": saved["id"],
                                               "finding_id": _codes(saved, "soft")[0]["id"], "by": "mcp-user",
                                               "confirm": True, "at": "2026-12-17T00:01:05Z"}, meta={"consent": True})
    assert "result" in cred and cred["result"]["structuredContent"]["summary"]["acked"] == 1, cred
    slist = call("combo-workbench-compat-list", {"root": str(data), "repo": str(repo)})
    assert slist["result"]["structuredContent"]["count"] == 1
    sshow = call("combo-workbench-compat-show", {"root": str(data), "repo": str(repo), "report_id": saved["id"]})
    assert sshow["result"]["structuredContent"]["report_digest"] == saved["report_digest"]


# ------------------------------------------------------------------ 性能（50 findings / 1,000 元素）
def test_performance_budget_50_findings_1000_elements_warm(tmp_path):
    packs = []
    total_modules = 0
    for i in range(25):
        pname = "性能包%02d" % i
        mods = []
        for j in range(40):
            mid = "%s:M%02d" % (pname, j + 1)
            mods.append(mid)
            total_modules += 1
        packs.append((pname, mods))
    repo = tmp_path / "repo"
    repo.mkdir()
    for pname, mods in packs:
        d = repo / "community" / pname
        (d / "modules").mkdir(parents=True, exist_ok=True)
        lines = ["protocol:", '  schema_version: "2"', "package:", "  id: " + pname, "  pipeline: P90",
                 "  module_id_range:"]
        for mid in mods:
            lines.append("    - " + _q(mid))
        lines.append("  mount_layers:")
        lines.append("    P40 行为决策: {default: [" + ", ".join(_q(m) for m in mods[:1]) + "], available: []}")
        lines.append("  required_forms: " + json.dumps(["form-%02d" % int(pname[-2:])], ensure_ascii=False))
        (d / "protocol.yaml").write_text("\n".join(lines) + "\n", encoding="utf-8")
        for k, mid in enumerate(mods):
            mc = {"id": mid, "layer": "P40", "inputs": [], "outputs": ["x"],
                  "events": {"publish": [], "subscribe": []}}
            body = FENCE + "yaml\n" + yaml.safe_dump({"machine_contract": mc}, allow_unicode=True, sort_keys=False) + FENCE + "\n"
            (d / "modules" / ("M%02d_x.md" % (k + 1))).write_text(body, encoding="utf-8")
    _finish_repo(repo)
    assert total_modules == 1000
    data = tmp_path / "data"
    sel = {"packs": [p[0] for p in packs]}
    doc = cw.new_workbench(data, repo, "性能组合", sel, at="2026-12-17T00:00:00Z", confirm=True, nonce="perf")
    assert doc["result"]["legal"] is True and len(doc["result"]["union"]["modules"]) == 1000
    rep = cc.generate_report(data, repo, doc["id"])
    assert len(rep["findings"]) == 50, (len(rep["findings"]), rep["summary"])
    assert rep["summary"]["hard"] == 0 and rep["summary"]["soft"] == 50
    # warm 后 p95：报告生成 ≤ 300ms
    times = []
    for _ in range(10):
        t0 = time.perf_counter()
        r = cc.generate_report(data, repo, doc["id"])
        times.append((time.perf_counter() - t0) * 1000)
        assert r["report_digest"] == rep["report_digest"]
    gen_p95 = sorted(times)[int(0.95 * len(times)) - 1]
    # 保存 / 重开 ≤ 100ms
    save_times = []
    for _ in range(5):
        t0 = time.perf_counter()
        s = cc.save_report(data, repo, doc["id"], confirm=True)
        save_times.append((time.perf_counter() - t0) * 1000)
    save_p95 = sorted(save_times)[int(0.95 * len(save_times)) - 1]
    show_times = []
    for _ in range(5):
        t0 = time.perf_counter()
        s2 = cc.show_report(data, repo, s["id"])
        show_times.append((time.perf_counter() - t0) * 1000)
        assert s2["fresh"] is True
    show_p95 = sorted(show_times)[int(0.95 * len(show_times)) - 1]
    # summary 复算 < 20ms
    t0 = time.perf_counter()
    for _ in range(50):
        cc._summarize(rep["findings"], [], rep["report_digest"])
    sum_ms = (time.perf_counter() - t0) * 1000 / 50
    print("COMPAT_PERF gen_p95_ms=%.2f save_p95_ms=%.2f show_p95_ms=%.2f summary_ms=%.3f findings=%d modules=%d"
          % (gen_p95, save_p95, show_p95, sum_ms, len(rep["findings"]), total_modules))
    assert sum_ms < 20
    assert gen_p95 <= 300, gen_p95
    assert save_p95 <= 100, save_p95
    assert show_p95 <= 100, show_p95
