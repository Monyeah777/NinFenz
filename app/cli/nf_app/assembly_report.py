"""V7-50 装配说明报告（Assembly Explanation Report）：nf-assembly-report/1。

可选附随交付的装配与检查说明，由真实记录自动生成（不手写正文）：
  - 输入：读 V7-43 生产证明 nf-build-receipt/1（并跑其独立只读 verify，确认订单/输入/输出/做法锁/门报告当前一致）；
  - 做法锁：recipe_lock{id,version,digest,path,sha256,bytes}（来自证明）；
  - 已通过的门：只列 proof.gates 中、真实门报告 status=passed 且 report_digest 与报告原始字节一致的门；
  - 已知缺口：来自可选的真实缺口台账 nf-assembly-gaps/1（--gaps）；无台账 → gaps_state=not_recorded 且明确「未登记」，不假称全清；
  - 声明：optional=true、audit_certification=false、disclaimer「本报告为可选装配说明，不是审计或认证结论」。

可选附随：generate 默认 omit（可选、不主动附随）；--include 附着；--omit/--no-report 关闭（不报错、不阻交付）。
attach/omit 可重新附/关闭，并追加 attachment_history（prev_report_digest 链）后重算 report_digest。
verify 重读来源 receipt/gaps/门报告/实际文件并重算整份报告字段与 human：来源变/缺 → stale；报告/attached/历史/digest 被改 → invalid。

全部摘要是本地 canonical sha256 链（无签名/外部锚点）。所有写出文件 UTF-8 无 BOM + LF。
纯 Python CLI（app/cli/nf_app/assembly_report.py + commands/assembly_report_cmd.py），未接 MCP / Studio。
"""
from __future__ import annotations

import copy
import os
import re
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path, PurePosixPath
from typing import Any

from . import build_receipt as brc
from .canonical import CanonicalError, JsonParseError, canonical_bytes, digest, loads_strict, sha256_hex
from .errors import AppError
from .paths import schema_dir

REPORT_SCHEMA = "nf-assembly-report/1"
GAPS_SCHEMA = "nf-assembly-gaps/1"
GENERATE_SCHEMA = "nf-assembly-report-generate-result/1"
SHOW_SCHEMA = "nf-assembly-report-show/1"
LIST_SCHEMA = "nf-assembly-report-list/1"
VERIFY_SCHEMA = "nf-assembly-report-verify/1"
ATTACH_SCHEMA = "nf-assembly-report-attach-result/1"

REPORT_FILE = "nf-assembly-report.schema.json"
GAPS_FILE = "nf-assembly-gaps-ledger.schema.json"
GENERATE_FILE = "nf-assembly-report-generate-result.schema.json"
SHOW_FILE = "nf-assembly-report-show.schema.json"
LIST_FILE = "nf-assembly-report-list.schema.json"
VERIFY_FILE = "nf-assembly-report-verify.schema.json"
ATTACH_FILE = "nf-assembly-report-attach-result.schema.json"
SCHEMA_FILES = (REPORT_FILE, GAPS_FILE, GENERATE_FILE, SHOW_FILE, LIST_FILE, VERIFY_FILE, ATTACH_FILE)
SCHEMA_DIR_NAME = "assembly_report"
REPORTS_DIR = "assembly-reports"
GAPS_DIR = "assembly-gaps"
RECEIPTS_REL = "build-receipt/receipts"
DEFAULT_BY = "nf-assembly-report"
DEFAULT_OMIT_REASON = "not_included_by_default"
OMIT_COMMAND_REASON = "omitted_by_request"
DISCLAIMER = "本报告为可选装配说明，不是审计或认证结论。"
MAX_TEXT = 400

AT_RE = re.compile(
    r"^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,3})?(?:Z|[+-][0-9]{2}:[0-9]{2})$"
)


# --------------------------------------------------------------------------- errors / small helpers
def _err(code: str, message: str, *, path: str | None = None, result: Any = None):
    raise AppError(code, message=message, path=path, result=result)


def _now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _norm_at(at: Any) -> str:
    if at is None:
        return _now_iso()
    if not isinstance(at, str) or not AT_RE.fullmatch(at):
        _err("NF-ASR-001", f"--at/--by 时间必须是带时区 ISO8601（如 2026-12-19T12:30:00Z）：{at!r}")
    try:
        datetime.fromisoformat(at[:-1] + "+00:00" if at.endswith("Z") else at)
    except ValueError:
        _err("NF-ASR-001", f"不是真实存在的 ISO8601 时间：{at!r}")
    return at


def _norm_by(by: Any, default: str = DEFAULT_BY) -> str:
    if by is None:
        return default
    if not isinstance(by, str):
        _err("NF-ASR-001", f"--by 必须是非空名称（1..80 字符）：{by!r}")
    s = by.strip()
    if not (1 <= len(s) <= 80) or any(ord(ch) < 32 for ch in s):
        _err("NF-ASR-001", f"--by 必须是非空名称（1..80 字符，无控制字符）：{by!r}")
    return s


def _norm_deliverable(value: Any) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        _err("NF-ASR-001", f"--deliverable 必须是 1..120 字符的非空标识：{value!r}")
    s = value.strip()
    if not (1 <= len(s) <= 120) or any(ord(ch) < 32 for ch in s):
        _err("NF-ASR-001", f"--deliverable 必须是 1..120 字符的非空标识（无控制字符）：{value!r}")
    return s


def _norm_reason(reason: Any, default: str | None) -> str | None:
    if reason is None:
        return default
    if not isinstance(reason, str):
        _err("NF-ASR-001", f"--omit-reason/--reason 必须是 1..300 字符字符串：{reason!r}")
    s = reason.strip()
    if not (1 <= len(s) <= 300) or any(ord(ch) < 32 for ch in s):
        _err("NF-ASR-001", f"--omit-reason/--reason 必须是 1..300 字符且无控制字符：{reason!r}")
    return s


def default_root() -> Path:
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


def _root(root: Path | str | None) -> Path:
    return Path(root).expanduser().resolve() if root else default_root()


def _schema_path(file_name: str) -> Path:
    return schema_dir() / SCHEMA_DIR_NAME / file_name


@lru_cache(maxsize=None)
def _validator(file_name: str):
    import json

    from jsonschema import Draft202012Validator

    schema = json.loads(_schema_path(file_name).read_text(encoding="utf-8"))
    Draft202012Validator.check_schema(schema)
    return Draft202012Validator(schema)


def _fmt_err_path(err) -> str:
    parts = [str(x) for x in err.absolute_path]
    if not parts:
        return "/"
    return "/" + "/".join(parts)


