"""V7-13 条件路由（nf-conditional-route/1）e2e（14 道）。

覆盖 S1–S5：闭合 schema（route/decision/validation/test/verify/show/list）与真实 nf-recipe store 引用；
配置校验（rule id/order 唯一、未知 field/op、operator 与字段类型、空 all/any、矛盾/不可达、坏 choose/default）
path/fix 且坏零写；求值按 order 升序首个匹配，facts language/length/domain/has_data/custom.*；
trace 逐规则/逐条件 matched+reason；default 兜底 default_used=true；无匹配且无 default → NF-CR-008 明确失败；
test cases expected_choice 逐例 pass/fail（漏分支 actual=no_match fail）；save --confirm 幂等/不同内容拒绝覆盖；
tamper route_digest → NF-CR-003；CLI 7 子命令、human、tamper、性能、docs §75/方案 §10、回归。
"""
from __future__ import annotations

import copy
import hashlib
import json
import subprocess
import sys
import time
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from conftest import CLI_DIR, REPO, SCHEMA_DIR, run_cli_inprocess as run_cli

sys.path.insert(0, str(CLI_DIR))
from nf_app import conditional_route as cr  # noqa: E402
from nf_app.canonical import digest  # noqa: E402
import perf_gate

PLAN = REPO / ".nf-logs" / "plans" / "2026-12-15_V7-13_CONDITIONAL_ROUTING_TOP_BENCHMARK.md"
SCHEMA_DIR_CR = SCHEMA_DIR / "conditional-route"
ROUTE_SCHEMA = SCHEMA_DIR_CR / "nf-conditional-route.schema.json"
DECISION_SCHEMA = SCHEMA_DIR_CR / "nf-conditional-route-decision.schema.json"
VALIDATION_SCHEMA = SCHEMA_DIR_CR / "nf-conditional-route-validation.schema.json"
TEST_SCHEMA = SCHEMA_DIR_CR / "nf-conditional-route-test-report.schema.json"
VERIFY_SCHEMA = SCHEMA_DIR_CR / "nf-conditional-route-verify.schema.json"
SHOW_SCHEMA = SCHEMA_DIR_CR / "nf-conditional-route-show.schema.json"
LIST_SCHEMA = SCHEMA_DIR_CR / "nf-conditional-route-list.schema.json"
FX = REPO / "app" / "fixtures" / "conditional-route"
CODES = {c["code"]: c for c in json.loads((SCHEMA_DIR / "error_codes.json").read_text(encoding="utf-8"))["codes"]}
CR_CODES = [f"NF-CR-{i:03d}" for i in range(1, 10)]
CR_EXITS = [1, 1, 3, 1, 2, 1, 3, 2, 1]
VALID_DEMO = FX / "valid" / "cr-language-route.json"
VALID_NODEF = FX / "valid" / "cr-no-default.json"
CASES_DEMO = FX / "cases" / "demo-cases.json"
CASES_NODEF = FX / "cases" / "no-default-cases.json"
CASES_MISS = FX / "cases" / "miss-cases.json"


def _cli(root: Path, *args: str, human: bool = False):
    prefix = ("conditional-route", "--root", str(root)) if human else ("--json", "conditional-route", "--root", str(root))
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
    (root / "recipes").mkdir(parents=True, exist_ok=True)
    for p in (FX / "recipes").glob("*.json"):
        (root / "recipes" / p.name).write_bytes(p.read_bytes())
    return root


def _redigest(obj: dict, key: str) -> str:
    return digest({k: v for k, v in obj.items() if k != key})


def _sign(obj: dict, key: str = "route_digest") -> dict:
    obj[key] = digest({k: v for k, v in obj.items() if k != key})
    return obj


def _demo() -> dict:
    return copy.deepcopy(_read(VALID_DEMO))


def _nodef() -> dict:
    return copy.deepcopy(_read(VALID_NODEF))


def _mut(fn) -> dict:
    d = _demo()
    fn(d)
    return _sign(d)


def _js(obj) -> str:
    return json.dumps(obj, ensure_ascii=True)


def _validate_schema(path: Path, obj) -> None:
    Draft202012Validator(json.loads(path.read_text(encoding="utf-8"))).validate(obj)


# --------------------------------------------------------------------------- q01
def test_q01_schemas_fixtures_help_and_error_codes():
    schema = json.loads(ROUTE_SCHEMA.read_text(encoding="utf-8"))
    Draft202012Validator.check_schema(schema)
    assert schema["$id"] == "https://ninfenz.dev/app/schema/conditional-route/nf-conditional-route.schema.json"
    assert schema["additionalProperties"] is False
    for k in ("schema", "id", "name", "version", "rules", "default", "created", "by", "route_digest"):
        assert k in schema["required"], k
    for k in ("rule", "condition", "compare", "allCond", "anyCond", "notCond", "choose", "hex64"):
        assert k in schema["$defs"], k
    for k in ("rule", "compare", "allCond", "anyCond", "notCond", "choose"):
        assert schema["$defs"][k]["additionalProperties"] is False, k
    assert set(schema["$defs"]["choose"]["properties"]) == {"branch", "recipe_id", "recipe_version", "recipe_digest"}
    assert not (SCHEMA_DIR / "nf-conditional-route.schema.json").exists()  # 子目录，不改顶层 schema 计数
    assert len(list(SCHEMA_DIR.glob("*.schema.json"))) == 383
    for path in (DECISION_SCHEMA, VALIDATION_SCHEMA, TEST_SCHEMA, VERIFY_SCHEMA, SHOW_SCHEMA, LIST_SCHEMA):
        sub = json.loads(path.read_text(encoding="utf-8"))
        Draft202012Validator.check_schema(sub)
        assert sub["additionalProperties"] is False, path.name
        assert sub["$id"].startswith("https://ninfenz.dev/app/schema/conditional-route/"), path.name
    # valid fixtures: schema + semantics valid, digest 复算
    valid = sorted((FX / "valid").glob("*.json"))
    assert [p.name for p in valid] == ["cr-language-route.json", "cr-no-default.json"]
    for p in valid:
        doc = _read(p)
        Draft202012Validator(schema).validate(doc)
        assert cr.validate_route(doc, FX) == [], (p.name, cr.validate_route(doc, FX))
        assert doc["route_digest"] == cr.route_digest(doc)
    demo = _read(VALID_DEMO)
    assert demo["id"] == "cr_language_route" and demo["version"] == 1 and len(demo["rules"]) == 3
    assert demo["rules"][0]["choose"]["recipe_digest"] == digest(_read(FX / "recipes" / "rcp-variant-demo.v1.0.0.json"))
    nodef = _read(VALID_NODEF)
    assert nodef["default"] is None
    # invalid fixtures → 预期首 issue code + path/fix
    expected = {
        "inv-bad-choose.json": "NF-CR-002", "inv-bad-default.json": "NF-CR-001", "inv-bad-digest.json": "NF-CR-003",
        "inv-contradiction.json": "NF-CR-002", "inv-duplicate-rule.json": "NF-CR-002", "inv-empty-all.json": "NF-CR-001",
        "inv-extra-field.json": "NF-CR-001", "inv-type-mismatch.json": "NF-CR-002",
        "inv-unknown-field.json": "NF-CR-002", "inv-unknown-op.json": "NF-CR-002",
    }
    invalid = sorted((FX / "invalid").glob("*.json"))
    assert [p.name for p in invalid] == sorted(expected)
    for p in invalid:
        doc = _read(p)
        issues = cr.validate_route(doc, FX)
        assert issues and issues[0]["code"] == expected[p.name], (p.name, issues)
        for i in issues:
            assert i["code"] in CR_CODES and i["path"].startswith("$") and i["reason"] and i["fix"], i
    # error codes registered with exits
    for code, ex in zip(CR_CODES, CR_EXITS):
        assert code in CODES and CODES[code]["message"] and CODES[code]["fix"]
        assert CODES[code]["exit"] == ex, (code, CODES[code]["exit"], ex)
    all_codes = [c["code"] for c in json.loads((SCHEMA_DIR / "error_codes.json").read_text(encoding="utf-8"))["codes"]]
    assert len(all_codes) == len(set(all_codes))
    # help: 7 子命令 + tokens
    top_help = run_cli("conditional-route", "--help").stdout
    for token in ("save", "list", "show", "validate", "evaluate", "test", "verify", "nf-conditional-route/1", "no_match", "default", "trace"):
        assert token in top_help, token
    flat_all = "".join(top_help.split())
    for sub in ("save", "list", "show", "validate", "evaluate", "test", "verify"):
        r = run_cli("conditional-route", sub, "--help")
        assert r.returncode == 0 and sub in r.stdout, (sub, r.returncode, r.stdout[:200])
        flat_all += "".join(r.stdout.split())
    for token in ("--confirm", "route_digest", "--facts-json", "--facts-file", "--cases", "expected_choice", "no_match", "NF-CR-008", "NF-CR-009"):
        assert token in flat_all, token
    assert "--confirm" in run_cli("conditional-route", "save", "--help").stdout


