"""F2: the 620px template field must shrink on narrow windows instead of using a fixed Width."""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
XAML = ROOT / "app" / "windows" / "src" / "NFStudio.App" / "Pages" / "DatasetPage.xaml"


def test_binding_template_field_is_responsive() -> None:
    line = next(l for l in XAML.read_text(encoding="utf-8").splitlines() if 'x:Name="BindingTemplateBox"' in l)
    assert 'MaxWidth="620"' in line
    assert 'Width="620"' not in line.replace('MaxWidth="620"', '')
    assert 'HorizontalAlignment="Stretch"' in line
