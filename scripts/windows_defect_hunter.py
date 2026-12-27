#!/usr/bin/env python3
"""Windows low-level defect hunter: standing, offline, repeatable.

One command runs a set of high-signal hunters over the Windows IADE source and
its Python contracts, prints a severity-ordered finding list and returns a
machine-usable exit code.  It is a hunter, not a replacement for tests: every
rule reports the file/line/symbol, why it is a defect, a concrete fix and a
stable fingerprint that a reviewed exemption can target.

Rules (see HUNTERS below for the authoritative list):

  jsonnode-reuse       caller-owned JsonNode/JsonObject/JsonArray attached to a
                       request without DeepClone -> InvalidOperationException
                       ("node already has a parent") when the caller reuses it
  unlocked-write       read-modify-write of the same file inside one method with
                       neither an in-method lock nor a CAS / expected-version check
  rust-rename-gap      Rust atomic write deletes the target before fs::rename; on
                       Windows readers see NotFound and a crash loses the old file
  async-void           async void UI handler whose body is not fully covered by
                       a top-level try that has a non-empty catch
  empty-catch          catch block with no statement (documented ones are S3)
  absolute-timing-assert  wall-clock comparison in a Python assert that does not
                       go through app/tests/perf_gate.py
  copy-anchor          Python test literally asserts display copy (CJK string
                       that equals / contains a resw value) through a copy
                       fallback instead of the stable resource key
  stale-evidence       risk.json evidence_freshness recomputed at --as-of is
                       stale/expired (never trust a stored current after TTL)
  weak-assertion       assertions defeated by trivial mutation: ... or True,
                       assert True, len(x) >= 0, x == x (no calls), etc.
  mutation-survivor    opt-in (--mutate): AST mutants of a helper module that
                       its selected pytest tests still pass -> weak assertions
  stale-exemption      an exemption file entry that no longer matches anything
                       (or has expired) is reported, so baselines cannot rot

Exit codes: 0 = no active finding at/above --fail-on; 1 = at least one; 2 = usage
or internal error.  --self-test runs synthetic positive/negative/adversarial
fixtures and the mutation probe; it never reads the real repository.

This script is stdlib-only and uses no network and no wall-clock-sensitive
assertions.  Clock only enters stale-evidence expiry via --as-of (default today).
"""
from __future__ import annotations

import argparse
import ast
import copy
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Iterator, Sequence

SCHEMA = "nf-windows-defect-hunter/1"
EXEMPTIONS_SCHEMA = "nf-windows-defect-hunter-exemptions/1"
REPO_ROOT = Path(__file__).resolve().parents[1]
AUDIT_REL = "results/app/WINDOWS_IADE_AUDIT-2026-12-21"
DEFAULT_EXEMPTIONS_REL = AUDIT_REL + "/DEFECT_HUNTER_EXEMPTIONS.json"
RISK_REL = AUDIT_REL + "/risk.json"
WINDOWS_SRC_REL = "app/windows/src"
APP_TESTS_REL = "app/tests"
RESW_REL = "app/windows/src/NFStudio.App/Strings"
SEVERITIES = ("S1", "S2", "S3")
SEVERITY_RANK = {"S1": 1, "S2": 2, "S3": 3}
DEFAULT_FAIL_ON = "S2"
CJK_RE = re.compile(r"[\u4e00-\u9fff]")


# --------------------------------------------------------------------------- #
# data model
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class Finding:
    rule: str
    severity: str
    path: str
    line: int
    symbol: str
    message: str
    evidence: str
    fix: str
    fingerprint: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "rule": self.rule,
            "severity": self.severity,
            "path": self.path,
            "line": self.line,
            "symbol": self.symbol,
            "message": self.message,
            "evidence": self.evidence,
            "fix": self.fix,
            "fingerprint": self.fingerprint,
        }


def _fp(rule: str, path: str, identity: str) -> str:
    return hashlib.sha256(f"{rule}|{path}|{identity}".encode("utf-8")).hexdigest()[:20]


def _finding(rule: str, severity: str, path: str, line: int, symbol: str,
             message: str, evidence: str, fix: str, identity: str) -> Finding:
    return Finding(
        rule=rule,
        severity=severity,
        path=path.replace("\\", "/"),
        line=int(line),
        symbol=symbol,
        message=" ".join(message.split()),
        evidence=" ".join(evidence.split())[:400],
        fix=" ".join(fix.split())[:400],
        fingerprint=_fp(rule, path.replace("\\", "/"), identity),
    )


@dataclass
class HuntResult:
    rule: str
    findings: list[Finding] = field(default_factory=list)
    stats: dict[str, Any] = field(default_factory=dict)


def _rel(root: Path, p: Path) -> str:
    try:
        return p.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        return p.as_posix()


def _line_of(text: str, offset: int) -> int:
    return text.count("\n", 0, offset) + 1


def _line_text(text: str, lineno: int) -> str:
    lines = text.splitlines()
    if 1 <= lineno <= len(lines):
        return lines[lineno - 1].strip()
    return ""


# --------------------------------------------------------------------------- #
# C# source helpers (comments/strings-aware, no Roslyn dependency)
# --------------------------------------------------------------------------- #
def cs_views(text: str) -> tuple[str, str]:
    """Return (clean, masked) views with the SAME length as text.

    clean : comments removed (blanked), string/char literals preserved
    masked: comments AND string/char literal contents blanked (newlines kept)
    Braces in strings/comments therefore never confuse structure scanning.
    """
    n = len(text)
    clean = list(text)
    masked = list(text)

    def blank_both(a: int, b: int) -> None:
        for k in range(a, b):
            if text[k] != "\n":
                clean[k] = " "
                masked[k] = " "

    def mask_only(a: int, b: int) -> None:
        for k in range(a, b):
            if text[k] != "\n":
                masked[k] = " "

    i = 0
    while i < n:
        ch = text[i]
        if ch == "/" and i + 1 < n and text[i + 1] == "/":
            j = text.find("\n", i)
            j = n if j < 0 else j
            blank_both(i, j)
            i = j
            continue
        if ch == "/" and i + 1 < n and text[i + 1] == "*":
            j = text.find("*/", i + 2)
            j = n if j < 0 else j + 2
            blank_both(i, j)
            i = j
            continue
        start = -1
        if ch == '"':
            start = i
        elif ch in "@$":
            j = i
            while j < n and text[j] in "@$" and j - i < 2:
                j += 1
            if j < n and text[j] == '"':
                start = j
        if start >= 0:
            quote = start
            raw = text.startswith('"""', quote)
            verbatim = "@" in text[i:quote]
            if raw:
                end = text.find('"""', quote + 3)
                end = n if end < 0 else end + 3
            else:
                j = quote + 1
                while j < n:
                    if verbatim and text[j] == '"':
                        if j + 1 < n and text[j + 1] == '"':
                            j += 2
                            continue
                        break
                    if not verbatim and text[j] == "\\":
                        j += 2
                        continue
                    if text[j] == '"':
                        break
                    j += 1
                end = min(n, j + 1)
            mask_only(i, end)
            i = end
            continue
        if ch == "'":
            j = i + 1
            while j < n:
                if text[j] == "\\":
                    j += 2
                    continue
                if text[j] == "'":
                    break
                j += 1
            end = min(n, j + 1)
            mask_only(i, end)
            i = end
            continue
        i += 1
    return "".join(clean), "".join(masked)


@dataclass(frozen=True)
class CsMethod:
    name: str
    line: int
    header: str
    params_text: str
    body: str
    body_line: int
    body_start: int
    body_end: int
    is_async: bool
    returns_void: bool


_METHOD_SIG_RE = re.compile(
    r"(?m)^[ \t]*(?:\[[^\n]*\]\s*)*"
    r"(?:public|private|protected|internal)\s+"
    r"(?:[\w<>\[\],.?]+\s+)*?"
    r"([A-Za-z_]\w*)\s*\(([^;{}()]*)\)\s*"
    r"(?:where[^\n{;]*)?"
)


def _match_brace(s: str, open_idx: int) -> int:
    depth = 0
    for i in range(open_idx, len(s)):
        if s[i] == "{":
            depth += 1
        elif s[i] == "}":
            depth -= 1
            if depth == 0:
                return i
    return len(s) - 1


def iter_cs_methods(text: str) -> Iterator[CsMethod]:
    clean, masked = cs_views(text)
    for m in _METHOD_SIG_RE.finditer(masked):
        j = m.end()
        while j < len(masked) and masked[j] in " \t\r\n":
            j += 1
        if j >= len(masked):
            continue
        if masked[j] == "{":
            close = _match_brace(masked, j)
            body_start, body_end = j + 1, close
        elif masked.startswith("=>", j):
            body_start = j + 2
            depth = 0
            k = body_start
            while k < len(masked):
                c = masked[k]
                if c in "([{":
                    depth += 1
                elif c in ")]}":
                    if depth == 0:
                        break
                    depth -= 1
                elif c == ";" and depth == 0:
                    break
                k += 1
            body_end = k
        else:
            continue
        header = masked[m.start():m.start(1)]
        yield CsMethod(
            name=m.group(1),
            line=_line_of(text, m.start()),
            header=header,
            params_text=m.group(2),
            body=clean[body_start:body_end],
            body_line=_line_of(text, body_start),
            body_start=body_start,
            body_end=body_end,
            is_async=bool(re.search(r"\basync\b", header)),
            returns_void=bool(re.search(r"\bvoid\s*$", header)),
        )


def iter_cs_files(root: Path) -> list[Path]:
    base = root / WINDOWS_SRC_REL
    if not base.is_dir():
        return []
    return [
        p for p in sorted(base.rglob("*.cs"))
        if "bin" not in p.parts and "obj" not in p.parts
    ]


def _enclosing(methods: Sequence[CsMethod], pos: int) -> CsMethod | None:
    for m in methods:
        if m.body_start <= pos < m.body_end:
            return m
    return None


# --------------------------------------------------------------------------- #
# hunter 1: JsonNode / JsonObject / JsonArray reuse
# --------------------------------------------------------------------------- #
_JSON_PARAM_RE = re.compile(r"\b(Json(?:Node|Object|Array))\??\s+([A-Za-z_]\w*)")
_ATTACH_RE = re.compile(
    r"(?:\[\s*(?:\"[^\"]*\"|[A-Za-z_]\w*)\s*\]\s*=\s*|\.Add\s*\(\s*|new\s+JsonArray\s*\(\s*)([^\n;]+)"
)


