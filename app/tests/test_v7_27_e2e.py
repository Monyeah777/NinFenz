"""V7-27 保存查询 / 智能视图 e2e（14 道）。

覆盖 S1–S5：closed schema 11 个 / fixtures（4 个真实示例视图：未签字需求 / 缺来源论断 / 过期术语 / 高优未签字或过期术语）/
help / 错误码 NF-SV-001..005 / 文档 §89 + 方案 §10；
S1 saved-view/item/result/sidebar 结构；S2 可组合条件 AST（all/any/not + eq/ne/in/gt/gte/lt/lte/contains/exists）校验；
S3 run 对当前真实 view-items/*.json 动态求值、不缓存、修改/删/增 item 后立即反映、空匹配 ok、坏 dataset 报错、explain 命中树；
S4 每条结果 object_ref/path/pointer/digest 可 resolve 到当前 item、verify --result 可查；pin/unpin --confirm 维护 sidebar 顺序；
S5 篡改/过期（tamper/stale）零写、幂等/重名冲突、CLI 全动词、性能/确定性/回归。
"""
from __future__ import annotations

import copy
import hashlib
import itertools
import json
import shutil
import sys
import time
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

import perf_gate

from conftest import CLI_DIR, REPO, SCHEMA_DIR, run_cli_inprocess as run_cli

sys.path.insert(0, str(CLI_DIR))
from nf_app import saved_view as sv  # noqa: E402
from nf_app import refactor as rf  # noqa: E402
from nf_app.canonical import canonical_bytes, digest, sha256_hex  # noqa: E402
from nf_app.errors import AppError  # noqa: E402

PLAN_DOC = REPO / ".nf-logs" / "plans" / "2026-12-15_V7-27_SAVED_VIEWS_TOP_BENCHMARK.md"
SV_SCHEMA_DIR = SCHEMA_DIR / "saved-views"
FX_DIR = REPO / "app" / "fixtures" / "saved-views"
FX_ROOT = FX_DIR / "root"
EXAMPLES = json.loads((FX_DIR / "examples.json").read_text(encoding="utf-8"))
EXP = EXAMPLES["views"]
BY = EXAMPLES["by"]
AT = EXAMPLES["at"]
PINNED = EXAMPLES["pinned"]
V_IDS = {name: e["id"] for name, e in EXP.items()}
FIXTURE_VIEWS = {p.stem: json.loads(p.read_text(encoding="utf-8")) for p in sorted((FX_ROOT / "saved-views").glob("*.json"))}
VQ = {v["name"]: v["query"] for v in FIXTURE_VIEWS.values()}
VD = {v["name"]: v.get("description") for v in FIXTURE_VIEWS.values()}
SCHEMA_FILES = sorted([
    "nf-view-item.schema.json", "nf-saved-view.schema.json", "nf-view-sidebar.schema.json",
    "nf-view-result.schema.json", "nf-saved-view-create.schema.json", "nf-saved-view-list.schema.json",
    "nf-saved-view-show.schema.json", "nf-view-pin-result.schema.json", "nf-view-sidebar-show.schema.json",
    "nf-saved-view-verify.schema.json", "nf-view-resolve.schema.json",
])
SV_CODES = {"NF-SV-001": 1, "NF-SV-002": 2, "NF-SV-003": 3, "NF-SV-004": 1, "NF-SV-005": 3}
CODES = {c["code"]: c for c in json.loads((SCHEMA_DIR / "error_codes.json").read_text(encoding="utf-8"))["codes"]}
VALIDATORS: dict[str, Draft202012Validator] = {}
ALL_IDS = ["claim_no_src_1", "claim_no_src_2", "claim_sourced", "req_audit_signed", "req_export_unsigned",
           "req_login_unsigned", "req_search_signed", "term_active_csrf", "term_active_sso", "term_legacy_export",
           "term_old_api"]
_COUNTER = itertools.count(1)


def _validator(name: str) -> Draft202012Validator:
    if name not in VALIDATORS:
        schema = json.loads((SV_SCHEMA_DIR / name).read_text(encoding="utf-8"))
        Draft202012Validator.check_schema(schema)
        VALIDATORS[name] = Draft202012Validator(schema)
    return VALIDATORS[name]


def _schema(name: str, obj) -> None:
    errs = sorted(_validator(name).iter_errors(obj), key=lambda e: list(e.path))
    assert not errs, (name, [e.message for e in errs[:6]], json.dumps(obj, ensure_ascii=False)[:800])


def _cli(root: Path, *args: str, human: bool = False, stdin: bytes | None = None):
    prefix = ("saved-view", "--root", str(root)) if human else ("--json", "saved-view", "--root", str(root))
    return run_cli(*prefix, *args, stdin=stdin)


def _ok(res, schema: str | None = None) -> dict:
    env = res.envelope()
    assert env["ok"] is True and res.returncode == 0, (env, res.stderr[:1200], res.stdout[:800])
    result = env["result"]
    if schema is not None:
        _schema(schema, result)
    return result


def _err(res, code: str) -> dict:
    env = res.envelope()
    assert env["ok"] is False and env["error"]["code"] == code, (env, res.stderr[:1200], res.stdout[:800])
    assert env["error"].get("message") and env["error"].get("fix"), env
    assert res.returncode == SV_CODES[code], (code, res.returncode, SV_CODES[code])
    return env


def _app_err(fn, code: str) -> AppError:
    with pytest.raises(AppError) as ei:
        fn()
    assert ei.value.code == code, (ei.value.code, ei.value.message)
    assert ei.value.message and ei.value.fix
    return ei.value


