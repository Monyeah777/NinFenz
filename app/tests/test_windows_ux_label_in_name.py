"""Label in Name for OrderParamFieldView controls: spoken name must include the visible label."""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PAGE = ROOT / "app" / "windows" / "src" / "NFStudio.App" / "Pages" / "UiSurfaceBinder.cs"


def test_param_form_automation_name_uses_visible_label_not_internal_name() -> None:
    src = PAGE.read_text(encoding="utf-8")
    block = src.split("internal static class UiFormBinder", 1)[1]
    assert "AutomationProperties.SetName(ctl, field.Name);" not in block
    assert "string.IsNullOrWhiteSpace(field.Label) ? field.Name : field.Label" in block
    assert "AutomationProperties.SetLabeledBy(ctl, label);" in block
    assert "AutomationProperties.SetAutomationId(ctl, \"ParamField_\" + field.Name);" in block
    assert "store[field.Name] = ctl;" in block
