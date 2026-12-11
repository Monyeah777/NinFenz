#!/usr/bin/env python3
"""生成/校验三端能力矩阵（nf-app-platforms/1）。

当前基线只根据仓库已有 evidence/测试标 partial；没有平台原生工程时标 none。
不使用 unknown；full 必须有 evidence。
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
FEATURES = ROOT / "app/fixtures/app/features.json"
NATIVE = ROOT / "app/fixtures/app/native_evidence.json"
FULL = ROOT / "app/fixtures/app/native_full.json"
OUT = ROOT / "app/fixtures/app/platforms.json"
DOC = ROOT / "app/docs/PLATFORM_MATRIX.md"
SCHEMA = "nf-app-platforms/1"
LEVELS = ("MVP", "V1", "V2")
# 0.4.0 计划的 Android 基线。桌面 2× 以该基线为分母，避免 Android 后续增长
# 把 2× 推过矩阵上限（38 模块 × 7 分 = 266）而永久不可达。
ANDROID_BASELINE = 133.0
DESKTOP_REQUIRED = 2 * ANDROID_BASELINE
# 2026-12-11 作者调整 2× 验收：1.0 前用“模块数 + 总分”双门槛，
# 266 保留为 1.0 最终目标；不把 266 当当前唯一门禁。
FULL_REQUIRED = 30
SCORE_REQUIRED = 240.0


def has_android(module: dict) -> bool:
    for level in module.get("levels", {}).values():
        for path in level.get("tests", []) + level.get("evidence", []):
            if "/android/" in path or path.startswith("app/android/"):
                return True
    return False


def evidence(module: dict) -> list[str]:
    seen: list[str] = []
    for level in module.get("levels", {}).values():
        for path in level.get("evidence", []) + level.get("tests", []):
            if isinstance(path, str) and path not in seen:
                seen.append(path)
    return sorted(seen)


def build() -> dict:
    source = json.loads(FEATURES.read_text(encoding="utf-8"))
    native = json.loads(NATIVE.read_text(encoding="utf-8")) if NATIVE.is_file() else {}
    full = json.loads(FULL.read_text(encoding="utf-8")) if FULL.is_file() else {}
    modules = []
    for m in source["modules"]:
        current_android = "partial" if has_android(m) else "none"
        evidence_paths = evidence(m)
        win_paths = [p for p in native.get("windows", {}).get(m["id"], []) if (ROOT / p).exists()]
        mac_paths = [p for p in native.get("macos", {}).get(m["id"], []) if (ROOT / p).exists()]
        current_windows = "partial" if win_paths else "none"
        current_macos = "partial" if mac_paths else "none"
        levels = {}
        for name in LEVELS:
            def platform_status(platform: str, fallback: str) -> str:
                paths = full.get(platform, {}).get(m["id"], {}).get(name, [])
                return "full" if paths and all((ROOT / p).exists() for p in paths) else fallback
            full_paths = []
            for platform in ("windows", "macos"):
                full_paths.extend(full.get(platform, {}).get(m["id"], {}).get(name, []))
            levels[name] = {
                "android": current_android,
                "windows": platform_status("windows", current_windows),
                "macos": platform_status("macos", current_macos),
                "cli": "none",
                "evidence": sorted(set(evidence_paths + win_paths + mac_paths + full_paths)),
            }
        modules.append({
            "id": m["id"],
            "levels": levels,
            "target": {
                "android": "full" if current_android != "none" else "partial",
                "windows": "full",
                "macos": "full",
                "cli": "partial",
            },
        })
    modules.sort(key=lambda m: (m["id"][0], int(m["id"][1:])))
    return {
        "schema": SCHEMA,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "source": "app/fixtures/app/features.json",
        "modules": modules,
    }


def score(doc: dict, platform: str) -> float:
    value = 0.0
    weights = {"MVP": 1, "V1": 2, "V2": 4}
    for m in doc["modules"]:
        for level, weight in weights.items():
            status = m["levels"][level][platform]
            if status == "full":
                value += weight
            elif status == "partial":
                value += weight * 0.5
    return value


def full_count(doc: dict, platform: str) -> int:
    return sum(1 for m in doc["modules"] if all(m["levels"][level][platform] == "full" for level in LEVELS))


def render_doc(doc: dict) -> str:
    lines = [
        "# NF 三端能力矩阵（生成物）",
        "",
        "> 真源：`app/fixtures/app/platforms.json`；生成器：`app/scripts/app_platforms.py`。不要手改。",
        "> 当前基线：`partial` 表示有 Android evidence/测试但未做平台验收；`none` 表示无实现；`full` 必须带 evidence。",
        "",
        "| 模块 | MVP | V1 | V2 | 目标 |",
        "|---|---|---|---|---|",
    ]
    for m in doc["modules"]:
        def cell(level: str) -> str:
            row = m["levels"][level]
            return f"Android {row['android']} / Win {row['windows']} / Mac {row['macos']}"
        t = m["target"]
        lines.append(f"| {m['id']} | {cell('MVP')} | {cell('V1')} | {cell('V2')} | Win {t['windows']} / Mac {t['macos']} / Android {t['android']} |")
    lines += [
        "",
        "## 分数",
        "",
        f"- Android: `{score(doc, 'android'):.1f}`",
        f"- Windows: `{score(doc, 'windows'):.1f}`",
        f"- macOS: `{score(doc, 'macos'):.1f}`",
        "",
        f"1.0 前验收（ADR-APP-027）：Windows/macOS 各自 `full` 模块数 >= {FULL_REQUIRED} 且总分 >= {SCORE_REQUIRED:.1f}；"
        f"1.0 最终目标仍为 `{DESKTOP_REQUIRED:.1f}`（2× 0.4.0 Android 基线 {ANDROID_BASELINE:.1f}）。",
        f"当前 full 模块：Win {full_count(doc, 'windows')}/38，Mac {full_count(doc, 'macos')}/38；矩阵上限 266。",
        "",
    ]
    return "\n".join(lines)


def validate(doc: dict) -> list[str]:
    errors = []
    if doc.get("schema") != SCHEMA:
        errors.append("schema 不是 nf-app-platforms/1")
    modules = doc.get("modules", [])
    if len(modules) != 38:
        errors.append(f"模块数 {len(modules)} != 38")
    ids = [m.get("id") for m in modules]
    if len(set(ids)) != len(ids):
        errors.append("模块 id 重复")
    for m in modules:
        for level in LEVELS:
            row = m.get("levels", {}).get(level, {})
            for platform in ("android", "windows", "macos", "cli"):
                if row.get(platform) not in ("full", "partial", "none"):
                    errors.append(f"{m.get('id')}/{level}/{platform} 非合法状态")
                if row.get(platform) == "full" and not row.get("evidence"):
                    errors.append(f"{m.get('id')}/{level}/{platform} full 缺 evidence")
    return errors


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--write", action="store_true")
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--score", action="store_true")
    parser.add_argument("--gate", action="store_true")
    parser.add_argument("--gate-final", action="store_true")
    args = parser.parse_args()
    doc = build()
    errors = validate(doc)
    if errors:
        print("\n".join(errors), file=sys.stderr)
        return 1
    if args.write:
        OUT.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
        DOC.write_text(render_doc(doc), encoding="utf-8", newline="\n")
        print(f"wrote {OUT} and {DOC}")
    if args.check:
        if not OUT.is_file():
            print(f"缺少 {OUT}；先运行 --write", file=sys.stderr)
            return 1
        current = json.loads(OUT.read_text(encoding="utf-8"))
        if validate(current):
            print("\n".join(validate(current)), file=sys.stderr)
            return 1
        # generated_at 允许漂移；其余必须一致
        a = {k: v for k, v in doc.items() if k != "generated_at"}
        b = {k: v for k, v in current.items() if k != "generated_at"}
        if a != b:
            print(f"{OUT} 与真源不一致；运行 python app/scripts/app_platforms.py --write", file=sys.stderr)
            return 1
        print(f"ok: {OUT}")
    if args.score:
        print("android=%.1f windows=%.1f macos=%.1f required=%.1f" % (
            score(doc, "android"), score(doc, "windows"), score(doc, "macos"), DESKTOP_REQUIRED))
    if args.gate:
        windows = score(doc, "windows")
        macos = score(doc, "macos")
        win_full = full_count(doc, "windows")
        mac_full = full_count(doc, "macos")
        if win_full < FULL_REQUIRED or mac_full < FULL_REQUIRED or windows < SCORE_REQUIRED or macos < SCORE_REQUIRED:
            print(
                f"1.0 前双门槛未达：Win full={win_full}/38 score={windows:.1f}; "
                f"Mac full={mac_full}/38 score={macos:.1f}; required full>={FULL_REQUIRED}, score>={SCORE_REQUIRED:.1f}",
                file=sys.stderr,
            )
            return 1
        print(f"ok: 1.0 前双门槛达 full>={FULL_REQUIRED}, score>={SCORE_REQUIRED:.1f}")
    if args.gate_final:
        windows = score(doc, "windows")
        macos = score(doc, "macos")
        if windows < DESKTOP_REQUIRED or macos < DESKTOP_REQUIRED:
            print(f"1.0 最终 2× 未达：windows={windows:.1f} macos={macos:.1f} required={DESKTOP_REQUIRED:.1f}", file=sys.stderr)
            return 1
        print(f"ok: 1.0 最终 2× 达 {DESKTOP_REQUIRED:.1f}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
