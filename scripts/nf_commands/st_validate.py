"""`nf st-validate`：ST 制卡校验器原型（A-S3）。"""
from __future__ import annotations

import json
import os
from pathlib import Path

from core import st_validator as sv


def run(args, root: str, machine_fail) -> int:
    """nf st-validate：ST 制卡校验器原型（A-S3）。"""
    import json as json
    from pathlib import Path

    from core import st_validator as sv
    sp = args.path if os.path.isabs(args.path) else os.path.join(root, args.path)
    if not os.path.isfile(sp):
        return machine_fail(
            args, "目标不存在：%s（修复指引：给出在场卡/世界书 JSON 路径；"
                  "示例见 desktop/tests/fixtures/external/chara.json）" % args.path)
    try:
        # 打开用**绝对落点**（口径：相对路径按仓库根解析，不依赖进程 cwd；2026-10-01 修——
        # 此前把调用方原串直接递给 `sv.validate`，它 `Path(path).read_text()` 按 cwd 打开，
        # 从 `desktop/` 里跑仓内路径必判失败）。展示仍用调用方原串，不回吐机器路径。
        rep = sv.validate(sp)
        rep["path"] = args.path
    except json.JSONDecodeError as exc:   # 在场但不是合法 JSON ⇒ 给口径，不给裸解析错误
        return machine_fail(
            args, "不是合法 JSON：%s（%s）（修复指引：本命令收 chara_card_v3 卡 / 世界书 "
                  "JSON；示例见 desktop/tests/fixtures/external/chara.json）"
                  % (args.path, exc))
    except (OSError, ValueError) as exc:
        return machine_fail(args, str(exc))
    md = sv.report_markdown(rep)
    if args.out:
        outp = args.out if os.path.isabs(args.out) else os.path.join(root, args.out)
        # 形状闸门 + 兜底（2026-09-30 二扫）：`--out <目录>` 此前落到 open 抛
        # IsADirectoryError，且这段在 try 之外 ⇒ 冒到 CLI 兜底报「内部错误 + 机器路径」。
        if os.path.isdir(outp):
            return machine_fail(
                args, "--out 落点是目录：%s（修复指引：给**文件**路径，如 "
                      "st-report.md）" % args.out, 1)
        try:
            Path(outp).parent.mkdir(parents=True, exist_ok=True)
            from core import atomic_write  # 校验报告：原子写
            atomic_write.write_text(outp, md)
        except OSError as exc:
            return machine_fail(args, "写报告失败：%s（修复指引：给可写文件路径）"
                                 % exc, 1)
    if args.json:
        # `rep` 自带 `kind`（卡型：chara / worldbook）——那是**被检物**的类型判别，
        # 不是面判别；不得覆盖（覆盖会让消费方误读被检物类型）。
        print(json.dumps(rep, ensure_ascii=False, indent=2, sort_keys=True))
    else:
        c = rep.get("counts", {})
        print("== nf st-validate %s（%s：fail %d · warn %d · info %d）=="
              % (args.path, rep.get("kind"), c.get("fail", 0), c.get("warn", 0),
                 c.get("info", 0)))
        for i in rep.get("issues") or []:
            print("  [%s] %s %s" % (i["severity"].upper(), i["rule"], i["detail"]))
        if not rep.get("issues"):
            print("  ✓ 可自动化项全部通过（R1/R3/R4）")
        if args.out:
            print("  报告已写入：%s" % args.out)
    return 1 if (rep.get("counts", {}).get("fail", 0) > 0) else 0
