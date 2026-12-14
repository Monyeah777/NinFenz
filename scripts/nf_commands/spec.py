"""`nf spec`：Spec Registry 查询（ls）/ intent→spec→task 编译（compile，WP-11）。"""
from __future__ import annotations

import json
import os
import sys


def run(args, root: str) -> int:
    """nf spec：Spec Registry 查询（ls）/ intent→spec→task 编译（compile，WP-11）。"""
    import json as json

    if getattr(args, "action", "ls") == "compile":
        from core import spec_compiler as sc
        if not getattr(args, "intent", None):
            print("✗ compile 需要 --intent FILE（%s）" % sc.GUIDE, file=sys.stderr)
            return 2
        try:
            intent = sc._load_intent_file(root, args.intent)
            bundle = sc.compile_intent(intent, root, args.intent)
        except sc.SpecError as exc:
            print("✗ %s：%s" % (exc.code, exc.message), file=sys.stderr)
            print("  %s" % exc.fix, file=sys.stderr)
            return 2
        issues = sc.validate_bundle(bundle, root)
        if issues:
            for item in issues[:5]:
                print("  ✗ %s" % item, file=sys.stderr)
            return 1
        if getattr(args, "json", False):
            print(sc.render(bundle), end="")
        else:
            print("== nf spec compile ==")
            print("  spec %s · digest %s…" % (bundle["spec"]["ref"],
                                              bundle["spec"]["digest"][:12]))
            for task in bundle["tasks"]:
                print("  task %s（context %s，budget %s tokens）"
                      % (task["slot"]["id"], task["context_refs"][0]["id"],
                         task["budget"]["max_tokens"]))
        return 0
    from core.registry_loader import load_registry

    reg_path = args.registry or os.path.join(root, "desktop", "src", "core", "registry.json")
    reg = load_registry(reg_path)
    if getattr(args, "json", False):
        # 机器面契约：命令面登记了 --json 就必须回 JSON 体（见 test_cli_error_framing
        # 的无参 --json 扫）。ls 此前忽略该开关，回的是人读文本。
        print(json.dumps({
            "kind": "spec-ls",
            "registry_schema_version": reg.registry_schema_version,
            "modules": len(reg.modules),
            "protocols": [
                {
                    "id": p.get("id"),
                    "schema_version": p.get("schema_version"),
                    "version": p.get("version") or "1.0.0",
                    "module_ids": p.get("module_ids") or [],
                }
                for p in (reg.protocols or [])
            ],
        }, ensure_ascii=False, indent=2, sort_keys=True))
        return 0
    print("== nf spec ls ==")
    print(f"  registry_schema_version: {reg.registry_schema_version}")
    print(f"  官方核心模块: {len(reg.modules)} 件")
    for p in reg.protocols or []:
        print(f"  {p.get('id')}: schema v{p.get('schema_version')}"
              f" · version {p.get('version') or '1.0.0'}"
              f" · {len(p.get('module_ids') or [])} 模块")
    return 0