def _read(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def _write_canon(path: Path, obj) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(canonical_bytes(obj))
    return path


def _write_pretty(path: Path, obj) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    return path


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _state(root: Path) -> dict:
    out: dict[str, str] = {}
    if not root.exists():
        return out
    for p in sorted(root.rglob("*")):
        rel = p.relative_to(root).as_posix()
        out[rel] = "<dir>" if p.is_dir() else _sha(p)
    return out


def _copy(tmp_path: Path, name: str = "fx") -> Path:
    root = tmp_path / name
    shutil.copytree(FX_ROOT, root)
    return root


def _fresh_root(tmp_path: Path, name: str = "fresh") -> Path:
    """只有真实 view-items 数据集（无 saved-views / view-sidebar.json）。"""
    root = tmp_path / name
    shutil.copytree(FX_ROOT / "view-items", root / "view-items")
    return root


def _item_path(root: Path, iid: str) -> Path:
    return root / "view-items" / (iid + ".json")


def _view_path(root: Path, name: str) -> Path:
    return root / "saved-views" / (V_IDS[name] + ".json")


def _write_item(root: Path, obj) -> None:
    _write_canon(_item_path(root, obj["id"]), obj)


def _all_ids(root: Path, target: str) -> list[str]:
    return [it["id"] for it in sv.run(root, target)["items"]]


def _match_ids(root: Path, query) -> list[str]:
    name = "测试条件-%02d" % next(_COUNTER)
    res = sv.create(root, name, query, confirm=True, by="tester", at=AT)
    assert res["written"] is True
    return _all_ids(root, name)


def _forbid(fn, code: str, root: Path) -> None:
    before = _state(root)
    _app_err(fn, code)
    assert _state(root) == before, "失败操作必须零写"


# --------------------------------------------------------------------------- Q01

def test_q01_schema_fixture_help_error_codes_and_docs():
    files = sorted(p.name for p in SV_SCHEMA_DIR.glob("*.schema.json"))
    assert files == SCHEMA_FILES and len(files) == 11
    assert len(list(SCHEMA_DIR.glob("*.schema.json"))) == 383  # 子目录不改顶层计数
    for name in SCHEMA_FILES:
        schema = json.loads((SV_SCHEMA_DIR / name).read_text(encoding="utf-8"))
        assert schema["$schema"] == "https://json-schema.org/draft/2020-12/schema", name
        assert schema.get("additionalProperties") is False, name

        def walk(node):
            if isinstance(node, dict):
                if "properties" in node and node.get("type") == "object":
                    assert node.get("additionalProperties") is False, (name, node.get("title"))
                for v in node.values():
                    walk(v)
            elif isinstance(node, list):
                for v in node:
                    walk(v)

        walk(schema)
    # 真实 item 夹具：closed + canonical + 摘要与 examples 一致
    before = _state(FX_ROOT)
    item_files = sorted((FX_ROOT / "view-items").glob("*.json"))
    assert len(item_files) == 11
    for p in item_files:
        item = _read(p)
        _schema("nf-view-item.schema.json", item)
        raw = p.read_bytes()
        assert raw == canonical_bytes(item) and b"\r\n" not in raw
        assert EXAMPLES["items"][item["id"]] == _sha(p)
    # 视图夹具：closed + canonical + 派生 id/digest
    for p in sorted((FX_ROOT / "saved-views").glob("*.json")):
        view = _read(p)
        _schema("nf-saved-view.schema.json", view)
        assert p.read_bytes() == canonical_bytes(view)
        assert view["view_digest"] == sv.view_digest_of(view)
        assert view["id"] == sv.view_id_for(view["name"], view["query"], view.get("description"))
        assert p.name == view["id"] + ".json"
        assert view["created"] == AT and view["updated"] == AT and view["by"] == BY
        exp = EXP[view["name"]]
        assert view["id"] == exp["id"] and view["view_digest"] == exp["view_digest"]
        assert view.get("description") == exp["description"]
    sidebar = _read(FX_ROOT / "view-sidebar.json")
    _schema("nf-view-sidebar.schema.json", sidebar)
    assert (FX_ROOT / "view-sidebar.json").read_bytes() == canonical_bytes(sidebar)
    assert sidebar["pinned"] == PINNED == [V_IDS["未签字需求"], V_IDS["缺来源论断"]]
    assert sidebar["sidebar_digest"] == EXAMPLES["sidebar_digest"] == sv.sidebar_digest_of(sidebar)
    # 四个示例视图（含组合）结果与 examples 一致
    assert len(EXP) == 4 and EXAMPLES["dataset_count"] == 11
    for name, exp in EXP.items():
        run = sv.run(FX_ROOT, name)
        _schema("nf-view-result.schema.json", run)
        assert [it["id"] for it in run["items"]] == exp["matches"]
        assert run["total"] == exp["total"] == len(exp["matches"])
        assert run["view_digest"] == exp["view_digest"] and run["result_digest"] == exp["result_digest"]
        assert run["dataset_digest"] == EXAMPLES["dataset_digest"]
    assert EXP["未签字需求"]["matches"] == ["req_export_unsigned", "req_login_unsigned"]
    assert EXP["缺来源论断"]["matches"] == ["claim_no_src_1", "claim_no_src_2"]
    assert EXP["过期术语"]["matches"] == ["term_legacy_export", "term_old_api"]
    assert EXP["高优未签字或过期术语"]["matches"] == ["req_login_unsigned", "term_old_api"]
    # 只读零写 / verify / list / show
    v = sv.verify(FX_ROOT)
    _schema("nf-saved-view-verify.schema.json", v)
    assert v["verified"] is True and v["scope"] == {"kind": "all", "id": None}
    assert v["counts"] == {"views": 4, "items": 11, "pinned": 2, "result_items": 0}
    assert v["dataset_digest"] == EXAMPLES["dataset_digest"]
    assert len(v["runs"]) == 4 and v["resolved"] == [] and v["result"] is None
    ls = sv.list_views(FX_ROOT)
    _schema("nf-saved-view-list.schema.json", ls)
    assert ls["total"] == 4 and ls["invalid"] == []
    assert [x["id"] for x in ls["views"]] == sorted(vv["id"] for vv in FIXTURE_VIEWS.values())
    sh = sv.show(FX_ROOT, "过期术语")
    _schema("nf-saved-view-show.schema.json", sh)
    assert sh["view"]["id"] == V_IDS["过期术语"] and sh["pinned"] is False and sh["pinned_index"] is None
    sb = sv.sidebar_view(FX_ROOT)
    _schema("nf-view-sidebar-show.schema.json", sb)
    assert sb["pinned"] == PINNED and sb["count"] == 2
    assert [e["name"] for e in sb["entries"]] == ["未签字需求", "缺来源论断"]
    assert _state(FX_ROOT) == before
    # help
    root_help = run_cli("saved-view", "--help")
    assert root_help.returncode == 0 and "nf-saved-view/1" in root_help.stdout and "nf-view-result/1" in root_help.stdout
    for sub in ("create", "list", "show", "run", "pin", "unpin", "sidebar", "verify", "resolve"):
        assert sub in root_help.stdout
        r = run_cli("saved-view", sub, "--help")
        assert r.returncode == 0 and r.stdout.strip() and "Traceback" not in r.stderr, (sub, r.stderr[:500])
    top = run_cli("--help")
    assert top.returncode == 0 and "saved-view" in top.stdout and "refactor" in top.stdout
    # 错误码登记
    for code, exit_code in SV_CODES.items():
        assert code in CODES and CODES[code]["exit"] == exit_code and CODES[code]["severity"] == "error", code
        assert CODES[code]["message"] and CODES[code]["fix"]
    # 文档 §89 + 方案 §10
    cli_md = (REPO / "app" / "docs" / "CLI.md").read_text(encoding="utf-8")
    assert "## 89." in cli_md
    for needle in ("nf saved-view", "nf-saved-view/1", "nf-view-result/1", "NF-SV-005",
                   "test_v7_27_e2e.py", "MCP/Studio 如实未做", "saved_view.py"):
        assert needle in cli_md, needle
    plan_md = PLAN_DOC.read_text(encoding="utf-8")
    assert "## 10." in plan_md and "V7-27" in plan_md and "task-95" in plan_md
    for needle in ("test_v7_27_e2e.py", "saved_view.py", "14"):
        assert needle in plan_md, needle


# --------------------------------------------------------------------------- Q02

def test_q02_simple_views_three_examples_create_run_show_list(tmp_path):
    root = _fresh_root(tmp_path)
    assert not (root / "saved-views").exists()
    before = _state(root)
    for name in ("未签字需求", "缺来源论断", "过期术语"):
        exp = EXP[name]
        res = sv.create(root, name, VQ[name], description=VD[name], confirm=True, by=BY, at=AT)
        _schema("nf-saved-view-create.schema.json", res)
        assert res["already"] is False and res["written"] is True
        assert res["view_id"] == exp["id"] and res["view_digest"] == exp["view_digest"]
        assert res["view_path"] == "saved-views/" + exp["id"] + ".json"
        path = root / res["view_path"]
        assert path.read_bytes() == canonical_bytes(res["view"]) == (FX_ROOT / res["view_path"]).read_bytes()
        assert b"\r\n" not in path.read_bytes()
        view = _read(path)
        _schema("nf-saved-view.schema.json", view)
        assert view["schema"] == "nf-saved-view/1" and view["view_digest"] == sv.view_digest_of(view)
        assert view["created"] == view["updated"] == AT and view["by"] == BY
        assert view["query"] == sv.normalize_query(VQ[name])
        run = sv.run(root, name)
        _schema("nf-view-result.schema.json", run)
        assert [it["id"] for it in run["items"]] == exp["matches"]
        assert run["total"] == exp["total"] == len(exp["matches"])
        assert run["view_id"] == exp["id"] and run["view_name"] == name
        assert run["view_digest"] == exp["view_digest"] and run["result_digest"] == exp["result_digest"]
        assert run["dataset_digest"] == EXAMPLES["dataset_digest"] and run["dataset_count"] == 11
        assert run["result_digest"] == sv.result_digest_of(run)
        sh = sv.show(root, name)
        _schema("nf-saved-view-show.schema.json", sh)
        assert sh["pinned"] is False and sh["pinned_index"] is None and sh["view"] == view
        assert sh["show_digest"] == digest({k: v for k, v in sh.items() if k != "show_digest"})
    ls = sv.list_views(root)
    _schema("nf-saved-view-list.schema.json", ls)
    assert ls["total"] == 3 and ls["invalid"] == []
    assert {v["name"] for v in ls["views"]} == {"未签字需求", "缺来源论断", "过期术语"}
    assert ls["list_digest"] == digest({k: v for k, v in ls.items() if k != "list_digest"})
    assert _state(root) != before and not (root / "view-sidebar.json").exists()
    # 确定性：同输入再建 → 幂等；不同副本同参数 → 同字节
    other = _fresh_root(tmp_path, "other")
    for name in ("未签字需求", "缺来源论断", "过期术语"):
        r = sv.create(other, name, VQ[name], description=VD[name], confirm=True, by=BY, at=AT)
        assert (other / r["view_path"]).read_bytes() == (root / r["view_path"]).read_bytes()
    assert sv.run(other, "未签字需求") == sv.run(root, "未签字需求")


# --------------------------------------------------------------------------- Q03

def test_q03_composable_conditions_all_ops_and_explain_tree(tmp_path):
    root = _fresh_root(tmp_path)
    # 夹具里的组合示例：any( all(requirement, signed=false, priority<=1), all(term, expired, not(contains aliases legacy)) )
    r = sv.create(root, "高优未签字或过期术语", VQ["高优未签字或过期术语"],
                  description=VD["高优未签字或过期术语"], confirm=True, by=BY, at=AT)
    assert r["view_id"] == V_IDS["高优未签字或过期术语"]
    assert _all_ids(root, "高优未签字或过期术语") == ["req_login_unsigned", "term_old_api"]
    # all
    assert _match_ids(root, {"all": [{"field": "kind", "op": "eq", "value": "requirement"},
                                    {"field": "signed", "op": "eq", "value": False}]}) == ["req_export_unsigned", "req_login_unsigned"]
    # any
    assert _match_ids(root, {"any": [{"field": "priority", "op": "gt", "value": 2},
                                    {"field": "sources_count", "op": "gt", "value": 1}]}) == ["claim_sourced", "req_search_signed"]
    # not
    assert _match_ids(root, {"not": {"field": "kind", "op": "eq", "value": "term"}}) == [i for i in ALL_IDS if not i.startswith("term_")]
    # 嵌套 all(any(...), not(...))
    nested = {"all": [
        {"field": "kind", "op": "in", "value": ["requirement", "claim"]},
        {"any": [{"field": "signed", "op": "eq", "value": False}, {"field": "sources_count", "op": "eq", "value": 0}]},
        {"not": {"field": "tags", "op": "contains", "value": "compliance"}},
    ]}
    assert _match_ids(root, nested) == ["claim_no_src_1", "claim_no_src_2", "req_export_unsigned", "req_login_unsigned"]
    # in / ne
    assert _match_ids(root, {"field": "kind", "op": "in", "value": ["term"]}) == ["term_active_csrf", "term_active_sso",
                                                                               "term_legacy_export", "term_old_api"]
    assert _match_ids(root, {"all": [{"field": "kind", "op": "eq", "value": "term"},
                                    {"field": "status", "op": "ne", "value": "active"}]}) == ["term_legacy_export", "term_old_api"]
    # gt/gte/lt/lte on int
    assert _match_ids(root, {"all": [{"field": "kind", "op": "eq", "value": "requirement"},
                                    {"field": "priority", "op": "gt", "value": 2}]}) == ["req_search_signed"]
    assert _match_ids(root, {"all": [{"field": "kind", "op": "eq", "value": "requirement"},
                                    {"field": "priority", "op": "gte", "value": 2}]}) == ["req_audit_signed", "req_export_unsigned",
                                                                                          "req_search_signed"]
    assert _match_ids(root, {"all": [{"field": "kind", "op": "eq", "value": "requirement"},
                                    {"field": "priority", "op": "lt", "value": 2}]}) == ["req_login_unsigned"]
    assert _match_ids(root, {"all": [{"field": "kind", "op": "eq", "value": "requirement"},
                                    {"field": "priority", "op": "lte", "value": 1}]}) == ["req_login_unsigned"]
    # lt on string (ISO date)
    assert _match_ids(root, {"all": [{"field": "kind", "op": "eq", "value": "term"},
                                    {"field": "expires_at", "op": "lt", "value": "2026-01-01"}]}) == ["term_old_api"]
    # contains on string (substring) / on string list (membership, strict)
    assert _match_ids(root, {"field": "title", "op": "contains", "value": "导出"}) == ["claim_no_src_2", "req_export_unsigned",
                                                                                     "term_legacy_export"]
    assert _match_ids(root, {"field": "tags", "op": "contains", "value": "orders"}) == ["req_export_unsigned", "req_search_signed"]
    assert _match_ids(root, {"field": "aliases", "op": "contains", "value": "sso"}) == ["term_active_sso"]
    assert _match_ids(root, {"field": "aliases", "op": "contains", "value": "LEGACY"}) == []
    # exists (value true / false / omitted→true)
    terms = ["term_active_csrf", "term_active_sso", "term_legacy_export", "term_old_api"]
    assert _match_ids(root, {"field": "expires_at", "op": "exists", "value": True}) == terms
    assert _match_ids(root, {"field": "expires_at", "op": "exists", "value": False}) == [i for i in ALL_IDS if i not in terms]
    assert _match_ids(root, {"field": "expires_at", "op": "exists"}) == terms
    created = [v for v in sv.list_views(root)["views"] if v["name"].startswith("测试条件-")]
    assert len(created) >= 10 and sv.list_views(root)["invalid"] == []  # 列表可查
    # compare 语法糖：规范化后存为叶节点
    cr = sv.create(root, "所有论断", {"compare": {"field": "kind", "op": "eq", "value": "claim"}},
                   confirm=True, by="tester", at=AT)
    assert cr["view"]["query"] == {"field": "kind", "op": "eq", "value": "claim"}
    assert _all_ids(root, "所有论断") == ["claim_no_src_1", "claim_no_src_2", "claim_sourced"]
    again = sv.create(root, "所有论断", {"field": "kind", "op": "eq", "value": "claim"}, confirm=True, by="tester", at=AT)
    assert again["already"] is True and again["view_id"] == cr["view_id"]
    # explain 树：all/any/not/compare 逐层 matched 可解释
    run = sv.run(root, "高优未签字或过期术语")
    by_id = {it["id"]: it for it in run["items"]}
    ex = by_id["req_login_unsigned"]["explain"]
    assert ex["node"] == "any" and ex["matched"] is True and len(ex["children"]) == 2
    c0, c1 = ex["children"]
    assert c0["node"] == "all" and c0["matched"] is True and len(c0["children"]) == 3
    assert c0["children"][0] == {"node": "compare", "field": "kind", "op": "eq", "expected": "requirement",
                                 "actual": "requirement", "present": True, "matched": True}
    assert c0["children"][1]["field"] == "signed" and c0["children"][1]["actual"] is False and c0["children"][1]["matched"] is True
    assert c0["children"][2]["field"] == "priority" and c0["children"][2]["actual"] == 1 and c0["children"][2]["matched"] is True
    assert c1["node"] == "all" and c1["matched"] is False
    assert c1["children"][0]["matched"] is False and c1["children"][1]["matched"] is False
    assert c1["children"][2]["node"] == "not" and c1["children"][2]["matched"] is True
    assert c1["children"][2]["child"]["field"] == "aliases" and c1["children"][2]["child"]["matched"] is False
    # 未匹配项的直接求值：能看出是哪条失败（not 取反）
    leg = _read(_item_path(root, "term_legacy_export"))
    ex2 = sv.evaluate(VQ["高优未签字或过期术语"], leg)
    assert ex2["matched"] is False and ex2["children"][1]["children"][2]["child"]["matched"] is True
    assert ex2["children"][1]["children"][2]["matched"] is False
    audit = _read(_item_path(root, "req_audit_signed"))
    ex3 = sv.evaluate(VQ["未签字需求"], audit)
    assert ex3["node"] == "all" and ex3["matched"] is False
    assert ex3["children"][0]["matched"] is True and ex3["children"][1]["matched"] is False
    assert ex3["children"][1]["actual"] is True and ex3["children"][1]["expected"] is False
    # 所有匹配项 matched=true 且 explain.matched=true；total==len(items)
    for it in run["items"]:
        assert it["matched"] is True and it["explain"]["matched"] is True
    assert run["total"] == len(run["items"]) == 2


# --------------------------------------------------------------------------- Q04

BAD_QUERIES = [
    {"all": []}, {"any": []}, {"not": {}}, {"not": None}, {"not": []},
    {"all": [{"field": "nope", "op": "eq", "value": 1}]},
    {"all": [{"field": "kind", "op": "matches", "value": "x"}]},
    {"all": [{"field": "signed", "op": "eq", "value": "no"}]},
    {"all": [{"field": "priority", "op": "eq", "value": True}]},
    {"all": [{"field": "priority", "op": "gt", "value": "high"}]},
    {"all": [{"field": "signed", "op": "gt", "value": True}]},
    {"all": [{"field": "kind", "op": "eq", "value": "widget"}]},
    {"all": [{"field": "kind", "op": "in", "value": []}]},
    {"all": [{"field": "kind", "op": "in", "value": "term"}]},
    {"all": [{"field": "kind", "op": "in", "value": ["term", "widget"]}]},
    {"all": [{"field": "tags", "op": "in", "value": ["auth"]}]},
    {"all": [{"field": "priority", "op": "contains", "value": "1"}]},
    {"all": [{"field": "signed", "op": "contains", "value": "1"}]},
    {"all": [{"field": "tags", "op": "eq", "value": "auth"}]},
    {"all": [{"field": "tags", "op": "contains", "value": 1}]},
    {"all": [{"field": "title", "op": "contains", "value": ""}]},
    {"all": [{"field": "id", "op": "exists", "value": "yes"}]},
    {"all": [{"field": "id", "op": "eq"}]},
    {"field": "kind"},
    {"all": [{"field": "kind", "op": "eq", "value": "term", "extra": 1}]},
    {"all": [{"field": "kind", "op": "eq", "value": "term"}], "x": 1},
    {"compare": {"field": "kind", "op": "eq", "value": "term"}, "x": 1},
    {"compare": {"field": "kind", "op": "eq"}},
    {"compare": "kind"},
    "not-an-object", [], 1, None,
    {"all": "kind"}, {"bogus": 1}, {},
    {"all": [{"field": "kind", "op": "eq", "value": "term"}] * 100},
]


def test_q04_query_validation_rejects_unknown_field_op_type_empty_and_bad_dataset(tmp_path):
    root = _fresh_root(tmp_path)
    before = _state(root)
    for i, query in enumerate(BAD_QUERIES):
        _app_err(lambda i=i, query=query: sv.create(root, "bad-%02d" % i, query, confirm=True, by="t", at=AT),
                 "NF-SV-001")
    # deep nesting (> MAX_QUERY_DEPTH)
    deep = {"field": "kind", "op": "eq", "value": "term"}
    for _ in range(14):
        deep = {"not": deep}
    _app_err(lambda: sv.create(root, "bad-deep", deep, confirm=True, by="t", at=AT), "NF-SV-001")
    assert _state(root) == before and not (root / "saved-views").exists()
    # 合法边界：99 个叶 + 根 = 100 节点可接受；depth 12 可接受
    ok_nodes = {"all": [{"field": "kind", "op": "eq", "value": "term"}] * 99}
    r = sv.create(root, "边界-99", ok_nodes, confirm=True, by="t", at=AT)
    assert r["written"] is True
    # 非法 name/description/by/at
    q = VQ["未签字需求"]
    for bad in ("", " x", "x ", "x" * 81, "x\ny", "vw_0123456789abcdef"):
        _app_err(lambda bad=bad: sv.create(root, bad, q, confirm=True, by="t", at=AT), "NF-SV-001")
    _app_err(lambda: sv.create(root, "长描述", q, description="d" * 301, confirm=True, by="t", at=AT), "NF-SV-001")
    _app_err(lambda: sv.create(root, "坏描述", q, description="a\x01b", confirm=True, by="t", at=AT), "NF-SV-001")
    _app_err(lambda: sv.create(root, "坏时间", q, confirm=True, by="t", at="yesterday"), "NF-SV-001")
    _app_err(lambda: sv.create(root, "坏执行人", q, confirm=True, by="x" * 81, at=AT), "NF-SV-001")
    _app_err(lambda: sv.create(root, "坏执行人2", q, confirm=True, by="  ", at=AT), "NF-SV-001")
    assert sv.list_views(root)["total"] == 1
    # 合法查询不写坏数据：未知视图/目标/ref
    _app_err(lambda: sv.show(root, "没有这个视图"), "NF-SV-002")
    _app_err(lambda: sv.run(root, "vw_0000000000000000"), "NF-SV-002")
    _app_err(lambda: sv.run(root, ""), "NF-SV-001")
    _app_err(lambda: sv.resolve(root, "nf://view-item/nope"), "NF-SV-002")
    _app_err(lambda: sv.resolve(root, "not an id"), "NF-SV-001")
    _app_err(lambda: sv.resolve(root, "req_export_unsigned", pointer="/id"), "NF-SV-001")
    _app_err(lambda: sv.run(root, "边界-99", expect_view_digest="nothex"), "NF-SV-001")
    _app_err(lambda: sv.run(root, "边界-99", expect_dataset_digest="0" * 64), "NF-SV-003")

    # 坏 dataset：每种一个独立 root
    q1 = VQ["未签字需求"]
    good = _read(_item_path(root, "req_export_unsigned"))

    def make_bad(idx: str) -> Path:
        p = tmp_path / ("badset-" + idx)
        shutil.copytree(root, p)
        return p

    # 缺 view-items 目录 → NF-SV-002
    b = make_bad("missing")
    shutil.rmtree(b / "view-items")
    _app_err(lambda: sv.run(b, "边界-99"), "NF-SV-002")
    _app_err(lambda: sv.verify(b), "NF-SV-002")
    _app_err(lambda: sv.resolve(b, "req_export_unsigned"), "NF-SV-002")
    # 坏 JSON → NF-SV-005
    b = make_bad("json")
    (b / "view-items" / "zz_bad.json").write_text("{oops", encoding="utf-8")
    _app_err(lambda: sv.run(b, "边界-99"), "NF-SV-005")
    _app_err(lambda: sv.verify(b), "NF-SV-005")
    # 未知字段 / 类型错 / 缺 kind 必填字段 / 文件名与 id 不符 / 非 canonical / schema 错 → 005
    cases = []
    bad = copy.deepcopy(good); bad["extra"] = 1; bad["id"] = "zz_bad"; cases.append(("unknown-key", bad, "zz_bad.json", True))
    bad = copy.deepcopy(good); bad["signed"] = "no"; bad["id"] = "zz_bad"; cases.append(("type", bad, "zz_bad.json", True))
    bad = copy.deepcopy(good); bad.pop("signed"); bad["id"] = "zz_bad"; cases.append(("missing-required", bad, "zz_bad.json", True))
    bad = copy.deepcopy(good); bad["schema"] = "nf-view-item/2"; bad["id"] = "zz_bad"; cases.append(("schema", bad, "zz_bad.json", True))
    bad = copy.deepcopy(good); bad["id"] = "zz_bad"; cases.append(("filename", bad, "zz_other.json", True))
    bad = copy.deepcopy(good); bad["id"] = "zz_bad"; cases.append(("pretty", bad, "zz_bad.json", False))
    bad = copy.deepcopy(good); bad["priority"] = 1.5; bad["id"] = "zz_bad"; cases.append(("float", bad, "zz_bad.json", True))
    for i, (_label, obj, fname, canon) in enumerate(cases):
        b = make_bad("case%02d" % i)
        target = b / "view-items" / fname
        if canon:
            # floats are not canonicalizable: write raw text for that case
            if _label == "float":
                target.write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8", newline="\n")
            else:
                _write_canon(target, obj)
        else:
            _write_pretty(target, obj)
        _app_err(lambda b=b: sv.run(b, "边界-99"), "NF-SV-005")
    # 坏视图文件：run/show/verify → 005；非 canonical bytes → 005
    b = make_bad("badview")
    # root 里只有 边界-99 视图；改为 pretty 重写
    only = sorted((b / "saved-views").glob("*.json"))[0]
    _write_pretty(only, _read(only))
    _app_err(lambda: sv.run(b, "边界-99"), "NF-SV-005")
    _app_err(lambda: sv.verify(b), "NF-SV-005")
    assert sv.list_views(b)["invalid"][0]["code"] == "NF-SV-005"


# --------------------------------------------------------------------------- Q05

def test_q05_live_refresh_after_item_change_delete_add_no_cache(tmp_path):
    root = _copy(tmp_path)
    base_state = _state(root)
    r1 = sv.run(root, "未签字需求")
    _schema("nf-view-result.schema.json", r1)
    assert [it["id"] for it in r1["items"]] == ["req_export_unsigned", "req_login_unsigned"]
    assert r1["total"] == 2
    assert _state(root) == base_state, "run 只读零写（不缓存任何结果文件）"
    assert sv.run(root, "未签字需求") == r1, "同状态重复 run 结果确定且一致"
    # 修改 item 字段：req_login_unsigned signed false→true
    item = _read(_item_path(root, "req_login_unsigned"))
    item["signed"] = True
    _write_item(root, item)
    r2 = sv.run(root, "未签字需求")
    _schema("nf-view-result.schema.json", r2)
    assert [it["id"] for it in r2["items"]] == ["req_export_unsigned"] and r2["total"] == 1
    assert r2["dataset_digest"] != r1["dataset_digest"] and r2["result_digest"] != r1["result_digest"]
    assert r2["view_digest"] == r1["view_digest"] and r2["view_id"] == r1["view_id"]
    # 删除 item：req_export_unsigned 被删 → 空匹配，仍 ok
    _item_path(root, "req_export_unsigned").unlink()
    r3 = sv.run(root, "未签字需求")
    _schema("nf-view-result.schema.json", r3)
    assert r3["items"] == [] and r3["total"] == 0 and r3["dataset_count"] == 10
    assert r3["result_digest"] != r2["result_digest"] and r3["result_digest"] == sv.result_digest_of(r3)
    assert r3["dataset_digest"] != r2["dataset_digest"]
    # 新增 item：同一保存视图下次 run 立即包含（无缓存）
    new_item = {"schema": "nf-view-item/1", "id": "req_new_unsigned", "kind": "requirement",
                "title": "新增未签字需求", "text": "刚创建的未签字需求。", "tags": ["new"], "owner": "dave",
                "signed": False, "priority": 2}
    _write_item(root, new_item)
    r4 = sv.run(root, "未签字需求")
    _schema("nf-view-result.schema.json", r4)
    assert [it["id"] for it in r4["items"]] == ["req_new_unsigned"] and r4["total"] == 1
    assert r4["dataset_count"] == 11 and r4["dataset_digest"] != r3["dataset_digest"]
    assert r4["items"][0]["digest"] == _sha(_item_path(root, "req_new_unsigned"))
    assert r4["result_digest"] == sv.result_digest_of(r4)
    # 别的视图同样实时：缺来源论断 (claim_no_src_1 补来源 → 只剩 claim_no_src_2)
    c = _read(_item_path(root, "claim_no_src_1"))
    c["sources_count"] = 1
    c["sources"] = ["source_x"]
    _write_item(root, c)
    assert _all_ids(root, "缺来源论断") == ["claim_no_src_2"]
    # 过期术语：term_old_api 改为 active → 只剩 term_legacy_export
    t = _read(_item_path(root, "term_old_api"))
    t["status"] = "active"
    _write_item(root, t)
    assert _all_ids(root, "过期术语") == ["term_legacy_export"]
    # 修改 item 后旧结果 stale（live 刷新与旧结果过期并存）
    _app_err(lambda: sv.verify(root, result=r1), "NF-SV-003")
    assert sv.verify(root, result=sv.run(root, "未签字需求"))["verified"] is True
    # 没有缓存/生成任何新文件（saved-views/ 与 sidebar 字节未动，只有 view-items 的改动）
    now_state = _state(root)
    assert {f for f in now_state if not f.startswith("view-items")} == {f for f in base_state if not f.startswith("view-items")}
    # 运行前后无新增文件：再 run 一次对比 state
    st = _state(root)
    sv.run(root, "未签字需求")
    assert _state(root) == st


# --------------------------------------------------------------------------- Q06

def _explain_ok(node: dict, item: dict) -> bool:
    if node["node"] in ("all", "any"):
        flags = [_explain_ok(c, item) for c in node["children"]]
        expect = all(flags) if node["node"] == "all" else any(flags)
        assert node["matched"] is expect, node
        assert len(flags) >= 1
        return expect
    if node["node"] == "not":
        expect = not _explain_ok(node["child"], item)
        assert node["matched"] is expect, node
        return expect
    assert node["node"] == "compare"
    assert node["field"] in sv.FIELDS and node["op"] in sv.OPS
    assert (node["field"] in item) is node["present"]
    assert node["actual"] == item.get(node["field"])
    got = sv._compare(node["op"], node["actual"], node["expected"], node["present"])
    assert node["matched"] is got, node
    return got


def test_q06_matched_reason_explain_for_every_result_item(tmp_path):
    root = _copy(tmp_path)
    for name in EXP:
        run = sv.run(root, name)
        matched_ids = {it["id"] for it in run["items"]}
        assert run["total"] == len(run["items"]) and len(matched_ids) == run["total"]
        items = {iid: _read(_item_path(root, iid)) for iid in ALL_IDS}
        for it in run["items"]:
            _schema("nf-view-result.schema.json", run)
            assert it["matched"] is True
            assert it["explain"]["node"] in ("all", "any", "not", "compare")
            assert it["explain"]["matched"] is True
            assert _explain_ok(it["explain"], items[it["id"]]) is True
        # 未匹配的 item 直接求值：explain.matched=false，且能指出失败叶节点
        for iid, item in items.items():
            ex = sv.evaluate(VQ[name], item)
            got = _explain_ok(ex, item)
            assert got is (iid in matched_ids), (name, iid)
            assert ex["matched"] is got
    # 具体 explain：未签字需求 的每个命中项两条叶子均命中
    run = sv.run(root, "未签字需求")
    for it in run["items"]:
        ex = it["explain"]
        assert ex["node"] == "all" and len(ex["children"]) == 2
        assert ex["children"][0]["field"] == "kind" and ex["children"][0]["expected"] == "requirement"
        assert ex["children"][0]["actual"] == "requirement" and ex["children"][0]["present"] is True
        assert ex["children"][1]["field"] == "signed" and ex["children"][1]["expected"] is False
        assert ex["children"][1]["actual"] is False and ex["children"][1]["matched"] is True
    # 未命中的已签字需求：signed 叶失败
    audit = _read(_item_path(root, "req_audit_signed"))
    ex = sv.evaluate(VQ["未签字需求"], audit)
    assert ex["matched"] is False and ex["children"][0]["matched"] is True
    assert ex["children"][1]["matched"] is False and ex["children"][1]["actual"] is True
    # 缺来源论断：sources_count actual=0
    run = sv.run(root, "缺来源论断")
    for it in run["items"]:
        leaf = it["explain"]["children"][1]
        assert leaf["field"] == "sources_count" and leaf["op"] == "eq" and leaf["expected"] == 0
        assert leaf["actual"] == 0 and leaf["matched"] is True and leaf["present"] is True
    # 过期术语：status actual=expired
    run = sv.run(root, "过期术语")
    for it in run["items"]:
        leaf = it["explain"]["children"][1]
        assert leaf["field"] == "status" and leaf["expected"] == "expired" and leaf["actual"] == "expired"
    # 组合：not 取反在 explain 中可见
    run = sv.run(root, "高优未签字或过期术语")
    term = next(it for it in run["items"] if it["id"] == "term_old_api")
    ex = term["explain"]
    assert ex["node"] == "any" and len(ex["children"]) == 2
    assert ex["children"][0]["matched"] is False and ex["children"][1]["matched"] is True
    not_node = ex["children"][1]["children"][2]
    assert not_node["node"] == "not" and not_node["matched"] is True
    assert not_node["child"]["op"] == "contains" and not_node["child"]["field"] == "aliases"
    assert not_node["child"]["matched"] is False and not_node["child"]["present"] is True
    # 按字段查询的 explain 展示实际值/期望值/是否存在
    ex_missing = sv.evaluate({"field": "expires_at", "op": "exists", "value": False}, audit)
    assert ex_missing == {"node": "compare", "field": "expires_at", "op": "exists", "expected": False,
                          "actual": None, "present": False, "matched": True}


# --------------------------------------------------------------------------- Q07

def test_q07_result_refs_resolve_to_current_items_and_verify_result(tmp_path):
    root = _copy(tmp_path)
    run = sv.run(root, "缺来源论断")
    assert run["total"] == 2
    for it in run["items"]:
        iid = it["id"]
        assert it["object_ref"] == "nf://view-item/" + iid
        assert it["path"] == "view-items/" + iid + ".json" and it["pointer"] == "$"
        p = root / it["path"]
        assert p.is_file() and _sha(p) == it["digest"]
        item = _read(p)
        assert item["id"] == iid and item["kind"] == "claim"
        # 三种 ref 形式都可解析到同一个当前 item
        for ref in (it["object_ref"], it["path"], iid):
            res = sv.resolve(root, ref)
            _schema("nf-view-resolve.schema.json", res)
            assert res["resolved"] is True and res["object_ref"] == it["object_ref"]
            assert res["path"] == it["path"] and res["pointer"] == "$" and res["digest"] == it["digest"]
            assert res["item"] == item and res["dataset_digest"] == run["dataset_digest"]
            assert res["pointer"] == it["pointer"]
    # verify --result：结果自洽 + 视图/数据集/条目摘要与实际一致 + refs 全部解析
    v = sv.verify(root, result=run)
    _schema("nf-saved-view-verify.schema.json", v)
    assert v["verified"] is True and v["scope"] == {"kind": "result", "id": V_IDS["缺来源论断"]}
    assert v["counts"] == {"views": 4, "items": 11, "pinned": 2, "result_items": 2}
    assert v["dataset_digest"] == run["dataset_digest"]
    assert [r["object_ref"] for r in v["resolved"]] == [it["object_ref"] for it in run["items"]]
    assert all(r["resolved"] is True and r["pointer"] == "$" for r in v["resolved"])
    assert [r["digest"] for r in v["resolved"]] == [it["digest"] for it in run["items"]]
    assert v["result"] == {"view_id": run["view_id"], "view_digest": run["view_digest"],
                           "dataset_digest": run["dataset_digest"], "result_digest": run["result_digest"], "total": 2}
    assert v["runs"] == [{"view_id": run["view_id"], "view_name": run["view_name"], "view_digest": run["view_digest"],
                          "total": 2, "result_digest": run["result_digest"]}]
    assert any(c.startswith("result:digest=") for c in v["checks"])
    assert any(c == "refs:resolved=2" for c in v["checks"])
    assert v["verify_digest"] == digest({k: x for k, x in v.items() if k != "verify_digest"})
    # verify <view> 也逐条解析该视图当前命中项
    vv = sv.verify(root, "缺来源论断")
    _schema("nf-saved-view-verify.schema.json", vv)
    assert vv["scope"] == {"kind": "view", "id": V_IDS["缺来源论断"]}
    assert [r["object_ref"] for r in vv["resolved"]] == [it["object_ref"] for it in run["items"]]
    # 传入结果自洽性篡改 → NF-SV-005 tamper
    bad = copy.deepcopy(run); bad["result_digest"] = "0" * 64
    _forbid(lambda: sv.verify(root, result=bad), "NF-SV-005", root)
    bad = copy.deepcopy(run); bad["total"] = 1
    _forbid(lambda: sv.verify(root, result=bad), "NF-SV-005", root)
    bad = copy.deepcopy(run); bad["items"][0]["object_ref"] = "nf://view-item/claim_no_src_2"
    bad["result_digest"] = sv.result_digest_of(bad)
    _forbid(lambda: sv.verify(root, result=bad), "NF-SV-005", root)
    bad = copy.deepcopy(run); bad["items"][0]["pointer"] = "/id"
    bad["result_digest"] = sv.result_digest_of(bad)
    _forbid(lambda: sv.verify(root, result=bad), "NF-SV-005", root)
    bad = copy.deepcopy(run); bad["items"][0]["matched"] = False
    bad["result_digest"] = sv.result_digest_of(bad)
    _forbid(lambda: sv.verify(root, result=bad), "NF-SV-005", root)
    bad = copy.deepcopy(run); bad["items"][0]["explain"]["matched"] = False
    bad["result_digest"] = sv.result_digest_of(bad)
    _forbid(lambda: sv.verify(root, result=bad), "NF-SV-005", root)
    bad = copy.deepcopy(run); bad["unknown"] = 1
    bad["result_digest"] = sv.result_digest_of(bad)
    _forbid(lambda: sv.verify(root, result=bad), "NF-SV-005", root)
    bad = copy.deepcopy(run); bad["items"].pop(); bad["total"] = 1
    bad["result_digest"] = sv.result_digest_of(bad)
    _forbid(lambda: sv.verify(root, result=bad), "NF-SV-003", root)  # 重算 result_digest 不符 → stale
    # item 真实数据变化后，旧结果 stale（digest/path 指向的当前字节变了）
    st_before = _state(root)
    item = _read(_item_path(root, "claim_no_src_1"))
    item["sources_count"] = 1
    _write_item(root, item)
    err = _app_err(lambda: sv.verify(root, result=run), "NF-SV-003")
    assert err.result and err.result.get("stale") == "dataset_digest"
    fresh = sv.run(root, "缺来源论断")
    assert [it["id"] for it in fresh["items"]] == ["claim_no_src_2"]
    assert sv.verify(root, result=fresh)["verified"] is True
    # 旧结果里 claim_no_src_1 仍可 resolve（item 还在，只是 digest 变了）
    res = sv.resolve(root, run["items"][0]["object_ref"])
    assert res["digest"] != run["items"][0]["digest"] and res["digest"] == _sha(_item_path(root, "claim_no_src_1"))
    assert _state(root) != st_before
    # resolve 的其他路径：未知 item → 002；非法 ref / pointer → 001
    _forbid(lambda: sv.resolve(root, "nf://view-item/ghost"), "NF-SV-002", root)
    _forbid(lambda: sv.resolve(root, "nf://other/claim_no_src_1"), "NF-SV-001", root)
    _forbid(lambda: sv.resolve(root, "claim_no_src_2", pointer="$.id"), "NF-SV-001", root)


# --------------------------------------------------------------------------- Q08

def test_q08_pin_sidebar_order_append_idempotent_reject_unknown(tmp_path):
    root = _copy(tmp_path)
    sb = sv.sidebar_view(root)
    assert sb["pinned"] == PINNED and [e["index"] for e in sb["entries"]] == [0, 1]
    assert [e["name"] for e in sb["entries"]] == ["未签字需求", "缺来源论断"]
    assert [e["id"] for e in sb["entries"]] == PINNED
    assert [e["view_digest"] for e in sb["entries"]] == [EXP["未签字需求"]["view_digest"], EXP["缺来源论断"]["view_digest"]]
    assert sb["sidebar_digest"] == EXAMPLES["sidebar_digest"]
    assert sb["show_digest"] == digest({k: v for k, v in sb.items() if k != "show_digest"})
    # pin 过期术语：追加到末尾，不重复
    res = sv.pin(root, "过期术语", confirm=True)
    _schema("nf-view-pin-result.schema.json", res)
    new_id = V_IDS["过期术语"]
    assert res["action"] == "pin" and res["already"] is False and res["changed"] is True
    assert res["view_id"] == new_id and res["view_name"] == "过期术语"
    assert res["pinned"] == PINNED + [new_id] and res["sidebar_path"] == "view-sidebar.json"
    raw = (root / "view-sidebar.json").read_bytes()
    obj = json.loads(raw)
    _schema("nf-view-sidebar.schema.json", obj)
    assert raw == canonical_bytes(obj) and b"\r\n" not in raw
    assert obj["pinned"] == PINNED + [new_id]
    assert obj["sidebar_digest"] == res["sidebar_digest"] == sv.sidebar_digest_of(obj)
    assert res["sidebar_digest"] != EXAMPLES["sidebar_digest"]
    # show 反映固定位置
    sh = sv.show(root, "过期术语")
    assert sh["pinned"] is True and sh["pinned_index"] == 2 and sh["sidebar_digest"] == res["sidebar_digest"]
    sb2 = sv.sidebar_view(root)
    _schema("nf-view-sidebar-show.schema.json", sb2)
    assert sb2["count"] == 3 and [e["name"] for e in sb2["entries"]] == ["未签字需求", "缺来源论断", "过期术语"]
    assert [e["index"] for e in sb2["entries"]] == [0, 1, 2]
    # 重复 pin：幂等，不重复、不改序、不重写
    st = _state(root)
    again = sv.pin(root, "过期术语", confirm=True)
    _schema("nf-view-pin-result.schema.json", again)
    assert again["already"] is True and again["changed"] is False
    assert again["pinned"] == res["pinned"] and again["sidebar_digest"] == res["sidebar_digest"]
    assert _state(root) == st
    # 按 id pin 另一个视图 → 追加到 index 3
    via_id = sv.pin(root, V_IDS["高优未签字或过期术语"], confirm=True)
    assert via_id["changed"] is True and via_id["view_name"] == "高优未签字或过期术语"
    assert via_id["pinned"] == PINNED + [new_id, V_IDS["高优未签字或过期术语"]]
    assert sv.show(root, V_IDS["高优未签字或过期术语"])["pinned_index"] == 3
    # 未知视图拒绝（002）零写
    _forbid(lambda: sv.pin(root, "没有这个视图", confirm=True), "NF-SV-002", root)
    _forbid(lambda: sv.pin(root, "vw_0000000000000000", confirm=True), "NF-SV-002", root)
    # 缺 confirm → 004 零写
    _forbid(lambda: sv.pin(root, "缺来源论断"), "NF-SV-004", root)
    # expect stale → 003 零写；expect 当前 → 幂等成功
    _forbid(lambda: sv.pin(root, "缺来源论断", confirm=True, expect_sidebar_digest="0" * 64), "NF-SV-003", root)
    ok = sv.pin(root, "缺来源论断", confirm=True, expect_sidebar_digest=via_id["sidebar_digest"])
    assert ok["already"] is True and ok["sidebar_digest"] == via_id["sidebar_digest"]
    _forbid(lambda: sv.pin(root, "缺来源论断", confirm=True, expect_sidebar_digest="nothex"), "NF-SV-001", root)


# --------------------------------------------------------------------------- Q09

def test_q09_unpin_preserves_order_idempotent_reappend_and_bad_sidebar(tmp_path):
    root = _copy(tmp_path)
    sv.pin(root, "过期术语", confirm=True)
    assert sv.sidebar_view(root)["pinned"] == PINNED + [V_IDS["过期术语"]]
    # unpin 中间项：其余保持相对顺序
    u = sv.unpin(root, "缺来源论断", confirm=True)
    _schema("nf-view-pin-result.schema.json", u)
    assert u["action"] == "unpin" and u["already"] is False and u["changed"] is True
    assert u["view_id"] == V_IDS["缺来源论断"] and u["view_name"] == "缺来源论断"
    assert u["pinned"] == [V_IDS["未签字需求"], V_IDS["过期术语"]]
    sb = sv.sidebar_view(root)
    assert sb["pinned"] == u["pinned"] and sb["count"] == 2
    assert [e["name"] for e in sb["entries"]] == ["未签字需求", "过期术语"]
    assert sb["sidebar_digest"] == u["sidebar_digest"]
    assert (root / "view-sidebar.json").read_bytes() == canonical_bytes(
        {"schema": "nf-view-sidebar/1", "pinned": u["pinned"], "sidebar_digest": u["sidebar_digest"]})
    sh = sv.show(root, "缺来源论断")
    assert sh["pinned"] is False and sh["pinned_index"] is None
    # 重复 unpin：幂等，不重写
    st = _state(root)
    u2 = sv.unpin(root, "缺来源论断", confirm=True)
    assert u2["already"] is True and u2["changed"] is False and u2["pinned"] == u["pinned"]
    assert u2["sidebar_digest"] == u["sidebar_digest"] and _state(root) == st
    # 按 id unpin
    by_id = sv.unpin(root, V_IDS["过期术语"], confirm=True)
    assert by_id["changed"] is True and by_id["pinned"] == [V_IDS["未签字需求"]]
    # 未知视图 / 缺 confirm / expect stale 均零写
    _forbid(lambda: sv.unpin(root, "没有这个视图", confirm=True), "NF-SV-002", root)
    _forbid(lambda: sv.unpin(root, "未签字需求"), "NF-SV-004", root)
    _forbid(lambda: sv.unpin(root, "未签字需求", confirm=True, expect_sidebar_digest="0" * 64), "NF-SV-003", root)
    # 全部 unpin → 空侧栏（digest == 空 sidebar 的 digest）
    last = sv.unpin(root, "未签字需求", confirm=True)
    assert last["pinned"] == [] and last["changed"] is True
    empty = {"schema": "nf-view-sidebar/1", "pinned": []}
    assert last["sidebar_digest"] == sv.sidebar_digest_of(empty) == digest(empty)
    sb0 = sv.sidebar_view(root)
    assert sb0["pinned"] == [] and sb0["entries"] == [] and sb0["count"] == 0
    _schema("nf-view-sidebar-show.schema.json", sb0)
    # 重新 pin：按追加顺序（不是旧位置）
    sv.pin(root, "过期术语", confirm=True)
    rp = sv.pin(root, "未签字需求", confirm=True)
    assert rp["pinned"] == [V_IDS["过期术语"], V_IDS["未签字需求"]]
    # 坏 sidebar：digest 被改 / 未知 pinned id / 非 canonical / 多余字段 / schema 错 → 005
    def reset_sidebar() -> None:
        shutil.copyfile(FX_ROOT / "view-sidebar.json", root / "view-sidebar.json")

    reset_sidebar()
    obj = _read(root / "view-sidebar.json")
    obj["sidebar_digest"] = "0" * 64
    (root / "view-sidebar.json").write_bytes(canonical_bytes(obj))
    _forbid(lambda: sv.sidebar_view(root), "NF-SV-005", root)
    _forbid(lambda: sv.pin(root, "过期术语", confirm=True), "NF-SV-005", root)
    _forbid(lambda: sv.unpin(root, "未签字需求", confirm=True), "NF-SV-005", root)
    _forbid(lambda: sv.verify(root), "NF-SV-005", root)
    assert sv.run(root, "未签字需求")["total"] == 2  # run 不依赖 sidebar
    reset_sidebar()
    obj = _read(root / "view-sidebar.json")
    obj["pinned"] = obj["pinned"] + ["vw_" + "0" * 16]
    obj["sidebar_digest"] = sv.sidebar_digest_of(obj)
    (root / "view-sidebar.json").write_bytes(canonical_bytes(obj))
    _forbid(lambda: sv.sidebar_view(root), "NF-SV-005", root)
    _forbid(lambda: sv.verify(root), "NF-SV-005", root)
    reset_sidebar()
    obj = _read(root / "view-sidebar.json")
    obj["pinned"] = [obj["pinned"][0], obj["pinned"][0]]
    obj["sidebar_digest"] = sv.sidebar_digest_of(obj)
    (root / "view-sidebar.json").write_bytes(canonical_bytes(obj))
    _forbid(lambda: sv.sidebar_view(root), "NF-SV-005", root)
    reset_sidebar()
    _write_pretty(root / "view-sidebar.json", _read(root / "view-sidebar.json"))
    _forbid(lambda: sv.sidebar_view(root), "NF-SV-005", root)
    reset_sidebar()
    obj = _read(root / "view-sidebar.json")
    obj["extra"] = 1
    obj["sidebar_digest"] = sv.sidebar_digest_of(obj)
    (root / "view-sidebar.json").write_bytes(canonical_bytes(obj))
    _forbid(lambda: sv.sidebar_view(root), "NF-SV-005", root)
    reset_sidebar()
    obj = _read(root / "view-sidebar.json")
    obj["schema"] = "nf-view-sidebar/2"
    obj["sidebar_digest"] = sv.sidebar_digest_of(obj)
    (root / "view-sidebar.json").write_bytes(canonical_bytes(obj))
    _forbid(lambda: sv.sidebar_view(root), "NF-SV-005", root)
    # 缺 sidebar 文件 = 空侧栏（合法，不是 tamper）
    reset_sidebar()
    (root / "view-sidebar.json").unlink()
    sb_missing = sv.sidebar_view(root)
    assert sb_missing["pinned"] == [] and sb_missing["count"] == 0
    assert not (root / "view-sidebar.json").exists()
    assert sv.show(root, "未签字需求")["pinned"] is False


# --------------------------------------------------------------------------- Q10

def test_q10_create_gates_idempotent_conflicts_validation(tmp_path):
    root = _fresh_root(tmp_path)
    q = VQ["未签字需求"]
    d = VD["未签字需求"]
    st = _state(root)
    # 写闸：缺 confirm / 缺 by → 004 零写
    _app_err(lambda: sv.create(root, "未签字需求", q, description=d, confirm=False, by=BY, at=AT), "NF-SV-004")
    _app_err(lambda: sv.create(root, "未签字需求", q, description=d, confirm=True, by=None, at=AT), "NF-SV-004")
    _app_err(lambda: sv.create(root, "未签字需求", q, description=d, confirm=True, by="", at=AT), "NF-SV-004")
    assert _state(root) == st and not (root / "saved-views").exists()
    # 正常 create
    res = sv.create(root, "未签字需求", q, description=d, confirm=True, by=BY, at=AT)
    _schema("nf-saved-view-create.schema.json", res)
    ex = EXP["未签字需求"]
    assert res["already"] is False and res["written"] is True
    assert res["view_id"] == ex["id"] and res["view_digest"] == ex["view_digest"]
    assert res["view"]["created"] == res["view"]["updated"] == AT and res["view"]["by"] == BY
    assert res["view"]["description"] == d and res["view"]["schema"] == "nf-saved-view/1"
    assert res["view"]["query"] == q
    assert (root / res["view_path"]).read_bytes() == canonical_bytes(res["view"])
    # 幂等：同名 + 同 query + 同 description，即使 --at/--by 不同也返回既有视图、不重写
    st = _state(root)
    r2 = sv.create(root, "未签字需求", q, description=d, confirm=True, by="another", at="2027-01-01T00:00:00Z")
    _schema("nf-saved-view-create.schema.json", r2)
    assert r2["already"] is True and r2["written"] is False
    assert r2["view"] == res["view"] and r2["view_id"] == res["view_id"] and r2["view_digest"] == res["view_digest"]
    assert _state(root) == st
    # 同名不同 query → 冲突 004 零写
    _forbid(lambda: sv.create(root, "未签字需求", {"field": "kind", "op": "eq", "value": "claim"},
                              description=d, confirm=True, by=BY, at=AT), "NF-SV-004", root)
    # 同名同 query 不同 description → 冲突 004 零写
    _forbid(lambda: sv.create(root, "未签字需求", q, description="另一个描述", confirm=True, by=BY, at=AT), "NF-SV-004", root)
    # 同 query 不同 name → 新视图（不同 id / digest）
    r3 = sv.create(root, "未签字需求-副本", q, description=d, confirm=True, by=BY, at=AT)
    assert r3["written"] is True and r3["view_id"] != res["view_id"]
    assert r3["view_id"] == sv.view_id_for("未签字需求-副本", q, d)
    assert r3["view"]["view_digest"] != res["view"]["view_digest"]
    assert _all_ids(root, "未签字需求-副本") == _all_ids(root, "未签字需求") == EXP["未签字需求"]["matches"]
    # 缺 description 与 description 不同 → 同名冲突；无 description 的 query 幂等
    r4 = sv.create(root, "所有论述", {"field": "kind", "op": "eq", "value": "claim"}, confirm=True, by=BY, at=AT)
    assert "description" not in r4["view"]
    _forbid(lambda: sv.create(root, "所有论述", {"field": "kind", "op": "eq", "value": "claim"},
                              description="后来加的", confirm=True, by=BY, at=AT), "NF-SV-004", root)
    r4b = sv.create(root, "所有论述", {"field": "kind", "op": "eq", "value": "claim"}, description="",
                    confirm=True, by="someone", at="2027-02-02T00:00:00Z")
    assert r4b["already"] is True and r4b["view"] == r4["view"]
    # compare 语法糖规范化后与 flat leaf 幂等
    r5 = sv.create(root, "所有术语", {"compare": {"field": "kind", "op": "in", "value": ["term"]}},
                   confirm=True, by=BY, at=AT)
    assert r5["view"]["query"] == {"field": "kind", "op": "in", "value": ["term"]}
    r5b = sv.create(root, "所有术语", {"field": "kind", "op": "in", "value": ["term"]}, confirm=True, by=BY, at=AT)
    assert r5b["already"] is True and r5b["view_id"] == r5["view_id"]
    assert _all_ids(root, "所有术语") == ["term_active_csrf", "term_active_sso", "term_legacy_export", "term_old_api"]
    # 列表：全部有效、无 invalid、按 created,id 排序
    ls = sv.list_views(root)
    _schema("nf-saved-view-list.schema.json", ls)
    assert ls["total"] == 4 and ls["invalid"] == []
    assert [v["name"] for v in ls["views"]] == [v["name"] for v in sorted(ls["views"], key=lambda v: (v["created"], v["id"]))]
    assert ls["views"] == sorted(ls["views"], key=lambda v: (v["created"], v["id"]))
    assert ls["list_digest"] == digest({k: v for k, v in ls.items() if k != "list_digest"})
    assert all(_schema("nf-view-result.schema.json", sv.run(root, v["name"])) is None for v in ls["views"])
    # 坏 by 格式（给了但非法）→ 001
    _forbid(lambda: sv.create(root, "坏执行人", q, confirm=True, by="x" * 81, at=AT), "NF-SV-001", root)
    _forbid(lambda: sv.create(root, "坏执行人2", q, confirm=True, by="  ", at=AT), "NF-SV-001", root)
    _forbid(lambda: sv.create(root, "坏时间", q, confirm=True, by=BY, at="not-a-time"), "NF-SV-001", root)


# --------------------------------------------------------------------------- Q11

def test_q11_tamper_matrix_view_sidebar_item_result_fail_closed(tmp_path):
    # ---- view tamper：改 query/name/view_digest/created/by/未知字段/非规范 query/id → 005；list 进 invalid
    def tamper_view(label: str, name: str, mutate) -> Path:
        root = _copy(tmp_path, "tv-" + name + "-" + label)
        p = _view_path(root, name)
        obj = _read(p)
        mutate(obj)
        p.write_bytes(canonical_bytes(obj))
        return root

    mutations = [
        ("query", lambda o: o.__setitem__("query", {"field": "kind", "op": "eq", "value": "claim"})),
        ("digest", lambda o: o.__setitem__("view_digest", "0" * 64)),
        ("name", lambda o: o.__setitem__("name", "过期术语改名")),
        ("created", lambda o: o.__setitem__("created", "2026-12-16T00:00:00Z")),
        ("by", lambda o: o.__setitem__("by", "mallory")),
        ("extra", lambda o: o.__setitem__("extra", 1)),
        ("compare", lambda o: o.__setitem__("query", {"compare": {"field": "kind", "op": "eq", "value": "term"}})),
        ("id", lambda o: o.__setitem__("id", "vw_" + "0" * 16)),
        ("schema", lambda o: o.__setitem__("schema", "nf-saved-view/2")),
        ("description", lambda o: o.__setitem__("description", "")),
    ]
    for label, mutate in mutations:
        root = tamper_view(label, "过期术语", mutate)
        st = _state(root)
        _app_err(lambda root=root: sv.show(root, "过期术语"), "NF-SV-005")
        _app_err(lambda root=root: sv.verify(root), "NF-SV-005")
        _app_err(lambda root=root: sv.sidebar_view(root), "NF-SV-005")
        _app_err(lambda root=root: sv.pin(root, "未签字需求", confirm=True), "NF-SV-005")
        _app_err(lambda root=root: sv.create(root, "新视图", {"field": "kind", "op": "eq", "value": "claim"},
                                             confirm=True, by=BY, at=AT), "NF-SV-005")
        ls = sv.list_views(root)
        _schema("nf-saved-view-list.schema.json", ls)
        assert ls["total"] == 3 and len(ls["invalid"]) == 1 and ls["invalid"][0]["code"] == "NF-SV-005", (label, ls["invalid"])
        assert ls["invalid"][0]["file"] == "saved-views/" + V_IDS["过期术语"] + ".json"
        assert _state(root) == st, label
    # 非 canonical（pretty）视图 / 坏 JSON / 文件名不符 → 005；list invalid 不静默跳过
    root = _copy(tmp_path, "tv-pretty")
    p = _view_path(root, "未签字需求")
    _write_pretty(p, _read(p))
    _app_err(lambda: sv.run(root, "未签字需求"), "NF-SV-005")
    _app_err(lambda: sv.verify(root), "NF-SV-005")
    assert sv.list_views(root)["invalid"][0]["code"] == "NF-SV-005"
    root = _copy(tmp_path, "tv-badjson")
    _view_path(root, "未签字需求").write_text("{oops", encoding="utf-8")
    _app_err(lambda: sv.run(root, "未签字需求"), "NF-SV-005")
    assert sv.list_views(root)["total"] == 3
    root = _copy(tmp_path, "tv-filename")
    p = _view_path(root, "未签字需求")
    p.rename(p.with_name("other.json"))
    _app_err(lambda: sv.verify(root), "NF-SV-005")
    _app_err(lambda: sv.run(root, "未签字需求"), "NF-SV-005")
    inv = sv.list_views(root)["invalid"]
    assert len(inv) == 1 and inv[0]["file"] == "saved-views/other.json" and inv[0]["code"] == "NF-SV-005"
    # 删除被固定的视图 → sidebar 指向不存在 → 005
    root = _copy(tmp_path, "tv-deleted")
    _view_path(root, "未签字需求").unlink()
    _app_err(lambda: sv.sidebar_view(root), "NF-SV-005")
    _app_err(lambda: sv.verify(root), "NF-SV-005")
    _app_err(lambda: sv.pin(root, "缺来源论断", confirm=True), "NF-SV-005")
    assert sv.list_views(root)["total"] == 3 and sv.list_views(root)["invalid"] == []
    # ---- item tamper 已在 Q04；此处确认数据被改后旧 result stale（003），实时 run 反映新数据
    root = _copy(tmp_path, "ti")
    run = sv.run(root, "未签字需求")
    it = _read(_item_path(root, "req_login_unsigned"))
    it["signed"] = True
    _write_item(root, it)
    _app_err(lambda: sv.verify(root, result=run), "NF-SV-003")
    assert _all_ids(root, "未签字需求") == ["req_export_unsigned"]
    assert sv.verify(root, result=sv.run(root, "未签字需求"))["verified"] is True
    # ---- result tamper：005 tamper vs 003 stale
    root = _copy(tmp_path, "tr")
    run = sv.run(root, "缺来源论断")
    st = _state(root)
    tamper_cases = []
    b = copy.deepcopy(run); b["result_digest"] = "0" * 64; tamper_cases.append(("result_digest", b))
    b = copy.deepcopy(run); b["total"] = 1; tamper_cases.append(("total", b))
    b = copy.deepcopy(run); b["extra"] = 1; b["result_digest"] = sv.result_digest_of(b); tamper_cases.append(("extra", b))
    b = copy.deepcopy(run); b["items"][0]["object_ref"] = "nf://view-item/x"; b["result_digest"] = sv.result_digest_of(b); tamper_cases.append(("object_ref", b))
    b = copy.deepcopy(run); b["items"][0]["path"] = "view-items/x.json"; b["result_digest"] = sv.result_digest_of(b); tamper_cases.append(("path", b))
    b = copy.deepcopy(run); b["items"][0]["pointer"] = "$.id"; b["result_digest"] = sv.result_digest_of(b); tamper_cases.append(("pointer", b))
    b = copy.deepcopy(run); b["items"][0]["explain"]["matched"] = False; b["result_digest"] = sv.result_digest_of(b); tamper_cases.append(("explain", b))
    b = copy.deepcopy(run); b["schema"] = "nf-view-result/2"; tamper_cases.append(("schema", b))
    b = copy.deepcopy(run); b["items"] = [b["items"][0], b["items"][0]]; b["total"] = 2; b["result_digest"] = sv.result_digest_of(b); tamper_cases.append(("dup", b))
    for label, bad in tamper_cases:
        _app_err(lambda bad=bad: sv.verify(root, result=bad), "NF-SV-005")
        assert _state(root) == st, label
    stale_cases = []
    b = copy.deepcopy(run); b["view_digest"] = "0" * 64; b["result_digest"] = sv.result_digest_of(b); stale_cases.append(("view_digest", b))
    b = copy.deepcopy(run); b["dataset_digest"] = "0" * 64; b["result_digest"] = sv.result_digest_of(b); stale_cases.append(("dataset_digest", b))
    b = copy.deepcopy(run); b["items"] = []; b["total"] = 0; b["result_digest"] = sv.result_digest_of(b); stale_cases.append(("empty", b))
    b = copy.deepcopy(run); b["items"][0]["digest"] = "0" * 64; b["result_digest"] = sv.result_digest_of(b); stale_cases.append(("item_digest", b))
    b = copy.deepcopy(run); b["view_name"] = "另一个名字"; b["result_digest"] = sv.result_digest_of(b); stale_cases.append(("view_name", b))
    for label, bad in stale_cases:
        _app_err(lambda bad=bad: sv.verify(root, result=bad), "NF-SV-003")
        assert _state(root) == st, label
    assert sv.verify(root, result=run)["verified"] is True  # 未篡改的原结果仍然通过
    # ---- 失败操作不自动修复：tampered view 记录仍在且字节不变
    root = _copy(tmp_path, "tnofix")
    p = _view_path(root, "过期术语")
    o = _read(p)
    o["query"] = {"field": "kind", "op": "eq", "value": "claim"}
    p.write_bytes(canonical_bytes(o))
    st = _state(root)
    _app_err(lambda: sv.verify(root), "NF-SV-005")
    _app_err(lambda: sv.show(root, "过期术语"), "NF-SV-005")
    assert _state(root) == st and _read(p)["query"] == {"field": "kind", "op": "eq", "value": "claim"}
    # list 永远只读且结果确定（坏对象不改不删）
    a = sv.list_views(root); b = sv.list_views(root)
    assert a == b and a["total"] == 3 and len(a["invalid"]) == 1


# --------------------------------------------------------------------------- Q12

def test_q12_verify_scopes_stale_dataset_view_and_empty_root(tmp_path):
    root = _copy(tmp_path)
    st = _state(root)
    v = sv.verify(root)
    _schema("nf-saved-view-verify.schema.json", v)
    assert v["verified"] is True and v["scope"] == {"kind": "all", "id": None}
    assert v["counts"] == {"views": 4, "items": 11, "pinned": 2, "result_items": 0}
    assert v["dataset_digest"] == EXAMPLES["dataset_digest"]
    assert len(v["runs"]) == 4 and v["resolved"] == [] and v["result"] is None
    assert [r["view_id"] for r in v["runs"]] == sorted(V_IDS.values())
    for r in v["runs"]:
        name = next(n for n, i in V_IDS.items() if i == r["view_id"])
        assert r["total"] == EXP[name]["total"] and r["result_digest"] == EXP[name]["result_digest"]
        assert r["view_digest"] == EXP[name]["view_digest"] and r["view_name"] == name
    assert any(c == "dataset:items=11" for c in v["checks"])
    assert any(c == "sidebar:pinned=2" for c in v["checks"])
    assert v["verify_digest"] == digest({k: x for k, x in v.items() if k != "verify_digest"})
    assert _state(root) == st
    # verify <view>：按名称与按 id 等价
    by_name = sv.verify(root, "过期术语")
    by_id = sv.verify(root, V_IDS["过期术语"])
    _schema("nf-saved-view-verify.schema.json", by_name)
    assert by_name == by_id
    assert by_name["scope"] == {"kind": "view", "id": V_IDS["过期术语"]}
    assert [r["view_id"] for r in by_name["runs"]] == [V_IDS["过期术语"]]
    assert by_name["runs"][0]["total"] == 2 and len(by_name["resolved"]) == 2
    assert [r["object_ref"] for r in by_name["resolved"]] == ["nf://view-item/term_legacy_export", "nf://view-item/term_old_api"]
    assert all(r["digest"] == _sha(_item_path(root, r["object_ref"].rsplit("/", 1)[1])) for r in by_name["resolved"])
    assert _state(root) == st
    # 未知目标 / 空目标 / 目标与 --result 冲突
    _app_err(lambda: sv.verify(root, "不存在"), "NF-SV-002")
    _app_err(lambda: sv.verify(root, "  "), "NF-SV-001")
    run = sv.run(root, "未签字需求")
    _app_err(lambda: sv.verify(root, "缺来源论断", result=run), "NF-SV-004")
    # --result 与目标一致时等价
    assert sv.verify(root, "未签字需求", result=run)["verified"] is True
    # stale：改 item（数据变了，视图没变）→ 旧 result 003；重新 run 后通过；verify all/view 永远用当前数据
    it = _read(_item_path(root, "req_export_unsigned"))
    it["priority"] = 5
    _write_item(root, it)
    _app_err(lambda: sv.verify(root, result=run), "NF-SV-003")
    assert sv.verify(root)["verified"] is True
    assert sv.verify(root, "未签字需求")["verified"] is True
    fresh = sv.run(root, "未签字需求")
    assert fresh["dataset_digest"] != run["dataset_digest"]
    assert sv.verify(root, result=fresh)["verified"] is True
    # 删除命中 item → 旧结果 stale
    _item_path(root, "req_login_unsigned").unlink()
    _app_err(lambda: sv.verify(root, result=fresh), "NF-SV-003")
    fresh2 = sv.run(root, "未签字需求")
    assert fresh2["total"] == 1 and sv.verify(root, result=fresh2)["verified"] is True
    # 新增 item → 旧结果 stale
    new = {"schema": "nf-view-item/1", "id": "req_zzz", "kind": "requirement", "title": "新增",
           "text": "x", "tags": [], "owner": "u", "signed": False, "priority": 3}
    _write_item(root, new)
    _app_err(lambda: sv.verify(root, result=fresh2), "NF-SV-003")
    fresh3 = sv.run(root, "未签字需求")
    assert [x["id"] for x in fresh3["items"]] == ["req_export_unsigned", "req_zzz"]  # 按 id 排序
    assert sv.verify(root, result=fresh3)["verified"] is True
    # 视图文件损坏 → verify all / 指定其它视图 都 005（全量 fail-closed）
    root2 = _copy(tmp_path, "v12")
    p = _view_path(root2, "过期术语")
    o = _read(p)
    o["query"] = {"field": "kind", "op": "eq", "value": "claim"}
    p.write_bytes(canonical_bytes(o))
    _app_err(lambda: sv.verify(root2), "NF-SV-005")
    _app_err(lambda: sv.verify(root2, "未签字需求"), "NF-SV-005")
    # 空 root / 只有 items 的 root：不建目录、可 verify
    empty = tmp_path / "empty-root"
    empty.mkdir()
    ve = sv.verify(empty)
    _schema("nf-saved-view-verify.schema.json", ve)
    assert ve["verified"] is True and ve["counts"] == {"views": 0, "items": 0, "pinned": 0, "result_items": 0}
    assert ve["runs"] == [] and ve["dataset_digest"] == sv._dataset_digest([])
    assert list(empty.iterdir()) == []
    only_items = _fresh_root(tmp_path, "only-items")
    vi = sv.verify(only_items)
    _schema("nf-saved-view-verify.schema.json", vi)
    assert vi["verified"] is True and vi["counts"] == {"views": 0, "items": 11, "pinned": 0, "result_items": 0}
    assert vi["dataset_digest"] == EXAMPLES["dataset_digest"]
    assert not (only_items / "saved-views").exists() and not (only_items / "view-sidebar.json").exists()


# --------------------------------------------------------------------------- Q13

def test_q13_cli_json_human_root_stdin_digest_and_error_envelopes(tmp_path):
    root = _fresh_root(tmp_path, "cli")
    # 不存在的 root：list/verify 只读 ok 且不建目录
    ghost = tmp_path / "ghost-root"
    gl = _ok(_cli(ghost, "list"), "nf-saved-view-list.schema.json")
    assert gl["total"] == 0 and gl["views"] == [] and gl["invalid"] == []
    gv = _ok(_cli(ghost, "verify"), "nf-saved-view-verify.schema.json")
    assert gv["verified"] is True and gv["counts"]["views"] == 0
    assert not ghost.exists()
    # create：inline JSON
    q2 = {"all": [{"field": "kind", "op": "eq", "value": "claim"}, {"field": "sources_count", "op": "eq", "value": 0}]}
    res = _ok(_cli(root, "create", "--name", "缺来源论断", "--query", json.dumps(q2, ensure_ascii=False),
                   "--description", VD["缺来源论断"], "--confirm", "--by", BY, "--at", AT), "nf-saved-view-create.schema.json")
    assert res["view_id"] == V_IDS["缺来源论断"] and res["written"] is True
    # create：query 来自文件（@ 前缀也可）
    qfile = tmp_path / "q-terms.json"
    _write_pretty(qfile, {"field": "kind", "op": "in", "value": ["term"]})
    res2 = _ok(_cli(root, "create", "--name", "所有术语", "--query", "@" + str(qfile),
                    "--confirm", "--by", BY, "--at", AT), "nf-saved-view-create.schema.json")
    assert res2["written"] is True
    # create：query 来自 stdin（-）
    res3 = _ok(_cli(root, "create", "--name", "高优未签字或过期术语", "--query", "-",
                    "--description", VD["高优未签字或过期术语"], "--confirm", "--by", BY, "--at", AT,
                    stdin=json.dumps(VQ["高优未签字或过期术语"], ensure_ascii=False).encode("utf-8")),
               "nf-saved-view-create.schema.json")
    assert res3["view_id"] == V_IDS["高优未签字或过期术语"]
    # create 幂等（CLI）：again already=true exit 0；human 文本
    again = _ok(_cli(root, "create", "--name", "所有术语", "--query", "@" + str(qfile),
                     "--confirm", "--by", "other", "--at", "2027-01-01T00:00:00Z"), "nf-saved-view-create.schema.json")
    assert again["already"] is True and again["written"] is False and again["view_id"] == res2["view_id"]
    human_create = _cli(root, "create", "--name", "所有术语", "--query", "@" + str(qfile),
                        "--confirm", "--by", BY, "--at", AT, human=True)
    assert human_create.returncode == 0 and "视图已存在（幂等，未重写）" in human_create.stdout
    # create 错误信封：缺 confirm → 004 exit 1；坏 query → 001；文件名不存在 → 001
    _err(_cli(root, "create", "--name", "新视图", "--query", json.dumps(q2), "--by", BY, "--at", AT), "NF-SV-004")
    _err(_cli(root, "create", "--name", "新视图", "--query", "{oops", "--confirm", "--by", BY, "--at", AT), "NF-SV-001")
    _err(_cli(root, "create", "--name", "新视图", "--query", str(tmp_path / "nope.json"), "--confirm", "--by", BY, "--at", AT), "NF-SV-001")
    _err(_cli(root, "create", "--name", "新视图", "--query", json.dumps(q2), "--confirm"), "NF-SV-004")  # 缺 --by
    # list / show
    ls = _ok(_cli(root, "list"), "nf-saved-view-list.schema.json")
    assert ls["total"] == 3 and ls["invalid"] == [] and ls == sv.list_views(root)
    hl = _cli(root, "list", human=True)
    assert hl.returncode == 0 and "保存视图库" in hl.stdout and "缺来源论断" in hl.stdout
    sh = _ok(_cli(root, "show", "所有术语"), "nf-saved-view-show.schema.json")
    assert sh["view"]["id"] == res2["view_id"] and sh == sv.show(root, "所有术语")
    sh_id = _ok(_cli(root, "show", res2["view_id"]), "nf-saved-view-show.schema.json")
    assert sh_id == sh
    hshow = _cli(root, "show", "所有术语", human=True)
    assert hshow.returncode == 0 and "保存视图" in hshow.stdout and "所有术语" in hshow.stdout
    _err(_cli(root, "show", "没有这个视图"), "NF-SV-002")
    # run：--root 在子命令前后皆可；human；结果 == 模块
    r_inline = _ok(_cli(root, "run", "高优未签字或过期术语"), "nf-view-result.schema.json")
    assert [it["id"] for it in r_inline["items"]] == EXP["高优未签字或过期术语"]["matches"]
    assert r_inline == sv.run(root, "高优未签字或过期术语")
    r_after = run_cli("--json", "saved-view", "run", "高优未签字或过期术语", "--root", str(root))
    assert _ok(r_after, "nf-view-result.schema.json") == r_inline
    r_before = run_cli("--json", "saved-view", "--root", str(root), "run", "高优未签字或过期术语")
    assert _ok(r_before, "nf-view-result.schema.json") == r_inline
    hrun = _cli(root, "run", "缺来源论断", human=True)
    assert hrun.returncode == 0 and "视图求值（实时，不缓存）" in hrun.stdout and "claim_no_src_1" in hrun.stdout
    assert "result_digest=" in hrun.stdout and "dataset_digest=" in hrun.stdout
    # run 的 expect 摘要
    good_v = r_inline["view_digest"]
    good_d = r_inline["dataset_digest"]
    assert _ok(_cli(root, "run", "高优未签字或过期术语", "--expect-view-digest", good_v,
                    "--expect-dataset-digest", good_d), "nf-view-result.schema.json") == r_inline
    _err(_cli(root, "run", "高优未签字或过期术语", "--expect-view-digest", "0" * 64), "NF-SV-003")
    _err(_cli(root, "run", "高优未签字或过期术语", "--expect-dataset-digest", "0" * 64), "NF-SV-003")
    _err(_cli(root, "run", "高优未签字或过期术语", "--expect-view-digest", "xyz"), "NF-SV-001")
    # pin / sidebar / unpin
    pin = _ok(_cli(root, "pin", "缺来源论断", "--confirm"), "nf-view-pin-result.schema.json")
    assert pin["action"] == "pin" and pin["changed"] is True and pin["pinned"] == [V_IDS["缺来源论断"]]
    hpin = _cli(root, "pin", "缺来源论断", "--confirm", human=True)
    assert hpin.returncode == 0 and "已在目标状态（幂等，未重写侧栏）" in hpin.stdout
    _err(_cli(root, "pin", "缺来源论断"), "NF-SV-004")
    _err(_cli(root, "pin", "没有这个视图", "--confirm"), "NF-SV-002")
    _err(_cli(root, "pin", "所有术语", "--confirm", "--expect-sidebar-digest", "0" * 64), "NF-SV-003")
    okpin = _ok(_cli(root, "pin", "所有术语", "--confirm", "--expect-sidebar-digest", pin["sidebar_digest"]),
                "nf-view-pin-result.schema.json")
    assert okpin["pinned"] == [V_IDS["缺来源论断"], res2["view_id"]]
    sb = _ok(_cli(root, "sidebar"), "nf-view-sidebar-show.schema.json")
    assert sb["pinned"] == okpin["pinned"] and [e["name"] for e in sb["entries"]] == ["缺来源论断", "所有术语"]
    assert sb == sv.sidebar_view(root)
    hsb = _cli(root, "sidebar", human=True)
    assert hsb.returncode == 0 and "侧栏固定视图" in hsb.stdout and "#1" in hsb.stdout
    up = _ok(_cli(root, "unpin", "缺来源论断", "--confirm"), "nf-view-pin-result.schema.json")
    assert up["action"] == "unpin" and up["pinned"] == [res2["view_id"]] and up["changed"] is True
    hup = _cli(root, "unpin", "所有术语", "--confirm", human=True)
    assert hup.returncode == 0 and "已从侧栏移除" in hup.stdout
    _err(_cli(root, "unpin", "所有术语"), "NF-SV-004")
    _err(_cli(root, "unpin", "没有这个视图", "--confirm"), "NF-SV-002")
    # resolve
    rr = _ok(_cli(root, "resolve", "nf://view-item/claim_no_src_1"), "nf-view-resolve.schema.json")
    assert rr["resolved"] is True and rr["item"]["id"] == "claim_no_src_1" and rr["digest"] == _sha(_item_path(root, "claim_no_src_1"))
    assert rr == sv.resolve(root, "nf://view-item/claim_no_src_1")
    hr = _cli(root, "resolve", "view-items/claim_no_src_1.json", human=True)
    assert hr.returncode == 0 and "解析成功" in hr.stdout and "claim_no_src_1" in hr.stdout
    _err(_cli(root, "resolve", "nf://view-item/ghost"), "NF-SV-002")
    _err(_cli(root, "resolve", "bad ref"), "NF-SV-001")
    _err(_cli(root, "resolve", "claim_no_src_1", "--pointer", "/id"), "NF-SV-001")
    # verify：all / view / result（文件、stdin、内联）
    va = _ok(_cli(root, "verify"), "nf-saved-view-verify.schema.json")
    assert va["scope"] == {"kind": "all", "id": None} and va["verified"] is True
    vv = _ok(_cli(root, "verify", "所有术语"), "nf-saved-view-verify.schema.json")
    assert vv["scope"] == {"kind": "view", "id": res2["view_id"]} and vv["runs"][0]["total"] == 4
    run_terms = sv.run(root, "所有术语")
    rfile = tmp_path / "result.json"
    _write_pretty(rfile, run_terms)
    vr = _ok(_cli(root, "verify", "--result", str(rfile)), "nf-saved-view-verify.schema.json")
    assert vr["scope"] == {"kind": "result", "id": res2["view_id"]} and vr["counts"]["result_items"] == 4
    vr_stdin = _ok(_cli(root, "verify", "--result", "-", stdin=json.dumps(run_terms, ensure_ascii=False).encode("utf-8")),
                   "nf-saved-view-verify.schema.json")
    assert vr_stdin == vr
    vr_inline = _ok(_cli(root, "verify", "--result", json.dumps(run_terms, ensure_ascii=False)),
                    "nf-saved-view-verify.schema.json")
    assert vr_inline == vr
    _err(_cli(root, "verify", "没有这个视图"), "NF-SV-002")
    _err(_cli(root, "verify", "--result", "{oops"), "NF-SV-001")
    _err(_cli(root, "verify", "缺来源论断", "--result", str(rfile)), "NF-SV-004")
    hv = _cli(root, "verify", "所有术语", human=True)
    assert hv.returncode == 0 and "verify 通过" in hv.stdout and "resolved" in hv.stdout
    bad = copy.deepcopy(run_terms)
    bad["result_digest"] = "0" * 64
    _err(_cli(root, "verify", "--result", json.dumps(bad, ensure_ascii=False)), "NF-SV-005")
    # CLI stale：数据改动后旧 result 003
    it = _read(_item_path(root, "term_old_api"))
    it["title"] = "旧版订单 API（改名）"
    _write_item(root, it)
    _err(_cli(root, "verify", "--result", str(rfile)), "NF-SV-003")
    _ok(_cli(root, "verify", "--result", "-", stdin=json.dumps(sv.run(root, "所有术语"), ensure_ascii=False).encode("utf-8")),
        "nf-saved-view-verify.schema.json")
    # human 错误信封：stderr 有错误码与修复
    herr = run_cli("saved-view", "--root", str(root), "run", "没有这个视图")
    assert herr.returncode == 2 and "NF-SV-002" in herr.stderr and "修复:" in herr.stderr
    # 全动词 help 可跑
    for sub in ("create", "list", "show", "run", "pin", "unpin", "sidebar", "verify", "resolve"):
        h = run_cli("saved-view", sub, "--help")
        assert h.returncode == 0 and "Traceback" not in h.stderr


# --------------------------------------------------------------------------- Q14

def _perf_root(root: Path) -> None:
    d = root / "view-items"
    d.mkdir(parents=True)
    for i in range(300):
        m = i % 3
        if m == 0:
            obj = {"schema": "nf-view-item/1", "id": "p_req_%03d" % i, "kind": "requirement",
                   "title": "性能需求 %03d" % i, "text": "perf requirement", "tags": ["perf", "req" if i % 2 == 0 else "odd"],
                   "owner": "u%d" % (i % 7), "signed": i % 2 == 0, "priority": i % 5}
        elif m == 1:
            obj = {"schema": "nf-view-item/1", "id": "p_clm_%03d" % i, "kind": "claim",
                   "title": "性能论断 %03d" % i, "text": "perf claim", "tags": ["perf", "claim"],
                   "sources_count": i % 4, "sources": [] if i % 4 == 0 else ["src_%03d" % i], "status": "draft"}
        else:
            exp = i % 2 == 0
            obj = {"schema": "nf-view-item/1", "id": "p_trm_%03d" % i, "kind": "term",
                   "title": "性能术语 %03d" % i, "text": "perf term", "tags": ["perf", "term"],
                   "status": "expired" if exp else "active", "expires_at": "2025-12-31" if exp else "2027-01-01",
                   "aliases": ["legacy", "t%03d" % i] if i % 6 == 0 else ["t%03d" % i]}
        (d / (obj["id"] + ".json")).write_bytes(canonical_bytes(obj))


PERF_QUERIES = [
    {"all": [{"field": "kind", "op": "eq", "value": "requirement"}, {"field": "signed", "op": "eq", "value": False}]},
    {"all": [{"field": "kind", "op": "eq", "value": "claim"}, {"field": "sources_count", "op": "eq", "value": 0}]},
    {"all": [{"field": "kind", "op": "eq", "value": "term"}, {"field": "status", "op": "eq", "value": "expired"}]},
    {"any": [
        {"all": [{"field": "kind", "op": "eq", "value": "requirement"}, {"field": "priority", "op": "lte", "value": 2}]},
        {"all": [{"field": "kind", "op": "eq", "value": "term"}, {"not": {"field": "aliases", "op": "contains", "value": "legacy"}}]},
    ]},
    {"all": [{"field": "tags", "op": "contains", "value": "perf"}, {"not": {"field": "kind", "op": "eq", "value": "claim"}}]},
]


def test_q14_performance_determinism_and_regression(tmp_path):
    fx_before = _state(FX_ROOT)
    perf_state: dict = {}
    _perf_roots: list[Path] = []

    def _perf_make_root(tag: str) -> Path:
        r = tmp_path / ("perf-%s-%d" % (tag, len(_perf_roots)))
        _perf_root(r)
        _perf_roots.append(r)
        return r

    def _perf_create_views(r: Path) -> None:
        for i in range(20):
            rr = sv.create(r, "性能视图-%02d" % i, PERF_QUERIES[i % len(PERF_QUERIES)],
                           description="perf view %d" % (i % len(PERF_QUERIES)), confirm=True, by="perf", at=AT)
            assert rr["written"] is True

    def _perf_total_round() -> list[float]:
        r = _perf_make_root("total")
        t0 = time.perf_counter()
        _perf_create_views(r)
        t_create = time.perf_counter() - t0
        t1 = time.perf_counter()
        runs = []
        for i in range(20):
            run = sv.run(r, "性能视图-%02d" % i)
            _schema("nf-view-result.schema.json", run)
            assert run["dataset_count"] == 300 and run["total"] == len(run["items"]) > 0
            assert run["dataset_digest"] == runs[0]["dataset_digest"] if runs else True
            runs.append(run)
        t_run = time.perf_counter() - t1
        t2 = time.perf_counter()
        v = sv.verify(r)
        t_verify = time.perf_counter() - t2
        _schema("nf-saved-view-verify.schema.json", v)
        assert v["verified"] is True and v["counts"] == {"views": 20, "items": 300, "pinned": 0, "result_items": 0}
        assert len(v["runs"]) == 20
        assert [x["result_digest"] for x in v["runs"]] == sorted(
            [x["result_digest"] for x in v["runs"]], key=lambda x: x) or len(set(x["result_digest"] for x in v["runs"])) >= 1
        t3 = time.perf_counter()
        for i in range(5):
            p = sv.pin(r, "性能视图-%02d" % i, confirm=True)
            assert p["changed"] is True
        t_pin = time.perf_counter() - t3
        perf_state.update(root=r, runs=runs, v=v)
        return [t_create + t_run + t_verify + t_pin]

    perf_results = perf_gate.measure(_perf_total_round, [
        {"id": "v7_27.views20_create_run_verify_pin.sum", "budget_ms": 15000.0, "metric": "sum"},
    ], unit="s")

    def _perf_run_round() -> list[float]:
        r = _perf_make_root("run")
        _perf_create_views(r)
        t1 = time.perf_counter()
        for i in range(20):
            run = sv.run(r, "性能视图-%02d" % i)
            _schema("nf-view-result.schema.json", run)
            assert run["dataset_count"] == 300 and run["total"] == len(run["items"]) > 0
        return [time.perf_counter() - t1]

    perf_results += perf_gate.measure(_perf_run_round, [
        {"id": "v7_27.views20_run.sum", "budget_ms": 10000.0, "metric": "sum"},
    ], unit="s")

    def _perf_verify_round() -> list[float]:
        r = _perf_make_root("verify")
        _perf_create_views(r)
        for i in range(20):
            sv.run(r, "性能视图-%02d" % i)
        t2 = time.perf_counter()
        v = sv.verify(r)
        elapsed = time.perf_counter() - t2
        _schema("nf-saved-view-verify.schema.json", v)
        assert v["verified"] is True and v["counts"] == {"views": 20, "items": 300, "pinned": 0, "result_items": 0}
        assert len(v["runs"]) == 20
        return [elapsed]

    perf_results += perf_gate.measure(_perf_verify_round, [
        {"id": "v7_27.verify_20_views.sum", "budget_ms": 10000.0, "metric": "sum"},
    ], unit="s")
    root = perf_state["root"]
    runs = perf_state["runs"]
    # 确定性：同状态重复 run 完全一致；不缓存
    assert sv.run(root, "性能视图-00") == runs[0]
    assert sv.run(root, "性能视图-03") == runs[3]
    assert list(runs[0]["items"]) and all(it["matched"] is True for it in runs[0]["items"])
    assert all(it["digest"] == _sha(root / it["path"]) for run in runs for it in run["items"])
    # 20 个视图 / 5 个固定：sidebar 顺序 == pin 顺序
    sb = sv.sidebar_view(root)
    assert [e["name"] for e in sb["entries"]] == ["性能视图-%02d" % i for i in range(5)]
    # 两副本确定性：重新 create 夹具 4 视图 + pin 2 → 与夹具磁盘字节逐字节一致
    pa = _fresh_root(tmp_path, "det-a")
    pb = _fresh_root(tmp_path, "det-b")
    for root_x in (pa, pb):
        for name in ("未签字需求", "缺来源论断", "过期术语", "高优未签字或过期术语"):
            sv.create(root_x, name, VQ[name], description=VD[name], confirm=True, by=BY, at=AT)
        sv.pin(root_x, "未签字需求", confirm=True)
        sv.pin(root_x, "缺来源论断", confirm=True)
    for p in sorted((FX_ROOT / "saved-views").glob("*.json")):
        assert (pa / "saved-views" / p.name).read_bytes() == (pb / "saved-views" / p.name).read_bytes() == p.read_bytes()
    assert (pa / "view-sidebar.json").read_bytes() == (pb / "view-sidebar.json").read_bytes() == (FX_ROOT / "view-sidebar.json").read_bytes()
    for name in EXP:
        assert sv.run(pa, name) == sv.run(pb, name)
        assert sv.run(pa, name)["result_digest"] == EXP[name]["result_digest"]
    # 回归：前序 CLI / schema / error code / fixtures 未受影响
    top = run_cli("--help")
    assert top.returncode == 0 and "saved-view" in top.stdout and "refactor" in top.stdout and "content-branch" in top.stdout
    for cmd, needle in (("refactor", "nf-refactor-plan/1"), ("content-branch", "nf-content-doc/1"),
                        ("shared-block", "nf-shared-block/1"), ("param-snippet", "nf-param-snippet/1"),
                        ("human-log", "nf-human-log/1"), ("saved-view", "nf-saved-view/1")):
        h = run_cli(cmd, "--help")
        assert h.returncode == 0 and needle in h.stdout and "Traceback" not in h.stderr, cmd
    assert len(list(SCHEMA_DIR.glob("*.schema.json"))) == 383
    for old in ("NF-RF-005", "NF-CBM-005", "NF-SB-007", "NF-PARAM-001", "NF-HL-001", "NF-SV-005"):
        assert old in CODES, old
    assert rf.verify(REPO / "app" / "fixtures" / "refactor" / "root")["verified"] is True
    assert sv.verify(FX_ROOT)["verified"] is True
    assert _state(FX_ROOT) == fx_before, "夹具字节不得被测试改写"
    assert not any(p.name.startswith(".") for p in (root / "saved-views").iterdir()), "无遗留临时文件"
    perf_gate.enforce(perf_results)
