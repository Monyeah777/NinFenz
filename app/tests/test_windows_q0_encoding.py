import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "app" / "gates"))
import run_gates  # noqa: E402


def test_q0_encoding_checks_tracked_sources_only():
    ok, detail, bad = run_gates.check_encoding()
    assert ok, (detail, bad)
    assert bad == []


def test_encoding_does_not_traverse_untracked_builds(monkeypatch, tmp_path):
    monkeypatch.setattr(run_gates, "ROOT", tmp_path)
    monkeypatch.setattr(run_gates, "APP", tmp_path / "app")
    path = tmp_path / "app" / "source.py"
    path.parent.mkdir()
    path.write_bytes(b"print(1)\r\n")
    (path.parent / "other.py").write_bytes(b"untracked\r\n")
    monkeypatch.setattr(run_gates, "_tracked_app_files", lambda: {"app/source.py"})
    def no_walk(_):
        raise AssertionError("tracked check must not walk build outputs")
    monkeypatch.setattr(run_gates, "_source_files", no_walk)
    ok, _, bad = run_gates.check_encoding()
    assert not ok and bad == ["app/source.py: CRLF"]


def test_machine_path_scan_prunes_target(monkeypatch, tmp_path):
    monkeypatch.setattr(run_gates, "ROOT", tmp_path)
    source = tmp_path / "app" / "core"
    ignored = source / "target" / "release"
    ignored.mkdir(parents=True)
    (ignored / "artifact.txt").write_text("D:/NinFenz/data/example", encoding="utf-8")
    (source / "source.rs").write_text("D:/NinFenz/data/example", encoding="utf-8")
    ok, _, bad = run_gates.check_no_machine_paths()
    assert not ok and bad == ["app/core/source.rs:1"]