# --------------------------------------------------------------------------- q02
def test_q02_valid_policy_evaluates_by_language_length_domain_and_has_data(tmp_path: Path):
    root = _root(tmp_path)
    res = _ok(_cli(root, "save", str(VALID_DEMO), "--confirm"))
    assert res["status"] == "created" and res["written"] is True and res["route_id"] == "cr_language_route"
    # language + length → short-en
    d1 = _ok(_cli(root, "evaluate", "cr_language_route", "--facts-json", _js({"language": "en", "length": 300, "domain": "general", "has_data": True})))
    _validate_schema(DECISION_SCHEMA, d1)
    assert d1["status"] == "matched" and d1["matched"] is True and d1["default_used"] is False and d1["no_match"] is False
    assert d1["matched_rule_id"] == "short-en" and d1["chosen"]["branch"] == "short-en"
    assert d1["chosen"]["recipe_id"] == "rcp-variant-demo" and d1["chosen"]["recipe_version"] == "1.0.0"
    assert d1["resolved_target"] == {"recipe_id": "rcp-variant-demo", "version": "1.0.0",
                                     "digest": digest(_read(root / "recipes" / "rcp-variant-demo.v1.0.0.json"))}
    assert d1["route_id"] == "cr_language_route" and d1["route_digest"] == _read(root / "conditional-routes" / "cr_language_route.json")["route_digest"]
    assert d1["facts_digest"] == digest(d1["facts"]) and d1["decision_digest"] == _redigest(d1, "decision_digest")
    assert d1["trace"][0]["rule_id"] == "short-en" and d1["rules_evaluated"] == 1 and d1["rules_total"] == 3
    assert d1["not_evaluated_rule_ids"] == ["legal-domain", "no-data"]
    # domain + has_data → legal-domain (language=zh, length long → first rule fails)
    d2 = _ok(_cli(root, "evaluate", "cr_language_route", "--facts-json", _js({"language": "zh", "length": 5000, "domain": "legal", "has_data": True})))
    _validate_schema(DECISION_SCHEMA, d2)
    assert d2["matched_rule_id"] == "legal-domain" and d2["chosen"]["branch"] == "legal-data"
    assert d2["resolved_target"]["recipe_id"] == "rcp-variant-other" and d2["resolved_target"]["version"] == "1.0.0"
    # has_data false / missing → no-data rule
    d3 = _ok(_cli(root, "evaluate", "cr_language_route", "--facts-json", _js({"language": "zh", "length": 50, "domain": "general", "has_data": False})))
    assert d3["matched_rule_id"] == "no-data" and d3["chosen"] == {"branch": "collect-data"}
    assert d3["resolved_target"] is None
    d4 = _ok(_cli(root, "evaluate", "cr_language_route", "--facts-json", _js({"language": "zh"})))
    assert d4["matched_rule_id"] == "no-data" and d4["chosen"]["branch"] == "collect-data"
    # medical long → no rule → default
    d5 = _ok(_cli(root, "evaluate", "cr_language_route", "--facts-json", _js({"language": "zh", "length": 5000, "domain": "medical", "has_data": True})))
    assert d5["status"] == "default" and d5["default_used"] is True and d5["matched"] is False
    assert d5["matched_rule_id"] is None and d5["chosen"] == {"branch": "long-default", "recipe_id": "rcp-variant-demo"}
    assert d5["resolved_target"]["recipe_id"] == "rcp-variant-demo"
    assert d5["rules_evaluated"] == 3 and [t["rule_id"] for t in d5["trace"]] == ["short-en", "legal-domain", "no-data"]
    # evaluate 只读：store 字节不变
    snap = _tree(root)
    _ok(_cli(root, "evaluate", "cr_language_route", "--facts-json", _js({"language": "en", "length": 1})))
    assert _tree(root) == snap


# --------------------------------------------------------------------------- q03
def test_q03_unknown_field_unknown_op_type_mismatch_and_bad_choose_paths_fix_zero_write(tmp_path: Path):
    root = _root(tmp_path)
    cases = []

    def uf(d):
        d["rules"][0]["when"]["all"][0]["field"] = "lang"
    cases.append((uf, "NF-CR-002", ".rules[0].when.all[0].field", "lang"))
    def uo(d):
        d["rules"][0]["when"]["all"][0]["op"] = "regex"
    cases.append((uo, "NF-CR-002", ".rules[0].when.all[0].op", "regex"))
    def tm(d):
        d["rules"][0]["when"]["all"][1]["value"] = "800"
    cases.append((tm, "NF-CR-002", ".rules[0].when.all[1].value", "800"))
    def tm2(d):
        d["rules"][1]["choose"] = {"branch": "x", "recipe_id": "rcp-variant-other", "recipe_digest": "0" * 64}
    cases.append((tm2, "NF-CR-002", ".rules[1].choose.recipe_digest", "recipe_digest"))
    def tm3(d):
        d["rules"][0]["when"]["all"][0]["op"] = "gt"
    cases.append((tm3, "NF-CR-002", ".rules[0].when.all[0].op", "gt"))
    def bc(d):
        d["rules"][0]["choose"]["recipe_id"] = "rcp-does-not-exist"
    cases.append((bc, "NF-CR-002", ".rules[0].choose.recipe_id", "rcp-does-not-exist"))
    for mutate, code, suffix, word in cases:
        doc = _mut(mutate)
        issues = cr.validate_route(doc, root)
        assert issues and issues[0]["code"] == code, (suffix, issues)
        got = issues[0]
        assert got["path"].startswith("$") and got["path"].endswith(suffix), (suffix, got)
        assert got["reason"] and got["fix"] and word in got["reason"], got
        report = cr.build_validation(doc, root)
        _validate_schema(VALIDATION_SCHEMA, report)
        assert report["valid"] is False and report["validation_digest"] == _redigest(report, "validation_digest")
        # save 零写（不建 conditional-routes 目录、不写任何文件）
        with pytest.raises(Exception) as ei:
            cr.save_route(root, doc, confirm=True)
        assert getattr(ei.value, "code", None) == code
        assert not (root / "conditional-routes").exists(), suffix
    # CLI validate 对 inline 文件给 code+path+fix，exit 1
    bad = _mut(bc)
    badp = _write_json(tmp_path / "bad-route.json", bad)
    env = _err(_cli(root, "validate", "--file", str(badp)), "NF-CR-002")
    assert env["result"]["valid"] is False and any(i["path"].endswith(".choose.recipe_id") for i in env["result"]["issues"])
    snap = _tree(root)
    _err(_cli(root, "save", str(badp), "--confirm"), "NF-CR-002")
    assert _tree(root) == snap and not (root / "conditional-routes").exists()


