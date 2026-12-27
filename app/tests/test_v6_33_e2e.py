"""V6-33 形态间一致性检查 E2E：真实 nf-app-core + nf_app CLI。

S1 schema/fixtures/policy 校验；S2 从真实 V6-30 graph (longform) / V6-31 deck (cards) / V6-32 qa set (qa) 收集观察，
canonical expected 取当前 source，逐 unit/form/path/found/expected/state 比较；S3 改卡片数字/名称/QA 结论→精确定位，
修复走既有 card-reset/card-reproject/projection-reset/projection-reproject/qa-edit/qa-reproject，重检 passed；
报告可存/可复算/可 verify/list/show，旧报告保留且不冒充当前；check 只读；S4 CLI/registry/consent/MCP协同/Studio 静态；
S5 性能/坏 source/空 units/未知 form/缺 occurrence/歧义/权限矩阵/14 道/回归。

14 道检验题映射：1 test_s1_*；2 test_s3_source_edit_* + test_s5_*；3 test_s2_*；4 test_s3_number_*；
5 test_s3_name_and_qa_*；6 test_s3_name_and_qa_*；7 test_s5_missing_unknown_*；8 test_s2_* + test_s3_number_*；
9 test_s4_cli_* + test_s3_number_*；10 test_s3_number_* + test_s3_source_edit_*；11 test_s3_source_edit_* + test_s2_*；
12 test_s5_missing_unknown_*；13 test_s4_registry_* + desktop/tests/test_mcp_ops.py::TestConsistencyMcp；
14 test_s4_registry_consent_and_studio_static（WinUI 构建/UI smoke 未跑如实登记）。
"""

from __future__ import annotations

import copy
import hashlib
import json
import shutil
import time
from pathlib import Path

import jsonschema
import pytest

import perf_gate

from conftest import REPO, run_cli_inprocess as run_cli

AT = "2026-12-18T10:00:00+08:00"
AT2 = "2026-12-18T10:10:00+08:00"
AT3 = "2026-12-18T10:20:00+08:00"
AT4 = "2026-12-18T10:30:00+08:00"
AT5 = "2026-12-18T10:40:00+08:00"
AT6 = "2026-12-18T10:50:00+08:00"
SCHEMA_DIR = REPO / "app" / "schema"
VALID_DIR = REPO / "app" / "fixtures" / "schema" / "valid"
INVALID_DIR = REPO / "app" / "fixtures" / "schema" / "invalid"
BASE_POINTS = [
    ("成本下降", "采用批处理后，单件处理成本下降 32%。"),
    ("质量提升", "返工率从 8% 降到 2%。"),
    ("交付更快", "交付周期缩短到 3 天。"),
]
FORMS = ["longform", "cards", "qa"]


# ------------------------------------------------------------------ helpers


def _canon(obj) -> str:
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _sha(obj_or_text) -> str:
    text = obj_or_text if isinstance(obj_or_text, str) else _canon(obj_or_text)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _jsonschema(name: str, doc) -> None:
    schema = json.loads((SCHEMA_DIR / f"{name}.schema.json").read_text(encoding="utf-8"))
    errs = sorted(jsonschema.Draft202012Validator(schema).iter_errors(doc), key=lambda e: list(e.absolute_path))
    assert errs == [], f"{name} schema 不合法: {[e.message for e in errs]}"


def _call(core: Path, op: str, req: dict) -> dict:
    import subprocess
    data = json.dumps(req, ensure_ascii=False).encode("utf-8")
    p = subprocess.run([str(core), op, "--in", "-"], input=data, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=120, check=False)
    return json.loads(p.stdout.decode("utf-8"))


def _ok(core: Path, op: str, req: dict) -> dict:
    env = _call(core, op, req)
    assert env["exit"] == 0, env
    return env["result"]


def _err(core: Path, op: str, req: dict, code: str | None = None) -> dict:
    env = _call(core, op, req)
    assert env["exit"] != 0 and env["ok"] is False, env
    assert env["error"] and env["error"].get("message") and env["error"].get("fix"), env
    if code is not None:
        assert env["error"]["code"] == code, env
    return env


def _cli(*args: str, stdin: bytes | None = None):
    return run_cli("--json", *args, stdin=stdin)


def _cli_ok(*args: str, stdin: bytes | None = None) -> dict:
    env = _cli(*args, stdin=stdin).envelope()
    assert env["exit"] == 0, env
    return env["result"]


def _write(path: Path, obj) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8", newline="\n")
    return path


def _tree(root: Path) -> dict[str, bytes]:
    if not root.exists():
        return {}
    return {str(p.relative_to(root)).replace("\\", "/"): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()}


def _mk_point(core: Path, root: Path, title: str, statement: str, at: str = AT) -> dict:
    name = "evidence-%s.md" % hashlib.sha256(title.encode("utf-8")).hexdigest()[:10]
    src = root / name
    if not src.exists():
        src.write_text("证据摘录。\n", encoding="utf-8")
    digest = hashlib.sha256(src.read_bytes()).hexdigest()
    r = _ok(core, "point-create", {
        "root": str(root), "title": title, "statement": statement,
        "source": {"input_refs": [{"kind": "file", "id": name, "digest": digest, "locator": name}]},
        "confirm": True, "at": at, "by": "tester",
    })
    assert r["point"]["statement"] == statement
    return r["point"]


def _mk_graph(core: Path, root: Path, points: list[dict], title: str = "成本结论", at: str = AT) -> dict:
    sources = [{"id": "src_%d" % i, "kind": "point_unit", "ref": p["id"]} for i, p in enumerate(points)]
    placements = [{"id": "pl_%d_longform" % i, "form": "longform", "unit_id": "body", "path": "body.paragraph[%d]" % i, "source_id": "src_%d" % i} for i in range(len(points))]
    return _ok(core, "projection-create", {"root": str(root), "graph": {"title": title, "delivery_form_ids": ["longform"], "sources": sources, "placements": placements}, "confirm": True, "at": at, "by": "tester"})


def _resign_policy(policy: dict) -> dict:
    p = copy.deepcopy(policy)
    for k in ("policy_digest", "created_at", "updated_at", "by"):
        p.pop(k, None)
    p["policy_digest"] = _sha(p)
    return p


def _report_digest(report: dict) -> str:
    c = copy.deepcopy(report)
    for k in ("report_digest", "id", "created_at", "by"):
        c.pop(k, None)
    return _sha(c)


def _default_units() -> list[dict]:
    return [
        {"id": "u_cost_number", "kind": "number", "source_id": "src_0", "forms": FORMS, "field": "statement"},
        {"id": "u_cost_name", "kind": "name", "source_id": "src_0", "forms": FORMS, "field": "title"},
        {"id": "u_cost_conclusion", "kind": "conclusion", "source_id": "src_0", "forms": FORMS, "field": "statement"},
        {"id": "u_delivery_number", "kind": "number", "source_id": "src_2", "forms": FORMS, "field": "statement"},
    ]


def _policy(ctx: dict, units: list[dict] | None = None, policy_id: str = "shared_core", with_artifacts: bool = True, version: str = "1.0.0") -> dict:
    graph = _ok_graph(ctx)
    p = {
        "schema": "nf-consistency-policy/1", "id": policy_id, "title": "成本结论共享单元", "version": version,
        "source_graph": {"id": ctx["gid"], "digest": graph["projection_digest"]},
        "units": copy.deepcopy(units if units is not None else _default_units()),
    }
    if with_artifacts:
        p["artifacts"] = {"longform": {"id": ctx["gid"]}, "cards": {"id": ctx["did"]}, "qa": {"id": ctx["sid"]}}
    return _resign_policy(p)


def _ok_graph(ctx: dict) -> dict:
    return json.loads((ctx["root"] / "projections" / (ctx["gid"] + ".json")).read_text(encoding="utf-8"))


def _save_policy(core: Path, root: Path, policy: dict, **kw) -> dict:
    req = {"root": str(root), "policy": policy, "confirm": True, "at": AT, "by": "tester"}
    req.update(kw)
    return _ok(core, "consistency-policy-save", req)


def _setup(core: Path, root: Path, title: str = "成本结论", units: list[dict] | None = None) -> dict:
    root.mkdir(parents=True, exist_ok=True)
    pts = [_mk_point(core, root, t, s) for t, s in BASE_POINTS]
    g = _mk_graph(core, root, pts, title=title)
    gid = g["graph_id"]
    deck = _ok(core, "card-project", {"root": str(root), "graph_id": gid, "confirm": True, "at": AT, "by": "tester"})["deck"]
    qaset = _ok(core, "qa-generate", {"root": str(root), "graph_id": gid, "confirm": True, "at": AT, "by": "tester"})["set"]
    ctx = {"root": root, "pts": pts, "gid": gid, "graph": g["graph"], "deck": deck, "did": deck["id"],
           "qaset": qaset, "sid": qaset["id"], "deck_digest": deck["deck_digest"], "set_digest": qaset["set_digest"]}
    pol = _policy(ctx, units=units)
    saved = _save_policy(core, root, pol)
    assert saved["policy_id"] == "shared_core" and saved["already"] is False
    ctx["policy"] = saved["policy"]
    return ctx


