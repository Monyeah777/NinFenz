"""V6-23 静态契约：schema/错误码/公式 AST/工具面/CLI/Studio/夹具/方案 §10。"""

from __future__ import annotations

import json
import re
import xml.etree.ElementTree as ET
from pathlib import Path

from conftest import REPO

SCHEMA = REPO / "app" / "schema"
DRAFT = "https://json-schema.org/draft/2020-12/schema"
NAMES = [
    "nf-computed-number", "nf-computed-number-check", "nf-computed-number-eval",
    "nf-computed-number-trace", "nf-computed-number-operation", "nf-computed-number-render",
]
READ_OPS = ["number-validate", "number-eval", "number-show", "number-list", "number-trace"]
WRITE_OPS = ["number-save", "number-render"]
OPS = ["sum", "count", "avg", "min", "max", "ratio", "percent", "round", "growth", "yoy"]


def _load(name: str) -> dict:
    return json.loads((SCHEMA / (name + ".schema.json")).read_text(encoding="utf-8"))


def _walk(node):
    if isinstance(node, dict):
        yield node
        for v in node.values():
            yield from _walk(v)
    elif isinstance(node, list):
        for v in node:
            yield from _walk(v)


def _resolve(root, ref):
    cur = root
    for part in ref[2:].split("/"):
        cur = cur[part.replace("~1", "/").replace("~0", "~")]
    return cur


def _src(rel: str) -> str:
    return (REPO / rel).read_text(encoding="utf-8")


def _formula_ops(schema: dict) -> set:
    ops = set()
    for k, v in schema["$defs"].items():
        if k.startswith("formula_") or k.startswith("expr_"):
            if isinstance(v, dict) and "properties" in v and "op" in v["properties"]:
                ops.add(v["properties"]["op"].get("const"))
    return ops


def test_schema_ids_closed_required_formula_whitelist_and_digests():
    ids = set()
    for n in NAMES:
        s = _load(n)
        assert s["$schema"] == DRAFT and s["$id"] == "https://ninfenz.dev/app/schema/" + n + ".schema.json"
        assert s["$id"] not in ids
        ids.add(s["$id"])
        assert s["type"] == "object" and s["additionalProperties"] is False
        assert s["required"]
        for node in _walk(s):
            if isinstance(node.get("$ref"), str):
                assert node["$ref"].startswith("#/"), node["$ref"]
                _resolve(s, node["$ref"])
    node = _load("nf-computed-number")
    assert node["properties"]["schema"]["const"] == "nf-computed-number/1"
    assert node["properties"]["recomputable"]["const"] is True
    req = set(node["required"])
    for f in ("formula", "formula_digest", "value_digest", "computed_digest", "trace_digest",
              "dataset_digest", "contract_digest", "result", "recomputable", "dependencies"):
        assert f in req, f
    assert node["properties"]["formula"]["$ref"] == "#/$defs/formula"
    assert _formula_ops(node) == set(OPS), _formula_ops(node) - set(OPS)
    # 无任意字符串 eval/脚本 op/字段
    for defname, d in node["$defs"].items():
        if isinstance(d, dict) and "properties" in d and "op" in d["properties"]:
            op = d["properties"]["op"].get("const")
            assert op in OPS, (defname, op)
            assert "eval" not in d["properties"] and "script" not in d["properties"], defname
    prec = node["$defs"]["precision_full"]
    assert set(prec["required"]) == {"decimals", "scale", "rounding", "grouping"}
    assert prec["properties"]["decimals"]["minimum"] == 0 and prec["properties"]["decimals"]["maximum"] == 12
    assert set(prec["properties"]["scale"]["enum"]) == {"decimal", "percent"}
    assert set(prec["properties"]["rounding"]["enum"]) == {"half_up", "half_even", "half_down", "truncate"}
    where = node["$defs"]["expr_sum"]["properties"]["where"]
    assert set(where["additionalProperties"]["type"]) == {"string", "integer", "boolean", "null"}
    assert where["additionalProperties"].get("type") != "object", "where 不允许表达式/嵌套对象"
    # 所有 *_digest 字段都是 64hex（含 oneOf/nullable）
    for name in NAMES:
        s = _load(name)
        for d in _walk(s):
            props = d.get("properties")
            if not isinstance(props, dict):
                continue
            for field, sub in props.items():
                if not field.endswith("_digest") or sub.get("type") == "boolean":
                    continue
                cands = sub.get("oneOf") or [sub]
                ok = False
                for cand in cands:
                    if cand.get("type") == "null":
                        continue
                    if cand.get("$ref"):
                        cand = _resolve(s, cand["$ref"])
                    if cand.get("pattern") == "^[0-9a-f]{64}$":
                        ok = True
                assert ok, (name, field, sub)
    assert _load("nf-computed-number-eval")["properties"]["ok"]["const"] is True
    assert _load("nf-computed-number-trace")["properties"]["trace_digest"]["pattern"] == "^[0-9a-f]{64}$"
    # V6-22 reassemble/swap 放宽接受 NF-CALC issues + 可选 computed
    for n in ("nf-dataset-reassemble", "nf-dataset-swap"):
        s = _load(n)
        assert "computed" in s["properties"]
        pat = s["$defs"]["issue"]["properties"]["code"]["pattern"]
        assert pat.startswith("^NF-(DS|CALC)") and "CALC" in pat


