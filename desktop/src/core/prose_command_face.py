"""文档命令面扫描：CLI 子命令表抽取 + 文档命令/工具提及核对（check33 第 12 面）。

从 `core.prose_lint` 拆出的内聚子域：本模块只负责「文档中当作命令呈现的片段 ↔ CLI 注册表 /
MCP 工具表」的一致性扫描，不依赖任何核心运行时模块。`prose_lint` 保留 `command_face` 与
`_tool_names`（mcp_runtime 懒加载仍在其内，依赖方向不变），并重导出本模块的名字以保持
既有调用面（测试、探针、契约件）不变。
"""
from __future__ import annotations

import glob
import os
import re

#: 命令面一致性扫描范围（入口文档 + 协议件 + 使用面 docs）
FACE_DOCS = ("README.md", "README.en.md", "docs/agent/ROUTES.md", "docs/agent/AGENT_START.md",
             "docs/agent/AI_ROUTING.md", "docs/agent/agent_组装指令包_v0.2.md", "llms.txt",
             "01_核心协议.md", "02_联动注册表.md", "06_Agent执行协议.md",
             "07_官方核心出厂与社区预设导航.md")
_CODE_SPAN = re.compile(r"`([^`\n]+)`")
_FENCE_BLOCK = re.compile(r"```[a-zA-Z0-9]*\n(.*?)```", re.S)
_NF_CALL = re.compile(r"\b(?:nf|nf\.py)\s+([a-z][a-z0-9-]*)")
#: 词首边界让起点只落在词首（2026-10-10 ReDoS 扫描扫出）：否则长小写串上每个起点各回溯一遍
#: ⇒ O(n²)（64 KB 15.5 s）。语义同时更准：不再匹配长标识符的后缀。
_MCP_TOOL_MENTION = re.compile(r"\b([a-z][a-z0-9_]{2,})（MCP 工具）")


def _command_snippets(text: str) -> list[str]:
    """只取**当作命令呈现**的片段：行内代码 + 围栏代码块（避免把散文误判成命令）。"""
    out = [m.group(1) for m in _CODE_SPAN.finditer(text)]
    out += [m.group(1) for m in _FENCE_BLOCK.finditer(text)]
    return out


def cli_commands(root: str = ".") -> set:
    """CLI 子命令面（含别名）——`command_face` 与技能面判据共用同一份抽取（不各写一遍）。

    别名也算命令面（2026-10-01 修）：`add_parser("shell", aliases=["terminal"])` 的 `nf terminal`
    是 argparse 真能跑的；只认主名会把文档里的别名误判成「不是 CLI 子命令」。
    Phase0.3 起 scripts/nf.py 把 nf 未拥有、但 nf_app.cli 真实注册的 app-only 顶层命令同进程转发
    （`_forward_to_nf_app`），故命令面 = nf argparse 面 ∪ 转发面（真实可执行的都算；重名仍归 nf）。
    """
    nf_path = os.path.join(root, "scripts", "nf.py")
    if not os.path.exists(nf_path):
        return set()
    with open(nf_path, encoding="utf-8") as fh:
        nf_src = fh.read()
    cmds = set(re.findall(r'sub\.add_parser\(\s*"([a-z0-9-]+)"', nf_src))
    for group in re.findall(r"aliases\s*=\s*\[([^\]]*)\]", nf_src):
        cmds.update(re.findall(r'"([a-z0-9-]+)"', group))
    cmds |= _forwarded_app_commands(root)
    return cmds


def _forwarded_app_commands(root: str) -> set:
    """nf_app.cli 注册、且 scripts/nf.py 会转发的顶层命令名；缺 nf_app/坏件即空集（不改变原行为）。"""
    cli_dir = os.path.abspath(os.path.join(root, "app", "cli"))
    if not os.path.isfile(os.path.join(cli_dir, "nf_app", "cli.py")):
        return set()
    try:
        import sys
        if cli_dir not in sys.path:
            sys.path.insert(0, cli_dir)
        try:
            from nf_app.cli import build_parser as _build_nf_app_parser
        except ImportError:
            return set()
        parser = _build_nf_app_parser()
    except Exception:
        return set()
    for action in getattr(parser, "_actions", ()):
        choices = getattr(action, "choices", None)
        if choices is not None and hasattr(action, "add_parser"):
            return {str(c) for c in choices}
    return set()


def _face_docs(root: str) -> list[str]:
    """命令面文档清单（固定面 + docs/*.md）。"""
    docs = [d for d in FACE_DOCS if os.path.exists(os.path.join(root, d))]
    docs += sorted(os.path.relpath(p, root).replace(os.sep, "/")
                   for p in glob.glob(os.path.join(root, "docs", "*.md")))
    return docs


def _doc_face_issues(rel: str, text: str, cmds: set,
                     tools: set) -> tuple:
    """单件文档的命令面问题与检查计数。"""
    issues: list[str] = []
    checked = 0
    for snip in _command_snippets(text):
        snip_issues, snip_checked = _snippet_issues(rel, snip, cmds, tools)
        issues += snip_issues
        checked += snip_checked
    return issues, checked


def _snippet_issues(rel: str, snip: str, cmds: set,
                    tools: set) -> tuple:
    """单个「命令片段」里的 nf 子命令与 MCP 工具名核对。"""
    issues: list[str] = []
    checked = 0
    for m in _NF_CALL.finditer(snip):
        checked += 1
        name = m.group(1)
        if name not in cmds:
            issues.append("%s 命令面：`%s` 不是 CLI 子命令"
                          "（修复指引：核对 scripts/nf.py 注册表改文档，或先实现该命令）"
                          % (rel, ("nf " + name).strip()))
    for m in _MCP_TOOL_MENTION.finditer(snip):
        checked += 1
        if tools and m.group(1) not in tools:
            issues.append("%s 命令面：%s 不是已登记 MCP 工具"
                          "（修复指引：核对 core/mcp_runtime.TOOL_DEFS，"
                          "工具名与实现须逐名一致）" % (rel, m.group(1)))
    return issues, checked