# --------------------------------------------------------------------------- q04
def test_q04_duplicate_rule_order_bad_default_empty_combinators_contradiction_and_unreachable(tmp_path: Path):
    root = _root(tmp_path)

    def expect(doc, code, suffix, word=None):
        issues = cr.validate_route(doc, root)
        assert issues and issues[0]["code"] == code, (suffix, issues)
        assert issues[0]["path"].endswith(suffix) or issues[0]["path"] in ("$.default", "$.rules[1].when"), (suffix, issues[0])
        if word:
            assert word in issues[0]["reason"], issues[0]
        return issues

    # rule id 重复
    expect(_mut(lambda d: d["rules"][1].__setitem__("id", "short-en")), "NF-CR-002", ".rules[1].id", "重复")
    # order 重复
    expect(_mut(lambda d: d["rules"][1].__setitem__("order", 10)), "NF-CR-002", ".rules[1].order", "order")
    # 空 all / 空 any → 结构 NF-CR-001
    expect(_mut(lambda d: d["rules"][0].__setitem__("when", {"all": []})), "NF-CR-001", ".when")
    expect(_mut(lambda d: d["rules"][0].__setitem__("when", {"any": []})), "NF-CR-001", ".when")
    # 未知组合键/多余字段 → 001
    d = _demo(); d["rules"][0]["when"]["all"][0]["extra"] = 1
    expect(d, "NF-CR-001", ".when")
    # 坏 choose: 只有 recipe_version 没有 recipe_id → 001（schema anyOf 要求 branch 或 recipe_id）
    expect(_mut(lambda d: d["rules"][0].__setitem__("choose", {"recipe_version": "1.0.0"})), "NF-CR-001", ".choose")
    # 坏 choose: branch + 未知 version → 002；default 缺 recipe_id 只有 digest → 001
    expect(_mut(lambda d: d["rules"][0]["choose"].__setitem__("recipe_version", "9.9.9")), "NF-CR-002", ".rules[0].choose.recipe_version")
    expect(_mut(lambda d: d.__setitem__("default", {"recipe_digest": "0" * 64})), "NF-CR-001", ".default")
    # 坏 default recipe_id → 002 路径 $.default.recipe_id
    d = _mut(lambda d: d.__setitem__("default", {"branch": "x", "recipe_id": "rcp-nope"}))
    issues = expect(d, "NF-CR-002", "$.default.recipe_id")
    assert issues[0]["path"] == "$.default.recipe_id"
    # choose 两者都有合法 branch+recipe 允许；branch-only 允许
    ok = _mut(lambda d: d["rules"][1].__setitem__("choose", {"branch": "only-branch"}))
    assert cr.validate_route(ok, root) == []
    # 条件矛盾：eq 不同值 / eq+ne / in 全被 not_in 排除 / 数值范围空
    eqeq = _mut(lambda d: d["rules"][0]["when"].__setitem__("all", [
        {"field": "domain", "op": "eq", "value": "legal"}, {"field": "domain", "op": "eq", "value": "finance"}]))
    expect(eqeq, "NF-CR-002", "rules[0].when.all[1]", "矛盾")
    eqne = _mut(lambda d: d["rules"][0]["when"].__setitem__("all", [
        {"field": "domain", "op": "eq", "value": "legal"}, {"field": "domain", "op": "ne", "value": "legal"}]))
    expect(eqne, "NF-CR-002", "", "矛盾")
    inout = _mut(lambda d: d["rules"][0]["when"].__setitem__("all", [
        {"field": "language", "op": "in", "value": ["en", "de"]}, {"field": "language", "op": "not_in", "value": ["en", "de", "fr"]}]))
    expect(inout, "NF-CR-002", "", "矛盾")
    rng = _mut(lambda d: d["rules"][0]["when"].__setitem__("all", [
        {"field": "length", "op": "gt", "value": 100}, {"field": "length", "op": "lt", "value": 50}]))
    expect(rng, "NF-CR-002", "", "矛盾")
    # not(eq) 归一为 ne 后与 eq 冲突
    notc = _mut(lambda d: d["rules"][0]["when"].__setitem__("all", [
        {"field": "domain", "op": "eq", "value": "legal"}, {"not": {"field": "domain", "op": "eq", "value": "legal"}}]))
    expect(notc, "NF-CR-002", "rules[0].when.all[1]", "矛盾")
    # 不可达：后一条 when 与前一条 canonical 完全相同 → 002 path rules[1].when reason 含 不可达
    dupwhen = _mut(lambda d: d["rules"][1].__setitem__("when", copy.deepcopy(d["rules"][0]["when"])))
    issues = cr.validate_route(dupwhen, root)
    assert any(i["code"] == "NF-CR-002" and i["path"] == "$.rules[1].when" and "不可达" in i["reason"] for i in issues), issues
    # all of above: save 零写
    for doc in (eqeq, eqne, dupwhen, d):
        with pytest.raises(Exception) as ei:
            cr.save_route(root, doc, confirm=True)
        assert getattr(ei.value, "code", None) in ("NF-CR-001", "NF-CR-002")
    assert not (root / "conditional-routes").exists()


# --------------------------------------------------------------------------- q05
def test_q05_all_any_not_condition_ast_truth_and_tree():
    cond = {"all": [
        {"field": "language", "op": "eq", "value": "en"},
        {"any": [{"field": "length", "op": "lt", "value": 100}, {"field": "domain", "op": "eq", "value": "legal"}]},
        {"not": {"field": "has_data", "op": "eq", "value": True}},
    ]}
    base = {"language": "en", "length": 50, "domain": "general", "has_data": False}
    node = cr._eval_condition(cond, base, "when")
    assert node["kind"] == "all" and node["matched"] is True
    assert [r["kind"] for r in node["results"]] == ["compare", "any", "not"]
    assert node["results"][1]["results"][0]["matched"] is True and node["results"][1]["results"][1]["matched"] is False
    assert node["results"][2]["matched"] is True and node["results"][2]["results"][0]["matched"] is False
    leaves = cr._leaves(node, [])
    assert len(leaves) == 4 and all(c["kind"] == "compare" and c["reason"] for c in leaves)
    assert [c["path"] for c in leaves] == ["when.all[0]", "when.all[1].any[0]", "when.all[1].any[1]", "when.all[2].not"]
    # language 不满足 → all false
    f1 = dict(base, language="zh")
    assert cr._eval_condition(cond, f1, "when")["matched"] is False
    # any 第二支满足 → all true
    f2 = dict(base, length=500, domain="legal")
    assert cr._eval_condition(cond, f2, "when")["matched"] is True
    # any 两支都不满足 → all false，reason 指明 all 未全部满足
    n2 = cr._eval_condition(cond, dict(base, length=500), "when")
    assert n2["matched"] is False and "all" in n2["reason"]
    # not 子条件 true → all false
    f3 = dict(base, has_data=True)
    assert cr._eval_condition(cond, f3, "when")["matched"] is False
    # any 根
    anyroot = {"any": [{"field": "language", "op": "eq", "value": "zh"}, {"field": "has_data", "op": "exists"}]}
    assert cr._eval_condition(anyroot, {"has_data": False}, "when")["matched"] is True
    assert cr._eval_condition(anyroot, {"language": "en"}, "when")["matched"] is False
    # not 根
    notroot = {"not": {"field": "domain", "op": "in", "value": ["legal", "medical"]}}
    n = cr._eval_condition(notroot, {"domain": "general"}, "when")
    assert n["matched"] is True and n["results"][0]["matched"] is False
    assert cr._eval_condition(notroot, {"domain": "legal"}, "when")["matched"] is False
    # 缺字段在 all 下 false、在 not 下 true
    assert cr._eval_condition({"field": "has_data", "op": "eq", "value": True}, {}, "when")["matched"] is False
    assert cr._eval_condition({"not": {"field": "has_data", "op": "eq", "value": True}}, {}, "when")["matched"] is True


