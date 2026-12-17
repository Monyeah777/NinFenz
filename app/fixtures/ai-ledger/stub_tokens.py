#!/usr/bin/env python3
"""V6-52 本地 provider stub（fixture）：在 V6-51 协议上额外报告 usage tokens（prompt/completion/total），
用于验证 ai-ledger 采集 local-run 的 token/cost 归一化。不建立任何网络连接。
"""
import json
import sys

def main():
    argv = sys.argv[1:]
    if "--version" in argv:
        print("nf-ai-ledger-stub 1.0.0")
        return 0
    raw = sys.stdin.buffer.read().decode("utf-8")
    req = json.loads(raw)
    ctx = req.get("context") or {}
    digest = str(ctx.get("context_digest", ""))
    out = {"text": "本地模型验收通过 [inputs/brief.md] ctx=" + digest[:8]}
    usage = {"prompt_tokens": 12, "completion_tokens": 7, "total_tokens": 19}
    sys.stdout.buffer.write(json.dumps({"output": out, "usage": usage}, ensure_ascii=False).encode("utf-8") + b"\n")
    sys.stdout.buffer.flush()
    return 0

if __name__ == "__main__":
    sys.exit(main())
