"""`nf check`：单对象策略体检 + 意图编译器（cc_check 的判定面与编译面）。"""
from __future__ import annotations

import json

from core import check_compile, check_policy


def run(args, machine_fail, rel_out, check_intent_from_text, check_compile_cmd) -> int:
    """nf check：单对象策略体检 + 意图编译器（cc_check 的判定面与编译面）。"""
    import json as json

    from core import check_compile, check_policy
    if getattr(args, "list_rules", False):
        table = check_compile.rules_table()
        if args.json:
            print(json.dumps(table, ensure_ascii=False, indent=2, sort_keys=True))
            return 0
        print("== 可编译的意图规则 ==")
        for row in table["compilable"]:
            extra = "（可选：" + ", ".join(row["optional"]) + "）" if row["optional"] else ""
            print(f"  {row['rule']:<20} {row['why']}{extra}")
        print("== 明确不可表达（会进 unsupported，不会静默丢弃）==")
        for row in table["unsupported"]:
            print(f"  {row['rule']:<20} {row['why']} → 需要：{row['needs']}")
        return 0
    if getattr(args, "intent_from_text", ""):
        return check_intent_from_text(args)
    if getattr(args, "compile", ""):
        return check_compile_cmd(args)
    if not args.object or not args.policy:
        return machine_fail(args, "用法：nf check <对象> --policy <策略.json> ｜ "
                                   "nf check --compile <意图.json> [--out 策略.json] ｜ "
                                   "nf check --list-rules（修复指引：三选一，别空跑）", 2)
    try:
        policy = check_policy.load(rel_out(args.policy))
        res = check_policy.check(rel_out(args.object), policy)
    except (OSError, ValueError) as exc:
        return machine_fail(args, str(exc), 2)
    if args.json:
        print(json.dumps(res, ensure_ascii=False, indent=2, sort_keys=True))
    else:
        title = res["policy_id"] or "未命名策略"
        print(f"== nf check（{title} · 策略 {res['policy_digest'][:16]}）==")
        for f in res["findings"]:
            mark = "✓" if f["ok"] else ("✗" if f["severity"] == "fail" else "!")
            print(f"  {mark} {f['rule']:<24} {f['detail']}")
            if not f["ok"]:
                print(f"    → {f['fix']}")
        print(f"  判定：{res['verdict']}（fail {res['failed']} · warn {res['warned']}）")
    return 0 if res["verdict"] == "ok" else 1
