"""V7-43 生产证明 CLI：nf build-receipt generate|show|list|verify|render（纯 Python）。"""
from __future__ import annotations

from pathlib import Path

from .. import build_receipt as br
from ..errors import AppError
from .common import Outcome


def _explicit_root(args) -> Path | None:
    explicit = getattr(args, "root", None)
    return Path(explicit).expanduser().resolve() if explicit else None


def _human_for_verify(res: dict) -> str:
    c = res["counts"]
    head = ("build-receipt verify " + ("✓" if res["verified"] else "✗") + " · verified=" + str(res["verified"]).lower()
            + " · state=" + res["state"] + " · scope=" + res["scope"]["kind"]
            + " · receipts=" + str(c["receipts"]) + " · valid=" + str(c["valid"]) + " · invalid=" + str(c["invalid"])
            + " · stale=" + str(c["stale"]) + " · inputs=" + str(c["inputs"]) + " · outputs=" + str(c["outputs"])
            + " · steps=" + str(c["steps"]) + " · gates=" + str(c["gates"]) + " · issues=" + str(c["issues"]))
    lines = [head, "  checks: " + ", ".join(res["checks"])]
    for it in res["items"]:
        lines.append("  " + str(it["id"]) + " · " + it["receipt_path"] + " · state=" + it["state"]
                     + " · valid=" + str(it["valid"]).lower())
        for iss in it["issues"]:
            lines.append("    ! " + iss["code"] + " · " + iss["kind"] + " · path=" + iss["path"]
                         + ((" · file=" + iss["file"]) if iss.get("file") else "") + " — " + iss["message"])
    lines.append("receipt_digest=" + str(res["receipt_digest"]) + " · verify_digest=" + res["verify_digest"])
    return "\n".join(lines)


def cmd_generate(args) -> Outcome:
    root = _explicit_root(args) or br.default_root()
    res = br.generate(args.record, root, at=getattr(args, "at", None), by=getattr(args, "by", None),
                      out=getattr(args, "out", None))
    rec = res["receipt"]
    lines = [
        "build-receipt generate ✓ · " + rec["id"] + " · order=" + rec["order"]["id"]
        + " · inputs=" + str(len(rec["inputs"])) + " · steps=" + str(len(rec["steps"]))
        + " · outputs=" + str(len(rec["outputs"])) + " · gates=" + str(len(rec["gates"])),
        "  receipt_path=" + res["receipt_path"],
        "  receipt_digest=" + res["receipt_digest"],
        "  by=" + rec["by"] + " · created_at=" + rec["created_at"] + " · generator=" + rec["generator"]["name"] + "/" + rec["generator"]["version"],
    ]
    for e in rec["inputs"]:
        lines.append("  in  [" + e["role"] + "] " + e["path"] + " · bytes=" + str(e["bytes"]) + " · sha256=" + e["sha256"])
    lines.append("  lock " + rec["recipe_lock"]["id"] + " v" + rec["recipe_lock"]["version"] + " · digest=" + rec["recipe_lock"]["digest"])
    for s in rec["steps"]:
        lines.append("  step " + s["id"] + " · " + s["name"] + " · input_digest=" + s["input_digest"] + " · output_digest=" + s["output_digest"])
    for e in rec["outputs"]:
        lines.append("  out [" + e["role"] + "] " + e["path"] + " · bytes=" + str(e["bytes"]) + " · sha256=" + e["sha256"])
    for g in rec["gates"]:
        lines.append("  gate " + g["id"] + " · status=" + g["status"] + " · report_digest=" + g["report_digest"])
    lines.append("  human=" + rec["human"].split("\n", 1)[0].lstrip("# ") + "（nf build-receipt render 可读全文）")
    return Outcome(result=res, human="\n".join(lines))


def cmd_verify(args) -> Outcome:
    root = _explicit_root(args)
    res = br.verify(getattr(args, "receipt", None), root)
    if not res["verified"]:
        code = br._failure_code(res)
        first = br._first_issue(res)
        raise AppError(code, message=f"生产证明校验未通过（{res['state']}）：{first}",
                       path=(res["issues"][0]["path"] if res.get("issues") else None), result=res)
    return Outcome(result=res, human=_human_for_verify(res))


def cmd_show(args) -> Outcome:
    res = br.show(args.receipt, _explicit_root(args))
    receipt = res["receipt"]
    human = receipt["human"] + "\n\nreceipt_digest=" + res["receipt_digest"] + " · verified=true · state=current · show_digest=" + res["show_digest"]
    return Outcome(result=res, human=human)


def cmd_render(args) -> Outcome:
    res = br.render(args.receipt, _explicit_root(args), out=getattr(args, "out", None))
    human = res["text"] + "\n\nreceipt_digest=" + res["receipt_digest"]
    if res.get("out"):
        human += "\nrendered: " + res["out"]
    human += "\nrender_digest=" + res["render_digest"]
    return Outcome(result=res, human=human)


def cmd_list(args) -> Outcome:
    res = br.list_receipts(_explicit_root(args))
    c = res["counts"]
    lines = ["build-receipt list · receipts=" + str(c["receipts"]) + " · valid=" + str(c["valid"])
             + " · invalid=" + str(c["invalid"]) + " · stale=" + str(c["stale"])]
    for row in res["receipts"]:
        lines.append("  " + str(row["id"]) + " · state=" + row["state"] + " · order=" + str(row["order_id"])
                     + " · created_at=" + str(row["created_at"]) + " · by=" + str(row["by"]) + " · " + row["receipt_path"])
        for iss in row["issues"]:
            lines.append("    ! " + iss["code"] + " · " + iss["kind"] + " · path=" + iss["path"]
                         + ((" · file=" + iss["file"]) if iss.get("file") else "") + " — " + iss["message"])
    lines.append("list_digest=" + res["list_digest"])
    return Outcome(result=res, human="\n".join(lines))
