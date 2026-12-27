"""V7-11 做法组合器 e2e（14 道）。

覆盖 S1–S5：nf-recipe-composition/1 闭合 schema 与真实 nf-recipe/1 钉住；
validate 逐项 path/code/reason/fix（未知 recipe/version、digest 不符、未知端口、类型不匹配、
必填输入未接、重复写入、自环/环、坏 schema、摘要 tamper）且只读；invalid save 零写；
expand 展平带 qualified_id 的子步骤/边/接口（含 recorded recipe 的 derived_from.steps 嵌套）且不执行；
upgrades 对照 <root>/recipes 最新版本/digest 给 upgrade_available + 接口兼容影响、不自动升级；
tamper/verify、CLI 参数/human、性能与既有 CLI 回归、docs §73 / 方案 §10。
"""
from __future__ import annotations

import copy
import hashlib
import json
import shutil
import sys
import time
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from conftest import CLI_DIR, REPO, SCHEMA_DIR, run_cli_inprocess as run_cli

sys.path.insert(0, str(CLI_DIR))
from nf_app import recipe_composition as rc  # noqa: E402
from nf_app.canonical import digest  # noqa: E402
import perf_gate

PLAN = REPO / ".nf-logs" / "plans" / "2026-12-15_V7-11_RECIPE_COMPOSITION_TOP_BENCHMARK.md"
SCHEMA_DIR_RC = SCHEMA_DIR / "recipe-composition"
SCHEMA = SCHEMA_DIR_RC / "nf-recipe-composition.schema.json"
FX = REPO / "app" / "fixtures" / "recipe-composition"
CODES = {c["code"]: c for c in json.loads((SCHEMA_DIR / "error_codes.json").read_text(encoding="utf-8"))["codes"]}
RCP_CODES = [f"NF-RCP-{i:03d}" for i in range(1, 13)]
CHAIN = FX / "valid" / "nf-recipe-composition-chain.json"
SINGLE = FX / "valid" / "nf-recipe-composition-single.json"
RECIPE_SCHEMA = json.loads((SCHEMA_DIR / "nf-recipe.schema.json").read_text(encoding="utf-8"))


def _cli(root: Path, *args: str, human: bool = False):
    prefix = ("recipe-composition", "--root", str(root)) if human else ("--json", "recipe-composition", "--root", str(root))
    return run_cli(*prefix, *args)


def _ok(res) -> dict:
    env = res.envelope()
    assert env["ok"] is True and res.returncode == 0, (env, res.stderr[:800])
    return env["result"]


def _err(res, code: str) -> dict:
    env = res.envelope()
    assert env["ok"] is False and env["error"]["code"] == code, (env, res.stderr[:800])
    assert env["error"].get("message") and env["error"].get("fix"), env
    assert res.returncode == CODES[code]["exit"], (code, res.returncode, CODES[code]["exit"])
    return env


def _read(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def _write_json(path: Path, obj) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, sort_keys=True, indent=2) + "\n", encoding="utf-8")
    return path


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _tree(root: Path) -> dict:
    if not root.exists():
        return {}
    return {p.relative_to(root).as_posix(): _sha(p) for p in sorted(root.rglob("*")) if p.is_file()}


def _root(tmp_path: Path) -> Path:
    root = tmp_path / "root"
    shutil.copytree(FX / "recipes", root / "recipes")
    return root


def _chain() -> dict:
    return _read(CHAIN)


def _sign(doc: dict) -> dict:
    d = copy.deepcopy(doc)
    d.pop("composition_digest", None)
    d["composition_digest"] = digest(d)
    return d


def _redigest(obj: dict, key: str) -> str:
    return digest({k: v for k, v in obj.items() if k != key})


def _recipe(id_: str, version: str = "1.0.0", *, title: str = "小做法", form: str = "longform",
            props: dict | None = None, required: list | None = None,
            output_presets: list | None = None, derived_from: dict | None = None, refs_digest: str = "4" * 64) -> dict:
    doc = {
        "schema": "nf-recipe/1", "id": id_, "version": version, "title": title, "form": form,
        "refs": {
            "pack": {"id": "demo-pack", "version": "1.0.0", "tree": "3" * 64},
            "graph": {"id": f"{id_}-graph", "version": version, "digest": refs_digest},
            "spec": {"id": f"{id_}-spec", "version": version, "digest": "5" * 64},
        },
        "output_presets": output_presets or ["md-default"],
        "parameter_schema": {"type": "object", "additionalProperties": False,
                             "required": required or [], "properties": props or {}},
    }
    if derived_from is not None:
        doc["derived_from"] = derived_from
    return doc


def _validate(root: Path, path: Path):
    res = _cli(root, "validate", "--file", str(path))
    # invalid validate raises the first issue code with result=validation report (ok=false, error non-null)
    return res, res.json()


def _codes(env: dict) -> list[str]:
    return [i["code"] for i in env["result"]["issues"]]


