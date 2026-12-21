"""Auto read-only ops 的 optional flags 元数据/argv 映射（从 argparse 自动推断，JSON 数据在 app/fixtures）。

只把 schema 里存在的可选 flag 映射为 argv；对 CLI 用 `--flag=value` 形式避免值被误当 option。
store_true/store_false 仅接受 bool；append 接受 string 数组；其它按标量 str()。
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, Set

_REPO = Path(__file__).resolve().parents[3]
_DOC = json.loads((_REPO / "app" / "fixtures" / "v7_cli_auto_flags.json").read_text(encoding="utf-8"))
OPS: Dict[str, dict] = _DOC["ops"]
SCHEMAS: Dict[str, dict] = {name: doc["schema"] for name, doc in OPS.items()}


def option_keys(name: str) -> Set[str]:
    return {o["dest"] for o in OPS.get(name, {}).get("options", []) if "skip" not in o}


def add_args(name: str, argv: list, req: Dict[str, Any]) -> list:
    for o in OPS.get(name, {}).get("options", []):
        if "skip" in o:
            continue
        key = o["dest"]
        if key not in req:
            continue
        val = req[key]
        if val is None:
            continue
        flag = o["flag"]
        action = o["action"]
        if action in ("store_true", "store_false"):
            if not isinstance(val, bool):
                raise ValueError("optional flag %s 需 boolean（收到 %s）" % (flag, type(val).__name__))
            if (action == "store_true" and val) or (action == "store_false" and not val):
                argv.append(flag)
            continue
        if action == "append":
            if not isinstance(val, list):
                raise ValueError("optional flag %s 需字符串数组" % flag)
            for item in val:
                if not isinstance(item, str):
                    raise ValueError("optional flag %s 数组元素需 string" % flag)
                argv.append(flag + "=" + item)
            continue
        argv.append(flag + "=" + str(val))
    return argv


__all__ = ["OPS", "SCHEMAS", "option_keys", "add_args"]