def test_error_codes_registered_and_used():
    rows = json.loads((SCHEMA / "error_codes.json").read_text(encoding="utf-8"))["codes"]
    by = {r["code"]: r for r in rows}
    assert len(by) == len(rows)
    codes = ["NF-CALC-%03d" % i for i in range(1, 17)]
    for code in codes:
        assert code in by, code
        assert by[code]["severity"] in ("error", "warn") and isinstance(by[code]["exit"], int)
        assert by[code]["message"].strip() and by[code]["fix"].strip(), code
    assert by["NF-CALC-011"]["exit"] == 2
    assert by["NF-CALC-005"]["exit"] == 1 and by["NF-CALC-006"]["exit"] == 1
    src = _src("app/core/src/computed_number.rs") + _src("app/cli/nf_app/commands/number_cmd.py")
    used = set(re.findall(r"NF-CALC-\d{3}", src))
    assert used <= set(by), sorted(used - set(by))
    for code in codes:
        assert code in used, code
    assert "pub const ERROR_CODES" in _src("app/core/src/computed_number.rs")


def test_manifest_registry_mcp_agree_and_consent():
    tools = json.loads((REPO / "app" / "nf-tools.json").read_text(encoding="utf-8"))
    ops = {o["name"]: o for o in tools["ops"]}
    reg = json.loads((REPO / "app" / "capability-registry.json").read_text(encoding="utf-8"))
    entries = {e["name"]: e for e in reg["entries"]}
    mcp = json.loads((REPO / "app" / "mcp-capability-tools.json").read_text(encoding="utf-8"))
    mtools = {t["name"]: t for t in mcp["tools"]}
    caps = json.loads((REPO / "protocol" / "capabilities.json").read_text(encoding="utf-8"))["capabilities"]
    assert mcp["registry_digest"] == reg["registry_digest"] == tools["registry_digest"]
    for name in READ_OPS:
        assert ops[name]["side_effect"] == "none" and name not in caps, name
        e = entries[name]
        assert e["side_effect"] == "none" and e["capability"] is None and e["consent_required"] is False
        assert e["annotations"]["readOnlyHint"] is True and mtools[name]["annotations"]["readOnlyHint"] is True
        assert e["surfaces"]["mcp"]["tool"] == name
        assert e["input_schema"]["additionalProperties"] is False, name
        assert e["input_schema"].get("x-schema-source") == "core-handler", name
        assert e["input_schema"]["properties"], name
    for name in WRITE_OPS:
        assert ops[name]["side_effect"] == "fs_write", name
        e = entries[name]
        assert e["side_effect"] == "fs_write" and e["capability"] == "edit" and e["consent_required"] is True
        assert caps[name] == "edit" and e["annotations"]["readOnlyHint"] is False
        assert mtools[name]["annotations"]["readOnlyHint"] is False
        assert e["examples"] and any("output" in ex for ex in e["examples"]), name
        assert not any(ex["name"].endswith("-input-shape") for ex in e["examples"]), name
        assert e["input_schema"]["additionalProperties"] is False
        assert e["input_schema"].get("x-schema-source") == "core-handler", name
    fx = json.loads((REPO / "app" / "fixtures" / "capability-golden" / "write-examples.json").read_text(encoding="utf-8"))
    blob = json.dumps(fx, ensure_ascii=False)
    for leaked in ("C:\\Users", "C:/Users", "D:\\NinFenz", "D:/NinFenz", "AppData", "mon_7"):
        assert leaked not in blob, leaked
    for name in WRITE_OPS:
        assert name in fx["examples"], name
        assert fx["examples"][name][0]["input"]["root"] == "$TMP/root"
        assert "output" in fx["examples"][name][0]
    # MCP／CLI 同请求形状：eval 必须定位数据集；save/render 要 confirm
    assert entries["number-eval"]["input_schema"]["required"] == ["root"]
    assert set(entries["number-save"]["input_schema"]["required"]) == {"root", "confirm"}
    assert set(entries["number-render"]["input_schema"]["required"]) == {"root", "out_dir", "markdown", "confirm"}
    assert "anyOf" in entries["number-save"]["input_schema"]
    msrc = _src("desktop/src/core/mcp_ops.py")
    assert "params._meta.consent = true" in msrc and "cap-check" in msrc


