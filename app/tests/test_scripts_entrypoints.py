"""开发工具脚本的入口 smoke：脚本必须在可执行面被真跑一次（孤儿棘轮）。

为什么（第 141 轮棘轮）：scripts/ 下新增件若没有任何测试/脚本/打包面指向，就没人
知道它还能不能起来。本件只做入口级 smoke——不连真机、不碰私钥：
- device_acceptance / device_api：--help 能起、打印 usage（真机验收另需设备，见其 docstring）；
- issue_license：--self-test（RFC8032 向量 + 往返 + 篡改拒绝，纯标准库）。
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _run(script: str, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(ROOT / "scripts" / script), *args],
        cwd=str(ROOT), capture_output=True, text=True,
        encoding="utf-8", errors="replace", timeout=120,
    )


def test_device_scripts_expose_usage() -> None:
    for script in ("device_acceptance.py", "device_api.py"):
        proc = _run(script, "--help")
        assert proc.returncode == 0, (script, proc.returncode, proc.stderr[-800:])
        assert "usage:" in proc.stdout, (script, proc.stdout[:400])


def test_issue_license_self_test_passes() -> None:
    proc = _run("issue_license.py", "--self-test")
    assert proc.returncode == 0, (proc.returncode, proc.stderr[-800:])
    assert "self-test ok" in proc.stdout, proc.stdout[:400]
