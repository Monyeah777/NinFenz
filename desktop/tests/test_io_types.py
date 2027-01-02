"""I/O 类型面（io_types）单测：推导规则、注入幂等、可证不匹配、覆盖统计。"""
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from core import io_types as iot  # noqa: E402

ROOT = str(Path(__file__).resolve().parents[2])

MOD = """# 模块 M99 · 测试
> 类别：通用｜挂载点：P00

```yaml
machine_contract:
  schema: "1"
  id: M99
  name: 测试
  category: 通用
  layer: P00
  inputs: [M00, M10]
  outputs: [tick, weird_token]
  events:
    publish: []
    subscribe: []
  interfaces: []
```

## 1. 职责
测试用。
"""


def _tree(tmp, text=MOD, name="M99_测试.md"):
    d = Path(tmp, "04_模块库", "通用类")
    d.mkdir(parents=True, exist_ok=True)
    (d / name).write_text(text, encoding="utf-8")
    return tmp


class TestIoTypes(unittest.TestCase):
    def test_derive_uses_event_registry_evidence(self):
        ev = {"tick": "number"}
        io = iot.derive(["tick", "weird_token"], ["M00", "M10"], ev)
        self.assertEqual(io["outputs"]["tick"], "number")
        self.assertEqual(io["outputs"]["weird_token"], "untyped")
        self.assertEqual(io["inputs"]["M00"], "state")
        self.assertEqual(io["inputs"]["M10"], "untyped")

    def test_inject_then_parse_roundtrip(self):
        io = iot.derive(["tick"], ["M00"], {"tick": "number"})
        text = iot.inject(MOD, io)
        self.assertIn("io_types:", text)
        parsed = iot.parse_io_types(text)
        self.assertEqual(parsed["outputs"]["tick"], "number")
        self.assertEqual(parsed["inputs"]["M00"], "state")
        self.assertEqual(iot.inject(text, io), text, "注入必须幂等")

    def test_empty_sections_render_as_map(self):
        io = iot.derive([], ["M10"], {})
        text = iot.inject(MOD, io)
        self.assertIn("outputs: {}", text)
        self.assertNotIn("outputs:\n", text.replace("outputs: {}", ""))

    def test_scan_reports_full_contract_coverage(self):
        """L0 retro-fit 收口后：全库模块均有机器契约（L0=0），且类型面有已收窄字段。"""
        _issues, _warns, stats = iot.scan(ROOT)
        self.assertGreaterEqual(stats["modules_with_contract"], 44)
        self.assertGreater(stats["typed_fields"], 0)
        self.assertEqual(stats["l0_modules"], 0)

    def test_provable_mismatch_is_fail(self):
        with tempfile.TemporaryDirectory() as tmp:
            # 提供方 M10：outputs [tick]（number）
            _tree(tmp, MOD.replace("id: M99", "id: M10").replace(
                "inputs: [M00, M10]", "inputs: [M00]"), "M10_节拍推进.md")
            provider = Path(tmp, "04_模块库", "通用类", "M10_节拍推进.md")
            provider.write_text(
                iot.inject(provider.read_text(encoding="utf-8"),
                           {"outputs": {"tick": "number"}, "inputs": {"M00": "state"}}),
                encoding="utf-8")
            # 消费方 M99：inputs {M10: string}（与 number 冲突）
            consume = Path(tmp, "04_模块库", "通用类")
            body = MOD.replace("inputs: [M00, M10]", "inputs: [M00, M10]")
            (consume / "M99_消费.md").write_text(
                iot.inject(body, {"outputs": {}, "inputs": {"M00": "state",
                                                            "M10": "string"}}),
                encoding="utf-8")
            issues, _warns, _stats = iot.scan(tmp)
            self.assertTrue(any("类型不匹配" in i for i in issues), issues)

    def test_coverage_shape(self):
        cov = iot.coverage(ROOT)
        self.assertIn("coverage", cov)
        self.assertLessEqual(cov["coverage"], 100.0)


