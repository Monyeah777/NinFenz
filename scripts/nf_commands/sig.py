"""`nf sig`：41 波C C1 —— 结构化签名（知识指纹）。"""
from __future__ import annotations

import json as _json
import os
import sys

from core import knowledge_sig as ks


def run(args, root: str, machine_fail, rel_to_root) -> int:
    """nf sig：41 波C C1 —— 结构化签名（知识指纹）。"""
    import json as _json

    from core import knowledge_sig as ks
    try:
        if args.verify:
            issues, stats = ks.verify_reproducible(root)
            print("== nf sig --verify（check25 同语义）==")
            print("  文档 %d · 可复现 %d" % (stats["docs"], stats["reproducible"]))
            for i in issues:
                print("  [FAIL] %s" % i, file=sys.stderr)
            if not issues:
                print("  ✓ 01-36 全量签名两遍一致（知识指纹稳定）"); return 0
            return 1
        targets = list(args.target) if args.target else ks.discover_docs(root)
        if not targets:
            print("  ✗ 未找到签名目标（缺省 = 根目录 01-36 编号方案文档）",
 file=sys.stderr); return 1
        out = []
        for t in targets:
            # 形状闸门（2026-09-30）：`nf sig <目录>` 此前落到读盘抛
            # `[Errno 13] Permission denied: '<机器绝对路径>'`，无指引 + 回吐机器路径。
            if not os.path.isfile(t if os.path.isabs(t) else os.path.join(root, t)):
                return machine_fail(
                    args, "签名目标不是文件：%s（修复指引：`nf sig` 收**文件**"
                          "（缺省 = 根目录 01-36 编号方案文档，`nf sig --verify` 做两遍"
                          "复现校验）；要签目录里的某一件，请指明具体文件名）" % t)
            rel = rel_to_root(t)
            sig = ks.build_signature(rel, root)
            out.append({"digest": ks.signature_digest(sig), "sig": sig})
        if args.json:
            print(_json.dumps({"kind": "sig", "count": len(out), "rows": out},
                              ensure_ascii=False, indent=2, sort_keys=True))
        else:
            print("== nf sig（%d 文档）==" % len(out))
            for r in out:
                s = r["sig"]
                print("  %s  %-10s %-8s %s  refs=%d" %
                      (r["digest"][:12], s["path"], s["doc_id"],
                       s["title"][:28], len(s["refs"])))
        return 0
    except (OSError, ValueError) as exc:
        return machine_fail(args, str(exc))
