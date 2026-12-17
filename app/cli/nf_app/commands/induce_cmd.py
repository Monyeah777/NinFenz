"""V6-12 样例→做法反推向导 CLI（recipe induce start/show/accept/reject/edit/check/apply/list）。

薄控制面：读取 1–N 份样张（Markdown 或 nf-sdir/1 JSON）→ 保存原始字节快照的 digest 与
归一 AST 进 core 的 nf-recipe-induction/1 草案（<root>/inductions/<rind_id>.json）；
候选 accept/edit/reject/check 走同一组 core induction-* op；apply 需 --confirm，
只写新 recipe/spec/template/graph 与 derived_from，不覆盖旧对象（幂等）。
"""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from typing import Any

from .. import core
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


def _draft_path(root: Path, induction_id: str) -> Path:
    return root / "inductions" / f"{induction_id}.json"


def _load_draft(root: Path, induction_id: str) -> dict:
    return core.call_ok("induction-show", {"root": str(root), "induction_id": induction_id})


def _save_draft(root: Path, draft: dict) -> Path:
    p = _draft_path(root, str(draft["id"]))
    write_json_atomic(p, draft, canonical=True)
    return p


def _sha_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sample_from_path(arg: str) -> dict:
    p = Path(arg).expanduser()
    if not p.is_file():
        raise AppError("NF-IND-002", message=f"样例文件不存在或不是文件：{arg}", fix="检查路径；v1 只收 UTF-8 的 .md 或 nf-sdir/1 .json", path=str(p))
    try:
        data = p.read_bytes()
    except OSError as exc:
        raise AppError("NF-IND-002", message=f"样例文件不可读：{arg}（{exc}）", fix="检查权限/路径", path=str(p)) from exc
    if not data.strip():
        raise AppError("NF-IND-002", message=f"样例文件为空：{arg}", fix="空样张不能反推；换非空样张", path=str(p))
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise AppError("NF-IND-002", message=f"样例不是 UTF-8 文本：{arg}（{exc}）", fix="先转成 UTF-8 Markdown 或 sdir-import 成 nf-sdir/1 JSON", path=str(p)) from exc
    suffix = p.suffix.lower()
    fmt = "sdir" if suffix == ".json" else ("markdown" if suffix in (".md", ".markdown", ".txt") else "auto")
    return {"name": p.name, "format": fmt, "text": text, "source_digest": _sha_bytes(data), "path": str(p.resolve())}


def _short(v: Any, limit: int = 90) -> str:
    t = json.dumps(v, ensure_ascii=False, sort_keys=True) if not isinstance(v, str) else v
    t = t.replace("\n", "\\n")
    return t if len(t) <= limit else t[: limit - 1] + "…"


def _human_draft(d: dict) -> str:
    samples = d.get("samples") or []
    cands = d.get("candidates") or []
    st: dict[str, int] = {}
    for c in cands:
        st[str(c.get("status"))] = st.get(str(c.get("status")), 0) + 1
    lines = [
        f"样例反推草案 {d.get('id')} · state={d.get('state')} · induction_digest={d.get('induction_digest')}",
        f"标题: {d.get('title')} · 样例 {len(samples)} 份" + ("（单份样例，不构成共识）" if len(samples) == 1 else "（多样性 shape 一致）"),
    ]
    for sm in samples:
        lines.append(
            f"  {sm.get('sid')} {sm.get('name')} [{sm.get('format')}] source_digest={sm.get('source_digest')} blocks={sm.get('block_count')}"
        )
    lines.append(
        f"候选 {len(cands)}：proposed={st.get('proposed', 0)} accepted={st.get('accepted', 0)} edited={st.get('edited', 0)} rejected={st.get('rejected', 0)}"
    )
    for c in cands:
        ev = ",".join(sorted({str(e.get("sid")) for e in (c.get("evidence") or [])}))
        orig = " (edited)" if c.get("original_proposal") is not None else ""
        lines.append(
            f"  [{c.get('kind')}] {c.get('cid')} {c.get('status')} support={c.get('support')} coverage={c.get('coverage')} evidence={ev}{orig} · {_short(c.get('proposal'), 130)}"
        )
    sc = d.get("shape_check") or {}
    if sc.get("checked"):
        lines.append(
            f"同形检查: same_shape={sc.get('same_shape')} same_text={sc.get('same_text')} generated_shape={sc.get('generated_shape')} expected={sc.get('expected_shape')}"
        )
    lines.append("提示：候选不是事实（样例文字只进 examples/evidence）；accept/edit/reject 后跑 check，通过后 apply --confirm；同形≠同文。")
    return "\n".join(lines)