class LiveFaceConsistencyTest(unittest.TestCase):
    """`io_types` 派生面必须与**实时推导**一致，且「写了就要读得到」（读写口径同源）。

    依据（2026-10-02 追查）：`nf module types --write` 一次改写了 **105** 件模块文档，逐件核对后
    发现其中 **100 件是纯形态归一**（旧渲染给含冒号的键加了引号、键序也不同，**YAML 层内容逐字段
    相同**），只有 5 件是真收窄（`untyped→object/boolean/string/array`）。但这次归一暴露了两处真
    缺口：① 本模块的行式读者 `parse_io_types` 的键模式是 `[^:\\s]+`——**含冒号的键（跨包依赖
    `AI保险:M01` 这类）永远读不出来**，即"写出去的键读不回来"（YAML 读者认、行式读者不认，两个
    reader 不同源）；② `scan` 只核对 `outputs` 键集，**`inputs` 侧从不核对**，所以①的盲区一直
    不可见。本件把三件事钉住：派生面不许陈旧、两个 reader 往返一致、`inputs` 键集也须对齐。
    """

    def test_derived_face_is_not_stale(self):
        rows = iot.apply(ROOT, write=False)
        changed = [r["path"] for r in rows if r.get("changed")]
        self.assertGreaterEqual(len(rows), 200, "模块面塌缩（判据可能已失效）")
        self.assertEqual([], changed,
                         "io_types 派生面陈旧（修复指引：nf module types --write 后重签边界）：%s"
                         % changed[:5])

    def test_both_sections_have_no_key_set_mismatch(self):
        _issues, warns, _stats = iot.scan(ROOT)
        bad = [w for w in warns if "键集不一致" in w]
        self.assertEqual([], bad, "io_types 与声明键集不一致：%s" % bad[:3])

    def test_reader_reads_what_the_writer_writes(self):
        """写→读**往返**：含冒号的跨包依赖键也必须读得回来（旧读者把它们整条丢掉）。"""
        io = {"outputs": {"tick": "number"},
              "inputs": {"M00": "state", "AI保险:M01": "untyped"}}
        text = iot.inject(MOD, io)
        self.assertEqual(io, iot.parse_io_types(text),
                         "写出去的键读不回来（读者/写者口径不同源）")

    def test_reader_tolerates_the_legacy_quoted_form(self):
        """变异自证的另一半：旧渲染留下的**加引号**写法也要读得回来（不许把历史形态读成缺键）。"""
        legacy = MOD.replace(
            "  interfaces: []",
            "  interfaces: []\n  io_types:\n    outputs:\n      tick: number\n"
            "    inputs:\n      M00: state\n      'AI保险:M01': untyped")
        got = iot.parse_io_types(legacy)
        self.assertEqual("untyped", (got or {}).get("inputs", {}).get("AI保险:M01"))


def _write_registry(tmp, events):
    d = Path(tmp, "protocol")
    d.mkdir(parents=True, exist_ok=True)
    (d / "event_registry.json").write_text(
        json.dumps({"events": events}, ensure_ascii=False), encoding="utf-8")