def _check(core: Path, ctx: dict, **kw) -> dict:
    req = {"root": str(ctx["root"]), "policy_id": "shared_core"}
    req.update(kw)
    return _ok(core, "consistency-check", req)


def _save_report(core: Path, ctx: dict, report: dict, at: str = AT4) -> dict:
    return _ok(core, "consistency-report-save", {"root": str(ctx["root"]), "report": report, "confirm": True, "at": at, "by": "tester"})


def _find_card(deck: dict, source_id: str) -> dict:
    return next(c for c in deck["cards"] if c.get("role") == "point" and c["source_refs"][0]["source_id"] == source_id)


def _find_item(qaset: dict, source_id: str) -> dict:
    return next(it for it in qaset["items"] if it["source_refs"][0]["source_id"] == source_id)


def _unit(report: dict, unit_id: str) -> dict:
    return next(u for u in report["units"] if u["unit_id"] == unit_id)


def _obs(unit: dict, form: str) -> list[dict]:
    return [o for o in unit["observations"] if o["form"] == form]


def _apply_repair(core: Path, ctx: dict, repair: dict, at: str = AT5) -> dict:
    """按 report.repairs 的建议调既有 V6-30/31/32 op（不新增写路径）；只补 confirm=true + at。"""
    payload = dict(repair["payload"])
    payload["confirm"] = True
    payload["at"] = at
    payload.setdefault("by", "tester")
    return _ok(core, repair["op"], payload)


# ------------------------------------------------------------------ S1


def test_s1_schema_fixtures_and_policy_validation(core, tmp_path) -> None:
    # Q1: policy/report schema valid + invalid fixtures；schema 文件可被 Python jsonschema 校验
    for stem in ("nf-consistency-policy", "nf-consistency-report"):
        valid = list((VALID_DIR / stem).glob("*.json"))
        assert valid, stem
        for f in valid:
            _jsonschema(stem, json.loads(f.read_text(encoding="utf-8")))
        bad = list((INVALID_DIR / stem).glob("*.json"))
        assert len(bad) >= 2, stem
        schema = json.loads((SCHEMA_DIR / f"{stem}.schema.json").read_text(encoding="utf-8"))
        for f in bad:
            assert list(jsonschema.Draft202012Validator(schema).iter_errors(json.loads(f.read_text(encoding="utf-8")))), f
    # fixture policy validate 无 root（不查来源存在）合法；digest 可复算
    fx_policy = json.loads((VALID_DIR / "nf-consistency-policy" / "minimal.json").read_text(encoding="utf-8"))
    v = _ok(core, "consistency-policy-validate", {"policy": fx_policy})
    assert v["valid"] is True and v["issues"] == [], v
    c = copy.deepcopy(fx_policy); c.pop("policy_digest")
    assert _sha(c) == fx_policy["policy_digest"]
    # fixture report verify（无 root → current=null）valid
    fx_report = json.loads((VALID_DIR / "nf-consistency-report" / "minimal.json").read_text(encoding="utf-8"))
    _jsonschema("nf-consistency-report", fx_report)
    rv = _ok(core, "consistency-report-verify", {"report": fx_report})
    assert rv["valid"] is True and rv["issues"] == [] and rv["current"] is None, rv
    assert rv["recomputed_digest"] == fx_report["report_digest"] and fx_report["id"] == "cr_" + fx_report["report_digest"][:16]
    assert len(fx_report["observations"] if "observations" in fx_report else fx_report["units"][0]["observations"]) >= 1

    root = tmp_path / "root"
    ctx = _setup(core, root)
    # Q1: 声明 number/name/conclusion units 合法 + source 存在 + digest 可复算
    shown = _ok(core, "consistency-policy-show", {"root": str(root), "id": "shared_core"})
    assert shown["valid"] is True and shown["issues"] == [] and shown["policy"]["id"] == "shared_core"
    assert shown["policy_digest"] == ctx["policy"]["policy_digest"]
    lst = _ok(core, "consistency-policy-list", {"root": str(root)})
    assert lst["count"] == 1 and lst["policies"][0]["valid"] is True and lst["policies"][0]["units_count"] == 4
    # 再保存同 digest → already（幂等，不重写）
    again = _save_policy(core, root, ctx["policy"])
    assert again["already"] is True and again["policy_digest"] == ctx["policy"]["policy_digest"]
    # Q1: 空 units / 重复 id / 未知 kind / 未知 form / 未知 source / field 与 source kind 不匹配 / bad normalize / bad digest /
    #     number+contains / 空 forms / 重复 form → issues with code+path+fix，not valid
    cases = [
        ("empty units", lambda p: p.__setitem__("units", []), "NF-CONS-020", "$.units"),
        ("duplicate unit id", lambda p: p["units"].append(copy.deepcopy(p["units"][0])), "NF-CONS-021", "$.units[4].id"),
        ("unknown kind", lambda p: p["units"][0].__setitem__("kind", "percent"), "NF-CONS-020", "$.units[0].kind"),
        ("unknown form", lambda p: p["units"][0].__setitem__("forms", ["longform", "slides"]), "NF-CONS-020", "$.units[0].forms[1]"),
        ("unknown source", lambda p: p["units"][0].__setitem__("source_id", "src_9"), "NF-CONS-021", "$.units[0].source_id"),
        ("field incompatible with point_unit", lambda p: p["units"][0].__setitem__("field", "display"), "NF-CONS-021", "$.units[0].field"),
        ("unknown normalize", lambda p: p["units"][0].__setitem__("normalize", "fuzzy"), "NF-CONS-020", "$.units[0].normalize"),
        ("empty forms", lambda p: p["units"][0].__setitem__("forms", []), "NF-CONS-020", "$.units[0].forms"),
        ("duplicate form", lambda p: p["units"][0].__setitem__("forms", ["cards", "cards"]), "NF-CONS-021", "$.units[0].forms[1]"),
        ("number with contains", lambda p: p["units"][0].__setitem__("match", "contains"), "NF-CONS-021", "$.units[0].match"),
    ]
    for name, mut, code, path in cases:
        p = copy.deepcopy(ctx["policy"]); mut(p); p = _resign_policy(p)
        res = _ok(core, "consistency-policy-validate", {"root": str(root), "policy": p})
        assert res["valid"] is False, name
        assert any(i["code"] == code and i["path"] == path and i["message"] and i["fix"] for i in res["issues"]), (name, [(i["code"], i["path"]) for i in res["issues"]])
    bad = copy.deepcopy(ctx["policy"]); bad["policy_digest"] = "0" * 64
    res = _ok(core, "consistency-policy-validate", {"root": str(root), "policy": bad})
    assert res["valid"] is False and any(i["code"] == "NF-CONS-022" and i["path"] == "$.policy_digest" for i in res["issues"])
    # 不合法 policy save → NF-CONS-002 零写入（校验先于写）
    badp = copy.deepcopy(ctx["policy"]); badp["id"] = "bad_policy"; badp["units"][0]["kind"] = "percent"; badp = _resign_policy(badp)
    before = _tree(root)
    e = _err(core, "consistency-policy-save", {"root": str(root), "policy": badp, "confirm": True}, "NF-CONS-002")
    assert e["error"].get("path", "").startswith("$")
    assert _tree(root) == before and not (root / "consistency-policies" / "bad_policy.json").exists()
    # 不存在的 policy：check / show → NF-CONS-003；直接落一份语义非法 policy → check NF-CONS-002
    _err(core, "consistency-check", {"root": str(root), "policy_id": "no_such"}, "NF-CONS-003")
    _err(core, "consistency-policy-show", {"root": str(root), "id": "no_such"}, "NF-CONS-003")
    _write(root / "consistency-policies" / "bad_policy.json", badp)
    _err(core, "consistency-check", {"root": str(root), "policy_id": "bad_policy"}, "NF-CONS-002")
    _err(core, "consistency-policy-show", {"root": str(root), "id": "../escape"}, "NF-CONS-012")


# ------------------------------------------------------------------ S2


