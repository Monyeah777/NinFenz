"""Phase1 自动只读批次 C：零参候选 + family fixture root 种子实跑成功且零写（5 个）。"""

from __future__ import annotations

import contextlib
import io
import json
import sys
from pathlib import Path
from typing import Any, Dict

_REPO = Path(__file__).resolve().parents[3]
OPS: Dict[str, dict] = {
    "compare-version-versions": {
        "family": "compare-version",
        "verb": "versions",
        "fixture": "compare_version",
        "schema": "nf-compare-versions/1",
    },
    "duplicate-scan": {
        "family": "duplicate",
        "verb": "scan",
        "fixture": "duplicate",
        "schema": "nf-duplicate-scan/1",
    },
    "form-consistency-check": {
        "family": "form-consistency",
        "verb": "check",
        "fixture": "form_consistency",
        "schema": "nf-consistency-report/1",
    },
    "multiform-graph": {
        "family": "multiform",
        "verb": "graph",
        "fixture": "multiform",
        "schema": "nf-multiform-graph/1",
    },
    "multiform-show": {
        "family": "multiform",
        "verb": "show",
        "fixture": "multiform",
        "schema": "nf-multiform-show/1",
    },
}
PY_OPS: Dict[str, str] = {_name: "none" for _name in OPS}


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


def run_op(name: str, req: Any = None) -> Dict[str, Any]:
    if name not in OPS:
        raise ValueError(("未知 V7 fixture-zero 只读 op：%r" % (name,)) + _RAISE_GUIDE)
    if req is None:
        req = {}
    if not isinstance(req, dict):
        raise ValueError("op 请求体必须是 JSON object")
    if set(req) - {"root"}:
        raise ValueError(("V7 fixture-zero 只读 op %s 当前仅开放 root" % name) + _RAISE_GUIDE)
    root = req.get("root")
    if not isinstance(root, str) or not root:
        raise ValueError("V7 fixture-zero 只读 op %s 需要非空 root" % name)
    spec = OPS[name]
    cli = str(_REPO / "app" / "cli")
    if cli not in sys.path:
        sys.path.insert(0, cli)
    try:
        from nf_app import cli as nf_cli
    except ImportError as exc:
        raise ValueError("缺少 nf_app 控制面（app/cli）") from exc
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
            ("V7 fixture-zero 只读 op %s 无 JSON envelope（rc=%s）" % (name, rc)) + _RAISE_GUIDE
        )
    try:
        env = json.loads(lines[-1])
    except json.JSONDecodeError as exc:
        raise ValueError(
            ("V7 fixture-zero 只读 op %s 输出非 JSON：%s" % (name, exc)) + _RAISE_GUIDE
        ) from exc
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


__all__ = ["OPS", "PY_OPS", "run_op"]

#: 统一修复指引后缀（2026-12-31 门禁收口：纯度为 R4 要求 raise 消息带可执行指引）
_RAISE_GUIDE = "（修复指引：按报错说明修正输入或环境后重试）"