def test_fixtures_for_new_schemas_and_samples():
    valid = REPO / "app" / "fixtures" / "schema" / "valid"
    invalid = REPO / "app" / "fixtures" / "schema" / "invalid"
    exp = json.loads((invalid / "EXPECTED.json").read_text(encoding="utf-8"))["fixtures"]
    import jsonschema
    for n in NAMES:
        vdocs = list((valid / n).glob("*.json"))
        assert vdocs, n
        assert len(list((invalid / n).glob("*.json"))) >= 2, n
        rows = [k for k in exp if k.startswith("invalid/" + n + "/")]
        assert len(rows) >= 2, n
        assert all(exp[k]["schema"] == n and exp[k]["codes"] for k in rows)
        schema = _load(n)
        for f in vdocs:
            jsonschema.Draft202012Validator(schema).validate(json.loads(f.read_text(encoding="utf-8")))
        for f in (invalid / n).glob("*.json"):
            doc = json.loads(f.read_text(encoding="utf-8"))
            assert list(jsonschema.Draft202012Validator(schema).iter_errors(doc)), f
    fx = REPO / "app" / "fixtures" / "computed-number"
    for sample in ("formula_sum.json", "formula_ratio.json", "formula_yoy.json",
                   "node_east_share.json", "trace_east_share.json", "check_east_sum.json",
                   "operation_east_share.json", "render_east_share.json"):
        assert (fx / sample).is_file(), sample
    node = json.loads((fx / "node_east_share.json").read_text(encoding="utf-8"))
    assert node["recomputable"] is True and len(node["history"]) >= 1
    assert re.fullmatch(r"[0-9a-f]{64}", node["value_digest"]) is not None