class PublishScopedEvidenceTest(unittest.TestCase):
    """W1：outputs 只用本模块 publish 事件证据；歧义/冲突/显式保留/围栏/编码。"""

    def test_outputs_only_use_module_publish_events(self):
        table = {
            "ev_pub": {"season": "untyped", "tick": "number", "amp": "number"},
            "ev_other": {"season": "string", "context": "array"},
            "ev_c1": {"kind": "number", "amb": "number"},
            "ev_c2": {"kind": "string", "amb": "untyped"},
        }
        io, detail = iot.derive_detail(
            ["season", "tick", "context", "kind", "amb"], [],
            event_fields=table, publish=["ev_pub", "ev_c1", "ev_c2"])
        self.assertEqual("untyped", io["outputs"]["season"])
        self.assertEqual("untyped", detail["outputs"]["season"]["status"])
        self.assertEqual(["ev_pub"], detail["outputs"]["season"]["evidence"])
        self.assertEqual("number", io["outputs"]["tick"])
        self.assertEqual("derived", detail["outputs"]["tick"]["status"])
        self.assertEqual("untyped", io["outputs"]["context"])
        self.assertEqual("untyped", detail["outputs"]["context"]["status"])
        self.assertEqual("untyped", io["outputs"]["kind"])
        self.assertEqual("conflict", detail["outputs"]["kind"]["status"])
        self.assertEqual("untyped", io["outputs"]["amb"])
        self.assertEqual("ambiguous", detail["outputs"]["amb"]["status"])

    def test_apply_migrates_legacy_and_preserves_explicit(self):
        with tempfile.TemporaryDirectory() as tmp:
            _write_registry(tmp, {
                "ev_other": {"fields": {"season": {"type": "string"}}},
                "ev_pub": {"fields": {"season": {"type": "untyped"},
                                       "tick": {"type": "number"}}},
            })
            mod = (MOD.replace("outputs: [tick, weird_token]", "outputs: [season, tick]")
                   .replace("publish: []", "publish: [ev_pub]"))
            # season：旧规则取 ev_other(string) → 迁移 untyped；tick 显式 string 保留
            text = iot.inject(mod, {"outputs": {"season": "string", "tick": "string"},
                                    "inputs": {"M00": "state", "M10": "untyped"}})
            _tree(tmp, text)
            rows = iot.apply(tmp, write=False)
            row = [r for r in rows if r["id"] == "M99"][0]
            self.assertEqual("untyped", row["io_types"]["outputs"]["season"])
            self.assertEqual("migrated", row["provenance"]["outputs"]["season"]["source"])
            self.assertEqual("string", row["io_types"]["outputs"]["tick"])
            self.assertEqual("explicit", row["provenance"]["outputs"]["tick"]["source"])
            self.assertTrue(any("保留显式类型" in w for w in row["warnings"]))
            self.assertTrue(row["changed"])

    def test_inject_targets_machine_contract_fence_only(self):
        io = {"outputs": {"tick": "number"}, "inputs": {"M00": "state"}}
        other = ("# 文档\n\n```yaml\nexample:\n  io_types:\n    outputs:\n"
                 "      fake: string\n```\n\n" + MOD)
        self.assertIsNone(iot.parse_io_types(other))
        out = iot.inject(other, io)
        self.assertIn("fake: string", out)
        self.assertEqual(io, iot.parse_io_types(out))
        self.assertEqual(out, iot.inject(out, io))

    def test_inject_preserves_crlf_and_bom(self):
        io = {"outputs": {"tick": "number"}, "inputs": {"M00": "state"}}
        crlf = MOD.replace("\n", "\r\n")
        out = iot.inject(crlf, io)
        self.assertIn("\r\n", out)
        self.assertNotIn("\n", out.replace("\r\n", ""))
        self.assertTrue(out.endswith("\r\n"))
        self.assertEqual(io, iot.parse_io_types(out))
        self.assertEqual(out, iot.inject(out, io))
        bom = "\ufeff" + MOD
        out_bom = iot.inject(bom, io)
        self.assertTrue(out_bom.startswith("\ufeff"))
        self.assertEqual(io, iot.parse_io_types(out_bom))
        self.assertEqual(out_bom, iot.inject(out_bom, io))

    def test_duplicate_keys_are_reported(self):
        with tempfile.TemporaryDirectory() as tmp:
            _tree(tmp, MOD)
            io = {"outputs": {"tick": "number", "weird_token": "untyped"},
                  "inputs": {"M00": "state", "M10": "untyped"}}
            doc = Path(tmp, "04_模块库", "通用类", "M99_测试.md")
            text = iot.inject(MOD, io).replace(
                "      tick: number", "      tick: number\n      tick: number")
            doc.write_text(text, encoding="utf-8")
            parsed, issues = iot.parse_io_types_report(text)
            self.assertEqual("number", parsed["outputs"]["tick"])
            self.assertTrue(any("重复键" in i for i in issues))
            scan_issues, _warn, _st = iot.scan(tmp)
            self.assertTrue(any("重复键" in i for i in scan_issues))
            dedup = text.replace("      tick: number\n      tick: number", "      tick: number")
            self.assertEqual(dedup, iot.inject(dedup, io))

    def test_scan_flags_evidence_conflict(self):
        with tempfile.TemporaryDirectory() as tmp:
            _write_registry(tmp, {
                "e1": {"fields": {"tick": {"type": "number"}}},
                "e2": {"fields": {"tick": {"type": "string"}}},
            })
            mod = MOD.replace("publish: []", "publish: [e1, e2]")
            doc = iot.inject(mod, {"outputs": {"tick": "untyped", "weird_token": "untyped"},
                                   "inputs": {"M00": "state", "M10": "untyped"}})
            _tree(tmp, doc)
            issues, _warn, _st = iot.scan(tmp)
            self.assertTrue(any("事件证据冲突" in i for i in issues), issues)

    def test_coverage_measures_denominator_and_provenance(self):
        cov = iot.coverage(ROOT)
        for key in ("declared_fields", "unmarked_fields", "invalid_type_fields",
                    "provable_mismatches", "explicit_fields", "derived_fields",
                    "migrated_fields", "evidence_coverage"):
            self.assertIn(key, cov)
        self.assertEqual(cov["typed_fields"] + cov["untyped_fields"] + cov["unmarked_fields"],
                         cov["declared_fields"])
        self.assertEqual(0, cov["unmarked_fields"])
        self.assertEqual(0, cov["invalid_type_fields"])
        self.assertEqual(0, cov["provable_mismatches"])
        self.assertGreater(cov["derived_fields"], 0)
        prov = iot.provenance(ROOT)
        self.assertEqual("nf-io-types-provenance/1", prov["schema"])
        self.assertEqual({"derived", "migrated", "explicit", "untyped"}, set(prov["counts"]))
        self.assertEqual(cov["declared_fields"], sum(prov["counts"].values()))
        self.assertTrue(all(f["source"] in prov["counts"] for f in prov["fields"]))

    def test_unmarked_module_fields_count_in_denominator(self):
        with tempfile.TemporaryDirectory() as tmp:
            _tree(tmp, MOD)
            cov = iot.coverage(tmp)
            self.assertEqual(4, cov["unmarked_fields"])
            self.assertEqual(4, cov["declared_fields"])
            self.assertEqual(0.0, cov["coverage"])