def _cut_expr(s: str) -> str:
    depth = 0
    for i, ch in enumerate(s):
        if ch in "([{":
            depth += 1
        elif ch in ")]}":
            if depth == 0:
                return s[:i]
            depth -= 1
        elif ch in ",;" and depth == 0:
            return s[:i]
    return s


def hunt_jsonnode_reuse(root: Path) -> HuntResult:
    out = HuntResult("jsonnode-reuse")
    scanned = 0
    for p in iter_cs_files(root):
        raw = p.read_text(encoding="utf-8", errors="replace")
        if "Json" not in raw:
            continue
        scanned += 1
        for m in iter_cs_methods(raw):
            params = {name: typ for typ, name in _JSON_PARAM_RE.findall(m.params_text)}
            if not params:
                continue
            occurrence = 0
            for am in _ATTACH_RE.finditer(m.body):
                expr = _cut_expr(am.group(1)).strip()
                mm = re.match(r"\(?\s*([A-Za-z_]\w*)", expr)
                if not mm or mm.group(1) not in params:
                    continue
                if ".DeepClone" in expr:
                    continue
                occurrence += 1
                line = m.body_line + m.body[:am.start()].count("\n")
                src_line = _line_text(raw, line)
                out.findings.append(_finding(
                    "jsonnode-reuse", "S2", _rel(root, p), line,
                    f"{m.name} ({params[mm.group(1)]})",
                    f"caller-owned {params[mm.group(1)]} '{mm.group(1)}' is attached in "
                    f"{m.name}() without DeepClone(); a second call with the same node throws "
                    "InvalidOperationException (the node already has a parent).",
                    src_line,
                    "clone caller-owned nodes at the request boundary (e.g. action.DeepClone()) "
                    "and add a test that reuses one JsonObject across two calls.",
                    f"{m.name}:{mm.group(1)}:{occurrence}",
                ))
    out.stats = {"files_scanned": scanned, "findings": len(out.findings)}
    return out


# --------------------------------------------------------------------------- #
# hunter 2: unguarded read-modify-write of the same file
# --------------------------------------------------------------------------- #
_GUARD_RE = re.compile(
    r"\block\s*\(|\bMonitor\s*\.|\bMutex\b|\bSemaphore|\bTryAcquireGuard\b|\bAcquireLock\b|"
    r"\bOrderFileLock\b|\bFileLock\b|FileShare\.None|WriteAllTextIfUnchanged|"
    r"\bInterlocked\.|\bCompareExchange\b|\bexpected(?:Revision|Digest)\b|"
    r"\bexpected_(?:revision|digest)\b"
)
_READ_CALL_RE = re.compile(r"\bFile\.(?:ReadAllText|ReadAllBytes|ReadAllLines)\s*\(")
_WRITE_CALL_RE = re.compile(
    r"\b(?:AtomicFile\.WriteAllText|AtomicFile\.WriteAllBytes|File\.WriteAllText|"
    r"File\.WriteAllBytes|File\.WriteAllLines|File\.AppendAllText|File\.Move|"
    r"AtomicFile\.WriteAllTextIfUnchanged)\s*\("
)


def _call_args(s: str, open_idx: int) -> list[str]:
    depth = 0
    args: list[str] = []
    last = open_idx + 1
    for i in range(open_idx, len(s)):
        ch = s[i]
        if ch in "([{":
            depth += 1
        elif ch in ")]}":
            depth -= 1
            if depth == 0:
                args.append(s[last:i])
                break
        elif ch == "," and depth == 1:
            args.append(s[last:i])
            last = i + 1
    return [a.strip() for a in args]


def _norm_expr(s: str) -> str:
    return re.sub(r"\s+", "", s).rstrip("!")


def hunt_unlocked_write(root: Path) -> HuntResult:
    out = HuntResult("unlocked-write")
    scanned = 0
    for p in iter_cs_files(root):
        if "NFStudio.App.Core" not in p.parts:
            continue
        raw = p.read_text(encoding="utf-8", errors="replace")
        scanned += 1
        for m in iter_cs_methods(raw):
            body = m.body
            if not _WRITE_CALL_RE.search(body):
                continue
            reads: set[str] = set()
            for rm in _READ_CALL_RE.finditer(body):
                args = _call_args(body, rm.end() - 1)
                if args:
                    reads.add(_norm_expr(args[0]))
            if not reads:
                continue
            writes: list[tuple[str, int]] = []
            for wm in _WRITE_CALL_RE.finditer(body):
                callee = wm.group(0).rstrip("( \t").strip()
                args = _call_args(body, wm.end() - 1)
                if callee.endswith("WriteAllTextIfUnchanged"):
                    continue
                if callee.endswith("File.Move"):
                    if len(args) > 1:
                        writes.append((_norm_expr(args[1]), wm.start()))
                elif args:
                    writes.append((_norm_expr(args[0]), wm.start()))
            common = [w for w in writes if w[0] in reads]
            if not common:
                continue
            if _GUARD_RE.search(body):
                continue
            target, wpos = common[0]
            line = m.body_line + body[:wpos].count("\n")
            sev = "S3" if p.name in ("StartupDiag.cs", "HomePaths.cs") else "S2"
            out.findings.append(_finding(
                "unlocked-write", sev, _rel(root, p), line, m.name,
                f"{m.name}() reads and rewrites the same shared file '{target}' with no "
                "in-method lock and no CAS/expected-version check; two writers can lose one update.",
                _line_text(raw, line),
                "take the per-file lock used by the other writers and/or compare-and-swap the "
                "content/revision read before writing (WriteAllTextIfUnchanged or expected digest).",
                f"{m.name}:{target}",
            ))
    out.stats = {"files_scanned": scanned, "findings": len(out.findings)}
    return out


# --------------------------------------------------------------------------- #
# hunter 2b: Windows atomic-write hole: delete-before-rename in Rust core
# --------------------------------------------------------------------------- #
_RUST_REMOVE_RE = re.compile(r"remove_file\s*\(\s*([^)]+?)\s*\)")
_RUST_RENAME_RE = re.compile(r"rename\s*\(\s*([^,]+?)\s*,\s*([^)]+?)\s*\)")


def hunt_rust_rename_gap(root: Path) -> HuntResult:
    """Rust core calls fs::remove_file(target) before fs::rename(tmp, target).

    Rust std::fs::rename already overwrites an existing file on Windows; deleting
    the target first opens a window where readers get NotFound and a crash in the
    window loses the previous full copy. This is a real Windows-only atomicity bug.
    """
    out = HuntResult("rust-rename-gap")
    base = root / "app" / "core" / "src"
    files = sorted(base.rglob("*.rs")) if base.is_dir() else []
    scanned = 0
    for p in files:
        lines = p.read_text(encoding="utf-8", errors="replace").splitlines()
        scanned += 1
        occ = 0
        for i, line in enumerate(lines):
            code = line.split("//", 1)[0]
            mr = _RUST_REMOVE_RE.search(code)
            if not mr:
                continue
            arg = mr.group(1).strip().rstrip("?")
            if "tmp" in arg.lower():
                continue
            for j in range(i + 1, min(len(lines), i + 6)):
                mm = _RUST_RENAME_RE.search(lines[j].split("//", 1)[0])
                if not mm:
                    continue
                src_arg = mm.group(1).strip()
                dst = mm.group(2).strip().rstrip("?")
                if "tmp" in src_arg.lower() and (dst == arg or arg in dst or dst in arg):
                    occ += 1
                    out.findings.append(_finding(
                        "rust-rename-gap", "S2", _rel(root, p), i + 1, p.stem,
                        "atomic write deletes the existing target before fs::rename(tmp, target): "
                        "on Windows readers can get NotFound and a crash in that window loses the "
                        "previous complete file. Rust std::fs::rename already replaces a file on Windows.",
                        (line.strip() + " ... " + lines[j].strip())[:300],
                        "remove the pre-delete and call fs::rename(tmp, target) directly "
                        "(or use a Windows replace primitive); add a concurrent-reader/crash test.",
                        f"{p.stem}:{occ}",
                    ))
                    break
                break
    out.stats = {"files_scanned": scanned, "findings": len(out.findings)}
    return out


# --------------------------------------------------------------------------- #
# hunter 3: async void handlers without a full try/catch guard
# --------------------------------------------------------------------------- #
def _skip_ws(s: str, i: int) -> int:
    while i < len(s) and s[i] in " \t\r\n":
        i += 1
    return i


def _async_void_guard(body_masked: str, body_clean: str) -> str:
    """Return '' when fully guarded, else the reason."""
    i = _skip_ws(body_masked, 0)
    if not body_masked.startswith("try", i):
        return "no top-level try/catch around the awaited operations"
    i = _skip_ws(body_masked, i + 3)
    if i >= len(body_masked) or body_masked[i] != "{":
        return "top-level try without a block body"
    close = _match_brace(body_masked, i)
    i = _skip_ws(body_masked, close + 1)
    has_catch = False
    nonempty = False
    while body_masked.startswith("catch", i):
        has_catch = True
        j = body_masked.find("{", i)
        if j < 0:
            return "catch clause without a block"
        close = _match_brace(body_masked, j)
        if body_clean[j + 1:close].strip():
            nonempty = True
        i = _skip_ws(body_masked, close + 1)
    if i < len(body_masked) and body_masked.startswith("finally", i):
        j = body_masked.find("{", i)
        if j >= 0:
            close = _match_brace(body_masked, j)
            i = _skip_ws(body_masked, close + 1)
    if not has_catch:
        return "try without catch (exception escapes after an await)"
    if not nonempty:
        return "catch block is empty (exception is swallowed, not reported)"
    if i < len(body_masked) and body_masked[i:].strip():
        return "statements after the try/catch are outside the guard"
    return ""


