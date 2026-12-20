"""V7-44 verify-only manifest-generate / manifest-import CLI：从当前根生成/导入 nf-verify-only-manifest/1（纯 Python）。"""
from __future__ import annotations

from pathlib import Path

from .. import verify_only as vo
from .. import verify_only_manifest as vom
from .common import Outcome


def _root(args) -> Path:
    explicit = getattr(args, "root", None)
    return Path(explicit).expanduser().resolve() if explicit else vo.default_root()


def cmd_manifest_generate(args) -> Outcome:
    res = vom.generate(_root(args), scope=getattr(args, "scope", None), exclude=getattr(args, "exclude", None),
                       out=getattr(args, "out", None), confirm=bool(getattr(args, "confirm", False)))
    dest = vom.target_path(_root(args), getattr(args, "out", None), res["id"])
    human = ("verify-only manifest-generate ✓ · " + res["id"] + " · files=" + str(len(res["files"]))
             + " · scope=" + str(res.get("scope", "."))
             + ((" · exclude=" + str(len(res["exclude"]))) if res.get("exclude") else "")
             + " · 清单 " + str(dest)
             + " · manifest_digest=" + res["manifest_digest"])
    return Outcome(result=res, human=human)


def cmd_manifest_import(args) -> Outcome:
    res = vom.import_manifest(_root(args), getattr(args, "file", None), confirm=bool(getattr(args, "confirm", False)))
    dest = _root(args) / vo.MANIFESTS_REL / (res["id"] + ".json")
    human = ("verify-only manifest-import ✓ · " + res["id"] + " · files=" + str(len(res["files"]))
             + " · scope=" + str(res.get("scope", ".")) + " · 已导入 " + str(dest)
             + " · manifest_digest=" + res["manifest_digest"])
    return Outcome(result=res, human=human)
