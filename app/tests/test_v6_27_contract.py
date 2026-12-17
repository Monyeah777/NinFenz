"""V6-27 静态契约：nf-quantity/1 schema/错误码/单位与 locale 表/CLI/六 target/文档/§10 如实进度。

S1–S5 与 14 道检验题映射（实现证据在 test_v6_27_e2e.py）：
1 quantity 模型 → test_fixtures_positive_match_schema_and_expected / negative
2 单位校验 → test_units_subset_aliases_dimensions_and_no_conversion
3 精度/舍入 → test_value_quantized_rounding_modes_and_locale_independence
4 locale 格式 → test_locales_and_roundtrip_every_locale
5 千分位/百分号/日期 → test_locales_and_roundtrip_every_locale / test_date_and_datetime_locale
6 round-trip → test_locales_and_roundtrip_every_locale
7 五格式一致（+md） → test_render_six_targets_same_display_in_memory / test_render_real_artifacts_require_consent_and_share_display
8 文档字段/节点/导出 manifest → test_render_real_artifacts_require_consent_and_share_display（未接 V6-21/22/23 管线，见 §10）
9 非法单位/转换 → test_fixtures_negative_codes_and_paths / test_units_subset...
10 与 V6-23 数字 → 未改 V6-23（既有 computed_number 行为保持；未做 result.unit 升级，见 §10）
11 本地化/摘要 → test_value_quantized_rounding_modes_and_locale_independence
12 失败/边界 → test_boundaries_unicode_and_no_crash
13 安全/权限/三面 → test_render_real_artifacts_require_consent_and_share_display / test_cli_equals_core...
14 UI/无障碍 → 未做 Studio XAML（见 §10 S4，如实未完成）
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from conftest import FIXTURES, REPO

SCHEMA = REPO / "app" / "schema"
DRAFT = "https://json-schema.org/draft/2020-12/schema"
NODE = "nf-quantity"
READ_OPS = ["quantity-validate", "quantity-parse", "quantity-render", "quantity-units", "quantity-locales", "quantity-date"]
LOCALES = ["en-US", "de-DE", "zh-CN", "fr-FR", "ja-JP"]
TARGETS = ["md", "html", "docx", "pdf", "card", "qa"]


def _load() -> dict:
    return json.loads((SCHEMA / (NODE + ".schema.json")).read_text(encoding="utf-8"))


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


def test_schema_closed_required_patterns_enums():
    s = _load()
    assert s["$schema"] == DRAFT
    assert s["$id"] == "https://ninfenz.dev/app/schema/nf-quantity.schema.json"
    assert s["type"] == "object" and s["additionalProperties"] is False
    assert set(s["required"]) == {
        "schema", "id", "value", "unit", "dimension", "precision", "locale",
        "value_digest", "display", "display_digest", "format_version",
    }
    p = s["properties"]
    assert p["schema"]["const"] == "nf-quantity/1"
    assert p["format_version"]["const"] == "nf-quantity-format/1"
    assert set(p["locale"]["enum"]) == set(LOCALES)
    assert p["id"]["pattern"] == "^qty_[0-9a-f]{16}$"
    assert p["value_digest"]["pattern"] == "^[0-9a-f]{64}$"
    assert p["display_digest"]["pattern"] == "^[0-9a-f]{64}$"
    assert "^-?(0|[1-9][0-9]*)" in p["value"]["pattern"] and "e" not in p["value"]["pattern"].split("(")[0]
    assert p["value"]["maxLength"] == 80
    # "1"（无量纲 unity）与 % 被 unit pattern 接受
    up = re.compile(p["unit"]["pattern"])
    for good in ("kg", "m/s", "kg*m/s2", "%", "1", "1/s", "Cel", "Ohm"):
        assert up.fullmatch(good), good
    for bad in ("", "kg / m2", "(kg)", "kg->g"):
        assert not up.fullmatch(bad), bad
    prec = p["precision"]
    assert prec["additionalProperties"] is False
    assert set(prec["required"]) == {"decimals", "rounding", "scale"}
    assert prec["properties"]["decimals"]["minimum"] == 0 and prec["properties"]["decimals"]["maximum"] == 12
    assert set(prec["properties"]["rounding"]["enum"]) == {"half_up", "half_even", "half_down", "truncate"}
    assert set(prec["properties"]["scale"]["enum"]) == {"decimal", "percent"}
    for node in _walk(s):
        if isinstance(node.get("$ref"), str):
            assert node["$ref"].startswith("#/")
            _resolve(s, node["$ref"])


def test_error_codes_registered_used_and_fixtures_cover():
    rows = json.loads((SCHEMA / "error_codes.json").read_text(encoding="utf-8"))["codes"]
    by = {r["code"]: r for r in rows}
    assert len(by) == len(rows), "error_codes.json 有重复 code"
    codes = ["NF-QTY-%03d" % i for i in range(1, 19)]
    for code in codes:
        assert code in by, code
        assert by[code]["severity"] == "error" and by[code]["exit"] == 1
        assert by[code]["message"].strip() and by[code]["fix"].strip(), code
    core = _src("app/core/src/quantity.rs")
    cli = _src("app/cli/nf_app/commands/quantity_cmd.py")
    assert "pub const ERROR_CODES" in core and "NF-QTY-018" in core
    used = set(re.findall(r"NF-QTY-\d{3}", core + cli))
    assert used <= set(by), sorted(used - set(by))
    for code in codes:
        assert code in used, code
    fix = json.loads((FIXTURES / "quantity" / "cases.json").read_text(encoding="utf-8"))
    assert len(fix["positive"]) >= 15 and len(fix["negative"]) >= 15
    assert {c["code"] for c in fix["negative"]} <= set(by)
    assert set(fix["locales"]) == set(LOCALES) and set(fix["targets"]) == set(TARGETS)


def test_core_and_cli_wiring_and_no_float():
    assert "pub mod quantity;" in _src("app/core/src/lib.rs")
    ops = _src("app/core/src/ops/mod.rs")
    for op in READ_OPS:
        assert '"%s" => crate::quantity::' % op in ops, op
    schema_rs = _src("app/core/src/schema.rs")
    assert '"nf-quantity"' in schema_rs and "nf-quantity.schema.json" in schema_rs
    cli = _src("app/cli/nf_app/cli.py")
    assert "quantity_cmd" in cli and 'add_parser("quantity"' in cli
    for sub in ("validate", "render", "parse", "locales", "units", "date"):
        assert 'qsub, "%s"' % sub in cli or 'leaf(qsub, "%s"' % sub in cli or 'p = leaf(qsub, "%s"' % sub in cli or 'leaf(qsub, "%s"' % sub in cli, sub
    core = _src("app/core/src/quantity.rs")
    # 不用二进制浮点/不执行脚本/不联网
    for float_token in ("as f64", ": f64", "f64::", "as f32", ": f32", "f32::"):
        assert float_token not in core, float_token
    for forbidden in ("std::process", "Command::new", "std::net", "reqwest", "eval("):
        assert forbidden not in core, forbidden
    for loc in LOCALES:
        assert '"%s"' % loc in core
    for t in TARGETS:
        assert '"%s"' % t in core
    # 六 target 的字符串均在 render 中直接取 display 变量（无独立 sprintf/round 调用）
    render = core[core.index("pub fn quantity_render_op"):core.index("pub fn quantity_units_op")]
    assert render.count("display.clone()") >= 3
    assert "round_dec" not in render and "format_fixed" not in render
    # parse 仅解码 locale，不重新舍入 canonical 值以外的东西；validate 不写文件
    validate = core[core.index("pub fn quantity_validate_op"):core.index("fn esc(")]
    assert "fs::write" not in validate and "fs::create_dir" not in validate


def test_cli_all_ops_read_only_and_consent_only_on_render_out():
    # 写落盘只允许 render --out + --confirm；无 save/config op，不存在绕过 consent 的写面
    core = _src("app/core/src/quantity.rs")
    assert core.count("fs::write") == 2, "只允许 render 写文件与 manifest 两处"
    assert "NF-QTY-013" in core
    cli = _src("app/cli/nf_app/commands/quantity_cmd.py")
    assert 'req["confirm"] = bool(getattr(args, "confirm", False))' in cli
    assert "--confirm" in _src("app/cli/nf_app/cli.py")
    # 本轮没有新增会改写 registry/MCP 的写 op 语义（避免误报三面注册完成）
    for name in ("quantity-save", "quantity-config-save"):
        assert name not in _src("app/core/src/ops/mod.rs")


def test_docs_and_plan_progress_honest():
    cli = _src("app/docs/CLI.md")
    con = _src("app/docs/CONTRACT.md")
    assert "nf quantity" in cli and "quantity-render" in cli and "NF-QTY-013" in cli
    assert "nf-quantity/1" in con and "5.38 V6-27" in con
    plan = _src(".nf-logs/plans/2026-12-15_V6-27_UNITS_AND_NUMERIC_FORMAT_TOP_BENCHMARK.md")
    for s in ("S1", "S2", "S3", "S4", "S5"):
        assert re.search(r"\| %s \| (done|partial|todo)" % s, plan), s
    assert "| S1 | done" in plan and "| S2 | done" in plan and "| S3 | done" in plan and "| S5 | done" in plan
    # S3 已完成集成；S4 的 Studio WinUI 实跑未验仍须如实 partial
    sec10 = plan[plan.index("## 10."):]
    s4 = [ln for ln in sec10.splitlines() if ln.startswith("| S4 |")][0]
    assert "partial" in s4 and "Studio" in s4 and "MCP" in s4 and "未" in s4 and "grant" in s4 and "WinUI" in s4
    s3 = [ln for ln in sec10.splitlines() if ln.startswith("| S3 |")][0]
    assert "done" in s3 and "V6-21" in s3 and "V6-22" in s3 and "V6-23" in s3 and "export" in s3.lower()
    # 14 道题闭环表存在
    assert "14 道" in plan and "test_v6_27_e2e.py" in plan


def test_registry_mcp_nf_tools_quantity_ops_and_consent():
    """S4 静态：5 只读 op 无 capability/consent + readOnlyHint；quantity-render 归写面 edit + consent；三清单同 digest。"""
    app = REPO / "app"
    tools = json.loads((app / "nf-tools.json").read_text(encoding="utf-8"))
    reg = json.loads((app / "capability-registry.json").read_text(encoding="utf-8"))
    mcp = json.loads((app / "mcp-capability-tools.json").read_text(encoding="utf-8"))
    ops = {o["name"]: o for o in tools["ops"]}
    entries = {e["name"]: e for e in reg["entries"]}
    mtools = {t["name"]: t for t in mcp["tools"]}
    assert mcp["registry_digest"] == reg["registry_digest"] == tools["registry_digest"]
    read_only = ["quantity-validate", "quantity-parse", "quantity-units", "quantity-locales", "quantity-date"]
    for name in read_only:
        assert ops[name]["side_effect"] == "none", name
        e = entries[name]
        assert e["side_effect"] == "none" and e["capability"] is None and e["consent_required"] is False, name
        assert e["annotations"]["readOnlyHint"] is True and mtools[name]["annotations"]["readOnlyHint"] is True, name
        assert e["surfaces"]["mcp"]["tool"] == name, name
        assert e["input_schema"]["additionalProperties"] is False, name
        assert e["input_schema"].get("x-schema-source") == "core-handler", name
    e = entries["quantity-render"]
    assert ops["quantity-render"]["side_effect"] == "fs_write"
    assert e["side_effect"] == "fs_write" and e["capability"] == "edit" and e["consent_required"] is True
    assert e["annotations"]["readOnlyHint"] is False and mtools["quantity-render"]["annotations"]["readOnlyHint"] is False
    assert e["input_schema"]["additionalProperties"] is False
    assert "out_dir" in e["input_schema"]["properties"] and "confirm" in e["input_schema"]["properties"]
    assert e["surfaces"]["mcp"]["tool"] == "quantity-render"
    # 解析能力表含 quantity；render 写面在 capabilities 里有 edit 桶
    caps = json.loads((REPO / "protocol" / "capabilities.json").read_text(encoding="utf-8"))["capabilities"]
    assert caps["quantity-render"] == "edit"
    for name in read_only:
        assert name not in caps, name


def test_s3_integration_points_and_studio_static():
    """S3/S4 补遗留：V6-23/V6-21/V6-22/既有 export/manifest 接入 + Studio 数量 locale 预览静态契约。"""
    import json as _json
    from pathlib import Path
    schema = SCHEMA

    # V6-23：formula.quantity={unit,locale} → node.quantity/trace.quantity/result.display(unit,locale)；旧无 quantity 行为须保留
    cn = _json.loads((schema / "nf-computed-number.schema.json").read_text(encoding="utf-8"))
    assert "quantity_binding" in cn["$defs"] and "quantity_config" in cn["$defs"]
    assert "quantity" in cn["properties"]
    for k, v in cn["$defs"].items():
        if k.startswith("formula_") and isinstance(v, dict) and "precision" in (v.get("properties") or {}):
            assert v["properties"]["quantity"]["$ref"] == "#/$defs/quantity_config", k
    assert set(cn["$defs"]["quantity_config"]["required"]) == {"unit", "locale"}
    assert "unit" in cn["$defs"]["result"]["properties"] and "locale" in cn["$defs"]["result"]["properties"]
    assert "pattern" not in cn["$defs"]["result"]["properties"]["display"]
    cnrs = _src("app/core/src/computed_number.rs")
    assert "build_quantity" in cnrs and "nf-computed-number-value/2" in cnrs and "quantity_value_digest" in cnrs
    assert "trace[\"quantity\"]" in cnrs and "node[\"quantity\"]" in cnrs
    for name in ("nf-computed-number-trace", "nf-computed-number-operation", "nf-computed-number-check"):
        s = _json.loads((schema / (name + ".schema.json")).read_text(encoding="utf-8"))
        assert '"pattern": "^-?[0-9][0-9,]*' not in _json.dumps(s)
    assert "quantity_binding" in _json.loads((schema / "nf-computed-number-trace.schema.json").read_text(encoding="utf-8"))["$defs"]
    assert "quantity" in _json.loads((schema / "nf-computed-number-render.schema.json").read_text(encoding="utf-8"))["properties"]["computed"]["items"]["properties"]

    # V6-21：object-type 字段 quantity；instance/check quantities；validate_fields 走同一 build_quantity；旧无 quantity 不产生键
    ot = _json.loads((schema / "nf-object-type.schema.json").read_text(encoding="utf-8"))
    fdef = next(v for v in ot["$defs"].values() if isinstance(v, dict) and "integer" in (v.get("properties", {}).get("type", {}).get("enum") or []))
    assert fdef["properties"]["quantity"].get("$ref") or fdef["properties"]["quantity"]["additionalProperties"] is False
    assert "quantities" in _json.loads((schema / "nf-object-instance.schema.json").read_text(encoding="utf-8"))["properties"]
    assert "quantities" in _json.loads((schema / "nf-object-check.schema.json").read_text(encoding="utf-8"))["properties"]
    otrs = _src("app/core/src/object_type.rs")
    assert "fn quantity_fields" in otrs and "quantity 只允许用于 type=number/integer" in otrs and "拒绝静默舍入" in otrs
    assert "if !quantities.is_empty()" in otrs and "quantities: &Map<String, Value>" in otrs
    assert "crate::quantity::build_quantity" in otrs

    # V6-22：dataset contract 列 quantity；check.quantities；cell_issues 同规则；旧列无 quantity 不变
    dc = _json.loads((schema / "nf-dataset-contract.schema.json").read_text(encoding="utf-8"))
    cdef = next(v for v in dc["$defs"].values() if isinstance(v, dict) and "integer" in (v.get("properties", {}).get("type", {}).get("enum") or []))
    assert cdef["properties"]["quantity"]["additionalProperties"] is False
    assert "quantities" in _json.loads((schema / "nf-dataset-check.schema.json").read_text(encoding="utf-8"))["properties"]
    dsrs = _src("app/core/src/dataset.rs")
    assert "quantity: Option<Value>" in dsrs and "crate::quantity::build_quantity" in dsrs and "out[\"quantities\"]" in dsrs
    assert "quantity 只允许用于 number/integer 列" in dsrs and "拒绝静默舍入" in dsrs

    # 既有 export/manifest：quantities 可选进 nf-export-manifest；正文必须含同一 display；无 quantities 旧清单不变
    em = _json.loads((schema / "nf-export-manifest.schema.json").read_text(encoding="utf-8"))
    assert "quantities" in em["properties"] and em["properties"]["quantities"]["items"]["additionalProperties"] is False
    assert "quantities" not in em["required"]
    exrs = _src("app/core/src/ops/export.rs")
    assert '"quantities"' in exrs and "canonical display" in exrs and 'manifest["quantities"]' in exrs and "NF-QTY-016" in exrs
    cap = _json.loads((REPO / "app" / "capability-registry.json").read_text(encoding="utf-8"))
    exp = next(e for e in cap["entries"] if e["name"] == "export")
    assert "quantities" in exp["input_schema"]["properties"]

    # Studio：NumberService 只调同一 core op；NumberPage 有数值/单位/精度/locale/舍入控件 + 读屏名 + 只读预览/round-trip handlers
    svc = _src("app/windows/src/NFStudio.App.Core/NumberService.cs")
    xaml = _src("app/windows/src/NFStudio.App/Pages/NumberPage.xaml")
    page = _src("app/windows/src/NFStudio.App/Pages/NumberPage.xaml.cs")
    assert "Call(\"quantity-validate\", req)" in svc and "Call(\"quantity-parse\"" in svc
    assert "QuantityValidate(" in svc and "QuantityParse(" in svc and "QuantityLocales()" in svc and "QuantityUnits(" in svc
    for name in ("QuantityValueBox", "QuantityUnitBox", "QuantityDecimalsBox", "QuantityRoundingBox", "QuantityScaleBox", "QuantityLocaleBox", "QuantityPreviewButton", "QuantityParseButton", "QuantityResultText", "QuantityDigestText", "QuantityDisplayBox", "QuantityParseText"):
        assert 'x:Name="' + name + '"' in xaml, name
    for loc in LOCALES:
        assert 'Content="%s"' % loc in xaml
    for rounding in ("half_up", "half_even", "half_down", "truncate"):
        assert 'Content="%s"' % rounding in xaml
    assert xaml.count("AutomationProperties.Name=") >= 12 and 'AutomationProperties.LiveSetting="Polite"' in xaml
    assert "Click=\"OnQuantityPreview\"" in xaml and "Click=\"OnQuantityParse\"" in xaml
    assert "void OnQuantityPreview(" in page and "void OnQuantityParse(" in page
    assert "AppServices.Numbers.QuantityValidate(" in page and "AppServices.Numbers.QuantityParse(" in page
    assert "value_digest" in page and "display_digest" in page
    # 不在 C# 本地重造格式化/舍入：无 ToString(\"N 或 NumberFormat/ToString(\"F
    assert 'ToString("N' not in page and 'ToString("F' not in page and "CultureInfo" not in page.split("using")[0]
