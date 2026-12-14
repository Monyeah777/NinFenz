"""`nf serve [mcp.json]`：stdio JSON-RPC 服务（C1，MCP client 拉起）。"""
from __future__ import annotations

import os
import sys


def run(args, root: str, ingress_from, nf_version) -> int:
    """nf serve [mcp.json]：stdio JSON-RPC 服务（C1，MCP client 拉起）。

    默认路径（无参）= **实时仓库面**：不要求先产快照——直接起只读 resources/tools/prompts
    面（数据源 = 仓库只读扫描），适合 agent 密集重复调用（免掉「先 run 再 serve」两跳）。
    给快照路径时行为不变（烧快照面）。

    transport 纪律：stdout 只写 MCP 消息（换行分隔 JSON-RPC）——初始化说明走 stderr。
    """
    from core.mcp_runtime import McpRuntime, load_snapshot

    if getattr(args, "http", False):
        if getattr(args, "ops", False):
            print("  ✗ --ops 只挂在 stdio 面；--http 是固定只读端点（修复指引：去掉 --http，"
                  "用 stdio 挂 ops 面）", file=sys.stderr)
            return 2
        from core import http_api
        return http_api.serve("127.0.0.1", int(getattr(args, "port", 8765) or 0), root)

    if args.snapshot:
        label = os.path.basename(args.snapshot)
        try:
            snapshot = load_snapshot(args.snapshot)
        except OSError as exc:
            print("  ✗ 快照不可读：%s（修复指引：确认路径；或直接 `nf serve` 走实时仓库面，无需快照"
                "）"
                  % exc, file=sys.stderr)
            return 2
        except ValueError as exc:
            print("  ✗ 快照形状不合规：%s" % exc, file=sys.stderr)
            return 2
    else:
        label = "live（实时仓库面，无需快照）"
        snapshot = {"mcp": {"name": "nf-repo-live", "version": nf_version,
                            "resources": []}}
    print(f"== nf serve {label} =="
          f"（stdio JSON-RPC，Ctrl+C 退出）", file=sys.stderr)
    # 参数 ⇄ inputSchema 校验器**在此注入**（依赖倒置：mcp_runtime 是稳定侧，不反向依赖
    # 校验器；见其 __init__ docstring）——上架通道因此逐条执行 tools/list 里那份声明。
    from core import json_schema
    ops = bool(getattr(args, "ops", False))
    if ops:
        from core import mcp_ops as _ops
        ingress = ingress_from(args, extra_effects=_ops.SIDE_EFFECTS)
        runtime_cls = _ops.OpsRuntime
        print("== ops 工具面已挂载（%s）：写工具仍需 params._meta.consent=true =="
              % "、".join(_ops.ops_tool_names()), file=sys.stderr)
    else:
        ingress = ingress_from(args)
        runtime_cls = McpRuntime
    return runtime_cls(snapshot, schema_check=json_schema.json_schema_check,
                       ingress=ingress).serve_stdio()


