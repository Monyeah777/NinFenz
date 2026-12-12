#!/usr/bin/env python3
"""发布门禁：产物哈希 + 平台签名状态；未签名默认 fail-closed。

用法：
  python app/scripts/release_gate.py --manifest results/app/RELEASE_ARTIFACTS-2026-12-07.json
  python app/scripts/release_gate.py --manifest ... --allow-unsigned   # 仅内部 RC
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCHEMA = "nf-release-gate/1"


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def tree_digest(path: Path) -> str:
    """目录形态的确定性摘要（与 release_artifacts.tree_digest 同口径）。"""
    h = hashlib.sha256()
    for q in sorted((f for f in Path(path).rglob("*") if f.is_file()),
                    key=lambda f: f.relative_to(path).as_posix()):
        rel = q.relative_to(path).as_posix()
        h.update((rel + "|" + sha256(q)).encode("utf-8"))
    return h.hexdigest()


def _run(cmd: list[str], timeout: int = 60, env: dict[str, str] | None = None) -> tuple[int, str]:
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout, env=env)
    return proc.returncode, (proc.stdout + proc.stderr)


def signature(kind: str, path: Path) -> tuple[str, str]:
    kind = kind.lower()
    if kind == "apk":
        apksigner = os.environ.get("APKSIGNER") or shutil.which("apksigner")
        if not apksigner:
            for parent in (os.environ.get("ANDROID_HOME", ""), os.environ.get("ANDROID_SDK_ROOT", "")):
                if parent:
                    hits = sorted(Path(parent).glob("build-tools/*/apksigner*"))
                    if hits:
                        apksigner = str(hits[-1])
                        break
        if not apksigner:
            return "unknown", "apksigner 不可用"
        code, out = _run([apksigner, "verify", "--print-certs", str(path)])
        return ("signed" if code == 0 else "unsigned"), out.strip()[-400:]
    if kind == "aab":
        jarsigner = shutil.which("jarsigner")
        if not jarsigner:
            return "unknown", "jarsigner 不可用"
        env = dict(os.environ)
        env["JAVA_TOOL_OPTIONS"] = "-Duser.language=en -Duser.country=US"
        code, out = _run([jarsigner, "-verify", "-strict", str(path)], env=env)
        unsigned = code != 0 or "unsigned" in out.lower()
        return ("unsigned" if unsigned else "signed"), out.strip()[-400:]
    if kind == "msi":
        ps = shutil.which("powershell") or shutil.which("pwsh")
        if not ps:
            return "unknown", "PowerShell 不可用"
        script = (
            "$s=Get-AuthenticodeSignature -LiteralPath '" + str(path).replace("'", "''") + "';"
            "Write-Output ('STATUS=' + $s.Status);"
            "if ($s.SignerCertificate) { Write-Output ('SUBJECT=' + $s.SignerCertificate.Subject) }"
        )
        code, out = _run([ps, "-NoProfile", "-Command", script])
        if code != 0:
            return "unknown", out.strip()[-400:]
        status = next((line.split("=", 1)[1] for line in out.splitlines() if line.startswith("STATUS=")), "")
        return ("signed" if status == "Valid" else "unsigned"), out.strip()[-400:]
    if kind == "dir":
        return "unsigned", "目录形态（未打包）：无 Authenticode 签名，内部 exe 的签名需另验"
    if kind == "dmg":
        return "unknown", "Windows 无法验证 Apple 公证；需 spctl/stapler"
    return "unknown", f"未知产物类型 {kind}"


def main(argv: list[str]) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    ap = argparse.ArgumentParser()
    ap.add_argument("--manifest", default="results/app/RELEASE_ARTIFACTS-2026-12-07.json")
    ap.add_argument("--allow-unsigned", action="store_true")
    args = ap.parse_args(argv)

    doc = json.loads((ROOT / args.manifest).read_text(encoding="utf-8"))
    rows = []
    hash_ok = True
    signed_ok = True
    for row in doc.get("files", []):
        path = Path(row["path"])
        if not path.is_absolute():
            path = ROOT / path
        if row.get("kind") == "dir":
            exists = path.is_dir()
            actual = tree_digest(path) if exists else ""
            size_ok = exists and sum(q.stat().st_size for q in path.rglob("*") if q.is_file()) == row.get("size")
        else:
            exists = path.is_file()
            actual = sha256(path) if exists else ""
            size_ok = exists and path.stat().st_size == row.get("size")
        digest_ok = actual == row.get("sha256")
        hash_ok = hash_ok and exists and size_ok and digest_ok
        status, detail = signature(row.get("kind", ""), path) if exists else ("missing", "文件不存在")
        if status != "signed":
            signed_ok = False
        rows.append({
            "kind": row.get("kind"),
            "name": row.get("name"),
            "exists": exists,
            "size_ok": bool(size_ok),
            "sha256_ok": bool(digest_ok),
            "signature": status,
            "detail": detail,
        })
    ok = hash_ok and (args.allow_unsigned or signed_ok)
    out = {
        "schema": SCHEMA,
        "manifest": args.manifest,
        "ok": ok,
        "allow_unsigned": args.allow_unsigned,
        "hashes_ok": hash_ok,
        "all_signed": signed_ok,
        "files": rows,
    }
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
