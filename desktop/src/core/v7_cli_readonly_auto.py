"""Phase1 自动化只读批次：从 CLI parser 枚举→空 root 实跑成功且零写，generic CLI mirror 路由。

每个 op 都是真实 `nf <family> <verb> --root <tmp>`（同一 nf_app.cli.main / 既有引擎）调用；
schema 暂只开放 root（默认参数面，closed；optional flags 后续自动推断再扩展）；所有 op 已实跑成功且 root 零写。
由一次性批量扫描发现（CLI.md §63-148 / parser 子命令 - 未注册 - 无 required flag - 无 --confirm - 空 root success & 不变）。
"""

from __future__ import annotations

import contextlib
import io
import json
import sys
from pathlib import Path
from typing import Any, Dict

from core import v7_cli_auto_flags as _auto_flags

_REPO = Path(__file__).resolve().parents[3]

OPS: Dict[str, tuple] = {
    "a11y-route-landmarks": ("a11y-route", "landmarks"),
    "a11y-route-shortcuts": ("a11y-route", "shortcuts"),
    "a11y-route-show": ("a11y-route", "show"),
    "assembly-report-verify": ("assembly-report", "verify"),
    "build-receipt-verify": ("build-receipt", "verify"),
    "change-set-verify": ("change-set", "verify"),
    "collab-edit-verify": ("collab-edit", "verify"),
    "compare-version-verify": ("compare-version", "verify"),
    "content-branch-verify": ("content-branch", "verify"),
    "context-action-bar-verify": ("context-action-bar", "verify"),
    "data-source-verify": ("data-source", "verify"),
    "delivery-receipt-verify": ("delivery-receipt", "verify"),
    "delivery-spec-outputs": ("delivery-spec", "outputs"),
    "delivery-spec-verify": ("delivery-spec", "verify"),
    "domain-scaffold-verify": ("domain-scaffold", "verify"),
    "duplicate-verify": ("duplicate", "verify"),
    "evidence-snapshot-verify": ("evidence-snapshot", "verify"),
    "extension-source-scan": ("extension-source", "scan"),
    "extension-source-verify": ("extension-source", "verify"),
    "fact-conflict-verify": ("fact-conflict", "verify"),
    "form-a11y-list": ("form-a11y", "list"),
    "form-pack-verify": ("form-pack", "verify"),
    "i18n-verify": ("i18n", "verify"),
    "inline-help-do": ("inline-help", "do"),
    "inline-help-hint": ("inline-help", "hint"),
    "inline-help-show": ("inline-help", "show"),
    "length-variant-verify": ("length-variant", "verify"),
    "memory-conflict-check": ("memory", "conflict-check"),
    "memory-context": ("memory", "context"),
    "memory-verify": ("memory", "verify"),
    "multiform-check": ("multiform", "check"),
    "multiform-export-verify": ("multiform-export", "verify"),
    "multiform-verify": ("multiform", "verify"),
    "order-branch-tree": ("order-branch", "tree"),
    "outline-verify": ("outline", "verify"),
    "permission-audit": ("permission", "audit"),
    "permission-verify": ("permission", "verify"),
    "plugin-debug-verify": ("plugin-debug", "verify"),
    "preservation-archive-verify": ("preservation-archive", "verify"),
    "recipe-pack-verify": ("recipe-pack", "verify"),
    "refactor-verify": ("refactor", "verify"),
    "release-note-verify": ("release-note", "verify"),
    "review-pack-verify": ("review-pack", "verify"),
    "saved-view-sidebar": ("saved-view", "sidebar"),
    "saved-view-verify": ("saved-view", "verify"),
    "session-snapshot-verify": ("session-snapshot", "verify"),
    "shared-block-notifications": ("shared-block", "notifications"),
    "shared-block-verify": ("shared-block", "verify"),
    "side-by-side-verify": ("side-by-side", "verify"),
    "slot-template-instances": ("slot-template", "instances"),
    "slot-template-verify": ("slot-template", "verify"),
    "source-coloring-verify": ("source-coloring", "verify"),
    "style-pack-verify": ("style-pack", "verify"),
    "task-thread-verify": ("task-thread", "verify"),
    "term-change-verify": ("term-change", "verify"),
    "undo-tree-verify": ("undo-tree", "verify"),
    "version-matrix-verify": ("version-matrix", "verify"),
    "watch-events": ("watch", "events"),
    "watch-pending": ("watch", "pending"),
    "window-object-conflicts": ("window-object", "conflicts"),
    "window-object-verify": ("window-object", "verify"),
    "workspace-layout-current": ("workspace-layout", "current"),
    "workspace-layout-resolve": ("workspace-layout", "resolve"),
    "workspace-layout-verify": ("workspace-layout", "verify"),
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


def _ensure_nf_app() -> None:
    cli = str(_REPO / "app" / "cli")
    if cli not in sys.path:
        sys.path.insert(0, cli)


def run_op(name: str, req: Any = None) -> Dict[str, Any]:
    if name not in OPS:
        raise ValueError(("未知 V7 CLI 只读 op：%r" % (name,)) + _RAISE_GUIDE)
    if req is None:
        req = {}
    if not isinstance(req, dict):
        raise ValueError("op 请求体必须是 JSON object")
    extra = sorted(set(req) - {"root"} - _auto_flags.option_keys(name))
    if extra:
        raise ValueError(
            (
                "V7 CLI 只读 op %s 收到未知字段 %s（root + 已登记 optional flags 之外）"
                % (name, extra)
            )
            + _RAISE_GUIDE
        )
    root = req.get("root")
    if not isinstance(root, str) or not root:
        raise ValueError("V7 CLI 只读 op %s 需要非空 root" % (name,))
    family, verb = OPS[name]
    _ensure_nf_app()
    try:
        from nf_app import cli as nf_cli
    except ImportError as exc:
        raise ValueError("缺少 nf_app 控制面（app/cli）；请确认 app/cli/nf_app 在场后重试") from exc
    out = io.StringIO()
    err = io.StringIO()
    argv = ["--json", family, "--root", root, verb]
    _auto_flags.add_args(name, argv, req)
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            rc = nf_cli.main(argv)
        except SystemExit as exc:
            rc = int(exc.code or 0)
    lines = [x for x in out.getvalue().splitlines() if x.strip()]
    if not lines:
        raise ValueError(
            (
                "V7 CLI 只读 op %s 无 JSON envelope（rc=%s，stderr=%s）"
                % (name, rc, err.getvalue()[-300:])
            )
            + _RAISE_GUIDE
        )
    try:
        env = json.loads(lines[-1])
    except json.JSONDecodeError as exc:
        raise ValueError(
            ("V7 CLI 只读 op %s 输出非 JSON：%s" % (name, exc)) + _RAISE_GUIDE
        ) from exc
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