def test_s2_baseline_three_forms_and_report_model(core, tmp_path) -> None:
    root = tmp_path / "root"
    ctx = _setup(core, root)
    before = _tree(root)
    report = _check(core, ctx)
    # Q3: 三形一致 → passed；summary 与 items 一致
    sm = report["summary"]
    assert sm == {"units": 4, "consistent": 4, "mismatch": 0, "missing": 0, "unknown": 0, "observations": 12,
                  "matched": 12, "mismatched": 0, "missing_observations": 0, "unknown_observations": 0, "passed": True}, sm
    assert report["mismatches"] == [] and report["repairs"] == [] and report["issues"] == [] and report["warnings"] == []
    _jsonschema("nf-consistency-report", report)
    # Q9/Q11: report_digest 可复算 + id 派生
    assert _report_digest(report) == report["report_digest"]
    assert report["id"] == "cr_" + report["report_digest"][:16]
    # Q11: check 只读：不改 graph/deck/qa/policy/卡片/问答/源
    assert _tree(root) == before
    # Q2/Q8: inputs 记录三形 artifact 与 digest；expected 来自 source 当前值
    inputs = {i["form"]: i for i in report["inputs"]}
    assert set(inputs) == {"longform", "cards", "qa"}
    assert inputs["longform"]["id"] == ctx["gid"] and inputs["longform"]["digest"] == _ok_graph(ctx)["projection_digest"]
    assert inputs["cards"]["id"] == ctx["did"] and inputs["cards"]["digest"] == ctx["deck_digest"]
    assert inputs["qa"]["id"] == ctx["sid"] and inputs["qa"]["digest"] == ctx["set_digest"]
    assert inputs["longform"]["kind"] == "projection_graph" and inputs["cards"]["kind"] == "card_deck" and inputs["qa"]["kind"] == "qa_set"
    assert inputs["longform"]["path"] == "projections/%s.json" % ctx["gid"]
    # 三个 kind 的 expected 与语义
    u_num = _unit(report, "u_cost_number"); u_name = _unit(report, "u_cost_name"); u_con = _unit(report, "u_cost_conclusion"); u_del = _unit(report, "u_delivery_number")
    assert (u_num["kind"], u_num["field"], u_num["expected"]) == ("number", "statement", "32%")
    assert (u_name["kind"], u_name["field"], u_name["expected"]) == ("name", "title", "成本下降")
    assert (u_con["kind"], u_con["field"], u_con["expected"]) == ("conclusion", "statement", "采用批处理后，单件处理成本下降 32%。")
    assert (u_del["kind"], u_del["expected"]) == ("number", "3")
    # Q10/Q12 模式 / 路径精确：longform placement.path、cards[i].<field>、qa[i].<field>，每个 unit 每个 form 一条
    for u in report["units"]:
        assert u["state"] == "consistent" and len(u["observations"]) == 3, u
        assert [o["form"] for o in u["observations"]] == FORMS
        for o in u["observations"]:
            assert o["state"] == "match" and o["expected"] == u["expected"], o
            if u["kind"] == "name":
                assert u["expected"] in o["found"], o
            else:
                assert o["found"] == u["expected"], o
            assert o["artifact_id"] in (ctx["gid"], ctx["did"], ctx["sid"])
            assert o["occurrence_id"] and o["occurrence_digest"] and o["digest"], o
    assert _obs(u_num, "longform")[0]["path"] == "body.paragraph[0]"
    assert _obs(u_num, "cards")[0]["path"] == "cards[1].body"
    assert _obs(u_num, "qa")[0]["path"] == "qa[0].answer"
    assert _obs(u_name, "cards")[0]["path"] == "cards[1].title" and _obs(u_name, "qa")[0]["path"] == "qa[0].question"
    assert _obs(u_del, "longform")[0]["path"] == "body.paragraph[2]"
    assert _obs(u_del, "cards")[0]["path"] == "cards[3].body"
    assert _obs(u_del, "qa")[0]["path"] == "qa[2].answer"
    assert _obs(u_num, "cards")[0]["occurrence_id"] == _find_card(ctx["deck"], "src_0")["id"]
    assert _obs(u_num, "cards")[0]["artifact_digest"] == ctx["deck_digest"]
    assert _obs(u_num, "qa")[0]["occurrence_id"] == _find_item(ctx["qaset"], "src_0")["id"]
    # 自动发现（policy 不钉 artifacts，唯一 deck/qa set）同 report_digest
    auto = copy.deepcopy(ctx["policy"]); auto.pop("artifacts"); auto["version"] = "1.1.0"; auto = _resign_policy(auto)
    _save_policy(core, root, auto, replace=True)
    auto_report = _check(core, ctx)
    auto.pop("version")
    assert auto_report["summary"]["passed"] is True and auto_report["inputs"] == report["inputs"]
    # normalization=trim 合法且声明进 digest；同内容 trim 后仍 match（不改其它 unit 状态）
    p_trim = copy.deepcopy(ctx["policy"]); p_trim["version"] = "1.2.0"; p_trim["units"][1]["normalize"] = "trim"; p_trim = _resign_policy(p_trim)
    _save_policy(core, root, p_trim, replace=True)
    trim_report = _check(core, ctx)
    assert trim_report["summary"]["passed"] is True and _unit(trim_report, "u_cost_name")["normalize"] == "trim"
    assert trim_report["report_digest"] != report["report_digest"]


# ------------------------------------------------------------------ S3


