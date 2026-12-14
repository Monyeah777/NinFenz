#!/usr/bin/env python3
"""资产-模块-注册表三方对账（无题材硬编码；check11 执行体）。

对账面（全部 community/*，不认具体包名）：
  ① protocol.yaml `module_id_range` 条数 == modules/*.md 实存件数；
  ② registry.json `protocols[].module_ids` 条数 == ①的条数；
  ③ registry 每个 protocol id 都能在 community/*/protocol.yaml 找到同名包；
  ④ assets/README.md 里出现的 Mxx 必须是本包在册、官方核心、或任一在册包模块（跨包装配）。

退出码：0 全清 / 1 有告警 / 2 用法错误。
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import re
import sys

try:
    import yaml
except ImportError:  # pragma: no cover - 环境缺 PyYAML 时 fail-closed
    print("缺 PyYAML（修复指引：pip install pyyaml）", file=sys.stderr)
    sys.exit(2)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CORE_MOD = re.compile(r"M(\d+)_")
MOD_REF = re.compile(r"\bM\d{2,3}\b")


def _norm(ids):
    return {str(x).split(":")[-1] for x in ids or []}


def _load_yaml(path):
    with open(path, encoding="utf-8") as fh:
        return yaml.safe_load(fh) or {}


def scan(root: str = ROOT):
    issues = []
    packs = {}
    for d in sorted(glob.glob(os.path.join(root, "community", "*"))):
        proto = os.path.join(d, "protocol.yaml")
        if not os.path.isfile(proto):
            continue
        name = os.path.basename(d)
        try:
            doc = _load_yaml(proto)
        except Exception as exc:  # noqa: BLE001 - 对账面要报「哪包解析失败」
            issues.append({"pack": name, "kind": "yaml", "detail": str(exc)})
            continue
        pkg = doc.get("package") or {}
        pid = str(pkg.get("id") or name)
        rng = [str(x) for x in (pkg.get("module_id_range") or [])]
        files = glob.glob(os.path.join(d, "modules", "*.md"))
        if len(rng) != len(files):
            issues.append({"pack": pid, "kind": "count",
                           "detail": "module_id_range=%d modules=%d" % (len(rng), len(files))})
        packs[pid] = {"dir": d, "range": rng, "files": len(files)}

    reg_path = os.path.join(root, "desktop", "src", "core", "registry.json")
    with open(reg_path, encoding="utf-8") as fh:
        protocols = (json.load(fh).get("protocols") or [])
    reg_by = {str(p.get("id")): p for p in protocols}
    all_mids = set()
    for p in protocols:
        all_mids |= _norm(p.get("module_ids"))

    core_ids = set()
    for f in glob.glob(os.path.join(root, "04_模块库", "**", "M[0-9]*.md"), recursive=True):
        m = CORE_MOD.match(os.path.basename(f))
        if m:
            core_ids.add("M" + m.group(1))

    for pid, meta in packs.items():
        rp = reg_by.get(pid)
        if rp is None:
            issues.append({"pack": pid, "kind": "unregistered",
                           "detail": "registry.json 无同名 protocol"})
            continue
        mids = [str(x) for x in (rp.get("module_ids") or [])]
        if len(mids) != len(meta["range"]):
            issues.append({"pack": pid, "kind": "registry_len",
                           "detail": "registry=%d range=%d" % (len(mids), len(meta["range"]))})
        readme = os.path.join(meta["dir"], "assets", "README.md")
        if os.path.isfile(readme):
            with open(readme, encoding="utf-8", errors="replace") as fh:
                refs = set(MOD_REF.findall(fh.read()))
            allowed = _norm(meta["range"]) | core_ids | all_mids
            unknown = sorted(refs - allowed)
            if unknown:
                issues.append({"pack": pid, "kind": "asset_refs",
                               "detail": "幽灵编号: " + ", ".join(unknown[:8])})

    for pid in reg_by:
        if pid not in packs:
            issues.append({"pack": pid, "kind": "orphan_registry",
                           "detail": "registry 有登记但 community 无同名包"})

    return {"packs": len(packs), "issues": issues}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="资产-模块-注册表三方对账（无题材硬编码）")
    ap.add_argument("--quiet", action="store_true", help="只打印告警与汇总")
    ap.add_argument("--json", action="store_true", help="结构化输出")
    ap.add_argument("--root", default=ROOT)
    args = ap.parse_args(argv)
    result = scan(args.root)
    issues = result["issues"]
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    else:
        if not args.quiet:
            print("== 资产-模块-注册表三方对账（%d 包）==" % result["packs"])
        for it in issues:
            print("[FAIL] %s · %s · %s" % (it["pack"], it["kind"], it["detail"]))
        print("对账汇总：包 %d · 告警 %d" % (result["packs"], len(issues)))
    return 1 if issues else 0


if __name__ == "__main__":
    # Windows 管道默认按 locale（GBK）编码：入口自钉 UTF-8 stdio，
    # 否则中文/结论行进管道后，按 UTF-8 读的消费方（CI/测试）会解码失败。
    for _stream in (sys.stdout, sys.stderr):
        if hasattr(_stream, "reconfigure"):
            _stream.reconfigure(encoding="utf-8")
    raise SystemExit(main())