class ConsumerTokenBindingTest(unittest.TestCase):
    """消费方用 provider#token 精确绑定提供方输出 token（untyped=未知不误报）。"""

    CONS = (
        "# 模块 M98 · 消费\n> 类别：通用｜挂载点：P00\n\n"
        "```yaml\nmachine_contract:\n  schema: \"1\"\n  id: M98\n  name: 消费\n"
        "  category: 通用\n  layer: P00\n  inputs: [M00, M10]\n  outputs: []\n"
        "  events:\n    publish: []\n    subscribe: []\n  interfaces: []\n```\n\n"
        "## 1. 职责\n测试用。\n"
    )

    def _tree(self, tmp, consumer_io, provider_io=None):
        _write_registry(tmp, {"e1": {"fields": {"tick": {"type": "number"}}}})
        prov_mod = (MOD.replace("id: M99", "id: M10").replace(
            "outputs: [tick, weird_token]", "outputs: [tick]").replace(
            "inputs: [M00, M10]", "inputs: [M00]").replace(
            "publish: []", "publish: [e1]"))
        prov_io = provider_io or {"outputs": {"tick": "number"},
                                  "inputs": {"M00": "state"}}
        _tree(tmp, iot.inject(prov_mod, prov_io), "M10_节拍推进.md")
        _tree(tmp, iot.inject(self.CONS, consumer_io), "M98_消费.md")

    def test_token_binding_valid_mismatch_missing_and_unknown(self):
        with tempfile.TemporaryDirectory() as tmp:
            self._tree(tmp, {"outputs": {},
                             "inputs": {"M00": "state", "M10#tick": "number"}})
            issues, _w, _st = iot.scan(tmp)
            self.assertFalse(any("类型不匹配" in i for i in issues), issues)
            self.assertFalse(any("键集不一致" in i for i in issues), issues)
            rows = iot.apply(tmp, write=False)
            cons = [r for r in rows if r["id"] == "M98"][0]
            self.assertEqual("number", cons["io_types"]["inputs"].get("M10#tick"))
            self.assertNotIn("M10", cons["io_types"]["inputs"])
            self.assertEqual("explicit", cons["provenance"]["inputs"]["M10#tick"]["source"])
            self.assertFalse(cons["changed"])
        with tempfile.TemporaryDirectory() as tmp:
            self._tree(tmp, {"outputs": {},
                             "inputs": {"M00": "state", "M10#tick": "string"}})
            issues, _w, _st = iot.scan(tmp)
            self.assertTrue(any("类型不匹配" in i for i in issues), issues)
        with tempfile.TemporaryDirectory() as tmp:
            self._tree(tmp, {"outputs": {},
                             "inputs": {"M00": "state", "M10#nope": "number"}})
            issues, _w, _st = iot.scan(tmp)
            self.assertTrue(any("不存在的输出 token" in i for i in issues), issues)
        with tempfile.TemporaryDirectory() as tmp:
            self._tree(tmp, {"outputs": {},
                             "inputs": {"M00": "state", "M10#tick": "number"}},
                       provider_io={"outputs": {"tick": "untyped"},
                                    "inputs": {"M00": "state"}})
            issues, _w, _st = iot.scan(tmp)
            self.assertFalse(any("类型不匹配" in i for i in issues), issues)


if __name__ == "__main__":
    unittest.main()