def hunt_async_void(root: Path) -> HuntResult:
    out = HuntResult("async-void")
    total = 0
    for p in iter_cs_files(root):
        raw = p.read_text(encoding="utf-8", errors="replace")
        if "async" not in raw or "void" not in raw:
            continue
        count_by_name: Counter[str] = Counter()
        for m in iter_cs_methods(raw):
            if not (m.is_async and m.returns_void):
                continue
            total += 1
            count_by_name[m.name] += 1
            clean, masked = cs_views(raw)
            bm = masked[m.body_start:m.body_end]
            bc = clean[m.body_start:m.body_end]
            reason = _async_void_guard(bm, bc)
            if not reason:
                continue
            out.findings.append(_finding(
                "async-void", "S2", _rel(root, p), m.line, m.name,
                f"async void handler {m.name}() is not fully guarded: {reason}. An exception "
                "after an await is raised on the UI SynchronizationContext and crashes the process.",
                _line_text(raw, m.line),
                "keep the XAML handler thin and wrap the whole body in try { await ... } catch "
                "(Exception ex) { App.ReportUiException(ex, nameof(...)); } (or return Task and observe it).",
                f"{m.name}:{count_by_name[m.name]}",
            ))
    out.stats = {"async_void_total": total, "findings": len(out.findings)}
    return out


# --------------------------------------------------------------------------- #
# hunter 4: empty catch
# --------------------------------------------------------------------------- #
def hunt_empty_catch(root: Path) -> HuntResult:
    out = HuntResult("empty-catch")
    total = 0
    for p in iter_cs_files(root):
        raw = p.read_text(encoding="utf-8", errors="replace")
        if "catch" not in raw:
            continue
        clean, masked = cs_views(raw)
        methods = list(iter_cs_methods(raw))
        per_method: Counter[str] = Counter()
        for cm in re.finditer(r"\bcatch\b", masked):
            i = _skip_ws(masked, cm.end())
            if i < len(masked) and masked[i] == "(":
                k = masked.find(")", i)
                if k < 0:
                    continue
                i = _skip_ws(masked, k + 1)
            if i >= len(masked) or masked[i] != "{":
                continue
            close = _match_brace(masked, i)
            inner_masked = masked[i + 1:close].strip()
            if inner_masked not in ("", ";"):
                continue
            total += 1
            raw_inner = raw[i + 1:close]
            documented = bool(re.search(r"//|/\*", raw_inner))
            enc = _enclosing(methods, cm.start())
            key = enc.name if enc else "?"
            per_method[key] += 1
            line = _line_of(raw, cm.start())
            sev = "S3" if documented else "S2"
            out.findings.append(_finding(
                "empty-catch", sev, _rel(root, p), line, key,
                "empty catch block silently swallows the exception"
                + (" (comment-only: documented fallback, review whether it must be silent)" if documented else "")
                + "; a mutated/failing branch still passes.",
                _line_text(raw, line),
                "handle it, rethrow, or record it through StartupDiag/SafeLog with a reason; "
                "if a fallback is intentional, keep the comment and add a test for the fallback.",
                f"{key}:{per_method[key]}",
            ))
    out.stats = {"empty_catch_total": total, "findings": len(out.findings)}
    return out


# --------------------------------------------------------------------------- #
# hunter 5: absolute timing assertions not routed through perf_gate
# --------------------------------------------------------------------------- #
_TIME_TOKEN_RE = re.compile(r"perf_counter|monotonic|process_time|thread_time|time\.time\b|time\.time_ns|time_ns|datetime\.(?:now|utcnow)")

_TIME_FUNCS = {
    "time.perf_counter", "time.perf_counter_ns", "time.monotonic", "time.monotonic_ns",
    "time.time", "time.time_ns", "time.process_time", "time.process_time_ns",
    "time.thread_time", "time.thread_time_ns", "time.clock_gettime", "time.clock_gettime_ns",
    "datetime.now", "datetime.utcnow", "datetime.datetime.now", "datetime.datetime.utcnow",
}
_TIME_BARE = {
    "perf_counter", "perf_counter_ns", "monotonic", "monotonic_ns", "process_time",
    "process_time_ns", "thread_time", "thread_time_ns",
}
_TRANSFORM_NAMES = {
    "min", "max", "sum", "sorted", "abs", "round", "float", "int", "len", "statistics.median",
    "statistics.mean", "median", "mean", "p95", "percentile", "list",
}


def _dotted(node: ast.AST) -> str:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        base = _dotted(node.value)
        return f"{base}.{node.attr}" if base else ""
    return ""


def _is_time_expr(node: ast.AST, tainted: set[str]) -> bool:
    if isinstance(node, ast.Call):
        d = _dotted(node.func)
        if d in _TIME_FUNCS:
            return True
        if isinstance(node.func, ast.Name) and node.func.id in _TIME_BARE:
            return True
        if isinstance(node.func, ast.Attribute) and node.func.attr == "total_seconds":
            return _is_time_expr(node.func.value, tainted)
        if any(_is_time_expr(a, tainted) for a in node.args):
            name = d or getattr(node.func, "id", "") or getattr(node.func, "attr", "")
            if name in _TRANSFORM_NAMES:
                return True
        return False
    if isinstance(node, ast.Name):
        return node.id in tainted
    if isinstance(node, ast.Attribute):
        return _is_time_expr(node.value, tainted)
    if isinstance(node, (ast.BinOp, ast.UnaryOp, ast.IfExp, ast.Subscript, ast.Starred)):
        return any(_is_time_expr(c, tainted) for c in ast.iter_child_nodes(node) if isinstance(c, ast.expr))
    if isinstance(node, (ast.List, ast.Tuple, ast.Set)):
        return any(_is_time_expr(e, tainted) for e in node.elts)
    return False


def _target_names(node: ast.AST) -> set[str]:
    return {n.id for n in ast.walk(node) if isinstance(n, ast.Name)}


def _time_tainted_names(fn: ast.AST) -> set[str]:
    tainted: set[str] = set()
    for _ in range(24):
        before = len(tainted)
        for node in ast.walk(fn):
            if isinstance(node, (ast.Assign, ast.AnnAssign, ast.AugAssign, ast.NamedExpr)):
                value = node.value
                if value is not None and _is_time_expr(value, tainted):
                    targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                    for target in targets:
                        tainted |= _target_names(target)
            elif isinstance(node, ast.For):
                if _is_time_expr(node.iter, tainted):
                    tainted |= _target_names(node.target)
            elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                if node.func.attr in ("append", "extend", "insert", "add", "update"):
                    base = node.func.value
                    if isinstance(base, ast.Name) and any(_is_time_expr(a, tainted) for a in node.args):
                        tainted.add(base.id)
        if len(tainted) == before:
            break
    return tainted


def _numeric_bounds(fn: ast.AST) -> set[str]:
    bounds: set[str] = set()
    for node in ast.walk(fn):
        if isinstance(node, (ast.Assign, ast.AnnAssign)):
            v = node.value
            if (isinstance(v, ast.Constant) and isinstance(v.value, (int, float))
                    and not isinstance(v.value, bool)):
                targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                for target in targets:
                    bounds |= _target_names(target)
    return bounds


def _is_number(node: ast.AST, bounds: set[str]) -> bool:
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
        return True
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
        return _is_number(node.operand, bounds)
    if isinstance(node, ast.Name) and node.id in bounds:
        return True
    return False


def _iter_py_test_files(root: Path) -> list[Path]:
    base = root / APP_TESTS_REL
    if not base.is_dir():
        return []
    return sorted(base.glob("test*.py"))


_AST_CACHE: dict[tuple[str, int, int], ast.AST] = {}


def _parse_py(p: Path) -> ast.AST:
    st = p.stat()
    key = (str(p), st.st_mtime_ns, st.st_size)
    tree = _AST_CACHE.get(key)
    if tree is None:
        tree = ast.parse(p.read_text(encoding="utf-8"), filename=str(p))
        _AST_CACHE[key] = tree
    return tree


def _has_direct_time_call(fn: ast.AST) -> bool:
    for n in ast.walk(fn):
        if isinstance(n, ast.Call):
            d = _dotted(n.func)
            if d in _TIME_FUNCS:
                return True
            if isinstance(n.func, ast.Name) and n.func.id in _TIME_BARE:
                return True
    return False


def _function_at(funcs: list[tuple[int, int, str]], node: ast.AST) -> str:
    line = getattr(node, "lineno", 0)
    end = getattr(node, "end_lineno", line)
    best = "?"
    best_line = -1
    for start, stop, name in funcs:
        if start <= line and end <= stop and start > best_line:
            best, best_line = name, start
    return best


def hunt_timing_asserts(root: Path) -> HuntResult:
    out = HuntResult("absolute-timing-assert")
    scanned = 0
    asserts_seen = 0
    for p in _iter_py_test_files(root):
        try:
            src = p.read_text(encoding="utf-8")
            if not _TIME_TOKEN_RE.search(src):
                continue
            tree = _parse_py(p)
        except (SyntaxError, UnicodeDecodeError):
            continue
        scanned += 1
        for fn in ast.walk(tree):
            if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            if not _has_direct_time_call(fn):
                continue
            tainted = _time_tainted_names(fn)
            if not tainted:
                continue
            bounds = _numeric_bounds(fn)
            seen_counts: Counter[str] = Counter()
            for an in ast.walk(fn):
                if not isinstance(an, ast.Assert):
                    continue
                asserts_seen += 1
                reported: set[int] = set()
                for cmp_node in [n for n in ast.walk(an.test) if isinstance(n, ast.Compare)]:
                    if id(cmp_node) in reported:
                        continue
                    parts = [cmp_node.left] + list(cmp_node.comparators)
                    hit = False
                    for i, op in enumerate(cmp_node.ops):
                        if not isinstance(op, (ast.Lt, ast.LtE, ast.Gt, ast.GtE)):
                            continue
                        a, b = parts[i], parts[i + 1]
                        ta, tb = _is_time_expr(a, tainted), _is_time_expr(b, tainted)
                        na, nb = _is_number(a, bounds), _is_number(b, bounds)
                        if (ta and nb) or (tb and na):
                            numeric_side = b if ta else a
                            if (isinstance(op, (ast.Gt, ast.GtE)) and isinstance(numeric_side, ast.Constant)
                                    and numeric_side.value == 0):
                                continue
                            hit = True
                            break
                    if not hit:
                        continue
                    reported.add(id(cmp_node))
                    snippet = ast.unparse(cmp_node)
                    seen_counts[snippet] += 1
                    out.findings.append(_finding(
                        "absolute-timing-assert", "S2", _rel(root, p), an.lineno,
                        fn.name,
                        f"wall-clock bound asserted directly ({snippet}); bypasses perf_gate's "
                        "environment preflight / baseline attribution and false-reds on noisy Windows hosts.",
                        ast.unparse(an)[:300],
                        "route the measured samples through perf_gate.check_samples(check_id, budget_ms=..., "
                        "metric=..., samples_ms=..., environment=perf_gate.preflight()) and call "
                        "perf_gate.enforce(perf_results); keep functional asserts outside the gate.",
                        f"{fn.name}:{hashlib.sha256(snippet.encode()).hexdigest()[:10]}:{seen_counts[snippet]}",
                    ))
    out.stats = {"files_scanned": scanned, "asserts_seen": asserts_seen, "findings": len(out.findings)}
    return out