# --------------------------------------------------------------------------- q06
def test_q06_boundary_operators_in_ne_in_not_in_contains_exists_gt_gte_lt_lte():
    def ev(cond, facts):
        return cr._eval_condition(cond, facts, "when")

    def cmp(field, op, value=None, facts=None):
        c = {"field": field, "op": op}
        if value is not None:
            c["value"] = value
        return ev(c, facts or {})["matched"]

    # gt/gte/lt/lte 边界（严格/非严格）
    assert cmp("length", "gt", 100, {"length": 100}) is False
    assert cmp("length", "gt", 100, {"length": 101}) is True
    assert cmp("length", "gte", 100, {"length": 100}) is True
    assert cmp("length", "gte", 100, {"length": 99}) is False
    assert cmp("length", "lt", 100, {"length": 99}) is True
    assert cmp("length", "lt", 100, {"length": 100}) is False
    assert cmp("length", "lte", 100, {"length": 100}) is True
    assert cmp("length", "lte", 100, {"length": 101}) is False
    # eq/ne 严格类型
    assert cmp("language", "eq", "en", {"language": "en"}) is True
    assert cmp("language", "ne", "en", {"language": "zh"}) is True
    assert cmp("language", "ne", "en", {"language": "en"}) is False
    assert cmp("has_data", "eq", True, {"has_data": True}) is True
    assert cmp("has_data", "eq", True, {"has_data": False}) is False
    # in / not_in / contains
    assert cmp("language", "in", ["en", "de"], {"language": "de"}) is True
    assert cmp("language", "in", ["en", "de"], {"language": "fr"}) is False
    assert cmp("language", "not_in", ["en", "de"], {"language": "fr"}) is True
    assert cmp("language", "not_in", ["en", "de"], {"language": "en"}) is False
    assert cmp("domain", "contains", "legal", {"domain": "legal-review"}) is True
    assert cmp("domain", "contains", "legal", {"domain": "finance"}) is False
    # exists：存在且非 null；缺字段 false
    assert cmp("has_data", "exists", None, {"has_data": False}) is True
    assert cmp("has_data", "exists", None, {}) is False
    assert cmp("custom.tone", "exists", None, {"custom.tone": "formal"}) is True
    assert cmp("custom.tone", "exists", None, {}) is False
    # 缺字段：非 exists 比较一律 false 且 reason 含 缺失
    n = ev({"field": "length", "op": "gt", "value": 100}, {})
    assert n["matched"] is False and "缺失" in n["reason"] and n["fact_present"] is False
    # 自定义事实比较：字符串/整数/布尔
    assert cmp("custom.tone", "eq", "formal", {"custom.tone": "formal"}) is True
    assert cmp("custom.score", "gte", 80, {"custom.score": 80}) is True
    assert cmp("custom.flag", "eq", True, {"custom.flag": True}) is True
    # 自定义事实类型不匹配 → false 且 reason 类型不匹配（不抛错）
    n2 = ev({"field": "custom.score", "op": "gt", "value": 5}, {"custom.score": "high"})
    assert n2["matched"] is False and ("类型" in n2["reason"] or "整数" in n2["reason"])
    # 内置 has_data eq 1 被语义校验拒绝（boolean vs integer）
    assert cr._check_compare({"field": "has_data", "op": "eq", "value": 1}, "$.x")[0]["code"] == "NF-CR-002"
    # 语义：eq/ne 用 in 才可数组；exists 不接受 value；contains 只接受字符串；ordered 只接受整数
    assert cr._check_compare({"field": "language", "op": "eq", "value": ["en"]}, "$.x")[0]["code"] == "NF-CR-002"
    assert cr._check_compare({"field": "language", "op": "exists", "value": True}, "$.x")[0]["code"] == "NF-CR-002"
    assert cr._check_compare({"field": "domain", "op": "contains", "value": 1}, "$.x")[0]["code"] == "NF-CR-002"
    assert cr._check_compare({"field": "length", "op": "gt", "value": "100"}, "$.x")[0]["code"] == "NF-CR-002"
    assert cr._check_compare({"field": "language", "op": "in", "value": []}, "$.x")[0]["code"] == "NF-CR-002"


# --------------------------------------------------------------------------- q07
def test_q07_rule_order_first_match_and_not_evaluated_trace(tmp_path: Path):
    root = _root(tmp_path)
    doc = {
        "schema": "nf-conditional-route/1", "id": "cr_order-test", "name": "顺序测试", "version": 1,
        "rules": [
            {"id": "late", "order": 20, "when": {"field": "length", "op": "gte", "value": 100},
             "choose": {"branch": "late-branch"}},
            {"id": "first", "order": 10, "when": {"all": [{"field": "language", "op": "eq", "value": "en"},
                                                          {"field": "length", "op": "gte", "value": 100}]},
             "choose": {"branch": "first-branch"}},
            {"id": "never", "order": 30, "when": {"field": "domain", "op": "eq", "value": "legal"},
             "choose": {"branch": "never-branch"}},
        ],
        "default": None, "created": "2026-12-19T00:00:00+08:00", "by": "tester",
    }
    _sign(doc)
    assert cr.validate_route(doc, root) == []
    rp = _write_json(tmp_path / "order-route.json", doc)
    res = _ok(_cli(root, "evaluate", "--file", str(rp), "--facts-json", _js({"language": "en", "length": 120})))
    _validate_schema(DECISION_SCHEMA, res)
    # 数组第 0 条不是先；按 order 升序：first(order10) 先命中
    assert res["matched_rule_id"] == "first" and res["chosen"]["branch"] == "first-branch"
    assert [t["rule_id"] for t in res["trace"]] == ["first"]
    assert res["rules_evaluated"] == 1 and res["not_evaluated_rule_ids"] == ["late", "never"]
    t = res["trace"][0]
    assert t["rule_order"] == 10 and t["matched"] is True and "first" in t["reason"]
    assert [c["field"] for c in t["condition_results"]] == ["language", "length"]
    assert all(c["matched"] is True for c in t["condition_results"])
    assert t["condition_tree"]["kind"] == "all" and len(t["condition_tree"]["results"]) == 2
    # language 不满足（但 length 满足）→ first 不命中，late 命中
    res2 = _ok(_cli(root, "evaluate", "--file", str(rp), "--facts-json", _js({"language": "zh", "length": 120})))
    assert res2["matched_rule_id"] == "late" and res2["chosen"]["branch"] == "late-branch"
    assert [x["rule_id"] for x in res2["trace"]] == ["first", "late"]
    assert res2["not_evaluated_rule_ids"] == ["never"]
    t0 = res2["trace"][0]
    assert [c["matched"] for c in t0["condition_results"]] == [False, True]
    assert "zh" in t0["condition_results"][0]["reason"] and "120" in t0["condition_results"][1]["reason"]
    # 都不命中且无 default → NF-CR-008
    env = _err(_cli(root, "evaluate", "--file", str(rp), "--facts-json", _js({"language": "zh", "length": 1, "domain": "other"})), "NF-CR-008")
    assert [x["rule_id"] for x in env["result"]["trace"]] == ["first", "late", "never"]
    assert env["result"]["not_evaluated_rule_ids"] == []


