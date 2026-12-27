"""V6-27 量纲与数值格式 E2E：真实 nf-app-core + nf_app CLI。

S1 quantity 模型/UCUM 子集/量纲/精度/舍入/digest；
S2 en-US/de-DE/zh-CN/fr-FR/ja-JP 显示、同 display 六 target、round-trip parse；
S3 六格式真实落盘（md/html/docx/pdf/card/qa）同一 display + manifest 记 value/display/digests；
S4 CLI==core 同 digest、落盘 consent、日期 locale；
S5 边界/非法/性能。不使用 mock。
"""

from __future__ import annotations

import hashlib
import json
import re
import time
import zipfile
from pathlib import Path

import jsonschema
import pytest

from conftest import FIXTURES, REPO, run_cli_inprocess as run_cli, run_core_raw
import perf_gate

SCHEMA = REPO / "app" / "schema"
FIX = json.loads((FIXTURES / "quantity" / "cases.json").read_text(encoding="utf-8"))


def _canon(obj) -> str:
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _sha(obj) -> str:
    return hashlib.sha256((obj if isinstance(obj, str) else _canon(obj)).encode("utf-8")).hexdigest()


def _core(core: Path, op: str, req: dict) -> dict:
    code, out, err = run_core_raw(core, op, req)
    assert out, (op, err[:500])
    env = json.loads(out.decode("utf-8"))
    assert env["exit"] == code, (op, env["exit"], code, env)
    return env


def _core_ok(core: Path, op: str, req: dict) -> dict:
    env = _core(core, op, req)
    assert env["ok"] is True and env["exit"] == 0, (op, env.get("error"))
    return env["result"]


def _core_err(core: Path, op: str, req: dict, code: str | None = None, path: str | None = None) -> dict:
    env = _core(core, op, req)
    assert env["ok"] is False and env["exit"] != 0, (op, env)
    err = env["error"]
    assert err["code"] and err["message"] and err["fix"], err
    if code:
        assert err["code"] == code, (op, code, err)
    if path:
        assert err.get("path") == path, (path, err)
    return env


def _cli_ok(*args: str) -> dict:
    res = run_cli(*args, "--json")
    env = res.envelope()
    assert env["ok"] is True and env["exit"] == 0, (args, env, res.stderr[:500])
    return env["result"]


def _node(core: Path, req: dict) -> dict:
    return _core_ok(core, "quantity-validate", req)["quantity"]


def _schema() -> dict:
    return json.loads((SCHEMA / "nf-quantity.schema.json").read_text(encoding="utf-8"))


# ---------------------------------------------------------------- S1 fixtures / schema / units


def test_fixtures_positive_match_schema_and_expected(core):
    validator = jsonschema.Draft202012Validator(_schema())
    for case in FIX["positive"]:
        q = _node(core, case["req"])
        validator.validate(q)
        for k, v in case["expect"].items():
            assert q[k] == v, (case["name"], k, q[k], v)
        assert q["schema"] == "nf-quantity/1"
        assert q["format_version"] == "nf-quantity-format/1"
        assert q["id"] == "qty_" + q["value_digest"][:16]
        assert re.fullmatch(r"[0-9a-f]{64}", q["value_digest"]) and re.fullmatch(r"[0-9a-f]{64}", q["display_digest"])


def test_fixtures_negative_codes_and_paths(core):
    for case in FIX["negative"]:
        _core_err(core, "quantity-validate", case["req"], case["code"], case["path"])


def test_value_quantized_rounding_modes_and_locale_independence(core):
    # 构造时按声明 precision 只舍入一次；canonical value 已量化 → round-trip 可严格相等。
    cases = [
        ("2.345", "half_even", "2.34"), ("2.355", "half_even", "2.36"),
        ("2.345", "half_up", "2.35"), ("-2.345", "half_up", "-2.35"),
        ("2.345", "half_down", "2.34"), ("2.346", "half_down", "2.35"),
        ("-2.345", "half_even", "-2.34"), ("2.349", "truncate", "2.34"),
        ("-2.349", "truncate", "-2.34"), ("0.005", "half_up", "0.01"),
        ("0.005", "half_even", "0"), ("0.015", "half_even", "0.02"),
        ("-0.001", "half_up", "0"), ("0", "half_even", "0"),
    ]
    for value, rounding, expected in cases:
        req = {"value": value, "unit": "m", "precision": {"decimals": 2, "rounding": rounding}, "locale": "en-US"}
        q = _node(core, req)
        assert q["value"] == expected, (value, rounding, q["value"], expected)
        if expected == "0":
            assert q["display"] == "0.00 m"
    seen = {}
    for loc in FIX["locales"]:
        q = _node(core, {"value": "12345.678", "unit": "kg", "precision": {"decimals": 2, "rounding": "half_even"}, "locale": loc})
        assert q["value"] == "12345.68"
        assert q["value_digest"] == _sha({
            "schema": "nf-quantity-value/1", "value": q["value"], "unit": "kg", "dimension": "mass",
            "precision": {"decimals": 2, "rounding": "half_even", "scale": "decimal"},
        })
        assert q["display_digest"] == _sha({
            "schema": "nf-quantity-display/1", "locale": loc, "display": q["display"], "format_version": "nf-quantity-format/1",
        })
        seen.setdefault((q["value"], q["value_digest"], q["id"]), []).append((loc, q["display"], q["display_digest"]))
    assert len(seen) == 1, "locale 不能改 canonical value/value_digest/id"
    rows = next(iter(seen.values()))
    assert len({r[2] for r in rows}) == 5, "display_digest 必须随 locale/display 改变"


