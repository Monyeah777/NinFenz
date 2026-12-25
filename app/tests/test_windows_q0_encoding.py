import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "app" / "gates"))
import run_gates  # noqa: E402


def test_q0_encoding_checks_tracked_sources_only():
    ok, detail, bad = run_gates.check_encoding()
    assert ok, (detail, bad)
    assert bad == []
