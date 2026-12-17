"""surface-matrix：V6-57 能力×面一致性矩阵只读查询（show / verify / coverage）。

真源生成器是 scripts/nf_surface_matrix.py；本命令不写盘、不改语义，只读
app/capability-consistency-matrix.json 并重算 verify。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

from ..errors import AppError
from ..paths import repo_root
from .common import Outcome


def _mod():
    scripts = str(repo_root() / "scripts")
    if scripts not in sys.path:
        sys.path.insert(0, scripts)
    import nf_surface_matrix  # noqa: PLC0415
    return nf_surface_matrix


def _load(path_arg, mod):
    path = Path(path_arg) if path_arg else mod.matrix_path(repo_root())
    try:
        return json.loads(path.read_text(encoding="utf-8")), path
    except FileNotFoundError as exc:
        raise AppError("NF-E-005", message="矩阵文件不存在：%s" % path,
                       fix="运行 python scripts/nf_surface_matrix.py --write") from exc
    except (OSError, json.JSONDecodeError) as exc:
        raise AppError("NF-E-005", message="矩阵文件无法解析：%s" % exc,
                       fix="运行 python scripts/nf_surface_matrix.py --write 重新生成") from exc


def _row_human(mod, row: dict) -> str:
    lines = ["%s [%s] side_effect=%s capability=%s deprecated=%s" % (
        row.get("op"), row.get("kind"), row.get("side_effect"), row.get("capability"), row.get("deprecated"))]
    for sid in mod.SURFACE_IDS:
        cell = (row.get("surfaces") or {}).get(sid) or {}
        status = cell.get("status")
        if status == "present":
            ev = cell.get("evidence") or {}
            lines.append("  %-8s present  %s · %s%s" % (sid, ev.get("source"), ev.get("ref"),
                                                        (" · " + ev["mode"]) if ev.get("mode") else ""))
        else:
            reason = cell.get("reason") or {}
            lines.append("  %-8s %-14s %s · %s" % (sid, status, reason.get("code"), reason.get("message")))
    return "\n".join(lines)


def cmd_show(args) -> Outcome:
    mod = _mod()
    doc, _path = _load(args.file, mod)
    if args.op:
        rows = [r for r in doc.get("ops") or [] if isinstance(r, dict) and r.get("op") == args.op]
        if not rows:
            raise AppError("NF-E-003", message="未知 op：%s" % args.op,
                           fix="op 名以 app/capability-registry.json entries[].name 为准；用 nf surface-matrix coverage 看各面覆盖")
        return Outcome(result=rows[0], human=_row_human(mod, rows[0]))
    summary = doc.get("summary") or {}
    lines = [
        "schema: %s" % doc.get("schema"),
        "ops: %s · surfaces: 5 · cells: %s" % (summary.get("ops_total"), summary.get("cells_total")),
        "registry: %s · %s" % (doc.get("registry_version"), doc.get("registry_digest")),
        "matrix digest: %s" % doc.get("digest"),
    ]
    for sid in mod.SURFACE_IDS:
        c = (summary.get("by_surface") or {}).get(sid) or {}
        lines.append("  %-8s present=%-4s missing=%-4s not_applicable=%s" % (
            sid, c.get("present"), c.get("missing"), c.get("not_applicable")))
    lines.append("present 必须带 evidence{source,ref}；missing/not_applicable 必须带 reason{code,message}。")
    lines.append("查单 op：nf surface-matrix show --op <op> --json；缺位原因：nf surface-matrix coverage --json。")
    return Outcome(result=doc, human="\n".join(lines))


def cmd_verify(args) -> Outcome:
    mod = _mod()
    doc, _path = _load(args.file, mod)
    issues = mod.verify_doc(doc, root=repo_root()) if not args.file else mod.verify_file(Path(args.file), root=repo_root())
    result = {
        "schema": "nf-surface-matrix-verify/1",
        "ok": not issues,
        "issues": issues,
        "matrix_digest": doc.get("digest") if isinstance(doc, dict) else None,
        "registry_digest": doc.get("registry_digest") if isinstance(doc, dict) else None,
        "ops_total": len(doc.get("ops") or []) if isinstance(doc, dict) else 0,
    }
    if issues:
        raise AppError("NF-E-005", message="surface matrix verify 失败：" + "；".join(issues[:4]),
                       fix="运行 python scripts/nf_surface_matrix.py --write 从真源重算；不要手改生成物")
    human = "surface-matrix verify OK · ops=%d · matrix digest=%s · registry digest=%s" % (
        result["ops_total"], str(result["matrix_digest"])[:16], str(result["registry_digest"])[:16])
    return Outcome(result=result, human=human)


def cmd_coverage(args) -> Outcome:
    mod = _mod()
    doc, _path = _load(args.file, mod)
    cov = mod.coverage_of(doc)
    lines = ["surface-matrix coverage · ops=%s · matrix=%s" % (cov["ops_total"], str(cov["matrix_digest"])[:16])]
    for sid in mod.SURFACE_IDS:
        c = cov["by_surface"][sid]
        lines.append("  %-8s present=%-4d missing=%-4d not_applicable=%-2d applicable=%-4d coverage=%.1f%%" % (
            sid, c["present"], c["missing"], c["not_applicable"], c["applicable"], c["coverage_pct"]))
    lines.append("reason_codes: " + ", ".join("%s=%d" % (k, v) for k, v in (cov.get("reason_codes") or {}).items()))
    lines.append("注：TUI 的 present 是 nf-tui --capabilities 只读目录可见性（inspect），不是执行；Studio 的 present 是 CoreClient.Call 接线。")
    return Outcome(result=cov, human="\n".join(lines))