def test_units_subset_aliases_dimensions_and_no_conversion(core):
    units = _core_ok(core, "quantity-units", {})
    assert units["no_conversion"] is True
    codes = {u["code"]: u for u in units["units"]}
    for c in ("kg", "g", "m", "s", "L", "Cel", "ug", "Ohm", "N", "Pa", "J", "W", "Hz", "%", "1"):
        assert c in codes, c
    # 别名 → canonical；前缀解析；复合
    for raw, canon, dim in [
        ("kilogram", "kg", "mass"), ("ug", "ug", "mass"), ("µg", "ug", "mass"), ("μg", "ug", "mass"),
        ("um", "um", "length"), ("µm", "um", "length"), ("°C", "Cel", "temperature"), ("C", "Cel", "temperature"),
        ("ohm", "Ohm", "electric_resistance"), ("Ω", "Ohm", "electric_resistance"),
        ("kJ", "kJ", "energy"), ("MOhm", "MOhm", "electric_resistance"), ("µL", "uL", "volume"),
        ("kg*m/s2", "kg*m/s2", "force"), ("kg.m/s2", "kg*m/s2", "force"),
        ("m/s", "m/s", "velocity"), ("m2", "m2", "area"), ("m3", "m3", "volume"),
        ("N*m", "N*m", "energy"), ("1/s", "1/s", "frequency"), ("percent", "%", "dimensionless"),
    ]:
        q = _node(core, {"value": "1", "unit": raw, "precision": {"decimals": 0, "rounding": "half_up"}, "locale": "en-US"})
        assert (q["unit"], q["dimension"]) == (canon, dim), (raw, q["unit"], q["dimension"])
    # 未知/坏语法/重复前缀/括号/换算式 → 拒
    for bad in ("furlong", "kkg", "m/s/", "(kg)", "kg^0", "kg^10", "m2s", "kg per m", "g->kg", "NaN", "1e3"):
        _core_err(core, "quantity-validate", {"value": "1", "unit": bad, "precision": {"decimals": 0, "rounding": "half_up"}, "locale": "en-US"})
    # 不做换算：kg 不静默改 g
    q = _node(core, {"value": "1.5", "unit": "kg", "precision": {"decimals": 1, "rounding": "half_up"}, "locale": "en-US"})
    assert q["unit"] == "kg" and q["display"] == "1.5 kg"


def test_digest_tamper_rejected_and_idempotent_revalidate(core):
    q = _node(core, {"value": "12345.678", "unit": "kg", "precision": {"decimals": 2, "rounding": "half_even"}, "locale": "en-US"})
    assert _node(core, {"quantity": q}) == q, "完整节点重校验必须幂等（同 digest）"
    tampered = dict(q)
    tampered["value_digest"] = "0" * 64
    _core_err(core, "quantity-validate", {"quantity": tampered}, "NF-QTY-016")
    tampered2 = dict(q, display="9,999.99 kg")
    _core_err(core, "quantity-validate", {"quantity": tampered2}, "NF-QTY-016")
    # 改 locale 但保留旧 display_digest → 拒（display_digest 覆盖 locale/display）
    tampered3 = dict(q, locale="de-DE")
    _core_err(core, "quantity-validate", {"quantity": tampered3}, "NF-QTY-016")


# ---------------------------------------------------------------- S2 locale / round-trip / date


def test_locales_and_roundtrip_every_locale(core):
    locs = _core_ok(core, "quantity-locales", {})
    assert [l["locale"] for l in locs["locales"]] == FIX["locales"]
    assert locs["unknown_locale_policy"].startswith("error NF-QTY-009")
    # 千分位/小数分隔符/百分号
    q = _node(core, {"value": "1234567.89", "unit": "kg", "precision": {"decimals": 2, "rounding": "half_up"}, "locale": "en-US"})
    assert q["display"] == "1,234,567.89 kg"
    q = _node(core, {"value": "1234567.89", "unit": "kg", "precision": {"decimals": 2, "rounding": "half_up"}, "locale": "de-DE"})
    assert q["display"] == "1.234.567,89 kg"
    q = _node(core, {"value": "1234567.89", "unit": "kg", "precision": {"decimals": 2, "rounding": "half_up"}, "locale": "zh-CN"})
    assert q["display"] == "1,234,567.89 kg"
    q = _node(core, {"value": "0.075", "unit": "1", "precision": {"decimals": 1, "rounding": "half_up", "scale": "percent"}, "locale": "de-DE"})
    assert q["display"] == "7,5 %"

    for case in FIX["roundtrip"]:
        for loc in FIX["locales"]:
            req = dict(case, locale=loc)
            q = _node(core, req)
            parsed = _core_ok(core, "quantity-parse", {
                "display": q["display"], "locale": loc,
                "rounding": q["precision"]["rounding"], "scale": q["precision"]["scale"],
            })
            assert parsed["roundtrip"]["display_equal"] is True
            assert parsed["quantity"] == q, (case, loc, parsed["quantity"], q)
    # 未知 locale/坏 display 明确错误，不静默 fallback
    for bad_loc in ("en-GB", "DE-de", "", "en_US"):
        _core_err(core, "quantity-parse", {"display": "1.00 kg", "locale": bad_loc}, "NF-QTY-009")
    bad_displays = [
        ("12.345,68 kg", "en-US"), ("12,345.68 kg", "de-DE"), ("12345.68 kg", "en-US"),
        ("12,34.56 kg", "en-US"), ("1.23,45 kg", "de-DE"), ("12.5 kg extra", "en-US"),
        ("12.5", "en-US"), ("+12.5 kg", "en-US"), ("12.5  kg", "en-US"),
        ("12.5 furlong", "en-US"), ("012.5 kg", "en-US"),
    ]
    for disp, loc in bad_displays:
        _core_err(core, "quantity-parse", {"display": disp, "locale": loc})
    assert _core(core, "quantity-parse", {"display": "12.5 foo", "locale": "en-US"})["error"]["code"] == "NF-QTY-011"
    assert _core(core, "quantity-parse", {"display": "12345.68 kg", "locale": "en-US"})["error"]["code"] == "NF-QTY-010"