# --------------------------------------------------------------------------- q01
def test_q01_schema_fixtures_help_and_error_codes():
    schema = json.loads(SCHEMA.read_text(encoding="utf-8"))
    Draft202012Validator.check_schema(schema)
    assert schema["$id"] == "https://ninfenz.dev/app/schema/recipe-composition/nf-recipe-composition.schema.json"
    assert schema["additionalProperties"] is False
    for k in ("schema", "id", "name", "version", "inputs", "components", "connections", "outputs", "composition_digest"):
        assert k in schema["required"], k
    assert schema["$defs"]["component"]["additionalProperties"] is False
    assert schema["$defs"]["port"]["additionalProperties"] is False
    assert schema["$defs"]["connection"]["additionalProperties"] is False
    assert schema["$defs"]["exposedOutput"]["additionalProperties"] is False
    assert set(schema["$defs"]["portType"]["enum"]) == set(rc.PORT_TYPES)
    assert "oneOf" in schema["$defs"]["fromSource"]  # component output OR composition input
    assert not (SCHEMA_DIR / "nf-recipe-composition.schema.json").exists()  # 子目录，不改顶层计数
    assert len(list(SCHEMA_DIR.glob("*.schema.json"))) == 383
    for name in ("nf-recipe-composition-validation.schema.json", "nf-recipe-composition-expanded.schema.json",
                 "nf-recipe-composition-upgrades.schema.json", "nf-recipe-composition-verify.schema.json"):
        sub = json.loads((SCHEMA_DIR_RC / name).read_text(encoding="utf-8"))
        Draft202012Validator.check_schema(sub)
        assert sub["additionalProperties"] is False
    # valid fixtures: schema + semantic valid
    valid = sorted((FX / "valid").glob("*.json"))
    assert [p.name for p in valid] == ["nf-recipe-composition-chain.json", "nf-recipe-composition-single.json"]
    for p in valid:
        doc = _read(p)
        Draft202012Validator(schema).validate(doc)
        assert rc.validate_composition(doc, FX) == [], (p.name, rc.validate_composition(doc, FX))
        assert doc["composition_digest"] == _redigest(doc, "composition_digest")
    # recipes in fixture store are real nf-recipe/1 and match pin digests
    rv = Draft202012Validator(RECIPE_SCHEMA)
    for p in sorted((FX / "recipes").glob("*.json")):
        rdoc = _read(p)
        rv.validate(rdoc)
        assert digest(rdoc) == _read(valid[0])["components"][[c["recipe_id"] for c in _read(valid[0])["components"]].index(rdoc["id"])]["recipe_digest"]
    expected = {
        "inv-bad-digest.json": "NF-RCP-009", "inv-extra-field.json": "NF-RCP-001",
        "inv-cycle.json": "NF-RCP-008", "inv-self-loop.json": "NF-RCP-008",
        "inv-digest-mismatch.json": "NF-RCP-003", "inv-duplicate-input.json": "NF-RCP-007",
        "inv-required-missing.json": "NF-RCP-006", "inv-type-mismatch.json": "NF-RCP-005",
        "inv-unknown-port.json": "NF-RCP-004", "inv-unknown-recipe.json": "NF-RCP-002",
    }
    invalid = sorted((FX / "invalid").glob("*.json"))
    assert [p.name for p in invalid] == sorted(expected)
    for p in invalid:
        doc = _read(p)
        issues = rc.validate_composition(doc, FX)
        assert issues and issues[0]["code"] == expected[p.name], (p.name, issues)
        for i in issues:
            assert i["code"] in RCP_CODES and i["path"].startswith("$") and i["reason"] and i["fix"], i
    exits = [1, 1, 3, 1, 1, 1, 1, 1, 3, 2, 1, 3]
    for code, ex in zip(RCP_CODES, exits):
        assert code in CODES and CODES[code]["message"] and CODES[code]["fix"]
        assert CODES[code]["exit"] == ex, (code, CODES[code]["exit"], ex)
    help_text = run_cli("recipe-composition", "--help").stdout
    for token in ("save", "list", "show", "validate", "expand", "upgrades", "verify",
                  "nf-recipe-composition/1", "expanded", "read-only" if False else "store"):
        assert token in help_text, token
    assert "qualified_id" in run_cli("recipe-composition", "expand", "--help").stdout
    assert "upgrade_available" in run_cli("recipe-composition", "upgrades", "--help").stdout
    for sub in ("save", "list", "show", "validate", "expand", "upgrades", "verify"):
        r = run_cli("recipe-composition", sub, "--help")
        assert r.returncode == 0 and sub in r.stdout, (sub, r.returncode, r.stdout[:200])
    assert "--confirm" in run_cli("recipe-composition", "save", "--help").stdout


# --------------------------------------------------------------------------- q02
def test_q02_valid_dag_passes_report_digest_and_all_readonly_zero_write(tmp_path: Path):
    root = _root(tmp_path)
    before = _tree(root)
    res, env = _validate(root, CHAIN)
    assert res.returncode == 0 and env["ok"] is True
    v = env["result"]
    assert v["schema"] == "nf-recipe-composition-validation/1" and v["valid"] is True and v["issues"] == []
    assert v["summary"] == {"components": 3, "connections": 3, "recipes_checked": 3, "error_count": 0, "codes": []}
    assert v["validation_digest"] == _redigest(v, "validation_digest")
    Draft202012Validator(json.loads((SCHEMA_DIR_RC / "nf-recipe-composition-validation.schema.json").read_text(encoding="utf-8"))).validate(v)
    # single component + optional input + composition input connection also passes
    r2, e2 = _validate(root, SINGLE)
    assert r2.returncode == 0 and e2["result"]["valid"] is True
    # all read-only commands: tree bytes identical, no composition dir created
    for args in (("show", "--file", str(CHAIN)), ("expand", "--file", str(CHAIN)),
                 ("upgrades", "--file", str(CHAIN)), ("verify", "--file", str(CHAIN)), ("list",)):
        out = _ok(_cli(root, *args))
        assert out
    assert _tree(root) == before
    assert not (root / "recipe-compositions").exists()
    assert _ok(_cli(root, "list"))["count"] == 0
    assert _tree(root) == before


# --------------------------------------------------------------------------- q03
def test_q03_unknown_component_recipe_or_version_structured_paths(tmp_path: Path):
    root = _root(tmp_path)
    before = _tree(root)
    bad_id = _chain()
    bad_id["id"] = "rcpcomp-q03-missing-recipe"
    bad_id["components"][1]["recipe_id"] = "rcp-missing"
    bad_id = _sign(bad_id)
    p = _write_json(tmp_path / "bad-id.json", bad_id)
    res, env = _validate(root, p)
    assert res.returncode == 1 and env["ok"] is False and env["exit"] == 1
    assert env["result"]["valid"] is False and _codes(env) == ["NF-RCP-002"]
    i = env["result"]["issues"][0]
    assert i["path"] == "$.components[1].recipe_id" and "rcp-missing" in i["reason"] and i["fix"]
    assert "recipes store" in i["reason"]
    bad_ver = _chain()
    bad_ver["id"] = "rcpcomp-q03-missing-version"
    bad_ver["components"][1]["recipe_version"] = "9.9.9"
    bad_ver = _sign(bad_ver)
    p2 = _write_json(tmp_path / "bad-ver.json", bad_ver)
    res2, env2 = _validate(root, p2)
    assert res2.returncode == 1 and _codes(env2) == ["NF-RCP-002"]
    j = env2["result"]["issues"][0]
    assert j["path"] == "$.components[1].recipe_version" and "9.9.9" in j["reason"] and "1.0.0" in j["reason"]
    assert _tree(root) == before


