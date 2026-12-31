"""Windows IADE internal quality baseline + ratchet.

Measures app/windows/src/**/*.cs (excluding bin/obj):
  - layer line counts
  - member-block spans (string/comment-masked brace scanner)
  - smell counts (async void, null-forgiving, empty catch, JSON-at-UI, ...)

Usage:
  python scripts/windows_internal_quality_ratchet.py --write
  python scripts/windows_internal_quality_ratchet.py --check

--check fails if any metric is worse than the recorded baseline (ratchet only down).
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

_SRC_DIR = Path(__file__).resolve().parents[1] / "desktop" / "src"
if str(_SRC_DIR) not in sys.path:
    sys.path.insert(0, str(_SRC_DIR))
from core import atomic_write  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "app" / "windows" / "src"
PAGES = ROOT / "app" / "windows" / "src" / "NFStudio.App" / "Pages"
BASELINE = ROOT / "results" / "app" / "WINDOWS_IADE_QUALITY_BASELINE-2026-12-23.json"
SCHEMA = "nf-windows-internal-quality-baseline/1"

_TARGETS = {
    "max_member_block_lines": 60,
    "member_blocks_ge_100": 0,
    "async_void": 0,
    "null_forgiving": 0,
    "empty_catch": 0,
    "get_awaiter_result": 0,
    "cancellation_token_min": 200,
}


def _mask_cs(text: str) -> str:
    out = []
    i = 0
    n = len(text)
    state = 0  # 0 code, 1 line, 2 block, 3 str, 4 verbatim str, 5 char
    while i < n:
        c = text[i]
        d = text[i + 1] if i + 1 < n else ""
        if state == 0:
            if c == "/" and d == "/":
                state = 1
                out.append("  ")
                i += 2
                continue
            if c == "/" and d == "*":
                state = 2
                out.append("  ")
                i += 2
                continue
            if c == "@" and d == '"':
                state = 4
                out.append("  ")
                i += 2
                continue
            if c == '"':
                state = 3
                out.append(" ")
                i += 1
                continue
            if c == "'":
                state = 5
                out.append(" ")
                i += 1
                continue
            out.append(c)
            i += 1
            continue
        if state == 1:
            if c == "\n":
                state = 0
                out.append("\n")
            else:
                out.append(" ")
            i += 1
            continue
        if state == 2:
            if c == "*" and d == "/":
                state = 0
                out.append("  ")
                i += 2
                continue
            out.append("\n" if c == "\n" else " ")
            i += 1
            continue
        if state == 4:
            if c == '"' and d == '"':
                out.append("  ")
                i += 2
                continue
            if c == '"':
                state = 0
                out.append(" ")
                i += 1
                continue
            out.append("\n" if c == "\n" else " ")
            i += 1
            continue
        # state 3 or 5 (string/char literal)
        if c == "\\":
            out.append("  ")
            i += 2
            continue
        if (state == 3 and c == '"') or (state == 5 and c == "'"):
            state = 0
            out.append(" ")
            i += 1
            continue
        out.append("\n" if c == "\n" else " ")
        i += 1
    return "".join(out)


def _read_all() -> list[tuple[Path, str, str]]:
    files = []
    for p in sorted(SRC.rglob("*.cs")):
        if any(part in ("bin", "obj") for part in p.parts):
            continue
        raw = p.read_text(encoding="utf-8", errors="ignore")
        files.append((p, raw, _mask_cs(raw)))
    return files


def _member_blocks(files: list[tuple[Path, str, str]]) -> list[dict]:
    blocks = []
    for p, raw, masked in files:
        lines = masked.split("\n")
        raw_lines = raw.split("\n")
        depth = 0
        stack = []
        for i, line in enumerate(lines, start=1):
            for ch in line:
                if ch == "{":
                    depth += 1
                    stack.append(i)
                elif ch == "}":
                    depth -= 1
                    if not stack:
                        continue
                    start = stack.pop()
                    if depth == 1:
                        sig = raw_lines[start - 2].strip()[:140] if start >= 2 else ""
                        blocks.append(
                            {
                                "lines": i - start + 1,
                                "file": str(p.relative_to(SRC)).replace("\\", "/"),
                                "start": start,
                                "signature": sig,
                            }
                        )
    blocks.sort(key=lambda b: (-b["lines"], b["file"]))
    return blocks


_ASYNC_EVENT_RE = re.compile(r'^\s*(?:private|internal|public)\s+async\s+void\s+On\w+\s*\(\s*object\s+\w+\s*,\s*(?:[\w.]+)?\w*EventArgs\s+\w+\s*\)')


def _count_async_void_non_event(text: str) -> int:
    """A-05：WinUI 事件签名 (object sender, *EventArgs e) 的 async void 属白名单；其余计入。"""
    n = 0
    for line in text.splitlines():
        if not re.search(r'\basync\s+void\b', line):
            continue
        if not _ASYNC_EVENT_RE.match(line):
            n += 1
    return n


def collect() -> dict:
    files = _read_all()
    text = "\n".join(raw for _, raw, _ in files)
    blocks = _member_blocks(files)

    def cnt(pattern: str) -> int:
        return len(re.findall(pattern, text))

    smells = {
        "async_void": _count_async_void_non_event(text),
        "null_forgiving": cnt(r"!\.|[)\]]!"),
        "cancellation_token": cnt(r"\bCancellationToken\b"),
        "task_run": cnt(r"Task\.Run\s*\("),
        "get_awaiter_result": cnt(r"GetAwaiter\(\)\.GetResult\(\)"),
        "thread_sleep": cnt(r"Thread\.Sleep\s*\("),
        "empty_catch": cnt(r"catch\s*(?:\([^)]*\))?\s*\{\s*\}"),
        "json_object": cnt(r"\bJsonObject\b"),
        "json_node": cnt(r"\bJsonNode\b"),
        "get_value_generic": cnt(r"GetValue<"),
        "ensure_calls": cnt(r"_svc\.Ensure\(\)"),
        "new_core_error": cnt(r"new\s+CoreError\b"),
        "todo_markers": cnt(r"TODO|FIXME|HACK"),
    }

    layers = {}
    for p, raw, _ in files:
        rel = str(p.relative_to(SRC)).replace("\\", "/")
        top = rel.split("/")[0]
        entry = layers.setdefault(top, {"cs_files": 0, "cs_lines": 0})
        entry["cs_files"] += 1
        entry["cs_lines"] += raw.count("\n") + 1

    xaml = [p for p in SRC.rglob("*.xaml") if not any(part in ("bin", "obj") for part in p.parts)]
    page_xaml = [p for p in xaml if p.parent.name == "Pages"]
    page_text = "\n".join(p.read_text(encoding="utf-8", errors="ignore") for p in page_xaml)
    mw = (SRC / "NFStudio.App" / "MainWindow.xaml").read_text(encoding="utf-8", errors="ignore")

    try:
        head = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=str(ROOT), text=True).strip()
    except Exception:
        head = ""

    return {
        "schema": SCHEMA,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "head": head,
        "metrics": {
            "smells": smells,
            "members": {
                "total": len(blocks),
                "max_lines": blocks[0]["lines"] if blocks else 0,
                "ge_60": sum(1 for b in blocks if b["lines"] >= 60),
                "ge_100": sum(1 for b in blocks if b["lines"] >= 100),
                "top": blocks[:12],
            },
            "layers": layers,
            "ui": {
                "pages": len(page_xaml),
                "main_window_buttons": len(re.findall(r"<Button\b", mw)),
                "page_x_uid": len(re.findall(r"x:Uid=", page_text)),
                "page_v6_refs": len(re.findall(r"V6-\d+", page_text)),
                "page_buttons": len(re.findall(r"<Button\b", page_text)),
            },
            "tests": {
                "app_test_files": len(list((ROOT / "app" / "tests").glob("test_*.py"))),
            },
        },
        "targets": _TARGETS,
    }


def _flat(doc: dict) -> dict:
    m = doc["metrics"]
    out = {}
    for k, v in m.get("smells", {}).items():
        out[k] = v
    out["max_member_block_lines"] = m.get("members", {}).get("max_lines", 0)
    out["member_blocks_ge_60"] = m.get("members", {}).get("ge_60", 0)
    out["member_blocks_ge_100"] = m.get("members", {}).get("ge_100", 0)
    for k in ("pages", "main_window_buttons", "page_x_uid", "page_buttons"):
        out[k] = m.get("ui", {}).get(k, 0)
    return out


def compare_flat(base_flat: dict, cur_flat: dict) -> list[str]:
    bad = []
    for k in sorted(base_flat):
        if cur_flat.get(k, 0) > base_flat[k]:
            bad.append(f"{k}: {base_flat[k]} -> {cur_flat.get(k,0)}")
    if cur_flat.get("cancellation_token", 0) < base_flat.get("cancellation_token", 0):
        bad.append(f"cancellation_token dropped: {base_flat.get('cancellation_token')} -> {cur_flat.get('cancellation_token')}")
    return bad


def check() -> int:
    if not BASELINE.exists():
        print("baseline missing: " + str(BASELINE))
        return 2
    base = json.loads(BASELINE.read_text(encoding="utf-8"))
    cur = collect()
    bad = compare_flat(_flat(base), _flat(cur))
    if bad:
        print("WINDOWS QUALITY RATCHET: REGRESSED")
        for b in bad:
            print("  " + b)
        return 1
    print("WINDOWS QUALITY RATCHET: ok (" + str(len(_flat(base))) + " metrics <= baseline)")
    return 0


def self_test() -> int:
    assert _count_async_void_non_event("private async void OnX(object sender, RoutedEventArgs e)") == 0
    assert _count_async_void_non_event("private async void Helper()") == 1
    base = {"async_void": 44, "cancellation_token": 7, "null_forgiving": 356}
    assert compare_flat(base, {**base, "async_void": 44}) == []
    assert compare_flat(base, {**base, "async_void": 45}), "must catch async_void increase"
    assert compare_flat(base, {**base, "null_forgiving": 357}), "must catch null_forgiving increase"
    assert compare_flat(base, {**base, "cancellation_token": 6}), "must catch cancellation_token decrease"
    assert compare_flat(base, {**base, "async_void": 0}) == [], "decrease is allowed"
    bdoc = {"metrics": {"smells": {"null_forgiving": 10}}}
    assert compare_flat(_flat(bdoc), _flat({"metrics": {"smells": {"null_forgiving": 11}}})), "write guard must detect metric increase"
    assert compare_flat(_flat(bdoc), _flat({"metrics": {"smells": {"null_forgiving": 9}}})) == []
    print("WINDOWS QUALITY RATCHET: self-test ok (3 regressions detected, decrease allowed)")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--write", action="store_true")
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--self-test", action="store_true")
    ap.add_argument("--force", action="store_true", help="allow --write to raise a metric baseline")
    args = ap.parse_args()
    if args.write:
        doc = collect()
        if BASELINE.exists() and not args.force:
            base = json.loads(BASELINE.read_text(encoding="utf-8"))
            bad = compare_flat(_flat(base), _flat(doc))
            if bad:
                print("WINDOWS QUALITY RATCHET: REFUSED --write (regressions; use --force to override):")
                for b in bad:
                    print("  " + b)
                return 1
        BASELINE.parent.mkdir(parents=True, exist_ok=True)
        atomic_write.write_text(BASELINE, json.dumps(doc, ensure_ascii=False, indent=2) + "\n")
        print("wrote " + str(BASELINE))
        print(json.dumps(_flat(doc), ensure_ascii=False, indent=2))
        return 0
    if args.self_test:
        return self_test()
    if args.check:
        return check()
    print(json.dumps(collect(), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
