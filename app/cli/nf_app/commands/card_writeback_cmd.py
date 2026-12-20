"""V7-35 卡片回写源 CLI：nf card-writeback unit-create|derive|show|preview|edit|apply|reproject|undo|verify（纯 Python）。"""
from __future__ import annotations

import os
from pathlib import Path

from .. import card_writeback as cw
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


def _text(args) -> str | None:
    tf = getattr(args, "text_file", None)
    if tf:
        try:
            return Path(tf).read_text(encoding="utf-8")
        except OSError as exc:
            from ..errors import AppError
            raise AppError("NF-WBS-001", message="读取 --text-file 失败：" + str(exc)[:160], path="$.text_file")
    return getattr(args, "text", None)


def _preview_lines(p: dict) -> list[str]:
    lines = ["card-writeback preview · " + p["card_id"] + " · mode=" + p["mode"]
             + " · only_this_form→" + str(p["expected"]["only_this_form"]).lower()
             + " · source_changed=" + str(p["expected"]["source_changed"]).lower()
             + " · preview_digest=" + p["preview_digest"]]
    lines.append("card diff (old→new):")
    old = p["card_diff"]["old_text"].replace("\n", "\\n")
    new = p["card_diff"]["new_text"].replace("\n", "\\n")
    lines.append("  - " + old)
    lines.append("  + " + new)
    sd = p["source_diff"]
    if sd is None:
        lines.append("source diff: (none — only_card 只改本地卡片，源要点单元不变)")
    else:
        lines.append("source diff " + sd["unit_id"] + " revision " + str(sd["old_revision"]) + "→"
                     + str(sd["new_revision"]) + " old_digest=" + sd["old_unit_digest"]
                     + " new_digest=" + sd["new_unit_digest"])
        lines.append("  - " + sd["old_text"].replace("\n", "\\n"))
        lines.append("  + " + sd["new_text"].replace("\n", "\\n"))
    if p["affected"]:
        lines.append("可能受影响投影（apply 后可 reproject 刷新）:")
        for a in p["affected"]:
            lines.append("  ~ " + a["card_id"] + " [" + a["action"] + "] only_this_form="
                         + str(a["only_this_form"]).lower() + " would_change=" + str(a["would_change"]).lower()
                         + " projected=" + a["projected_text"][:60].replace("\n", "\\n"))
    else:
        lines.append("可能受影响投影: (none)")
    lines.append("只读预览零写；apply 须带 --preview-digest " + p["preview_digest"]
                 + " --confirm --by human:<name> --reason <原因>")
    return lines


def cmd_unit_create(args) -> Outcome:
    res = cw.create_unit(_root(args), getattr(args, "file", None), confirm=bool(getattr(args, "confirm", False)))
    human = ("card-writeback unit-create ✓ · " + res["unit_id"]
             + (" · idempotent（已存在且等价，未写）" if res["idempotent"] else " · 已写 " + res["path"])
             + " · revision=1 · history=[] · unit_digest=" + res["unit_digest"]
             + " · result_digest=" + res["result_digest"])
    return Outcome(result=res, human=human)


def cmd_derive(args) -> Outcome:
    res = cw.derive(_root(args), getattr(args, "unit", None), getattr(args, "card", None),
                    confirm=bool(getattr(args, "confirm", False)))
    human = ("card-writeback derive ✓ · " + res["card_id"] + " ← " + res["unit_id"]
             + (" · idempotent（已存在且等价，未写）" if res["idempotent"] else "")
             + " · text=unit.text · only_this_form=false · card_digest=" + res["card_digest"]
             + " · unit_digest=" + res["unit_digest"])
    return Outcome(result=res, human=human)


def cmd_show(args) -> Outcome:
    res = cw.show(_root(args), getattr(args, "target", None))
    c = res["card"]
    u = res["unit"]
    lines = ["card-writeback show · target=" + res["target"] + " [" + res["target_kind"] + "] · state=" + res["state"]
             + ((" · stale_reasons=" + ",".join(res["stale_reasons"])) if res["stale"] else "")]
    if c is not None:
        lines.append("card " + c["id"] + " · unit=" + c["unit_id"] + " · only_this_form="
                     + str(c["only_this_form"]).lower() + " · provenance revision=" + str(c["provenance"]["revision"])
                     + " unit_digest=" + c["provenance"]["unit_digest"] + " · card_digest=" + c["card_digest"])
        lines.append("  text=" + c["text"].replace("\n", "\\n"))
        if "override" in c:
            o = c["override"]
            lines.append("  override local_override · by=" + o["by"] + " · reason=" + o["reason"]
                         + " · previous_text=" + o["previous_text"].replace("\n", "\\n"))
    lines.append("unit " + u["id"] + " · " + u["title"] + " · revision=" + str(u["revision"])
                 + " · unit_digest=" + u["unit_digest"])
    lines.append("  text=" + u["text"].replace("\n", "\\n"))
    for h in u["history"]:
        lines.append("  history rev " + str(h["revision"]) + " · digest=" + h["unit_digest"] + " · text="
                     + h["text"].replace("\n", "\\n"))
    for s in res["cards"]:
        lines.append("  card " + s["card_id"] + " · state=" + s["state"] + " · only_this_form="
                     + str(s["only_this_form"]).lower() + " · digest=" + s["card_digest"])
    lines.append("show_digest=" + res["show_digest"])
    return Outcome(result=res, human="\n".join(lines))


