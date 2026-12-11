#!/usr/bin/env python3
"""发布产物清单：记录 APK/AAB/MSI/DMG 的路径、大小、SHA-256。

不签名、不公证；签名状态由平台工具另验，本清单只保证“交付的是哪一份字节”。
用法：
  python app/scripts/release_artifacts.py --apk ... --aab ... --out results/app/RELEASE_ARTIFACTS.json
  python app/scripts/release_artifacts.py --check results/app/RELEASE_ARTIFACTS.json
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCHEMA = "nf-release-artifacts/1"


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _display(path: Path) -> str:
    try:
        return path.resolve().relative_to(ROOT).as_posix()
    except ValueError:
        return path.resolve().as_posix()


def build(paths: list[tuple[str, Path]]) -> dict:
    files = []
    for kind, path in paths:
        p = Path(path)
        if not p.is_file():
            raise FileNotFoundError(f"{kind} 不存在: {p}")
        files.append({
            "kind": kind,
            "name": p.name,
            "path": _display(p),
            "size": p.stat().st_size,
            "sha256": sha256(p),
            "signed": None,
        })
    return {"schema": SCHEMA, "files": files}


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--apk")
    parser.add_argument("--aab")
    parser.add_argument("--msi")
    parser.add_argument("--dmg")
    parser.add_argument("--out", required=True)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args(argv)
    if args.check:
        doc = json.loads(Path(args.out).read_text(encoding="utf-8"))
        if doc.get("schema") != SCHEMA:
            print("schema 不符", file=sys.stderr)
            return 1
        for row in doc["files"]:
            p = Path(row["path"])
            if not p.is_absolute():
                p = ROOT / p
            if not p.is_file() or p.stat().st_size != row["size"] or sha256(p) != row["sha256"]:
                print(f"产物变更: {p}", file=sys.stderr)
                return 1
        print("release artifacts unchanged")
        return 0
    paths = [(k, v) for k, v in (("apk", args.apk), ("aab", args.aab), ("msi", args.msi), ("dmg", args.dmg)) if v]
    if not paths:
        print("至少给一个 --apk/--aab/--msi/--dmg", file=sys.stderr)
        return 2
    doc = build(paths)
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"wrote {args.out} ({len(doc['files'])} files)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
