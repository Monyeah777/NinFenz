"""`nf register`：本地登记助手（B3-B）。--check 只读 / --apply 合并写。"""
from __future__ import annotations

import os
import sys

from core import json_doc
from core.protocol_projection import project_entry
from core.registry_sync import check_registerable, merge_protocols


def run(args, root: str) -> int:
    """nf register：本地登记助手（B3-B）。--check 只读 / --apply 合并写。"""
    from core.protocol_projection import project_entry
    from core.registry_sync import check_registerable, merge_protocols

    reg_path = args.registry or os.path.join(root, "desktop", "src", "core", "registry.json")
    doc_path = os.path.join(root, "02_联动注册表.md")

    # 三要件校验（② 02 在册；① protocol.yaml 由 check_registerable 内置）
    with open(doc_path, encoding="utf-8") as f:
        doc = f.read()
    issues = check_registerable(args.pkg_dir, doc)
    if issues:
        for msg in issues:
            print(f"  [拒绝] {msg}", file=sys.stderr)
        print("✗ 校验未通过——须先满足登记三要件（02 §8.3）；详见 02 §9.2 同步纪律", file=sys.stderr)
        return 1

    entry = project_entry(args.pkg_dir)

    import json
    with open(reg_path, encoding="utf-8") as f:
        reg = json_doc.loads(f.read(), dict, what=reg_path)
    cur = reg.get("protocols")
    if not isinstance(cur, list):
        print("✗ registry protocols[] 缺失或非列表", file=sys.stderr)
        return 1

    # 键序无关比较：merge 结果与现状在规范化（sorted keys）意义上相等 → 无实质变化
    def _canon(prots):
        return sorted(json.dumps(p, sort_keys=True, ensure_ascii=False) for p in prots)

    existing = next((p for p in cur if p["id"] == entry["id"]), None)
    merged = merge_protocols(cur, [entry])
    changed = _canon(merged) != _canon(cur)
    print(f"== nf register {entry['id']} [{args.mode}] ==")
    if not changed:
        print("  投影与 registry 现状一致，无更新（幂等，不写盘）")
        if args.mode == "apply":
            return 0
        return 0
    print("  将更新 protocols[]：%s" % ("新增" if existing is None else "覆盖"))
    diff_keys = sorted(k for k in entry if not existing or existing.get(k) != entry.get(k))
    if diff_keys:
        print("  差异字段：%s" % ", ".join(diff_keys))

    if args.mode != "apply":
        print("  [--check] 未写盘（--apply 才合并写入）")
        return 0

    reg["protocols"] = merged
    # EOL 纪律：仓库 = LF（.gitattributes `* text=auto eol=lf`）——Windows 文本模式默认 CRLF，
    # 实测会把 registry.json 写成 CRLF 并被 check33 编码卫生判 FAIL（2026-09-22 实测修）。
    # 原子写（2026-09-30 收口）：registry.json 是**全仓消费真源**（verify 各 check、
    # `nf run`/`nf serve` 都读它），半截的 registry 会让并发读者当场判「registry 不可读」。
    # 读-改-写串行化（2026-10-01）：原子写只保证「读者不见半截」，**不保证不丢更新**——
    # 实测两个进程各「读→改→原子写」同一 JSON 会丢一条（最终只剩后写者那条）。registry 是
    # 共享真源，故取排他锁后**重读并重并**（merge_protocols 按 id 幂等，重并即可合并并发写入）。
    from core import atomic_write
    with atomic_write.lock_file(reg_path, what="registry.json（nf register --apply）"):
        with open(reg_path, encoding="utf-8") as f:
            latest = json_doc.loads(f.read(), dict, what=reg_path)
        latest["protocols"] = merge_protocols(latest.get("protocols") or [], [entry])
        atomic_write.write_text(reg_path,
                                json.dumps(latest, ensure_ascii=False, indent=2) + "\n")
    print(f"  ✓ 已写入 {reg_path}（protocols[] {len(cur)} → {len(merged)} 条，只增不删）")
    print("  下一步：跑 `bash verify.sh` 由 check14 ⑦ 元素级断言自证")
    return 0
