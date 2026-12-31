"""Phase2 自动化写批次：零参 + root-only 的 4 个 V7 写子命令（fixture/空 root 实跑成功且有写）。

只读/写边界：这 4 个均经真实 CLI 调用后临时 root 有新文件；不再作为只读 op。
handler 真调 nf_app.cli.main；consent/capability/ grant 闸不在本模块，由 CLI dev run 与
MCP OpsRuntime 用同一 registry/cap-check 判定（与 Phase2 4 个 pilot 同构）。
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
    "workspace-layout-reset-default": {
        "family": "workspace-layout",
        "verb": "reset-default",
        "schema": "nf-workspace-layout-operation/1",
    },
    "inline-help-enable": {
        "family": "inline-help",
        "verb": "enable",
        "schema": "nf-inline-help-toggle/1",
    },
    "inline-help-disable": {
        "family": "inline-help",
        "verb": "disable",
        "schema": "nf-inline-help-toggle/1",
    },
    "a11y-route-init": {
        "family": "a11y-route",
        "verb": "init",
        "schema": "nf-accessibility-route-init/1",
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
        raise ValueError(("未知 V7 自动写 op：%r" % (name,)) + _RAISE_GUIDE)
    if req is None:
        req = {}
    if not isinstance(req, dict):
        raise ValueError("op 请求体必须是 JSON object")
    if set(req) - {"root"}:
        raise ValueError(
            ("V7 自动写 op %s 当前仅开放 root（收到多余字段）" % (name,)) + _RAISE_GUIDE
        )
    root = req.get("root")
    if not isinstance(root, str) or not root:
        raise ValueError("V7 自动写 op %s 需要非空 root" % (name,))
    spec = OPS[name]
    cli = str(_REPO / "app" / "cli")
    if cli not in sys.path:
        sys.path.insert(0, cli)
    try:
        from nf_app import cli as nf_cli
    except ImportError as exc:
        raise ValueError("缺少 nf_app 控制面（app/cli）；请确认 app/cli/nf_app 在场后重试") from exc
    out = io.StringIO()
    err = io.StringIO()
    argv = ["--json", spec["family"], "--root", root, spec["verb"]]
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            rc = nf_cli.main(argv)
        except SystemExit as exc:
            rc = int(exc.code or 0)
    lines = [x for x in out.getvalue().splitlines() if x.strip()]
    if not lines:
        raise ValueError(
            (
                "V7 自动写 op %s 无 JSON envelope（rc=%s，stderr=%s）"
                % (name, rc, err.getvalue()[-300:])
            )
            + _RAISE_GUIDE
        )
    try:
        env = json.loads(lines[-1])
    except json.JSONDecodeError as exc:
        raise ValueError(("V7 自动写 op %s 输出非 JSON：%s" % (name, exc)) + _RAISE_GUIDE) from exc
    if env.get("ok"):
        result = env.get("result")
        return result if isinstance(result, dict) else {"value": result}
    e = env.get("error") or {}
    raise V7CliOpError(
        (str(e.get("code") or "NF-E-000")) + _RAISE_GUIDE,
        str(e.get("message") or "CLI op 失败"),
        str(e.get("fix") or ""),
        str(e.get("path") or ""),
        int(env.get("exit") or rc or 1),
        env.get("result"),
    )


__all__ = ["OPS", "PY_OPS", "run_op"]

#: 统一修复指引后缀（2026-12-31 门禁收口：纯度为 R4 要求 raise 消息带可执行指引）
_RAISE_GUIDE = "（修复指引：按报错说明修正输入或环境后重试）"
