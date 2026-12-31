#!/usr/bin/env python
"""V6-57 三面一致性矩阵生成器（nf-surface-consistency-matrix/1）。

真源：app/capability-registry.json 的 entries（当前 579 op）。
五面 presence 由真实面清单/源码扫描得出，不手抄 op 名单：
  studio  = app/windows/src/**/*.cs 中 CoreClient.Call("<op>") 字面绑定（排除 obj/bin）
  cli     = app/agent-tools.json pro 映射（evaluate 放行依据）且真实可路由：Rust dispatch match arm 或
            Python core.py_ops（combo-workbench-* / domain-pack-*；与 nf dev run 同一路）
  mcp     = app/mcp-capability-tools.json tools（registry_digest 一致才被 mcp_ops._capability_tools 采纳）
  tui     = tui/_capability_catalog.py CAPABILITIES（只读目录 inspect；registry_digest 一致）
  android = app/android AgentToolRegistry.kt TOOLS（Daily 30）工具的 ops 映射
缺位写 missing/not_applicable + reason{code,message}；present 必须有 evidence{source,ref,...}。

用法：python scripts/nf_surface_matrix.py --write | --check | --show
"""
from __future__ import annotations

import argparse
import ast
import hashlib
import json
import re
import sys
from pathlib import Path
from typing import Any

_SRC_DIR = Path(__file__).resolve().parents[1] / "desktop" / "src"
if str(_SRC_DIR) not in sys.path:
    sys.path.insert(0, str(_SRC_DIR))

from core import atomic_write  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
SCHEMA_ID = "nf-surface-consistency-matrix/1"
MATRIX_REL = "app/capability-consistency-matrix.json"
SURFACE_IDS = ("studio", "cli", "mcp", "tui", "android")

SURFACE_META = [
    {"id": "studio", "name": "NF Studio（WinUI）",
     "semantics": "可执行接线：app/windows/src 下 *.cs（排除 obj/bin）存在 CoreClient.Call(\"<op>\") 字面调用；CommandPalettePage 经 CapabilityCatalog 只读展示全量注册表，不算执行接线。"},
    {"id": "cli", "name": "CLI（nf-app）",
     "semantics": "可执行分派：nf dev run --op <op>（python -m nf_app）经 agent_policy.evaluate(pro) 放行（读直接 ALLOW、写需 --approve + capability grant）。present 需同时有：app/agent-tools.json pro 同名工具的 ops 含该 op，且真实路由存在——Rust dispatch match arm（app/core/src/ops/mod.rs）或 Python core.py_ops（desktop/src/core/py_ops.py；combo-workbench-* / domain-pack-*）。旧判据只看 pro 映射会把 22 条 Python op 误报 present。CLI.md §3 登记只作附加 evidence。"},
    {"id": "mcp", "name": "MCP（nf serve --ops）",
     "semantics": "app/mcp-capability-tools.json 在 registry_digest 一致时导出为该 op 的 MCP 工具；运行时由 desktop/src/core/mcp_ops.py#_capability_tools 读取。"},
    {"id": "tui", "name": "TUI（nf-tui --capabilities）",
     "semantics": "只读目录可见性（inspect）：tui/_capability_catalog.py CAPABILITIES 含该 op 且 registry_digest 一致；不表示 TUI 可执行该 op。"},
    {"id": "android", "name": "Android（AgentToolRegistry）",
     "semantics": "可执行接线：app/android AgentToolRegistry.kt TOOLS（Daily 30）某工具的 ops 含该 op；移动端不开放 Pro 面。"},
]

MISSING = {
    "studio": ("studio_not_wired",
               "app/windows/src/**/*.cs 中无 CoreClient.Call(\"{op}\") 字面调用；Studio 未接线该 op（命令面板 CapabilityCatalog 仅只读展示注册表，不算执行接线）"),
    "cli": ("cli_no_dispatch",
            "app/agent-tools.json pro 表无同名工具或其 ops 不含 {op}；nf dev run 的 evaluate() 会 DENY；app/docs/CLI.md §3 也未登记"),
    "mcp": ("mcp_tool_not_exported",
            "app/mcp-capability-tools.json tools 中无 {op}（或 registry_digest 不一致未被 mcp_ops._capability_tools 采纳）"),
    "tui": ("tui_catalog_absent",
            "tui/_capability_catalog.py CAPABILITIES 中无 {op}（nf-tui --capabilities 不列出）"),
    "android": ("android_not_in_daily_registry",
                "app/android/.../AgentToolRegistry.kt TOOLS（Daily 30）无工具的 ops 映射到 {op}；移动端只开放 Daily 工具面（Pro 597 仅桌面/CLI）"),
}


