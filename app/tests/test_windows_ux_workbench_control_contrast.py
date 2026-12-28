"""F3: Workbench WbTopButton boundary must meet WCAG non-text contrast (3:1) on all its theme surfaces."""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
XAML = ROOT / "app" / "windows" / "src" / "NFStudio.App" / "Pages" / "WorkbenchPage.xaml"


def _lum(hex_color: str) -> float:
    def chan(i: int) -> float:
        c = int(hex_color[i:i + 2], 16) / 255.0
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    return 0.2126 * chan(1) + 0.7152 * chan(3) + 0.0722 * chan(5)


def _contrast(a: str, b: str) -> float:
    hi, lo = sorted((_lum(a), _lum(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


def test_workbench_top_button_boundary_meets_non_text_contrast() -> None:
    src = XAML.read_text(encoding="utf-8")
    assert 'Setter Property="BorderBrush" Value="{ThemeResource WbControlOutline}"' in src
    for theme in ("Light", "Dark"):
        block = re.search(r'<ResourceDictionary x:Key="' + theme + r'">(.*?)</ResourceDictionary>', src, re.S).group(1)
        colors = dict(re.findall(r'<SolidColorBrush x:Key="([^"]+)" Color="(#[0-9A-Fa-f]{6})" />', block))
        outline = colors["WbControlOutline"]
        for surface in ("WbSurface", "WbSurfaceCard", "WbSurfaceVariant"):
            assert _contrast(outline, colors[surface]) >= 3.0, (theme, surface, outline, colors[surface])