def _human_report(rep: dict) -> str:
    sc = rep.get("shape_check") or {}
    der = rep.get("derived") or {}
    summ = rep.get("summary") or {}
    lines = [
        f"校验 {rep.get('induction_id')} · verdict={rep.get('verdict')} ok={rep.get('ok')} state={rep.get('state')}",
        f"induction_digest={rep.get('induction_digest')}",
        f"候选 {summ.get('candidates')}：proposed={summ.get('proposed')} accepted={summ.get('accepted')} edited={summ.get('edited')} rejected={summ.get('rejected')} · "
        f"accepted[structure={summ.get('accepted_structure')} slot={summ.get('accepted_slot')} constraint={summ.get('accepted_constraint')} term={summ.get('accepted_term')}] consensus={summ.get('consensus')}",
        f"空输入同形: checked={sc.get('checked')} same_shape={sc.get('same_shape')} same_text={sc.get('same_text')} generated={sc.get('generated_shape')} expected={sc.get('expected_shape')}",
    ]
    if sc.get("skeleton_markdown"):
        lines.append("空/占位输入生成的骨架（同形≠同文，不是最终成品）:")
        lines.extend("  " + ln for ln in str(sc.get("skeleton_markdown")).split("\n"))
    for ic in sc.get("instance_checks") or []:
        lines.append(f"  样例实例回放 {ic.get('sid')}: same_shape={ic.get('same_shape')} shape_digest={ic.get('shape_digest')}")
    if der.get("target"):
        t = der["target"]
        lines.append(f"目标 id：recipe={t.get('recipe_id')} spec={t.get('spec_id')} template={t.get('template_id')} graph={t.get('graph_id')}")
        lines.append(f"digests：spec={der.get('spec_digest')} template={der.get('template_digest')} recipe={der.get('recipe_digest')} graph={der.get('graph_digest')}")
    else:
        lines.append("尚未生成产物（需 ok=true 且 verdict=verified 才有新 spec/template/recipe 目标）")
    for it in rep.get("issues") or []:
        lines.append(f"  issue {it.get('code')} · {it.get('path')} · {it.get('message')} · fix: {it.get('fix')}")
    return "\n".join(lines)


def _collect_current(root: Path, draft: dict) -> list[dict] | None:
    """当前源样张重读：为 stale 检测提供 {sid, source_digest}；缺 path 则不提供（core 跳过 stale 重读）。"""
    samples = draft.get("samples") or []
    if not samples or not all(isinstance(sm.get("path"), str) and sm.get("path") for sm in samples):
        return None
    out: list[dict] = []
    for sm in samples:
        p = Path(str(sm.get("path")))
        try:
            dg = _sha_bytes(p.read_bytes()) if p.is_file() else ""
        except OSError:
            dg = ""
        out.append({"sid": sm.get("sid"), "source_digest": dg})
    return out


def cmd_induce_start(args) -> Outcome:
    root = _root(args)
    paths = list(getattr(args, "samples", None) or [])
    if not paths:
        raise AppError("NF-IND-001", message="start 需要至少一份样张文件（.md 或 nf-sdir/1 .json）", fix="nf recipe induce start a.md [b.md ...] --root <root>")
    samples = [_sample_from_path(x) for x in paths]
    req: dict[str, Any] = {"samples": samples}
    if getattr(args, "title", None):
        req["title"] = args.title
    draft = core.call_ok("induction-start", req)
    rid = str(draft["id"])
    path = _draft_path(root, rid)
    created = False
    if path.exists():
        try:
            existing = read_json(path)
        except AppError:
            existing = None
        if isinstance(existing, dict) and existing.get("id") == rid:
            draft = existing  # 重开草案，不覆盖已有决定
        else:
            write_json_atomic(path, draft, canonical=True)
            created = True
    else:
        write_json_atomic(path, draft, canonical=True)
        created = True
    human = _human_draft(draft) + f"\n草案: {path}" + ("" if created else "（已存在同源草案，未覆盖已有决定；用 show/accept/edit/reject 继续）")
    return Outcome(result=draft, human=human)


