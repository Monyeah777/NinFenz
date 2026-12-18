"""V7-25 内容分叉与合并 CLI（nf content-branch doc-create|doc-update|doc-show|create|update|show|merge-preview|merge-apply|merge-show|undo|list|verify）。"""
from __future__ import annotations

import os
from pathlib import Path

from .. import content_branch as cb
from .common import Outcome

_HEX64 = cb.HEX64_RE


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


def cmd_doc_create(args) -> Outcome:
    root = _root(args)
    doc = cb.read_input_json(getattr(args, "file", None), what="--file")
    res = cb.create_doc(root, doc, by=getattr(args, "by", None), at=getattr(args, "at", None))
    d = res["doc"]
    lines = [
        ("已存在（幂等）：" if res["already"] else "已创建 ") + "内容文档 " + d["id"] + " · " + d["title"]
        + " · revision " + str(d["revision"]) + " · blocks=" + str(len(d["blocks"])),
        "path: " + res["path"] + " · doc_digest=" + res["doc_digest"] + " · content_digest=" + res["content_digest"],
        "written=" + str(res["written"]).lower() + " · already=" + str(res["already"]).lower(),
        "next: nf content-branch create " + d["id"] + " --name feature（从真实基线快照创建支线）",
    ]
    return Outcome(result=res, human="\n".join(lines))


def cmd_doc_update(args) -> Outcome:
    root = _root(args)
    patch = cb.read_input_json(getattr(args, "file", None), what="--file")
    res = cb.update_doc(root, getattr(args, "target", None), patch, revision=getattr(args, "revision", None),
                        confirm=bool(getattr(args, "confirm", False)), by=getattr(args, "by", None),
                        at=getattr(args, "at", None), reason=getattr(args, "reason", None))
    d = res["doc"]
    lines = [
        ("无变化（幂等）：" if res["already"] else "已更新 ") + "内容文档 " + d["id"] + " · revision "
        + str(res["revision"]) + "（旧 revision " + str(res["previous_revision"]) + " 保留）",
        "path: " + res["path"] + " · doc_digest=" + res["doc_digest"] + " · content_digest=" + res["content_digest"],
        "changed=" + str(res["changed"]).lower() + " · changes=" + (", ".join(res["changes"]) or "（无）"),
        "written=" + str(res["written"]).lower() + " · already=" + str(res["already"]).lower(),
    ]
    return Outcome(result=res, human="\n".join(lines))


def cmd_doc_show(args) -> Outcome:
    root = _root(args)
    res = cb.show_doc(root, getattr(args, "target", None), revision=getattr(args, "revision", None))
    d = res["doc"]
    lines = [
        "内容文档 " + d["id"] + " · " + d["title"] + " · revision " + str(d["revision"])
        + "（请求 " + str(res["requested_revision"]) + "；当前 " + str(res["current_revision"]) + "）",
        "doc_digest=" + d["doc_digest"] + " · content_digest=" + d["content_digest"],
        "blocks: " + "; ".join(b["id"] + "[" + b["type"] + "]=" + b["text"] for b in d["blocks"]),
        "versions: " + ", ".join("v" + str(v["revision"]) for v in res["versions"]),
        "show_digest=" + res["show_digest"],
    ]
    return Outcome(result=res, human="\n".join(lines))


def cmd_create(args) -> Outcome:
    root = _root(args)
    res = cb.create_branch(root, getattr(args, "doc", None), name=getattr(args, "name", "main"),
                           branch_id=getattr(args, "branch_id", None), by=getattr(args, "by", None),
                           at=getattr(args, "at", None))
    b = res["branch"]
    lines = [
        "已创建支线 " + b["id"] + " · " + b["name"] + " · 基线 doc " + b["doc_id"] + " v" + str(b["base_revision"]),
        "base_digest=" + b["base_digest"] + " · working_digest=" + b["working_digest"] + " · status=" + b["status"],
        "path: " + res["path"] + " · branch_digest=" + res["branch_digest"],
        "next: nf content-branch update " + b["id"] + " --file <patch.json> --confirm",
    ]
    return Outcome(result=res, human="\n".join(lines))