# --------------------------------------------------------------------------- q04
def test_q04_unknown_input_output_ports_and_exposed_output_source(tmp_path: Path):
    root = _root(tmp_path)
    d = _chain()
    d["id"] = "rcpcomp-q04-unknown-ports"
    d["connections"][1]["from"]["port"] = "draftt"     # unknown output port
    d["connections"][2]["to"]["port"] = "finalx"       # unknown input port
    d["connections"].append({"from": {"input": "ghost"}, "to": {"step": "review", "port": "notes"}})
    d["outputs"][0]["from"]["port"] = "nope"           # exposed output unknown source port
    d = _sign(d)
    p = _write_json(tmp_path / "ports.json", d)
    res, env = _validate(root, p)
    assert res.returncode == 1
    issues = env["result"]["issues"]
    # moving the only edge to publish.final to an unknown port also leaves that required input unconnected
    assert all(i["code"] in ("NF-RCP-004", "NF-RCP-006") for i in issues), issues
    assert {i["code"] for i in issues} == {"NF-RCP-004", "NF-RCP-006"}
    paths = {i["path"] for i in issues}
    assert "$.connections[1].from.port" in paths
    assert "$.connections[2].to.port" in paths
    assert "$.connections[3].from.input" in paths
    assert "$.outputs[0].from.port" in paths
    for i in issues:
        assert i["reason"] and i["fix"]
        if i["code"] == "NF-RCP-004":
            assert "已有" in i["reason"]
    # unknown source step and unknown exposed-output step
    d2 = _chain()
    d2["id"] = "rcpcomp-q04-unknown-steps"
    d2["connections"][1]["from"]["step"] = "ghost"
    d2["outputs"][0]["from"]["step"] = "ghost"
    d2 = _sign(d2)
    res2, env2 = _validate(root, _write_json(tmp_path / "steps.json", d2))
    assert res2.returncode == 1
    paths2 = {i["path"] for i in env2["result"]["issues"] if i["code"] == "NF-RCP-004"}
    assert "$.connections[1].from.step" in paths2 and "$.outputs[0].from.step" in paths2


# --------------------------------------------------------------------------- q05
def test_q05_type_mismatch_is_strict_including_exposed_output(tmp_path: Path):
    root = _root(tmp_path)
    d = _chain()
    d["id"] = "rcpcomp-q05-type-mismatch"
    d["components"][2]["inputs"][0]["type"] = "number"   # publish.final now number, source review.reviewed string
    d["outputs"][1]["type"] = "string"                  # exposed score number mismatch
    d = _sign(d)
    p = _write_json(tmp_path / "type.json", d)
    res, env = _validate(root, p)
    assert res.returncode == 1
    issues = env["result"]["issues"]
    assert [i["code"] for i in issues] == ["NF-RCP-005", "NF-RCP-005"], issues
    assert issues[0]["path"] == "$.connections[2]"
    assert "string" in issues[0]["reason"] and "number" in issues[0]["reason"]
    assert issues[1]["path"] == "$.outputs[1].type"
    # integer vs number is also strict (no implicit numeric widening)
    d2 = _chain()
    d2["id"] = "rcpcomp-q05-int-number"
    d2["components"][1]["outputs"][1]["type"] = "integer"
    d2 = _sign(d2)
    res2, env2 = _validate(root, _write_json(tmp_path / "int.json", d2))
    assert res2.returncode == 1 and _codes(env2) == ["NF-RCP-005"]
    assert env2["result"]["issues"][0]["path"] == "$.outputs[1].type"
    # same-type integer passes
    d3 = _chain()
    d3["id"] = "rcpcomp-q05-int-ok"
    d3["components"][1]["outputs"][1]["type"] = "integer"
    d3["outputs"][1]["type"] = "integer"
    d3 = _sign(d3)
    res3, env3 = _validate(root, _write_json(tmp_path / "int-ok.json", d3))
    assert res3.returncode == 0 and env3["result"]["valid"] is True


# --------------------------------------------------------------------------- q06
def test_q06_required_input_unconnected_and_duplicate_input_write(tmp_path: Path):
    root = _root(tmp_path)
    # optional review.notes stays unconnected in the valid chain -> no issue
    res, env = _validate(root, CHAIN)
    assert env["result"]["valid"] is True
    d = _chain()
    d["id"] = "rcpcomp-q06-required-missing"
    d["connections"] = [c for c in d["connections"] if not (c["to"]["step"] == "draft" and c["to"]["port"] == "topic")]
    d = _sign(d)
    res2, env2 = _validate(root, _write_json(tmp_path / "req.json", d))
    assert res2.returncode == 1 and _codes(env2) == ["NF-RCP-006"], _codes(env2)
    i = env2["result"]["issues"][0]
    assert i["path"] == "$.components[0].inputs[0]"
    assert "draft.topic" in i["reason"] and "required 改为 false" in i["fix"]
    # duplicate write to publish.final
    d2 = _chain()
    d2["id"] = "rcpcomp-q06-duplicate"
    d2["connections"].append({"from": {"step": "draft", "port": "draft"}, "to": {"step": "publish", "port": "final"}})
    d2 = _sign(d2)
    res3, env3 = _validate(root, _write_json(tmp_path / "dup.json", d2))
    assert res3.returncode == 1 and _codes(env3) == ["NF-RCP-007"], _codes(env3)
    j = env3["result"]["issues"][0]
    assert j["path"] == "$.connections[3].to" and "$.connections[2]" in j["reason"]
    assert "保留一条" in j["fix"] and "一个输入只能有一个来源" in j["reason"]