def test_s3_number_mismatch_card_repair_and_report_history(core, tmp_path) -> None:
    root = tmp_path / "root"
    ctx = _setup(core, root)
    baseline = _check(core, ctx)
    assert baseline["summary"]["passed"] is True
    # 基线报告经 CLI check --save --confirm 落盘（报告可存）
    cli_saved = _cli_ok("consistency", "check", "shared_core", "--root", str(root), "--save", "--confirm", "--at", AT4, "--by", "tester")
    assert cli_saved["report"]["report_digest"] == baseline["report_digest"]
    assert cli_saved["save"]["already"] is False and cli_saved["save"]["report_id"] == baseline["id"]
    report_file = root / "consistency-reports" / (baseline["id"] + ".json")
    assert report_file.is_file()
    stored = json.loads(report_file.read_text(encoding="utf-8"))
    assert stored["report_digest"] == baseline["report_digest"] and stored["created_at"] == AT4 and stored["by"] == "tester"
    assert _report_digest(stored) == stored["report_digest"]
    v0 = _ok(core, "consistency-report-verify", {"root": str(root), "id": baseline["id"]})
    assert v0["valid"] is True and v0["current"] is True and v0["stale"] is False

    # Q4: 故意改卡片数字 32%→22%（经既有 V6-31 card-tweak；保留来源链）
    card0 = _find_card(ctx["deck"], "src_0")
    new_body = "采用批处理后，单件处理成本下降 22%。"
    tw = _ok(core, "card-tweak", {"root": str(root), "id": ctx["did"], "card_id": card0["id"], "tweak": {"body": new_body}, "confirm": True, "at": AT2, "by": "tester"})
    assert tw["deck_digest"] != ctx["deck_digest"]
    before_check = _tree(root)
    bad = _check(core, ctx)
    assert _tree(root) == before_check  # check 只读（连 tweak 后的 deck 也不改）
    _jsonschema("nf-consistency-report", bad)
    assert bad["summary"]["passed"] is False
    assert bad["summary"]["units"] == 4 and bad["summary"]["consistent"] == 2 and bad["summary"]["mismatch"] == 2
    assert bad["summary"]["missing"] == 0 and bad["summary"]["unknown"] == 0
    assert bad["summary"]["observations"] == 12 and bad["summary"]["matched"] == 10 and bad["summary"]["mismatched"] == 2
    assert len(bad["mismatches"]) == 2
    states = {u["unit_id"]: u["state"] for u in bad["units"]}
    assert states == {"u_cost_number": "mismatch", "u_cost_name": "consistent", "u_cost_conclusion": "mismatch", "u_delivery_number": "consistent"}
    # 数字 unit 精准定位：unit_id/form=cards/path=cards[1].body/expected=32%/found=22%
    m_num = next(m for m in bad["mismatches"] if m["unit_id"] == "u_cost_number")
    assert (m_num["kind"], m_num["form"], m_num["path"], m_num["field"]) == ("number", "cards", "cards[1].body", "body"), m_num
    assert (m_num["expected"], m_num["found"]) == ("32%", "22%"), m_num
    assert m_num["found_text"] == new_body and m_num["source_id"] == "src_0"
    assert m_num["artifact_id"] == ctx["did"] and m_num["occurrence_id"] == card0["id"]
    assert m_num["artifact_digest"] == tw["deck_digest"] and m_num["digest"] == _sha(new_body)
    # 修复建议走既有 V6-31 card-reset（requires_confirm；不自动改）
    rep = m_num["repair"]
    assert rep["action"] == "card-reset" and rep["op"] == "card-reset" and rep["requires_confirm"] is True
    assert rep["artifact_id"] == ctx["did"] and rep["occurrence_id"] == card0["id"]
    assert rep["payload"]["card_id"] == card0["id"] and rep["payload"].get("confirm") in (None, False)
    assert "nf card reset " + ctx["did"] + " --card-id " + card0["id"] in rep["command"] and rep["command"].endswith("--confirm")
    assert bad["repairs"] and all(r["requires_confirm"] is True for r in bad["repairs"])
    assert {r["action"] for r in bad["repairs"]} == {"card-reset"}
    # longform / qa 观察仍 match，name 不受影响（Q5 的"不影响其它 unit"）
    assert all(o["state"] == "match" for o in _obs(_unit(bad, "u_cost_name"), "cards"))
    assert all(o["state"] == "match" for o in _obs(_unit(bad, "u_cost_number"), "longform"))
    assert all(o["state"] == "match" for o in _obs(_unit(bad, "u_cost_number"), "qa"))
    # Q11: source 改前旧 report 仍与 tweak 前状态一致（current 反映当前 inputs）
    v_old_during = _ok(core, "consistency-report-verify", {"root": str(root), "id": baseline["id"]})
    assert v_old_during["valid"] is True and v_old_during["current"] is False and v_old_during["stale"] is True
    # Q9: 保存 mismatch 报告；旧报告不覆盖（先存基线报，再 save 新 report）
    bad_saved = _save_report(core, ctx, bad, AT4)
    assert bad_saved["already"] is False and bad_saved["report_id"] == bad["id"] != baseline["id"]
    assert report_file.is_file() and json.loads(report_file.read_text(encoding="utf-8"))["report_digest"] == baseline["report_digest"]
    # 幂等再存同报告 → already，不重写
    bad_again = _save_report(core, ctx, bad, AT6)
    assert bad_again["already"] is True
    lst = _ok(core, "consistency-report-list", {"root": str(root)})
    assert {r["id"] for r in lst["reports"]} == {baseline["id"], bad["id"]} and all(r["valid"] for r in lst["reports"])
    # Q10: 用既有 card-reset 修复（显式 confirm；不新造写路径）→ 重检 passed
    fixed = _apply_repair(core, ctx, rep)
    assert fixed["action"] == "reset" and fixed["deck_digest"] == ctx["deck_digest"]
    good = _check(core, ctx)
    assert good["summary"]["passed"] is True and good["mismatches"] == [] and good["summary"]["matched"] == 12
    assert good["report_digest"] == baseline["report_digest"]  # 确定性：修回 canonical 后与基线同 digest
    # 旧 report 仍可读可 verify；mismatch 报告不再冒充当前
    sh = _ok(core, "consistency-report-show", {"root": str(root), "id": bad["id"]})
    assert sh["valid"] is True and sh["current"] is False and sh["stale"] is True and sh["report"]["mismatches"] == bad["mismatches"]
    v_bad_after = _ok(core, "consistency-report-verify", {"root": str(root), "id": bad["id"]})
    assert v_bad_after["valid"] is True and v_bad_after["current"] is False and v_bad_after["stale"] is True and v_bad_after["stale_reasons"]
    v_base_after = _ok(core, "consistency-report-verify", {"root": str(root), "id": baseline["id"]})
    assert v_base_after["valid"] is True and v_base_after["current"] is True and v_base_after["stale"] is False
    # 再故意改名称 → name mismatch 定位与独立状态；card-reset 修复
    tw2 = _ok(core, "card-tweak", {"root": str(root), "id": ctx["did"], "card_id": card0["id"], "tweak": {"title": "成本降低"}, "confirm": True, "at": AT5, "by": "tester"})
    bad2 = _check(core, ctx)
    assert {u["unit_id"]: u["state"] for u in bad2["units"]} == {"u_cost_number": "consistent", "u_cost_name": "mismatch", "u_cost_conclusion": "consistent", "u_delivery_number": "consistent"}
    m_name = bad2["mismatches"][0]
    assert (m_name["unit_id"], m_name["kind"], m_name["form"], m_name["path"], m_name["expected"], m_name["found"]) == ("u_cost_name", "name", "cards", "cards[1].title", "成本下降", "成本降低")
    assert m_name["repair"]["action"] == "card-reset"
    _apply_repair(core, ctx, m_name["repair"], at=AT6)
    assert _check(core, ctx)["summary"]["passed"] is True


def test_s3_qa_conclusion_and_name_card_repair(core, tmp_path) -> None:
    root = tmp_path / "root"
    ctx = _setup(core, root)
    baseline = _check(core, ctx)
    # Q6: 改 QA answer 结论 → conclusion mismatch at qa path；longform/card 仍 match；name 不受影响
    it0 = _find_item(ctx["qaset"], "src_0")
    wrong = "采用批处理后，单件处理成本下降 22%。"
    _ok(core, "qa-edit", {"root": str(root), "id": ctx["sid"], "item_id": it0["id"], "answer": wrong, "confirm": True, "at": AT2, "by": "tester"})
    bad = _check(core, ctx)
    states = {u["unit_id"]: u["state"] for u in bad["units"]}
    assert states == {"u_cost_number": "mismatch", "u_cost_name": "consistent", "u_cost_conclusion": "mismatch", "u_delivery_number": "consistent"}
    m_con = next(m for m in bad["mismatches"] if m["unit_id"] == "u_cost_conclusion")
    assert (m_con["form"], m_con["path"], m_con["field"], m_con["expected"], m_con["found"]) == ("qa", "qa[0].answer", "answer", "采用批处理后，单件处理成本下降 32%。", wrong)
    m_num = next(m for m in bad["mismatches"] if m["unit_id"] == "u_cost_number")
    assert (m_num["form"], m_num["path"], m_num["expected"], m_num["found"]) == ("qa", "qa[0].answer", "32%", "22%")
    assert all(o["state"] == "match" for o in _obs(_unit(bad, "u_cost_conclusion"), "longform"))
    assert all(o["state"] == "match" for o in _obs(_unit(bad, "u_cost_conclusion"), "cards"))
    assert all(o["state"] == "match" for o in _obs(_unit(bad, "u_cost_name"), "qa"))
    # 修复建议：既有 qa-edit，payload.answer = canonical expected；requires_confirm=true
    rep = m_con["repair"]
    assert rep["action"] == "qa-edit" and rep["op"] == "qa-edit" and rep["requires_confirm"] is True
    assert rep["artifact_id"] == ctx["sid"] and rep["occurrence_id"] == it0["id"]
    assert rep["payload"]["answer"] == "采用批处理后，单件处理成本下降 32%。" and rep["payload"]["item_id"] == it0["id"]
    assert "nf qa edit " + ctx["sid"] + " --item " + it0["id"] + " --answer " in rep["command"]
    bad_saved = _save_report(core, ctx, bad, AT2)
    # 按建议调既有 qa-edit（保留 source_refs；edits 追加）→ 重检 passed
    fixed = _apply_repair(core, ctx, rep)
    assert fixed["item"]["answer"] == "采用批处理后，单件处理成本下降 32%。" and fixed["item"]["source_refs"]
    good = _check(core, ctx)
    assert good["summary"]["passed"] is True and good["mismatches"] == []
    # 旧 mismatch report 仍可读/verify；current=false（edits 改变 set_digest 而非回到 baseline digest）
    v = _ok(core, "consistency-report-verify", {"root": str(root), "id": bad_saved["report_id"]})
    assert v["valid"] is True and v["current"] is False and v["stale"] is True
    assert good["report_digest"] != baseline["report_digest"]
    # Q5: 改卡片标题 name → name mismatch 定位 cards[1].title；数字/结论 unit 保持 consistent
    card0 = _find_card(ctx["deck"], "src_0")
    _ok(core, "card-tweak", {"root": str(root), "id": ctx["did"], "card_id": card0["id"], "tweak": {"title": "成本降低"}, "confirm": True, "at": AT3, "by": "tester"})
    bad2 = _check(core, ctx)
    assert {u["unit_id"]: u["state"] for u in bad2["units"]} == {"u_cost_number": "consistent", "u_cost_name": "mismatch", "u_cost_conclusion": "consistent", "u_delivery_number": "consistent"}
    m_name = bad2["mismatches"][0]
    assert (m_name["unit_id"], m_name["kind"], m_name["form"], m_name["path"], m_name["expected"], m_name["found"]) == ("u_cost_name", "name", "cards", "cards[1].title", "成本下降", "成本降低")
    assert m_name["repair"]["action"] == "card-reset"
    _apply_repair(core, ctx, m_name["repair"], at=AT4)
    assert _check(core, ctx)["summary"]["passed"] is True