def canonical_bytes(obj: Any) -> bytes:
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")


def sha256_hex(obj: Any) -> str:
    return hashlib.sha256(canonical_bytes(obj)).hexdigest()


def _rel(root: Path, path: Path) -> str:
    try:
        return path.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        return path.as_posix()


def _read_json(root: Path, rel: str) -> Any:
    return json.loads((root / rel).read_text(encoding="utf-8"))


def scan_studio(root: Path) -> dict:
    inv: dict[str, dict] = {}
    base = root / "app" / "windows" / "src"
    rx = re.compile(r'\.Call\(\s*"([a-z0-9][a-z0-9-]*)"')
    rx2 = re.compile(r"CoreOps\.(op_[A-Za-z0-9_]+)")
    coreops: dict[str, str] = {}
    core_path = base / "NFStudio.App.Core" / "CoreOps.g.cs"
    if core_path.is_file():
        for cl in core_path.read_text(encoding="utf-8", errors="replace").splitlines():
            cm = re.search(r'const string (op_[A-Za-z0-9_]+) = "([^"]+)"', cl)
            if cm:
                coreops[cm.group(1)] = cm.group(2)

    if not base.is_dir():
        return inv
    for p in sorted(base.rglob("*.cs")):
        parts = p.relative_to(base).parts
        if "obj" in parts or "bin" in parts:
            continue
        text = p.read_text(encoding="utf-8", errors="replace")
        for i, line in enumerate(text.splitlines(), 1):
            for m in rx.finditer(line):
                name = m.group(1)
                if name not in inv:
                    inv[name] = {"source": _rel(root, p), "ref": "CoreClient.Call at line %d" % i, "mode": "executable"}
            for m in rx2.finditer(line):
                name = coreops.get(m.group(1))
                if name and name not in inv:
                    inv[name] = {"source": _rel(root, p), "ref": "CoreOps.%s at line %d" % (m.group(1), i), "mode": "executable"}
    return inv


def _cli_doc_lines(root: Path) -> dict:
    out: dict[str, int] = {}
    p = root / "app" / "docs" / "CLI.md"
    if not p.is_file():
        return out
    lines = p.read_text(encoding="utf-8").splitlines()
    start = end = None
    for i, line in enumerate(lines):
        if line.startswith("## 3. "):
            start = i
        elif start is not None and line.startswith("## 4. "):
            end = i
            break
    if start is None:
        return out
    if end is None:
        end = len(lines)
    rx = re.compile(r"^\|\s*`([a-z0-9][a-z0-9-]*)`\s*\|")
    for i in range(start, end):
        m = rx.match(lines[i])
        if m:
            out[m.group(1)] = i + 1
    return out


def _rust_route_names(root: Path) -> set:
    """真实 Rust dispatch arm 名单（复用 nf_tools.parse_dispatch 的 regex 真源）。"""
    scripts_dir = str(root / "scripts")
    if scripts_dir not in sys.path:
        sys.path.insert(0, scripts_dir)
    try:
        import nf_tools  # noqa: PLC0415
        return set(nf_tools.parse_dispatch(root))
    except Exception:  # noqa: BLE001 - 缺件时 present 不放水，交给 verify 报缺失
        return set()


def _python_route_names(root: Path) -> set:
    """真实 Python 面 op 名单（core.py_ops.names() → 两模块 PY_OPS 并集）。"""
    src = str(root / "desktop" / "src")
    if src not in sys.path:
        sys.path.insert(0, src)
    try:
        from core import py_ops  # noqa: PLC0415
        return set(py_ops.names())
    except Exception:  # noqa: BLE001 - 缺件时 present 不放水
        return set()


