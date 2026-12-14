"""`nf bench`：执行结果跑分（run / compare / report）。"""
from __future__ import annotations

import json
import os
from pathlib import Path

from core import bench


def run(args, root: str, machine_fail, file_shape_issue, rel_out, load_runs) -> int:
    """nf bench：执行结果跑分（run / compare / report）。"""
    import json as json
    from pathlib import Path

    from core import bench
    sub = getattr(args, "bench_cmd", None) or "run"
    if sub == "run":
        case_arg = args.case
        # 口径统一（2026-10-01）：相对路径按**仓库根**解析（与 `rel_out` / `_rel_to_root` 同）。
        # 此前用 `os.path.abspath(case_arg)` ⇒ 按进程 cwd 解析，从 `desktop/` 里跑
        # `--case desktop/tests/…` 必判「用例件不存在」（夹具明明在仓内）。
        case_abs = os.path.abspath(case_arg if os.path.isabs(case_arg)
                                   else os.path.join(root, case_arg))
        if os.path.isdir(case_abs):
            case_abs = os.path.join(case_abs, "case.json")
        case_path = os.path.relpath(case_abs, root)
        # 输入校验前置（2026-09-30）：`--case` 给目录但目录里没有 `case.json` 时，此前
        # `load_case` 直接抛 OSError 冒到 CLI 兜底——报成「内部错误」并回吐机器绝对路径。
        # 形状闸门（2026-09-30 二扫）：**文件当目录用**也走这条——`--case README.md` 此前
        # 过了 is_file 检查，到 `load_case` 才抛 JSON 解析错误（无指引）。夹具件名恒为
        # `case.json`（docs/bench.md 与 fixtures 皆然），故按「目录含 case.json，或直接给
        # 该 case.json」收，其余一律干净拒。
        case_p = Path(root, case_path)
        if not (case_p.is_file() and case_p.name == "case.json"):
            return machine_fail(
                args, "用例件不存在：%s（修复指引：`--case` 给**含 case.json 的夹具目录**，"
                      "如 desktop/tests/fixtures/benchmark/suite/p06-techdoc；"
                      "也可直接给该 case.json 的路径；`nf bench report <runs.json>` "
                      "可先看已有跑次）" % case_path, 1)
        try:
            # 形状闸门（2026-09-30 同族扫）：`--artifact <目录>` 此前落到读盘抛裸 Errno。
            _ai = file_shape_issue(
                args.artifact, "--artifact",
                "修复指引：给被评产物的 md **文件**路径（缺省 = 用例自带的 "
                "default_artifact）")
            if _ai:
                return machine_fail(args, _ai, 1)
            artifact = args.artifact or bench.load_case(Path(root, case_path))["default_artifact"]
            run = bench.evaluate(root, case_path, artifact, model=args.model)
        except (OSError, ValueError, KeyError) as exc:
            return machine_fail(args, str(exc), 1)
        if args.out:
            # 形状闸门 + 兜底（2026-09-30 二扫）：`--out <目录>` 此前落到 `open` 抛
            # IsADirectoryError，而这段写在 try 之外 ⇒ 一路冒到 CLI 兜底报「内部错误：
            # [Errno 13] Permission denied: '<作者机绝对路径>'」。
            outp = rel_out(args.out)
            if os.path.isdir(outp):
                return machine_fail(
                    args, "--out 落点是目录：%s（修复指引：给**文件**路径，如 "
                          "runs/<名>.json）" % args.out, 1)
            try:
                from core import atomic_write  # 跑分存档：原子写
                atomic_write.write_text(outp, json.dumps(
                    run, ensure_ascii=False, indent=2, sort_keys=True) + "\n")
            except OSError as exc:
                return machine_fail(args, "写跑分失败：%s（修复指引：给可写文件路径）"
                                     % exc, 1)
        if args.json:
            print(json.dumps({"kind": "bench-run", **run},
                              ensure_ascii=False, indent=2, sort_keys=True))
        else:
            print("== nf bench run：%s ==" % run["case"])
            print("  产物 %s（%s）· 模型 %s" % (run["artifact"],
                                              run["artifact_digest"][:12],
                                              run["model"] or "-"))
            for k, v in sorted(run["scores"].items()):
                print("  %-14s %.4f" % (k, v))
            print("  总分 %.2f（下限 %.0f）→ %s" % (run["total"], run["floor"],
                                                   run["verdict"]))
            for i in run["detail"]["issues"][:4]:
                print("    · %s" % i[:110])
        return 0 if run["verdict"] != "fail" else 1
    try:
        runs = load_runs(args.runs)
    except (OSError, ValueError) as exc:
        return machine_fail(args, str(exc), 1)
    if sub == "compare":
        doc = bench.compare(runs)
        if args.json:
            print(json.dumps({"kind": "bench-compare", **doc},
                              ensure_ascii=False, indent=2, sort_keys=True))
        else:
            print("== nf bench compare（%d 跑）==" % doc["runs"])
            for r in doc["ranking"]:
                print("  %-14s %-16s %6s %s" % (r["run"], r["model"] or "-",
                                                r["total"], r["verdict"]))
            for k, v in sorted(doc["dims"].items()):
                print("    · %-14s 均值 %.4f 极差 %.4f" % (k, v["mean"], v["spread"]))
            if doc["regressions_vs_best"]:
                print("  相对最佳回落 %d 项（前 3）：" % len(doc["regressions_vs_best"]))
                for g in doc["regressions_vs_best"][:3]:
                    print("    · %s %s %.4f→%.4f" % (g["run"], g["dim"], g["from"], g["to"]))
        return 0
    md = bench.report_markdown(bench.compare(runs))
    print(md if not args.json else json.dumps({"kind": "bench-report",
                                                "markdown": md},
                                               ensure_ascii=False, indent=2))
    return 0


