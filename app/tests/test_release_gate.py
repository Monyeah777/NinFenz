"""发布门禁：哈希一致才允许 RC；篡改必须 fail-closed。"""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "app/scripts/release_gate.py"


def _manifest(tmp_path: Path, data: bytes) -> Path:
    artifact = tmp_path / "fixture.bin"
    artifact.write_bytes(data)
    doc = {
        "schema": "nf-release-artifacts/1",
        "files": [{
            "kind": "unknown",
            "name": artifact.name,
            "path": str(artifact),
            "size": len(data),
            "sha256": hashlib.sha256(data).hexdigest(),
        }],
    }
    path = tmp_path / "manifest.json"
    path.write_text(json.dumps(doc), encoding="utf-8")
    return path


def _run(manifest: Path):
    return subprocess.run(
        [sys.executable, str(SCRIPT), "--manifest", str(manifest), "--allow-unsigned"],
        cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8", errors="replace"
    )


def test_matching_hash_passes_rc(tmp_path):
    proc = _run(_manifest(tmp_path, b"abc"))
    assert proc.returncode == 0, proc.stdout + proc.stderr
    doc = json.loads(proc.stdout)
    assert doc["hashes_ok"] is True


def test_tampered_artifact_fails(tmp_path):
    manifest = _manifest(tmp_path, b"abc")
    (tmp_path / "fixture.bin").write_bytes(b"tampered")
    proc = _run(manifest)
    assert proc.returncode != 0
    doc = json.loads(proc.stdout)
    assert doc["hashes_ok"] is False
