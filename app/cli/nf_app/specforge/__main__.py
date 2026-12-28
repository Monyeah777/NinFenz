"""Opt-in local command, separate from the published nf CLI and MCP surface."""
from __future__ import annotations

import argparse
import sys
import time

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
    produce = sub.add_parser("produce", help="run review, one explicit confirm, render and verify in one command")
    produce.add_argument("--sources", required=True, help="JSON mapping source id to repository path")
    produce.add_argument("--input-limit", type=int, default=64_000, help="estimated tokens")
    pmode = produce.add_mutually_exclusive_group(required=True)
    pmode.add_argument("--response", help="local JSON candidate or edited candidate")
    pmode.add_argument("--astra", action="store_true", help="send selected English chunks to OpenAI (billable)")
    produce.add_argument("--by", required=True, help="human:<reviewer>")
    produce.add_argument("--out", required=True)
    args = parser.parse_args(argv)
    root = repo_root()
    try:
        if args.command == "produce":
            started = time.perf_counter()
            sources = loads_strict(corpus.read(root, args.sources))
            response = None if args.astra else loads_strict(corpus.read(root, args.response))
            proposal = review(root, sources, response=response, input_limit=args.input_limit,
                              adapter=astra.astra if args.astra else None)
            body = proposal["candidate"]
            counts = {key: len(body.get(key, [])) for key in
                      ("modules", "slots", "gates", "acceptance", "conflicts", "unsupported", "open_questions")}
            print(f"SpecForge review: state={proposal['state']} sources={len(proposal['sources'])} "
                  + " ".join(f"{key}={value}" for key, value in counts.items())
                  + f" proposal_digest={proposal['proposal_digest']}", file=sys.stderr)
            if proposal["state"] != "pending_confirmation":
                print("SpecForge: not confirmable; review JSON follows. Nothing was written.", file=sys.stderr)
                sys.stdout.buffer.write(canonical_text(proposal).encode("utf-8") + b"\n")
                return 2
            print(f"Type 'confirm' to accept this exact review and write {args.out}; anything else cancels:",
                  file=sys.stderr, end=" ", flush=True)
            if sys.stdin.readline().strip() != "confirm":
                print("\nSpecForge: cancelled; nothing was written.", file=sys.stderr)
                return 1
            result = confirm(root, proposal, by=args.by, confirm_digest=proposal["proposal_digest"], out=args.out)
            verify(root, args.out, result["receipt_digest"])
            print(f"SpecForge: confirmed, rendered and verified in {time.perf_counter() - started:.2f}s",
                  file=sys.stderr)
        elif args.command == "review":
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
