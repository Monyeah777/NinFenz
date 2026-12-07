#!/usr/bin/env python3
"""从 features.json 生成 app/docs/APP_FEATURES.md（结果/索引件，不新增结论）。"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
REGISTRY = ROOT / "app/fixtures/app/features.json"
OUT = ROOT / "app/docs/APP_FEATURES.md"


def build() -> str:
    doc = json.loads(REGISTRY.read_text(encoding="utf-8"))
    s = doc["summary"]
    lines = [
        "# NF App 功能全表（生成物）",
        "",
        "> 真源：`app/fixtures/v4/extensions.json` → `app/fixtures/app/features.json`；",
        "> 生成器：`app/scripts/app_features_doc.py`。不要手改本文件。",
        "> 三端 `platforms` 仍为 `unknown`；平台交付面见 [`PARITY.md`](PARITY.md)。",
        "",
        "## 摘要",
        "",
        f"- 模块：{s['modules']}；格：{s['cells']}",
        f"- 状态：done {s['done']} / code {s['code']} / bounded {s['bounded']} / author {s['author']} / todo {s['todo']} / failed {s['failed']}",
        "",
        "## 功能表",
        "",
    ]
    groups = [
        ("A", "创作面"),
        ("B", "装配面"),
        ("C", "通用 C 端"),
        ("D", "横切"),
    ]
    for prefix, title in groups:
        lines += [f"### {title}", "", "| 模块 | MVP | V1 | V2 |", "|---|---|---|---|"]
        for m in doc["modules"]:
            if not m["id"].startswith(prefix):
                continue
            cells = []
            for level in ("MVP", "V1", "V2"):
                c = m["levels"][level]
                text = str(c["text"]).replace("|", "\|")
                cells.append(f"{c['status']}：{text}")
            lines.append(f"| {m['id']} {m['name']} | " + " | ".join(cells) + " |")
        lines.append("")
    lines += [
        "## 边界",
        "",
        "- 本表是功能索引，不替代 `nf-tools.json`（op）、`app/schema`（结构）与测试证据。",
        "- `done` 必须有探针；`code` 必须挂测试；`author`/`bounded` 必须写原因/缺口。",
        "- 平台列在三端矩阵填实前不写 yes，避免把“有代码”误报成“三端可用”。",
        "",
    ]
    return "\n".join(lines)


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser()
    g = parser.add_mutually_exclusive_group(required=True)
    g.add_argument("--write", action="store_true")
    g.add_argument("--check", action="store_true")
    args = parser.parse_args(argv)
    text = build()
    if args.write:
        OUT.write_text(text, encoding="utf-8", newline="\n")
        print(f"wrote {OUT}")
        return 0
    if not OUT.is_file() or OUT.read_text(encoding="utf-8") != text:
        print(f"{OUT} 与注册表不一致；运行 python app/scripts/app_features_doc.py --write", file=sys.stderr)
        return 1
    print("APP_FEATURES.md is up to date")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
