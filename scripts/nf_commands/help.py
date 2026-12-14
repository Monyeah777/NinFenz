"""`nf help [COMMAND]`：显示 nf 总帮助或指定子命令帮助。"""
from __future__ import annotations

import argparse
import sys


def run(args, build_parser) -> int:
    """nf help [COMMAND]：显示 nf 总帮助或指定子命令帮助。"""
    root = build_parser()
    command = getattr(args, "command", None)
    if command:
        for action in root._actions:
            if isinstance(action, argparse._SubParsersAction):
                choice = action.choices.get(command)
                if choice is not None:
                    choice.print_help()
                    return 0
        print("  ✗ 未知子命令：%s（nf --help 看全量）" % command, file=sys.stderr)
        return 2
    root.print_help()
    return 0
