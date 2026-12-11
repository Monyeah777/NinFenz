"""发布产物清单：写入后可校验；字节变化必须报红。"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_release_artifact_manifest_roundtrip(tmp_path: Path) -> None:
    apk = tmp_path / "app.apk"
    apk.write_bytes(b"apk-bytes")
    out = tmp_path / "release.json"
    proc = subprocess.run(
        [sys.executable, str(ROOT / "app/scripts/release_artifacts.py"), "--apk", str(apk), "--out", str(out)],
        cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=False,
    )
    assert proc.returncode == 0, proc.stderr
    doc = json.loads(out.read_text(encoding="utf-8"))
    assert doc["schema"] == "nf-release-artifacts/1"
    assert doc["files"][0]["size"] == 9
    check = subprocess.run(
        [sys.executable, str(ROOT / "app/scripts/release_artifacts.py"), "--out", str(out), "--check"],
        cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=False,
    )
    assert check.returncode == 0, check.stderr
    apk.write_bytes(b"changed")
    check = subprocess.run(
        [sys.executable, str(ROOT / "app/scripts/release_artifacts.py"), "--out", str(out), "--check"],
        cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=False,
    )
    assert check.returncode != 0
