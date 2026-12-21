"""独立入口：python -m nf_app.commands.plugin_sandbox_cmd ...（不接 cli.py 注册表/能力面）。

与 `python -m nf_app.plugin_sandbox` 等价，均指向 nf_app.plugin_sandbox.main()。
"""
from __future__ import annotations

from .. import plugin_sandbox


def main(argv: list[str] | None = None) -> int:
    return plugin_sandbox.main(argv)


if __name__ == "__main__":
    raise SystemExit(main())
