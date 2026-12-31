"""阶段9 通用多 required 自动发现：5 只读 + 3 写（2-required，fixture 种子，真实成功）。"""

from __future__ import annotations
import contextlib
import io
import json
import sys
from pathlib import Path
from typing import Any, Dict

_REPO = Path(__file__).resolve().parents[3]

OPS: Dict[str, dict] = {
    "term-change-preview": {
        "family": "term-change",
        "verb": "preview",
        "fixture": "term-change",
        "schema": "nf-term-change-plan/1",
        "write": False,
        "confirm": False,
        "args": [
            {"name": "old", "kind": "old", "type": "string", "value": "nf-term-protection/1"},
            {"name": "new", "kind": "new", "type": "string", "value": "主数据平台"},
        ],
    },
    "outline-move-preview": {
        "family": "outline",
        "verb": "move-preview",
        "fixture": "outline",
        "schema": "nf-outline-move-preview/1",
        "write": False,
        "confirm": False,
        "args": [
            {"name": "id", "kind": "id", "type": "string", "value": "sec-1"},
            {"name": "index", "kind": "index", "type": "integer", "value": 1},
        ],
    },
    "i18n-status": {
        "family": "i18n",
        "verb": "status",
        "fixture": "i18n",
        "schema": "nf-i18n-status/1",
        "write": False,
        "confirm": False,
        "args": [
            {"name": "source", "kind": "@source", "type": "string", "value": "isrc_intro"},
            {"name": "locale", "kind": "@locale", "type": "string", "value": "en"},
        ],
    },
    "i18n-lookup": {
        "family": "i18n",
        "verb": "lookup",
        "fixture": "i18n",
        "schema": "nf-i18n-lookup/1",
        "write": False,
        "confirm": False,
        "args": [
            {"name": "locale", "kind": "@locale", "type": "string", "value": "en"},
            {"name": "text", "kind": "@text", "type": "string", "value": "nf-i18n-source/1"},
        ],
    },
    "compare-version-diff": {
        "family": "compare-version",
        "verb": "diff",
        "fixture": "compare_version",
        "schema": "nf-compare-report/1",
        "write": False,
        "confirm": False,
        "args": [
            {"name": "a", "kind": "@a", "type": "string", "value": "xingqiao-1.0"},
            {"name": "b", "kind": "@b", "type": "string", "value": "xingqiao-1.0"},
        ],
    },
    "i18n-build": {
        "family": "i18n",
        "verb": "build",
        "fixture": "i18n",
        "schema": "nf-i18n-build-result/1",
        "write": True,
        "confirm": True,
        "args": [
            {"name": "source", "kind": "@source", "type": "string", "value": "isrc_intro"},
            {"name": "locale", "kind": "@locale", "type": "string", "value": "en"},
        ],
    },
    "i18n-retranslate": {
        "family": "i18n",
        "verb": "retranslate",
        "fixture": "i18n",
        "schema": "nf-i18n-build-result/1",
        "write": True,
        "confirm": True,
        "args": [
            {"name": "source", "kind": "@source", "type": "string", "value": "isrc_intro"},
            {"name": "locale", "kind": "@locale", "type": "string", "value": "en"},
        ],
    },
    "compare-version-save": {
        "family": "compare-version",
        "verb": "save",
        "fixture": "compare_version",
        "schema": "nf-compare-write-result/1",
        "write": True,
        "confirm": False,
        "args": [
            {"name": "a", "kind": "@a", "type": "string", "value": "xingqiao-1.0"},
            {"name": "b", "kind": "@b", "type": "string", "value": "xingqiao-1.0"},
        ],
    },
    "clarification-box-ask": {
        "family": "clarification-box",
        "verb": "ask",
        "fixture": "clarification_box",
        "schema": "nf-clarification-box-operation/1",
        "write": True,
        "confirm": False,
        "args": [
            {"name": "task", "kind": "@task", "type": "string", "value": "att_b64076c1d871f744"},
            {
                "name": "kind",
                "kind": "kind",
                "type": "string",
                "value": "fill",
                "choices": ["choice", "fill"],
            },
            {
                "name": "prompt",
                "kind": "prompt",
                "type": "string",
                "value": "133b4a21df4555ece45baaca14a09583bd9e2f1b9427b5421612da24e2f77b4d",
            },
        ],
    },
}
PY_OPS: Dict[str, str] = {
    _name: ("fs_write" if _spec["write"] else "none") for _name, _spec in OPS.items()
}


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


def _checked_values(name: str, spec: dict, req: dict):
    names = {a["name"] for a in spec["args"]}
    allowed = {"root"} | names | ({"confirm"} if spec["confirm"] else set())
    extra = sorted(set(req) - allowed)
    if extra:
        raise ValueError(("V7 多 required op %s 收到未知字段 %s" % (name, extra)) + _RAISE_GUIDE)
    root = req.get("root")
    if not isinstance(root, str) or not root:
        raise ValueError("V7 多 required op %s 需要非空 root" % name)
    confirm = req.get("confirm", False)
    if spec["confirm"] and not isinstance(confirm, bool):
        raise ValueError("V7 多 required op %s 需要 boolean confirm" % name)
    vals = []
    for a in spec["args"]:
        v = req.get(a["name"])
        if a["type"] == "integer":
            if isinstance(v, bool) or not isinstance(v, int):
                raise ValueError("V7 多 required op %s 需要整数 %s" % (name, a["name"]))
        elif not isinstance(v, str) or not v:
            raise ValueError("V7 多 required op %s 需要非空 %s" % (name, a["name"]))
        vals.append(v)
    return root, vals, confirm


def _argv_for(spec: dict, root: str, vals: list, confirm: bool):
    argv = ["--json", spec["family"], "--root", root, spec["verb"]]
    for a, v in zip(spec["args"], vals):
        if a["kind"].startswith("@"):
            argv.append(str(v))
        else:
            argv.append("--" + a["kind"] + "=" + str(v))
    if spec["confirm"] and confirm:
        argv.append("--confirm")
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
            ("V7 多 required op %s 无 JSON envelope（rc=%s）" % (name, rc)) + _RAISE_GUIDE
        )
    try:
        return json.loads(lines[-1]), rc
    except json.JSONDecodeError as exc:
        raise ValueError(
            ("V7 多 required op %s 输出非 JSON：%s" % (name, exc)) + _RAISE_GUIDE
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
        raise ValueError(("未知 V7 多 required op：%r" % (name,)) + _RAISE_GUIDE)
    if req is None:
        req = {}
    if not isinstance(req, dict):
        raise ValueError("op 请求体必须是 JSON object")
    spec = OPS[name]
    root, vals, confirm = _checked_values(name, spec, req)
    env, rc = _invoke(_argv_for(spec, root, vals, confirm), name)
    return _result_or_raise(env, rc)


__all__ = ["OPS", "PY_OPS", "run_op"]

#: 统一修复指引后缀（2026-12-31 门禁收口：纯度为 R4 要求 raise 消息带可执行指引）
_RAISE_GUIDE = "（修复指引：按报错说明修正输入或环境后重试）"