def test_date_and_datetime_locale(core):
    for loc, disp in [("en-US", "12/17/2026"), ("de-DE", "17.12.2026"), ("zh-CN", "2026/12/17"), ("fr-FR", "17/12/2026"), ("ja-JP", "2026/12/17")]:
        d = _core_ok(core, "quantity-date", {"value": "2026-12-17", "locale": loc})
        assert d["display"] == disp and d["kind"] == "date" and d["timezone_changed"] is False
        assert d["value_digest"] == hashlib.sha256(b"2026-12-17").hexdigest()
    dt = _core_ok(core, "quantity-date", {"value": "2026-12-17T13:45:00+08:00", "locale": "de-DE"})
    assert dt["display"] == "17.12.2026, 13:45:00 +08:00" and dt["kind"] == "datetime" and dt["timezone_changed"] is False
    dt = _core_ok(core, "quantity-date", {"value": "2026-12-17T13:45:00+08:00", "locale": "zh-CN"})
    assert dt["display"] == "2026/12/17 13:45:00 +08:00"
    assert _core_ok(core, "quantity-date", {"value": "2024-02-29", "locale": "en-US"})["display"] == "2/29/2024"
    for bad, loc in [("2025-02-29", "en-US"), ("2026-13-01", "de-DE"), ("2026-12-32", "zh-CN"), ("2026/12/17", "en-US"),
                     ("2026-12-17T25:00:00", "en-US"), ("2026-12-17T13:45:00+25:00", "en-US"), ("", "en-US")]:
        _core_err(core, "quantity-date", {"value": bad, "locale": loc}, "NF-QTY-015")
    _core_err(core, "quantity-date", {"value": "2026-12-17", "locale": "xx-XX"}, "NF-QTY-009")


# ---------------------------------------------------------------- S3 six targets / real artifacts / manifest


def _docx_text(path: Path) -> str:
    with zipfile.ZipFile(path) as z:
        xml = z.read("word/document.xml").decode("utf-8")
    # 拼接段落内所有 w:t 文本（同一段落不插入额外字符）
    paras = re.findall(r"<w:p[ >].*?</w:p>", xml, flags=re.S)
    out = []
    for p in paras:
        texts = re.findall(r"<w:t[^>]*>(.*?)</w:t>", p, flags=re.S)
        t = "".join(texts)
        t = t.replace("&amp;", "&").replace("&lt;", "<").replace("&gt;", ">")
        if t:
            out.append(t)
    return "\n".join(out)


def _pdf_text(path: Path) -> str:
    raw = path.read_bytes()
    assert raw.startswith(b"%PDF-")
    out = []
    for hx in re.findall(rb"<([0-9A-F]+)> Tj", raw):
        out.append(bytes.fromhex(hx.decode("ascii")).decode("utf-16-be"))
    return "\n".join(out)


def test_render_six_targets_same_display_in_memory(core):
    req = {"value": "12345.678", "unit": "kg", "precision": {"decimals": 2, "rounding": "half_even"}, "locale": "de-DE"}
    q = _node(core, req)
    r = _core_ok(core, "quantity-render", dict(req, title="V6-27"))
    assert r["schema"] == "nf-quantity-render/1" and r["ok"] is True
    assert r["quantity"] == q
    assert set(r["targets"]) == set(FIX["targets"])
    for t in FIX["targets"]:
        assert r["targets"][t]["display"] == q["display"], t
        assert r["targets"][t]["contains_display"] is True, t
        assert q["display"] in r["targets"][t]["text"], t
    m = r["manifest"]
    for k in ("id", "value", "unit", "dimension", "precision", "locale", "display", "value_digest", "display_digest", "format_version"):
        assert m["quantity"][k] == q[k], k
    assert m["targets_agree"] is True and m["targets"] == FIX["targets"]
    # targets 限定 + 非法 target
    r2 = _core_ok(core, "quantity-render", dict(req, targets=["md", "qa"]))
    assert set(r2["targets"]) == {"md", "qa"}
    _core_err(core, "quantity-render", dict(req, targets=["svg"]), "NF-QTY-017")


def test_render_real_artifacts_require_consent_and_share_display(core, tmp_path):
    req = {"value": "12345.678", "unit": "kg", "precision": {"decimals": 2, "rounding": "half_even"}, "locale": "de-DE"}
    q = _node(core, req)
    out = tmp_path / "qty-out"
    # 未确认 → 拒且不落盘
    _core_err(core, "quantity-render", dict(req, out_dir=str(out)), "NF-QTY-013")
    assert not out.exists()
    r = _core_ok(core, "quantity-render", dict(req, out_dir=str(out), confirm=True, title="V6-27 数值"))
    assert r["manifest_path"]
    files = {f["target"]: f for f in r["files"]}
    assert set(files) == set(FIX["targets"])
    disp = q["display"]
    assert disp == "12.345,68 kg"
    # md
    md = (out / "result.md").read_text(encoding="utf-8")
    assert md.strip() == disp
    # html: span 文本逐字符一致
    html = (out / "result.html").read_text(encoding="utf-8")
    spans = re.findall(r'<span class="nf-quantity"[^>]*>(.*?)</span>', html)
    assert spans == [disp], spans
    # docx: 真实 zip OOXML 文本
    assert (out / "result.docx").read_bytes()[:2] == b"PK"
    assert _docx_text(out / "result.docx").strip() == disp
    # pdf: 真实 PDF 文本流（UTF-16BE hex）逐字符一致
    assert _pdf_text(out / "result.pdf").strip() == disp
    # card / qa
    assert (out / "result.card.txt").read_text(encoding="utf-8").strip() == disp
    assert (out / "result.qa.txt").read_text(encoding="utf-8").strip() == disp
    # manifest 可追
    man = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    assert man["schema"] == "nf-quantity-render-manifest/1"
    assert man["quantity"]["display"] == disp and man["quantity"]["value"] == "12345.68"
    assert man["quantity"]["value_digest"] == q["value_digest"] and man["quantity"]["display_digest"] == q["display_digest"]
    assert man["quantity"]["locale"] == "de-DE" and man["quantity"]["precision"] == q["precision"]
    assert man["quantity"]["unit"] == "kg"
    for f in man["files"]:
        raw = (out / f["name"]).read_bytes()
        assert f["sha256"] == hashlib.sha256(raw).hexdigest() and f["bytes"] == len(raw)
        assert f["display"] == disp
    # 不同 locale 的同一值：文件名同、display 变、value/value_digest 不变、display_digest 变
    out2 = tmp_path / "qty-out-de2"
    q2 = _node(core, dict(req, locale="en-US"))
    r2 = _core_ok(core, "quantity-render", dict(req, locale="en-US", out_dir=str(out2), confirm=True))
    assert q2["value"] == q["value"] and q2["value_digest"] == q["value_digest"]
    assert q2["display"] == "12,345.68 kg" and q2["display_digest"] != q["display_digest"]
    assert _docx_text(out2 / "result.docx").strip() == q2["display"]
    assert _pdf_text(out2 / "result.pdf").strip() == q2["display"]
    assert r2["manifest"]["quantity"]["display_digest"] == q2["display_digest"]


