"""`nf demo`：一键演示（官方标准管线 P01 全链 → 导出）。"""
from __future__ import annotations

import os
import sys
import tempfile
import time

from core.pipeline import PipeOptions, pipe
from core.pipeline_loader import load_pipeline_file


def run(args, root: str, machine_fail, open_store, seed_store) -> int:
    """nf demo：一键演示（官方标准管线 P01 全链 → 导出）。"""
    import tempfile
    import time

    from core.pipeline import PipeOptions, pipe
    from core.pipeline_loader import load_pipeline_file
    pipeline_path = os.path.join(root, "03_管线库", "P01_标准管线.md")
    pipeline = load_pipeline_file(pipeline_path)
    if pipeline is None:
        print("  ✗ 演示管线解析失败：%s" % pipeline_path, file=sys.stderr)
        return 1
    store, err = open_store(args)          # NF_HOME 不可用 ⇒ 干净拒绝（2026-10-01）
    if err is not None:
        return err
    stats = seed_store(store)
    dest = args.dest or tempfile.mkdtemp(prefix="nf_demo_")
    # 形状闸门（2026-10-01）：`--dest <文件>` 此前落到 makedirs 抛 `[WinError 183]`
    # 冒成「内部错误 + 机器路径」（与 `nf render --dest` 同类）。
    if os.path.exists(dest) and not os.path.isdir(dest):
        return machine_fail(
            args, "--dest 落点是文件：%s（修复指引：`--dest` 给**目录**（缺省 = 系统临时目录）；"
                  "产物文件名由本命令决定）" % dest, 2)
    t0 = time.time()
    selected = ["通用类:M00", "通用类:M50", "通用类:M80"]
    r = pipe(
        store,
        pipeline,
        selected,
        opts=PipeOptions(include_references=True, fmt="md", dest_dir=dest),
    )
    elapsed = time.time() - t0
    print("== nf demo（一键演示 · P01 官方标准管线）==")
    print("  seed 装载：官方核心 %d 件" % stats["core"])
    print("  全链计时：%.1f s（retrieve→compose→gate→export）" % elapsed)
    print("  质量门：PASS %d · WARN %d · FAIL %d"
          % (r.gate.n_pass, r.gate.n_warn, r.gate.n_fail))
    if r.export is not None and r.export.files:
        for f in r.export.files:
            print("  产物：%s" % f)
        print("  装载：产物可直接投稿/入库，或作为装配样例分发")
    return 0 if r.ok else 1


