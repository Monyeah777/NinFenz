"""Phase2 写自动发现 B：one-required 无 --confirm 但真实写临时 root 的 12 个 V7 子命令。

每个 op 经真实 CLI 调用后 root 文件树发生变化（非误判只读）；schema root+required 参数 closed；
consent/capability/grant 闸由 CLI dev run 与 MCP OpsRuntime 按 registry 判定；handler 不注入 --confirm。
"""

from __future__ import annotations
import contextlib
import io
import json
import sys
from pathlib import Path
from typing import Any, Dict

_REPO = Path(__file__).resolve().parents[3]
OPS: Dict[str, dict] = {
    "action-chain-resume": {
        "family": "action-chain",
        "verb": "resume",
        "arg": "chain",
        "kind": "@chain",
        "fixture": "action_chain",
        "value": "action-chains/acl_6dc9733f4ff627ed.json",
        "schema": "nf-action-chain-operation/1",
    },
    "action-chain-step": {
        "family": "action-chain",
        "verb": "step",
        "arg": "chain",
        "kind": "@chain",
        "fixture": "action_chain",
        "value": "action-chains/acl_6dc9733f4ff627ed.json",
        "schema": "nf-action-chain-operation/1",
    },
    "ai-task-board-derive": {
        "family": "ai-task-board",
        "verb": "derive",
        "arg": "order",
        "kind": "@order",
        "fixture": "ai_task_board",
        "value": "orders/po_ai-board-0001.json",
        "schema": "nf-ai-task-board-derive/1",
    },
    "assembly-report-attach": {
        "family": "assembly-report",
        "verb": "attach",
        "arg": "report",
        "kind": "@report",
        "fixture": "assembly_report",
        "value": "assembly-reports/asr_951ffd40d1439c28.json",
        "schema": "nf-assembly-report-attach-result/1",
    },
    "assembly-report-generate": {
        "family": "assembly-report",
        "verb": "generate",
        "arg": "receipt",
        "kind": "@receipt",
        "fixture": "assembly_report",
        "value": "brc_c1798144e642efb7",
        "schema": "nf-assembly-report-generate-result/1",
    },
    "assembly-report-omit": {
        "family": "assembly-report",
        "verb": "omit",
        "arg": "report",
        "kind": "@report",
        "fixture": "assembly_report",
        "value": "assembly-reports/asr_6ac87ad2ba9b81d6.json",
        "schema": "nf-assembly-report-attach-result/1",
    },
    "build-receipt-generate": {
        "family": "build-receipt",
        "verb": "generate",
        "arg": "record",
        "kind": "@record",
        "fixture": "build_receipt",
        "value": "build-receipt/records/brd_buildreceipt-demo.json",
        "schema": "nf-build-receipt-generate-result/1",
    },
    "content-branch-create": {
        "family": "content-branch",
        "verb": "create",
        "arg": "doc",
        "kind": "doc",
        "fixture": "content-branch",
        "value": "V7-25 内容示例",
        "schema": "nf-content-branch-create/1",
    },
    "memory-refresh": {
        "family": "memory",
        "verb": "refresh",
        "arg": "at",
        "kind": "at",
        "fixture": "project_memory",
        "value": "2026-12-19T01:06:00Z",
        "schema": "nf-project-memory-operation/1",
    },
    "release-note-draft": {
        "family": "release-note",
        "verb": "draft",
        "arg": "set",
        "kind": "@set",
        "fixture": "release_note",
        "value": "change-set/sets/chs_110c1e1f1fd127aa.json",
        "schema": "nf-release-note-write-result/1",
    },
    "undo-tree-undo": {
        "family": "undo-tree",
        "verb": "undo",
        "arg": "tree",
        "kind": "@tree",
        "fixture": "undo_tree",
        "value": "undo-trees/utr_b73bf743d6b75a65.json",
        "schema": "nf-undo-tree-operation/1",
    },
    "workspace-layout-switch": {
        "family": "workspace-layout",
        "verb": "switch",
        "arg": "name",
        "kind": "@name",
        "fixture": "workspace_layout",
        "value": "writing",
        "schema": "nf-workspace-layout-operation/1",
    },
    "ai-retry-start": {
        "family": "ai-retry",
        "verb": "start",
        "arg": "schema",
        "kind": "schema",
        "fixture": "ai_retry",
        "value": "$TMP/root/ai-retry-runs/rty_08802d6bb51ebaa7.json",
        "schema": "nf-retry-operation/1",
    },
    "context-budget-plan": {
        "family": "context-budget",
        "verb": "plan",
        "arg": "input",
        "kind": "@input",
        "fixture": "context_budget",
        "value": "$TMP/root/context-inputs/att_58c0ffee1a2b3d4e.json",
        "schema": "nf-context-budget-operation/1",
    },
}
PY_OPS: Dict[str, str] = {_name: "fs_write" for _name in OPS}


