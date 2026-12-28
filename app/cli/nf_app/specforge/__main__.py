"""Opt-in local command, separate from the published nf CLI and MCP surface."""
from __future__ import annotations

import argparse
import sys

from ..canonical import canonical_text, loads_strict
from ..errors import AppError
from ..paths import repo_root
from . import astra, confirm, corpus, review, verify


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python -m nf_app.specforge")
    sub = parser.add_subparsers(dest="command", required=True)
    propose = sub.add_parser("review", help="print a read-only review to stdout")
    propose.add_argument("--sources", required=True, help="JSON mapping source id to repository path")
    propose.add_argument("--input-limit", type=int, default=64_000, help="estimated tokens")
    mode = propose.add_mutually_exclusive_group(required=True)
    mode.add_argument("--response", help="local JSON candidate or edited candidate")
    mode.add_argument("--astra", action="store_true", help="send selected English chunks to OpenAI (billable)")
    commit = sub.add_parser("confirm", help="confirm this exact review and render into a new directory")
    commit.add_argument("--proposal", required=True, help="review JSON or - for stdin")
    commit.add_argument("--by", required=True, help="human:<reviewer>")
    commit.add_argument("--confirm-digest", required=True, help="reviewed proposal_digest")
    commit.add_argument("--out", required=True)
    check = sub.add_parser("verify", help="recheck saved files and original sources")
    check.add_argument("--out", required=True)
    check.add_argument("--receipt-digest", required=True)
    args = parser.parse_args(argv)
    root = repo_root()
    try:
        if args.command == "review":
            sources = loads_strict(corpus.read(root, args.sources))
            response = None if args.astra else loads_strict(corpus.read(root, args.response))
            result = review(root, sources, response=response, input_limit=args.input_limit,
                            adapter=astra.astra if args.astra else None)
        elif args.command == "confirm":
            raw = sys.stdin.buffer.read() if args.proposal == "-" else corpus.read(root, args.proposal)
            result = confirm(root, loads_strict(raw), by=args.by, confirm_digest=args.confirm_digest, out=args.out)
        else:
            result = verify(root, args.out, args.receipt_digest)
        sys.stdout.buffer.write(canonical_text(result).encode("utf-8") + b"\n")
        return 0
    except AppError as exc:
        print(f"{exc.code} {exc.path or ''} {exc.message} {exc.fix}", file=sys.stderr)
        return exc.exit
    except (OSError, ValueError) as exc:
        print(f"SpecForge: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
