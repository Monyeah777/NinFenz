#!/usr/bin/env python3
"""真机交付链走 HTTP API：debug 变体临时开网络，PC 侧只发 JSON 不点界面。

为什么（2026-11-30 作者口径）：工具本身离线，但验收可以临时放开网络权限；release 仍由
`main/AndroidManifest.xml` 的 `tools:node="remove"` 钉死无 INTERNET。debug 变体里有一个
`NfAutomationService`，把 JNI 核心桥包成 127.0.0.1:8765 的最小 HTTP 面，`adb forward` 后
PC 直接 POST 即可驱动「graph-compile → assemble → validate L1 → export」。

用法：
    python scripts/device_api.py --project project-3 --slots slots.json \
        --formats md,docx [--adb D:/.../adb.exe] [--serial ...]

退出码：0 通过（ok=true 且 verdict=pass）；1 业务失败；2 环境/连接失败。
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path


def sh(adb: str, *args: str, check: bool = False, timeout: int = 60) -> subprocess.CompletedProcess:
    env = dict(os.environ, MSYS_NO_PATHCONV="1")
    return subprocess.run([adb, *args], capture_output=True, text=True,
                          encoding="utf-8", errors="replace", timeout=timeout, env=env,
                          check=check)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="真机交付链 HTTP API 验收")
    ap.add_argument("--project", required=True)
    ap.add_argument("--slots", required=True, help="槽位 JSON：{SLT-01: ...}")
    ap.add_argument("--formats", default="md,docx")
    ap.add_argument("--adb", default=os.environ.get("NF_ADB", "adb"))
    ap.add_argument("--serial", default="")
    ap.add_argument("--port", type=int, default=8765)
    args = ap.parse_args(argv)

    adb = args.adb
    m = re.match(r"^/([A-Za-z])/(.*)$", adb)
    if m:
        adb = f"{m.group(1).upper()}:/{m.group(2)}"
    if not Path(adb).is_file():
        print("NF-E-005：找不到 adb（修复指引：设 --adb 或 NF_ADB 指向 platform-tools/adb）",
              file=sys.stderr)
        return 2

    devices = sh(adb, "devices").stdout or ""
    if not re.search(r"\tdevice\b", devices):
        print("NF-E-005：没有已连接设备（修复指引：插线并允许 USB 调试）", file=sys.stderr)
        return 2

    pkg = "dev.ninfenz.mobile"
    start = sh(adb, "shell", "am", "start-foreground-service",
               "-n", f"{pkg}/.debug.NfAutomationService")
    if "Starting service" not in (start.stdout + start.stderr):
        print("NF-E-003：自动化服务未启动（修复指引：确认装的是 debug APK）", file=sys.stderr)
        return 2
    # 本机系统代理（Windows WinINET，实测 127.0.0.1:65532）会把 localhost 也劫走 → 必须直连。
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    base = f"http://127.0.0.1:{args.port}"
    health = None
    # forward 与监听是异步就绪的：先清旧转发，再逐次重试（实测会有「刚 forward 就连被拒」）。
    for _ in range(20):
        sh(adb, "forward", "--remove", f"tcp:{args.port}")
        sh(adb, "forward", f"tcp:{args.port}", f"tcp:{args.port}")
        try:
            with opener.open(base + "/health", timeout=3) as resp:
                health = json.loads(resp.read().decode("utf-8"))
            break
        except (urllib.error.URLError, TimeoutError, ValueError, OSError):
            time.sleep(1.0)
    if not health or not health.get("ok"):
        print("NF-E-005：自动化桥不可用（修复指引：adb forward 与 debug APK 是否就位）",
              file=sys.stderr)
        return 2
    print("桥：", health.get("backend"), health.get("abi"))

    slots = json.loads(Path(args.slots).read_text(encoding="utf-8"))
    body = json.dumps({
        "project_id": args.project,
        "slots": slots,
        "formats": [f.strip() for f in args.formats.split(",") if f.strip()],
    }, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(base + "/delivery", data=body,
                                 headers={"Content-Type": "application/json"}, method="POST")
    try:
        with opener.open(req, timeout=180) as resp:
            result = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        result = json.loads(exc.read().decode("utf-8"))
        print("失败：", json.dumps(result, ensure_ascii=False)[:400], file=sys.stderr)
        return 1
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        print(f"NF-E-004：请求失败：{exc}（修复指引：确认设备在线、服务未被系统回收）",
              file=sys.stderr)
        return 2

    if not result.get("ok"):
        print("失败：", json.dumps(result, ensure_ascii=False)[:400], file=sys.stderr)
        return 1
    print("verdict:", result.get("verdict"), "· spec:", result.get("spec_id"))
    for f in result.get("files", []):
        print(f"  {f['format']:6} {f['bytes']:>9}B  {f['sha256'][:16]}  {f['path']}")
    return 0 if result.get("verdict") == "pass" else 1


if __name__ == "__main__":
    # Windows 管道默认按 locale（GBK）编码：入口自钉 UTF-8 stdio，
    # 否则中文/结论行进管道后，按 UTF-8 读的消费方（CI/测试）会解码失败。
    for _stream in (sys.stdout, sys.stderr):
        if hasattr(_stream, "reconfigure"):
            _stream.reconfigure(encoding="utf-8")
    raise SystemExit(main())
