"""`nf agent`：list / run（adapter 只接有界 task；输出契约 + parity）。"""
from __future__ import annotations

import json
import sys

from core import agent_adapter as aa


def run(args, root: str) -> int:
    """nf agent：list / run（adapter 只接有界 task；输出契约 + parity）。"""
    import json as json

    from core import agent_adapter as aa
    cmd = getattr(args, "agent_cmd", None)
    if cmd == "list":
        rows = aa.list_adapters()
        if getattr(args, "json", False):
            print(json.dumps({"kind": "agent-list", "adapters": rows},
                              ensure_ascii=False, indent=2, sort_keys=True))
        else:
            print("== nf agent list（%d）==" % len(rows))
            for row in rows:
                print("  %-15s %-11s %s · %s" % (row["id"], row["kind"],
                                                row["determinism"], row["desc"]))
        return 0
    if cmd == "run":
        from core import context_packer as cp
        from core import spec_compiler as sc
        if getattr(args, "assembly", False):
            from core import assembly_runtime as ar
            record = ar.run(args.intent, args.adapter, root, args.budget, args.role)
            status = str((record.get("run") or {}).get("status"))
            if getattr(args, "deliver", False):
                if status != "delivered":
                    print("✗ 未 delivered 不能打包（修复指引：先让装配运行时 delivered）",
                          file=sys.stderr)
                    return 1
                from core import delivery as dv
                from core import output_validation as ov
                intent = sc._load_intent_file(root, args.intent)
                task = sc.compile_intent(intent, root, args.intent)["tasks"][0]
                pack = cp.pack_task(task, root, args.budget, args.role)
                out = aa.run(args.adapter, task, pack, root)
                report = ov.validate(out, task, pack, root)
                pkg = dv.build(record, out, report, sidecar=bool(args.sidecar))
                dv.write_pack(pkg, root)
                issues, drep = dv.verify(pkg["dest_rel"], root)
                dv.write_report(drep, "results/delivery/delivery-report.json", root)
                if issues:
                    for item in issues[:5]:
                        print("  ✗ %s" % item, file=sys.stderr)
                    return 1
                print("  ✓ 交付包：%s（files=%d · sidecar=%s · ok=%s）"
                      % (pkg["dest_rel"], len(pkg["manifest"]["files"]),
                         pkg["manifest"]["sidecar"], drep["ok"]))
                return 0
            if getattr(args, "json", False):
                print(ar.render(record), end="")
            else:
                print("== nf agent run --assembly（%s）==" % args.adapter)
                print("  status=%s · pipeline=%s · steps=%d · checks=%d"
                      % (status, record["assembly"].get("pipeline"),
                         len((record.get("run") or {}).get("steps") or []),
                         len((record.get("run") or {}).get("checks") or [])))
                for item in (record.get("run") or {}).get("steps") or []:
                    print("  %s %s %s" % ("✓" if item.get("ok") else "✗",
                                          item.get("id"), item.get("detail")))
            return 0 if status == "delivered" else 1
        try:
            intent = sc._load_intent_file(root, args.intent)
            bundle = sc.compile_intent(intent, root, args.intent)
            task = bundle["tasks"][0]
            pack = cp.pack_task(task, root, args.budget, args.role)
            out = aa.run(args.adapter, task, pack, root)
        except (sc.SpecError, cp.PackError, aa.AdapterError) as exc:
            print("✗ %s：%s" % (exc.code, exc.message), file=sys.stderr)
            return 2
        report = aa.parity_report(task, pack, root)
        if getattr(args, "report", False):
            aa.write_report(report)
        payload = {"kind": "agent-run", "output": out, "report": report}
        if getattr(args, "json", False):
            print(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True))
        else:
            print("== nf agent run（%s）==" % args.adapter)
            print("  task %s · citations %s · parity %s"
                  % (task["slot"]["id"], ",".join(out["citations"]), report["parity"]))
            for item in report.get("issues") or []:
                print("  ✗ %s" % item)
        return 0 if report["parity"] else 1
    print("用法：nf agent {list|run}", file=sys.stderr)
    return 2
