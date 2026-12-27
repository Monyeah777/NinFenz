"""V7-23 带参片段库（nf-param-snippet/1）e2e（14 道）。

覆盖 S1–S5：12 个 closed schema / fixture / help / 错误码 NF-PSN-001..010 / 文档；
create/show/list 的确定性 id/digest 与幂等；参数替换、default、integer/boolean 类型、缺失必填逐条
missing+details+hint、未知参数、类型错、组合错误全部零写且无半成品 text；值含 {{ / }} 拒绝注入、
绝不二次解析（默认值/字面量同样拒绝）；嵌套 {{>child k=v / k={{parent}}}} 的转发/引号/默认展开，
trace/used/params_digest/text_digest/expansion_digest 独立复算；缺子片段/嵌套缺参/多余参数/字面量类型错；
自循环、A→B→A（create/update 写闸精确链零写）、手改自洽循环记录在展开时仍报 005、深度上限；
update --confirm + --revision 乐观锁、revision/history/previous_digest 链、旧版本文件保留可 show --revision；
父/祖父片段不复制正文、子片段更新后下次 render/expand/export 自动取新内容、references 正反向；
export 受控目录（manifest/expansion/sources/text，sha256/bytes/digests、无 {{ 残留、自包含从 sources 重放）；
旧 export 源更新后字节不变可 verify（stale=true）、--current 报 stale 007、重新 export 新 export_id 两者并存；
export tamper 矩阵（改文本/清单/源/重签/多文件/少文件/改 export_id/改 provided 重签）；snippet 存储 tamper
矩阵（current/versions/history/额外版本/坏文件）与缺目标；insert 受控写/幂等/拒绝覆盖；CLI human/--json/
--root 前后置/@values/stdin/--param；两副本全流程字节确定、性能、既有 help 与顶层 schema 383 回归。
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
from nf_app import param_snippet as ps  # noqa: E402
from nf_app.canonical import canonical_bytes, digest, sha256_hex  # noqa: E402
from nf_app.errors import AppError  # noqa: E402
import perf_gate

PLAN_DOC = REPO / ".nf-logs" / "plans" / "2026-12-15_V7-23_PARAMETERIZED_SNIPPET_LIBRARY_TOP_BENCHMARK.md"
PS_SCHEMA_DIR = SCHEMA_DIR / "param-snippet"
FX = REPO / "app" / "fixtures" / "param-snippet" / "root"
EXAMPLES = json.loads((REPO / "app" / "fixtures" / "param-snippet" / "examples.json").read_text(encoding="utf-8"))
SCHEMA_FILES = sorted([
    "nf-param-snippet.schema.json", "nf-param-snippet-expansion.schema.json", "nf-param-snippet-show.schema.json",
    "nf-param-snippet-list.schema.json", "nf-param-snippet-create.schema.json", "nf-param-snippet-update.schema.json",
    "nf-param-snippet-references.schema.json", "nf-param-snippet-export.schema.json",
    "nf-param-snippet-manifest.schema.json", "nf-param-snippet-sources.schema.json",
    "nf-param-snippet-verify.schema.json", "nf-param-snippet-insert.schema.json",
])
PS_CODES = {"NF-PSN-001": 1, "NF-PSN-002": 1, "NF-PSN-003": 1, "NF-PSN-004": 1, "NF-PSN-005": 1,
            "NF-PSN-006": 1, "NF-PSN-007": 3, "NF-PSN-008": 3, "NF-PSN-009": 2, "NF-PSN-010": 1}
CODES = {c["code"]: c for c in json.loads((SCHEMA_DIR / "error_codes.json").read_text(encoding="utf-8"))["codes"]}
FOOTER = "页脚"
NOTICE = "产品公告"
FOOTER_ID = ps.snippet_id_for_name(FOOTER)
NOTICE_ID = ps.snippet_id_for_name(NOTICE)
VALS = {"product": "星图", "code": "A-007"}
TEXT_V2 = "【星图】编号 A-007 · 页脚 v2 · © 2026 · 数量 3"


def _cli(root: Path, *args: str, human: bool = False):
    prefix = ("param-snippet", "--root", str(root)) if human else ("--json", "param-snippet", "--root", str(root))
    return run_cli(*prefix, *args)


def _ok(res) -> dict:
    env = res.envelope()
    assert env["ok"] is True and res.returncode == 0, (env, res.stderr[:1000], res.stdout[:600])
    return env["result"]


def _err(res, code: str) -> dict:
    env = res.envelope()
    assert env["ok"] is False and env["error"]["code"] == code, (env, res.stderr[:1000], res.stdout[:600])
    assert env["error"].get("message") and env["error"].get("fix"), env
    assert res.returncode == CODES[code]["exit"], (code, res.returncode, CODES[code]["exit"])
    return env


def _app_err(fn, code: str) -> AppError:
    with pytest.raises(AppError) as ei:
        fn()
    assert ei.value.code == code, (ei.value.code, ei.value.message)
    assert ei.value.message and ei.value.fix
    return ei.value


def _read(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def _write(path: Path, data: bytes | str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(data, str):
        path.write_text(data, encoding="utf-8")
    else:
        path.write_bytes(data)


def _write_json(path: Path, obj) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _state(root: Path) -> dict:
    if not root.exists():
        return {}
    return {p.relative_to(root).as_posix(): _sha(p) for p in sorted(root.rglob("*")) if p.is_file()}


def _schema(name: str, obj) -> None:
    Draft202012Validator(_read(PS_SCHEMA_DIR / name)).validate(obj)


def _fresh(tmp_path: Path, name: str = "root") -> Path:
    root = tmp_path / name
    shutil.copytree(FX, root)
    return root


def _create(root: Path, doc: dict) -> dict:
    return ps.create_snippet(root, doc)


def _render(root: Path, ref=NOTICE, values=None, **kw) -> dict:
    return ps.render_snippet(root, ref, values=VALS if values is None else values, **kw)


def _footer_body(version_text: str) -> str:
    return "编号 {{code}} · " + version_text + " · © {{year}}"


def _store_raw(root: Path, name: str, body: str, params=None, by: str = "test") -> dict:
    """绕过写闸直接写一份自洽(自摘要/id/history/版本文件一致)的存储记录，用于运行时循环/深度等防御测试。"""
    name_sid = ps.snippet_id_for_name(name)
    plist = ps._norm_params(params or [], code="NF-PSN-001")
    tokens = ps.parse_body(body)
    refs = ps._references(tokens)
    history = [{"revision": 1, "by": by, "changed": ["params", "body"], "previous_digest": None}]
    rec = ps._build_record(name, plist, body, tokens, refs, 1, history)
    _write(ps._snippet_path(root, name_sid), canonical_bytes(rec))
    _write(ps._versions_dir(root, name_sid) / "v1.json", canonical_bytes(rec))
    return rec


# --------------------------------------------------------------------------- Q01


def test_q01_schemas_fixture_help_codes_docs():
    assert sorted(p.name for p in PS_SCHEMA_DIR.glob("*.schema.json")) == SCHEMA_FILES
    for name in SCHEMA_FILES:
        doc = _read(PS_SCHEMA_DIR / name)
        Draft202012Validator.check_schema(doc)
        assert doc.get("additionalProperties") is False and doc.get("type") == "object", name
    assert len(list(SCHEMA_DIR.glob("*.schema.json"))) == 383  # 子目录 schema 不改顶层计数
    main = _read(PS_SCHEMA_DIR / "nf-param-snippet.schema.json")
    assert main["properties"]["schema"] == {"const": "nf-param-snippet/1"}
    assert set(main["required"]) == {"schema", "id", "name", "revision", "params", "body", "references",
                                     "history", "snippet_digest"}
    assert main["$defs"]["param_def"]["additionalProperties"] is False
    assert set(main["$defs"]["param_def"]["required"]) == {"name", "required", "type"}
    assert set(main["$defs"]["trace_entry"]["required"]) == {
        "seq", "snippet_id", "name", "revision", "snippet_digest", "depth", "parent_seq", "call_path",
        "values", "args", "defaults_used", "unused_params", "output_digest", "children"}
    assert _read(PS_SCHEMA_DIR / "nf-param-snippet-expansion.schema.json")["properties"]["schema"] == {
        "const": "nf-param-snippet-expansion/1"}
    assert _read(PS_SCHEMA_DIR / "nf-param-snippet-manifest.schema.json")["properties"]["schema"] == {
        "const": "nf-param-snippet-manifest/1"}
    assert _read(PS_SCHEMA_DIR / "nf-param-snippet-verify.schema.json")["properties"]["issues"]["maxItems"] == 0
    for code, exit_code in PS_CODES.items():
        assert code in CODES, code
        assert CODES[code]["exit"] == exit_code and CODES[code]["severity"] == "error"
        assert CODES[code]["message"].strip() and CODES[code]["fix"].strip()
    # 夹具是真实可校验的带参片段库：页脚 v1→v2（history 2 版），产品公告引用页脚当前版
    lst = ps.list_snippets(FX)
    assert lst["schema"] == "nf-param-snippet-list/1" and lst["count"] == 2 and lst["invalid_count"] == 0
    _schema("nf-param-snippet-list.schema.json", lst)
    footer = ps.load_snippet(FX, FOOTER)
    _schema("nf-param-snippet.schema.json", footer)
    assert footer["id"] == FOOTER_ID and footer["revision"] == 2 and len(footer["history"]) == 2
    assert footer["history"][1]["previous_digest"] == _read(
        FX / "param-snippets" / "versions" / FOOTER_ID / "v1.json")["snippet_digest"]
    notice = ps.load_snippet(FX, NOTICE)
    assert notice["references"] == [FOOTER_ID]
    before = _state(FX)
    exp = _render(FX)
    _schema("nf-param-snippet-expansion.schema.json", exp)
    assert exp["text"] == TEXT_V2 and "{{" not in exp["text"] and "}}" not in exp["text"]
    assert exp["unresolved"] == [] and exp["missing"] == [] and exp["unknown"] == [] and exp["type_errors"] == []
    show = ps.show_snippet(FX, NOTICE)
    _schema("nf-param-snippet-show.schema.json", show)
    refs = ps.references_snippet(FX, FOOTER)
    _schema("nf-param-snippet-references.schema.json", refs)
    ver = ps.verify_target(FX, FOOTER)
    _schema("nf-param-snippet-verify.schema.json", ver)
    assert ver["verified"] is True and ver["mode"] == "live" and ver["checks"]["acyclic"] is True
    assert _state(FX) == before  # 只读面零写

    res = run_cli("param-snippet", "--help")
    assert res.returncode == 0 and "param-snippet" in res.stdout
    for sub in ("create", "update", "show", "list", "render", "expand", "insert", "export", "verify", "references"):
        assert sub in res.stdout, sub
        r = run_cli("param-snippet", sub, "--help")
        assert r.returncode == 0 and sub in r.stdout, (sub, r.stderr[:400])
    cli_md = (REPO / "app" / "docs" / "CLI.md").read_text(encoding="utf-8")
    assert "## 85." in cli_md and "param-snippet" in cli_md and "nf-param-snippet/1" in cli_md
    assert "NF-PSN-005" in cli_md and "NF-PSN-008" in cli_md and "test_v7_23_e2e.py" in cli_md
    plan_doc = PLAN_DOC.read_text(encoding="utf-8")
    assert "## 10." in plan_doc and "nf-param-snippet/1" in plan_doc and "test_v7_23_e2e.py" in plan_doc


# --------------------------------------------------------------------------- Q02


def test_q02_create_show_list_deterministic_closed_and_idempotent(tmp_path):
    root = _fresh(tmp_path)
    doc = {"name": "测试页脚", "params": [{"name": "code", "required": True},
                                         {"name": "year", "required": False, "default": "2026"}],
           "body": "测试 {{code}}/{{year}}"}
    f = _write_json(tmp_path / "create.json", doc)
    res = _ok(_cli(root, "create", "--file", str(f)))
    _schema("nf-param-snippet-create.schema.json", res)
    sid = ps.snippet_id_for_name("测试页脚")
    rec = ps.load_snippet(root, "测试页脚")
    assert rec == res["snippet"] and rec["id"] == sid and rec["revision"] == 1
    assert rec["params"] == [{"name": "code", "required": True, "type": "string"},
                             {"name": "year", "required": False, "type": "string", "default": "2026"}]
    assert rec["references"] == [] and rec["snippet_digest"] == res["snippet_digest"]
    assert rec["snippet_digest"] == digest({k: v for k, v in rec.items() if k != "snippet_digest"})
    assert res["create_digest"] == digest({k: v for k, v in res.items() if k != "create_digest"})
    assert res["path"] == "param-snippets/" + sid + ".json" and res["written"] is True and res["already"] is False
    assert res["changed"] is True and res["references"] == []
    cur_bytes = (root / res["path"]).read_bytes()
    v1_bytes = (root / "param-snippets" / "versions" / sid / "v1.json").read_bytes()
    assert cur_bytes == v1_bytes == canonical_bytes(rec)
    _schema("nf-param-snippet.schema.json", rec)

    # 同内容重复 create 幂等：字节不变、already=true
    before = _state(root)
    res2 = _ok(_cli(root, "create", "--file", str(f)))
    assert res2["already"] is True and res2["written"] is False and res2["changed"] is False
    assert res2["snippet"] == rec and _state(root) == before
    # 同名异内容拒绝覆盖，零写
    f2 = _write_json(tmp_path / "create-diff.json", {**doc, "body": "不同正文 {{code}}/{{year}}"})
    e = _err(_cli(root, "create", "--file", str(f2)), "NF-PSN-010")
    assert e["result"]["written"] is False and _state(root) == before

    # list：排序确定、digest 可复算、只读
    lst = _ok(_cli(root, "list"))
    _schema("nf-param-snippet-list.schema.json", lst)
    assert lst["count"] == 3 and lst["invalid_count"] == 0
    assert [s["id"] for s in lst["snippets"]] == sorted([s["id"] for s in lst["snippets"]])
    row = next(s for s in lst["snippets"] if s["id"] == sid)
    assert row == {"id": sid, "name": "测试页脚", "revision": 1, "param_count": 2, "reference_count": 0,
                   "snippet_digest": rec["snippet_digest"]}
    assert lst["list_digest"] == digest({k: v for k, v in lst.items() if k != "list_digest"})
    assert _state(root) == before

    # show by name / by id：返回完整记录+versions+checks
    for ref in ("测试页脚", sid):
        sh = _ok(_cli(root, "show", ref))
        _schema("nf-param-snippet-show.schema.json", sh)
        assert sh["snippet"] == rec and sh["requested_revision"] is None and sh["current_revision"] == 1
        assert sh["versions"] == [{"revision": 1, "snippet_digest": rec["snippet_digest"], "current": True}]
        assert sh["history"] == rec["history"] and sh["missing_children"] == []
        assert sh["checks"] == {"schema": True, "snippet_digest": True, "id": True, "history": True,
                                "current_version": True, "references_consistent": True}
        assert sh["show_digest"] == digest({k: v for k, v in sh.items() if k != "show_digest"})
    assert _state(root) == before

    # closed 输入校验矩阵：全部 NF-PSN-001，零写
    base = {"name": "坏片段", "params": [{"name": "x", "required": True}], "body": "ok {{x}}"}
    bad_docs = [
        {**base, "id": "snp_0000000000000000"},                                # 派生字段不得自给
        {"params": base["params"], "body": base["body"]},                       # 缺 name
        {**base, "name": "  空白名字"},                                          # name 首尾空白
        {**base, "params": [{"name": "1x", "required": True}]},                 # 参数名非法
        {**base, "params": [{"name": "x", "required": True}, {"name": "x", "required": False}]},  # 重复参数
        {**base, "params": [{"name": "x", "required": True, "type": "number"}]},  # 未知类型
        {**base, "params": [{"name": "x", "required": True, "default": "d"}]},   # required+default
        {**base, "params": [{"name": "x", "required": False, "type": "integer", "default": "3"}]},  # 默认值类型
        {**base, "body": "未声明 {{nope}}"},                                     # body 用未声明参数
        {**base, "body": "{{x"},                                                # 占位未闭合
        {**base, "body": "坏 }} 结尾 {{x}}"},                                    # 字面 }} 未配对
        {**base, "body": "{{>页脚 code=\"{{x}}\" }}"},                          # 字面量含模板定界符
        {**base, "body": "{{>页脚 code={{nope}}}}"},                            # 转发未声明参数
        {**base, "body": "{{>页脚 code='a' code='b'}}"},                         # 重复传参
        {**base, "body": "{{>页脚 code='a'"},                                   # 嵌套调用未闭合
        {**base, "params": [{**base["params"][0], "extra": 1}]},                # 参数额外字段
    ]
    for i, bd in enumerate(bad_docs):
        p = _write_json(tmp_path / f"bad-{i}.json", bd)
        e = _err(_cli(root, "create", "--file", str(p)), "NF-PSN-001")
        assert e["error"]["message"] and _state(root) == before, i
    # 坏 JSON / 不存在的 --file
    badjson = tmp_path / "bad.json"
    badjson.write_text("{not json", encoding="utf-8")
    _err(_cli(root, "create", "--file", str(badjson)), "NF-PSN-001")
    _err(_cli(root, "create", "--file", str(tmp_path / "missing.json")), "NF-PSN-001")
    assert _state(root) == before
    # 未知 show 目标 009
    _err(_cli(root, "show", "根本不存在的片段"), "NF-PSN-009")
    _err(_cli(root, "show", "snp_0000000000000000"), "NF-PSN-009")


# --------------------------------------------------------------------------- Q03


def test_q03_params_substitution_default_types_missing_unknown_combined(tmp_path):
    root = _fresh(tmp_path)
    before = _state(root)
    # values JSON：default 生效
    res = _ok(_cli(root, "render", NOTICE, "--values", json.dumps(VALS, ensure_ascii=False)))
    _schema("nf-param-snippet-expansion.schema.json", res)
    assert res["text"] == TEXT_V2
    assert res["values"] == {"product": "星图", "code": "A-007", "count": 3}
    assert res["provided"] == VALS and res["defaults_used"] == ["count"]
    assert res["root"] == {"snippet_id": NOTICE_ID, "name": NOTICE, "revision": 1,
                           "snippet_digest": ps.load_snippet(root, NOTICE)["snippet_digest"]}
    t0 = res["trace"][0]
    assert t0["args"]["product"] == {"source": "provided", "value": "星图"}
    assert t0["args"]["count"] == {"source": "default", "value": 3}
    assert t0["values"] == res["values"] and t0["parent_seq"] is None and t0["depth"] == 0
    assert t0["children"] == [2] and t0["unused_params"] == []
    assert _state(root) == before  # render 只读零写

    # 显式给 count：覆盖 default；--param 按声明类型解析 integer
    r5 = _ok(_cli(root, "render", NOTICE, "--values", json.dumps({"product": "星图", "code": "A-007", "count": 5},
                                                                 ensure_ascii=False)))
    assert r5["text"] == "【星图】编号 A-007 · 页脚 v2 · © 2026 · 数量 5"
    assert r5["defaults_used"] == [] and r5["values"]["count"] == 5 and r5["provided"]["count"] == 5
    rp = _ok(_cli(root, "render", NOTICE, "--param", "product=星图", "--param", "code=A-007", "--param", "count=7"))
    assert rp["text"].endswith("数量 7") and rp["values"]["count"] == 7 and isinstance(rp["values"]["count"], int)
    assert rp["expansion_digest"] != r5["expansion_digest"] and rp["params_digest"] == digest(rp["values"])

    # 缺必填：result.missing / missing_details / hint；无 text、零写
    e = _err(_cli(root, "render", NOTICE, "--values", json.dumps({"product": "星图"}, ensure_ascii=False)), "NF-PSN-002")
    r = e["result"]
    assert r["text"] is None and r["missing"] == ["code"] and r["error_kind"] == "params"
    md = r["missing_details"][0]
    assert md["name"] == "code" and md["snippet_id"] == NOTICE_ID and md["expected"] == "string"
    assert md["path"] == NOTICE_ID and "code" in md["hint"] and ("--values" in md["hint"] or "--param" in md["hint"])
    assert "code" in e["error"]["message"] and "code" in e["error"]["fix"] or "--param" in e["error"]["fix"]
    assert _state(root) == before
    # 全缺：两个必填都列出（default 的 count 不列）
    e2 = _err(_cli(root, "render", NOTICE), "NF-PSN-002")
    assert e2["result"]["missing"] == ["product", "code"]
    assert [d["name"] for d in e2["result"]["missing_details"]] == ["product", "code"]
    assert _state(root) == before

    # 未知参数（根）：003，列出 unknown 明细
    e3 = _err(_cli(root, "render", NOTICE, "--values", json.dumps({**VALS, "bogus": 1}, ensure_ascii=False)),
              "NF-PSN-003")
    assert e3["result"]["unknown"] == ["bogus"] and e3["result"]["text"] is None
    assert e3["result"]["unknown_details"][0] == {"snippet_id": NOTICE_ID, "name": "bogus", "path": NOTICE_ID}
    e3b = _err(_cli(root, "render", NOTICE, "--param", "product=星图", "--param", "code=A-007", "--param", "bogus=1"),
               "NF-PSN-003")
    assert e3b["result"]["unknown"] == ["bogus"]

    # 类型错：JSON 字符串给 integer / bool 给 integer / --param 非数字给 integer
    for badcount, actual in (("3", "string"), (True, "boolean")):
        e4 = _err(_cli(root, "render", NOTICE, "--values",
                       json.dumps({**VALS, "count": badcount}, ensure_ascii=False)), "NF-PSN-004")
        te = e4["result"]["type_errors"][0]
        assert te == {"snippet_id": NOTICE_ID, "name": "count", "path": NOTICE_ID, "expected": "integer",
                      "actual": actual}
        assert e4["result"]["text"] is None
    e4b = _err(_cli(root, "render", NOTICE, "--param", "product=星图", "--param", "code=A-007",
                    "--param", "count=abc"), "NF-PSN-004")
    assert e4b["result"]["type_errors"][0]["actual"] == "string"
    assert _state(root) == before

    # 组合错误：一次列三类，主码按 missing > unknown > type；全部 details 都在 result，零写
    ec = _err(_cli(root, "render", NOTICE, "--values", json.dumps({"bogus": 1, "count": "x"})), "NF-PSN-002")
    rc = ec["result"]
    assert rc["missing"] == ["product", "code"] and rc["unknown"] == ["bogus"]
    assert [t["name"] for t in rc["type_errors"]] == ["count"] and rc["text"] is None
    assert "product" in ec["error"]["message"] and "bogus" in ec["error"]["message"] and "count" in ec["error"]["message"]

    # boolean/integer 类型与 0/false 边界（不能被当作缺失）
    _create(root, {"name": "开关", "params": [{"name": "on", "required": True, "type": "boolean"},
                                              {"name": "n", "required": True, "type": "integer"}],
                   "body": "on={{on}}, n={{n}}"})
    rb = _render(root, "开关", {"on": False, "n": 0})
    assert rb["text"] == "on=false, n=0" and rb["values"] == {"on": False, "n": 0}
    et = _app_err(lambda: _render(root, "开关", {"on": "true", "n": 0}), "NF-PSN-004")
    assert et.result["type_errors"][0]["name"] == "on" and et.result["type_errors"][0]["expected"] == "boolean"

    # 可选但无 default 且被 body 使用：缺值必须报缺参（不静默空串），hint 指出可加 default
    _create(root, {"name": "可选无默认", "params": [{"name": "x", "required": False, "type": "string"}],
                   "body": "X={{x}}"})
    eo = _app_err(lambda: _render(root, "可选无默认", {}), "NF-PSN-002")
    assert eo.result["missing"] == ["x"] and "default" in eo.result["missing_details"][0]["hint"]
    assert _render(root, "可选无默认", {"x": "v"})["text"] == "X=v"
    # 可选无 default 且 body 未用：省略不报错，记录 unused_params
    _create(root, {"name": "闲置参数", "params": [{"name": "u", "required": False}], "body": "固定文本"})
    ru = _render(root, "闲置参数", {})
    assert ru["text"] == "固定文本" and ru["trace"][0]["unused_params"] == ["u"] and ru["values"] == {}


# --------------------------------------------------------------------------- Q04


def test_q04_values_are_data_never_reexpanded_injection_rejected_zero_write(tmp_path):
    root = _fresh(tmp_path)
    _create(root, {"name": "机密内容", "body": "TOP-SECRET-42"})
    _create(root, {"name": "回显", "params": [{"name": "v", "required": True}], "body": "[{{v}}]"})
    before = _state(root)
    for bad in ("{{>机密内容}}", "{{v}}", "{{code}}", "x{{y}}z", "a}}b", "{{", "}}", "{{>页脚 code='A'}}"):
        e = _app_err(lambda b=bad: _render(root, "回显", {"v": b}), "NF-PSN-001")
        assert e.result["reason"] == "template_delimiter" and e.result["param"] == "v" and e.result["text"] is None
    assert _state(root) == before
    # 单花括号/类似语法的普通文本按数据原样输出，不执行、不递归
    for literal in ("{v}", "单{花}括号", "eval(1+1)", "TOP-SECRET-42", "前缀 {>机密内容}"):
        r = _render(root, "回显", {"v": literal})
        assert r["text"] == "[" + literal + "]" and r["text_digest"] == sha256_hex(("[" + literal + "]").encode("utf-8"))
        assert r["trace"][0]["values"] == {"v": literal}
    # 值的普通文本里出现机密内容名字也不会被当子片段调用；最终文本没有生效的模板
    r = _render(root, "回显", {"v": "机密内容"})
    assert r["text"] == "[机密内容]" and r["node_count"] == 1 and len(r["used"]) == 1

    # default 含模板定界符 → create 拒绝；update 同样拒绝且零写
    e = _app_err(lambda: _create(root, {"name": "坏默认", "params": [
        {"name": "x", "required": False, "default": "{{>机密内容}}"}], "body": "{{x}}"}), "NF-PSN-001")
    assert "default" in e.message and _state(root) == before
    e2 = _app_err(lambda: ps.update_snippet(root, "回显", {"body": "{{v}}{{>回显}}"}, revision=1, confirm=True),
                  "NF-PSN-005")
    assert len(e2.result["cycle"]) == 2 and _state(root) == before  # 自引用循环先被写闸拒
    e3 = _app_err(lambda: ps.update_snippet(root, "回显", {"params": [
        {"name": "v", "required": True}, {"name": "d", "required": False, "default": "x{{y}}"}],
        "body": "[{{v}}]{{d}}"}, revision=1, confirm=True), "NF-PSN-001")
    assert _state(root) == before

    # 带注入值的 export/insert 在写任何文件前拒绝：不产生导出/插入目录
    e4 = _app_err(lambda: ps.export_snippet(root, "回显", "inj", values={"v": "{{>机密内容}}"}, confirm=True),
                  "NF-PSN-001")
    e5 = _app_err(lambda: ps.insert_snippet(root, "回显", "inj.txt", values={"v": "{{>机密内容}}"}, confirm=True),
                  "NF-PSN-001")
    assert not (root / "snippet-exports").exists() and not (root / "snippet-inserts").exists()
    assert _state(root) == before


# --------------------------------------------------------------------------- Q05


def test_q05_nested_expansion_forward_defaults_trace_used_digests(tmp_path):
    root = _fresh(tmp_path)
    before = _state(root)
    exp = _render(root, NOTICE, VALS)
    _schema("nf-param-snippet-expansion.schema.json", exp)
    assert exp["text"] == TEXT_V2 and exp["unresolved"] == [] and "{{" not in exp["text"] and "}}" not in exp["text"]
    assert exp["depth"] == 1 and exp["node_count"] == 2 and len(exp["trace"]) == 2
    t1, t2 = exp["trace"]
    assert (t1["seq"], t1["parent_seq"], t1["depth"]) == (1, None, 0)
    assert (t2["seq"], t2["parent_seq"], t2["depth"]) == (2, 1, 1)
    assert t1["snippet_id"] == NOTICE_ID and t1["name"] == NOTICE and t1["revision"] == 1
    assert t2["snippet_id"] == FOOTER_ID and t2["name"] == FOOTER and t2["revision"] == 2
    assert t1["call_path"] == [NOTICE_ID] and t2["call_path"] == [NOTICE_ID, FOOTER_ID]
    assert t1["children"] == [2] and t2["children"] == []
    assert t2["values"] == {"code": "A-007", "year": "2026"}
    assert t2["args"] == {"code": {"source": "forward", "value": "A-007"},
                          "year": {"source": "default", "value": "2026"}}
    assert t2["defaults_used"] == ["year"] and t2["unused_params"] == []
    leaf_text = "编号 A-007 · 页脚 v2 · © 2026"
    assert t2["output_digest"] == sha256_hex(leaf_text.encode("utf-8"))
    assert t1["output_digest"] == sha256_hex(TEXT_V2.encode("utf-8")) == exp["text_digest"]
    assert exp["text_digest"] == sha256_hex(exp["text"].encode("utf-8"))
    assert exp["params_digest"] == digest(exp["values"])
    assert exp["expansion_digest"] == digest({k: v for k, v in exp.items() if k != "expansion_digest"})
    assert exp["used"] == [
        {"snippet_id": NOTICE_ID, "name": NOTICE, "revision": 1, "count": 1, "first_seq": 1,
         "snippet_digest": ps.load_snippet(root, NOTICE)["snippet_digest"]},
        {"snippet_id": FOOTER_ID, "name": FOOTER, "revision": 2, "count": 1, "first_seq": 2,
         "snippet_digest": ps.load_snippet(root, FOOTER)["snippet_digest"]},
    ]
    # trace 中 revision/snippet_digest 对应冻结的真实记录
    assert t2["snippet_digest"] == ps.load_snippet(root, FOOTER)["snippet_digest"]
    assert _state(root) == before

    # expand CLI 与 render JSON 相同；human 有 trace；--copy 只输出文本
    ex = _ok(_cli(root, "expand", NOTICE, "--values", json.dumps(VALS, ensure_ascii=False)))
    assert ex == exp
    human = _cli(root, "expand", NOTICE, "--values", json.dumps(VALS, ensure_ascii=False), human=True)
    assert human.returncode == 0
    assert "#1 产品公告" in human.stdout and "#2 页脚" in human.stdout and TEXT_V2 in human.stdout
    copy = _cli(root, "expand", NOTICE, "--values", json.dumps(VALS, ensure_ascii=False), "--copy", human=True)
    assert copy.returncode == 0 and copy.stdout.strip() == TEXT_V2

    # 同一子片段调用两次：trace 顺序、used.count、first_seq、node_count/depth
    _create(root, {"name": "重复调用", "body": "{{>页脚 code='A'}}|{{>页脚 code='B'}}"})
    rep = _render(root, "重复调用", {})
    assert rep["text"] == "编号 A · 页脚 v2 · © 2026|编号 B · 页脚 v2 · © 2026"
    assert rep["node_count"] == 3 and rep["depth"] == 1 and [t["seq"] for t in rep["trace"]] == [1, 2, 3]
    assert [t["parent_seq"] for t in rep["trace"]] == [None, 1, 1]
    assert rep["trace"][0]["children"] == [2, 3]
    assert rep["trace"][1]["args"]["code"] == {"source": "literal", "value": "A"}
    assert rep["trace"][2]["args"]["code"] == {"source": "literal", "value": "B"}
    fu = next(u for u in rep["used"] if u["snippet_id"] == FOOTER_ID)
    assert fu["count"] == 2 and fu["first_seq"] == 2
    assert len(rep["used"]) == 2 and rep["used"][0]["snippet_id"] == ps.snippet_id_for_name("重复调用")
    assert rep["trace"][0]["output_digest"] == sha256_hex(rep["text"].encode("utf-8"))

    # 父参数转发覆盖子片段 default；父层 default 生效并记录
    _create(root, {"name": "外层", "params": [{"name": "code", "required": True},
                                              {"name": "year", "required": False, "default": "2020"}],
                   "body": "{{>页脚 code={{code}} year={{year}}}}"})
    out = _render(root, "外层", {"code": "Z"})
    assert out["text"] == "编号 Z · 页脚 v2 · © 2020"
    assert out["trace"][0]["defaults_used"] == ["year"]
    assert out["trace"][1]["defaults_used"] == []
    assert out["trace"][1]["values"] == {"code": "Z", "year": "2020"}
    assert out["trace"][1]["args"] == {"code": {"source": "forward", "value": "Z"},
                                       "year": {"source": "forward", "value": "2020"}}
    # 双引号字面量可含空格
    _create(root, {"name": "空格字面量", "body": '{{>页脚 code="A B"}}'})
    sp = _render(root, "空格字面量", {})
    assert sp["text"] == "编号 A B · 页脚 v2 · © 2026"


# --------------------------------------------------------------------------- Q06


def test_q06_nested_missing_undefined_cycle_self_depth_all_rejected_zero_write(tmp_path):
    root = _fresh(tmp_path)
    # 1) 未定义子片段：create 允许（前向引用），render 报 006 精确链 + missing_child
    ghost = ps.snippet_id_for_name("幽灵")
    _create(root, {"name": "悬空调用", "body": "前{{>幽灵}}后"})
    sid_call = ps.snippet_id_for_name("悬空调用")
    assert ps.load_snippet(root, "悬空调用")["references"] == [ghost]
    before = _state(root)
    e = _app_err(lambda: _render(root, "悬空调用", {}), "NF-PSN-006")
    assert e.result["missing_child"] == ghost and e.result["chain"] == [sid_call, ghost]
    assert ghost in e.message and sid_call in e.message
    assert _state(root) == before
    _err(_cli(root, "render", "悬空调用"), "NF-PSN-006")

    # 2) 嵌套缺必填：002，details 指向子片段与调用链，hint 明示
    _create(root, {"name": "缺参调用", "body": "{{>页脚}}"})
    call_id = ps.snippet_id_for_name("缺参调用")
    before = _state(root)
    e = _app_err(lambda: _render(root, "缺参调用", {}), "NF-PSN-002")
    assert e.result["missing"] == ["code"] and e.result["text"] is None
    md = e.result["missing_details"][0]
    assert md["snippet_id"] == FOOTER_ID and md["path"] == call_id + " -> " + FOOTER_ID
    assert "code" in md["hint"] and "页脚" in md["hint"]
    assert "code" in e.message and _state(root) == before

    # 3) 嵌套多余参数：003，details 指向子片段
    _create(root, {"name": "多传调用", "body": "{{>页脚 code='A' bogus='B'}}"})
    e = _app_err(lambda: _render(root, "多传调用", {}), "NF-PSN-003")
    assert e.result["unknown"] == ["bogus"]
    ud = e.result["unknown_details"][0]
    assert ud["snippet_id"] == FOOTER_ID and ud["name"] == "bogus"
    assert ud["path"].endswith(FOOTER_ID) and ps.snippet_id_for_name("多传调用") in ud["path"]

    # 4) 子片段字面量类型错：004
    _create(root, {"name": "数量", "params": [{"name": "n", "required": True, "type": "integer"}], "body": "n={{n}}"})
    _create(root, {"name": "错字面量调用", "body": "{{>数量 n=abc}}"})
    before = _state(root)
    e = _app_err(lambda: _render(root, "错字面量调用", {}), "NF-PSN-004")
    assert e.result["type_errors"][0]["snippet_id"] == ps.snippet_id_for_name("数量")
    assert e.result["type_errors"][0]["expected"] == "integer"
    assert e.result["type_errors"][0]["actual"] == "string" and e.result["text"] is None
    assert _state(root) == before

    # 5) 自循环 create：005 精确链 A -> A，零写（不产生 current/version 文件）
    before = _state(root)
    e = _app_err(lambda: _create(root, {"name": "自环", "body": "X{{>自环}}"}), "NF-PSN-005")
    self_id = ps.snippet_id_for_name("自环")
    assert e.result["cycle"] == [self_id, self_id] and e.result["cycle_path"] == self_id + " -> " + self_id
    assert self_id in e.message and " -> " in e.message
    assert _state(root) == before
    assert not (root / "param-snippets" / (self_id + ".json")).exists()
    assert not (root / "param-snippets" / "versions" / self_id).exists()
    _err(_cli(root, "create", "--file", str(_write_json(tmp_path / "self.json",
                                                        {"name": "自环", "body": "X{{>自环}}"}))), "NF-PSN-005")
    assert _state(root) == before

    # 6) A→B→A：update 写闸检测精确环链，零写
    a_rec = _create(root, {"name": "环A", "params": [{"name": "x", "required": True}], "body": "A:{{x}}"})["snippet"]
    b_id = _create(root, {"name": "环B", "params": [{"name": "x", "required": True}],
                          "body": "B({{>环A x={{x}}}})"})["snippet"]["id"]
    a_id = a_rec["id"]
    assert ps.load_snippet(root, "环B")["references"] == [a_id]
    before = _state(root)
    patch = _write_json(tmp_path / "a-cycle.json", {"body": "A{{>环B x='q'}}"})
    e = _err(_cli(root, "update", "环A", "--file", str(patch), "--revision", "1", "--confirm"), "NF-PSN-005")
    assert e["result"]["cycle"] == [a_id, b_id, a_id]
    assert e["result"]["cycle_path"] == a_id + " -> " + b_id + " -> " + a_id
    assert e["result"]["cycle_path"] in e["error"]["message"]
    assert _state(root) == before
    assert ps.load_snippet(root, "环A")["revision"] == 1 and ps.load_snippet(root, "环A")["body"] == "A:{{x}}"
    # 非循环更新仍可正常进行（写闸没有破坏后续写）
    up = ps.update_snippet(root, "环A", {"body": "A2:{{x}}"}, revision=1, confirm=True)
    assert up["revision"] == 2 and up["written"] is True

    # 7) 运行时循环防御：绕过写闸手写自洽循环记录（自摘要/id/history/版本一致），展开仍报 005
    cyc_a = _store_raw(root, "手环甲", "甲{{>手环乙}}")
    _store_raw(root, "手环乙", "乙{{>手环甲}}")
    bid2 = ps.snippet_id_for_name("手环乙")
    before = _state(root)
    e = _app_err(lambda: _render(root, "手环甲", {}), "NF-PSN-005")
    assert e.result["cycle"] == [cyc_a["id"], bid2, cyc_a["id"]]
    assert e.result["cycle_path"] == cyc_a["id"] + " -> " + bid2 + " -> " + cyc_a["id"]
    assert _state(root) == before
    e = _app_err(lambda: ps.verify_target(root, "手环甲"), "NF-PSN-008")
    assert e.result["tamper"] == "stored cycle"
    # 手写自循环记录
    selfraw = _store_raw(root, "手自环", "自{{>手自环}}")
    e = _app_err(lambda: _render(root, "手自环", {}), "NF-PSN-005")
    assert e.result["cycle"] == [selfraw["id"], selfraw["id"]]

    # 8) 深度上限：depth <= 16 允许（L16: 17 节点），depth=17 报 006 带 max_depth/depth/chain，零写
    _store_raw(root, "L0", "L0:{{v}}", [{"name": "v", "required": True}])
    for i in range(1, 18):
        _store_raw(root, f"L{i}", f"L{i}({{{{>L{i - 1} v={{{{v}}}}}}}})", [{"name": "v", "required": True}])
    ok16 = _render(root, "L16", {"v": "z"})
    assert ok16["depth"] == 16 and ok16["node_count"] == 17
    assert ok16["trace"][-1]["depth"] == 16 and ok16["trace"][-1]["values"] == {"v": "z"}
    before = _state(root)
    e = _app_err(lambda: _render(root, "L17", {"v": "z"}), "NF-PSN-006")
    assert e.result["max_depth"] == 16 and e.result["depth"] == 17
    assert len(e.result["chain"]) == 18 and e.result["chain"][0] == ps.snippet_id_for_name("L17")
    assert e.result["chain"][-1] == ps.snippet_id_for_name("L0")
    assert "16" in e.message and _state(root) == before


# --------------------------------------------------------------------------- Q07


def test_q07_update_versions_history_confirm_revision_lock_and_show_old(tmp_path):
    root = _fresh(tmp_path)
    before_footer = _state(root)
    old = ps.load_snippet(root, FOOTER)
    old_v1_bytes = (root / "param-snippets" / "versions" / FOOTER_ID / "v1.json").read_bytes()
    old_v2_bytes = (root / "param-snippets" / "versions" / FOOTER_ID / "v2.json").read_bytes()
    old_cur_bytes = (root / "param-snippets" / (FOOTER_ID + ".json")).read_bytes()
    assert old["revision"] == 2 and old_v2_bytes == old_cur_bytes
    patch = _write_json(tmp_path / "footer-v4.json", {"body": _footer_body("页脚 v4")})
    up = _ok(_cli(root, "update", FOOTER, "--file", str(patch), "--revision", "2", "--confirm", "--by", "alice"))
    _schema("nf-param-snippet-update.schema.json", up)
    new = up["snippet"]
    assert up["revision"] == 3 and up["previous_revision"] == 2 and up["previous_digest"] == old["snippet_digest"]
    assert up["changed"] is True and up["changed"] is True and up["written"] is True and up["already"] is False
    assert up["snippet_digest"] == new["snippet_digest"]
    assert up["update_digest"] == digest({k: v for k, v in up.items() if k != "update_digest"})
    assert new["revision"] == 3 and new["name"] == FOOTER and new["id"] == FOOTER_ID and new["body"] == _footer_body("页脚 v4")
    assert new["params"] == old["params"] and new["references"] == old["references"] == []
    assert len(new["history"]) == 3 and new["history"][:2] == old["history"]
    assert new["history"][2] == {"revision": 3, "by": "alice", "changed": ["body"],
                                 "previous_digest": old["snippet_digest"]}
    assert new["snippet_digest"] == digest({k: v for k, v in new.items() if k != "snippet_digest"})
    assert ps.load_snippet(root, FOOTER) == new
    # 旧版本文件逐字节保留；新版本文件与 current 字节一致
    vdir = root / "param-snippets" / "versions" / FOOTER_ID
    assert sorted(p.name for p in vdir.iterdir()) == ["v1.json", "v2.json", "v3.json"]
    assert (vdir / "v1.json").read_bytes() == old_v1_bytes
    assert (vdir / "v2.json").read_bytes() == old_v2_bytes
    assert (vdir / "v3.json").read_bytes() == (root / "param-snippets" / (FOOTER_ID + ".json")).read_bytes() == canonical_bytes(new)

    # show 当前与被保留的旧 revision：各自内容/历史/状态正确；只读零写
    state_now = _state(root)
    sh = _ok(_cli(root, "show", FOOTER))
    _schema("nf-param-snippet-show.schema.json", sh)
    assert sh["snippet"] == new and sh["requested_revision"] is None and sh["current_revision"] == 3
    assert [v["revision"] for v in sh["versions"]] == [1, 2, 3]
    assert [v["current"] for v in sh["versions"]] == [False, False, True]
    assert sh["checks"] == {"schema": True, "snippet_digest": True, "id": True, "history": True,
                            "current_version": True, "references_consistent": True}
    for rev, expected_body, expected_digest in (
            (1, _footer_body("页脚 v1"), old_v1_bytes and old["history"][0]),
            (2, _footer_body("页脚 v2"), old["snippet_digest"]),
            (3, _footer_body("页脚 v4"), new["snippet_digest"])):
        so = _ok(_cli(root, "show", FOOTER, "--revision", str(rev)))
        _schema("nf-param-snippet-show.schema.json", so)
        assert so["snippet"]["revision"] == rev and so["snippet"]["body"] == expected_body
        assert so["requested_revision"] == rev and so["current_revision"] == 3
        assert len(so["snippet"]["history"]) == rev and so["history"] == so["snippet"]["history"]
        assert so["snippet"]["snippet_digest"] == (so["versions"][rev - 1]["snippet_digest"])
    assert _state(root) == state_now

    # 门禁：缺 --confirm→010 零写；--revision 过期→007 零写
    patch_stale = _write_json(tmp_path / "footer-stale.json", {"body": _footer_body("页脚 STALE")})
    e = _err(_cli(root, "update", FOOTER, "--file", str(patch_stale), "--revision", "3"), "NF-PSN-010")
    assert e["result"]["written"] is False and _state(root) == state_now
    e = _err(_cli(root, "update", FOOTER, "--file", str(patch_stale), "--revision", "2", "--confirm"), "NF-PSN-007")
    assert e["result"]["stale"] is True and e["result"]["current_revision"] == 3 and e["result"]["requested_revision"] == 2
    assert _state(root) == state_now
    # 不带 --revision 的确认更新基于当前版成功（乐观锁可选）
    # 同内容无变化：幂等，不涨 revision、字节不变
    samepatch = _write_json(tmp_path / "same.json", {"body": _footer_body("页脚 v4")})
    no = _ok(_cli(root, "update", FOOTER, "--file", str(samepatch), "--revision", "3", "--confirm"))
    assert no["already"] is True and no["written"] is False and no["changed"] is False and no["revision"] == 3
    assert no["snippet"] == new and _state(root) == state_now

    # patch 只允许 params/body（name/派生字段拒绝 001 零写）；未知目标 009
    for bad_patch in ({"name": "改名"}, {"id": "snp_0000000000000000"}, {"body": "x", "extra": 1}, {}, {"revision": 4}):
        bp = _write_json(tmp_path / "badpatch.json", bad_patch)
        _err(_cli(root, "update", FOOTER, "--file", str(bp), "--confirm"), "NF-PSN-001")
        assert _state(root) == state_now
    _err(_cli(root, "update", "不在库中的名字", "--file", str(samepatch), "--confirm"), "NF-PSN-009")
    assert _state(root) == state_now

    # 仅改 params：changed=["params"]，body 原样；新增默认值生效，子片段更新不被覆盖
    r0 = _create(root, {"name": "参数片段", "params": [{"name": "a", "required": True}, {"name": "b", "required": True}],
                        "body": "{{a}}-{{b}}"})["snippet"]
    assert _render(root, "参数片段", {"a": "1", "b": "2"})["text"] == "1-2"
    pp = _write_json(tmp_path / "params.json", {"params": [{"name": "a", "required": True},
                                                         {"name": "b", "required": False, "default": "B"}]})
    pu = _ok(_cli(root, "update", "参数片段", "--file", str(pp), "--revision", "1", "--confirm"))
    assert pu["revision"] == 2 and pu["snippet"]["history"][-1]["changed"] == ["params"]
    assert pu["snippet"]["body"] == r0["body"] and pu["references"] == []
    rr = _render(root, "参数片段", {"a": "1"})
    assert rr["text"] == "1-B" and rr["defaults_used"] == ["b"] and rr["trace"][0]["args"]["b"]["source"] == "default"


# --------------------------------------------------------------------------- Q08


def test_q08_one_place_update_reaches_direct_and_transitive_parents_without_copying(tmp_path):
    root = _fresh(tmp_path)
    refs0 = ps.references_snippet(root, FOOTER)
    _schema("nf-param-snippet-references.schema.json", refs0)
    assert refs0["target"] == {"snippet_id": FOOTER_ID, "name": FOOTER, "revision": 2,
                               "snippet_digest": ps.load_snippet(root, FOOTER)["snippet_digest"]}
    assert [p["name"] for p in refs0["direct_parents"]] == [NOTICE]
    assert refs0["direct_parents"][0]["snippet_id"] == NOTICE_ID
    assert refs0["transitive_parents"] == [] and refs0["children"] == [] and refs0["missing_children"] == []

    # 祖父片段：只写对产品公告的引用（by name→稳定 id），产品公告仍只写对页脚的引用
    gp = _create(root, {"name": "首页", "params": [{"name": "product", "required": True},
                                                 {"name": "code", "required": True}],
                        "body": "标题:{{>产品公告 product={{product}} code={{code}}}}"})["snippet"]
    assert gp["references"] == [NOTICE_ID]
    notice0 = ps.load_snippet(root, NOTICE)
    notice_bytes = (root / "param-snippets" / (NOTICE_ID + ".json")).read_bytes()
    assert notice0["body"] == "【{{product}}】{{>页脚 code={{code}} }} · 数量 {{count}}"
    assert "{{>页脚" in notice0["body"] and "编号" not in notice0["body"]  # 只写调用，不复制子片段正文
    assert notice0["references"] == [FOOTER_ID]  # references 按 id 解析/存储
    r1 = _render(root, "首页", {"product": "P", "code": "C"})
    assert r1["text"] == "标题:【P】编号 C · 页脚 v2 · © 2026 · 数量 3"
    assert r1["depth"] == 2 and r1["node_count"] == 3 and [t["depth"] for t in r1["trace"]] == [0, 1, 2]
    assert [t["snippet_id"] for t in r1["trace"]] == [gp["id"], NOTICE_ID, FOOTER_ID]
    assert r1["trace"][2]["call_path"] == [gp["id"], NOTICE_ID, FOOTER_ID]
    assert r1["trace"][1]["args"]["product"] == {"source": "forward", "value": "P"}
    assert r1["trace"][2]["args"]["code"] == {"source": "forward", "value": "C"}
    assert [u["name"] for u in r1["used"]] == ["首页", NOTICE, FOOTER]

    # 正反向 references：direct / transitive / children
    rf = ps.references_snippet(root, FOOTER)
    assert [p["name"] for p in rf["direct_parents"]] == [NOTICE]
    assert [p["name"] for p in rf["transitive_parents"]] == ["首页"]  # 间接父（不含 direct）
    rn = ps.references_snippet(root, NOTICE)
    assert [p["name"] for p in rn["direct_parents"]] == ["首页"]
    assert rn["transitive_parents"] == []
    assert [(c["name"], c["exists"]) for c in rn["children"]] == [(FOOTER, True)]
    assert rn["count"] == {"direct_parents": 1, "transitive_parents": 0, "children": 1, "missing_children": 0}
    assert rn["references_digest"] == digest({k: v for k, v in rn.items() if k != "references_digest"})
    rg = ps.references_snippet(root, "首页")
    assert rg["direct_parents"] == [] and rg["transitive_parents"] == [] and rg["count"]["children"] == 1

    # 一处改：只 update 页脚 body → 祖父/父下次 render 自动取新版本内容；父/祖父记录文件字节完全不变
    up = ps.update_snippet(root, FOOTER, {"body": _footer_body("页脚 v5-ONE-PLACE")}, revision=2, confirm=True,
                           by="bob")
    assert up["revision"] == 3
    assert (root / "param-snippets" / (NOTICE_ID + ".json")).read_bytes() == notice_bytes
    assert ps.load_snippet(root, NOTICE) == notice0
    assert ps.load_snippet(root, "首页") == gp
    r2 = _render(root, "首页", {"product": "P", "code": "C"})
    assert r2["text"] == "标题:【P】编号 C · 页脚 v5-ONE-PLACE · © 2026 · 数量 3"
    assert r2["trace"][2]["revision"] == 3 and r2["trace"][2]["snippet_digest"] == up["snippet_digest"]
    r3 = _render(root, NOTICE, {"product": "P", "code": "C"})
    assert "页脚 v5-ONE-PLACE" in r3["text"] and r3["trace"][1]["revision"] == 3
    # 页面未再 update 任何父；references 反映最新 revision
    rf2 = ps.references_snippet(root, FOOTER)
    assert [p["name"] for p in rf2["direct_parents"]] == [NOTICE]
    assert [p["name"] for p in rf2["transitive_parents"]] == ["首页"]
    # 旧 export（若在更新前生成）由 Q10 验证字节不变；这里确认库内旧版本仍可读
    assert ps.show_snippet(root, FOOTER, revision=2)["snippet"]["body"] == _footer_body("页脚 v2")
    _err(_cli(root, "references", "不存在"), "NF-PSN-009")


# --------------------------------------------------------------------------- Q09


def test_q09_export_package_manifest_digests_self_contained_verify_and_gates(tmp_path):
    root = _fresh(tmp_path)
    before = _state(root)
    res = _ok(_cli(root, "export", NOTICE, "--values", json.dumps(VALS, ensure_ascii=False),
                   "--out", "snippet-exports/notice-v2", "--confirm"))
    _schema("nf-param-snippet-export.schema.json", res)
    out = root / "snippet-exports" / "notice-v2"
    assert res["out"] == "snippet-exports/notice-v2" and res["written"] is True and res["already"] is False
    assert res["stale"] is False and res["verified"] is True and res["changed"] is True
    assert res["export_digest"] == digest({k: v for k, v in res.items() if k != "export_digest"})
    assert sorted(p.name for p in out.iterdir()) == ["expansion.json", "manifest.json", "sources.json", "text.txt"]
    manifest_raw = (out / "manifest.json").read_bytes()
    expansion_raw = (out / "expansion.json").read_bytes()
    sources_raw = (out / "sources.json").read_bytes()
    text_raw = (out / "text.txt").read_bytes()
    manifest = _read(out / "manifest.json")
    expansion = _read(out / "expansion.json")
    sources = _read(out / "sources.json")
    _schema("nf-param-snippet-manifest.schema.json", manifest)
    _schema("nf-param-snippet-expansion.schema.json", expansion)
    _schema("nf-param-snippet-sources.schema.json", sources)
    for raw, obj in ((manifest_raw, manifest), (expansion_raw, expansion), (sources_raw, sources)):
        assert raw == canonical_bytes(obj)  # canonical 字节
    # manifest 逐字段对账
    assert manifest["manifest_digest"] == digest({k: v for k, v in manifest.items() if k != "manifest_digest"})
    assert manifest["export_id"] == res["export_id"] and manifest["root"] == expansion["root"]
    assert manifest["expansion_digest"] == expansion["expansion_digest"] == res["expansion_digest"]
    assert manifest["text_digest"] == expansion["text_digest"] == res["text_digest"]
    assert manifest["text_bytes"] == len(text_raw) == len(expansion["text"].encode("utf-8"))
    eid = "pex_" + digest({"snippet_id": NOTICE_ID, "revision": 1,
                           "snippet_digest": ps.load_snippet(root, NOTICE)["snippet_digest"],
                           "params_digest": expansion["params_digest"],
                           "expansion_digest": expansion["expansion_digest"]})[:16]
    assert manifest["export_id"] == eid == res["export_id"]
    assert [f["path"] for f in manifest["files"]] == ["expansion.json", "sources.json", "text.txt"]
    assert [f["role"] for f in manifest["files"]] == ["expansion", "sources", "text"]
    for f in manifest["files"]:
        data = (out / f["path"]).read_bytes()
        assert f["sha256"] == sha256_hex(data) and f["bytes"] == len(data)
    assert manifest["files"] == res["files"]
    # expansion：与只读 render 完全一致，无占位残留，trace/used/digests 齐全可复算
    assert expansion == _render(root, NOTICE, VALS)
    assert expansion["text"] == TEXT_V2
    assert b"{{" not in text_raw and b"}}" not in text_raw and text_raw.decode("utf-8") == expansion["text"]
    assert expansion["unresolved"] == [] and expansion["expansion_digest"] == digest(
        {k: v for k, v in expansion.items() if k != "expansion_digest"})
    assert manifest["params"] == {"values": expansion["values"], "defaults_used": expansion["defaults_used"],
                                  "params_digest": expansion["params_digest"]}
    # sources 是导出时冻结的 liveness 副本：按首次使用顺序，内容与库中当前记录一致
    assert sources["root_id"] == NOTICE_ID and [s["name"] for s in sources["sources"]] == [NOTICE, FOOTER]
    assert sources["sources"][0] == ps.load_snippet(root, NOTICE)
    assert sources["sources"][1] == ps.load_snippet(root, FOOTER)

    # verify：export_id / 目录 / manifest.json 三种入口都通过，自包含（不依赖 live 成功也先重放）
    state_after_export = _state(root)
    v1 = _ok(_cli(root, "verify", res["export_id"]))
    v2 = _ok(_cli(root, "verify", str(out)))
    v3 = _ok(_cli(root, "verify", str(out / "manifest.json")))
    for v in (v1, v2, v3):
        _schema("nf-param-snippet-verify.schema.json", v)
        assert v["mode"] == "export" and v["verified"] is True and v["stale"] is False and v["issues"] == []
        assert v["export_id"] == res["export_id"] and v["manifest_digest"] == manifest["manifest_digest"]
        assert v["expansion_digest"] == expansion["expansion_digest"] and v["snippet_id"] == NOTICE_ID
        assert all(v["checks"].values()), v["checks"]
        assert v["checks"]["source_current"] is True and v["checks"]["reexpand"] is True
        assert all(x["current"] is True for x in v["live"]) and len(v["live"]) == 2
        assert v["live"][1]["frozen_revision"] == 2 and v["live"][1]["current_revision"] == 2
        assert v["missing_children"] == []
        assert v["verify_digest"] == digest({k: v for k, v in v.items() if k != "verify_digest"})
    assert _state(root) == state_after_export  # verify 只读零写

    # 同 out 重复导出幂等（already=true 不写）；不同 out 同内容也生成同一 export_id 的等价包
    r2 = _ok(_cli(root, "export", NOTICE, "--values", json.dumps(VALS, ensure_ascii=False),
                  "--out", "snippet-exports/notice-v2", "--confirm"))
    assert r2["already"] is True and r2["written"] is False and r2["changed"] is False
    assert r2["export_id"] == res["export_id"] and _state(root) == state_after_export
    r3 = _ok(_cli(root, "export", NOTICE, "--values", json.dumps(VALS, ensure_ascii=False), "--confirm",
                  "--out", "copy-again"))
    assert r3["out"] == "snippet-exports/copy-again" and r3["already"] is False and r3["written"] is True
    assert r3["export_id"] == res["export_id"] and (root / "snippet-exports" / "copy-again" / "text.txt").read_bytes() == text_raw
    v4 = _ok(_cli(root, "verify", res["export_id"]))
    assert v4["verified"] is True

    # 写闸/受控 out 矩阵：全部 010 零写（不产生新文件/不越界/不覆盖）
    state_now = _state(root)
    _err(_cli(root, "export", NOTICE, "--values", json.dumps(VALS, ensure_ascii=False),
              "--out", "snippet-exports/no-confirm"), "NF-PSN-010")
    # 缺必填参数的 export：002 零写（且不产生目录）
    _err(_cli(root, "export", NOTICE, "--values", json.dumps({"product": "X"}, ensure_ascii=False),
              "--out", "snippet-exports/missing-param", "--confirm"), "NF-PSN-002")
    assert _state(root) == state_now
    for bad_out in ("snippet-exports/../evil", "../evil", str(tmp_path / "evil"), "other-dir/x",
                    "snippet-exports\\evil", "/abs/evil", "snippet-exports/./evil", "snippet-exports/"):
        hi = _cli(root, "export", NOTICE, "--values", json.dumps(VALS, ensure_ascii=False),
                  "--out", bad_out, "--confirm")
        _err(hi, "NF-PSN-010")
        assert _state(root) == state_now, bad_out
    assert not (tmp_path / "evil").exists() and not (root / "evil").exists() and not (root / "other-dir").exists()
    # 已存在且异内容目录：拒绝覆盖，原内容保持
    occ = root / "snippet-exports" / "occupied"
    _write(occ / "keep.txt", "KEEP")
    state_occ = _state(root)
    _err(_cli(root, "export", NOTICE, "--values", json.dumps(VALS, ensure_ascii=False),
              "--out", "snippet-exports/occupied", "--confirm"), "NF-PSN-010")
    assert _state(root) == state_occ and (occ / "keep.txt").read_text(encoding="utf-8") == "KEEP"
    # 没有遗留临时目录/文件
    assert not [p for p in (root / "snippet-exports").iterdir() if p.name.startswith(".")]


# --------------------------------------------------------------------------- Q10


def test_q10_old_export_retained_after_update_stale_snapshot_and_new_export(tmp_path):
    root = _fresh(tmp_path)
    old = ps.export_snippet(root, NOTICE, "old-v2", values=VALS, confirm=True)
    out = root / "snippet-exports" / "old-v2"
    snap = _state(out)
    old_text = "【星图】编号 A-007 · 页脚 v2 · © 2026 · 数量 3"
    assert old["written"] is True and old["verified"] is True and old["stale"] is False
    up = ps.update_snippet(root, FOOTER, {"body": _footer_body("页脚 v6-NEW")}, revision=2, confirm=True, by="carol")
    assert up["revision"] == 3
    # 源更新后：live render 取新内容，旧 export 字节完全不变
    live_text = _render(root, NOTICE, VALS)["text"]
    assert live_text == "【星图】编号 A-007 · 页脚 v6-NEW · © 2026 · 数量 3"
    assert _state(out) == snap
    assert (out / "text.txt").read_text(encoding="utf-8") == old_text
    assert _read(out / "expansion.json")["text"] == old_text
    # 默认 verify：自包含完整性通过 verified=true，但 stale=true / source_current=false
    sv = _ok(_cli(root, "verify", old["export_id"]))
    _schema("nf-param-snippet-verify.schema.json", sv)
    assert sv["mode"] == "export" and sv["verified"] is True and sv["stale"] is True and sv["issues"] == []
    assert sv["checks"]["source_current"] is False and sv["checks"]["reexpand"] is True
    assert all(v for k, v in sv["checks"].items() if k != "source_current")
    f_live = next(x for x in sv["live"] if x["snippet_id"] == FOOTER_ID)
    n_live = next(x for x in sv["live"] if x["snippet_id"] == NOTICE_ID)
    assert f_live["frozen_revision"] == 2 and f_live["current_revision"] == 3 and f_live["current"] is False
    assert f_live["frozen_digest"] != f_live["current_digest"] and f_live["current_digest"] == up["snippet_digest"]
    assert n_live["current"] is True and n_live["frozen_revision"] == 1 and n_live["current_revision"] == 1
    assert _state(out) == snap  # verify 不改旧快照
    # 通过目录路径 verify 也得到同样 stale 结论
    sv_dir = _ok(_cli(root, "verify", str(out)))
    assert sv_dir["verified"] is True and sv_dir["stale"] is True
    # --current 要求源仍一致 → 007 exit 3，零写、不自动改写
    state_after_verify = _state(root)
    e = _err(_cli(root, "verify", old["export_id"], "--current"), "NF-PSN-007")
    assert e["result"]["stale"] is True and e["result"]["export_id"] == old["export_id"]
    assert FOOTER_ID in e["result"]["stale_sources"] and NOTICE_ID not in e["result"]["stale_sources"]
    assert _state(root) == state_after_verify
    # 旧快照仍可作为冷启动证据：与 live 一致时 --current 通过
    assert _ok(_cli(root, "verify", _ok(_cli(root, "export", NOTICE, "--values", json.dumps(VALS, ensure_ascii=False),
                                              "--out", "current-probe", "--confirm"))["export_id"], "--current"))["stale"] is False

    # 用同一 out 重新导出新内容：拒绝覆盖（010），旧包不动
    _err(_cli(root, "export", NOTICE, "--values", json.dumps(VALS, ensure_ascii=False),
              "--out", "old-v2", "--confirm"), "NF-PSN-010")
    assert _state(out) == snap
    # 新 export：新 export_id/新目录，旧包并存
    new = _ok(_cli(root, "export", NOTICE, "--values", json.dumps(VALS, ensure_ascii=False),
                   "--out", "new-v6", "--confirm"))
    assert new["export_id"] != old["export_id"] and new["written"] is True and new["stale"] is False
    assert new["expansion_digest"] != old["expansion_digest"] and new["text_digest"] != old["text_digest"]
    newdir = root / "snippet-exports" / "new-v6"
    assert (newdir / "text.txt").read_text(encoding="utf-8") == live_text
    nv = _ok(_cli(root, "verify", new["export_id"]))
    assert nv["verified"] is True and nv["stale"] is False and all(nv["checks"].values())
    # 旧包仍在且仍 stale，未被覆盖；两个 export 都在
    assert _state(out) == snap and (out / "text.txt").read_text(encoding="utf-8") == old_text
    ov = _ok(_cli(root, "verify", old["export_id"]))
    assert ov["verified"] is True and ov["stale"] is True
    assert sorted(p.name for p in (root / "snippet-exports").iterdir()) == ["current-probe", "new-v6", "old-v2"]
    # 不同参数也产生不同 export_id
    other = ps.export_snippet(root, NOTICE, "other-values", values={**VALS, "product": "另一产品"}, confirm=True)
    assert other["export_id"] != new["export_id"] and other["verified"] is True
    assert (root / "snippet-exports" / "other-values" / "text.txt").read_text(encoding="utf-8").startswith("【另一产品】")


# --------------------------------------------------------------------------- Q11


def _copy_export(base: Path, dst: Path) -> Path:
    shutil.copytree(base, dst)
    return dst


def _resign_expansion(d: Path) -> dict:
    e = _read(d / "expansion.json")
    e["expansion_digest"] = digest({k: v for k, v in e.items() if k != "expansion_digest"})
    (d / "expansion.json").write_bytes(canonical_bytes(e))
    return e


def _resign_manifest(d: Path) -> dict:
    m = _read(d / "manifest.json")
    for f in m["files"]:
        data = (d / f["path"]).read_bytes()
        f["sha256"] = sha256_hex(data)
        f["bytes"] = len(data)
    m["manifest_digest"] = digest({k: v for k, v in m.items() if k != "manifest_digest"})
    (d / "manifest.json").write_bytes(canonical_bytes(m))
    return m


def test_q11_export_tamper_matrix_including_resigned_forgeries(tmp_path):
    root = _fresh(tmp_path)
    ex = ps.export_snippet(root, NOTICE, "tamper-base", values=VALS, confirm=True)
    base = root / "snippet-exports" / "tamper-base"
    assert ps.verify_target(root, ex["export_id"])["verified"] is True
    base_snap = _state(base)
    tdir = tmp_path / "tamper"
    tdir.mkdir()

    def case(name: str, mutate) -> None:
        d = _copy_export(base, tdir / name)
        mutate(d)
        before = _state(d)
        err = _app_err(lambda: ps.verify_target(root, str(d)), "NF-PSN-008")
        assert err.exit == 3 and err.result and "tamper" in err.result, (name, err.result)
        assert _state(d) == before, name  # verify 不自动修复/不改写
        # CLI 同样 fail-closed exit 3
        res = _cli(root, "verify", str(d))
        _err(res, "NF-PSN-008")
        assert _state(d) == before

    case("text-append", lambda d: (d / "text.txt").write_bytes((d / "text.txt").read_bytes() + b"!"))
    case("text-swap", lambda d: (d / "text.txt").write_text("【星图】编号 A-007 · 页脚 v2 · © 2026 · 数量 999", encoding="utf-8"))
    case("text-utf8", lambda d: (d / "text.txt").write_bytes(b"\xff\xfe"))
    case("manifest-whitespace", lambda d: (d / "manifest.json").write_text(
        json.dumps(_read(d / "manifest.json"), ensure_ascii=False, indent=1) + "\n", encoding="utf-8"))
    case("extra-file", lambda d: (d / "extra.txt").write_text("extra", encoding="utf-8"))
    case("nested-dir", lambda d: (d / "sub").mkdir())
    case("delete-text", lambda d: (d / "text.txt").unlink())
    case("delete-manifest", lambda d: (d / "manifest.json").unlink())
    case("manifest-digest", lambda d: (d / "manifest.json").write_bytes(canonical_bytes(
        {**_read(d / "manifest.json"), "export_id": "pex_" + "0" * 16})))

    def source_no_resign(d):
        s = _read(d / "sources.json")
        s["sources"][1]["body"] = _footer_body("页脚 HACK")
        (d / "sources.json").write_bytes(canonical_bytes(s))
    case("sources-modify-no-resign", source_no_resign)

    def source_resign(d):
        s = _read(d / "sources.json")
        rec = s["sources"][1]
        rec["body"] = _footer_body("页脚 HACK")
        rec["snippet_digest"] = digest({k: v for k, v in rec.items() if k != "snippet_digest"})
        (d / "sources.json").write_bytes(canonical_bytes(s))
        _resign_manifest(d)
    case("sources-resign-reexpand", source_resign)

    def text_and_resign(d):
        # 改成另一个自洽文本并级联重签 expansion/manifest：仍因按 sources 重放不符被拒
        e = _read(d / "expansion.json")
        e["text"] = e["text"].replace("页脚 v2", "页脚 HACK")
        e["text_digest"] = sha256_hex(e["text"].encode("utf-8"))
        e["trace"][0]["output_digest"] = e["text_digest"]
        e["trace"][1]["output_digest"] = sha256_hex(e["trace"][1]["values"]["code"].encode("utf-8"))
        (d / "expansion.json").write_bytes(canonical_bytes(e))
        _resign_expansion(d)
        t = e["text"].encode("utf-8")
        (d / "text.txt").write_bytes(t)
        m = _read(d / "manifest.json")
        m["text_digest"] = e["text_digest"]
        m["text_bytes"] = len(t)
        (d / "manifest.json").write_bytes(canonical_bytes(m))
        m = _resign_manifest(d)
        assert m["text_digest"] == e["text_digest"] and m["text_bytes"] == len(t)
    case("text-cascade-resign", text_and_resign)

    def provided_resign(d):
        # 改 provided+values+text 级联重签但 text 文本不变：重放按新 provided 会得到不同文本 → 拒绝
        e = _read(d / "expansion.json")
        e["provided"]["product"] = "Y"
        e["values"]["product"] = "Y"
        e["params_digest"] = digest(e["values"])
        e["expansion_digest"] = digest({k: v for k, v in e.items() if k != "expansion_digest"})
        (d / "expansion.json").write_bytes(canonical_bytes(e))
        m = _read(d / "manifest.json")
        m["params"]["values"] = e["values"]
        m["params"]["params_digest"] = e["params_digest"]
        m["expansion_digest"] = e["expansion_digest"]
        m["export_id"] = "pex_" + digest({"snippet_id": e["root"]["snippet_id"],
                                          "revision": e["root"]["revision"],
                                          "snippet_digest": e["root"]["snippet_digest"],
                                          "params_digest": e["params_digest"],
                                          "expansion_digest": e["expansion_digest"]})[:16]
        m["manifest_digest"] = digest({k: v for k, v in m.items() if k != "manifest_digest"})
        (d / "manifest.json").write_bytes(canonical_bytes(m))
        _resign_manifest(d)
    case("provided-resign-reexpand", provided_resign)

    def export_id_resign(d):
        m = _read(d / "manifest.json")
        m["export_id"] = "pex_" + "a" * 16
        m["manifest_digest"] = digest({k: v for k, v in m.items() if k != "manifest_digest"})
        (d / "manifest.json").write_bytes(canonical_bytes(m))
    case("export-id-resign", export_id_resign)

    def manifest_params_resign(d):
        m = _read(d / "manifest.json")
        m["params"]["values"]["count"] = 99
        m["manifest_digest"] = digest({k: v for k, v in m.items() if k != "manifest_digest"})
        (d / "manifest.json").write_bytes(canonical_bytes(m))
    case("manifest-params-resign", manifest_params_resign)

    def manifest_file_sha_resign(d):
        m = _read(d / "manifest.json")
        m["files"][2]["sha256"] = "0" * 64
        m["manifest_digest"] = digest({k: v for k, v in m.items() if k != "manifest_digest"})
        (d / "manifest.json").write_bytes(canonical_bytes(m))
    case("manifest-file-sha-resign", manifest_file_sha_resign)

    def extra_source_resign(d):
        s = _read(d / "sources.json")
        s["sources"].insert(0, copy.deepcopy(s["sources"][0]))
        (d / "sources.json").write_bytes(canonical_bytes(s))
        _resign_manifest(d)
    case("sources-extra-resign", extra_source_resign)

    # 基线本身未被这些复制/篡改影响
    assert ps.verify_target(root, ex["export_id"])["verified"] is True
    assert _state(base) == base_snap  # 基线导出未被任何篡改副本/verify 影响
    assert ps.verify_target(root, ex["export_id"])["verified"] is True
    # 目录被替换成普通文件 → 008；不存在 → 009
    f = tmp_path / "not-a-dir"
    f.write_text("x", encoding="utf-8")
    _app_err(lambda: ps.verify_target(root, str(f)), "NF-PSN-009")
    _app_err(lambda: ps.verify_target(root, "pex_" + "0" * 16), "NF-PSN-009")


# --------------------------------------------------------------------------- Q12


def test_q12_snippet_storage_tamper_versions_missing_and_list_invalid(tmp_path):
    root = _fresh(tmp_path)
    footer_path = root / "param-snippets" / (FOOTER_ID + ".json")
    vdir = root / "param-snippets" / "versions" / FOOTER_ID
    v1 = vdir / "v1.json"
    v2 = vdir / "v2.json"
    orig_cur, orig_v1, orig_v2 = footer_path.read_bytes(), v1.read_bytes(), v2.read_bytes()
    before = _state(root)

    def assert_tamper_all() -> None:
        s = _state(root)
        _app_err(lambda: ps.render_snippet(root, NOTICE, values=VALS), "NF-PSN-008")
        _app_err(lambda: ps.show_snippet(root, FOOTER), "NF-PSN-008")
        _app_err(lambda: ps.verify_target(root, FOOTER), "NF-PSN-008")
        _app_err(lambda: ps.references_snippet(root, FOOTER), "NF-PSN-008")
        _err(_cli(root, "render", NOTICE, "--values", json.dumps(VALS, ensure_ascii=False)), "NF-PSN-008")
        assert _state(root) == s
        return

    # 1) 改 current 一个字节（保持 canonical JSON 与长度）：digest 不符 → 008
    footer_path.write_bytes(orig_cur.replace(b"\xe9\xa1\xb5\xe8\x84\x9a v2", b"\xe9\xa1\xb5\xe8\x84\x9a vX"))
    assert footer_path.read_bytes() != orig_cur
    assert_tamper_all()
    lst = ps.list_snippets(root)
    _schema("nf-param-snippet-list.schema.json", lst)
    assert lst["count"] == 1 and lst["invalid_count"] == 1
    bad = lst["invalid"][0]
    assert bad["file"] == "param-snippets/" + FOOTER_ID + ".json" and bad["code"] == "NF-PSN-008" and bad["message"]
    assert lst["list_digest"] == digest({k: v for k, v in lst.items() if k != "list_digest"})
    footer_path.write_bytes(orig_cur)

    # 2) 改历史版本文件 v1（当前文件未动）：history 链校验 → 008
    v1.write_bytes(orig_v1 + b" ")
    s = _state(root)
    _err(_cli(root, "show", FOOTER), "NF-PSN-008")
    _err(_cli(root, "verify", FOOTER), "NF-PSN-008")
    _app_err(lambda: ps.render_snippet(root, NOTICE, values=VALS), "NF-PSN-008")
    assert _state(root) == s
    v1.write_bytes(orig_v1)

    # 3) 只改 current 并重签 snippet_digest（版本文件没跟上）→ 008 current/最新版本不一致
    rec = _read(footer_path)
    rec["body"] = _footer_body("页脚 FORGED")
    rec["snippet_digest"] = digest({k: v for k, v in rec.items() if k != "snippet_digest"})
    footer_path.write_bytes(canonical_bytes(rec))
    assert_tamper_all()
    footer_path.write_bytes(orig_cur)

    # 4) 额外版本文件 v9.json → 008；删掉 v2 → 008 缺失
    vdir.joinpath("v9.json").write_bytes(b"{}")
    assert_tamper_all()
    vdir.joinpath("v9.json").unlink()
    v2.unlink()
    s = _state(root)
    _app_err(lambda: ps.show_snippet(root, FOOTER), "NF-PSN-008")
    _err(_cli(root, "verify", FOOTER), "NF-PSN-008")
    assert _state(root) == s
    v2.write_bytes(orig_v2)

    # 5) 当前记录被删 → 009；引用它的产品公告仍可列出/verify（missing_children 明示）但不误报 008
    root2 = tmp_path / "root-missing"
    shutil.copytree(root, root2)
    (root2 / "param-snippets" / (FOOTER_ID + ".json")).unlink()
    _app_err(lambda: ps.show_snippet(root2, FOOTER), "NF-PSN-009")
    _app_err(lambda: ps.render_snippet(root2, NOTICE, values=VALS), "NF-PSN-006")
    lst2 = ps.list_snippets(root2)
    assert lst2["count"] == 1 and lst2["invalid_count"] == 0 and lst2["snippets"][0]["id"] == NOTICE_ID
    vn = ps.verify_target(root2, NOTICE)
    assert vn["verified"] is True and vn["missing_children"] == [FOOTER_ID]
    _err(_cli(root2, "show", FOOTER), "NF-PSN-009")

    # 6) 坏文件（非法 JSON / 文件名与 id 不符）进 list.invalid，不静默跳过；其他片段仍可用
    badfile = root / "param-snippets" / "snp_0123456789abcdef.json"
    badfile.write_text("{bad json", encoding="utf-8")
    assert ps.load_snippet(root, NOTICE)["revision"] == 1
    lst3 = ps.list_snippets(root)
    assert lst3["count"] == 2 and lst3["invalid_count"] == 1
    assert lst3["invalid"][0]["file"] == "param-snippets/snp_0123456789abcdef.json"
    assert lst3["invalid"][0]["code"] == "NF-PSN-008"
    _app_err(lambda: ps.show_snippet(root, "snp_0123456789abcdef"), "NF-PSN-008")
    rf = ps.references_snippet(root, FOOTER)
    assert any(i["file"] == "param-snippets/snp_0123456789abcdef.json" and i["code"] == "NF-PSN-008"
               for i in rf["invalid"])
    badfile.unlink()
    wrong = root / "param-snippets" / "snp_ffffffffffffffff.json"
    wrong.write_bytes(orig_cur)
    lst4 = ps.list_snippets(root)
    assert lst4["invalid_count"] == 1 and lst4["invalid"][0]["file"] == "param-snippets/snp_ffffffffffffffff.json"
    _app_err(lambda: ps.load_snippet(root, "snp_ffffffffffffffff"), "NF-PSN-008")
    wrong.unlink()
    # 7) 还原后一切如初（无残留临时文件）
    assert _state(root) == before


# --------------------------------------------------------------------------- Q13


def test_q13_insert_writes_controlled_out_cli_human_json_root_and_values_forms(tmp_path, capsys=None):
    root = _fresh(tmp_path)
    before = _state(root)
    ins = _ok(_cli(root, "insert", NOTICE, "--values", json.dumps(VALS, ensure_ascii=False),
                   "--out", "out-1.txt", "--confirm"))
    _schema("nf-param-snippet-insert.schema.json", ins)
    assert ins["out"] == "snippet-inserts/out-1.txt" and ins["written"] is True and ins["already"] is False
    assert ins["snippet_id"] == NOTICE_ID and ins["revision"] == 1 and ins["name"] == NOTICE
    f1 = root / "snippet-inserts" / "out-1.txt"
    assert f1.read_text(encoding="utf-8") == TEXT_V2 and ins["text_bytes"] == len(TEXT_V2.encode("utf-8"))
    assert ins["text_digest"] == sha256_hex(TEXT_V2.encode("utf-8"))
    assert ins["insert_digest"] == digest({k: v for k, v in ins.items() if k != "insert_digest"})
    st = _state(root)
    # 同 out 同内容幂等
    again = _ok(_cli(root, "insert", NOTICE, "--values", json.dumps(VALS, ensure_ascii=False),
                     "--out", "snippet-inserts/out-1.txt", "--confirm"))
    assert again["already"] is True and again["written"] is False and again["changed"] is False
    assert _state(root) == st
    # 门禁与缺参：010/002 零写；任何缺参/注入/循环都在创建输出文件前拒绝
    _err(_cli(root, "insert", NOTICE, "--values", json.dumps(VALS, ensure_ascii=False), "--out", "no-confirm"), "NF-PSN-010")
    _err(_cli(root, "insert", NOTICE, "--values", json.dumps({"product": "X"}, ensure_ascii=False),
              "--out", "missing-param", "--confirm"), "NF-PSN-002")
    _err(_cli(root, "insert", NOTICE, "--values", json.dumps({**VALS, "product": "{{product}}"}, ensure_ascii=False),
              "--out", "inject", "--confirm"), "NF-PSN-001")
    assert _state(root) == st
    for bad_out in ("../evil.txt", str(tmp_path / "evil.txt"), "snippet-exports/x.txt",
                    "snippet-inserts/../evil.txt", "snippet-inserts\\evil.txt", "/abs/evil.txt"):
        _err(_cli(root, "insert", NOTICE, "--values", json.dumps(VALS, ensure_ascii=False),
                  "--out", bad_out, "--confirm"), "NF-PSN-010")
        assert _state(root) == st, bad_out
    assert not (tmp_path / "evil.txt").exists() and not (root / "evil.txt").exists()
    occ = root / "snippet-inserts" / "occupied.txt"
    _write(occ, "KEEP-ME")
    st_occ = _state(root)
    _err(_cli(root, "insert", NOTICE, "--values", json.dumps(VALS, ensure_ascii=False),
              "--out", "occupied.txt", "--confirm"), "NF-PSN-010")
    assert _state(root) == st_occ and occ.read_text(encoding="utf-8") == "KEEP-ME"

    # 一处改：源更新后旧插入文件不变；同 out 拒绝覆盖；新 out 得新内容
    ps.update_snippet(root, FOOTER, {"body": _footer_body("页脚 v7-INSERT")}, revision=2, confirm=True)
    new_text = "【星图】编号 A-007 · 页脚 v7-INSERT · © 2026 · 数量 3"
    assert f1.read_text(encoding="utf-8") == TEXT_V2
    e = _err(_cli(root, "insert", NOTICE, "--values", json.dumps(VALS, ensure_ascii=False),
                  "--out", "out-1.txt", "--confirm"), "NF-PSN-010")
    assert e["result"]["written"] is False and f1.read_text(encoding="utf-8") == TEXT_V2
    ins2 = _ok(_cli(root, "insert", NOTICE, "--values", json.dumps(VALS, ensure_ascii=False),
                    "--out", "out-2.txt", "--confirm"))
    assert ins2["revision"] == 1 and ins2["snippet_digest"] == ps.load_snippet(root, NOTICE)["snippet_digest"]
    assert (root / "snippet-inserts" / "out-2.txt").read_text(encoding="utf-8") == new_text
    assert ins2["expansion_digest"] != ins["expansion_digest"] and ins2["text_digest"] != ins["text_digest"]

    # --root 在子命令前/后等价；--values @file / - stdin；--param 与 --values 重复→001
    vf = _write_json(tmp_path / "vals.json", VALS)
    a = run_cli("--json", "param-snippet", "--root", str(root), "render", NOTICE, "--values", "@" + str(vf))
    b = run_cli("--json", "param-snippet", "render", NOTICE, "--values", "@" + str(vf), "--root", str(root))
    c = run_cli("--json", "param-snippet", "render", NOTICE, "--values", "-", "--root", str(root),
                stdin=json.dumps(VALS, ensure_ascii=False).encode("utf-8"))
    ra, rb, rc = _ok(a), _ok(b), _ok(c)
    assert ra == rb == rc and ra["text"] == new_text
    d = run_cli("--json", "param-snippet", "--root", str(root), "render", NOTICE, "--param", "product=星图",
                "--param", "code=A-007", "--values", json.dumps({"count": 2}, ensure_ascii=False))
    assert _ok(d)["text"] == "【星图】编号 A-007 · 页脚 v7-INSERT · © 2026 · 数量 2"
    dup = run_cli("--json", "param-snippet", "--root", str(root), "render", NOTICE, "--param", "product=星图",
                  "--values", json.dumps({"product": "重复", "code": "A"}, ensure_ascii=False))
    _err(dup, "NF-PSN-001")
    _err(_cli(root, "render", NOTICE, "--values", "{not-json"), "NF-PSN-001")
    _err(_cli(root, "render", NOTICE, "--param", "noequals"), "NF-PSN-001")
    _err(_cli(root, "render", "不存在的片段"), "NF-PSN-009")

    # human 输出：render 仅文本；expand 有 trace；show/list/create/update/export/verify/references 可读
    h = _cli(root, "render", NOTICE, "--values", json.dumps(VALS, ensure_ascii=False), human=True)
    assert h.returncode == 0 and h.stdout.strip() == new_text
    hx = _cli(root, "expand", NOTICE, "--values", json.dumps(VALS, ensure_ascii=False), human=True)
    assert hx.returncode == 0 and "#1 产品公告" in hx.stdout and "#2 页脚" in hx.stdout and new_text in hx.stdout
    hs = _cli(root, "show", FOOTER, human=True)
    assert hs.returncode == 0 and "页脚 v7-INSERT" in hs.stdout and "history:" in hs.stdout
    hl = _cli(root, "list", human=True)
    assert hl.returncode == 0 and NOTICE in hl.stdout and FOOTER in hl.stdout
    cr = _cli(root, "create", "--file", str(_write_json(tmp_path / "h.json", {"name": "人读片段", "body": "人读正文"})),
              human=True)
    assert cr.returncode == 0 and "已创建" in cr.stdout and "人读片段" in cr.stdout
    up = _cli(root, "update", "人读片段", "--file", str(_write_json(tmp_path / "h2.json", {"body": "人读正文2"})),
              "--confirm", human=True)
    assert up.returncode == 0 and "已更新" in up.stdout and "旧 revision 1 保留" in up.stdout
    ex = _cli(root, "export", NOTICE, "--values", json.dumps(VALS, ensure_ascii=False), "--out", "human-export",
              "--confirm", human=True)
    assert ex.returncode == 0 and "已导出展开包" in ex.stdout and "verified=true" in ex.stdout
    vh = _cli(root, "verify", "human-export", human=True)
    assert vh.returncode == 0 and "verified=true" in vh.stdout and "stale=false" in vh.stdout
    # verify 导出 id: 从 JSON 取
    eid = _ok(_cli(root, "export", NOTICE, "--values", json.dumps(VALS, ensure_ascii=False), "--out", "human-export-2",
                   "--confirm"))["export_id"]
    vh2 = _cli(root, "verify", eid, human=True)
    assert vh2.returncode == 0 and eid in vh2.stdout and "source_current=true" in vh2.stdout
    rh = _cli(root, "references", FOOTER, human=True)
    assert rh.returncode == 0 and "direct_parents" in rh.stdout and NOTICE in rh.stdout


# --------------------------------------------------------------------------- Q14


def test_q14_determinism_two_copies_perf_regressions_and_clean_state(tmp_path):
    _perf_env = perf_gate.preflight()
    perf_results: list = []
    def flow(root: Path) -> dict:
        f = _create(root, {"name": "流水页脚", "params": [{"name": "code", "required": True}],
                           "body": "流水 {{code}}"})["snippet"]
        n = _create(root, {"name": "流水公告", "params": [{"name": "product", "required": True},
                                                        {"name": "code", "required": True}],
                           "body": "《{{product}}》{{>流水页脚 code={{code}}}}"})["snippet"]
        e1 = ps.render_snippet(root, "流水公告", values={"product": "甲", "code": "C1"})
        u = ps.update_snippet(root, "流水页脚", {"body": "流水2 {{code}}"}, revision=1, confirm=True, by="ci")
        e2 = ps.render_snippet(root, "流水公告", values={"product": "甲", "code": "C1"})
        ex = ps.export_snippet(root, "流水公告", "flow", values={"product": "甲", "code": "C1"}, confirm=True)
        v = ps.verify_target(root, ex["export_id"])
        r = ps.references_snippet(root, "流水页脚")
        return {"f": f, "n": n, "u": u, "e1": e1, "e2": e2, "ex": ex, "v": v, "r": r}

    ra, rb = _fresh(tmp_path, "copy-a"), _fresh(tmp_path, "copy-b")
    outa, outb = flow(ra), flow(rb)
    assert outa == outb  # id / snippet_digest / expansion_digest / export_id / verify_digest 全同（无时间戳/随机）
    assert outa["e1"]["text"] == "《甲》流水 C1" and outa["e2"]["text"] == "《甲》流水2 C1"
    assert outa["ex"]["export_id"] and outa["v"]["verified"] is True and outa["v"]["stale"] is False
    # 两副本落盘字节集合也逐字节相同（canonical 确定性）
    assert _state(ra) == _state(rb)
    files_a = sorted(_state(ra))
    assert "param-snippets/versions/" + outa["f"]["id"] + "/v1.json" in files_a
    assert "param-snippets/versions/" + outa["f"]["id"] + "/v2.json" in files_a
    exp_files = sorted(k for k in files_a if k.startswith("snippet-exports/flow/"))
    assert exp_files == ["snippet-exports/flow/expansion.json", "snippet-exports/flow/manifest.json",
                         "snippet-exports/flow/sources.json", "snippet-exports/flow/text.txt"]
    assert not [k for k in files_a if ".tmp-" in k]
    # 没有写到数据根外/杂项目录
    assert {p.name for p in ra.iterdir()} == {"param-snippets", "snippet-exports"}

    # 性能：15 轮 render（两节点嵌套）+ verify 导出（自包含重放）< 15s
    t0 = time.perf_counter()
    for i in range(15):
        e = ps.render_snippet(ra, "流水公告", values={"product": "甲", "code": f"C{i}"})
        assert e["text"] == f"《甲》流水2 C{i}"
        assert ps.verify_target(ra, outa["ex"]["export_id"])["verified"] is True
    elapsed = time.perf_counter() - t0
    perf_results.append(perf_gate.check_samples("v7_23_e2e.elapsed.max", budget_ms=15000.0, metric="max", samples_ms=[(elapsed) * 1000.0], environment=_perf_env))

    # 既有 help 回归 + 顶层 schema 计数 383 不变（本任务只加子目录 schema）
    for argv in (("human-log", "--help"), ("tbd-draft", "--help"), ("repair", "--help"),
                 ("my-action", "--help"), ("production-template", "--help"), ("param-snippet", "--help")):
        r = run_cli(*argv)
        assert r.returncode == 0 and argv[0] in r.stdout, (argv, r.stderr[:300])
    assert len(list(SCHEMA_DIR.glob("*.schema.json"))) == 383
    # 未知子命令仍是 argparse 统一错误 NF-E-003
    bad = run_cli("--json", "param-snippet", "no-such-subcommand")
    assert bad.returncode != 0 and bad.json()["error"]["code"] == "NF-E-003"
    perf_gate.enforce(perf_results)
