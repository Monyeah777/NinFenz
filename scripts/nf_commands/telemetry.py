"""`nf telemetry`：trace 记录 → OTel GenAI semconv 属性 / OTLP 形状。"""
from __future__ import annotations

import json
import os
import sys

from core import telemetry_semconv as ts


def run(args, root: str, machine_fail) -> int:
    """nf telemetry：trace 记录 → OTel GenAI semconv 属性 / OTLP 形状。"""
    import json as json

    from core import telemetry_semconv as ts
    tp = args.trace if os.path.isabs(args.trace) else os.path.join(root, args.trace)
    if not os.path.isfile(tp):
        print("  ✗ 目标不存在：%s（修复指引：给出在场 trace JSON 路径——单条记录或 "
              "{records:[...]}；`nf telemetry --help` 有形状说明）" % args.trace, file=sys.stderr)
        return 1
    try:
        records = ts.load_trace(args.trace)
    except (OSError, ValueError) as exc:
        return machine_fail(args, str(exc))
    if not records:
        print("  ✗ trace 为空或格式不识别（支持单条记录或 {records:[...]}）",
              file=sys.stderr)
        return 1
    if args.otlp:
        print(json.dumps({"kind": "telemetry-otlp",
                           **ts.to_export(records)}, ensure_ascii=False,
                          indent=2, sort_keys=False))
        return 0
    print("== nf telemetry（%d 记录 → semconv 属性）==" % len(records))
    for r in records:
        print("  %s" % ts.tool_name_of(r))
        for k, v in sorted(ts.attributes_for(r).items()):
            print("    %-28s %s" % (k, json.dumps(v, ensure_ascii=False)))
    return 0