# --------------------------------------------------------------------------- q08
def test_q08_trace_and_reason_show_which_rule_and_each_condition_result(tmp_path: Path):
    root = _root(tmp_path)
    doc, _src = cr.load_target(root, file_path=str(VALID_DEMO))
    # 命中 short-en：trace 每个 compare 有 matched/reason/fact_value
    d = cr.evaluate_route(root, file_path=str(VALID_DEMO),
                          facts={"language": "en", "length": 300, "domain": "general", "has_data": True})
    _validate_schema(DECISION_SCHEMA, d)
    tr = d["trace"]
    assert len(tr) == 1 and tr[0]["rule_id"] == "short-en"
    conds = tr[0]["condition_results"]
    assert [c["field"] for c in conds] == ["language", "length"]
    assert [c["op"] for c in conds] == ["eq", "lte"] and [c["matched"] for c in conds] == [True, True]
    assert [c["fact_value"] for c in conds] == ["en", 300]
    assert all(c["reason"] and c["path"].startswith("when.") for c in conds)
    assert "language eq" in conds[0]["reason"] and '"en"' in conds[0]["reason"]
    assert "length lte 800" in conds[1]["reason"] and "300" in conds[1]["reason"]
    # 未命中规则：逐条 trace，reason 说明哪个条件失败
    d2 = cr.evaluate_route(root, file_path=str(VALID_DEMO),
                           facts={"language": "zh", "length": 5000, "domain": "medical", "has_data": True})
    _validate_schema(DECISION_SCHEMA, d2)
    assert [t["rule_id"] for t in d2["trace"]] == ["short-en", "legal-domain", "no-data"]
    assert all(t["matched"] is False and t["reason"] and "未命中" in t["reason"] for t in d2["trace"])
    c0 = d2["trace"][0]["condition_results"]
    assert [c["matched"] for c in c0] == [False, False]
    assert "zh" in c0[0]["reason"] and "5000" in c0[1]["reason"]
    c1 = d2["trace"][1]["condition_results"]
    assert [c["matched"] for c in c1] == [False, True]  # domain legal false, has_data true
    assert '"medical"' in c1[0]["reason"]
    c2 = d2["trace"][2]["condition_tree"]
    assert c2["kind"] == "not" and c2["results"][0]["matched"] is True and c2["matched"] is False
    # trace 内所有 condition 结果 reason 非空 + matched 是 bool
    for t in d2["trace"]:
        assert t["condition_results"]
        for c in t["condition_results"]:
            assert isinstance(c["matched"], bool) and isinstance(c["reason"], str) and c["reason"]
    # default decision reason 明确 default_used 与 default 标签
    assert d2["default_used"] is True and "default" in d2["reason"] and "long-default" in d2["reason"]


# --------------------------------------------------------------------------- q09
def test_q09_default_used_marked_with_resolved_target_and_digest(tmp_path: Path):
    root = _root(tmp_path)
    facts = {"language": "zh", "length": 5000, "domain": "medical", "has_data": True}
    d = cr.evaluate_route(root, file_path=str(VALID_DEMO), facts=facts)
    _validate_schema(DECISION_SCHEMA, d)
    assert d["status"] == "default" and d["default_used"] is True and d["matched"] is False and d["no_match"] is False
    assert d["matched_rule_id"] is None and d["chosen"] == _read(VALID_DEMO)["default"]
    assert d["resolved_target"] == {"recipe_id": "rcp-variant-demo", "version": "1.0.0",
                                    "digest": digest(_read(root / "recipes" / "rcp-variant-demo.v1.0.0.json"))}
    assert d["trace"] and all(t["matched"] is False for t in d["trace"])
    assert d["rules_evaluated"] == d["rules_total"] == 3 and d["not_evaluated_rule_ids"] == []
    assert d["decision_digest"] == _redigest(d, "decision_digest")
    # CLI evaluate default 仍 exit 0 ok=true
    r = _ok(_cli(root, "evaluate", "--file", str(VALID_DEMO), "--facts-json", _js(facts)))
    assert r["decision_digest"] == d["decision_digest"]
    assert r["facts_digest"] == digest(facts)
    # 修改 facts 会改变 facts_digest/decision_digest
    d2 = cr.evaluate_route(root, file_path=str(VALID_DEMO), facts=dict(facts, length=6000))
    assert d2["facts_digest"] != d["facts_digest"] and d2["decision_digest"] != d["decision_digest"]


# --------------------------------------------------------------------------- q10
def test_q10_no_default_no_match_explicit_failure_not_first_rule(tmp_path: Path):
    root = _root(tmp_path)
    facts = {"language": "fr", "length": 500, "domain": "general", "custom.tone": "casual"}
    with pytest.raises(Exception) as ei:
        cr.evaluate_route(root, file_path=str(VALID_NODEF), facts=facts)
    err = ei.value
    assert getattr(err, "code", None) == "NF-CR-008"
    res = err.result
    _validate_schema(DECISION_SCHEMA, res)
    assert res["status"] == "no_match" and res["no_match"] is True and res["chosen"] is None
    assert res["matched_rule_id"] is None and res["matched"] is False and res["default_used"] is False
    assert res["matched_rule_id"] != "tiny-en"  # 不静默选第一条
    assert [t["rule_id"] for t in res["trace"]] == ["tiny-en", "tone-route"]
    assert all(t["matched"] is False for t in res["trace"])
    assert "no_match" in res["reason"] and res["decision_digest"] == _redigest(res, "decision_digest")
    # CLI：ok=false、error.code=NF-CR-008、exit 2、result 带完整 decision；零写
    snap = _tree(root)
    env = _err(_cli(root, "evaluate", "--file", str(VALID_NODEF), "--facts-json", _js(facts)), "NF-CR-008")
    _validate_schema(DECISION_SCHEMA, env["result"])
    assert env["result"]["no_match"] is True and env["result"]["chosen"] is None
    assert env["error"]["fix"] and "default" in env["error"]["fix"]
    assert _tree(root) == snap
    # 同 route 若有 default 则不会 no_match（fixture cr_language_route 覆盖）
    ok = _ok(_cli(root, "evaluate", "--file", str(VALID_DEMO), "--facts-json", _js({"language": "fr", "has_data": True})))
    assert ok["default_used"] is True
    # default 缺键 → 结构 001
    d = _nodef(); d.pop("default"); _sign(d)
    assert cr.validate_route(d, root)[0]["code"] == "NF-CR-001"


