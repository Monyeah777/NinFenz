#!/usr/bin/env python3
"""生成 app/agent-tools.json（跨端 Agent 工具注册表）。

真源：app/cli/nf_app/agent_policy.py（Daily 30 + Pro 全量）。
python scripts/agent_tools.py --write|--check
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "app" / "cli"))

from nf_app.agent_policy import DAILY_TOOLS, pro_tools  # noqa: E402

OUT = ROOT / "app" / "agent-tools.json"
SCHEMA = "nf-agent-tools/1"


def _row(name: str, t) -> dict:
    return {
        "name": name,
        "title": t.title,
        "ops": list(t.ops),
        "effect": t.effect,
        "risk": t.risk,
        "scopes": list(t.scopes),
        "reversible": t.reversible
    }


def build() -> dict:
    daily = [_row(n, DAILY_TOOLS[n]) for n in sorted(DAILY_TOOLS)]
    pro = [_row(n, t) for n, t in sorted(pro_tools().items())]
    return {
        "schema": SCHEMA,
        "daily": daily,
        "pro": pro,
        "counts": {"daily": len(daily), "pro": len(pro)}
    }


def render(payload: dict) -> str:
    return json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--write", action="store_true")
    ap.add_argument("--check", action="store_true")
    args = ap.parse_args()
    want = render(build())
    if args.write:
        OUT.write_text(want, encoding="utf-8", newline="\n")
        print(f"== agent-tools --write == {OUT}（daily={build()['counts']['daily']} pro={build()['counts']['pro']}）")
        return 0
    if args.check:
        got = OUT.read_text(encoding="utf-8") if OUT.is_file() else ""
        if got != want:
            print("== agent-tools --check == 不一致（跑 --write）", file=sys.stderr)
            return 1
        print(f"== agent-tools --check == 一致（daily={build()['counts']['daily']} pro={build()['counts']['pro']}）")
        return 0
    print("用法：--write 或 --check", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