def scan_cli(root: Path) -> dict:
    inv: dict[str, dict] = {}
    doc = _read_json(root, "app/agent-tools.json")
    doclines = _cli_doc_lines(root)
    rust_names = _rust_route_names(root)
    py_names = _python_route_names(root)
    for tool in doc.get("pro") or []:
        if not isinstance(tool, dict):
            continue
        name = tool.get("name")
        ops = tool.get("ops") or []
        if not name or name not in ops or name in inv:
            continue
        # 不只手抄目录映射：必须有真实可分派的路由（Rust dispatch 或 Python py_ops）。
        # 否则 evaluate(pro) 虽放行，dev run 仍会走到未知 op（存量 22 条 PY_OPS 曾如此）。
        if name in py_names:
            route, ref = "python", "core.py_ops.run(name, args)"
            dispatch_source = "desktop/src/core/py_ops.py"
        elif name in rust_names:
            route, ref = "rust", "core.call_ok -> nf-app-core dispatch"
            dispatch_source = "app/core/src/ops/mod.rs"
        else:
            continue
        ev = {"source": "app/cli/nf_app/commands/dev_cmd.py",
              "ref": "cmd_run -> %s" % ref,
              "mode": "executable", "route": route,
              "command": "python -m nf_app dev run --op %s" % name,
              "catalog": "app/agent-tools.json pro[name=%s].ops" % name,
              "dispatch_source": dispatch_source}
        if name in doclines:
            ev["cli_doc"] = "app/docs/CLI.md:%d" % doclines[name]
        inv[name] = ev
    return inv


def scan_mcp(root: Path, registry_digest: str) -> dict:
    inv: dict[str, dict] = {}
    p = root / "app" / "mcp-capability-tools.json"
    if not p.is_file():
        return inv
    doc = json.loads(p.read_text(encoding="utf-8"))
    if doc.get("schema") != "nf-mcp-capability-tools/1" or doc.get("registry_digest") != registry_digest:
        return inv
    for tool in doc.get("tools") or []:
        if not isinstance(tool, dict):
            continue
        name = tool.get("name")
        if not name or tool.get("registry_digest") != registry_digest or name in inv:
            continue
        inv[name] = {"source": "app/mcp-capability-tools.json", "ref": "tools[name=%s]" % name,
                     "mode": "executable", "registry_digest": registry_digest,
                     "runtime": "desktop/src/core/mcp_ops.py#_capability_tools"}
    return inv


def scan_tui(root: Path, registry_digest: str) -> dict:
    inv: dict[str, dict] = {}
    p = root / "tui" / "_capability_catalog.py"
    if not p.is_file():
        return inv
    try:
        tree = ast.parse(p.read_text(encoding="utf-8"))
    except SyntaxError:
        return inv
    names: set[str] = set()
    digest = None
    for node in tree.body:
        if not isinstance(node, ast.Assign) or len(node.targets) != 1 or not isinstance(node.targets[0], ast.Name):
            continue
        target = node.targets[0].id
        try:
            value = ast.literal_eval(node.value)
        except (ValueError, SyntaxError):  # 静默跳过理由：可选面/缺失即按缺省处理（调用方按缺失如实呈现，不改变判定）
            continue
        if target == "REGISTRY_DIGEST":
            digest = value
        elif target == "CAPABILITIES" and isinstance(value, list):
            for item in value:
                if isinstance(item, dict) and isinstance(item.get("name"), str):
                    names.add(item["name"])
    if digest != registry_digest:
        return inv
    for name in sorted(names):
        inv[name] = {"source": "tui/_capability_catalog.py", "ref": "CAPABILITIES[name=%s]" % name,
                     "mode": "inspect", "registry_digest": registry_digest}
    return inv


ANDROID_REL = "app/android/app/src/main/java/dev/ninfenz/mobile/data/AgentToolRegistry.kt"


def scan_android(root: Path) -> dict:
    inv: dict[str, dict] = {}
    p = root / ANDROID_REL
    if not p.is_file():
        return inv
    text = p.read_text(encoding="utf-8")
    rx = re.compile(r'AgentToolSpec\(\s*"([^"]+)"(.*?)\n\s*\),\s*', re.S)
    for m in rx.finditer(text):
        tool_id = m.group(1)
        body = m.group(2)
        om = re.search(r"ops\s*=\s*listOf\(([^)]*)\)", body)
        if not om:
            continue
        for op in re.findall(r'"([^"]+)"', om.group(1)):
            if op not in inv:
                inv[op] = {"source": ANDROID_REL,
                           "ref": "AgentToolRegistry.TOOLS[id=%s].ops" % tool_id,
                           "mode": "executable"}
    return inv


