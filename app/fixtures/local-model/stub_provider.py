#!/usr/bin/env python3
"""V6-51 本地 provider stub（fixture）：从 stdin 读 provider request，stdout 输出单个 JSON 对象 {"output": ..., "usage": ...}。
不建立任何网络连接（network_calls 恒为 0）；--version 打印本地版本；mode 由 --mode <name> 参数选择（ok/bad_json/empty/nonzero/sleep/schema_invalid/constraint_invalid/acceptance_invalid/pack_ok/pack_invalid/extra_field）。"""
import json
import os
import sys
import time

def emit(obj):
    sys.stdout.buffer.write(json.dumps(obj, ensure_ascii=False).encode("utf-8") + b"\n")
    sys.stdout.buffer.flush()

def mode_from_argv(argv):
    if "--mode" in argv:
        i = argv.index("--mode")
        if i + 1 < len(argv):
            return argv[i + 1]
    return "ok"

def main():
    argv = sys.argv[1:]
    mode = mode_from_argv(argv)
    if "--version" in argv:
        if mode == "check_sleep":
            time.sleep(5)
        if mode == "check_nonzero":
            print("stub forced nonzero check", file=sys.stderr)
            return 2
        if mode == "check_empty":
            return 0
        print("nf-local-stub 1.0.0")
        return 0
    if os.environ.get("NF_FAKE_API_KEY") or os.environ.get("NF_STUB_SECRET_TOKEN"):
        print("secret env leaked to stub", file=sys.stderr)
        return 9
    if mode == "sleep":
        time.sleep(5)
    raw = sys.stdin.buffer.read().decode("utf-8")
    try:
        req = json.loads(raw)
    except Exception as exc:
        print("bad provider request: %s" % exc, file=sys.stderr)
        return 3
    ctx = req.get("context") or {}
    digest = str(ctx.get("context_digest", ""))
    text_ = str(ctx.get("context_text", ""))
    usage = {
        "context_digest_seen": digest,
        "context_text_chars": len(text_),
        "model_seen": req.get("model"),
        "network_calls": 0,
        "stub_version": "1.0.0",
        "env_forwarded": sorted([k for k in os.environ.keys() if k.upper() in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY")]),
        "env_proxy_http": os.environ.get("HTTP_PROXY", "<absent>"),
        "secret_leak_canary_seen": False,
        "unlisted_probe_seen": bool(os.environ.get("NF_UNLISTED_PROBE")),
    }
    if mode == "bad_json":
        print("not json at all")
        return 0
    if mode == "empty":
        return 0
    if mode == "nonzero":
        print("stub forced nonzero", file=sys.stderr)
        return 2
    if mode == "schema_invalid":
        emit({"output": {"text": 123}, "usage": usage})
        return 0
    if mode == "constraint_invalid":
        text = "本地模型验收通过 [inputs/brief.md] " + ("x" * 80)
    elif mode == "acceptance_invalid":
        text = "本地模型完成 [inputs/brief.md]"
    elif mode == "pack_ok":
        text = "本地模型验收通过 额外要求 [inputs/brief.md]"
    elif mode == "pack_invalid":
        text = "本地模型验收通过 [inputs/brief.md]"
    elif mode == "extra_field":
        emit({"output": {"text": "本地模型验收通过 [inputs/brief.md]", "extra": 1}, "usage": usage})
        return 0
    else:
        text = "本地模型验收通过 [inputs/brief.md] ctx=" + digest[:8]
    emit({"output": {"text": text}, "usage": usage})
    return 0

if __name__ == "__main__":
    sys.exit(main())