def test_s3_source_edit_drift_reproject_recheck_and_staleness(core, tmp_path) -> None:
    root = tmp_path / "root"
    ctx = _setup(core, root)
    baseline = _check(core, ctx)
    assert baseline["summary"]["passed"] is True
    base_saved = _save_report(core, ctx, baseline, AT3)
    # Q11: 改 source（point-edit src_2 3 天 → 4 天）；graph 未重投影；expected 取当前 source canonical → 3 形均失配
    pt2 = ctx["pts"][2]
    _ok(core, "point-edit", {"root": str(root), "id": pt2["id"], "if_match_digest": pt2["point_digest"], "statement": "交付周期缩短到 4 天。", "confirm": True, "at": AT2, "by": "tester"})
    bad = _check(core, ctx)
    assert bad["summary"]["passed"] is False and bad["summary"]["mismatch"] == 1 and bad["summary"]["consistent"] == 3
    assert {u["unit_id"]: u["state"] for u in bad["units"]}["u_delivery_number"] == "mismatch"
    u = _unit(bad, "u_delivery_number")
    assert u["expected"] == "4" and u["expected_text"] == "交付周期缩短到 4 天。"
    by_form = {o["form"]: o for o in u["observations"]}
    assert (by_form["longform"]["path"], by_form["longform"]["expected"], by_form["longform"]["found"]) == ("body.paragraph[2]", "4", "3")
    assert (by_form["cards"]["path"], by_form["cards"]["expected"], by_form["cards"]["found"]) == ("cards[3].body", "4", "3")
    assert (by_form["qa"]["path"], by_form["qa"]["expected"], by_form["qa"]["found"]) == ("qa[2].answer", "4", "3")
    assert all(o["state"] == "mismatch" for o in u["observations"])
    assert len(bad["mismatches"]) == 3 and {m["form"] for m in bad["mismatches"]} == {"longform", "cards", "qa"}
    acts = {m["form"]: m["repair"]["action"] for m in bad["mismatches"]}
    assert acts == {"longform": "projection-reproject", "cards": "card-reproject", "qa": "qa-reproject"}, acts
    assert {r["action"] for r in bad["repairs"]} == {"projection-reproject", "card-reproject", "qa-reproject"}
    assert not bad["warnings"]  # graph digest 未变；是 source 当前值变了
    bad_saved = _save_report(core, ctx, bad, AT4)
    # 旧基线报告：digest 仍有效，但当前 source 已变 → current=false/stale=true（不冒充当前）
    vb = _ok(core, "consistency-report-verify", {"root": str(root), "id": base_saved["report_id"]})
    assert vb["valid"] is True and vb["current"] is False and vb["stale"] is True and vb["stale_reasons"]
    # Q10: 修复只用既有 V6-30 projection-reproject / V6-31 card-reproject / V6-32 qa-reproject（按建议 payload；每个显式 confirm）
    for rep in bad["repairs"]:
        r = _apply_repair(core, ctx, rep)
        assert r and any(k in r for k in ("deck_id", "set_id", "graph_id", "projection_digest")), r
    good = _check(core, ctx)
    assert good["summary"]["passed"] is True and good["summary"]["mismatch"] == 0 and good["mismatches"] == []
    assert _unit(good, "u_delivery_number")["expected"] == "4"
    assert _obs(_unit(good, "u_delivery_number"), "longform")[0]["found"] == "4"
    # 重投影改变 graph digest → policy 声明的 source_graph.digest 漂移为 warning，不阻断按当前 source 复核
    assert [w["code"] for w in good["warnings"]] == ["NF-CONS-035"]
    assert good["warnings"][0]["path"] == "source_graph"
    assert good["summary"]["passed"] is True
    assert good["inputs"][0]["digest"] != baseline["inputs"][0]["digest"]
    assert good["source_graph"]["declared_digest"] == ctx["policy"]["source_graph"]["digest"]
    assert good["source_graph"]["current_digest"] == good["inputs"][0]["digest"]
    # 旧报告（基线、失配）仍是 valid，但 current=false
    for rid in (base_saved["report_id"], bad_saved["report_id"]):
        v = _ok(core, "consistency-report-verify", {"root": str(root), "id": rid})
        assert v["valid"] is True and v["current"] is False and v["stale"] is True
    # 若要固定新声明：policy save --replace --confirm（显式覆盖），再 check → warnings 清空、passed
    newp = copy.deepcopy(ctx["policy"]); newp["version"] = "1.1.0"; newp["source_graph"]["digest"] = good["source_graph"]["current_digest"]; newp = _resign_policy(newp)
    e = _err(core, "consistency-policy-save", {"root": str(root), "policy": newp, "confirm": True}, "NF-CONS-010")
    assert "policy" in e["error"]["message"]
    rep = _save_policy(core, root, newp, replace=True, at=AT5)
    assert rep["replaced"] is True and rep["already"] is False and rep["policy_digest"] == newp["policy_digest"]
    refreshed = _check(core, ctx)
    assert refreshed["summary"]["passed"] is True and refreshed["warnings"] == []
    assert refreshed["policy_digest"] == newp["policy_digest"]


# ------------------------------------------------------------------ S4


def test_s4_cli_same_digest_reports_lifecycle_and_confirm_gates(core, tmp_path) -> None:
    root = tmp_path / "root"
    ctx = _setup(core, root)
    # policy list/show 只读 + CLI check == core report_digest
    pl = _cli_ok("consistency", "policy", "list", "--root", str(root))
    assert pl["count"] == 1 and pl["policies"][0]["id"] == "shared_core"
    ps = _cli_ok("consistency", "policy", "show", ctx["policy"]["id"], "--root", str(root))
    assert ps["valid"] is True and ps["policy_digest"] == ctx["policy"]["policy_digest"]
    pv = _cli_ok("consistency", "policy", "validate", str(root / "consistency-policies" / "shared_core.json"), "--root", str(root))
    assert pv["valid"] is True
    core_rep = _check(core, ctx)
    cli_rep = _cli_ok("consistency", "check", "shared_core", "--root", str(root))
    assert cli_rep["report_digest"] == core_rep["report_digest"] and cli_rep["mismatches"] == core_rep["mismatches"]
    assert cli_rep["summary"] == core_rep["summary"]
    # --save 无 --confirm → NF-CONS-009 零写入；--save --confirm → 存报告
    env = _cli("consistency", "check", "shared_core", "--root", str(root), "--save", "--json")
    env_j = env.envelope()
    assert env_j["exit"] != 0 and env_j["error"]["code"] == "NF-CONS-009"
    assert not (root / "consistency-reports").exists()
    saved = _cli_ok("consistency", "check", "shared_core", "--root", str(root), "--save", "--confirm", "--at", AT4, "--by", "tester")
    assert saved["report"]["report_digest"] == core_rep["report_digest"]
    rid = saved["save"]["report_id"]
    assert saved["save"]["already"] is False and saved["save"]["path"] == "consistency-reports/%s.json" % rid
    # 同 digest 再 --save → already（幂等、不覆盖）
    saved2 = _cli_ok("consistency", "check", "shared_core", "--root", str(root), "--save", "--confirm", "--at", AT5, "--by", "tester")
    assert saved2["save"]["already"] is True
    assert json.loads((root / "consistency-reports" / (rid + ".json")).read_text(encoding="utf-8"))["created_at"] == AT4
    # CLI list/show/verify 与 core 相同 valid/current/stale
    lst = _cli_ok("consistency", "list", "--root", str(root))
    assert lst["count"] == 1 and lst["reports"][0]["id"] == rid and lst["reports"][0]["valid"] is True
    sh = _cli_ok("consistency", "show", rid, "--root", str(root))
    assert sh["valid"] is True and sh["current"] is True and sh["report"]["report_digest"] == core_rep["report_digest"]
    vv = _cli_ok("consistency", "verify", rid, "--root", str(root))
    assert vv["valid"] is True and vv["current"] is True and vv["stale"] is False
    # 改 report 文件 → verify/show valid=false（digest 不可复算）；子进程不改文件
    rf = root / "consistency-reports" / (rid + ".json")
    tampered = json.loads(rf.read_text(encoding="utf-8")); tampered["units"][0]["state"] = "mismatch"; tampered["summary"]["passed"] = True
    tf = tmp_path / "tampered_report.json"; _write(tf, tampered)
    env_t = _cli("consistency", "verify", "--file", str(tf), "--json").envelope()
    assert env_t["exit"] == 0 and env_t["result"]["valid"] is False
    assert any(i["code"] == "NF-CONS-007" for i in env_t["result"]["issues"])
    _write(rf, tampered)
    sh2 = _cli_ok("consistency", "show", rid, "--root", str(root))
    assert sh2["valid"] is False and sh2["issues"]
    # 篡改报告 save 被拒 NF-CONS-007 零写入
    before = _tree(root)
    _err(core, "consistency-report-save", {"root": str(root), "report": tampered, "confirm": True}, "NF-CONS-007")
    assert _tree(root) == before
    # 恢复原报告文件后测：同 id 文件内容为别的有效报告 → NF-CONS-011（报告不可变不覆盖）
    _write(rf, core_rep)
    other = _check(core, ctx, artifacts={"cards": ctx["did"]})
    # 制造另一个有效 report 但使用不同 id：改 policy version → digest 变化
    p2 = copy.deepcopy(ctx["policy"]); p2["version"] = "9.9.9"; p2 = _resign_policy(p2)
    _save_policy(core, root, p2, replace=True, at=AT5)
    other_rep = _check(core, ctx)
    assert other_rep["report_digest"] != core_rep["report_digest"]
    other_saved = _save_report(core, ctx, other_rep, AT5)
    assert other_saved["report_id"] == other_rep["id"] and other_saved["already"] is False
    _write(root / "consistency-reports" / (core_rep["id"] + ".json"), other_rep)
    before2 = _tree(root)
    _err(core, "consistency-report-save", {"root": str(root), "report": core_rep, "confirm": True}, "NF-CONS-011")
    assert _tree(root) == before2
    # policy save 需 confirm；同 id 异内容需 replace；非法 report id 防路径穿越
    before3 = _tree(root)
    _err(core, "consistency-policy-save", {"root": str(root), "policy": _resign_policy({"schema": "nf-consistency-policy/1", "id": "gate_pol", "version": "1.0.0", "source_graph": ctx["policy"]["source_graph"], "units": _default_units()}), "confirm": False}, "NF-CONS-009")
    _err(core, "consistency-report-save", {"root": str(root), "report": core_rep, "confirm": False}, "NF-CONS-009")
    assert _tree(root) == before3
    _err(core, "consistency-report-verify", {"root": str(root), "id": "../x"}, "NF-CONS-012")
    _err(core, "consistency-report-show", {"root": str(root), "id": "cr_zzzz"}, "NF-CONS-012")
    _err(core, "consistency-report-show", {"root": str(root), "id": "cr_0123456789abcdef"}, "NF-CONS-008")
    # 人工输出可读（含 mismatch/missing/unknown 文字、报告摘要）
    human = run_cli("consistency", "check", "shared_core", "--root", str(root))
    assert human.returncode == 0 and "consistency check" in human.stdout and "passed=True" in human.stdout
    human_show = run_cli("consistency", "show", other_rep["id"], "--root", str(root))
    assert human_show.returncode == 0 and "current=" in human_show.stdout