# --------------------------------------------------------------------------- #
# hunter 6: copy-anchor tests (literal display copy bound instead of resource key)
# --------------------------------------------------------------------------- #
_COPY_NAME_RE = re.compile(r"copy|resw|catalog", re.I)


def _mentions_copy(node: ast.AST) -> bool:
    for n in ast.walk(node):
        if isinstance(n, ast.Name) and _COPY_NAME_RE.search(n.id):
            return True
        if isinstance(n, ast.Attribute) and _COPY_NAME_RE.search(n.attr):
            return True
        if isinstance(n, ast.Call):
            f = n.func
            if isinstance(f, ast.Name) and _COPY_NAME_RE.search(f.id):
                return True
            if isinstance(f, ast.Attribute) and _COPY_NAME_RE.search(f.attr):
                return True
    return False


def _load_resw_values(root: Path) -> set[str]:
    vals: set[str] = set()
    for lang in ("zh-CN", "en-US"):
        p = root / RESW_REL / lang / "Resources.resw"
        if not p.is_file():
            continue
        try:
            r = ET.parse(p).getroot()
        except ET.ParseError:
            continue
        for d in r.findall("data"):
            v = (d.findtext("value") or "").strip()
            if v:
                vals.add(v)
    return vals


def _is_copy_value(literal: str, values: set[str], blob: str) -> bool:
    lit = literal.strip()
    if lit in values:
        return True
    if len(lit) < 4:
        return False
    if lit in blob:
        return True
    for v in values:
        if len(v) >= 4 and v in lit:
            return True
    return False


def hunt_copy_anchors(root: Path) -> HuntResult:
    out = HuntResult("copy-anchor")
    values = _load_resw_values(root)
    if not values:
        out.stats = {"resw_available": False}
        return out
    scanned = 0
    total_anchors = 0
    blob = "\n".join(sorted(values))
    for p in _iter_py_test_files(root):
        try:
            text = p.read_text(encoding="utf-8")
            if "copy" not in text:
                continue
            tree = _parse_py(p)
        except (SyntaxError, UnicodeDecodeError):
            continue
        scanned += 1
        hits: dict[str, int] = {}
        for fn in ast.walk(tree):
            if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            nodes = list(ast.walk(fn))
            loop_map: dict[str, list[tuple[str, int]]] = {}
            for loop in [n for n in nodes if isinstance(n, ast.For)]:
                if isinstance(loop.iter, (ast.Tuple, ast.List, ast.Set)):
                    vals: list[tuple[str, int]] = []
                    for e in loop.iter.elts:
                        if isinstance(e, ast.Constant) and isinstance(e.value, str):
                            vals.append((e.value, loop.lineno))
                    for tgt in ast.walk(loop.target):
                        if isinstance(tgt, ast.Name):
                            loop_map.setdefault(tgt.id, []).extend(vals)
            for an in [n for n in nodes if isinstance(n, ast.Assert)]:
                for cmp_node in ast.walk(an.test):
                    if not isinstance(cmp_node, ast.Compare):
                        continue
                    parts = [cmp_node.left] + list(cmp_node.comparators)
                    for i, op in enumerate(cmp_node.ops):
                        if not isinstance(op, ast.In):
                            continue
                        left, right = parts[i], parts[i + 1]
                        if not _mentions_copy(right):
                            continue
                        if isinstance(left, ast.Constant) and isinstance(left.value, str):
                            lit = left.value
                            if CJK_RE.search(lit):
                                hits.setdefault(lit, an.lineno)
                        elif isinstance(left, ast.Name):
                            for lit, _lno in loop_map.get(left.id, []):
                                if CJK_RE.search(lit):
                                    hits.setdefault(lit, an.lineno)
        matched = {lit: loc for lit, loc in hits.items() if _is_copy_value(lit, values, blob)}
        if not matched:
            continue
        total_anchors += len(matched)
        first_line = min(matched.values())
        samples = "; ".join(repr(s)[:80] for s in list(matched)[:4])
        out.findings.append(_finding(
            "copy-anchor", "S3", _rel(root, p), first_line, "copy_anchor",
            f"{len(matched)} literal display-copy anchor(s) are asserted through a copy fallback "
            "(CJK string equals or contains a resw value); editing the wording breaks these tests "
            "although the UI contract is intact.",
            f"e.g. {samples}",
            "assert the stable resource key (e.g. 'UxCode_...' in ux_keys(source)) and the "
            "behaviour, not the wording; see app/tests/windows_ux_contract.py ux_copy/ux_keys.",
            f"copy-anchor:{len(matched)}:{hashlib.sha256('|'.join(sorted(matched)).encode()).hexdigest()[:10]}",
        ))
    out.stats = {"files_scanned": scanned, "anchor_literals_matched": total_anchors, "findings": len(out.findings)}
    return out


# --------------------------------------------------------------------------- #
# hunter 7: stale evidence / risk ledger freshness (recomputed, not trusted)
# --------------------------------------------------------------------------- #
def _parse_date(value: Any) -> date | None:
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


def effective_evidence_state(item: dict[str, Any], as_of: date, max_age_days: int) -> tuple[str, int | None]:
    """Mirror windows_risk_ledger.effective_state: never trust a stored state after TTL."""
    f = item.get("evidence_freshness") if isinstance(item.get("evidence_freshness"), dict) else {}
    stored = str(f.get("state") or "")
    verified = _parse_date(f.get("verified_at"))
    age = (as_of - verified).days if verified is not None else None
    if stored == "obsolete":
        return "obsolete", age
    if age is not None and age > max_age_days:
        return "expired", age
    if stored == "stale" or f.get("reviewed_at") is None:
        return "stale", age
    if stored == "current":
        return "current", age
    if stored == "expired":
        return "expired", age
    return stored or "stale", age


def hunt_stale_evidence(root: Path, as_of: date) -> HuntResult:
    out = HuntResult("stale-evidence")
    path = root / RISK_REL
    if not path.is_file():
        out.stats = {"ledger_present": False}
        return out
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        out.stats = {"ledger_present": True, "error": str(exc)}
        out.findings.append(_finding(
            "stale-evidence", "S2", RISK_REL, 1, "risk.json",
            f"risk ledger is unreadable: {exc}", str(exc),
            "restore a valid risk.json or regenerate it from the debt ledger.", "risk-unreadable",
        ))
        return out
    policy = doc.get("evidence_policy") if isinstance(doc.get("evidence_policy"), dict) else {}
    max_age = policy.get("max_age_days")
    if not isinstance(max_age, int) or max_age <= 0:
        max_age = 90
    items = doc.get("items") if isinstance(doc.get("items"), list) else []
    by_state: Counter[str] = Counter()
    ids: dict[str, list[str]] = {"stale": [], "expired": [], "current": [], "obsolete": [], "other": []}
    wrongly_current: list[str] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        iid = str(item.get("id") or "?")
        state, _age = effective_evidence_state(item, as_of, max_age)
        by_state[state] += 1
        (ids.get(state) if state in ids else ids["other"]).append(iid)
        f = item.get("evidence_freshness") if isinstance(item.get("evidence_freshness"), dict) else {}
        if str(f.get("state") or "") == "current" and state != "current":
            wrongly_current.append(iid)
    total = len(items)
    stats = {
        "ledger_present": True, "total": total, "as_of": as_of.isoformat(), "max_age_days": max_age,
        "by_state": dict(by_state), "stale_ids": ids["stale"], "expired_ids": ids["expired"],
        "current_ids": ids["current"], "wrongly_current_ids": wrongly_current,
    }
    if ids["expired"]:
        out.findings.append(_finding(
            "stale-evidence", "S2", RISK_REL, 1, "risk.json",
            f"{len(ids['expired'])}/{total} risk-ledger items have expired evidence at {as_of.isoformat()} "
            "(verified_at + max_age_days < as-of) and must not be cited as current."
            + (f" Items claiming current but expired: {', '.join(wrongly_current)}." if wrongly_current else ""),
            f"expired={','.join(ids['expired'][:20])}; as_of={as_of.isoformat()}; max_age_days={max_age}",
            "re-review the evidence and refresh evidence_freshness (windows_risk_ledger.py --check --strict-freshness).",
            "expired:" + ",".join(ids["expired"]),
        ))
    if ids["stale"]:
        out.findings.append(_finding(
            "stale-evidence", "S3", RISK_REL, 1, "risk.json",
            f"{len(ids['stale'])}/{total} risk-ledger items carry stale evidence at {as_of.isoformat()} "
            "(not re-reviewed in the current sweep); freshness_ok=false, they are not current evidence."
            + (f" Items claiming current but stale: {', '.join(wrongly_current)}." if wrongly_current else ""),
            f"stale={','.join(ids['stale'][:25])}; current={','.join(ids['current'][:10])}; as_of={as_of.isoformat()}",
            "re-review in the risk ledger or keep them explicitly stale; do not report stale items as fixed/current.",
            "stale:" + ",".join(ids["stale"]),
        ))
    out.stats = stats
    return out


# --------------------------------------------------------------------------- #
# hunter 8: weak assertions that trivial mutants survive
# --------------------------------------------------------------------------- #
def _is_truthy_const(n: ast.AST) -> bool:
    return isinstance(n, ast.Constant) and bool(n.value)


