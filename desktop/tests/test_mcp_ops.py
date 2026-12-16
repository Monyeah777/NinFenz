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
        import os, tempfile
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
        import os, tempfile
        from unittest import mock
        with tempfile.TemporaryDirectory() as td:
            with mock.patch.dict(os.environ, {"NFSTUDIO_HOME": td}, clear=False):
                got = _call(_runtime(), "nf_order", {"action": "show", "order_id": "po_nope-0001"})
                self.assertEqual(got.get("error", {}).get("code"), INVALID_PARAMS)
                self.assertIn("NF-ORD-006", got["error"]["message"])

    def test_nf_order_dry_run_same_result_as_cli(self):
        import os, tempfile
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
        import os, tempfile, hashlib, subprocess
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
                rc, env1 = call("order", "new", "--root", td, "--id", "po_mcp-exp-0001", "--title", "解释",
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
        import os, tempfile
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
        import os, tempfile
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
        import os, tempfile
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

class TestAddressSurface(unittest.TestCase):
    """V6-07 nf_address_resolve：与 CLI address resolve 同一 resolver/同一 result。"""

    def test_nf_address_resolve_same_result_as_cli(self):
        import os, tempfile
        from types import SimpleNamespace
        from unittest import mock
        sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "app" / "cli"))
        from nf_app.commands import order_cmd, address_cmd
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
        sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "app" / "cli"))
        from nf_app.canonical import digest as dv
        from nf_app import core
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

