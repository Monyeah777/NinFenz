"""nf sync CLI：目录/zip 同步包、状态、合并与冲突选择。"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from conftest import run_cli
from nf_app.canonical import canonical_bytes


def _write(path: Path, doc) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return path


def _draft(digest: str, blocks: list[dict]) -> dict:
    return {
        "kind": "draft",
        "id": "d_demo",
        "digest": digest,
        "payload": {"id": "d_demo", "blocks": blocks},
    }


def _payload_digest(payload: dict) -> str:
    return hashlib.sha256(canonical_bytes(payload)).hexdigest()


def test_sync_status_and_export_import_roundtrip(tmp_path: Path) -> None:
    payload = {"id": "d_demo", "blocks": [{"id": "b_01", "text": "hello"}]}
    digest = _payload_digest(payload)
    state = _write(tmp_path / "state.json", {
        "schema": "nf-sync-state/1",
        "device_id": "dev_a",
        "project_id": "p_demo",
        "base_digest": "",
        "last_bundle_id": "sb_01",
        "objects": {},
    })
    objects = _write(tmp_path / "objects.json", {"objects": [_draft(digest, payload["blocks"])]})
    status = run_cli("--json", "sync", "status", "--state", str(state), "--objects", str(objects), cwd=tmp_path)
    env = status.envelope()
    assert env["ok"] is True
    assert env["result"]["counts"]["added"] == 1

    request = _write(tmp_path / "export.json", {
        "project_id": "p_demo",
        "device_id": "dev_a",
        "created_at": "2026-12-07T00:00:00Z",
        "objects": [_draft(digest, payload["blocks"])],
        "state": json.loads(state.read_text(encoding="utf-8")),
    })
    bundle_dir = tmp_path / "bundle"
    exported = run_cli("--json", "sync", "export", "--input", str(request), "--out", str(bundle_dir), cwd=tmp_path)
    assert exported.envelope()["ok"] is True, exported.stdout
    assert (bundle_dir / "sync.json").is_file()
    assert (bundle_dir / "manifest.json").is_file()
    assert (bundle_dir / "objects" / digest).is_file()

    imported = run_cli("--json", "sync", "import", str(bundle_dir), cwd=tmp_path)
    env = imported.envelope()
    assert env["ok"] is True, imported.stdout
    assert env["result"]["objects"][0]["id"] == "d_demo"

    # zip 往返
    zip_path = tmp_path / "bundle.zip"
    exported = run_cli("--json", "sync", "export", "--input", str(request), "--out", str(zip_path), "--zip", cwd=tmp_path)
    assert exported.envelope()["ok"] is True, exported.stdout
    imported = run_cli("--json", "sync", "import", str(zip_path), cwd=tmp_path)
    assert imported.envelope()["ok"] is True, imported.stdout


def test_sync_import_rejects_tampered_object(tmp_path: Path) -> None:
    payload = {"id": "d_demo", "blocks": [{"id": "b_01", "text": "hello"}]}
    digest = _payload_digest(payload)
    request = _write(tmp_path / "export.json", {
        "project_id": "p_demo",
        "device_id": "dev_a",
        "created_at": "2026-12-07T00:00:00Z",
        "objects": [_draft(digest, payload["blocks"])],
    })
    bundle_dir = tmp_path / "bundle"
    assert run_cli("--json", "sync", "export", "--input", str(request), "--out", str(bundle_dir), cwd=tmp_path).returncode == 0
    (bundle_dir / "objects" / digest).write_bytes(b"tampered")
    result = run_cli("--json", "sync", "import", str(bundle_dir), cwd=tmp_path)
    assert result.returncode != 0
    env = result.json()
    assert env["error"]["code"] == "NF-E-002"


def test_sync_merge_and_resolve(tmp_path: Path) -> None:
    def obj(digest: str, text: str) -> dict:
        return _draft(digest, [{"id": "b_01", "text": text}])

    base = _write(tmp_path / "base.json", [obj("a" * 64, "B")])
    local = _write(tmp_path / "local.json", [obj("b" * 64, "L")])
    remote = _write(tmp_path / "remote.json", [obj("c" * 64, "R")])
    merged = tmp_path / "merged.json"
    out = run_cli(
        "--json", "sync", "merge",
        "--project-id", "p_demo",
        "--base", str(base), "--local", str(local), "--remote", str(remote),
        "--out", str(merged), cwd=tmp_path,
    )
    env = out.envelope()
    assert env["ok"] is True, out.stdout
    assert env["result"]["ok"] is False
    assert env["result"]["counts"]["conflicts"] == 1

    resolved = tmp_path / "resolved.json"
    out = run_cli(
        "--json", "sync", "resolve",
        "--project-id", "p_demo",
        "--base", str(base), "--local", str(local), "--remote", str(remote),
        "--choose", "draft:d_demo=remote",
        "--out", str(resolved), cwd=tmp_path,
    )
    env = out.envelope()
    assert env["ok"] is True, out.stdout
    assert env["result"]["ok"] is True
    assert env["result"]["objects"][0]["payload"]["blocks"][0]["text"] == "R"
