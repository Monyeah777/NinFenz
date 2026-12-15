"""`nf cap` 命令面：注册表与授权判定（D3）。

判据：能力清单来自核心注册表（不手写）；未授权是 exit 1 + NF-AUTH-001，而不是崩溃或静默放行。
"""

from __future__ import annotations

import json
from pathlib import Path

from conftest import run_cli


def _grant(tmp_path: Path, granted: list[str], denied: list[str] | None = None) -> Path:
    doc = {
        "schema": "nf-capability-grant/1",
        "session": "s-1",
        "actor": {"kind": "human", "id": "author"},
        "granted": granted,
        "denied": denied or [],
    }
    path = tmp_path / "grant.json"
    path.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    return path


def test_cap_list_reports_registry(core) -> None:
    res = run_cli("cap", "list", "--json")
    env = res.envelope()
    assert env["exit"] == 0
    result = env["result"]
    assert result["version"].startswith("cap-v")
    assert "run" in result["capabilities"] and "export" in result["capabilities"]
    assert any(o["op"] == "assemble-run" and o["capability"] == "run" for o in result["ops"])
    assert result["registry_digest"] and result["registry_version"]
    assert result["entries"]
    assert "assemble-run" in result["risk_views"]["write"]
    assert "assemble-run" in result["risk_views"]["authorization_required"]
    assert "assemble-run" in result["risk_views"]["consent_required"]
    assert "canonical" in result["risk_views"]["read"]


def test_cap_check_allows_when_granted(core, tmp_path) -> None:
    grant = _grant(tmp_path, ["export"])
    res = run_cli("cap", "check", "--grant", str(grant), "--capability", "export", "--json")
    env = res.envelope()
    assert env["exit"] == 0
    assert env["result"]["allowed"] is True


def test_cap_check_denies_by_default(core, tmp_path) -> None:
    grant = _grant(tmp_path, [])
    res = run_cli("cap", "check", "--grant", str(grant), "--capability", "export", "--json")
    assert res.returncode == 1
    env = res.json()
    assert env["ok"] is False and env["error"]["code"] == "NF-AUTH-001"


def test_cap_check_deny_beats_grant(core, tmp_path) -> None:
    grant = _grant(tmp_path, ["export"], ["export"])
    res = run_cli("cap", "check", "--grant", str(grant), "--capability", "export", "--json")
    assert res.returncode == 1
    assert res.json()["error"]["code"] == "NF-AUTH-001"


def test_cap_check_rejects_unknown_capability(core, tmp_path) -> None:
    grant = _grant(tmp_path, ["*"])
    res = run_cli("cap", "check", "--grant", str(grant), "--capability", "root-shell", "--json")
    assert res.returncode == 2
    assert res.json()["error"]["code"] == "NF-E-003"


def test_cap_check_rejects_broken_grant_file(core, tmp_path) -> None:
    bad = tmp_path / "bad.json"
    bad.write_text("{not json", encoding="utf-8")
    res = run_cli("cap", "check", "--grant", str(bad), "--capability", "export", "--json")
    # 授权文件不是合法 JSON 属于「输入不合契约」，按 error_codes.json 是 NF-E-002 exit 3
    assert res.returncode == 3
    assert res.json()["error"]["code"] == "NF-E-002"
