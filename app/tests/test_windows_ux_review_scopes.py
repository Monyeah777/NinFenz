"""The Windows inspector and write confirmations must follow actual, named page controls."""
from pathlib import Path
import re
import xml.etree.ElementTree as ET


PAGES = Path(__file__).resolve().parents[1] / "windows/src/NFStudio.App/Pages"
NAME = "{http://schemas.microsoft.com/winfx/2006/xaml}Name"


def controls(page):
    root = ET.parse(PAGES / f"{page}.xaml").getroot()
    return {node.get(NAME): node.tag.split("}")[-1] for node in root.iter() if node.get(NAME)}


def test_review_allowlist_resolves_for_every_page():
    source = (PAGES / "ReviewTargets.cs").read_text(encoding="utf-8")
    rows = re.findall(r' nameof\((\w+Page)\) => "([^"]+)"', source)
    assert {name for name, _ in rows} == {file.stem for file in PAGES.glob("*Page.xaml")}
    for page, targets in rows:
        names = controls(page)
        assert len(targets.split()) == len(set(targets.split()))
        for key in targets.split():
            assert names.get(key) in {"TextBlock", "TextBox", "ListView", "ListBox"}, (page, key)
            assert key not in {"AiKeyBox", "RawConfigBox", "ProviderConfigBox", "InputPassword"}


def test_confirmation_rules_resolve_and_do_not_rearm_other_confirmations():
    source = (PAGES / "PageConsent.cs").read_text(encoding="utf-8")
    rules = re.findall(r'\[nameof\((\w+Page)\)\] = new\[\] \{ (.*?) \}', source)
    seen = set()
    for page, encoded in rules:
        names = controls(page)
        for rule in re.findall('"([^"]+)"', encoded):
            check, *inputs = rule.split()
            assert inputs and names.get(check) == "CheckBox"
            assert (page, check) not in seen
            seen.add((page, check))
            for key in inputs:
                assert key != check and names.get(key) in {"TextBox", "ComboBox", "ListView", "ListBox", "CheckBox"}, (page, key)
    for file in PAGES.glob("*Page.xaml"):
        for key, kind in controls(file.stem).items():
            if kind == "CheckBox" and ("Confirm" in key or key == "OverwriteBox"):
                assert (file.stem, key) in seen

