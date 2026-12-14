"""`nf postmortem`：复盘（列表 / 单件机检 / 全量机检）。"""
from __future__ import annotations

import json
import os
import sys

from core import postmortem as pm


def run(args, root: str, machine_fail, rel_out) -> int:
    """nf postmortem：复盘（列表 / 单件机检 / 全量机检）。"""
    import json as json

    from core import postmortem as pm
    sub = getattr(args, "postmortem_cmd", None) or "ls"
    wantjson = bool(getattr(args, "json", False))
    if sub == "check":
        # 通配**由程序自行展开**（文档示例写 `postmortems/PO-0001-*.md`，而 cmd 不展开
        # ⇒ 原实现把字面通配当路径查，报「复盘件不存在」；与 `nf bench` 同类，2026-09-30 修）。
        import glob as _glob
        # 形状闸门（2026-09-30）：glob 到**目录**（如 `nf postmortem check docs`）此前会把
        # 目录当复盘件查，正文报「复盘件不存在：docs」（`[FAIL]` 行）——**无指引**且框定错误。
        matched = [f for f in sorted(_glob.glob(rel_out(args.path))) if os.path.isfile(f)]
        if not matched:
            return machine_fail(
                args, "未匹配到复盘件**文件**：%s（修复指引：`nf postmortem ls` 可枚举既有"
                      "复盘件；通配由本命令自行展开，无需依赖 shell；目录不会被展开为文件）"
                      % args.path, 1)
        issues, actions = [], 0
        for one in matched:
            rel = os.path.relpath(one, root).replace(os.sep, "/")
            i_one, st_one = pm.check_doc(root, rel)
            issues += ["%s：%s" % (rel, i) for i in i_one]
            actions += int((st_one or {}).get("actions", 0) or 0)
        st = {"files": len(matched), "actions": actions}
        if wantjson:
            print(json.dumps({"kind": "postmortem-check", "path": args.path,
                               "issues": issues, "stats": st},
                              ensure_ascii=False, indent=2, sort_keys=True))
        else:
            print("== nf postmortem check %s（行动项 %d 条）==" % (args.path, st.get("actions", 0)))
            for i in issues:
                print("  [FAIL] %s" % i, file=sys.stderr)
            if not issues:
                print("  ✓ 四段齐 · 无指责 · 根因指向机制 · 行动项带负责人与判据")
        return 1 if issues else 0
    if sub == "verify":
        issues, warns, stats = pm.scan(root)
        if wantjson:
            print(json.dumps({"kind": "postmortem-verify", "issues": issues,
                               "warns": warns, "stats": stats},
                              ensure_ascii=False, indent=2, sort_keys=True))
        else:
            print("== nf postmortem verify（%d 件 · 行动项 %d 条）=="
                  % (stats.get("postmortems", 0), stats.get("actions", 0)))
            for w in warns:
                print("  [WARN] %s" % w)
            for i in issues:
                print("  [FAIL] %s" % i, file=sys.stderr)
            if not issues:
                print("  ✓ 声明与全部复盘件一致")
        return 1 if issues else 0
    rows = pm.entries(root)
    if wantjson:
        print(json.dumps({"kind": "postmortem-ls", "count": len(rows),
                           "rows": [{k: e["fm"].get(k) for k in
                                     ("id", "title", "status", "date", "trigger")}
                                    for e in rows]},
                          ensure_ascii=False, indent=2, sort_keys=True))
    else:
        print("== nf postmortem（%d 件）==" % len(rows))
        for e in rows:
            fm = e["fm"]
            print("  %-9s %-7s %-10s %s" % (fm.get("id"), fm.get("status"),
                                            fm.get("date"), fm.get("title")))
    return 0