def cmd_induce_show(args) -> Outcome:
    root = _root(args)
    draft = _load_draft(root, args.induction_id)
    human = _human_draft(draft) + f"\n草案: {_draft_path(root, str(draft['id']))}"
    return Outcome(result=draft, human=human)


def _decide(root: Path, induction_id: str, cid: str, action: str, proposal: dict | None = None) -> dict:
    draft = _load_draft(root, induction_id)
    req: dict[str, Any] = {"draft": draft, "cid": cid, "action": action}
    if proposal is not None:
        req["proposal"] = proposal
    res = core.call_ok("induction-decide", req)
    _save_draft(root, res)
    return res


def cmd_induce_accept(args) -> Outcome:
    root = _root(args)
    draft = _load_draft(root, args.induction_id)
    for cid in args.cids:
        draft = _decide(root, args.induction_id, cid, "accept")
    human = _human_draft(draft) + "\n已接受；下一步 check（若改过候选应重新 check）。"
    return Outcome(result=draft, human=human)


def cmd_induce_reject(args) -> Outcome:
    root = _root(args)
    draft = _load_draft(root, args.induction_id)
    for cid in args.cids:
        draft = _decide(root, args.induction_id, cid, "reject")
    human = _human_draft(draft) + "\n已丢弃（保留在草案里审计，不进 final）。"
    return Outcome(result=draft, human=human)


def cmd_induce_edit(args) -> Outcome:
    root = _root(args)
    draft = _load_draft(root, args.induction_id)
    cand = next((c for c in (draft.get("candidates") or []) if c.get("cid") == args.cid), None)
    if cand is None:
        raise AppError("NF-IND-005", message=f"候选不存在：{args.cid}", fix="用 recipe induce show 看 cid")
    current = dict(cand.get("proposal") or {})
    if getattr(args, "proposal", None) is not None:
        try:
            newp = json.loads(args.proposal)
        except ValueError as exc:
            raise AppError("NF-IND-005", message=f"--proposal 不是合法 JSON：{exc}", fix="传该 kind 的完整 proposal 对象 JSON") from exc
        if not isinstance(newp, dict):
            raise AppError("NF-IND-005", message="--proposal 必须是 JSON object", fix="传该 kind 的完整 proposal 对象 JSON")
    else:
        newp = dict(current)
        changed = False
        for flag, key in (("name", "name"), ("kind", "kind"), ("slot_id", "slot_id"), ("label", "label"),
                          ("level", "level"), ("item_count", "item_count"), ("rows", "rows"), ("cols", "cols"),
                          ("on", "on"), ("op", "op"), ("why", "why"), ("count", "count")):
            val = getattr(args, flag, None)
            if val is not None:
                newp[key] = val
                changed = True
        if getattr(args, "required", None) is not None:
            newp["required"] = args.required == "true"
            changed = True
        for flag, key in (("examples", "examples"), ("variants", "variants")):
            raw = getattr(args, flag, None)
            if raw is not None:
                try:
                    arr = json.loads(raw)
                except ValueError as exc:
                    raise AppError("NF-IND-005", message=f"--{flag} 不是合法 JSON 数组：{exc}", fix=f'如 --{flag} \'["a","b"]\'') from exc
                if not isinstance(arr, list) or not all(isinstance(x, str) for x in arr):
                    raise AppError("NF-IND-005", message=f"--{flag} 必须是字符串 JSON 数组", fix=f'如 --{flag} \'["a","b"]\'')
                newp[key] = arr
                changed = True
        if getattr(args, "value", None) is not None:
            raw = args.value
            try:
                newp["value"] = json.loads(raw)
            except ValueError:
                newp["value"] = raw
            changed = True
        if not changed:
            raise AppError("NF-IND-005", message="edit 需要 --proposal 或至少一个改值字段（--name/--kind/--required/--examples/--label/--level/--value/...）", fix="只改当前 proposal 的指定字段；候选 kind 不可改")
    draft = _decide(root, args.induction_id, args.cid, "edit", newp)
    cand2 = next((c for c in (draft.get("candidates") or []) if c.get("cid") == args.cid), {})
    diff = cand2.get("diff") or []
    human = _human_draft(draft) + f"\n已编辑 {args.cid}：status={cand2.get('status')} diff={json.dumps(diff, ensure_ascii=False)[:400]}"
    return Outcome(result=draft, human=human)


