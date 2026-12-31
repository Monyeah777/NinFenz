"""`nf plan-token`：一次性计划令牌的签发/摘要/查看（写盘必须消费）。"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path


def run(args, root: str) -> int:
    from core import plan_token as pt
    cmd = getattr(args, "plan_token_cmd", "")
    if cmd == "digest":
        try:
            text = Path(args.path).read_text(encoding="utf-8")
        except OSError as exc:
            print(f"✗ 读不出文件：{exc}", file=sys.stderr)
            return 1
        digest = pt.digest_text(text)
        if getattr(args, "json", False):
            print(f'{{"sha256": "{digest}"}}')
        else:
            print(digest)
        return 0
    if cmd == "issue":
        try:
            tok = pt.issue(args.plan, args.subject_digest, args.confirm_phrase, args.ttl,
                           int(time.time()) if args.now is None else int(args.now))
        except ValueError as exc:
            print(f"✗ 签发失败：{exc}", file=sys.stderr)
            return 1
        try:
            pt.save(args.out, tok)
        except OSError as exc:
            print(f"✗ 令牌落盘失败：{exc}（修复指引：给可写文件路径）", file=sys.stderr)
            return 1
        print(f"✓ 令牌已签发：{args.out}（TTL {args.ttl}s · 单次消费）")
        return 0
    if cmd == "show":
        try:
            tok = pt.load(args.token)
        except ValueError as exc:
            print(f"✗ {exc}", file=sys.stderr)
            return 1
        if getattr(args, "json", False):
            print(json.dumps(tok, ensure_ascii=False, indent=2, sort_keys=True))
        else:
            print(f"令牌：{args.token}")
            print(f"  主体摘要：{tok.get('subject_digest')}")
            print(f"  到期：{tok.get('expires_at')} · 已消费：{tok.get('consumed')}")
        return 0
    print("✗ 未知 plan-token 子命令", file=sys.stderr)
    return 2
