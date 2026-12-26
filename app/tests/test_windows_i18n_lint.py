"""I-02: hardcoded CJK lint gate (XAML must be x:Uid; code-behind literals ratchet)."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BASELINE = ROOT / "results" / "app" / "WINDOWS_IADE_I18N_LINT_BASELINE-2026-12-24.json"


def test_cjk_lint_check_passes_and_xaml_is_fully_owned() -> None:
    base = json.loads(BASELINE.read_text(encoding="utf-8"))
    assert base["xaml_untagged"] == []
    assert base["cjk_code_literals"] == 0, "i18n 收口后 code-behind CJK 字面量基线必须是 0（只许降）"
    p = subprocess.run([sys.executable, str(ROOT / "scripts" / "windows_i18n_lint.py"), "--check"], cwd=str(ROOT), capture_output=True, text=True, timeout=120)
    assert p.returncode == 0, p.stdout + p.stderr
    out = json.loads(p.stdout.strip().splitlines()[-1])
    assert out["ok"] is True and out["xaml_untagged"] == 0 and out["cjk_code_literals"] == 0


def _lum(hex6: str) -> float:
    v = [int(hex6[i:i + 2], 16) / 255 for i in (0, 2, 4)]
    v = [x / 12.92 if x <= 0.03928 else ((x + 0.055) / 1.055) ** 2.4 for x in v]
    return 0.2126 * v[0] + 0.7152 * v[1] + 0.0722 * v[2]


def _ratio(fg: str, bg: str) -> float:
    a, b = _lum(fg), _lum(bg)
    return (max(a, b) + 0.05) / (min(a, b) + 0.05)


def test_workbench_theme_palette_meets_wcag_aa_contrast() -> None:
    import re
    xaml = (ROOT / "app" / "windows" / "src" / "NFStudio.App" / "Pages" / "WorkbenchPage.xaml").read_text(encoding="utf-8")
    palettes = {}
    for theme in ("Light", "Dark"):
        block = xaml.split(f'x:Key="{theme}">', 1)[1].split("</ResourceDictionary>", 1)[0]
        palettes[theme] = dict(re.findall(r'x:Key="(Wb\w+)" Color="#([0-9A-Fa-f]{6})"', block))
    pairs = [("WbText", "WbSurface"), ("WbSecondary", "WbSurface"), ("WbText", "WbSurfaceCard"),
             ("WbSecondary", "WbSurfaceCard"), ("WbText", "WbSurfaceVariant"), ("WbSecondary", "WbSurfaceVariant"),
             ("WbInkText", "WbInk")]
    bad = []
    for theme, pal in palettes.items():
        for fg, bg in pairs:
            r = _ratio(pal[fg], pal[bg])
            if r < 4.5:
                bad.append(f"{theme}:{fg}/{bg}={r:.2f}")
    assert not bad, "WCAG AA contrast fail: " + ", ".join(bad)
