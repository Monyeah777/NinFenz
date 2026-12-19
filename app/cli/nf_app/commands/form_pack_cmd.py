"""V7-40 形态包 CLI：nf form-pack validate|preview|install|enable|disable|list|show|project|verify（纯 Python）。"""
from __future__ import annotations

import json
import os
from pathlib import Path

from .. import form_pack as fp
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


def _validation_lines(res: dict, title: str) -> list[str]:
    lines = [
        title + " ✓ · " + res["pack_id"] + "@" + res["version"] + " · form_kind=" + res["form_kind"]
        + " · name=" + res["name"] + " · samples=" + str(res["sample_count"]),
        "  pack_digest=" + res["pack_digest"],
    ]
    for s in res["samples"]:
        lines.append("  sample " + s["id"] + " ✓ · digest=" + s["actual_digest"] + " · schema_valid=true")
    lines.append("  checks: " + ", ".join(res["checks"]))
    return lines


def cmd_validate(args) -> Outcome:
    res = fp.validate(args.pack)
    lines = _validation_lines(res, "form-pack validate")
    lines.append("validation_digest=" + res["validation_digest"])
    return Outcome(result=res, human="\n".join(lines))


def _preview_lines(res: dict, title: str) -> list[str]:
    src = res["source"]
    lines = [
        title + " · " + res["pack_id"] + "@" + res["version"] + " · form_kind=" + res["form_kind"]
        + " · source=" + src["kind"] + ("(" + src["sample_id"] + ")" if src["sample_id"] else ""),
        "  preview [" + res["preview"]["title"] + "]",
    ]
    for line in res["preview"]["text"].split("\n"):
        lines.append("    " + line)
    lines.append("  output=" + _j(res["output"]))
    lines.append("  output_digest=" + res["output_digest"])
    return lines


def cmd_preview(args) -> Outcome:
    res = fp.preview(args.pack, sample=getattr(args, "sample", None), input_path=getattr(args, "input", None))
    lines = _preview_lines(res, "form-pack preview")
    lines.append("preview_digest=" + res["preview_digest"])
    return Outcome(result=res, human="\n".join(lines))


def cmd_install(args) -> Outcome:
    res = fp.install(_root(args), args.pack, confirm=bool(getattr(args, "confirm", False)),
                     at=getattr(args, "at", None))
    lines = [
        "form-pack install ✓ · " + res["pack_id"] + "@" + res["version"] + " · form_kind=" + res["form_kind"]
        + " · idempotent=" + str(res["idempotent"]).lower(),
        "  pack_digest=" + res["pack_digest"] + " · installed_at=" + res["installed_at"],
        "  path=" + res["path"] + " · record_digest=" + res["record_digest"],
        "  （安装不自动启用：需要 nf form-pack enable " + res["pack_id"] + " --version " + res["version"] + "）",
    ]
    return Outcome(result=res, human="\n".join(lines))


def _operation_lines(res: dict, title: str) -> list[str]:
    return [
        title + " ✓ · " + res["pack_id"] + "@" + res["version"] + " · form_kind=" + res["form_kind"]
        + " · changed=" + str(res["changed"]).lower() + " · enabled=" + str(res["enabled"]).lower(),
        "  pack_digest=" + res["pack_digest"] + " · enabled_path=" + res["enabled_path"],
        "  enabled_digest=" + res["enabled_digest"],
    ]


def cmd_enable(args) -> Outcome:
    res = fp.enable(_root(args), args.pack_id, version=getattr(args, "version", None))
    return Outcome(result=res, human="\n".join(_operation_lines(res, "form-pack enable")))


def cmd_disable(args) -> Outcome:
    res = fp.disable(_root(args), args.pack_id, version=getattr(args, "version", None))
    return Outcome(result=res, human="\n".join(_operation_lines(res, "form-pack disable")))


def cmd_list(args) -> Outcome:
    res = fp.list_library(_root(args))
    c = res["counts"]
    lines = ["form-pack list · installed=" + str(c["installed"]) + " · enabled=" + str(c["enabled"])]
    for p in res["packs"]:
        lines.append(
            "  [" + ("enabled" if p["enabled"] else "available") + "] " + p["pack_id"] + "@" + p["version"]
            + " · form_kind=" + p["form_kind"] + " · name=" + p["name"] + " · samples=" + str(p["sample_count"])
            + " · installed_at=" + p["installed_at"]
        )
    for e in res["enabled"]:
        lines.append("  enabled kind " + e["form_kind"] + " ← " + e["pack_id"] + "@" + e["version"])
    lines.append("library_digest=" + res["library_digest"])
    return Outcome(result=res, human="\n".join(lines))


def cmd_show(args) -> Outcome:
    res = fp.show(_root(args), args.pack_id, version=getattr(args, "version", None))
    m = res["manifest"]
    lines = [
        "form-pack show · " + res["pack_id"] + "@" + res["version"] + " · form_kind=" + res["form_kind"]
        + " · enabled=" + str(res["enabled"]).lower(),
        "  name=" + res["name"] + " · publisher=" + res["publisher"] + " · installed_at=" + res["installed_at"],
        "  pack_digest=" + res["pack_digest"] + " · record_digest=" + res["record_digest"],
        "  samples: " + ", ".join(s["id"] for s in m["samples"]),
        "  projection=" + _j(m["projection"]),
        "  preview: " + m["preview"]["title"] + " · " + m["preview"]["template"],
    ]
    lines.append("show_digest=" + res["show_digest"])
    return Outcome(result=res, human="\n".join(lines))


def cmd_project(args) -> Outcome:
    res = fp.project(_root(args), args.kind, sample=getattr(args, "sample", None),
                     input_path=getattr(args, "input", None))
    lines = _preview_lines(res, "form-pack project")
    lines.append("projection_digest=" + res["projection_digest"])
    return Outcome(result=res, human="\n".join(lines))


def cmd_verify(args) -> Outcome:
    res = fp.verify(_root(args))
    c = res["counts"]
    lines = [
        "form-pack verify ✓ · verified=" + str(res["verified"]).lower() + " · installed=" + str(c["installed"])
        + " · enabled=" + str(c["enabled"]) + " · checked_samples=" + str(c["checked_samples"]),
        "  checks: " + ", ".join(res["checks"]),
    ]
    for p in res["packs"]:
        lines.append("  " + ("enabled" if p["enabled"] else "disabled") + " " + p["pack_id"] + "@" + p["version"]
                     + " · form_kind=" + p["form_kind"] + " · pack_digest=" + p["pack_digest"])
    lines.append("verify_digest=" + res["verify_digest"])
    return Outcome(result=res, human="\n".join(lines))