def test_docs_formula_contract_and_cli_registered():
    contract = _src("app/docs/CONTRACT.md")
    assert "### 5.34 V6-23 可复算数字" in contract
    for token in ("nf-computed-number/1", "nf-computed-number-check/1", "nf-computed-number-eval/1",
                  "nf-computed-number-trace/1", "nf-computed-number-operation/1",
                  "nf-computed-number-render/1", "nf-computed-number-doc/1", "recomputable=true",
                  "formula_digest", "value_digest", "computed_digest", "trace_digest",
                  "NF-CALC-001", "NF-CALC-005", "NF-CALC-006", "NF-CALC-007", "NF-CALC-009",
                  "NF-CALC-011", "NF-CALC-015", "NF-CALC-016", "NumberPage", "NumberService",
                  "number-render", "number-save", "number-trace", "yoy", "half_even",
                  "require_unique_period", "三格式", "不造假 0", "consent_required",
                  "V6-22", "V6-16", "V6-10", "V6-19", "V6-24"):
        assert token in contract, token
    for formula in (
        'formula_digest = sha256(canonical({schema:"nf-computed-number-formula/1",formula}))',
        'value_digest = sha256(canonical({schema:"nf-computed-number-value/1",value,display,unit,precision}))',
        'computed_digest = sha256(canonical({schema:"nf-computed-number-digest/1",formula_digest,dataset_digest,contract_digest,value_digest}))',
        'id = "num_" + sha256(canonical({schema:"nf-computed-number-id/1",slot,name,formula}))[:16]',
        'trace_digest = sha256(canonical(trace 去掉 trace_digest))',
    ):
        assert formula in contract, formula
    cli = _src("app/docs/CLI.md")
    assert "## 19. `nf number` 子命令（V6-23 可复算数字）" in cli
    for needle in ("nf number validate", "nf number eval", "nf number show", "nf number list",
                   "nf number trace", "nf number save", "nf number render", "--confirm",
                   "{{num:", "NF-CALC-001", "NF-CALC-011", "NF-CALC-015", "value_digest",
                   "computed_digest", "trace_digest", "stale", "dataset-reassemble", "output_digest"):
        assert needle in cli, needle
    rs = _src("app/core/src/computed_number.rs")
    for fn in ("pub fn number_validate_op", "pub fn number_eval_op", "pub fn number_show_op",
               "pub fn number_list_op", "pub fn number_trace_op", "pub fn number_save_op",
               "pub fn number_render_op", "pub const ERROR_CODES", "fn load_ctx",
               "fn recompute_slot", "fn evaluate_normalized", "fn eval_yoy", "fn finalize",
               "struct Rat", "struct Dec", "fn round_to_dec", "fn format_display",
               "fn parse_inlines", "fn render_doc_markdown", "fn render_doc_html"):
        assert fn in rs, fn
    assert "std::process::Command" not in rs and "Command::new" not in rs
    assert "eval(" not in rs and "subprocess" not in rs
    mod = _src("app/core/src/ops/mod.rs")
    for op in READ_OPS + WRITE_OPS:
        assert '"' + op + '" => crate::computed_number::' in mod, op
    assert "pub mod computed_number;" in _src("app/core/src/lib.rs")
    csrc = _src("app/cli/nf_app/cli.py")
    ccmd = _src("app/cli/nf_app/commands/number_cmd.py")
    assert "number_cmd" in csrc and "number_cmd.cmd_eval" in csrc and "number_cmd.cmd_save" in csrc
    for fn in ("def cmd_validate", "def cmd_eval", "def cmd_show", "def cmd_list",
               "def cmd_trace", "def cmd_save", "def cmd_render"):
        assert fn in ccmd, fn
    for verb in ("validate", "eval", "show", "list", "trace", "save", "render"):
        assert '"' + verb + '"' in csrc, verb
    ft = _src("scripts/nf_tools.py")
    for op in READ_OPS + WRITE_OPS:
        assert '"' + op + '"' in ft, op
    for op in WRITE_OPS:
        assert '"' + op + '"' in _src("protocol/capabilities.json"), op
    # dataset.rs 集成点
    ds = _src("app/core/src/dataset.rs")
    assert "computed_number::recompute_slot" in ds and "computed_number::persist_updates" in ds
    assert "computed.all_ok" in ds and "has_computed_nodes" in ds and '"computed": computed.entries' in ds


