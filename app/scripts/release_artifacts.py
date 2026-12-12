#!/usr/bin/env python3
"""发布产物清单：记录 APK/AAB/MSI/DMG/目录 的路径、大小、SHA-256。

不签名、不公证；签名状态由平台工具另验，本清单只保证“交付的是哪一份字节”。
`--dir` 是为原生未打包发布（WinUI 绿色目录）留的形态：整棵树的**确定性摘要**
（按相对路径排序后逐文件 sha256 再汇总），大小计总和；任一层字节或路径变化即报红。

用法：
  python app/scripts/release_artifacts.py --apk ... --aab ... --out results/app/RELEASE_ARTIFACTS.json
  python app/scripts/release_artifacts.py --dir app/windows/dist/win-x64 --out results/app/RELEASE_ARTIFACTS.json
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


def tree_digest(path: Path) -> tuple[str, int]:
    """目录形态的确定性摘要：(sha256, 总字节)。按相对路径排序，路径与内容都进摘要。"""
    h = hashlib.sha256()
    total = 0
    for q in sorted((f for f in Path(path).rglob("*") if f.is_file()),
                    key=lambda f: f.relative_to(path).as_posix()):
        rel = q.relative_to(path).as_posix()
        digest = sha256(q)
        total += q.stat().st_size
        h.update((rel + "|" + digest).encode("utf-8"))
    return h.hexdigest(), total


def build(paths: list[tuple[str, Path]]) -> dict:
    files = []
    for kind, path in paths:
        p = Path(path)
        if kind == "dir":
            if not p.is_dir():
                raise FileNotFoundError(f"目录不存在: {p}")
            digest, size = tree_digest(p)
            files.append({"kind": "dir", "name": p.name, "path": _display(p),
                          "size": size, "sha256": digest, "signed": None})
            continue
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
    parser.add_argument("--dir", dest="dirs", action="append",
                        help="未打包目录形态（可重复）；整棵树的确定性摘要")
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
            ok = False
            if row.get("kind") == "dir":
                if p.is_dir():
                    digest, size = tree_digest(p)
                    ok = size == row["size"] and digest == row["sha256"]
            elif p.is_file():
                ok = p.stat().st_size == row["size"] and sha256(p) == row["sha256"]
            if not ok:
                print(f"产物变更: {p}", file=sys.stderr)
                return 1
        print("release artifacts unchanged")
        return 0
    paths = [(k, v) for k, v in (("apk", args.apk), ("aab", args.aab), ("msi", args.msi), ("dmg", args.dmg)) if v]
    paths += [("dir", d) for d in (args.dirs or [])]
    if not paths:
        print("至少给一个 --apk/--aab/--msi/--dmg/--dir", file=sys.stderr)
        return 2
    doc = build(paths)
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"wrote {args.out} ({len(doc['files'])} files)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