# --------------------------------------------------------------------------- q11
def test_q11_choose_recipe_target_must_exist_and_broken_target_fails_closed(tmp_path: Path):
    root = _root(tmp_path)
    # 缺 recipe → 002 path choose.recipe_id；缺 version → 002；digest 错 → 002（均 sign 后）
    d = _mut(lambda d: d["rules"][0].__setitem__("choose", {"branch": "x", "recipe_id": "rcp-nope"}))
    issues = cr.validate_route(d, root)
    assert issues[0]["code"] == "NF-CR-002" and issues[0]["path"] == "$.rules[0].choose.recipe_id"
    assert "不存在" in issues[0]["reason"]
    d = _mut(lambda d: d["rules"][0]["choose"].__setitem__("recipe_version", "7.7.7"))
    issues = cr.validate_route(d, root)
    assert issues[0]["code"] == "NF-CR-002" and issues[0]["path"] == "$.rules[0].choose.recipe_version"
    d = _mut(lambda d: d["rules"][0]["choose"].__setitem__("recipe_digest", "f" * 64))
    issues = cr.validate_route(d, root)
    assert issues[0]["code"] == "NF-CR-002" and issues[0]["path"] == "$.rules[0].choose.recipe_digest"
    # 正确 recipe_digest + version 的 fixture 合法
    assert cr.validate_route(_demo(), root) == []
    # save 合法 route 后破坏 store：删除 recipe → evaluate fail-closed（不静默选择）
    cr.save_route(root, _demo(), confirm=True)
    rtarget = root / "recipes" / "rcp-variant-other.v1.0.0.json"
    backup = rtarget.read_bytes()
    rtarget.unlink()
    facts = {"language": "zh", "length": 5000, "domain": "legal", "has_data": True}
    with pytest.raises(Exception) as ei:
        cr.evaluate_route(root, ref="cr_language_route", facts=facts)
    assert getattr(ei.value, "code", None) == "NF-CR-002"
    assert any("rcp-variant-other" in i["reason"] for i in ei.value.result["issues"])
    env = _err(_cli(root, "evaluate", "cr_language_route", "--facts-json", _js(facts)), "NF-CR-002")
    assert env["result"]["written"] is False
    # 恢复 recipe → evaluate 重新成功
    rtarget.write_bytes(backup)
    ok = _ok(_cli(root, "evaluate", "cr_language_route", "--facts-json", _js(facts)))
    assert ok["matched_rule_id"] == "legal-domain" and ok["resolved_target"]["recipe_id"] == "rcp-variant-other"
    # 只决定目标：不存在执行/运行/写 recipe 的 API
    for name in ("execute_route", "run_route", "apply_route", "execute_branch", "run_branch", "write_recipe", "save_recipe"):
        assert not hasattr(cr, name), name
    for name in ("save_route", "list_routes", "show_route", "evaluate_route", "test_route", "verify_route",
                 "build_validation", "validate_route"):
        assert callable(getattr(cr, name)), name


# --------------------------------------------------------------------------- q12
def test_q12_trial_cases_pass_fail_report_no_match_is_failure_and_readonly(tmp_path: Path):
    root = _root(tmp_path)
    cr.save_route(root, _demo(), confirm=True)
    snap = _tree(root)
    # 全部通过
    rep = _ok(_cli(root, "test", "cr_language_route", "--cases", str(CASES_DEMO)))
    _validate_schema(TEST_SCHEMA, rep)
    assert rep["total"] == 4 and rep["passed"] == 4 and rep["failed"] == 0 and rep["all_passed"] is True
    assert rep["failed_cases"] == [] and rep["report_digest"] == _redigest(rep, "report_digest")
    cases = {c["name"]: c for c in rep["cases"]}
    assert cases["短英文"]["actual_choice"] == "short-en" and cases["短英文"]["actual_rule_id"] == "short-en"
    assert cases["短英文"]["default_used"] is False and cases["短英文"]["passed"] is True and cases["短英文"]["mismatch_path"] is None
    assert cases["法律领域有数据"]["actual_choice"] == "legal-data" and cases["法律领域有数据"]["actual_rule_id"] == "legal-domain"
    assert cases["医疗领域长文走默认"]["actual_choice"] == "long-default" and cases["医疗领域长文走默认"]["actual_rule_id"] is None
    assert cases["医疗领域长文走默认"]["default_used"] is True and cases["医疗领域长文走默认"]["status"] == "default"
    assert cases["无数据命中收集"]["actual_choice"] == "collect-data" and cases["无数据命中收集"]["status"] == "matched"
    assert all(c["trace"] for c in cases.values())
    # no-default route：no_match 被明确记录为 actual=no_match；期望 no_match 的用例通过
    rep2 = _ok(_cli(root, "test", "--file", str(VALID_NODEF), "--cases", str(CASES_NODEF)))
    _validate_schema(TEST_SCHEMA, rep2)
    assert rep2["total"] == 4 and rep2["passed"] == 4 and rep2["all_passed"] is True
    nm = rep2["cases"][3]
    assert nm["actual_choice"] == "no_match" and nm["no_match"] is True and nm["status"] == "no_match"
    assert nm["actual_rule_id"] is None and nm["default_used"] is False and nm["passed"] is True
    assert rep2["cases"][1]["actual_rule_id"] == "tone-route"  # custom.tone in
    assert rep2["cases"][2]["actual_rule_id"] == "tone-route"  # domain contains
    # 漏分支用例：期望分支但 actual=no_match → FAIL（不选第一），NF-CR-009 exit 1，result 带报告
    env = _err(_cli(root, "test", "--file", str(VALID_NODEF), "--cases", str(CASES_MISS)), "NF-CR-009")
    report = env["result"]
    _validate_schema(TEST_SCHEMA, report)
    assert report["total"] == 2 and report["passed"] == 1 and report["failed"] == 1 and report["all_passed"] is False
    assert report["failed_cases"] == ["漏分支误期望分支"]
    bad = report["cases"][1]
    assert bad["passed"] is False and bad["actual_choice"] == "no_match" and bad["actual_rule_id"] is None
    assert bad["expected_choice"] == "tiny-en" and bad["mismatch_path"] == "$.cases[1].expected_choice"
    assert "no_match" in bad["reason"] and len(bad["trace"]) == 2
    assert report["report_digest"] == _redigest(report, "report_digest")
    # 对象期望字段不符 → mismatch_path 指出具体键
    bad_cases = {"cases": [{"name": "期望规则错", "facts": {"language": "zh", "length": 5000, "domain": "medical", "has_data": True},
                            "expected_choice": {"branch": "long-default", "rule_id": "short-en"}}]}
    env2 = _err(_cli(root, "test", "cr_language_route", "--cases", _js(bad_cases)), "NF-CR-009")
    cr0 = env2["result"]["cases"][0]
    assert cr0["passed"] is False and cr0["mismatch_path"] == "$.cases[0].expected_choice.rule_id"
    assert cr0["actual_rule_id"] is None and cr0["default_used"] is True
    # cases 非法：未知 facts 字段 / 缺 expected_choice → NF-CR-004 带 path/fix；零写
    for bad_obj, suffix in [({"cases": [{"name": "x", "facts": {"lang": "en"}, "expected_choice": "a"}]}, ".facts.lang"),
                            ({"cases": [{"name": "x", "facts": {}, "expected_choice": {"bogus": 1}}]}, ".expected_choice.bogus"),
                            ({"cases": [{"name": "x", "facts": {}}]}, ".expected_choice"),
                            ({"cases": "nope"}, ".cases")]:
        envb = _err(_cli(root, "test", "--file", str(VALID_NODEF), "--cases", _js(bad_obj)), "NF-CR-004")
        assert any(i["path"].endswith(suffix) for i in envb["result"]["issues"]), (suffix, envb["result"]["issues"])
    assert _tree(root) == snap