# ---------------------------------------------------------------- S4 CLI == core / consent / e2e


def test_cli_equals_core_same_digest_and_human(core):
    args = ["quantity", "validate", "--value", "12345.678", "--unit", "kg", "--decimals", "2", "--rounding", "half_even", "--locale", "de-DE"]
    cli = _cli_ok(*args)
    assert cli["quantity"] == _node(core, {"value": "12345.678", "unit": "kg", "precision": {"decimals": 2, "rounding": "half_even"}, "locale": "de-DE"})
    assert cli["valid"] is True and cli["issues"] == []
    # CLI render（内存六 target）
    cr = _cli_ok("quantity", "render", "--value", "12345.678", "--unit", "kg", "--decimals", "2", "--rounding", "half_even", "--locale", "zh-CN")
    q = cr["quantity"]
    assert q["display"] == "12,345.68 kg"
    assert {cr["targets"][t]["display"] for t in FIX["targets"]} == {q["display"]}
    # CLI parse round-trip 同 digest
    cp = _cli_ok("quantity", "parse", "--display", q["display"], "--locale", "zh-CN", "--rounding", "half_even")
    assert cp["quantity"] == q
    # CLI 错误信封：非法单位/非法 locale 非零退出
    bad = run_cli("quantity", "validate", "--value", "1", "--unit", "furlong", "--decimals", "0", "--rounding", "half_up", "--locale", "en-US", "--json")
    assert bad.returncode != 0
    env = bad.json()
    assert env["ok"] is False and env["error"]["code"] == "NF-QTY-005" and env["error"]["fix"]
    # CLI locales/units/date
    assert len(_cli_ok("quantity", "locales")["locales"]) == 5
    assert _cli_ok("quantity", "units")["no_conversion"] is True
    assert _cli_ok("quantity", "date", "--value", "2026-12-17", "--locale", "en-US")["display"] == "12/17/2026"
    # --input 节点/请求 JSON
    p = REPO / "app" / "fixtures" / "quantity" / "_tmp_req.json"
    try:
        p.write_text(json.dumps({"value": "1.25", "unit": "kg", "precision": {"decimals": 1, "rounding": "half_up"}, "locale": "en-US"}), encoding="utf-8")
        assert _cli_ok("quantity", "validate", "--input", str(p))["quantity"]["display"] == "1.3 kg"
    finally:
        p.unlink(missing_ok=True)


def test_cli_render_out_requires_confirm(core, tmp_path):
    out = tmp_path / "cli-out"
    res = run_cli("quantity", "render", "--value", "12345.678", "--unit", "kg", "--decimals", "2", "--rounding", "half_even", "--locale", "en-US", "--out", str(out), "--json")
    assert res.returncode != 0 and res.json()["error"]["code"] == "NF-QTY-013"
    assert not out.exists()
    ok = _cli_ok("quantity", "render", "--value", "12345.678", "--unit", "kg", "--decimals", "2", "--rounding", "half_even", "--locale", "en-US", "--out", str(out), "--confirm")
    assert (out / "result.md").read_text(encoding="utf-8").strip() == "12,345.68 kg"
    assert _docx_text(out / "result.docx").strip() == "12,345.68 kg"
    assert _pdf_text(out / "result.pdf").strip() == "12,345.68 kg"
    assert ok["manifest"]["quantity"]["value_digest"] == ok["quantity"]["value_digest"]


def test_readonly_core_does_not_write_workspace(core):
    before = sorted(p.name for p in SCHEMA.iterdir())
    _core_ok(core, "quantity-render", {"value": "1", "unit": "kg", "precision": {"decimals": 0, "rounding": "half_up"}, "locale": "en-US"})
    _core_ok(core, "quantity-parse", {"display": "1 kg", "locale": "en-US"})
    _core_ok(core, "quantity-date", {"value": "2026-12-17", "locale": "en-US"})
    assert sorted(p.name for p in SCHEMA.iterdir()) == before


# ---------------------------------------------------------------- S5 performance / boundary


def test_performance_single_and_batch(core):
    # 单值 validate+render（一次进程内批量做，测纯处理预算）：1000 个 quantity ≤200ms（不含外部 PDF 平台）。
    _perf_env = perf_gate.preflight()
    perf_results: list = []
    items = [
        {"value": f"{12345 + i}.678", "unit": "kg", "precision": {"decimals": 2, "rounding": "half_even"}, "locale": FIX["locales"][i % 5]}
        for i in range(1000)
    ]
    req = {"schema": "nf-quantity-batch/1", "items": items}
    t0 = time.perf_counter()
    out = _core_ok(core, "quantity-validate", req)
    elapsed_ms = (time.perf_counter() - t0) * 1000
    assert len(out["results"]) == 1000 and all(x["valid"] for x in out["results"])
    perf_results.append(perf_gate.check_samples("v6_27_e2e.elapsed_ms.max", budget_ms=200.0, metric="max", samples_ms=[(elapsed_ms)], environment=_perf_env))
    # 单值 parse/format 的纯处理远低于 5ms（同一进程批量 1000 次 parse）
    disp = out["results"][0]["quantity"]["display"]
    t0 = time.perf_counter()
    pout = _core_ok(core, "quantity-parse", {"display": disp, "locale": "en-US", "rounding": "half_even", "batch": 1000})
    pms = (time.perf_counter() - t0) * 1000
    assert len(pout['results']) == 1000
    perf_results.append(perf_gate.check_samples("v6_27_e2e.pms.max", budget_ms=5000.0, metric="max", samples_ms=[(pms)], environment=_perf_env))
    perf_gate.enforce(perf_results)


