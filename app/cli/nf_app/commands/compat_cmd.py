"""V6-63 compat CLI：nf compat manifest / list / show / negotiate / load-gate。

纯 Python 只读协商面（不依赖新 Rust op，不改 V6-04 registry）。所有判定走 nf_app.compat 引擎：
manifest 校验 → negotiate(verdict) → load-gate(blocked 零加载)。--record 写回执必须 --confirm + 非空 --reason + root 内。
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from .. import compat
from ..canonical import digest_excluding
from ..errors import AppError
from ..io_utils import write_json_atomic
from .common import Outcome

_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]*$")


def _root(args) -> Path:
    explicit = getattr(args, "root", None)
    return Path(explicit).expanduser().resolve() if explicit else Path.cwd().resolve()


def _convert(exc: compat.CompatError) -> AppError:
    return AppError(exc.code, message=exc.message, fix=exc.fix, path=exc.path)


def _load_json(path: Path, what: str) -> object:
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError as exc:
        raise AppError("NF-CMPAT-004", message="%s 不存在：%s" % (what, path),
                       fix="用 --file/--root/--id 给出存在路径；清单放 <root>/compat/manifests/<id>.json，profile 放 <root>/compat/profile.json") from exc
    except OSError as exc:
        raise AppError("NF-CMPAT-004", message="%s 不可读：%s（%s）" % (what, path, exc), fix="确认路径与读权限") from exc
    try:
        return json.loads(text)
    except json.JSONDecodeError as exc:
        raise AppError("NF-CMPAT-001", message="%s 不是合法 JSON：%s：%s" % (what, path, exc),
                       fix="修 JSON 语法后重试", path="$") from exc


def _normalize(doc, path_label: str):
    try:
        return compat.normalize_manifest(doc, "$")
    except compat.CompatError as exc:
        raise _convert(exc) from exc


def _manifest_path(root: Path, mid: str) -> Path:
    if not isinstance(mid, str) or not _ID_RE.match(mid):
        raise AppError("NF-CMPAT-004", message="非法 manifest id：%r" % (mid,),
                       fix="id 只允许字母数字 _ . -（不允许路径分隔符/..）；先用 nf compat list 查 id")
    return (root / "compat" / "manifests" / (mid + ".json")).resolve()


def _resolve_manifest(args) -> tuple[object, str]:
    if getattr(args, "file", None):
        p = Path(args.file)
        return _load_json(p, "清单文件"), str(p)
    if getattr(args, "id", None):
        root = _root(args)
        p = _manifest_path(root, args.id)
        if not p.is_file():
            raise AppError("NF-CMPAT-004", message="未找到 manifest id=%s（%s）" % (args.id, p),
                           fix="nf compat list --root <root> 查看可用 id；或改用 --file <path>")
        return _load_json(p, "清单文件"), _rel(p, root)
    raise AppError("NF-CMPAT-004", message="需给 --file <path> 或 --id <id>（配 --root）",
                   fix="例：nf compat show --file app/fixtures/compat/manifests/slot-task-protocol.json")


def _resolve_profile(args) -> tuple[object, str]:
    if getattr(args, "profile", None):
        p = Path(args.profile)
        return _load_json(p, "消费方 profile"), str(p)
    root = _root(args)
    p = root / "compat" / "profile.json"
    if not p.is_file():
        raise AppError("NF-CMPAT-004", message="缺消费方 profile：%s（且未给 --profile）" % p,
                       fix="给 --profile <path>，或放 <root>/compat/profile.json（schema nf-consumer-profile/1）")
    return _load_json(p, "消费方 profile"), _rel(p.resolve(), root)


def _rel(p: Path, root: Path) -> str:
    try:
        return p.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        return p.as_posix()


def _manifest_public(norm: dict, info: dict, source: str | None = None) -> dict:
    out = dict(norm)
    out["payload_digest"] = digest_excluding(norm["payload"], [])
    out["manifest_digest"] = info["digest"]
    out["legacy"] = info["legacy"]
    out["warnings"] = info["warnings"]
    if source is not None:
        out["source"] = source
    return out


def _manifest_lines(m: dict) -> list[str]:
    lines = ["清单 %s · kind=%s · spec=%s · legacy=%s · digest=%s" % (
        m["id"], m["kind"], m["spec_version"], m["legacy"], m["manifest_digest"]),
        "  name: %s" % m["name"]]
    for r in m.get("requires") or []:
        lines.append("  requires %s %s%s%s" % (r["name"], r["range"],
                     " (optional)" if r.get("optional") else "",
                     " — " + r["reason"] if r.get("reason") else ""))
    for a in m.get("adapters") or []:
        lines.append("  adapter %s: major %s→%s — %s" % (a["id"], a["from_major"], a["to_major"], a["description"]))
    for w in m.get("warnings") or []:
        lines.append("  WARNING %s: %s" % (w["code"], w["message"]))
    return lines


def _result_lines(res: dict) -> list[str]:
    g = res.get("gate") or {}
    lines = ["compat verdict=%s · compatible=%s · load_allowed=%s%s" % (
        res["verdict"], res["compatible"], res["load_allowed"],
        (" · gate=%s loaded=%s" % (g.get("decision"), g.get("loaded"))) if g else ""),
        "  manifest %s@%s (%s) digest=%s" % (res["manifest_id"], res["spec_version"], res["kind"], res["manifest_digest"]),
        "  consumer %s supported_spec digest=%s · effective_spec=%s" % (res["consumer_id"], res["consumer_digest"], res["effective_spec_version"]),
        "  payload digest=%s · result_digest=%s" % (res["payload_digest"], res["result_digest"])]
    for r in res.get("reasons") or []:
        tag = "BLOCK" if r.get("blocking") else "INFO"
        lines.append("  [%s] %s: %s" % (tag, r["code"], r["message"]))
        if r.get("requirement") or r.get("actual"):
            lines.append("         requirement=%s actual=%s" % (r.get("requirement", "-"), r.get("actual", "-")))
        lines.append("         fix: %s" % r["fix"])
    for a in res.get("adaptations") or []:
        lines.append("  ADAPTED by %s: %s → %s (%s) target_valid=%s target_digest=%s" % (
            a["adapter_id"], a["from_spec_version"], a["to_spec_version"], a["description"], a["target_valid"], a["target_manifest_digest"]))
    if res.get("missing"):
        lines.append("  missing: %s" % ", ".join(res["missing"]))
    if res.get("optional_missing"):
        lines.append("  optional_missing (warning, not blocking): %s" % ", ".join(res["optional_missing"]))
    for u in res.get("unsupported") or []:
        lines.append("  unsupported %s: required %s · supported %s%s" % (u["name"], u["required"], u["supported"], " (optional)" if u.get("optional") else ""))
    for w in res.get("warnings") or []:
        lines.append("  WARNING %s: %s" % (w["code"], w["message"]))
    if g:
        lines.append("  gate: %s" % g.get("explanation"))
        if g.get("receipt_path"):
            lines.append("  receipt: %s (recorded=%s)" % (g["receipt_path"], g.get("recorded")))
    return lines


def cmd_manifest(args) -> Outcome:
    if not getattr(args, "file", None):
        raise AppError("NF-CMPAT-004", message="nf compat manifest 需要 --file <manifest.json>",
                       fix="例：nf compat manifest --file app/fixtures/compat/manifests/slot-task-protocol.json")
    p = Path(args.file)
    doc = _load_json(p, "清单文件")
    norm, info = _normalize(doc, str(p))
    res = _manifest_public(norm, info, source=str(p))
    return Outcome(result=res, human="\n".join(_manifest_lines(res)))


def cmd_list(args) -> Outcome:
    root = _root(args)
    mdir = root / "compat" / "manifests"
    entries: list[dict] = []
    docs: list[tuple[Path, object]] = []
    if mdir.is_dir():
        for p in sorted(mdir.glob("*.json")):
            docs.append((p, _load_json(p, "清单文件")))
    # optional profile for verdict column
    profile_doc = None
    profile_label = None
    if getattr(args, "profile", None):
        profile_doc, profile_label = _resolve_profile(args)
    elif (root / "compat" / "profile.json").is_file():
        profile_doc, profile_label = _resolve_profile(args)
    for p, doc in docs:
        norm, info = _normalize(doc, str(p))
        row = {"id": norm["id"], "kind": norm["kind"], "name": norm["name"], "spec_version": norm["spec_version"],
               "legacy": info["legacy"], "manifest_digest": info["digest"], "path": _rel(p, root),
               "requires": [r["name"] for r in norm["requires"]], "adapters": [a["id"] for a in norm["adapters"]]}
        if profile_doc is not None:
            try:
                r = compat.negotiate(doc, profile_doc, manifest_path=str(p), profile_path=str(profile_label))
                row.update({"verdict": r["verdict"], "load_allowed": r["load_allowed"], "result_digest": r["result_digest"],
                            "reasons": [x["code"] for x in r["reasons"]], "warnings": [w["code"] for w in r["warnings"]]})
            except compat.CompatError as exc:
                row.update({"verdict": "incompatible", "load_allowed": False, "reasons": [exc.code], "error": exc.message})
        else:
            row.update({"verdict": "unverified", "load_allowed": False, "reasons": ["NO_PROFILE"]})
        entries.append(row)
    body = {"schema": "nf-compat-list/1", "root": str(root), "profile": profile_label,
            "count": len(entries), "manifests": entries}
    body["list_digest"] = digest_excluding(body, [])
    lines = ["compat manifests @ %s · count=%s · profile=%s · digest=%s" % (root, len(entries), profile_label or "(none → unverified)", body["list_digest"])]
    for e in entries:
        lines.append("  %-24s kind=%-11s spec=%-8s legacy=%-5s verdict=%-12s load_allowed=%s digest=%s" % (
            e["id"], e["kind"], e["spec_version"], e["legacy"], e.get("verdict"), e.get("load_allowed"), e["manifest_digest"]))
        for w in e.get("warnings") or []:
            lines.append("    warning %s" % w)
    return Outcome(result=body, human="\n".join(lines))


def cmd_show(args) -> Outcome:
    doc, label = _resolve_manifest(args)
    norm, info = _normalize(doc, label)
    res = _manifest_public(norm, info, source=label)
    return Outcome(result=res, human="\n".join(_manifest_lines(res)))


def _do_negotiate(args) -> dict:
    mdoc, mlabel = _resolve_manifest(args)
    pdoc, plabel = _resolve_profile(args)
    try:
        return compat.negotiate(mdoc, pdoc, manifest_path=mlabel, profile_path=plabel)
    except compat.CompatError as exc:
        raise _convert(exc) from exc


def cmd_negotiate(args) -> Outcome:
    res = _do_negotiate(args)
    return Outcome(result=res, human="\n".join(_result_lines(res)))


def _write_receipt(args, res: dict) -> dict:
    if not getattr(args, "confirm", False):
        raise AppError("NF-CMPAT-006", message="--record 写回执必须显式 --confirm（缺→零写）",
                       fix="加 --confirm --reason 「<原因>」（写面同意闸）；不加 --record 则纯只读")
    if not (getattr(args, "reason", "") or "").strip():
        raise AppError("NF-CMPAT-006", message="--record 写回执必须非空 --reason（缺→零写）",
                       fix="给 --reason 「<为什么记录该门禁判定>」")
    root = _root(args)
    receipts = (root / "compat" / "gate-receipts").resolve()
    try:
        receipts.relative_to(root)
    except ValueError as exc:  # pragma: no cover - root 是 resolve 后的自身
        raise AppError("NF-CMPAT-006", message="回执目录不在 root 内", fix="检查 --root") from exc
    receipts.mkdir(parents=True, exist_ok=True)
    target = (receipts / (res["result_digest"][:16] + ".json")).resolve()
    target.relative_to(root)  # 路径包含性：只写 root/compat/gate-receipts/<digest16>.json
    receipt = {"schema": "nf-compat-gate-receipt/1", "result": res, "reason": args.reason.strip(),
               "by": getattr(args, "by", None), "at": getattr(args, "at", None)}
    write_json_atomic(target, receipt)
    gate = dict(res.get("gate") or {})
    gate.update({"recorded": True, "receipt_path": _rel(target, root)})
    out = dict(res)
    out["gate"] = gate
    return out


def cmd_load_gate(args) -> Outcome:
    mdoc, mlabel = _resolve_manifest(args)
    pdoc, plabel = _resolve_profile(args)
    try:
        res = compat.load_gate(mdoc, pdoc, manifest_path=mlabel, profile_path=plabel)
    except compat.CompatError as exc:
        raise _convert(exc) from exc
    if getattr(args, "record", False):
        res = _write_receipt(args, res)
    return Outcome(result=res, human="\n".join(_result_lines(res)))
