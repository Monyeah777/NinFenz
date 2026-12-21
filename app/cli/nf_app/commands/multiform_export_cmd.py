"""V7-41 一次性多形导出 CLI：nf multiform-export run|show|list|retry|verify（纯 Python）。"""
from __future__ import annotations

import os
from pathlib import Path

from .. import multiform_export as mfx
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


def _manifest_root(args) -> Path | None:
    explicit = getattr(args, "root", None)
    return Path(explicit).expanduser().resolve() if explicit else None


def _entry_lines(entries: list[dict]) -> list[str]:
    lines = []
    for e in entries:
        head = "  [" + e["status"] + "] " + e["target_id"] + " · " + e["form"] + "/" + e["format"] + " · " + e["path"]
        if e["status"] == "done":
            lines.append(head + " · bytes=" + str(e["bytes"]) + " · sha256=" + str(e["sha256"])
                         + " · output_digest=" + str(e["output_digest"]) + " · attempt=" + str(e["attempt"]))
        else:
            err = e.get("error") or {}
            lines.append(head + " · error=" + str(err.get("code")) + ": " + str(err.get("message"))
                         + " · attempt=" + str(e["attempt"]))
    return lines


def _manifest_lines(res: dict, title: str) -> list[str]:
    m = res["manifest"]
    c = res["counts"]
    lines = [
        title + " · " + m["id"] + " · status=" + m["status"] + " · targets=" + str(c["targets"])
        + " · done=" + str(c["done"]) + " · failed=" + str(c["failed"]),
        "  manifest=" + res["manifest_path"] + " · manifest_digest=" + res["manifest_digest"],
        "  source=" + m["source"]["id"] + " · digest=" + m["source"]["digest"] + " · path=" + m["source"]["path"],
    ]
    if isinstance(m.get("style"), dict):
        st = m["style"]
        lines.append("  style=" + str(st.get("id")) + " · version=" + str(st.get("version"))
                     + " · pack_digest=" + str(st.get("pack_digest")))
    lines.extend(_entry_lines(m["manifest"]))
    return lines


def cmd_run(args) -> Outcome:
    style_pack = None
    style_id = getattr(args, "style", None)
    if style_id:
        from .. import style_pack as _style_pack
        from ..errors import AppError

        style_root = getattr(args, "style_root", None) or str(_root(args))
        try:
            style_pack = _style_pack.show(style_root, style_id)["pack"]
        except AppError as exc:
            raise AppError("NF-MFX-001", message=f"样式包不可用（{exc.code}）：{exc.message}", path=str(style_root))
    res = mfx.run(_root(args), args.source, args.targets, order_id=getattr(args, "order_id", None),
                  at=getattr(args, "at", None), style=style_pack)
    lines = _manifest_lines(
        res,
        "multiform-export run ✓ · changed=" + str(res["changed"]).lower()
        + " · idempotent=" + str(res["idempotent"]).lower(),
    )
    lines.append("run_digest=" + res["run_digest"])
    return Outcome(result=res, human="\n".join(lines))


def cmd_retry(args) -> Outcome:
    res = mfx.retry(args.manifest, _manifest_root(args), failed_only=bool(getattr(args, "failed_only", False)),
                    confirm=bool(getattr(args, "confirm", False)), at=getattr(args, "at", None))
    lines = _manifest_lines(
        res,
        "multiform-export retry ✓ · changed=" + str(res["changed"]).lower()
        + " · already=" + str(res["already"]).lower()
        + (" · retried=" + ",".join(res["retried"]) if res["retried"] else ""),
    )
    lines.append("retry_digest=" + res["retry_digest"])
    return Outcome(result=res, human="\n".join(lines))


def cmd_show(args) -> Outcome:
    res = mfx.show(args.manifest, _manifest_root(args))
    m = res["manifest"]
    c = res["counts"]
    lines = [
        "multiform-export show · " + m["id"] + " · state=" + res["state"] + " · status=" + m["status"]
        + " · targets=" + str(c["targets"]) + " · done=" + str(c["done"]) + " · failed=" + str(c["failed"]),
        "  manifest=" + res["manifest_path"] + " · manifest_digest=" + m["manifest_digest"]
        + " · attempt=" + str(m["attempt"]),
        "  source=" + m["source"]["id"] + " · digest=" + m["source"]["digest"] + " · path=" + m["source"]["path"],
    ]
    lines.extend(_entry_lines(m["manifest"]))
    lines.append("show_digest=" + res["show_digest"])
    return Outcome(result=res, human="\n".join(lines))


def cmd_list(args) -> Outcome:
    res = mfx.list_exports(_root(args))
    c = res["counts"]
    lines = [
        "multiform-export list · exports=" + str(c["exports"]) + " · complete=" + str(c["complete"])
        + " · partial=" + str(c["partial"]) + " · failed=" + str(c["failed"])
        + " · stale=" + str(c["stale"]) + " · invalid=" + str(c["invalid"]),
    ]
    for e in res["exports"]:
        lines.append("  " + e["id"] + " · status=" + e["status"] + " · done=" + str(e["counts"]["done"])
                     + " · failed=" + str(e["counts"]["failed"]) + " · attempt=" + str(e["attempt"])
                     + (" · STALE" if e["stale"] else "") + " · digest=" + e["manifest_digest"])
    for bad in res["invalid"]:
        lines.append("  invalid " + bad["path"] + " · " + bad["code"] + ": " + bad["message"])
    lines.append("list_digest=" + res["list_digest"])
    return Outcome(result=res, human="\n".join(lines))


def cmd_verify(args) -> Outcome:
    res = mfx.verify(getattr(args, "manifest", None), _manifest_root(args))
    c = res["counts"]
    lines = [
        "multiform-export verify ✓ · verified=" + str(res["verified"]).lower() + " · scope=" + res["scope"]["kind"]
        + ("(" + str(res["scope"]["target"]) + ")" if res["scope"]["target"] else "")
        + " · manifests=" + str(c["manifests"]) + " · valid=" + str(c["valid"]) + " · invalid=" + str(c["invalid"])
        + " · stale=" + str(c["stale"]) + " · outputs=" + str(c["checked_outputs"]),
        "  checks: " + ", ".join(res["checks"]),
    ]
    for it in res["items"]:
        lines.append("  " + str(it["id"]) + " · valid=" + str(it["valid"]).lower() + " · status=" + str(it["status"])
                     + " · stale=" + str(it["stale"]).lower())
        for issue in it["issues"]:
            lines.append("    ! " + issue["code"] + ": " + issue["message"])
    lines.append("verify_digest=" + res["verify_digest"])
    return Outcome(result=res, human="\n".join(lines))