def test_boundaries_unicode_and_no_crash(core):
    # 超大数/最小单位/Unicode 单位/负零/最大精度
    q = _node(core, {"value": "9" * 60, "unit": "µm", "precision": {"decimals": 0, "rounding": "half_even"}, "locale": "en-US"})
    assert q["value"] == "9" * 60 and q["display"].endswith(" µm") and q["unit"] == "um"
    q = _node(core, {"value": "0.000000000001", "unit": "kg", "precision": {"decimals": 12, "rounding": "half_up"}, "locale": "en-US"})
    assert q["value"] == "0.000000000001" and q["display"] == "0.000000000001 kg"
    q = _node(core, {"value": "1.000000000000", "unit": "kg", "precision": {"decimals": 12, "rounding": "half_up"}, "locale": "en-US"})
    assert q["value"] == "1" and q["display"] == "1.000000000000 kg"
    # 未声明精度/非法类型不崩（返回 CoreError 信封）
    for req in [
        {"value": "1", "unit": "kg", "precision": "2", "locale": "en-US"},
        {"value": "1", "unit": "kg", "precision": {"decimals": True, "rounding": "half_up"}, "locale": "en-US"},
        {"value": "1", "unit": "kg", "precision": {"decimals": 2, "rounding": "half_up", "extra": 1}, "locale": "en-US"},
        {"value": "1", "unit": "kg", "precision": {"decimals": 2, "rounding": "half_up"}, "locale": 5},
        {"value": None, "unit": "kg", "precision": {"decimals": 2, "rounding": "half_up"}, "locale": "en-US"},
        {"value": "1", "unit": ["kg"], "precision": {"decimals": 2, "rounding": "half_up"}, "locale": "en-US"},
    ]:
        env = _core(core, "quantity-validate", req)
        assert env["ok"] is False and env["error"]["code"].startswith("NF-QTY-") and env["error"]["fix"]
    # 61 位数字 / 61 位小数 → NF-QTY-003
    _core_err(core, "quantity-validate", {"value": "9" * 61, "unit": "kg", "precision": {"decimals": 2, "rounding": "half_up"}, "locale": "en-US"}, "NF-QTY-003")
    _core_err(core, "quantity-validate", {"value": "0." + "1" * 61, "unit": "kg", "precision": {"decimals": 2, "rounding": "half_up"}, "locale": "en-US"}, "NF-QTY-003")


# ---------------------------------------------------------------- S4 MCP ops surface (in-process real OpsRuntime)


def test_mcp_ops_readonly_same_digest_and_render_requires_consent(core, tmp_path):
    import sys as _sys
    src = str(REPO / "desktop" / "src")
    if src not in _sys.path:
        _sys.path.insert(0, src)
    from core import mcp_ingress as ing
    from core import mcp_ops

    gate = ing.Ingress({"require_consent_for_effects": True}, side_effects=dict(mcp_ops.SIDE_EFFECTS))
    rt = mcp_ops.OpsRuntime({}, schema_check=None, ingress=gate)
    listed = rt.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}})["result"]["tools"]
    names = {t["name"] for t in listed}
    for n in ("quantity-validate", "quantity-parse", "quantity-units", "quantity-locales", "quantity-date", "quantity-render"):
        assert n in names, n
    req = {"value": "12345.678", "unit": "kg", "precision": {"decimals": 2, "rounding": "half_even"}, "locale": "de-DE"}
    got = rt.handle({"jsonrpc": "2.0", "id": 2, "method": "tools/call",
                     "params": {"name": "quantity-validate", "arguments": req}})
    body = got["result"]["structuredContent"]
    assert body["quantity"] == _node(core, req), "MCP quantity-validate 必须与 CLI/core 同 digest"
    # render 写面：无 consent 被 ingress 拒，且不落盘
    out = tmp_path / "mcp-out"
    args = dict(req, out_dir=str(out))
    denied = rt.handle({"jsonrpc": "2.0", "id": 3, "method": "tools/call",
                        "params": {"name": "quantity-render", "arguments": args}})
    assert "error" in denied and not out.exists(), denied
    # render 归写面：MCP 上即使不带 out_dir 也无 consent 即被拒（fail-closed；内存 render 走 CLI 只读路径）
    mem = rt.handle({"jsonrpc": "2.0", "id": 4, "method": "tools/call",
                     "params": {"name": "quantity-render", "arguments": req}})
    assert "error" in mem and not out.exists(), mem
    # 只读 parse 经 MCP 同 core digest（round-trip 回同节点）
    q = _node(core, req)
    parsed = rt.handle({"jsonrpc": "2.0", "id": 5, "method": "tools/call",
                        "params": {"name": "quantity-parse", "arguments": {"display": q["display"], "locale": "de-DE", "rounding": "half_even"}}})
    assert parsed["result"]["structuredContent"]["quantity"] == q