def cmd_induce_check(args) -> Outcome:
    root = _root(args)
    draft = _load_draft(root, args.induction_id)
    req: dict[str, Any] = {"draft": draft}
    cur = _collect_current(root, draft)
    if cur is not None:
        req["current_samples"] = cur
    if getattr(args, "from_library", False):
        tid = str(((draft.get("draft") or {}).get("target") or {}).get("template_id") or "")
        tp = root / "templates" / tid / "template.md"
        if not tid or not tp.is_file():
            raise AppError("NF-IND-011", message=f"库里没有已保存模板：{tp}（先 apply，再用 --from-library 复核）", fix="不带 --from-library 用当前候选重算；或先 apply")
        req["template_text"] = tp.read_text(encoding="utf-8")
    env = core.call("induction-check", req)
    err = envelope_from_core(env)
    if err is not None:
        raise err
    result = env["result"]
    report = result["report"]
    updated = result["draft"]
    write_json_atomic(_draft_path(root, str(updated["id"])), updated, canonical=True)
    if not report.get("ok"):
        issues = report.get("issues") or []
        first = issues[0] if issues else {"code": "NF-IND-007", "message": "同形校验未通过", "fix": "看 report.issues", "path": "$"}
        raise AppError(first.get("code") or "NF-IND-007", message=first.get("message"), fix=first.get("fix"), path=first.get("path"), result=report)
    return Outcome(result=report, human=_human_report(report))


def cmd_induce_apply(args) -> Outcome:
    root = _root(args)
    draft = _load_draft(root, args.induction_id)
    req: dict[str, Any] = {"root": str(root), "draft": draft, "confirm": bool(getattr(args, "confirm", False))}
    cur = _collect_current(root, draft)
    if cur is not None:
        req["current_samples"] = cur
    if getattr(args, "expect_digest", None):
        req["expect_digest"] = args.expect_digest
    res = core.call_ok("induction-apply", req)
    lines = [
        f"已入库新做法：recipe={res['recipe']['id']} v{res['recipe']['version']} · template={res['template']['id']} · spec={res['spec']['id']} · graph={res['graph']['id']}",
        f"induction_digest={res.get('induction_digest')} · already_applied={res.get('already_applied')} · recipe_digest={res['recipe'].get('digest')}",
        f"新对象：{res['recipe']['path']} · {res['spec']['path']} · {res['template']['path']} · {res['template']['dir']}/ · graph={res['graph']['path']}",
        f"同形：same_shape={((res.get('shape_check') or {}).get('same_shape'))} same_text={((res.get('shape_check') or {}).get('same_text'))}",
        f"下一单：nf recipe start {res['recipe']['id']} --root <root> --spec <root>/{res['spec']['path']} [--at ISO] [--json]",
        f"做法卡：nf recipe card {res['recipe']['id']} --root <root> --json",
    ]
    return Outcome(result=res, human="\n".join(lines))


def cmd_induce_list(args) -> Outcome:
    root = _root(args)
    rows = []
    ddir = root / "inductions"
    if ddir.is_dir():
        for f in sorted(ddir.glob("*.json")):
            try:
                d = read_json(f)
            except Exception:  # noqa: BLE001
                continue
            if isinstance(d, dict) and d.get("schema") == "nf-recipe-induction/1":
                rows.append({"id": d.get("id"), "state": d.get("state"), "induction_digest": d.get("induction_digest"),
                             "path": f.relative_to(root).as_posix()})
    res = {"schema": "nf-induction-list/1", "root": str(root), "count": len(rows), "inductions": rows}
    human = "\n".join(f"{r['id']} · state={r['state']} · {r['induction_digest']} · {r['path']}" for r in rows) or "没有样例反推草案"
    return Outcome(result=res, human=human)
