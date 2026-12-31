"""Phase2 写批次 B：自动发现的两个真实写 op（saved-view-unpin、verify-only-manifest-generate）。

两者都要求 confirm；schema root(+target)+confirm typed closed；handler 只在请求 confirm=True 时
向真实 CLI 传 --confirm，不绕过引擎确认；consent/capability/grant 闸由 CLI dev run 与 MCP
OpsRuntime 用同一 registry/cap-check 在执行前判。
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
    "saved-view-unpin": {
        "family": "saved-view",
        "verb": "unpin",
        "arg": "target",
        "fixture": "saved-views",
        "value": "未签字需求",
        "schema": "nf-view-pin-result/1",
    },
    "verify-only-manifest-generate": {
        "family": "verify-only",
        "verb": "manifest-generate",
        "arg": None,
        "fixture": None,
        "value": None,
        "schema": "nf-verify-only-manifest/1",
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
    allowed = {"root", "confirm"} | ({arg} if arg else set())
    extra = sorted(set(req) - allowed)
    if extra:
        raise ValueError(("V7 写种子 op %s 收到未知字段 %s" % (name, extra)) + _RAISE_GUIDE)
    root = req.get("root")
    confirm = req.get("confirm")
    if not isinstance(root, str) or not root:
        raise ValueError("V7 写种子 op %s 需要非空 root" % name)
    if not isinstance(confirm, bool):
        raise ValueError("V7 写种子 op %s 需要 boolean confirm" % name)
    if not arg:
        return root, None, confirm
    target = req.get(arg)
    if not isinstance(target, str) or not target:
        raise ValueError("V7 写种子 op %s 需要非空 %s" % (name, arg))
    return root, target, confirm


def _argv_for(spec: dict, root: str, target: Any, confirm: bool):
    argv = ["--json", spec["family"], "--root", root, spec["verb"]]
    if spec["arg"]:
        argv.append(target)
    if confirm:
        argv.append("--confirm")
    return argv


def _invoke(argv, name: str):
    cli = str(_REPO / "app" / "cli")
    if cli not in sys.path:
        sys.path.insert(0, cli)
    try:
        from nf_app import cli as nf_cli
    except ImportError as exc:
        raise ValueError("缺少 nf_app 控制面（app/cli）；请确认 app/cli/nf_app 在场后重试") from exc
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
            (
                "V7 写种子 op %s 无 JSON envelope（rc=%s，stderr=%s）"
                % (name, rc, err.getvalue()[-300:])
            )
            + _RAISE_GUIDE
        )
    try:
        return json.loads(lines[-1]), rc
    except json.JSONDecodeError as exc:
        raise ValueError(("V7 写种子 op %s 输出非 JSON：%s" % (name, exc)) + _RAISE_GUIDE) from exc


def _result_or_raise(env: dict, rc: int, name: str):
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


def run_op(name: str, req: Any = None) -> Dict[str, Any]:
    if name not in OPS:
        raise ValueError(("未知 V7 写种子 op：%r" % (name,)) + _RAISE_GUIDE)
    if req is None:
        req = {}
    if not isinstance(req, dict):
        raise ValueError("op 请求体必须是 JSON object")
    spec = OPS[name]
    root, target, confirm = _checked_inputs(name, spec, req)
    argv = _argv_for(spec, root, target, confirm)
    env, rc = _invoke(argv, name)
    return _result_or_raise(env, rc, name)


__all__ = ["OPS", "PY_OPS", "run_op"]

#: 统一修复指引后缀（2026-12-31 门禁收口：纯度为 R4 要求 raise 消息带可执行指引）
_RAISE_GUIDE = "（修复指引：按报错说明修正输入或环境后重试）"