def collect_inventories(root: Path, registry_digest: str) -> dict:
    return {
        "studio": scan_studio(root),
        "cli": scan_cli(root),
        "mcp": scan_mcp(root, registry_digest),
        "tui": scan_tui(root, registry_digest),
        "android": scan_android(root),
    }


def _summary(rows: list) -> dict:
    by_surface = {}
    totals = {"present": 0, "missing": 0, "not_applicable": 0}
    reason_codes: dict[str, int] = {}
    for sid in SURFACE_IDS:
        counts = {"present": 0, "missing": 0, "not_applicable": 0}
        for row in rows:
            if not isinstance(row, dict):
                continue
            cell = (row.get("surfaces") or {}).get(sid) or {}
            if not isinstance(cell, dict):
                continue
            status = cell.get("status")
            if status in counts:
                counts[status] += 1
            reason = cell.get("reason")
            if status != "present" and isinstance(reason, dict) and reason.get("code"):
                reason_codes[str(reason["code"])] = reason_codes.get(str(reason["code"]), 0) + 1
        by_surface[sid] = counts
        for k in counts:
            totals[k] += counts[k]
    return {
        "ops_total": len(rows),
        "surfaces_total": len(SURFACE_IDS),
        "cells_total": len(rows) * len(SURFACE_IDS),
        "status_totals": totals,
        "by_surface": by_surface,
        "rows_with_missing": sum(1 for row in rows if any((c or {}).get("status") == "missing" for c in (row.get("surfaces") or {}).values())),
        "rows_with_not_applicable": sum(1 for row in rows if any((c or {}).get("status") == "not_applicable" for c in (row.get("surfaces") or {}).values())),
        "reason_codes": {k: reason_codes[k] for k in sorted(reason_codes)},
    }


def build_matrix(entries: list, inventories: dict, registry_version: str, registry_digest: str) -> dict:
    rows = []
    for entry in sorted((e for e in entries if isinstance(e, dict) and e.get("name")), key=lambda e: e["name"]):
        name = entry["name"]
        ann = entry.get("annotations") or {}
        deprecated = entry.get("status") == "deprecated" or bool(entry.get("deprecated"))
        row = {
            "op": name,
            "title": entry.get("title") or name,
            "kind": "read" if ann.get("readOnlyHint") is True else "write",
            "capability": entry.get("capability"),
            "side_effect": entry.get("side_effect") or "unknown",
            "deprecated": deprecated,
            "replaced_by": entry.get("replaced_by"),
            "surfaces": {},
        }
        for sid in SURFACE_IDS:
            ev = (inventories.get(sid) or {}).get(name)
            if ev is not None:
                row["surfaces"][sid] = {"status": "present", "evidence": dict(ev)}
            elif deprecated:
                row["surfaces"][sid] = {"status": "not_applicable", "reason": {
                    "code": "op_deprecated_replaced",
                    "message": "%s: registry status=deprecated, replaced_by=%s；该面不接线旧 op（以替代 op 为准）" % (name, entry.get("replaced_by") or "-")}}
            else:
                code, template = MISSING[sid]
                row["surfaces"][sid] = {"status": "missing", "reason": {"code": code, "message": template.format(op=name)}}
        rows.append(row)
    doc = {
        "schema": SCHEMA_ID,
        "generated_by": "scripts/nf_surface_matrix.py --write",
        "registry_version": registry_version,
        "registry_digest": registry_digest,
        "surfaces": [dict(x) for x in SURFACE_META],
        "ops": rows,
        "summary": _summary(rows),
    }
    doc["digest"] = sha256_hex(doc)
    return doc


def build_from_root(root: Path = ROOT, entries: list | None = None) -> dict:
    registry = _read_json(root, "app/capability-registry.json")
    reg_entries = registry.get("entries") or []
    if entries is not None:
        reg_entries = entries
    digest = str(registry.get("registry_digest") or "")
    inventories = collect_inventories(root, digest)
    return build_matrix(reg_entries, inventories, str(registry.get("version") or ""), digest)


def _nonempty_str(v: Any) -> bool:
    return isinstance(v, str) and bool(v.strip())


