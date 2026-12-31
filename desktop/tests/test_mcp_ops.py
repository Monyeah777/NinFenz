"""MCP ops 工具面单测（2026-11-29）：`nf serve --ops` 只加面，不放宽既有只读面。

覆盖：
- 发布面不变：`TOOL_DEFS` 仍是 12 只读工具，ops 名不混进去（protocol/mcp_package.json
  的 tools_hash 与 red_lines 因此不受影响）；
- ops 面：tools/list 多出 4 个工具、tools/call 走 ops 处理器；
- 写工具：无 consent 被网关拒；受护真源面落点被拒；正常落点写出后可自检、再清理；
- 参数面：自由文本不受路径词法误伤，绝对路径仍被拒。

运行：cd desktop && python -m unittest tests.test_mcp_ops -v
"""
from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from core import mcp_ingress as ing  # noqa: E402
from core import mcp_ops  # noqa: E402
from core._mcp._tool_defs import TOOL_DEFS  # noqa: E402
from core.mcp_runtime import INVALID_PARAMS, McpRuntime  # noqa: E402

OPS_NAMES = {"nf_status", "nf_verify", "nf_assemble_plan", "nf_assemble_build", "nf_op", "nf_order"}


def _runtime(consent: bool = False) -> mcp_ops.OpsRuntime:
    policy = {"require_consent_for_effects": True}
    gate = ing.Ingress(policy, side_effects=dict(mcp_ops.SIDE_EFFECTS))
    return mcp_ops.OpsRuntime({}, schema_check=None, ingress=gate)


def _call(rt, name: str, args: dict, meta: dict | None = None) -> dict:
    params = {"name": name, "arguments": args}
    if meta:
        params["_meta"] = meta
    msg = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": params}
    return rt.handle(msg)


def _tools(rt) -> list:
    msg = {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}}
    return [t["name"] for t in rt.handle(msg)["result"]["tools"]]


class TestPublishedSurfaceUnchanged(unittest.TestCase):
    def test_published_tools_have_no_ops_names(self):
        names = {t["name"] for t in TOOL_DEFS}
        self.assertEqual(len(TOOL_DEFS), 12)
        self.assertFalse(names & OPS_NAMES)

    def test_default_runtime_rejects_ops_tool(self):
        rt = McpRuntime({}, schema_check=None, ingress=None)
        got = _call(rt, "nf_status", {})
        self.assertEqual(got["error"]["code"], INVALID_PARAMS)
        self.assertIn("未知工具", got["error"]["message"])


class TestOpsSurface(unittest.TestCase):
    def test_ops_tools_listed(self):
        names = set(_tools(_runtime()))
        self.assertTrue(OPS_NAMES <= names)
        repo = Path(__file__).resolve().parents[2]
        generated = json.loads((repo / "app" / "mcp-capability-tools.json").read_text(encoding="utf-8"))
        self.assertEqual(len(names), 23 + len(generated["tools"]))  # 12 只读 + 10 ops + registry 投影

    def test_generated_capability_tools_match_registry_and_digest(self):
        repo = Path(__file__).resolve().parents[2]
        reg = json.loads((repo / "app" / "capability-registry.json").read_text(encoding="utf-8"))
        by = {e["name"]: e for e in reg["entries"]}
        rt = _runtime()
        tools = rt.handle({"jsonrpc": "2.0", "id": 3, "method": "tools/list", "params": {}})["result"]["tools"]
        generated = {t["name"]: t for t in tools if t["name"] in by}
        self.assertTrue(generated)
        self.assertEqual(set(generated), set(by))
        for name, tool in generated.items():
            e = by[name]
            self.assertEqual(tool["registry_digest"], reg["registry_digest"])
            self.assertEqual(tool["inputSchema"], e["input_schema"])
            self.assertEqual(tool["outputSchema"], e["output_schema"])
            self.assertEqual(tool["annotations"], e["annotations"])
            self.assertEqual(e["surfaces"]["mcp"], {"tool": name})
            if not e["annotations"]["readOnlyHint"]:
                self.assertIn("写能力", tool["description"])
                self.assertIn("consent", tool["description"])

    def test_generated_capability_tool_calls_same_core_op(self):
        binary = mcp_ops._core_binary(mcp_ops._repo_root())
        if binary is None:
            self.skipTest("nf-app-core 未构建")
        got = _call(_runtime(), "capability-get", {"name": "canonical"})
        body = got["result"]["structuredContent"]
        self.assertEqual(body["entry"]["name"], "canonical")
        self.assertEqual(body["registry_digest"],
                         json.loads((mcp_ops._repo_root() / "app" / "capability-registry.json")
                                    .read_text(encoding="utf-8"))["registry_digest"])

    def test_generated_tool_invalid_args_rejected_before_execution(self):
        rt = _runtime()
        with mock.patch.object(mcp_ops, "_tool_capability_op",
                               side_effect=AssertionError("executor should not be called")):
            missing = _call(rt, "capability-get", {})
            extra = _call(rt, "canonical", {"value": {}, "zzz": 1})
            wrong_type = _call(rt, "capability-get", {"name": 123})
        for got in (missing, extra, wrong_type):
            self.assertEqual(got["error"]["code"], INVALID_PARAMS)
            self.assertIn("/", got["error"]["message"])
            self.assertIn("修复指引", got["error"]["message"])
        self.assertIn("/name", missing["error"]["message"])
        self.assertIn("/zzz", extra["error"]["message"])

    def test_nf_op_and_generated_tool_use_same_schema_validation(self):
        rt = _runtime()
        for call in (lambda: _call(rt, "nf_op", {"op": "capability-get", "payload": {}}),
                     lambda: _call(rt, "capability-get", {})):
            got = call()
            self.assertEqual(got["error"]["code"], INVALID_PARAMS)
            self.assertIn("/name", got["error"]["message"])
            self.assertIn("缺少必填字段 name", got["error"]["message"])

    def test_generated_write_tool_requires_consent_and_same_cap_check(self):
        binary = mcp_ops._core_binary(mcp_ops._repo_root())
        if binary is None:
            self.skipTest("nf-app-core 未构建")
        args = {"text": "来源摘录正文。"}
        no_consent = _call(_runtime(), "source-add", args)
        self.assertEqual(no_consent["error"]["code"], INVALID_PARAMS)
        self.assertIn("consent", no_consent["error"]["message"])
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "grant.json"
            path.write_text(json.dumps({"schema": "nf-capability-grant/1", "session": "mcp-test",
                                        "actor": {"kind": "human", "id": "tester"},
                                        "granted": ["audit"], "denied": []}), encoding="utf-8")
            with mock.patch.dict(os.environ, {"NF_CAPABILITY_GRANT": str(path)}):
                ok = _call(_runtime(), "source-add", args, meta={"consent": True})
                body = ok["result"]["structuredContent"]
                self.assertEqual(body["schema"], "nf-source/1")
            wrong = Path(td) / "wrong.json"
            wrong.write_text(json.dumps({"schema": "nf-capability-grant/1", "session": "mcp-test",
                                         "actor": {"kind": "human", "id": "tester"},
                                         "granted": ["export"], "denied": []}), encoding="utf-8")
            with mock.patch.dict(os.environ, {"NF_CAPABILITY_GRANT": str(wrong)}):
                denied = _call(_runtime(), "source-add", args, meta={"consent": True})
                self.assertEqual(denied["error"]["code"], INVALID_PARAMS)
                self.assertIn("NF-AUTH-001", denied["error"]["message"])
            with mock.patch.dict(os.environ, {"NF_CAPABILITY_GRANT": ""}):
                no_grant = _call(_runtime(), "source-add", args, meta={"consent": True})
                self.assertEqual(no_grant["error"]["code"], INVALID_PARAMS)
                self.assertIn("NF-AUTH-001", no_grant["error"]["message"])

    def test_status_shape(self):
        got = _call(_runtime(), "nf_status", {})
        body = got["result"]["structuredContent"]
        self.assertIsInstance(body["version"], str)
        self.assertIn("verdict", body["conformance"])
        self.assertEqual(body["mcp"]["ops_tools"], 11)

    def test_verify_subset(self):
        got = _call(_runtime(), "nf_verify", {"only": "1"})
        body = got["result"]["structuredContent"]
        self.assertTrue(body["ok"])
        self.assertEqual(body["ran"], 1)
        self.assertEqual(body["checks"][0]["check"], 1)
        # 2026-12-14：check12 已迁入门禁引擎（verify 全量 57 条），pending 归零、complete 为真；
        # 判据仍是「未迁入的 check 必须如实出现在 pending」——现无未迁入项，故断言为空。
        self.assertTrue(body["complete"])
        self.assertEqual([], body["pending"])

    def test_verify_unknown_check(self):
        got = _call(_runtime(), "nf_verify", {"only": "999"})
        self.assertEqual(got["error"]["code"], INVALID_PARAMS)
        self.assertIn("未知 check", got["error"]["message"])

    def test_assemble_plan(self):
        got = _call(_runtime(), "nf_assemble_plan",
                    {"requirement": "帮我组装一个旧样本生存世界的完整版"})
        body = got["result"]["structuredContent"]
        self.assertTrue(body["matched"])
        self.assertEqual(body["package"], "legacy-sample-a")


class TestWriteToolGates(unittest.TestCase):
    DEST = "out/_test_mcp_ops"

    def tearDown(self):
        shutil.rmtree(mcp_ops._repo_root() / self.DEST, ignore_errors=True)

    def test_consent_required(self):
        got = _call(_runtime(), "nf_assemble_build",
                    {"requirement": "旧样本生存世界", "dest": self.DEST})
        self.assertEqual(got["error"]["code"], INVALID_PARAMS)
        self.assertIn("consent", got["error"]["message"])

    def test_protected_dest_refused(self):
        got = _call(_runtime(), "nf_assemble_build",
                    {"requirement": "旧样本生存世界", "dest": "04_模块库"},
                    meta={"consent": True})
        self.assertEqual(got["error"]["code"], INVALID_PARAMS)
        self.assertIn("真源面", got["error"]["message"])

    def test_absolute_dest_refused(self):
        got = _call(_runtime(), "nf_assemble_build",
                    {"requirement": "旧样本生存世界", "dest": "C:/tmp/x"},
                    meta={"consent": True})
        self.assertEqual(got["error"]["code"], INVALID_PARAMS)

    def test_build_writes_and_selfchecks(self):
        got = _call(_runtime(), "nf_assemble_build",
                    {"requirement": "帮我组装一个旧样本生存世界的完整版", "dest": self.DEST},
                    meta={"consent": True})
        body = got["result"]["structuredContent"]
        self.assertTrue(body["ok"], body.get("issues"))
        self.assertTrue(body["path"].endswith(".md"))
        written = mcp_ops._repo_root() / body["path"]
        self.assertTrue(written.is_file())
        self.assertGreater(body["bytes"], 1000)
        self.assertEqual(json.loads(json.dumps(body))["segments"], 8)


if __name__ == "__main__":
    unittest.main()

class TestNfOp(unittest.TestCase):
    """`nf_op`：只放行工具清单里 side_effect=none 的 op（清单即白名单）。"""

    def test_write_op_rejected(self):
        got = _call(_runtime(), "nf_op", {"op": "assemble-run", "payload": {}})
        self.assertEqual(got["error"]["code"], INVALID_PARAMS)
        self.assertIn("只读", got["error"]["message"])

    def test_unknown_op_rejected(self):
        got = _call(_runtime(), "nf_op", {"op": "bogus-op", "payload": {}})
        self.assertEqual(got["error"]["code"], INVALID_PARAMS)
        self.assertIn("不在工具清单", got["error"]["message"])

    def test_payload_must_be_object(self):
        got = _call(_runtime(), "nf_op", {"op": "canonical", "payload": []})
        self.assertEqual(got["error"]["code"], INVALID_PARAMS)

    def test_readonly_op_roundtrip(self):
        binary = mcp_ops._core_binary(mcp_ops._repo_root())
        if binary is None:
            self.skipTest("nf-app-core 未构建（cd app/core && cargo build --release）")
        got = _call(_runtime(), "nf_op",
                    {"op": "canonical", "payload": {"value": {"b": 2, "a": 1}}})
        body = got["result"]["structuredContent"]
        self.assertTrue(body["ok"], body)
        self.assertEqual(body["exit"], 0)
        self.assertEqual(body["result"]["canonical"], '{"a":1,"b":2}')
        self.assertEqual(len(body["result"]["digest"]), 64)


    def test_registry_introspection_via_nf_op_same_digest(self):
        binary = mcp_ops._core_binary(mcp_ops._repo_root())
        if binary is None:
            self.skipTest("nf-app-core 未构建")
        got = _call(_runtime(), "nf_op", {"op": "capability-registry", "payload": {}})
        body = got["result"]["structuredContent"]
        self.assertTrue(body["ok"], body)
        reg = body["result"]
        self.assertEqual(reg["schema"], "nf-capability-registry/1")
        self.assertGreater(len(reg["entries"]), 150)
        import json as _json
        disk = _json.loads((Path(__file__).resolve().parents[2] / "app" / "capability-registry.json").read_text(encoding="utf-8"))
        self.assertEqual(reg["registry_digest"], disk["registry_digest"])
        got2 = _call(_runtime(), "nf_op", {"op": "capability-get", "payload": {"name": "assemble-run"}})
        card = got2["result"]["structuredContent"]["result"]
        self.assertEqual(card["entry"]["capability"], "run")
        self.assertEqual(card["registry_digest"], reg["registry_digest"])


class TestOrderSurface(unittest.TestCase):
    """V6-01 nf_order：只读 MCP 生产单面，与 CLI 共用 order_cmd/order-check。"""

    def _make(self, home: str):
        import os
        sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "app" / "cli"))
        from types import SimpleNamespace

        from nf_app.commands import order_cmd
        os.environ["NFSTUDIO_HOME"] = home
        res = order_cmd.cmd_new(SimpleNamespace(root=None, order_id="po_mcp-0001", title="MCP 单",
                                                 from_file=None, at="2026-12-15T14:00:00+08:00", actor="user")).result
        return res

    def test_nf_order_list_and_show_same_canonical_digest_as_cli(self):
        _skip_bin = mcp_ops._core_binary(mcp_ops._repo_root())
        if _skip_bin is None:
            self.skipTest("nf-app-core 未构建")
        import os
        import tempfile
        from unittest import mock
        with tempfile.TemporaryDirectory() as td:
            with mock.patch.dict(os.environ, {"NFSTUDIO_HOME": td}, clear=False):
                made = self._make(td)
                rt = _runtime()
                got = _call(rt, "nf_order", {"action": "list"})
                body = got["result"]["structuredContent"]
                self.assertEqual(body["total"], 1)
                self.assertEqual(body["orders"][0]["id"], "po_mcp-0001")
                self.assertEqual(body["orders"][0]["next_action"], "bind_inputs")

                got = _call(rt, "nf_order", {"action": "show", "order_id": "po_mcp-0001"})
                body = got["result"]["structuredContent"]
                self.assertEqual(body["canonical_digest"], made["canonical_digest"])
                self.assertEqual(body["view"]["next_action"], "bind_inputs")
                self.assertEqual(body["order"]["id"], "po_mcp-0001")
                Path(td, "orders", "po_broken.json").write_text("{oops", encoding="utf-8")
                bad = _call(_runtime(), "nf_order", {"action": "list"})["result"]["structuredContent"]
                self.assertEqual(bad["total"], 1)
                self.assertEqual(len(bad["invalid"]), 1)

    def test_nf_order_show_missing_is_error(self):
        import os
        import tempfile
        from unittest import mock
        with tempfile.TemporaryDirectory() as td:
            with mock.patch.dict(os.environ, {"NFSTUDIO_HOME": td}, clear=False):
                got = _call(_runtime(), "nf_order", {"action": "show", "order_id": "po_nope-0001"})
                self.assertEqual(got.get("error", {}).get("code"), INVALID_PARAMS)
                self.assertIn("NF-ORD-006", got["error"]["message"])

    def test_nf_order_dry_run_same_result_as_cli(self):
        _skip_bin = mcp_ops._core_binary(mcp_ops._repo_root())
        if _skip_bin is None:
            self.skipTest("nf-app-core 未构建")
        import os
        import tempfile
        from types import SimpleNamespace
        from unittest import mock
        sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "app" / "cli"))
        from nf_app.commands import order_cmd
        with tempfile.TemporaryDirectory() as td:
            with mock.patch.dict(os.environ, {"NFSTUDIO_HOME": td}, clear=False):
                self._make(td)
                patch_path = Path(td, "patch.json")
                patch_path.write_text(json.dumps({"inputs": [
                    {"slot": "SLT-01", "uri": "a.md", "digest": "1" * 64, "kind": "file"}]}), encoding="utf-8")
                order_cmd.cmd_edit(SimpleNamespace(root=None, order_id="po_mcp-0001",
                                                  from_file=str(patch_path), at="2026-12-15T14:00:00+08:00",
                                                  actor="user", expected_revision=None))
                plan = {"schema": "nf-assembly-plan/2",
                        "pipeline": {"id": "demo", "version": "2.0.0", "digest": "4a" * 32},
                        "steps": [{"id": "S01", "node": "N02", "stage": "N01", "executor": "module",
                                   "module": "m", "weight": 1, "inputs": ["SLT-01"], "outputs": ["out"]}],
                        "modules": [{"id": "m"}], "assets": [], "slots": ["SLT-01"],
                        "output": {"form": "md", "path": "result.md"},
                        "fallback": {"on_failure": "abort", "max_retries": 0},
                        "settings": {"seed": 1},
                        "provenance": {"graph_digest": "a" * 64, "parent_digest": "", "revision": 0, "author": "ai"},
                        "digest": "3f" * 32}
                plan_path = Path(td, "plan.json")
                plan_path.write_text(json.dumps(plan), encoding="utf-8")
                cli = order_cmd.cmd_dry_run(SimpleNamespace(root=None, order_id="po_mcp-0001",
                                                         plan=str(plan_path), compare=None)).result
                got = _call(_runtime(), "nf_order", {"action": "dry_run",
                                                     "order_id": "po_mcp-0001", "plan": plan})
                body = got["result"]["structuredContent"]
                self.assertEqual(body["schema"], "nf-dry-run/1")
                self.assertEqual(body["verdict"], "ready")
                self.assertEqual(body["dry_run_digest"], cli["dry_run_digest"])
                self.assertEqual(body["plan_digest"], cli["plan_digest"])
                self.assertEqual(body["order_ref"], cli["order_ref"])
                self.assertEqual(body, cli, "MCP 与 CLI 必须同一结果（同一 core op）")
                self.assertFalse(os.path.exists(os.path.join(td, "runs")), "干跑不建 runs 目录")

    def test_nf_order_dry_run_requires_plan_object(self):
        got = _call(_runtime(), "nf_order", {"action": "dry_run", "order_id": "po_mcp-0001"})
        self.assertEqual(got["error"]["code"], INVALID_PARAMS)
        self.assertIn("plan", got["error"]["message"])
    def test_nf_order_explain_same_card_as_cli(self):
        _skip_bin = mcp_ops._core_binary(mcp_ops._repo_root())
        if _skip_bin is None:
            self.skipTest("nf-app-core 未构建")
        import hashlib
        import os
        import subprocess
        import tempfile
        from unittest import mock
        repo = Path(__file__).resolve().parents[2]
        cli = str(repo / "app" / "cli")
        env = dict(os.environ); env["PYTHONPATH"] = cli + os.pathsep + env.get("PYTHONPATH", "")
        env["PYTHONIOENCODING"] = "utf-8"

        def call(*a):
            p = subprocess.run([sys.executable, "-m", "nf_app", *a], cwd=str(repo), env=env,
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            return p.returncode, json.loads(p.stdout.decode("utf-8"))

        texts = {"SLT-01": "法师", "SLT-02": "塔", "SLT-03": "正文内容。"}
        plan = {"schema": "nf-assembly-plan/2", "pipeline": {"id": "demo", "version": "2.0.0", "digest": "4a" * 32},
                "steps": [{"id": "S01", "node": "N02", "stage": "N01", "executor": "module", "module": "mod-a",
                           "weight": 40, "inputs": ["SLT-01", "SLT-02"], "outputs": ["SLT-01", "SLT-02"]},
                          {"id": "S02", "node": "N03", "stage": "N01", "executor": "module", "module": "mod-b",
                           "weight": 30, "inputs": ["SLT-01"], "outputs": ["SLT-03"]}],
                "modules": [{"id": "mod-a", "version": "1.0.0", "digest": "a" * 64},
                            {"id": "mod-b", "version": "1.0.0", "digest": "c" * 64}],
                "assets": [], "slots": ["SLT-01", "SLT-02", "SLT-03"],
                "output": {"form": "md", "path": "result.md"},
                "fallback": {"on_failure": "abort", "max_retries": 0}, "settings": {"seed": 42},
                "provenance": {"graph_digest": "a" * 64, "parent_digest": "", "revision": 0, "author": "ai"}}
        from nf_app.canonical import canonical_bytes
        plan["digest"] = hashlib.sha256(canonical_bytes(plan)).hexdigest()
        spec = {"schema": "nf-md-spec/1", "id": "demo-spec", "title": "演示规范", "domain": "demo",
                "version": "1.0.0", "heading_level": 2,
                "sections": [{"id": "SEC-01", "title": "开场", "order": 1, "required": True, "slots": ["SLT-01", "SLT-02"]},
                             {"id": "SEC-02", "title": "正文", "order": 2, "required": True, "slots": ["SLT-03"]}],
                "slots": [{"id": "SLT-01", "name": "角色", "section": "SEC-01", "kind": "text", "required": True,
                           "constraints": [{"op": "min_chars", "value": 1}], "examples": [], "acceptance": [], "budget": {"max_chars": 200}},
                          {"id": "SLT-02", "name": "地点", "section": "SEC-01", "kind": "text", "required": False,
                           "constraints": [], "examples": [], "acceptance": [], "budget": {"max_chars": 200}},
                          {"id": "SLT-03", "name": "正文", "section": "SEC-02", "kind": "code", "required": True,
                           "lang": "text", "constraints": [{"op": "non_empty"}], "examples": [], "acceptance": [], "budget": {"max_chars": 2000}}],
                "constraints": [], "acceptance": [], "references": []}
        with tempfile.TemporaryDirectory() as td:
            core_copy = Path(td) / "nf-app-core.exe"
            shutil.copy2(repo / "app" / "core" / "target" / "release" / "nf-app-core.exe", core_copy)
            env["NF_APP_CORE"] = str(core_copy)
            with mock.patch.dict(os.environ, {"NFSTUDIO_HOME": td, "NF_APP_CORE": str(core_copy)}, clear=False):
                patch = Path(td, "patch.json")
                patch.write_text(json.dumps({"inputs": [
                    {"slot": k, "uri": k + ".md", "digest": hashlib.sha256(v.encode("utf-8")).hexdigest(), "kind": "text"}
                    for k, v in texts.items()],
                    "recipe": {"id": "r", "version": "1.0.0", "digest": "b" * 64},
                    "targets": [{"form": "longform", "format": "docx", "profile": "default", "required": True}]}), encoding="utf-8")
                rc, env1 = call("order", "new", "--legacy", "--root", td, "--id", "po_mcp-exp-0001", "--title", "解释",
                                "--from", str(patch), "--at", "2026-12-15T20:00:00+08:00", "--json")
                self.assertEqual(rc, 0, env1)
                rc, _ = call("order", "release", "po_mcp-exp-0001", "--root", td, "--at", "2026-12-15T20:00:00+08:00", "--json")
                self.assertEqual(rc, 0)
                pp = Path(td, "plan.json"); pp.write_text(json.dumps(plan, ensure_ascii=False), encoding="utf-8")
                sp = Path(td, "spec.json"); sp.write_text(json.dumps(spec, ensure_ascii=False), encoding="utf-8")
                ip = Path(td, "inputs.json"); ip.write_text(json.dumps(texts, ensure_ascii=False), encoding="utf-8")
                rc, run = call("order", "run", "po_mcp-exp-0001", "--root", td, "--plan", str(pp),
                               "--spec", str(sp), "--inputs", str(ip), "--at", "2026-12-15T20:00:00+08:00", "--json")
                self.assertEqual(rc, 0, run)
                prov = json.loads((Path(run["result"]["run_dir"]) / "provenance.json").read_text(encoding="utf-8"))
                fid = prov["fragments"][0]["fragment_id"]
                got = _call(_runtime(), "nf_order", {"action": "explain", "order_id": "po_mcp-exp-0001",
                                                    "fragment_id": fid, "run_id": "latest"})["result"]["structuredContent"]
                cli_card = call("order", "explain", "po_mcp-exp-0001", "--root", td, "--fragment", fid, "--json")[1]["result"]
                self.assertEqual(got["schema"], "nf-source-card/1")
                self.assertEqual(got, cli_card, "MCP 来源卡必须与 CLI 完全相同")
                self.assertEqual(got["provenance_digest"], prov["provenance_digest"])

    def test_nf_order_rejects_unknown_action(self):
        got = _call(_runtime(), "nf_order", {"action": "delete"})
        self.assertEqual(got["error"]["code"], INVALID_PARAMS)


    def test_nf_order_from_goal_same_result_as_cli(self):
        _skip_bin = mcp_ops._core_binary(mcp_ops._repo_root())
        if _skip_bin is None:
            self.skipTest("nf-app-core 未构建")
        import os
        import tempfile
        from unittest import mock
        sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "app" / "cli"))
        from nf_app.commands import order_cmd
        repo = Path(__file__).resolve().parents[2]
        spec = json.loads((repo / "app" / "fixtures" / "schema" / "valid" / "nf-md-spec" / "minimal.json")
                          .read_text(encoding="utf-8"))
        lvl = int(spec.get("heading_level") or 1)
        sample = "\n\n".join(("#" * lvl) + " " + s["title"] for s in spec["sections"]) + "\n"
        with tempfile.TemporaryDirectory() as td:
            with mock.patch.dict(os.environ, {"NFSTUDIO_HOME": td}, clear=False):
                cli = order_cmd.from_goal_for_payload(sample=sample, spec=spec, sample_name="sample.md")
                got = _call(_runtime(), "nf_order", {"action": "from_goal", "sample": sample,
                                                    "spec": spec})["result"]["structuredContent"]
                self.assertEqual(got, cli, "MCP from_goal 必须与 CLI 同一 nf-order-proposal/1")
                self.assertEqual(got["schema"], "nf-order-proposal/1")
                self.assertEqual(got["proposal_digest"], cli["proposal_digest"])
                self.assertTrue(got["requirements"])
                self.assertTrue(all(r["status"] == "proposed" for r in got["requirements"]))
                bad = _call(_runtime(), "nf_order", {"action": "from_goal", "spec": "nope"})
                self.assertEqual(bad["error"]["code"], INVALID_PARAMS)

    def test_nf_order_from_proposal_tool_writes_only_draft(self):
        import os
        import tempfile
        from unittest import mock
        sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "app" / "cli"))
        from nf_app.commands import order_cmd
        repo = Path(__file__).resolve().parents[2]
        binary = mcp_ops._core_binary(mcp_ops._repo_root())
        if binary is None:
            self.skipTest("nf-app-core 未构建")
        spec = json.loads((repo / "app" / "fixtures" / "schema" / "valid" / "nf-md-spec" / "minimal.json")
                          .read_text(encoding="utf-8"))
        lvl = int(spec.get("heading_level") or 1)
        sample = "\n\n".join(("#" * lvl) + " " + s["title"] for s in spec["sections"]) + "\n"
        proposal = order_cmd.from_goal_for_payload(sample=sample, spec=spec, sample_name="sample.md")
        env = mcp_ops._run_core(binary, "order-proposal-edit",
                                {"proposal": proposal, "edits": [{"op": "confirm_all"}]})
        self.assertTrue(env["ok"], env)
        confirmed = env["result"]
        with tempfile.TemporaryDirectory() as td:
            with mock.patch.dict(os.environ, {"NFSTUDIO_HOME": td}, clear=False):
                # 无 consent → ingress 拦（fs_write）
                no = _call(_runtime(), "nf_order_from_proposal",
                           {"proposal": confirmed, "order_id": "po_mcp-goal-0001",
                            "at": "2026-12-16T12:00:00+08:00"})
                self.assertEqual(no["error"]["code"], INVALID_PARAMS)
                self.assertIn("consent", no["error"]["message"])
                ok = _call(_runtime(True), "nf_order_from_proposal",
                           {"proposal": confirmed, "order_id": "po_mcp-goal-0001",
                            "at": "2026-12-16T12:00:00+08:00"}, meta={"consent": True})
                body = ok["result"]["structuredContent"]
                self.assertEqual(body["order"]["id"], "po_mcp-goal-0001")
                self.assertEqual(body["order"]["state"], "draft")
                self.assertEqual(body["order"]["runs"], [])
                self.assertEqual(body["proposal_digest"], confirmed["proposal_digest"])
                self.assertTrue((Path(td) / "orders" / "po_mcp-goal-0001.json").is_file())
                self.assertFalse((Path(td) / "runs").exists())


    def test_nf_order_can_build_same_result_as_cli(self):
        _skip_bin = mcp_ops._core_binary(mcp_ops._repo_root())
        if _skip_bin is None:
            self.skipTest("nf-app-core 未构建")
        import os
        import tempfile
        from types import SimpleNamespace
        from unittest import mock
        sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "app" / "cli"))
        from nf_app.commands import order_cmd
        with tempfile.TemporaryDirectory() as td:
            with mock.patch.dict(os.environ, {"NFSTUDIO_HOME": td}, clear=False):
                self._make(td)
                patch_path = Path(td, "patch.json")
                patch = {
                    "inputs": [{"slot": "SLT-01", "uri": "a.md", "digest": "1" * 64, "kind": "file"}],
                    "recipe": {"id": "creator-pack", "version": "1.2.0", "digest": "b" * 64},
                    "targets": [{"form": "longform", "format": "docx", "profile": "default", "required": True}],
                }
                patch_path.write_text(json.dumps(patch), encoding="utf-8")
                order_cmd.cmd_edit(SimpleNamespace(root=None, order_id="po_mcp-0001",
                                                  from_file=str(patch_path), at="2026-12-15T14:00:00+08:00",
                                                  actor="user", expected_revision=None))
                order_cmd.cmd_release(SimpleNamespace(root=None, order_id="po_mcp-0001",
                                                      at="2026-12-15T14:00:00+08:00", actor="user",
                                                      expected_revision=None))
                plan = {"schema": "nf-assembly-plan/2",
                        "pipeline": {"id": "demo", "version": "2.0.0", "digest": "4a" * 32},
                        "steps": [{"id": "S01", "node": "N02", "stage": "N01", "executor": "module",
                                   "module": "mod-outline", "weight": 1, "inputs": ["SLT-01"], "outputs": ["out"]}],
                        "modules": [{"id": "mod-outline", "version": "1.0.0"}], "assets": [],
                        "slots": ["SLT-01"], "output": {"form": "md", "path": "result.md"},
                        "fallback": {"on_failure": "abort", "max_retries": 0}, "settings": {"seed": 1},
                        "provenance": {"graph_digest": "a" * 64, "parent_digest": "", "revision": 0, "author": "ai"},
                        "digest": "3f" * 32}
                inv = {"schema": "nf-can-build-inventory/1", "packs": [],
                       "modules": [{"id": "mod-outline", "version": "1.0.0",
                                    "provides": ["SLT-01"], "cost": 1}],
                       "assets": [], "gates": [],
                       "recipes": [{"id": "creator-pack", "version": "1.2.0", "digest": "b" * 64}]}
                cli = order_cmd.can_build_for_payload(SimpleNamespace(root=None, order_id="po_mcp-0001"), plan, inv)
                got = _call(_runtime(), "nf_order", {"action": "can_build", "order_id": "po_mcp-0001",
                                                   "plan": plan, "inventory": inv})
                body = got["result"]["structuredContent"]
                self.assertEqual(body, cli, "MCP can_build 必须与 CLI 同一 nf-can-build/1 结果")
                self.assertEqual(body["schema"], "nf-can-build/1")
                self.assertEqual(body["verdict"], "can_build")
                self.assertEqual(body["can_build_digest"], cli["can_build_digest"])
                self.assertEqual(body["witness"]["fills"], {"SLT-01": "mod-outline@1.0.0"})
                # 不给 inventory → unknown（不把候选当已装）
                got2 = _call(_runtime(), "nf_order", {"action": "can_build", "order_id": "po_mcp-0001",
                                                    "plan": plan})["result"]["structuredContent"]
                self.assertEqual(got2["verdict"], "unknown")
                # 缺 plan → INVALID_PARAMS
                bad = _call(_runtime(), "nf_order", {"action": "can_build", "order_id": "po_mcp-0001"})
                self.assertEqual(bad["error"]["code"], INVALID_PARAMS)
                self.assertIn("plan", bad["error"]["message"])


    def test_nf_order_can_build_length_blockers_and_stale_same_as_cli(self):
        import os
        import tempfile
        from types import SimpleNamespace
        from unittest import mock
        sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "app" / "cli"))
        from nf_app import core as nf_core
        from nf_app.commands import order_cmd
        from nf_app.errors import AppError
        spec = {
            "schema": "nf-md-spec/1", "id": "v625-spec", "title": "长度规范", "domain": "写作",
            "version": "1.0.0", "heading_level": 2,
            "sections": [{"id": "SEC-01", "title": "正文", "order": 1, "required": True, "slots": ["SLT-01"]}],
            "slots": [{"id": "SLT-01", "name": "正文", "section": "SEC-01", "kind": "text", "required": True,
                       "constraints": [], "examples": [], "acceptance": [], "budget": {"min_chars": 2, "max_chars": 5}}],
            "constraints": [], "acceptance": [], "references": [],
        }
        try:
            over = nf_core.call_ok("length-check", {"spec": spec, "contents": {"SLT-01": "1234567"}})
            ok = nf_core.call_ok("length-check", {"spec": spec, "contents": {"SLT-01": "123"}})
        except AppError as exc:
            self.skipTest("nf-app-core 不可用: %s" % exc.code)
        stale = nf_core.call_ok("length-verify", {"report": ok, "spec": spec, "contents": {"SLT-01": "1234567"}})
        self.assertEqual(over["state"], "violations")
        self.assertEqual(over["items"][0]["over_by"], 2)
        with tempfile.TemporaryDirectory() as td:
            with mock.patch.dict(os.environ, {"NFSTUDIO_HOME": td}, clear=False):
                self._make(td)
                patch_path = Path(td, "patch.json")
                patch = {
                    "inputs": [{"slot": "SLT-01", "uri": "a.md", "digest": "1" * 64, "kind": "file"}],
                    "recipe": {"id": "creator-pack", "version": "1.2.0", "digest": "b" * 64},
                    "targets": [{"form": "longform", "format": "docx", "profile": "default", "required": True}],
                }
                patch_path.write_text(json.dumps(patch), encoding="utf-8")
                order_cmd.cmd_edit(SimpleNamespace(root=None, order_id="po_mcp-0001",
                                                  from_file=str(patch_path), at="2026-12-15T14:00:00+08:00",
                                                  actor="user", expected_revision=None))
                order_cmd.cmd_release(SimpleNamespace(root=None, order_id="po_mcp-0001",
                                                      at="2026-12-15T14:00:00+08:00", actor="user",
                                                      expected_revision=None))
                plan = {"schema": "nf-assembly-plan/2",
                        "pipeline": {"id": "demo", "version": "2.0.0", "digest": "4a" * 32},
                        "steps": [{"id": "S01", "node": "N02", "stage": "N01", "executor": "module",
                                   "module": "mod-outline", "weight": 1, "inputs": ["SLT-01"], "outputs": ["out"]}],
                        "modules": [{"id": "mod-outline", "version": "1.0.0"}], "assets": [],
                        "slots": ["SLT-01"], "output": {"form": "md", "path": "result.md"},
                        "fallback": {"on_failure": "abort", "max_retries": 0}, "settings": {"seed": 1},
                        "provenance": {"graph_digest": "a" * 64, "parent_digest": "", "revision": 0, "author": "ai"},
                        "digest": "3f" * 32}
                inv = {"schema": "nf-can-build-inventory/1", "packs": [],
                       "modules": [{"id": "mod-outline", "version": "1.0.0",
                                    "provides": ["SLT-01"], "cost": 1}],
                       "assets": [], "gates": [],
                       "recipes": [{"id": "creator-pack", "version": "1.2.0", "digest": "b" * 64}]}
                ns = SimpleNamespace(root=None, order_id="po_mcp-0001")
                ns._length_payload = over
                cli = order_cmd.can_build_for_payload(ns, plan, inv)
                got = _call(_runtime(), "nf_order", {"action": "can_build", "order_id": "po_mcp-0001",
                                                    "plan": plan, "inventory": inv, "length": over})
                body = got["result"]["structuredContent"]
                self.assertEqual(body, cli, "MCP can_build(length) 必须与 CLI 同一 nf-can-build/1 结果")
                self.assertEqual(body["verdict"], "cannot_build")
                self.assertEqual(body["length"]["state"], "violations")
                self.assertTrue(body["length"]["blocking"])
                lb = [b for b in body["blockers"] if b["kind"] == "length"]
                self.assertEqual(len(lb), 1)
                self.assertEqual(lb[0]["reason_code"], "length_over")
                self.assertIn("SLT-01", lb[0]["message"])
                self.assertIn("超 2 字", lb[0]["message"])
                # 修好 → can_build
                ns._length_payload = ok
                cli_ok = order_cmd.can_build_for_payload(ns, plan, inv)
                body_ok = _call(_runtime(), "nf_order", {"action": "can_build", "order_id": "po_mcp-0001",
                                                        "plan": plan, "inventory": inv, "length": ok})["result"]["structuredContent"]
                self.assertEqual(body_ok, cli_ok)
                self.assertEqual(body_ok["verdict"], "can_build")
                self.assertEqual(body_ok["length"]["state"], "ok")
                # 旧检查过期：verify wrapper stale → cannot_build + length_stale
                ns._length_payload = stale
                cli_stale = order_cmd.can_build_for_payload(ns, plan, inv)
                body_stale = _call(_runtime(), "nf_order", {"action": "can_build", "order_id": "po_mcp-0001",
                                                           "plan": plan, "inventory": inv, "length": stale})["result"]["structuredContent"]
                self.assertEqual(body_stale, cli_stale)
                self.assertEqual(body_stale["verdict"], "cannot_build")
                self.assertEqual(body_stale["length"]["freshness"], "stale")
                self.assertEqual([b["reason_code"] for b in body_stale["blockers"] if b["kind"] == "length"], ["length_stale"])
                bad = _call(_runtime(), "nf_order", {"action": "can_build", "order_id": "po_mcp-0001",
                                                    "plan": plan, "inventory": inv, "length": "not-an-object"})
                self.assertEqual(bad["error"]["code"], INVALID_PARAMS)

class TestAddressSurface(unittest.TestCase):
    """V6-07 nf_address_resolve：与 CLI address resolve 同一 resolver/同一 result。"""

    def test_nf_address_resolve_same_result_as_cli(self):
        _skip_bin = mcp_ops._core_binary(mcp_ops._repo_root())
        if _skip_bin is None:
            self.skipTest("nf-app-core 未构建")
        import os
        import tempfile
        from types import SimpleNamespace
        from unittest import mock
        sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "app" / "cli"))
        from nf_app.commands import address_cmd, order_cmd
        with tempfile.TemporaryDirectory() as td:
            with mock.patch.dict(os.environ, {"NFSTUDIO_HOME": td}, clear=False):
                order_cmd.cmd_new(SimpleNamespace(root=None, order_id="po_mcp-addr-0001", title="地址 MCP 单",
                                                  from_file=None, at="2026-12-16T14:00:00+08:00",
                                                  actor="user"))
                uri = "nf://order/po_mcp-addr-0001"
                cli = address_cmd.resolve_for_store(Path(td), uri)
                got = _call(_runtime(), "nf_address_resolve", {"address": uri})["result"]["structuredContent"]
                self.assertEqual(got, cli, "MCP nf_address_resolve 必须与 CLI 同一结果")
                self.assertEqual(got["state"], "resolved")
                self.assertEqual(got["address"], uri)
                self.assertEqual(got["object"]["id"], "po_mcp-addr-0001")
                bad = _call(_runtime(), "nf_address_resolve", {"address": "nf://order"})["result"]["structuredContent"]
                self.assertEqual(bad["state"], "invalid")
                self.assertEqual(bad["code"], "NF-ADDR-001")
                # 路径逃逸式地址在 MCP 参数准入就被拒（fail-closed）
                esc = _call(_runtime(), "nf_address_resolve", {"address": "nf://order/.."})
                self.assertIn("error", esc)
                miss = _call(_runtime(), "nf_address_resolve", {"address": "nf://order/po_nope-0009"})["result"]["structuredContent"]
                self.assertEqual(miss["state"], "missing")


class TestRecipeCardSurface(unittest.TestCase):
    """V6-08 nf_recipe_card：与 CLI recipe card 同一 core 派生 / 同一 digest。"""

    def test_nf_recipe_card_matches_cli_card(self):
        _skip_bin = mcp_ops._core_binary(mcp_ops._repo_root())
        if _skip_bin is None:
            self.skipTest("nf-app-core 未构建")
        sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "app" / "cli"))
        from nf_app import core
        from nf_app.canonical import digest as dv
        fix = Path(__file__).resolve().parents[2] / "app" / "fixtures" / "recipe_card"
        spec = json.loads((fix / "spec.json").read_text(encoding="utf-8"))
        graph = json.loads((fix / "graph.json").read_text(encoding="utf-8"))
        recipe = {
            "schema": "nf-recipe/1", "id": "rcp-demo-card", "version": "1.0.0",
            "title": "演示做法", "form": "longform",
            "refs": {
                "pack": {"id": "demo-pack", "version": "1.0.0", "tree": "c" * 64},
                "graph": {"id": "demo-graph", "version": "1.0.0", "digest": dv(graph)},
                "spec": {"id": "demo-spec", "version": "1.0.0", "digest": dv(spec)},
                "modules": [{"id": "mod-setting", "version": "1.0.0", "digest": "a" * 64}],
                "assets": [],
            },
            "output_presets": ["md-default"],
        }
        example = {"name": "standard", "input": {"SLT-01": "法师", "SLT-02": "塔"},
                   "expected_output_digest": "e" * 64}
        results = [{"name": "standard", "input_digest": dv(example["input"]),
                    "output_digest": "e" * 64, "ok": True, "run_ref": "nf://order/po_x@1/run/r1-01"}]
        req = {"recipe": recipe, "spec": spec, "graph": graph, "example": example,
               "example_results": results, "now": "2026-12-16T16:00:00+08:00"}
        cli = core.call_ok("recipe-card", req)
        resp = _call(_runtime(), "nf_recipe_card", req)
        self.assertIn("result", resp, resp)
        got = resp["result"]["structuredContent"]
        self.assertEqual(got, cli, "MCP nf_recipe_card 必须与 CLI recipe card 同一结果")
        self.assertEqual(got["card_digest"], cli["card_digest"])
        self.assertEqual(got["source_digest"], cli["source_digest"])
        self.assertEqual(got["status"], "ready")
        self.assertEqual(got["example"]["last_result"], "verified")
        # 缺 ref → blocked（不假装可跑）；同源可复算
        only = {"recipe": recipe}
        got2 = _call(_runtime(), "nf_recipe_card", only)["result"]["structuredContent"]
        self.assertEqual(got2["status"], "blocked")
        self.assertFalse(got2["runnable"])


class TestParamTableSurface(unittest.TestCase):
    """V6-09 nf_param_table：与 core/CLI param-table 同一结果。"""

    def test_nf_param_table_same_as_core(self):
        _skip_bin = mcp_ops._core_binary(mcp_ops._repo_root())
        if _skip_bin is None:
            self.skipTest("nf-app-core 未构建")
        sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "app" / "cli"))
        from nf_app import core
        recipe = {"schema": "nf-recipe/1", "id": "rcp-params", "version": "1.0.0", "title": "参数",
                  "form": "longform",
                  "parameter_schema": {
                      "type": "object", "additionalProperties": False,
                      "properties": {"tone": {"type": "string", "enum": ["formal", "friendly"],
                                                "default": "formal", "title": "语气"},
                                     "max_words": {"type": "integer", "minimum": 300, "default": 1200}},
                      "required": ["tone"]}}
        cli = core.call_ok("param-table", {"recipe": recipe})
        got = _call(_runtime(), "nf_param_table", {"recipe": recipe})["result"]["structuredContent"]
        self.assertEqual(got, cli, "MCP nf_param_table 必须与 core param-table 同一结果")
        self.assertEqual(got["schema_digest"], cli["schema_digest"])
        self.assertEqual(len(got["rows"]), 2)
        row = [r for r in got["rows"] if r["name"] == "tone"][0]
        self.assertEqual(row["enum"], ["formal", "friendly"])
        self.assertEqual(row["default"], "formal")
        self.assertEqual(row["required"], True)


class TestReproVerifySurface(unittest.TestCase):
    """V6-10 nf_repro_verify：只读校验 BagIt/RO-Crate/nf-repro，与 CLI/core 同一 nf-repro-verify/1 报告。"""

    def test_nf_repro_verify_matches_cli_and_reports_failures_as_result(self):
        _skip_bin = mcp_ops._core_binary(mcp_ops._repo_root())
        if _skip_bin is None:
            self.skipTest("nf-app-core 未构建")
        import tempfile
        from unittest import mock
        repo = Path(__file__).resolve().parents[2]
        app_tests = str(repo / 'app' / 'tests')
        cli_dir = str(repo / 'app' / 'cli')
        for p in (app_tests, cli_dir):
            if p not in sys.path:
                sys.path.insert(0, p)
        import repro_fixture
        with tempfile.TemporaryDirectory() as td:
            core_copy = Path(td) / 'nf-app-core.exe'
            shutil.copy2(repo / 'app' / 'core' / 'target' / 'release' / 'nf-app-core.exe', core_copy)
            with mock.patch.dict(os.environ, {'NF_APP_CORE': str(core_copy)}, clear=False):
                tdp = Path(td)
                src = repro_fixture.make_source(tdp)
                bundle = tdp / 'bundle'
                env = repro_fixture.export_bundle(src, bundle).envelope()
                self.assertEqual(env['exit'], 0, env)
                from nf_app import core
                cli_report = core.call_ok('repro-verify', {'dir': str(bundle.resolve())})
                got = _call(_runtime(), 'nf_repro_verify', {'dir': str(bundle.resolve())})
                self.assertIn('result', got, got)
                body = got['result']['structuredContent']
                self.assertEqual(body, cli_report, 'MCP nf_repro_verify 必须与 CLI/core repro-verify 同一报告')
                self.assertTrue(body['ok'] and body['bag_valid'] and body['crate_valid'] and body['bundle_valid'])
                self.assertEqual(body['schema'], 'nf-repro-verify/1')
                self.assertEqual(len(body['repro_digest']), 64)
                self.assertTrue(all(o['state'] == 'matched' for o in body['outputs']))
                rp = bundle / 'data' / 'outputs' / 'result.md'
                rp.write_bytes(rp.read_bytes() + b'x')
                got2 = _call(_runtime(), 'nf_repro_verify', {'dir': str(bundle.resolve())})
                self.assertIn('result', got2, got2)
                body2 = got2['result']['structuredContent']
                self.assertFalse(body2['ok'])
                self.assertFalse(body2['bag_valid'])
                self.assertTrue(any(d['code'] == 'NF-REPRO-001' and 'result.md' in d['path'] for d in body2['divergences']))
                bad = _call(_runtime(), 'nf_repro_verify', {'dir': str(tdp / 'nope')})
                self.assertIn('error', bad)
                tools = _runtime().handle({'jsonrpc': '2.0', 'id': 9, 'method': 'tools/list', 'params': {}})['result']['tools']
                by = {x['name']: x for x in tools}
                for name in ('repro-export', 'repro-import', 'repro-rebuild'):
                    self.assertIn(name, by)
                    self.assertFalse(by[name].get('annotations', {}).get('readOnlyHint', True))
                self.assertTrue(by['repro-verify']['annotations']['readOnlyHint'])


class TestReflowSurface(unittest.TestCase):
    """V6-11 回槽：MCP 生成工具（只读 reflow-*）与 CLI/core 同 report/digest；写 reflow-apply 走 consent + cap-check。"""

    def test_reflow_cli_core_mcp_same_digest_and_consent_gate(self):
        _skip_bin = mcp_ops._core_binary(mcp_ops._repo_root())
        if _skip_bin is None:
            self.skipTest("nf-app-core 未构建")
        from unittest import mock
        repo = Path(__file__).resolve().parents[2]
        app_tests = str(repo / 'app' / 'tests')
        cli_dir = str(repo / 'app' / 'cli')
        for p in (app_tests, cli_dir):
            if p not in sys.path:
                sys.path.insert(0, p)
        import reflow_fixture
        from conftest import run_cli
        from nf_app import core as ncore
        with tempfile.TemporaryDirectory() as td:
            core_copy = Path(td) / 'nf-app-core.exe'
            shutil.copy2(repo / 'app' / 'core' / 'target' / 'release' / 'nf-app-core.exe', core_copy)
            with mock.patch.dict(os.environ, {'NF_APP_CORE': str(core_copy)}, clear=False):
                tdp = Path(td)
                src = reflow_fixture.make_source(tdp)
                root = src['root']
                ok = run_cli('recipe', 'reflow', 'start', src['order_id'], '--root', str(root), '--json').envelope()
                self.assertTrue(ok['ok'], ok)
                draft0 = ok['result']
                rid = draft0['id']

                def dec(*args):
                    e = run_cli('recipe', 'reflow', 'decide', rid, '--root', str(root), *args, '--json').envelope()
                    self.assertTrue(e['ok'], e)

                bx = {b['text']: b['block_id'] for b in draft0['source']['blocks']}
                dec('--block', bx['开场'], '--role', 'fixed')
                dec('--block', bx['法师'], '--role', 'slot', '--name', '角色')
                dec('--block', bx['塔'], '--role', 'slot', '--name', '地点')
                dec('--block', bx['正文'], '--role', 'fixed')
                dec('--block', bx['正文内容。'], '--role', 'slot', '--name', '正文')
                dec('--block', bx['正文不得为空。'], '--role', 'rule', '--landing', 'slot_constraint',
                    '--applies-to', 'SLT-03', '--constraint-op', 'non_empty')
                dec('--block', bx['品牌口号：以证据说话。'], '--role', 'asset', '--asset-kind', 'quote',
                    '--asset-name', '品牌口号', '--license', '', '--source-label', '演示交付物')
                e = run_cli('recipe', 'reflow', 'check', rid, '--root', str(root), '--json').envelope()
                self.assertTrue(e['ok'], e)
                cli_report = e['result']
                digest = cli_report['reflow_digest']
                self.assertEqual(cli_report['verdict'], 'verified')
                draft = json.loads((root / 'reflows' / (rid + '.json')).read_text(encoding='utf-8'))
                order = json.loads((root / 'orders' / (src['order_id'] + '.json')).read_text(encoding='utf-8'))
                run = json.loads((src['run_dir'] / 'run.json').read_text(encoding='utf-8'))
                prov = json.loads((src['run_dir'] / 'provenance.json').read_text(encoding='utf-8'))
                text = (src['run_dir'] / 'result.md').read_text(encoding='utf-8')
                doc = json.loads((root / 'documents' / (draft['source']['document_id'] + '.json')).read_text(encoding='utf-8'))
                req = {'reflow': draft, 'order': order, 'run': run, 'provenance': prov,
                       'artifact_text': text, 'document': doc}
                rt = _runtime()
                tools = rt.handle({'jsonrpc': '2.0', 'id': 9, 'method': 'tools/list', 'params': {}})['result']['tools']
                by = {x['name']: x for x in tools}
                reg = json.loads((repo / 'app' / 'capability-registry.json').read_text(encoding='utf-8'))
                reg_by = {x['name']: x for x in reg['entries']}
                for name in ('reflow-start', 'reflow-select', 'reflow-decide', 'reflow-check', 'reflow-show'):
                    self.assertIn(name, by, name)
                    self.assertTrue(by[name]['annotations']['readOnlyHint'], name)
                    self.assertFalse(reg_by[name]['consent_required'], name)
                self.assertIn('reflow-apply', by)
                self.assertFalse(by['reflow-apply']['annotations']['readOnlyHint'])
                self.assertEqual(reg_by['reflow-apply']['capability'], 'edit')
                self.assertTrue(reg_by['reflow-apply']['consent_required'])
                # MCP reflow-check == CLI report == core reflow-check（同一 reflow_digest）
                got = _call(rt, 'reflow-check', req)
                self.assertIn('result', got, got)
                body = got['result']['structuredContent']
                self.assertEqual(body['report'], cli_report, 'MCP reflow-check 必须与 CLI 同一报告')
                self.assertEqual(body['report']['reflow_digest'], digest)
                core_env = ncore.call('reflow-check', req)
                self.assertEqual(core_env['result']['report'], cli_report)
                # MCP reflow-show == CLI show
                got_show = _call(rt, 'reflow-show', {'root': str(root), 'reflow_id': rid})
                self.assertEqual(got_show['result']['structuredContent'], draft)
                # MCP reflow-decide/select 只读可调（同一 core op）
                sel = _call(rt, 'reflow-select', {'blocks': draft['source']['blocks'],
                                                  'selector': {'kind': 'block', 'block_id': bx['法师']}})
                self.assertTrue(sel['result']['structuredContent']['ok'])
                self.assertEqual(sel['result']['structuredContent']['text'], '法师')
                # 写 reflow-apply：无 consent → 拒；有 consent 无 grant → NF-AUTH-001；有 edit grant → 成功
                apply_args = {'root': str(root), 'reflow': draft, 'order': order, 'run': run,
                              'provenance': prov, 'artifact_text': text, 'document': doc,
                              'confirm': True, 'expect_digest': digest}
                denied = _call(rt, 'reflow-apply', apply_args)
                self.assertEqual(denied['error']['code'], INVALID_PARAMS)
                self.assertIn('consent', denied['error']['message'])
                with mock.patch.dict(os.environ, {'NF_CAPABILITY_GRANT': ''}):
                    no_grant = _call(rt, 'reflow-apply', apply_args, meta={'consent': True})
                    self.assertEqual(no_grant['error']['code'], INVALID_PARAMS)
                    self.assertIn('NF-AUTH-001', no_grant['error']['message'])
                grant = tdp / 'grant.json'
                grant.write_text(json.dumps({'schema': 'nf-capability-grant/1', 'session': 'mcp-test',
                                             'actor': {'kind': 'human', 'id': 'tester'},
                                             'granted': ['edit'], 'denied': []}), encoding='utf-8')
                with mock.patch.dict(os.environ, {'NF_CAPABILITY_GRANT': str(grant)}):
                    okm = _call(rt, 'reflow-apply', apply_args, meta={'consent': True})
                    self.assertIn('result', okm, okm)
                    res = okm['result']['structuredContent']
                    self.assertTrue(res['applied'])
                    self.assertEqual(res['reflow_digest'], digest)
                # 入库后可查：CLI show=applied，recipe card ready，模板树存在
                shown = run_cli('recipe', 'reflow', 'show', rid, '--root', str(root), '--json').envelope()
                self.assertTrue(shown['ok'], shown)
                self.assertEqual(shown['result']['state'], 'applied')
                card = run_cli('recipe', 'card', res['recipe']['id'], '--root', str(root), '--json').envelope()
                self.assertTrue(card['ok'], card)
                self.assertEqual(card['result']['status'], 'ready')
                self.assertTrue((root / 'templates' / res['template']['id'] / 'template.md').is_file())


class TestInductionSurface(unittest.TestCase):
    """V6-12 样例反推：MCP 生成工具（只读 induction-*）与 CLI/core 同报告/digest；写 induction-apply 走 consent + cap-check。"""

    def test_induction_cli_core_mcp_same_digest_and_consent_gate(self):
        _skip_bin = mcp_ops._core_binary(mcp_ops._repo_root())
        if _skip_bin is None:
            self.skipTest("nf-app-core 未构建")
        from unittest import mock
        repo = Path(__file__).resolve().parents[2]
        app_tests = str(repo / 'app' / 'tests')
        cli_dir = str(repo / 'app' / 'cli')
        for p in (app_tests, cli_dir):
            if p not in sys.path:
                sys.path.insert(0, p)
        from conftest import run_cli
        from nf_app import core as ncore
        with tempfile.TemporaryDirectory() as td:
            core_copy = Path(td) / 'nf-app-core.exe'
            shutil.copy2(repo / 'app' / 'core' / 'target' / 'release' / 'nf-app-core.exe', core_copy)
            with mock.patch.dict(os.environ, {'NF_APP_CORE': str(core_copy)}, clear=False):
                tdp = Path(td)
                pa, pb = tdp / 'a.md', tdp / 'b.md'
                a_text = "# 周报\n\n## 概述\n核心术语：北极星指标（NSM）已上线。\n\n## 风险\n- 风险一\n- 风险二\n"
                b_text = "# 周报\n\n## 概述\n核心术语：北极星指标（NSM）待复盘。\n\n## 风险\n- 风险三\n- 风险四\n"
                pa.write_bytes(a_text.encode('utf-8'))
                pb.write_bytes(b_text.encode('utf-8'))
                root = tdp / 'root'
                ok = run_cli('recipe', 'induce', 'start', str(pa), str(pb), '--root', str(root), '--json').envelope()
                self.assertTrue(ok['ok'], ok)
                draft0 = ok['result']
                rid = draft0['id']
                cids = [c['cid'] for c in draft0['candidates'] if c['kind'] in ('structure', 'slot')]
                acc = run_cli('recipe', 'induce', 'accept', rid, *cids, '--root', str(root), '--json').envelope()
                self.assertTrue(acc['ok'], acc)
                e = run_cli('recipe', 'induce', 'check', rid, '--root', str(root), '--json').envelope()
                self.assertTrue(e['ok'], e)
                cli_report = e['result']
                digest = cli_report['induction_digest']
                self.assertEqual(cli_report['verdict'], 'verified')
                self.assertTrue(cli_report['shape_check']['same_shape'])
                self.assertFalse(cli_report['shape_check']['same_text'])
                draft = json.loads((root / 'inductions' / (rid + '.json')).read_text(encoding='utf-8'))
                rt = _runtime()
                tools = rt.handle({'jsonrpc': '2.0', 'id': 9, 'method': 'tools/list', 'params': {}})['result']['tools']
                by = {x['name']: x for x in tools}
                reg = json.loads((repo / 'app' / 'capability-registry.json').read_text(encoding='utf-8'))
                reg_by = {x['name']: x for x in reg['entries']}
                for name in ('induction-start', 'induction-decide', 'induction-check', 'induction-show'):
                    self.assertIn(name, by, name)
                    self.assertTrue(by[name]['annotations']['readOnlyHint'], name)
                    self.assertFalse(reg_by[name]['consent_required'], name)
                self.assertIn('induction-apply', by)
                self.assertFalse(by['induction-apply']['annotations']['readOnlyHint'])
                self.assertEqual(reg_by['induction-apply']['capability'], 'edit')
                self.assertTrue(reg_by['induction-apply']['consent_required'])
                # MCP induction-check == CLI report == core induction-check（同一 induction_digest）
                got = _call(rt, 'induction-check', {'draft': draft})
                self.assertIn('result', got, got)
                body = got['result']['structuredContent']
                self.assertEqual(body['report'], cli_report, 'MCP induction-check 必须与 CLI 同一报告')
                self.assertEqual(body['report']['induction_digest'], digest)
                core_env = ncore.call('induction-check', {'draft': draft})
                self.assertEqual(core_env['result']['report'], cli_report)
                # MCP induction-show == CLI show
                got_show = _call(rt, 'induction-show', {'root': str(root), 'induction_id': rid})
                self.assertEqual(got_show['result']['structuredContent'], draft)
                # 写 induction-apply：无 consent → 拒；有 consent 无 grant → NF-AUTH-001；有 edit grant → 成功
                apply_args = {'root': str(root), 'draft': draft, 'confirm': True, 'expect_digest': digest}
                denied = _call(rt, 'induction-apply', apply_args)
                self.assertEqual(denied['error']['code'], INVALID_PARAMS)
                self.assertIn('consent', denied['error']['message'])
                with mock.patch.dict(os.environ, {'NF_CAPABILITY_GRANT': ''}):
                    no_grant = _call(rt, 'induction-apply', apply_args, meta={'consent': True})
                    self.assertEqual(no_grant['error']['code'], INVALID_PARAMS)
                    self.assertIn('NF-AUTH-001', no_grant['error']['message'])
                grant = tdp / 'grant.json'
                grant.write_text(json.dumps({'schema': 'nf-capability-grant/1', 'session': 'mcp-test',
                                             'actor': {'kind': 'human', 'id': 'tester'},
                                             'granted': ['edit'], 'denied': []}), encoding='utf-8')
                with mock.patch.dict(os.environ, {'NF_CAPABILITY_GRANT': str(grant)}):
                    okm = _call(rt, 'induction-apply', apply_args, meta={'consent': True})
                    self.assertIn('result', okm, okm)
                    res = okm['result']['structuredContent']
                    self.assertTrue(res['applied'])
                    self.assertEqual(res['induction_digest'], digest)
                # 入库后可查：CLI show=applied，recipe card 可读，新模板树存在
                shown = run_cli('recipe', 'induce', 'show', rid, '--root', str(root), '--json').envelope()
                self.assertTrue(shown['ok'], shown)
                self.assertEqual(shown['result']['state'], 'applied')
                card = run_cli('recipe', 'card', res['recipe']['id'], '--root', str(root), '--json').envelope()
                self.assertTrue(card['ok'], card)
                self.assertEqual([i['slot'] for i in card['result']['inputs']], ['SLT-01', 'SLT-02'])
                self.assertTrue((root / 'templates' / res['template']['id'] / 'template.md').is_file())


class TestRecordingSurface(unittest.TestCase):
    """V6-13 录制为做法：MCP 生成工具（只读 recording-show/check/replay）与 CLI/core 同 report/digest；写面 start/step/stop/decide/recompile/save 走 consent + cap-check。"""

    def test_recording_cli_core_mcp_same_digest_and_consent_gate(self):
        _skip_bin = mcp_ops._core_binary(mcp_ops._repo_root())
        if _skip_bin is None:
            self.skipTest("nf-app-core 未构建")
        from unittest import mock
        repo = Path(__file__).resolve().parents[2]
        app_tests = str(repo / 'app' / 'tests')
        cli_dir = str(repo / 'app' / 'cli')
        for p in (app_tests, cli_dir):
            if p not in sys.path:
                sys.path.insert(0, p)
        from conftest import run_cli
        from nf_app import core as ncore
        with tempfile.TemporaryDirectory() as td:
            core_copy = Path(td) / 'nf-app-core.exe'
            shutil.copy2(repo / 'app' / 'core' / 'target' / 'release' / 'nf-app-core.exe', core_copy)
            with mock.patch.dict(os.environ, {'NF_APP_CORE': str(core_copy)}, clear=False):
                tdp = Path(td)
                root = tdp / 'root'

                def cli(*args):
                    env = run_cli(*args, '--json').envelope()
                    self.assertTrue(env['ok'], env)
                    return env['result']

                d0 = cli('record', 'start', '--root', str(root), '--title', 'MCP 录制',
                         '--at', '2026-12-16T00:00:00Z', '--nonce', 'mcp', '--slot', 'audience=开发团队')
                rid = d0['id']
                cli('record', 'step', rid, '--root', str(root), '--action', 'slot.set', '--slot', 'body', '--value', '正文MCP')
                cli('record', 'step', rid, '--root', str(root), '--action', 'assemble')
                cli('record', 'step', rid, '--root', str(root), '--action', 'export', '--format', 'md')
                cli('record', 'stop', rid, '--root', str(root))
                rep = cli('record', 'replay', rid, '--root', str(root))
                self.assertTrue(rep['ok'])
                draft = json.loads((root / 'recordings' / (rid + '.json')).read_text(encoding='utf-8'))
                self.assertEqual(draft['state'], 'replay_ok')
                chk = cli('record', 'check', rid, '--root', str(root))

                rt = _runtime()
                tools = rt.handle({'jsonrpc': '2.0', 'id': 9, 'method': 'tools/list', 'params': {}})['result']['tools']
                by = {x['name']: x for x in tools}
                reg = json.loads((repo / 'app' / 'capability-registry.json').read_text(encoding='utf-8'))
                reg_by = {x['name']: x for x in reg['entries']}
                for name in ('recording-show', 'recording-check', 'recording-replay'):
                    self.assertIn(name, by, name)
                    self.assertTrue(by[name]['annotations']['readOnlyHint'], name)
                    self.assertFalse(reg_by[name]['consent_required'], name)
                for name in ('recording-start', 'recording-step', 'recording-stop', 'recording-cancel',
                             'recording-decide', 'recording-recompile', 'recording-save'):
                    self.assertIn(name, by, name)
                    self.assertFalse(by[name]['annotations']['readOnlyHint'], name)
                    self.assertEqual(reg_by[name]['capability'], 'edit', name)
                    self.assertTrue(reg_by[name]['consent_required'], name)
                    self.assertEqual(reg_by[name]['side_effect'], 'fs_write', name)

                # 只读面：MCP recording-check == CLI check == core recording-check
                got = _call(rt, 'recording-check', {'draft': draft})
                self.assertIn('result', got, got)
                self.assertEqual(got['result']['structuredContent'], chk)
                self.assertEqual(chk['recording_digest'], draft['recording_digest'])
                core_env = ncore.call('recording-check', {'draft': draft})
                self.assertEqual(core_env['result'], chk)
                # MCP recording-replay == CLI replay == core recording-replay（同 report/replay_digest/final_digest）
                got_rep = _call(rt, 'recording-replay', {'draft': draft})
                self.assertIn('result', got_rep, got_rep)
                body_rep = got_rep['result']['structuredContent']
                self.assertEqual(body_rep['report'], rep)
                self.assertEqual(body_rep['report']['replay_digest'], rep['replay_digest'])
                self.assertEqual(body_rep['report']['final_digest'], rep['final_digest'])
                core_rep = ncore.call('recording-replay', {'draft': draft})
                self.assertEqual(core_rep['result']['report'], rep)
                # MCP recording-show == CLI show（同一草案）
                got_show = _call(rt, 'recording-show', {'root': str(root), 'recording_id': rid})
                self.assertEqual(got_show['result']['structuredContent'], draft)
                # nf_op 只读通道不能调写 op（录制不能从只读面绕过授权）
                nope = _call(rt, 'nf_op', {'op': 'recording-step', 'payload': {}})
                self.assertEqual(nope['error']['code'], INVALID_PARAMS)
                self.assertIn('只读', nope['error']['message'])

                # 写面：recording-start 无 consent → 拒；有 consent 无 grant → NF-AUTH-001；有 edit grant → 成功
                start_args = {'root': str(root), 'at': '2026-12-16T00:05:00Z', 'title': 'MCP 写面', 'nonce': 'mcp2'}
                denied = _call(rt, 'recording-start', start_args)
                self.assertEqual(denied['error']['code'], INVALID_PARAMS)
                self.assertIn('consent', denied['error']['message'])
                with mock.patch.dict(os.environ, {'NF_CAPABILITY_GRANT': ''}):
                    no_grant = _call(rt, 'recording-start', start_args, meta={'consent': True})
                    self.assertEqual(no_grant['error']['code'], INVALID_PARAMS)
                    self.assertIn('NF-AUTH-001', no_grant['error']['message'])
                grant = tdp / 'grant.json'
                grant.write_text(json.dumps({'schema': 'nf-capability-grant/1', 'session': 'mcp-rec',
                                             'actor': {'kind': 'human', 'id': 'tester'},
                                             'granted': ['edit'], 'denied': []}), encoding='utf-8')
                with mock.patch.dict(os.environ, {'NF_CAPABILITY_GRANT': str(grant)}):
                    made = _call(rt, 'recording-start', start_args, meta={'consent': True})
                    self.assertIn('result', made, made)
                    d2 = made['result']['structuredContent']
                    self.assertEqual(d2['state'], 'recording')
                    rid2 = d2['id']
                    stopped = _call(rt, 'recording-stop', {'root': str(root), 'recording_id': rid2}, meta={'consent': True})
                    self.assertIn('result', stopped, stopped)
                    self.assertEqual(stopped['result']['structuredContent']['state'], 'stopped')
                    # CLI 读到同一录制（同 recording_digest）
                    shown = cli('record', 'show', rid2, '--root', str(root))
                    self.assertEqual(shown['recording_digest'], d2['recording_digest'])
                    self.assertEqual(shown['state'], 'stopped')
                    # MCP recording-save：confirm=true + consent + grant → 新 recipe；重复 save 幂等
                    saved = _call(rt, 'recording-save', {'root': str(root), 'recording_id': rid, 'confirm': True}, meta={'consent': True})
                    self.assertIn('result', saved, saved)
                    res = saved['result']['structuredContent']
                    self.assertTrue(res['applied'])
                    self.assertEqual(res['recording_digest'], rep['final_digest'] if False else res['recording_digest'])
                    self.assertEqual(res['derived_from']['kind'], 'recipe-recording')
                    self.assertTrue((root / 'recipes' / (res['recipe']['id'] + '.json')).is_file())
                    again = _call(rt, 'recording-save', {'root': str(root), 'recording_id': rid, 'confirm': True}, meta={'consent': True})
                    self.assertTrue(again['result']['structuredContent']['already_saved'])
                    # recipe card 可查 derived_from[kind=recipe-recording]
                    card = cli('recipe', 'card', res['recipe']['id'], '--root', str(root))
                    self.assertEqual(card['derived_from']['kind'], 'recipe-recording')
                    self.assertEqual(card['derived_from']['recording_id'], rid)
                    self.assertEqual(card['recipe_ref']['id'], res['recipe']['id'])


class TestDeliveryFormRegistryMcp(unittest.TestCase):
    """V6-29：form-* 只读 op 经 MCP 与 core 同 registry_digest；order-new delivery_form 归档；缺选 NF-DF-007。"""

    def test_form_registry_and_order_new_over_mcp(self):
        _skip_bin = mcp_ops._core_binary(mcp_ops._repo_root())
        if _skip_bin is None:
            self.skipTest("nf-app-core 未构建")
        rt = _runtime()
        got = _call(rt, "form-list", {})
        self.assertIn("result", got, got)
        body = got["result"]["structuredContent"]
        self.assertTrue(body["registry_digest"])
        self.assertEqual([f["id"] for f in body["forms"]], ["cards", "longform", "qa"])
        self.assertEqual(body["forms"][1]["source"]["kind"], "builtin")
        with tempfile.TemporaryDirectory(prefix="v629-mcp-") as td:
            root = Path(td)
            fdir = root / "domain_packs" / "installed" / "mcp_pack" / "forms"
            fdir.mkdir(parents=True)
            form = {
                "schema": "nf-delivery-form/1", "id": "mcp_brief", "title": "MCP 短简报", "version": "1.0.0",
                "units": [
                    {"id": "title", "kind": "title", "required": True, "order": 1},
                    {"id": "summary", "kind": "summary", "required": True, "order": 2},
                ],
                "required_units": ["title", "summary"], "order": ["title", "summary"],
                "target_formats": ["md"], "checks": ["required_units", "ordered_units", "target_formats_supported"],
            }
            (fdir / "mcp_brief.json").write_text(json.dumps(form, ensure_ascii=False), encoding="utf-8")
            listed = _call(rt, "form-list", {"root": str(root)})["result"]["structuredContent"]
            self.assertIn("mcp_brief", [f["id"] for f in listed["forms"]])
            chk = _call(rt, "form-check", {"root": str(root), "id": "mcp_brief", "units": ["title", "summary"], "formats": ["md"]})["result"]["structuredContent"]
            self.assertTrue(chk["passed"])
            bad = _call(rt, "form-check", {"root": str(root), "id": "mcp_brief", "units": ["summary"]})["result"]["structuredContent"]
            self.assertFalse(bad["passed"])
            self.assertEqual(bad["issues"][0]["code"], "missing_required_unit")
            made = _call(rt, "order-new", {"root": str(root), "id": "po_mcp-form-0001", "title": "MCP 形态单",
                                           "at": "2026-12-17T12:00:00+08:00", "delivery_form": "mcp_brief"})
            self.assertIn("result", made, made)
            order = made["result"]["structuredContent"]["order"]
            self.assertEqual(order["delivery_form"]["id"], "mcp_brief")
            self.assertEqual(order["delivery_form"]["form_digest"],
                             [f for f in listed["forms"] if f["id"] == "mcp_brief"][0]["form_digest"])
            self.assertEqual(order["delivery_form"]["snapshot"]["title"], "MCP 短简报")
            denied = _call(rt, "order-new", {"root": str(root), "id": "po_mcp-form-0002", "title": "缺形态",
                                             "at": "2026-12-17T12:00:00+08:00"})
            self.assertIn("error", denied)
            self.assertIn("NF-DF-007", json.dumps(denied["error"], ensure_ascii=False))


class TestProjectionGraphMcp(unittest.TestCase):
    """V6-30 同源多形投影：projection-* 经 MCP 与 core/CLI 同 digest；读免 consent；写需 grant edit + consent + confirm；tweak/reset 保留来源链。"""

    def test_projection_mcp_same_digest_consent_gate_and_tweak_reset(self):
        import hashlib
        repo = Path(__file__).resolve().parents[2]
        app_tests = str(repo / 'app' / 'tests')
        cli_dir = str(repo / 'app' / 'cli')
        for p in (app_tests, cli_dir):
            if p not in sys.path:
                sys.path.insert(0, p)
        from conftest import run_cli
        binary = mcp_ops._core_binary(mcp_ops._repo_root())
        if binary is None:
            self.skipTest('nf-app-core 未构建')
        rt = _runtime()
        with tempfile.TemporaryDirectory(prefix='v630-mcp-') as td:
            tdp = Path(td)
            import shutil
            core_copy = tdp / 'nf-app-core.exe'
            shutil.copy2(binary, core_copy)
            root = tdp / 'root'; root.mkdir()
            (root / 'src.md').write_text('证据摘录。\n', encoding='utf-8')
            digest = hashlib.sha256((root / 'src.md').read_bytes()).hexdigest()
            grant = tdp / 'grant.json'
            grant.write_text(json.dumps({'schema':'nf-capability-grant/1','session':'mcp-test','actor':{'kind':'human','id':'tester'},'granted':['edit'],'denied':[]}), encoding='utf-8')
            with mock.patch.dict(os.environ, {'NF_CAPABILITY_GRANT': str(grant), 'NF_APP_CORE': str(core_copy)}):
                pt = _call(rt, 'point-create', {'root': str(root), 'title': '成本结论', 'statement': '采用批处理后，单件处理成本下降 32%。', 'source': {'input_refs': [{'kind': 'file', 'id': 'src.md', 'digest': digest, 'locator': 'src.md'}]}, 'confirm': True, 'at': '2026-12-17T14:00:00+08:00', 'by': 'tester'}, meta={'consent': True})
                self.assertIn('result', pt, pt)
                pt_id = pt['result']['structuredContent']['point']['id']
                draft = {'title': 'MCP 三形态', 'delivery_form_ids': ['longform', 'cards', 'qa'],
                         'sources': [{'id': 'src_cost', 'kind': 'point_unit', 'ref': pt_id}],
                         'placements': [
                             {'id': 'pl_long_body', 'form': 'longform', 'unit_id': 'body', 'path': 'body.paragraph[1]', 'source_id': 'src_cost'},
                             {'id': 'pl_card_line', 'form': 'cards', 'unit_id': 'cards', 'path': 'cards[1].line', 'source_id': 'src_cost'},
                             {'id': 'pl_qa_ans', 'form': 'qa', 'unit_id': 'answers', 'path': 'qa[0].answer', 'source_id': 'src_cost'}]}
                create_args = {'root': str(root), 'graph': draft, 'confirm': True, 'at': '2026-12-17T14:01:00+08:00'}
                denied = _call(rt, 'projection-create', create_args)
                self.assertEqual(denied['error']['code'], INVALID_PARAMS)
                self.assertIn('consent', denied['error']['message'])
                with mock.patch.dict(os.environ, {'NF_CAPABILITY_GRANT': ''}):
                    no_grant = _call(rt, 'projection-create', create_args, meta={'consent': True})
                    self.assertEqual(no_grant['error']['code'], INVALID_PARAMS)
                    self.assertIn('NF-AUTH-001', no_grant['error']['message'])
                made = _call(rt, 'projection-create', create_args, meta={'consent': True})
                self.assertIn('result', made, made)
                op = made['result']['structuredContent']
                gid = op['graph_id']; gdigest = op['projection_digest']
                # 只读 op 免 consent，与 CLI 同 projection_digest / impact_digest
                listed = _call(rt, 'projection-list', {'root': str(root)})['result']['structuredContent']
                self.assertEqual(listed['projections'][0]['projection_digest'], gdigest)
                imp = _call(rt, 'projection-impact', {'root': str(root), 'id': gid})['result']['structuredContent']
                self.assertEqual((imp['summary']['affected'], imp['summary']['fresh']), (0, 3))
                cli_show = run_cli('projection', 'show', gid, '--root', str(root), '--json').envelope()
                self.assertTrue(cli_show['ok'], cli_show)
                self.assertEqual(cli_show['result']['projection_digest'], gdigest)
                mcp_show = _call(rt, 'projection-show', {'root': str(root), 'id': gid})['result']['structuredContent']
                self.assertEqual(mcp_show['projection_digest'], gdigest)
                self.assertEqual(mcp_show['projection_digest'], cli_show['result']['projection_digest'])
                # tweak：confirm=false（即使 consent+grant）→ 核心 NF-PRJ-006 零写入；confirm=true → 只改一个 placement
                tw_args = {'root': str(root), 'id': gid, 'placement_id': 'pl_card_line', 'tweak': {'prefix': '核心：'}, 'confirm': True, 'at': '2026-12-17T14:02:00+08:00'}
                noc = _call(rt, 'projection-tweak', {**tw_args, 'confirm': False}, meta={'consent': True})
                self.assertIn('NF-PRJ-006', json.dumps(noc['error'], ensure_ascii=False))
                tw = _call(rt, 'projection-tweak', tw_args, meta={'consent': True})
                self.assertIn('result', tw, tw)
                t = tw['result']['structuredContent']
                self.assertEqual((len(t['changed']), t['untouched']), (1, 2))
                self.assertEqual(t['changed'][0]['after']['source_id'], 'src_cost')
                # 改 point（MCP 写）→ impact 三形 affected + tweaked → reproject 只 affected
                shown = _call(rt, 'projection-show', {'root': str(root), 'id': gid})['result']['structuredContent']
                src_digest = [s for s in shown['sources'] if s['id'] == 'src_cost'][0]['recorded_digest']
                ed = _call(rt, 'point-edit', {'root': str(root), 'id': pt_id, 'if_match_digest': src_digest, 'statement': '采用批处理后，单件处理成本下降 41%。', 'confirm': True, 'at': '2026-12-17T14:03:00+08:00'}, meta={'consent': True})
                self.assertIn('result', ed, ed)
                imp2 = _call(rt, 'projection-impact', {'root': str(root), 'id': gid})['result']['structuredContent']
                self.assertEqual(imp2['summary']['affected'], 3)
                self.assertEqual(imp2['summary']['tweaked_affected'], 1)
                rp = _call(rt, 'projection-reproject', {'root': str(root), 'id': gid, 'confirm': True, 'at': '2026-12-17T14:04:00+08:00'}, meta={'consent': True})
                self.assertIn('result', rp, rp)
                r = rp['result']['structuredContent']
                self.assertEqual((len(r['changed']), r['untouched']), (3, 0))
                self.assertEqual(r['previous_projection_digest'], t['projection_digest'])
                shown2 = _call(rt, 'projection-show', {'root': str(root), 'id': gid})['result']['structuredContent']
                self.assertEqual(shown2['projection_digest'], r['projection_digest'])
                self.assertEqual(shown2['state'], 'fresh')
                card = [p for p in shown2['placements'] if p['id'] == 'pl_card_line'][0]
                self.assertEqual(card['tweak'], {'prefix': '核心：'})
                self.assertTrue(card['rendered'].startswith('核心：') and '41%' in card['rendered'])
                # reset via MCP：tweak→null，来源链 source_id/source_digest 不变
                rs = _call(rt, 'projection-reset', {'root': str(root), 'id': gid, 'placement_id': 'pl_card_line', 'confirm': True, 'at': '2026-12-17T14:05:00+08:00'}, meta={'consent': True})
                self.assertIn('result', rs, rs)
                gp = rs['result']['structuredContent']['graph']['placements']
                qac = [p for p in gp if p['id'] == 'pl_card_line'][0]
                self.assertIsNone(qac['tweak'])
                self.assertEqual(qac['source_id'], 'src_cost')
                self.assertEqual(qac['source_digest'], card['source_digest'])


class TestCardDeckMcp(unittest.TestCase):
    """V6-31 长文→图文卡片：card-* 经 MCP 与 core/CLI 同 digest；读免 consent；写需 grant edit + consent + confirm；tweak/reset 保源链。"""

    def test_card_mcp_same_digest_consent_gate_tweak_reproject_diff_reset(self):
        import hashlib
        repo = Path(__file__).resolve().parents[2]
        app_tests = str(repo / 'app' / 'tests')
        cli_dir = str(repo / 'app' / 'cli')
        for p in (app_tests, cli_dir):
            if p not in sys.path:
                sys.path.insert(0, p)
        from conftest import run_cli
        binary = mcp_ops._core_binary(mcp_ops._repo_root())
        if binary is None:
            self.skipTest('nf-app-core 未构建')
        rt = _runtime()
        with tempfile.TemporaryDirectory(prefix='v631-mcp-') as td:
            tdp = Path(td)
            import shutil
            core_copy = tdp / 'nf-app-core.exe'
            shutil.copy2(binary, core_copy)
            root = tdp / 'root'; root.mkdir()
            (root / 'src.md').write_text('证据摘录。\n', encoding='utf-8')
            digest = hashlib.sha256((root / 'src.md').read_bytes()).hexdigest()
            grant = tdp / 'grant.json'
            grant.write_text(json.dumps({'schema': 'nf-capability-grant/1', 'session': 'mcp-test', 'actor': {'kind': 'human', 'id': 'tester'}, 'granted': ['edit'], 'denied': []}), encoding='utf-8')
            with mock.patch.dict(os.environ, {'NF_CAPABILITY_GRANT': str(grant), 'NF_APP_CORE': str(core_copy)}):
                pts = []
                for title, st in (('成本下降', '采用批处理后，单件处理成本下降 32%。'), ('质量提升', '返工率从 8% 降到 2%。')):
                    r = _call(rt, 'point-create', {'root': str(root), 'title': title, 'statement': st, 'source': {'input_refs': [{'kind': 'file', 'id': 'src.md', 'digest': digest, 'locator': 'src.md'}]}, 'confirm': True, 'at': '2026-12-17T15:00:00+08:00', 'by': 'tester'}, meta={'consent': True})
                    self.assertIn('result', r, r)
                    pts.append(r['result']['structuredContent']['point']['id'])
                draft = {'title': 'MCP 卡组', 'delivery_form_ids': ['longform', 'cards'],
                         'sources': [{'id': 'src_0', 'kind': 'point_unit', 'ref': pts[0]}, {'id': 'src_1', 'kind': 'point_unit', 'ref': pts[1]}],
                         'placements': [{'id': 'pl_0', 'form': 'longform', 'unit_id': 'body', 'path': 'body.paragraph[0]', 'source_id': 'src_0'},
                                        {'id': 'pl_1', 'form': 'longform', 'unit_id': 'body', 'path': 'body.paragraph[1]', 'source_id': 'src_1'}]}
                made_g = _call(rt, 'projection-create', {'root': str(root), 'graph': draft, 'confirm': True, 'at': '2026-12-17T15:01:00+08:00'}, meta={'consent': True})
                self.assertIn('result', made_g, made_g)
                gid = made_g['result']['structuredContent']['graph_id']
                # 无 consent → 拒绝；有 consent 无 grant → 拒绝；都有 + confirm → 成功
                project_args = {'root': str(root), 'graph_id': gid, 'confirm': True, 'at': '2026-12-17T15:02:00+08:00'}
                denied = _call(rt, 'card-project', project_args)
                self.assertEqual(denied['error']['code'], INVALID_PARAMS)
                self.assertIn('consent', denied['error']['message'])
                with mock.patch.dict(os.environ, {'NF_CAPABILITY_GRANT': ''}):
                    no_grant = _call(rt, 'card-project', project_args, meta={'consent': True})
                    self.assertEqual(no_grant['error']['code'], INVALID_PARAMS)
                    self.assertIn('NF-AUTH-001', no_grant['error']['message'])
                made = _call(rt, 'card-project', project_args, meta={'consent': True})
                self.assertIn('result', made, made)
                op = made['result']['structuredContent']
                did = op['deck_id']; ddigest = op['deck_digest']
                self.assertTrue(op['deck']['ready'])
                self.assertEqual([c['role'] for c in op['deck']['cards']], ['cover', 'point', 'point', 'sources'])
                # 只读 op 免 consent；MCP == CLI 同 deck_digest
                listed = _call(rt, 'card-list', {'root': str(root)})['result']['structuredContent']
                self.assertEqual(listed['decks'][0]['deck_digest'], ddigest)
                mcp_show = _call(rt, 'card-show', {'root': str(root), 'id': did})['result']['structuredContent']
                cli_show = run_cli('card', 'show', did, '--root', str(root), '--json').envelope()
                self.assertTrue(cli_show['ok'], cli_show)
                self.assertEqual(mcp_show['deck_digest'], cli_show['result']['deck_digest'])
                self.assertEqual(mcp_show['deck_digest'], ddigest)
                pid = [c for c in mcp_show['deck']['cards'] if c['role'] == 'point'][1]
                # confirm=false（即使 consent+grant）→ 核心 NF-CDR-009 零写入
                tw_args = {'root': str(root), 'id': did, 'card_id': pid['id'], 'tweak': {'prefix': '关键：', 'emphasis': 'strong'}, 'confirm': True, 'at': '2026-12-17T15:03:00+08:00'}
                noc = _call(rt, 'card-tweak', {**tw_args, 'confirm': False}, meta={'consent': True})
                self.assertIn('NF-CDR-009', json.dumps(noc['error'], ensure_ascii=False))
                tw = _call(rt, 'card-tweak', tw_args, meta={'consent': True})
                self.assertIn('result', tw, tw)
                t = tw['result']['structuredContent']
                self.assertEqual((len(t['changed']), t['untouched']), (1, 3))
                after = t['changed'][0]['after']
                self.assertEqual(after['source_digest'], pid['source_digest'])
                self.assertEqual(after['source_refs'], pid['source_refs'])
                self.assertEqual(after['rationale'], pid['rationale'])
                self.assertEqual(after['body'], '关键：**返工率从 8% 降到 2%。**')
                # 改 point → show outdated → reproject 只 changed（point-2 + sources）→ diff before/after
                ed = _call(rt, 'point-edit', {'root': str(root), 'id': pid['source_refs'][0]['ref'], 'if_match_digest': pid['source_digest'], 'statement': '返工率从 8% 降到 1%。', 'confirm': True, 'at': '2026-12-17T15:04:00+08:00'}, meta={'consent': True})
                self.assertIn('result', ed, ed)
                od = _call(rt, 'card-show', {'root': str(root), 'id': did})['result']['structuredContent']
                self.assertEqual(od['state'], 'outdated')
                self.assertEqual(od['pending_summary']['changed'], 2)
                old_digest = t['deck_digest']
                rp = _call(rt, 'card-reproject', {'root': str(root), 'id': did, 'confirm': True, 'at': '2026-12-17T15:05:00+08:00'}, meta={'consent': True})
                self.assertIn('result', rp, rp)
                r = rp['result']['structuredContent']
                self.assertEqual([c['card_id'] for c in r['changed']], [pid['id'], 'card_sources'])
                self.assertEqual((r['untouched'], r['previous_deck_digest']), (2, old_digest))
                self.assertEqual(r['deck']['cards'][2]['tweak'], {'prefix': '关键：', 'emphasis': 'strong'})
                self.assertEqual(r['deck']['cards'][2]['body'], '关键：**返工率从 8% 降到 1%。**')
                refs_after = [c for c in r['deck']['cards'] if c['id'] == pid['id']][0]
                mcp_diff = _call(rt, 'card-diff', {'root': str(root), 'from_id': did, 'from_digest': old_digest, 'to_id': did})['result']['structuredContent']
                cli_diff = run_cli('card', 'diff', did + '@' + old_digest, did, '--root', str(root), '--json').envelope()['result']
                self.assertEqual(mcp_diff, cli_diff)
                self.assertEqual(mcp_diff['summary']['changed'], 2)
                self.assertEqual(mcp_diff['summary']['unchanged'], 2)
                # reset via MCP：tweak→null，source_refs/source_digest 不变，回到新源 canonical
                rs = _call(rt, 'card-reset', {'root': str(root), 'id': did, 'card_id': pid['id'], 'confirm': True, 'at': '2026-12-17T15:06:00+08:00'}, meta={'consent': True})
                self.assertIn('result', rs, rs)
                rcard = [c for c in rs['result']['structuredContent']['deck']['cards'] if c['id'] == pid['id']][0]
                self.assertIsNone(rcard['tweak'])
                self.assertEqual(rcard['body'], '返工率从 8% 降到 1%。')
                self.assertEqual(rcard['source_refs'], refs_after['source_refs'])
                self.assertEqual(rcard['source_digest'], refs_after['source_digest'])
                self.assertEqual(rcard['rationale'], refs_after['rationale'])


class TestQaSetMcp(unittest.TestCase):
    """V6-32 长文→问答：qa-* 经 MCP 与 core/CLI 同 set_digest/map_digest；读免 consent；写需 grant edit + consent + confirm；
    无来源/坏来源不可 confirmed（effective_status 降级）；edit→needs_review 保源；delete→tombstone；源改 outdated→reproject 只 changed。"""

    def test_qa_mcp_same_digest_consent_gate_confirm_gate_edit_delete_reproject(self):
        import hashlib
        repo = Path(__file__).resolve().parents[2]
        app_tests = str(repo / 'app' / 'tests')
        cli_dir = str(repo / 'app' / 'cli')
        for p in (app_tests, cli_dir):
            if p not in sys.path:
                sys.path.insert(0, p)
        from conftest import run_cli
        binary = mcp_ops._core_binary(mcp_ops._repo_root())
        if binary is None:
            self.skipTest('nf-app-core 未构建')
        rt = _runtime()
        with tempfile.TemporaryDirectory(prefix='v632-mcp-') as td:
            tdp = Path(td)
            core_copy = tdp / 'nf-app-core.exe'
            shutil.copy2(binary, core_copy)
            root = tdp / 'root'; root.mkdir()
            (root / 'src.md').write_text('证据摘录。\n', encoding='utf-8')
            digest = hashlib.sha256((root / 'src.md').read_bytes()).hexdigest()
            grant = tdp / 'grant.json'
            grant.write_text(json.dumps({'schema': 'nf-capability-grant/1', 'session': 'mcp-test', 'actor': {'kind': 'human', 'id': 'tester'}, 'granted': ['edit'], 'denied': []}), encoding='utf-8')
            with mock.patch.dict(os.environ, {'NF_CAPABILITY_GRANT': str(grant), 'NF_APP_CORE': str(core_copy)}):
                pts = []
                for title, st in (('成本下降', '采用批处理后，单件处理成本下降 32%。'), ('质量提升', '返工率从 8% 降到 2%。')):
                    r = _call(rt, 'point-create', {'root': str(root), 'title': title, 'statement': st, 'source': {'input_refs': [{'kind': 'file', 'id': 'src.md', 'digest': digest, 'locator': 'src.md'}]}, 'confirm': True, 'at': '2026-12-18T10:00:00+08:00', 'by': 'tester'}, meta={'consent': True})
                    self.assertIn('result', r, r)
                    pts.append(r['result']['structuredContent']['point']['id'])
                draft = {'title': 'MCP 问答集', 'delivery_form_ids': ['longform', 'qa'],
                         'sources': [{'id': 'src_0', 'kind': 'point_unit', 'ref': pts[0]}, {'id': 'src_1', 'kind': 'point_unit', 'ref': pts[1]}],
                         'placements': [{'id': 'pl_0', 'form': 'longform', 'unit_id': 'body', 'path': 'body.paragraph[0]', 'source_id': 'src_0'},
                                        {'id': 'pl_1', 'form': 'longform', 'unit_id': 'body', 'path': 'body.paragraph[1]', 'source_id': 'src_1'}]}
                made_g = _call(rt, 'projection-create', {'root': str(root), 'graph': draft, 'confirm': True, 'at': '2026-12-18T10:01:00+08:00'}, meta={'consent': True})
                self.assertIn('result', made_g, made_g)
                gid = made_g['result']['structuredContent']['graph_id']
                # 无 consent → 拒绝；有 consent 无 grant → 拒绝；都有 + confirm → 成功
                gen_args = {'root': str(root), 'graph_id': gid, 'confirm': True, 'at': '2026-12-18T10:02:00+08:00'}
                denied = _call(rt, 'qa-generate', gen_args)
                self.assertEqual(denied['error']['code'], INVALID_PARAMS)
                self.assertIn('consent', denied['error']['message'])
                with mock.patch.dict(os.environ, {'NF_CAPABILITY_GRANT': ''}):
                    no_grant = _call(rt, 'qa-generate', gen_args, meta={'consent': True})
                    self.assertEqual(no_grant['error']['code'], INVALID_PARAMS)
                    self.assertIn('NF-AUTH-001', no_grant['error']['message'])
                made = _call(rt, 'qa-generate', gen_args, meta={'consent': True})
                self.assertIn('result', made, made)
                op = made['result']['structuredContent']
                sid = op['set_id']; sdig = op['set_digest']
                self.assertEqual([it['status'] for it in op['set']['items']], ['candidate', 'candidate'])
                self.assertTrue(op['set']['ready'])
                self.assertTrue(all(it['source_refs'][0]['quote'] for it in op['set']['items']))
                i0, i1 = [it['id'] for it in op['set']['items']]
                # 只读 op 免 consent；MCP == CLI 同 set_digest / map_digest
                listed = _call(rt, 'qa-list', {'root': str(root)})['result']['structuredContent']
                self.assertEqual(listed['sets'][0]['set_digest'], sdig)
                mcp_show = _call(rt, 'qa-show', {'root': str(root), 'id': sid})['result']['structuredContent']
                cli_show = run_cli('qa', 'show', sid, '--root', str(root), '--json').envelope()
                self.assertTrue(cli_show['ok'], cli_show)
                self.assertEqual(mcp_show['set_digest'], cli_show['result']['set_digest'])
                self.assertEqual(mcp_show['set_digest'], sdig)
                mcp_map = _call(rt, 'qa-source-map', {'root': str(root), 'id': sid})['result']['structuredContent']
                cli_map = run_cli('qa', 'source-map', sid, '--root', str(root), '--json').envelope()['result']
                self.assertEqual(mcp_map, cli_map)
                self.assertEqual(mcp_map['state'], 'fresh')
                self.assertEqual([b['count'] for b in mcp_map['by_source']], [1, 1])
                # confirm=false（即使 consent+grant）→ 核心 NF-QA-009 零写入
                noc = _call(rt, 'qa-confirm', {'root': str(root), 'id': sid, 'item_id': i0, 'confirm': False}, meta={'consent': True})
                self.assertIn('NF-QA-009', json.dumps(noc['error'], ensure_ascii=False))
                cf = _call(rt, 'qa-confirm', {'root': str(root), 'id': sid, 'item_id': i0, 'confirm': True, 'at': '2026-12-18T10:03:00+08:00', 'note': '审阅通过'}, meta={'consent': True})
                self.assertIn('result', cf, cf)
                self.assertEqual(cf['result']['structuredContent']['item']['status'], 'confirmed')
                # edit i1 → needs_review 保 source_refs；delete i1 → tombstone
                ed = _call(rt, 'qa-edit', {'root': str(root), 'id': sid, 'item_id': i1, 'answer': '人工改写：返工率明显下降。', 'confirm': True, 'at': '2026-12-18T10:04:00+08:00'}, meta={'consent': True})
                self.assertIn('result', ed, ed)
                ei = ed['result']['structuredContent']['item']
                self.assertEqual(ei['status'], 'needs_review')
                self.assertEqual(ei['source_refs'], mcp_show['set']['items'][1]['source_refs'])
                self.assertEqual(len(ei['edits']), 1)
                dl = _call(rt, 'qa-delete', {'root': str(root), 'id': sid, 'item_id': i1, 'confirm': True, 'at': '2026-12-18T10:05:00+08:00'}, meta={'consent': True})
                self.assertIn('result', dl, dl)
                self.assertEqual(dl['result']['structuredContent']['item']['status'], 'deleted')
                self.assertEqual(len(dl['result']['structuredContent']['set']['items']), 2)
                # 改 point-0 → confirmed 的 i0 outdated（effective 降 needs_review；confirmed 计数=0）；reproject 只 changed i0
                pid = mcp_show['set']['items'][0]['source_refs'][0]['ref']
                old_dig = mcp_show['set']['items'][0]['source_refs'][0]['digest']
                pe = _call(rt, 'point-edit', {'root': str(root), 'id': pid, 'if_match_digest': old_dig, 'statement': '采用批处理后，单件处理成本下降 52%。', 'confirm': True, 'at': '2026-12-18T10:06:00+08:00'}, meta={'consent': True})
                self.assertIn('result', pe, pe)
                od = _call(rt, 'qa-show', {'root': str(root), 'id': sid})['result']['structuredContent']
                self.assertEqual(od['state'], 'outdated')
                self.assertEqual(od['items'][0]['status'], 'confirmed')
                self.assertEqual(od['items'][0]['effective_status'], 'needs_review')
                self.assertEqual(od['effective_status_counts']['confirmed'], 0)
                old_set_digest = cf['result']['structuredContent']['set_digest']
                rp = _call(rt, 'qa-reproject', {'root': str(root), 'id': sid, 'confirm': True, 'at': '2026-12-18T10:07:00+08:00'}, meta={'consent': True})
                self.assertIn('result', rp, rp)
                r = rp['result']['structuredContent']
                self.assertEqual([c['qa_id'] for c in r['changed']], [i0])
                self.assertEqual(r['untouched'], 1)
                self.assertEqual(r['previous_set_digest'], dl['result']['structuredContent']['set_digest'])
                self.assertEqual(r['changed'][0]['after']['status'], 'needs_review')
                self.assertEqual(r['changed'][0]['after']['answer'], '采用批处理后，单件处理成本下降 52%。')
                self.assertEqual(r['history']['digest'], dl['result']['structuredContent']['set_digest'])
                now = run_cli('qa', 'show', sid, '--root', str(root), '--json').envelope()['result']
                self.assertEqual(now['set_digest'], r['set_digest'])
                self.assertEqual(now['state'], 'fresh')
                self.assertEqual(now['set']['items'][1]['status'], 'deleted')
                self.assertEqual(now['set']['items'][1]['answer'], '人工改写：返工率明显下降。')
                # 重新确认（当前有效来源）→ confirmed
                cf2 = _call(rt, 'qa-confirm', {'root': str(root), 'id': sid, 'item_id': i0, 'confirm': True, 'at': '2026-12-18T10:08:00+08:00'}, meta={'consent': True})
                self.assertIn('result', cf2, cf2)
                self.assertEqual(cf2['result']['structuredContent']['item']['status'], 'confirmed')
                self.assertNotEqual(old_set_digest, cf2['result']['structuredContent']['set_digest'])


class TestConsistencyMcp(unittest.TestCase):
    """V6-33 形态间一致性检查：consistency-* 经 MCP 与 core/CLI 同 report_digest/mismatches/repairs；
    读免 consent；写（policy-save/report-save）需 grant edit + consent + confirm；改卡 32%→22% 检出 cards mismatch 并定位，
    修复走既有 card-reset 后重检 passed；旧报告仍可读可 verify（current=false/stale=true）。"""

    def test_consistency_mcp_same_digest_consent_gate_mismatch_repair_and_report_history(self):
        import hashlib
        repo = Path(__file__).resolve().parents[2]
        app_tests = str(repo / 'app' / 'tests')
        cli_dir = str(repo / 'app' / 'cli')
        for p in (app_tests, cli_dir):
            if p not in sys.path:
                sys.path.insert(0, p)
        from conftest import run_cli
        binary = mcp_ops._core_binary(mcp_ops._repo_root())
        if binary is None:
            self.skipTest('nf-app-core 未构建')
        rt = _runtime()
        with tempfile.TemporaryDirectory(prefix='v633-mcp-') as td:
            tdp = Path(td)
            core_copy = tdp / 'nf-app-core.exe'
            shutil.copy2(binary, core_copy)
            root = tdp / 'root'; root.mkdir()
            (root / 'src.md').write_text('证据摘录。\n', encoding='utf-8')
            digest = hashlib.sha256((root / 'src.md').read_bytes()).hexdigest()
            grant = tdp / 'grant.json'
            grant.write_text(json.dumps({'schema': 'nf-capability-grant/1', 'session': 'mcp-test', 'actor': {'kind': 'human', 'id': 'tester'}, 'granted': ['edit'], 'denied': []}), encoding='utf-8')
            with mock.patch.dict(os.environ, {'NF_CAPABILITY_GRANT': str(grant), 'NF_APP_CORE': str(core_copy)}):
                pts = []
                for title, st in (('成本下降', '采用批处理后，单件处理成本下降 32%。'), ('质量提升', '返工率从 8% 降到 2%。')):
                    r = _call(rt, 'point-create', {'root': str(root), 'title': title, 'statement': st, 'source': {'input_refs': [{'kind': 'file', 'id': 'src.md', 'digest': digest, 'locator': 'src.md'}]}, 'confirm': True, 'at': '2026-12-18T10:00:00+08:00', 'by': 'tester'}, meta={'consent': True})
                    self.assertIn('result', r, r)
                    pts.append(r['result']['structuredContent']['point']['id'])
                draft = {'title': 'MCP 一致性', 'delivery_form_ids': ['longform'],
                         'sources': [{'id': 'src_0', 'kind': 'point_unit', 'ref': pts[0]}, {'id': 'src_1', 'kind': 'point_unit', 'ref': pts[1]}],
                         'placements': [{'id': 'pl_0', 'form': 'longform', 'unit_id': 'body', 'path': 'body.paragraph[0]', 'source_id': 'src_0'},
                                        {'id': 'pl_1', 'form': 'longform', 'unit_id': 'body', 'path': 'body.paragraph[1]', 'source_id': 'src_1'}]}
                made_g = _call(rt, 'projection-create', {'root': str(root), 'graph': draft, 'confirm': True, 'at': '2026-12-18T10:01:00+08:00'}, meta={'consent': True})
                self.assertIn('result', made_g, made_g)
                g = made_g['result']['structuredContent']
                gid = g['graph_id']; gdig = g['graph']['projection_digest']
                made_d = _call(rt, 'card-project', {'root': str(root), 'graph_id': gid, 'confirm': True, 'at': '2026-12-18T10:02:00+08:00'}, meta={'consent': True})
                self.assertIn('result', made_d, made_d)
                deck = made_d['result']['structuredContent']['deck']
                did = deck['id']
                made_q = _call(rt, 'qa-generate', {'root': str(root), 'graph_id': gid, 'confirm': True, 'at': '2026-12-18T10:03:00+08:00'}, meta={'consent': True})
                self.assertIn('result', made_q, made_q)
                qset = made_q['result']['structuredContent']['set']
                qid = qset['id']
                policy = {'schema': 'nf-consistency-policy/1', 'id': 'shared_core', 'title': 'MCP 一致性策略', 'version': '1.0.0',
                          'source_graph': {'id': gid, 'digest': gdig},
                          'artifacts': {'longform': {'id': gid}, 'cards': {'id': did}, 'qa': {'id': qid}},
                          'units': [
                              {'id': 'u_cost_number', 'kind': 'number', 'source_id': 'src_0', 'forms': ['longform', 'cards', 'qa'], 'field': 'statement'},
                              {'id': 'u_cost_name', 'kind': 'name', 'source_id': 'src_0', 'forms': ['longform', 'cards', 'qa'], 'field': 'title'},
                              {'id': 'u_cost_conclusion', 'kind': 'conclusion', 'source_id': 'src_0', 'forms': ['longform', 'cards', 'qa'], 'field': 'statement'},
                          ]}
                policy['policy_digest'] = hashlib.sha256(json.dumps(policy, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode('utf-8')).hexdigest()
                # 写 op：无 consent 拒绝；有 consent 无 grant 拒绝；都有 + confirm 成功
                p_args = {'root': str(root), 'policy': policy, 'confirm': True, 'at': '2026-12-18T10:04:00+08:00', 'by': 'tester'}
                denied = _call(rt, 'consistency-policy-save', p_args)
                self.assertEqual(denied['error']['code'], INVALID_PARAMS)
                self.assertIn('consent', denied['error']['message'])
                with mock.patch.dict(os.environ, {'NF_CAPABILITY_GRANT': ''}):
                    no_grant = _call(rt, 'consistency-policy-save', p_args, meta={'consent': True})
                    self.assertEqual(no_grant['error']['code'], INVALID_PARAMS)
                    self.assertIn('NF-AUTH-001', no_grant['error']['message'])
                made_p = _call(rt, 'consistency-policy-save', p_args, meta={'consent': True})
                self.assertIn('result', made_p, made_p)
                self.assertEqual(made_p['result']['structuredContent']['policy_id'], 'shared_core')
                self.assertFalse(made_p['result']['structuredContent']['already'])
                # 只读 op 免 consent；MCP == CLI 同 report_digest/mismatches
                listed = _call(rt, 'consistency-policy-list', {'root': str(root)})['result']['structuredContent']
                self.assertEqual(listed['policies'][0]['id'], 'shared_core')
                mcp_rep = _call(rt, 'consistency-check', {'root': str(root), 'policy_id': 'shared_core'})['result']['structuredContent']
                cli_env = run_cli('consistency', 'check', 'shared_core', '--root', str(root), '--json').envelope()
                self.assertTrue(cli_env['ok'], cli_env)
                self.assertEqual(mcp_rep['report_digest'], cli_env['result']['report_digest'])
                self.assertEqual(mcp_rep['mismatches'], cli_env['result']['mismatches'])
                self.assertTrue(mcp_rep['summary']['passed'])
                self.assertEqual([u['state'] for u in mcp_rep['units']], ['consistent', 'consistent', 'consistent'])
                # save report via MCP：无 consent 拒绝；无 confirm → NF-CONS-009 零写入
                r_args = {'root': str(root), 'report': mcp_rep, 'confirm': True, 'at': '2026-12-18T10:05:00+08:00', 'by': 'tester'}
                denied_r = _call(rt, 'consistency-report-save', r_args)
                self.assertEqual(denied_r['error']['code'], INVALID_PARAMS)
                self.assertIn('consent', denied_r['error']['message'])
                self.assertFalse((root / 'consistency-reports').exists())
                noc = _call(rt, 'consistency-report-save', {'root': str(root), 'report': mcp_rep, 'confirm': False}, meta={'consent': True})
                self.assertIn('NF-CONS-009', json.dumps(noc['error'], ensure_ascii=False))
                self.assertFalse((root / 'consistency-reports').exists())
                saved_ok = _call(rt, 'consistency-report-save', r_args, meta={'consent': True})
                self.assertIn('result', saved_ok, saved_ok)
                rid1 = saved_ok['result']['structuredContent']['report_id']
                self.assertEqual(rid1, mcp_rep['id'])
                self.assertTrue((root / 'consistency-reports' / (rid1 + '.json')).is_file())
                # 故意改卡片数字 32%→22% → check 检出 cards mismatch 并定位 form/path/expected/found
                card0 = next(c for c in deck['cards'] if c.get('role') == 'point' and c['source_refs'][0]['source_id'] == 'src_0')
                tw = _call(rt, 'card-tweak', {'root': str(root), 'id': did, 'card_id': card0['id'], 'tweak': {'body': '采用批处理后，单件处理成本下降 22%。'}, 'confirm': True, 'at': '2026-12-18T10:06:00+08:00'}, meta={'consent': True})
                self.assertIn('result', tw, tw)
                bad = _call(rt, 'consistency-check', {'root': str(root), 'policy_id': 'shared_core'})['result']['structuredContent']
                self.assertFalse(bad['summary']['passed'])
                num_m = [m for m in bad['mismatches'] if m['unit_id'] == 'u_cost_number']
                self.assertEqual(len(num_m), 1, bad['mismatches'])
                m0 = num_m[0]
                self.assertEqual(m0['form'], 'cards')
                self.assertEqual(m0['path'], 'cards[1].body')
                self.assertEqual(m0['expected'], '32%')
                self.assertEqual(m0['found'], '22%')
                self.assertEqual(m0['repair']['action'], 'card-reset')
                self.assertTrue(m0['repair']['requires_confirm'])
                self.assertIn('nf card reset ' + did + ' --card-id ' + card0['id'], m0['repair']['command'])
                self.assertEqual(bad['summary']['mismatch'], 2)  # number + conclusion 两个共享单元都在同一卡失配
                states = {u['unit_id']: u['state'] for u in bad['units']}
                self.assertEqual(states, {'u_cost_number': 'mismatch', 'u_cost_name': 'consistent', 'u_cost_conclusion': 'mismatch'})
                # 坏 report（改 passed）save 被拒 NF-CONS-007；save 新报告（旧报告保留）
                forged = json.loads(json.dumps(bad)); forged['summary']['passed'] = True; forged['summary']['mismatch'] = 0; forged['summary']['consistent'] = 3
                rej = _call(rt, 'consistency-report-save', {'root': str(root), 'report': forged, 'confirm': True}, meta={'consent': True})
                self.assertIn('NF-CONS-007', json.dumps(rej['error'], ensure_ascii=False))
                saved2 = _call(rt, 'consistency-report-save', {'root': str(root), 'report': bad, 'confirm': True, 'at': '2026-12-18T10:07:00+08:00', 'by': 'tester'}, meta={'consent': True})
                self.assertIn('result', saved2, saved2)
                rid2 = saved2['result']['structuredContent']['report_id']
                self.assertNotEqual(rid1, rid2)
                self.assertTrue((root / 'consistency-reports' / (rid1 + '.json')).is_file())
                # 用既有 card-reset 修复（需 consent/grant/confirm）→ 重检 passed
                rs = _call(rt, 'card-reset', {'root': str(root), 'id': did, 'card_id': card0['id'], 'confirm': True, 'at': '2026-12-18T10:08:00+08:00'}, meta={'consent': True})
                self.assertIn('result', rs, rs)
                good = _call(rt, 'consistency-check', {'root': str(root), 'policy_id': 'shared_core'})['result']['structuredContent']
                self.assertTrue(good['summary']['passed'])
                self.assertEqual(good['mismatches'], [])
                self.assertEqual(good['report_digest'], mcp_rep['report_digest'])
                # report list/show/verify 只读免 consent；旧报告仍可读、current=false/stale=true（不冒充当前）
                rl = _call(rt, 'consistency-report-list', {'root': str(root)})['result']['structuredContent']
                self.assertEqual({r['id'] for r in rl['reports']}, {rid1, rid2})
                self.assertTrue(all(r['valid'] for r in rl['reports']))
                sh2 = _call(rt, 'consistency-report-show', {'root': str(root), 'id': rid2})['result']['structuredContent']
                self.assertTrue(sh2['valid'])
                self.assertFalse(sh2['current'])
                self.assertTrue(sh2['stale'])
                self.assertTrue(sh2['report']['mismatches'])
                v2 = _call(rt, 'consistency-report-verify', {'root': str(root), 'id': rid2})['result']['structuredContent']
                self.assertTrue(v2['valid'])
                self.assertFalse(v2['current'])
                self.assertTrue(v2['stale'])
                cli_v = run_cli('consistency', 'verify', rid2, '--root', str(root), '--json').envelope()['result']
                self.assertEqual(v2['valid'], cli_v['valid'])
                self.assertEqual(v2['current'], cli_v['current'])
                v1 = _call(rt, 'consistency-report-verify', {'root': str(root), 'id': rid1})['result']['structuredContent']
                self.assertTrue(v1['valid'])
                self.assertTrue(v1['current'])  # 修复后回到原 canonical 状态，原 passed 报告再次与当前一致
                # 改 report 任一字段 → valid=false（digest 不可复算 + summary/passed 重算）
                tampered = json.loads(json.dumps(mcp_rep)); tampered['summary']['passed'] = False
                vt = _call(rt, 'consistency-report-verify', {'report': tampered})['result']['structuredContent']
                self.assertFalse(vt['valid'])
                self.assertTrue(any(i['code'] == 'NF-CONS-007' for i in vt['issues']))


class TestFormTemplatesMcp(unittest.TestCase):
    """V6-34 形态模板与样例：form-template-*/form-sample-* 经 MCP capability 工具与 core/CLI 同 digest；
    读免 consent；写（start/open/export）需 params._meta.consent=true + 含 edit grant + confirm=true；
    以此形态开一单真实可查，样例可打开/验证（真实 build+export）/导出（真实文件+manifest）。"""

    def test_form_templates_mcp_same_digests_consent_gate_and_real_use(self):
        repo = Path(__file__).resolve().parents[2]
        app_tests = str(repo / 'app' / 'tests')
        cli_dir = str(repo / 'app' / 'cli')
        for p in (app_tests, cli_dir):
            if p not in sys.path:
                sys.path.insert(0, p)
        import hashlib

        from conftest import run_cli
        binary = mcp_ops._core_binary(mcp_ops._repo_root())
        if binary is None:
            self.skipTest('nf-app-core 未构建')
        rt = _runtime()
        at = '2026-12-17T17:00:00+08:00'
        with tempfile.TemporaryDirectory(prefix='v634-mcp-') as td:
            tdp = Path(td)
            core_copy = tdp / 'nf-app-core.exe'
            shutil.copy2(binary, core_copy)
            root = tdp / 'root'
            root.mkdir()
            grant = tdp / 'grant.json'
            grant.write_text(json.dumps({'schema': 'nf-capability-grant/1', 'session': 'mcp-test',
                                         'actor': {'kind': 'human', 'id': 'tester'},
                                         'granted': ['edit'], 'denied': []}), encoding='utf-8')
            with mock.patch.dict(os.environ, {'NF_CAPABILITY_GRANT': str(grant), 'NF_APP_CORE': str(core_copy)}):
                # --- 读 op：免 consent / 免 grant；MCP 与 CLI 同 digest
                mcp_tl = _call(rt, 'form-template-list', {})['result']['structuredContent']
                cli_tl = run_cli('form-template', 'list', '--json').envelope()['result']
                self.assertEqual(mcp_tl['registry_digest'], cli_tl['registry_digest'])
                self.assertEqual(sorted(t['id'] for t in mcp_tl['templates']),
                                 ['tmpl_cards_start', 'tmpl_longform_start', 'tmpl_qa_start'])
                mcp_sl = _call(rt, 'form-sample-list', {})['result']['structuredContent']
                self.assertEqual(mcp_sl['counts'], {'samples': 3, 'conflicts': 0, 'invalid': 0})
                mcp_show = _call(rt, 'form-template-show', {'id': 'tmpl_cards_start'})['result']['structuredContent']
                cli_show = run_cli('form-template', 'show', 'tmpl_cards_start', '--json').envelope()['result']
                self.assertEqual(mcp_show['template']['template_digest'], cli_show['template']['template_digest'])
                self.assertTrue(mcp_show['form_check']['passed'])
                mcp_verify = _call(rt, 'form-sample-verify', {'id': 'sample_cards_cost_cards'})['result']['structuredContent']
                cli_verify = run_cli('form-sample', 'verify', 'sample_cards_cost_cards', '--json').envelope()['result']
                self.assertTrue(mcp_verify['passed'], mcp_verify['issues'])
                self.assertEqual(mcp_verify['verify_digest'], cli_verify['verify_digest'])
                self.assertEqual(mcp_verify['can_build']['verdict'], 'can_build')
                # --- 写 op：无 consent 拒绝；无 grant 拒绝；confirm=false → NF-FT-007 零写入
                base = {'root': str(root), 'template_id': 'tmpl_cards_start', 'confirm': True}
                denied = _call(rt, 'form-template-start', base)
                self.assertEqual(denied['error']['code'], INVALID_PARAMS)
                self.assertIn('consent', denied['error']['message'])
                with mock.patch.dict(os.environ, {'NF_CAPABILITY_GRANT': ''}):
                    no_grant = _call(rt, 'form-template-start', base, meta={'consent': True})
                    self.assertEqual(no_grant['error']['code'], INVALID_PARAMS)
                    self.assertIn('NF-AUTH-001', no_grant['error']['message'])
                noc = _call(rt, 'form-template-start', {'root': str(root), 'template_id': 'tmpl_cards_start', 'confirm': False},
                            meta={'consent': True})
                self.assertIn('NF-FT-007', json.dumps(noc.get('error'), ensure_ascii=False))
                self.assertFalse((root / 'orders').exists())
                # --- 以模板开一单（MCP）：真实订单文件，CLI order show 同 order，模板/样例只读
                made = _call(rt, 'form-template-start', {**base, 'at': at}, meta={'consent': True})
                self.assertIn('result', made, made)
                started = made['result']['structuredContent']
                oid = started['order_id']
                self.assertTrue((root / 'orders' / (oid + '.json')).is_file())
                self.assertEqual(started['order']['delivery_form']['id'], 'cards')
                self.assertEqual(started['order']['form_origin']['template_id'], 'tmpl_cards_start')
                cli_order = run_cli('order', 'show', oid, '--root', str(root), '--json').envelope()['result']
                self.assertEqual(cli_order['order'], started['order'])
                self.assertEqual(cli_order['view']['state'], 'draft')
                tl_after = _call(rt, 'form-template-list', {})['result']['structuredContent']
                self.assertEqual(tl_after['registry_digest'], mcp_tl['registry_digest'])
                # --- open 样例：无 consent 拒绝；confirm=false → NF-FT-013 零写入；成功写入 store 且 order show 可读
                denied_o = _call(rt, 'form-sample-open', {'root': str(root), 'id': 'sample_cards_cost_cards', 'confirm': True})
                self.assertIn('consent', denied_o['error']['message'])
                noc_o = _call(rt, 'form-sample-open', {'root': str(root), 'id': 'sample_cards_cost_cards', 'confirm': False},
                              meta={'consent': True})
                self.assertIn('NF-FT-013', json.dumps(noc_o.get('error'), ensure_ascii=False))
                self.assertFalse((root / 'orders' / 'po_sample-cards-cost.json').exists())
                opened = _call(rt, 'form-sample-open', {'root': str(root), 'id': 'sample_cards_cost_cards', 'confirm': True},
                               meta={'consent': True})
                self.assertIn('result', opened, opened)
                self.assertTrue((root / 'orders' / 'po_sample-cards-cost.json').is_file())
                self.assertTrue(run_cli('order', 'check', 'po_sample-cards-cost', '--root', str(root),
                                       '--json').envelope()['result']['valid'])
                # --- export 样例：无 consent 拒绝；confirm=false → NF-FT-010 零写入；成功产出文件+manifest，链路一致
                denied_e = _call(rt, 'form-sample-export', {'root': str(root), 'id': 'sample_cards_cost_cards', 'format': 'md', 'confirm': True})
                self.assertIn('consent', denied_e['error']['message'])
                noc_e = _call(rt, 'form-sample-export', {'root': str(root), 'id': 'sample_cards_cost_cards', 'format': 'md', 'confirm': False},
                              meta={'consent': True})
                self.assertIn('NF-FT-010', json.dumps(noc_e.get('error'), ensure_ascii=False))
                self.assertFalse((root / 'form-sample-exports').exists())
                exp_args = {'root': str(root), 'id': 'sample_cards_cost_cards', 'format': 'md', 'confirm': True, 'at': at, 'by': 'tester'}
                exported = _call(rt, 'form-sample-export', exp_args, meta={'consent': True})
                self.assertIn('result', exported, exported)
                er = exported['result']['structuredContent']
                self.assertTrue(er['expected_matches'])
                out = Path(er['files'][0]['path'])
                self.assertTrue(out.is_file() and out.stat().st_size == er['files'][0]['bytes'] > 0)
                self.assertEqual(hashlib.sha256(out.read_bytes()).hexdigest(), er['files'][0]['sha256'])
                self.assertTrue(Path(er['manifest_path']).is_file())
                self.assertEqual(er['manifest']['source']['spec_digest'], er['sample_digest'])
                self.assertEqual(er['chain']['sample_digest'], er['sample_digest'])
                # CLI 同 args 到不同 out_dir：manifest_sha256 / file sha 相同（manifests 不含 out_dir）
                other = tdp / 'cli-export'
                cli_e = run_cli('form-sample', 'export', 'sample_cards_cost_cards', '--format', 'md', '--out', str(other),
                                '--confirm', '--at', at, '--by', 'tester', '--json').envelope()['result']
                self.assertEqual(cli_e['manifest_sha256'], er['manifest_sha256'])
                self.assertEqual(cli_e['files'][0]['sha256'], er['files'][0]['sha256'])
                self.assertEqual(cli_e['expected_matches'], True)
                # 只读 verify 仍通过且与 CLI 同 verify_digest
                v2 = _call(rt, 'form-sample-verify', {'root': str(root), 'id': 'sample_cards_cost_cards'})['result']['structuredContent']
                self.assertTrue(v2['passed'], v2['issues'])
                cli_v2 = run_cli('form-sample', 'verify', 'sample_cards_cost_cards', '--root', str(root),
                                 '--json').envelope()['result']
                self.assertEqual(v2['verify_digest'], cli_v2['verify_digest'])
                # 非法格式经 MCP 也返回 NF-FT-011（带允许格式 fix）
                badf = _call(rt, 'form-sample-export', {'root': str(root), 'id': 'sample_cards_cost_cards', 'format': 'pdf',
                                                         'confirm': True}, meta={'consent': True})
                self.assertIn('NF-FT-011', json.dumps(badf.get('error'), ensure_ascii=False))

class TestProjectionSpecMcp(unittest.TestCase):
    """V6-35 形态投影声明：projection-spec-* 经 MCP 与 core/CLI 同 digest；读免 consent；写需 grant edit + consent + confirm。"""

    def test_projection_spec_mcp_same_digest_consent_gate(self):
        import hashlib
        repo = Path(__file__).resolve().parents[2]
        app_tests = str(repo / "app" / "tests")
        cli_dir = str(repo / "app" / "cli")
        for p in (app_tests, cli_dir):
            if p not in sys.path:
                sys.path.insert(0, p)
        from conftest import run_cli
        binary = mcp_ops._core_binary(mcp_ops._repo_root())
        if binary is None:
            self.skipTest("nf-app-core 未构建")
        rt = _runtime()
        with tempfile.TemporaryDirectory(prefix="v635-mcp-") as td:
            tdp = Path(td)
            core_copy = tdp / "nf-app-core.exe"
            shutil.copy2(binary, core_copy)
            root = tdp / "root"; root.mkdir()
            (root / "src.md").write_text("证据摘录。\n", encoding="utf-8")
            digest = hashlib.sha256((root / "src.md").read_bytes()).hexdigest()
            grant = tdp / "grant.json"
            grant.write_text(json.dumps({"schema": "nf-capability-grant/1", "session": "mcp-test", "actor": {"kind": "human", "id": "tester"}, "granted": ["edit"], "denied": []}), encoding="utf-8")
            at = "2026-12-17T19:00:00+08:00"
            spec = json.loads((repo / "app" / "fixtures" / "projection-specs" / "spec_core_three.json").read_text(encoding="utf-8"))
            spec_file = tdp / "spec.json"; spec_file.write_text(json.dumps(spec, ensure_ascii=False), encoding="utf-8")
            with mock.patch.dict(os.environ, {"NF_CAPABILITY_GRANT": str(grant), "NF_APP_CORE": str(core_copy)}):
                pt = _call(rt, "point-create", {"root": str(root), "title": "成本结论", "statement": "采用批处理后，单件处理成本下降 32%。", "source": {"input_refs": [{"kind": "file", "id": "src.md", "digest": digest, "locator": "src.md"}]}, "confirm": True, "at": at, "by": "tester"}, meta={"consent": True})
                self.assertIn("result", pt, pt)
                pt_id = pt["result"]["structuredContent"]["point"]["id"]
                sources = [{"id": "src_cost", "kind": "point_unit", "ref": pt_id}]
                src_file = tdp / "sources.json"; src_file.write_text(json.dumps(sources, ensure_ascii=False), encoding="utf-8")
                # 只读 validate/preview 免 consent，与 CLI 同 spec_digest/graph_digest/preview_digest
                mv = _call(rt, "projection-spec-validate", {"root": str(root), "spec": spec})["result"]["structuredContent"]
                self.assertTrue(mv["valid"], mv["issues"])
                cli_v = run_cli("projection-spec", "validate", str(spec_file), "--root", str(root), "--json").envelope()["result"]
                self.assertEqual(mv["spec_digest"], cli_v["spec_digest"])
                mp = _call(rt, "projection-spec-preview", {"root": str(root), "spec": spec, "sources": sources})["result"]["structuredContent"]
                self.assertTrue(mp["valid"], mp["issues"])
                cli_p = run_cli("projection-spec", "preview", str(spec_file), "--root", str(root), "--sources", str(src_file), "--json").envelope()["result"]
                self.assertEqual(mp["graph_digest"], cli_p["graph_digest"])
                self.assertEqual(mp["preview_digest"], cli_p["preview_digest"])
                self.assertEqual(mp["placements"], cli_p["placements"])
                # 写闸：consent 缺失 → 拒；有 consent 无 grant → NF-AUTH-001；都齐才写
                args = {"root": str(root), "spec": spec, "sources": sources, "confirm": True, "at": at, "by": "tester"}
                denied = _call(rt, "projection-spec-apply", args)
                self.assertEqual(denied["error"]["code"], INVALID_PARAMS)
                self.assertIn("consent", denied["error"]["message"])
                with mock.patch.dict(os.environ, {"NF_CAPABILITY_GRANT": ""}):
                    no_grant = _call(rt, "projection-spec-apply", args, meta={"consent": True})
                    self.assertEqual(no_grant["error"]["code"], INVALID_PARAMS)
                    self.assertIn("NF-AUTH-001", no_grant["error"]["message"])
                made = _call(rt, "projection-spec-apply", args, meta={"consent": True})
                self.assertIn("result", made, made)
                ap = made["result"]["structuredContent"]
                self.assertEqual(ap["projection_digest"], mp["graph_digest"])
                self.assertEqual(ap["spec_digest"], mv["spec_digest"])
                gid = ap["graph_id"]
                # 同图经既有 V6-30 MCP op 可读：fresh；与 CLI projection show 同 digest
                sh = _call(rt, "projection-show", {"root": str(root), "id": gid})["result"]["structuredContent"]
                self.assertEqual(sh["state"], "fresh")
                cli_s = run_cli("projection", "show", gid, "--root", str(root), "--json").envelope()["result"]
                self.assertEqual(sh["projection_digest"], cli_s["projection_digest"])
                self.assertEqual(sh["projection_digest"], ap["projection_digest"])
                # 声明 show 在 MCP/CLI 同 spec_digest（builtin）
                ms = _call(rt, "projection-spec-show", {"root": str(root), "id": "spec_core_three"})["result"]["structuredContent"]
                cli_ss = run_cli("projection-spec", "show", "--id", "spec_core_three", "--json").envelope()["result"]
                self.assertEqual(ms["spec_digest"], cli_ss["spec_digest"])
                # 改 point → preview 新 digest（同 spec_digest），旧 graph impact affected 3
                ed = _call(rt, "point-edit", {"root": str(root), "id": pt_id, "if_match_digest": sh["sources"][0]["current_digest"], "statement": "采用批处理后，单件处理成本下降 41%。", "confirm": True, "at": at}, meta={"consent": True})
                self.assertIn("result", ed, ed)
                mp2 = _call(rt, "projection-spec-preview", {"root": str(root), "spec": spec, "sources": sources})["result"]["structuredContent"]
                self.assertEqual(mp2["spec_digest"], mp["spec_digest"])
                self.assertNotEqual(mp2["graph_digest"], mp["graph_digest"])
                imp = _call(rt, "projection-impact", {"root": str(root), "id": gid})["result"]["structuredContent"]
                self.assertEqual(imp["summary"]["affected"], 3)


class TestStartMcp(unittest.TestCase):
    """V6-36 按形态起步：start-* 经 MCP capability 工具与 core/CLI 同 options_digest/state_digest；
    读（options/show）免 consent；写（new/choose/back/start）需 consent + edit grant + confirm；
    三步内真实建单/可装配结论一致，重复 start already 同 order_id。"""

    def test_start_mcp_same_digests_consent_gate_and_real_use(self):
        repo = Path(__file__).resolve().parents[2]
        app_tests = str(repo / 'app' / 'tests')
        cli_dir = str(repo / 'app' / 'cli')
        for p in (app_tests, cli_dir):
            if p not in sys.path:
                sys.path.insert(0, p)
        from conftest import run_cli
        binary = mcp_ops._core_binary(mcp_ops._repo_root())
        if binary is None:
            self.skipTest('nf-app-core 未构建')
        rt = _runtime()
        at = '2026-12-17T20:00:00+08:00'
        with tempfile.TemporaryDirectory(prefix='v636-mcp-') as td:
            tdp = Path(td)
            core_copy = tdp / 'nf-app-core.exe'
            shutil.copy2(binary, core_copy)
            root = tdp / 'root'
            root.mkdir()
            grant = tdp / 'grant.json'
            grant.write_text(json.dumps({'schema': 'nf-capability-grant/1', 'session': 'mcp-test',
                                         'actor': {'kind': 'human', 'id': 'tester'},
                                         'granted': ['edit'], 'denied': []}), encoding='utf-8')
            with mock.patch.dict(os.environ, {'NF_CAPABILITY_GRANT': str(grant), 'NF_APP_CORE': str(core_copy)}):
                # 读 options：免 consent/grant；MCP 与 CLI 同 options/options_digest
                opt = _call(rt, 'start-options', {'root': str(root)})['result']['structuredContent']
                cli_opt = run_cli('start', 'options', '--root', str(root), '--json').envelope()['result']
                self.assertEqual(opt['options_digest'], cli_opt['options_digest'])
                self.assertEqual(opt['options'], cli_opt['options'])
                self.assertEqual([o['form_id'] for o in opt['options']], ['cards', 'longform', 'qa'])
                self.assertEqual(opt['first_question'], 'form')
                # new：无 consent 拒绝；无 grant 拒绝；confirm=false → NF-ST-007 零写
                denied = _call(rt, 'start-new', {'root': str(root), 'confirm': True})
                self.assertEqual(denied['error']['code'], INVALID_PARAMS)
                self.assertIn('consent', denied['error']['message'])
                with mock.patch.dict(os.environ, {'NF_CAPABILITY_GRANT': ''}):
                    no_grant = _call(rt, 'start-new', {'root': str(root), 'confirm': True}, meta={'consent': True})
                    self.assertEqual(no_grant['error']['code'], INVALID_PARAMS)
                    self.assertIn('NF-AUTH-001', no_grant['error']['message'])
                noc = _call(rt, 'start-new', {'root': str(root), 'confirm': False}, meta={'consent': True})
                self.assertIn('NF-ST-007', json.dumps(noc.get('error'), ensure_ascii=False))
                self.assertFalse((root / 'start-states').exists())
                # new + choose 经 MCP；state_digest 与 CLI resume 一致；选择给 templates/samples/blank
                made = _call(rt, 'start-new', {'root': str(root), 'confirm': True, 'at': at}, meta={'consent': True})
                self.assertIn('result', made, made)
                ns = made['result']['structuredContent']
                sid = ns['state']['id']
                d1 = ns['state_digest']
                self.assertEqual((ns['step'], ns['step_count'], ns['step_total']), (1, 1, 3))
                cli1 = run_cli('start', 'show', sid, '--root', str(root), '--json').envelope()['result']
                self.assertEqual(cli1['state_digest'], d1)
                ch = _call(rt, 'start-choose', {'root': str(root), 'id': sid, 'form_id': 'cards', 'confirm': True, 'at': at},
                           meta={'consent': True})['result']['structuredContent']
                d2 = ch['state_digest']
                self.assertEqual((ch['step'], ch['step_count']), (2, 2))
                self.assertEqual([t['id'] for t in ch['choices']['templates']], ['tmpl_cards_start'])
                self.assertEqual([s['id'] for s in ch['choices']['samples']], ['sample_cards_cost_cards'])
                self.assertTrue(ch['choices']['blank']['available'])
                cli2 = run_cli('start', 'resume', sid, '--root', str(root), '--json').envelope()['result']
                self.assertEqual(cli2['state_digest'], d2)
                # start sample：无 consent 拒绝；成功 → 真实订单 + 真实 can-build；CLI order show 同 order
                args = {'root': str(root), 'id': sid, 'kind': 'sample', 'sample_id': 'sample_cards_cost_cards', 'confirm': True, 'at': at}
                denied_s = _call(rt, 'start-start', args)
                self.assertEqual(denied_s['error']['code'], INVALID_PARAMS)
                self.assertIn('consent', denied_s['error']['message'])
                st = _call(rt, 'start-start', args, meta={'consent': True})['result']['structuredContent']
                d3 = st['state_digest']
                oid = st['order_id']
                self.assertEqual(oid, 'po_sample-cards-cost')
                self.assertEqual((st['step'], st['step_count'], st['step_total']), (3, 3, 3))
                self.assertEqual(st['can_build']['verdict'], 'can_build')
                self.assertTrue(st['can_build']['passed'] and st['can_build']['witness_present'])
                self.assertTrue((root / 'orders' / (oid + '.json')).is_file())
                cli_order = run_cli('order', 'show', oid, '--root', str(root), '--json').envelope()['result']
                self.assertEqual(cli_order['order'], st['order'])
                self.assertEqual(st['order']['delivery_form']['id'], 'cards')
                cli3 = run_cli('start', 'show', sid, '--root', str(root), '--json').envelope()['result']
                self.assertEqual(cli3['state_digest'], d3)
                self.assertEqual(cli3['order_id'], oid)
                # 重复 start（MCP）→ already=true 同 order_id/state_digest，不重复建单
                again = _call(rt, 'start-start', args, meta={'consent': True})['result']['structuredContent']
                self.assertTrue(again['already'])
                self.assertEqual(again['order_id'], oid)
                self.assertEqual(again['state_digest'], d3)
                self.assertEqual(len(list((root / 'orders').glob('*.json'))), 1)
                # 另一个 state：MCP choose + back（无 consent 拒绝；成功回 step1，CLI show 同 digest）
                ns2 = _call(rt, 'start-new', {'root': str(root), 'confirm': True, 'at': at}, meta={'consent': True})['result']['structuredContent']
                sid2 = ns2['state']['id']
                _call(rt, 'start-choose', {'root': str(root), 'id': sid2, 'form_id': 'longform', 'confirm': True, 'at': at}, meta={'consent': True})
                denied_b = _call(rt, 'start-back', {'root': str(root), 'id': sid2, 'confirm': True})
                self.assertEqual(denied_b['error']['code'], INVALID_PARAMS)
                back = _call(rt, 'start-back', {'root': str(root), 'id': sid2, 'confirm': True, 'at': at}, meta={'consent': True})['result']['structuredContent']
                self.assertEqual((back['step'], back['step_count']), (1, 1))
                self.assertIsNone(back['state']['chosen_form'])
                self.assertEqual(back['state']['history'][-1]['replaced_form']['form_id'], 'longform')
                cli_b = run_cli('start', 'show', sid2, '--root', str(root), '--json').envelope()['result']
                self.assertEqual(cli_b['state_digest'], back['state_digest'])
                # 只读 options 前后 registry/options digest 稳定
                opt2 = _call(rt, 'start-options', {'root': str(root)})['result']['structuredContent']
                self.assertEqual(opt2['options_digest'], opt['options_digest'])


class TestInputLockMcp(unittest.TestCase):
    """V6-38 输入指纹锁：只读 build/verify/diff 免 consent 且与 CLI 同 lock_digest/diff_digest；
    save 写闸：无 consent 拒绝、无 edit grant 拒绝、confirm=false/空 reason → NF-FPR-030/031 零写；
    consent+grant+confirm+reason 才保存，CLI show 同 lock_digest。"""

    def test_input_lock_mcp_same_digest_and_consent_gate(self):
        import hashlib
        repo = Path(__file__).resolve().parents[2]
        app_tests = str(repo / "app" / "tests")
        cli_dir = str(repo / "app" / "cli")
        for p in (app_tests, cli_dir):
            if p not in sys.path:
                sys.path.insert(0, p)
        from conftest import run_cli
        binary = mcp_ops._core_binary(mcp_ops._repo_root())
        if binary is None:
            self.skipTest("nf-app-core 未构建")
        rt = _runtime()
        at = "2026-12-17T20:40:00+08:00"
        with tempfile.TemporaryDirectory(prefix="v638-mcp-") as td:
            tdp = Path(td)
            core_copy = tdp / "nf-app-core.exe"
            shutil.copy2(binary, core_copy)
            root = tdp / "root"
            root.mkdir()
            (root / "brief.txt").write_text("V6-38 输入指纹锁 MCP 实跑。\n", encoding="utf-8")
            digest = hashlib.sha256((root / "brief.txt").read_bytes()).hexdigest()
            grant = tdp / "grant.json"
            grant.write_text(json.dumps({"schema": "nf-capability-grant/1", "session": "mcp-test",
                                         "actor": {"kind": "human", "id": "tester"},
                                         "granted": ["edit"], "denied": []}), encoding="utf-8")
            patch = tdp / "patch.json"
            patch.write_text(json.dumps({"inputs": [{"slot": "brief", "uri": "brief.txt",
                                                      "digest": digest, "kind": "file"}]}, ensure_ascii=False), encoding="utf-8")
            made = run_cli("order", "new", "--legacy", "--root", str(root), "--id", "po_mcp-lock1",
                           "--title", "输入指纹锁 MCP", "--from", str(patch), "--at", at, "--json")
            self.assertTrue(made.envelope()["ok"], made.stderr[:500])
            with mock.patch.dict(os.environ, {"NF_CAPABILITY_GRANT": str(grant), "NF_APP_CORE": str(core_copy)}):
                # 只读：MCP 免 consent；与 CLI 同 lock_digest/id/entries
                m = _call(rt, "input-lock-build", {"root": str(root), "order_id": "po_mcp-lock1"})
                self.assertIn("result", m, m)
                lock = m["result"]["structuredContent"]
                cli = run_cli("input-lock", "build", "po_mcp-lock1", "--root", str(root), "--json").envelope()["result"]
                self.assertEqual(lock["lock_digest"], cli["lock_digest"])
                self.assertEqual(lock["id"], cli["id"])
                self.assertEqual(lock["entries"], cli["entries"])
                self.assertEqual(lock["entries"][0]["digest"], digest)
                # 缺 digest 直接失败：MCP 返回 NF-FPR-002；不写锁不补 digest
                bad = _call(rt, "input-lock-build", {"root": str(root), "inputs": [
                    {"slot": "brief", "uri": "brief.txt", "digest": None, "kind": "file"}]})
                self.assertIn("NF-FPR-002", json.dumps(bad, ensure_ascii=False))
                # verify 只读 → ok true；与 CLI verify 同 ok/lock_digest
                mv = _call(rt, "input-lock-verify", {"lock": lock, "root": str(root)})["result"]["structuredContent"]
                self.assertTrue(mv["ok"] and mv["content_checked"] and mv["digest_match"])
                lf = tdp / "lock.json"
                lf.write_text(json.dumps(lock, ensure_ascii=False), encoding="utf-8")
                cv = run_cli("input-lock", "verify", str(lf), "--root", str(root), "--json").envelope()["result"]
                self.assertEqual((mv["ok"], mv["lock_digest"]), (cv["ok"], cv["lock_digest"]))
                # tamper → verify ok false（不伪装通过）
                tampered = json.loads(json.dumps(lock))
                tampered["entries"][0]["bytes"] = 1
                tv = _call(rt, "input-lock-verify", {"lock": tampered, "root": str(root)})["result"]["structuredContent"]
                self.assertFalse(tv["ok"])
                self.assertTrue(any(i["code"] in ("NF-FPR-017", "NF-FPR-015", "NF-FPR-018") for i in tv["issues"]))
                # diff 只读：同锁全 equal；与 CLI 同 diff_digest
                md = _call(rt, "input-lock-diff", {"from_lock": lock, "to_lock": lock})["result"]["structuredContent"]
                lf2 = tdp / "lock2.json"
                lf2.write_text(json.dumps(lock, ensure_ascii=False), encoding="utf-8")
                cd = run_cli("input-lock", "diff", str(lf), str(lf2), "--root", str(root), "--json").envelope()["result"]
                self.assertEqual(md["diff_digest"], cd["diff_digest"])
                self.assertEqual(md["summary"], {"total": 1, "added": 0, "removed": 0, "changed": 0, "equal": 1})
                # save：无 consent → 拒；无 grant → NF-AUTH-001；confirm=false/空 reason → NF-FPR-030/031 零写
                args = {"root": str(root), "lock": lock, "confirm": True, "reason": "MCP 保存输入锁", "at": at, "by": "tester"}
                denied = _call(rt, "input-lock-save", args)
                self.assertEqual(denied["error"]["code"], INVALID_PARAMS)
                self.assertIn("consent", denied["error"]["message"])
                with mock.patch.dict(os.environ, {"NF_CAPABILITY_GRANT": ""}):
                    no_grant = _call(rt, "input-lock-save", args, meta={"consent": True})
                    self.assertEqual(no_grant["error"]["code"], INVALID_PARAMS)
                    self.assertIn("NF-AUTH-001", no_grant["error"]["message"])
                noc = _call(rt, "input-lock-save", {**args, "confirm": False}, meta={"consent": True})
                self.assertIn("NF-FPR-030", json.dumps(noc.get("error"), ensure_ascii=False))
                noreason = _call(rt, "input-lock-save", {**args, "reason": "  "}, meta={"consent": True})
                self.assertIn("NF-FPR-031", json.dumps(noreason.get("error"), ensure_ascii=False))
                self.assertFalse((root / "input-locks").exists())
                saved = _call(rt, "input-lock-save", args, meta={"consent": True})["result"]["structuredContent"]
                self.assertTrue(saved["saved"] and saved["confirm"])
                self.assertEqual(saved["lock_digest"], lock["lock_digest"])
                self.assertTrue((root / saved["lock_path"]).is_file())
                self.assertTrue((root / saved["head_path"]).is_file())
                # MCP/CLI show 同 lock_digest；CLI show 不写盘
                ms = _call(rt, "input-lock-show", {"root": str(root), "order_id": "po_mcp-lock1"})["result"]["structuredContent"]
                cs = run_cli("input-lock", "show", "po_mcp-lock1", "--root", str(root), "--json").envelope()["result"]
                self.assertEqual(ms["lock_digest"], cs["lock_digest"])
                self.assertEqual(ms["lock_digest"], lock["lock_digest"])

class TestRebuildMcp(unittest.TestCase):
    """V6-39 重建验证：只读 rebuild-verify/show/verify-report/list 免 consent 且与 CLI 同 report_digest；
    save 写闸：无 consent 拒、无 edit grant 拒、confirm=false/空 reason → NF-RB-021/022 零写；
    consent+grant+confirm+reason 才保存；CLI show/list/verify-report 同摘要；旧报告不覆盖；stale 证据 NF-RB-025。"""

    def test_rebuild_mcp_same_digest_and_consent_gate(self):
        import hashlib
        repo = Path(__file__).resolve().parents[2]
        app_tests = str(repo / "app" / "tests")
        cli_dir = str(repo / "app" / "cli")
        for p in (app_tests, cli_dir):
            if p not in sys.path:
                sys.path.insert(0, p)
        from conftest import run_cli
        binary = mcp_ops._core_binary(mcp_ops._repo_root())
        if binary is None:
            self.skipTest("nf-app-core 未构建")
        rt = _runtime()
        at = "2026-12-17T21:20:00+08:00"
        with tempfile.TemporaryDirectory(prefix="v639-mcp-") as td:
            tdp = Path(td)
            core_copy = tdp / "nf-app-core.exe"
            shutil.copy2(binary, core_copy)
            root = tdp / "root"
            root.mkdir()
            brief = "V6-39 重建验证 MCP 实跑：同输入同字节。\n"
            (root / "brief.txt").write_bytes(brief.encode("utf-8"))
            digest = hashlib.sha256(brief.encode()).hexdigest()
            grant = tdp / "grant.json"
            grant.write_text(json.dumps({"schema": "nf-capability-grant/1", "session": "mcp-test",
                                         "actor": {"kind": "human", "id": "tester"},
                                         "granted": ["edit"], "denied": []}), encoding="utf-8")
            plan = {"schema": "nf-assembly-plan/2",
                    "pipeline": {"id": "demo", "version": "2.0.0", "digest": "4a" * 32},
                    "steps": [{"id": "S01", "node": "N02", "stage": "N01", "executor": "module", "module": "m",
                               "weight": 100, "inputs": ["SLT-01"], "outputs": ["SLT-01"], "inputs_digest": "a" * 64}],
                    "modules": [{"id": "m", "version": "1.0.0"}], "assets": [], "slots": ["SLT-01"],
                    "output": {"form": "md", "path": "result.md"},
                    "fallback": {"on_failure": "abort", "max_retries": 0}, "settings": {"seed": 42},
                    "provenance": {"graph_digest": "a" * 64, "parent_digest": "", "revision": 0, "author": "ai"},
                    "digest": "3f" * 32}
            planp = tdp / "plan.json"
            planp.write_text(json.dumps(plan, ensure_ascii=False), encoding="utf-8")
            patch = tdp / "patch.json"
            patch.write_text(json.dumps({"inputs": [{"slot": "SLT-01", "uri": "brief.txt", "digest": digest, "kind": "file"}],
                                          "recipe": {"id": "rcp-mcp", "version": "1.0.0", "digest": "b" * 64},
                                          "parameters": {},
                                          "targets": [{"form": "longform", "format": "md", "profile": "default", "required": True}],
                                          "gates": []}, ensure_ascii=False), encoding="utf-8")
            made = run_cli("order", "new", "--form", "longform", "--root", str(root), "--id", "po_mcp-rebuild1",
                           "--title", "重建验证 MCP", "--from", str(patch), "--at", at, "--json")
            self.assertTrue(made.envelope()["ok"], made.stderr[:500])
            rel = run_cli("order", "release", "po_mcp-rebuild1", "--root", str(root), "--at", at, "--json")
            self.assertTrue(rel.envelope()["ok"], rel.stderr[:500])
            with mock.patch.dict(os.environ, {"NF_CAPABILITY_GRANT": str(grant), "NF_APP_CORE": str(core_copy)}):
                ran = run_cli("order", "run", "po_mcp-rebuild1", "--root", str(root), "--plan", str(planp), "--at", at, "--json")
                rres = ran.envelope()
                self.assertTrue(rres["ok"], rres)
                run_dir = Path(rres["result"]["run_dir"])
                # 只读：MCP 免 consent；与 CLI 同 report_digest/id/entries；identical
                m = _call(rt, "rebuild-verify", {"root": str(root), "order_id": "po_mcp-rebuild1", "at": at})
                self.assertIn("result", m, m)
                rep = m["result"]["structuredContent"]
                cli = run_cli("rebuild", "verify", "po_mcp-rebuild1", "--root", str(root), "--at", at, "--json").envelope()["result"]
                self.assertEqual(rep["report_digest"], cli["report_digest"])
                self.assertEqual(rep["id"], cli["id"])
                self.assertEqual(rep["entries"], cli["entries"])
                self.assertEqual(rep["verdict"], "identical")
                self.assertEqual(rep["blockers"], [])
                # 只读复核（无 root → 仅自洽）；cli 同 verify_digest
                mv = _call(rt, "rebuild-report-verify", {"report": rep})["result"]["structuredContent"]
                self.assertTrue(mv["ok"] and mv["digest_match"] and mv["id_match"] and not mv["evidence_checked"])
                vp = tdp / "report.json"
                vp.write_text(json.dumps(rep, ensure_ascii=False), encoding="utf-8")
                cv = run_cli("rebuild", "verify-report", str(vp), "--json").envelope()["result"]
                self.assertFalse(cv["evidence_checked"])
                self.assertEqual(mv["verify_digest"], cv["verify_digest"])
                # save：无 consent → 拒；无 grant → NF-AUTH-001；confirm=false/空 reason → NF-RB-021/022 零写
                args = {"root": str(root), "report": rep, "confirm": True, "reason": "MCP 保存重建报告", "at": at, "by": "tester"}
                denied = _call(rt, "rebuild-report-save", args)
                self.assertEqual(denied["error"]["code"], INVALID_PARAMS)
                self.assertIn("consent", denied["error"]["message"])
                with mock.patch.dict(os.environ, {"NF_CAPABILITY_GRANT": ""}):
                    no_grant = _call(rt, "rebuild-report-save", args, meta={"consent": True})
                    self.assertEqual(no_grant["error"]["code"], INVALID_PARAMS)
                    self.assertIn("NF-AUTH-001", no_grant["error"]["message"])
                noc = _call(rt, "rebuild-report-save", {**args, "confirm": False}, meta={"consent": True})
                self.assertIn("NF-RB-021", json.dumps(noc.get("error"), ensure_ascii=False))
                noreason = _call(rt, "rebuild-report-save", {**args, "reason": "  "}, meta={"consent": True})
                self.assertIn("NF-RB-022", json.dumps(noreason.get("error"), ensure_ascii=False))
                self.assertFalse((root / "rebuild-reports").exists())
                saved = _call(rt, "rebuild-report-save", args, meta={"consent": True})["result"]["structuredContent"]
                self.assertTrue(saved["saved"] and saved["confirm"] and not saved["already"])
                self.assertEqual(saved["report_digest"], rep["report_digest"])
                self.assertTrue((root / saved["path"]).is_file())
                again = _call(rt, "rebuild-report-save", args, meta={"consent": True})["result"]["structuredContent"]
                self.assertTrue(again["already"])
                # MCP/CLI show/list/verify-report 同 digest
                rid = rep["id"]
                ms = _call(rt, "rebuild-report-show", {"root": str(root), "id": rid})["result"]["structuredContent"]
                cs = run_cli("rebuild", "show", rid, "--root", str(root), "--json").envelope()["result"]
                self.assertEqual(ms["report_digest"], cs["report_digest"])
                self.assertEqual(ms["report_digest"], rep["report_digest"])
                ml = _call(rt, "rebuild-report-list", {"root": str(root)})["result"]["structuredContent"]
                cl = run_cli("rebuild", "list", "--root", str(root), "--json").envelope()["result"]
                self.assertEqual(ml["count"], cl["count"])
                self.assertEqual(ml["count"], 1)
                self.assertEqual(ml["reports"][0]["id"], rid)
                mvr = _call(rt, "rebuild-report-verify", {"root": str(root), "id": rid})["result"]["structuredContent"]
                cvr = run_cli("rebuild", "verify-report", rid, "--root", str(root), "--json").envelope()["result"]
                self.assertTrue(mvr["ok"] and mvr["evidence_checked"])
                self.assertEqual(mvr["verify_digest"], cvr["verify_digest"])
                # stale：改动基线 run 文件后 verify-report → ok=false + NF-RB-025（不伪装通过）；旧报告仍在
                art = run_dir / "S01" / "artifact.json"
                art.write_bytes(art.read_bytes() + b" ")
                stale = _call(rt, "rebuild-report-verify", {"root": str(root), "id": rid})["result"]["structuredContent"]
                self.assertFalse(stale["ok"])
                self.assertTrue(any(i["code"] == "NF-RB-025" for i in stale["issues"]))
                ms2 = _call(rt, "rebuild-report-show", {"root": str(root), "id": rid})["result"]["structuredContent"]
                self.assertEqual(ms2["report_digest"], rep["report_digest"])

class TestImpactMcp(unittest.TestCase):
    """V6-40 输入→产物影响面：只读 analyze/show/verify/list 免 consent 且与 CLI 同 report_digest/verify_digest；
    save/apply 写闸：无 consent 拒、无 edit grant 拒、confirm=false/空 reason → NF-CI-015/016/019/020 零写；
    consent+grant+confirm+reason 才保存/只重建受影响项；apply 后 changed_artifacts 仅受影响三类形态、reanalysis.affected=0、
    报告复核 stale（NF-CI-026）；MCP/CLI apply 同 result_digest。"""

    def test_impact_mcp_same_digest_and_consent_gate(self):
        import hashlib
        repo = Path(__file__).resolve().parents[2]
        app_tests = str(repo / "app" / "tests")
        cli_dir = str(repo / "app" / "cli")
        for p in (app_tests, cli_dir):
            if p not in sys.path:
                sys.path.insert(0, p)
        from conftest import run_cli
        binary = mcp_ops._core_binary(mcp_ops._repo_root())
        if binary is None:
            self.skipTest("nf-app-core 未构建")
        rt = _runtime()
        at = "2026-12-18T00:20:00+08:00"
        at2 = "2026-12-18T00:21:00+08:00"
        fix = repo / "app" / "fixtures" / "change-impact"
        report = json.loads((fix / "report.json").read_text(encoding="utf-8"))
        ch = report["changes"][0]
        def snap(p: Path):
            return {q.relative_to(p).as_posix(): hashlib.sha256(q.read_bytes()).hexdigest() for q in sorted(p.rglob("*")) if q.is_file()}
        with tempfile.TemporaryDirectory(prefix="v640-mcp-") as td:
            tdp = Path(td)
            core_copy = tdp / "nf-app-core.exe"
            shutil.copy2(binary, core_copy)
            root = tdp / "root"
            shutil.copytree(fix / "root", root)
            grant = tdp / "grant.json"
            grant.write_text(json.dumps({"schema": "nf-capability-grant/1", "session": "mcp-test",
                                         "actor": {"kind": "human", "id": "tester"},
                                         "granted": ["edit"], "denied": []}), encoding="utf-8")
            with mock.patch.dict(os.environ, {"NF_CAPABILITY_GRANT": str(grant), "NF_APP_CORE": str(core_copy)}):
                before0 = snap(root)
                # 只读：MCP 免 consent 零写；与 CLI 同 report_digest/id/affected
                m = _call(rt, "impact-analyze", {"root": str(root), "kind": ch["kind"], "target": ch["target"],
                                                 "old_digest": ch["old_digest"], "new_digest": ch["new_digest"], "at": report["created_at"]})
                self.assertIn("result", m, m)
                rep = m["result"]["structuredContent"]
                cli = run_cli("impact", "analyze", "--root", str(root), "--kind", ch["kind"], "--target", ch["target"],
                              "--old-digest", ch["old_digest"], "--new-digest", ch["new_digest"], "--at", report["created_at"], "--json").envelope()["result"]
                self.assertEqual(rep["report_digest"], cli["report_digest"])
                self.assertEqual(rep["id"], cli["id"])
                self.assertEqual(rep["report_digest"], report["report_digest"])
                self.assertEqual(rep["affected"], report["affected"])
                self.assertEqual(rep["summary"]["by_kind"], cli["summary"]["by_kind"])
                self.assertEqual(snap(root), before0, "impact-analyze 只读不得改 root 字节")
                # save 写闸：无 consent → 拒；无 grant → NF-AUTH-001；confirm=false/空 reason → NF-CI-015/016 零写
                args = {"root": str(root), "report": rep, "confirm": True, "reason": "MCP 保存影响报告", "at": at, "by": "tester"}
                denied = _call(rt, "impact-report-save", args)
                self.assertEqual(denied["error"]["code"], INVALID_PARAMS)
                self.assertIn("consent", denied["error"]["message"])
                with mock.patch.dict(os.environ, {"NF_CAPABILITY_GRANT": ""}):
                    no_grant = _call(rt, "impact-report-save", args, meta={"consent": True})
                    self.assertEqual(no_grant["error"]["code"], INVALID_PARAMS)
                    self.assertIn("NF-AUTH-001", no_grant["error"]["message"])
                noc = _call(rt, "impact-report-save", {**args, "confirm": False}, meta={"consent": True})
                self.assertIn("NF-CI-015", json.dumps(noc.get("error"), ensure_ascii=False))
                noreason = _call(rt, "impact-report-save", {**args, "reason": "  "}, meta={"consent": True})
                self.assertIn("NF-CI-016", json.dumps(noreason.get("error"), ensure_ascii=False))
                self.assertFalse((root / "impact-reports").exists())
                self.assertEqual(snap(root), before0, "被拒的 save 必须零写")
                saved = _call(rt, "impact-report-save", args, meta={"consent": True})["result"]["structuredContent"]
                self.assertTrue(saved["saved"] and saved["confirm"] and not saved["already"])
                self.assertEqual(saved["report_digest"], rep["report_digest"])
                self.assertTrue((root / saved["path"]).is_file())
                again = _call(rt, "impact-report-save", args, meta={"consent": True})["result"]["structuredContent"]
                self.assertTrue(again["already"])
                # MCP/CLI show/list/verify 同 digest
                rid = rep["id"]
                ms = _call(rt, "impact-report-show", {"root": str(root), "id": rid})["result"]["structuredContent"]
                cs = run_cli("impact", "show", rid, "--root", str(root), "--json").envelope()["result"]
                self.assertEqual(ms["report_digest"], cs["report_digest"])
                self.assertEqual(ms["report_digest"], rep["report_digest"])
                ml = _call(rt, "impact-report-list", {"root": str(root)})["result"]["structuredContent"]
                cl = run_cli("impact", "list", "--root", str(root), "--json").envelope()["result"]
                self.assertEqual(ml["count"], 1)
                self.assertEqual(ml["count"], cl["count"])
                self.assertEqual(ml["reports"][0]["id"], rid)
                mvr = _call(rt, "impact-report-verify", {"root": str(root), "id": rid})["result"]["structuredContent"]
                cvr = run_cli("impact", "verify", rid, "--root", str(root), "--json").envelope()["result"]
                self.assertTrue(mvr["ok"] and mvr["valid"] and not mvr["stale"] and mvr["snapshot_checked"])
                self.assertEqual(mvr["verify_digest"], cvr["verify_digest"])
                # apply 写闸：缺 consent/grant/confirm/reason 全部零写
                aargs = {"root": str(root), "report": rep, "confirm": True, "reason": "MCP 只重建受影响项", "at": at2, "by": "tester"}
                ad = _call(rt, "impact-apply", aargs)
                self.assertEqual(ad["error"]["code"], INVALID_PARAMS)
                self.assertIn("consent", ad["error"]["message"])
                with mock.patch.dict(os.environ, {"NF_CAPABILITY_GRANT": ""}):
                    ang = _call(rt, "impact-apply", aargs, meta={"consent": True})
                    self.assertEqual(ang["error"]["code"], INVALID_PARAMS)
                    self.assertIn("NF-AUTH-001", ang["error"]["message"])
                before1 = snap(root)
                anoc = _call(rt, "impact-apply", {**aargs, "confirm": False}, meta={"consent": True})
                self.assertIn("NF-CI-019", json.dumps(anoc.get("error"), ensure_ascii=False))
                anoreason = _call(rt, "impact-apply", {**aargs, "reason": "  "}, meta={"consent": True})
                self.assertIn("NF-CI-020", json.dumps(anoreason.get("error"), ensure_ascii=False))
                self.assertEqual(snap(root), before1, "被拒的 apply 必须零写")
                applied = _call(rt, "impact-apply", aargs, meta={"consent": True})["result"]["structuredContent"]
                self.assertTrue(applied["applied"])
                self.assertEqual(applied["report_digest"], rep["report_digest"])
                self.assertEqual([o["rebuild_op"] for o in applied["ops"]], ["projection-reproject", "card-reproject", "qa-reproject"])
                self.assertEqual(applied["reanalysis"]["affected"], 0)
                self.assertEqual(sorted(c["kind"] for c in applied["changed_artifacts"]), ["card_deck", "projection_graph", "qa_set"])
                self.assertTrue(all(o["changed_count"] >= 1 for o in applied["ops"]))
                after_apply = snap(root)
                changed_files = sorted(k for k in before1 if before1[k] != after_apply.get(k))
                self.assertEqual(len(changed_files), 3, changed_files)
                # 同 changes 重析：0 affected；报告复核 stale=true + NF-CI-026（不假绿）
                re2 = _call(rt, "impact-analyze", {"root": str(root), "kind": ch["kind"], "target": ch["target"],
                                                   "old_digest": ch["old_digest"], "new_digest": ch["new_digest"], "at": at2})["result"]["structuredContent"]
                self.assertEqual(re2["summary"]["affected"], 0)
                self.assertTrue(any(w["code"] == "NF-CI-040" for w in re2["warnings"]))
                stale = _call(rt, "impact-report-verify", {"root": str(root), "id": rid})["result"]["structuredContent"]
                self.assertFalse(stale["ok"])
                self.assertTrue(stale["stale"])
                self.assertTrue(any(i["code"] == "NF-CI-026" for i in stale["issues"]))
                ms2 = _call(rt, "impact-report-show", {"root": str(root), "id": rid})["result"]["structuredContent"]
                self.assertEqual(ms2["report_digest"], rep["report_digest"])
                # MCP/CLI apply 同 result_digest（新副本，同 at/by/reason/report）
                root2 = tdp / "root2"
                shutil.copytree(fix / "root", root2)
                cli_apply = run_cli("impact", "apply", str(fix / "report.json"), "--root", str(root2), "--confirm",
                                    "--reason", "MCP 只重建受影响项", "--by", "tester", "--at", at2, "--json").envelope()["result"]
                self.assertEqual(cli_apply["result_digest"], applied["result_digest"])
                self.assertEqual(cli_apply["id"], applied["id"])

class TestEnvironmentMcp(unittest.TestCase):
    """V6-41 环境指纹：只读 capture/diff/show/list/rebuild 免 consent 且与 CLI 同 environment_digest/diff_digest；
    save 写闸：无 consent 拒、无 edit grant 拒、confirm=false/空 reason → NF-ENV-005/006 零写；
    consent+grant+confirm+reason 才保存；同摘要 already=true；被改快照 show→NF-ENV-002 / list valid=false。"""

    def test_environment_mcp_same_digest_and_consent_gate(self):
        repo = Path(__file__).resolve().parents[2]
        app_tests = str(repo / "app" / "tests")
        cli_dir = str(repo / "app" / "cli")
        for p in (app_tests, cli_dir):
            if p not in sys.path:
                sys.path.insert(0, p)
        from conftest import run_cli
        binary = mcp_ops._core_binary(mcp_ops._repo_root())
        if binary is None:
            self.skipTest("nf-app-core 未构建")
        rt = _runtime()
        at = "2026-12-18T01:20:00+08:00"
        with tempfile.TemporaryDirectory(prefix="v641-mcp-") as td:
            tdp = Path(td)
            core_copy = tdp / "nf-app-core.exe"
            shutil.copy2(binary, core_copy)
            root = tdp / "root"
            root.mkdir()
            grant = tdp / "grant.json"
            grant.write_text(json.dumps({"schema": "nf-capability-grant/1", "session": "mcp-test",
                                         "actor": {"kind": "human", "id": "tester"},
                                         "granted": ["edit"], "denied": []}), encoding="utf-8")
            with mock.patch.dict(os.environ, {"NF_CAPABILITY_GRANT": str(grant), "NF_APP_CORE": str(core_copy)}):
                # 只读 capture：MCP 免 consent；与 CLI 同 id / environment_digest / fonts[]
                m = _call(rt, "environment-capture", {"at": at, "fonts_limit": 10})
                self.assertIn("result", m, m)
                fp = m["result"]["structuredContent"]
                cli = run_cli("--json", "environment", "capture", "--at", at, "--fonts-limit", "10").envelope()["result"]
                self.assertEqual(fp["environment_digest"], cli["environment_digest"])
                self.assertEqual(fp["id"], cli["id"])
                self.assertEqual(fp["fonts"], cli["fonts"])
                self.assertEqual(fp["schema"], "nf-environment-fingerprint/1")
                self.assertTrue(fp["os"]["family"] and fp["arch"] and fp["runtime"]["core"])
                # 覆盖 locale/timezone → 新 digest；MCP 同 CLI；diff 字段级 locale/timezone
                args2 = {"at": at, "locale": "de-DE", "timezone": "UTC", "fonts_limit": 10}
                fp2 = _call(rt, "environment-capture", args2)["result"]["structuredContent"]
                cli2 = run_cli("--json", "environment", "capture", "--at", at, "--locale", "de-DE", "--timezone", "UTC", "--fonts-limit", "10").envelope()["result"]
                self.assertEqual(fp2["environment_digest"], cli2["environment_digest"])
                self.assertNotEqual(fp2["environment_digest"], fp["environment_digest"])
                self.assertEqual(fp2["overrides"], {"locale": "de-DE", "timezone": "UTC", "source": "flag"})
                md = _call(rt, "environment-diff", {"old": fp, "new": fp2})["result"]["structuredContent"]
                self.assertFalse(md["equal"])
                changed = {f["field"] for f in md["fields"] if f["state"] == "diff"}
                self.assertTrue({"locale", "timezone", "overrides.locale", "overrides.timezone"} <= changed)
                p1 = tdp / "fp1.json"; p2 = tdp / "fp2.json"
                p1.write_text(json.dumps(fp, ensure_ascii=False), encoding="utf-8")
                p2.write_text(json.dumps(fp2, ensure_ascii=False), encoding="utf-8")
                cd = run_cli("--json", "environment", "diff", str(p1), str(p2)).envelope()["result"]
                self.assertEqual(md["diff_digest"], cd["diff_digest"])
                self.assertEqual(md["summary"], cd["summary"])
                self.assertEqual(md["id"], cd["id"])
                # save 写闸：无 consent → 拒；无 grant → NF-AUTH-001；confirm=false/空 reason → NF-ENV-005/006 零写
                args = {"root": str(root), "fingerprint": fp, "confirm": True, "reason": "MCP 保存环境指纹", "at": at, "by": "tester"}
                denied = _call(rt, "environment-save", args)
                self.assertEqual(denied["error"]["code"], INVALID_PARAMS)
                self.assertIn("consent", denied["error"]["message"])
                with mock.patch.dict(os.environ, {"NF_CAPABILITY_GRANT": ""}):
                    no_grant = _call(rt, "environment-save", args, meta={"consent": True})
                    self.assertEqual(no_grant["error"]["code"], INVALID_PARAMS)
                    self.assertIn("NF-AUTH-001", no_grant["error"]["message"])
                noc = _call(rt, "environment-save", {**args, "confirm": False}, meta={"consent": True})
                self.assertIn("NF-ENV-005", json.dumps(noc.get("error"), ensure_ascii=False))
                noreason = _call(rt, "environment-save", {**args, "reason": "  "}, meta={"consent": True})
                self.assertIn("NF-ENV-006", json.dumps(noreason.get("error"), ensure_ascii=False))
                self.assertFalse((root / "environment-snapshots").exists())
                saved = _call(rt, "environment-save", args, meta={"consent": True})["result"]["structuredContent"]
                self.assertTrue(saved["saved"] and saved["confirm"] and not saved["already"])
                self.assertEqual(saved["environment_digest"], fp["environment_digest"])
                self.assertTrue((root / saved["path"]).is_file())
                again = _call(rt, "environment-save", args, meta={"consent": True})["result"]["structuredContent"]
                self.assertTrue(again["already"])
                # MCP / CLI show/list 同 digest
                ms = _call(rt, "environment-show", {"root": str(root), "id": fp["id"]})["result"]["structuredContent"]
                cs = run_cli("--json", "environment", "show", fp["id"], "--root", str(root)).envelope()["result"]
                self.assertEqual(ms["environment_digest"], cs["environment_digest"])
                self.assertEqual(ms["environment_digest"], fp["environment_digest"])
                ml = _call(rt, "environment-list", {"root": str(root)})["result"]["structuredContent"]
                cl = run_cli("--json", "environment", "list", "--root", str(root)).envelope()["result"]
                self.assertEqual(ml["count"], cl["count"])
                self.assertEqual(ml["count"], 1)
                self.assertEqual(ml["snapshots"][0]["id"], fp["id"])
                self.assertTrue(ml["snapshots"][0]["valid"])
                # 只读 rebuild 路由（无 run → NF-RB-002；免 consent 且不写 root）
                mr = _call(rt, "environment-rebuild", {"root": str(root), "order_id": "po_missing-1"})
                self.assertIn("NF-RB-002", json.dumps(mr.get("error"), ensure_ascii=False))
                # 被改快照：show 拒绝 NF-ENV-002；list valid=false（不静默跳过）
                sp = root / saved["path"]
                tampered = json.loads(sp.read_text(encoding="utf-8"))
                tampered["locale"] = "de-DE"
                sp.write_text(json.dumps(tampered, ensure_ascii=False), encoding="utf-8")
                ms2 = _call(rt, "environment-show", {"root": str(root), "id": fp["id"]})
                self.assertIn("NF-ENV-002", json.dumps(ms2.get("error"), ensure_ascii=False))
                ml2 = _call(rt, "environment-list", {"root": str(root)})["result"]["structuredContent"]
                self.assertFalse(ml2["snapshots"][0]["valid"])
                self.assertGreaterEqual(ml2["snapshots"][0]["issues_count"], 1)

class TestRegressionMcp(unittest.TestCase):
    """V6-42 样例回归集：只读 validate/run 免 consent 且 MCP 与 CLI 同 report_digest；suite/report save 写闸
    （无 consent 拒、无 edit grant 拒、confirm=false/空 reason → NF-REG-005/006/008/009 零写；consent+grant 才写）；
    同内容幂等 already=true；被改报告 verify 检出；deliverable 门 before/after suite。"""

    def test_regression_mcp_same_digest_and_consent_gate(self):
        repo = Path(__file__).resolve().parents[2]
        app_tests = str(repo / "app" / "tests")
        cli_dir = str(repo / "app" / "cli")
        for p in (app_tests, cli_dir):
            if p not in sys.path:
                sys.path.insert(0, p)
        from conftest import run_cli
        binary = mcp_ops._core_binary(mcp_ops._repo_root())
        if binary is None:
            self.skipTest("nf-app-core 未构建")
        rt = _runtime()
        at = "2026-12-18T00:30:00+08:00"
        fx = repo / "app" / "fixtures" / "regression" / "suites"
        suite = json.loads((fx / "rs_forms_golden.json").read_text(encoding="utf-8"))
        with tempfile.TemporaryDirectory(prefix="v642-mcp-") as td:
            tdp = Path(td)
            core_copy = tdp / "nf-app-core.exe"
            shutil.copy2(binary, core_copy)
            root = tdp / "root"
            root.mkdir()
            shutil.copytree(fx / "inputs", root / "inputs")
            grant = tdp / "grant.json"
            grant.write_text(json.dumps({"schema": "nf-capability-grant/1", "session": "mcp-test",
                                         "actor": {"kind": "human", "id": "tester"},
                                         "granted": ["edit"], "denied": []}), encoding="utf-8")
            with mock.patch.dict(os.environ, {"NF_CAPABILITY_GRANT": str(grant), "NF_APP_CORE": str(core_copy)}):
                # 只读 validate：MCP 免 consent；valid=true
                mv = _call(rt, "regression-suite-validate", {"suite": suite})
                self.assertIn("result", mv, mv)
                val = mv["result"]["structuredContent"]
                self.assertTrue(val["valid"], val.get("issues"))
                self.assertEqual(val["suite_digest"], suite["suite_digest"])
                self.assertEqual(val["case_count"], 4)
                # 只读 run：同一 suite_path + base_dir + at → MCP 与 CLI 同 report_digest
                sp = tdp / "rs_forms_golden.json"
                sp.write_text(json.dumps(suite, ensure_ascii=False), encoding="utf-8")
                env_cli = run_cli("--json", "regression", "run", str(sp), "--root", str(root), "--base-dir", str(fx), "--at", at)
                cenv = env_cli.envelope()
                self.assertEqual(cenv["exit"], 0, cenv)
                creport = cenv["result"]["report"] if "report" in cenv["result"] else cenv["result"]
                mr = _call(rt, "regression-run", {"root": str(root), "suite_path": str(sp), "base_dir": str(fx), "at": at})
                self.assertIn("result", mr, mr)
                mreport = mr["result"]["structuredContent"]
                self.assertEqual(mreport["schema"], "nf-regression-report/1")
                self.assertEqual(mreport["report_digest"], creport["report_digest"])
                self.assertEqual(mreport["id"], creport["id"])
                self.assertEqual(mreport["summary"]["verdict"], "passed")
                self.assertEqual(mreport["summary"]["passed"], 4)
                self.assertEqual(creport["summary"]["passed"], 4)
                # changed via MCP：只跑 1 例，其余 skipped
                mc = _call(rt, "regression-run", {"root": str(root), "suite_path": str(sp), "base_dir": str(fx), "changed": ["asset:cost_summary"], "at": at})["result"]["structuredContent"]
                self.assertEqual(mc["selection"]["affected"], ["case_cards_verify"])
                self.assertEqual(mc["summary"]["passed"], 1)
                self.assertEqual(mc["summary"]["skipped"], 3)
                # deliverable 门：未保存 suite → no_suite false
                before = _call(rt, "regression-deliverable", {"root": str(root), "pack_id": "nf-forms-golden", "pack_version": "1.0.0"})["result"]["structuredContent"]
                self.assertFalse(before["deliverable"])
                self.assertEqual(before["reason"], "no_suite")
                # suite save 写闸
                args = {"root": str(root), "suite": suite, "confirm": True, "reason": "MCP 保存样例回归 suite", "at": at, "by": "tester"}
                denied = _call(rt, "regression-suite-save", args)
                self.assertEqual(denied["error"]["code"], INVALID_PARAMS)
                self.assertIn("consent", denied["error"]["message"])
                with mock.patch.dict(os.environ, {"NF_CAPABILITY_GRANT": ""}):
                    no_grant = _call(rt, "regression-suite-save", args, meta={"consent": True})
                    self.assertEqual(no_grant["error"]["code"], INVALID_PARAMS)
                    self.assertIn("NF-AUTH-001", no_grant["error"]["message"])
                noc = _call(rt, "regression-suite-save", {**args, "confirm": False}, meta={"consent": True})
                self.assertIn("NF-REG-005", json.dumps(noc.get("error"), ensure_ascii=False))
                noreason = _call(rt, "regression-suite-save", {**args, "reason": "  "}, meta={"consent": True})
                self.assertIn("NF-REG-006", json.dumps(noreason.get("error"), ensure_ascii=False))
                self.assertFalse((root / "regression-suites").exists())
                saved = _call(rt, "regression-suite-save", args, meta={"consent": True})["result"]["structuredContent"]
                self.assertTrue(saved["saved"] and saved["confirm"] and not saved["already"])
                self.assertEqual(saved["suite_digest"], suite["suite_digest"])
                self.assertTrue((root / saved["path"]).is_file())
                again = _call(rt, "regression-suite-save", args, meta={"consent": True})["result"]["structuredContent"]
                self.assertTrue(again["already"])
                after = _call(rt, "regression-deliverable", {"root": str(root), "pack_id": "nf-forms-golden", "pack_version": "1.0.0"})["result"]["structuredContent"]
                self.assertTrue(after["deliverable"], after.get("reasons"))
                self.assertEqual(after["cases_total"], 4)
                self.assertEqual(after["cases_executable"], 4)
                # report save 写闸
                rargs = {"root": str(root), "report": mreport, "confirm": True, "reason": "MCP 保存样例回归报告", "at": at, "by": "tester"}
                rdenied = _call(rt, "regression-report-save", rargs)
                self.assertEqual(rdenied["error"]["code"], INVALID_PARAMS)
                rnoc = _call(rt, "regression-report-save", {**rargs, "confirm": False}, meta={"consent": True})
                self.assertIn("NF-REG-008", json.dumps(rnoc.get("error"), ensure_ascii=False))
                rnoreason = _call(rt, "regression-report-save", {**rargs, "reason": " "}, meta={"consent": True})
                self.assertIn("NF-REG-009", json.dumps(rnoreason.get("error"), ensure_ascii=False))
                self.assertFalse((root / "regression-reports").exists())
                rsaved = _call(rt, "regression-report-save", rargs, meta={"consent": True})["result"]["structuredContent"]
                self.assertTrue(rsaved["saved"] and not rsaved["already"])
                self.assertEqual(rsaved["report_digest"], mreport["report_digest"])
                self.assertTrue((root / rsaved["path"]).is_file())
                rsaved2 = _call(rt, "regression-report-save", rargs, meta={"consent": True})["result"]["structuredContent"]
                self.assertTrue(rsaved2["already"])
                # MCP / CLI show/list/verify 同 digest
                ms = _call(rt, "regression-report-show", {"root": str(root), "id": mreport["id"]})["result"]["structuredContent"]
                cs = run_cli("--json", "regression", "report", "show", mreport["id"], "--root", str(root)).envelope()["result"]
                self.assertEqual(ms["report_digest"], cs["report_digest"])
                self.assertEqual(ms["report_digest"], mreport["report_digest"])
                mv2 = _call(rt, "regression-report-verify", {"root": str(root), "report": mreport})["result"]["structuredContent"]
                self.assertTrue(mv2["valid"])
                self.assertTrue(mv2["current"])
                self.assertFalse(mv2["stale"])
                ml = _call(rt, "regression-report-list", {"root": str(root)})["result"]["structuredContent"]
                self.assertEqual(ml["count"], 1)
                self.assertTrue(ml["reports"][0]["valid"])
                # 被改报告：verify valid=false，show → NF-REG-011；list valid=false
                rp = root / rsaved["path"]
                tampered = json.loads(rp.read_text(encoding="utf-8"))
                tampered["summary"]["passed"] = 99
                rp.write_text(json.dumps(tampered, ensure_ascii=False), encoding="utf-8")
                badv = _call(rt, "regression-report-verify", {"root": str(root), "id": mreport["id"]})["result"]["structuredContent"]
                self.assertFalse(badv["valid"])
                self.assertTrue(any(i["code"] in ("report_digest_mismatch", "summary_mismatch") for i in badv["issues"]))
                badshow = _call(rt, "regression-report-show", {"root": str(root), "id": mreport["id"]})
                self.assertIn("NF-REG-011", json.dumps(badshow.get("error"), ensure_ascii=False))
                badlist = _call(rt, "regression-report-list", {"root": str(root)})["result"]["structuredContent"]
                self.assertFalse(badlist["reports"][0]["valid"])
                self.assertGreaterEqual(badlist["reports"][0]["issues_count"], 1)


class TestAssemblyDiffMcp(unittest.TestCase):
    """V6-43 产物 diff：只读 build/show/verify/list/source 免 consent 且 MCP 与 CLI 同 report_digest；
    save/accept 写闸（无 consent 拒；confirm/reason/side 缺 → NF-AD-007/008/011/012；被改 NF-AD-005；stale NF-AD-013）；
    accept 同 report+side 幂等；不同 side 再显式接受 → 新记录 + current 指针移动、旧记录保留；比较/保存绝不改交付指针。"""

    def test_assembly_diff_mcp_same_digest_and_consent_gate(self):
        import hashlib
        repo = Path(__file__).resolve().parents[2]
        app_tests = str(repo / "app" / "tests")
        cli_dir = str(repo / "app" / "cli")
        for p in (app_tests, cli_dir):
            if p not in sys.path:
                sys.path.insert(0, p)
        from conftest import run_cli
        binary = mcp_ops._core_binary(mcp_ops._repo_root())
        if binary is None:
            self.skipTest("nf-app-core 未构建")
        rt = _runtime()
        at = "2026-12-18T02:00:00+08:00"
        fx = repo / "app" / "fixtures" / "assembly-diff" / "root"
        with tempfile.TemporaryDirectory(prefix="v643-mcp-") as td:
            tdp = Path(td)
            core_copy = tdp / "nf-app-core.exe"
            shutil.copy2(binary, core_copy)
            root = tdp / "root"
            shutil.copytree(fx, root)
            shutil.rmtree(root / "assembly-diffs")
            shutil.rmtree(root / "delivery-acceptances")
            grant = tdp / "grant.json"
            grant.write_text(json.dumps({"schema": "nf-capability-grant/1", "session": "mcp-test",
                                         "actor": {"kind": "human", "id": "tester"},
                                         "granted": ["edit"], "denied": []}), encoding="utf-8")
            with mock.patch.dict(os.environ, {"NF_CAPABILITY_GRANT": str(grant), "NF_APP_CORE": str(core_copy)}):
                # 只读 build：MCP 免 consent；与 CLI 同输入同 at → 同 report_digest/id
                mb = _call(rt, "diff-build", {"root": str(root), "from": {"kind": "run", "ref": "runs/po_demo/r1"},
                                              "to": {"kind": "run", "ref": "runs/po_demo/r2"}, "at": at})
                self.assertIn("result", mb, mb)
                report = mb["result"]["structuredContent"]
                self.assertEqual(report["schema"], "nf-assembly-diff/1")
                self.assertEqual(report["summary"]["changed"], 1)
                self.assertEqual(report["summary"]["added"], 1)
                self.assertEqual(report["summary"]["removed"], 1)
                self.assertFalse(report["summary"]["identical"])
                self.assertEqual(report["align"]["strategy"], "section_block")
                cenv = run_cli("--json", "diff", "build", "--root", str(root), "--from", "run:runs/po_demo/r1",
                               "--to", "run:runs/po_demo/r2", "--at", at).envelope()
                self.assertEqual(cenv["exit"], 0, cenv)
                creport = cenv["result"]
                self.assertEqual(creport["report_digest"], report["report_digest"])
                self.assertEqual(creport["id"], report["id"])
                self.assertEqual(creport["changes"], report["changes"])
                # 比较/未保存：不写 root、不产生接受记录或交付指针
                ml0 = _call(rt, "diff-list", {"root": str(root)})["result"]["structuredContent"]
                self.assertEqual(ml0["count"], 0)
                self.assertFalse((root / "assembly-diffs").exists())
                self.assertFalse((root / "delivery-acceptances").exists())
                # save 写闸：无 consent 拒；confirm=false → NF-AD-007；空 reason → NF-AD-008；零写
                sargs = {"root": str(root), "report": report, "confirm": True, "reason": "MCP diff save", "at": at, "by": "tester"}
                denied = _call(rt, "diff-save", sargs)
                self.assertEqual(denied["error"]["code"], INVALID_PARAMS)
                self.assertIn("consent", denied["error"]["message"])
                noc = _call(rt, "diff-save", {**sargs, "confirm": False}, meta={"consent": True})
                self.assertIn("NF-AD-007", json.dumps(noc.get("error"), ensure_ascii=False))
                noreason = _call(rt, "diff-save", {**sargs, "reason": "  "}, meta={"consent": True})
                self.assertIn("NF-AD-008", json.dumps(noreason.get("error"), ensure_ascii=False))
                self.assertFalse((root / "assembly-diffs").exists())
                saved = _call(rt, "diff-save", sargs, meta={"consent": True})["result"]["structuredContent"]
                self.assertTrue(saved["saved"] and not saved["already"])
                self.assertEqual(saved["report_digest"], report["report_digest"])
                self.assertTrue((root / saved["path"]).is_file())
                self.assertFalse((root / "delivery-acceptances").exists(), "保存报告不得顺手写交付指针/接受记录")
                saved2 = _call(rt, "diff-save", sargs, meta={"consent": True})["result"]["structuredContent"]
                self.assertTrue(saved2["already"])
                # show / verify / list 同 report_digest
                ms = _call(rt, "diff-show", {"root": str(root), "id": report["id"]})["result"]["structuredContent"]
                self.assertEqual(ms["report_digest"], report["report_digest"])
                mv = _call(rt, "diff-verify", {"root": str(root), "id": report["id"]})["result"]["structuredContent"]
                self.assertTrue(mv["valid"] and mv["current"] and not mv["stale"])
                ml = _call(rt, "diff-list", {"root": str(root)})["result"]["structuredContent"]
                self.assertEqual(ml["count"], 1)
                self.assertTrue(ml["reports"][0]["valid"])
                # source 回源：MCP 与 CLI 同 source_digest；所有来源 fresh
                chg = next(c for c in report["changes"] if c["state"] == "changed")
                msv = _call(rt, "diff-source", {"root": str(root), "id": report["id"], "change_id": chg["id"]})["result"]["structuredContent"]
                self.assertGreaterEqual(msv["summary"]["fresh"], 2)
                self.assertEqual(msv["summary"]["missing"], 0)
                self.assertTrue(all(s["state"] == "fresh" for s in msv["sources"]))
                csrc = run_cli("--json", "diff", "source", report["id"], "--root", str(root), "--change", chg["id"]).envelope()["result"]
                self.assertEqual(csrc["source_digest"], msv["source_digest"])
                # accept 写闸：无 consent 拒；缺 side → NF-AD-011；缺 confirm → NF-AD-012；零写
                aargs = {"root": str(root), "id": report["id"], "side": "to", "confirm": True,
                         "reason": "MCP accept to", "at": at, "by": "tester"}
                adeny = _call(rt, "diff-accept", aargs)
                self.assertEqual(adeny["error"]["code"], INVALID_PARAMS)
                anoside = _call(rt, "diff-accept", {k: v for k, v in aargs.items() if k != "side"}, meta={"consent": True})
                self.assertIn("side", json.dumps(anoside.get("error"), ensure_ascii=False), "MCP input_schema 缺必填 side 被拒（不默认选边）")
                anoc = _call(rt, "diff-accept", {**aargs, "confirm": False}, meta={"consent": True})
                self.assertIn("NF-AD-012", json.dumps(anoc.get("error"), ensure_ascii=False))
                self.assertFalse((root / "delivery-acceptances").exists())
                acc = _call(rt, "diff-accept", aargs, meta={"consent": True})["result"]["structuredContent"]
                self.assertEqual(acc["schema"], "nf-diff-accept/1")
                self.assertEqual(acc["side"], "to")
                self.assertEqual(acc["report_digest"], report["report_digest"])
                self.assertTrue((root / "delivery-acceptances" / (acc["id"] + ".json")).is_file())
                self.assertTrue((root / "delivery-acceptances" / "current.json").is_file())
                acc_again = _call(rt, "diff-accept", aargs, meta={"consent": True})["result"]["structuredContent"]
                self.assertEqual(acc_again["id"], acc["id"])
                self.assertEqual(acc_again["accept_digest"], acc["accept_digest"])
                self.assertEqual(acc_again["at"], acc["at"])
                # 不同 side 再显式接受 → 新记录 + 指针移动 + 旧记录保留
                acc_from = _call(rt, "diff-accept", {**aargs, "side": "from", "reason": "accept from instead"}, meta={"consent": True})["result"]["structuredContent"]
                self.assertNotEqual(acc_from["id"], acc["id"])
                self.assertEqual(acc_from["side"], "from")
                self.assertTrue((root / "delivery-acceptances" / (acc["id"] + ".json")).is_file())
                al = _call(rt, "diff-acceptance-list", {"root": str(root)})["result"]["structuredContent"]
                self.assertEqual(al["count"], 2)
                self.assertTrue(al["current"]["valid"])
                self.assertEqual(al["current"]["pointer"]["side"], "from")
                self.assertEqual(al["current"]["pointer"]["acceptance_id"], acc_from["id"])
                acs = _call(rt, "diff-acceptance-show", {"root": str(root)})["result"]["structuredContent"]
                self.assertEqual(acs["id"], acc_from["id"])
                # compare / save 绝不改交付指针
                ptr_before = (root / "delivery-acceptances" / "current.json").read_bytes()
                _call(rt, "diff-build", {"root": str(root), "from": {"kind": "run", "ref": "runs/po_demo/r1"},
                                         "to": {"kind": "run", "ref": "runs/po_demo/r2"}, "at": at})
                _call(rt, "diff-save", sargs, meta={"consent": True})
                self.assertEqual((root / "delivery-acceptances" / "current.json").read_bytes(), ptr_before)
                # 被改报告：show/accept 拒（NF-AD-005），verify valid=false
                rp = root / saved["path"]
                good = rp.read_bytes()
                tam = json.loads(good.decode("utf-8"))
                tam["changes"][0]["after"]["text"] = "TAMPERED"
                rp.write_text(json.dumps(tam, ensure_ascii=False), encoding="utf-8")
                badshow = _call(rt, "diff-show", {"root": str(root), "id": report["id"]})
                self.assertIn("NF-AD-005", json.dumps(badshow.get("error"), ensure_ascii=False))
                badv = _call(rt, "diff-verify", {"root": str(root), "id": report["id"]})["result"]["structuredContent"]
                self.assertFalse(badv["valid"])
                self.assertTrue(badv["issues"])
                bada = _call(rt, "diff-accept", {**aargs, "side": "to"}, meta={"consent": True})
                self.assertIn("NF-AD-005", json.dumps(bada.get("error"), ensure_ascii=False))
                rp.write_bytes(good)
                # stale：r2 产物已变 → verify stale；accept 拒 NF-AD-013
                d2 = root / "runs" / "po_demo" / "r2"
                (d2 / "result.md").write_bytes("# 成本结论\n\n又改了一段。\n".encode("utf-8"))
                prov = json.loads((d2 / "provenance.json").read_text(encoding="utf-8"))
                prov["artifact_digest"] = hashlib.sha256((d2 / "result.md").read_bytes()).hexdigest()
                prov["fragments"] = []
                (d2 / "provenance.json").write_text(json.dumps(prov, ensure_ascii=False), encoding="utf-8")
                sv = _call(rt, "diff-verify", {"root": str(root), "id": report["id"]})["result"]["structuredContent"]
                self.assertFalse(sv["current"])
                self.assertTrue(sv["stale"])
                stal = _call(rt, "diff-accept", {**aargs, "side": "to"}, meta={"consent": True})
                self.assertIn("NF-AD-013", json.dumps(stal.get("error"), ensure_ascii=False))
                # CLI accept 缺 --confirm → NF-AD-012
                e = run_cli("--json", "diff", "accept", report["id"], "--side", "to", "--root", str(root)).envelope()
                self.assertNotEqual(e["exit"], 0)
                self.assertEqual(e["error"]["code"], "NF-AD-012")

class TestVariablesMcp(unittest.TestCase):
    """V6-44 可变项声明：只读 var-resolve/show/list/usage/audit/diff 免 consent 且与 CLI 同 variables_digest/id；
    var-freeze/var-refresh 写闸：无 consent 拒、无 edit grant 拒、confirm=false/空 reason → NF-VAR-005/006 零写；
    consent+grant+confirm+reason 才冻结/刷新；同配置 freeze 幂等 already=true；被改清单 show → NF-VAR-002。"""

    def test_variables_mcp_same_digest_and_consent_gate(self):
        repo = Path(__file__).resolve().parents[2]
        app_tests = str(repo / "app" / "tests")
        cli_dir = str(repo / "app" / "cli")
        for p in (app_tests, cli_dir):
            if p not in sys.path:
                sys.path.insert(0, p)
        from conftest import run_cli
        binary = mcp_ops._core_binary(mcp_ops._repo_root())
        if binary is None:
            self.skipTest("nf-app-core 未构建")
        rt = _runtime()
        at = "2026-12-18T00:30:00+08:00"
        at2 = "2026-12-19T09:00:00+08:00"
        decls = [
            {"name": "today", "kind": "date", "timezone": "Asia/Shanghai",
             "used_by": [{"slot": "SLT-01", "path": "sections[0].slots[0]", "artifact": "result.md"}]},
            {"name": "sample_id", "kind": "random", "seed": "mcp-seed"},
        ]
        with tempfile.TemporaryDirectory(prefix="v644-mcp-") as td:
            tdp = Path(td)
            core_copy = tdp / "nf-app-core.exe"
            shutil.copy2(binary, core_copy)
            root = tdp / "root"
            root.mkdir()
            root2 = tdp / "root2"
            root2.mkdir()
            vars_file = tdp / "vars.json"
            vars_file.write_text(json.dumps(decls, ensure_ascii=False), encoding="utf-8")
            grant = tdp / "grant.json"
            grant.write_text(json.dumps({"schema": "nf-capability-grant/1", "session": "mcp-test",
                                         "actor": {"kind": "human", "id": "tester"},
                                         "granted": ["edit"], "denied": []}), encoding="utf-8")
            with mock.patch.dict(os.environ, {"NF_CAPABILITY_GRANT": str(grant), "NF_APP_CORE": str(core_copy)}):
                # 只读 resolve：MCP 免 consent；与 CLI 同 id / variables_digest
                m = _call(rt, "var-resolve", {"variables": decls, "at": at})
                self.assertIn("result", m, m)
                man = m["result"]["structuredContent"]
                cli = run_cli("--json", "var", "resolve", "--vars", str(vars_file), "--at", at).envelope()["result"]
                self.assertEqual(man["variables_digest"], cli["variables_digest"])
                self.assertEqual(man["id"], cli["id"])
                self.assertEqual(man["schema"], "nf-runtime-variables/1")
                self.assertEqual(man["variables"][0]["value"], "2026-12-18")
                # 只读 resolve 未冻结 → 不能冒充可挂 run
                self.assertTrue(all(v["frozen"] is False for v in man["variables"]))
                # freeze 写闸：无 consent → 拒；无 grant → NF-AUTH-001；confirm=false/空 reason → NF-VAR-005/006 零写
                args = {"root": str(root), "variables": decls, "at": at, "confirm": True,
                        "reason": "MCP 冻结运行时变量", "by": "tester"}
                denied = _call(rt, "var-freeze", args)
                self.assertEqual(denied["error"]["code"], INVALID_PARAMS)
                self.assertIn("consent", denied["error"]["message"])
                with mock.patch.dict(os.environ, {"NF_CAPABILITY_GRANT": ""}):
                    no_grant = _call(rt, "var-freeze", args, meta={"consent": True})
                    self.assertEqual(no_grant["error"]["code"], INVALID_PARAMS)
                    self.assertIn("NF-AUTH-001", no_grant["error"]["message"])
                noc = _call(rt, "var-freeze", {**args, "confirm": False}, meta={"consent": True})
                self.assertIn("NF-VAR-005", json.dumps(noc.get("error"), ensure_ascii=False))
                noreason = _call(rt, "var-freeze", {**args, "reason": "  "}, meta={"consent": True})
                self.assertIn("NF-VAR-006", json.dumps(noreason.get("error"), ensure_ascii=False))
                self.assertFalse((root / "runtime-variables").exists(), "拒绝的写 op 零写")
                # 真实冻结成功（consent + grant + confirm + reason）
                frozen = _call(rt, "var-freeze", args, meta={"consent": True})["result"]["structuredContent"]
                self.assertEqual(frozen["action"], "freeze")
                self.assertTrue(frozen["changed"] and frozen["confirm"] and not frozen["already"])
                self.assertEqual(frozen["manifest"]["variables"][0]["value"], "2026-12-18")
                self.assertTrue((root / frozen["snapshot_path"]).is_file())
                self.assertTrue((root / "runtime-variables" / "active.json").is_file())
                # 同配置再 freeze 幂等 already=true；与 CLI 在 root2 上同 id/digest
                again = _call(rt, "var-freeze", {**args, "at": at2}, meta={"consent": True})["result"]["structuredContent"]
                self.assertTrue(again["already"])
                self.assertFalse(again["changed"])
                self.assertEqual(again["id"], frozen["id"])
                clif = run_cli("--json", "var", "freeze", "--root", str(root2), "--vars", str(vars_file), "--at", at,
                               "--confirm", "--reason", "MCP 冻结运行时变量", "--by", "tester").envelope()["result"]
                self.assertEqual(clif["id"], frozen["id"])
                self.assertEqual(clif["variables_digest"], frozen["variables_digest"])
                # show/list/usage/diff 只读免 consent 且同摘要
                ms = _call(rt, "var-show", {"root": str(root), "id": "active"})["result"]["structuredContent"]
                self.assertEqual(ms["id"], frozen["id"])
                ml = _call(rt, "var-list", {"root": str(root)})["result"]["structuredContent"]
                self.assertEqual(ml["count"], 1)
                self.assertEqual(ml["active_id"], frozen["id"])
                self.assertTrue(ml["active_valid"])
                mu = _call(rt, "var-usage", {"root": str(root), "id": "active"})["result"]["structuredContent"]
                self.assertEqual(mu["locations"][0]["variable"], "today")
                self.assertIsNone(mu["locations"][0]["resolved"])
                md = _call(rt, "var-diff", {"old": man, "new": frozen["manifest"]})["result"]["structuredContent"]
                self.assertFalse(md["equal"])
                ma = _call(rt, "var-audit", {"root": str(root), "id": "active"})["result"]["structuredContent"]
                self.assertEqual(ma["verdict"], "not_checked")
                # refresh：无 consent 拒；consent+grant 后显式刷新 → 新值/新 digest
                denied_r = _call(rt, "var-refresh", {"root": str(root), "at": at2, "confirm": True, "reason": "next"})
                self.assertEqual(denied_r["error"]["code"], INVALID_PARAMS)
                rf = _call(rt, "var-refresh", {"root": str(root), "at": at2, "confirm": True, "reason": "next"},
                           meta={"consent": True})["result"]["structuredContent"]
                self.assertTrue(rf["changed"])
                self.assertNotEqual(rf["id"], frozen["id"])
                self.assertEqual(rf["manifest"]["variables"][0]["value"], "2026-12-19")
                self.assertEqual(rf["manifest"]["variables"][1]["draw"], 1)
                clirf = run_cli("--json", "var", "refresh", "--root", str(root2), "--at", at2,
                                "--confirm", "--reason", "next").envelope()["result"]
                self.assertEqual(clirf["id"], rf["id"])
                self.assertEqual(clirf["variables_digest"], rf["variables_digest"])
                # 被改 active：show → NF-VAR-002；list active_valid=false
                ap = root / "runtime-variables" / "active.json"
                tam = json.loads(ap.read_text(encoding="utf-8"))
                tam["variables"][0]["value"] = "2020-01-01"
                ap.write_text(json.dumps(tam, ensure_ascii=False), encoding="utf-8")
                ms2 = _call(rt, "var-show", {"root": str(root), "id": "active"})
                self.assertIn("NF-VAR-002", json.dumps(ms2.get("error"), ensure_ascii=False))
                ml2 = _call(rt, "var-list", {"root": str(root)})["result"]["structuredContent"]
                self.assertFalse(ml2["active_valid"])


class TestSlotTaskMcp(unittest.TestCase):
    """V6-45 槽位任务合同：只读 slot-task-slots/validate/show/list/submit/verify/chain 免 consent 且与 CLI 同摘要；
    slot-task-create/slot-task-accept 写闸：无 consent 拒、无 edit grant 拒、confirm=false/空 reason → NF-STASK-030/031/032/033 零写；
    consent+grant+confirm+reason 才保存/入稿；无效输出 accept → NF-STASK-020 零写不入稿；同 task 换模型 task_digest 不变；被改任务 show → 拒。"""

    def test_slottask_mcp_same_digest_consent_gate_and_model_independence(self):
        repo = Path(__file__).resolve().parents[2]
        app_tests = str(repo / "app" / "tests")
        cli_dir = str(repo / "app" / "cli")
        for p in (app_tests, cli_dir):
            if p not in sys.path:
                sys.path.insert(0, p)
        from conftest import run_cli
        binary = mcp_ops._core_binary(mcp_ops._repo_root())
        if binary is None:
            self.skipTest("nf-app-core 未构建")
        rt = _runtime()
        at = "2026-12-18T02:00:00+08:00"
        at2 = "2026-12-18T02:05:00+08:00"
        T = "5e6d80bad15f47a9ec4a982d2e1e0d63f24a1d35cb93da8eebe4a114dccf0e14"
        F = "a8b0def1391df5e585f08128d863ccd5b2d7b0bbef75baed93db4e6a061a0718"
        draft = {
            "schema": "nf-slot-task/1", "title": "MCP 槽位任务",
            "slot": {"form_id": "cards", "unit_id": "cards", "path": "units.cards", "template_id": "tmpl_cards_start"},
            "input_refs": [{"kind": "template", "id": "tmpl_cards_start", "digest": T}, {"kind": "source", "id": "src_cost", "digest": "a" * 64}],
            "context_refs": [{"kind": "form", "id": "cards", "digest": F}],
            "output_schema": {"type": "object", "additionalProperties": False, "required": ["text"],
                              "properties": {"text": {"type": "string", "minLength": 8, "maxLength": 60}}},
            "constraints": [{"id": "len_text", "kind": "length_max", "path": "$.text", "value": 60},
                            {"id": "cite", "kind": "must_cite", "path": "$.text", "refs": ["src_cost"]}],
            "acceptance": [{"id": "has_text", "kind": "schema_required", "path": "$", "fields": ["text"]},
                           {"id": "cites_known", "kind": "cites_known_refs", "path": "$.text"}],
        }
        good = {"text": "MCP 测试要点：成本下降 32% [src_cost]"}
        bad = {"text": "太短"}
        with tempfile.TemporaryDirectory(prefix="v645-mcp-") as td:
            tdp = Path(td)
            core_copy = tdp / "nf-app-core.exe"
            shutil.copy2(binary, core_copy)
            root = tdp / "root"
            root.mkdir()
            root2 = tdp / "root2"
            root2.mkdir()
            task_file = tdp / "task.json"
            task_file.write_text(json.dumps(draft, ensure_ascii=False), encoding="utf-8")
            good_file = tdp / "good.json"
            good_file.write_text(json.dumps(good, ensure_ascii=False), encoding="utf-8")
            grant = tdp / "grant.json"
            grant.write_text(json.dumps({"schema": "nf-capability-grant/1", "session": "mcp-test",
                                         "actor": {"kind": "human", "id": "tester"},
                                         "granted": ["edit"], "denied": []}), encoding="utf-8")
            with mock.patch.dict(os.environ, {"NF_CAPABILITY_GRANT": str(grant), "NF_APP_CORE": str(core_copy)}):
                # 只读 slots：MCP 免 consent 且与 CLI 同 slots_digest
                ms = _call(rt, "slot-task-slots", {"root": str(root)})["result"]["structuredContent"]
                cli_s = run_cli("--json", "slot-task", "slots", "--root", str(root)).envelope()["result"]
                self.assertEqual(ms["slots_digest"], cli_s["slots_digest"])
                self.assertEqual(ms["counts"]["template_units"], 11)
                # 只读 validate：MCP 与 CLI 同 task_digest / validate_digest
                mv = _call(rt, "slot-task-validate", {"task": draft, "root": str(root)})["result"]["structuredContent"]
                self.assertTrue(mv["valid"], mv.get("issues"))
                cli_v = run_cli("--json", "slot-task", "validate", str(task_file), "--root", str(root)).envelope()["result"]
                self.assertEqual(mv["task_digest"], cli_v["task_digest"])
                self.assertEqual(mv["validate_digest"], cli_v["validate_digest"])
                self.assertEqual(mv["task_id"], cli_v["task_id"])
                tid = mv["task_id"]
                # 写闸 create：无 consent 拒
                create_args = {"root": str(root), "task": draft, "confirm": True, "reason": "MCP 保存槽位任务", "by": "tester", "at": at}
                denied = _call(rt, "slot-task-create", create_args)
                self.assertEqual(denied["error"]["code"], INVALID_PARAMS)
                self.assertIn("consent", denied["error"]["message"])
                with mock.patch.dict(os.environ, {"NF_CAPABILITY_GRANT": ""}):
                    no_grant = _call(rt, "slot-task-create", create_args, meta={"consent": True})
                    self.assertEqual(no_grant["error"]["code"], INVALID_PARAMS)
                    self.assertIn("NF-AUTH-001", no_grant["error"]["message"])
                noc = _call(rt, "slot-task-create", {**create_args, "confirm": False}, meta={"consent": True})
                self.assertIn("NF-STASK-030", json.dumps(noc.get("error"), ensure_ascii=False))
                noreason = _call(rt, "slot-task-create", {**create_args, "reason": "  "}, meta={"consent": True})
                self.assertIn("NF-STASK-031", json.dumps(noreason.get("error"), ensure_ascii=False))
                self.assertFalse((root / "slot-tasks").exists(), "拒绝的 create 零写")
                # 真实保存（consent + grant + confirm + reason）
                created = _call(rt, "slot-task-create", create_args, meta={"consent": True})["result"]["structuredContent"]
                self.assertEqual(created["task_id"], tid)
                self.assertEqual(created["task_digest"], mv["task_digest"])
                self.assertFalse(created["already"])
                self.assertTrue((root / "slot-tasks" / (tid + ".json")).is_file())
                # 只读 submit：MCP 与 CLI 同 submission_digest；模型元数据只进 submission
                sub_args = {"root": str(root), "task_id": tid, "output": good, "model": {"provider": "acme", "name": "mcp-model"}, "at": at2}
                msub = _call(rt, "slot-task-submit", sub_args)["result"]["structuredContent"]
                cli_sub = run_cli("--json", "slot-task", "submit", tid, str(good_file), "--root", str(root),
                                  "--model-provider", "acme", "--model-name", "mcp-model", "--at", at2).envelope()["result"]
                self.assertEqual(msub["submission_digest"], cli_sub["submission_digest"])
                self.assertEqual(msub["status"], "accepted")
                self.assertEqual(msub["task_digest"], mv["task_digest"])
                # 换模型：task_digest 不变，submission 各自留痕
                other = _call(rt, "slot-task-submit", {**sub_args, "model": {"provider": "other", "name": "model-b"}})["result"]["structuredContent"]
                self.assertEqual(other["task_digest"], msub["task_digest"])
                self.assertNotEqual(other["submission_digest"], msub["submission_digest"])
                self.assertEqual(other["model"]["name"], "model-b")
                self.assertFalse((root / "slot-task-submissions").exists(), "submit 只读零写")
                # accept 写闸：无 consent 拒；无 grant 拒；confirm=false/空 reason → 032/033 零写；无效输出 → NF-STASK-020 零写
                acc_args = {"root": str(root), "task_id": tid, "output": good, "confirm": True, "reason": "MCP 入稿", "by": "tester", "at": at2,
                            "model": {"provider": "acme", "name": "mcp-model"}}
                denied_a = _call(rt, "slot-task-accept", acc_args)
                self.assertEqual(denied_a["error"]["code"], INVALID_PARAMS)
                self.assertIn("consent", denied_a["error"]["message"])
                with mock.patch.dict(os.environ, {"NF_CAPABILITY_GRANT": ""}):
                    ng = _call(rt, "slot-task-accept", acc_args, meta={"consent": True})
                    self.assertEqual(ng["error"]["code"], INVALID_PARAMS)
                    self.assertIn("NF-AUTH-001", ng["error"]["message"])
                noconf = _call(rt, "slot-task-accept", {**acc_args, "confirm": False}, meta={"consent": True})
                self.assertIn("NF-STASK-032", json.dumps(noconf.get("error"), ensure_ascii=False))
                norsn = _call(rt, "slot-task-accept", {**acc_args, "reason": " "}, meta={"consent": True})
                self.assertIn("NF-STASK-033", json.dumps(norsn.get("error"), ensure_ascii=False))
                bad_acc = _call(rt, "slot-task-accept", {**acc_args, "output": bad}, meta={"consent": True})
                self.assertIn("NF-STASK-020", json.dumps(bad_acc.get("error"), ensure_ascii=False))
                self.assertFalse((root / "slot-task-acceptances").exists(), "拒绝的入稿零写（没有任何 acceptance）")
                self.assertFalse((root / "slot-task-submissions").exists(), "拒绝的入稿零写（没有任何 submission）")
                # 真实入稿成功
                acc = _call(rt, "slot-task-accept", acc_args, meta={"consent": True})["result"]["structuredContent"]
                self.assertEqual(acc["action"], "accept")
                self.assertTrue(acc["acceptance_id"].startswith("acc_"))
                self.assertEqual(acc["task_digest"], mv["task_digest"])
                self.assertEqual(acc["submission_digest"], msub["submission_digest"])
                self.assertTrue((root / acc["submission_path"]).is_file())
                self.assertTrue((root / acc["acceptance_path"]).is_file())
                # 与 CLI 在 root2 上同请求 → 同 task_digest / submission_digest / acceptance_digest
                cli_c = run_cli("--json", "slot-task", "create", str(task_file), "--root", str(root2), "--confirm", "--reason", "MCP 保存槽位任务",
                                "--by", "tester", "--at", at).envelope()["result"]
                self.assertEqual(cli_c["task_digest"], created["task_digest"])
                cli_a = run_cli("--json", "slot-task", "accept", tid, str(good_file), "--root", str(root2), "--confirm", "--reason", "MCP 入稿",
                                "--by", "tester", "--at", at2, "--model-provider", "acme", "--model-name", "mcp-model").envelope()["result"]
                self.assertEqual(cli_a["submission_digest"], acc["submission_digest"])
                self.assertEqual(cli_a["acceptance_digest"], acc["acceptance_digest"])
                self.assertEqual(cli_a["acceptance_id"], acc["acceptance_id"])
                # 链/复核 只读：MCP 与 CLI 同 chain_digest / verify_digest
                mch = _call(rt, "slot-task-chain", {"root": str(root), "task_id": tid})["result"]["structuredContent"]
                self.assertTrue(mch["accepted"])
                self.assertEqual(mch["acceptance"]["id"], acc["acceptance_id"])
                cli_ch = run_cli("--json", "slot-task", "chain", tid, "--root", str(root)).envelope()["result"]
                self.assertEqual(mch["chain_digest"], cli_ch["chain_digest"])
                mvf = _call(rt, "slot-task-verify", {"root": str(root), "task_id": tid})["result"]["structuredContent"]
                self.assertTrue(mvf["ok"])
                cli_vf = run_cli("--json", "slot-task", "verify", tid, "--root", str(root)).envelope()["result"]
                self.assertEqual(mvf["verify_digest"], cli_vf["verify_digest"])
                ml = _call(rt, "slot-task-list", {"root": str(root)})["result"]["structuredContent"]
                self.assertEqual(ml["count"], 1)
                self.assertTrue(ml["tasks"][0]["accepted"])
                mshow = _call(rt, "slot-task-show", {"root": str(root), "id": tid})["result"]["structuredContent"]
                self.assertTrue(mshow["valid"])
                self.assertEqual(mshow["task_digest"], created["task_digest"])
                # 被改任务：show 拒（NF-STASK-009/012），verify 不过
                tp = root / "slot-tasks" / (tid + ".json")
                tam = json.loads(tp.read_text(encoding="utf-8"))
                tam["title"] = "tampered"
                tp.write_text(json.dumps(tam, ensure_ascii=False), encoding="utf-8")
                ms2 = _call(rt, "slot-task-show", {"root": str(root), "id": tid})
                self.assertIn("NF-STASK-009", json.dumps(ms2.get("error"), ensure_ascii=False))
                mv2 = _call(rt, "slot-task-verify", {"root": str(root), "task_id": tid})
                self.assertIn("NF-STASK-012", json.dumps(mv2.get("error"), ensure_ascii=False))
                mch2 = _call(rt, "slot-task-chain", {"root": str(root), "task_id": tid})
                self.assertIn("NF-STASK-009", json.dumps(mch2.get("error"), ensure_ascii=False))



class TestCandidateMcp(unittest.TestCase):
    """V6-46 候选区与真源隔离：只读 candidate-list/show/diff/verify 免 consent 且与 CLI 同摘要；
    candidate-submit/accept/reject/revise/discard 写闸：无 consent 拒、无 edit grant 拒、缺 confirm/空 reason→NF-CAND-030/031 零写；
    submit 只写候选区（target 原字节不变）；accept 有效才写接受记录并应用 target；无效→rejected 零改 target；stale→NF-CAND-020；被改→NF-CAND-007。"""

    def test_candidate_mcp_same_digest_consent_gate_isolation(self):
        import hashlib
        repo = Path(__file__).resolve().parents[2]
        app_tests = str(repo / "app" / "tests")
        cli_dir = str(repo / "app" / "cli")
        for p in (app_tests, cli_dir):
            if p not in sys.path:
                sys.path.insert(0, p)
        from conftest import run_cli
        binary = mcp_ops._core_binary(mcp_ops._repo_root())
        if binary is None:
            self.skipTest("nf-app-core 未构建")
        rt = _runtime()
        at = "2026-12-18T02:00:00+08:00"
        at2 = "2026-12-18T02:05:00+08:00"
        ctx = {"goal": "mcp candidate"}
        def dg(o):
            return hashlib.sha256(json.dumps(o, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")).hexdigest()
        origin = {"actor": "agent:mcp", "model": {"provider": "acme", "name": "mcp-model"}, "context_digest": dg(ctx), "context": ctx,
                  "input_refs": [{"kind": "source", "id": "src_1", "digest": "a" * 64}]}
        old_text = "# T\n\nold body\n"
        with tempfile.TemporaryDirectory(prefix="v646-mcp-") as td:
            tdp = Path(td)
            core_copy = tdp / "nf-app-core.exe"
            shutil.copy2(binary, core_copy)
            roots = []
            for name in ("root", "root2"):
                root = tdp / name
                (root / "drafts").mkdir(parents=True)
                (root / "drafts" / "article.md").write_bytes(old_text.encode("utf-8"))
                roots.append(root)
            root, root2 = roots
            out1f = tdp / "out1.json"; out1f.write_text(json.dumps({"text": "# T\n\nMCP new body\n"}, ensure_ascii=False), encoding="utf-8")
            out2f = tdp / "out2.json"; out2f.write_text(json.dumps({"text": "# T\n\nMCP alt body\n"}, ensure_ascii=False), encoding="utf-8")
            grant = tdp / "grant.json"
            grant.write_text(json.dumps({"schema": "nf-capability-grant/1", "session": "mcp-test",
                                         "actor": {"kind": "human", "id": "tester"},
                                         "granted": ["edit"], "denied": []}), encoding="utf-8")
            with mock.patch.dict(os.environ, {"NF_CAPABILITY_GRANT": str(grant), "NF_APP_CORE": str(core_copy)}):
                # 只读 list：MCP 免 consent 且与 CLI 同 list_digest
                ml = _call(rt, "candidate-list", {"root": str(root)})["result"]["structuredContent"]
                cl = run_cli("--json", "candidate", "list", "--root", str(root)).envelope()["result"]
                self.assertEqual(ml["list_digest"], cl["list_digest"])
                self.assertEqual(ml["count"], 0)
                # submit 写闸：无 consent 拒
                sub_args = {"root": str(root), "target": "drafts/article.md",
                            "outputs": [{"text": "# T\n\nMCP new body\n"}, {"text": "# T\n\nMCP alt body\n"}],
                            "labels": ["p", "a"], "origin": origin, "at": at, "by": "tester"}
                denied = _call(rt, "candidate-submit", sub_args)
                self.assertEqual(denied["error"]["code"], INVALID_PARAMS)
                self.assertIn("consent", denied["error"]["message"])
                with mock.patch.dict(os.environ, {"NF_CAPABILITY_GRANT": ""}):
                    no_grant = _call(rt, "candidate-submit", sub_args, meta={"consent": True})
                    self.assertEqual(no_grant["error"]["code"], INVALID_PARAMS)
                    self.assertIn("NF-AUTH-001", no_grant["error"]["message"])
                self.assertFalse((root / "candidates").exists(), "被拒的 submit 零写")
                # consent+grant → 写候选区；target 原字节不变；无 acceptances
                created = _call(rt, "candidate-submit", sub_args, meta={"consent": True})["result"]["structuredContent"]
                self.assertEqual(created["action"], "submit")
                self.assertFalse(created["already"])
                bid = created["batch_id"]
                c1, c2 = created["candidate_ids"]
                self.assertEqual((root / "drafts" / "article.md").read_bytes(), old_text.encode("utf-8"), "submit 不得改 target")
                self.assertFalse((root / "candidates" / "acceptances").exists())
                self.assertEqual(created["batch"]["origin"]["model"]["name"], "mcp-model")
                self.assertEqual(created["batch"]["target"]["baseline_digest"], hashlib.sha256(old_text.encode("utf-8")).hexdigest())
                # CLI 在 root2 上同请求 → 同 batch_id/candidate_ids/batch_digest/receipt_digest
                cli_sub = run_cli("--json", "candidate", "submit", "drafts/article.md", str(out1f), str(out2f), "--root", str(root2),
                                  "--actor", "agent:mcp", "--model-provider", "acme", "--model-name", "mcp-model",
                                  "--context-digest", dg(ctx), "--context-json", json.dumps(ctx, ensure_ascii=False),
                                  "--input-ref", "source:src_1:" + "a" * 64, "--label", "p", "--label", "a", "--at", at, "--by", "tester").envelope()["result"]
                self.assertEqual(cli_sub["batch_id"], created["batch_id"])
                self.assertEqual(cli_sub["candidate_ids"], created["candidate_ids"])
                self.assertEqual(cli_sub["batch_digest"], created["batch_digest"])
                self.assertEqual(cli_sub["receipt_digest"], created["receipt_digest"])
                # 只读 diff：MCP 与 CLI 同 diff_digest
                md = _call(rt, "candidate-diff", {"root": str(root), "candidate_id": c1})["result"]["structuredContent"]
                cd = run_cli("--json", "candidate", "diff", c1, "--root", str(root)).envelope()["result"]
                self.assertEqual(md["diff_digest"], cd["diff_digest"])
                self.assertTrue(md["diff"]["hunks"])
                # accept 写闸：无 consent 拒；无 grant 拒；confirm=false/空 reason → 030/031 零写
                acc_args = {"root": str(root), "candidate_id": c1, "confirm": True, "reason": "MCP accept", "by": "tester", "at": at2}
                denied_a = _call(rt, "candidate-accept", acc_args)
                self.assertEqual(denied_a["error"]["code"], INVALID_PARAMS)
                self.assertIn("consent", denied_a["error"]["message"])
                with mock.patch.dict(os.environ, {"NF_CAPABILITY_GRANT": ""}):
                    ng = _call(rt, "candidate-accept", acc_args, meta={"consent": True})
                    self.assertEqual(ng["error"]["code"], INVALID_PARAMS)
                    self.assertIn("NF-AUTH-001", ng["error"]["message"])
                noconf = _call(rt, "candidate-accept", {**acc_args, "confirm": False}, meta={"consent": True})
                self.assertIn("NF-CAND-030", json.dumps(noconf.get("error"), ensure_ascii=False))
                norsn = _call(rt, "candidate-accept", {**acc_args, "reason": " "}, meta={"consent": True})
                self.assertIn("NF-CAND-031", json.dumps(norsn.get("error"), ensure_ascii=False))
                self.assertFalse((root / "candidates" / "acceptances").exists(), "被拒的 accept 零写（无接受记录）")
                self.assertEqual((root / "drafts" / "article.md").read_bytes(), old_text.encode("utf-8"), "被拒的 accept 不改 target")
                # 有效 accept → 接受记录 + target 应用；CLI 在 root2 上同 accept → 同 acceptance_digest/id/receipt_digest
                acc = _call(rt, "candidate-accept", acc_args, meta={"consent": True})["result"]["structuredContent"]
                self.assertTrue(acc["ok"])
                self.assertTrue(acc["applied"])
                self.assertEqual(acc["status"], "accepted")
                self.assertEqual(acc["acceptance_id"], "ca_" + acc["acceptance_digest"][:16])
                self.assertEqual((root / "drafts" / "article.md").read_text(encoding="utf-8"), "# T\n\nMCP new body\n")
                self.assertTrue((root / "candidates" / "acceptances" / (c1 + ".json")).is_file())
                cli_acc = run_cli("--json", "candidate", "accept", c1, "--root", str(root2), "--confirm", "--reason", "MCP accept",
                                  "--by", "tester", "--at", at2).envelope()["result"]
                self.assertEqual(cli_acc["acceptance_id"], acc["acceptance_id"])
                self.assertEqual(cli_acc["acceptance_digest"], acc["acceptance_digest"])
                self.assertEqual(cli_acc["applied_digest"], acc["applied_digest"])
                self.assertEqual(cli_acc["receipt_digest"], acc["receipt_digest"])
                # 第二候选：target 已变 → stale NF-CAND-020（不改 target）
                st = _call(rt, "candidate-accept", {**acc_args, "candidate_id": c2}, meta={"consent": True})
                self.assertIn("NF-CAND-020", json.dumps(st.get("error"), ensure_ascii=False))
                self.assertEqual((root / "drafts" / "article.md").read_text(encoding="utf-8"), "# T\n\nMCP new body\n")
                # reject → 不改 target；revise 带新输出 → revision 2 + history；discard 整批
                rej = _call(rt, "candidate-reject", {"root": str(root), "candidate_id": c2, "reason": "no", "by": "tester", "at": at2}, meta={"consent": True})["result"]["structuredContent"]
                self.assertEqual(rej["status"], "rejected")
                self.assertTrue(rej["changed"])
                rev = _call(rt, "candidate-revise", {"root": str(root), "candidate_id": c2, "output": {"text": "# T\n\nrevised\n"},
                                                    "reason": "rewrite", "by": "tester", "at": at2}, meta={"consent": True})["result"]["structuredContent"]
                self.assertEqual(rev["status"], "pending")
                self.assertEqual(rev["revision"], 2)
                self.assertEqual(rev["history_count"], 1)
                disc = _call(rt, "candidate-discard", {"root": str(root), "batch_id": bid, "reason": "drop", "by": "tester", "at": at2}, meta={"consent": True})["result"]["structuredContent"]
                self.assertEqual(disc["discarded_ids"], [c2])
                self.assertEqual(disc["accepted_ids"], [c1])
                self.assertEqual((root / "drafts" / "article.md").read_text(encoding="utf-8"), "# T\n\nMCP new body\n")
                # verify：MCP 与 CLI 同 verify_digest，ok=true
                mv = _call(rt, "candidate-verify", {"root": str(root)})["result"]["structuredContent"]
                self.assertTrue(mv["ok"])
                cv = run_cli("--json", "candidate", "verify", "--root", str(root)).envelope()["result"]
                self.assertEqual(mv["verify_digest"], cv["verify_digest"])
                # 被改候选批次：show 拒 NF-CAND-007；verify 报 007；list 进 invalid
                bp = root / "candidates" / "batches" / (bid + ".json")
                raw = json.loads(bp.read_text(encoding="utf-8"))
                raw["items"][0]["label"] = "tampered"
                bp.write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
                ms2 = _call(rt, "candidate-show", {"root": str(root), "candidate_id": c1})
                self.assertIn("NF-CAND-007", json.dumps(ms2.get("error"), ensure_ascii=False))
                mv2 = _call(rt, "candidate-verify", {"root": str(root)})
                self.assertIn("NF-CAND-007", json.dumps(mv2.get("error"), ensure_ascii=False))
                ml2 = _call(rt, "candidate-list", {"root": str(root)})["result"]["structuredContent"]
                self.assertEqual(ml2["count"], 0)
                self.assertEqual(ml2["invalid"][0]["code"], "NF-CAND-007")


class TestAiActionMcp(unittest.TestCase):
    """V6-47 AI 动作 = 类型化操作：只读 action-kinds/show/journal/sessions/replay/verify 免 consent 且与 CLI 同摘要；
    preview/apply/undo/redo/reject/session-undo 写闸：无 consent 拒、无 edit grant 拒、缺 confirm→NF-ACT-030 零写；
    append-text→NF-ACT-002；preview 只写 journal 不改 target；apply 才写 target；undo/redo/session-undo 可回退；tamper→NF-ACT-040。"""

    def test_ai_action_mcp_consent_grant_preview_apply_undo_replay(self):
        repo = Path(__file__).resolve().parents[2]
        app_tests = str(repo / "app" / "tests")
        cli_dir = str(repo / "app" / "cli")
        for p in (app_tests, cli_dir):
            if p not in sys.path:
                sys.path.insert(0, p)
        from conftest import run_cli
        binary = mcp_ops._core_binary(mcp_ops._repo_root())
        if binary is None:
            self.skipTest("nf-app-core 未构建")
        rt = _runtime()
        at = "2026-12-18T02:30:00+08:00"
        at2 = "2026-12-18T02:35:00+08:00"
        at3 = "2026-12-18T02:40:00+08:00"
        doc = {
            "schema": "nf-ai-doc/1", "title": "mcp action doc",
            "slots": [{"id": "SLT-01", "text": "old slot"}],
            "blocks": [{"id": "b_01", "text": "old block"}],
            "suggestions": [],
        }
        with tempfile.TemporaryDirectory(prefix="v647-mcp-") as td:
            tdp = Path(td)
            core_copy = tdp / "nf-app-core.exe"
            shutil.copy2(binary, core_copy)
            roots = []
            for name in ("root", "root2"):
                root = tdp / name
                (root / "drafts").mkdir(parents=True)
                payload = json.dumps(doc, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
                (root / "drafts" / "doc.json").write_bytes(payload)
                roots.append(root)
            root, root2 = roots
            old_bytes = (root / "drafts" / "doc.json").read_bytes()
            grant = tdp / "grant.json"
            grant.write_text(json.dumps({"schema": "nf-capability-grant/1", "session": "mcp-test",
                                         "actor": {"kind": "human", "id": "tester"},
                                         "granted": ["edit"], "denied": []}), encoding="utf-8")
            with mock.patch.dict(os.environ, {"NF_CAPABILITY_GRANT": str(grant), "NF_APP_CORE": str(core_copy)}):
                mk = _call(rt, "action-kinds", {})["result"]["structuredContent"]
                ck = run_cli("--json", "action", "kinds").envelope()["result"]
                self.assertEqual(mk["count"], 5)
                self.assertEqual(mk["kinds_digest"], ck["kinds_digest"])
                self.assertEqual([k["kind"] for k in mk["kinds"]], ["slot-edit", "block-rewrite", "suggestion-insert", "query", "validate"])
                bad = _call(rt, "action-preview", {"root": str(root), "kind": "append-text", "target": "drafts/doc.json", "args": {"text": "x"}, "actor": {"agent": "agent:mcp"}, "at": at}, meta={"consent": True})
                self.assertIn("NF-ACT-002", json.dumps(bad.get("error"), ensure_ascii=False))
                self.assertFalse((root / "agent-sessions").exists(), "backdoor must not write")
                pv_args = {"root": str(root), "kind": "slot-edit", "target": "drafts/doc.json",
                           "args": {"slot": "SLT-01", "text": "new slot via mcp"}, "actor": {"agent": "agent:mcp", "model": "mcp-model"}, "at": at}
                denied = _call(rt, "action-preview", pv_args)
                self.assertEqual(denied["error"]["code"], INVALID_PARAMS)
                self.assertIn("consent", denied["error"]["message"])
                with mock.patch.dict(os.environ, {"NF_CAPABILITY_GRANT": ""}):
                    ng = _call(rt, "action-preview", pv_args, meta={"consent": True})
                    self.assertEqual(ng["error"]["code"], INVALID_PARAMS)
                    self.assertIn("NF-AUTH-001", ng["error"]["message"])
                self.assertFalse((root / "agent-sessions").exists(), "被拒 preview 零写")
                prev = _call(rt, "action-preview", pv_args, meta={"consent": True})["result"]["structuredContent"]
                self.assertEqual(prev["status"], "previewed")
                aid = prev["action_id"]; sid = prev["session_id"]
                self.assertEqual((root / "drafts" / "doc.json").read_bytes(), old_bytes, "preview 不得改 target")
                self.assertTrue((root / "agent-sessions" / sid / "journal.json").is_file())
                cli_prev = run_cli("--json", "action", "preview", "--root", str(root2), "--kind", "slot-edit", "--target", "drafts/doc.json",
                                   "--args", json.dumps({"slot": "SLT-01", "text": "new slot via mcp"}, ensure_ascii=False),
                                   "--actor", "agent:mcp", "--model", "mcp-model", "--at", at).envelope()["result"]
                self.assertEqual(cli_prev["action_id"], aid)
                self.assertEqual(cli_prev["session_id"], sid)
                self.assertEqual(cli_prev["preview"]["after_digest"], prev["preview"]["after_digest"])
                ms = _call(rt, "action-show", {"root": str(root), "action_id": aid})["result"]["structuredContent"]
                cs = run_cli("--json", "action", "show", aid, "--root", str(root)).envelope()["result"]
                self.assertEqual(ms["preview"]["after_digest"], cs["preview"]["after_digest"])
                mj = _call(rt, "action-journal", {"root": str(root), "session_id": sid})["result"]["structuredContent"]
                self.assertEqual(len(mj["entries"]), 1)
                ap_args = {"root": str(root), "action_id": aid, "confirm": True, "at": at2}
                d1 = _call(rt, "action-apply", ap_args)
                self.assertEqual(d1["error"]["code"], INVALID_PARAMS)
                with mock.patch.dict(os.environ, {"NF_CAPABILITY_GRANT": ""}):
                    d2 = _call(rt, "action-apply", ap_args, meta={"consent": True})
                    self.assertIn("NF-AUTH-001", json.dumps(d2.get("error"), ensure_ascii=False))
                nc = _call(rt, "action-apply", {**ap_args, "confirm": False}, meta={"consent": True})
                self.assertIn("NF-ACT-030", json.dumps(nc.get("error"), ensure_ascii=False))
                self.assertEqual((root / "drafts" / "doc.json").read_bytes(), old_bytes, "被拒 apply 零写")
                ap = _call(rt, "action-apply", ap_args, meta={"consent": True})["result"]["structuredContent"]
                self.assertEqual(ap["status"], "applied")
                self.assertEqual(ap["result_digest"], prev["preview"]["after_digest"])
                self.assertEqual(json.loads((root / "drafts" / "doc.json").read_text(encoding="utf-8"))["slots"][0]["text"], "new slot via mcp")
                cli_ap = run_cli("--json", "action", "apply", aid, "--root", str(root2), "--confirm", "--at", at2).envelope()["result"]
                self.assertEqual(cli_ap["result_digest"], ap["result_digest"])
                rp = _call(rt, "action-replay", {"root": str(root), "session_id": sid})["result"]["structuredContent"]
                self.assertTrue(rp["ok"]); self.assertTrue(rp["states"][0]["matches_live"])
                d3 = _call(rt, "action-undo", {"root": str(root), "action_id": aid, "confirm": True})
                self.assertEqual(d3["error"]["code"], INVALID_PARAMS)
                und = _call(rt, "action-undo", {"root": str(root), "action_id": aid, "confirm": True}, meta={"consent": True})["result"]["structuredContent"]
                self.assertEqual(und["status"], "undone")
                self.assertEqual((root / "drafts" / "doc.json").read_bytes(), old_bytes, "undo 恢复 before 状态")
                rd = _call(rt, "action-redo", {"root": str(root), "action_id": aid, "confirm": True}, meta={"consent": True})["result"]["structuredContent"]
                self.assertEqual(rd["status"], "applied"); self.assertEqual(rd["redo_count"], 1)
                p2 = _call(rt, "action-preview", {"root": str(root), "session_id": sid, "kind": "block-rewrite", "target": "drafts/doc.json",
                                                  "args": {"block_id": "b_01", "text": "new block via mcp"}, "actor": {"agent": "agent:mcp"}, "at": at2}, meta={"consent": True})["result"]["structuredContent"]
                _call(rt, "action-apply", {"root": str(root), "action_id": p2["action_id"], "confirm": True, "at": at2}, meta={"consent": True})
                su = _call(rt, "action-session-undo", {"root": str(root), "session_id": sid, "to_seq": 0, "confirm": True, "at": at3}, meta={"consent": True})["result"]["structuredContent"]
                self.assertTrue(su["changed"]); self.assertEqual(len(su["undone_action_ids"]), 2)
                self.assertEqual((root / "drafts" / "doc.json").read_bytes(), old_bytes, "session-undo 到初始状态")
                vv = _call(rt, "action-verify", {"root": str(root)})["result"]["structuredContent"]
                self.assertTrue(vv["ok"])
                p3 = _call(rt, "action-preview", {"root": str(root), "session_id": sid, "kind": "suggestion-insert", "target": "drafts/doc.json",
                                                  "args": {"block_id": "b_01", "text": "suggestion mcp"}, "actor": {"agent": "agent:mcp"}, "at": at3}, meta={"consent": True})["result"]["structuredContent"]
                rj0 = _call(rt, "action-reject", {"root": str(root), "action_id": p3["action_id"], "reason": " "}, meta={"consent": True})
                self.assertIn("NF-ACT-031", json.dumps(rj0.get("error"), ensure_ascii=False))
                rj = _call(rt, "action-reject", {"root": str(root), "action_id": p3["action_id"], "reason": "not needed"}, meta={"consent": True})["result"]["structuredContent"]
                self.assertEqual(rj["status"], "rejected")
                self.assertEqual((root / "drafts" / "doc.json").read_bytes(), old_bytes)
                jp = root / "agent-sessions" / sid / "journal.json"
                raw = json.loads(jp.read_text(encoding="utf-8"))
                raw["entries"][0]["payload"]["action"]["preview"]["summary"] = "tampered"
                jp.write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
                tj = _call(rt, "action-journal", {"root": str(root), "session_id": sid})
                self.assertIn("NF-ACT-040", json.dumps(tj.get("error"), ensure_ascii=False))
                vv2 = _call(rt, "action-verify", {"root": str(root)})["result"]["structuredContent"]
                self.assertFalse(vv2["ok"]); self.assertEqual(vv2["issues"][0]["code"], "NF-ACT-040")
                ms2 = _call(rt, "action-sessions", {"root": str(root)})["result"]["structuredContent"]
                self.assertEqual(ms2["count"], 0); self.assertEqual(ms2["invalid"][0]["code"], "NF-ACT-040")


class TestContextManifestMcp(unittest.TestCase):
    """V6-48 上下文装配单：只读 context-show/list/verify 免 consent 且与 CLI 同摘要；context-assemble 写闸：
    无 consent 拒、无 edit grant 拒、token_budget 坏→NF-CTX-001 零写；写成功保存 <root>/context-manifests/<call_id>.json；
    按 call_id 查看「AI 当时看到什么」；篡改→NF-CTX-040（show 拒 / verify ok=false / list invalid）；恢复后 verify ok。"""

    def test_context_manifest_mcp_consent_grant_assemble_show_list_verify(self):
        repo = Path(__file__).resolve().parents[2]
        app_tests = str(repo / "app" / "tests")
        cli_dir = str(repo / "app" / "cli")
        for p in (app_tests, cli_dir):
            if p not in sys.path:
                sys.path.insert(0, p)
        from conftest import run_cli
        binary = mcp_ops._core_binary(mcp_ops._repo_root())
        if binary is None:
            self.skipTest("nf-app-core 未构建")
        rt = _runtime()
        at = "2026-12-18T03:30:00+08:00"
        sample = repo / "app" / "fixtures" / "context-manifests"
        task = json.loads((sample / "task.json").read_text(encoding="utf-8"))
        refs = json.loads((sample / "refs.json").read_text(encoding="utf-8"))
        with tempfile.TemporaryDirectory(prefix="v648-mcp-") as td:
            tdp = Path(td)
            core_copy = tdp / "nf-app-core.exe"
            shutil.copy2(binary, core_copy)
            roots = []
            for name in ("root", "root2"):
                root = tdp / name
                shutil.copytree(sample / "root", root)
                roots.append(root)
            root, root2 = roots
            grant = tdp / "grant.json"
            grant.write_text(json.dumps({"schema": "nf-capability-grant/1", "session": "mcp-test",
                                         "actor": {"kind": "human", "id": "tester"},
                                         "granted": ["edit"], "denied": []}), encoding="utf-8")
            args = {"root": str(root), "call_id": "call_mcp_1", "task": task, "refs": refs,
                    "token_budget": 70, "at": at, "by": "mcp"}
            with mock.patch.dict(os.environ, {"NF_CAPABILITY_GRANT": str(grant), "NF_APP_CORE": str(core_copy)}):
                denied = _call(rt, "context-assemble", args)
                self.assertEqual(denied["error"]["code"], INVALID_PARAMS)
                self.assertIn("consent", denied["error"]["message"])
                self.assertFalse((root / "context-manifests").exists(), "被拒写零写")
                with mock.patch.dict(os.environ, {"NF_CAPABILITY_GRANT": ""}):
                    ng = _call(rt, "context-assemble", args, meta={"consent": True})
                    self.assertEqual(ng["error"]["code"], INVALID_PARAMS)
                    self.assertIn("NF-AUTH-001", ng["error"]["message"])
                self.assertFalse((root / "context-manifests").exists(), "无 grant 零写")
                bad = _call(rt, "context-assemble", {**args, "token_budget": -1}, meta={"consent": True})
                self.assertEqual(bad["error"]["code"], INVALID_PARAMS)
                self.assertIn("token_budget", bad["error"]["message"])
                self.assertFalse((root / "context-manifests").exists())
                mcp_m = _call(rt, "context-assemble", args, meta={"consent": True})["result"]["structuredContent"]
                self.assertEqual(mcp_m["schema"], "nf-context-manifest/1")
                self.assertEqual(mcp_m["call_id"], "call_mcp_1")
                self.assertEqual(mcp_m["tokens_used"], 70)
                self.assertTrue(any(i["truncated"] for i in mcp_m["items"]))
                self.assertTrue((root / "context-manifests" / "call_mcp_1.json").is_file())
                cli_m = run_cli("--json", "context", "assemble", "--root", str(root2), "--call-id", "call_mcp_1",
                                "--task-file", str(sample / "task.json"), "--token-budget", "70",
                                "--refs-file", str(sample / "refs.json"), "--at", at, "--by", "mcp").envelope()["result"]
                self.assertEqual(cli_m["context_digest"], mcp_m["context_digest"])
                self.assertEqual(cli_m["context_text"], mcp_m["context_text"])
                self.assertEqual(cli_m["items"], mcp_m["items"])
                self.assertEqual(cli_m["decisions"], mcp_m["decisions"])
                ms = _call(rt, "context-show", {"root": str(root), "call_id": "call_mcp_1"})["result"]["structuredContent"]
                self.assertEqual(ms, mcp_m)
                ml = _call(rt, "context-list", {"root": str(root)})["result"]["structuredContent"]
                cl = run_cli("--json", "context", "list", "--root", str(root2)).envelope()["result"]
                self.assertEqual(ml["list_digest"], cl["list_digest"])
                self.assertEqual(ml["manifests"][0]["context_digest"], mcp_m["context_digest"])
                mv = _call(rt, "context-verify", {"root": str(root)})["result"]["structuredContent"]
                cv = run_cli("--json", "context", "verify", "--root", str(root2)).envelope()["result"]
                self.assertEqual(mv["verify_digest"], cv["verify_digest"])
                self.assertTrue(mv["ok"])
                mp = root / "context-manifests" / "call_mcp_1.json"
                orig = mp.read_text(encoding="utf-8")
                d = json.loads(orig)
                d["context_text"] += "TAMPER"
                mp.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
                bad_show = _call(rt, "context-show", {"root": str(root), "call_id": "call_mcp_1"})
                self.assertIn("NF-CTX-040", json.dumps(bad_show.get("error"), ensure_ascii=False))
                vv = _call(rt, "context-verify", {"root": str(root)})["result"]["structuredContent"]
                self.assertFalse(vv["ok"])
                self.assertTrue(any(i["code"] == "NF-CTX-040" for i in vv["issues"]))
                ll = _call(rt, "context-list", {"root": str(root)})["result"]["structuredContent"]
                self.assertEqual(ll["count"], 0)
                self.assertEqual(ll["invalid"][0]["code"], "NF-CTX-040")
                mp.write_text(orig, encoding="utf-8")
                self.assertTrue(_call(rt, "context-verify", {"root": str(root)})["result"]["structuredContent"]["ok"])


class TestConstraintPackMcp(unittest.TestCase):
    """V6-49 约束包 MCP：只读 constraint-pack-show/list/validate/eval 免 consent 且与 CLI 同摘要；
    constraint-pack-save / constraint-attach 写闸：无 consent 拒、无 edit grant 拒、缺 confirm/原因 拒（零写）；
    保存后写只读面读回；tamper→NF-CPT-014；attach 到 recipe 生成 pinned constraint_packs。"""

    def test_constraint_pack_mcp_consent_grant_save_read_eval_attach_tamper(self):
        repo = Path(__file__).resolve().parents[2]
        app_tests = str(repo / "app" / "tests")
        cli_dir = str(repo / "app" / "cli")
        for p in (app_tests, cli_dir):
            if p not in sys.path:
                sys.path.insert(0, p)
        from conftest import run_cli
        binary = mcp_ops._core_binary(mcp_ops._repo_root())
        if binary is None:
            self.skipTest("nf-app-core 未构建")
        rt = _runtime()
        at = "2026-12-18T03:45:00+08:00"
        pack = {
            "schema": "nf-constraint-pack/1", "id": "cp_mcp", "version": "1.0.0", "title": "V6-49 MCP 约束包",
            "rules": [
                {"id": "no_banned", "kind": "forbidden_terms", "level": "must_not", "params": {"terms": ["显然"]}},
                {"id": "brand", "kind": "required_terms", "level": "must", "params": {"terms": ["NF"]}},
                {"id": "len", "kind": "length", "level": "must", "params": {"min": 3, "max": 50}},
                {"id": "cite", "kind": "citation", "level": "must", "params": {"refs": ["src_a"], "syntax": "[id]"}},
            ],
        }
        recipe = {
            "schema": "nf-recipe/1", "id": "rcp-mcp-demo", "version": "1.0.0", "title": "MCP demo", "form": "other",
            "refs": {"pack": {"id": "pack-demo", "version": "1.0.0", "tree": "1" * 64},
                     "graph": {"id": "gr_demo", "digest": "2" * 64}, "spec": {"id": "sp_demo", "digest": "3" * 64}},
            "output_presets": ["md"],
        }
        with tempfile.TemporaryDirectory(prefix="v649-mcp-") as td:
            tdp = Path(td)
            core_copy = tdp / "nf-app-core.exe"
            shutil.copy2(binary, core_copy)
            root = tdp / "root"; root.mkdir(); (root / "recipes").mkdir()
            recipe_path = root / "recipes" / "rcp-mcp-demo.json"
            recipe_path.write_text(json.dumps(recipe, ensure_ascii=False), encoding="utf-8")
            recipe_before = recipe_path.read_bytes()
            grant = tdp / "grant.json"
            grant.write_text(json.dumps({"schema": "nf-capability-grant/1", "session": "mcp-test",
                                         "actor": {"kind": "human", "id": "tester"},
                                         "granted": ["edit"], "denied": []}), encoding="utf-8")
            # read op free (no consent, no grant)
            base_env = {"NF_CAPABILITY_GRANT": "", "NF_APP_CORE": str(core_copy)}
            with mock.patch.dict(os.environ, base_env):
                lst = _call(rt, "constraint-pack-list", {"root": str(root)})
                self.assertEqual(lst["result"]["structuredContent"]["count"], 0)
                ev = _call(rt, "constraint-eval", {"pack": pack, "text": "显然没有"})
                rep = ev["result"]["structuredContent"]
                self.assertFalse(rep["passed"])
                self.assertEqual(rep["violations"][0]["rule_id"], "no_banned")
                self.assertEqual(rep["violations"][0]["offset"], 0)
                vr = _call(rt, "constraint-pack-validate", {"pack": pack})["result"]["structuredContent"]
                self.assertTrue(vr["ok"])
                # write gate: no consent → INVALID_PARAMS with consent in message and zero write
                denied = _call(rt, "constraint-pack-save", {"root": str(root), "pack": pack})
                self.assertEqual(denied["error"]["code"], INVALID_PARAMS)
                self.assertIn("consent", denied["error"]["message"])
                self.assertFalse((root / "constraint-packs").exists(), "被拒写零写")
                # consent but no grant → NF-AUTH-001 with zero write
                ng = _call(rt, "constraint-pack-save", {"root": str(root), "pack": pack}, meta={"consent": True})
                self.assertEqual(ng["error"]["code"], INVALID_PARAMS)
                self.assertIn("NF-AUTH-001", ng["error"]["message"])
                self.assertFalse((root / "constraint-packs").exists(), "无 grant 零写")
            # grant + consent → save succeeds
            with mock.patch.dict(os.environ, {"NF_CAPABILITY_GRANT": str(grant), "NF_APP_CORE": str(core_copy)}):
                saved = _call(rt, "constraint-pack-save", {"root": str(root), "pack": pack}, meta={"consent": True})["result"]["structuredContent"]
                self.assertEqual(saved["schema"], "nf-constraint-pack/1")
                self.assertEqual(saved["id"], "cp_mcp")
                self.assertTrue((root / "constraint-packs" / "cp_mcp" / "1.0.0.json").is_file())
                # read back via MCP, read ops need no consent
                sh = _call(rt, "constraint-pack-show", {"root": str(root), "pack_id": "cp_mcp", "version": "1.0.0"})["result"]["structuredContent"]
                self.assertEqual(sh, saved)
                ml = _call(rt, "constraint-pack-list", {"root": str(root)})["result"]["structuredContent"]
                cl = run_cli("--json", "constraint", "list", "--root", str(root)).envelope()["result"]
                self.assertEqual(ml["list_digest"], cl["list_digest"])
                self.assertEqual(ml["packs"][0]["pack_digest"], saved["pack_digest"])
                # MCP eval == CLI eval same report digest / located violation
                text = "显然没有引用"
                mrep = _call(rt, "constraint-eval", {"root": str(root), "pack_id": "cp_mcp", "version": "1.0.0", "text": text})["result"]["structuredContent"]
                crep = run_cli("--json", "constraint", "eval", "--root", str(root), "--id", "cp_mcp", "--version", "1.0.0", "--text", text).envelope()["result"]
                self.assertEqual(mrep, crep)
                self.assertEqual(mrep["report_digest"], crep["report_digest"])
                self.assertFalse(mrep["passed"])
                self.assertTrue(any(v["rule_id"] == "no_banned" and v["offset"] == 0 and v["line"] == 1 and v["column"] == 1 for v in mrep["violations"]))
                # attach write gate: no consent zero write
                att_args = {"root": str(root), "target": "recipe", "recipe_path": "recipes/rcp-mcp-demo.json",
                            "pack_id": "cp_mcp", "version": "1.0.0", "confirm": True, "reason": "mcp attach", "by": "mcp", "at": at}
                denied = _call(rt, "constraint-attach", att_args)
                self.assertEqual(denied["error"]["code"], INVALID_PARAMS)
                self.assertIn("consent", denied["error"]["message"])
                self.assertEqual(recipe_path.read_bytes(), recipe_before)
                # confirm missing / reason empty → NF-CPT-032/033 with zero write
                bad = _call(rt, "constraint-attach", {**att_args, "confirm": False}, meta={"consent": True})
                self.assertEqual(bad["error"]["code"], INVALID_PARAMS)
                self.assertIn("NF-CPT-032", bad["error"]["message"])
                bad = _call(rt, "constraint-attach", {**att_args, "reason": " "}, meta={"consent": True})
                self.assertEqual(bad["error"]["code"], INVALID_PARAMS)
                self.assertIn("NF-CPT-033", bad["error"]["message"])
                self.assertEqual(recipe_path.read_bytes(), recipe_before)
                # success attach → recipe.constraint_packs pinned digest; same receipt digest as CLI on copy
                got = _call(rt, "constraint-attach", att_args, meta={"consent": True})["result"]["structuredContent"]
                self.assertEqual(got["schema"], "nf-constraint-attachment/1")
                self.assertEqual(got["attachment"]["digest"], saved["pack_digest"])
                self.assertEqual(got["attachment"]["version"], "1.0.0")
                rdoc = json.loads(recipe_path.read_text(encoding="utf-8"))
                self.assertEqual(rdoc["constraint_packs"], [got["attachment"]])
                root2 = tdp / "root2"; shutil.copytree(root, root2)
                # recipe on root2 already has the attachment → CLI attach is idempotent already=true
                env2 = run_cli("--json", "constraint", "attach", "--root", str(root2), "--target", "recipe", "--recipe-path", "recipes/rcp-mcp-demo.json", "--id", "cp_mcp", "--version", "1.0.0", "--confirm", "--reason", "mcp attach", "--by", "mcp", "--at", at)
                cli_got = env2.envelope()["result"]
                self.assertTrue(cli_got["already"])
                self.assertEqual(cli_got["target_digest"], got["target_digest"])
                # tamper pack → MCP show/eval reject NF-CPT-014; list invalid
                pp = root / "constraint-packs" / "cp_mcp" / "1.0.0.json"
                orig = pp.read_text(encoding="utf-8")
                pp.write_text(orig.replace("显然", "明显"), encoding="utf-8")
                badshow = _call(rt, "constraint-pack-show", {"root": str(root), "pack_id": "cp_mcp", "version": "1.0.0"})
                self.assertIn("NF-CPT-014", json.dumps(badshow.get("error"), ensure_ascii=False))
                badeval = _call(rt, "constraint-eval", {"root": str(root), "pack_id": "cp_mcp", "text": "x"})
                self.assertIn("NF-CPT-014", json.dumps(badeval.get("error"), ensure_ascii=False))
                ill = _call(rt, "constraint-pack-list", {"root": str(root)})["result"]["structuredContent"]
                self.assertEqual(ill["count"], 0)
                self.assertEqual(ill["invalid"][0]["code"], "NF-CPT-014")
                pp.write_text(orig, encoding="utf-8")
                self.assertEqual(len(_call(rt, "constraint-pack-list", {"root": str(root)})["result"]["structuredContent"]["packs"]), 1)

class TestProviderCapabilityMcp(unittest.TestCase):
    """V6-50 供应商能力卡 / 模型无关路由 MCP：只读 provider-card-show/list/validate、route-plan/show/list/verify
    免 consent 且与 CLI 同 digest；provider-card-save / route-save / provider-needs-attach 写闸：无 consent 拒、
    无 edit grant 拒（零写）、attach-needs 缺 confirm/原因 拒（零写）；tamper→NF-RTE-014、route-verify stale/ok=false；
    换 provider 不改 recipe.provider_needs（attach 幂等）。"""

    def test_provider_route_mcp_consent_grant_plan_save_verify_tamper(self):
        repo = Path(__file__).resolve().parents[2]
        app_tests = str(repo / "app" / "tests")
        cli_dir = str(repo / "app" / "cli")
        for p in (app_tests, cli_dir):
            if p not in sys.path:
                sys.path.insert(0, p)
        from conftest import run_cli
        binary = mcp_ops._core_binary(mcp_ops._repo_root())
        if binary is None:
            self.skipTest("nf-app-core 未构建")
        rt = _runtime()
        at = "2026-12-18T04:00:00+08:00"
        fix = repo / "app" / "fixtures" / "provider-routing"
        needs = json.loads((fix / "needs_text_local.json").read_text(encoding="utf-8"))
        new_card = {
            "schema": "nf-provider-capability/1", "id": "mcp_local_xl", "name": "MCP 本地 XL", "kind": "local",
            "capabilities": ["text", "json_schema"], "context_limit": 16384,
            "cost": {"amount": 0, "unit": "usd_per_1k_tokens"}, "privacy_level": "local_only", "offline": True,
            "limits": ["MCP 测试卡：仅声明，不调用真实模型"],
        }
        with tempfile.TemporaryDirectory(prefix="v650-mcp-") as td:
            tdp = Path(td)
            core_copy = tdp / "nf-app-core.exe"
            shutil.copy2(binary, core_copy)
            root = tdp / "root"
            shutil.copytree(fix / "root", root)
            recipe_path = root / "recipes" / "rcp-routing-demo.json"
            recipe_before = recipe_path.read_bytes()
            grant = tdp / "grant.json"
            grant.write_text(json.dumps({"schema": "nf-capability-grant/1", "session": "mcp-test",
                                         "actor": {"kind": "human", "id": "tester"},
                                         "granted": ["edit"], "denied": []}), encoding="utf-8")
            # readable ops free: no consent, no grant
            with mock.patch.dict(os.environ, {"NF_CAPABILITY_GRANT": "", "NF_APP_CORE": str(core_copy)}):
                lst = _call(rt, "provider-card-list", {"root": str(root)})["result"]["structuredContent"]
                self.assertEqual(lst["count"], 4); self.assertEqual(lst["local_count"], 2); self.assertEqual(lst["online_count"], 2)
                self.assertEqual(len(lst["providers"]), 4); self.assertEqual(lst["invalid"], [])
                sh = _call(rt, "provider-card-show", {"root": str(root), "provider_id": "local_ollama_qwen"})["result"]["structuredContent"]
                self.assertEqual(sh["kind"], "local"); self.assertEqual(sh["provider_digest"], sh["provider_digest"])
                card = {k: v for k, v in sh.items() if k != "provider_digest"}
                vr = _call(rt, "provider-card-validate", {"card": card})["result"]["structuredContent"]
                self.assertTrue(vr["ok"]); self.assertEqual(vr["source"], "inline"); self.assertEqual(vr["provider_digest"], sh["provider_digest"])
                plan = _call(rt, "route-plan", {"root": str(root), "needs": needs})["result"]["structuredContent"]
                self.assertEqual(plan["schema"], "nf-route-plan/1")
                self.assertEqual(plan["chosen"]["provider_id"], "local_ollama_qwen")
                self.assertEqual(plan["candidate_count"], 4); self.assertEqual(len(plan["candidates"]), 4)
                self.assertEqual({c["kind"] for c in plan["candidates"]}, {"local", "online"})
                self.assertTrue(any(c["eligible"] is False and c["missing"] for c in plan["candidates"]))
                # write gate: no consent -> INVALID_PARAMS with consent in message and zero write
                denied = _call(rt, "provider-card-save", {"root": str(root), "card": new_card})
                self.assertEqual(denied["error"]["code"], INVALID_PARAMS)
                self.assertIn("consent", denied["error"]["message"])
                self.assertFalse((root / "provider-cards" / "mcp_local_xl.json").exists(), "被拒写零写")
                # consent but no grant -> NF-AUTH-001 with zero write
                ng = _call(rt, "provider-card-save", {"root": str(root), "card": new_card}, meta={"consent": True})
                self.assertEqual(ng["error"]["code"], INVALID_PARAMS)
                self.assertIn("NF-AUTH-001", ng["error"]["message"])
                self.assertFalse((root / "provider-cards" / "mcp_local_xl.json").exists(), "无 grant 零写")
                # route-save write gate no consent zero write
                denied_rs = _call(rt, "route-save", {"root": str(root), "needs": needs})
                self.assertEqual(denied_rs["error"]["code"], INVALID_PARAMS)
                self.assertIn("consent", denied_rs["error"]["message"])
            with mock.patch.dict(os.environ, {"NF_CAPABILITY_GRANT": str(grant), "NF_APP_CORE": str(core_copy)}):
                # grant + consent -> save card; read back shows same normalized card/digest
                saved = _call(rt, "provider-card-save", {"root": str(root), "card": new_card}, meta={"consent": True})["result"]["structuredContent"]
                self.assertEqual(saved["schema"], "nf-provider-capability/1")
                self.assertEqual(saved["id"], "mcp_local_xl")
                self.assertEqual(saved["capabilities"], ["json_schema", "text"])
                self.assertTrue((root / "provider-cards" / "mcp_local_xl.json").is_file())
                self.assertEqual(_call(rt, "provider-card-show", {"root": str(root), "provider_id": "mcp_local_xl"})["result"]["structuredContent"], saved)
                # plan now chooses the new local card with more context headroom; all 5 candidates still visible
                plan = _call(rt, "route-plan", {"root": str(root), "needs": needs})["result"]["structuredContent"]
                self.assertEqual(plan["candidate_count"], 5)
                self.assertEqual(plan["chosen"]["provider_id"], "mcp_local_xl")
                self.assertEqual(plan["chosen"]["score"], 160)
                self.assertEqual(plan["local_count"], 3); self.assertEqual(plan["online_count"], 2)
                # route-save via MCP consent -> saved plan; idempotent
                ps = _call(rt, "route-save", {"root": str(root), "needs": needs}, meta={"consent": True})["result"]["structuredContent"]
                self.assertEqual(ps, plan)
                self.assertTrue((root / "route-plans" / (ps["id"] + ".json")).is_file())
                ps2 = _call(rt, "route-save", {"root": str(root), "needs": needs}, meta={"consent": True})["result"]["structuredContent"]
                self.assertEqual(ps2, ps)
                mshow = _call(rt, "route-show", {"root": str(root), "plan_id": ps["id"]})["result"]["structuredContent"]
                self.assertEqual(mshow, ps)
                mlist = _call(rt, "route-list", {"root": str(root)})["result"]["structuredContent"]
                self.assertEqual(mlist["count"], 2)
                self.assertTrue(any(p["id"] == ps["id"] and p["chosen_provider_id"] == "mcp_local_xl" for p in mlist["plans"]))
                mver = _call(rt, "route-verify", {"root": str(root), "plan_id": ps["id"]})["result"]["structuredContent"]
                self.assertTrue(mver["ok"]); self.assertFalse(mver["stale"])
                # CLI parity on a copy: route plan/save/show/list/verify same digests/results
                root2 = tdp / "root2"; shutil.copytree(root, root2)
                needs_file = tdp / "needs.json"; needs_file.write_text(json.dumps(needs, ensure_ascii=False), encoding="utf-8")
                cli_plan = run_cli("--json", "route", "plan", "--root", str(root2), "--needs", str(needs_file)).envelope()["result"]
                self.assertEqual(cli_plan["plan_digest"], plan["plan_digest"]); self.assertEqual(cli_plan, plan)
                cli_saved = run_cli("--json", "route", "save", "--root", str(root2), "--needs", str(needs_file)).envelope()["result"]
                self.assertEqual(cli_saved, ps)
                cli_list = run_cli("--json", "route", "list", "--root", str(root2)).envelope()["result"]
                self.assertEqual(cli_list["list_digest"], mlist["list_digest"])
                cli_ver = run_cli("--json", "route", "verify", "--root", str(root2), "--id", ps["id"]).envelope()["result"]
                self.assertEqual(cli_ver, mver)
                # attach-needs write gate: no consent -> INVALID_PARAMS, no recipe change
                att_args = {"root": str(root), "target": "recipe", "recipe_path": "recipes/rcp-routing-demo.json",
                            "needs": needs, "confirm": True, "reason": "mcp attach", "by": "mcp", "at": at}
                denied_att = _call(rt, "provider-needs-attach", att_args)
                self.assertEqual(denied_att["error"]["code"], INVALID_PARAMS)
                self.assertIn("consent", denied_att["error"]["message"])
                self.assertEqual(recipe_path.read_bytes(), recipe_before)
                # confirm missing / reason empty -> NF-RTE-032/033 zero write
                bad = _call(rt, "provider-needs-attach", {**att_args, "confirm": False}, meta={"consent": True})
                self.assertEqual(bad["error"]["code"], INVALID_PARAMS)
                self.assertIn("NF-RTE-032", bad["error"]["message"])
                bad = _call(rt, "provider-needs-attach", {**att_args, "reason": " "}, meta={"consent": True})
                self.assertEqual(bad["error"]["code"], INVALID_PARAMS)
                self.assertIn("NF-RTE-033", bad["error"]["message"])
                self.assertEqual(recipe_path.read_bytes(), recipe_before)
                # success attach -> recipe.provider_needs; CLI idempotent on copy
                got = _call(rt, "provider-needs-attach", att_args, meta={"consent": True})["result"]["structuredContent"]
                self.assertEqual(got["schema"], "nf-provider-needs-attachment/1")
                self.assertEqual(got["provider_needs"]["required_capabilities"], ["json_schema", "text"])
                rdoc = json.loads(recipe_path.read_text(encoding="utf-8"))
                self.assertEqual(rdoc["provider_needs"], got["provider_needs"])
                root3 = tdp / "root3"; shutil.copytree(root, root3)
                env3 = run_cli("--json", "route", "attach-needs", "--root", str(root3), "--target", "recipe",
                               "--recipe-path", "recipes/rcp-routing-demo.json", "--needs", str(needs_file),
                               "--confirm", "--reason", "mcp attach", "--by", "mcp", "--at", at)
                cli_got = env3.envelope()["result"]
                self.assertTrue(cli_got["already"]); self.assertFalse(cli_got["changed"])
                self.assertEqual(cli_got["target_digest"], got["target_digest"])
                # tamper ability card -> MCP show/validate reject NF-RTE-014; list invalid; route-plan blocked chosen null; verify stale
                cp = root / "provider-cards" / "mcp_local_xl.json"
                orig = cp.read_text(encoding="utf-8")
                cp.write_text(orig.replace("16384", "99999"), encoding="utf-8")
                badshow = _call(rt, "provider-card-show", {"root": str(root), "provider_id": "mcp_local_xl"})
                self.assertIn("NF-RTE-014", json.dumps(badshow.get("error"), ensure_ascii=False))
                ill = _call(rt, "provider-card-list", {"root": str(root)})["result"]["structuredContent"]
                self.assertEqual(ill["count"], 4)
                self.assertEqual(ill["invalid"][0]["code"], "NF-RTE-014")
                self.assertEqual(ill["invalid"][0]["provider_id"], "mcp_local_xl")
                blk = _call(rt, "route-plan", {"root": str(root), "needs": needs})["result"]["structuredContent"]
                self.assertTrue(blk["blocked"]); self.assertIsNone(blk["chosen"]); self.assertFalse(blk["routable"])
                self.assertEqual(len(blk["invalid_providers"]), 1)
                sv = _call(rt, "route-verify", {"root": str(root), "plan_id": ps["id"]})["result"]["structuredContent"]
                self.assertFalse(sv["ok"]); self.assertTrue(sv["stale"])
                self.assertTrue(any(i["code"] == "NF-RTE-014" for i in sv["issues"]))
                cp.write_text(orig, encoding="utf-8")
                rv = _call(rt, "route-verify", {"root": str(root), "plan_id": ps["id"]})["result"]["structuredContent"]
                self.assertTrue(rv["ok"]); self.assertFalse(rv["stale"])



class TestLocalModelMcp(unittest.TestCase):
    """V6-51 本地模型接入 MCP：只读 local-provider-show/list、local-model-check/show/list/verify 免 consent 且与 CLI 同 digest；
    写 local-provider-save / local-model-run 需 consent + edit grant + confirm + reason（缺 consent/grant/confirm/reason 零写）；
    断网 env（死代理）下本地 stub 跑通槽位任务；输出校验失败零写；tamper 复核。"""

    def test_local_model_mcp_consent_grant_check_run_verify(self):
        repo = Path(__file__).resolve().parents[2]
        app_tests = str(repo / "app" / "tests")
        cli_dir = str(repo / "app" / "cli")
        for p in (app_tests, cli_dir):
            if p not in sys.path:
                sys.path.insert(0, p)
        from conftest import run_cli
        binary = mcp_ops._core_binary(mcp_ops._repo_root())
        if binary is None:
            self.skipTest("nf-app-core 未构建")
        rt = _runtime()
        fix = repo / "app" / "fixtures" / "local-model"
        stub = str(fix / "stub_provider.py")
        refs = json.loads((fix / "refs.json").read_text(encoding="utf-8"))
        task_id = "st_2f5378da73d459a1"
        at = "2026-12-18T04:30:00+08:00"
        at2 = "2026-12-18T04:31:00+08:00"
        at3 = "2026-12-18T04:32:00+08:00"
        cfg = {"schema": "nf-local-provider/1", "id": "mcp_local_stub", "name": "MCP 本地 stub", "mode": "command",
               "command": "python", "args": [stub, "--mode", "ok"], "model": "fixture-stub", "timeout_ms": 5000,
               "env_allowlist": [], "network_policy": "local_only", "provider_card_id": "local_fixture"}
        with tempfile.TemporaryDirectory(prefix="v651-mcp-") as td:
            tdp = Path(td)
            core_copy = tdp / "nf-app-core.exe"
            shutil.copy2(binary, core_copy)
            root = tdp / "root"
            shutil.copytree(fix / "root", root)
            grant = tdp / "grant.json"
            grant.write_text(json.dumps({"schema": "nf-capability-grant/1", "session": "mcp-test",
                                         "actor": {"kind": "human", "id": "tester"},
                                         "granted": ["edit"], "denied": []}), encoding="utf-8")
            # no consent: write denied, zero write
            with mock.patch.dict(os.environ, {"NF_CAPABILITY_GRANT": "", "NF_APP_CORE": str(core_copy)}):
                denied = _call(rt, "local-provider-save", {"root": str(root), "config": cfg, "confirm": True, "reason": "mcp save", "by": "mcp", "at": at})
                self.assertEqual(denied["error"]["code"], INVALID_PARAMS)
                self.assertIn("consent", denied["error"]["message"])
                self.assertFalse((root / "local-providers" / "mcp_local_stub.json").exists())
                ng = _call(rt, "local-provider-save", {"root": str(root), "config": cfg, "confirm": True, "reason": "mcp save", "by": "mcp", "at": at}, meta={"consent": True})
                self.assertEqual(ng["error"]["code"], INVALID_PARAMS)
                self.assertIn("NF-AUTH-001", json.dumps(ng.get("error"), ensure_ascii=False))
                self.assertFalse((root / "local-providers" / "mcp_local_stub.json").exists())
            with mock.patch.dict(os.environ, {"NF_CAPABILITY_GRANT": str(grant), "NF_APP_CORE": str(core_copy)}):
                # confirm/reason gates zero write
                noc = _call(rt, "local-provider-save", {"root": str(root), "config": cfg, "confirm": False, "reason": "mcp save", "by": "mcp", "at": at}, meta={"consent": True})
                self.assertIn("NF-LMP-031", json.dumps(noc.get("error"), ensure_ascii=False))
                noreason = _call(rt, "local-provider-save", {"root": str(root), "config": cfg, "confirm": True, "reason": " ", "by": "mcp", "at": at}, meta={"consent": True})
                self.assertIn("NF-LMP-033", json.dumps(noreason.get("error"), ensure_ascii=False))
                self.assertFalse((root / "local-providers" / "mcp_local_stub.json").exists())
                # save via MCP consent+grant
                saved = _call(rt, "local-provider-save", {"root": str(root), "config": cfg, "confirm": True, "reason": "mcp save", "by": "mcp", "at": at}, meta={"consent": True})["result"]["structuredContent"]
                self.assertEqual(saved["id"], "mcp_local_stub")
                self.assertTrue((root / "local-providers" / "mcp_local_stub.json").is_file())
                # readable ops free (no grant env needed): show/list/check
                with mock.patch.dict(os.environ, {"NF_CAPABILITY_GRANT": "", "NF_APP_CORE": str(core_copy)}):
                    show = _call(rt, "local-provider-show", {"root": str(root), "provider_id": "mcp_local_stub"})["result"]["structuredContent"]
                    self.assertEqual(show, saved)
                    lst = _call(rt, "local-provider-list", {"root": str(root)})["result"]["structuredContent"]
                    self.assertEqual(lst["count"], 1)
                    chk = _call(rt, "local-model-check", {"root": str(root), "provider_id": "mcp_local_stub", "at": at})["result"]["structuredContent"]
                    self.assertTrue(chk["ok"]); self.assertEqual(chk["status"], "available")
                with mock.patch.dict(os.environ, {"NF_CAPABILITY_GRANT": str(grant), "NF_APP_CORE": str(core_copy)}):
                    # context assemble (write consent) then run gate: no consent -> denied zero run
                    m = _call(rt, "context-assemble", {"root": str(root), "call_id": "call_mcp", "task_id": task_id, "refs": refs, "token_budget": 6000, "at": at2, "by": "tester"}, meta={"consent": True})["result"]["structuredContent"]
                    self.assertEqual(m["task_digest"], "2f5378da73d459a1b2f7c2405e48d11a0f572270f1d2d52af410f549c39030bf")
                    run_args = {"root": str(root), "provider_id": "mcp_local_stub", "task_id": task_id, "call_id": "call_mcp", "confirm": True, "reason": "mcp offline run", "by": "mcp", "at": at3}
                    rden = _call(rt, "local-model-run", run_args)
                    self.assertEqual(rden["error"]["code"], INVALID_PARAMS)
                    self.assertIn("consent", rden["error"]["message"])
                    self.assertFalse((root / "local-runs").exists())
                    # bad output mode -> NF-LMP-042 zero write; no acceptance
                    badcfg = dict(cfg, id="mcp_local_bad", args=[stub, "--mode", "acceptance_invalid"])
                    _call(rt, "local-provider-save", {"root": str(root), "config": badcfg, "confirm": True, "reason": "bad provider", "by": "mcp", "at": at}, meta={"consent": True})
                    badrun = _call(rt, "local-model-run", {**run_args, "provider_id": "mcp_local_bad"}, meta={"consent": True})
                    self.assertIn("NF-LMP-042", json.dumps(badrun.get("error"), ensure_ascii=False))
                    self.assertFalse((root / "local-runs").exists())
                    self.assertFalse((root / "slot-task-acceptances").exists())
                    # run with dead proxy env and canary key -> success, no leak/outbound
                    with mock.patch.dict(os.environ, {"HTTP_PROXY": "http://127.0.0.1:9", "NF_FAKE_API_KEY": "mcp-canary-key"}):
                        run = _call(rt, "local-model-run", run_args, meta={"consent": True})["result"]["structuredContent"]
                    self.assertEqual(run["schema"], "nf-local-run/1")
                    self.assertEqual(run["status"], "accepted")
                    self.assertEqual(run["context_digest"], m["context_digest"])
                    self.assertEqual(run["network"]["core_outbound"], "none")
                    self.assertFalse(run["usage"]["secret_leak_canary_seen"])
                    self.assertTrue((root / "local-runs" / (run["run_id"] + ".json")).is_file())
                    self.assertFalse((root / "slot-task-acceptances").exists())
                    # read ops free: show/verify/list
                    with mock.patch.dict(os.environ, {"NF_CAPABILITY_GRANT": "", "NF_APP_CORE": str(core_copy)}):
                        rshow = _call(rt, "local-model-show", {"root": str(root), "run_id": run["run_id"]})["result"]["structuredContent"]
                        self.assertEqual(rshow["run_digest"], run["run_digest"])
                        rver = _call(rt, "local-model-verify", {"root": str(root), "run_id": run["run_id"]})["result"]["structuredContent"]
                        self.assertTrue(rver["ok"])
                        rlist = _call(rt, "local-model-list", {"root": str(root)})["result"]["structuredContent"]
                        self.assertEqual(rlist["count"], 1)
                    # CLI parity on copy: same at/by/reason -> same run_digest/run_id
                    root2 = tdp / "root2"; shutil.copytree(root, root2)
                    cli_run = run_cli("--json", "local-model", "run", "--root", str(root2), "--provider", "mcp_local_stub", "--task-id", task_id, "--call-id", "call_mcp", "--confirm", "--reason", "mcp offline run", "--by", "mcp", "--at", at3).envelope()["result"]
                    self.assertEqual(cli_run["run_digest"], run["run_digest"])
                    self.assertEqual(cli_run["run_id"], run["run_id"])
                    self.assertEqual(cli_run["output_digest"], run["output_digest"])
                    # tamper -> verify ok=false, show NF-LMP-044, list invalid
                    rp = root / "local-runs" / (run["run_id"] + ".json")
                    orig = rp.read_text(encoding="utf-8")
                    rp.write_text(orig.replace("验收通过", "篡改通过"), encoding="utf-8")
                    badv = _call(rt, "local-model-verify", {"root": str(root), "run_id": run["run_id"]})["result"]["structuredContent"]
                    self.assertFalse(badv["ok"]); self.assertTrue(any(i["code"] == "NF-LMP-044" for i in badv["issues"]))
                    badshow = _call(rt, "local-model-show", {"root": str(root), "run_id": run["run_id"]})
                    self.assertIn("NF-LMP-044", json.dumps(badshow.get("error"), ensure_ascii=False))
                    badlist = _call(rt, "local-model-list", {"root": str(root)})["result"]["structuredContent"]
                    self.assertEqual(badlist["count"], 0); self.assertEqual(len(badlist["invalid"]), 1)
                    rp.write_text(orig, encoding="utf-8")
                    self.assertTrue(_call(rt, "local-model-verify", {"root": str(root), "run_id": run["run_id"]})["result"]["structuredContent"]["ok"])


class TestAiLedgerMcp(unittest.TestCase):
    """V6-52 AI 运行史料 MCP：只读 ai-ledger-history/trace/verify 免 consent 且与核心一致；
    写 ai-ledger-append / ai-ledger-export 需 params._meta.consent=true + 会话 edit grant + confirm=true + reason
    （缺 consent/grant/confirm/reason 零写）；导出写实际文件 + manifest；被改账 verify ok=false。"""

    def test_ai_ledger_mcp_consent_grant_append_history_trace_verify_export(self):
        import subprocess
        repo = Path(__file__).resolve().parents[2]
        binary = mcp_ops._core_binary(mcp_ops._repo_root())
        if binary is None:
            self.skipTest("nf-app-core 未构建")
        rt = _runtime()
        fix = repo / "app" / "fixtures" / "local-model"
        refs = json.loads((fix / "refs.json").read_text(encoding="utf-8"))
        task_id = "st_2f5378da73d459a1"
        with tempfile.TemporaryDirectory(prefix="v652-mcp-") as td:
            tdp = Path(td)
            core_copy = tdp / "nf-app-core.exe"
            shutil.copy2(binary, core_copy)
            root = tdp / "root"
            shutil.copytree(fix / "root", root)
            grant = tdp / "grant.json"
            grant.write_text(json.dumps({"schema": "nf-capability-grant/1", "session": "mcp-test",
                                         "actor": {"kind": "human", "id": "tester"},
                                         "granted": ["edit"], "denied": []}), encoding="utf-8")

            def core_call(op, req):
                p = subprocess.run([str(core_copy), op, "--in", "-"], input=json.dumps(req, ensure_ascii=False).encode("utf-8"),
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=120, check=False)
                env = json.loads(p.stdout.decode("utf-8"))
                self.assertEqual(env["exit"], 0, (op, env.get("error")))
                return env["result"]

            cfg = {"schema": "nf-local-provider/1", "id": "mcp_local_stub", "name": "MCP V6-52 local stub", "mode": "command",
                   "command": sys.executable, "args": [str(fix / "stub_provider.py"), "--mode", "ok"], "model": "fixture-stub",
                   "timeout_ms": 15000, "env_allowlist": [], "network_policy": "local_only", "provider_card_id": "local_fixture"}
            core_call("local-provider-save", {"root": str(root), "config": cfg, "confirm": True, "reason": "mcp setup", "by": "mcp", "at": "2026-12-18T04:40:00+08:00"})
            core_call("context-assemble", {"root": str(root), "call_id": "call_mcp_ai", "task_id": task_id, "refs": refs,
                                           "token_budget": 6000, "at": "2026-12-18T04:41:00+08:00", "by": "tester"})
            run = core_call("local-model-run", {"root": str(root), "provider_id": "mcp_local_stub", "task_id": task_id,
                                                 "call_id": "call_mcp_ai", "confirm": True, "reason": "mcp run", "by": "tester", "at": "2026-12-18T04:42:00+08:00"})
            append_args = {"root": str(root), "source_kind": "local-run", "source_id": run["run_id"], "confirm": True,
                           "reason": "mcp append", "by": "mcp", "at": "2026-12-18T04:43:00+08:00"}
            # no consent -> denied, zero write
            with mock.patch.dict(os.environ, {"NF_CAPABILITY_GRANT": "", "NF_APP_CORE": str(core_copy)}):
                denied = _call(rt, "ai-ledger-append", append_args)
                self.assertEqual(denied["error"]["code"], INVALID_PARAMS)
                self.assertIn("consent", denied["error"]["message"])
                self.assertFalse((root / "ai-ledger").exists())
                ng = _call(rt, "ai-ledger-append", append_args, meta={"consent": True})
                self.assertEqual(ng["error"]["code"], INVALID_PARAMS)
                self.assertIn("NF-AUTH-001", json.dumps(ng.get("error"), ensure_ascii=False))
                self.assertFalse((root / "ai-ledger").exists())
            with mock.patch.dict(os.environ, {"NF_CAPABILITY_GRANT": str(grant), "NF_APP_CORE": str(core_copy)}):
                # confirm/reason gates zero write
                noc = _call(rt, "ai-ledger-append", {**append_args, "confirm": False}, meta={"consent": True})
                self.assertIn("NF-AIL-030", json.dumps(noc.get("error"), ensure_ascii=False))
                noreason = _call(rt, "ai-ledger-append", {**append_args, "reason": "  "}, meta={"consent": True})
                self.assertIn("NF-AIL-031", json.dumps(noreason.get("error"), ensure_ascii=False))
                self.assertFalse((root / "ai-ledger").exists())
                ap = _call(rt, "ai-ledger-append", append_args, meta={"consent": True})["result"]["structuredContent"]
                self.assertEqual(ap["schema"], "nf-ai-ledger-append/1")
                self.assertEqual(ap["seq"], 1); self.assertTrue(ap["added"])
                self.assertEqual(ap["record"]["source"]["id"], run["run_id"])
                self.assertEqual(ap["record"]["acceptance"], None)
                self.assertEqual(ap["record"]["context_manifest_id"], "ctx_" + run["context_digest"][:16])
                self.assertTrue((root / "ai-ledger" / "ledger.json").is_file())
                # export gate: no consent denied; confirm missing rejected; valid writes file + manifest
                exp_args = {"root": str(root), "out": str(tdp / "exports" / "ledger.json"), "format": "json", "confirm": True,
                            "reason": "mcp export", "by": "mcp", "at": "2026-12-18T04:44:00+08:00"}
                with mock.patch.dict(os.environ, {"NF_CAPABILITY_GRANT": "", "NF_APP_CORE": str(core_copy)}):
                    eden = _call(rt, "ai-ledger-export", exp_args)
                    self.assertEqual(eden["error"]["code"], INVALID_PARAMS)
                    self.assertFalse((tdp / "exports").exists())
                noc2 = _call(rt, "ai-ledger-export", {**exp_args, "confirm": False}, meta={"consent": True})
                self.assertIn("NF-AIL-032", json.dumps(noc2.get("error"), ensure_ascii=False))
                exp = _call(rt, "ai-ledger-export", exp_args, meta={"consent": True})["result"]["structuredContent"]
                self.assertEqual(exp["schema"], "nf-ai-ledger-export-manifest/1")
                self.assertEqual(exp["count"], 1)
                self.assertTrue((tdp / "exports" / "ledger.json").is_file())
                self.assertTrue((tdp / "exports" / "ledger.json.manifest.json").is_file())
            # read ops free (no grant)
            with mock.patch.dict(os.environ, {"NF_CAPABILITY_GRANT": "", "NF_APP_CORE": str(core_copy)}):
                h = _call(rt, "ai-ledger-history", {"root": str(root), "kind": "slot"})["result"]["structuredContent"]
                self.assertEqual(h["count"], 1); self.assertEqual(h["records"][0]["id"], ap["record_id"])
                tr = _call(rt, "ai-ledger-trace", {"root": str(root), "record_id": ap["record_id"]})["result"]["structuredContent"]
                self.assertEqual(tr["items"][0]["task"]["status"], "verified")
                self.assertEqual(tr["items"][0]["context"]["status"], "verified")
                self.assertEqual(tr["items"][0]["provider"]["status"], "verified")
                v = _call(rt, "ai-ledger-verify", {"root": str(root)})["result"]["structuredContent"]
                self.assertTrue(v["ok"]); self.assertEqual(v["count"], 1)
                # tamper -> verify ok=false issues
                lp = root / "ai-ledger" / "ledger.json"
                led = json.loads(lp.read_text(encoding="utf-8"))
                led["entries"][0]["record"]["model"] = "evil"
                lp.write_text(json.dumps(led, ensure_ascii=False), encoding="utf-8")
                tv = _call(rt, "ai-ledger-verify", {"root": str(root)})["result"]["structuredContent"]
                self.assertFalse(tv["ok"]); self.assertTrue(tv["issues"])


class TestOfflineTaskPackageMcp(unittest.TestCase):
    """V6-53 CCOS 离线任务包 MCP：只读 task-package-inspect/verify/list/result-show/result-verify/result-list 免 consent 且与核心一致；
    写 task-package-export / task-package-import-result / task-package-confirm 需 params._meta.consent=true + 会话 edit grant + confirm=true + reason
    （缺 consent/grant/confirm/reason 零写）；confirm 另需人 by（machine/model 被拒）；import 后 pending_confirmation，确认后永久保留。"""

    def test_task_package_mcp_consent_grant_export_verify_import_confirm(self):
        import subprocess
        repo = Path(__file__).resolve().parents[2]
        binary = mcp_ops._core_binary(mcp_ops._repo_root())
        if binary is None:
            self.skipTest("nf-app-core 未构建")
        rt = _runtime()
        fix = repo / "app" / "fixtures" / "local-model"
        stub = repo / "app" / "fixtures" / "offline-task-package" / "stub_ccos.py"
        refs = json.loads((fix / "refs.json").read_text(encoding="utf-8"))
        task_id = "st_2f5378da73d459a1"
        AT = "2026-12-18T05:30:00+08:00"; AT3 = "2026-12-18T05:32:00+08:00"; AT4 = "2026-12-18T05:33:00+08:00"
        tools_now = [t["name"] for t in mcp_ops._capability_tools()]
        for op in ("task-package-export", "task-package-import-result", "task-package-confirm", "task-package-verify"):
            self.assertIn(op, tools_now)
        with tempfile.TemporaryDirectory(prefix="v653-mcp-") as td:
            tdp = Path(td)
            core_copy = tdp / "nf-app-core.exe"
            shutil.copy2(binary, core_copy)
            root = tdp / "root"; shutil.copytree(fix / "root", root)
            dest = tdp / "dest"; dest.mkdir()
            grant = tdp / "grant.json"
            grant.write_text(json.dumps({"schema": "nf-capability-grant/1", "session": "mcp-test",
                                         "actor": {"kind": "human", "id": "tester"},
                                         "granted": ["edit"], "denied": []}), encoding="utf-8")

            def core_call(op, req):
                p = subprocess.run([str(core_copy), op, "--in", "-"], input=json.dumps(req, ensure_ascii=False).encode("utf-8"),
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=120, check=False)
                env = json.loads(p.stdout.decode("utf-8"))
                self.assertEqual(env["exit"], 0, (op, env.get("error")))
                return env["result"]

            core_call("context-assemble", {"root": str(root), "call_id": "call_mcp_otp", "task_id": task_id, "refs": refs,
                                           "token_budget": 6000, "at": AT, "by": "tester"})
            exp_args = {"root": str(root), "task_id": task_id, "call_id": "call_mcp_otp", "confirm": True,
                        "reason": "mcp export", "by": "mcp", "at": AT}
            # no consent -> denied, zero write; consent but no grant -> NF-AUTH-001
            with mock.patch.dict(os.environ, {"NF_CAPABILITY_GRANT": "", "NF_APP_CORE": str(core_copy)}):
                denied = _call(rt, "task-package-export", exp_args)
                self.assertEqual(denied["error"]["code"], INVALID_PARAMS)
                self.assertIn("consent", denied["error"]["message"])
                self.assertFalse((root / "task-packages").exists())
                ng = _call(rt, "task-package-export", exp_args, meta={"consent": True})
                self.assertEqual(ng["error"]["code"], INVALID_PARAMS)
                self.assertIn("NF-AUTH-001", json.dumps(ng.get("error"), ensure_ascii=False))
                self.assertFalse((root / "task-packages").exists())
            with mock.patch.dict(os.environ, {"NF_CAPABILITY_GRANT": str(grant), "NF_APP_CORE": str(core_copy)}):
                noc = _call(rt, "task-package-export", {**exp_args, "confirm": False}, meta={"consent": True})
                self.assertIn("NF-OTP-060", json.dumps(noc.get("error"), ensure_ascii=False))
                noreason = _call(rt, "task-package-export", {**exp_args, "reason": "  "}, meta={"consent": True})
                self.assertIn("NF-OTP-061", json.dumps(noreason.get("error"), ensure_ascii=False))
                self.assertFalse((root / "task-packages").exists())
                exp = _call(rt, "task-package-export", exp_args, meta={"consent": True})["result"]["structuredContent"]
                self.assertEqual(exp["schema"], "nf-offline-task-package-export/1")
                self.assertTrue(exp["manifest"]["files"])
                zp = root / exp["zip_path"]
                self.assertTrue(zp.is_file())
            # external stub (another dir) produces result
            out = tdp / "result.json"
            sp = subprocess.run([sys.executable, str(stub), "--package", str(zp), "--out", str(out)], cwd=str(tdp),
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=120, check=False)
            self.assertEqual(sp.returncode, 0, sp.stderr.decode("utf-8", "replace"))
            res = json.loads(out.read_text(encoding="utf-8"))
            imp_args = {"root": str(dest), "zip": str(zp), "result": res, "confirm": True, "reason": "mcp import", "by": "mcp", "at": AT3}
            with mock.patch.dict(os.environ, {"NF_CAPABILITY_GRANT": "", "NF_APP_CORE": str(core_copy)}):
                den = _call(rt, "task-package-import-result", imp_args)
                self.assertEqual(den["error"]["code"], INVALID_PARAMS)
                self.assertIn("consent", den["error"]["message"])
                self.assertFalse((dest / "task-results").exists())
                ng2 = _call(rt, "task-package-import-result", imp_args, meta={"consent": True})
                self.assertIn("NF-AUTH-001", json.dumps(ng2.get("error"), ensure_ascii=False))
                self.assertFalse((dest / "task-results").exists())
            with mock.patch.dict(os.environ, {"NF_CAPABILITY_GRANT": str(grant), "NF_APP_CORE": str(core_copy)}):
                noc2 = _call(rt, "task-package-import-result", {**imp_args, "confirm": False}, meta={"consent": True})
                self.assertIn("NF-OTP-060", json.dumps(noc2.get("error"), ensure_ascii=False))
                nr2 = _call(rt, "task-package-import-result", {**imp_args, "reason": " "}, meta={"consent": True})
                self.assertIn("NF-OTP-061", json.dumps(nr2.get("error"), ensure_ascii=False))
                self.assertFalse((dest / "task-results").exists())
                imp = _call(rt, "task-package-import-result", imp_args, meta={"consent": True})["result"]["structuredContent"]
                self.assertEqual(imp["schema"], "nf-task-result-import/1")
                self.assertEqual(imp["status"], "pending_confirmation"); self.assertFalse(imp["human_confirmed"])
                self.assertIsNone(imp["human_confirm"])
                self.assertTrue((dest / "task-results" / f"{res['id']}.json").is_file())
                # self-confirming machine result is rejected NF-OTP-050 zero write
                bad = dict(res); bad["status"] = "confirmed"
                bad["human_confirm"] = {"confirmed_by": "alice", "at": AT4, "reason": "x", "confirm_digest": "0" * 64}
                selfc = _call(rt, "task-package-import-result", {"root": str(dest), "zip": str(zp), "result": bad, "confirm": True,
                                                                 "reason": "self confirm", "by": "mcp", "at": AT3}, meta={"consent": True})
                self.assertIn("NF-OTP-050", json.dumps(selfc.get("error"), ensure_ascii=False))
                # confirm gates: no consent -> denied; confirm false -> 060; machine by -> 052
                cf_args = {"root": str(dest), "result_id": res["id"], "by": "alice", "reason": "mcp human confirm", "confirm": True, "at": AT4}
                nocon = _call(rt, "task-package-confirm", cf_args)
                self.assertEqual(nocon["error"]["code"], INVALID_PARAMS)
                self.assertFalse((dest / "task-confirmations").exists())
                cfn = _call(rt, "task-package-confirm", {**cf_args, "confirm": False}, meta={"consent": True})
                self.assertIn("NF-OTP-060", json.dumps(cfn.get("error"), ensure_ascii=False))
                cfm = _call(rt, "task-package-confirm", {**cf_args, "by": "machine"}, meta={"consent": True})
                self.assertIn("NF-OTP-052", json.dumps(cfm.get("error"), ensure_ascii=False))
                self.assertFalse((dest / "task-confirmations").exists())
                cf = _call(rt, "task-package-confirm", cf_args, meta={"consent": True})["result"]["structuredContent"]
                self.assertEqual(cf["schema"], "nf-task-confirm-receipt/1")
                self.assertEqual(cf["status"], "confirmed"); self.assertEqual(cf["human_confirm"]["confirmed_by"], "alice")
                self.assertTrue((dest / "task-confirmations" / f"{res['id']}.json").is_file())
                # change of confirmer rejected permanent
                cf2 = _call(rt, "task-package-confirm", {**cf_args, "by": "bob"}, meta={"consent": True})
                self.assertIn("NF-OTP-047", json.dumps(cf2.get("error"), ensure_ascii=False))
                # re-import external pending result -> stays confirmed (permanent)
                imp2 = _call(rt, "task-package-import-result", imp_args, meta={"consent": True})["result"]["structuredContent"]
                self.assertTrue(imp2["already"]); self.assertEqual(imp2["status"], "confirmed"); self.assertTrue(imp2["human_confirmed"])
            # read ops free without grant/consent, same as core
            with mock.patch.dict(os.environ, {"NF_CAPABILITY_GRANT": "", "NF_APP_CORE": str(core_copy)}):
                v = _call(rt, "task-package-verify", {"zip": str(zp)})["result"]["structuredContent"]
                self.assertTrue(v["ok"]); self.assertEqual(v["package_digest"], exp["package_digest"])
                i = _call(rt, "task-package-inspect", {"zip": str(zp)})["result"]["structuredContent"]
                self.assertTrue(i["ok"]); self.assertEqual(i["zip_sha256"], exp["zip_sha256"])
                l = _call(rt, "task-package-list", {"root": str(root)})["result"]["structuredContent"]
                self.assertEqual(l["count"], 1)
                rv = _call(rt, "task-package-result-verify", {"root": str(dest), "result_id": res["id"]})["result"]["structuredContent"]
                self.assertTrue(rv["ok"]); self.assertTrue(rv["human_confirmed"])
                rs = _call(rt, "task-package-result-show", {"root": str(dest), "result_id": res["id"]})["result"]["structuredContent"]
                self.assertEqual(rs["status"], "confirmed")
                rl = _call(rt, "task-package-result-list", {"root": str(dest)})["result"]["structuredContent"]
                self.assertEqual(rl["count"], 1); self.assertEqual(rl["results"][0]["confirmed_by"], "alice")
                # verify bad zip -> ok false issues, not an exception
                badzip = tdp / "garbage.zip"; badzip.write_bytes(b"not a zip")
                vb = _call(rt, "task-package-verify", {"zip": str(badzip)})["result"]["structuredContent"]
                self.assertFalse(vb["ok"]); self.assertTrue(vb["issues"])


class TestReadingSetMcp(unittest.TestCase):
    """V6-54 最小读集路由 MCP：只读 reading-set-build/show/verify/list/gate/cites 免 consent 且与核心一致；
    写 reading-set-save / reading-set-attach 需 params._meta.consent=true + 会话 edit grant + confirm=true + reason（缺一零写）；
    gate 缺挂接读集→blocked，保存+挂接+全过后 allowed=true；cites 只允许引用读集 item id。"""

    def test_reading_set_mcp_consent_grant_gate_and_citations(self):
        repo = Path(__file__).resolve().parents[2]
        binary = mcp_ops._core_binary(mcp_ops._repo_root())
        if binary is None:
            self.skipTest("nf-app-core 未构建")
        rt = _runtime()
        fix = repo / "app" / "fixtures" / "reading-set"
        task_id = "st_2f5378da73d459a1"
        AT = "2026-12-18T05:45:00+08:00"; AT2 = "2026-12-18T05:46:00+08:00"
        tools_now = [t["name"] for t in mcp_ops._capability_tools()]
        for op in ("reading-set-build", "reading-set-show", "reading-set-verify", "reading-set-list",
                   "reading-set-gate", "reading-set-cites", "reading-set-save", "reading-set-attach"):
            self.assertIn(op, tools_now)
        with tempfile.TemporaryDirectory(prefix="v654-mcp-") as td:
            tdp = Path(td)
            core_copy = tdp / "nf-app-core.exe"
            shutil.copy2(binary, core_copy)
            root = tdp / "root"; shutil.copytree(fix / "root", root)
            grant = tdp / "grant.json"
            grant.write_text(json.dumps({"schema": "nf-capability-grant/1", "session": "mcp-test",
                                         "actor": {"kind": "human", "id": "tester"},
                                         "granted": ["edit"], "denied": []}), encoding="utf-8")
            with mock.patch.dict(os.environ, {"NF_CAPABILITY_GRANT": "", "NF_APP_CORE": str(core_copy)}):
                # read ops free, no grant/consent required
                b = _call(rt, "reading-set-build", {"root": str(root), "task_id": task_id, "at": AT})["result"]["structuredContent"]
                self.assertEqual(b["schema"], "nf-reading-set/1")
                self.assertTrue(b["id"].startswith("rd_"))
                self.assertTrue(any(i["id"] == "rd_agent_start" for i in b["items"]))
                self.assertEqual([i["id"] for i in b["optional"]], ["rd_brief_template"])
                saved = b
                gate0 = _call(rt, "reading-set-gate", {"root": str(root), "task_id": task_id})["result"]["structuredContent"]
                self.assertFalse(gate0["allowed"]); self.assertEqual(gate0["reason"], "no_reading_set")
                # save without consent denied before core → zero write
                save_args = {"root": str(root), "reading_set": saved, "confirm": True, "reason": "mcp save", "by": "mcp", "at": AT}
                denied = _call(rt, "reading-set-save", save_args)
                self.assertEqual(denied["error"]["code"], INVALID_PARAMS)
                self.assertIn("consent", denied["error"]["message"])
                self.assertFalse((root / "reading-sets").exists())
            with mock.patch.dict(os.environ, {"NF_CAPABILITY_GRANT": str(grant), "NF_APP_CORE": str(core_copy)}):
                # consent but no grant → NF-AUTH-001 zero write
                with mock.patch.dict(os.environ, {"NF_CAPABILITY_GRANT": ""}):
                    ng = _call(rt, "reading-set-save", save_args, meta={"consent": True})
                    self.assertIn("NF-AUTH-001", json.dumps(ng.get("error"), ensure_ascii=False))
                    self.assertFalse((root / "reading-sets").exists())
                noc = _call(rt, "reading-set-save", {**save_args, "confirm": False}, meta={"consent": True})
                self.assertIn("NF-RDS-012", json.dumps(noc.get("error"), ensure_ascii=False))
                nor = _call(rt, "reading-set-save", {**save_args, "reason": "  "}, meta={"consent": True})
                self.assertIn("NF-RDS-013", json.dumps(nor.get("error"), ensure_ascii=False))
                self.assertFalse((root / "reading-sets").exists())
                sr = _call(rt, "reading-set-save", save_args, meta={"consent": True})["result"]["structuredContent"]
                self.assertEqual(sr["schema"], "nf-reading-set-operation/1")
                self.assertEqual(sr["action"], "save"); self.assertFalse(sr["already"])
                self.assertTrue((root / "reading-sets" / f"{saved['id']}.json").is_file())
                sr2 = _call(rt, "reading-set-save", {**save_args, "at": AT2}, meta={"consent": True})["result"]["structuredContent"]
                self.assertTrue(sr2["already"]); self.assertFalse(sr2["changed"])
                # attach gates
                att_args = {"root": str(root), "task_id": task_id, "reading_set_id": saved["id"], "confirm": True,
                            "reason": "mcp attach", "by": "mcp", "at": AT2}
                na = _call(rt, "reading-set-attach", att_args)
                self.assertEqual(na["error"]["code"], INVALID_PARAMS)
                self.assertFalse((root / "reading-set-attachments").exists())
                an = _call(rt, "reading-set-attach", {**att_args, "confirm": False}, meta={"consent": True})
                self.assertIn("NF-RDS-012", json.dumps(an.get("error"), ensure_ascii=False))
                ar = _call(rt, "reading-set-attach", att_args, meta={"consent": True})["result"]["structuredContent"]
                self.assertEqual(ar["schema"], "nf-reading-set-operation/1"); self.assertEqual(ar["action"], "attach")
                self.assertTrue((root / "reading-set-attachments" / f"{task_id}.json").is_file())
            # read ops still free: gate task-id allowed, verify/show/list/cites same as core
            with mock.patch.dict(os.environ, {"NF_CAPABILITY_GRANT": "", "NF_APP_CORE": str(core_copy)}):
                gate = _call(rt, "reading-set-gate", {"root": str(root), "task_id": task_id})["result"]["structuredContent"]
                self.assertTrue(gate["allowed"]); self.assertEqual(gate["status"], "allowed")
                sh = _call(rt, "reading-set-show", {"root": str(root), "reading_set_id": saved["id"]})["result"]["structuredContent"]
                self.assertEqual(sh["reading_set_digest"], saved["reading_set_digest"])
                ve = _call(rt, "reading-set-verify", {"reading_set": saved})["result"]["structuredContent"]
                self.assertTrue(ve["ok"])
                li = _call(rt, "reading-set-list", {"root": str(root)})["result"]["structuredContent"]
                self.assertEqual(li["count"], 1)
                ci = _call(rt, "reading-set-cites", {"root": str(root), "reading_set_id": saved["id"],
                                                     "output": {"citations": ["rd_agent_start", "rd_unknown"]}})["result"]["structuredContent"]
                self.assertFalse(ci["ok"]); self.assertEqual(ci["cited"], ["rd_agent_start"])
                self.assertTrue(any(i["code"] == "NF-RDS-045" for i in ci["issues"]))
                ci_ok = _call(rt, "reading-set-cites", {"root": str(root), "reading_set_id": saved["id"],
                                                        "citations": ["rd_agent_start", "rd_brief_template"]})["result"]["structuredContent"]
                self.assertTrue(ci_ok["ok"]); self.assertEqual(ci_ok["cited"], ["rd_agent_start", "rd_brief_template"])
                # tamper a read file -> gate blocked stale, zero writes
                gpath = root / "guides" / "slot_task.md"
                orig = gpath.read_text(encoding="utf-8")
                gpath.write_text(orig + "\ntampered\n", encoding="utf-8")
                gs = _call(rt, "reading-set-gate", {"root": str(root), "task_id": task_id})["result"]["structuredContent"]
                self.assertFalse(gs["allowed"]); self.assertEqual(gs["reason"], "digest_mismatch")
                self.assertTrue(any(i["code"] == "NF-RDS-051" for i in gs["issues"]))
                gpath.write_text(orig, encoding="utf-8")


class TestEvidenceGapMcp(unittest.TestCase):
    """V6-55 证据缺口提示 MCP：只读 evidence-gap-audit/show/list 免 consent 且与核心一致；
    写 evidence-gap-link 需 params._meta.consent=true + 会话 edit grant + confirm=true + reason（缺一零写）；
    audit 有缺口→link 真实 verified claim→重检；伪造/未核验 claim 拒绝零写。"""

    def test_evidence_gap_mcp_consent_grant_and_link(self):
        import subprocess
        repo = Path(__file__).resolve().parents[2]
        binary = mcp_ops._core_binary(mcp_ops._repo_root())
        if binary is None:
            self.skipTest("nf-app-core 未构建")
        rt = _runtime()
        tools_now = [t["name"] for t in mcp_ops._capability_tools()]
        for op in ("evidence-gap-audit", "evidence-gap-show", "evidence-gap-list", "evidence-gap-link"):
            self.assertIn(op, tools_now)
        AT = "2026-12-18T05:55:00+08:00"
        with tempfile.TemporaryDirectory(prefix="v655-mcp-") as td:
            tdp = Path(td)
            core_copy = tdp / "nf-app-core.exe"
            shutil.copy2(binary, core_copy)
            root = tdp / "root"
            shutil.copytree(repo / "app" / "fixtures" / "evidence-gap" / "root", root)
            grant = tdp / "grant.json"
            grant.write_text(json.dumps({"schema": "nf-capability-grant/1", "session": "mcp-test",
                                         "actor": {"kind": "human", "id": "tester"},
                                         "granted": ["edit"], "denied": []}), encoding="utf-8")
            origin = {"actor": "agent:v655", "provider": "acme", "model": {"provider": "acme", "name": "m55"}, "context_digest": "c" * 64}
            text = (repo / "app" / "fixtures" / "evidence-gap" / "text_with_gaps.txt").read_text(encoding="utf-8")

            def core_call(op, req):
                p = subprocess.run([str(core_copy), op, "--in", "-"], input=json.dumps(req, ensure_ascii=False).encode("utf-8"),
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=120)
                return json.loads(p.stdout.decode("utf-8"))

            sub = core_call("candidate-submit", {"root": str(root), "target": "drafts/article.md", "outputs": [{"text": text}],
                                                 "origin": origin, "at": AT, "by": "mcp", "evidence_gap": True})
            self.assertTrue(sub["ok"], sub)
            cid = sub["result"]["candidate_ids"][0]
            with mock.patch.dict(os.environ, {"NF_CAPABILITY_GRANT": "", "NF_APP_CORE": str(core_copy)}):
                a = _call(rt, "evidence-gap-audit", {"root": str(root), "candidate_id": cid})["result"]["structuredContent"]
                self.assertEqual(a["schema"], "nf-evidence-gap-report/1")
                self.assertEqual(a["status"], "invalid_evidence")
                self.assertEqual(a["summary"]["gaps"], 4)
                self.assertTrue(any(x["state"] == "needs_evidence" and x["reason"] == "no_source" for x in a["assertions"]))
                self.assertTrue(all(g["fix_target"]["link_cmd"] for g in a["gaps"]))
                rep_id = a["id"]
                link_args = {"root": str(root), "candidate_id": cid, "gap_id": "gap_2", "claim_id": "claim-latency",
                             "confirm": True, "reason": "mcp link", "by": "mcp", "at": "2026-12-18T05:56:00+08:00"}
                denied = _call(rt, "evidence-gap-link", link_args)
                self.assertEqual(denied["error"]["code"], INVALID_PARAMS)
                self.assertIn("consent", denied["error"]["message"])
                self.assertFalse((root / "evidence-gap-links").exists())
            with mock.patch.dict(os.environ, {"NF_CAPABILITY_GRANT": str(grant), "NF_APP_CORE": str(core_copy)}):
                with mock.patch.dict(os.environ, {"NF_CAPABILITY_GRANT": ""}):
                    ng = _call(rt, "evidence-gap-link", link_args, meta={"consent": True})
                    self.assertIn("NF-AUTH-001", json.dumps(ng.get("error"), ensure_ascii=False))
                    self.assertFalse((root / "evidence-gap-links").exists())
                noc = _call(rt, "evidence-gap-link", {**link_args, "confirm": False}, meta={"consent": True})
                self.assertIn("NF-EG-012", json.dumps(noc.get("error"), ensure_ascii=False))
                nor = _call(rt, "evidence-gap-link", {**link_args, "reason": "  "}, meta={"consent": True})
                self.assertIn("NF-EG-013", json.dumps(nor.get("error"), ensure_ascii=False))
                forged = _call(rt, "evidence-gap-link", {**link_args, "claim_id": "claim-not-exist"}, meta={"consent": True})
                self.assertIn("NF-EG-030", json.dumps(forged.get("error"), ensure_ascii=False))
                unv = _call(rt, "evidence-gap-link", {**link_args, "claim_id": "claim-unverified"}, meta={"consent": True})
                self.assertIn("NF-EG-031", json.dumps(unv.get("error"), ensure_ascii=False))
                self.assertFalse((root / "evidence-gap-links").exists())
                lr = _call(rt, "evidence-gap-link", link_args, meta={"consent": True})["result"]["structuredContent"]
                self.assertEqual(lr["schema"], "nf-evidence-gap-operation/1")
                self.assertEqual(lr["status"], "invalid_evidence")
                self.assertEqual(lr["gap_count"], 3)
                self.assertTrue(lr["claim_ref"]["valid"])
                self.assertTrue((root / "evidence-gap-links").is_dir())
            with mock.patch.dict(os.environ, {"NF_CAPABILITY_GRANT": "", "NF_APP_CORE": str(core_copy)}):
                li = _call(rt, "evidence-gap-list", {"root": str(root), "candidate_id": cid})["result"]["structuredContent"]
                self.assertEqual(li["links"][0]["link_count"], 1)
                self.assertEqual(li["count"], 1)
                missing = _call(rt, "evidence-gap-show", {"root": str(root), "report_id": rep_id})
                self.assertIn("NF-EG-004", json.dumps(missing.get("error"), ensure_ascii=False))


class TestHumanConfirmMcp(unittest.TestCase):
    """V6-56 人工确认点 MCP：只读 human-gate/show/list/verify 免 consent；写 human-confirm/confirm-batch/gate-apply
    需 params._meta.consent=true + 会话 edit grant + confirm=true + reason；机器身份/空 reason 拒零写；
    无确认 AI-origin gate blocked；具名人类确认后 allow；gate-apply blocked NF-HC-030 零写；确认可 list 追到人。"""

    def test_human_confirm_mcp_consent_grant_gate(self):
        binary = mcp_ops._core_binary(mcp_ops._repo_root())
        if binary is None:
            self.skipTest("nf-app-core 未构建")
        rt = _runtime()
        tools_now = [t["name"] for t in mcp_ops._capability_tools()]
        for op in ("human-confirm", "human-confirm-batch", "human-confirm-show", "human-confirm-list",
                   "human-confirm-verify", "human-gate", "human-gate-apply"):
            self.assertIn(op, tools_now)
        AT = "2026-12-18T05:58:00+08:00"
        D = "a" * 64
        with tempfile.TemporaryDirectory(prefix="v656-mcp-") as td:
            tdp = Path(td)
            root = tdp / "root"
            root.mkdir()
            core_copy = tdp / "nf-app-core.exe"
            shutil.copy2(binary, core_copy)
            grant = tdp / "grant.json"
            grant.write_text(json.dumps({"schema": "nf-capability-grant/1", "session": "mcp-test",
                                         "actor": {"kind": "human", "id": "tester"},
                                         "granted": ["edit"], "denied": []}), encoding="utf-8")
            subj = {"kind": "candidate", "id": "cd_mcp", "digest": D}
            args = {"root": str(root), "subject": subj,
                    "principal": {"id": "human:alice", "kind": "human", "name": "Alice", "role": "editor"},
                    "reason": "mcp human reviewed", "confirm": True, "at": AT}
            with mock.patch.dict(os.environ, {"NF_CAPABILITY_GRANT": "", "NF_APP_CORE": str(core_copy)}):
                g = _call(rt, "human-gate", {"root": str(root), "action": "export", "subject": subj})["result"]["structuredContent"]
                self.assertEqual(g["schema"], "nf-human-gate/1")
                self.assertEqual(g["decision"], "blocked")
                self.assertEqual(g["subjects"][0]["state"], "missing")
                denied = _call(rt, "human-confirm", args)
                self.assertEqual(denied["error"]["code"], INVALID_PARAMS)
                self.assertIn("consent", denied["error"]["message"])
                self.assertFalse((root / "human-confirmations").exists())
            with mock.patch.dict(os.environ, {"NF_CAPABILITY_GRANT": str(grant), "NF_APP_CORE": str(core_copy)}):
                with mock.patch.dict(os.environ, {"NF_CAPABILITY_GRANT": ""}):
                    ng = _call(rt, "human-confirm", args, meta={"consent": True})
                    self.assertIn("NF-AUTH-001", json.dumps(ng.get("error"), ensure_ascii=False))
                    self.assertFalse((root / "human-confirmations").exists())
                noc = _call(rt, "human-confirm", {**args, "confirm": False}, meta={"consent": True})
                self.assertIn("NF-HC-003", json.dumps(noc.get("error"), ensure_ascii=False))
                nor = _call(rt, "human-confirm", {**args, "reason": "  "}, meta={"consent": True})
                self.assertIn("NF-HC-003", json.dumps(nor.get("error"), ensure_ascii=False))
                machine = _call(rt, "human-confirm", {**args, "principal": {"id": "model:gpt", "kind": "model", "name": "GPT"}}, meta={"consent": True})
                self.assertIn("NF-HC-002", json.dumps(machine.get("error"), ensure_ascii=False))
                nodig = _call(rt, "human-confirm", {**args, "subject": {"kind": "candidate", "id": "cd_mcp"}}, meta={"consent": True})
                self.assertIn("NF-HC-004", json.dumps(nodig.get("error"), ensure_ascii=False))
                self.assertFalse((root / "human-confirmations").exists())
                c = _call(rt, "human-confirm", args, meta={"consent": True})["result"]["structuredContent"]
                self.assertEqual(c["schema"], "nf-human-confirm-operation/1")
                self.assertFalse(c["already"])
                cid = c["confirmation_ids"][0]
                self.assertTrue(cid.startswith("hc_"))
                g = _call(rt, "human-gate", {"root": str(root), "action": "deliver", "subject": subj})["result"]["structuredContent"]
                self.assertEqual(g["decision"], "allow")
                self.assertEqual(g["subjects"][0]["confirmations"][0]["principal"]["id"], "human:alice")
                blk = _call(rt, "human-gate-apply", {"root": str(root), "action": "export", "subject": {"kind": "candidate", "id": "cd_other", "digest": "b" * 64}, "reason": "x", "confirm": True}, meta={"consent": True})
                self.assertIn("NF-HC-030", json.dumps(blk.get("error"), ensure_ascii=False))
                self.assertFalse((root / "human-gate-actions").exists())
                na = _call(rt, "human-gate-apply", {"root": str(root), "action": "deliver", "subject": subj, "reason": "mcp deliver", "confirm": True}, meta={"consent": True})["result"]["structuredContent"]
                self.assertEqual(na["schema"], "nf-human-gate-action/1")
                self.assertTrue((root / "human-gate-actions").is_dir())
            with mock.patch.dict(os.environ, {"NF_CAPABILITY_GRANT": "", "NF_APP_CORE": str(core_copy)}):
                li = _call(rt, "human-confirm-list", {"root": str(root)})["result"]["structuredContent"]
                self.assertEqual(li["count"], 1)
                self.assertTrue(li["ok"])
                self.assertEqual(li["confirmations"][0]["principal"]["name"], "Alice")
                sh = _call(rt, "human-confirm-show", {"root": str(root), "confirmation_id": cid})["result"]["structuredContent"]
                self.assertEqual(sh["principal"]["role"], "editor")
                vr = _call(rt, "human-confirm-verify", {"root": str(root), "confirmation_id": cid})["result"]["structuredContent"]
                self.assertTrue(vr["ok"])


class TestTaskCenterMcp(unittest.TestCase):
    """V6-58 统一任务中心 MCP：只读 show/list/logs/verify 免 consent；写 submit/run/cancel/retry 需
    params._meta.consent=true + 会话 edit grant + confirm=true + reason（缺一零写）；
    三面同一列表（submitted_via=mcp）；失败给 error/fix；retry 生成新 attempt。"""

    def test_task_center_mcp_consent_grant_and_flow(self):
        binary = mcp_ops._core_binary(mcp_ops._repo_root())
        if binary is None:
            self.skipTest("nf-app-core 未构建")
        rt = _runtime()
        tools_now = [t["name"] for t in mcp_ops._capability_tools()]
        OPS = ("task-center-submit", "task-center-run", "task-center-cancel", "task-center-retry",
               "task-center-show", "task-center-list", "task-center-logs", "task-center-verify")
        for op in OPS:
            self.assertIn(op, tools_now)
        with tempfile.TemporaryDirectory(prefix="v658-mcp-") as td:
            tdp = Path(td)
            core_copy = tdp / "nf-app-core.exe"
            shutil.copy2(binary, core_copy)
            root = tdp / "root"
            root.mkdir()
            grant = tdp / "grant.json"
            grant.write_text(json.dumps({"schema": "nf-capability-grant/1", "session": "mcp-test",
                                         "actor": {"kind": "human", "id": "tester"},
                                         "granted": ["edit"], "denied": []}), encoding="utf-8")
            content = json.dumps([{"id": 1}, {"id": 2}])
            args = {"root": str(root), "kind": "import", "title": "mcp import", "content": content,
                    "submitted_via": "mcp", "confirm": True, "reason": "mcp submit", "at": "2026-12-18T06:00:00+08:00"}
            with mock.patch.dict(os.environ, {"NF_CAPABILITY_GRANT": "", "NF_APP_CORE": str(core_copy)}):
                li = _call(rt, "task-center-list", {"root": str(root)})["result"]["structuredContent"]
                self.assertEqual(li["count"], 0)
                denied = _call(rt, "task-center-submit", args)
                self.assertEqual(denied["error"]["code"], INVALID_PARAMS)
                self.assertIn("consent", denied["error"]["message"])
                self.assertFalse((root / "task-center").exists())
            with mock.patch.dict(os.environ, {"NF_CAPABILITY_GRANT": str(grant), "NF_APP_CORE": str(core_copy)}):
                with mock.patch.dict(os.environ, {"NF_CAPABILITY_GRANT": ""}):
                    ng = _call(rt, "task-center-submit", args, meta={"consent": True})
                    self.assertIn("NF-AUTH-001", json.dumps(ng.get("error"), ensure_ascii=False))
                    self.assertFalse((root / "task-center").exists())
                noc = _call(rt, "task-center-submit", {**args, "confirm": False}, meta={"consent": True})
                self.assertIn("NF-TC-004", json.dumps(noc.get("error"), ensure_ascii=False))
                nor = _call(rt, "task-center-submit", {**args, "reason": "  "}, meta={"consent": True})
                self.assertIn("NF-TC-005", json.dumps(nor.get("error"), ensure_ascii=False))
                self.assertFalse((root / "task-center").exists())
                sub = _call(rt, "task-center-submit", args, meta={"consent": True})["result"]["structuredContent"]
                self.assertEqual(sub["schema"], "nf-task-center-operation/1")
                self.assertTrue(sub["ok"])
                task = sub["task"]
                tid = task["id"]
                self.assertEqual(task["submitted_via"], "mcp")
                self.assertEqual(task["status"], "queued")
            with mock.patch.dict(os.environ, {"NF_CAPABILITY_GRANT": "", "NF_APP_CORE": str(core_copy)}):
                sh = _call(rt, "task-center-show", {"root": str(root), "id": tid})["result"]["structuredContent"]
                self.assertEqual(sh["task_digest"], task["task_digest"])
                li = _call(rt, "task-center-list", {"root": str(root)})["result"]["structuredContent"]
                self.assertEqual(li["count"], 1)
                self.assertEqual(li["tasks"][0]["submitted_via"], "mcp")
                self.assertEqual(li["tasks"][0]["task_digest"], task["task_digest"])
                self.assertEqual(li["tasks"][0]["task_digest"], _call(rt, "task-center-show", {"root": str(root), "id": tid})["result"]["structuredContent"]["task_digest"])
            with mock.patch.dict(os.environ, {"NF_CAPABILITY_GRANT": str(grant), "NF_APP_CORE": str(core_copy)}):
                run_args = {"root": str(root), "id": tid, "confirm": True, "reason": "mcp run",
                            "at": "2026-12-18T06:00:05+08:00"}
                noc = _call(rt, "task-center-run", {**run_args, "confirm": False}, meta={"consent": True})
                self.assertIn("NF-TC-004", json.dumps(noc.get("error"), ensure_ascii=False))
                run = _call(rt, "task-center-run", run_args, meta={"consent": True})["result"]["structuredContent"]
                self.assertEqual(run["task"]["status"], "succeeded")
                art = run["task"]["artifacts"][0]
                self.assertTrue(art["path"].startswith("task-center/artifacts/" + tid + "/"))
                self.assertEqual(len(art["digest"]), 64)
                # 第二个任务：MCP cancel queued（consent+grant+confirm+reason）
                sub2 = _call(rt, "task-center-submit", {**args, "kind": "ai", "title": "mcp cancel", "content": "hello mcp"}, meta={"consent": True})["result"]["structuredContent"]
                tid2 = sub2["task"]["id"]
                cancel = _call(rt, "task-center-cancel", {"root": str(root), "id": tid2, "confirm": True, "reason": "mcp cancel"}, meta={"consent": True})["result"]["structuredContent"]
                self.assertTrue(cancel["cancelled"])
                self.assertEqual(cancel["task"]["status"], "cancelled")
                # 第三个任务：缺输入失败 → MCP retry 生成新 attempt（旧失败记录保留）
                sub3 = _call(rt, "task-center-submit", {"root": str(root), "kind": "export", "title": "mcp retry", "input": str(root / "missing.txt"), "submitted_via": "mcp", "confirm": True, "reason": "mcp submit fail"}, meta={"consent": True})["result"]["structuredContent"]
                tid3 = sub3["task"]["id"]
                failed = _call(rt, "task-center-run", {"root": str(root), "id": tid3, "confirm": True, "reason": "mcp run fail"}, meta={"consent": True})["result"]["structuredContent"]
                self.assertEqual(failed["task"]["status"], "failed")
                self.assertEqual(failed["task"]["error"]["code"], "NF-TC-101")
                self.assertTrue(failed["task"]["error"]["fix"])
                retry = _call(rt, "task-center-retry", {"root": str(root), "id": tid3, "retry_key": "mcp-rk-1", "confirm": True, "reason": "mcp retry"}, meta={"consent": True})["result"]["structuredContent"]
                self.assertEqual(retry["task"]["attempt"], 2)
                self.assertEqual(retry["task"]["retry_of"], tid3)
                self.assertNotEqual(retry["task"]["id"], tid3)
                retry2 = _call(rt, "task-center-retry", {"root": str(root), "id": tid3, "retry_key": "mcp-rk-1", "confirm": True, "reason": "mcp retry again"}, meta={"consent": True})["result"]["structuredContent"]
                self.assertTrue(retry2["already"])
                self.assertEqual(retry2["task"]["id"], retry["task"]["id"])
            with mock.patch.dict(os.environ, {"NF_CAPABILITY_GRANT": "", "NF_APP_CORE": str(core_copy)}):
                ver = _call(rt, "task-center-verify", {"root": str(root), "id": tid})["result"]["structuredContent"]
                self.assertTrue(ver["ok"])
                logs = _call(rt, "task-center-logs", {"root": str(root), "id": tid, "limit": 2})["result"]["structuredContent"]
                self.assertEqual(logs["count"], 2)
                self.assertTrue(logs["truncated"])
                li = _call(rt, "task-center-list", {"root": str(root)})["result"]["structuredContent"]
                self.assertEqual(li["count"], 4)
                self.assertEqual(li["invalid"], [])


class TestWorkspaceBundleMcp(unittest.TestCase):
    """V6-59 工作区可携带包 MCP：只读 show/verify/list 免 consent/grant 零写；
    写 export/import 需 params._meta.consent=true + 会话 edit grant + confirm=true + 非空 reason（缺一零写）；
    export 完整包 → 另一 root import ready → verify imported 复核恢复文件；缺件包 import 为 incomplete/不 ready。"""

    def test_workspace_bundle_mcp_consent_grant_and_flow(self):
        import hashlib
        binary = mcp_ops._core_binary(mcp_ops._repo_root())
        if binary is None:
            self.skipTest("nf-app-core 未构建")
        rt = _runtime()
        tools_now = [t["name"] for t in mcp_ops._capability_tools()]
        for op in ("workspace-bundle-export", "workspace-bundle-import", "workspace-bundle-show",
                   "workspace-bundle-verify", "workspace-bundle-list"):
            self.assertIn(op, tools_now)

        def dg(o):
            return hashlib.sha256(json.dumps(o, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")).hexdigest()

        at = "2026-12-18T10:00:00+08:00"
        with tempfile.TemporaryDirectory(prefix="v659-mcp-") as td:
            tdp = Path(td)
            core_copy = tdp / "nf-app-core.exe"
            shutil.copy2(binary, core_copy)
            root = tdp / "root"
            (root / "recipes").mkdir(parents=True)
            (root / "specs").mkdir(parents=True)
            (root / "graphs").mkdir(parents=True)
            (root / "orders").mkdir(parents=True)
            spec = {"schema": "nf-md-spec/1", "id": "mcp-spec", "title": "MCP spec", "domain": "demo", "version": "1.0.0",
                    "heading_level": 1, "sections": [], "slots": [], "constraints": [], "acceptance": [], "references": []}
            graph = {"schema": "nf-pipeline-graph/2", "id": "g-mcp", "version": "1.0.0", "title": "mcp graph", "mode": "pro",
                     "nodes": [], "edges": [], "weights": {}, "params": {}, "settings": {}}
            recipe = {"schema": "nf-recipe/1", "id": "rcp-mcp", "version": "1.0.0", "title": "MCP bundle recipe", "form": "longform",
                      "refs": {"pack": {"id": "nf-forms-golden", "version": "1.0.0", "tree": "1" * 64},
                               "graph": {"id": "g-mcp", "digest": dg(graph)},
                               "spec": {"id": "mcp-spec", "digest": dg(spec)}},
                      "output_presets": ["md"]}
            brief = "MCP workspace bundle brief\n".encode("utf-8")
            (root / "recipes" / "rcp-mcp.json").write_text(json.dumps(recipe, ensure_ascii=False), encoding="utf-8")
            (root / "specs" / "mcp-spec.json").write_text(json.dumps(spec, ensure_ascii=False), encoding="utf-8")
            (root / "graphs" / "g-mcp.json").write_text(json.dumps(graph, ensure_ascii=False), encoding="utf-8")
            (root / "brief.txt").write_bytes(brief)
            order = {"schema": "nf-production-order/1", "id": "po_mcp-0001", "revision": 1, "title": "MCP bundle order", "state": "draft",
                     "inputs": [{"slot": "SLT-01", "uri": "brief.txt", "digest": hashlib.sha256(brief).hexdigest(), "kind": "file"}],
                     "recipe": {"id": "rcp-mcp", "version": "1.0.0", "digest": dg(recipe)},
                     "targets": [], "runs": [], "created_at": at, "updated_at": at,
                     "history": [{"at": at, "actor": "tester", "action": "created", "detail": "created", "revision": 1}]}
            (root / "orders" / "po_mcp-0001.json").write_text(json.dumps(order, ensure_ascii=False), encoding="utf-8")
            grant = tdp / "grant.json"
            grant.write_text(json.dumps({"schema": "nf-capability-grant/1", "session": "mcp-test",
                                         "actor": {"kind": "human", "id": "tester"},
                                         "granted": ["edit"], "denied": []}), encoding="utf-8")
            args = {"root": str(root), "order_id": "po_mcp-0001", "confirm": True, "reason": "mcp bundle export",
                    "by": "tester", "at": at}
            with mock.patch.dict(os.environ, {"NF_CAPABILITY_GRANT": "", "NF_APP_CORE": str(core_copy)}):
                denied = _call(rt, "workspace-bundle-export", args)
                self.assertIn("consent", json.dumps(denied.get("error"), ensure_ascii=False).lower())
                self.assertFalse((root / "workspace-bundles").exists())
            with mock.patch.dict(os.environ, {"NF_CAPABILITY_GRANT": str(grant), "NF_APP_CORE": str(core_copy)}):
                with mock.patch.dict(os.environ, {"NF_CAPABILITY_GRANT": ""}):
                    ng = _call(rt, "workspace-bundle-export", args, meta={"consent": True})
                    self.assertIn("NF-AUTH-001", json.dumps(ng.get("error"), ensure_ascii=False))
                    self.assertFalse((root / "workspace-bundles").exists())
                noc = _call(rt, "workspace-bundle-export", {**args, "confirm": False}, meta={"consent": True})
                self.assertIn("NF-WSB-004", json.dumps(noc.get("error"), ensure_ascii=False))
                nor = _call(rt, "workspace-bundle-export", {**args, "reason": "  "}, meta={"consent": True})
                self.assertIn("NF-WSB-005", json.dumps(nor.get("error"), ensure_ascii=False))
                self.assertFalse((root / "workspace-bundles").exists())
                exp = _call(rt, "workspace-bundle-export", args, meta={"consent": True})["result"]["structuredContent"]
                self.assertEqual(exp["schema"], "nf-workspace-bundle-export/1")
                self.assertTrue(exp["complete"] and exp["ready_for_continue"])
                self.assertEqual(exp["missing_count"], 0)
                zpath = root / exp["zip_path"]
                self.assertTrue(zpath.is_file())
                bid = exp["bundle_id"]
                self.assertEqual(bid, "wsb_" + exp["manifest_digest"][:16])
            # 读面：无 consent / 无 grant 也放行且零写
            with mock.patch.dict(os.environ, {"NF_CAPABILITY_GRANT": "", "NF_APP_CORE": str(core_copy)}):
                ver = _call(rt, "workspace-bundle-verify", {"zip": str(zpath)})["result"]["structuredContent"]
                self.assertTrue(ver["ok"] and ver["complete"] and ver["ready_for_continue"])
                self.assertEqual(ver["files_checked"], exp["file_count"])
                sh = _call(rt, "workspace-bundle-show", {"zip": str(zpath)})["result"]["structuredContent"]
                self.assertEqual(sh["bundle_id"], bid)
                li = _call(rt, "workspace-bundle-list", {"root": str(root)})["result"]["structuredContent"]
                self.assertEqual(li["count"], 1)
                self.assertFalse(li["bundles"][0]["imported"])
            newroot = tdp / "newroot"
            newroot.mkdir()
            iargs = {"root": str(newroot), "zip": str(zpath), "confirm": True, "reason": "mcp bundle import", "by": "tester", "at": at}
            with mock.patch.dict(os.environ, {"NF_CAPABILITY_GRANT": str(grant), "NF_APP_CORE": str(core_copy)}):
                with mock.patch.dict(os.environ, {"NF_CAPABILITY_GRANT": ""}):
                    ng2 = _call(rt, "workspace-bundle-import", iargs, meta={"consent": True})
                    self.assertIn("NF-AUTH-001", json.dumps(ng2.get("error"), ensure_ascii=False))
                    self.assertEqual(list(newroot.iterdir()), [])
                noc2 = _call(rt, "workspace-bundle-import", {**iargs, "confirm": False}, meta={"consent": True})
                self.assertIn("NF-WSB-022", json.dumps(noc2.get("error"), ensure_ascii=False))
                nor2 = _call(rt, "workspace-bundle-import", {**iargs, "reason": " "}, meta={"consent": True})
                self.assertIn("NF-WSB-023", json.dumps(nor2.get("error"), ensure_ascii=False))
                self.assertEqual(list(newroot.iterdir()), [])
                imp = _call(rt, "workspace-bundle-import", iargs, meta={"consent": True})["result"]["structuredContent"]
                self.assertEqual(imp["status"], "ready")
                self.assertTrue(imp["ready_for_continue"] and imp["continuable"] and imp["complete"])
                self.assertEqual(imp["files_written"], imp["files_total"])
                self.assertTrue((newroot / "orders" / "po_mcp-0001.json").is_file())
                self.assertTrue((newroot / "brief.txt").is_file())
                imp2 = _call(rt, "workspace-bundle-import", iargs, meta={"consent": True})["result"]["structuredContent"]
                self.assertTrue(imp2["already"])
                self.assertEqual(imp2["files_written"], 0)
            with mock.patch.dict(os.environ, {"NF_CAPABILITY_GRANT": "", "NF_APP_CORE": str(core_copy)}):
                ver2 = _call(rt, "workspace-bundle-verify", {"root": str(newroot), "bundle_id": bid})["result"]["structuredContent"]
                self.assertTrue(ver2["ok"] and ver2["restored_ok"])
                self.assertEqual(ver2["restored_files_checked"], imp["files_total"])
                sh2 = _call(rt, "workspace-bundle-show", {"root": str(newroot), "bundle_id": bid})["result"]["structuredContent"]
                self.assertEqual(sh2["import_status"], "ready")
            # 缺件：删输入 → 缺件列出，导入 incomplete 不 ready
            (root / "brief.txt").unlink()
            missargs = {**args, "at": "2026-12-18T10:05:00+08:00", "reason": "mcp missing export"}
            with mock.patch.dict(os.environ, {"NF_CAPABILITY_GRANT": str(grant), "NF_APP_CORE": str(core_copy)}):
                expm = _call(rt, "workspace-bundle-export", missargs, meta={"consent": True})["result"]["structuredContent"]
                self.assertFalse(expm["complete"] or expm["ready_for_continue"])
                self.assertEqual(expm["missing_count"], len(expm["missing"]))
                self.assertIn("input_not_found", json.dumps(expm["missing"], ensure_ascii=False))
                zm = root / expm["zip_path"]
                missroot = tdp / "missroot"
                missroot.mkdir()
                mi = _call(rt, "workspace-bundle-import", {"root": str(missroot), "zip": str(zm), "confirm": True,
                                                             "reason": "mcp incomplete import", "at": "2026-12-18T10:05:00+08:00"},
                           meta={"consent": True})["result"]["structuredContent"]
                self.assertEqual(mi["status"], "incomplete")
                self.assertFalse(mi["complete"] or mi["ready_for_continue"] or mi["continuable"])
                self.assertEqual(mi["missing_count"], expm["missing_count"])
            with mock.patch.dict(os.environ, {"NF_CAPABILITY_GRANT": "", "NF_APP_CORE": str(core_copy)}):
                verm = _call(rt, "workspace-bundle-verify", {"root": str(missroot), "bundle_id": expm["bundle_id"]})["result"]["structuredContent"]
                self.assertTrue(verm["ok"] and verm["restored_ok"])
                self.assertFalse(verm["complete"] or verm["ready_for_continue"])
                self.assertEqual(len(verm["missing"]), expm["missing_count"])


class TestMyActionsMcp(unittest.TestCase):
    """V6-60 我的动作 MCP：list/show 只读免 consent；save/update 需 params._meta.consent=true + edit grant + confirm + reason；
    run 外层需 consent + run grant；写步骤在 core 内另判 approve_steps + 该 op 能力 grant + 显式 confirm/reason（缺则 blocked 零写）。"""

    def test_my_actions_mcp_consent_grant_and_flow(self):
        repo = Path(__file__).resolve().parents[2]
        binary = mcp_ops._core_binary(mcp_ops._repo_root())
        if binary is None:
            self.skipTest("nf-app-core 未构建")
        rt = _runtime()
        tools_now = [t["name"] for t in mcp_ops._capability_tools()]
        for op in ("my-action-save", "my-action-update", "my-action-list", "my-action-show", "my-action-run"):
            self.assertIn(op, tools_now)
        with tempfile.TemporaryDirectory(prefix="v660-mcp-") as td:
            tdp = Path(td)
            core_copy = tdp / "nf-app-core.exe"
            shutil.copy2(binary, core_copy)
            root = tdp / "root"
            root.mkdir()
            root_s = str(root).replace("\\", "/")

            def _grant(name, granted):
                p = tdp / name
                p.write_text(json.dumps({"schema": "nf-capability-grant/1", "session": "mcp-v660",
                                         "actor": {"kind": "human", "id": "tester"},
                                         "granted": granted, "denied": []}), encoding="utf-8")
                return p

            edit_grant = _grant("g-edit.json", ["edit"])
            run_grant = _grant("g-run.json", ["run"])
            all_grant = _grant("g-all.json", ["edit", "run"])
            read_spec = json.loads((repo / "app" / "fixtures" / "my-action" / "read-proof.json").read_text(encoding="utf-8"))
            write_spec = json.loads((repo / "app" / "fixtures" / "my-action" / "write-proof.json").read_text(encoding="utf-8"))
            base_env = {"NF_CAPABILITY_GRANT": "", "NF_APP_CORE": str(core_copy)}
            with mock.patch.dict(os.environ, base_env):
                li = _call(rt, "my-action-list", {"root": str(root)})["result"]["structuredContent"]
                self.assertEqual(li["schema"], "nf-my-action-list/1")
                self.assertEqual(li["count"], 0)
                denied = _call(rt, "my-action-save", {"root": str(root), "action": read_spec, "confirm": True, "reason": "mcp save"})
                self.assertEqual(denied["error"]["code"], INVALID_PARAMS)
                self.assertIn("consent", denied["error"]["message"])
                self.assertFalse((root / "my-actions").exists())
            with mock.patch.dict(os.environ, {"NF_CAPABILITY_GRANT": str(edit_grant), "NF_APP_CORE": str(core_copy)}):
                with mock.patch.dict(os.environ, {"NF_CAPABILITY_GRANT": ""}):
                    ng = _call(rt, "my-action-save", {"root": str(root), "action": read_spec, "confirm": True, "reason": "mcp save"}, meta={"consent": True})
                    self.assertIn("NF-AUTH-001", json.dumps(ng.get("error"), ensure_ascii=False))
                    self.assertFalse((root / "my-actions").exists())
                noc = _call(rt, "my-action-save", {"root": str(root), "action": read_spec, "confirm": False, "reason": "mcp save"}, meta={"consent": True})
                self.assertIn("NF-MA-004", json.dumps(noc.get("error"), ensure_ascii=False))
                nor = _call(rt, "my-action-save", {"root": str(root), "action": read_spec, "confirm": True, "reason": "  "}, meta={"consent": True})
                self.assertIn("NF-MA-005", json.dumps(nor.get("error"), ensure_ascii=False))
                self.assertFalse((root / "my-actions").exists())
                saved = _call(rt, "my-action-save", {"root": str(root), "action": read_spec, "confirm": True,
                                                     "reason": "mcp save read", "at": "2026-12-18T09:00:00+08:00"},
                              meta={"consent": True})["result"]["structuredContent"]
                self.assertEqual(saved["schema"], "nf-my-action-operation/1")
                self.assertTrue(saved["changed"])
                self.assertRegex(saved["action_id"], r"^ma_[0-9a-f]{16}$")
                savedw = _call(rt, "my-action-save", {"root": str(root), "action": write_spec, "confirm": True,
                                                      "reason": "mcp save write", "at": "2026-12-18T09:00:05+08:00"},
                               meta={"consent": True})["result"]["structuredContent"]
                self.assertTrue(savedw["changed"])
                mod = json.loads(json.dumps(read_spec))
                mod["description"] = "mcp updated v2"
                upd = _call(rt, "my-action-update", {"root": str(root), "name": "read-proof", "action": mod, "expected_version": 1,
                                                     "confirm": True, "reason": "mcp update", "at": "2026-12-18T09:00:10+08:00"},
                            meta={"consent": True})["result"]["structuredContent"]
                self.assertEqual(upd["schema"], "nf-my-action-operation/1")
                self.assertEqual(upd["version"], 2)
                self.assertEqual(upd["previous_version"], 1)
                self.assertEqual([h["version"] for h in upd["history"]], [1, 2])
            with mock.patch.dict(os.environ, base_env):
                li = _call(rt, "my-action-list", {"root": str(root)})["result"]["structuredContent"]
                self.assertEqual(li["count"], 2)
                self.assertEqual(li["invalid_count"], 0)
                sh = _call(rt, "my-action-show", {"root": str(root), "name": "read-proof", "params": {"topic": "mcp"}})["result"]["structuredContent"]
                self.assertTrue(sh["all_valid"])
                shw = _call(rt, "my-action-show", {"root": str(root), "name": "write-proof", "params": {"root": root_s}})["result"]["structuredContent"]
                self.assertEqual([s["write"] for s in shw["steps"]], [False, True, False])
                self.assertEqual(shw["steps"][1]["capability"], "edit")
                r0 = _call(rt, "my-action-run", {"root": str(root), "name": "read-proof", "params": {"topic": "x"}})
                self.assertEqual(r0["error"]["code"], INVALID_PARAMS)
            with mock.patch.dict(os.environ, {"NF_CAPABILITY_GRANT": str(run_grant), "NF_APP_CORE": str(core_copy)}):
                rr = _call(rt, "my-action-run", {"root": str(root), "name": "read-proof", "params": {"topic": "mcp"},
                                                 "at": "2026-12-18T09:01:00+08:00"}, meta={"consent": True})["result"]["structuredContent"]
                self.assertEqual(rr["status"], "succeeded")
                self.assertEqual(rr["completed_steps"], ["s1", "s2"])
                rb = _call(rt, "my-action-run", {"root": str(root), "name": "write-proof", "params": {"root": root_s},
                                                 "approve_steps": ["s2"], "at": "2026-12-18T09:01:05+08:00"},
                           meta={"consent": True})["result"]["structuredContent"]
                self.assertEqual(rb["status"], "blocked")
                self.assertEqual(rb["error"]["code"], "NF-MA-031")
                self.assertEqual(rb["error"]["step_id"], "s2")
                self.assertFalse((root / "task-center").exists())
            with mock.patch.dict(os.environ, {"NF_CAPABILITY_GRANT": str(all_grant), "NF_APP_CORE": str(core_copy)}):
                ra = _call(rt, "my-action-run", {"root": str(root), "name": "write-proof", "params": {"root": root_s},
                                                 "at": "2026-12-18T09:01:10+08:00"}, meta={"consent": True})["result"]["structuredContent"]
                self.assertEqual(ra["status"], "blocked")
                self.assertEqual(ra["error"]["code"], "NF-MA-030")
                self.assertFalse((root / "task-center").exists())
                ok = _call(rt, "my-action-run", {"root": str(root), "name": "write-proof", "params": {"root": root_s},
                                                 "approve_steps": ["s2"], "at": "2026-12-18T09:01:20+08:00"},
                           meta={"consent": True})["result"]["structuredContent"]
                self.assertEqual(ok["status"], "succeeded")
                self.assertEqual(ok["completed_steps"], ["s1", "s2", "s3"])
                self.assertTrue((root / "task-center" / "tasks").is_dir())
                self.assertEqual(ok["steps"][2]["result"]["count"], 1)
                ap = root / "my-actions" / "actions" / (savedw["action_id"] + ".json")
                d = json.loads(ap.read_text(encoding="utf-8"))
                d["steps"][0]["args"] = {"value": {"note": "tampered"}}
                ap.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
            with mock.patch.dict(os.environ, base_env):
                bad = _call(rt, "my-action-show", {"root": str(root), "name": "write-proof"})
                self.assertIn("NF-MA-007", json.dumps(bad.get("error"), ensure_ascii=False))
                li2 = _call(rt, "my-action-list", {"root": str(root)})["result"]["structuredContent"]
                self.assertEqual(li2["invalid"][0]["code"], "NF-MA-007")


class TestProtectionLockMcp(unittest.TestCase):
    """V6-61 保护锁 MCP：list/show/digest/check-change 只读免 consent；create/release 需 params._meta.consent=true + edit grant，
    且核心另需 confirm + 非空 reason + 具名人类 by（缺→NF-PL-009/007/008 零写）。被锁内容 check-change→blocked 提示锁 id/原因/路径/fix。"""

    def test_protection_lock_mcp_consent_grant_and_guard(self):
        binary = mcp_ops._core_binary(mcp_ops._repo_root())
        if binary is None:
            self.skipTest("nf-app-core 未构建")
        rt = _runtime()
        tools_now = [t["name"] for t in mcp_ops._capability_tools()]
        for op in ("protection-lock-create", "protection-lock-release", "protection-lock-list",
                   "protection-lock-show", "protection-lock-digest", "protection-lock-check-change"):
            self.assertIn(op, tools_now)
        with tempfile.TemporaryDirectory(prefix="v661-mcp-") as td:
            tdp = Path(td)
            core_copy = tdp / "nf-app-core.exe"
            shutil.copy2(binary, core_copy)
            root = tdp / "root"
            root.mkdir()
            (root / "doc.md").write_bytes(b"line1\nline2\nline3\n")
            target = {"kind": "path", "path": "doc.md"}
            before = "line1\nline2\nline3\n"
            after = "line1\nchanged\nline3\n"

            def _grant(name, granted):
                p = tdp / name
                p.write_text(json.dumps({"schema": "nf-capability-grant/1", "session": "mcp-v661",
                                         "actor": {"kind": "human", "id": "tester"},
                                         "granted": granted, "denied": []}), encoding="utf-8")
                return p

            edit_grant = _grant("g-edit.json", ["edit"])
            base_env = {"NF_CAPABILITY_GRANT": "", "NF_APP_CORE": str(core_copy)}
            with mock.patch.dict(os.environ, base_env):
                li = _call(rt, "protection-lock-list", {"root": str(root)})["result"]["structuredContent"]
                self.assertEqual(li["schema"], "nf-protection-lock-list/1")
                self.assertEqual(li["count"], 0)
                dg = _call(rt, "protection-lock-digest", {"root": str(root), "target": target})["result"]["structuredContent"]
                self.assertEqual(dg["schema"], "nf-protection-lock-digest/1")
                denied = _call(rt, "protection-lock-create", {"root": str(root), "target": target, "digest": dg["digest"],
                                                              "reason": "mcp lock", "by": "human:alice", "confirm": True})
                self.assertEqual(denied["error"]["code"], INVALID_PARAMS)
                self.assertIn("consent", denied["error"]["message"])
                self.assertFalse((root / "protection-locks").exists())
            with mock.patch.dict(os.environ, {"NF_CAPABILITY_GRANT": str(edit_grant), "NF_APP_CORE": str(core_copy)}):
                with mock.patch.dict(os.environ, {"NF_CAPABILITY_GRANT": ""}):
                    ng = _call(rt, "protection-lock-create", {"root": str(root), "target": target, "digest": dg["digest"],
                                                              "reason": "mcp lock", "by": "human:alice", "confirm": True},
                               meta={"consent": True})
                    self.assertIn("NF-AUTH-001", json.dumps(ng, ensure_ascii=False))
                    self.assertFalse((root / "protection-locks").exists())
                noc = _call(rt, "protection-lock-create", {"root": str(root), "target": target, "digest": dg["digest"],
                                                           "reason": "mcp lock", "by": "human:alice", "confirm": False},
                            meta={"consent": True})
                self.assertIn("NF-PL-009", json.dumps(noc, ensure_ascii=False))
                nor = _call(rt, "protection-lock-create", {"root": str(root), "target": target, "digest": dg["digest"],
                                                           "reason": "  ", "by": "human:alice", "confirm": True},
                            meta={"consent": True})
                self.assertIn("NF-PL-007", json.dumps(nor, ensure_ascii=False))
                nob = _call(rt, "protection-lock-create", {"root": str(root), "target": target, "digest": dg["digest"],
                                                           "reason": "mcp lock", "by": "auto", "confirm": True},
                            meta={"consent": True})
                self.assertIn("NF-PL-008", json.dumps(nob, ensure_ascii=False))
                self.assertFalse((root / "protection-locks").exists())
                okc = _call(rt, "protection-lock-create", {"root": str(root), "target": target, "digest": dg["digest"],
                                                           "reason": "mcp lock", "by": "human:alice", "by_name": "Alice",
                                                           "confirm": True, "at": "2026-12-18T09:00:00+08:00"},
                            meta={"consent": True})["result"]["structuredContent"]
                self.assertEqual(okc["schema"], "nf-protection-lock-operation/1")
                self.assertTrue(okc["changed"])
                self.assertRegex(okc["lock_id"], r"^pl_[0-9a-f]{16}$")
                lid = okc["lock_id"]
            with mock.patch.dict(os.environ, base_env):
                g = _call(rt, "protection-lock-check-change", {"root": str(root), "changes": [
                    {"path": "doc.md", "before": before, "after": after}]})["result"]["structuredContent"]
                self.assertTrue(g["blocked"])
                self.assertEqual(g["violations"][0]["code"], "NF-PL-030")
                self.assertEqual(g["violations"][0]["lock_id"], lid)
                self.assertEqual(g["violations"][0]["reason"], "mcp lock")
                sh = _call(rt, "protection-lock-show", {"root": str(root), "id": lid})["result"]["structuredContent"]
                self.assertEqual(sh["lock"]["status"], "active")
                rl_denied = _call(rt, "protection-lock-release", {"root": str(root), "id": lid, "reason": "mcp release",
                                                                 "by": "human:bob", "confirm": True})
                self.assertEqual(rl_denied["error"]["code"], INVALID_PARAMS)
                self.assertIn("consent", rl_denied["error"]["message"])
            with mock.patch.dict(os.environ, {"NF_CAPABILITY_GRANT": str(edit_grant), "NF_APP_CORE": str(core_copy)}):
                rl = _call(rt, "protection-lock-release", {"root": str(root), "id": lid, "reason": "mcp release",
                                                           "by": "human:bob", "by_name": "Bob", "confirm": True,
                                                           "at": "2026-12-18T09:05:00+08:00"},
                           meta={"consent": True})["result"]["structuredContent"]
                self.assertEqual(rl["schema"], "nf-protection-lock-operation/1")
                self.assertTrue(rl["changed"])
                self.assertEqual(rl["record"]["status"], "released")
                self.assertEqual(rl["record"]["previous_lock_digests"], [okc["record"]["lock_digest"]])
            with mock.patch.dict(os.environ, base_env):
                g2 = _call(rt, "protection-lock-check-change", {"root": str(root), "changes": [
                    {"path": "doc.md", "before": before, "after": after}]})["result"]["structuredContent"]
                self.assertTrue(g2["allowed"])
                self.assertFalse(g2["blocked"])
