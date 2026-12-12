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


def test_release_dir_manifest_detects_tree_change(tmp_path: Path) -> None:
    """原生未打包发布（绿色目录）：整棵树进摘要，改任一文件或路径都要报红。"""
    dist = tmp_path / "dist"
    dist.mkdir()
    (dist / "NFStudio.App.exe").write_bytes(b"exe-bytes")
    (dist / "core.dll").write_bytes(b"dll-bytes")
    out = tmp_path / "release-dir.json"
    proc = subprocess.run(
        [sys.executable, str(ROOT / "app/scripts/release_artifacts.py"), "--dir", str(dist), "--out", str(out)],
        cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=False,
    )
    assert proc.returncode == 0, proc.stderr
    doc = json.loads(out.read_text(encoding="utf-8"))
    row = doc["files"][0]
    assert row["kind"] == "dir"
    assert row["size"] == len(b"exe-bytes") + len(b"dll-bytes")
    ok = subprocess.run(
        [sys.executable, str(ROOT / "app/scripts/release_artifacts.py"), "--out", str(out), "--check"],
        cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=False,
    )
    assert ok.returncode == 0, ok.stderr
    (dist / "core.dll").write_bytes(b"dll-changed")
    bad = subprocess.run(
        [sys.executable, str(ROOT / "app/scripts/release_artifacts.py"), "--out", str(out), "--check"],
        cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=False,
    )
    assert bad.returncode != 0
