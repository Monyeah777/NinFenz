"""`nf interop`：互操作导出面（纯派生；--check 走门禁）。"""
from __future__ import annotations

import json
import os
import sys

from core import interop_export as ie


def run(args, root: str, machine_fail, rel_out) -> int:
    """nf interop：互操作导出面（纯派生；--check 走门禁）。"""
    from core import interop_export as ie
    if args.list:
        if args.json:
            import json as json
            print(json.dumps({"kind": "interop-kinds",
                               "rows": [{"kind": k, "label": v[1]}
                                        for k, v in ie.KINDS.items()]},
                              ensure_ascii=False, indent=2, sort_keys=True))
            return 0
        for kind, (fn, label) in ie.KINDS.items():
            print("  %-9s %-38s 消费者：外部标准工具链" % (kind, label))
        return 0
    if args.check:
        issues, stats = ie.verify(root)
        if args.json:
            import json as json
            print(json.dumps({"kind": "interop-verify", "issues": issues,
                               "stats": stats},
                              ensure_ascii=False, indent=2, sort_keys=True))
        else:
            for i in issues:
                print("  [FAIL] %s" % i, file=sys.stderr)
            if not issues:
                print("  ✓ 导出面一致（%s）" % ie.summary(stats))
        return 1 if issues else 0
    if args.all:
        from core import atomic_write  # 入仓面原子落盘（见下）
        # 落点同样按**仓库根**解析（缺省就是仓内 `results/interop`；给了相对路径时不再跟 cwd 跑）
        out_dir = (rel_out(args.out) if args.out
                   else os.path.join(root, "results", "interop"))
        os.makedirs(out_dir, exist_ok=True)
        written = []
        try:
            for kind in ie.KINDS:
                dest = os.path.join(out_dir, "%s.json" % kind)
                # 原子写（2026-09-30）：入仓面（check33 逐步字节比对）——半截产物会让
                # 「入仓面 == 实时派生」当场红；顺带收敛 Windows 偶发 EINVAL(22)。
                atomic_write.write_bytes(dest, ie.render(kind, root))
                written.append(dest)
        except ValueError as exc:      # 源件在场但坏 ⇒ 干净失败（不是「空面照写」）
            return machine_fail(args, str(exc), 1)
        if args.json:
            import json as json
            print(json.dumps({"kind": "interop-write", "ok": True, "out": out_dir,
                               "written": written,
                               "note": "入仓面须与实时派生逐字节一致（由 verify check33 断言；"
                                       "改声明件后重跑本命令）"},
                              ensure_ascii=False, indent=2, sort_keys=True))
            return 0
        for dest in written:
            print("written: %s" % dest)
        print("  （入仓面须与实时派生逐字节一致——由 verify check33 断言；"
              "改声明件后重跑本命令）")
        return 0
    try:
        blob = ie.render(args.kind, root)
    except (OSError, ValueError) as exc:   # 源件在场但坏 ⇒ 干净失败（与 --all 同规）
        return machine_fail(args, str(exc), 1)
    if args.out:
        # 形状闸门（2026-09-30 二扫）：单 kind 的 `--out` 收**文件**；给目录此前落到
        # `open` 抛 IsADirectoryError ⇒ 冒到 CLI 兜底报「内部错误 + Errno」（实测）。
        if os.path.isdir(args.out):
            return machine_fail(
                args, "--out 落点是目录：%s（修复指引：单 kind 导出给**文件**路径，如 "
                      "out/openapi.json；要一次落盘全部 kind 用 "
                      "`nf interop --all --out <目录>`）" % args.out, 1)
        try:
            from core import atomic_write
            # 口径统一（2026-10-01）：相对 `--out` 按**仓库根**解析（与其余面的 `rel_out` 同）。
            # 实测此前这里直接吃 `args.out` ⇒ 从任意 cwd 跑都落到 cwd，而同名旗标在其它面是仓根。
            atomic_write.write_bytes(rel_out(args.out), blob)   # 原子写：半截导出件不留
        except OSError as exc:
            return machine_fail(args, "写导出失败：%s（修复指引：给可写文件路径）"
                                 % exc, 1)
        print("written: %s（%d 字节，纯派生，勿手改）" % (args.out, len(blob)))
    else:
        sys.stdout.write(blob.decode("utf-8"))
    return 0