def _is_falsy_const(n: ast.AST) -> bool:
    return isinstance(n, ast.Constant) and not bool(n.value)


def _has_call(n: ast.AST) -> bool:
    return any(isinstance(x, ast.Call) for x in ast.walk(n))


def _weak_kind(tn: ast.AST) -> str:
    if isinstance(tn, ast.Constant):
        return "constant-assert"
    if isinstance(tn, ast.BoolOp):
        if isinstance(tn.op, ast.Or) and any(_is_truthy_const(v) for v in tn.values):
            return "absorbing-or-true"
        if isinstance(tn.op, ast.And) and any(_is_falsy_const(v) for v in tn.values):
            return "absorbing-and-false"
    if isinstance(tn, ast.Compare) and len(tn.ops) == 1:
        op = tn.ops[0]
        left, right = tn.left, tn.comparators[0]
        if isinstance(op, (ast.Eq, ast.Is, ast.LtE, ast.GtE)):
            if ast.dump(left) == ast.dump(right) and not _has_call(left):
                return "self-comparison"
        if isinstance(op, (ast.GtE, ast.Gt)) and isinstance(left, ast.Call) and isinstance(left.func, ast.Name) \
                and left.func.id == "len" and isinstance(right, ast.Constant) \
                and isinstance(right.value, (int, float)) \
                and ((isinstance(op, ast.GtE) and right.value <= 0) or (isinstance(op, ast.Gt) and right.value < 0)):
            return "len-nonnegative-tautology"
    return ""


def hunt_weak_assertions(root: Path) -> HuntResult:
    out = HuntResult("weak-assertion")
    scanned = 0
    total_asserts = 0
    for p in _iter_py_test_files(root):
        try:
            tree = _parse_py(p)
        except (SyntaxError, UnicodeDecodeError):
            continue
        scanned += 1
        seen: Counter[str] = Counter()
        funcs = [(f.lineno, getattr(f, "end_lineno", f.lineno), f.name)
                 for f in ast.walk(tree) if isinstance(f, (ast.FunctionDef, ast.AsyncFunctionDef))]
        for an in [n for n in ast.walk(tree) if isinstance(n, ast.Assert)]:
            total_asserts += 1
            kind = _weak_kind(an.test)
            if not kind:
                continue
            expr = ast.unparse(an.test)
            seen[expr] += 1
            fname = _function_at(funcs, an)
            out.findings.append(_finding(
                "weak-assertion", "S2", _rel(root, p), an.lineno, fname,
                f"assertion can be defeated by mutation ({kind}): '{expr[:180]}' is always true "
                "and does not pin the checked behaviour.",
                expr[:300],
                "remove the absorbing constant/tautology and restore the real comparison; add a "
                "negative case (or run the mutation probe on this helper) that must fail.",
                f"{fname}:{hashlib.sha256(expr.encode()).hexdigest()[:10]}:{seen[expr]}",
            ))
    out.stats = {"files_scanned": scanned, "asserts_seen": total_asserts, "findings": len(out.findings)}
    return out


# --------------------------------------------------------------------------- #
# exemptions / baseline policy
# --------------------------------------------------------------------------- #
@dataclass
class ExemptionEntry:
    rule: str
    fingerprint: str
    path: str
    symbol: str
    reason: str
    owner: str
    expires: str


def load_exemptions(path: Path | None) -> list[ExemptionEntry]:
    if path is None or not path.is_file():
        return []
    doc = json.loads(path.read_text(encoding="utf-8"))
    entries: list[ExemptionEntry] = []
    for raw in doc.get("entries") or []:
        if not isinstance(raw, dict):
            continue
        entries.append(ExemptionEntry(
            rule=str(raw.get("rule") or ""), fingerprint=str(raw.get("fingerprint") or ""),
            path=str(raw.get("path") or ""), symbol=str(raw.get("symbol") or ""),
            reason=str(raw.get("reason") or ""), owner=str(raw.get("owner") or ""),
            expires=str(raw.get("expires") or ""),
        ))
    return entries


def apply_exemptions(findings: list[Finding], exemptions: list[ExemptionEntry], as_of: date
                     ) -> tuple[list[Finding], list[dict[str, Any]], list[ExemptionEntry], list[ExemptionEntry]]:
    """Return (active, suppressed, expired, stale)."""
    active: list[Finding] = []
    suppressed: list[dict[str, Any]] = []
    used: set[int] = set()
    expired: list[ExemptionEntry] = []
    by_fp: dict[str, list[tuple[int, ExemptionEntry]]] = {}
    for i, e in enumerate(exemptions):
        by_fp.setdefault(e.fingerprint, []).append((i, e))
    for f in findings:
        matched = by_fp.get(f.fingerprint) or []
        live = False
        for i, e in matched:
            exp = _parse_date(e.expires)
            if exp is not None and as_of <= exp:
                live = True
                used.add(i)
                suppressed.append({**f.to_dict(), "exemption": {
                    "reason": e.reason, "owner": e.owner, "expires": e.expires}})
                break
            expired.append(e)
        if not live:
            active.append(f)
    stale = [e for i, e in enumerate(exemptions) if i not in used and e not in expired]
    return active, suppressed, expired, stale


def exemption_findings(expired: list[ExemptionEntry], stale: list[ExemptionEntry],
                       exemptions_path: str) -> list[Finding]:
    out: list[Finding] = []
    for e in expired:
        out.append(_finding(
            "stale-exemption", "S2", exemptions_path, 1, e.rule,
            f"exemption for {e.rule} at fingerprint {e.fingerprint} expired at {e.expires}; "
            "the finding is active again.", e.reason,
            "re-review the exemption and extend it with a new date/reason, or fix the finding.",
            f"expired:{e.fingerprint}",
        ))
    for e in stale:
        out.append(_finding(
            "stale-exemption", "S3", exemptions_path, 1, e.rule,
            f"exemption for {e.rule} at fingerprint {e.fingerprint} no longer matches any finding "
            "(fixed or changed) — remove it so the baseline cannot rot.", e.reason,
            "delete the entry after confirming the finding is resolved.", f"stale:{e.fingerprint}",
        ))
    return out


# --------------------------------------------------------------------------- #
# opt-in mutation probe
# --------------------------------------------------------------------------- #
_OP_MUT = {
    ast.Eq: ast.NotEq, ast.NotEq: ast.Eq, ast.Lt: ast.LtE, ast.LtE: ast.Lt,
    ast.Gt: ast.GtE, ast.GtE: ast.Gt, ast.In: ast.NotIn, ast.NotIn: ast.In,
    ast.Is: ast.IsNot, ast.IsNot: ast.Is,
}

_MUTATION_PLUGIN = '''import os, sys, types

def pytest_configure(config):
    path = os.environ.get("NF_WDH_MUTANT_SOURCE")
    name = os.environ.get("NF_WDH_MUTANT_NAME", "windows_ux_contract")
    if not path:
        return
    mod = types.ModuleType(name)
    mod.__file__ = os.environ.get("NF_WDH_MUTANT_FILE", path)
    code = open(path, encoding="utf-8").read()
    exec(compile(code, mod.__file__, "exec"), mod.__dict__)
    sys.modules[name] = mod
'''


def generate_mutants(source: str, max_mutants: int = 24) -> list[dict[str, Any]]:
    """Operand/comparison mutants (AST). Deterministic order; no file writes."""
    base = ast.parse(source)
    sites = sum(1 for n in ast.walk(base) if isinstance(n, ast.Compare)) + \
        sum(1 for n in ast.walk(base) if isinstance(n, ast.BoolOp))
    out: list[dict[str, Any]] = []

    class _Mut(ast.NodeTransformer):
        def __init__(self, idx: int) -> None:
            self.idx = idx
            self.n = 0
            self.desc = ""
            self.line = 0

        def visit_Compare(self, node: ast.Compare) -> ast.AST:
            self.generic_visit(node)
            for i, op in enumerate(node.ops):
                new = _OP_MUT.get(type(op))
                if new is None:
                    continue
                if self.n == self.idx:
                    old = type(op).__name__
                    node.ops[i] = new()
                    self.n += 1
                    self.line = getattr(node, "lineno", 0)
                    self.desc = f"line {self.line}: {old} -> {new.__name__} in [{ast.unparse(node)[:120]}]"
                    return node
                self.n += 1
            return node

        def visit_BoolOp(self, node: ast.BoolOp) -> ast.AST:
            self.generic_visit(node)
            if isinstance(node.op, (ast.And, ast.Or)):
                if self.n == self.idx:
                    old = type(node.op).__name__
                    node.op = ast.Or() if isinstance(node.op, ast.And) else ast.And()
                    self.line = getattr(node, "lineno", 0)
                    self.desc = f"line {self.line}: {old} -> swapped in [{ast.unparse(node)[:120]}]"
                self.n += 1
            return node

    for idx in range(sites):
        tree = copy.deepcopy(base)
        mut = _Mut(idx)
        tree = mut.visit(tree)
        if not mut.desc:
            continue
        ast.fix_missing_locations(tree)
        out.append({"index": idx, "desc": mut.desc, "line": mut.line, "source": ast.unparse(tree)})
        if len(out) >= max_mutants:
            break
    return out


