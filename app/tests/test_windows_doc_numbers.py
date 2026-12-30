"""Windows README 数字不走样：页数/命令必须与代码一致。"""

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
README = ROOT / "app" / "windows" / "README.md"
BASELINE = ROOT / "results" / "app" / "WINDOWS_IADE_QUALITY_BASELINE-2026-12-23.json"


def test_readme_page_count_matches_code() -> None:
    text = README.read_text(encoding="utf-8")
    base = json.loads(BASELINE.read_text(encoding="utf-8"))
    pages = base["metrics"]["ui"]["pages"]
    assert pages == 83
    assert f"{pages} 页" in text
    assert "33 页" not in text, "README 还有旧的 33 页"


def test_readme_has_current_smoke_name_not_removed_ones() -> None:
    text = README.read_text(encoding="utf-8")
    assert "NFStudio.UiSmoke" in text
    assert "WorkbenchSmoke" not in text
    assert "test_windows_internal_quality_ratchet.py" in text

