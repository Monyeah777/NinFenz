"""V7-21 失败诊断 CLI：nf failure-diagnose diagnose|show|list|verify（纯 Python）。"""
from __future__ import annotations

import os
from pathlib import Path

from .. import failure_diagnosis as fd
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


def cmd_diagnose(args) -> Outcome:
    root = _root(args)
    res = fd.diagnose_session(root, getattr(args, "session_id", None))
    if getattr(args, "copy", False):
        human = res["diagnosis"]["copy_text"]
    else:
        lines = [
            "failure-diagnose %s · already=%s · written=%s · changed=%s" % (
                res["id"], str(res["already"]).lower(), str(res["written"]).lower(), str(res["changed"]).lower()),
            "path: %s · diagnosis_digest=%s" % (res["path"], res["diagnosis_digest"]),
            "",
            res["diagnosis"]["copy_text"],
        ]
        human = "\n".join(lines)
    return Outcome(result=res, human=human)


def cmd_show(args) -> Outcome:
    root = _root(args)
    res = fd.show_diagnosis(root, getattr(args, "diagnosis_id", None))
    if getattr(args, "copy", False):
        human = res["copy_text"]
    else:
        lines = [
            "show %s · diagnosis_digest=%s · show_digest=%s（只读零写）" % (
                res["id"], res["diagnosis_digest"], res["show_digest"]),
            "verify: verified=%s · checks=%s" % (
                str(res["verify"]["verified"]).lower(),
                ",".join("%s=%s" % (k, str(v).lower()) for k, v in res["verify"]["checks"].items())),
            "",
            res["copy_text"],
        ]
        human = "\n".join(lines)
    return Outcome(result=res, human=human)


def cmd_list(args) -> Outcome:
    root = _root(args)
    res = fd.list_diagnoses(root)
    lines = ["list diagnoses=%d invalid=%d · list_digest=%s（只读零写）" % (
        res["count"], res["invalid_count"], res["list_digest"])]
    for r in res["diagnoses"]:
        lines.append("  %s · source=%s:%s · step=%s(index=%d) · [%s] %s · retry=%s · suggestions=%d" % (
            r["id"], r["source_kind"], r["source_id"], r["failed_step_id"], r["failed_step_index"],
            r["failure_class"], r["failure_code"], str(r["retry_available"]).lower(), r["suggestions_count"]))
    for bad in res["invalid"]:
        lines.append("  INVALID %s: %s %s" % (bad["path"], bad["code"], bad["reason"]))
    return Outcome(result=res, human="\n".join(lines))


def cmd_verify(args) -> Outcome:
    root = _root(args)
    res = fd.verify_diagnosis(root, getattr(args, "diagnosis_id", None))
    lines = [
        "verify %s · verified=%s · issues=%d · verify_digest=%s（只读零写）" % (
            res["id"], str(res["verified"]).lower(), len(res["issues"]), res["verify_digest"]),
        "checks: " + ", ".join("%s=%s" % (k, str(v).lower()) for k, v in res["checks"].items()),
        "diagnosis_digest=%s · source_digest=%s" % (res["diagnosis_digest"], res["source_digest"]),
    ]
    return Outcome(result=res, human="\n".join(lines))