def run_mutation_probe(root: Path, target: dict[str, Any], max_mutants: int = 24,
                       timeout: int = 120) -> dict[str, Any]:
    """Run AST mutants through the target's pytest selection using a temp import injector."""
    module_path = root / target["module"]
    test_path = root / target["test"]
    result: dict[str, Any] = {"target": target.get("name", "?"), "killed": 0, "survived": 0,
                              "invalid": 0, "survivors": [], "mutants": [], "error": ""}
    if not module_path.is_file() or not test_path.is_file():
        result["error"] = "target/test file missing"
        return result
    source = module_path.read_text(encoding="utf-8")
    mutants = generate_mutants(source, max_mutants)
    result["mutants_total"] = len(mutants)
    with tempfile.TemporaryDirectory(prefix="nf-wdh-mut-") as td:
        tmp = Path(td)
        plugin = tmp / "nf_wdh_mutation_plugin.py"
        plugin.write_text(_MUTATION_PLUGIN, encoding="utf-8")
        env = dict(os.environ)
        env["PYTHONPATH"] = str(tmp) + os.pathsep + env.get("PYTHONPATH", "")
        env["NF_WDH_MUTANT_NAME"] = target["module_name"]
        env["NF_WDH_MUTANT_FILE"] = str(module_path)
        for mut in mutants:
            mp = tmp / f"mutant_{mut['index']}.py"
            mp.write_text(mut["source"], encoding="utf-8")
            env["NF_WDH_MUTANT_SOURCE"] = str(mp)
            cmd = [sys.executable, "-m", "pytest", str(test_path), "-q", "-x",
                   "-p", "nf_wdh_mutation_plugin"]
            if target.get("k_expr"):
                cmd += ["-k", target["k_expr"]]
            try:
                r = subprocess.run(cmd, cwd=str(root), env=env, capture_output=True,
                                   text=True, encoding="utf-8", errors="replace", timeout=timeout)
            except subprocess.TimeoutExpired:
                result["invalid"] += 1
                result["mutants"].append({"index": mut["index"], "desc": mut["desc"], "outcome": "timeout"})
                continue
            if r.returncode == 0:
                result["survived"] += 1
                result["survivors"].append({"index": mut["index"], "desc": mut["desc"], "line": mut["line"]})
                result["mutants"].append({"index": mut["index"], "desc": mut["desc"], "outcome": "survived"})
            elif r.returncode == 1:
                result["killed"] += 1
                result["mutants"].append({"index": mut["index"], "desc": mut["desc"], "outcome": "killed"})
            else:
                result["invalid"] += 1
                result["mutants"].append({"index": mut["index"], "desc": mut["desc"], "outcome": f"error:{r.returncode}"})
    denom = result["killed"] + result["survived"]
    result["kill_rate"] = round(result["killed"] / denom, 4) if denom else None
    return result


MUTATION_TARGETS: dict[str, dict[str, Any]] = {
    "ux-contract": {
        "name": "ux-contract",
        "module": "app/tests/windows_ux_contract.py",
        "module_name": "windows_ux_contract",
        "test": "app/tests/test_windows_ux_contract.py",
        "k_expr": "not gate",
    },
}


def mutation_findings(probe: dict[str, Any]) -> list[Finding]:
    out: list[Finding] = []
    for s in probe.get("survivors") or []:
        out.append(_finding(
            "mutation-survivor", "S2", "app/tests/windows_ux_contract.py",
            int(s.get("line") or 1), probe.get("target", "?"),
            f"AST mutant survived the selected tests: {s.get('desc')}",
            str(s.get("desc") or ""),
            "add an assertion that distinguishes this boundary/branch (a failing test for the "
            "mutated behaviour), then re-run --mutate.",
            f"survivor:{probe.get('target')}:{s.get('index')}",
        ))
    return out


# --------------------------------------------------------------------------- #
# orchestration
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class HunterDef:
    rule: str
    title: str
    func: Any
    needs_as_of: bool = False


HUNTERS: tuple[HunterDef, ...] = (
    HunterDef("jsonnode-reuse", "JsonNode/JsonObject/JsonArray attached without DeepClone", hunt_jsonnode_reuse),
    HunterDef("unlocked-write", "read-modify-write without lock or CAS", hunt_unlocked_write),
    HunterDef("rust-rename-gap", "Rust atomic write deletes the target before rename", hunt_rust_rename_gap),
    HunterDef("async-void", "async void handler not fully covered by try/catch", hunt_async_void),
    HunterDef("empty-catch", "empty catch block", hunt_empty_catch),
    HunterDef("absolute-timing-assert", "absolute wall-clock assert not via perf_gate", hunt_timing_asserts),
    HunterDef("copy-anchor", "tests bound to display copy instead of resource key", hunt_copy_anchors),
    HunterDef("stale-evidence", "risk ledger evidence is stale/expired (recomputed)", hunt_stale_evidence, True),
    HunterDef("weak-assertion", "assertion trivially defeated by mutation", hunt_weak_assertions),
)
HUNTER_BY_RULE = {h.rule: h for h in HUNTERS}


def run_hunters(root: Path, rules: Sequence[str] | None, as_of: date) -> list[HuntResult]:
    wanted = list(rules) if rules else [h.rule for h in HUNTERS]
    results: list[HuntResult] = []
    for h in HUNTERS:
        if h.rule not in wanted:
            continue
        res = h.func(root, as_of) if h.needs_as_of else h.func(root)
        results.append(res)
    return results


def _git_head(root: Path) -> str:
    try:
        return subprocess.check_output(["git", "-C", str(root), "rev-parse", "HEAD"],
                                       stderr=subprocess.DEVNULL, timeout=20).decode("ascii", "replace").strip()
    except Exception:
        return ""


def _git_dirty(root: Path) -> list[str] | None:
    try:
        out = subprocess.check_output(["git", "-C", str(root), "status", "--porcelain"],
                                      stderr=subprocess.DEVNULL, timeout=20).decode("utf-8", "replace")
        return [ln for ln in out.splitlines() if ln.strip()]
    except Exception:
        return None


def build_report(root: Path, rules: Sequence[str] | None, as_of: date,
                 exemptions_path: Path | None, fail_on: str,
                 mutation: dict[str, Any] | None = None) -> dict[str, Any]:
    results = run_hunters(root, rules, as_of)
    all_findings: list[Finding] = []
    rule_rows: list[dict[str, Any]] = []
    for res in results:
        all_findings.extend(res.findings)
        rule_rows.append({"rule": res.rule, "title": HUNTER_BY_RULE[res.rule].title,
                          "count": len(res.findings), "stats": res.stats})
    if mutation is not None:
        mf = mutation_findings(mutation)
        all_findings.extend(mf)
        rule_rows.append({"rule": "mutation-survivor", "title": "AST mutants passing the selected tests",
                          "count": len(mf), "stats": {k: v for k, v in mutation.items() if k not in ("mutants", "survivors")}})
    all_findings.sort(key=lambda f: (SEVERITY_RANK.get(f.severity, 9), f.rule, f.path, f.line, f.symbol))
    exemptions = load_exemptions(exemptions_path)
    selected_rules = {res.rule for res in results}
    if mutation is not None:
        selected_rules.add("mutation-survivor")
    # A filtered run (--hunter / --mutate) must not call exemptions for rules it did not run "stale".
    exemptions = [e for e in exemptions if e.rule in selected_rules]
    active, suppressed, expired, stale = apply_exemptions(all_findings, exemptions, as_of)
    if exemptions_path is not None and (expired or stale):
        ef = exemption_findings(expired, stale, _rel(root, exemptions_path))
        active.extend(ef)
        active.sort(key=lambda f: (SEVERITY_RANK.get(f.severity, 9), f.rule, f.path, f.line, f.symbol))
    by_sev = Counter(f.severity for f in active)
    by_rule = Counter(f.rule for f in active)
    if fail_on == "none":
        verdict = "pass"
        threshold = None
    else:
        threshold = SEVERITY_RANK.get(fail_on, 2)
        verdict = "fail" if any(SEVERITY_RANK.get(f.severity, 9) <= threshold for f in active) else "pass"
    report: dict[str, Any] = {
        "schema": SCHEMA,
        "root": str(root),
        "generated_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z"),
        "as_of": as_of.isoformat(),
        "git_head": _git_head(root),
        "git_dirty_entries": len(_git_dirty(root) or []) if _git_dirty(root) is not None else None,
        "fail_on": fail_on,
        "verdict": verdict,
        "rules": rule_rows,
        "summary": {
            "total_findings_raw": len(all_findings),
            "active": len(active),
            "suppressed_by_exemption": len(suppressed),
            "exemptions_expired": len(expired),
            "exemptions_stale": len(stale),
            "by_severity": {s: by_sev.get(s, 0) for s in SEVERITIES},
            "by_rule": dict(sorted(by_rule.items())),
        },
        "findings": [f.to_dict() for f in active],
        "suppressed": suppressed,
        "expired_exemptions": [e.__dict__ for e in expired],
        "stale_exemptions": [e.__dict__ for e in stale],
    }
    if mutation is not None:
        report["mutation"] = mutation
    return report


def render_text(report: dict[str, Any], max_per_rule: int = 0) -> str:
    s = report["summary"]
    sev = s["by_severity"]
    lines = [
        f"Windows defect hunter — schema {report['schema']}",
        f"root={report['root']} head={report['git_head'] or '?'} dirty_entries={report.get('git_dirty_entries')} "
        f"as_of={report['as_of']}",
        f"findings: active={s['active']} (S1={sev.get('S1', 0)} S2={sev.get('S2', 0)} S3={sev.get('S3', 0)}) "
        f"raw={s['total_findings_raw']} suppressed={s['suppressed_by_exemption']} "
        f"expired_exemptions={s['exemptions_expired']} stale_exemptions={s['exemptions_stale']}",
    ]
    by_rule: dict[str, list[dict[str, Any]]] = {}
    for f in report["findings"]:
        by_rule.setdefault(f["rule"], []).append(f)
    for row in report["rules"]:
        rule = row["rule"]
        fs = by_rule.get(rule) or []
        counts = Counter(f["severity"] for f in fs)
        lines.append(f"  {rule:<26} raw={row['count']:<4} active={len(fs):<4} "
                     f"[S1 {counts.get('S1', 0)} S2 {counts.get('S2', 0)} S3 {counts.get('S3', 0)}]")
    lines.append("")
    for sev in SEVERITIES:
        fs = [f for f in report["findings"] if f["severity"] == sev]
        if not fs:
            continue
        lines.append(f"== {sev} ({len(fs)}) ==")
        shown = fs if not max_per_rule else fs[:max_per_rule]
        for f in shown:
            lines.append(f"[{sev}] {f['rule']}  {f['path']}:{f['line']}  {f['symbol']}")
            lines.append(f"      {f['message']}")
            if f.get("evidence"):
                lines.append(f"      evidence: {f['evidence']}")
            if f.get("fix"):
                lines.append(f"      fix: {f['fix']}")
            lines.append(f"      fingerprint: {f['fingerprint']}")
        if len(shown) < len(fs):
            lines.append(f"  ... {len(fs) - len(shown)} more {sev} findings (use --json for all)")
    lines.append("")
    if report.get("mutation"):
        m = report["mutation"]
        lines.append(f"mutation probe {m.get('target')}: killed={m.get('killed')} survived={m.get('survived')} "
                     f"invalid={m.get('invalid')} kill_rate={m.get('kill_rate')}"
                     + (f" error={m.get('error')}" if m.get("error") else ""))
        for sv in m.get("survivors") or []:
            lines.append(f"  SURVIVED [{sv.get('index')}] {sv.get('desc')}")
    lines.append(f"RESULT: {report['verdict'].upper()}  (fail_on={report['fail_on']})")
    return "\n".join(lines)


