"""`nf rename <old> <new>`：模块改名引用重链（A5 变更助手）。"""
from __future__ import annotations

import os


def run(args, root: str) -> int:
    """nf rename <old> <new>：模块改名引用重链（A5 变更助手）。

    --check（缺省）只列受影响引用；--apply 批量重链 references[].module_id 后
    合并写 registry protocols[]（只改引用目标，不动其它字段，V1 只增不删语义）。
    """
    from core.impact_check import rename_module_plan
    from core.registry_loader import load_registry

    reg_path = args.registry or os.path.join(root, "desktop", "src", "core", "registry.json")
    reg = load_registry(reg_path)
    plan = rename_module_plan(reg, args.old_id, args.new_id)
    print(f"== 改名引用重链: {args.old_id} → {args.new_id} ==")
    if not plan["affected"]:
        print("  无引用方（registry references 中无引用该模块——安全改名，无需重链）")
        return 0
    for a in plan["affected"]:
        print(f"  重链: {a['protocol']} references {a['old_module_id']} → "
              f"{a['new_module_id']}（源 {a['source_package']}）")

    if args.mode != "apply":
        print(f"  [{args.mode or 'check'}] 未写盘（--apply 才合并写 registry protocols[]）")
        return 0

    import json as _json

    # 原子写 + LF（2026-09-30）：与 `nf register --apply` 同一对象（registry.json）；
    # 这处此前还是**裸写 + 平台默认行尾**（Windows 会落 CRLF，撞 check33 编码卫生）。
    # 读-改-写串行化（2026-10-01）：锁内**重读并重跑改名计划**（按 old→new 幂等）——
    # 否则两个并发 `--apply`（改名 × 登记）会互相覆盖掉对方刚写的 protocols[]。
    from core import atomic_write
    from core.registry_loader import load_registry as _load_registry
    with atomic_write.lock_file(reg_path, what="registry.json（nf rename --apply）"):
        _load_registry.cache_clear()        # 锁内必须拿**最新**盘面（该加载器带进程内缓存）
        plan2 = rename_module_plan(_load_registry(reg_path), args.old_id, args.new_id)
        with open(reg_path, encoding="utf-8") as f:
            raw = _json.load(f)
        raw["protocols"] = plan2["updated_protocols"]
        atomic_write.write_text(reg_path,
                                _json.dumps(raw, ensure_ascii=False, indent=2) + "\n")
    print(f"  ✓ 已重链 {len(plan['affected'])} 处引用并写盘 {reg_path}")
    print("  下一步：跑 `bash verify.sh` 由 check14 ⑦/check15 ① 元素级断言自证")
    return 0
