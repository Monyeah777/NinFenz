"""nf-tools 生成逻辑（从 scripts/nf_tools.py 拆出的构建子域）：dispatch/CLI 文档解析与 payload 组装。"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

DISPATCH = "app/core/src/ops/mod.rs"
CLI_DOC = "app/docs/CLI.md"
OUT_REL = "app/nf-tools.json"
SCHEMA = "nf-tools/1"
ABI = "nf-app-core/1"
ENDS = ["cli", "android", "desktop-jna"]

def _rel(root: Path, rel: str) -> Path:
    return root / rel
def parse_dispatch(root: Path) -> list[str]:
    """从 `dispatch` 的 match arm 取 op 名（代码面权威）。"""
    src = _rel(root, DISPATCH).read_text(encoding="utf-8")
    # 一条 arm 可能是 `"a" | "b" => ...`；两个名字都要登记，否则别名进不了 graph/2 白名单。
    names: list[str] = []
    for m in re.finditer(r'^[ \t]*((?:"[a-z0-9-]+"[ \t]*\|[ \t]*)*"[a-z0-9-]+")[ \t]*=>', src, re.M):
        names.extend(re.findall(r'"([a-z0-9-]+)"', m.group(1)))
    return sorted(set(names))
def _expand_cell(text: str) -> list[str]:
    """展开 `` `a` / `b` `` 与 `` `trust-root-add/rotate/verify` `` 两种写法。"""
    out: list[str] = []
    for span in re.findall(r"`([^`]+)`", text):
        parts = [p.strip() for p in span.split("/")]
        first = parts[0]
        prefix = first[: first.rfind("-") + 1] if "-" in first else ""
        for i, part in enumerate(parts):
            if not part:
                continue
            if i and ("-" not in part) and prefix:
                part = prefix + part
            if re.fullmatch(r"[a-z0-9-]+", part):
                out.append(part)
    return out
def parse_doc(root: Path) -> dict[str, dict]:
    """解析 CLI.md §3 的 op 表 → {op: {request, result, exit}}（文档面，可能不全）。"""
    txt = _rel(root, CLI_DOC).read_text(encoding="utf-8")
    m = re.search(r"^## 3\. Op 表.*?$(.*?)(?=^## )", txt, re.S | re.M)
    if not m:
        return {}
    found: dict[str, dict] = {}
    for line in m.group(1).splitlines():
        if not line.startswith("|"):
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) < 2 or "`" not in cells[0]:
            continue
        names = _expand_cell(cells[0])
        if not names:
            continue
        for name in names:
            found.setdefault(name, {"request": cells[1] if len(cells) > 1 else "",
                                    "result": cells[2] if len(cells) > 2 else "",
                                    "exit": cells[3] if len(cells) > 3 else ""})
    return found
def parse_fields(request_cell: str) -> list[str]:
    """从请求字段说明里取字段名（`name` / `name?` / `a?/b?` / `items[]`）。

    同一反引号里用 `/`、`,`、`+` 并列字段（如 `trust,root,fingerprint?`）时逐个取；
    `[]` 只是数组标记，登记字段名本身（`outline`）。嵌套对象字面量（含 `{}`）跳过，
    其中的键属于另一个对象，不冒充顶层请求字段。
    """
    names: list[str] = []
    for span in re.findall(r"`([^`]+)`", request_cell):
        if "{" in span.split(":", 1)[0] or "}" in span.split(":", 1)[0]:
            continue
        head = span.split(":", 1)[0]
        for part in re.split(r"[/,+]", head):
            part = part.strip().rstrip("?").strip()
            if part.endswith("[]"):
                part = part[:-2]
            if re.fullmatch(r"[a-z_][a-z0-9_]*", part) and part not in names:
                names.append(part)
    return names
def classify(name: str, read_ops: frozenset, write_ops: frozenset) -> str:
    if name in read_ops:
        return "none"
    if name in write_ops:
        return "fs_write"
    return "unknown"
def _request_fields(name: str, d: dict | None, doc: dict,
                    reg_entries: dict[str, dict]) -> list[str]:
    """请求字段：文档解析 → 同 X 继承 → registry input_schema 投影（V6-04 能力契约源优先）。"""
    fields = parse_fields(d["request"]) if d else []
    if d and not fields and name in REQUEST_ALIASES:
        target, omit = REQUEST_ALIASES[name]
        td = doc.get(target) or {}
        fields = [f for f in parse_fields(td.get("request", "")) if f not in omit]
    # V6-04：registry 是能力契约源。CLI.md 未登记的 op 已由 core-handler 静态补录时，
    # nf-tools 的 request_fields 投影它（不再假装未文档 = 无字段）。
    re_ = reg_entries.get(name)
    if isinstance(re_, dict):
        props = (re_.get("input_schema") or {}).get("properties")
        if isinstance(props, dict) and props:
            fields = list(props.keys())
    return fields


def build_payload(root: Path, read_ops: frozenset, write_ops: frozenset, py_ops: dict) -> dict:
    ops = parse_dispatch(root)
    doc = parse_doc(root)
    reg = root / "app" / "capability-registry.json"
    reg_entries: dict[str, dict] = {}
    if reg.is_file():
        try:
            reg_doc = json.loads(reg.read_text(encoding="utf-8"))
            reg_entries = {e.get("name"): e for e in reg_doc.get("entries", [])
                           if isinstance(e, dict)}
        except Exception:
            reg_entries = {}
    all_ops = read_ops | write_ops
    names = sorted(set(ops) | set(py_ops))
    extra = sorted(all_ops - set(names))
    rows = []
    for name in names:
        d = doc.get(name)
        fields = _request_fields(name, d, doc, reg_entries)
        rows.append({
            "name": name,
            "documented": bool(d),
            "request_fields": fields,
            "request": d["request"] if d else "",
            "result": d["result"] if d else "",
            "exit": d["exit"] if d else "",
            "side_effect": py_ops.get(name) or classify(name, read_ops, write_ops),
            "ends": list(ENDS),
        })
    payload = {
        "schema": SCHEMA,
        "abi": {"name": ABI},
        "source": {"dispatch": DISPATCH, "doc": CLI_DOC + " §3"},
        "count": len(rows),
        "documented_count": sum(1 for r in rows if r["documented"]),
        "undocumented": [r["name"] for r in rows if not r["documented"]],
        "side_effects": {k: sum(1 for r in rows if r["side_effect"] == k)
                         for k in SIDE_EFFECTS},
        "ops": rows,
    }
    # V6-04：nf-tools 是 registry 的 op 台账视图——顶部带同一 registry 身份（可在 --check 里对照）。
    if reg.is_file():
        try:
            r = json.loads(reg.read_text(encoding="utf-8"))
            payload["registry_digest"] = r.get("registry_digest")
            payload["registry_version"] = r.get("version")
        except Exception:
            pass
    if extra:
        payload["stale_annotations"] = extra
    payload["digest"] = hashlib.sha256(
        json.dumps(payload["ops"], ensure_ascii=False, sort_keys=True).encode("utf-8")
    ).hexdigest()
    return payload


def render(payload: dict) -> str:
    return json.dumps(payload, ensure_ascii=False, indent=2) + "\n"

SIDE_EFFECTS = ("none", "fs_write", "unknown")
GUIDE = "修复指引："
#: CLI.md 里以「同 X」继承字段说明的行（只继承登记字段，不猜）。值为 (目标, 排除字段)。
REQUEST_ALIASES = {
    "assemble-explain-check": ("assemble-explain", frozenset({"fragment_id"})),
}

#: Phase1 波次2 自动只读 op 的副作用登记（从 nf_tools.py 迁出，控制模块行数棘轮）。
STAGE2_PY_OPS = {
    "action-chain-show": "none",
    "action-chain-verify": "none",
    "ai-retry-show": "none",
    "ai-retry-verify": "none",
    "assembly-report-show": "none",
    "card-writeback-show": "none",
    "change-set-search": "none",
    "change-set-show": "none",
    "collab-edit-show": "none",
    "compare-version-show": "none",
    "content-branch-doc-show": "none",
    "content-branch-merge-preview": "none",
    "content-branch-show": "none",
    "context-budget-show": "none",
    "context-budget-verify": "none",
    "cost-limit-bill": "none",
    "delivery-spec-check": "none",
    "delivery-spec-show": "none",
    "evidence-snapshot-compare": "none",
    "evidence-snapshot-show": "none",
    "fact-conflict-history": "none",
    "fact-conflict-show": "none",
    "human-log-show": "none",
    "live-lint-check": "none",
    "live-lint-explain": "none",
    "memory-search": "none",
    "memory-show": "none",
    "multiform-links": "none",
    "multiform-trace": "none",
    "param-snippet-references": "none",
    "param-snippet-show": "none",
    "param-snippet-verify": "none",
    "permission-show": "none",
    "preservation-archive-show": "none",
    "provider-trial-compare": "none",
    "provider-trial-show": "none",
    "provider-trial-verify": "none",
    "saved-view-show": "none",
    "session-snapshot-show": "none",
    "shared-block-refs": "none",
    "shared-block-show": "none",
    "side-by-side-show": "none",
    "side-by-side-view": "none",
    "source-coloring-show": "none",
    "source-coloring-view": "none",
    "undo-tree-branches": "none",
    "undo-tree-show": "none",
    "undo-tree-tree": "none",
    "verify-only-show": "none",
    "verify-only-verify": "none",
    "workspace-layout-show": "none",
}

#: 波次4 新增只读 op 的副作用登记（从 nf_tools.py 迁出，控制模块行数棘轮）。
STAGE4_PY_OPS = {
    "build-receipt-render": "none",
    "build-receipt-show": "none",
    "clarification-box-show": "none",
    "clarification-box-verify": "none",
    "outline-show": "none",
    "preservation-archive-open": "none",
    "release-note-show": "none",
    "repro-failure-show": "none",
    "repro-failure-verify": "none",
    "shared-block-notification": "none",
    "task-thread-context": "none",
    "task-thread-show": "none",
}

#: 波次5 新增真实写 op 的副作用登记（从 nf_tools.py 迁出，控制模块行数棘轮）。
STAGE5_WRITE_OPS = {
    "saved-view-unpin": "fs_write",
    "verify-only-manifest-generate": "fs_write",
}

#: 波次7 新增真实写 op 的副作用登记（从 nf_tools.py 迁出，控制模块行数棘轮）。
STAGE7_WRITE_OPS = {
    "action-chain-resume": "fs_write",
    "action-chain-step": "fs_write",
    "ai-task-board-derive": "fs_write",
    "assembly-report-attach": "fs_write",
    "assembly-report-generate": "fs_write",
    "assembly-report-omit": "fs_write",
    "build-receipt-generate": "fs_write",
    "content-branch-create": "fs_write",
    "memory-refresh": "fs_write",
    "release-note-draft": "fs_write",
    "undo-tree-undo": "fs_write",
    "workspace-layout-switch": "fs_write",
}

#: 波次8 新增真实写 op 的副作用登记（从 nf_tools.py 迁出，控制模块行数棘轮）。
STAGE8_WRITE_OPS = {
    "ai-retry-start": "fs_write",
    "context-budget-plan": "fs_write",
}

#: 波次9 新增 5 读/3 写 op 的副作用登记（从 nf_tools.py 迁出，控制模块行数棘轮）。
STAGE9_PY_OPS = {
    "term-change-preview": "none",
    "outline-move-preview": "none",
    "i18n-status": "none",
    "i18n-lookup": "none",
    "compare-version-diff": "none",
    "i18n-build": "fs_write",
    "i18n-retranslate": "fs_write",
    "compare-version-save": "fs_write",
}

#: 波次10 新增真实写 op 的副作用登记（从 nf_tools.py 迁出，控制模块行数棘轮）。
STAGE10_PY_OPS = {"clarification-box-ask": "fs_write"}