# --------------------------------------------------------------------------- q07
def test_q07_cycle_and_self_loop_rejected_valid_dag_passes(tmp_path: Path):
    root = _root(tmp_path)
    res, env = _validate(root, FX / "invalid" / "inv-cycle.json")
    assert res.returncode == 1 and _codes(env) == ["NF-RCP-008"], _codes(env)
    i = env["result"]["issues"][0]
    assert i["path"].startswith("$.connections["), i
    assert "检测到环" in i["reason"] and "->" in i["reason"] and "DAG" in i["fix"]
    res2, env2 = _validate(root, FX / "invalid" / "inv-self-loop.json")
    assert res2.returncode == 1 and _codes(env2) == ["NF-RCP-008"]
    assert "自环" in env2["result"]["issues"][0]["reason"]
    assert "DAG" in env2["result"]["issues"][0]["fix"]
    # valid chain is a DAG and has no 008
    assert not any(x["code"] == "NF-RCP-008" for x in rc.validate_composition(_chain(), root))


# --------------------------------------------------------------------------- q08
def test_q08_invalid_save_zero_write_then_valid_save_list_show_idempotent(tmp_path: Path):
    root = _root(tmp_path)
    before = _tree(root)
    invalid = tmp_path / "invalid-type.json"
    bad = _chain()
    bad["id"] = "rcpcomp-q08-bad-type"
    bad["components"][2]["inputs"][0]["type"] = "number"
    _write_json(invalid, _sign(bad))
    # missing --confirm -> NF-RCP-011, zero write
    _err(_cli(root, "save", str(invalid)), "NF-RCP-011")
    assert _tree(root) == before and not (root / "recipe-compositions").exists()
    # invalid content with --confirm -> domain code, zero write / no dir
    res = _cli(root, "save", str(invalid), "--confirm")
    env = _err(res, "NF-RCP-005")
    assert env["result"]["written"] is False and env["result"]["validation"]["valid"] is False
    assert _tree(root) == before and not (root / "recipe-compositions").exists()
    # cycle/unknown-recipe/digest tamper also zero-write with their own first code
    for fname, code in (("inv-cycle.json", "NF-RCP-008"), ("inv-unknown-recipe.json", "NF-RCP-002"),
                        ("inv-bad-digest.json", "NF-RCP-009"), ("inv-extra-field.json", "NF-RCP-001")):
        _err(_cli(root, "save", str(FX / "invalid" / fname), "--confirm"), code)
        assert _tree(root) == before, fname
    # valid file but no --confirm -> zero write
    _err(_cli(root, "save", str(CHAIN)), "NF-RCP-011")
    assert _tree(root) == before
    recipe_hashes = {p.name: _sha(p) for p in (root / "recipes").glob("*.json")}
    saved = _ok(_cli(root, "save", str(CHAIN), "--confirm"))
    assert saved["status"] == "saved" and saved["composition_id"] == "rcpcomp-demo-chain"
    sp = root / "recipe-compositions" / "rcpcomp-demo-chain.json"
    assert sp.is_file() and Path(saved["path"]) == sp
    assert _read(sp) == _chain()
    assert {p.name: _sha(p) for p in (root / "recipes").glob("*.json")} == recipe_hashes
    snap = _tree(root)
    again = _ok(_cli(root, "save", str(CHAIN), "--confirm"))
    assert again["status"] == "already" and _tree(root) == snap
    # existing id with different content -> NF-RCP-012 exit3 zero write, no overwrite
    changed = _chain()
    changed["name"] = "改了名字但同 id"
    _write_json(tmp_path / "changed.json", _sign(changed))
    _err(_cli(root, "save", str(tmp_path / "changed.json"), "--confirm"), "NF-RCP-012")
    assert _tree(root) == snap and _read(sp) == _chain()
    # list/show/verify stored
    listed = _ok(_cli(root, "list"))
    assert listed["count"] == 1 and listed["list_digest"] == _redigest(listed, "list_digest")
    e = listed["compositions"][0]
    assert e["id"] == "rcpcomp-demo-chain" and e["valid"] is True and e["component_count"] == 3
    assert e["connection_count"] == 3 and e["codes"] == [] and e["path"] == "recipe-compositions/rcpcomp-demo-chain.json"
    shown = _ok(_cli(root, "show", "rcpcomp-demo-chain"))
    assert shown["schema"] == "nf-recipe-composition-show/1" and shown["valid"] is True
    assert shown["composition"] == _chain() and shown["recomputed_digest"] == _chain()["composition_digest"]
    verified = _ok(_cli(root, "verify", "rcpcomp-demo-chain"))
    assert verified["verified"] is True
    assert _tree(root) == snap