def cmd_update(args) -> Outcome:
    root = _root(args)
    patch = cb.read_input_json(getattr(args, "file", None), what="--file")
    res = cb.update_branch(root, getattr(args, "target", None), patch, revision=getattr(args, "revision", None),
                           confirm=bool(getattr(args, "confirm", False)), by=getattr(args, "by", None),
                           at=getattr(args, "at", None), reason=getattr(args, "reason", None))
    b = res["branch"]
    lines = [
        ("无变化（幂等）：" if res["already"] else "已更新 ") + "支线 " + b["id"] + " · working revision "
        + str(res["revision"]) + "（旧 revision " + str(res["previous_revision"]) + " 内容保留在 history）",
        "working_digest=" + res["working_digest"] + " · base_digest=" + b["base_digest"] + "（基线不变）",
        "changed=" + str(res["changed"]).lower() + " · changes=" + (", ".join(res["changes"]) or "（无）"),
        "written=" + str(res["written"]).lower() + " · already=" + str(res["already"]).lower(),
        "next: nf content-branch merge-preview " + b["id"],
    ]
    return Outcome(result=res, human="\n".join(lines))


def cmd_show(args) -> Outcome:
    root = _root(args)
    res = cb.show_branch(root, getattr(args, "target", None))
    b = res["branch"]
    lines = [
        "支线 " + b["id"] + " · " + b["name"] + " · doc " + b["doc_id"] + " · status=" + b["status"]
        + (" · merge_id=" + b["merge_id"] if b["merge_id"] else ""),
        "基线 v" + str(b["base_revision"]) + " base_digest=" + b["base_digest"] + "（base_snapshot 保留）",
        "working_digest=" + b["working_digest"] + " · revision=" + str(b["revision"])
        + " · 当前文档 revision=" + str(res["current_doc_revision"]),
        "history: " + "; ".join("r" + str(h["revision"]) + " by=" + h["by"] + " at=" + h["at"]
                                 + " changed=" + ",".join(h["changed"]) + (" reason=" + h["reason"] if h["reason"] else "")
                                 for h in res["history"]),
        "working blocks: " + "; ".join(x["id"] + "[" + x["type"] + "]=" + x["text"] for x in b["working"]["blocks"]),
        "show_digest=" + res["show_digest"],
    ]
    return Outcome(result=res, human="\n".join(lines))


def cmd_preview(args) -> Outcome:
    root = _root(args)
    res = cb.merge_preview(root, getattr(args, "target", None))
    lines = [
        "三路合并预览（只读零写）· 支线 " + res["branch_id"] + " · doc " + res["doc_id"],
        "base v" + str(res["base_revision"]) + " digest=" + res["base_digest"],
        "ours r" + str(res["ours_revision"]) + " digest=" + res["ours_digest"],
        "theirs v" + str(res["theirs_revision"]) + " digest=" + res["theirs_digest"],
        "changes=" + str(res["summary"]["changes"]) + " · conflicts=" + str(res["summary"]["conflicts"])
        + " · auto_merges=" + str(res["summary"]["auto_merges"]),
    ]
    for c in res["conflicts"]:
        lines.append("  CONFLICT " + c["path"] + " · kind=" + c["kind"] + " · base=" + repr(c["base"])
                     + " · ours=" + repr(c["ours"]) + " · theirs=" + repr(c["theirs"]))
    for a in res["auto_merges"]:
        lines.append("  auto " + a["path"] + " · kind=" + a["kind"] + " · source=" + a["source"]
                     + " · value=" + repr(a["value"]))
    lines.append("preview_digest=" + res["preview_digest"])
    if res["conflicts"]:
        lines.append("next: 为每个冲突 path 选择 accept_theirs|keep_ours 写入 choices JSON，再 merge-apply --choices ... --confirm --by ... --reason ...")
    else:
        lines.append("next: merge-apply <branch> --choices '{}' --confirm --by ... --reason ...")
    return Outcome(result=res, human="\n".join(lines))


def cmd_apply(args) -> Outcome:
    root = _root(args)
    raw_preview = getattr(args, "preview", None)
    preview = None
    if raw_preview is not None:
        if isinstance(raw_preview, str) and _HEX64.fullmatch(raw_preview):
            preview = raw_preview
        else:
            preview = cb.read_input_json(raw_preview, what="--preview")
    choices = cb.read_input_json(getattr(args, "choices", None), what="--choices")
    res = cb.merge_apply(root, getattr(args, "target", None), preview=preview, choices=choices,
                         confirm=bool(getattr(args, "confirm", False)), by=getattr(args, "by", None),
                         reason=getattr(args, "reason", None), at=getattr(args, "at", None))
    d = res["merged_doc"]
    lines = [
        "已应用合并 " + res["merge_id"] + " · 文档 " + d["id"] + " revision " + str(d["revision"])
        + " · result_digest=" + res["result_digest"],
        "choices: " + (", ".join(k + "=" + v for k, v in res["receipt"]["choices"].items()) or "（无冲突）")
        + " · auto_merges=" + str(len(res["receipt"]["auto_merges"])),
        "receipt: " + res["receipt_path"] + " · receipt_digest=" + res["receipt_digest"],
        "merged blocks: " + "; ".join(x["id"] + "[" + x["type"] + "]=" + x["text"] for x in d["blocks"]),
        "next: nf content-branch show " + res["branch"]["id"] + " 或 merge-show " + res["merge_id"]
        + " 或 undo " + res["merge_id"] + " --confirm",
    ]
    return Outcome(result=res, human="\n".join(lines))