def test_mcp_render_with_grant_and_consent_writes_same_artifacts(core, tmp_path, monkeypatch):
    """S4：MCP 带 grant + _meta.consent=true 的写面实跑：六 target 落盘、同 display/digest；无 grant/错桶拒。"""
    import sys as _sys
    src = str(REPO / "desktop" / "src")
    if src not in _sys.path:
        _sys.path.insert(0, src)
    from core import mcp_ingress as ing
    from core import mcp_ops

    gate = ing.Ingress({"require_consent_for_effects": True}, side_effects=dict(mcp_ops.SIDE_EFFECTS))
    rt = mcp_ops.OpsRuntime({}, schema_check=None, ingress=gate)
    req = {"value": "12345.678", "unit": "kg", "precision": {"decimals": 2, "rounding": "half_even"}, "locale": "de-DE"}
    q = _node(core, req)
    out = tmp_path / "mcp-grant-out"
    args = dict(req, out_dir=str(out), title="V6-27 MCP", confirm=True)
    grant = tmp_path / "grant.json"
    grant.write_text(json.dumps({"schema": "nf-capability-grant/1", "session": "mcp-test",
                                 "actor": {"kind": "human", "id": "tester"},
                                 "granted": ["edit"], "denied": []}), encoding="utf-8")
    monkeypatch.setenv("NF_CAPABILITY_GRANT", str(grant))
    ok = rt.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                    "params": {"name": "quantity-render", "arguments": args, "_meta": {"consent": True}}})
    assert "result" in ok, ok
    body = ok["result"]["structuredContent"]
    assert body["quantity"] == q, "MCP render 必须与 core 同 digest"
    assert body["manifest"]["quantity"]["value_digest"] == q["value_digest"]
    assert body["manifest"]["quantity"]["display_digest"] == q["display_digest"]
    assert (out / "result.md").read_text(encoding="utf-8").strip() == q["display"]
    assert _docx_text(out / "result.docx").strip() == q["display"]
    assert _pdf_text(out / "result.pdf").strip() == q["display"]
    assert (out / "result.card.txt").read_text(encoding="utf-8").strip() == q["display"]
    assert (out / "result.qa.txt").read_text(encoding="utf-8").strip() == q["display"]
    man = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    assert man["quantity"]["display"] == q["display"] and man["targets_agree"] is True
    # consent=true 但 grant 不含 edit → NF-AUTH-001，不落盘
    wrong = tmp_path / "wrong.json"
    wrong.write_text(json.dumps({"schema": "nf-capability-grant/1", "session": "mcp-test",
                                 "actor": {"kind": "human", "id": "tester"},
                                 "granted": ["export"], "denied": []}), encoding="utf-8")
    monkeypatch.setenv("NF_CAPABILITY_GRANT", str(wrong))
    out2 = tmp_path / "mcp-wrong-out"
    denied = rt.handle({"jsonrpc": "2.0", "id": 2, "method": "tools/call",
                        "params": {"name": "quantity-render", "arguments": dict(args, out_dir=str(out2)), "_meta": {"consent": True}}})
    assert "error" in denied and "NF-AUTH-001" in denied["error"]["message"], denied
    assert not out2.exists()
    # 有 grant 但无 _meta.consent → 仍拒
    monkeypatch.setenv("NF_CAPABILITY_GRANT", str(grant))
    out3 = tmp_path / "mcp-noconsent-out"
    denied2 = rt.handle({"jsonrpc": "2.0", "id": 3, "method": "tools/call",
                         "params": {"name": "quantity-render", "arguments": dict(args, out_dir=str(out3))}})
    assert "error" in denied2 and "consent" in denied2["error"]["message"], denied2
    assert not out3.exists()


# ---------------------------------------------------------------- S3 V6-23 computed-number quantity binding


def test_v6_23_computed_number_quantity_binding_locale_display_and_three_formats(core, tmp_path):
    import copy
    import sys as _sys
    _sys.path.insert(0, str(REPO / "app" / "tests"))
    import test_v6_23_e2e as v23

    root = v23._setup_main(core, tmp_path)
    base_formula = v23.F_sum(decimals=2, rounding="half_even", grouping=True)
    old = v23._eval(core, root, base_formula, name="n0")
    assert old["node"]["result"] == {"value": "320", "display": "320.00"}
    assert "quantity" not in old["node"] and "quantity" not in old["trace"]
    # 原无单位行为/摘要逐字节不变（向后兼容）
    old_vd = _sha({"schema": "nf-computed-number-value/1", "value": "320", "display": "320.00", "unit": "number",
                   "precision": {"decimals": 2, "scale": "decimal", "rounding": "half_even", "grouping": True}})
    assert old["node"]["value_digest"] == old_vd
    # 加 quantity 配置：同一 canonical value/precision → nf-quantity/1 display
    f_de = copy.deepcopy(base_formula)
    f_de["quantity"] = {"unit": "kg", "locale": "de-DE"}
    de = v23._eval(core, root, f_de, name="n1")
    node = de["node"]
    q_expected = _node(core, {"value": "320", "unit": "kg", "precision": {"decimals": 2, "rounding": "half_even"}, "locale": "de-DE"})
    assert node["quantity"] == q_expected
    assert node["result"] == {"value": "320", "display": "320,00 kg", "unit": "kg", "locale": "de-DE"}
    assert node["unit"] == "number" and node["result"]["value"] == "320"
    assert de["trace"]["quantity"] == q_expected and de["trace"]["result"] == node["result"]
    assert node["value_digest"] != old["node"]["value_digest"]
    assert node["computed_digest"] == _sha({"schema": "nf-computed-number-digest/1",
        "formula_digest": node["formula_digest"], "dataset_digest": node["dataset_digest"],
        "contract_digest": node["contract_digest"], "value_digest": node["value_digest"]})
    # locale 只改显示：canonical value / quantity value_digest / computed value_digest 稳定，display_digest/display 变
    f_en = copy.deepcopy(base_formula)
    f_en["quantity"] = {"unit": "kg", "locale": "en-US"}
    en = v23._eval(core, root, f_en, name="n2")["node"]
    assert en["result"]["value"] == node["result"]["value"] == "320"
    assert en["quantity"]["value_digest"] == q_expected["value_digest"] == node["quantity"]["value_digest"]
    assert en["quantity"]["display"] == "320.00 kg" and en["quantity"]["display_digest"] != q_expected["display_digest"]
    # value_digest 不含 locale/display：跨 locale 稳定；computed_digest 含 formula_digest（formula.quantity.locale 在公式内）随配置变，属预期
    assert en["value_digest"] == node["value_digest"]
    assert q_expected["value_digest"] == en["quantity"]["value_digest"]
    # 三格式（md/html/docx）都读同 result.display：保存 → 渲染 → 真实文件文本一致
    saved = v23._save(core, root, f_de, "weight_sum")
    assert saved["result"] == node["result"]
    out = tmp_path / "out-v23-qty"
    md = "总重量：{{num:" + saved["id"] + "}}\n"
    rd = v23._render(core, root, out, md, formats=["md", "html", "docx"], manifest=True)
    assert "320,00 kg" in (out / "result.md").read_text(encoding="utf-8")
    html = (out / "result.html").read_text(encoding="utf-8")
    assert ">320,00 kg</span>" in html
    assert _docx_text(out / "result.docx").strip() == "总重量：320,00 kg"
    assert rd["computed"][0]["display"] == "320,00 kg"
    # 非法单位/locale：错误来自 quantity，不会被静默忽略
    for bad_q, code in [({"unit": "furlong", "locale": "en-US"}, "NF-QTY-005"),
                        ({"unit": "kg", "locale": "en-GB"}, "NF-CALC-001"),
                        ({"unit": "kg", "locale": "en-US", "extra": 1}, "NF-CALC-001")]:
        fb = copy.deepcopy(base_formula)
        fb["quantity"] = bad_q
        _core_err(core, "number-eval", {"root": str(root), "slot": "sales", "formula": fb, "name": "bad"}, code)


