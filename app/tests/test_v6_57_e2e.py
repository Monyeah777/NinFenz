"""V6-57 三面一致性矩阵 e2e（14 道）。

1 schema/valid+invalid fixtures/365 schema 计数不变/--check；2 五面全 op 行与 registry 对账；
3 present 必有 evidence 且 source 存在；4 missing/NA 必有 reason、无裸缺位；5 生成来自真源非手抄；
6 确定性/digest 可复算；7 新 op 自动进矩阵、移除即消失；8 篡改/过期 verify 失败；
9 CLI show/verify/coverage（--json + 人读 + 篡改失败）；10/11 CLI vs core 同 op result digest 相同；
12 缺位原因来自真实面清单/source；13 summary/coverage 计数一致；14 docs/生成器 check/56 基线保留。
"""
from __future__ import annotations

import copy
import hashlib
import json
import subprocess
import sys
from pathlib import Path

import jsonschema

from conftest import REPO, run_cli_inprocess as run_cli, run_core_raw

SCRIPTS = str(REPO / "scripts")
if SCRIPTS not in sys.path:
    sys.path.insert(0, SCRIPTS)
import nf_surface_matrix as sm  # noqa: E402

FIX = REPO / "app" / "fixtures" / "surface-matrix"
MATRIX = REPO / "app" / "capability-consistency-matrix.json"


def _load_matrix() -> dict:
    return json.loads(MATRIX.read_text(encoding="utf-8"))


def _registry() -> dict:
    return json.loads((REPO / "app" / "capability-registry.json").read_text(encoding="utf-8"))