def _cell_issues(op: str, sid: str, cell: Any) -> list[str]:
    """单格（op × surface）校验：状态 + evidence/reason 互斥与必填。"""
    if not isinstance(cell, dict):
        return ["%s.%s: cell 必须是 object" % (op, sid)]
    status = cell.get("status")
    if status not in ("present", "missing", "not_applicable"):
        return ["%s.%s: status 非法 %r" % (op, sid, status)]
    ev = cell.get("evidence")
    reason = cell.get("reason")
    issues: list[str] = []
    if status == "present":
        if not isinstance(ev, dict) or not _nonempty_str(ev.get("source")) or not _nonempty_str(ev.get("ref")):
            issues.append("%s.%s: present 必须有 evidence{source,ref}" % (op, sid))
        if reason is not None:
            issues.append("%s.%s: present 不得带 reason" % (op, sid))
    else:
        if not isinstance(reason, dict) or not _nonempty_str(reason.get("code")) or not _nonempty_str(reason.get("message")):
            issues.append("%s.%s: %s 必须有 reason{code,message}（禁止裸缺位）" % (op, sid, status))
        if ev is not None:
            issues.append("%s.%s: %s 不得带 evidence" % (op, sid, status))
    return issues


def _row_issues(row: Any, seen: set[str]) -> list[str]:
    """单条 ops[] 行校验；`seen` 跨行累计用于重复 op 检测。"""
    if not isinstance(row, dict):
        return ["ops[] 必须是 object"]
    op = row.get("op")
    if not _nonempty_str(op):
        return ["op 行缺 op 名"]
    issues: list[str] = []
    if op in seen:
        issues.append("op 重复：%s" % op)
    seen.add(op)
    if row.get("kind") not in ("read", "write"):
        issues.append("%s: kind 必须是 read/write" % op)
    cell_surfaces = row.get("surfaces")
    if not isinstance(cell_surfaces, dict) or set(cell_surfaces) != set(SURFACE_IDS):
        issues.append("%s: surfaces 必须恰含五面 %s" % (op, list(SURFACE_IDS)))
        return issues
    for sid in SURFACE_IDS:
        issues += _cell_issues(op, sid, cell_surfaces.get(sid))
    return issues


def _surface_meta_issues(doc: dict) -> list[str]:
    """surfaces 五面描述块的顺序/必填校验。"""
    surfaces = doc.get("surfaces")
    if not isinstance(surfaces, list) or len(surfaces) != len(SURFACE_IDS):
        return ["surfaces 必须恰为 5 面"]
    issues: list[str] = []
    ids = [s.get("id") if isinstance(s, dict) else None for s in surfaces]
    if ids != list(SURFACE_IDS):
        issues.append("surfaces 顺序/集合必须为 %s，实际 %s" % (list(SURFACE_IDS), ids))
    for s in surfaces:
        if not isinstance(s, dict) or not _nonempty_str(s.get("semantics")) or not _nonempty_str(s.get("name")):
            issues.append("surface 描述缺 name/semantics")
    return issues


def validate_doc(doc: Any) -> list:
    issues: list[str] = []
    if not isinstance(doc, dict):
        return ["矩阵顶层必须是 object"]
    if doc.get("schema") != SCHEMA_ID:
        issues.append("schema 必须是 %s" % SCHEMA_ID)
    if not _nonempty_str(doc.get("registry_version")):
        issues.append("registry_version 不能为空")
    if not (isinstance(doc.get("registry_digest"), str) and re.fullmatch(r"[0-9a-f]{64}", doc["registry_digest"])):
        issues.append("registry_digest 必须是 64 位小写 hex")
    issues += _surface_meta_issues(doc)
    rows = doc.get("ops")
    if not isinstance(rows, list) or not rows:
        issues.append("ops 必须是非空数组")
        return issues
    seen: set[str] = set()
    for row in rows:
        issues += _row_issues(row, seen)
    computed = _summary(rows)
    if doc.get("summary") != computed:
        issues.append("summary 与 ops 重算不一致")
    body = {k: v for k, v in doc.items() if k != "digest"}
    if not (isinstance(doc.get("digest"), str) and re.fullmatch(r"[0-9a-f]{64}", doc["digest"] or "")):
        issues.append("digest 必须是 64 位小写 hex")
    elif sha256_hex(body) != doc["digest"]:
        issues.append("digest 与 canonical(文档去掉 digest) 不一致")
    return issues


