#!/usr/bin/env python3
"""遗留样本台账判据（protocol/legacy_acl.json 驱动；check7 / check9 / check10 的执行体）。

三面各自独立、只读、零第三方依赖：
  --mode structure  模块数 / 内容资产数与台账一致（check7）
  --mode keys       每个在册包的抽验资产键可寻址（check9）
  --mode ext        外部溯源段的行号与标记在场（check10）

台账为空（packs: []）= 仓库已无遗留样本包，三面均通过并打印「台账在册 0 个」。
退出码：0 全绿 / 1 有 FAIL / 2 用法错误。
"""
from __future__ import annotations

import argparse
import json
import os
import sys

LEDGER_REL = os.path.join("protocol", "legacy_acl.json")


def load(root: str = ".") -> dict:
    path = os.path.join(root, LEDGER_REL)
    if not os.path.isfile(path):
        raise SystemExit("台账缺失：%s（修复指引：恢复 protocol/legacy_acl.json）" % LEDGER_REL)
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def _md_count(d: str) -> int:
    if not os.path.isdir(d):
        return 0
    return len([f for f in os.listdir(d) if f.endswith(".md")])


def structure(doc: dict, root: str) -> tuple:
    issues, packs = [], doc.get("packs") or []
    for p in packs:
        d = p.get("dir") or ""
        if not d or not os.path.isdir(os.path.join(root, d)):
            issues.append("%s：目录不在场（台账与盘上不一致）" % (d or "(缺 dir)"))
            continue
        mods = _md_count(os.path.join(root, d, "modules"))
        exp = int(p.get("modules_expected") or 0)
        if exp and mods != exp:
            issues.append("%s：模块实存 %d != 台账 %d" % (d, mods, exp))
        assets = _md_count(os.path.join(root, d, "assets"))
        if os.path.isfile(os.path.join(root, d, "assets", "README.md")):
            assets -= 1
        expa = int(p.get("assets_expected") or 0)
        if expa and assets != expa:
            issues.append("%s：内容资产实存 %d != 台账 %d" % (d, assets, expa))
    return issues, "台账在册 %d 个（0 = 已清零）" % len(packs)


def keys(doc: dict, root: str) -> tuple:
    issues, checked = [], 0
    for p in doc.get("packs") or []:
        for k in p.get("keys") or []:
            checked += 1
            f = k.get("file") or ""
            if not f or not os.path.isfile(os.path.join(root, f)):
                issues.append("%s：键 %s 的资产不在场（%s）"
                              % (p.get("dir"), k.get("key"), f or "(缺 file)"))
    return issues, "在册包 %d · 抽验键 %d" % (len(doc.get("packs") or []), checked)


def ext(doc: dict, root: str) -> tuple:
    issues, ranges = [], 0
    for p in doc.get("packs") or []:
        for r in p.get("ext_ranges") or []:
            ranges += 1
            f = r.get("file") or ""
            if not f or not os.path.isfile(os.path.join(root, f)):
                issues.append("%s：溯源文件不在场（%s）" % (p.get("dir"), f or "(缺 file)"))
                continue
            with open(os.path.join(root, f), encoding="utf-8", errors="replace") as fh:
                txt = fh.read()
            markers = list(r.get("markers") or [])
            for v in (r.get("start"), r.get("end")):
                if v is not None:
                    markers.append(str(v))
            for m in markers:
                if m and m not in txt:
                    issues.append("%s：缺溯源标记 %s" % (f, m))
    return issues, "在册包 %d · 溯源段 %d" % (len(doc.get("packs") or []), ranges)


MODES = {"structure": structure, "keys": keys, "ext": ext}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="遗留样本台账判据（只读）")
    ap.add_argument("--mode", required=True, choices=sorted(MODES))
    ap.add_argument("--root", default=".")
    args = ap.parse_args(argv)
    issues, summary = MODES[args.mode](load(args.root), args.root)
    for i in issues:
        print("[FAIL] %s" % i)
    print(summary)
    return 1 if issues else 0


if __name__ == "__main__":
    sys.exit(main())
