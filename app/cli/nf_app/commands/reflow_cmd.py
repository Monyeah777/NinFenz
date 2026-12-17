"""V6-11 产出→做法回槽向导 CLI（recipe reflow start/show/decide/check/apply/select）。

薄控制面：读数据根里的 order/run/provenance/artifact/块文档 → 调同一组 core op（reflow-*）；
草案和 source 快照保存在 <root>/reflows、<root>/documents；apply 由 core 写新 recipe/spec/
template/graph/asset/recipe-examples/reflows/applied，经 --confirm 闸门且不覆盖旧对象。
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from typing import Any

from .. import core
from ..canonical import digest as canonical_digest
from ..errors import AppError, envelope_from_core
from ..io_utils import read_json, write_json_atomic
from .common import Outcome


def _root(args) -> Path:
    explicit = getattr(args, "root", None)
    if explicit:
        return Path(explicit).expanduser().resolve()
    env = os.environ.get("NFSTUDIO_HOME")
    if env and env.strip():
        return Path(env).expanduser().resolve()
    local = os.environ.get("LOCALAPPDATA")
    if local and local.strip():
        return (Path(local) / "NFStudio").resolve()
    xdg = os.environ.get("XDG_DATA_HOME")
    if xdg and xdg.strip():
        return (Path(xdg) / "nfstudio").resolve()
    return (Path.home() / ".local" / "share" / "nfstudio").resolve()


def _safe_rel(rel: Any) -> bool:
    if not isinstance(rel, str) or not rel:
        return False
    if rel.startswith("/") or rel.startswith("\\") or "\\" in rel or ":" in rel:
        return False
    segs = rel.split("/")
    return all(s not in ("", ".", "..") for s in segs)


def _load_order(root: Path, order_id: str) -> dict:
    if not isinstance(order_id, str) or not order_id or any(c not in "abcdefghijklmnopqrstuvwxyz0123456789_-" for c in order_id):
        raise AppError("NF-RFL-011", message=f"非法或缺失的 order id：{order_id!r}", fix="给 po_... 形式的订单 id")
    p = root / "orders" / f"{order_id}.json"
    if not p.is_file():
        raise AppError("NF-RFL-011", message=f"生产单不存在：{order_id}（{p}）", fix="检查 --root 数据根与 order id",
                       result={"root": str(root), "order_id": order_id})
    doc = read_json(p)
    if not isinstance(doc, dict):
        raise AppError("NF-RFL-001", message=f"订单文件不是 JSON object：{p}", path=str(p))
    return doc


def _resolve_run(order: dict, run_arg: str) -> dict:
    runs = [r for r in (order.get("runs") or []) if isinstance(r, dict)]
    if not runs:
        raise AppError(
            "NF-RFL-001",
            message="订单没有任何 completed run：没有可回槽的已交付源",
            fix="先 order release + order run --spec ... --inputs ...（带 spec/inputs 才产 result.md + provenance）；无出处样张属 V6-12（未做）",
        )
    if not run_arg or run_arg == "latest":
        return runs[-1]
    for r in runs:
        rid = str(r.get("run_id") or "")
        rd = str(r.get("run_dir") or "")
        if run_arg in (rid, rd, rd.rsplit("/", 1)[-1]):
            return r
    raise AppError("NF-RFL-001", message=f"订单里找不到 run={run_arg!r}（可用：{', '.join(str(r.get('run_id')) for r in runs)}）",
                   fix="用 --run latest 或 order show 看 runs[].run_id/run_dir")


def _read_run_files(root: Path, run_ref: dict, *, strict: bool = True):
    """返回 (run_doc, provenance, artifact_text, run_dir)。strict=False 用于 check/apply 的 stale 取证。"""
    rd_rel = str(run_ref.get("run_dir") or "")
    if not _safe_rel(rd_rel):
        if strict:
            raise AppError("NF-RFL-003", message=f"run_dir 不是安全相对路径：{rd_rel!r}", path="$.run_dir")
        return {}, {}, "", None
    run_dir = root / rd_rel
    rp = run_dir / "run.json"
    if not rp.is_file():
        if strict:
            raise AppError("NF-RFL-001", message=f"run.json 不存在：{rp}", fix="确认 run 目录与 --root 数据根一致")
        return {}, {}, "", run_dir
    try:
        run_doc = read_json(rp)
    except AppError:
        if strict:
            raise
        return {}, {}, "", run_dir
    pp = run_dir / "provenance.json"
    if not pp.is_file():
        if strict:
            raise AppError(
                "NF-RFL-002",
                message="该 run 没有 provenance.json（只有 step artifact 摘要，不能把摘要壳当正文回槽）",
                fix="不要从 digest 编正文：用 order run --spec <spec> --inputs <inputs> 真实产出 result.md + provenance.json；"
                    "或把带块的真实交付物（nf-sdir/IADE 文档）与 provenance 一并提供；无出处样张属 V6-12（未做）",
            )
        return run_doc, {}, "", run_dir
    try:
        prov = read_json(pp)
    except AppError:
        if strict:
            raise
        return run_doc, {}, "", run_dir
    if not isinstance(prov, dict):
        if strict:
            raise AppError("NF-RFL-002", message=f"provenance.json 不是对象：{pp}")
        return run_doc, {}, "", run_dir
    aname = prov.get("artifact")
    if not _safe_rel(aname):
        if strict:
            raise AppError("NF-RFL-003", message=f"provenance.artifact 不是安全相对路径：{aname!r}", path="$.provenance.artifact")
        return run_doc, prov, "", run_dir
    apath = run_dir / aname
    if not apath.is_file():
        if strict:
            raise AppError(
                "NF-RFL-002",
                message=f"交付物 {aname} 不在 run 目录（只有 Sxx/artifact.json step 摘要，不编正文）",
                fix="先带 --spec/--inputs 真实 run 产生产物与 provenance；或提供与 provenance 绑定的块化交付物",
            )
        return run_doc, prov, "", run_dir
    data = apath.read_bytes()
    if not data:
        if strict:
            raise AppError("NF-RFL-002", message=f"交付物 {aname} 为空，没有可回槽内容")
        return run_doc, prov, "", run_dir
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise AppError("NF-RFL-002", message=f"交付物 {aname} 不是 UTF-8 文本，v1 只收可块化文本交付物：{exc}",
                       fix="先转成 UTF-8 markdown/文本并 sdir-import 为块文档；二进制交付物不支持按块回槽")
    return run_doc, prov, text, run_dir


def _save_document(root: Path, doc_id: str, document: dict, blocks: Any = None) -> Path:
    ddir = root / "documents"
    p = ddir / f"{doc_id}.json"
    b = json.dumps(document, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    if p.exists():
        if p.read_bytes() != b:
            raise AppError("NF-RFL-003", message=f"<root>/documents 已有同 id 但内容不同的块文档：{p}（拒绝覆盖）",
                           fix="换一个数据根或删除/修正冲突文档")
    else:
        write_json_atomic(p, document, canonical=True)
    if blocks is not None:
        bp = ddir / f"{doc_id}.blocks.json"
        bb = json.dumps(blocks, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
        if bp.exists():
            if bp.read_bytes() != bb:
                raise AppError("NF-RFL-003", message=f"<root>/documents 已有同 id 但不同的 blocks：{bp}")
        else:
            write_json_atomic(bp, blocks, canonical=True)
    return p


def _pack_ref_from_order(root: Path, order: dict) -> dict | None:
    rref = order.get("recipe")
    if not isinstance(rref, dict):
        return None
    rid, rdig = rref.get("id"), rref.get("digest")
    rdir = root / "recipes"
    if not rid or not isinstance(rdig, str) or not rdir.is_dir():
        return None
    for f in sorted(rdir.glob("*.json")):
        try:
            doc = read_json(f)
        except Exception:  # noqa: BLE001
            continue
        if isinstance(doc, dict) and doc.get("id") == rid and canonical_digest(doc) == rdig:
            refs = doc.get("refs") if isinstance(doc.get("refs"), dict) else {}
            pack = refs.get("pack")
            return pack if isinstance(pack, dict) else None
    return None


def _start_document(root: Path, args, order: dict, artifact_text: str, artifact_name: str):
    sdir_arg = getattr(args, "sdir", None)
    iade_home = getattr(args, "iade_home", None)
    doc_arg = getattr(args, "document", None)
    if sdir_arg and (iade_home or doc_arg):
        raise AppError("NF-E-003", message="--sdir 与 --iade-home/--document 只能给一个", fix="选一种块化源")
    if doc_arg and not iade_home:
        raise AppError("NF-E-003", message="--document 需要同时给 --iade-home", fix="--iade-home <IADE 数据根> --document <文档 id>")
    if sdir_arg:
        sp = Path(sdir_arg)
        if not sp.is_file():
            raise AppError("NF-RFL-011", message=f"--sdir 文件不存在：{sp}", fix="检查路径")
        doc = read_json(sp)
        if not isinstance(doc, dict):
            raise AppError("NF-RFL-002", message="--sdir 顶层必须是 JSON object（nf-sdir/1）")
        if doc.get("schema") != "nf-sdir/1":
            if doc.get("schema") == "nf-iade-document/1":
                raise AppError("NF-E-003", message="iade 文档请用 --iade-home + --document（需 iade-open 的 blocks）")
            raise AppError("NF-RFL-002", message=f"不支持的块文档 schema={doc.get('schema')!r}（只收 nf-sdir/1）",
                           fix="先 sdir-import 成 nf-sdir/1，或用 IADE 文档")
        doc_id = "doc-" + canonical_digest(doc)[:12]
        _save_document(root, doc_id, doc)
        return doc, None
    if doc_arg:
        out = core.call_ok("iade-open", {"home": str(Path(iade_home).expanduser().resolve()), "document_id": doc_arg})
        if not isinstance(out, dict) or not isinstance(out.get("document"), dict) or not isinstance(out.get("blocks"), list):
            raise AppError("NF-RFL-002", message="iade-open 未返回 document+blocks")
        doc_id = str(out["document"].get("id") or "")
        if not doc_id:
            raise AppError("NF-RFL-003", message="iade 文档缺 id")
        _save_document(root, doc_id, out["document"], out["blocks"])
        return out["document"], out["blocks"]
    # 默认：把真实 artifact 正文 sdir-import 成 nf-sdir 块文档（内容来自交付物字节，不从 digest 编）
    created_at = order.get("updated_at") or order.get("created_at") or "1970-01-01T00:00:00Z"
    try:
        sdir = core.call_ok("sdir-import", {"markdown": artifact_text, "created_at": created_at,
                                           "source": {"name": artifact_name, "mime": "text/markdown"}})
    except AppError as exc:
        raise AppError("NF-RFL-002", message=f"无法把交付物正文块化（sdir-import 失败：{exc.code} {exc.message}）",
                       fix="检查交付物格式；或显式 --sdir/IADE 文档提供带块源") from exc
    if not isinstance(sdir, dict) or sdir.get("schema") != "nf-sdir/1":
        raise AppError("NF-RFL-002", message="sdir-import 未返回 nf-sdir/1")
    doc_id = "doc-" + canonical_digest(sdir)[:12]
    _save_document(root, doc_id, sdir)
    return sdir, None


def _load_saved_document(root: Path, draft: dict):
    src = draft.get("source") if isinstance(draft.get("source"), dict) else {}
    doc_id = str(src.get("document_id") or "")
    kind = str(src.get("artifact_kind") or "")
    if not _safe_rel(doc_id) or "/" in doc_id:
        return {}, None
    p = root / "documents" / f"{doc_id}.json"
    if not p.is_file():
        return {}, None
    try:
        doc = read_json(p)
    except Exception:  # noqa: BLE001
        return {}, None
    if not isinstance(doc, dict):
        return {}, None
    blocks = None
    if kind == "iade-doc":
        bp = root / "documents" / f"{doc_id}.blocks.json"
        if bp.is_file():
            try:
                blocks = read_json(bp)
            except Exception:  # noqa: BLE001
                blocks = None
    return doc, blocks


def _context_from_draft(root: Path, draft: dict) -> dict:
    """为 check/apply 重新取当前源（lenient：缺件交给 core 判 stale，不静默当成功）。"""
    src = draft.get("source") if isinstance(draft.get("source"), dict) else {}
    oref = src.get("order_ref") if isinstance(src.get("order_ref"), dict) else {}
    rref = src.get("run_ref") if isinstance(src.get("run_ref"), dict) else {}
    oid = str(oref.get("order_id") or "")
    try:
        order = _load_order(root, oid)
    except AppError:
        order = {}
    run_doc, prov, artifact_text, _rd = _read_run_files(root, rref, strict=False)
    document, iade_blocks = _load_saved_document(root, draft)
    ctx: dict[str, Any] = {"order": order, "run": run_doc, "provenance": prov,
                           "artifact_text": artifact_text, "document": document}
    if iade_blocks is not None:
        ctx["iade_blocks"] = iade_blocks
    return ctx


def _draft_path(root: Path, reflow_id: str) -> Path:
    return root / "reflows" / f"{reflow_id}.json"


def _load_draft(root: Path, reflow_id: str) -> dict:
    return core.call_ok("reflow-show", {"root": str(root), "reflow_id": reflow_id})


def _reflow_human(r: dict) -> str:
    src = r.get("source") or {}
    rep = r.get("replay") or {}
    lines = [
        f"回槽草案 {r.get('id')} · state={r.get('state')} · reflow_digest={r.get('reflow_digest')}",
        f"源 order={src.get('order_ref', {}).get('order_id')}@{src.get('order_ref', {}).get('revision')} · "
        f"run={src.get('run_ref', {}).get('run_id')} · artifact={src.get('artifact_name')} ({src.get('artifact_kind')})",
        f"artifact_digest={src.get('artifact_digest')} · provenance_digest={src.get('provenance_digest')} · document={src.get('document_id')}",
        f"replay: {rep.get('compare_rule')} matched={rep.get('matched')} expected={rep.get('expected_digest')} actual={rep.get('actual_digest')}",
        f"目标 recipe={r.get('target', {}).get('recipe', {}).get('id')} template={r.get('target', {}).get('template', {}).get('id')} spec={r.get('target', {}).get('spec', {}).get('id')}",
        f"源块 {len(src.get('blocks') or [])} 个 · 决定 {len(r.get('decisions') or [])} 个",
    ]
    for b in src.get("blocks") or []:
        anc = b.get("anchor")
        where = f"@{anc.get('start')}..{anc.get('end')}" if isinstance(anc, dict) else "未锚定"
        lines.append(f"  block {b.get('block_id')} [{b.get('block_type')}] {where} · {str(b.get('text'))[:36]!r}")
    for d in r.get("decisions") or []:
        sel = d.get("selector") or {}
        rng = "" if sel.get("kind") == "block" else f" {sel.get('start')}..{sel.get('end')}"
        extra = ""
        if d.get("role") == "slot":
            sp = d.get("slot") or {}
            extra = f" {sp.get('slot_id')}={sp.get('name')} kind={sp.get('kind')} required={sp.get('required')}"
        elif d.get("role") == "asset":
            ap = d.get("asset") or {}
            extra = f" {ap.get('id')} kind={ap.get('kind')} license={ap.get('license')!r}"
        elif d.get("role") == "rule":
            rp = d.get("rule") or {}
            extra = f" {rp.get('landing')} applies_to={rp.get('applies_to')}"
        elif d.get("role") == "omit":
            extra = f" reason={d.get('reason')!r}"
        lines.append(f"  decision {d.get('id')} {d.get('role')} block={sel.get('block_id')}{rng}{extra}")
    return "\n".join(lines)


def _report_human(rep: dict) -> str:
    cov = rep.get("coverage") or {}
    der = rep.get("derived") or {}
    rp = rep.get("replay") or {}
    lines = [
        f"校验 {rep.get('reflow_id')} · verdict={rep.get('verdict')} ok={rep.get('ok')} state={rep.get('state')}",
        f"reflow_digest={rep.get('reflow_digest')}",
        f"覆盖 {cov.get('covered')}/{cov.get('total_blocks')} · missing={cov.get('missing')} overlap={cov.get('overlap')}",
        f"回放 {rp.get('compare_rule')} matched={rp.get('matched')} expected={rp.get('expected_digest')} actual={rp.get('actual_digest')}",
        f"槽 {der.get('slot_count')} · fixed {der.get('fixed_count')} · asset {der.get('asset_count')} · rule {der.get('rule_count')} · omit {der.get('omit_count')}",
    ]
    for i in rep.get("issues") or []:
        lines.append(f"  issue {i.get('code')} · {i.get('path')} · {i.get('message')} · fix: {i.get('fix')}")
    return "\n".join(lines)


def cmd_reflow_start(args) -> Outcome:
    root = _root(args)
    order = _load_order(root, args.order_id)
    run_ref = _resolve_run(order, getattr(args, "run", None) or "latest")
    run_doc, prov, artifact_text, _run_dir = _read_run_files(root, run_ref, strict=True)
    artifact_name = str(prov.get("artifact") or "result.md")
    document, iade_blocks = _start_document(root, args, order, artifact_text, artifact_name)
    req: dict[str, Any] = {
        "order": order, "run": run_doc, "provenance": prov, "artifact_text": artifact_text,
        "document": document, "compare_rule": getattr(args, "compare_rule", None) or "exact_bytes",
    }
    if iade_blocks is not None:
        req["iade_blocks"] = iade_blocks
    pack_ref = _pack_ref_from_order(root, order)
    if pack_ref is not None:
        req["pack_ref"] = pack_ref
    reflow = core.call_ok("reflow-start", req)
    path = _draft_path(root, str(reflow["id"]))
    created = False
    if path.exists():
        try:
            existing = read_json(path)
        except AppError:
            existing = None
        if isinstance(existing, dict) and existing.get("id") == reflow["id"]:
            reflow = existing  # 重开草案，不覆盖已有决定
        else:
            write_json_atomic(path, reflow, canonical=True)
            created = True
    else:
        write_json_atomic(path, reflow, canonical=True)
        created = True
    human = _reflow_human(reflow) + f"\n草案: {path}" + ("" if created else "（已存在同源草案，未覆盖已有决定；用 decide/show 继续）")
    return Outcome(result=reflow, human=human)


def cmd_reflow_show(args) -> Outcome:
    root = _root(args)
    reflow = _load_draft(root, args.reflow_id)
    human = _reflow_human(reflow) + f"\n草案: {_draft_path(root, str(reflow['id']))}"
    return Outcome(result=reflow, human=human)


def cmd_reflow_select(args) -> Outcome:
    root = _root(args)
    reflow = _load_draft(root, args.reflow_id)
    blocks = (reflow.get("source") or {}).get("blocks") or []
    if getattr(args, "selector", None):
        try:
            selector = json.loads(args.selector)
        except ValueError as exc:
            raise AppError("NF-E-003", message=f"--selector 不是合法 JSON：{exc}", fix="传 selector 对象 JSON") from exc
    else:
        if not args.block:
            raise AppError("NF-E-003", message="需要 --block <block_id>（或 --selector JSON）", fix="先 recipe reflow show 看 source.blocks")
        selector = {"kind": "block", "block_id": args.block}
        if args.start is not None or args.end is not None:
            if args.start is None or args.end is None:
                raise AppError("NF-E-003", message="范围选区需要同时给 --start 与 --end（UTF-16 偏移）")
            selector = {"kind": "range", "block_id": args.block, "start": args.start, "end": args.end}
    res = core.call_ok("reflow-select", {"blocks": blocks, "selector": selector})
    human = (f"选区 {res.get('block_id')} [{res.get('block_type')}] {res.get('start')}..{res.get('end')} (utf-16) · "
             f"text_digest={res.get('text_digest')}\n{res.get('text')}")
    return Outcome(result=res, human=human)


def _decision_from_args(args) -> dict:
    if args.remove_block:
        return {}
    if not args.role:
        raise AppError("NF-E-003", message="需要 --role（未给 --remove-block 时）", fix="--role slot|fixed|asset|rule|omit")
    role = {"variable": "slot", "variable_slot": "slot", "slot_content": "slot",
            "constant": "fixed", "literal": "fixed",
            "reuse": "asset", "reusable_asset": "asset",
            "constraint": "rule", "check": "rule",
            "discard": "omit", "drop": "omit"}.get(args.role, args.role)
    dec: dict[str, Any] = {"role": role}
    if getattr(args, "selector", None):
        try:
            sel = json.loads(args.selector)
        except ValueError as exc:
            raise AppError("NF-E-003", message=f"--selector 不是合法 JSON：{exc}") from exc
        dec["selector"] = sel
    else:
        if not args.block:
            raise AppError("NF-E-003", message="需要 --block <block_id>（或 --selector JSON）", fix="用 recipe reflow show 看 source.blocks")
        if args.start is not None or args.end is not None:
            if args.start is None or args.end is None:
                raise AppError("NF-E-003", message="范围选区需要同时给 --start 与 --end（UTF-16 偏移）")
            dec["selector"] = {"kind": "range", "block_id": args.block, "start": args.start, "end": args.end}
        else:
            dec["block_id"] = args.block
    if role == "slot":
        slot: dict[str, Any] = {}
        if args.slot_id:
            slot["slot_id"] = args.slot_id
        if args.name is not None:
            slot["name"] = args.name
        if args.kind:
            slot["kind"] = args.kind
        if args.required is not None:
            slot["required"] = args.required == "true"
        if args.example is not None:
            slot["example"] = args.example
        if args.constraints:
            try:
                slot["constraints"] = json.loads(args.constraints)
            except ValueError as exc:
                raise AppError("NF-E-003", message=f"--constraints 不是合法 JSON：{exc}") from exc
        if args.budget_max_chars is not None:
            slot["budget"] = {"max_chars": args.budget_max_chars}
        dec["slot"] = slot
    elif role == "fixed":
        dec["fixed"] = {}
    elif role == "asset":
        asset: dict[str, Any] = {
            "kind": args.asset_kind or "text",
            "license": args.license if args.license is not None else "",
            "source_label": args.source_label if args.source_label is not None else "",
        }
        if args.asset_name is not None:
            asset["name"] = args.asset_name
        dec["asset"] = asset
    elif role == "rule":
        rule: dict[str, Any] = {}
        if args.landing is not None:
            rule["landing"] = args.landing
        if args.applies_to is not None:
            rule["applies_to"] = args.applies_to
        if args.severity is not None:
            rule["severity"] = args.severity
        if args.constraint:
            try:
                rule["constraint"] = json.loads(args.constraint)
            except ValueError as exc:
                raise AppError("NF-E-003", message=f"--constraint 不是合法 JSON：{exc}") from exc
        elif args.constraint_op is not None:
            c: dict[str, Any] = {"op": args.constraint_op}
            if args.constraint_value is not None:
                raw = args.constraint_value
                try:
                    c["value"] = json.loads(raw)
                except ValueError:
                    c["value"] = raw
            rule["constraint"] = c
        dec["rule"] = rule
    elif role == "omit":
        dec["reason"] = args.reason if args.reason is not None else ""
    return dec


def cmd_reflow_decide(args) -> Outcome:
    root = _root(args)
    draft = _load_draft(root, args.reflow_id)
    if args.remove_block:
        res = core.call_ok("reflow-decide", {"reflow": draft, "remove_block": args.remove_block})
    else:
        dec = _decision_from_args(args)
        req = {"reflow": draft, "decision": dec, "mode": "append" if args.append else "replace"}
        res = core.call_ok("reflow-decide", req)
    write_json_atomic(_draft_path(root, str(res["id"])), res, canonical=True)
    human = _reflow_human(res)
    return Outcome(result=res, human=human)


def cmd_reflow_check(args) -> Outcome:
    root = _root(args)
    draft = _load_draft(root, args.reflow_id)
    ctx = _context_from_draft(root, draft)
    req = {"reflow": draft, **ctx}
    if getattr(args, "from_library", False):
        tid = ((draft.get("target") or {}).get("template") or {}).get("id") or ""
        tp = root / "templates" / str(tid) / "template.md"
        if not tp.is_file():
            raise AppError("NF-RFL-011", message=f"库里没有已保存模板：{tp}（先 apply，再用 --from-library 复核）",
                           fix="不带 --from-library 用决定重算模板；或先 apply")
        req["template_text"] = tp.read_text(encoding="utf-8")
    env = core.call("reflow-check", req)
    err = envelope_from_core(env)
    if err is not None:
        raise err
    result = env["result"]
    updated = result["reflow"]
    report = result["report"]
    write_json_atomic(_draft_path(root, str(updated["id"])), updated, canonical=True)
    if not report.get("ok"):
        issues = report.get("issues") or []
        first = issues[0] if issues else {"code": "NF-RFL-007", "message": "回槽校验未通过", "fix": "看 report.issues", "path": "$"}
        raise AppError(first.get("code") or "NF-RFL-007", message=first.get("message"), fix=first.get("fix"),
                       path=first.get("path"), result=report)
    return Outcome(result=report, human=_report_human(report))


def cmd_reflow_apply(args) -> Outcome:
    root = _root(args)
    draft = _load_draft(root, args.reflow_id)
    ctx = _context_from_draft(root, draft)
    req: dict[str, Any] = {"root": str(root), "reflow": draft, **ctx, "confirm": bool(args.confirm)}
    if args.expect_digest:
        req["expect_digest"] = args.expect_digest
    res = core.call_ok("reflow-apply", req)
    lines = [
        f"已入库新做法：recipe={res['recipe']['id']} v{res['recipe']['version']} · template={res['template']['id']} · spec={res['spec']['id']}",
        f"reflow_digest={res.get('reflow_digest')} · already_applied={res.get('already_applied')} · recipe_digest={res['recipe'].get('digest')}",
        f"新对象：{res['recipe']['path']} · {res['spec']['path']} · {res['template']['path']} · {res['template']['dir']}/ · assets={len(res.get('assets') or [])} · rules={len(res.get('rules') or [])}",
        f"下一单：nf-app recipe start {res['recipe']['id']} --spec <root>/{res['spec']['path']} --root <root> [--json]",
    ]
    for a in res.get("assets") or []:
        lines.append(f"  asset {a.get('id')} kind={a.get('kind')} digest={a.get('digest')}")
    for r in res.get("rules") or []:
        lines.append(f"  rule {r.get('id')} severity={r.get('severity')} desc={r.get('description')}")
    return Outcome(result=res, human="\n".join(lines))


def cmd_reflow_list(args) -> Outcome:
    root = _root(args)
    rows = []
    rdir = root / "reflows"
    if rdir.is_dir():
        for f in sorted(rdir.glob("*.json")):
            try:
                d = read_json(f)
            except Exception:  # noqa: BLE001
                continue
            if isinstance(d, dict) and str(d.get("schema", "")).startswith("nf-recipe-reflow/1"):
                rows.append({"id": d.get("id"), "state": d.get("state"), "reflow_digest": d.get("reflow_digest"),
                             "path": f.relative_to(root).as_posix()})
    res = {"schema": "nf-reflow-list/1", "root": str(root), "count": len(rows), "reflows": rows}
    human = "\n".join(f"{r['id']} · state={r['state']} · {r['reflow_digest']} · {r['path']}" for r in rows) or "没有回槽草案"
    return Outcome(result=res, human=human)
