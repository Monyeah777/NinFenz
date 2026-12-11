#!/usr/bin/env python3
"""生成 App 功能注册表（38 模块 × MVP/V1/V2）。

真源：`app/fixtures/v4/extensions.json`（38 模块/114 格，含 text/status/accept/probes/tests/missing）。
本脚本只做归一化与索引，不新增功能结论；`--check` 用于 CI 防止注册表漂移。

用法：
  python app/scripts/app_features.py --write
  python app/scripts/app_features.py --check
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / "app/fixtures/v4/extensions.json"
OUT = ROOT / "app/fixtures/app/features.json"

SCHEMA = "nf-app-features/1"
LEVELS = ("MVP", "V1", "V2")
STATUSES = ("done", "code", "bounded", "author", "todo", "out", "failed")

# v1/v4 的显示名；id 是稳定键，name 只用于文档/导航。
NAMES = {
    "A1": "捕获",
    "A2": "起稿",
    "A3": "大纲",
    "A4": "编辑器",
    "A5": "行内 AI",
    "A6": "素材",
    "A7": "风格",
    "A8": "配方",
    "A9": "版本",
    "A10": "多语言",
    "A11": "富块",
    "A12": "查找替换",
    "B1": "一键装配",
    "B2": "填槽",
    "B3": "局部重算",
    "B4": "变体",
    "B5": "系列",
    "B6": "合并",
    "B7": "质量",
    "B8": "路由",
    "B9": "看板",
    "B10": "交付预设",
    "C1": "首页",
    "C2": "模式",
    "C3": "模板",
    "C4": "阅读",
    "C5": "库",
    "C6": "分享",
    "C7": "导出",
    "C8": "命令",
    "C9": "离线",
    "C10": "引导",
    "D1": "Agent",
    "D2": "搜索",
    "D3": "性能",
    "D4": "数据",
    "D5": "a11y",
    "D6": "安全",
}

ALIASES = {
    "A1": ["快速捕获", "采集"],
    "A2": ["一键起稿", "快速起稿"],
    "A3": ["大纲板", "结构"],
    "A4": ["块编辑器", "正文编辑"],
    "A5": ["局部 AI", "行内建议"],
    "A6": ["素材库", "资产库"],
    "A7": ["风格档案", "术语"],
    "A8": ["配方库", "Recipe"],
    "A9": ["版本对比", "历史"],
    "A10": ["多语", "双语"],
    "A11": ["排版", "打印"],
    "A12": ["查找", "替换"],
    "B1": ["装配", "交付"],
    "B2": ["槽位", "填槽"],
    "B3": ["局部重生成", "节重算"],
    "B4": ["多形态", "变体"],
    "B5": ["批量", "系列"],
    "B6": ["合并", "续写"],
    "B7": ["质检", "质量门"],
    "B8": ["模型路由", "AI 路由"],
    "B9": ["任务看板", "Jobs"],
    "B10": ["交付包", "预设"],
    "C1": ["主页", "Home"],
    "C2": ["快速/工作室", "模式"],
    "C3": ["模板库", "Template"],
    "C4": ["阅读器", "Reader"],
    "C5": ["统一库", "Library"],
    "C6": ["分享卡", "Share"],
    "C7": ["导出中心", "Export"],
    "C8": ["命令面板", "Palette"],
    "C9": ["便携", "Portable"],
    "C10": ["引导", "Guide"],
    "D1": ["Agent 计划", "工具"],
    "D2": ["全文搜索", "Search"],
    "D3": ["性能预算", "Perf"],
    "D4": ["数据迁移", "Schema"],
    "D5": ["无障碍", "A11y"],
    "D6": ["隐私", "Security"],
}

# P0 只登记“未映射”，P1 由三端能力矩阵填实；不允许用猜测填 yes/no。
PLATFORMS = {"android": "unknown", "windows": "unknown", "macos": "unknown", "cli": "unknown"}


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _normalize_level(level: str, raw: dict) -> dict:
    status = str(raw.get("status", "todo"))
    if status not in STATUSES:
        raise ValueError(f"{level}: 未知 status {status!r}")
    out = {
        "status": status,
        "text": str(raw.get("text", "")),
        "accept": str(raw.get("accept", "")),
        "probes": list(raw.get("probes") or []),
        "tests": list(raw.get("tests") or []),
        "missing": list(raw.get("missing") or []),
    }
    if raw.get("author"):
        out["author"] = str(raw["author"])
    if raw.get("out"):
        out["out"] = str(raw["out"])
    return out


def build() -> dict:
    source = json.loads(SOURCE.read_text(encoding="utf-8"))
    modules = []
    counts = {s: 0 for s in STATUSES}
    for module in source.get("modules", []):
        mid = str(module.get("id", ""))
        if mid not in NAMES:
            raise ValueError(f"未登记功能名: {mid}")
        levels = module.get("levels") or {}
        norm_levels = {}
        for level in LEVELS:
            if level not in levels:
                raise ValueError(f"{mid}: 缺 {level}")
            norm = _normalize_level(level, levels[level])
            counts[norm["status"]] += 1
            norm_levels[level] = norm
        modules.append({
            "id": mid,
            "name": NAMES[mid],
            "aliases": ALIASES.get(mid, []),
            "story": str(module.get("story", "")),
            "data": str(module.get("data", "")),
            "evidence": list(module.get("evidence") or []),
            "platforms": dict(PLATFORMS),
            "mapping_status": "unmapped",
            "routes": [],
            "ops": [],
            "levels": norm_levels,
        })
    if len(modules) != 38:
        raise ValueError(f"模块数应为 38，实际 {len(modules)}")
    if sum(counts.values()) != 114:
        raise ValueError(f"格数应为 114，实际 {sum(counts.values())}")
    return {
        "schema": SCHEMA,
        "source": "app/fixtures/v4/extensions.json",
        "source_sha256": _sha256(SOURCE),
        "generated_by": "app/scripts/app_features.py",
        "levels": list(LEVELS),
        "modules": modules,
        "summary": {"modules": len(modules), "cells": sum(counts.values()), **counts},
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
        print(f"wrote {OUT} ({doc['summary']['modules']} modules / {doc['summary']['cells']} cells)")
        return 0
    if not OUT.is_file():
        print(f"missing {OUT}; run --write", file=sys.stderr)
        return 1
    current = OUT.read_text(encoding="utf-8")
    if current != text:
        print(f"{OUT} 与真源不一致；运行 python app/scripts/app_features.py --write", file=sys.stderr)
        return 1
    print("features registry is up to date")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