# --------------------------------------------------------------------------- q13
def test_q13_save_idempotent_no_overwrite_list_show_verify_and_tamper_fail_closed(tmp_path: Path):
    root = _root(tmp_path)
    recipes_before = {k: v for k, v in _tree(root).items() if k.startswith("recipes/")}
    # 缺 confirm → 006 零写
    with pytest.raises(Exception) as ei:
        cr.save_route(root, _demo(), confirm=False)
    assert getattr(ei.value, "code", None) == "NF-CR-006"
    assert not (root / "conditional-routes").exists()
    # 合法 save created
    r1 = _ok(_cli(root, "save", str(VALID_DEMO), "--confirm"))
    assert r1["schema"] == "nf-conditional-route-save/1" and r1["status"] == "created" and r1["written"] is True
    path = root / "conditional-routes" / "cr_language_route.json"
    assert path.is_file() and _read(path) == _demo()
    raw = path.read_bytes()
    # 同 id 同内容幂等 already（不重写）
    r2 = _ok(_cli(root, "save", str(VALID_DEMO), "--confirm"))
    assert r2["status"] == "already" and r2["written"] is False and path.read_bytes() == raw
    # 同 id 不同内容 → NF-CR-007 exit 3 零写不覆盖
    changed = _demo(); changed["name"] = "改名"; _sign(changed)
    cp = _write_json(tmp_path / "changed.json", changed)
    env = _err(_cli(root, "save", str(cp), "--confirm"), "NF-CR-007")
    assert env["result"]["written"] is False and path.read_bytes() == raw
    # 只改了 recipe store 之外没动；recipes 字节完全一致
    assert {k: v for k, v in _tree(root).items() if k.startswith("recipes/")} == recipes_before
    # 第二种合法 route + 坏 JSON 文件 → list 不静默跳过
    cr.save_route(root, _nodef(), confirm=True)
    badp = root / "conditional-routes" / "cr_badjson.json"
    badp.write_text("{not json", encoding="utf-8")
    lst = _ok(_cli(root, "list"))
    _validate_schema(LIST_SCHEMA, lst)
    assert lst["count"] == 3 and lst["list_digest"] == _redigest(lst, "list_digest")
    by = {e["id"]: e for e in lst["routes"]}
    assert by["cr_language_route"]["valid"] is True and by["cr_language_route"]["rules_count"] == 3
    assert by["cr_language_route"]["route_digest"] == _demo()["route_digest"]
    assert by["cr_badjson"]["valid"] is False and by["cr_badjson"]["codes"] == ["NF-CR-001"]
    _err(_cli(root, "verify", "cr_badjson"), "NF-CR-001")
    badp.unlink()
    # show
    sh = _ok(_cli(root, "show", "cr_language_route"))
    _validate_schema(SHOW_SCHEMA, sh)
    assert sh["valid"] is True and sh["route"] == _demo() and sh["recomputed_digest"] == _demo()["route_digest"]
    assert sh["source"]["kind"] == "store"
    assert sh["validation_digest"] == cr.build_validation(sh["route"], root)["validation_digest"]
    shf = _ok(_cli(root, "show", "--file", str(VALID_DEMO)))
    assert shf["source"]["kind"] == "file" and shf["valid"] is True
    # verify
    v = _ok(_cli(root, "verify", "cr_language_route"))
    _validate_schema(VERIFY_SCHEMA, v)
    assert v["verified"] is True and all(v["checks"].values()) and v["rules_checked"] == 3 and v["recipes_checked"] == 3
    assert v["verify_digest"] == _redigest(v, "verify_digest")
    # ---- tamper: 改 name 不重算摘要 → NF-CR-003 exit 3，所有相关命令 fail-closed 零写
    good_raw = path.read_bytes()
    tampered = _read(path); tampered["name"] = "被篡改的规则名"
    _write_json(path, tampered)
    snap = _tree(root)
    for args in (("verify", "cr_language_route"), ("show", "cr_language_route"), ("validate", "cr_language_route"),
                 ("evaluate", "cr_language_route", "--facts-json", _js({"language": "en"})),
                 ("test", "cr_language_route", "--cases", str(CASES_DEMO)),
                 ("save", str(path), "--confirm")):
        env_t = _err(_cli(root, *args), "NF-CR-003")
        assert env_t["result"].get("written") is False or "written" not in env_t["result"]
    assert _tree(root) == snap
    env_v = _err(_cli(root, "verify", "cr_language_route"), "NF-CR-003")
    assert env_v["result"]["verified"] is False and env_v["result"]["checks"]["digest"] is False
    assert env_v["result"]["checks"]["schema"] is True and env_v["result"]["verify_digest"] == _redigest(env_v["result"], "verify_digest")
    lst2 = _ok(_cli(root, "list"))
    e = {x["id"]: x for x in lst2["routes"]}["cr_language_route"]
    assert e["valid"] is False and "NF-CR-003" in e["codes"]
    path.write_bytes(good_raw)
    assert _ok(_cli(root, "verify", "cr_language_route"))["verified"] is True
    # ---- 改语义并重算摘要（digest 为完整性非签名）：verify → NF-CR-002 结构/语义不通过
    sem = _read(path); sem["rules"][0]["when"]["all"][0]["field"] = "lang"; _sign(sem)
    _write_json(path, sem)
    env_s = _err(_cli(root, "verify", "cr_language_route"), "NF-CR-002")
    assert env_s["result"]["checks"]["digest"] is True and env_s["result"]["checks"]["conditions"] is False
    assert env_s["result"]["checks"]["schema"] is True
    path.write_bytes(good_raw)
    assert _ok(_cli(root, "verify", "cr_language_route"))["verified"] is True


