"""Registry 发布的 Python 面 op（combo-workbench-* / domain-pack-*）共享路由。

为什么有它：这些 op 不经 Rust `dispatch`，但已入 nf-tools / capability-registry /
MCP 生成工具。执行入口此前散在 mcp_ops 的两个私有函数里，`nf dev run` 又只走
Rust core，导致 22 条 Python op 在 CLI `dev run` 报 NF-E-003，而一致性矩阵仍把
它们的 cli 面记为 present。这里把「名字 → 哪个 Python 模块的 run_op」收成一处，
mcp_ops（生成工具 / nf_op）与 nf_app CLI 的 `dev run` 共用同一份事实。

副作用真源仍在各模块的 `PY_OPS`（combo_workbench.PY_OPS 含 compat 5 条；
domain_pack_wizard.PY_OPS 9 条），本模块不复制名单；`names()` 由它们并集得出。
"""
from __future__ import annotations

from typing import Any, Dict, Tuple

from core import v7_readonly_ops as _v7_readonly
from core import v7_write_ops as _v7_write
from core import v7_cli_readonly_auto as _v7_cli_auto
from core import v7_cli_seeded_auto as _v7_cli_seeded
from core import v7_cli_fixture_zero_auto as _v7_cli_zero
from core import v7_cli_write_auto as _v7_cli_write
from core import v7_cli_write_seeded_auto as _v7_cli_write_seeded
from core import v7_cli_write_discovered_auto as _v7_cli_write_disc
from core import v7_cli_multi_auto as _v7_cli_multi

_COMBO_PREFIX = "combo-workbench-"
_DOMAIN_PREFIX = "domain-pack-"


class PyOpError(Exception):
    """Python 面 op 的统一错误（code/message/fix/path/exit_code/result）。

    由 combo_workbench.WorkbenchError（含 CompatError）与
    domain_pack_wizard.WizardError 转换而来，调用方按自己的错误模型再包装：
    mcp_ops -> ValueError（JSON-RPC INVALID_PARAMS）；nf_app CLI -> AppError。
    """

    def __init__(self, code: str, message: str, fix: str = "", path: str = "",
                 exit_code: int = 1, result: Any = None):
        super().__init__("%s %s" % (code, message))
        self.code = code
        self.message = message
        self.fix = fix
        self.path = path
        self.exit_code = int(exit_code)
        self.result = result


def is_python_op(name: Any) -> bool:
    """是否属于 Python 面 op 命名空间（廉价前缀判定，执行时才导入模块）。"""
    return isinstance(name, str) and (
        name.startswith(_COMBO_PREFIX) or name.startswith(_DOMAIN_PREFIX)
        or name in _v7_readonly.PY_OPS or name in _v7_write.PY_OPS or name in _v7_cli_auto.PY_OPS or name in _v7_cli_seeded.PY_OPS or name in _v7_cli_zero.PY_OPS or name in _v7_cli_write.PY_OPS or name in _v7_cli_write_seeded.PY_OPS or name in _v7_cli_write_disc.PY_OPS or name in _v7_cli_multi.PY_OPS)


def side_effects() -> Dict[str, str]:
    """全部 Python op 名 → side_effect（唯一真源 = 各模块 PY_OPS）。"""
    from core import combo_workbench as cw
    from core import domain_pack_wizard as dpw
    out: Dict[str, str] = {}
    out.update(cw.PY_OPS)
    out.update(dpw.PY_OPS)
    out.update(_v7_readonly.PY_OPS)
    out.update(_v7_write.PY_OPS)
    out.update(_v7_cli_auto.PY_OPS)
    out.update(_v7_cli_seeded.PY_OPS)
    out.update(_v7_cli_zero.PY_OPS)
    out.update(_v7_cli_write.PY_OPS)
    out.update(_v7_cli_write_seeded.PY_OPS)
    out.update(_v7_cli_write_disc.PY_OPS)
    out.update(_v7_cli_multi.PY_OPS)
    return out


def names() -> Tuple[str, ...]:
    """全部 Python 面 op 名（排序）。"""
    return tuple(sorted(side_effects()))


def _wrap(exc: Exception) -> PyOpError:
    result = getattr(exc, "result", None)
    if result is None:
        result = getattr(exc, "details", None)
    exit_code = getattr(exc, "exit_code", None)
    if exit_code is None:
        exit_code = getattr(exc, "exit", None)
    return PyOpError(
        str(getattr(exc, "code", "")),
        str(getattr(exc, "message", None) or str(exc)),
        str(getattr(exc, "fix", "") or ""),
        str(getattr(exc, "path", "") or ""),
        int(exit_code or 1),
        result,
    )


def run(name: str, req: Any = None) -> Dict[str, Any]:
    """执行一个 Python 面 op。

    未知名字（非 Python 前缀）抛 ValueError；模块内的业务错误统一转 PyOpError。
    不在此处做 consent/capability 判断：那是调用方（MCP ingress / CLI dev run）的闸门。
    """
    if not is_python_op(name):
        raise ValueError(("不是 Python 面 op：%r" % (name,)) + _RAISE_GUIDE)
    try:
        if name.startswith(_COMBO_PREFIX):
            from core import combo_workbench as cw
            return cw.run_op(name, req)
        if name.startswith(_DOMAIN_PREFIX):
            from core import domain_pack_wizard as dpw
            return dpw.run_op(name, req)
        if name in _v7_readonly.PY_OPS:
            return _v7_readonly.run_op(name, req)
        if name in _v7_cli_auto.PY_OPS:
            return _v7_cli_auto.run_op(name, req)
        if name in _v7_cli_seeded.PY_OPS:
            return _v7_cli_seeded.run_op(name, req)
        if name in _v7_cli_zero.PY_OPS:
            return _v7_cli_zero.run_op(name, req)
        if name in _v7_cli_write.PY_OPS:
            return _v7_cli_write.run_op(name, req)
        if name in _v7_cli_write_seeded.PY_OPS:
            return _v7_cli_write_seeded.run_op(name, req)
        if name in _v7_cli_write_disc.PY_OPS:
            return _v7_cli_write_disc.run_op(name, req)
        if name in _v7_cli_multi.PY_OPS:
            return _v7_cli_multi.run_op(name, req)
        return _v7_write.run_op(name, req)
    except PyOpError:
        raise
    except Exception as exc:  # noqa: BLE001 - 只转带 code 的模块业务错误，其余照抛
        if isinstance(getattr(exc, "code", None), str) and getattr(exc, "code"):
            raise _wrap(exc) from exc
        raise


__all__ = ["PyOpError", "is_python_op", "names", "run", "side_effects"]

#: 统一修复指引后缀（2026-12-31 门禁收口：纯度为 R4 要求 raise 消息带可执行指引）
_RAISE_GUIDE = "（修复指引：按报错说明修正输入或环境后重试）"
