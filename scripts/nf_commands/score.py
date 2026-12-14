"""`nf score`：基线相对回归评分（绝对门之上的 no-silent-worsening 面）。"""
from __future__ import annotations

import json
import os
import sys
from datetime import datetime, timezone

from core import regression_score as rs


def run(args, root: str, machine_fail, existing_nonfile_issue, rel_display) -> int:
    """nf score：基线相对回归评分（绝对门之上的 no-silent-worsening 面）。"""
    import json as json
    from datetime import datetime, timezone

    from core import regression_score as rs
    try:
        cur = rs.evaluate(root)
        # 形状闸门（2026-09-30 同族扫）：`--baseline <目录>` 此前落到 load_baseline 抛裸
        # Errno；**不在场**仍允许（按空基线起手，`--write-baseline` 可落新基线）。
        _bi = existing_nonfile_issue(
            args.baseline, "--baseline",
            "修复指引：给基线 JSON 的**文件**路径（缺省 = protocol/score_baseline.json；"
            "不存在时会按空基线起手）")
        if _bi:
            return machine_fail(args, _bi, 1)
        base_rel = args.baseline or rs.DEFAULT_BASELINE
        base_path = (base_rel if os.path.isabs(base_rel)
                     else os.path.join(root, base_rel))
        if os.path.exists(base_path):
            # 格式闸门（2026-10-01）：坏基线此前落到外层的 `machine_fail(str(exc))`，
            # 回吐裸解析错（`Expecting property name…`）——与本命令 `--exceptions` 的门
            # 口径不一致（那边有「形如 …」的指引）。同一命令两个相邻旗标，判据必须同款。
            try:
                baseline = rs.load_baseline(base_path)
            except ValueError as exc:
                return machine_fail(
                    args, "基线不是合法 JSON：%s（%s）（修复指引：给 `nf score "
                          "--write-baseline` 产的基线件；缺省位 %s）" % (base_rel, exc,
                                                                    rs.DEFAULT_BASELINE), 1)
        else:
            baseline = {"schema": rs.SCHEMA}
        exceptions = []
        if args.exceptions:
            exc_path = (args.exceptions if os.path.isabs(args.exceptions)
                        else os.path.join(root, args.exceptions))
            # 形状 + 格式闸门（2026-10-01）：`--exceptions <目录/缺失件>` 此前抛裸
            # `[Errno 13]/[Errno 2]`（零指引），与 `--baseline` 同类。
            if not os.path.isfile(exc_path):
                return machine_fail(
                    args, "例外表不存在：%s（修复指引：`--exceptions` 给**在场 JSON 文件**，"
                          "形如 `[{\"signal\": \"…\", \"reason\": \"…\"}]`（例外只标注理由、"
                          "不隐藏回归）；不给即按零例外判）" % args.exceptions, 1)
            try:
                with open(exc_path, encoding="utf-8") as fh:
                    exceptions = json.load(fh)
            except ValueError as exc:
                return machine_fail(
                    args, "例外表不是合法 JSON：%s（修复指引：形如 "
                          "`[{\"signal\": \"…\", \"reason\": \"…\"}]`）" % exc, 1)
        out = rs.compare(cur, baseline, tolerance=args.tolerance,
                         exceptions=exceptions)
        if args.write_baseline:
            rs.save_baseline(base_path, cur,
                             recorded_at=datetime.now(timezone.utc)
                             .strftime("%Y-%m-%dT%H:%M:%SZ"),
                             note="nf score --write-baseline")
        if args.json:
            print(json.dumps({"kind": "score", "current": cur, "compare": out},
                              ensure_ascii=False, indent=2, sort_keys=True))
        else:
            print("== nf score（基线相对回归评分）==")
            print("  当前 %.2f · 基线 %.2f · delta %+.2f · 容差 %.2f"
                  % (out["current_score"], out["baseline_score"],
                     out["delta"], args.tolerance))
            print("  %s" % out["verdict"])
            for s in cur["signals"]:
                print("  · %-18s w=%.2f v=%.2f" % (s["name"], s["weight"], s["value"]))
            for r in out["regressed"]:
                print("    [REGRESS] %s %.4f → %.4f（%.4f）"
                      % (r["signal"], r["from"], r["to"], r["drop"]),
                      file=sys.stderr)
            if args.write_baseline:
                print("  基线已写入：%s" % rel_display(base_path))
        return 0 if out["ok"] else 1
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        return machine_fail(args, str(exc), 1)
