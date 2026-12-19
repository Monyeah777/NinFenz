"""V7-38 多语言同源版本 CLI：nf i18n build|retranslate|import|status|lookup|trace|verify|list（纯 Python）。"""
from __future__ import annotations

import json
import os
from pathlib import Path

from .. import i18n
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


def _j(v) -> str:
    return json.dumps(v, ensure_ascii=False)


def _short(s, n: int = 40) -> str:
    if s is None:
        return "null"
    text = str(s).replace("\n", "\\n")
    return text if len(text) <= n else text[: n - 1] + "…"


def _term_line(tv: dict) -> str:
    return ("    ! " + tv["kind"] + " · segment=" + str(tv["segment_id"]) + " · " + tv["path"]
            + " · term=" + tv["term_id"] + " · 期望「" + tv["expected_target_term"] + "」· " + tv["message"])


def _issue_line(it: dict) -> str:
    return "    ! " + it["kind"] + " · " + it["path"] + " · " + it["message"]


def cmd_build(args) -> Outcome:
    res = i18n.build(_root(args), getattr(args, "source", None), getattr(args, "locale", None),
                     confirm=bool(getattr(args, "confirm", False)))
    c = res["counts"]
    lines = ["i18n build ✓ · " + res["source_id"] + " → " + res["locale"] + " · " + res["translation_id"]
             + " · translated=" + str(c["translated"]) + " missing=" + str(c["missing"])
             + " stale=" + str(c["stale"]) + " · tm_reused=" + str(c["tm_reused"])
             + " term_reused=" + str(c["term_reused"]) + " kept=" + str(c["kept"]),
             ("  idempotent（已存在且等价，未写）" if res["idempotent"] else "  已写 " + res["path"]),
             "  translation_digest=" + res["translation_digest"],
             "  result_digest=" + res["result_digest"]]
    for seg in res["translation"]["segments"]:
        lines.append("  [" + seg["state"] + "] " + seg["id"] + " · target=" + _short(seg["target"]))
    return Outcome(result=res, human="\n".join(lines))


def cmd_retranslate(args) -> Outcome:
    res = i18n.retranslate(_root(args), getattr(args, "source", None), getattr(args, "locale", None),
                           confirm=bool(getattr(args, "confirm", False)))
    c = res["counts"]
    lines = ["i18n retranslate ✓ · " + res["source_id"] + " → " + res["locale"] + " · " + res["translation_id"]
             + " · translated=" + str(c["translated"]) + " missing=" + str(c["missing"])
             + " stale=" + str(c["stale"]) + " · tm_reused=" + str(c["tm_reused"])
             + " term_reused=" + str(c["term_reused"]) + " kept=" + str(c["kept"]),
             ("  idempotent（已存在且等价，未写）" if res["idempotent"] else "  已写 " + res["path"]),
             "  translation_digest=" + res["translation_digest"],
             "  result_digest=" + res["result_digest"]]
    for seg in res["translation"]["segments"]:
        lines.append("  [" + seg["state"] + "] " + seg["id"] + " · target=" + _short(seg["target"]))
    return Outcome(result=res, human="\n".join(lines))


def cmd_import(args) -> Outcome:
    res = i18n.import_translation(_root(args), getattr(args, "file", None),
                                  confirm=bool(getattr(args, "confirm", False)))
    c = res["counts"]
    lines = ["i18n import ✓ · " + res["translation_id"] + " · " + res["source_id"] + " → " + res["locale"]
             + " · translated=" + str(c["translated"]) + " missing=" + str(c["missing"])
             + " stale=" + str(c["stale"]),
             ("  idempotent（已存在且等价，未写）" if res["idempotent"] else "  已写 " + res["path"]),
             "  translation_digest=" + res["translation_digest"],
             "  result_digest=" + res["result_digest"]]
    return Outcome(result=res, human="\n".join(lines))


def cmd_status(args) -> Outcome:
    res = i18n.status(_root(args), getattr(args, "source", None), getattr(args, "locale", None))
    c = res["counts"]
    lines = ["i18n status · " + res["source"]["id"] + " → " + res["locale"]
             + " · state=" + res["state"] + " · aligned=" + str(res["aligned"]).lower()
             + " · ready=" + str(res["ready"]).lower()
             + " · translated=" + str(c["translated"]) + " missing=" + str(c["missing"])
             + " stale=" + str(c["stale"]) + " · issues=" + str(c["alignment_issues"])
             + " · term_violations=" + str(c["term_violations"]),
             "  translated_ids=" + ",".join(res["translated_ids"]),
             "  missing_ids=" + ",".join(res["missing_ids"]),
             "  stale_ids=" + ",".join(res["stale_ids"])]
    for seg in res["segments"]:
        extra = ""
        if seg["stale_reason"]:
            extra = " · stale_reason=" + seg["stale_reason"] + " · old_target=" + _short(seg["target"])
        lines.append("  [" + seg["state"] + "] " + seg["id"] + " · " + seg["kind"]
                     + " · target=" + _short(seg["target"]) + extra)
        if seg["diff"] is not None:
            lines.append("      source_diff: 「" + seg["diff"]["old_source_text"] + "」→「"
                         + seg["diff"]["new_source_text"] + "」")
    for it in res["alignment"]["issues"]:
        lines += _issue_line(it)
    for tv in res["term_violations"]:
        lines += _term_line(tv)
    for pv in res["provenance_violations"]:
        lines.append("    ! provenance_mismatch · " + pv["path"] + " · " + pv["message"])
    lines.append("status_digest=" + res["status_digest"])
    return Outcome(result=res, human="\n".join(lines))