def test_studio_number_ui_static_accessibility_and_links():
    app = REPO / "app" / "windows" / "src"
    xaml_path = app / "NFStudio.App" / "Pages" / "NumberPage.xaml"
    xaml = xaml_path.read_text(encoding="utf-8")
    cs = (app / "NFStudio.App" / "Pages" / "NumberPage.xaml.cs").read_text(encoding="utf-8")
    svc = (app / "NFStudio.App.Core" / "NumberService.cs").read_text(encoding="utf-8")
    # UX P0-1/P1-4：trace_digest 等证据锚点保留在 zh-CN resw 的动态文案里，从页面引用 key 读回。
    zh = {d.attrib["name"]: (d.findtext("value") or "") for d in ET.parse(app / "NFStudio.App" / "Strings" / "zh-CN" / "Resources.resw").getroot().findall("data")}
    ux_ref = re.compile(r'(?:UxText|CoreUxText)\.(?:Get|Format)\("([^"]+)"')
    copy = "\n".join(zh.get(k, "") for k in ux_ref.findall(cs))
    apps = "\n".join((app / "NFStudio.App" / n).read_text(encoding="utf-8") for n in ("AppServices.cs", "ServiceGraphBuilder.cs", "ServiceCatalog.cs"))
    main = (app / "NFStudio.App" / "MainWindow.xaml").read_text(encoding="utf-8")
    maincs = (app / "NFStudio.App" / "MainWindow.xaml.cs").read_text(encoding="utf-8")
    ET.parse(xaml_path)
    ET.parse(app / "NFStudio.App" / "MainWindow.xaml")
    for needle in ("BackButton", "RootText", "HintText", "LinksText", "ConfirmCheck", "StatusText",
                   "ErrorText", "NumberList", "RefreshNumbersButton", "RecomputeButton", "TraceButton",
                   "NumberResultText", "TraceText", "IssueList", "NumberDigestText", "NameBox",
                   "SlotBox", "DatasetIdBox", "OpBox", "ColumnBox", "WhereBox", "SecondOpBox",
                   "SecondColumnBox", "SecondWhereBox", "TimeColumnBox", "GrainBox", "OffsetBox",
                   "UniquePeriodCheck", "RoundDecimalsBox", "RoundModeBox", "PrecisionDecimalsBox",
                   "PrecisionScaleBox", "PrecisionRoundingBox", "PrecisionGroupingCheck",
                   "ValidateButton", "EvalButton", "SaveButton", "MarkdownTemplateBox", "OutDirBox",
                   "RenderButton", "RenderResultText", "AutomationProperties.LiveSetting",
                   "KeyDown=", "（需确认）", "必填", "{{num:"):
        assert needle in xaml, needle
    assert xaml.count("AutomationProperties.Name=") >= 35
    assert "读屏" in cs and "不只颜色" in cs and "不执行" in xaml + cs
    for handler in ("OnBack", "OnRefreshNumbers", "OnNumberSelected", "OnNumberKeyDown",
                    "OnValidate", "OnEval", "OnSave", "OnTrace", "OnRecompute", "OnRender",
                    "BuildFormula", "BuildPrecision", "ShowIssues", "ShowNodeResult",
                    "AutomationProperties", "LiveSetting", "recomputable", "value_digest",
                    "formula_digest", "computed_digest", "trace_digest", "stale"):
        assert handler in cs or handler in xaml or handler in copy, handler
    methods = ("Validate", "Eval", "Show", "List", "Trace", "Save", "Render")
    for m in methods:
        assert "public CoreResponse " + m + "(" in svc, m
    for op in READ_OPS + WRITE_OPS:
        assert '"' + op + '"' in svc, op
    assert "NumberService? Numbers" in apps and "new NumberService(_client, home)" in apps
    assert "_next.Numbers = new NumberService(_client, home);" in apps
    assert "NumberNav" in main and "OnNumber" in main and "NumberPage" in maincs
    assert "OnNumber" in maincs and "typeof(NumberPage)" in maincs


def test_plan_progress_no_todo_rows_and_14_checks():
    plan = _src(".nf-logs/plans/2026-12-15_V6-23_RECOMPUTABLE_NUMBER_TOP_BENCHMARK.md")
    plan10 = plan.split("## 10. 实施进度", 1)[1]
    assert "| S0 | done" in plan10
    for i in range(1, 6):
        m = re.search(r"^\| S%d \| ([^|]+) \|" % i, plan10, re.M)
        assert m, "缺 S%d 行" % i
        assert "todo" not in m.group(1) and "done" in m.group(1), (i, m.group(1))
    assert "14 道" in plan or "十四道" in plan
    for needle in ("nf-computed-number/1", "NF-CALC-001", "NF-CALC-005", "NF-CALC-006", "NF-CALC-007",
                   "NF-CALC-009", "NF-CALC-011", "NF-CALC-015", "NF-CALC-016", "recomputable",
                   "formula_digest", "value_digest", "computed_digest", "trace_digest",
                   "half_up", "half_even", "10k", "UI smoke", "未跑", "WinUI", "偏差", "遗留",
                   "测试命令", "V6-22", "V6-16", "V6-10", "V6-19", "V6-24", "100 个",
                   "XamlCompiler", "NFStudio.App.Core"):
        assert needle in plan10, needle