# --------------------------------------------------------------------------- #
# self-test: synthetic positives, negatives, adversarial cases, mutation probe
# --------------------------------------------------------------------------- #
def _write(root: Path, rel: str, text: str) -> Path:
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8", newline="\n")
    return p


def _selftest_fixture(root: Path) -> None:
    _write(root, "app/windows/src/NFStudio.App.Core/JsonFixture.cs", "\n".join([
        "using System.Text.Json.Nodes;",
        "public sealed class JsonFixture",
        "{",
        "    public void Bad(JsonObject action, JsonArray changes)",
        "    {",
        "        var req = new JsonObject { [\"action\"] = action, [\"n\"] = 1 };",
        "        var arr = new JsonArray();",
        "        arr.Add(changes);",
        "    }",
        "    public void Good(JsonObject action)",
        "    {",
        "        var req = new JsonObject { [\"action\"] = action?.DeepClone() };",
        "        var fresh = JsonNode.Parse(\"{\");",
        "        req[\"fresh\"] = fresh;",
        "        var raw = \"[\\\"action\\\"] = action\";",
        "    }",
        "    public void BadExpr(JsonNode target) => _client.Call(new JsonObject { [\"target\"] = target });",
        "}",
    ]) + "\n")
    _write(root, "app/windows/src/NFStudio.App.Core/RmwFixture.cs", "\n".join([
        "public sealed class RmwFixture",
        "{",
        "    private readonly object _gate = new();",
        "    public void Bad(string path)",
        "    {",
        "        var before = File.ReadAllText(path);",
        "        AtomicFile.WriteAllText(path, before + \"x\");",
        "    }",
        "    public void Guarded(string path)",
        "    {",
        "        lock (_gate)",
        "        {",
        "            var before = File.ReadAllText(path);",
        "            AtomicFile.WriteAllText(path, before + \"x\");",
        "        }",
        "    }",
        "    public void Cas(string path)",
        "    {",
        "        var before = File.ReadAllText(path);",
        "        if (!AtomicFile.WriteAllTextIfUnchanged(path, before, before + \"x\")) return;",
        "    }",
        "    public void Unrelated(string readPath, string writePath)",
        "    {",
        "        var before = File.ReadAllText(readPath);",
        "        AtomicFile.WriteAllText(writePath, before + \"x\");",
        "    }",
        "    public void ReadOnceWriteTwice(string path)",
        "    {",
        "        var before = File.ReadAllText(path);",
        "        var a = before;",
        "        AtomicFile.WriteAllText(path, a + \"x\");",
        "    }",
        "}",
    ]) + "\n")
    _write(root, "app/core/src/HuntRenameFixture.rs", "\n".join([
        "fn atomic_write(path: &Path, bytes: &[u8], dir: &Path) {",
        "    let tmp = dir.join(\".tmp-x\");",
        "    fs::write(&tmp, bytes);",
        "    if path.exists() {",
        "        let _ = fs::remove_file(path);",
        "    }",
        "    match fs::rename(&tmp, path) { Ok(_) => Ok(()), Err(e) => Err(e) }",
        "}",
        "fn safe_write(path: &Path, bytes: &[u8], dir: &Path) {",
        "    let tmp = dir.join(\".tmp-y\");",
        "    fs::write(&tmp, bytes);",
        "    fs::rename(&tmp, path)",
        "}",
        "// fs::remove_file(path); fs::rename(&tmp, path);",
    ]) + "\n")
    _write(root, "app/windows/src/NFStudio.App/AsyncFixture.cs", "\n".join([
        "public sealed class AsyncFixture",
        "{",
        "    private async void OnBad(object sender, RoutedEventArgs e)",
        "    {",
        "        await SomethingAsync();",
        "    }",
        "    private async void OnGood(object sender, RoutedEventArgs e)",
        "    {",
        "        try",
        "        {",
        "            await SomethingAsync();",
        "        }",
        "        catch (Exception ex)",
        "        {",
        "            App.ReportUiException(ex, \"OnGood\");",
        "        }",
        "    }",
        "    private async void OnEmptyCatch(object sender, RoutedEventArgs e)",
        "    {",
        "        try { await SomethingAsync(); } catch (Exception) { }",
        "    }",
        "    private async void OnTrailing(object sender, RoutedEventArgs e)",
        "    {",
        "        try { await SomethingAsync(); } catch (Exception ex) { App.ReportUiException(ex, \"x\"); }",
        "        throw new InvalidOperationException();",
        "    }",
        "    private void Busy(object sender, RoutedEventArgs e)",
        "    {",
        "        try { } catch (Exception) { }",
        "        try { } catch (Exception) { throw; }",
        "        try { } catch (Exception ex) { System.Diagnostics.Debug.WriteLine(ex.Message); }",
        "        var s = \"catch (Exception) { }\";",
        "    }",
        "}",
    ]) + "\n")
    _write(root, "app/windows/src/NFStudio.App.Core/EmptyCatchDoc.cs", "\n".join([
        "public sealed class EmptyCatchDoc",
        "{",
        "    public void Undocumented()",
        "    {",
        "        try { Work(); } catch (Exception) { }",
        "    }",
        "    public void Documented()",
        "    {",
        "        try { Work(); }",
        "        catch (Exception)",
        "        {",
        "            // optional metadata: fall back to empty",
        "        }",
        "    }",
        "}",
    ]) + "\n")
    _write(root, "app/tests/test_timing_fixture.py", "\n".join([
        "import time",
        "import statistics",
        "def test_bad():",
        "    t0 = time.perf_counter()",
        "    elapsed = time.perf_counter() - t0",
        "    assert elapsed < 0.5",
        "def test_median_bad():",
        "    samples = []",
        "    for _ in range(3):",
        "        t0 = time.monotonic()",
        "        samples.append(time.monotonic() - t0)",
        "    assert statistics.median(samples) <= 0.2",
        "def test_bound_var_bad():",
        "    budget = 100.0",
        "    elapsed = time.perf_counter() - 1.0",
        "    assert elapsed < budget",
        "def test_good():",
        "    x = 1",
        "    assert x < 2",
        "    assert \"elapsed < 0.5\" in \"x\"",
        "def test_functional_only():",
        "    samples = [1, 2, 3]",
        "    assert len(samples) == 3",
        "def test_negative_bound():",
        "    t0 = time.perf_counter()",
        "    assert time.perf_counter() - t0 >= 0",
        "",
    ]) + "\n")
    _write(root, "app/windows/src/NFStudio.App/Strings/zh-CN/Resources.resw", "\n".join([
        "<?xml version=\"1.0\" encoding=\"utf-8\"?>",
        "<root>",
        "  <data name=\"UxCode_Fixture_Saved\" xml:space=\"preserve\"><value>保存成功</value></data>",
        "  <data name=\"UxCode_Fixture_Heading\" xml:space=\"preserve\"><value>工作台概览</value></data>",
        "</root>",
        "",
    ]))
    _write(root, "app/windows/src/NFStudio.App/Strings/en-US/Resources.resw", "\n".join([
        "<?xml version=\"1.0\" encoding=\"utf-8\"?>",
        "<root>",
        "  <data name=\"UxCode_Fixture_Saved\" xml:space=\"preserve\"><value>Saved</value></data>",
        "  <data name=\"UxCode_Fixture_Heading\" xml:space=\"preserve\"><value>Workbench overview</value></data>",
        "</root>",
        "",
    ]))
    _write(root, "app/tests/test_copy_fixture.py", "\n".join([
        "def test_copy_anchor_bad(cs, page):",
        "    copy = ux_copy(cs)",
        "    for anchor in (\"保存成功\", \"保存按钮\", \"SaveButton\"):",
        "        assert anchor in page or anchor in copy, anchor",
        "def test_key_contract_good(cs):",
        "    assert \"UxCode_Fixture_Saved\" in ux_keys(cs)",
        "def test_absence_good(page, cs):",
        "    assert \"保存成功\" not in page",
        "    def nested():",
        "        return \"保存成功\" not in cs",
        "",
    ]) + "\n")
    _write(root, "app/tests/test_weak_fixture.py", "\n".join([
        "def test_absorbing():",
        "    assert 1 + 1 == 2 or True",
        "def test_constant():",
        "    assert True",
        "def test_self_compare():",
        "    value = {\"a\": 1}",
        "    assert value[\"a\"] == value[\"a\"]",
        "def test_len_tautology():",
        "    xs = [1]",
        "    assert len(xs) >= 0",
        "def test_valid():",
        "    assert 1 + 1 == 2",
        "def test_deterministic_not_tautology():",
        "    import json",
        "    assert json.dumps({\"a\": 1}) == json.dumps({\"a\": 1})",
        "def test_is_true_not_tautology():",
        "    r = {\"ok\": True}",
        "    assert r[\"ok\"] is True",
        "",
    ]) + "\n")
    _write(root, RISK_REL, json.dumps({
        "schema": "nf-windows-risk-ledger/1",
        "evidence_policy": {"schema": "nf-windows-risk-evidence-policy/1", "as_of": "2026-12-27", "max_age_days": 90},
        "items": [
            {"id": "A-1", "evidence_freshness": {"state": "current", "verified_at": "2026-12-20", "reviewed_at": "2026-12-20"}},
            {"id": "A-2", "evidence_freshness": {"state": "stale", "verified_at": "2026-12-20", "reviewed_at": None}},
            {"id": "A-3", "evidence_freshness": {"state": "current", "verified_at": "2020-01-01", "reviewed_at": "2020-01-01"}},
        ],
    }, ensure_ascii=False, indent=2) + "\n")


