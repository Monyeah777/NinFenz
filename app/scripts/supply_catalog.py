#!/usr/bin/env python3
"""供给目录与许可门禁（只登记元数据，不下载/不分发原始语料）。"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DEFAULT = ROOT / "app/fixtures/supply/sources.json"
SCHEMA = "nf-supply-sources/1"
ALLOWED_LICENSE = {"cleared", "needs-review", "licensed-only", "prohibited"}
ALLOWED_INGEST = {"metadata-only", "authorized-fetch", "derived-only"}
REQUIRED = ("id", "name", "provider", "kind", "declared_size", "modality", "domains",
            "license_status", "license", "source_url", "ingest", "nf_status",
            "provenance", "notes")


def load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def validate(doc: dict) -> list[str]:
    errors: list[str] = []
    if doc.get("schema") != SCHEMA:
        errors.append(f"schema 必须是 {SCHEMA}")
    policy = doc.get("policy") or {}
    if policy.get("raw_bulk_upload") is not False:
        errors.append("policy.raw_bulk_upload 必须为 false")
    if policy.get("license_required") is not True:
        errors.append("policy.license_required 必须为 true")
    ids = set()
    for i, source in enumerate(doc.get("sources") or []):
        prefix = f"sources[{i}]"
        for key in REQUIRED:
            if key not in source:
                errors.append(f"{prefix} 缺字段 {key}")
        sid = source.get("id")
        if not sid:
            errors.append(f"{prefix} 缺 id")
        elif sid in ids:
            errors.append(f"重复 id: {sid}")
        ids.add(sid)
        if source.get("license_status") not in ALLOWED_LICENSE:
            errors.append(f"{prefix} 非法 license_status: {source.get('license_status')}")
        if source.get("ingest") not in ALLOWED_INGEST:
            errors.append(f"{prefix} 非法 ingest: {source.get('ingest')}")
        if source.get("license_status") in {"needs-review", "licensed-only"} and source.get("nf_status") == "published":
            errors.append(f"{prefix} 许可未清时不能 published")
        if not source.get("provenance"):
            errors.append(f"{prefix} 缺 provenance")
    return errors


def cmd_validate(path: Path) -> int:
    errors = validate(load(path))
    if errors:
        print("供给目录非法：", file=sys.stderr)
        for error in errors:
            print(" -", error, file=sys.stderr)
        return 1
    print("supply catalog valid")
    return 0


def cmd_summary(path: Path) -> int:
    doc = load(path)
    rows = doc.get("sources") or []
    counts = {}
    for row in rows:
        counts[row.get("license_status")] = counts.get(row.get("license_status"), 0) + 1
    print(json.dumps({"sources": len(rows), "license_status": counts}, ensure_ascii=False, indent=2))
    return 0


def cmd_plan(path: Path, sid: str) -> int:
    doc = load(path)
    source = next((s for s in doc.get("sources", []) if s.get("id") == sid), None)
    if source is None:
        print(f"未知 source: {sid}", file=sys.stderr)
        return 1
    if source.get("license_status") != "cleared":
        print(json.dumps({
            "source": sid,
            "blocked": True,
            "reason": f"license_status={source.get('license_status')}；先完成许可审查",
        }, ensure_ascii=False, indent=2))
        return 0
    print(json.dumps({
        "source": sid,
        "stages": ["authorized-fetch", "normalize", "chunk", "semantic-block", "provenance-receipt", "publish-metadata-only"],
        "blocked": False,
    }, ensure_ascii=False, indent=2))
    return 0


def main(argv: list[str]) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    ap = argparse.ArgumentParser()
    ap.add_argument("--file", default=str(DEFAULT))
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("validate")
    sub.add_parser("summary")
    plan = sub.add_parser("plan")
    plan.add_argument("source")
    args = ap.parse_args(argv)
    path = Path(args.file)
    if args.cmd == "validate":
        return cmd_validate(path)
    if args.cmd == "summary":
        return cmd_summary(path)
    return cmd_plan(path, args.source)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