def cmd_lookup(args) -> Outcome:
    res = i18n.lookup(_root(args), getattr(args, "locale", None), getattr(args, "text", None))
    tm = res["tm"]
    lines = ["i18n lookup · locale=" + res["locale"] + " · text=「" + res["text"] + "」"
             + " · tm_matched=" + str(res["tm_matched"]).lower()
             + " · term_matched=" + str(res["term_matched"]).lower()]
    if tm is not None:
        lines.append("  tm " + tm["tm_id"] + " · 「" + tm["source_text"] + "」→「" + tm["target_text"] + "」")
    else:
        lines.append("  tm 无精确命中（不编造译文）")
    for t in res["terms"]:
        lines.append("  term " + t["term_id"] + " · 「" + t["source_term"] + "」→「" + t["target_term"]
                     + "」· required=" + str(t["required"]).lower())
    lines.append("lookup_digest=" + res["lookup_digest"])
    return Outcome(result=res, human="\n".join(lines))


def cmd_trace(args) -> Outcome:
    res = i18n.trace(_root(args), getattr(args, "locale", None), getattr(args, "segment", None),
                     getattr(args, "source", None))
    cur = res["current_source"]
    lines = ["i18n trace · " + res["source_id"] + " → " + res["locale"] + " · segment=" + res["segment_id"]
             + " · state=" + res["state"] + " · aligned=" + str(res["translation"]["aligned"]).lower(),
             "  source 原句: 「" + res["segment"]["text"] + "」",
             "  source_ref: " + str(None if res["stored_source_ref"] is None else res["stored_source_ref"]["path"])
             + " " + str(None if res["stored_source_ref"] is None else res["stored_source_ref"]["pointer"])
             + " resolves=" + str(res["stored_ref_resolves"]).lower(),
             "  current_source: " + cur["path"] + " " + cur["pointer"] + " · quote=「" + cur["quote"] + "」",
             "  translation: 「" + _short(res["target"], 120) + "」",
             "  provenance: " + _j(res["provenance"])]
    if res["diff"] is not None:
        lines.append("  stale_diff: 「" + res["diff"]["old_source_text"] + "」→「"
                     + res["diff"]["new_source_text"] + "」")
    for tv in res["term_violations"]:
        lines += _term_line(tv)
    for pv in res["provenance_violations"]:
        lines.append("    ! provenance_mismatch · " + pv["path"] + " · " + pv["message"])
    lines.append("trace_digest=" + res["trace_digest"])
    return Outcome(result=res, human="\n".join(lines))


def cmd_verify(args) -> Outcome:
    res = i18n.verify(_root(args), getattr(args, "source", None), getattr(args, "locale", None))
    c = res["counts"]
    scope = res["scope"]
    lines = ["i18n verify ✓ · scope=" + scope["kind"]
             + ((":" + str(scope["source_id"]) + " → " + str(scope["locale"])) if scope["kind"] == "translation" else ""),
             "  verified=" + str(res["verified"]).lower() + " · complete=" + str(res["complete"]).lower()
             + " · translations=" + str(c["translations"]) + " · segments=" + str(c["segments"])
             + " · translated=" + str(c["translated"]) + " missing=" + str(c["missing"])
             + " stale=" + str(c["stale"]) + " · issues=" + str(c["issues"]),
             "  checks: " + ", ".join(res["checks"])]
    for it in res["items"]:
        lines.append("  " + it["kind"] + " " + it["id"] + " · state=" + it["state"]
                     + " · digest=" + it["digest"][:16] + "…")
    for issue in res["issues"]:
        lines += _issue_line(issue)
    lines.append("verify_digest=" + res["verify_digest"])
    return Outcome(result=res, human="\n".join(lines))


def cmd_list(args) -> Outcome:
    res = i18n.list_all(_root(args))
    c = res["counts"]
    lines = ["i18n list · sources=" + str(c["sources"]) + " · translations=" + str(c["translations"])
             + " · termbases=" + str(c["termbases"]) + " · tms=" + str(c["tms"])
             + " · invalid=" + str(c["invalid"])]
    for s in res["sources"]:
        lines.append("  source " + s["id"] + " · " + s["source_locale"] + " · segments=" + str(s["segments"])
                     + " · digest=" + s["source_digest"][:16] + "…")
    for t in res["translations"]:
        cc = t["counts"]
        lines.append("  translation " + t["id"] + " · " + t["source_id"] + " → " + t["locale"]
                     + " · state=" + t["state"] + " · aligned=" + str(t["aligned"]).lower()
                     + " · translated=" + str(cc["translated"]) + " missing=" + str(cc["missing"])
                     + " stale=" + str(cc["stale"]) + " · digest=" + t["translation_digest"][:16] + "…")
    for tb in res["termbases"]:
        lines.append("  termbase " + tb["locale"] + " · terms=" + str(tb["terms"])
                     + " · digest=" + tb["termbase_digest"][:16] + "…")
    for tm in res["tms"]:
        lines.append("  tm " + tm["locale"] + " · entries=" + str(tm["entries"])
                     + " · digest=" + tm["tm_digest"][:16] + "…")
    for iv in res["invalid"]:
        lines.append("  invalid " + iv["kind"] + " " + iv["path"] + " · " + iv["code"] + " · " + iv["message"][:120])
    lines.append("list_digest=" + res["list_digest"])
    return Outcome(result=res, human="\n".join(lines))