def verify_doc(doc: Any, root: Path = ROOT, entries: list | None = None) -> list:
    issues = validate_doc(doc)
    try:
        fresh = build_from_root(root, entries=entries)
    except Exception as exc:  # noqa: BLE001 - verify 必须报问题而不是崩
        return issues + ["无法从真源重算：%s: %s" % (type(exc).__name__, exc)]
    if not isinstance(doc, dict):
        return issues
    if canonical_bytes(doc) == canonical_bytes(fresh):
        return issues
    if doc.get("digest") != fresh.get("digest"):
        issues.append("digest 与生成器重算不一致：disk=%s fresh=%s" % (str(doc.get("digest"))[:16], str(fresh.get("digest"))[:16]))
    disk_ops = {r.get("op"): r for r in (doc.get("ops") or []) if isinstance(r, dict)}
    fresh_ops = {r["op"]: r for r in fresh.get("ops") or []}
    for n in sorted(set(fresh_ops) - set(disk_ops)):
        issues.append("缺少新 op 行（注册表有、矩阵无）：%s" % n)
    for n in sorted(set(disk_ops) - set(fresh_ops)):
        issues.append("多出未知 op 行（注册表已无）：%s" % n)
    for n in sorted(set(disk_ops) & set(fresh_ops)):
        if canonical_bytes(disk_ops[n]) != canonical_bytes(fresh_ops[n]):
            issues.append("op 行与真实面清单不一致：%s" % n)
    for k in ("registry_version", "registry_digest", "surfaces", "summary", "schema", "generated_by"):
        if canonical_bytes(doc.get(k)) != canonical_bytes(fresh.get(k)):
            issues.append("顶层字段与生成器重算不一致：%s" % k)
    if not issues:
        issues.append("矩阵与生成器重算不一致（被篡改或过期）")
    return issues


def verify_file(path: Path, root: Path = ROOT, entries: list | None = None) -> list:
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return ["矩阵文件不存在：%s" % path]
    except (OSError, json.JSONDecodeError) as exc:
        return ["矩阵不是合法 JSON：%s" % exc]
    return verify_doc(doc, root=root, entries=entries)


def dump_text(doc: dict) -> str:
    return json.dumps(doc, ensure_ascii=False, sort_keys=True, indent=2) + "\n"


def matrix_path(root: Path = ROOT) -> Path:
    return root / MATRIX_REL


def coverage_of(doc: dict) -> dict:
    summary = doc.get("summary") or {}
    by_surface = summary.get("by_surface") or {}
    out = {}
    for sid in SURFACE_IDS:
        c = by_surface.get(sid) or {"present": 0, "missing": 0, "not_applicable": 0}
        applicable = c.get("present", 0) + c.get("missing", 0)
        rate = round(100.0 * c.get("present", 0) / applicable, 1) if applicable else 0.0
        out[sid] = {"present": c.get("present", 0), "missing": c.get("missing", 0),
                    "not_applicable": c.get("not_applicable", 0), "applicable": applicable, "coverage_pct": rate}
    return {"schema": "nf-surface-matrix-coverage/1", "ops_total": summary.get("ops_total", 0),
            "matrix_digest": doc.get("digest"), "registry_digest": doc.get("registry_digest"),
            "by_surface": out, "reason_codes": summary.get("reason_codes", {})}