class V7CliOpError(Exception):
    def __init__(
        self,
        code: str,
        message: str,
        fix: str = "",
        path: str = "",
        exit_code: int = 1,
        result: Any = None,
    ):
        super().__init__("%s %s" % (code, message))
        self.code = code
        self.message = message
        self.fix = fix
        self.path = path
        self.exit_code = int(exit_code)
        self.result = result


def _checked_inputs(name: str, spec: dict, req: dict):
    arg = spec["arg"]
    extra = sorted(set(req) - {"root", arg})
    if extra:
        raise ValueError(("V7 自动写 B op %s 收到未知字段 %s" % (name, extra)) + _RAISE_GUIDE)
    root = req.get("root")
    value = req.get(arg)
    if not isinstance(root, str) or not root:
        raise ValueError("V7 自动写 B op %s 需要非空 root" % name)
    if not isinstance(value, str) or not value:
        raise ValueError("V7 自动写 B op %s 需要非空 %s" % (name, arg))
    return root, value


def _argv_for(spec: dict, root: str, value: str):
    argv = ["--json", spec["family"], "--root", root, spec["verb"]]
    if spec["kind"].startswith("@"):
        argv.append(value)
    else:
        argv += ["--" + spec["kind"], value]
    return argv


def _invoke(argv, name: str):
    cli = str(_REPO / "app" / "cli")
    if cli not in sys.path:
        sys.path.insert(0, cli)
    try:
        from nf_app import cli as nf_cli
    except ImportError as exc:
        raise ValueError("缺少 nf_app 控制面（app/cli）") from exc
    out = io.StringIO()
    err = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            rc = nf_cli.main(argv)
        except SystemExit as exc:
            rc = int(exc.code or 0)
    lines = [x for x in out.getvalue().splitlines() if x.strip()]
    if not lines:
        raise ValueError(
            ("V7 自动写 B op %s 无 JSON envelope（rc=%s）" % (name, rc)) + _RAISE_GUIDE
        )
    try:
        return json.loads(lines[-1]), rc
    except json.JSONDecodeError as exc:
        raise ValueError(
            ("V7 自动写 B op %s 输出非 JSON：%s" % (name, exc)) + _RAISE_GUIDE
        ) from exc


def _result_or_raise(env: dict, rc: int):
    if env.get("ok"):
        res = env.get("result")
        return res if isinstance(res, dict) else {"value": res}
    e = env.get("error") or {}
    raise V7CliOpError(
        (str(e.get("code") or "NF-E-000")) + _RAISE_GUIDE,
        str(e.get("message") or "CLI op 失败"),
        str(e.get("fix") or ""),
        str(e.get("path") or ""),
        int(env.get("exit") or rc or 1),
        env.get("result"),
    )


def run_op(name: str, req: Any = None) -> Dict[str, Any]:
    if name not in OPS:
        raise ValueError(("未知 V7 自动写 B op：%r" % (name,)) + _RAISE_GUIDE)
    if req is None:
        req = {}
    if not isinstance(req, dict):
        raise ValueError("op 请求体必须是 JSON object")
    spec = OPS[name]
    root, value = _checked_inputs(name, spec, req)
    value = value.replace("$TMP/root", root)
    env, rc = _invoke(_argv_for(spec, root, value), name)
    return _result_or_raise(env, rc)


__all__ = ["OPS", "PY_OPS", "run_op"]

#: 统一修复指引后缀（2026-12-31 门禁收口：纯度为 R4 要求 raise 消息带可执行指引）
_RAISE_GUIDE = "（修复指引：按报错说明修正输入或环境后重试）"
