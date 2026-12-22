"""Windows WinUI XAML 合法性 + 页面可达性闸（纯静态、无依赖、可本地复跑）。"""

from __future__ import annotations

import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
APP = ROOT / "app" / "windows" / "src" / "NFStudio.App"
PAGES = APP / "Pages"
SRC = ROOT / "app" / "windows" / "src"


def _wiki_src_files():
    for p in SRC.rglob("*"):
        if p.is_file() and p.suffix in (".cs", ".xaml"):
            parts = p.as_posix().split("/")
            if "bin" in parts or "obj" in parts:
                continue
            yield p


def test_all_windows_xaml_are_well_formed() -> None:
    bad = []
    for p in sorted(SRC.rglob("*.xaml")):
        if not p.is_file():
            continue
        parts = p.as_posix().split("/")
        if "bin" in parts or "obj" in parts:
            continue
        try:
            ET.parse(p)
        except ET.ParseError as exc:
            bad.append(f"{p.relative_to(ROOT)}: {exc}")
    assert not bad, "XAML not well-formed:\n" + "\n".join(bad)


def test_all_page_classes_are_referenced_from_navigation() -> None:
    pages = sorted(p.stem for p in PAGES.glob("*.xaml"))
    assert len(pages) >= 82, f"页面扫描面异常：{len(pages)}"
    text = "\n".join(p.read_text(encoding="utf-8", errors="ignore") for p in _wiki_src_files())
    missing = [name for name in pages if f"typeof({name})" not in text]
    assert not missing, "页面没有 Navigate(typeof(...)) 引用（不可达）：" + ", ".join(missing)


def test_no_bare_less_than_in_xaml_attributes() -> None:
    import re
    bad = []
    for p in sorted(SRC.rglob("*.xaml")):
        parts = p.as_posix().split("/")
        if "bin" in parts or "obj" in parts:
            continue
        for i, line in enumerate(p.read_text(encoding="utf-8", errors="ignore").splitlines(), 1):
            for m in re.finditer(r'="[^"]*"', line):
                if "<" in m.group(0):
                    bad.append(f"{p.name}:{i}")
    assert not bad, "XAML 属性里有未转义 <：" + ", ".join(bad)