def cmd_merge_show(args) -> Outcome:
    root = _root(args)
    res = cb.show_merge(root, getattr(args, "target", None))
    r = res["receipt"]
    lines = [
        "合并回执 " + r["merge_id"] + " · 状态 " + res["status"] + " · 支线 " + r["branch_id"] + " → 文档 " + r["doc_id"],
        "base=" + r["base_digest"] + " · ours=" + r["ours_digest"] + " · theirs=" + r["theirs_digest"]
        + " · result=" + r["result_digest"],
        "merged revision " + str(r["merged_doc"]["revision"]) + " · previous revision " + str(r["previous_revision"])
        + " · by=" + r["by"] + " · at=" + r["at"] + " · reason=" + r["reason"],
        "choices: " + (", ".join(k + "=" + v for k, v in r["choices"].items()) or "（无冲突）"),
        "current doc revision=" + str(res["current"]["revision"]) + " · exact=" + str(res["current"]["exact"]).lower()
        + " · undo=" + ("yes" if res["undo"] else "no"),
        "receipt_digest=" + r["receipt_digest"] + " · show_digest=" + res["show_digest"],
    ]
    return Outcome(result=res, human="\n".join(lines))


def cmd_undo(args) -> Outcome:
    root = _root(args)
    res = cb.merge_undo(root, getattr(args, "target", None), confirm=bool(getattr(args, "confirm", False)),
                        by=getattr(args, "by", None), at=getattr(args, "at", None),
                        reason=getattr(args, "reason", None),
                        expect_receipt_digest=getattr(args, "expect_receipt_digest", None))
    d = res["doc"]
    lines = [
        "已撤销合并 " + res["merge_id"] + " · 文档 " + d["id"] + " 精确恢复为合并前 revision " + str(d["revision"])
        + " · doc_digest=" + res["restored_doc_digest"],
        "restored_file_sha256=" + res["restored_file_sha256"] + " · undo_path=" + res["undo_path"],
        "合并版本已归档（保留可追）: " + res["archived_version"] + " · 回执 receipt_digest=" + res["receipt_digest"] + " 保留",
        "undo_digest=" + res["undo_digest"],
    ]
    return Outcome(result=res, human="\n".join(lines))


def cmd_list(args) -> Outcome:
    root = _root(args)
    res = cb.list_all(root)
    lines = ["内容分叉/合并库（只读零写）· docs=" + str(res["counts"]["docs"]) + " · branches="
             + str(res["counts"]["branches"]) + " · merges=" + str(res["counts"]["merges"])
             + " · undos=" + str(res["counts"]["undos"]) + " · invalid=" + str(res["counts"]["invalid"])]
    for d in res["docs"]:
        lines.append("  doc " + d["id"] + " · " + d["title"] + " · rev " + str(d["revision"]))
    for b in res["branches"]:
        lines.append("  branch " + b["id"] + " · " + b["name"] + " · doc " + b["doc_id"] + " · " + b["status"]
                     + " · working r" + str(b["revision"]))
    for m in res["merges"]:
        lines.append("  merge " + m["merge_id"] + " · " + m["status"] + " · branch " + m["branch_id"] + " → doc "
                     + m["doc_id"] + " rev " + str(m["merged_revision"]))
    for bad in res["invalid"]:
        lines.append("  invalid " + bad["file"] + " · " + bad["code"] + " · " + bad["message"])
    lines.append("list_digest=" + res["list_digest"])
    return Outcome(result=res, human="\n".join(lines))


def cmd_verify(args) -> Outcome:
    root = _root(args)
    res = cb.verify(root, getattr(args, "target", None))
    lines = ["verify 通过 · scope=" + res["scope"]["kind"] + ((":" + str(res["scope"]["id"])) if res["scope"]["id"] else "")
             + " · docs=" + str(res["counts"]["docs"]) + " · versions=" + str(res["counts"]["versions"])
             + " · branches=" + str(res["counts"]["branches"]) + " · merges=" + str(res["counts"]["merges"])
             + " · undos=" + str(res["counts"]["undos"]),
             "verify_digest=" + res["verify_digest"]]
    return Outcome(result=res, human="\n".join(lines))
