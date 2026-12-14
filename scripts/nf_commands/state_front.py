"""`nf state-front`：条件先行排布（确定性；不调模型）。"""
from __future__ import annotations

import json
import os
from pathlib import Path as _Path

from core import state_front as sf


def run(args, root: str, machine_fail) -> int:
    """nf state-front：条件先行排布（确定性；不调模型）。"""
    import json as json
    from pathlib import Path as _Path

    from core import state_front as sf
    p = args.path if os.path.isabs(args.path) else os.path.join(root, args.path)
    if not os.path.isfile(p):
        # 修复前：裸 OSError（还带**绝对路径**）直接回显——既无指引又漏本机路径。
        return machine_fail(
            args, "目标不存在：%s（修复指引：给出在场文件路径——相对仓库根或绝对皆可；"
                  "本命令只做确定性排布，不调模型）" % args.path)
    try:
        with open(p, encoding="utf-8") as fh:
            text = fh.read()
    except OSError as exc:
        return machine_fail(args, str(exc), 1)
    if args.ab:
        man = sf.ab_manifest(text)
        if args.json:
            print(json.dumps({"kind": "state-front-ab", **man},
                              ensure_ascii=False, indent=2, sort_keys=True))
        else:
            print("== nf state-front --ab（三刺激件清单 · 不调模型）==")
            for k in ("front", "back", "none"):
                v = man[k]
                print("  %-6s chars %6d · sha256 %s · 状态块前置=%s"
                      % (k, v["chars"], v["sha256"][:16], v["state_front"]))
        return 0
    if args.check:
        issues = sf.check_order(text)
        if args.json:
            print(json.dumps({"kind": "state-front-check", "issues": issues},
                              ensure_ascii=False, indent=2))
        else:
            print("== nf state-front --check（%s）==" % args.path)
            for i in issues:
                print("  [FAIL] %s" % i)
            if not issues:
                print("  ✓ 状态块已前置（条件先行）")
        return 1 if issues else 0
    out = sf.reorder(text, args.mode)
    if args.out:
        op = args.out if os.path.isabs(args.out) else os.path.join(root, args.out)
        _Path(op).parent.mkdir(parents=True, exist_ok=True)
        from core import atomic_write  # 重排产物：原子写
        atomic_write.write_text(op, out)
    if args.json:
        print(json.dumps({"kind": "state-front", "mode": args.mode,
                           "chars": len(out),
                           "state_front": not sf.check_order(out)}, ensure_ascii=False))
    else:
        print("== nf state-front（%s → %s）==" % (args.path, args.mode))
        print("  输出长度 %d 字符 · 状态块前置=%s"
              % (len(out), not sf.check_order(out)))
        if args.out:
            print("  已写入：%s" % args.out)
    return 0
