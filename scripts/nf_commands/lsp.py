"""`nf lsp`：LSP 服务器（stdio）／客户端配置生成。"""
from __future__ import annotations

from core import lsp as lsp_mod


def run(args, root: str) -> int:
    """nf lsp：LSP 服务器（stdio）／客户端配置生成。"""
    from core import lsp as lsp_mod
    root = args.root or root
    if args.print_config:
        # 编辑器装配面：唯一真相 = lsp_client.render_client_config（docs/lsp.md 的示例由它产出）。
        print("# 目标编辑器：%s；仓库根：%s" % (args.print_config, root))
        from core import lsp_client as _lsp_client
        print(_lsp_client.render_client_config(args.print_config, root), end="")
        return 0
    return lsp_mod.LspServer(root=root, explicit_root=bool(args.root)).serve()