def _schema_errors(file_name: str, obj: Any) -> list[dict]:
    errs = sorted(_validator(file_name).iter_errors(obj), key=lambda e: _fmt_err_path(e))
    return [{"path": _fmt_err_path(e), "message": str(e.message)[:MAX_TEXT]} for e in errs]


def _issue(lst: list[dict], code: str, kind: str, message: str, path: str | None = None, file: str | None = None) -> None:
    item: dict[str, Any] = {"code": code, "kind": kind, "message": message[:MAX_TEXT]}
    if path is not None:
        item["path"] = path
    if file is not None:
        item["file"] = file
    lst.append(item)


def _atomic_write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name("." + path.name + ".tmp-" + str(os.getpid()))
    try:
        with open(tmp, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            tmp.unlink()
        except OSError:
            pass
        raise


def _safe_join(rootp: Path, rel: Any) -> Path | None:
    if not isinstance(rel, str) or not rel or len(rel) > 400:
        return None
    if rel.startswith("/") or "\\" in rel or ":" in rel or "\x00" in rel:
        return None
    pp = PurePosixPath(rel)
    if pp.is_absolute() or not pp.parts or any(part in ("", ".", "..") for part in pp.parts):
        return None
    try:
        target = (rootp / Path(*pp.parts)).resolve()
        target.relative_to(rootp.resolve())
    except (ValueError, OSError):
        return None
    return target


def _rel_under(path: Path, rootp: Path) -> str | None:
    try:
        return path.resolve().relative_to(rootp.resolve()).as_posix()
    except (ValueError, OSError):
        return None



# --------------------------------------------------------------------------- locate helpers
def _locate_receipt(ref: Any, rootp: Path) -> tuple[Path, str]:
    if not isinstance(ref, str) or not ref.strip():
        _err("NF-ASR-001", "--receipt 必填：生产证明文件路径或 --root 下 build-receipt/receipts 的 brc id")
    p = Path(str(ref)).expanduser()
    rp: Path | None = None
    if p.is_file():
        rp = p.resolve()
    elif p.exists():
        _err("NF-ASR-002", f"生产证明不是普通文件：{p}", path=str(p))
    elif not p.is_absolute():
        s = str(ref).replace("\\", "/")
        pp = PurePosixPath(s)
        if ".." not in pp.parts:
            for cand in (rootp / RECEIPTS_REL / (s if s.endswith(".json") else s + ".json"), rootp / Path(*pp.parts)):
                if cand.is_file():
                    rp = cand.resolve()
                    break
    if rp is None:
        _err("NF-ASR-002", f"找不到生产证明：{ref}（既不是文件，也不是 --root 下 build-receipt/receipts 的 brc id）")
    rel = _rel_under(rp, rootp)
    if rel is None:
        _err("NF-ASR-001", f"生产证明必须位于 --root 内（报告记录相对来源路径）：{rp}", path=str(rp))
    return rp, rel


def _locate_ledger(ref: Any, rootp: Path) -> tuple[Path, str]:
    if not isinstance(ref, str) or not ref.strip():
        _err("NF-ASR-001", "--gaps 必须是非空路径或 --root 下 assembly-gaps 的台账 id")
    p = Path(str(ref)).expanduser()
    gp: Path | None = None
    if p.is_file():
        gp = p.resolve()
    elif p.exists():
        _err("NF-ASR-002", f"缺口台账不是普通文件：{p}", path=str(p))
    elif not p.is_absolute():
        s = str(ref).replace("\\", "/")
        pp = PurePosixPath(s)
        if ".." not in pp.parts:
            for cand in (rootp / GAPS_DIR / (s if s.endswith(".json") else s + ".json"), rootp / Path(*pp.parts)):
                if cand.is_file():
                    gp = cand.resolve()
                    break
    if gp is None:
        _err("NF-ASR-002", f"找不到缺口台账：{ref}（既不是文件，也不是 --root 下 {GAPS_DIR}/ 的台账）")
    rel = _rel_under(gp, rootp)
    if rel is None:
        _err("NF-ASR-001", f"缺口台账必须位于 --root 内（报告记录相对来源路径）：{gp}", path=str(gp))
    return gp, rel


def _locate_report(ref: Any, rootp: Path) -> Path:
    if not isinstance(ref, str) or not ref.strip():
        _err("NF-ASR-001", "REPORT 必填：装配说明报告文件路径或 --root 下 assembly-reports 的 asr_ id")
    p = Path(str(ref)).expanduser()
    rp: Path | None = None
    if p.is_file():
        rp = p.resolve()
    elif p.exists():
        _err("NF-ASR-002", f"装配说明报告不是普通文件：{p}", path=str(p))
    elif not p.is_absolute():
        s = str(ref).replace("\\", "/")
        pp = PurePosixPath(s)
        if ".." not in pp.parts:
            for cand in (rootp / REPORTS_DIR / (s if s.endswith(".json") else s + ".json"), rootp / Path(*pp.parts)):
                if cand.is_file():
                    rp = cand.resolve()
                    break
    if rp is None:
        _err("NF-ASR-002", f"找不到装配说明报告：{ref}（既不是文件，也不是 --root 下 {REPORTS_DIR}/ 的 asr_ id）")
    return rp


def _resolve_report_ref(ref: Any, root: Path | str | None) -> tuple[Path, Path]:
    if root is not None:
        rootp = _root(root)
        return _locate_report(ref, rootp), rootp
    p = Path(str(ref)).expanduser()
    if p.is_file():
        rp = p.resolve()
        parts = rp.parts
        for i in range(len(parts) - 2, 0, -1):
            if parts[i] == REPORTS_DIR:
                return rp, Path(*parts[:i])
        _err("NF-ASR-001", f"报告不在 <root>/{REPORTS_DIR}/ 下且未给 --root，无法推断根：{rp}")
    rootp = _root(None)
    return _locate_report(ref, rootp), rootp


# --------------------------------------------------------------------------- gaps ledger / derive
def _validate_ledger(raw: bytes, rel: str) -> dict:
    try:
        obj = loads_strict(raw)
    except (JsonParseError, CanonicalError, ValueError) as exc:
        _err("NF-ASR-003", f"缺口台账 JSON 不可解析（坏 JSON/重复键/浮点/BOM）：{exc}", path=rel)
    errs = _schema_errors(GAPS_FILE, obj)
    if errs:
        _err("NF-ASR-003", f"缺口台账不符合 {GAPS_SCHEMA}：{errs[0]['path']} {errs[0]['message']}", path=errs[0]["path"])
    base = {k: v for k, v in obj.items() if k != "ledger_digest"}
    if obj["ledger_digest"] != digest(base):
        _err("NF-ASR-003", "缺口台账 ledger_digest 不复算（台账被改动或损坏）", path=rel)
    seen: set[str] = set()
    for i, g in enumerate(obj["gaps"]):
        if g["id"] in seen:
            _err("NF-ASR-003", f"缺口台账条目 id 重复：{g['id']}", path=f"/gaps/{i}/id")
        seen.add(g["id"])
    return obj


def _gaps_note(state: str, n: int) -> str:
    if state == "not_recorded":
        return "未登记已知缺口台账：本报告无法确认是否存在已知缺口，不能据此声称没有已知缺口。"
    if n == 0:
        return "已登记缺口台账，当前登记 0 条已知缺口（仅表示台账未列出，不代表已独立验证无缺口）。"
    return "已登记缺口台账：逐条列出全部 " + str(n) + " 条已登记缺口（含 open / resolved 状态，不隐藏）。"


def _report_id(sources: dict, deliverable_id: str | None) -> str:
    r = sources["receipt"]
    g = sources.get("gaps_ledger")
    base = {
        "receipt": {"id": r["id"], "receipt_digest": r["receipt_digest"], "sha256": r["sha256"]},
        "gaps": None if g is None else {"id": g["id"], "ledger_digest": g["ledger_digest"], "sha256": g["sha256"]},
        "deliverable_id": deliverable_id,
    }
    return "asr_" + digest(base)[:16]


def _report_digest(doc: dict) -> str:
    return digest({k: v for k, v in doc.items() if k != "report_digest"})


def _derive_content(rootp: Path, receipt_obj: dict, receipt_rel: str, receipt_raw: bytes,
                    ledger_obj: dict | None, ledger_rel: str | None, ledger_raw: bytes | None,
                    at_s: str, by_s: str, deliverable_id: str | None) -> dict:
    """由真实记录（已校验的 V7-43 receipt、真实门报告文件、可选缺口台账）确定性派生报告内容字段。

    不读用户手写 summary；不编造输入/做法锁/门/缺口。本函数不含 attached/history/human/report_digest。
    """
    sources: dict[str, Any] = {
        "receipt": {
            "id": receipt_obj["id"],
            "receipt_digest": receipt_obj["receipt_digest"],
            "path": receipt_rel,
            "sha256": sha256_hex(receipt_raw),
            "bytes": len(receipt_raw),
        }
    }
    if ledger_obj is not None and ledger_rel is not None and ledger_raw is not None:
        sources["gaps_ledger"] = {
            "id": ledger_obj["id"],
            "ledger_digest": ledger_obj["ledger_digest"],
            "path": ledger_rel,
            "sha256": sha256_hex(ledger_raw),
            "bytes": len(ledger_raw),
        }
    inputs = [copy.deepcopy(e) for e in receipt_obj["inputs"]]
    recipe_lock = copy.deepcopy(receipt_obj["recipe_lock"])
    steps = [copy.deepcopy(s) for s in receipt_obj["steps"]]
    # 已通过的门：只来自真实门报告且 status=passed；报告原始字节须与证明 report_digest 一致。
    gates_passed: list[dict] = []
    for gt in receipt_obj["gates"]:
        gabs = _safe_join(rootp, gt["path"])
        if gabs is None or not gabs.is_file():
            _err("NF-ASR-004", f"门报告缺失或路径非法：{gt['path']}", path=gt["path"])
        graw = gabs.read_bytes()
        gsha = sha256_hex(graw)
        if gsha != gt["report_digest"] or len(graw) != gt["bytes"]:
            _err("NF-ASR-004", f"门报告 {gt['id']} 字节已变：证明记录 {gt['report_digest']}，当前 {gsha}；拒绝按旧记录生成", path=gt["path"])
        try:
            gobj = loads_strict(graw)
        except (JsonParseError, CanonicalError, ValueError) as exc:
            _err("NF-ASR-003", f"门报告 {gt['id']} JSON 不可解析：{exc}", path=gt["path"])
        if not isinstance(gobj, dict) or gobj.get("status") != "passed":
            _err("NF-ASR-005", f"门 {gt['id']} 真实门报告 status={gobj.get('status') if isinstance(gobj, dict) else None!r}，不是 passed；不写入 gates_passed", path=gt["path"])
        gbase = {k: v for k, v in gobj.items() if k != "gate_digest"}
        if gobj.get("gate_digest") != digest(gbase) or gobj.get("id") != gt["id"]:
            _err("NF-ASR-003", f"门报告 {gt['id']} gate_digest/id 不复算或不符；拒绝写入报告", path=gt["path"])
        gates_passed.append({
            "id": gt["id"],
            "status": "passed",
            "report_digest": gsha,
            "path": gt["path"],
            "bytes": len(graw),
            "rule": gobj["rule"],
            "summary": gobj["summary"],
            "at": gobj["at"],
            "by": gobj["by"],
        })
    known_gaps: list[dict] = []
    if ledger_obj is not None:
        for g in ledger_obj["gaps"]:
            item = {"id": g["id"], "kind": g["kind"], "status": g["status"], "summary": g["summary"]}
            if "detail" in g:
                item["detail"] = g["detail"]
            known_gaps.append(item)
    gaps_state = "recorded" if ledger_obj is not None else "not_recorded"
    open_n = sum(1 for g in known_gaps if g["status"] == "open")
    rid = _report_id(sources, deliverable_id)
    content: dict[str, Any] = {
        "schema": REPORT_SCHEMA,
        "id": rid,
        "order_id": receipt_obj["order"]["id"],
    }
    if deliverable_id is not None:
        content["deliverable_id"] = deliverable_id
    content.update({
        "generated_at": at_s,
        "by": by_s,
        "optional": True,
        "audit_certification": False,
        "disclaimer": DISCLAIMER,
        "sources": sources,
        "inputs": inputs,
        "recipe_lock": recipe_lock,
        "steps": steps,
        "gates_passed": gates_passed,
        "gaps_state": gaps_state,
        "gaps_note": _gaps_note(gaps_state, len(known_gaps)),
        "known_gaps": known_gaps,
        "counts": {
            "inputs": len(inputs),
            "steps": len(steps),
            "gates_passed": len(gates_passed),
            "known_gaps": len(known_gaps),
            "known_gaps_open": open_n,
        },
    })
    return content


# --------------------------------------------------------------------------- human readable
def render_report(doc: dict) -> str:
    """由报告字段确定性生成可读 Markdown 说明（LF、无平台相关字符）。"""
    L: list[str] = []
    L.append("# 装配说明报告 · " + str(doc.get("order_id", "")))
    L.append("")
    L.append("> " + str(doc.get("disclaimer", DISCLAIMER)))
    L.append("")
    L.append("- 报告 id：" + str(doc.get("id")))
    L.append("- 格式：" + str(doc.get("schema")))
    L.append("- 生成时间：" + str(doc.get("generated_at")))
    L.append("- 生成者：" + str(doc.get("by")))
    L.append("- 订单：" + str(doc.get("order_id")))
    if doc.get("deliverable_id"):
        L.append("- 交付物：" + str(doc.get("deliverable_id")))
    L.append("- 性质：可选装配说明（optional=true）；audit_certification=false；不是审计或认证结论")
    L.append("")
    L.append("## 来源记录")
    s = doc.get("sources", {})
    r = s.get("receipt", {})
    L.append("- 生产证明：" + str(r.get("id")) + " · receipt_digest=" + str(r.get("receipt_digest")))
    L.append("  - 文件：" + str(r.get("path")) + " · bytes " + str(r.get("bytes")) + " · sha256 " + str(r.get("sha256")))
    g = s.get("gaps_ledger")
    if g:
        L.append("- 已知缺口台账：" + str(g.get("id")) + " · ledger_digest=" + str(g.get("ledger_digest")))
        L.append("  - 文件：" + str(g.get("path")) + " · bytes " + str(g.get("bytes")) + " · sha256 " + str(g.get("sha256")))
    else:
        L.append("- 已知缺口台账：未登记（not_recorded）")
    L.append("")
    inputs = doc.get("inputs", [])
    L.append("## 输入（" + str(len(inputs)) + "）")
    for i, e in enumerate(inputs, 1):
        L.append(str(i) + ". [" + str(e["role"]) + "] " + str(e["path"]) + " · bytes " + str(e["bytes"]))
        L.append("   - sha256: " + str(e["sha256"]))
    L.append("")
    rl = doc.get("recipe_lock", {})
    L.append("## 做法锁（recipe lock）")
    L.append("- 做法 id：" + str(rl.get("id")) + " · version " + str(rl.get("version")))
    L.append("- 锁 digest：" + str(rl.get("digest")))
    L.append("- 锁文件：" + str(rl.get("path")) + " · bytes " + str(rl.get("bytes")) + " · sha256 " + str(rl.get("sha256")))
    L.append("")
    steps = doc.get("steps", [])
    L.append("## 步骤（" + str(len(steps)) + "）")
    for st in steps:
        head = str(st["seq"]) + ". " + str(st["id"]) + " · " + str(st["name"])
        if st.get("tool"):
            head += " · tool=" + str(st["tool"])
        L.append(head)
        L.append("   - input_digest: " + str(st["input_digest"]))
        L.append("   - output_digest: " + str(st["output_digest"]))
        if st.get("params_digest"):
            L.append("   - params_digest: " + str(st["params_digest"]))
        L.append("   - inputs: " + ", ".join(str(x) for x in st["inputs"]))
        L.append("   - outputs: " + ", ".join(str(x) for x in st["outputs"]))
    L.append("")
    gates = doc.get("gates_passed", [])
    L.append("## 已通过的门（" + str(len(gates)) + "）")
    L.append("- 仅列出来自真实门报告且 status=passed 的门；未通过的门不会出现在此列表。")
    for gt in gates:
        L.append("- " + str(gt["id"]) + " · passed · rule=" + str(gt["rule"]) + " · at=" + str(gt["at"]) + " · by=" + str(gt["by"]))
        L.append("  - summary：" + str(gt["summary"]))
        L.append("  - report_digest：" + str(gt["report_digest"]) + " · 报告 " + str(gt["path"]) + " · bytes " + str(gt["bytes"]))
    L.append("")
    kg = doc.get("known_gaps", [])
    L.append("## 已知缺口（" + str(len(kg)) + "）")
    L.append("- " + str(doc.get("gaps_note", "")))
    for gp in kg:
        L.append("- [" + str(gp["status"]) + "/" + str(gp["kind"]) + "] " + str(gp["id"]) + "：" + str(gp["summary"]))
        if gp.get("detail"):
            L.append("  - " + str(gp["detail"]))
    L.append("")
    L.append("## 附随状态")
    if doc.get("attached"):
        L.append("- 已附加到交付（attached=true，attach_policy=include）。")
    else:
        L.append("- 未附加到交付（attached=false，attach_policy=omit，omit_reason=" + str(doc.get("omit_reason", "")) + "）；关闭此可选说明不影响交付。")
    hist = doc.get("attachment_history", [])
    L.append("- 附随历史（" + str(len(hist)) + " 条）：")
    for h in hist:
        s2 = "  " + str(h["seq"]) + ". " + str(h["action"]) + " · attached=" + ("true" if h["attached"] else "false") + " · at=" + str(h["at"]) + " · by=" + str(h["by"])
        if h.get("reason"):
            s2 += " · reason=" + str(h["reason"])
        L.append(s2)
    L.append("")
    L.append("## 说明")
    L.append("- 本报告由真实记录自动生成（V7-43 生产证明 / 真实门报告 / 缺口台账），正文不是手写内容。")
    L.append("- 本报告是可选装配说明，不是审计或认证结论，不构成审计或认证声明。")
    L.append("- 摘要为本地 canonical sha256 链（report_digest），无密码学签名或外部锚点。")
    L.append("- 校验：nf assembly-report verify --report <报告> --root <根>")
    return "\n".join(L)


# --------------------------------------------------------------------------- attachment state / history
def _state_digest(doc: dict, upto: int) -> str:
    """重放 attachment_history 前 upto 条后的「状态摘要」= 该时刻的 report_digest。"""
    hist = doc["attachment_history"][:upto]
    d = {k: v for k, v in doc.items() if k not in ("report_digest", "human")}
    d["attachment_history"] = copy.deepcopy(hist)
    e = hist[upto - 1]
    d["attached"] = e["attached"]
    d["attach_policy"] = "include" if e["attached"] else "omit"
    if e["attached"]:
        d.pop("omit_reason", None)
    else:
        d["omit_reason"] = e.get("reason", "")
    d["human"] = render_report(d)
    return digest(d)


def _check_attachment(doc: dict, issues: list[dict]) -> None:
    def add(code: str, message: str, path: str) -> None:
        _issue(issues, code, "integrity", message, path)

    hist = doc["attachment_history"]
    if not hist:
        add("attachment_history_empty", "attachment_history 不能为空", "/attachment_history")
        return
    for k, e in enumerate(hist):
        if e["seq"] != k + 1:
            add("attachment_history_seq_invalid", f"history seq 应为 {k + 1}，实际 {e['seq']}", f"/attachment_history/{k}/seq")
        if k == 0:
            if e["action"] not in ("include", "omit"):
                add("attachment_history_action_invalid", "首条历史 action 必须是 include|omit", f"/attachment_history/{k}/action")
            if e["prev_report_digest"] is not None:
                add("attachment_history_prev_mismatch", "首条历史 prev_report_digest 必须为 null", f"/attachment_history/{k}/prev_report_digest")
        else:
            if e["action"] not in ("attach", "omit"):
                add("attachment_history_action_invalid", "后续历史 action 必须是 attach|omit", f"/attachment_history/{k}/action")
            try:
                exp = _state_digest(doc, k)
            except Exception:
                exp = None
            if e["prev_report_digest"] != exp:
                add("attachment_history_prev_mismatch", f"history[{k}].prev_report_digest 与上一状态复算不符", f"/attachment_history/{k}/prev_report_digest")
        if e["action"] == "omit" and not e.get("reason"):
            add("attachment_history_reason_missing", "omit 历史必须记录 reason", f"/attachment_history/{k}/reason")
    last = hist[-1]
    if doc["attached"] != last["attached"]:
        add("attached_state_mismatch", "顶层 attached 与最后一条附随历史不一致", "/attached")
    if last["attached"]:
        if doc.get("attach_policy") != "include":
            add("attach_policy_mismatch", "attached=true 时 attach_policy 必须为 include", "/attach_policy")
        if "omit_reason" in doc:
            add("omit_reason_unexpected", "attached=true 时不应有 omit_reason", "/omit_reason")
    else:
        if doc.get("attach_policy") != "omit":
            add("attach_policy_mismatch", "attached=false 时 attach_policy 必须为 omit", "/attach_policy")
        if doc.get("omit_reason") != last.get("reason"):
            add("omit_reason_mismatch", "顶层 omit_reason 与最后一条 omit 历史 reason 不一致", "/omit_reason")


# --------------------------------------------------------------------------- generate
def _first_issue_of(result: dict) -> str:
    if result.get("items"):
        for it in result["items"]:
            if it.get("issues"):
                i = it["issues"][0]
                return i["code"] + " path=" + str(i.get("path", "/")) + (" file=" + i["file"] if i.get("file") else "") + " — " + i["message"]
    if result.get("issues"):
        i = result["issues"][0]
        return i["code"] + " path=" + str(i.get("path", "/")) + (" file=" + i["file"] if i.get("file") else "") + " — " + i["message"]
    return "unknown"


def generate(receipt_ref: Any, *, root: Path | str | None = None, gaps: Any = None, deliverable: Any = None,
             by: Any = None, at: Any = None, include: bool | None = None, omit_reason: Any = None) -> dict:
    """由真实 V7-43 生产证明 + 真实门报告 + 可选真实缺口台账生成 nf-assembly-report/1。

    include: True=--include 附着；False=--omit/--no-report 关闭；None=默认（可选说明默认不附随，attached=false）。
    """
    rootp = _root(root)
    at_s = _norm_at(at)
    by_s = _norm_by(by)
    deliv = _norm_deliverable(deliverable)
    if include is not None and not isinstance(include, bool):
        _err("NF-ASR-001", f"include 必须是布尔或 None：{include!r}")
    attached = bool(include) if include is not None else False
    if attached:
        if omit_reason is not None:
            _err("NF-ASR-001", "--include 不能同时给 --omit-reason")
        reason: str | None = None
    else:
        reason = _norm_reason(omit_reason, DEFAULT_OMIT_REASON)
    rp, rrel = _locate_receipt(receipt_ref, rootp)
    try:
        raw = rp.read_bytes()
    except OSError as exc:
        _err("NF-ASR-002", f"生产证明读取失败：{exc}", path=str(rp))
    # 先跑 V7-43 独立只读校验（真实 order/inputs/outputs/lock/gate 报告/受控目录集合全部当期一致），拒绝按 stale 记录编造
    try:
        vres = brc.verify(str(rp), root=str(rootp))
    except AppError as exc:
        code = "NF-ASR-004" if exc.code in ("NF-BRC-002", "NF-BRC-004") else "NF-ASR-003"
        raise AppError(code, message="生产证明源不可用：" + str(exc.message), fix=exc.fix, path=exc.path) from exc
    if vres["state"] == "invalid":
        _err("NF-ASR-003", "生产证明源校验未通过（invalid，tampered）：" + _first_issue_of(vres), path=str(rp))
    if vres["state"] != "current":
        _err("NF-ASR-004", "生产证明源已 stale（实际文件或记录已变）：" + _first_issue_of(vres), path=str(rp))
    try:
        rec = loads_strict(raw)
    except (JsonParseError, CanonicalError, ValueError) as exc:
        _err("NF-ASR-003", f"生产证明 JSON 不可解析：{exc}", path=str(rp))
    ledger_obj: dict | None = None
    ledger_rel: str | None = None
    ledger_raw: bytes | None = None
    if gaps is not None:
        gp, ledger_rel = _locate_ledger(gaps, rootp)
        try:
            ledger_raw = gp.read_bytes()
        except OSError as exc:
            _err("NF-ASR-002", f"缺口台账读取失败：{exc}", path=str(gp))
        ledger_obj = _validate_ledger(ledger_raw, ledger_rel)
    content = _derive_content(rootp, rec, rrel, raw, ledger_obj, ledger_rel, ledger_raw, at_s, by_s, deliv)
    content["attached"] = attached
    content["attach_policy"] = "include" if attached else "omit"
    entry: dict[str, Any] = {"seq": 1, "action": "include" if attached else "omit", "attached": attached,
                             "at": at_s, "by": by_s, "prev_report_digest": None}
    if attached:
        content.pop("omit_reason", None)
    else:
        content["omit_reason"] = reason
        entry["reason"] = reason
    content["attachment_history"] = [entry]
    content["human"] = render_report(content)
    content["report_digest"] = _report_digest(content)
    errs = _schema_errors(REPORT_FILE, content)
    if errs:
        _err("NF-ASR-001", f"生成的报告不符合 {REPORT_SCHEMA}（实现缺陷）：{errs[0]['path']} {errs[0]['message']}")
    out_path = rootp / REPORTS_DIR / (content["id"] + ".json")
    data = canonical_bytes(content) + b"\n"
    changed = True
    if out_path.exists():
        if not out_path.is_file():
            _err("NF-ASR-005", f"报告路径不是普通文件：{out_path}", path=str(out_path))
        old = out_path.read_bytes()
        if old == data:
            changed = False
        else:
            _err("NF-ASR-005", "同 id 报告已存在且内容不同，拒绝覆盖（附随状态用 attach/omit 修改；不手改旧报告）；"
                              "如需另一份报告请改变 --deliverable / --gaps / --at / --by", path=str(out_path))
    if changed:
        _atomic_write(out_path, data)
    res: dict[str, Any] = {"schema": GENERATE_SCHEMA, "action": "generated" if changed else "unchanged",
                           "changed": changed, "report_path": str(out_path), "id": content["id"],
                           "report_digest": content["report_digest"], "attached": content["attached"]}
    if not attached:
        res["omit_reason"] = reason
    res["report"] = content
    res["result_digest"] = digest({k: v for k, v in res.items() if k != "result_digest"})
    return res


# --------------------------------------------------------------------------- inspect / verify
def _inspect(rootp: Path, path: Path) -> dict:
    issues: list[dict] = []
    raw: bytes | None = None
    doc: Any = None

    def add(code: str, kind: str, message: str, ipath: str | None = None, file: str | None = None) -> None:
        _issue(issues, code, kind, message, ipath, file)

    def finish() -> dict:
        st = "invalid" if any(i["kind"] == "integrity" for i in issues) else ("stale" if issues else "current")
        d = doc if isinstance(doc, dict) else {}
        return {"kind": "assembly_report", "report_path": str(path),
                "id": d.get("id") if isinstance(d.get("id"), str) else None,
                "state": st, "valid": st == "current",
                "report_digest": d.get("report_digest") if isinstance(d.get("report_digest"), str) else None,
                "attached": d.get("attached") if isinstance(d.get("attached"), bool) else None,
                "order_id": d.get("order_id") if isinstance(d.get("order_id"), str) else None,
                "issues": issues}

    try:
        raw = path.read_bytes()
    except OSError as exc:
        add("report_unreadable", "integrity", f"报告不可读：{exc}", "/")
        return finish()
    try:
        obj = loads_strict(raw)
    except (JsonParseError, CanonicalError, ValueError) as exc:
        add("report_unparseable", "integrity", f"报告 JSON 不可解析（坏 JSON/重复键/浮点/BOM）：{exc}", "/")
        return finish()
    if not isinstance(obj, dict):
        add("report_unparseable", "integrity", "报告顶层不是对象", "/")
        return finish()
    doc = obj
    errs = _schema_errors(REPORT_FILE, obj)
    if errs:
        for e in errs[:30]:
            add("report_schema_invalid", "integrity", f"报告不符合 {REPORT_SCHEMA}：{e['path']} {e['message']}", e["path"])
        return finish()
    if raw != canonical_bytes(obj) + b"\n":
        add("report_not_canonical", "integrity", "报告不是 canonical JSON + LF（被改写/损坏）", "/")
    exp_dg = digest({k: v for k, v in obj.items() if k != "report_digest"})
    if obj["report_digest"] != exp_dg:
        add("report_digest_mismatch", "integrity",
            f"report_digest 不复算（报告被改动或损坏）：记录 {obj['report_digest']} != 当前 {exp_dg}", "/report_digest")
    if path.stem != obj["id"]:
        add("report_filename_mismatch", "integrity", f"报告文件名 {path.name} 与 id={obj['id']} 不符", "/id", path.name)
    _check_attachment(obj, issues)
    try:
        exp_id = _report_id(obj["sources"], obj.get("deliverable_id"))
    except Exception:
        exp_id = None
    if exp_id is not None and obj["id"] != exp_id:
        add("report_id_mismatch", "integrity", f"报告 id={obj['id']} 与来源记录派生 id={exp_id} 不符", "/id")
    # ---- 来源当前性：receipt / gaps ledger / 门报告原始字节
    fresh = True
    src = obj["sources"]
    rref = src["receipt"]
    rp = _safe_join(rootp, rref["path"])
    receipt_raw: bytes | None = None
    receipt_obj: Any = None
    if rp is None:
        add("source_receipt_path_invalid", "integrity", f"receipt 路径非法或越界：{rref['path']!r}", "/sources/receipt/path", rref["path"])
        fresh = False
    elif not rp.is_file():
        add("source_receipt_missing", "stale", f"来源生产证明不存在：{rref['path']}", "/sources/receipt/path", rref["path"])
        fresh = False
    else:
        try:
            receipt_raw = rp.read_bytes()
        except OSError as exc:
            add("source_receipt_unreadable", "stale", f"来源生产证明不可读：{exc}", "/sources/receipt/path", rref["path"])
            fresh = False
        else:
            rsha = sha256_hex(receipt_raw)
            if rsha != rref["sha256"] or len(receipt_raw) != rref["bytes"]:
                add("source_receipt_changed", "stale",
                    f"来源生产证明字节已变：记录 sha256={rref['sha256']} bytes={rref['bytes']}，当前 sha256={rsha} bytes={len(receipt_raw)}",
                    "/sources/receipt/sha256", rref["path"])
                fresh = False
            try:
                receipt_obj = loads_strict(receipt_raw)
            except (JsonParseError, CanonicalError, ValueError) as exc:
                add("source_receipt_unparseable", "integrity", f"来源生产证明 JSON 不可解析：{exc}", "/sources/receipt/path", rref["path"])
                fresh = False
    g = src.get("gaps_ledger")
    ledger_obj: dict | None = None
    ledger_raw: bytes | None = None
    ledger_rel: str | None = None
    if g is not None:
        ledger_rel = g["path"]
        gp = _safe_join(rootp, ledger_rel)
        if gp is None:
            add("gaps_ledger_path_invalid", "integrity", f"缺口台账路径非法或越界：{ledger_rel!r}", "/sources/gaps_ledger/path", ledger_rel)
            fresh = False
        elif not gp.is_file():
            add("gaps_ledger_missing", "stale", f"来源缺口台账不存在：{ledger_rel}", "/sources/gaps_ledger/path", ledger_rel)
            fresh = False
        else:
            try:
                ledger_raw = gp.read_bytes()
            except OSError as exc:
                add("gaps_ledger_unreadable", "stale", f"来源缺口台账不可读：{exc}", "/sources/gaps_ledger/path", ledger_rel)
                fresh = False
            else:
                lsha = sha256_hex(ledger_raw)
                if lsha != g["sha256"] or len(ledger_raw) != g["bytes"]:
                    add("gaps_ledger_changed", "stale",
                        f"来源缺口台账字节已变：记录 sha256={g['sha256']} bytes={g['bytes']}，当前 sha256={lsha} bytes={len(ledger_raw)}",
                        "/sources/gaps_ledger/sha256", ledger_rel)
                    fresh = False
                else:
                    try:
                        ledger_obj = _validate_ledger(ledger_raw, ledger_rel)
                    except AppError as exc:
                        add("gaps_ledger_invalid", "integrity", "来源缺口台账无效：" + str(exc.message), "/sources/gaps_ledger", ledger_rel)
                        fresh = False
    for i, gt in enumerate(obj["gates_passed"]):
        gp2 = _safe_join(rootp, gt["path"])
        if gp2 is None:
            add("gate_report_path_invalid", "integrity", f"门报告路径非法或越界：{gt['path']!r}", f"/gates_passed/{i}/path", gt["path"])
            fresh = False
        elif not gp2.is_file():
            add("gate_report_missing", "stale", f"门报告不存在：{gt['path']}", f"/gates_passed/{i}/path", gt["path"])
            fresh = False
        else:
            try:
                graw = gp2.read_bytes()
            except OSError as exc:
                add("gate_report_unreadable", "stale", f"门报告不可读：{exc}", f"/gates_passed/{i}/path", gt["path"])
                fresh = False
            else:
                if sha256_hex(graw) != gt["report_digest"] or len(graw) != gt["bytes"]:
                    add("gate_report_changed", "stale",
                        f"门报告 {gt['id']} 字节已变：记录 {gt['report_digest']}，当前 {sha256_hex(graw)}",
                        f"/gates_passed/{i}/report_digest", gt["path"])
                    fresh = False
    # ---- V7-43 独立只读校验（实际 order/inputs/outputs/recipe lock/gate 报告/受控目录集合）
    if fresh and receipt_obj is not None and receipt_raw is not None and rp is not None:
        vres: dict | None = None
        try:
            vres = brc.verify(str(rp), root=str(rootp))
        except AppError as exc:
            add("source_receipt_unverifiable", "stale", "重读生产证明失败：" + str(exc.message), "/sources/receipt/path", rref["path"])
            fresh = False
        if vres is not None:
            if vres["state"] == "invalid":
                add("source_receipt_invalid", "integrity", "生产证明未通过 V7-43 校验（invalid）：" + _first_issue_of(vres), "/sources/receipt/path", rref["path"])
                fresh = False
            elif vres["state"] != "current":
                add("source_receipt_stale", "stale", "生产证明或其实际记录文件已 stale：" + _first_issue_of(vres), "/sources/receipt/path", rref["path"])
                fresh = False
    # ---- 来源都新鲜时：由当前记录重算整份报告逐字段比对（被改或非由记录生成 → invalid）
    if fresh and isinstance(receipt_obj, dict) and receipt_raw is not None:
        try:
            expected = _derive_content(rootp, receipt_obj, rref["path"], receipt_raw, ledger_obj, ledger_rel, ledger_raw,
                                       obj["generated_at"], obj["by"], obj.get("deliverable_id"))
        except AppError as exc:
            kind = "stale" if exc.code == "NF-ASR-004" else ("integrity" if exc.code in ("NF-ASR-003", "NF-ASR-005") else "integrity")
            add("report_recompute_failed", kind, "无法从当前记录重算报告：" + str(exc.message), "/")
        except Exception as exc:  # pragma: no cover - defensive
            add("report_recompute_failed", "integrity", "重算报告异常：" + str(exc), "/")
        else:
            for k in ("schema", "id", "order_id", "generated_at", "by", "optional", "audit_certification",
                      "disclaimer", "sources", "inputs", "recipe_lock", "steps", "gates_passed",
                      "gaps_state", "gaps_note", "known_gaps", "counts"):
                if obj.get(k) != expected.get(k):
                    add("report_recompute_mismatch", "integrity",
                        f"报告字段 /{k} 与当前记录重算不一致（被改或非由记录生成）", "/" + k)
            if obj.get("deliverable_id") != expected.get("deliverable_id"):
                add("report_recompute_mismatch", "integrity", "报告字段 /deliverable_id 与当前记录重算不一致", "/deliverable_id")
            expected_doc = {k: v for k, v in obj.items() if k not in ("human", "report_digest")}
            expected_doc.update(expected)
            expected_doc["human"] = render_report(expected_doc)
            if obj["human"] != expected_doc["human"]:
                add("human_recompute_mismatch", "integrity", "human 可读说明与报告字段的确定性 render 不一致（被改或损坏）", "/human")
    return finish()


def failure_code(doc: dict) -> str | None:
    if doc.get("state") == "invalid":
        return "NF-ASR-003"
    if doc.get("state") == "stale":
        return "NF-ASR-004"
    return None


def first_problem(doc: dict) -> str:
    for e in doc.get("items", []) or []:
        if e.get("issues"):
            return str(e["issues"][0]["message"])
    if doc.get("issues"):
        return str(doc["issues"][0]["message"])
    return "校验未通过"


def verify(target: Any = None, *, root: Path | str | None = None) -> dict:
    """独立只读校验：重读来源 receipt/gaps/门报告/实际文件并重算整份报告与 report_digest。"""
    items: list[dict] = []
    if target is not None and isinstance(target, str) and target.strip():
        rp, rootp = _resolve_report_ref(target, root)
        if not rp.is_file():
            _err("NF-ASR-002", f"装配说明报告不存在：{target}", path=str(rp))
        scope = {"kind": "report", "report": str(rp)}
        items.append(_inspect(rootp, rp))
    else:
        rootp = _root(root)
        scope = {"kind": "root", "report": None}
        d = rootp / REPORTS_DIR
        if d.is_dir():
            for p in sorted(d.glob("*.json")):
                if p.is_file():
                    items.append(_inspect(rootp, p.resolve()))
    counts = {"reports": len(items), "current": 0, "invalid": 0, "stale": 0,
              "issues": sum(len(i["issues"]) for i in items)}
    for it in items:
        counts[it["state"]] += 1
    if counts["invalid"]:
        state = "invalid"
    elif counts["stale"]:
        state = "stale"
    else:
        state = "current"
    res: dict[str, Any] = {"schema": VERIFY_SCHEMA, "scope": scope, "root": str(rootp),
                           "verified": state == "current", "state": state, "counts": counts, "items": items}
    res["verify_digest"] = digest(res)
    return res


def show_report(ref: Any, *, root: Path | str | None = None) -> dict:
    rp, rootp = _resolve_report_ref(ref, root)
    if not rp.is_file():
        _err("NF-ASR-002", f"装配说明报告不存在：{ref}", path=str(rp))
    entry = _inspect(rootp, rp)
    try:
        doc = loads_strict(rp.read_bytes())
    except Exception:
        doc = None
    human = doc.get("human") if isinstance(doc, dict) and isinstance(doc.get("human"), str) else ""
    res: dict[str, Any] = {"schema": SHOW_SCHEMA, "report_path": str(rp), "root": str(rootp),
                           "state": entry["state"], "verified": entry["valid"], "id": entry["id"],
                           "report_digest": entry["report_digest"], "attached": entry["attached"],
                           "issues": entry["issues"], "human": human}
    res["show_digest"] = digest(res)
    return res


def list_reports(root: Path | str | None = None) -> dict:
    rootp = _root(root)
    d = rootp / REPORTS_DIR
    files = sorted(p for p in d.glob("*.json") if p.is_file()) if d.is_dir() else []
    rows: list[dict] = []
    for p in files:
        entry = _inspect(rootp, p.resolve())
        try:
            doc = loads_strict(p.read_bytes())
        except Exception:
            doc = None
        omit_reason = doc.get("omit_reason") if isinstance(doc, dict) and isinstance(doc.get("omit_reason"), str) else None
        rows.append({"report_path": str(p.resolve()), "id": entry["id"], "state": entry["state"],
                     "valid": entry["valid"], "report_digest": entry["report_digest"],
                     "attached": entry["attached"], "order_id": entry["order_id"],
                     "omit_reason": omit_reason, "issue_codes": [i["code"] for i in entry["issues"]]})
    counts = {"reports": len(rows), "current": sum(1 for r in rows if r["state"] == "current"),
              "invalid": sum(1 for r in rows if r["state"] == "invalid"),
              "stale": sum(1 for r in rows if r["state"] == "stale"),
              "attached": sum(1 for r in rows if r["attached"] is True),
              "omitted": sum(1 for r in rows if r["attached"] is False)}
    res: dict[str, Any] = {"schema": LIST_SCHEMA, "root": str(rootp), "reports": rows, "counts": counts}
    res["list_digest"] = digest(res)
    return res


# --------------------------------------------------------------------------- attach / omit
def _change_attachment(ref: Any, *, root: Path | str | None, attach: bool, by: Any = None, at: Any = None,
                       reason: Any = None) -> dict:
    rp, rootp = _resolve_report_ref(ref, root)
    by_s = _norm_by(by)
    at_s = _norm_at(at)
    if attach:
        reason_s = _norm_reason(reason, None)
    else:
        reason_s = _norm_reason(reason, OMIT_COMMAND_REASON)
    if not rp.is_file():
        _err("NF-ASR-002", f"装配说明报告不存在：{ref}", path=str(rp))
    entry = _inspect(rootp, rp)
    if entry["state"] == "invalid":
        _err("NF-ASR-003", "装配说明报告被篡改/无效，拒绝 attach/omit（零写）：" + _first_issue_of({"items": [entry]}), path=str(rp))
    if entry["state"] == "stale":
        _err("NF-ASR-004", "装配说明报告已 stale（来源记录已变），拒绝 attach/omit（零写）：" + _first_issue_of({"items": [entry]}), path=str(rp))
    try:
        doc = loads_strict(rp.read_bytes())
    except (JsonParseError, CanonicalError, ValueError) as exc:  # pragma: no cover - inspect 已保证
        _err("NF-ASR-003", f"报告 JSON 不可解析：{exc}", path=str(rp))
    prev_dg = doc["report_digest"]
    action = "attach" if attach else "omit"
    if doc["attached"] == attach:
        res: dict[str, Any] = {"schema": ATTACH_SCHEMA, "action": action, "changed": False, "report_path": str(rp),
                               "id": doc["id"], "report_digest": prev_dg, "prev_report_digest": prev_dg,
                               "attached": doc["attached"]}
        if not attach:
            res["omit_reason"] = doc.get("omit_reason", "")
        res["report"] = doc
        res["result_digest"] = digest({k: v for k, v in res.items() if k != "result_digest"})
        return res
    new = copy.deepcopy(doc)
    new.pop("report_digest", None)
    new.pop("human", None)
    hist = new["attachment_history"]
    e: dict[str, Any] = {"seq": len(hist) + 1, "action": action, "attached": attach, "at": at_s, "by": by_s,
                         "prev_report_digest": prev_dg}
    if reason_s is not None:
        e["reason"] = reason_s
    hist.append(e)
    new["attached"] = attach
    new["attach_policy"] = "include" if attach else "omit"
    if attach:
        new.pop("omit_reason", None)
    else:
        new["omit_reason"] = reason_s
    new["human"] = render_report(new)
    new["report_digest"] = _report_digest(new)
    errs = _schema_errors(REPORT_FILE, new)
    if errs:
        _err("NF-ASR-001", f"attach/omit 后报告不符合 {REPORT_SCHEMA}（实现缺陷）：{errs[0]['path']} {errs[0]['message']}")
    _atomic_write(rp, canonical_bytes(new) + b"\n")
    res = {"schema": ATTACH_SCHEMA, "action": action, "changed": True, "report_path": str(rp),
           "id": new["id"], "report_digest": new["report_digest"], "prev_report_digest": prev_dg,
           "attached": attach}
    if not attach:
        res["omit_reason"] = reason_s
    res["report"] = new
    res["result_digest"] = digest({k: v for k, v in res.items() if k != "result_digest"})
    return res


def attach(ref: Any, *, root: Path | str | None = None, by: Any = None, at: Any = None, reason: Any = None) -> dict:
    return _change_attachment(ref, root=root, attach=True, by=by, at=at, reason=reason)


def omit(ref: Any, *, root: Path | str | None = None, by: Any = None, at: Any = None, reason: Any = None) -> dict:
    return _change_attachment(ref, root=root, attach=False, by=by, at=at, reason=reason)


# --------------------------------------------------------------------------- human render for CLI
NL = chr(10)


def render_verify(res: dict) -> str:
    c = res["counts"]
    lines = [
        "装配说明报告校验 scope=" + str(res["scope"]["kind"]) + " verified=" + ("true" if res["verified"] else "false") + " state=" + str(res["state"]),
        "reports=" + str(c["reports"]) + " current=" + str(c["current"]) + " stale=" + str(c["stale"]) + " invalid=" + str(c["invalid"]) + " issues=" + str(c["issues"]),
    ]
    for e in res["items"]:
        lines.append("- [assembly_report] " + str(e["id"] or "?") + " state=" + str(e["state"]) + " path=" + str(e["report_path"]))
        for i in e["issues"]:
            lines.append("  ! " + i["code"] + " (" + i["kind"] + ") " + str(i.get("path", "/")) + " " + i["message"])
    lines.append("verify_digest=" + str(res["verify_digest"]))
    return NL.join(lines)


def render_list(res: dict) -> str:
    c = res["counts"]
    lines = ["装配说明报告清单 root=" + res["root"] + " reports=" + str(c["reports"]) + " current=" + str(c["current"])
             + " stale=" + str(c["stale"]) + " invalid=" + str(c["invalid"]) + " attached=" + str(c["attached"]) + " omitted=" + str(c["omitted"])]
    for r in res["reports"]:
        lines.append("- " + str(r["id"]) + " state=" + str(r["state"]) + " attached=" + ("true" if r["attached"] else ("false" if r["attached"] is False else "null")) + " path=" + str(r["report_path"]))
    lines.append("list_digest=" + str(res["list_digest"]))
    return NL.join(lines)