def test_s4_registry_consent_and_studio_static() -> None:
    reg = json.loads((REPO / "app" / "capability-registry.json").read_text(encoding="utf-8"))
    entries = {e["name"]: e for e in reg["entries"]}
    read_ops = ("consistency-policy-list", "consistency-policy-show", "consistency-policy-validate", "consistency-check",
                "consistency-report-list", "consistency-report-show", "consistency-report-verify")
    write_ops = ("consistency-policy-save", "consistency-report-save")
    for op in read_ops:
        e = entries[op]
        assert e["side_effect"] == "none" and e["capability"] is None and e["consent_required"] is False, op
        assert e["annotations"]["readOnlyHint"] is True, op
    for op in write_ops:
        e = entries[op]
        assert e["side_effect"] == "fs_write" and e["capability"] == "edit" and e["consent_required"] is True, op
        assert e["annotations"]["readOnlyHint"] is False, op
        assert any("output" in ex for ex in e["examples"]), op
        assert e["examples"][0]["input"].get("confirm") is True, op
    tools = json.loads((REPO / "app" / "nf-tools.json").read_text(encoding="utf-8"))
    ops_map = {o["name"]: o for o in tools["ops"]}
    for op in read_ops:
        assert ops_map[op]["side_effect"] == "none" and ops_map[op]["documented"] is True, op
    for op in write_ops:
        assert ops_map[op]["side_effect"] == "fs_write" and ops_map[op]["documented"] is True, op
    mcp = json.loads((REPO / "app" / "mcp-capability-tools.json").read_text(encoding="utf-8"))
    names = {t["name"] for t in mcp["tools"]}
    assert set(read_ops) | set(write_ops) <= names
    caps = json.loads((REPO / "protocol" / "capabilities.json").read_text(encoding="utf-8"))["capabilities"]
    for op in write_ops:
        assert caps[op] == "edit", op
    for op in read_ops:
        assert op not in caps, op
    # 实跑捕获 golden：两个写 op 有 output 且 root 归一化，无本机路径泄露
    golden = json.loads((REPO / "app" / "fixtures" / "capability-golden" / "write-examples.json").read_text(encoding="utf-8"))
    for op in write_ops:
        rows = golden["examples"].get(op)
        assert rows and "output" in rows[0], op
        assert rows[0]["input"]["root"] == "$TMP/root", op
    blob = json.dumps({k: golden["examples"][k] for k in write_ops}, ensure_ascii=False)
    for leaked in ("C:\\Users", "C:/Users", "D:\\NinFenz", "D:/NinFenz", "AppData", "mon_7"):
        assert leaked not in blob, leaked
    # 捕获的 policy-save golden：policy 校验通过（真跑）与 output.policy_digest 可复算
    pol_in = golden["examples"]["consistency-policy-save"][0]["input"]["policy"]
    c = copy.deepcopy(pol_in); c.pop("policy_digest")
    assert _sha(c) == pol_in["policy_digest"]
    rep_in = golden["examples"]["consistency-report-save"][0]["input"]["report"]
    assert _report_digest(rep_in) == rep_in["report_digest"]
    # Studio 静态面：服务 + 页面调同一 core op；XAML 键盘/读屏；WinUI 构建/UI smoke 未跑（见方案 §10）
    svc = REPO / "app" / "windows" / "src" / "NFStudio.App.Core" / "ConsistencyService.cs"
    page = REPO / "app" / "windows" / "src" / "NFStudio.App" / "Pages" / "ConsistencyPage.xaml"
    code = REPO / "app" / "windows" / "src" / "NFStudio.App" / "Pages" / "ConsistencyPage.xaml.cs"
    for f in (svc, page, code):
        assert f.is_file(), f
    st = svc.read_text(encoding="utf-8")
    for op in read_ops + write_ops:
        assert op in st, op
    x = page.read_text(encoding="utf-8")
    assert "AutomationProperties.Name" in x and "AccessKey" in x and "AutomationProperties.LiveSetting" in x
    for needle in ("mismatch", "missing", "unknown", "longform", "cards", "qa", "expected", "found", "repair", "报告历史", "重投影", "保存"):
        assert needle in x, needle
    c = code.read_text(encoding="utf-8")
    for needle in ("[MISMATCH]", "[MISSING]", "[UNKNOWN]", "[CONSISTENT]", "mismatch", "missing", "unknown", "expected", "found",
                   "repair", "requires_confirm", "card-reset", "card-reproject", "projection-reset", "projection-reproject",
                   "qa-edit", "qa-reproject", "stale", "current=", "report_digest", "AppServices.Cards", "AppServices.Projections", "AppServices.Qa"):
        assert needle in c, needle
    assert "AppServices.Consistency" in c
    app_services = "\n".join((REPO / "app" / "windows" / "src" / "NFStudio.App" / n).read_text(encoding="utf-8") for n in ("AppServices.cs", "ServiceGraphBuilder.cs", "ServiceCatalog.cs"))
    assert "ConsistencyService" in app_services and "_next.Consistency = new ConsistencyService(_client, home);" in app_services
    mw = (REPO / "app" / "windows" / "src" / "NFStudio.App" / "MainWindow.xaml").read_text(encoding="utf-8")
    mwc = (REPO / "app" / "windows" / "src" / "NFStudio.App" / "MainWindow.xaml.cs").read_text(encoding="utf-8")
    assert 'x:Name="ConsistencyNav"' in mw and "ConsistencyPage" in mwc
    # CLI help 暴露 consistency 子命令/策略与报告动作
    h = run_cli("consistency", "--help")
    for word in ("policy", "check", "list", "show", "verify"):
        assert word in h.stdout, word
    # WinUI 构建/UI smoke 未实跑：不声称已跑；方案 §10 登记
    plan = (REPO / ".nf-logs" / "plans" / "2026-12-15_V6-33_CROSS_FORM_CONSISTENCY_TOP_BENCHMARK.md").read_text(encoding="utf-8")
    assert "WinUI" in plan and ("未跑" in plan or "未实跑" in plan)


