"""V7-16 改做法前影响预演 CLI：nf recipe-change-impact preview|show|list|apply|rerun-plan|verify（纯 Python）。"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

from .. import recipe_change_impact as rci
from ..canonical import JsonParseError, loads_strict
from ..errors import AppError
from ..io_utils import write_json_atomic
from .common import Outcome


def _root(args) -> Path:
    explicit = getattr(args, "root", None)
    if explicit:
        return Path(explicit).expanduser().resolve()
    env = (os.environ.get("NFSTUDIO_HOME") or "").strip()
    if env:
        return Path(env).expanduser().resolve()
    local = (os.environ.get("LOCALAPPDATA") or "").strip()
    if local:
        return (Path(local) / "NFStudio").resolve()
    xdg = (os.environ.get("XDG_DATA_HOME") or "").strip()
    if xdg:
        return (Path(xdg) / "nfstudio").resolve()
    return (Path.home() / ".local" / "share" / "nfstudio").resolve()


def _parse_json_arg(raw, flag: str):
    """内联 JSON、@file 或存在的文件路径 → (obj, 'inline'|'file')。非法 → NF-RCI-002。"""
    text = str(raw)
    stripped = text.strip()
    if not stripped:
        raise AppError("NF-RCI-002", message=f"{flag} 为空；未写任何文件", fix=f"给 {flag} 合法 JSON、@file.json 或文件路径", path="$")
    if stripped.startswith("@"):
        p = Path(text[1:])
        if not p.is_file():
            raise AppError("NF-RCI-005", message=f"{flag} 的 @文件不存在: {p}；未写任何文件", fix=f"检查 {flag} 的路径", path=str(p))
        data = p.read_bytes()
        source = "file"
    elif stripped[0] in "{[":
        data = stripped.encode("utf-8")
        source = "inline"
    else:
        p = Path(text)
        try:
            is_file = len(text) <= 400 and p.is_file()
        except OSError:
            is_file = False
        if not is_file:
            raise AppError("NF-RCI-005", message=f"{flag} 既不是合法 JSON 文本也不是存在的文件: {text}；未写任何文件", fix=f"传 JSON 文本、@file.json 或文件路径给 {flag}", path="$")
        data = p.read_bytes()
        source = "file"
    try:
        obj = loads_strict(data)
    except (OSError, JsonParseError) as exc:
        raise AppError("NF-RCI-002", message=f"{flag} 不是合法严格 JSON（禁浮点/重复键）: {exc}；未写任何文件", fix="只含整数/字符串/布尔/null 的 JSON", path="$") from exc
    return obj, source


def _load_ref_doc(args, root: Path) -> dict:
    ref = getattr(args, "target", None)
    file_arg = getattr(args, "file", None)
    if ref is not None and file_arg is not None:
        raise AppError("NF-RCI-002", message="位置参数 ref 与 --file 不能同时给", fix="二选一：rci_<16hex> 记录 id 或预览/记录 JSON 文件路径（- 表示 stdin）", path="$")
    if ref is None and file_arg is None:
        raise AppError("NF-RCI-002", message="缺 ref 或 --file", fix="给 rci_<16hex> 记录 id、预览/记录 JSON 文件路径，或用 - 从 stdin 读", path="$")
    if file_arg is not None:
        return _read_json_file(Path(file_arg), "--file")
    ref = str(ref)
    if ref == "-":
        return _loads_stdin()
    looks_path = ref.endswith(".json") or "/" in ref or "\\" in ref
    if looks_path:
        return _read_json_file(Path(ref), "ref")
    if not rci.ID_RE.fullmatch(ref):
        raise AppError("NF-RCI-005", message=f"ref 既不是 rci_<16hex> 记录 id 也不是 JSON 文件路径: {ref!r}", fix="nf recipe-change-impact list 查看记录 id；或直接把 preview/record JSON 文件路径作为 ref", path="$")
    p = root / rci.IMPACTS_DIR / f"{ref}.json"
    if not p.is_file():
        raise AppError("NF-RCI-005", message=f"记录不存在: {rci.IMPACTS_DIR}/{ref}.json（root={root}）", fix="nf recipe-change-impact list 查看已落改记录；预览文件请直接给 --file/路径，先 apply 才有 rci_ 记录", path=str(p))
    return _read_json_file(p, "记录")


def _read_json_file(p: Path, what: str) -> dict:
    if not p.is_file():
        raise AppError("NF-RCI-005", message=f"{what} 文件不存在: {p}", fix="检查 --root 与文件路径；预览/记录请给存在路径", path=str(p))
    try:
        data = p.read_bytes()
    except OSError as exc:
        raise AppError("NF-RCI-005", message=f"{what} 文件不可读: {p}: {exc}", fix="检查文件权限/路径", path=str(p)) from exc
    try:
        return loads_strict(data)
    except JsonParseError as exc:
        raise AppError("NF-RCI-003", message=f"{what} 文件不是合法严格 JSON/被改坏: {p}: {exc}", fix="不要手改预演/记录文件；用 nf recipe-change-impact preview 重新生成，从可信备份恢复记录", path=str(p)) from exc


def _loads_stdin() -> dict:
    try:
        data = sys.stdin.read()
    except OSError as exc:
        raise AppError("NF-RCI-005", message=f"读 stdin 失败: {exc}", fix="用文件或管道传 JSON") from exc
    try:
        return loads_strict(data.encode("utf-8"))
    except JsonParseError as exc:
        raise AppError("NF-RCI-003", message=f"stdin 不是合法严格 JSON/被改坏: {exc}", fix="传 preview/record JSON", path="-") from exc


def _preview_human(res: dict, out_path: str | None = None) -> str:
    lines = [
        "preview_only 影响预演 %s · recipe %s: %s → %s · impact_digest=%s" % (
            res["id"], res["recipe"]["id"], res["recipe"]["from_version"], res["recipe"]["to_version"], res["impact_digest"]),
        "proposal=%s（%s）proposal_digest=%s · changed_paths=%d: %s" % (
            res["proposal"]["kind"], res["proposal"]["source"], res["proposal_digest"], len(res["changed_paths"]),
            ", ".join(res["changed_paths"]) or "-"),
        "affected: orders=%d dependents=%d artifacts=%d samples=%d unresolved=%d sample_diffs=%d（只读零写，未改 recipes/orders/产物）" % (
            len(res["affected_orders"]), len(res["affected_dependents"]), len(res["affected_artifacts"]),
            len(res["affected_samples"]), len(res["unresolved"]), len(res["sample_diffs"])),
    ]
    for o in res["affected_orders"]:
        extra = ""
        if o["ref"].get("via_kind"):
            extra = " · via %s %s" % (o["ref"]["via_kind"], o["ref"].get("via_id"))
        lines.append("  订单 %s · %s · digest=%s · %s%s" % (o["order_id"], o["path"], o["digest"][:12], o["reason"], extra))
    for d in res["affected_dependents"]:
        lines.append("  定义[%s] %s · %s · linked_orders=%d · %s" % (
            d["kind"], d["id"], d["path"], len(d["linked_orders"]), d["reason"]))
    for a in res["affected_artifacts"]:
        lines.append("  产物[%s] %s · %s · %s · digest=%s · %s" % (a["kind"], a["id"], a["path"], a["order_id"], a["digest"][:12], a["reason"]))
    for s in res["affected_samples"]:
        lines.append("  样例 %s / %s · %s · digest=%s · %s" % (s["suite_id"], s["example"], s["path"], s["digest"][:12], s["reason"]))
    for u in res["unresolved"]:
        lines.append("  unresolved[%s] %s · %s · %s" % (u["kind"], u["ref"], u["path"], u["reason"]))
    for sd in res["sample_diffs"][:6]:
        lines.append("  样张差异[%s] %s · diff=%d 项 · preview_only=%s · requires_rerun=%s · diff_digest=%s" % (
            sd["kind"], sd["path"], len(sd["diff"]), sd["preview_only"], sd["requires_rerun"], sd["diff_digest"][:12]))
    if len(res["sample_diffs"]) > 6:
        lines.append("  … 另有 %d 条样张差异（完整见 --json result.sample_diffs）" % (len(res["sample_diffs"]) - 6))
    if out_path:
        lines.append("已按 --out 写出预演 JSON: %s（仅该文件；store 未改）" % out_path)
    lines.append("下一步：审阅后 nf recipe-change-impact apply <preview.json> --confirm --reason <原因> --by <人>（当前 store 与 preview 不符/未确认 → 零写）")
    return "\n".join(lines)


def cmd_preview(args) -> Outcome:
    root = _root(args)
    proposal_raw = getattr(args, "proposal", None)
    patch_raw = getattr(args, "patch", None)
    if (proposal_raw is None) == (patch_raw is None):
        raise AppError("NF-RCI-002", message="必须且只能给 --proposal（完整新 recipe）或 --patch（字段 patch）之一", fix="给 --proposal new-recipe.json 或 --patch patch.json；未写任何文件", path="$.proposal")
    recipe = getattr(args, "recipe", None) or getattr(args, "recipe_pos", None)
    if getattr(args, "recipe", None) and getattr(args, "recipe_pos", None) and args.recipe != args.recipe_pos:
        raise AppError("NF-RCI-002", message="位置参数 RECIPE_ID 与 --recipe 不一致", fix="只给一个 recipe id（--recipe 或位置参数）", path="$.recipe.id")
    if not recipe:
        raise AppError("NF-RCI-002", message="缺 --recipe <RECIPE_ID>（或位置参数 RECIPE_ID）", fix="给现有 recipe id，如 --recipe rcp-demo", path="$.recipe.id")
    if proposal_raw is not None:
        obj, source = _parse_json_arg(proposal_raw, "--proposal")
        res = rci.preview_impact(root, recipe, from_version=getattr(args, "from_version", None), proposal=obj, source=source)
    else:
        obj, source = _parse_json_arg(patch_raw, "--patch")
        res = rci.preview_impact(root, recipe, from_version=getattr(args, "from_version", None), patch=obj,
                                 to_version=getattr(args, "to_version", None), source=source)
    out_path = getattr(args, "out", None)
    if out_path:
        p = Path(out_path).expanduser()
        try:
            write_json_atomic(p, res, canonical=True)
        except AppError:
            raise
        except OSError as exc:
            raise AppError("NF-RCI-005", message=f"--out 写入失败: {p}: {exc}", fix="检查 --out 路径/权限；store 未被修改", path=str(p)) from exc
    return Outcome(result=res, human=_preview_human(res, out_path))


def cmd_show(args) -> Outcome:
    root = _root(args)
    doc = _load_ref_doc(args, root)
    res = rci.show_document(root, doc)
    impact = res["impact"]
    lines = [
        "show %s · kind=%s · id=%s · impact_digest=%s · show_digest=%s" % (args.target or args.file, res["kind"], res["id"], impact["impact_digest"], res["show_digest"]),
        "recipe %s: %s → %s · preview_only=%s · 只读零写（已复算完整性；未执行新做法）" % (
            impact["recipe"]["id"], impact["recipe"]["from_version"], impact["recipe"]["to_version"], impact["preview_only"]),
        "affected: orders=%d dependents=%d artifacts=%d samples=%d unresolved=%d sample_diffs=%d" % (
            len(impact["affected_orders"]), len(impact["affected_dependents"]), len(impact["affected_artifacts"]),
            len(impact["affected_samples"]), len(impact["unresolved"]), len(impact["sample_diffs"])),
    ]
    if res["kind"] == "applied-record":
        rec = res["record"]
        lines.append("applied: by=%s at=%s reason=%s · receipt_digest=%s · old_preserved=%s · to=%s" % (
            rec["decision"]["by"], rec["decision"]["at"], rec["decision"]["reason"], rec["receipt_digest"], rec["old_preserved"], rec["recipe"]["to_path"]))
    return Outcome(result=res, human="\n".join(lines))


def cmd_list(args) -> Outcome:
    root = _root(args)
    res = rci.list_impacts(root)
    lines = ["已落改影响记录列表：count=%d invalid=%d root=%s list_digest=%s" % (res["count"], res["invalid_count"], res["root"], res["list_digest"])]
    for row in res["records"]:
        lines.append("  %s · %s %s→%s · orders=%d artifacts=%d samples=%d · by=%s at=%s · receipt=%s" % (
            row["impact_id"], row["recipe_id"], row["from_version"], row["to_version"], row["affected_orders"],
            row["affected_artifacts"], row["affected_samples"], row["by"], row["at"], row["receipt_digest"][:12]))
    for bad in res["invalid"]:
        lines.append("  INVALID %s · %s · %s" % (bad["path"], bad["code"], bad["reason"]))
    lines.append("只读零写：未建目录未改任何记录；坏文件列 invalid 不静默跳过")
    return Outcome(result=res, human="\n".join(lines))


def _apply_human(res: dict) -> str:
    if res["status"] == "applied":
        head = "apply → applied · written=true · 新 recipe 版本已写（旧原文保留）"
    else:
        head = "apply → already（幂等：未重写 recipe/记录）· written=%s" % str(res["written"]).lower()
    lines = [
        head,
        "impact_id=%s · impact_digest=%s · receipt_digest=%s" % (res["impact_id"], res["impact_digest"], res["receipt_digest"]),
        "recipe %s: %s → %s · from_path=%s · to_path=%s · old_preserved=true" % (
            res["recipe"]["id"], res["recipe"]["from_version"], res["recipe"]["to_version"], res["recipe"]["from_path"], res["recipe"]["to_path"]),
        "written_paths: %s" % (", ".join(res["written_paths"]) or "(none)"),
        "下一步：nf recipe-change-impact verify %s / rerun-plan %s（仅列受影响 orders/samples）" % (res["impact_id"], res["impact_id"]),
    ]
    return "\n".join(lines)


def cmd_apply(args) -> Outcome:
    root = _root(args)
    doc = _load_ref_doc(args, root)
    res = rci.apply_impact(root, doc, confirm=bool(getattr(args, "confirm", False)), reason=getattr(args, "reason", None),
                           by=getattr(args, "by", None), at=getattr(args, "at", None))
    return Outcome(result=res, human=_apply_human(res))


def cmd_rerun_plan(args) -> Outcome:
    root = _root(args)
    doc = _load_ref_doc(args, root)
    res = rci.rerun_plan(root, doc)
    orders = res["to_rerun"]["orders"]
    samples = res["to_rerun"]["samples"]
    lines = [
        "rerun-plan（只读，不执行）· impact=%s · only_affected=%s · rerun_digest=%s" % (res["impact_id"], res["only_affected"], res["rerun_digest"]),
        "to_rerun: orders=%d samples=%d · 非受影响 orders=%d/%d、samples=%d/%d 未列 · affected_artifacts=%d 随订单重跑" % (
            len(orders), len(samples), res["excluded"]["orders_not_listed"], res["excluded"]["orders_total"],
            res["excluded"]["samples_not_listed"], res["excluded"]["samples_total"], res["excluded"]["artifacts_total"]),
    ]
    for o in orders:
        lines.append("  重跑订单 %s · %s · artifacts=%d · 命令: %s（需另给 --plan）" % (
            o["order_id"], o["path"], len(o["affected_artifact_ids"]), o["command"]))
    for s in samples:
        lines.append("  重跑样例 %s / %s · %s · 命令: %s" % (s["suite_id"], s["example"], s["path"], s["command"]))
    lines.append("pending: written=false（未写 V7-05 watch-pending，未执行任何重跑）")
    return Outcome(result=res, human="\n".join(lines))


def cmd_verify(args) -> Outcome:
    root = _root(args)
    doc = _load_ref_doc(args, root)
    res = rci.verify_document(root, doc)
    lines = [
        "verify %s · verified=%s · current=%s · stale=%s · kind=%s" % (res["impact_id"], res["verified"], res["current"], res["stale"], res["kind"]),
        "impact_digest=%s · verify_digest=%s" % (res["impact_digest"], res["verify_digest"]),
        "checks: " + ", ".join("%s=%s" % (k, v) for k, v in res["checks"].items()),
    ]
    for issue in res["issues"]:
        lines.append("  issue %s · %s · %s" % (issue["code"], issue["path"], issue["reason"]))
    if res["stale"]:
        lines.append("stale=true：完整性可验，但当前 store 已与记录不符；不要拿旧预演/记录冒充当前（apply/rerun-plan 会拒绝）")
    else:
        lines.append("current=true：记录完整且与当前 store 重算结果一致")
    return Outcome(result=res, human="\n".join(lines))
