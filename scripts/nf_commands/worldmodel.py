"""`nf worldmodel`：浏览确定性抽象状态契约（machine_contract.world_model）。"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

from core import conformance_scan as csc
from core import world_model as wm


def run(args, root: str, machine_fail, rel_out) -> int:
    """nf worldmodel：浏览确定性抽象状态契约（machine_contract.world_model）。"""
    import json as json
    from pathlib import Path

    from core import conformance_scan as csc
    from core import world_model as wm

    concrete = None
    if getattr(args, "state_path", None):
        # 形状 + 格式闸门（2026-10-01）：此前直接读盘 → 缺件时抛裸
        # `[Errno 2] No such file or directory: 'state.json'` 冒成「内部错误 + 机器路径」
        # （文档示例 `nf worldmodel --run --state state.json` 真跑即复现）。
        # 口径统一（2026-10-01）：相对路径按**仓库根**（与 `rel_out` / `_rel_to_root` 同；此前
        # 直接 `Path(args.state_path)` ⇒ 按进程 cwd，而本命令的错误消息自己写着「相对仓库根或
        # 绝对皆可」——**消息与行为不一致**，从仓外 cwd 跑必然误判「状态件不存在」）。
        sp = Path(rel_out(args.state_path))
        if not sp.is_file():
            return machine_fail(
                args, "状态件不存在：%s（修复指引：`--state` 给**在场**具体状态 JSON 文件"
                      "（相对仓库根或绝对皆可）；只想看抽象状态契约就跑 `nf worldmodel --walk`，"
                      "不带 `--state` 即按契约内建初值重放）" % args.state_path, 1)
        try:
            concrete = json.loads(sp.read_text(encoding="utf-8"))
        except ValueError as exc:
            return machine_fail(
                args, "状态件不是合法 JSON：%s（修复指引：`--state` 收状态 JSON 对象，"
                      "键名须与该模型契约的 world_slots 对应；对照 `nf worldmodel --walk`）"
                      % exc, 1)

    def _load(model):
        text = Path(root, model["source"]).read_text(encoding="utf-8")
        parsed = csc._fence_yaml(text, "machine_contract")
        return parsed.get("machine_contract", {}).get("world_model")

    def _run_one(model):
        contract = _load(model)
        if not isinstance(contract, dict):
            return None
        runtime = wm.WorldModelRuntime(contract)
        return runtime.replay_concrete(concrete) if concrete is not None else runtime.replay()

    issues, stats = wm.scan(root)
    if args.json and args.run:
        runs = []
        for m in stats["models"]:
            result = _run_one(m)
            if result is not None:
                runs.append({
                    "module": m["module"],
                    "source": m["source"],
                    "result": result,
                })
        print(json.dumps({"kind": "worldmodel-run", "issues": issues, "runs": runs},
                          ensure_ascii=False, indent=2, sort_keys=True))
    elif args.json:
        print(json.dumps({"kind": "worldmodel", "issues": issues, "stats": stats},
                          ensure_ascii=False, indent=2, sort_keys=True))
    else:
        print("== nf worldmodel（JEPA-inspired 确定性抽象状态契约 · check32 硬门）==")
        print("  模块 %d · 变量 %d · 相位 %d · 不变式 %d · checks %d · slots %d/%d"
              % (stats["modules"], stats["variables"],
                 stats["phases"], stats["invariants"],
                 stats.get("checks", 0), stats.get("slots", 0),
                 stats.get("slot_registry", 0)))
        for m in stats["models"]:
            print("  · %s（%s · initial=%s · %d phases · %d invariants · %d checks）"
                  % (m["module"], m["source"], m["initial_phase"],
                     m["phases"], m["invariants"], m.get("checks", 0)))
        if args.walk:
            for m in stats["models"]:
                contract = _load(m)
                if not isinstance(contract, dict):
                    continue
                seq, reason, repeat = wm.phase_sequence(contract)
                print("  → %s 重放：%s（终止=%s%s）"
                      % (m["module"], " → ".join(seq), reason,
                         " · 重复=" + str(repeat) if repeat else ""))
        if args.run:
            for m in stats["models"]:
                result = _run_one(m)
                if result is None:
                    continue
                print("  → %s 运行：%d steps（%s%s · digest=%s）"
                      % (m["module"], len(result["steps"]), result["reason"],
                         " · 重复=" + str(result["repeat"]) if result["repeat"] else "",
                         result.get("digest", "")[:12]))
                for step in result["steps"]:
                    print("    %d. %s → %s（guard=%s）"
                          % (step["step"], step["phase_from"], step["phase_to"],
                             step["guard"]))
        for i in issues:
            print("  [FAIL] %s" % i, file=sys.stderr)
    return 1 if issues else 0
