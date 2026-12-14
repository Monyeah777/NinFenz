"""`nf release`：发布前体检；--plan 出计划；--freeze [--apply] 按序走冻结链。"""
from __future__ import annotations

import os
import sys

from core import release_gate as rg


def run(args, root: str, release_freeze) -> int:
    """nf release：发布前体检；--plan 出计划；--freeze [--apply] 按序走冻结链。"""
    from core import release_gate as rg

    if getattr(args, "plan", False):
        import json as _json
        if getattr(args, "json", False):
            print(_json.dumps({"schema": "nf-release-plan/1", "steps": rg.plan(root)},
                              ensure_ascii=False, indent=2, sort_keys=True))
        else:
            print(rg.render_plan(root))
        return 0
    if getattr(args, "freeze", False):
        return release_freeze(args)
    if getattr(args, "json", False) and not getattr(args, "fast", False):
        # 机读发布面：确定性摘要（计划 + 前置 + golden 快照），供 CI/发布人留档；只读、不跑 verify。
        import json as _json
        man = rg.manifest(root)
        print(_json.dumps(man, ensure_ascii=False, indent=2, sort_keys=True))
        return 1 if man["issues"] else 0
    import subprocess  # nosec B404/B603/B607 —— 调用 ssh-keygen/git/hf（argv 列表、无 shell、路径经 which 解析）

    from core import posix_shell as psh
    from core import quality_baseline as qb

    issues, stats = qb.scan(root)
    print("== nf release check（发布前体检）==")
    print("  verify 版本 %s · check 数 %d（基线自描述一致：%s）"
          % (stats["verify_version"], stats["checks"],
             "OK" if not issues else "FAIL"))
    for i in issues:
        print("  [FAIL] %s" % i, file=sys.stderr)
    if args.fast:
        print("  --fast：跳过 verify.sh 全量（发布前请跑完整 nf release）")
        return 1 if issues else 0
    # P3（2026-10-18）：发布前必须走 **full 档**（默认档是 quick：静态 + 受影响测试，
    # 只给开发回路用）；--no-cache 保证发布体检是**真跑**而不是回放旧判定。
    argv = [psh.posix_shell(), "verify.sh", "--full", "--no-cache"]  # nosec B404/B603/B607
    rc = subprocess.run(argv, cwd=root).returncode
    gate_fail = bool(issues) or rc != 0
    if not gate_fail:
        from core import asset_ledger_projection as alp
        from core import instruction_step_audit as isa
        from core import payload_registry as pr
        for name, fn in (("资产 ledger", alp.verify),
                         ("指令审计", isa.scan),
                         ("载荷注册表", pr.scan)):
            f_issues, _ = fn(root)
            if f_issues:
                gate_fail = True
                print("  [FAIL] %s：%s" % (name, "；".join(f_issues[:3])),
                      file=sys.stderr)
            else:
                print("  ✓ %s 一致" % name)
        cov = subprocess.run([psh.posix_shell(), "scripts/per_module_coverage.sh", "30"],  # nosec B404/B603/B607 —— 调用 ssh-keygen/git/hf（argv 列表、无 shell、路径经 which 解析）
                             cwd=root).returncode
        if cov != 0:
            gate_fail = True
            print("  [FAIL] 逐模块覆盖率 < min30", file=sys.stderr)
        else:
            print("  ✓ 逐模块覆盖率 ≥ min30")
        # 静态检查（软依赖）：lint 此前只在 GitHub CI 跑，本地 pre-push（本命令）不含它，
        # 于是「未定义名」一类硬错会在本地积压、只在推送后才红（实测：core/disk_cache.py
        # 曾带 4 处 F821 进树）。这里按仓库软依赖纪律接入：ruff 不在场就跳过并明示，
        # 在场则以**仓库 ruff.toml 同口径**判死。
        lint = subprocess.run([sys.executable, "-m", "ruff", "check",
                               "desktop/src", "scripts"], cwd=root,
                              capture_output=True, text=True, encoding="utf-8",
                              errors="replace")
        lint_out = (lint.stdout or "") + (lint.stderr or "")
        if lint.returncode == 127 or "No module named" in lint_out:
            print("  [WARN] 缺 ruff（跳过静态检查；修复指引：pip install ruff）")
        elif lint.returncode != 0:
            gate_fail = True
            print("  [FAIL] ruff 静态检查未过（修复指引：python -m ruff check desktop/src scripts）",
                  file=sys.stderr)
        else:
            print("  ✓ ruff 静态检查零告警（仓库 ruff.toml 口径）")
        # 端到端（动态可执行面）：发布前体检必须覆盖「真链路跑通」，不能只看静态门禁。
        # 此前 e2e 只在 e2e-desktop.yml 独立跑，release-gate 不含它——发布前的绿灯
        # 因此不保证端到端可用（顶层化目标：e2e 纳入 release-gate）。
        e2e = subprocess.run([sys.executable, os.path.join("scripts", "e2e_desktop_headless.py")],
                             cwd=root)
        if e2e.returncode != 0:
            gate_fail = True
            print("  [FAIL] 端到端冒烟未过（修复指引：python scripts/e2e_desktop_headless.py）",
                  file=sys.stderr)
        else:
            print("  ✓ 端到端冒烟通过（官方 13 件 + M91/M92 + P04 → 装配 → 生成 → 断言）")
        # 机器可读报告新鲜度（静态可核验面）：已提交的 protocol/verification_report.json
        # 必须等于实时重算——否则门禁的「机器面结论」是过期的。
        vrpt = subprocess.run([sys.executable,
 os.path.join("scripts",
 "verify_report.py"),
 "--fresh"],
                              cwd=root, capture_output=True, text=True, encoding="utf-8",
                              errors="replace")
        if vrpt.returncode != 0:
            gate_fail = True
            tail = [l for l in ((vrpt.stderr or "") + (vrpt.stdout or "")).splitlines() if l.strip()][-2:]
            print("  [FAIL] 门禁机器可读报告过期或判据未过（修复指引：python scripts/verify_report."
                "py "
                  "--write）%s" % ("；" + " / ".join(tail) if tail else ""), file=sys.stderr)
        else:
            print("  ✓ 门禁机器可读报告新鲜（protocol/verification_report.json == 实时重算）")
    if gate_fail:
        print("  ✗ 发布体检未过（基线/verify）——禁止发布", file=sys.stderr)
        return 1
    print("  ✓ 发布体检通过：verify 全绿 + 基线自描述一致（可打 tag）")
    return 0
