"""`nf decide`：决策层统一入口（stub 走门禁口径；外部适配器为非门禁任务）。"""
from __future__ import annotations

import json
import os
import sys

from core import decision_layer as dl


def run(args, root: str, machine_fail) -> int:
    if args.state:
        sp = args.state if os.path.isabs(args.state) else os.path.join(root, args.state)
        if not os.path.isfile(sp):
            return machine_fail(
                args, "--state 不是文件：%s（修复指引：给**文件**路径——决策状态文本；"
                      "也可改用 `--state-text \"…\"` 直接内联）" % args.state, 1)
    qp = args.questions if os.path.isabs(args.questions) else os.path.join(root, args.questions)
    if not os.path.isfile(qp):
        return machine_fail(
            args, "--questions 不是文件：%s（修复指引：给**JSON 文件**——候选集/问题上报表，"
                  "形状见 docs/decision-layer.md；`nf decide --dry-run` 可先做决策层体检）"
                  % args.questions, 1)
    if args.state:
        with open(args.state, encoding="utf-8") as fh:
            state = fh.read()
    else:
        state = args.state_text
    try:
        with open(args.questions, encoding="utf-8") as fh:
            questions = json.load(fh)
    except ValueError as exc:
        return machine_fail(
            args, "--questions 不是合法 JSON：%s（修复指引：形状见 "
                  "docs/decision-layer.md；`nf decide --dry-run` 可先做决策层体检）" % exc, 1)
    req = {"state": state, "questions": questions}
    if args.dry_run:
        issues, stats = dl.scan(root)
        if args.json:
            print(json.dumps({"kind": "decide-dryrun", "issues": issues, "stats": stats},
                             ensure_ascii=False, indent=2, sort_keys=True))
        else:
            for i in issues:
                print("  [FAIL] %s" % i, file=sys.stderr)
            if not issues:
                print("  ✓ 决策层面体检通过（%s）" % dl.summary(stats))
        return 1 if issues else 0
    out = dl.decide(
        req,
        opts=dl.DecideOptions(
            adapter=args.adapter,
            endpoint=args.endpoint,
            model=args.model,
            timeout=args.timeout,
            root=root,
        ),
    )
    if args.json:
        print(json.dumps({"kind": "decide", **out},
                         ensure_ascii=False, indent=2, sort_keys=True))
    else:
        if out.get("status") == "abstained":
            print("  ⚠ abstained：%s" % out.get("reason"))
        else:
            for name, ans in (out.get("answers") or {}).items():
                if ans.get("type") == "choice":
                    print("  %-14s choice → %s（p=%.3f）"
                          % (name, ans.get("argmax"),
                             (ans.get("probs") or [0])[list(ans.get("options") or [])
                              .index(ans.get("argmax"))] if ans.get("options") else 0.0))
                elif ans.get("type") == "score":
                    print("  %-14s score → 期望值 %.2f（%s）"
                          % (name, ans.get("value", 0.0),
                             " ".join("%.2f" % p for p in ans.get("probs") or [])))
                else:
                    print("  %-14s noul → p(true)=%.3f" % (name, ans.get("p", 0.0)))
            meta = out.get("meta") or {}
            print("  （适配器 %s · calibrated=%s · 决策层不出现在门禁路径）"
                  % (meta.get("adapter"), meta.get("calibrated")))
    return 0 if out.get("status") == "ok" else 1