# --------------------------------------------------------------------------- q14
def test_q14_cli_usage_human_errors_perf_docs_and_regression(tmp_path: Path):
    _perf_env = perf_gate.preflight()
    perf_results: list = []
    root = _root(tmp_path)
    # usage errors
    for cmd in ("show", "validate", "evaluate", "verify"):
        _err(_cli(root, cmd), "NF-CR-006")
    _err(_cli(root, "show", "cr_nope"), "NF-CR-005")
    _err(_cli(root, "show", "not-a-route"), "NF-CR-006")
    _err(_cli(root, "show", "--file", str(tmp_path / "missing.json")), "NF-CR-005")
    _err(_cli(root, "show", "cr_x", "--file", str(VALID_DEMO)), "NF-CR-006")
    _err(_cli(root, "validate", "cr_nope"), "NF-CR-005")
    _err(_cli(root, "save", str(VALID_DEMO)), "NF-CR-006")
    _err(_cli(root, "save"), "NF-CR-006")
    _err(_cli(root, "save", str(tmp_path / "nope.json"), "--confirm"), "NF-CR-005")
    assert not (root / "conditional-routes").exists()
    # evaluate 参数：缺 facts / 两个都给 / 坏 facts-json / 坏 facts 类型
    _err(_cli(root, "evaluate", "--file", str(VALID_DEMO)), "NF-CR-006")
    _err(_cli(root, "evaluate", "--file", str(VALID_DEMO), "--facts-json", "{}", "--facts-file", str(tmp_path / "x.json")), "NF-CR-006")
    _err(_cli(root, "evaluate", "--file", str(VALID_DEMO), "--facts-json", "{bad"), "NF-CR-006")
    envf = _err(_cli(root, "evaluate", "--file", str(VALID_DEMO), "--facts-json", _js({"length": "800"})), "NF-CR-004")
    assert envf["result"]["issues"][0]["path"] == "$.facts.length"
    envf2 = _err(_cli(root, "evaluate", "--file", str(VALID_DEMO), "--facts-json", _js({"lang": "en"})), "NF-CR-004")
    assert "lang" in envf2["result"]["issues"][0]["reason"]
    _err(_cli(root, "evaluate", "--file", str(VALID_DEMO), "--facts-json", _js([1, 2])), "NF-CR-004")
    # --facts-file 读取
    ff = _write_json(tmp_path / "facts.json", {"language": "en", "length": 10, "has_data": True})
    df = _ok(_cli(root, "evaluate", "--file", str(VALID_DEMO), "--facts-file", str(ff)))
    assert df["matched_rule_id"] == "short-en"
    # test 参数：坏 --cases JSON → 006
    _err(_cli(root, "test", "--file", str(VALID_DEMO), "--cases", "{bad"), "NF-CR-006")
    # ---- human outputs
    hs = _cli(root, "save", str(VALID_DEMO), "--confirm", human=True)
    assert hs.returncode == 0 and "cr_language_route" in hs.stdout and "created" in hs.stdout and "conditional-routes" in hs.stdout
    hl = _cli(root, "list", human=True)
    assert hl.returncode == 0 and "cr_language_route" in hl.stdout and "rules=3" in hl.stdout
    hsh = _cli(root, "show", "cr_language_route", human=True)
    assert hsh.returncode == 0 and "valid=True" in hsh.stdout and "short-en" in hsh.stdout and "default:" in hsh.stdout
    he = _cli(root, "evaluate", "cr_language_route", "--facts-json", _js({"language": "en", "length": 10, "has_data": True}), human=True)
    assert he.returncode == 0 and "status=matched" in he.stdout and "short-en" in he.stdout and "reason:" in he.stdout and "✓" in he.stdout
    hd = _cli(root, "evaluate", "cr_language_route", "--facts-json", _js({"language": "zh", "length": 5000, "domain": "medical", "has_data": True}), human=True)
    assert hd.returncode == 0 and "default_used=True" in hd.stdout and "long-default" in hd.stdout
    ht = _cli(root, "test", "cr_language_route", "--cases", str(CASES_DEMO), human=True)
    assert ht.returncode == 0 and "passed=4" in ht.stdout and "PASS" in ht.stdout and "all_passed=True" in ht.stdout
    hv = _cli(root, "verify", "cr_language_route", human=True)
    assert hv.returncode == 0 and "verified=True" in hv.stdout and "rules_checked=3" in hv.stdout
    # ---- perf: 200 rules route，evaluate 多次 + CLI；20 routes list
    perf_root = tmp_path / "perf-root"
    (perf_root / "recipes").mkdir(parents=True)
    for p in (root / "recipes").glob("*.json"):
        (perf_root / "recipes" / p.name).write_bytes(p.read_bytes())
    rules = []
    for i in range(200):
        rules.append({"id": f"r{i:03d}", "order": i + 1,
                      "when": {"all": [{"field": "language", "op": "eq", "value": f"lang{i:03d}"},
                                       {"field": "length", "op": "gte", "value": i * 10}]},
                      "choose": {"branch": f"b{i:03d}"}})
    big = {"schema": "nf-conditional-route/1", "id": "cr_perf-big", "name": "200 规则性能", "version": 1,
           "rules": rules, "default": {"branch": "fallback"},
           "created": "2026-12-19T00:00:00+08:00", "by": "perf"}
    _sign(big)
    t0 = time.perf_counter()
    cr.save_route(perf_root, big, confirm=True)
    elapsed_save = time.perf_counter() - t0
    perf_results.append(perf_gate.check_samples("v7_13_e2e.elapsed_save.max", budget_ms=3000.0, metric="max", samples_ms=[(elapsed_save) * 1000.0], environment=_perf_env))
    facts = {"language": "lang150", "length": 2000}
    t1 = time.perf_counter()
    for _ in range(20):
        dd = cr.evaluate_route(perf_root, ref="cr_perf-big", facts=facts)
        assert dd["matched_rule_id"] == "r150"
    elapsed_eval = time.perf_counter() - t1
    perf_results.append(perf_gate.check_samples("v7_13_e2e.elapsed_eval.max", budget_ms=8000.0, metric="max", samples_ms=[(elapsed_eval) * 1000.0], environment=_perf_env))
    t2 = time.perf_counter()
    hbig = _cli(perf_root, "evaluate", "cr_perf-big", "--facts-json", _js(facts))
    elapsed_cli = time.perf_counter() - t2
    assert hbig.returncode == 0, elapsed_cli
    perf_results.append(perf_gate.check_samples("v7_13_e2e.elapsed_cli.max", budget_ms=10000.0, metric="max", samples_ms=[(elapsed_cli) * 1000.0], environment=_perf_env))
    assert _ok(hbig)["matched_rule_id"] == "r150"
    for i in range(10):
        small = _demo(); small["id"] = f"cr_perf-small-{i:02d}"; _sign(small)
        cr.save_route(perf_root, small, confirm=True)
    t3 = time.perf_counter()
    plist = cr.list_routes(perf_root)
    elapsed_list = time.perf_counter() - t3
    assert plist['count'] == 11, elapsed_list
    perf_results.append(perf_gate.check_samples("v7_13_e2e.elapsed_list.max", budget_ms=2000.0, metric="max", samples_ms=[(elapsed_list) * 1000.0], environment=_perf_env))
    # ---- docs §75 / plan §10
    cli_text = (REPO / "app" / "docs" / "CLI.md").read_text(encoding="utf-8")
    assert "## 75." in cli_text and "nf conditional-route" in cli_text
    for token in ("nf-conditional-route/1", "save", "list", "show", "validate", "evaluate", "test", "verify",
                  "all", "any", "not", "eq", "ne", "in", "not_in", "gt", "gte", "lt", "lte", "contains", "exists",
                  "language", "length", "domain", "has_data", "trace", "default_used", "no_match", "expected_choice",
                  "route_digest", "NF-CR-003", "NF-CR-008", "NF-CR-009", "Studio", "test_v7_13_e2e.py"):
        assert token in cli_text, token
    plan_text = PLAN.read_text(encoding="utf-8")
    assert "V7-13" in plan_text and "## 10." in plan_text
    for token in ("S1", "S2", "S3", "S4", "S5", "test_v7_13_e2e.py", "python -X utf8 -m pytest app/tests/test_v7_13_e2e.py -q"):
        assert token in plan_text, token
    # ---- regression: existing CLI / error codes / top schema count
    assert run_cli("recipe", "--help").returncode == 0
    assert run_cli("recipe-composition", "--help").returncode == 0
    assert run_cli("recipe-variant", "--help").returncode == 0
    for code in ("NF-RCP-001", "NF-RCP-009", "NF-RV-003", "NF-RV-010", "NF-CR-001", "NF-CR-009"):
        assert code in CODES, code
    assert len(list(SCHEMA_DIR.glob("*.schema.json"))) == 383
    perf_gate.enforce(perf_results)
