"""V6-67 外部命令 fixture 工具（纯本地、无网络、不依赖 shell）。

用法：python step_tool.py MODE [args...]
  echo [extra...]          读 stdin JSON，输出 {"ok":true,"echo":<stdin>,"args":[extra...],"cwd_name":"tools"}
  sentinel <filename>      在 cwd 写一个 <filename> 哨兵文件（防穿越），输出 {"ok":true,"written":filename}
  fail <code> <message>    写 stderr 并以 code 退出（stdout 空）
  sleep <seconds>          睡 seconds 秒后再输出（用于超时 kill 测试）
  badjson                  输出非 JSON 文本，退出 0
  badschema                输出合法 JSON 但不符合 stdout_schema，退出 0
"""
import json
import os
import sys
import time
from pathlib import Path


def _read_stdin():
    raw = sys.stdin.buffer.read()
    try:
        return json.loads(raw.decode("utf-8")) if raw else None
    except Exception:
        return {"_raw": raw.decode("utf-8", errors="replace")}


def main(argv):
    if len(argv) < 2:
        sys.stderr.write("usage: step_tool.py MODE [args...]\n")
        return 2
    mode = argv[1]
    rest = argv[2:]
    if mode == "echo":
        value = _read_stdin()
        out = {"ok": True, "echo": value, "args": rest, "cwd_name": Path.cwd().name}
        sys.stdout.write(json.dumps(out, ensure_ascii=False, separators=(",", ":"), sort_keys=True))
        return 0
    if mode == "sentinel":
        _read_stdin()
        name = rest[0] if rest else "ran.txt"
        if Path(name).name != name or name in (".", ".."):
            sys.stderr.write("bad sentinel name\n")
            return 2
        p = Path.cwd() / name
        p.write_text("ran", encoding="utf-8")
        sys.stdout.write(json.dumps({"ok": True, "written": name}, separators=(",", ":")))
        return 0
    if mode == "fail":
        _read_stdin()
        code = int(rest[0]) if rest else 3
        msg = " ".join(rest[1:]) if len(rest) > 1 else "fixture failure"
        sys.stderr.buffer.write(("boom: " + msg + "\n").encode("utf-8"))
        return code
    if mode == "sleep":
        _read_stdin()
        time.sleep(float(rest[0]) if rest else 5.0)
        sys.stdout.write(json.dumps({"ok": True, "slept": True}, separators=(",", ":")))
        return 0
    if mode == "badjson":
        _read_stdin()
        sys.stdout.write("not-json{")
        return 0
    if mode == "badschema":
        _read_stdin()
        out = {"ok": True, "echo": {"value": 123}, "args": [], "cwd_name": "tools"}
        sys.stdout.write(json.dumps(out, ensure_ascii=False, separators=(",", ":"), sort_keys=True))
        return 0
    sys.stderr.write("unknown mode: %s\n" % mode)
    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