# ---------------------------------------------------------------- S3 V6-21 object-type quantity fields


def test_v6_21_object_type_quantity_field_validation_display_and_instance(core, tmp_path):
    import sys as _sys
    _sys.path.insert(0, str(REPO / "app" / "tests"))
    import test_v6_21_e2e as v21

    root = tmp_path / "objroot"
    root.mkdir()
    typ = {
        "schema": "nf-object-type/1", "id": "qty_item", "title": "称重记录", "version": "1.0.0",
        "description": "含 quantity 字段的对象类型", "fields": [
            {"name": "label", "label": "标签", "type": "string", "required": True},
            {"name": "weight", "label": "重量", "type": "number", "required": True,
             "quantity": {"unit": "kg", "decimals": 2, "rounding": "half_up", "locale": "de-DE"}},
            {"name": "pieces", "label": "件数", "type": "integer",
             "quantity": {"unit": "1", "decimals": 0, "locale": "en-US"}},
        ],
    }
    reg = v21._register(core, root, typ)
    assert reg["ok"] is True
    chk = _core_ok(core, "object-instance-validate", {"root": str(root), "type_id": "qty_item",
                                                     "fields": {"label": "sack", "weight": 12.5, "pieces": 3}})
    assert chk["valid"] is True and chk["issues"] == []
    qw = _node(core, {"value": "12.5", "unit": "kg", "precision": {"decimals": 2, "rounding": "half_up"}, "locale": "de-DE"})
    assert chk["quantities"]["weight"] == qw and qw["display"] == "12,50 kg"
    qp = _node(core, {"value": "3", "unit": "1", "precision": {"decimals": 0, "rounding": "half_up"}, "locale": "en-US"})
    assert chk["quantities"]["pieces"] == qp and qp["value"] == "3"
    # 保存：quantities 进实例（instance_digest 覆盖），show 可读；无 quantity 字段的旧类型不产生 quantities（兼容由 V6-21 全套回归验证）
    saved = v21._save(core, root, "qty_item", {"label": "sack", "weight": 12.5, "pieces": 3}, iid="obj_qty_item_001")
    assert saved["ok"] is True and saved["id"] == "obj_qty_item_001"
    shown = _core_ok(core, "object-instance-show", {"root": str(root), "id": "obj_qty_item_001"})
    assert shown["instance"]["quantities"]["weight"] == qw and shown["instance"]["quantities"]["pieces"] == qp
    assert shown["valid"] is True
    # 超出声明精度：拒绝静默舍入（NF-OBJ-024，path 定位到字段）
    bad = _core_ok(core, "object-instance-validate", {"root": str(root), "type_id": "qty_item",
                                                     "fields": {"label": "sack", "weight": 12.345, "pieces": 3}})
    assert bad["valid"] is False
    hit = [i for i in bad["issues"] if i["path"] == "$.weight"]
    assert hit and hit[0]["code"] == "NF-OBJ-024" and "decimals=2" in hit[0]["message"] and hit[0]["fix"]
    # 类型声明非法单位：类型校验报 NF-OBJ-009（不落库）
    bad_type = dict(typ, fields=[dict(typ["fields"][0]), dict(typ["fields"][1], quantity={"unit": "furlong", "decimals": 2})])
    bt = _core_ok(core, "object-instance-validate", {"type": bad_type, "fields": {"label": "sack", "weight": 1}})
    assert bt["valid"] is False and any(i["path"].endswith("quantity") and i["code"] == "NF-OBJ-009" for i in bt["issues"])
    # quantity 只能用在数值字段
    bad_type2 = dict(typ, fields=[dict(typ["fields"][0], quantity={"unit": "kg", "decimals": 2}), dict(typ["fields"][1])])
    bt2 = _core_ok(core, "object-instance-validate", {"type": bad_type2, "fields": {"label": "sack", "weight": 1}})
    assert bt2["valid"] is False and any("只允许用于 type=number/integer" in i["message"] for i in bt2["issues"])


# ---------------------------------------------------------------- S3 V6-22 dataset quantity columns