# --------------------------------------------------------------------------- q09
def test_q09_expand_flattens_qualified_steps_edges_interfaces_stable_digest_no_execute(tmp_path: Path):
    root = _root(tmp_path)
    before = _tree(root)
    ex = _ok(_cli(root, "expand", "--file", str(CHAIN)))
    Draft202012Validator(json.loads((SCHEMA_DIR_RC / "nf-recipe-composition-expanded.schema.json").read_text(encoding="utf-8"))).validate(ex)
    assert ex["schema"] == "nf-recipe-composition-expanded/1" and ex["executes"] is False
    assert ex["composition_id"] == "rcpcomp-demo-chain" and ex["composition_version"] == 1
    assert len(ex["steps"]) == 3 and [s["ordinal"] for s in ex["steps"]] == [1, 2, 3]
    assert [s["qualified_id"] for s in ex["steps"]] == [
        "rcpcomp-demo-chain.draft", "rcpcomp-demo-chain.review", "rcpcomp-demo-chain.publish"]
    draft, review, publish = ex["steps"]
    assert draft["recipe"] == {"id": "rcp-draft", "version": "1.0.0", "digest": _chain()["components"][0]["recipe_digest"],
                               "title": "起稿小做法", "form": "longform", "output_presets": ["md-default"],
                               "parameters": [{"name": "brief", "type": "string", "required": True},
                                              {"name": "tone", "type": "string", "required": False}]}
    assert review["recipe"]["form"] == "report" and publish["recipe"]["output_presets"] == ["md-default"]
    assert [p["name"] for p in draft["inputs"]] == ["topic"] and draft["inputs"][0]["required"] is True
    assert [p["name"] for p in draft["outputs"]] == ["draft"]
    assert draft["recipe_steps"] == [] and draft["recipe_steps_source"] == "none"
    # edges preserve connection order with qualified ids and composition_input kind
    assert len(ex["edges"]) == 3
    assert ex["edges"][0]["kind"] == "composition_input"
    assert ex["edges"][0]["from"] == {"input": "brief"}
    assert ex["edges"][0]["to"] == {"step": "draft", "qualified_step": "rcpcomp-demo-chain.draft", "port": "topic"}
    assert ex["edges"][1]["kind"] == "component_output"
    assert ex["edges"][1]["from"] == {"step": "draft", "qualified_step": "rcpcomp-demo-chain.draft", "port": "draft"}
    assert ex["edges"][1]["to"]["qualified_step"] == "rcpcomp-demo-chain.review"
    assert ex["inputs"][0]["name"] == "brief" and ex["inputs"][0]["required"] is True
    assert ex["inputs"][0]["consumed_by"] == [{"step": "draft", "qualified_step": "rcpcomp-demo-chain.draft", "port": "topic"}]
    o = {x["name"]: x for x in ex["outputs"]}
    assert o["url"]["from"] == {"step": "publish", "qualified_step": "rcpcomp-demo-chain.publish", "port": "url",
                                "recipe_id": "rcp-publish", "recipe_version": "1.0.0"}
    assert o["score"]["from"]["recipe_id"] == "rcp-review" and o["score"]["type"] == "number"
    # stable digest, no timestamp/absolute path, recomputable
    ex2 = _ok(_cli(root, "expand", "--file", str(CHAIN)))
    assert ex == ex2
    assert ex["expanded_digest"] == _redigest(ex, "expanded_digest")
    # a recorded recipe (nf-recipe/1 derived_from.steps) exposes nested qualified substeps
    rec_recipe = _recipe(
        "rcp-recorded", "1.0.0", title="录制做法", props={"brief": {"type": "string"}}, required=["brief"],
        derived_from={"kind": "recipe-recording", "recording_id": "rec_" + "a" * 16,
                      "recording_digest": "b" * 64, "base_state_digest": "c" * 64,
                      "steps": [{"seq": 1, "id": "rst_001", "action": "slot.set", "label": "填要点",
                                 "status": "kept", "after_digest": "d" * 64}]})
    Draft202012Validator(RECIPE_SCHEMA).validate(rec_recipe)
    _write_json(root / "recipes" / "rcp-recorded.v1.json", rec_recipe)
    d = _chain()
    d["id"] = "rcpcomp-q09-recorded"
    d["components"] = [{"step_id": "solo", "recipe_id": "rcp-recorded", "recipe_version": "1.0.0",
                        "recipe_digest": digest(rec_recipe), "inputs": [{"name": "topic", "type": "string", "required": False}],
                        "outputs": [{"name": "draft", "type": "string"}]}]
    d["connections"] = [{"from": {"input": "brief"}, "to": {"step": "solo", "port": "topic"}}]
    d["outputs"] = [{"name": "draft", "type": "string", "from": {"step": "solo", "port": "draft"}}]
    p = _write_json(tmp_path / "recorded-comp.json", _sign(d))
    ex3 = _ok(_cli(root, "expand", "--file", str(p)))
    s3 = ex3["steps"][0]
    assert s3["qualified_id"] == "rcpcomp-q09-recorded.solo"
    assert s3["recipe_steps_source"] == "derived_from.steps" and len(s3["recipe_steps"]) == 1
    rs = s3["recipe_steps"][0]
    assert rs["qualified_id"] == "rcpcomp-q09-recorded.solo.rst_001"
    assert rs["id"] == "rst_001" and rs["action"] == "slot.set" and rs["label"] == "填要点" and rs["status"] == "kept"
    # invalid composition cannot expand; code is first issue, no execution output
    _err(_cli(root, "expand", "--file", str(FX / "invalid" / "inv-type-mismatch.json")), "NF-RCP-005")
    # expand is read-only (recipes/valid unchanged by expand calls)
    assert {k: v for k, v in _tree(root).items() if k in before} == before


