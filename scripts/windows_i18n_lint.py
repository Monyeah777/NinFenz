#!/usr/bin/env python3
"""I-02：硬编码 CJK lint（XAML 静态属性必须 x:Uid；xaml.cs 中文串走 ratchet 基线）。"""
from __future__ import annotations

import argparse
import json
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PAGES = ROOT / "app" / "windows" / "src" / "NFStudio.App" / "Pages"
BASELINE = ROOT / "results" / "app" / "WINDOWS_IADE_I18N_LINT_BASELINE-2026-12-24.json"
CJK = re.compile(r"[\u4e00-\u9fff]")
LITERAL = re.compile(r'"(?:[^"\\]|\\.)*"')
VISIBLE = {"Text", "Content", "Header", "PlaceholderText", "ToolTip"}


def scan() -> dict:
    untagged = []
    for p in sorted(PAGES.glob("*.xaml")):
        root = ET.fromstring(p.read_text(encoding="utf-8"))
        for el in root.iter():
            has_uid = any(k.split("}")[-1] == "Uid" for k in el.attrib)
            for k, v in el.attrib.items():
                name = k.split("}")[-1]
                visible = name in VISIBLE or name.endswith(".ToolTip")
                if visible and CJK.search(v) and not has_uid:
                    untagged.append(f"{p.name}:{el.tag.split('}')[-1]}:{name}")
    literals = 0
    for p in sorted(PAGES.glob("*.xaml.cs")):
        literals += sum(1 for m in LITERAL.finditer(p.read_text(encoding="utf-8", errors="ignore")) if CJK.search(m.group(0)))
    return {"schema": "nf-windows-i18n-lint-baseline/1", "xaml_untagged": untagged, "cjk_code_literals": literals}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--write", action="store_true")
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    cur = scan()
    if a.write:
        BASELINE.write_text(json.dumps(cur, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(json.dumps({k: (len(v) if isinstance(v, list) else v) for k, v in cur.items()}, ensure_ascii=False))
        return 0
    base = json.loads(BASELINE.read_text(encoding="utf-8"))
    ok = not cur["xaml_untagged"] and cur["cjk_code_literals"] <= base["cjk_code_literals"]
    print(json.dumps({"ok": ok, "xaml_untagged": len(cur["xaml_untagged"]), "cjk_code_literals": cur["cjk_code_literals"], "baseline_cjk_code_literals": base["cjk_code_literals"]}, ensure_ascii=False))
    if a.check and not ok:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
