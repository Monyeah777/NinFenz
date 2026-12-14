#!/usr/bin/env python3
"""真机交付链自动验收：把「装配 → L1 → 导出全部」用 adb 驱动到可复跑。

为什么（2026-11-30）：应用离线、无网络权限，没有 HTTP API 可调；可靠的自动化面是
① 文件面：槽位草稿 `files/drafts/delivery-<project>.json`（应用真源，run-as 可写）；
② UI 面：uiautomator dump + 文本定位点击（不是固定坐标，换分辨率不漂）。
本脚本把这两面拼起来，跑完断言「已导出」并回收导出清单。

前置：
- 设备已连（`adb devices`），应用已安装；
- 目标项目至少打开过一次「去交付」（这样 draft 里有编译好的 plan）。

用法：
    python scripts/device_acceptance.py --project project-3 --title 问答 \
        --slots slots.json [--serial 3B65AR0183V00000]

slots.json：{"SLT-01": "…", "SLT-02": "…"}（只覆盖给定槽位，保留 draft 里的 plan）。
退出码：0 通过；1 断言失败；2 环境/前置不满足。
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

ADB_DEFAULT = os.environ.get("NF_ADB", "")


def sh(adb: str, *args: str, check: bool = True, timeout: int = 120) -> str:
    env = dict(os.environ, MSYS_NO_PATHCONV="1")
    proc = subprocess.run([adb, *args], capture_output=True, text=True,
                          encoding="utf-8", errors="replace", timeout=timeout, env=env)
    if check and proc.returncode != 0:
        raise RuntimeError(
            f"adb {' '.join(args)} 失败：{proc.stderr.strip()[:300]}"
            "（修复指引：确认设备已连接并授权 USB 调试，或设 --adb / NF_ADB 指向 platform-tools）")
    return proc.stdout


class Screen:
    """uiautomator dump 的文本节点视图（text / content-desc / bounds）。"""

    def __init__(self, adb: str):
        self.adb = adb
        self.nodes: list[dict] = []
        self.raw = ""

    def refresh(self) -> "Screen":
        sh(self.adb, "shell", "uiautomator", "dump", "/sdcard/nfacc.xml", check=False)
        self.raw = sh(self.adb, "exec-out", "cat", "/sdcard/nfacc.xml", check=False)
        self.nodes = []
        for m in re.finditer(r"<node[^>]*>", self.raw):
            tag = m.group(0)
            text = (re.search(r'text="([^"]*)"', tag) or [None, ""])[1]
            desc = (re.search(r'content-desc="([^"]*)"', tag) or [None, ""])[1]
            bounds = (re.search(r'bounds="([^"]*)"', tag) or [None, ""])[1]
            self.nodes.append({"text": text, "desc": desc, "bounds": bounds})
        return self

    def texts(self) -> list[str]:
        return [n["text"] or n["desc"] for n in self.nodes]

    def has(self, needle: str) -> bool:
        return any(needle in (n["text"] + n["desc"]) for n in self.nodes)

    def find(self, needle: str, contains: bool = True) -> dict | None:
        for n in self.nodes:
            hay = n["text"] + "\n" + n["desc"]
            if (needle in hay) if contains else (needle == n["text"] or needle == n["desc"]):
                return n
        return None

    def tap(self, needle: str, contains: bool = True) -> bool:
        n = self.find(needle, contains=contains)
        if not n or not n["bounds"]:
            return False
        m = re.match(r"\[(\d+),(\d+)\]\[(\d+),(\d+)\]", n["bounds"])
        if not m:
            return False
        x = (int(m.group(1)) + int(m.group(3))) // 2
        y = (int(m.group(2)) + int(m.group(4))) // 2
        sh(self.adb, "shell", "input", "tap", str(x), str(y))
        return True

    def wait(self, needle: str, timeout: float = 20.0) -> bool:
        deadline = time.time() + timeout
        while time.time() < deadline:
            if self.refresh().has(needle):
                return True
            time.sleep(0.8)
        return False


def swipe(sc: Screen, x1: int, y1: int, x2: int, y2: int, ms: int = 300) -> None:
    sh(sc.adb, "shell", "input", "swipe", str(x1), str(y1), str(x2), str(y2), str(ms))
    time.sleep(0.8)


def tap_tab(sc: Screen, label: str) -> bool:
    """底部导航按**精确文本**点：substring 会被「内容库」标题先匹配到（实测踩过）。"""
    for n in sc.nodes:
        if n["text"] == label and n["bounds"]:
            m = re.match(r"\[(\d+),(\d+)\]\[(\d+),(\d+)\]", n["bounds"])
            if m and int(m.group(2)) > 2000:
                sh(sc.adb, "shell", "input", "tap",
                   str((int(m.group(1)) + int(m.group(3))) // 2),
                   str((int(m.group(2)) + int(m.group(4))) // 2))
                return True
    return False


def ensure_library(sc: Screen) -> bool:
    """库页偶发空态（工作台正常）：切一次工作台再回来触发刷新；最多等 40s。"""
    for _ in range(10):
        sc.refresh()
        joined = " ".join(sc.texts())
        m = re.search(r"(\d+) 个项目 · (\d+) 个 Pack", joined)
        if m and int(m.group(1)) > 0:
            return True
        tap_tab(sc, "工作台")
        time.sleep(1.5)
        tap_tab(sc, "库")
        time.sleep(2.5)
    sc.refresh()
    return False


def open_delivery(sc: Screen, title_contains: str, project_id: str) -> bool:
    # 用库页搜索定位（ASCII 可输入；滚动定位在长列表里不可靠）
    if not sc.wait("命令", 20):
        print("DEBUG: 没等到库页", file=sys.stderr)
        return False
    for _ in range(3):
        sc.tap("搜索", contains=False)
        if sc.wait("最近搜索", 8) or sc.has("输入关键词"):
            break
        time.sleep(1)
    else:
        print("DEBUG: 没进搜索页", file=sys.stderr)
        sc.refresh(); print("DEBUG screen:", " | ".join(t for t in sc.texts() if t.strip())[:200], file=sys.stderr)
        return False
    sc.tap("搜索内容", contains=False) or sc.tap("最近搜索", contains=False)
    time.sleep(0.8)
    sh(sc.adb, "shell", "input", "text", f"project-{project_id.split('-')[-1]}")
    time.sleep(2)
    needle = "project-" + project_id.split("-")[-1] + " ·"
    for _ in range(6):
        sc.refresh()
        if sc.find(needle):
            sc.tap(needle)
            break
        time.sleep(1)
    else:
        print("DEBUG: 搜索无结果", file=sys.stderr)
        sc.refresh(); print("DEBUG screen:", " | ".join(t for t in sc.texts() if t.strip())[:200], file=sys.stderr)
        return False
    if not sc.wait("Pack：", 10):
        print("DEBUG: 结果没打开详情", file=sys.stderr)
        return False
    # 详情页 → 继续 → 创作台 → 去交付
    if not sc.tap("继续", contains=True):
        print("DEBUG: 详情页没有「继续」", file=sys.stderr)
        return False
    if not sc.wait("· 装配计划", 12):
        # 「继续」可能先到创作台，再点「去交付」
        if sc.wait("去交付", 12):
            sc.tap("去交付", contains=True)
        if not sc.wait("· 装配计划", 15):
            print("DEBUG: 没等到交付页步骤条", file=sys.stderr)
            sc.refresh(); print("DEBUG screen:", " | ".join(t for t in sc.texts() if t.strip())[:200], file=sys.stderr)
            return False
    swipe(sc, 1000, 390, 300, 390)
    sc.refresh()
    ok = sc.tap("4 · 导出与分享", contains=True)
    if not ok:
        sc.refresh(); print("DEBUG 4th chip:", " | ".join(t for t in sc.texts() if t.strip())[:200], file=sys.stderr)
    return ok


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="真机交付链自动验收（装配→L1→导出）")
    ap.add_argument("--project", required=True)
    ap.add_argument("--title", required=True, help="项目标题里可唯一定位的片段，如 问答")
    ap.add_argument("--slots", required=True, help="槽位 JSON 文件（覆盖 draft.slots）")
    ap.add_argument("--serial", default="")
    ap.add_argument("--adb", default=ADB_DEFAULT, help="adb 路径（缺省取 NF_ADB / PATH）")
    args = ap.parse_args(argv)

    adb = args.adb or "adb"
    # git-bash 风格 /d/... → Windows 盘符路径（subprocess 不认 MSYS 路径）
    m = re.match(r"^/([A-Za-z])/(.*)$", adb)
    if m:
        adb = f"{m.group(1).upper()}:/{m.group(2)}"
    if not Path(adb).exists() and not shutil_which(adb):
        print("NF-E-005：找不到 adb（修复指引：设 --adb 或 NF_ADB 指向 platform-tools/adb）",
              file=sys.stderr)
        return 2
    devices = sh(adb, "devices").strip().splitlines()[1:]
    if not any("device" in d for d in devices):
        print("NF-E-005：没有已连接设备（修复指引：插线并在设备上允许 USB 调试）",
              file=sys.stderr)
        return 2
    if args.serial:
        sh(adb, "-s", args.serial, "get-state", check=True)

    pkg = "dev.ninfenz.mobile"
    draft_path = f"files/drafts/delivery-{args.project}.json"
    cur = sh(adb, "shell", "run-as", pkg, "cat", draft_path, check=False)
    if not cur.strip():
        print(f"NF-E-003：draft 不存在（{draft_path}）（修复指引：先在应用里打开一次该项目的「去交付」）",
              file=sys.stderr)
        return 2
    draft = json.loads(cur)
    if not draft.get("plan"):
        print("NF-E-003：draft 里没有 plan（修复指引：先在应用里点一次「编译 graph-compile」）",
              file=sys.stderr)
        return 2
    slots = json.loads(Path(args.slots).read_text(encoding="utf-8"))
    draft.setdefault("slots", {}).update({k: str(v) for k, v in slots.items()})
    tmp = Path(os.environ.get("TEMP", "/tmp")) / f"nf-acc-{args.project}.json"
    tmp.write_text(json.dumps(draft, ensure_ascii=False), encoding="utf-8")

    sh(adb, "shell", "am", "force-stop", pkg)
    with open(tmp, "rb") as fh:
        subprocess.run([adb, "shell", f"run-as {pkg} sh -c 'cat > {draft_path}'"],
                       stdin=fh, check=True, env=dict(os.environ, MSYS_NO_PATHCONV="1"))
    sh(adb, "shell", "am", "start", "-W", "-n", f"{pkg}/.MainActivity", check=False)
    time.sleep(3)

    sc = Screen(adb)
    if not open_delivery(sc, args.title, args.project):
        print("NF-E-003：没能走到「导出与分享」（界面结构变了？）", file=sys.stderr)
        sc.refresh()
        print("\n".join(sc.texts()[:20]), file=sys.stderr)
        return 1

    # 装配 + 校验（第 3 步）
    if not sc.tap("3 · 装配与校验", contains=True):
        swipe(sc, 300, 390, 1000, 390)
        sc.refresh()
        sc.tap("3 · 装配与校验", contains=True)
    if not sc.wait("assemble", 10):
        print("NF-E-003：没找到 assemble 按钮", file=sys.stderr)
        return 1
    sc.tap("assemble", contains=False)
    ok = sc.wait("L1 pass", 60) or sc.wait("已校验", 60)
    print("装配/校验：", "PASS" if ok else "FAIL")
    if not ok:
        sc.refresh()
        print("\n".join(sc.texts()[:30]), file=sys.stderr)
        return 1

    # 导出（第 4 步）
    swipe(sc, 1000, 390, 300, 390)
    sc.refresh()
    sc.tap("4 · 导出与分享", contains=True)
    if not sc.wait("导出全部", 15):
        print("NF-E-003：没找到「导出全部」", file=sys.stderr)
        return 1
    sc.tap("导出全部", contains=False)
    deadline = time.time() + 120
    exported = False
    while time.time() < deadline:
        sc.refresh()
        if sc.has("保真对账"):
            sc.tap("确定", contains=False)
        if sc.has("已导出"):
            exported = True
            break
        time.sleep(2)
    if not exported:
        print("导出未在 120s 内完成", file=sys.stderr)
        sc.refresh()
        print("\n".join(sc.texts()[:30]), file=sys.stderr)
        return 1
    print("导出：PASS（已导出）")

    files = sh(adb, "shell", "run-as", pkg, "find", "files/exports/delivery",
               "-type", "f", check=False)
    names = sorted({Path(p).name for p in files.splitlines() if p.strip()})
    print("导出件：", ", ".join(names))
    return 0


def shutil_which(name: str) -> str | None:
    from shutil import which
    return which(name)


if __name__ == "__main__":
    # Windows 管道默认按 locale（GBK）编码：入口自钉 UTF-8 stdio，
    # 否则中文/结论行进管道后，按 UTF-8 读的消费方（CI/测试）会解码失败。
    for _stream in (sys.stdout, sys.stderr):
        if hasattr(_stream, "reconfigure"):
            _stream.reconfigure(encoding="utf-8")
    raise SystemExit(main())