# --------------------------------------------------------------------------- q10
def test_q10_upgrade_available_old_new_interface_impact_never_auto_upgrades(tmp_path: Path):
    root = _root(tmp_path)
    _ok(_cli(root, "save", str(CHAIN), "--confirm"))
    sp = root / "recipe-compositions" / "rcpcomp-demo-chain.json"
    snap = _tree(root)
    base = _ok(_cli(root, "upgrades", "rcpcomp-demo-chain"))
    Draft202012Validator(json.loads((SCHEMA_DIR_RC / "nf-recipe-composition-upgrades.schema.json").read_text(encoding="utf-8"))).validate(base)
    assert base["up_to_date"] is True and base["auto_upgrade"] is False
    assert base["summary"] == {"total": 3, "ok": 3, "upgrade_available": 0, "breaking": 0, "compatible": 0}
    assert all(c["status"] == "ok" and c["upgrade_available"] is False and c["interface"]["changes"] == [] for c in base["components"])
    assert _tree(root) == snap
    # add real store recipes: rcp-review 2.0.0 with breaking parameter changes; rcp-publish 1.1.0 compatible addition
    old_pinned = {c["step_id"]: c for c in _chain()["components"]}
    review_v2 = _recipe("rcp-review", "2.0.0", title="审阅小做法 2.0", form="report",
                        props={"draft": {"type": "object"}, "audience": {"type": "string", "enum": ["general", "expert"]}},
                        required=["draft", "audience"], output_presets=["report-default", "review-pack"],
                        refs_digest="9" * 64)
    publish_v11 = _recipe("rcp-publish", "1.1.0", title="发布小做法 1.1", form="longform",
                          props={"final": {"type": "string"}, "channel": {"type": "string"}},
                          required=["final"], output_presets=["md-default", "web"],
                          refs_digest="8" * 64)
    for r in (review_v2, publish_v11):
        Draft202012Validator(RECIPE_SCHEMA).validate(r)
        _write_json(root / "recipes" / f"{r['id']}.{r['version']}.json", r)
    after_store = _tree(root)
    up = _ok(_cli(root, "upgrades", "rcpcomp-demo-chain"))
    Draft202012Validator(json.loads((SCHEMA_DIR_RC / "nf-recipe-composition-upgrades.schema.json").read_text(encoding="utf-8"))).validate(up)
    assert up["up_to_date"] is False and up["auto_upgrade"] is False
    assert up["summary"] == {"total": 3, "ok": 1, "upgrade_available": 2, "breaking": 1, "compatible": 1}, up["summary"]
    by = {c["step_id"]: c for c in up["components"]}
    rv = by["review"]
    assert rv["status"] == "upgrade_available" and rv["upgrade_available"] is True and rv["digest_changed"] is True
    assert rv["pinned"] == {"version": "1.0.0", "digest": old_pinned["review"]["recipe_digest"]}
    assert rv["latest"] == {"version": "2.0.0", "digest": digest(review_v2)}
    assert rv["latest"]["digest"] != rv["pinned"]["digest"]
    assert rv["implementation_changed"] is True
    iv = rv["interface"]
    assert iv["compatible"] is False and iv["breaking"] is True
    assert "nf-recipe/1" in iv["basis"] and "parameter_schema" in iv["basis"]
    ch = {c["code"]: c for c in iv["changes"]}
    assert {"param_removed", "required_param_added", "param_type_changed", "output_preset_added"} <= set(ch), set(ch)
    assert ch["param_removed"]["impact"] == "breaking" and ch["param_removed"]["path"] == "$.parameter_schema.properties.depth"
    assert ch["required_param_added"]["impact"] == "breaking" and "audience" in ch["required_param_added"]["reason"]
    assert ch["param_type_changed"]["impact"] == "breaking"
    assert ch["param_type_changed"]["old"] == "string" and ch["param_type_changed"]["new"] == "object"
    assert ch["output_preset_added"]["impact"] == "compatible" and ch["output_preset_added"]["new"] == "review-pack"
    assert all(c["path"].startswith("$.") and c["reason"] for c in iv["changes"])
    pub = by["publish"]
    assert pub["status"] == "upgrade_available" and pub["interface"]["compatible"] is True and pub["interface"]["breaking"] is False
    pch = {c["code"]: c for c in pub["interface"]["changes"]}
    assert "param_added" in pch and pch["param_added"]["impact"] == "compatible"
    assert "output_preset_added" in pch and pch["output_preset_added"]["new"] == "web"
    assert pub["latest"]["version"] == "1.1.0" and old_pinned["publish"]["recipe_digest"] != digest(publish_v11)
    assert by["draft"]["status"] == "ok" and by["draft"]["upgrade_available"] is False
    assert up["upgrades_digest"] == _redigest(up, "upgrades_digest")
    # never auto-upgrades or rewrites: stored composition, pinned v1 digest and recipe files untouched
    assert sp.read_bytes() == json.dumps(_chain(), ensure_ascii=False, sort_keys=True, indent=2).encode() + b"\n"
    assert _read(sp) == _chain()
    assert _read(sp)["components"][1]["recipe_version"] == "1.0.0"
    assert {k: v for k, v in _tree(root).items() if k in after_store} == after_store
    # validation still passes pinned old versions; verify pinned digest passes
    assert _ok(_cli(root, "validate", "rcpcomp-demo-chain"))["valid"] is True
    assert _ok(_cli(root, "verify", "rcpcomp-demo-chain"))["verified"] is True


# --------------------------------------------------------------------------- q11
def test_q11_up_to_date_and_already_latest_stay_ok_unrelated_versions_ignored(tmp_path: Path):
    root = _root(tmp_path)
    base = _ok(_cli(root, "upgrades", "--file", str(CHAIN)))
    assert base["up_to_date"] is True and base["summary"]["ok"] == 3 and base["summary"]["upgrade_available"] == 0
    assert base["auto_upgrade"] is False and base["upgrades_digest"] == _redigest(base, "upgrades_digest")
    assert all(c["interface"] == {"basis": rc.BASIS, "compatible": True, "breaking": False, "changes": []}
               for c in base["components"])
    # add versions of an unrelated recipe id: no component references it -> still up to date
    _write_json(root / "recipes" / "rcp-unrelated.9.4.2.json",
                _recipe("rcp-unrelated", "9.4.2", props={"x": {"type": "string"}}))
    still = _ok(_cli(root, "upgrades", "--file", str(CHAIN)))
    assert still["up_to_date"] is True and still["summary"] == base["summary"]
    assert [c["latest"] for c in still["components"]] == [c["latest"] for c in base["components"]]
    # create v2 then a composition pinned at v2: it is already latest -> ok (not upgrade_available)
    review_v2 = _recipe("rcp-review", "2.0.0", title="审阅 2.0", form="report",
                        props={"draft": {"type": "string"}}, required=["draft"], output_presets=["report-default"])
    _write_json(root / "recipes" / "rcp-review.2.0.0.json", review_v2)
    d = _chain()
    d["id"] = "rcpcomp-q11-pinned-latest"
    d["components"][1]["recipe_version"] = "2.0.0"
    d["components"][1]["recipe_digest"] = digest(review_v2)
    d["components"][1]["inputs"] = [{"name": "draft", "type": "string", "required": True}]
    d["components"][1]["outputs"] = [{"name": "reviewed", "type": "string"}]
    d["connections"] = [c for c in d["connections"] if c["to"]["step"] != "review"]
    d["connections"].insert(1, {"from": {"step": "draft", "port": "draft"}, "to": {"step": "review", "port": "draft"}})
    d["connections"][2] = {"from": {"step": "review", "port": "reviewed"}, "to": {"step": "publish", "port": "final"}}
    d["outputs"] = [{"name": "url", "type": "string", "from": {"step": "publish", "port": "url"}}]
    p = _write_json(tmp_path / "latest.json", _sign(d))
    latest = _ok(_cli(root, "upgrades", "--file", str(p)))
    comp = {c["step_id"]: c for c in latest["components"]}["review"]
    assert comp["status"] == "ok" and comp["upgrade_available"] is False and comp["digest_changed"] is False
    assert comp["pinned"] == comp["latest"] == {"version": "2.0.0", "digest": digest(review_v2)}
    assert comp["interface"]["changes"] == [] and comp["interface"]["compatible"] is True
    assert latest["up_to_date"] is True


