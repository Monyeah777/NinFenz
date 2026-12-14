#!/usr/bin/env python3
"""生成 App-facing op allowlist（Android/Desktop/CLI 三面可达性）。

真源：
- `app/nf-tools.json`（当前 167 op；数量以生成物为准，不在注释里写死）
- Android `Core.bridge.call/safeCall` 的静态调用
- Desktop `bridge.call` 的静态调用
- CLI `core.call_ok` 的静态调用

输出：`app/fixtures/app/ops.json`。`--check` 防漂移。

注意：本清单是**移动端可达面**，不含 `app/windows`；Windows 的 op 漂移由
`app/tests/test_windows_ops_registered.py` 单独覆盖。

用法：
  python app/scripts/app_ops.py --write
  python app/scripts/app_ops.py --check
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TOOLS = ROOT / "app/nf-tools.json"
OUT = ROOT / "app/fixtures/app/ops.json"
ANDROID = ROOT / "app/android/app/src/main/java/dev/ninfenz/mobile"
DESKTOP = ROOT / "app/desktop/src/main/kotlin"
CLI = ROOT / "app/cli/nf_app"

SCHEMA = "nf-app-ops/1"
CALL = re.compile(r'\b(?:Core\.bridge\.call|bridge\.call|safeCall|callOk|call_ok|call)\(\s*"([a-z][a-z0-9-]*)"')


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _scan(root: Path, suffixes: tuple[str, ...]) -> dict[str, list[str]]:
    found: dict[str, list[str]] = {}
    for path in sorted(root.rglob("*")):
        if not path.is_file() or path.suffix not in suffixes:
            continue
        try:
            text = path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        for op in CALL.findall(text):
            found.setdefault(op, []).append(path.relative_to(ROOT).as_posix())
    for op in found:
        found[op] = sorted(set(found[op]))
    return found


def build() -> dict:
    tools = json.loads(TOOLS.read_text(encoding="utf-8"))
    rows = {str(o.get("name")): o for o in tools.get("ops", [])}
    android = _scan(ANDROID, (".kt",))
    desktop = _scan(DESKTOP, (".kt",))
    cli = _scan(CLI, (".py",))

    unknown = sorted((set(android) | set(desktop) | set(cli)) - set(rows))
    if unknown:
        raise ValueError(f"调用了 nf-tools 未登记的 op: {unknown}")

    app_ops = []
    for name in sorted(set(android)):
        row = rows[name]
        app_ops.append({
            "name": name,
            "side_effect": row.get("side_effect", "unknown"),
            "documented": bool(row.get("documented")),
            "surfaces": [
                s for s, present in (("android", True), ("desktop", name in desktop), ("cli", name in cli)) if present
            ],
            "android_sites": android[name],
            "desktop_sites": desktop.get(name, []),
            "cli_sites": cli.get(name, []),
        })

    engine_only = sorted(set(rows) - set(android))
    return {
        "schema": SCHEMA,
        "source": "app/nf-tools.json",
        "source_sha256": _sha(TOOLS),
        "generated_by": "app/scripts/app_ops.py",
        "app_facing": sorted(set(android)),
        "ops": app_ops,
        "engine_only": engine_only,
        "desktop_only": sorted(set(desktop) - set(android)),
        "cli_only": sorted(set(cli) - set(android) - set(desktop)),
        "summary": {
            "total_ops": len(rows),
            "app_facing": len(app_ops),
            "engine_only": len(engine_only),
            "desktop_static": len(desktop),
            "cli_static": len(cli),
            "unknown_documented": sum(1 for r in rows.values() if not r.get("documented")),
        },
    }


def render(doc: dict) -> str:
    return json.dumps(doc, ensure_ascii=False, indent=2, sort_keys=False) + "\n"


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser()
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--write", action="store_true")
    group.add_argument("--check", action="store_true")
    args = parser.parse_args(argv)
    doc = build()
    text = render(doc)
    if args.write:
        OUT.parent.mkdir(parents=True, exist_ok=True)
        OUT.write_text(text, encoding="utf-8", newline="\n")
        print(f"wrote {OUT} ({doc['summary']['app_facing']} app-facing / {doc['summary']['engine_only']} engine-only)")
        return 0
    if not OUT.is_file():
        print(f"missing {OUT}; run --write", file=sys.stderr)
        return 1
    if OUT.read_text(encoding="utf-8") != text:
        print(f"{OUT} 与真源不一致；运行 python app/scripts/app_ops.py --write", file=sys.stderr)
        return 1
    print("app ops allowlist is up to date")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
