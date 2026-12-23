"""Phase0.3：主 nf CLI 对 nf_app.cli 注册顶层命令的同进程转发（V7 入口统一）。

锁定：仅 nf 不拥有的 nf_app 顶层转发；参数/stdout/退出码原样；nf 既有命令（含 overlap 的
agent/assemble/diff/impact/import）仍归 nf 自己的 argparse 面；未知命令仍 invalid choice exit 2。
"""
from __future__ import annotations

import json
import subprocess
import sys

from conftest import REPO


def _nf(*args: str, timeout: int = 120):
    return subprocess.run(
        [sys.executable, "-X", "utf8", str(REPO / "scripts" / "nf.py"), *args],
        cwd=str(REPO), capture_output=True, text=True, encoding="utf-8",
        errors="replace", timeout=timeout,
    )


def test_nf_forwards_v7_help_for_three_representative_families() -> None:
    for top in ("production-template", "schema-gen", "plugin-debug"):
        r = _nf(top, "--help")
        assert r.returncode == 0, (top, r.returncode, r.stderr[:500])
        assert "usage: nf-app" in r.stdout, (top, r.stdout[:200])
        assert "invalid choice" not in (r.stderr or ""), (top, r.stderr[:300])


def test_nf_forwards_json_command_stdout_and_exit_code() -> None:
    ok = _nf("--json", "plugin-debug", "capabilities")
    assert ok.returncode == 0, ok.stderr[:500]
    body = json.loads(ok.stdout.strip())
    assert body["ok"] is True and body["result"]["schema"] == "nf-plugin-debug-capabilities/1"
    assert body["result"]["count"] == 6
    assert {c["capability"] for c in body["result"]["capabilities"]} == {
        "adapter.validate-package", "collection.filter", "debug.echo",
        "json.canonicalize", "schema-gen.validate", "text.stats",
    }
    assert len(ok.stdout.strip().splitlines()) == 1
    # 退出码透传：nf_app 的用法错误（缺 --id）→ rc=2 且 stdout 仍是 JSON 信封
    bad = _nf("--json", "production-template", "show")
    assert bad.returncode == 2, (bad.returncode, bad.stdout[:300])
    err = json.loads(bad.stdout.strip())
    assert err["ok"] is False and err["exit"] == 2 and err["error"]["code"] == "NF-E-003"


def test_nf_forward_consumes_engine_option_and_keeps_leading_json() -> None:
    r = _nf("--engine", "python", "--json", "plugin-debug", "capabilities")
    assert r.returncode == 0, r.stderr[:500]
    assert json.loads(r.stdout.strip())["ok"] is True


def test_nf_existing_commands_still_win_and_unknown_stays_invalid() -> None:
    ver = _nf("--version")
    assert ver.returncode == 0 and ver.stdout.strip().startswith("nf ")
    legacy = _nf("stats", "--help")
    assert "usage: nf stats" in legacy.stdout, legacy.stdout[:200]
    overlap = _nf("agent", "--help")
    # agent 是 nf 与 nf_app 同名命令：必须仍由 nf 自己的 argparse 面处理
    assert "usage: nf agent" in overlap.stdout, overlap.stdout[:300]
    assert "nf-app agent" not in overlap.stdout
    for bad in ("definitely-not-a-command", "production-template-typo"):
        r = _nf(bad, "--help")
        assert r.returncode == 2 and "invalid choice" in (r.stderr or ""), (bad, r.returncode, r.stderr[:200])


def test_nf_forwards_non_v7_nf_app_owned_command_too() -> None:
    r = _nf("capability-index", "--help")
    assert r.returncode == 0, r.stderr[:400]
    assert "usage: nf-app capability-index" in r.stdout
