"""`nf resolve`：对象 → 契约集（cc_resolve：这个文件该守哪些契约）。"""
from __future__ import annotations

import json
import os

from core import asset_contract


def run(args, root: str, machine_fail, rel_out) -> int:
    """nf resolve：对象 → 契约集（cc_resolve：这个文件该守哪些契约）。"""
    import json as json

    from core import asset_contract
    target = rel_out(args.object)
    try:
        rel = os.path.relpath(target, root)
    except ValueError:            # 跨盘时 relpath 无解：按原样交给契约面（必然未认领）
        rel = target
    try:
        res = asset_contract.contracts_for_path(root, rel)
    except (OSError, ValueError) as exc:
        return machine_fail(args, str(exc), 2)
    if args.json:
        print(json.dumps(res, ensure_ascii=False, indent=2, sort_keys=True))
    else:
        print(f"== nf resolve（{res['object']}）==")
        if not res["contracts"]:
            print("  未被任何契约认领（closure_closed=false）——注意：这不是「查过没问题」，")
            print("  而是「契约声明里没有覆盖它」（声明面是 opt-in）")
        for c in res["contracts"]:
            name = c['id'] or '(未命名)'
            print(f"  · [{c['face']}] {name} · 管 {c['files']} 件 · 摘要 {c['digest'][:16]}")
        print(f"  契约集闭合：{'是' if res['closure_closed'] else '否'}")
    return 0 if res["closure_closed"] else 1