# ------------------------------------------------------------------ S5


def test_s5_missing_unknown_and_failure_matrix(core, tmp_path) -> None:
    # --- 缺 artifact → unknown（不判 passed）：新 root 只建 graph，不建 deck/qa
    root0 = tmp_path / "root_no_artifacts"
    root0.mkdir(parents=True)
    pts = [_mk_point(core, root0, t, s) for t, s in BASE_POINTS]
    g = _mk_graph(core, root0, pts)
    ctx0 = {"root": root0, "gid": g["graph_id"]}
    pol0 = _resign_policy({"schema": "nf-consistency-policy/1", "id": "shared_core", "version": "1.0.0",
                           "source_graph": {"id": ctx0["gid"], "digest": g["graph"]["projection_digest"]},
                           "units": _default_units()})
    _save_policy(core, root0, pol0)
    r0 = _check(core, ctx0)
    assert r0["summary"]["passed"] is False and r0["summary"]["unknown"] == 4 and r0["summary"]["consistent"] == 0
    assert r0["summary"]["observations"] == 12 and r0["summary"]["matched"] == 4 and r0["summary"]["unknown_observations"] == 8
    assert {i["code"] for i in r0["issues"] if i["code"] == "NF-CONS-032"} == {"NF-CONS-032"}
    assert sum(1 for i in r0["issues"] if i["code"] == "NF-CONS-032") == 2
    assert {i["path"] for i in r0["issues"] if i["code"] == "NF-CONS-032"} == {"artifacts.cards", "artifacts.qa"}
    obs0 = _unit(r0, "u_cost_number")["observations"]
    assert {o["form"]: o["state"] for o in obs0} == {"longform": "match", "cards": "unknown", "qa": "unknown"}
    assert all(o["path"] == "artifacts.cards" for o in obs0 if o["form"] == "cards")
    assert {i["form"] for i in r0["inputs"]} == {"longform"}

    # --- Q7/Q12: 缺 occurrence（QA item 被 deleted tombstone → 无有效 occurrence）→ missing，不给 passed
    root = tmp_path / "root"
    ctx = _setup(core, root)
    it2 = _find_item(ctx["qaset"], "src_2")
    _ok(core, "qa-delete", {"root": str(root), "id": ctx["sid"], "item_id": it2["id"], "confirm": True, "at": AT2, "by": "tester"})
    r = _check(core, ctx)
    assert r["summary"]["passed"] is False and r["summary"]["missing"] == 1 and r["summary"]["mismatch"] == 0 and r["summary"]["unknown"] == 0
    assert {u["unit_id"]: u["state"] for u in r["units"]}["u_delivery_number"] == "missing"
    u = _unit(r, "u_delivery_number")
    qa_obs = _obs(u, "qa")[0]
    assert qa_obs["state"] == "missing" and qa_obs["path"] == "qa[source_id=src_2]" and qa_obs["found"] is None and "tombstone" in qa_obs["reason"]
    assert any(i["code"] == "NF-CONS-033" and i["unit_id"] == "u_delivery_number" and i["path"] == "qa[source_id=src_2]" for i in r["issues"])
    assert any(rep["action"] == "qa-reproject" and rep["requires_confirm"] is True for rep in r["repairs"])
    # 其余两个形态仍 match；missing unit 不被当成 passed
    assert all(o["state"] == "match" for o in u["observations"] if o["form"] != "qa")
    # 修复：重新投影 QA（保留 deleted tombstone → 仍缺有效 occurrence，不假绿）；新 set 重新生成?
    # 既有 qa-reproject 保留 tombstone → 仍然 missing；这是真实语义（删除的 item 不会复活）。这里只验 check 仍 missing。
    _ok(core, "qa-reproject", {"root": str(root), "id": ctx["sid"], "confirm": True, "at": AT3, "by": "tester"})
    r_more = _check(core, ctx)
    assert r_more["summary"]["passed"] is False and r_more["summary"]["missing"] == 1

    # --- 数值观察文本无 token → unknown（不是 mismatch 也不是 passed），给修复建议（既有 card-reset）
    root2 = tmp_path / "root_notoken"
    ctx2 = _setup(core, root2)
    card0 = _find_card(ctx2["deck"], "src_0")
    _ok(core, "card-tweak", {"root": str(root2), "id": ctx2["did"], "card_id": card0["id"], "tweak": {"body": "采用批处理后，单件处理成本下降明显。"}, "confirm": True, "at": AT2, "by": "tester"})
    rn = _check(core, ctx2)
    un = _unit(rn, "u_cost_number")
    assert un["state"] == "unknown" and rn["summary"]["unknown"] == 1 and rn["summary"]["passed"] is False
    o_c = _obs(un, "cards")[0]
    assert o_c["state"] == "unknown" and o_c["found"] is None and "number token" in o_c["reason"]
    assert any(i["code"] == "NF-CONS-037" and i["unit_id"] == "u_cost_number" and i["path"] == "cards[1].body" for i in rn["issues"])
    assert o_c["occurrence_id"] == card0["id"]
    # conclusion 单元仍 mismatch（文本不同）；合起来：mismatch=1 unknown=1 consistent=2
    assert rn["summary"]["mismatch"] == 1 and rn["summary"]["consistent"] == 2
    assert any(rep["action"] == "card-reset" for rep in rn["repairs"])

    # --- canonical expected 没有数值 token → kind=number unit unknown + NF-CONS-031
    root3 = tmp_path / "root_badnum"
    ctx3 = _setup(core, root3, units=_default_units() + [{"id": "u_title_as_number", "kind": "number", "source_id": "src_0", "forms": ["longform"], "field": "title"}])
    rb = _check(core, ctx3)
    ub = _unit(rb, "u_title_as_number")
    assert ub["state"] == "unknown" and ub["expected"] is None and rb["summary"]["passed"] is False
    assert any(i["code"] == "NF-CONS-031" and i["unit_id"] == "u_title_as_number" for i in rb["issues"])

    # --- 坏 source（point 文件被移除/无效）→ unknown + NF-CONS-030，不崩、不伪造 expected，其它 unit 仍评估
    root4 = tmp_path / "root_badsource"
    ctx4 = _setup(core, root4)
    p2dir = root4 / "point-units" / ctx4["pts"][2]["id"]
    for f in p2dir.glob("*.json"):
        f.unlink()
    r4 = _check(core, ctx4)
    assert r4["summary"]["passed"] is False and r4["summary"]["unknown"] == 1 and r4["summary"]["consistent"] == 3
    u4 = _unit(r4, "u_delivery_number")
    assert u4["state"] == "unknown" and u4["expected"] is None and u4["observations"] == []
    assert any(i["code"] == "NF-CONS-030" and i["unit_id"] == "u_delivery_number" for i in r4["issues"])
    # 坏 artifact digest（改 deck/graph/qa 内容不复算 digest）→ 硬错 NF-CONS-005（不拿坏输入出报告）
    root5 = tmp_path / "root_baddigest"
    ctx5 = _setup(core, root5)
    deckp = root5 / "card-decks" / (ctx5["did"] + ".json")
    d = json.loads(deckp.read_text(encoding="utf-8")); d["cards"][1]["body"] = "篡改但未重算"; _write(deckp, d)
    e = _err(core, "consistency-check", {"root": str(root5), "policy_id": "shared_core"}, "NF-CONS-005")
    assert e["error"]["path"] == "$.artifacts.cards"
    root6 = tmp_path / "root_baddigest_graph"
    ctx6 = _setup(core, root6)
    gp = root6 / "projections" / (ctx6["gid"] + ".json")
    gd = json.loads(gp.read_text(encoding="utf-8")); gd["title"] = "篡改未重算"; _write(gp, gd)
    e2 = _err(core, "consistency-check", {"root": str(root6), "policy_id": "shared_core"}, "NF-CONS-005")
    assert e2["error"]["path"] == "$.source_graph"
    root7 = tmp_path / "root_baddigest_qa"
    ctx7 = _setup(core, root7)
    qp = root7 / "qa-sets" / (ctx7["sid"] + ".json")
    qd = json.loads(qp.read_text(encoding="utf-8")); qd["items"][0]["answer"] = "篡改未重算"; _write(qp, qd)
    e3 = _err(core, "consistency-check", {"root": str(root7), "policy_id": "shared_core"}, "NF-CONS-005")
    assert e3["error"]["path"] == "$.artifacts.qa"

    # --- 歧义 artifact：policy 未钉 artifacts 且同图有 2 个 deck → NF-CONS-034（不猜）；显式 request artifacts 消歧后可 passed
    root8 = tmp_path / "root_ambiguous"
    ctx8 = _setup(core, root8)
    autop = copy.deepcopy(ctx8["policy"]); autop.pop("artifacts"); autop["version"] = "1.1.0"; autop = _resign_policy(autop)
    _save_policy(core, root8, autop, replace=True)
    assert _check(core, ctx8)["summary"]["passed"] is True
    rule = {"schema": "nf-card-rule/1", "id": "one_point_cards_three", "title": "一卡一点（上限 3）", "version": "1.0.0", "target_form": "cards",
            "cover": {"enabled": True, "from": "source.title"}, "body": {"one_point_one_card": True, "source_kind": "point_unit", "max_cards": 3},
            "source_footnote": {"enabled": True, "position": "end"}, "order": ["cover", "body", "sources"]}
    rule["rule_digest"] = _sha(rule)
    _ok(core, "card-rule-save", {"root": str(root8), "rule": rule, "confirm": True, "at": AT2, "by": "tester"})
    deck2 = _ok(core, "card-project", {"root": str(root8), "graph_id": ctx8["gid"], "rule_id": "one_point_cards_three", "confirm": True, "at": AT2, "by": "tester"})["deck"]
    amb = _check(core, ctx8)
    assert amb["summary"]["passed"] is False and any(i["code"] == "NF-CONS-034" and i["path"] == "artifacts.cards" for i in amb["issues"])
    assert all(o["state"] == "unknown" for u in amb["units"] for o in u["observations"] if o["form"] == "cards")
    chosen = _check(core, ctx8, artifacts={"cards": ctx8["did"]})
    assert chosen["summary"]["passed"] is True and chosen["inputs"][1]["id"] == ctx8["did"]
    chosen2 = _check(core, ctx8, artifacts={"cards": deck2["id"]})
    assert chosen2["summary"]["passed"] is True and chosen2["inputs"][1]["id"] == deck2["id"]
    auto_again = _check(core, ctx8, artifacts={})
    assert auto_again["summary"]["passed"] is False  # 空 artifacts 仍是自动发现 → 歧义
    # 坏绑定：artifact id 非法 / deck 来自另一张图 → NF-CONS-006
    _err(core, "consistency-check", {"root": str(root8), "policy_id": "shared_core", "artifacts": {"cards": "deck_nothex"}}, "NF-CONS-006")
    g2 = _mk_graph(core, root8, ctx8["pts"], title="另一张图", at=AT2)
    assert g2["graph_id"] != ctx8["gid"]
    deck_other = _ok(core, "card-project", {"root": str(root8), "graph_id": g2["graph_id"], "confirm": True, "at": AT3, "by": "tester"})["deck"]
    wrong = copy.deepcopy(autop); wrong["artifacts"] = {"cards": {"id": deck_other["id"]}}; wrong = _resign_policy(wrong)
    _save_policy(core, root8, wrong, replace=True, at=AT3)
    _err(core, "consistency-check", {"root": str(root8), "policy_id": "shared_core"}, "NF-CONS-006")
    # policy 指定了不存在的合法 deck id → 按缺 artifact 出 unknown 报告（NF-CONS-032），不硬错
    absent = copy.deepcopy(autop); absent["artifacts"] = {"cards": {"id": "deck_" + "0" * 16}}; absent = _resign_policy(absent)
    _save_policy(core, root8, absent, replace=True, at=AT3)
    r_absent = _ok(core, "consistency-check", {"root": str(root8), "policy_id": "shared_core"})
    assert r_absent["summary"]["passed"] is False and any(i["code"] == "NF-CONS-032" and i["path"] == "artifacts.cards" for i in r_absent["issues"])
    # 坏 graph id / 不存在 → NF-CONS-004；非法 policy id → NF-CONS-012
    _err(core, "consistency-check", {"root": str(root8), "policy_id": "../x"}, "NF-CONS-012")
    _err(core, "consistency-check", {"root": str(root8), "policy_id": "shared_core", "artifacts": "bad"}, "NF-CONS-001")


