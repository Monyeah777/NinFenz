#!/usr/bin/env python3
"""生成跨端 Agent 工具注册表（单源：app/cli/nf_app/agent_policy.py）。

产物：
- app/agent-tools.json（契约/CLI 面）
- app/android/app/src/main/java/dev/ninfenz/mobile/data/AgentToolRegistry.kt（Android 常量，生成物）

用法：python scripts/agent_tools.py --write|--check
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "app" / "cli"))
sys.path.insert(0, str(ROOT / "desktop" / "src"))

try:
    from nf_app.agent_policy import DAILY_TOOLS, pro_tools  # noqa: E402
except ImportError as exc:  # pragma: no cover - 环境缺失时给修复指引
    print(f"修复：把 app/cli 加入 PYTHONPATH（{exc}）", file=sys.stderr)
    raise SystemExit(4)

from core import atomic_write  # noqa: E402

OUT = ROOT / "app" / "agent-tools.json"
KOTLIN_OUT = (
    ROOT
    / "app"
    / "android"
    / "app"
    / "src"
    / "main"
    / "java"
    / "dev"
    / "ninfenz"
    / "mobile"
    / "data"
    / "AgentToolRegistry.kt"
)
SCHEMA = "nf-agent-tools/1"


def _row(name: str, t) -> dict:
    return {
        "name": name,
        "title": t.title,
        "ops": list(t.ops),
        "effect": t.effect,
        "risk": t.risk,
        "scopes": list(t.scopes),
        "reversible": t.reversible,
        "default": t.default,
    }


def build() -> dict:
    daily = [_row(n, DAILY_TOOLS[n]) for n in sorted(DAILY_TOOLS)]
    pro = [_row(n, t) for n, t in sorted(pro_tools().items())]
    return {
        "schema": SCHEMA,
        "daily": daily,
        "pro": pro,
        "counts": {"daily": len(daily), "pro": len(pro)},
    }


def render(payload: dict) -> str:
    return json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n"


KOTLIN_HEADER = """package dev.ninfenz.mobile.data

// 生成物：python scripts/agent_tools.py --write；不要手改。
// 单源 = app/cli/nf_app/agent_policy.py（Daily 30 = v2 §3 目录减 run_op/set_permission）。

/** 一个 Daily 工具：effect/risk/scope 由注册表声明，计划不得自报。 */
data class AgentToolSpec(
    val id: String,
    val effect: String,
    val risk: String,
    val scopes: Set<String>,
    val reversible: Boolean = true,
    val needsOnline: Boolean = false,
    val default: String = "allow",
    /** 工具名 → 底层 core op（空 = 宿主本地工具）。 */
    val ops: List<String> = emptyList()
)

object AgentToolRegistry {

    /** Daily 30：读 7 / 草稿 5 / 素材 2 / 装配 5 / 导出 2 / 批量 3 / AI 4 / 系统 2。 */
    val TOOLS: List<AgentToolSpec> = listOf(
"""

KOTLIN_FOOTER = """    )

    fun find(id: String): AgentToolSpec? = TOOLS.firstOrNull { it.id == id }

    fun ids(): Set<String> = TOOLS.mapTo(mutableSetOf()) { it.id }
}
"""


def _kotlin_literal(value: str) -> str:
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'


def render_kotlin(payload: dict) -> str:
    lines = [KOTLIN_HEADER]
    for row in payload["daily"]:
        scopes = ", ".join(_kotlin_literal(s) for s in row["scopes"])
        scopes_set = f"setOf({scopes})"
        ops = ", ".join(_kotlin_literal(op) for op in row["ops"])
        ops_list = f"listOf({ops})" if ops else "emptyList()"
        needs_online = "true" if row["effect"] == "network" else "false"
        lines.append(
            "        AgentToolSpec(\n"
            f"            {_kotlin_literal(row['name'])},\n"
            f"            {_kotlin_literal(row['effect'])},\n"
            f"            {_kotlin_literal(row['risk'])},\n"
            f"            {scopes_set},\n"
            f"            reversible = {'true' if row['reversible'] else 'false'},\n"
            f"            needsOnline = {needs_online},\n"
            f"            default = {_kotlin_literal(row['default'])},\n"
            f"            ops = {ops_list}\n"
            "        ),\n"
        )
    lines.append(KOTLIN_FOOTER)
    return "".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--write", action="store_true")
    ap.add_argument("--check", action="store_true")
    args = ap.parse_args()
    payload = build()
    want_json = render(payload)
    want_kotlin = render_kotlin(payload)
    summary = f"daily={payload['counts']['daily']} pro={payload['counts']['pro']}"
    if args.write:
        atomic_write.write_text(OUT, want_json)
        KOTLIN_OUT.parent.mkdir(parents=True, exist_ok=True)
        atomic_write.write_text(KOTLIN_OUT, want_kotlin)
        print(f"== agent-tools --write == {OUT} + {KOTLIN_OUT}（{summary}）")
        return 0
    if args.check:
        problems: list[str] = []
        got_json = OUT.read_text(encoding="utf-8") if OUT.is_file() else ""
        if got_json != want_json:
            problems.append(str(OUT))
        got_kotlin = KOTLIN_OUT.read_text(encoding="utf-8") if KOTLIN_OUT.is_file() else ""
        if got_kotlin != want_kotlin:
            problems.append(str(KOTLIN_OUT))
        if problems:
            print("== agent-tools --check == 不一致（跑 --write）：" + "、".join(problems), file=sys.stderr)
            return 1
        print(f"== agent-tools --check == 一致（{summary}）")
        return 0
    print("用法：--write 或 --check", file=sys.stderr)
    return 2


if __name__ == "__main__":
    # Windows 管道默认按 locale（GBK）编码：入口自钉 UTF-8 stdio，
    # 否则中文/结论行进管道后，按 UTF-8 读的消费方（CI/测试）会解码失败。
    for _stream in (sys.stdout, sys.stderr):
        if hasattr(_stream, "reconfigure"):
            _stream.reconfigure(encoding="utf-8")
    raise SystemExit(main())