def _dg(obj) -> str:
    return hashlib.sha256(json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")).hexdigest()


def _redigest(doc: dict) -> dict:
    body = {k: v for k, v in doc.items() if k != "digest"}
    doc["digest"] = sm.sha256_hex(body)
    return doc


# ---------------------------------------------------------------- 1
def test_01_schema_fixtures_and_generator_check():
    doc = _load_matrix()
    schema = sm.schema_document()
    assert json.loads((FIX / "schema.json").read_text(encoding="utf-8")) == schema
    jsonschema.Draft202012Validator.check_schema(schema)
    jsonschema.Draft202012Validator(schema).validate(doc)
    assert sm.validate_doc(doc) == []
    valid = json.loads((FIX / "valid" / "tiny-matrix.json").read_text(encoding="utf-8"))
    jsonschema.Draft202012Validator(schema).validate(valid)
    assert sm.validate_doc(valid) == []
    invalids = sorted((FIX / "invalid").glob("*.json"))
    assert len(invalids) >= 6, [p.name for p in invalids]
    for p in invalids:
        bad = json.loads(p.read_text(encoding="utf-8"))
        schema_errs = list(jsonschema.Draft202012Validator(schema).iter_errors(bad))
        sem_errs = sm.validate_doc(bad)
        assert schema_errs or sem_errs, "反样例未失败：%s" % p.name
    # 不新增 app/schema/*.schema.json：既有 14 处硬编码 365 与 V6-56 基线保持不动
    assert len(list((REPO / "app" / "schema").glob("*.schema.json"))) == 383
    p = subprocess.run([sys.executable, "-X", "utf8", str(REPO / "scripts" / "nf_surface_matrix.py"), "--check"],
                       cwd=str(REPO), capture_output=True, text=True, encoding="utf-8")
    assert p.returncode == 0, p.stdout + p.stderr


# ---------------------------------------------------------------- 2
def test_02_five_surfaces_every_op_matches_registry():
    doc = _load_matrix()
    reg = _registry()
    assert [s["id"] for s in doc["surfaces"]] == list(sm.SURFACE_IDS) == ["studio", "cli", "mcp", "tui", "android"]
    for s in doc["surfaces"]:
        assert s["name"] and s["semantics"]
    assert doc["schema"] == "nf-surface-consistency-matrix/1"
    assert doc["registry_digest"] == reg["registry_digest"] and doc["registry_version"] == reg["version"]
    assert len(doc["ops"]) == len(reg["entries"]) == 884
    names = [r["op"] for r in doc["ops"]]
    assert len(names) == len(set(names)) and names == sorted(names)
    assert set(names) == {e["name"] for e in reg["entries"]}
    by = {e["name"]: e for e in reg["entries"]}
    for row in doc["ops"]:
        e = by[row["op"]]
        assert set(row["surfaces"]) == set(sm.SURFACE_IDS)
        assert row["kind"] == ("read" if e["annotations"]["readOnlyHint"] else "write"), row["op"]
        assert row["side_effect"] == e["side_effect"]
        assert row["deprecated"] == (e["status"] == "deprecated" or bool(e["deprecated"]))
        assert row["replaced_by"] == e["replaced_by"]


# ---------------------------------------------------------------- 3
def test_03_present_cells_have_real_evidence():
    doc = _load_matrix()
    n = 0
    for row in doc["ops"]:
        for sid, cell in row["surfaces"].items():
            if cell["status"] != "present":
                continue
            n += 1
            ev = cell["evidence"]
            assert ev.get("source") and ev.get("ref"), (row["op"], sid)
            assert (REPO / ev["source"]).is_file(), (row["op"], sid, ev["source"])
            if sid == "tui":
                assert ev.get("mode") == "inspect", row["op"]
            else:
                assert ev.get("mode") == "executable", (row["op"], sid)
    assert n == doc["summary"]["status_totals"]["present"] > 0


# ---------------------------------------------------------------- 4
def test_04_no_bare_missing_or_not_applicable():
    doc = _load_matrix()
    codes = set()
    for row in doc["ops"]:
        for sid, cell in row["surfaces"].items():
            if cell["status"] == "present":
                continue
            assert cell["status"] in ("missing", "not_applicable")
            reason = cell["reason"]
            assert reason.get("code") and reason.get("message"), (row["op"], sid)
            assert "evidence" not in cell, (row["op"], sid)
            assert row["op"] in reason["message"], (row["op"], sid, reason)
            codes.add(reason["code"])
    assert codes == {"studio_not_wired", "android_not_in_daily_registry", "op_deprecated_replaced"}
    s = doc["summary"]
    assert s["status_totals"]["missing"] > 0 and s["status_totals"]["not_applicable"] > 0
    assert s["status_totals"]["missing"] + s["status_totals"]["not_applicable"] == 1320
    assert s["reason_codes"]["studio_not_wired"] == 452
    assert s["reason_codes"]["android_not_in_daily_registry"] == 867
    assert s["reason_codes"]["op_deprecated_replaced"] == 1


# ---------------------------------------------------------------- 5
def test_05_generated_from_real_sources_not_hand_list():
    doc = _load_matrix()
    reg = _registry()
    src = (REPO / "scripts" / "nf_surface_matrix.py").read_text(encoding="utf-8")
    for op in ("action-kinds", "assemble-run", "draft-create", "human-confirm", "sync-status"):
        assert op not in src, "生成器不得手抄 op 名单：%s" % op
    inv = sm.collect_inventories(REPO, reg["registry_digest"])
    assert len(inv["studio"]) == 432 and len(inv["cli"]) == 884 and len(inv["mcp"]) == 884
    assert len(inv["tui"]) == 884 and len(inv["android"]) == 16
    cli_routes = [ev.get("route") for ev in inv["cli"].values()]
    assert cli_routes.count("python") == 287 and cli_routes.count("rust") == 597
    assert inv["cli"]["combo-workbench-catalog"]["route"] == "python"
    assert inv["cli"]["combo-workbench-catalog"]["dispatch_source"] == "desktop/src/core/py_ops.py"
    assert inv["cli"]["action-kinds"]["route"] == "rust"
    assert all(ev.get("command", "").startswith("python -m nf_app dev run --op ") for ev in inv["cli"].values())
    first2 = reg["entries"][:2]
    sub = sm.build_matrix(first2, inv, reg["version"], reg["registry_digest"])
    assert [r["op"] for r in sub["ops"]] == sorted(e["name"] for e in first2)
    assert len(sub["ops"]) == 2
    assert sm.build_from_root(REPO) == doc


# ---------------------------------------------------------------- 6
def test_06_deterministic_digest_reproducible():
    doc = _load_matrix()
    a = sm.build_from_root(REPO)
    b = sm.build_from_root(REPO)
    assert sm.dump_text(a) == sm.dump_text(b)
    assert sm.dump_text(a) == MATRIX.read_text(encoding="utf-8")
    assert a == doc
    body = {k: v for k, v in doc.items() if k != "digest"}
    assert sm.sha256_hex(body) == doc["digest"] == _dg(body)
    assert len(doc["digest"]) == 64
    assert "generated_at" not in doc and "D:\\" not in MATRIX.read_text(encoding="utf-8")


# ---------------------------------------------------------------- 7
def test_07_new_op_auto_row_and_removed_op_gone():
    doc = _load_matrix()
    reg = _registry()
    by = {e["name"]: e for e in reg["entries"]}
    fake = copy.deepcopy(by["action-kinds"])
    fake["name"] = "zz-v657-fake-auto-op"
    fake["title"] = "fake op (V6-57 auto row probe)"
    fake["examples"] = []
    fake["input_schema"] = {"type": "object", "properties": {}, "additionalProperties": False}
    fake["output_schema"] = {"type": "object"}
    grown = sm.build_from_root(REPO, entries=reg["entries"] + [fake])
    assert len(grown["ops"]) == len(doc["ops"]) + 1
    rows = [r for r in grown["ops"] if r["op"] == fake["name"]]
    assert len(rows) == 1, "新 op 必须自动进矩阵（无需手工改表）"
    row = rows[0]
    for sid in sm.SURFACE_IDS:
        cell = row["surfaces"][sid]
        assert cell["status"] == "missing", (sid, cell)
        assert cell["reason"]["code"] in {v[0] for v in sm.MISSING.values()}
        assert fake["name"] in cell["reason"]["message"]
    assert sm.validate_doc(grown) == []
    assert sm.sha256_hex({k: v for k, v in grown.items() if k != "digest"}) == grown["digest"]
    assert grown["summary"]["ops_total"] == doc["summary"]["ops_total"] + 1
    assert grown["digest"] != doc["digest"]
    shrunk = sm.build_from_root(REPO, entries=[e for e in reg["entries"] if e["name"] != "action-kinds"])
    assert len(shrunk["ops"]) == len(doc["ops"]) - 1
    assert "action-kinds" not in {r["op"] for r in shrunk["ops"]}


# ---------------------------------------------------------------- 8
def test_08_tamper_and_stale_verify_fail(tmp_path: Path):
    doc = _load_matrix()
    reg = _registry()
    bad = copy.deepcopy(doc)
    row = next(r for r in bad["ops"] if r["surfaces"]["cli"]["status"] == "present")
    row["surfaces"]["cli"]["evidence"]["source"] = "app/not-real.json"
    p = tmp_path / "tampered.json"
    p.write_text(json.dumps(bad, ensure_ascii=False), encoding="utf-8")
    assert sm.verify_file(p, root=REPO), "改 evidence 必须 verify 失败"
    assert sm.verify_doc(bad, root=REPO)
    bad2 = _redigest(copy.deepcopy(bad))  # 篡改者同步重算 digest 也不能过
    assert sm.validate_doc(bad2) == []
    issues = sm.verify_doc(bad2, root=REPO)
    assert issues and any("不一致" in i for i in issues), issues
    fake = copy.deepcopy(reg["entries"][0])
    fake["name"] = "zz-v657-stale-op"
    stale = sm.verify_doc(doc, root=REPO, entries=reg["entries"] + [fake])
    assert any("缺少新 op 行" in i and fake["name"] in i for i in stale), stale
    gone = sm.verify_doc(doc, root=REPO, entries=[e for e in reg["entries"] if e["name"] != "action-kinds"])
    assert any("多出未知 op 行" in i and "action-kinds" in i for i in gone), gone
    bare = copy.deepcopy(doc)
    bare["ops"][0]["surfaces"]["studio"] = {"status": "missing"}
    assert sm.validate_doc(bare)


# ---------------------------------------------------------------- 9
def test_09_cli_show_verify_coverage_readonly(tmp_path: Path):
    doc = _load_matrix()
    env = run_cli("surface-matrix", "show", "--json").envelope()
    assert env["ok"] and env["result"] == doc
    row = next(r for r in doc["ops"] if r["op"] == "action-kinds")
    one = run_cli("surface-matrix", "show", "--op", "action-kinds", "--json").envelope()
    assert one["ok"] and one["result"] == row
    human = run_cli("surface-matrix", "show").stdout
    assert "nf-surface-consistency-matrix/1" in human and "matrix digest" in human and "present=432" in human
    rv = run_cli("surface-matrix", "verify", "--json").envelope()
    assert rv["ok"] and rv["result"]["ok"] is True and rv["result"]["issues"] == []
    assert rv["result"]["matrix_digest"] == doc["digest"] and rv["result"]["ops_total"] == 884
    assert "verify OK" in run_cli("surface-matrix", "verify").stdout
    cv = run_cli("surface-matrix", "coverage", "--json").envelope()
    assert cv["ok"] and cv["result"] == sm.coverage_of(doc)
    cov_human = run_cli("surface-matrix", "coverage").stdout
    assert "studio" in cov_human and "android" in cov_human and "inspect" in cov_human
    bad = copy.deepcopy(doc)
    bad["ops"][0]["title"] = "tampered"
    tp = tmp_path / "bad.json"
    tp.write_text(json.dumps(bad, ensure_ascii=False), encoding="utf-8")
    failed = run_cli("surface-matrix", "verify", "--file", str(tp), "--json")
    assert failed.returncode != 0
    fenv = failed.envelope()
    assert fenv["ok"] is False and fenv["error"]["code"] == "NF-E-005"
    assert "surface matrix verify 失败" in fenv["error"]["message"]
    unk = run_cli("surface-matrix", "show", "--op", "no-such-op", "--json")
    assert unk.returncode != 0 and unk.envelope()["error"]["code"] == "NF-E-003"
    # 只读命令不改矩阵
    assert MATRIX.read_text(encoding="utf-8") == sm.dump_text(doc)


# ---------------------------------------------------------------- 10
def _parity(core: Path, op: str, req: dict) -> str:
    args = ("dev", "run", "--op", op, "--input", json.dumps(req, ensure_ascii=False), "--json")
    first = run_cli(*args).envelope()
    assert first["ok"] and first["exit"] == 0 and first["error"] is None, (op, first)
    code, out, err = run_core_raw(core, op, req)
    env = json.loads(out.decode("utf-8"))
    assert code == 0 and env["exit"] == 0 and env["ok"] is True, (op, code, err[:300])
    assert first["result"] == env["result"], "CLI 与 core 同 op 结果对象必须相同"
    digest = _dg(env["result"])
    second = run_cli(*args).envelope()["result"]
    assert _dg(second) == digest, "重复调用 digest 必须稳定"
    assert len(digest) == 64 and env["result"] != {}
    return digest


def test_10_same_op_cli_vs_core_digest_action_kinds(core: Path):
    d = _parity(core, "action-kinds", {})
    doc = _load_matrix()
    row = next(r for r in doc["ops"] if r["op"] == "action-kinds")
    assert row["surfaces"]["cli"]["status"] == "present"
    assert row["surfaces"]["cli"]["evidence"]["command"] == "python -m nf_app dev run --op action-kinds"
    assert row["surfaces"]["cli"]["evidence"]["route"] == "rust"
    assert row["surfaces"]["mcp"]["status"] == "present" and row["surfaces"]["tui"]["status"] == "present"
    mcp = json.loads((REPO / "app" / "mcp-capability-tools.json").read_text(encoding="utf-8"))
    assert any(t["name"] == "action-kinds" and t["registry_digest"] == doc["registry_digest"] for t in mcp["tools"])
    assert d


# ---------------------------------------------------------------- 11
def test_11_same_op_cli_vs_core_digest_capability_list_and_mcp_static(core: Path):
    d = _parity(core, "capability-list", {})
    d2 = _parity(core, "action-kinds", {})
    assert d != d2
    reg = _registry()
    by = {e["name"]: e for e in reg["entries"]}
    mcp = json.loads((REPO / "app" / "mcp-capability-tools.json").read_text(encoding="utf-8"))
    tool = next(t for t in mcp["tools"] if t["name"] == "capability-list")
    assert tool["registry_digest"] == reg["registry_digest"] == mcp["registry_digest"]
    assert tool["inputSchema"] == by["capability-list"]["input_schema"]
    assert tool["annotations"] == by["capability-list"]["annotations"]
    # MCP 面是导出的工具清单 + mcp_ops 读取路径的静态证据；本轮不声称 live MCP 实跑
    src = (REPO / "desktop" / "src" / "core" / "mcp_ops.py").read_text(encoding="utf-8")
    assert "mcp-capability-tools.json" in src and "_capability_tools" in src


# ---------------------------------------------------------------- 12
def test_12_missing_reason_source_grounded_and_deprecated_na():
    doc = _load_matrix()
    reg = _registry()
    inv = sm.collect_inventories(REPO, reg["registry_digest"])
    row = next(r for r in doc["ops"] if r["surfaces"]["studio"]["status"] == "missing"
               and r["surfaces"]["android"]["status"] == "missing")
    op = row["op"]
    assert op not in inv["studio"] and op not in inv["android"]
    assert row["surfaces"]["studio"]["reason"]["code"] == "studio_not_wired"
    assert row["surfaces"]["android"]["reason"]["code"] == "android_not_in_daily_registry"
    dep = next(r for r in doc["ops"] if r["op"] == "iade-workbench-graph")
    assert dep["deprecated"] is True and dep["replaced_by"] == "workbench-graph"
    # studio now detects CoreOps constant wiring; deprecated op is still actually referenced there.
    dep_studio = dep["surfaces"]["studio"]
    assert dep_studio["status"] == "present" and "CoreOps." in dep_studio["evidence"]["ref"]
    cell = dep["surfaces"]["android"]
    assert cell["status"] == "not_applicable" and cell["reason"]["code"] == "op_deprecated_replaced"
    assert "workbench-graph" in cell["reason"]["message"]
    srow = next(r for r in doc["ops"] if r["surfaces"]["studio"]["status"] == "present")
    sev = srow["surfaces"]["studio"]["evidence"]
    stext = (REPO / sev["source"]).read_text(encoding="utf-8", errors="replace")
    needle = ".Call(" + chr(34) + srow["op"] + chr(34)
    assert needle in stext or needle in stext.replace(" ", "") or sev["ref"].startswith("CoreOps.")
    arow = next(r for r in doc["ops"] if r["surfaces"]["android"]["status"] == "present")
    aev = arow["surfaces"]["android"]["evidence"]
    atext = (REPO / aev["source"]).read_text(encoding="utf-8")
    assert arow["op"] in atext and aev["ref"].startswith("AgentToolRegistry.TOOLS[id=")
    for r in doc["ops"]:
        tcell = r["surfaces"]["tui"]
        if tcell["status"] == "present":
            assert tcell["evidence"]["mode"] == "inspect"
            assert "inspect" in next(s["semantics"] for s in doc["surfaces"] if s["id"] == "tui")


# ---------------------------------------------------------------- 13
def test_13_summary_and_coverage_counts_consistent():
    doc = _load_matrix()
    s = doc["summary"]
    rows = doc["ops"]
    assert s["ops_total"] == len(rows) == 884 and s["surfaces_total"] == 5 and s["cells_total"] == 4420
    assert sum(s["status_totals"].values()) == 4420
    cc: dict[str, int] = {}
    for sid in sm.SURFACE_IDS:
        counts = {"present": 0, "missing": 0, "not_applicable": 0}
        for r in rows:
            cell = r["surfaces"][sid]
            counts[cell["status"]] += 1
            if cell["status"] != "present":
                code = cell["reason"]["code"]
                cc[code] = cc.get(code, 0) + 1
        assert s["by_surface"][sid] == counts, sid
        assert sum(counts.values()) == 884
        for k in counts:
            assert s["status_totals"][k] == sum(s["by_surface"][x][k] for x in sm.SURFACE_IDS)
    assert s["reason_codes"] == {k: cc[k] for k in sorted(cc)}
    assert s["rows_with_missing"] == sum(1 for r in rows if any(c["status"] == "missing" for c in r["surfaces"].values()))
    assert s["rows_with_not_applicable"] == sum(1 for r in rows if any(c["status"] == "not_applicable" for c in r["surfaces"].values()))
    cov = sm.coverage_of(doc)
    assert cov["ops_total"] == 884 and cov["matrix_digest"] == doc["digest"]
    for sid in sm.SURFACE_IDS:
        c = cov["by_surface"][sid]
        base = s["by_surface"][sid]
        assert (c["present"], c["missing"], c["not_applicable"]) == (base["present"], base["missing"], base["not_applicable"])
        assert c["applicable"] == base["present"] + base["missing"]
        assert c["coverage_pct"] == round(100.0 * base["present"] / c["applicable"], 1)
    assert cov["by_surface"]["studio"]["present"] == 432 and cov["by_surface"]["studio"]["missing"] == 452
    assert cov["by_surface"]["android"]["present"] == 16 and cov["by_surface"]["android"]["missing"] == 867
    assert cov["by_surface"]["cli"]["coverage_pct"] == 100.0 and cov["by_surface"]["mcp"]["coverage_pct"] == 100.0


# ---------------------------------------------------------------- 14
def test_14_docs_generators_check_and_v656_baseline_preserved():
    cli_doc = (REPO / "app" / "docs" / "CLI.md").read_text(encoding="utf-8")
    assert "## 53. `nf surface-matrix` 子命令（V6-57" in cli_doc
    assert "nf-surface-consistency-matrix/1" in cli_doc and "verify" in cli_doc and "coverage" in cli_doc
    plan = (REPO / ".nf-logs" / "plans" / "2026-12-15_V6-57_SURFACE_CONSISTENCY_MATRIX_TOP_BENCHMARK.md").read_text(encoding="utf-8")
    assert "V6-57 结果 / 偏差" in plan and "action-kinds" in plan and "WinUI 构建" in plan and "未做 live MCP" in plan
    for script in ("scripts/nf_capabilities.py", "scripts/nf_tools.py"):
        p = subprocess.run([sys.executable, "-X", "utf8", str(REPO / script), "--check"], cwd=str(REPO),
                           capture_output=True, text=True, encoding="utf-8")
        assert p.returncode == 0, script + " --check 红：" + p.stdout + p.stderr
    reg = _registry()
    doc = _load_matrix()
    assert doc["registry_digest"] == reg["registry_digest"] and len(reg["entries"]) == 884
    mcp = json.loads((REPO / "app" / "mcp-capability-tools.json").read_text(encoding="utf-8"))
    assert mcp["registry_digest"] == reg["registry_digest"] and len(mcp["tools"]) == 884
    assert len(list((REPO / "app" / "schema").glob("*.schema.json"))) == 383
    assert (REPO / "app" / "tests" / "test_v6_56_e2e.py").is_file()
    names = {r["op"] for r in doc["ops"]}
    for op in ("human-confirm", "human-confirm-batch", "human-gate", "human-gate-apply", "draft-create", "assemble-run"):
        assert op in names, op
    assert "D:\\" not in MATRIX.read_text(encoding="utf-8")
    assert (REPO / "app" / "fixtures" / "surface-matrix" / "schema.json").is_file()
    assert (REPO / "app" / "cli" / "nf_app" / "commands" / "surface_matrix_cmd.py").is_file()