# --------------------------------------------------------------------------- q12
def test_q12_tamper_verify_and_pinned_recipe_digest_fail_closed(tmp_path: Path):
    root = _root(tmp_path)
    _ok(_cli(root, "save", str(CHAIN), "--confirm"))
    sp = root / "recipe-compositions" / "rcpcomp-demo-chain.json"
    snap = _tree(root)
    v = _ok(_cli(root, "verify", "rcpcomp-demo-chain"))
    Draft202012Validator(json.loads((SCHEMA_DIR_RC / "nf-recipe-composition-verify.schema.json").read_text(encoding="utf-8"))).validate(v)
    assert v["schema"] == "nf-recipe-composition-verify/1" and v["verified"] is True
    assert v["checks"] == {"schema": True, "digest": True, "semantics": True, "pinned_recipes": True}
    assert v["pinned_recipes_checked"] == 3 and v["issues"] == []
    assert v["composition_digest"] == _chain()["composition_digest"] == v["recomputed_digest"]
    assert v["verify_digest"] == _redigest(v, "verify_digest")
    assert _tree(root) == snap
    # 1) content changed without recomputing composition_digest -> NF-RCP-009 exit3, result report has checks
    t1 = _chain()
    t1["components"][2]["inputs"][0]["type"] = "number"
    p1 = _write_json(tmp_path / "tamper-digest.json", t1)
    env = _err(_cli(root, "verify", "--file", str(p1)), "NF-RCP-009")
    rep = env["result"]
    assert rep["verified"] is False and rep["checks"]["digest"] is False and rep["checks"]["schema"] is True
    assert any(i["code"] == "NF-RCP-009" and i["path"] == "$.composition_digest" for i in rep["issues"])
    assert rep["verify_digest"] == _redigest(rep, "verify_digest")
    # 2) digest recomputed after changing pinned recipe_digest -> NF-RCP-003 exit3 (pinned recipe mismatch)
    t2 = _chain()
    t2["id"] = "rcpcomp-q12-pin-tamper"
    t2["components"][0]["recipe_digest"] = "0" * 64
    t2 = _sign(t2)
    p2 = _write_json(tmp_path / "tamper-pin.json", t2)
    env2 = _err(_cli(root, "verify", "--file", str(p2)), "NF-RCP-003")
    rep2 = env2["result"]
    assert rep2["checks"]["digest"] is True and rep2["checks"]["pinned_recipes"] is False
    assert any(i["code"] == "NF-RCP-003" and i["path"] == "$.components[0].recipe_digest" for i in rep2["issues"])
    # 3) tamper stored file on disk -> verify/show/expand fail closed (009), no writes
    raw = sp.read_bytes()
    disk = _read(sp)
    disk["name"] = "篡改的存储组合"
    _write_json(sp, disk)
    before_disk = _tree(root)
    _err(_cli(root, "verify", "rcpcomp-demo-chain"), "NF-RCP-009")
    _err(_cli(root, "show", "rcpcomp-demo-chain"), "NF-RCP-009")
    _err(_cli(root, "expand", "rcpcomp-demo-chain"), "NF-RCP-009")
    assert _tree(root) == before_disk
    sp.write_bytes(raw)
    # 4) tamper real recipe store file -> pinned digest mismatch NF-RCP-003; restore
    rp = root / "recipes" / "rcp-draft.v1.json"
    rraw = rp.read_bytes()
    rdoc = _read(rp)
    rdoc["title"] = "被改的起稿做法"
    _write_json(rp, rdoc)
    env4 = _err(_cli(root, "verify", "rcpcomp-demo-chain"), "NF-RCP-003")
    assert env4["result"]["checks"]["pinned_recipes"] is False
    assert any(i["code"] == "NF-RCP-003" for i in env4["result"]["issues"])
    rp.write_bytes(rraw)
    assert _ok(_cli(root, "verify", "rcpcomp-demo-chain"))["verified"] is True
    # 5) missing file -> NF-RCP-010 exit2; malformed JSON -> NF-RCP-001 exit1
    _err(_cli(root, "verify", "--file", str(tmp_path / "nope.json")), "NF-RCP-010")
    (tmp_path / "bad.json").write_text("{not json", encoding="utf-8")
    _err(_cli(root, "validate", "--file", str(tmp_path / "bad.json")), "NF-RCP-001")


# --------------------------------------------------------------------------- q13
def test_q13_cli_usage_human_output_and_no_execution_surface(tmp_path: Path):
    root = _root(tmp_path)
    # usage errors
    _err(_cli(root, "validate"), "NF-RCP-011")
    _err(_cli(root, "validate", "rcpcomp-demo-chain", "--file", str(CHAIN)), "NF-RCP-011")
    _err(_cli(root, "show", "not-a-composition"), "NF-RCP-010")
    _err(_cli(root, "show", "rcpcomp-nope"), "NF-RCP-010")
    _err(_cli(root, "show", "--file", str(tmp_path / "missing.json")), "NF-RCP-010")
    _err(_cli(root, "save"), "NF-RCP-011")
    _err(_cli(root, "save", str(tmp_path / "missing.json"), "--confirm"), "NF-RCP-010")
    # human output paths
    h = _cli(root, "validate", str(CHAIN), human=True)
    assert h.returncode == 0 and "valid=True" in h.stdout and "issues=0" in h.stdout
    hi = _cli(root, "validate", str(FX / "invalid" / "inv-type-mismatch.json"), human=True)
    # human error mode: first issue code + message + fix + path on stderr; complete report JSON on stdout
    assert hi.returncode == 1 and "NF-RCP-005" in hi.stderr and "修复:" in hi.stderr and "位置:" in hi.stderr
    assert "valid" in hi.stdout and "false" in hi.stdout and "NF-RCP-005" in hi.stdout
    hx = _cli(root, "expand", str(CHAIN), human=True)
    assert hx.returncode == 0 and "rcpcomp-demo-chain.draft" in hx.stdout and "executes=false" in hx.stdout
    hu = _cli(root, "upgrades", str(CHAIN), human=True)
    assert hu.returncode == 0 and "up_to_date=True" in hu.stdout and "auto_upgrade=false" in hu.stdout
    hv = _cli(root, "verify", str(CHAIN), human=True)
    assert hv.returncode == 0 and "verified=True" in hv.stdout
    _ok(_cli(root, "save", str(CHAIN), "--confirm"))
    hl = _cli(root, "list", human=True)
    assert hl.returncode == 0 and "rcpcomp-demo-chain" in hl.stdout
    hs = _cli(root, "show", "rcpcomp-demo-chain", human=True)
    assert hs.returncode == 0 and "rcpcomp-demo-chain" in hs.stdout and "rcp-publish@1.0.0" in hs.stdout
    # root with no compositions: list empty zero write
    empty = tmp_path / "empty"
    empty.mkdir()
    el = _ok(_cli(empty, "list"))
    assert el["count"] == 0 and el["compositions"] == [] and el["list_digest"] == _redigest(el, "list_digest")
    assert not (empty / "recipe-compositions").exists()
    # no execution/upgrade-apply surface in module; expand declares executes=false
    for name in ("execute_composition", "run_composition", "apply_upgrades", "upgrade_composition", "execute", "run_recipe"):
        assert not hasattr(rc, name), name
    ex = _ok(_cli(root, "expand", "rcpcomp-demo-chain"))
    assert ex["executes"] is False
    # only save writes; no export/apply/write on other API
    assert hasattr(rc, "save_composition") and not hasattr(rc, "write_composition")


