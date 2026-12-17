"""V6-09 装配参数表 CLI：order params show/set/diff、release 冻结、schema stale 与开跑前校验。"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from conftest import REPO, run_cli

sys.path.insert(0, str(REPO / "app" / "cli"))
from nf_app.canonical import digest as digest_value  # noqa: E402

AT = "2026-12-16T17:00:00+08:00"
D1 = "1" * 64

SCHEMA = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "$id": "nf:recipe:rcp-params:params:1.0.0",
    "type": "object", "additionalProperties": False,
    "properties": {
        "tone": {"type": "string", "enum": ["formal", "friendly"], "default": "formal",
                 "title": "语气", "description": "成文的正式程度", "examples": ["formal"]},
        "max_words": {"type": "integer", "minimum": 300, "maximum": 5000, "default": 1200,
                      "title": "字数上限", "description": "正文目标长度"},
        "strict": {"type": "boolean", "default": False, "title": "严格模式"},
        "headline": {"type": "string", "minLength": 2, "maxLength": 10, "pattern": "^[A-Za-z]+$"},
    },
    "required": ["tone"],
}


def _recipe(schema=SCHEMA) -> dict:
    return {"schema": "nf-recipe/1", "id": "rcp-params", "version": "1.0.0", "title": "参数演示",
            "form": "longform", "refs": {"pack": {"id": "demo-pack", "version": "1.0.0", "tree": "c" * 64},
            "graph": {"id": "demo-graph", "version": "1.0.0", "digest": "a" * 64},
            "spec": {"id": "demo-spec", "version": "1.0.0", "digest": "b" * 64}},
            "output_presets": ["md-default"], "parameter_schema": schema}


def _setup(tmp: Path, root: Path, oid: str = "po_param-0001", *, schema=None) -> Path:
    (root / "recipes").mkdir(parents=True, exist_ok=True)
    rp = root / "recipes" / "rcp-params.json"
    rp.write_text(json.dumps(_recipe(schema or SCHEMA), ensure_ascii=False), encoding="utf-8")
    patch = {"inputs": [{"slot": "SLT-01", "uri": "a.md", "digest": D1, "kind": "file"}],
             "recipe": {"id": "rcp-params", "version": "1.0.0", "digest": digest_value(_recipe(schema or SCHEMA))},
             "targets": [{"form": "longform", "format": "docx", "profile": "default", "required": True}]}
    pf = tmp / "patch.json"
    pf.write_text(json.dumps(patch, ensure_ascii=False), encoding="utf-8")
    env = run_cli("order", "new", "--legacy", "--root", str(root), "--id", oid, "--title", "参数单",
                  "--from", str(pf), "--at", AT, "--json").envelope()
    assert env["ok"], env
    return rp


def _show(root: Path, oid: str = "po_param-0001") -> dict:
    env = run_cli("order", "params", "show", oid, "--root", str(root), "--json").envelope()
    assert env["ok"], env
    return env["result"]


def test_params_show_effective_defaults_and_table(tmp_path: Path):
    root = tmp_path / "home"
    _setup(tmp_path, root)
    s = _show(root)
    assert s["schema"] == "nf-order-params/1"
    assert s["has_schema"] is True
    # 未显式设：effective = defaults
    assert s["effective"] == {"tone": "formal", "strict": False, "max_words": 1200}
    assert set(s["defaulted"]) == {"tone", "strict", "max_words"}
    assert s["overridden"] == []
    assert len(s["parameters_digest"]) == 64
    assert len(s["schema_digest"]) == 64
    assert s["ok"] is True
    # table 派生自同一 schema
    t = s["table"]
    assert t["schema"] == "nf-param-table/1"
    rows = {r["name"]: r for r in t["rows"]}
    assert set(rows) == {"tone", "max_words", "strict", "headline"}
    assert rows["tone"]["enum"] == ["formal", "friendly"]
    assert rows["max_words"]["constraints"] == {"minimum": 300, "maximum": 5000}
    assert rows["headline"]["has_default"] is False
    assert rows["tone"]["title"] == "语气"


def test_params_set_validates_writes_and_keeps_explicit_only(tmp_path: Path):
    root = tmp_path / "home"
    _setup(tmp_path, root)
    env = run_cli("order", "params", "set", "po_param-0001", "--root", str(root),
                  "--set", "tone=friendly", "--set", "max_words=2000", "--at", AT, "--json").envelope()
    assert env["ok"], env
    order = env["result"]["order"]
    assert order["parameters"] == {"tone": "friendly", "max_words": 2000}
    assert order["parameter_schema_digest"] == _show(root)["schema_digest"]
    s = _show(root)
    assert s["effective"] == {"tone": "friendly", "max_words": 2000, "strict": False}
    assert "strict" in s["defaulted"]
    assert "tone" in s["overridden"]
    # 无效 enum → NF-PARAM-003，值不落盘
    bad = run_cli("order", "params", "set", "po_param-0001", "--root", str(root),
                  "--set", "tone=angry", "--json").envelope()
    assert bad["exit"] == 1 and bad["error"]["code"] == "NF-PARAM-003"
    assert _show(root)["effective"]["tone"] == "friendly"
    # 类型不偷换："5" 不能变 5
    bad2 = run_cli("order", "params", "set", "po_param-0001", "--root", str(root),
                   "--set", "max_words=5", "--json").envelope()
    assert bad2["error"]["code"] == "NF-PARAM-004"
    bad3 = run_cli("order", "params", "set", "po_param-0001", "--root", str(root),
                   "--set", 'max_words="5"', "--json").envelope()
    assert bad3["error"]["code"] == "NF-PARAM-001"
    # --file 全量替换
    f = tmp_path / "p.json"
    f.write_text(json.dumps({"tone": "formal", "strict": True, "headline": "Hello"}), encoding="utf-8")
    env2 = run_cli("order", "params", "set", "po_param-0001", "--root", str(root),
                   "--file", str(f), "--at", AT, "--json").envelope()
    assert env2["ok"], env2
    assert env2["result"]["order"]["parameters"] == {"tone": "formal", "strict": True, "headline": "Hello"}
    # order edit 的 parameters 补丁也走同一 schema
    pf = tmp_path / "badpatch.json"
    pf.write_text(json.dumps({"parameters": {"tone": 5}}), encoding="utf-8")
    e = run_cli("order", "edit", "po_param-0001", "--root", str(root), "--from", str(pf),
                "--json").envelope()
    assert e["exit"] == 1 and e["error"]["code"] == "NF-PARAM-001"


def test_release_freezes_parameters_and_schema_change_is_stale(tmp_path: Path):
    root = tmp_path / "home"
    rp = _setup(tmp_path, root)
    run_cli("order", "params", "set", "po_param-0001", "--root", str(root), "--set", "tone=friendly",
            "--at", AT, "--json").envelope()
    rel = run_cli("order", "release", "po_param-0001", "--root", str(root), "--at", AT, "--json").envelope()
    assert rel["ok"], rel
    # release 后改参数被拒（NS-ORD-002）须 revise
    e = run_cli("order", "params", "set", "po_param-0001", "--root", str(root),
                "--set", "tone=formal", "--json").envelope()
    assert e["exit"] == 3 and e["error"]["code"] == "NF-ORD-002"
    # revise → draft → 改 → release
    assert run_cli("order", "revise", "po_param-0001", "--root", str(root), "--at", AT, "--json").envelope()["ok"]
    ok = run_cli("order", "params", "set", "po_param-0001", "--root", str(root),
                 "--set", "tone=formal", "--at", AT, "--json").envelope()
    assert ok["ok"], ok
    # 改 recipe 的 schema（default 改）→ order 的 schema_digest 变 → release 被 stale 拒
    recipe = json.loads(rp.read_text(encoding="utf-8"))
    recipe["parameter_schema"]["properties"]["max_words"]["default"] = 1300
    rp.write_text(json.dumps(recipe, ensure_ascii=False), encoding="utf-8")
    st = run_cli("order", "release", "po_param-0001", "--root", str(root), "--at", AT, "--json").envelope()
    assert st["exit"] == 1 and st["error"]["code"] == "NF-PARAM-010", st
    # 旧值不被静默重写
    s = _show(root)
    assert s["issues"] and any(i["code"] == "NF-PARAM-010" for i in s["issues"])


def test_params_diff_between_orders_and_revisions(tmp_path: Path):
    root = tmp_path / "home"
    _setup(tmp_path, root)
    run_cli("order", "params", "set", "po_param-0001", "--root", str(root),
            "--set", "tone=friendly", "--set", "max_words=2000", "--at", AT, "--json").envelope()
    # 第二单
    pf = tmp_path / "patch2.json"
    patch = {"inputs": [{"slot": "SLT-01", "uri": "a.md", "digest": D1, "kind": "file"}],
             "recipe": {"id": "rcp-params", "version": "1.0.0", "digest": digest_value(_recipe())},
             "targets": [{"form": "longform", "format": "docx", "profile": "default", "required": True}]}
    pf.write_text(json.dumps(patch, ensure_ascii=False), encoding="utf-8")
    env = run_cli("order", "new", "--legacy", "--root", str(root), "--id", "po_param-0002", "--title", "参数单2",
                  "--from", str(pf), "--at", AT, "--json").envelope()
    assert env["ok"], env
    run_cli("order", "params", "set", "po_param-0002", "--root", str(root),
            "--set", "max_words=2500", "--at", AT, "--json").envelope()
    d = run_cli("order", "params", "diff", "po_param-0001", "po_param-0002", "--root", str(root),
                "--json").envelope()
    assert d["ok"], d
    res = d["result"]
    assert res["schema"] == "nf-order-param-diff/1"
    diff = res["diff"]
    assert diff["schema"] == "nf-param-diff/1"
    assert diff["same"] is False
    names = {c["name"]: c for c in diff["changes"]}
    assert names["max_words"]["kind"] == "changed"
    assert names["max_words"]["old"] == 2000 and names["max_words"]["new"] == 2500
    assert names["tone"]["kind"] == "changed"  # friendly → formal(default)
    assert names["tone"]["new_source"] == "default"
    # 相同单 → 无噪音
    same = run_cli("order", "params", "diff", "po_param-0001", "po_param-0001", "--root", str(root),
                   "--json").envelope()["result"]["diff"]
    assert same["same"] is True and same["changes"] == []
    # 同单 revision 差异
    run_cli("order", "release", "po_param-0001", "--root", str(root), "--at", AT, "--json").envelope()
    run_cli("order", "revise", "po_param-0001", "--root", str(root), "--at", AT, "--json").envelope()
    run_cli("order", "params", "set", "po_param-0001", "--root", str(root),
            "--set", "max_words=3000", "--at", AT, "--json").envelope()
    rd = run_cli("order", "params", "diff", "po_param-0001", "--left-revision", "1", "--root", str(root),
                 "--json").envelope()
    assert rd["ok"], rd
    ch = {c["name"]: c for c in rd["result"]["diff"]["changes"]}
    assert ch["max_words"]["kind"] == "changed"
    assert ch["max_words"]["old"] == 2000 and ch["max_words"]["new"] == 3000


def test_invalid_legacy_parameters_block_can_build_and_dry_run(tmp_path: Path):
    root = tmp_path / "home"
    _setup(tmp_path, root)
    # 直接改文件模拟「旧数据里参数不合法」→ 开跑前一次列全
    p = root / "orders" / "po_param-0001.json"
    doc = json.loads(p.read_text(encoding="utf-8"))
    doc["parameters"] = {"tone": "angry", "max_words": "5", "extra": 1}
    p.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    planfile = tmp_path / "plan.json"
    planfile.write_text(json.dumps({"schema": "nf-assembly-plan/2"}), encoding="utf-8")
    env = run_cli("order", "can-build", "po_param-0001", "--root", str(root), "--plan",
                  str(planfile), "--json").envelope()
    # 参数校验先于 plan 文件/内容检查：直接 NF-PARAM 并一次列全
    assert env["exit"] == 1
    assert env["error"]["code"].startswith("NF-PARAM-")
    assert env["result"] and env["result"].get("schema") == "nf-param-check/1"
    assert len(env["result"]["issues"]) >= 3
    # release 也被拒
    rel = run_cli("order", "release", "po_param-0001", "--root", str(root), "--at", AT, "--json").envelope()
    assert rel["exit"] == 1 and rel["error"]["code"].startswith("NF-PARAM-")
