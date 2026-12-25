import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
APP = ROOT / 'app' / 'windows' / 'src' / 'NFStudio.App'
FORBIDDEN = [r'\bSystem\.Text\.Json\b', r'\bJsonObject\b', r'\bJsonNode\b', r'\bJsonArray\b', r'\bJsonValue\b', r'\bJsonElement\b', r'\bJsonDocument\b', r'\bJsonSerializer\b', r'\bGetValue<', r'\.ToJsonString\(']

def _cs():
    return [p for p in APP.rglob('*.cs') if 'bin' not in p.parts and 'obj' not in p.parts]

def test_app_json_dom_is_zero_after_a02():
    hits = {}
    for p in _cs():
        text = p.read_text(encoding='utf-8')
        for pat in FORBIDDEN:
            n = len(re.findall(pat, text))
            if n:
                hits.setdefault(pat, []).append(f'{p.relative_to(ROOT)}:{n}')
    assert not hits, hits

def test_core_result_json_text_is_the_only_raw_json_display_boundary():
    hits = [str(p.relative_to(ROOT)) for p in _cs() if '.ToJsonString(' in p.read_text(encoding='utf-8')]
    assert hits == []
    core = (APP.parent / 'NFStudio.App.Core' / 'ResultJsonText.cs').read_text(encoding='utf-8')
    assert 'Compaction' not in core and 'Compact(' in core and 'CompactOr(' in core