def test_v6_22_dataset_quantity_column_validation_and_preview(core, tmp_path):
    import copy
    import sys as _sys
    _sys.path.insert(0, str(REPO / "app" / "tests"))
    import test_v6_22_e2e as v22

    root = tmp_path / "dsroot"
    root.mkdir()
    cols = [
        {"name": "region", "type": "string", "required": True},
        {"name": "amount", "type": "number", "required": True,
         "quantity": {"unit": "kg", "decimals": 2, "rounding": "half_up", "locale": "de-DE"}},
        {"name": "qty", "type": "integer", "required": True,
         "quantity": {"unit": "1", "decimals": 0, "locale": "en-US"}},
    ]
    c = {"schema": "nf-dataset-contract/1", "id": "weigh_contract", "title": "称重明细", "version": "1.0.0",
         "columns": cols, "primary_key": ["region"]}
    cchk = _core_ok(core, "dataset-contract-validate", {"contract": c})
    assert cchk["valid"] is True, cchk["issues"]
    assert cchk["normalized"]["columns"][1]["quantity"]["unit"] == "kg"
    csv = "region,amount,qty\neast,12.5,3\nwest,20,4\n"
    dchk = _core_ok(core, "dataset-validate", {"contract": c, "text": csv, "format": "csv", "source_name": "w.csv", "slot": "weigh"})
    assert dchk["valid"] is True, dchk["issues"]
    qe = _node(core, {"value": "12.5", "unit": "kg", "precision": {"decimals": 2, "rounding": "half_up"}, "locale": "de-DE"})
    qw = _node(core, {"value": "20", "unit": "kg", "precision": {"decimals": 2, "rounding": "half_up"}, "locale": "de-DE"})
    assert dchk["quantities"][0]["amount"] == qe and qe["display"] == "12,50 kg"
    assert dchk["quantities"][1]["amount"] == qw and qw["display"] == "20,00 kg"
    qp = _node(core, {"value": "3", "unit": "1", "precision": {"decimals": 0, "rounding": "half_up"}, "locale": "en-US"})
    assert dchk["quantities"][0]["qty"] == qp
    # 落盘导入同契约合法；再由 dataset-show 验证
    v22._register(core, root, c)
    imp = v22._import(core, root, text=csv, contract_id="weigh_contract", slot="weigh", source_name="w.csv")
    assert imp["ok"] is True
    # 超精度：拒绝静默舍入（NF-DS-107 + 定位）+ 不可导入
    bad_csv = "region,amount,qty\neast,12.345,3\n"
    bchk = _core_ok(core, "dataset-validate", {"contract": c, "text": bad_csv, "format": "csv", "source_name": "bad.csv"})
    assert bchk["valid"] is False
    hit = [i for i in bchk["issues"] if i["code"] == "NF-DS-107" and "quantity" in i["message"]]
    assert hit and hit[0]["path"] == "rows[0].amount" and "decimals=2" in hit[0]["message"]
    _core_err(core, "dataset-import", {"root": str(root), "contract_id": "weigh_contract", "text": bad_csv, "format": "csv",
                                       "source_name": "bad.csv", "slot": "weigh", "confirm": True, "at": v22.AT, "by": "tester"}, "NF-DS-107")
    # 非法列 quantity 配置：契约校验拒绝
    bad_c = copy.deepcopy(c)
    bad_c["columns"][1]["quantity"] = {"unit": "furlong", "decimals": 2}
    bcc = _core_ok(core, "dataset-contract-validate", {"contract": bad_c})
    assert bcc["valid"] is False and any("quantity" in i["path"] for i in bcc["issues"])
    bad_c2 = copy.deepcopy(c)
    bad_c2["columns"][0]["quantity"] = {"unit": "kg", "decimals": 2}
    bcc2 = _core_ok(core, "dataset-contract-validate", {"contract": bad_c2})
    assert bcc2["valid"] is False and any("只允许用于 number/integer" in i["message"] for i in bcc2["issues"])


# ---------------------------------------------------------------- S3 existing export/manifest integration


def test_existing_export_manifest_records_quantities_and_enforces_same_display(core, tmp_path):
    req = {"value": "12345.678", "unit": "kg", "precision": {"decimals": 2, "rounding": "half_even"}, "locale": "de-DE"}
    q = _node(core, req)
    disp = q["display"]
    assert disp == "12.345,68 kg"
    # 既有 nf export：md/html/docx/pdf 四个 target 的正文来自同一 display，manifest.quantities 记 value/display/digests/locale/precision
    for fmt in ("md", "html", "docx", "pdf"):
        out = tmp_path / f"exp-{fmt}"
        out.mkdir(parents=True, exist_ok=True)
        md = f"总重量：{disp}。\n"
        man = _core_ok(core, "export", {"format": fmt, "out_dir": str(out), "markdown": md, "title": "V6-27 export", "manifest": True, "quantities": [q]})
        assert man["schema"] == "nf-export-manifest/1"
        assert man["format"] == fmt and man["files"] and "quantities" in man
        qm = man["quantities"][0]
        for k in ("id", "value", "unit", "dimension", "precision", "locale", "display", "value_digest", "display_digest", "format_version"):
            assert qm[k] == q[k], (fmt, k)
        on_disk = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
        assert on_disk["quantities"] == man["quantities"]
        name = man["files"][0]["name"]
        raw = (out / name).read_bytes()
        assert man["files"][0]["sha256"] == hashlib.sha256(raw).hexdigest()
        if fmt == "md":
            assert raw.decode("utf-8").strip() == md.strip()
        elif fmt == "html":
            assert disp in raw.decode("utf-8")
        elif fmt == "docx":
            assert disp in _docx_text(out / name)
        else:
            assert disp in _pdf_text(out / name)
    # 正文未含同一 canonical display → 拒（NF-QTY-016），不产出 misaligned manifest
    bad_out = tmp_path / "exp-bad"
    bad_out.mkdir(parents=True, exist_ok=True)
    (tmp_path / "exp-old").mkdir(parents=True, exist_ok=True)
    _core_err(core, "export", {"format": "md", "out_dir": str(bad_out), "markdown": "总重量：12345.68 kg\n", "quantities": [q]}, "NF-QTY-016")
    # 非法 quantity 节点 → quantity 错误码；digest 篡改 → NF-QTY-016
    _core_err(core, "export", {"format": "md", "out_dir": str(tmp_path / "exp-bad2"), "markdown": md, "quantities": [dict(q, unit="furlong")]}, "NF-QTY-005")
    _core_err(core, "export", {"format": "md", "out_dir": str(tmp_path / "exp-bad3"), "markdown": md, "quantities": [dict(q, value_digest="0" * 64)]}, "NF-QTY-016")
    # 无 quantities 的旧调用：manifest 不出现 quantities 键（向后兼容）
    old = _core_ok(core, "export", {"format": "md", "out_dir": str(tmp_path / "exp-old"), "markdown": "plain\n"})
    assert "quantities" not in old