def self_test() -> int:
    """Synthetic fixtures only; returns 0 when every check passes."""
    failures: list[str] = []

    def check(cond: bool, msg: str) -> None:
        if not cond:
            failures.append(msg)

    with tempfile.TemporaryDirectory(prefix="nf-wdh-selftest-") as td:
        root = Path(td)
        _selftest_fixture(root)
        as_of = date(2026, 12, 27)

        sample = 'var s = "} catch { }"; // catch { }\nvar t = @\"}}\"; /* } */ int x = 1;'
        clean, masked = cs_views(sample)
        check(len(clean) == len(sample) and len(masked) == len(sample), "cs_views must preserve length")
        check("catch" not in masked and "catch" in clean, "string content must stay in clean but be masked")
        check(clean.count("int x") == 1, "code after strings/comments must survive")
        check(_cut_expr("action, 1)") == "action", "_cut_expr must stop at top-level comma")
        check(_cut_expr("Path.Combine(a, b), 2") == "Path.Combine(a, b)", "_cut_expr must respect nesting")

        r = hunt_jsonnode_reuse(root)
        check(len(r.findings) == 3, f"jsonnode-reuse fixture expected 3 findings, got {len(r.findings)}")
        check(all(f.line > 0 for f in r.findings), "jsonnode findings need real line numbers")

        r = hunt_unlocked_write(root)
        names = sorted(f.symbol for f in r.findings)
        check(names == ["Bad", "ReadOnceWriteTwice"], f"unlocked-write fixture expects Bad+ReadOnceWriteTwice, got {names}")

        r = hunt_rust_rename_gap(root)
        check(len(r.findings) == 1 and r.findings[0].symbol == "HuntRenameFixture",
              f"rust-rename-gap fixture expects 1 finding, got {[(x.path, x.symbol) for x in r.findings]}")

        r = hunt_async_void(root)
        names = sorted(f.symbol for f in r.findings)
        check(names == ["OnBad", "OnEmptyCatch", "OnTrailing"], f"async-void fixture expects 3 findings, got {names}")

        r = hunt_empty_catch(root)
        sevs = sorted((f.symbol, f.severity) for f in r.findings)
        check(("Undocumented", "S2") in sevs and ("Documented", "S3") in sevs,
              f"empty-catch fixture severity mapping wrong: {sevs}")
        check(len(r.findings) == 4, f"empty-catch fixture expects 4 findings, got {len(r.findings)}")

        r = hunt_timing_asserts(root)
        syms = sorted(f.symbol for f in r.findings)
        check(syms == ["test_bad", "test_bound_var_bad", "test_median_bad"],
              f"timing fixture expects 3 bad functions, got {syms}")

        r = hunt_copy_anchors(root)
        check(len(r.findings) == 1 and "test_copy_fixture" in r.findings[0].path,
              f"copy-anchor fixture expected exactly one file finding, got {[f.path for f in r.findings]}")

        r = hunt_stale_evidence(root, as_of)
        check(len(r.findings) == 2, f"stale-evidence fixture expected stale+expired (2), got {len(r.findings)}")
        check(r.stats.get("by_state", {}).get("expired") == 1, "expired state must be recomputed despite stored current")
        check("A-3" in r.stats.get("wrongly_current_ids", []), "wrongly-current expired id must be named")
        older = hunt_stale_evidence(root, date(2030, 1, 1))
        check(older.stats.get("by_state", {}).get("current", 0) == 0, "TTL must expire all old evidence")

        r = hunt_weak_assertions(root)
        syms = sorted(f.symbol for f in r.findings)
        check(syms == ["test_absorbing", "test_constant", "test_len_tautology", "test_self_compare"],
              f"weak-assertion fixture expected 4, got {syms}")

        timed = hunt_timing_asserts(root).findings
        ex = [ExemptionEntry(f.rule, f.fingerprint, f.path, f.symbol, "fixture exemption", "selftest", "2027-01-01")
              for f in timed]
        active, suppressed, expired, stale = apply_exemptions(timed, ex, as_of)
        check(len(active) == 0 and len(suppressed) == len(timed) and not expired and not stale,
              "live exemptions must suppress findings by fingerprint")
        active2, suppressed2, expired2, _ = apply_exemptions(timed, ex, date(2027, 1, 2))
        check(len(active2) == len(timed) and len(expired2) == len(timed), "expired exemption must reactivate finding")
        stale_entries = [ExemptionEntry("x", "0" * 20, "p", "s", "r", "o", "2099-01-01")]
        _a, _s, _e, st = apply_exemptions(timed, stale_entries, as_of)
        check(len(st) == 1, "unmatched exemption must be reported stale")

        _write(root, "mut_helper.py", "def classify(n):\n    if n == 0:\n        return \"zero\"\n    return \"big\" if n > 3 else \"small\"\n")
        _write(root, "test_mut_helper.py", "\n".join([
            "from mut_helper import classify",
            "def test_zero():",
            "    assert classify(0) == \"zero\"",
            "def test_big():",
            "    assert classify(10) == \"big\"",
            "def test_small():",
            "    assert classify(1) == \"small\"",
            "",
        ]) + "\n")
        probe = run_mutation_probe(root, {"name": "selftest", "module": "mut_helper.py",
                                           "module_name": "mut_helper", "test": "test_mut_helper.py",
                                           "k_expr": ""}, max_mutants=8, timeout=120)
        check(not probe.get("error"), f"mutation probe error: {probe.get('error')}")
        check(probe.get("mutants_total", 0) >= 1, "mutation probe must generate mutants")
        check(probe.get("killed", 0) >= 1, f"mutation probe must detect killed mutants: {probe}")
        check(probe.get("survived", 0) >= 1, f"mutation probe must report surviving boundary mutants: {probe}")

    if failures:
        for i, f in enumerate(failures, 1):
            print(f"SELFTEST FAIL {i}: {f}")
        print("self-test FAILED: %d problem(s)" % len(failures))
        return 1
    print("windows_defect_hunter self-test ok")
    return 0


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #
def main(argv: Sequence[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]
        except Exception:
            pass
    parser = argparse.ArgumentParser(
        description="Windows low-level defect hunter (offline, stdlib-only). "
                    "Exit 0 = no active finding at/above --fail-on; 1 = findings; 2 = usage/internal error.",
    )
    parser.add_argument("--root", default=str(REPO_ROOT), help="repository root to scan (default: this repo)")
    parser.add_argument("--hunter", action="append", choices=[h.rule for h in HUNTERS],
                        help="scan only this rule (repeatable)")
    parser.add_argument("--json", action="store_true", help="emit JSON instead of the text summary")
    parser.add_argument("--out", help="also write the JSON report to this path")
    parser.add_argument("--fail-on", default=DEFAULT_FAIL_ON, choices=["S1", "S2", "S3", "none"],
                        help="lowest severity that makes the exit code 1 (default S2)")
    parser.add_argument("--as-of", default=None, help="date for evidence freshness (YYYY-MM-DD, default today)")
    parser.add_argument("--exemptions", default=None,
                        help="exemption JSON path (default: repo audit DEFECT_HUNTER_EXEMPTIONS.json)")
    parser.add_argument("--no-exemptions", action="store_true", help="ignore the exemption file")
    parser.add_argument("--max-per-rule", type=int, default=0, help="text output: limit findings shown per severity (0=all)")
    parser.add_argument("--mutate", nargs="?", const="all", default=None,
                        help="also run the AST mutation probe (target name or 'all'; default target ux-contract)")
    parser.add_argument("--mutate-max", type=int, default=24, help="max mutants per target (default 24)")
    parser.add_argument("--list", action="store_true", help="list rules and exit")
    parser.add_argument("--self-test", action="store_true", help="run synthetic fixtures + mutation probe and exit")
    args = parser.parse_args(argv)

    if args.list:
        for h in HUNTERS:
            print(f"{h.rule:<26} {h.title}")
        print("mutation-survivor          opt-in --mutate mutation probe (AST mutants surviving selected tests)")
        return 0
    if args.self_test:
        try:
            return self_test()
        except Exception as exc:  # noqa: BLE001 - CLI boundary
            print(f"self-test crashed: {type(exc).__name__}: {exc}")
            import traceback
            traceback.print_exc()
            return 2

    root = Path(args.root).resolve()
    if not root.is_dir():
        print(f"root not found: {root}", file=sys.stderr)
        return 2
    if args.as_of:
        parsed = _parse_date(args.as_of)
        if parsed is None:
            print(f"invalid --as-of (want YYYY-MM-DD): {args.as_of!r}", file=sys.stderr)
            return 2
        as_of = parsed
    else:
        as_of = date.today()
    if args.no_exemptions:
        exemptions_path: Path | None = None
    elif args.exemptions:
        exemptions_path = Path(args.exemptions)
        if not exemptions_path.is_absolute():
            exemptions_path = root / exemptions_path
    else:
        candidate = root / DEFAULT_EXEMPTIONS_REL
        exemptions_path = candidate if candidate.is_file() else None

    mutation: dict[str, Any] | None = None
    if args.mutate is not None:
        names = list(MUTATION_TARGETS) if args.mutate == "all" else [args.mutate]
        probes = []
        for name in names:
            if name not in MUTATION_TARGETS:
                print(f"unknown mutation target: {name!r}", file=sys.stderr)
                return 2
            probes.append(run_mutation_probe(root, MUTATION_TARGETS[name], args.mutate_max))
        mutation = probes[0] if len(probes) == 1 else {"target": "all", "probes": probes,
                                                       "killed": sum(p["killed"] for p in probes),
                                                       "survived": sum(p["survived"] for p in probes),
                                                       "invalid": sum(p["invalid"] for p in probes),
                                                       "survivors": [s for p in probes for s in p.get("survivors", [])],
                                                       "kill_rate": None}

    try:
        report = build_report(root, args.hunter or None, as_of, exemptions_path, args.fail_on, mutation)
    except Exception as exc:  # noqa: BLE001 - CLI boundary
        print(f"hunter crashed: {type(exc).__name__}: {exc}", file=sys.stderr)
        import traceback
        traceback.print_exc()
        return 2
    if args.out:
        outp = Path(args.out)
        outp.parent.mkdir(parents=True, exist_ok=True)
        outp.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(render_text(report, args.max_per_rule))
    return 0 if report["verdict"] == "pass" else 1


if __name__ == "__main__":
    sys.exit(main())