def cmd_preview(args) -> Outcome:
    res = cw.preview(_root(args), getattr(args, "card", None), mode=getattr(args, "mode", None), text=_text(args))
    return Outcome(result=res, human="\n".join(_preview_lines(res)))


def cmd_edit(args) -> Outcome:
    if not bool(getattr(args, "preview", False)):
        from ..errors import AppError
        raise AppError("NF-WBS-001", message="edit 只提供只读预览：须带 --preview；真正写入请用 apply",
                       path="$.preview")
    return cmd_preview(args)


def cmd_apply(args) -> Outcome:
    res = cw.apply(_root(args), getattr(args, "card", None), mode=getattr(args, "mode", None), text=_text(args),
                   preview_digest=getattr(args, "preview_digest", None),
                   confirm=bool(getattr(args, "confirm", False)), by=getattr(args, "by", None),
                   reason=getattr(args, "reason", None))
    lines = ["card-writeback apply ✓ · mode=" + res["mode"] + " · " + res["card_id"] + " · source_changed="
             + str(res["source_changed"]).lower() + " · receipt=" + res["receipt_id"]
             + " · path=" + res["receipt_path"],
             "card_digest=" + res["card_digest"] + " · unit_digest=" + res["unit_digest"]
             + " · unit_revision=" + str(res["unit_revision"])]
    if res["affected_card_ids"]:
        lines.append("affected other cards (需 reproject 刷新): " + ", ".join(res["affected_card_ids"]))
    if res["mode"] == "only_card":
        lines.append("only_card：源要点单元文件字节/摘要/版本/history 绝对未改；卡片 only_this_form=true + override.local_override")
    else:
        lines.append("writeback：源要点单元已升版，旧 text/旧 digest 保留在 unit.history；卡片已 rebased 到新源")
    lines.append("apply_digest=" + res["apply_digest"])
    return Outcome(result=res, human="\n".join(lines))


def cmd_reproject(args) -> Outcome:
    res = cw.reproject(_root(args), getattr(args, "target", None),
                       confirm=bool(getattr(args, "confirm", False)), by=getattr(args, "by", None),
                       reason=getattr(args, "reason", None))
    lines = ["card-writeback reproject ✓ · unit=" + res["unit_id"] + " · revision=" + str(res["unit_revision"])
             + " · unit_digest=" + res["unit_digest"]
             + (" · idempotent（无受影响卡片，未写）" if res["idempotent"] else ""),
             "affected=" + (",".join(res["affected_card_ids"]) or "-") + " · refreshed="
             + (",".join(res["refreshed_card_ids"]) or "-") + " · unaffected="
             + (",".join(res["unaffected_card_ids"]) or "-"),
             "result_digest=" + res["result_digest"]]
    return Outcome(result=res, human="\n".join(lines))


def cmd_undo(args) -> Outcome:
    res = cw.undo(_root(args), getattr(args, "receipt", None), confirm=bool(getattr(args, "confirm", False)),
                  by=getattr(args, "by", None), reason=getattr(args, "reason", None))
    human = ("card-writeback undo ✓ · " + res["id"] + " ← receipt " + res["receipt_id"] + " · mode=" + res["mode"]
             + " · source_restored=" + str(res["source_restored"]).lower()
             + " · restored_card_digest=" + res["restored_card_digest"]
             + " · restored_unit_digest=" + res["restored_unit_digest"]
             + " · restored_unit_revision=" + str(res["restored_unit_revision"])
             + " · undo_digest=" + res["undo_digest"])
    return Outcome(result=res, human=human)


def cmd_verify(args) -> Outcome:
    res = cw.verify(_root(args), getattr(args, "target", None))
    c = res["counts"]
    sc = res["scope"]
    lines = ["card-writeback verify ✓ · scope=" + sc["kind"] + ((":" + str(sc["target"])) if sc.get("target") else "")
             + " · units=" + str(c["units"]) + " · cards=" + str(c["cards"]) + " · receipts=" + str(c["receipts"])
             + " · undos=" + str(c["undos"]) + " · stale=" + str(c["stale"]) + " · invalid=" + str(c["invalid"])]
    for it in res["items"]:
        lines.append("  " + it["kind"] + " " + it["id"] + " · state=" + it["state"] + " · digest=" + it["digest"][:16] + "…")
    lines.append("checks: " + ", ".join(res["checks"]))
    lines.append("verify_digest=" + res["verify_digest"])
    return Outcome(result=res, human="\n".join(lines))