def schema_document() -> dict:
    cell = {
        "type": "object", "additionalProperties": False, "required": ["status"],
        "properties": {
            "status": {"enum": ["present", "missing", "not_applicable"]},
            "evidence": {"type": "object", "minProperties": 1, "required": ["source", "ref"],
                         "properties": {"source": {"type": "string", "minLength": 1}, "ref": {"type": "string", "minLength": 1}},
                         "additionalProperties": True},
            "reason": {"type": "object", "additionalProperties": False, "required": ["code", "message"],
                       "properties": {"code": {"type": "string", "minLength": 1}, "message": {"type": "string", "minLength": 1}}},
        },
        "allOf": [
            {"if": {"properties": {"status": {"const": "present"}}, "required": ["status"]},
             "then": {"required": ["evidence"], "not": {"required": ["reason"]}}},
            {"if": {"properties": {"status": {"enum": ["missing", "not_applicable"]}}, "required": ["status"]},
             "then": {"required": ["reason"], "not": {"required": ["evidence"]}}},
        ],
    }
    counts = {"type": "object", "additionalProperties": False, "required": ["present", "missing", "not_applicable"],
              "properties": {"present": {"type": "integer", "minimum": 0}, "missing": {"type": "integer", "minimum": 0},
                             "not_applicable": {"type": "integer", "minimum": 0}}}
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "$id": SCHEMA_ID, "title": "NF surface consistency matrix (V6-57)", "type": "object",
        "additionalProperties": False,
        "required": ["schema", "generated_by", "registry_version", "registry_digest", "surfaces", "ops", "summary", "digest"],
        "properties": {
            "schema": {"const": SCHEMA_ID},
            "generated_by": {"type": "string", "minLength": 1},
            "registry_version": {"type": "string", "minLength": 1},
            "registry_digest": {"type": "string", "pattern": "^[0-9a-f]{64}$"},
            "surfaces": {"type": "array", "minItems": 5, "maxItems": 5, "items": {
                "type": "object", "additionalProperties": False, "required": ["id", "name", "semantics"],
                "properties": {"id": {"enum": list(SURFACE_IDS)}, "name": {"type": "string", "minLength": 1},
                               "semantics": {"type": "string", "minLength": 1}}}},
            "ops": {"type": "array", "minItems": 1, "items": {
                "type": "object", "additionalProperties": False,
                "required": ["op", "title", "kind", "capability", "side_effect", "deprecated", "replaced_by", "surfaces"],
                "properties": {
                    "op": {"type": "string", "minLength": 1}, "title": {"type": "string"},
                    "kind": {"enum": ["read", "write"]}, "capability": {"type": ["string", "null"]},
                    "side_effect": {"type": "string"}, "deprecated": {"type": "boolean"},
                    "replaced_by": {"type": ["string", "null"]},
                    "surfaces": {"type": "object", "additionalProperties": False,
                                 "required": list(SURFACE_IDS),
                                 "properties": {sid: cell for sid in SURFACE_IDS}},
                }}},
            "summary": {"type": "object", "additionalProperties": False,
                        "required": ["ops_total", "surfaces_total", "cells_total", "status_totals", "by_surface",
                                     "rows_with_missing", "rows_with_not_applicable", "reason_codes"],
                        "properties": {
                            "ops_total": {"type": "integer", "minimum": 1}, "surfaces_total": {"const": 5},
                            "cells_total": {"type": "integer", "minimum": 5}, "status_totals": counts,
                            "by_surface": {"type": "object", "additionalProperties": False, "required": list(SURFACE_IDS),
                                           "properties": {sid: counts for sid in SURFACE_IDS}},
                            "rows_with_missing": {"type": "integer", "minimum": 0},
                            "rows_with_not_applicable": {"type": "integer", "minimum": 0},
                            "reason_codes": {"type": "object", "additionalProperties": {"type": "integer", "minimum": 1}},
                        }},
            "digest": {"type": "string", "pattern": "^[0-9a-f]{64}$"},
        },
    }


def main(argv: list | None = None) -> int:
    parser = argparse.ArgumentParser(description="V6-57 surface consistency matrix generator")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--write", action="store_true", help="从真源重算并写入 app/capability-consistency-matrix.json")
    group.add_argument("--check", action="store_true", help="校验磁盘矩阵与真源重算一致（篡改/过期→非零）")
    group.add_argument("--show", action="store_true", help="打印当前磁盘矩阵摘要")
    parser.add_argument("--root", default=str(ROOT), help="仓库根（测试可指定临时副本）")
    args = parser.parse_args(argv)
    root = Path(args.root).resolve()
    path = matrix_path(root)
    if args.write:
        doc = build_from_root(root)
        errs = validate_doc(doc)
        if errs:
            for e in errs:
                print("surface-matrix: " + e, file=sys.stderr)
            return 1
        path.parent.mkdir(parents=True, exist_ok=True)
        new_text = dump_text(doc)
        old_text = path.read_text(encoding="utf-8") if path.is_file() else None
        if old_text != new_text:
            atomic_write.write_text(path, new_text)
        print("surface-matrix: wrote %s ops=%d digest=%s" % (MATRIX_REL, len(doc["ops"]), doc["digest"][:16]))
        return 0
    if args.check:
        issues = verify_file(path, root=root)
        if issues:
            for e in issues:
                print("surface-matrix: " + e, file=sys.stderr)
            return 1
        doc = json.loads(path.read_text(encoding="utf-8"))
        print("surface-matrix: OK ops=%d digest=%s" % (len(doc["ops"]), doc["digest"][:16]))
        return 0
    if args.show:
        doc = json.loads(path.read_text(encoding="utf-8"))
        print(json.dumps(coverage_of(doc), ensure_ascii=False, sort_keys=True, indent=2))
        return 0
    parser.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