def test_s5_perf_100_units_many_observations(core, tmp_path) -> None:
    # 100 个 shared units × 三形态（longform 1 + cards 1 + qa 5 模板）= 700 observations；不联网。
    root = tmp_path / "root_perf"
    root.mkdir(parents=True)
    pts = []
    for i in range(10):
        pts.append(_mk_point(core, root, "指标%d" % i, "指标%d：第 %d 项指标为 %d%%。" % (i, i, 10 + i), at=AT))
    g = _mk_graph(core, root, pts, title="性能一致性")
    gid = g["graph_id"]
    deck = _ok(core, "card-project", {"root": str(root), "graph_id": gid, "confirm": True, "at": AT, "by": "tester"})["deck"]
    qrule = {"schema": "nf-qa-rule/1", "id": "qa_five_variants", "title": "一源五问", "version": "1.0.0", "target_form": "qa",
             "source_kind": "point_unit", "one_per_source": False,
             "question": {"template": "关于「{title}」，要点是什么？", "from": "point.title",
                          "variants": ["关于「{title}」，细节是什么？", "关于「{title}」，事实是什么？", "关于「{title}」，结论是什么？", "关于「{title}」，来源是什么？"]},
             "answer": {"from": "point.statement"}, "status": "candidate", "max_items": 100}
    qrule["rule_digest"] = _sha(qrule)
    _ok(core, "qa-rule-save", {"root": str(root), "rule": qrule, "confirm": True, "at": AT, "by": "tester"})
    qset = _ok(core, "qa-generate", {"root": str(root), "graph_id": gid, "rule_id": "qa_five_variants", "confirm": True, "at": AT, "by": "tester"})["set"]
    assert len(qset["items"]) == 50
    units = []
    for i in range(100):
        sid = "src_%d" % (i % 10)
        k = i // 10
        if k == 0:
            units.append({"id": "u_%03d_num" % i, "kind": "number", "source_id": sid, "forms": FORMS, "field": "statement"})
        elif k == 1:
            units.append({"id": "u_%03d_name" % i, "kind": "name", "source_id": sid, "forms": FORMS, "field": "title"})
        elif k == 2:
            units.append({"id": "u_%03d_con" % i, "kind": "conclusion", "source_id": sid, "forms": FORMS, "field": "statement"})
        elif k == 3:
            units.append({"id": "u_%03d_num2" % i, "kind": "number", "source_id": sid, "forms": FORMS, "field": "statement"})
        else:
            units.append({"id": "u_%03d_con2" % i, "kind": "conclusion", "source_id": sid, "forms": FORMS, "field": "statement"})
    # 注意 src_0..src_9；name 单元 expected = 指标N 是 statement 的子串（第 N 项…）→ 应 consistent；数字/结论同。
    pol = _resign_policy({"schema": "nf-consistency-policy/1", "id": "shared_core", "title": "性能", "version": "1.0.0",
                          "source_graph": {"id": gid, "digest": g["graph"]["projection_digest"]},
                          "artifacts": {"longform": {"id": gid}, "cards": {"id": deck["id"]}, "qa": {"id": qset["id"]}}, "units": units})
    _save_policy(core, root, pol)
    report = _ok(core, "consistency-check", {"root": str(root), "policy_id": "shared_core"})
    assert report["summary"]["units"] == 100 and report["summary"]["observations"] == 700 and report["summary"]["passed"] is True, report["summary"]
    # 检查 ≤200ms：5 次实测（子进程往返）取中位数；计时不含报告保存
    def _consistency_round() -> list[float]:
        inner = []
        for _ in range(5):
            t0 = time.perf_counter()
            rr = _ok(core, "consistency-check", {"root": str(root), "policy_id": "shared_core"})
            inner.append((time.perf_counter() - t0) * 1000.0)
            assert rr["report_digest"] == report["report_digest"]
        return inner

    perf_results = perf_gate.measure(_consistency_round, [
        {"id": "v6_33.consistency_check_100_units_700_obs.p50", "budget_ms": 200.0, "metric": "p50"},
    ], unit="ms")
    # report digest 复算 ≤50ms
    c = copy.deepcopy(report)
    for k in ("report_digest", "id", "created_at", "by"):
        c.pop(k, None)

    def _report_digest_round() -> list[float]:
        inner = []
        d = None
        for _ in range(10):
            t0 = time.perf_counter()
            d = _sha(c)
            inner.append((time.perf_counter() - t0) * 1000.0)
        assert d == report["report_digest"]
        return inner

    perf_results += perf_gate.measure(_report_digest_round, [
        {"id": "v6_33.report_digest_recompute.mean", "budget_ms": 50.0, "metric": "mean"},
    ], unit="ms")
    print("V6-33 perf: check 100 units/700 obs median=%.1fms; digest_ms=%.2f"
          % (perf_results[0].measured_ms, perf_results[1].measured_ms))
    perf_gate.enforce(perf_results)