# --------------------------------------------------------------------------- q14
def test_q14_docs_plan_perf_and_existing_cli_regression(tmp_path: Path):
    _perf_env = perf_gate.preflight()
    perf_results: list = []
    cli_text = (REPO / "app" / "docs" / "CLI.md").read_text(encoding="utf-8")
    assert "## 73." in cli_text and "nf recipe-composition" in cli_text
    for token in ("nf-recipe-composition/1", "save", "list", "show", "validate", "expand", "upgrades", "verify",
                  "qualified_id", "upgrade_available", "parameter_schema", "只读", "NF-RCP-003", "NF-RCP-009",
                  "Studio", "test_v7_11_e2e.py"):
        assert token in cli_text, token
    plan_text = PLAN.read_text(encoding="utf-8")
    assert "V7-11" in plan_text and "## 10." in plan_text
    for token in ("S1", "S2", "S3", "S4", "S5", "test_v7_11_e2e.py"):
        assert token in plan_text, token
    # perf: 40 components / 40 connections chain against real recipe store
    root = _root(tmp_path)
    draft_digest = _chain()["components"][0]["recipe_digest"]
    d = {
        "schema": "nf-recipe-composition/1", "id": "rcpcomp-q14-perf", "name": "40 组件链性能", "version": 1,
        "inputs": [{"name": "brief", "type": "string", "required": True}],
        "components": [{"step_id": f"s{i:02d}", "recipe_id": "rcp-draft", "recipe_version": "1.0.0",
                        "recipe_digest": draft_digest,
                        "inputs": [{"name": "topic", "type": "string", "required": True}],
                        "outputs": [{"name": "draft", "type": "string"}]} for i in range(40)],
        "connections": ([{"from": {"input": "brief"}, "to": {"step": "s00", "port": "topic"}}]
                        + [{"from": {"step": f"s{i:02d}", "port": "draft"}, "to": {"step": f"s{i + 1:02d}", "port": "topic"}}
                           for i in range(39)]),
        "outputs": [{"name": "final", "type": "string", "from": {"step": "s39", "port": "draft"}}],
    }
    d = _sign(d)
    p = _write_json(tmp_path / "perf.json", d)
    t0 = time.perf_counter()
    v = rc.build_validation(d, root)
    elapsed_v = time.perf_counter() - t0
    assert v["valid"] is True and v["summary"]["components"] == 40 and v["summary"]["connections"] == 40
    perf_results.append(perf_gate.check_samples("v7_11_e2e.elapsed_v.max", budget_ms=2000.0, metric="max", samples_ms=[(elapsed_v) * 1000.0], environment=_perf_env))
    t1 = time.perf_counter()
    ex = rc.build_expansion(d, root)
    elapsed_e = time.perf_counter() - t1
    assert len(ex["steps"]) == 40 and len(ex["edges"]) == 40
    assert ex["steps"][0]["qualified_id"] == "rcpcomp-q14-perf.s00" and ex["steps"][-1]["ordinal"] == 40
    assert ex["expanded_digest"] == _redigest(ex, "expanded_digest")
    perf_results.append(perf_gate.check_samples("v7_11_e2e.elapsed_e.max", budget_ms=2000.0, metric="max", samples_ms=[(elapsed_e) * 1000.0], environment=_perf_env))
    t2 = time.perf_counter()
    up = rc.build_upgrades(d, root)
    elapsed_u = time.perf_counter() - t2
    assert up['up_to_date'] is True and up['summary']['total'] == 40, elapsed_u
    perf_results.append(perf_gate.check_samples("v7_11_e2e.elapsed_u.max", budget_ms=2000.0, metric="max", samples_ms=[(elapsed_u) * 1000.0], environment=_perf_env))
    t3 = time.perf_counter()
    cli_res = _cli(root, "validate", "--file", str(p))
    elapsed_cli = time.perf_counter() - t3
    assert cli_res.returncode == 0, elapsed_cli
    perf_results.append(perf_gate.check_samples("v7_11_e2e.elapsed_cli.max", budget_ms=10000.0, metric="max", samples_ms=[(elapsed_cli) * 1000.0], environment=_perf_env))
    # existing CLI surface regression: help still works, old error codes/schema count intact
    assert run_cli("recipe", "--help").returncode == 0
    assert "card" in run_cli("recipe", "--help").stdout and "start" in run_cli("recipe", "--help").stdout
    assert run_cli("order-timeline", "--help").returncode == 0
    assert run_cli("production-template", "--help").returncode == 0
    for code in ("NF-OTL-001", "NF-PTM-001", "NF-OCH-001"):
        assert code in CODES
    assert len(list(SCHEMA_DIR.glob("*.schema.json"))) == 383
    # docs plan evidence records the actual run command
    assert "python -X utf8 -m pytest app/tests/test_v7_11_e2e.py -q" in plan_text
    perf_gate.enforce(perf_results)
