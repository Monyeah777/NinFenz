"""V7-43 生产证明（Build Receipt）：nf-build-receipt/1。

给一次真实构建出一份自包含、可独立只读校验的证明：
  - order{id,revision,digest,path,bytes}（真实 nf-production-order/1 文件原始字节 sha256）
  - inputs[{path,role,sha256,bytes}] / outputs[{path,role,sha256,bytes}]（实际文件 sha256+bytes）
  - recipe_lock{id,version,digest,path,sha256,bytes}（digest=锁文件 lock_digest；sha256=锁文件原始字节 sha256）
  - steps[{seq,id,name,tool?,inputs,outputs,input_digest,output_digest,params_digest?}]
  - gates[{id,status:"passed",report_digest,path,bytes}]（report_digest=门报告文件原始字节 sha256）
  - created_at / by / generator / human / receipt_digest / id

生成（generate）：读真实构建记录 nf-build-record/1 → 重新测量 order/inputs/outputs/lock/gate 文件实际
sha256+bytes（与记录声明不符→NF-BRC-004，不编造）→ 写 nf-build-receipt/1（canonical JSON+LF）。
校验（verify/show/render）：只读，重算 receipt_digest/id/human/步骤派生摘要，并重新读实际文件逐项比对；
被改/缺/多文件→ issue.path 具体定位（integrity→NF-BRC-003，stale/mismatch→NF-BRC-004）。

全部摘要是本地 canonical sha256 链（无签名/外部锚点）；所有写出文件 UTF-8 无 BOM + LF。
纯 Python CLI，未接 Rust op / MCP / Studio。
"""
from __future__ import annotations

import copy
import json
import os
import re
import tempfile
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path, PurePosixPath
from typing import Any

from .canonical import CanonicalError, JsonParseError, canonical_bytes, digest, loads_strict, sha256_hex
from .errors import AppError
from .file_lock import FileLock, LockError, LockTimeout
from .file_txn import FileTransaction, TxnError, recover_transactions
from .integrity_integration import sidecar_signature_check
from .paths import schema_dir

RECEIPT_SCHEMA = "nf-build-receipt/1"
RECORD_SCHEMA = "nf-build-record/1"
LOCK_SCHEMA = "nf-build-recipe-lock/1"
GATE_SCHEMA = "nf-build-gate-report/1"
VERIFY_SCHEMA = "nf-build-receipt-verify/1"
GENERATE_SCHEMA = "nf-build-receipt-generate-result/1"
SHOW_SCHEMA = "nf-build-receipt-show/1"
RENDER_SCHEMA = "nf-build-receipt-render/1"
LIST_SCHEMA = "nf-build-receipt-list/1"

STORE_DIR = "build-receipt"
INPUTS_SUB = "build-receipt/inputs/"
OUTPUTS_SUB = "build-receipt/artifacts/"
GATES_SUB = "build-receipt/gates/"
LOCK_REL = "build-receipt/recipe.lock.json"
RECEIPTS_REL = "build-receipt/receipts"
RECORDS_REL = "build-receipt/records"
GENERATOR = {"name": "nf-build-receipt", "version": "1"}
DEFAULT_BY = "nf-build-receipt"
MAX_TEXT = 500

RECEIPT_FILE = "nf-build-receipt.schema.json"
RECORD_FILE = "nf-build-record.schema.json"
LOCK_FILE = "nf-build-recipe-lock.schema.json"
GATE_FILE = "nf-build-gate-report.schema.json"
VERIFY_FILE = "nf-build-receipt-verify.schema.json"
GENERATE_FILE = "nf-build-receipt-generate-result.schema.json"
SHOW_FILE = "nf-build-receipt-show.schema.json"
RENDER_FILE = "nf-build-receipt-render.schema.json"
LIST_FILE = "nf-build-receipt-list.schema.json"
SCHEMA_FILES = (RECEIPT_FILE, RECORD_FILE, LOCK_FILE, GATE_FILE, VERIFY_FILE, GENERATE_FILE, SHOW_FILE,
                RENDER_FILE, LIST_FILE)

AT_RE = re.compile(
    r"^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,3})?(?:Z|[+-][0-9]{2}:[0-9]{2})$"
)

VERIFY_CHECKS = [
    "receipt_closed", "receipt_digest", "receipt_id", "human_render", "steps_recompute",
    "order_fresh", "inputs_fresh", "outputs_fresh", "recipe_lock_fresh", "gates_fresh", "sets_complete",
]


# --------------------------------------------------------------------------- errors / small helpers
def _err(code: str, message: str, *, path: str | None = None, result: Any = None):
    raise AppError(code, message=message, path=path, result=result)


def _now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _norm_at(at: str | None) -> str:
    if at is None:
        return _now_iso()
    if not isinstance(at, str) or not AT_RE.fullmatch(at):
        _err("NF-BRC-001", f"--at 必须是 ISO8601（如 2026-12-19T12:30:00Z）：{at!r}")
    try:
        datetime.fromisoformat(at[:-1] + "+00:00" if at.endswith("Z") else at)
    except ValueError:
        _err("NF-BRC-001", f"--at 不是真实存在的 ISO8601 时间：{at!r}")
    return at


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
    return schema_dir() / "build_receipt" / file_name


@lru_cache(maxsize=None)
def _validator(file_name: str):
    from jsonschema import Draft202012Validator

    schema = json.loads(_schema_path(file_name).read_text(encoding="utf-8"))
    Draft202012Validator.check_schema(schema)
    return Draft202012Validator(schema)


@lru_cache(maxsize=None)
def _order_validator():
    from jsonschema import Draft202012Validator

    schema = json.loads((schema_dir() / "nf-production-order.schema.json").read_text(encoding="utf-8"))
    Draft202012Validator.check_schema(schema)
    return Draft202012Validator(schema)


def _fmt_err_path(err) -> str:
    parts = [str(x) for x in err.absolute_path]
    if not parts:
        return "/"
    return "/" + "/".join(parts)


def _schema_errors(file_name: str, obj: Any) -> list[dict]:
    errs = sorted(_validator(file_name).iter_errors(obj), key=lambda e: _fmt_err_path(e))
    out = []
    for e in errs:
        out.append({"path": _fmt_err_path(e), "message": str(e.message)[:400]})
    return out


def _order_schema_errors(obj: Any) -> list[dict]:
    errs = sorted(_order_validator().iter_errors(obj), key=lambda e: _fmt_err_path(e))
    return [{"path": _fmt_err_path(e), "message": str(e.message)[:400]} for e in errs]


def _atomic_write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix="." + path.name + ".tmp-", dir=str(path.parent))
    tmp = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as fh:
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


def _read_bytes(path: Path | str, what: str) -> bytes:
    p = Path(path)
    if not p.exists():
        _err("NF-BRC-002", f"{what}不存在：{p}", path=str(p))
    if not p.is_file():
        _err("NF-BRC-002", f"{what}不是普通文件：{p}", path=str(p))
    try:
        return p.read_bytes()
    except OSError as exc:
        _err("NF-BRC-002", f"{what}读取失败：{exc}", path=str(p))


def _safe_rel(raw: Any, rootp: Path) -> Path | None:
    if not isinstance(raw, str) or not raw or len(raw) > 400:
        return None
    if raw.startswith("/") or "\\" in raw or ":" in raw or "\x00" in raw:
        return None
    pp = PurePosixPath(raw)
    if pp.is_absolute() or not pp.parts or any(part in ("", ".", "..") for part in pp.parts):
        return None
    try:
        target = (rootp / Path(*pp.parts)).resolve()
        target.relative_to(rootp.resolve())
    except (ValueError, OSError):
        return None
    return target


TXN_DIR_NAME = ".nf-build-receipt-txn"
_txn_failpoint = None  # 仅测试/故障注入：callable(stage)，生产保持 None


def _receipt_txn_journal_root(rootp: Path, out_path: Path) -> Path:
    key = sha256_hex(out_path.resolve().as_posix().encode("utf-8"))[:24]
    rp = Path(rootp).resolve()
    if rp.parent == rp:
        return rp / TXN_DIR_NAME / key
    return rp.parent / TXN_DIR_NAME / key


def _recover_receipt_txn(jr: Path) -> list[dict]:
    if not (jr / "journals").is_dir():
        return []
    try:
        receipts = recover_transactions(jr, lock_timeout=30.0, lease=60.0)
    except (TxnError, LockError) as exc:
        _err("NF-BRC-001", f"生产证明事务恢复失败：{exc}", path=str(jr))
    try:
        for jp in (jr / "journals").glob("*.json"):
            jp.unlink(missing_ok=True)
    except OSError:
        pass
    return receipts


def _write_artifact(out: Path | str, obj: Any) -> Path:
    p = Path(out).expanduser().resolve()
    if p.exists() and p.is_dir():
        _err("NF-BRC-001", f"--out 不是普通文件路径：{p}", path=str(p))
    _atomic_write(p, canonical_bytes(obj) + b"\n")
    return p


def _issue(lst: list[dict], code: str, kind: str, message: str, path: str, file: str | None = None) -> None:
    item: dict[str, Any] = {"code": code, "kind": kind, "message": message[:MAX_TEXT], "path": path}
    if file is not None:
        item["file"] = file
    lst.append(item)


def _file_refs(paths: list[str], table: dict[str, dict]) -> list[dict]:
    return [{"path": table[p]["path"], "sha256": table[p]["sha256"], "bytes": table[p]["bytes"]} for p in paths]


# --------------------------------------------------------------------------- human readable
def render_receipt(receipt: dict) -> str:
    """由证明内容确定性生成的 human-readable 摘要（LF、无平台相关字符）。"""
    o = receipt["order"]
    rl = receipt["recipe_lock"]
    g = receipt["generator"]
    lines: list[str] = []
    lines.append("# 生产证明 · " + str(o["id"]))
    lines.append("")
    lines.append("- 证明 id：" + str(receipt["id"]))
    lines.append("- 格式：" + str(receipt["schema"]))
    lines.append("- 生成时间：" + str(receipt["created_at"]))
    lines.append("- 证明人：" + str(receipt["by"]))
    lines.append("- 生成器：" + str(g["name"]) + " " + str(g["version"]))
    lines.append("")
    lines.append("## 订单")
    lines.append("- 订单 id：" + str(o["id"]) + " · revision " + str(o["revision"]))
    lines.append("- 订单文件：" + str(o["path"]) + " · bytes " + str(o["bytes"]))
    lines.append("- 订单 digest：" + str(o["digest"]))
    lines.append("")
    lines.append("## 输入（" + str(len(receipt["inputs"])) + "）")
    for i, e in enumerate(receipt["inputs"], 1):
        lines.append(str(i) + ". [" + str(e["role"]) + "] " + str(e["path"]) + " · bytes " + str(e["bytes"]))
        lines.append("   - sha256: " + str(e["sha256"]))
    lines.append("")
    lines.append("## 做法锁（recipe lock）")
    lines.append("- 做法 id：" + str(rl["id"]) + " · version " + str(rl["version"]))
    lines.append("- 锁文件：" + str(rl["path"]) + " · bytes " + str(rl["bytes"]) + " · sha256 " + str(rl["sha256"]))
    lines.append("- 锁 digest：" + str(rl["digest"]))
    lines.append("")
    lines.append("## 步骤（" + str(len(receipt["steps"])) + "）")
    for s in receipt["steps"]:
        head = str(s["seq"]) + ". " + str(s["id"]) + " · " + str(s["name"])
        if s.get("tool"):
            head += " · tool=" + str(s["tool"])
        lines.append(head)
        lines.append("   - input_digest: " + str(s["input_digest"]))
        lines.append("   - output_digest: " + str(s["output_digest"]))
        if s.get("params_digest"):
            lines.append("   - params_digest: " + str(s["params_digest"]))
        lines.append("   - inputs: " + ", ".join(str(x) for x in s["inputs"]))
        lines.append("   - outputs: " + ", ".join(str(x) for x in s["outputs"]))
    lines.append("")
    lines.append("## 输出（" + str(len(receipt["outputs"])) + "）")
    for i, e in enumerate(receipt["outputs"], 1):
        lines.append(str(i) + ". [" + str(e["role"]) + "] " + str(e["path"]) + " · bytes " + str(e["bytes"]))
        lines.append("   - sha256: " + str(e["sha256"]))
    lines.append("")
    lines.append("## 门（" + str(len(receipt["gates"])) + "）")
    for gt in receipt["gates"]:
        lines.append("- " + str(gt["id"]) + " · status=" + str(gt["status"]) + " · report_digest=" + str(gt["report_digest"]))
        lines.append("  - 报告：" + str(gt["path"]) + " · bytes " + str(gt["bytes"]))
    lines.append("")
    lines.append("## 校验")
    lines.append("- 命令：nf build-receipt verify --receipt <证明文件> --root <构建根>")
    lines.append("- 说明：本地 canonical sha256 摘要链，独立只读重算；非密码学签名、无外部锚点。")
    return "\n".join(lines)


# --------------------------------------------------------------------------- structural integrity
def _structure_issues(r: dict) -> list[dict]:
    out: list[dict] = []

    def add(code: str, message: str, path: str, file: str | None = None) -> None:
        _issue(out, code, "integrity", message, path, file)

    seen_in: dict[str, int] = {}
    for i, e in enumerate(r["inputs"]):
        if not e["path"].startswith(INPUTS_SUB):
            add("input_path_outside_scope", "input 路径必须在 " + INPUTS_SUB + " 下", f"/inputs/{i}/path", e["path"])
        if e["path"] in seen_in:
            add("duplicate_path", f"input 路径重复：{e['path']}", f"/inputs/{i}/path", e["path"])
        seen_in[e["path"]] = i
    seen_out: dict[str, int] = {}
    for i, e in enumerate(r["outputs"]):
        if not e["path"].startswith(OUTPUTS_SUB):
            add("output_path_outside_scope", "output 路径必须在 " + OUTPUTS_SUB + " 下", f"/outputs/{i}/path", e["path"])
        if e["path"] in seen_out or e["path"] in seen_in:
            add("duplicate_path", f"output 路径重复或与 input 冲突：{e['path']}", f"/outputs/{i}/path", e["path"])
        seen_out[e["path"]] = i
    table: dict[str, dict] = {}
    for e in r["inputs"] + r["outputs"]:
        table.setdefault(e["path"], e)
    if r["recipe_lock"]["path"] != LOCK_REL:
        add("recipe_lock_path_invalid", "recipe_lock.path 必须为 " + LOCK_REL, "/recipe_lock/path", r["recipe_lock"]["path"])
    seen_gates: set[str] = set()
    for i, gt in enumerate(r["gates"]):
        if not gt["path"].startswith(GATES_SUB):
            add("gate_path_outside_scope", "gate 报告路径必须在 " + GATES_SUB + " 下", f"/gates/{i}/path", gt["path"])
        if gt["id"] in seen_gates:
            add("gate_id_duplicate", f"gate id 重复：{gt['id']}", f"/gates/{i}/id", gt["path"])
        seen_gates.add(gt["id"])
        if gt["status"] != "passed":
            add("gate_not_passed", f"gate {gt['id']} status={gt['status']!r}，生产证明只记录已通过的门", f"/gates/{i}/status", gt["path"])

    used_inputs: set[str] = set()
    produced_outputs: set[str] = set()
    seen_steps: set[str] = set()
    for i, s in enumerate(r["steps"]):
        if s["seq"] != i + 1:
            add("step_seq_invalid", f"step seq 应为 {i + 1}，实际 {s['seq']}", f"/steps/{i}/seq")
        if s["id"] in seen_steps:
            add("step_id_duplicate", f"step id 重复：{s['id']}", f"/steps/{i}/id")
        seen_steps.add(s["id"])
        for j, p in enumerate(s["inputs"]):
            if p not in table:
                add("step_input_unknown", f"step {s['id']} 输入不在 receipt.inputs/outputs 中：{p}", f"/steps/{i}/inputs/{j}")
            else:
                used_inputs.add(p)
        for j, p in enumerate(s["outputs"]):
            if p not in seen_out:
                add("step_output_unknown", f"step {s['id']} 输出不在 receipt.outputs 中：{p}", f"/steps/{i}/outputs/{j}")
            else:
                produced_outputs.add(p)
        exp_in = digest(_file_refs(s["inputs"], table)) if all(p in table for p in s["inputs"]) else None
        if exp_in is not None and s["input_digest"] != exp_in:
            add("step_input_digest_mismatch", f"step {s['id']} input_digest 与 inputs 清单派生摘要不符", f"/steps/{i}/input_digest")
        exp_out = digest(_file_refs(s["outputs"], table)) if all(p in table for p in s["outputs"]) else None
        if exp_out is not None and s["output_digest"] != exp_out:
            add("step_output_digest_mismatch", f"step {s['id']} output_digest 与 outputs 清单派生摘要不符", f"/steps/{i}/output_digest")
    for i, e in enumerate(r["inputs"]):
        if e["path"] not in used_inputs:
            add("input_unused", f"input 未被任何 step 消费：{e['path']}", f"/inputs/{i}/path", e["path"])
    for i, e in enumerate(r["outputs"]):
        if e["path"] not in produced_outputs:
            add("output_unused", f"output 未被任何 step 产出：{e['path']}", f"/outputs/{i}/path", e["path"])
    return out


# --------------------------------------------------------------------------- inspect a receipt
def _scan_rel_dir(rootp: Path, rel: str) -> list[str]:
    base = rootp / rel
    if not base.is_dir():
        return []
    out: list[str] = []
    for p in sorted(base.rglob("*")):
        if p.is_file():
            try:
                out.append(p.resolve().relative_to(rootp.resolve()).as_posix())
            except ValueError:
                continue
    return sorted(out)


def _inspect(receipt_path: Path, rootp: Path, *, trusted_public_keys: Any = None) -> dict:
    issues: list[dict] = []
    counts: dict[str, int] = {"inputs": 0, "outputs": 0, "steps": 0, "gates": 0, "issues": 0}
    rec: Any = None
    sig_check: dict | None = None

    def add(code: str, kind: str, message: str, path: str, file: str | None = None) -> None:
        _issue(issues, code, kind, message, path, file)

    def result() -> dict:
        counts["issues"] = len(issues)
        state = "invalid" if any(x["kind"] == "integrity" for x in issues) else ("stale" if issues else "current")
        rid = rec.get("id") if isinstance(rec, dict) and isinstance(rec.get("id"), str) else None
        rd = rec.get("receipt_digest") if isinstance(rec, dict) and isinstance(rec.get("receipt_digest"), str) else None
        out: dict[str, Any] = {"receipt_path": str(receipt_path), "receipt": rec, "issues": issues, "counts": counts,
                              "state": state, "valid": state == "current", "id": rid, "receipt_digest": rd}
        if sig_check is not None:
            out["signature_check"] = sig_check
        return out

    try:
        raw = receipt_path.read_bytes()
    except OSError as exc:
        add("receipt_unreadable", "integrity", f"证明文件不可读：{exc}", "/")
        return result()
    sig_check = sidecar_signature_check(Path(str(receipt_path) + ".sig"), raw, "nf.build-receipt/1",
                                         trusted_public_keys, path_label=receipt_path.name + ".sig")
    if sig_check is not None:
        for si in sig_check["issues"]:
            add(si["code"], "integrity", si["message"], "/" + receipt_path.name + ".sig")
    try:
        obj = loads_strict(raw)
    except (JsonParseError, CanonicalError, ValueError) as exc:
        add("receipt_unparseable", "integrity", f"证明 JSON 不可解析（坏 JSON/重复键/浮点/BOM）：{exc}", "/")
        return result()
    errs = _schema_errors(RECEIPT_FILE, obj)
    if errs:
        for e in errs:
            add("receipt_schema_invalid", "integrity", f"证明不符合 {RECEIPT_SCHEMA}：{e['path']} {e['message']}", e["path"])
        if isinstance(obj, dict):
            rec = obj
        return result()
    rec = obj

    # ---- 证明自洽（证明内部字段之间；不读实际文件）
    base = {k: v for k, v in rec.items() if k not in ("id", "human", "receipt_digest")}
    exp_id = "brc_" + digest(base)[:16]
    if rec["id"] != exp_id:
        add("receipt_id_mismatch", "integrity", f"证明 id={rec['id']} 与内容派生 id={exp_id} 不符", "/id")
    exp_human = render_receipt({k: v for k, v in rec.items() if k not in ("human", "receipt_digest")})
    if rec["human"] != exp_human:
        add("human_mismatch", "integrity", "human 可读摘要与证明字段的确定性 render 不一致（被改或损坏）", "/human")
    exp_rd = digest({k: v for k, v in rec.items() if k != "receipt_digest"})
    if rec["receipt_digest"] != exp_rd:
        add("receipt_digest_mismatch", "integrity",
            f"receipt_digest 不复算（证明被改动或损坏）：记录 {rec['receipt_digest']} != 当前 {exp_rd}", "/receipt_digest")
    for it in _structure_issues(rec):
        issues.append(it)

    # ---- 读取实际文件（order → inputs → outputs → recipe lock → gates → 受控目录集合完整性）
    order = rec["order"]
    order_abs = _safe_rel(order["path"], rootp)
    order_obj: dict | None = None
    if order_abs is None:
        add("order_path_invalid", "integrity", f"order.path 非法或越界：{order['path']!r}", "/order/path", order["path"])
    elif not order_abs.is_file():
        add("order_missing", "stale", f"订单文件不存在：{order['path']}", "/order/path", order["path"])
    else:
        oraw = order_abs.read_bytes()
        osha = sha256_hex(oraw)
        if osha != order["digest"]:
            add("order_changed", "stale", f"订单文件字节已变：记录 {order['digest']} != 当前 {osha}", "/order/digest", order["path"])
        if len(oraw) != order["bytes"]:
            add("order_bytes_mismatch", "stale", f"订单文件 bytes 不符：记录 {order['bytes']} != 当前 {len(oraw)}", "/order/bytes", order["path"])
        try:
            parsed = loads_strict(oraw)
            oerrs = _order_schema_errors(parsed) if isinstance(parsed, dict) else [{"path": "/", "message": "不是对象"}]
        except (JsonParseError, CanonicalError, ValueError) as exc:
            parsed, oerrs = None, [{"path": "/", "message": str(exc)}]
        if oerrs:
            add("order_invalid", "stale", f"订单文件不再是合法 nf-production-order/1：{oerrs[0]['path']} {oerrs[0]['message']}", "/order/path", order["path"])
        else:
            order_obj = parsed
            if parsed["id"] != order["id"]:
                add("order_id_mismatch", "stale", f"订单文件 id={parsed['id']} 与证明 order.id={order['id']} 不符", "/order/id", order["path"])
            if parsed["revision"] != order["revision"]:
                add("order_revision_mismatch", "stale", f"订单 revision={parsed['revision']} 与证明 order.revision={order['revision']} 不符", "/order/revision", order["path"])

    def check_files(section: str, prefix: str, code_prefix: str) -> None:
        for i, e in enumerate(rec[section]):
            rel = e["path"]
            abs_p = _safe_rel(rel, rootp)
            if abs_p is None:
                add(code_prefix + "_path_invalid", "integrity", f"{section} 路径非法或越界：{rel!r}", f"/{section}/{i}/path", rel)
                continue
            if not abs_p.is_file():
                add(code_prefix + "_missing", "stale", f"{section} 文件不存在：{rel}", f"/{section}/{i}/path", rel)
                continue
            try:
                fraw = abs_p.read_bytes()
            except OSError as exc:
                add(code_prefix + "_unreadable", "stale", f"{section} 文件不可读：{exc}", f"/{section}/{i}/path", rel)
                continue
            fsha = sha256_hex(fraw)
            if fsha != e["sha256"]:
                add(code_prefix + "_changed", "stale", f"{section} 文件字节已变：记录 {e['sha256']} != 当前 {fsha}", f"/{section}/{i}/sha256", rel)
            if len(fraw) != e["bytes"]:
                add(code_prefix + "_bytes_mismatch", "stale", f"{section} 文件 bytes 不符：记录 {e['bytes']} != 当前 {len(fraw)}", f"/{section}/{i}/bytes", rel)

    check_files("inputs", INPUTS_SUB, "input")
    check_files("outputs", OUTPUTS_SUB, "output")

    # ---- recipe lock 文件
    rl = rec["recipe_lock"]
    lock_abs = _safe_rel(rl["path"], rootp)
    if lock_abs is None:
        add("recipe_lock_path_invalid", "integrity", f"recipe_lock.path 非法或越界：{rl['path']!r}", "/recipe_lock/path", rl["path"])
    elif not lock_abs.is_file():
        add("recipe_lock_missing", "stale", f"做法锁文件不存在：{rl['path']}", "/recipe_lock/path", rl["path"])
    else:
        lraw = lock_abs.read_bytes()
        lsha = sha256_hex(lraw)
        if lsha != rl["sha256"]:
            add("recipe_lock_changed", "stale", f"做法锁文件字节已变：记录 {rl['sha256']} != 当前 {lsha}", "/recipe_lock/sha256", rl["path"])
        if len(lraw) != rl["bytes"]:
            add("recipe_lock_bytes_mismatch", "stale", f"做法锁文件 bytes 不符：记录 {rl['bytes']} != 当前 {len(lraw)}", "/recipe_lock/bytes", rl["path"])
        try:
            lobj = loads_strict(lraw)
            lerrs = _schema_errors(LOCK_FILE, lobj)
        except (JsonParseError, CanonicalError, ValueError) as exc:
            lobj, lerrs = None, [{"path": "/", "message": "JSON 不可解析：" + str(exc)}]
        if lerrs:
            add("recipe_lock_invalid", "integrity", f"做法锁文件不符合 {LOCK_SCHEMA}：{lerrs[0]['path']} {lerrs[0]['message']}", "/recipe_lock/path", rl["path"])
        else:
            lbase = {k: v for k, v in lobj.items() if k != "lock_digest"}
            if lobj["lock_digest"] != digest(lbase):
                add("recipe_lock_digest_mismatch", "integrity", "做法锁文件 lock_digest 不复算（锁文件被改动或损坏）", "/recipe_lock/digest", rl["path"])
            if lobj["lock_digest"] != rl["digest"]:
                add("recipe_lock_digest_mismatch", "integrity", f"recipe_lock.digest 与锁文件 lock_digest 不符", "/recipe_lock/digest", rl["path"])
            if lobj["id"] != rl["id"]:
                add("recipe_lock_id_mismatch", "integrity", f"recipe_lock.id={rl['id']} 与锁文件 id={lobj['id']} 不符", "/recipe_lock/id", rl["path"])
            if lobj["version"] != rl["version"]:
                add("recipe_lock_version_mismatch", "integrity", f"recipe_lock.version={rl['version']} 与锁文件 version={lobj['version']} 不符", "/recipe_lock/version", rl["path"])
    if order_obj is not None:
        orec = order_obj.get("recipe")
        if not isinstance(orec, dict):
            add("order_recipe_missing", "integrity", "订单 recipe 为空，无法与做法锁绑定", "/recipe_lock/digest", order["path"])
        else:
            if orec.get("id") != rl["id"] or orec.get("version") != rl["version"] or orec.get("digest") != rl["digest"]:
                add("order_recipe_mismatch", "integrity",
                    "订单 recipe{id,version,digest} 与证明 recipe_lock{id,version,digest} 不一致", "/recipe_lock/digest", order["path"])

    # ---- gate 报告
    for i, gt in enumerate(rec["gates"]):
        rel = gt["path"]
        gabs = _safe_rel(rel, rootp)
        if gabs is None:
            add("gate_path_invalid", "integrity", f"gate 报告路径非法或越界：{rel!r}", f"/gates/{i}/path", rel)
            continue
        if not gabs.is_file():
            add("gate_report_missing", "stale", f"门报告文件不存在：{rel}", f"/gates/{i}/path", rel)
            continue
        try:
            graw = gabs.read_bytes()
        except OSError as exc:
            add("gate_report_unreadable", "stale", f"门报告文件不可读：{exc}", f"/gates/{i}/path", rel)
            continue
        gsha = sha256_hex(graw)
        if gsha != gt["report_digest"]:
            add("gate_report_changed", "stale", f"门报告文件字节已变：记录 {gt['report_digest']} != 当前 {gsha}", f"/gates/{i}/report_digest", rel)
        if len(graw) != gt["bytes"]:
            add("gate_report_bytes_mismatch", "stale", f"门报告文件 bytes 不符：记录 {gt['bytes']} != 当前 {len(graw)}", f"/gates/{i}/bytes", rel)
        try:
            gobj = loads_strict(graw)
            gerrs = _schema_errors(GATE_FILE, gobj)
        except (JsonParseError, CanonicalError, ValueError) as exc:
            gobj, gerrs = None, [{"path": "/", "message": "JSON 不可解析：" + str(exc)}]
        if gerrs:
            add("gate_report_invalid", "integrity", f"门报告不符合 {GATE_SCHEMA}：{gerrs[0]['path']} {gerrs[0]['message']}", f"/gates/{i}/path", rel)
            continue
        gbase = {k: v for k, v in gobj.items() if k != "gate_digest"}
        if gobj["gate_digest"] != digest(gbase):
            add("gate_report_digest_mismatch", "integrity", "门报告 gate_digest 不复算（报告被改动或损坏）", f"/gates/{i}/path", rel)
        if gobj["id"] != gt["id"]:
            add("gate_report_id_mismatch", "integrity", f"gate id={gt['id']} 与报告 id={gobj['id']} 不符", f"/gates/{i}/id", rel)
        if gobj["status"] != gt["status"]:
            add("gate_status_mismatch", "integrity", f"gate {gt['id']} status={gt['status']} 与报告 status={gobj['status']} 不符", f"/gates/{i}/status", rel)
        if gobj["status"] != "passed":
            add("gate_report_not_passed", "integrity", f"门报告 {gt['id']} status={gobj['status']}，不是已通过", f"/gates/{i}/status", rel)

    # ---- 受控目录集合完整性（缺→上面已报 missing；多→此处报 unexpected）
    scans = [
        ("inputs", INPUTS_SUB.rstrip("/"), "input", [e["path"] for e in rec["inputs"]]),
        ("outputs", OUTPUTS_SUB.rstrip("/"), "output", [e["path"] for e in rec["outputs"]]),
        ("gates", GATES_SUB.rstrip("/"), "gate", [e["path"] for e in rec["gates"]]),
    ]
    for section, rel_dir, code_prefix, declared in scans:
        found = _scan_rel_dir(rootp, rel_dir)
        for extra in sorted(set(found) - set(declared)):
            add(code_prefix + "_unexpected", "stale",
                f"{rel_dir} 下出现证明未声明的额外文件：{extra}（输出/输入集合已变）", f"/{section}", extra)

    counts.update({"inputs": len(rec["inputs"]), "outputs": len(rec["outputs"]),
                   "steps": len(rec["steps"]), "gates": len(rec["gates"])})
    return result()


# --------------------------------------------------------------------------- locate / root helpers
def _locate_receipt(ref: str, rootp: Path | None) -> Path:
    p = Path(str(ref)).expanduser()
    if p.is_file():
        return p.resolve()
    if p.exists():
        _err("NF-BRC-002", f"证明不是普通文件：{p}", path=str(p))
    if rootp is not None and not p.is_absolute():
        pp = PurePosixPath(str(ref).replace("\\", "/"))
        if ".." not in pp.parts:
            for cand in (rootp / RECEIPTS_REL / (str(ref) if str(ref).endswith(".json") else str(ref) + ".json"),
                         rootp / Path(*pp.parts)):
                if cand.is_file():
                    return cand.resolve()
    _err("NF-BRC-002", f"找不到生产证明：{ref}（既不是文件，也不是根下 build-receipt/receipts 的 id）")


def _infer_root(receipt_path: Path) -> Path | None:
    parts = receipt_path.resolve().parts
    for i in range(len(parts) - 1, 1, -1):
        if parts[i] == "receipts" and parts[i - 1] == STORE_DIR:
            return Path(*parts[: i - 1])
    return None


def _resolve_root_for_receipt(receipt_path: Path, root: Path | str | None) -> Path:
    if root is not None:
        return Path(root).expanduser().resolve()
    inferred = _infer_root(receipt_path)
    if inferred is None:
        _err("NF-BRC-001", "证明不在 <root>/build-receipt/receipts/ 下时无法推断根：请显式给 --root",
             path=str(receipt_path))
    return inferred


# --------------------------------------------------------------------------- generate
def _locate_record(ref: str, rootp: Path) -> Path:
    p = Path(str(ref)).expanduser()
    if p.is_file():
        return p.resolve()
    if p.exists():
        _err("NF-BRC-002", f"构建记录不是普通文件：{p}", path=str(p))
    if not p.is_absolute():
        pp = PurePosixPath(str(ref).replace("\\", "/"))
        if ".." not in pp.parts:
            for cand in (rootp / RECORDS_REL / (str(ref) if str(ref).endswith(".json") else str(ref) + ".json"),
                         rootp / Path(*pp.parts)):
                if cand.is_file():
                    return cand.resolve()
    _err("NF-BRC-002", f"找不到构建记录：{ref}（既不是文件，也不是根下 build-receipt/records 的记录）")


def _check_record_digest(actual_sha: str, actual_bytes: int, e: dict, pointer: str, rel: str) -> None:
    if e["sha256"] != actual_sha or e["bytes"] != actual_bytes:
        _err("NF-BRC-004",
             f"构建记录已 stale：{rel} 声明 sha256={e['sha256']} bytes={e['bytes']}，实际 sha256={actual_sha} bytes={actual_bytes}；拒绝按旧记录编造证明",
             path=pointer)


def generate(record_ref: str, root: Path | str | None = None, *, at: str | None = None, by: str | None = None,
             out: Path | str | None = None) -> dict:
    rootp = _root(root)
    at_s = _norm_at(at)
    by_s = (by if by is not None else DEFAULT_BY).strip() if isinstance(by or "", str) or by is None else ""
    if not isinstance(by_s, str) or not (1 <= len(by_s) <= 80):
        _err("NF-BRC-001", f"--by 必须是非空名称（1..80 字符）：{by!r}")
    record_path = _locate_record(record_ref, rootp)
    rraw = _read_bytes(record_path, "构建记录")
    try:
        record = loads_strict(rraw)
    except (JsonParseError, CanonicalError, ValueError) as exc:
        _err("NF-BRC-001", f"构建记录 JSON 不可解析：{exc}", path=str(record_path))
    rerrs = _schema_errors(RECORD_FILE, record)
    if rerrs:
        _err("NF-BRC-001", f"构建记录不符合 {RECORD_SCHEMA}：{rerrs[0]['path']} {rerrs[0]['message']}", path=rerrs[0]["path"])

    # ---- order 文件（真实 nf-production-order/1）
    o = record["order"]
    order_abs = _safe_rel(o["path"], rootp)
    if order_abs is None:
        _err("NF-BRC-001", f"order.path 必须是 root 内相对 POSIX 路径：{o['path']!r}", path="/order/path")
    oraw = _read_bytes(order_abs, "订单文件")
    try:
        order_obj = loads_strict(oraw)
    except (JsonParseError, CanonicalError, ValueError) as exc:
        _err("NF-BRC-001", f"订单文件 JSON 不可解析：{exc}", path=o["path"])
    oerrs = _order_schema_errors(order_obj)
    if oerrs:
        _err("NF-BRC-001", f"订单文件不是合法 nf-production-order/1：{oerrs[0]['path']} {oerrs[0]['message']}", path=o["path"])
    if order_obj["id"] != o["id"]:
        _err("NF-BRC-001", f"构建记录 order.id={o['id']} 与订单文件 id={order_obj['id']} 不符", path="/order/id")
    order_ref = {"id": order_obj["id"], "revision": order_obj["revision"], "digest": sha256_hex(oraw),
                 "path": o["path"], "bytes": len(oraw)}

    # ---- recipe lock 文件
    lock_rel = record["recipe_lock"]["path"]
    if lock_rel != LOCK_REL:
        _err("NF-BRC-001", f"recipe_lock.path 必须为 {LOCK_REL}：{lock_rel!r}", path="/recipe_lock/path")
    lock_abs = _safe_rel(lock_rel, rootp)
    if lock_abs is None:
        _err("NF-BRC-001", f"recipe_lock.path 非法：{lock_rel!r}", path="/recipe_lock/path")
    lraw = _read_bytes(lock_abs, "做法锁文件")
    try:
        lock_obj = loads_strict(lraw)
    except (JsonParseError, CanonicalError, ValueError) as exc:
        _err("NF-BRC-001", f"做法锁文件 JSON 不可解析：{exc}", path=lock_rel)
    lerrs = _schema_errors(LOCK_FILE, lock_obj)
    if lerrs:
        _err("NF-BRC-003", f"做法锁文件不符合 {LOCK_SCHEMA}：{lerrs[0]['path']} {lerrs[0]['message']}", path=lock_rel)
    if lock_obj["lock_digest"] != digest({k: v for k, v in lock_obj.items() if k != "lock_digest"}):
        _err("NF-BRC-003", "做法锁文件 lock_digest 不复算（锁文件被改动或损坏）", path=lock_rel)
    orec = order_obj.get("recipe")
    if not isinstance(orec, dict) or orec.get("id") != lock_obj["id"] or orec.get("version") != lock_obj["version"] \
            or orec.get("digest") != lock_obj["lock_digest"]:
        _err("NF-BRC-001", "订单 recipe{id,version,digest} 必须与本构建用法锁 {id,version,lock_digest} 一致", path="/recipe_lock/digest")
    recipe_lock_ref = {"id": lock_obj["id"], "version": lock_obj["version"], "digest": lock_obj["lock_digest"],
                       "path": lock_rel, "sha256": sha256_hex(lraw), "bytes": len(lraw)}

    # ---- inputs / outputs：重新量实际文件，记录声明必须与实际一致（否则 stale 拒绝）
    def measure(section: str, prefix: str) -> tuple[list[dict], dict[str, dict]]:
        items: list[dict] = []
        table: dict[str, dict] = {}
        for i, e in enumerate(record[section]):
            rel = e["path"]
            if not rel.startswith(prefix):
                _err("NF-BRC-001", f"{section} 路径必须在 {prefix} 下：{rel!r}", path=f"/{section}/{i}/path")
            abs_p = _safe_rel(rel, rootp)
            if abs_p is None:
                _err("NF-BRC-001", f"{section} 路径必须是 root 内相对 POSIX 路径：{rel!r}", path=f"/{section}/{i}/path")
            if rel in table:
                _err("NF-BRC-001", f"{section} 路径重复：{rel}", path=f"/{section}/{i}/path")
            fraw = _read_bytes(abs_p, f"{section} 文件")
            fsha = sha256_hex(fraw)
            _check_record_digest(fsha, len(fraw), e, f"/{section}/{i}/sha256", rel)
            item = {"path": rel, "role": e["role"], "sha256": fsha, "bytes": len(fraw)}
            items.append(item)
            table[rel] = item
        return items, table

    inputs, in_table = measure("inputs", INPUTS_SUB)
    outputs, out_table = measure("outputs", OUTPUTS_SUB)
    for rel in set(in_table) & set(out_table):
        _err("NF-BRC-001", f"同一路径不能同时是 input 与 output：{rel}", path="/outputs")
    if not inputs or not outputs:
        _err("NF-BRC-001", "构建记录的 inputs/outputs 不能为空")
    table = {**in_table, **out_table}

    # ---- gates
    gates: list[dict] = []
    seen_gate_ids: set[str] = set()
    for i, gt in enumerate(record["gates"]):
        rel = gt["path"]
        if not rel.startswith(GATES_SUB):
            _err("NF-BRC-001", f"gates 报告路径必须在 {GATES_SUB} 下：{rel!r}", path=f"/gates/{i}/path")
        if gt["id"] in seen_gate_ids:
            _err("NF-BRC-001", f"gate id 重复：{gt['id']}", path=f"/gates/{i}/id")
        seen_gate_ids.add(gt["id"])
        gabs = _safe_rel(rel, rootp)
        if gabs is None:
            _err("NF-BRC-001", f"gate 报告路径非法：{rel!r}", path=f"/gates/{i}/path")
        graw = _read_bytes(gabs, "门报告文件")
        try:
            gobj = loads_strict(graw)
        except (JsonParseError, CanonicalError, ValueError) as exc:
            _err("NF-BRC-001", f"门报告 JSON 不可解析：{exc}", path=rel)
        gerrs = _schema_errors(GATE_FILE, gobj)
        if gerrs:
            _err("NF-BRC-003", f"门报告不符合 {GATE_SCHEMA}：{gerrs[0]['path']} {gerrs[0]['message']}", path=rel)
        if gobj["gate_digest"] != digest({k: v for k, v in gobj.items() if k != "gate_digest"}):
            _err("NF-BRC-003", f"门报告 {gt['id']} 的 gate_digest 不复算（被改动或损坏）", path=rel)
        if gobj["id"] != gt["id"]:
            _err("NF-BRC-001", f"gate id={gt['id']} 与报告 id={gobj['id']} 不符", path=f"/gates/{i}/id")
        if gobj["status"] != "passed":
            _err("NF-BRC-005", f"门 {gt['id']} status={gobj['status']}，未通过；拒绝签发声称已过的生产证明", path=f"/gates/{i}/status")
        gates.append({"id": gt["id"], "status": "passed", "report_digest": sha256_hex(graw), "path": rel, "bytes": len(graw)})

    # ---- steps：由真实 inputs/outputs 清单派生 input_digest/output_digest
    steps: list[dict] = []
    seen_step_ids: set[str] = set()
    used_inputs: set[str] = set()
    produced: set[str] = set()
    for i, s in enumerate(record["steps"]):
        if s["seq"] != i + 1:
            _err("NF-BRC-001", f"step.seq 必须连续从 1 开始：第 {i + 1} 项 seq={s['seq']}", path=f"/steps/{i}/seq")
        if s["id"] in seen_step_ids:
            _err("NF-BRC-001", f"step id 重复：{s['id']}", path=f"/steps/{i}/id")
        seen_step_ids.add(s["id"])
        for j, p in enumerate(s["inputs"]):
            if p not in table:
                _err("NF-BRC-001", f"step {s['id']} 输入不在 inputs/outputs 清单：{p}", path=f"/steps/{i}/inputs/{j}")
            used_inputs.add(p)
        for j, p in enumerate(s["outputs"]):
            if p not in out_table:
                _err("NF-BRC-001", f"step {s['id']} 输出不在 outputs 清单：{p}", path=f"/steps/{i}/outputs/{j}")
            produced.add(p)
        item: dict[str, Any] = {
            "seq": s["seq"], "id": s["id"], "name": s["name"],
            "inputs": list(s["inputs"]), "outputs": list(s["outputs"]),
            "input_digest": digest(_file_refs(s["inputs"], table)),
            "output_digest": digest(_file_refs(s["outputs"], table)),
        }
        if s.get("tool"):
            item["tool"] = s["tool"]
        if "params" in s and s["params"] is not None:
            item["params_digest"] = digest(s["params"])
        steps.append(item)
    for i, e in enumerate(inputs):
        if e["path"] not in used_inputs:
            _err("NF-BRC-001", f"input 未被任何 step 消费（信息不足，不编造步骤）：{e['path']}", path=f"/inputs/{i}/path")
    for i, e in enumerate(outputs):
        if e["path"] not in produced:
            _err("NF-BRC-001", f"output 未被任何 step 产出（信息不足，不编造步骤）：{e['path']}", path=f"/outputs/{i}/path")
    if not steps or not gates:
        _err("NF-BRC-001", "构建记录的 steps/gates 不能为空：生产证明必须列出步骤与已过的门")

    # ---- 真实目录集合完整性：记录未纳入的额外文件拒绝（不静默漏掉真实输入/输出/报告）
    for section, rel_dir, declared in (("inputs", INPUTS_SUB.rstrip("/"), [e["path"] for e in inputs]),
                                        ("outputs", OUTPUTS_SUB.rstrip("/"), [e["path"] for e in outputs]),
                                        ("gates", GATES_SUB.rstrip("/"), [g["path"] for g in gates])):
        for extra in sorted(set(_scan_rel_dir(rootp, rel_dir)) - set(declared)):
            _err("NF-BRC-001", f"{rel_dir} 下存在构建记录未声明的额外文件：{extra}（信息不足，不编造证明）", path="/" + section)

    base = {
        "schema": RECEIPT_SCHEMA,
        "order": order_ref,
        "created_at": at_s,
        "by": by_s,
        "generator": dict(GENERATOR),
        "inputs": inputs,
        "recipe_lock": recipe_lock_ref,
        "steps": steps,
        "outputs": outputs,
        "gates": gates,
    }
    receipt: dict[str, Any] = dict(base)
    receipt["id"] = "brc_" + digest(base)[:16]
    receipt["human"] = render_receipt(receipt)
    receipt["receipt_digest"] = digest({k: v for k, v in receipt.items() if k != "receipt_digest"})
    verrs = _schema_errors(RECEIPT_FILE, receipt)
    if verrs:  # 自身产物不合格 = 实现缺陷，fail-closed
        _err("NF-BRC-001", f"生成的生产证明不符合 {RECEIPT_SCHEMA}：{verrs[0]['path']} {verrs[0]['message']}")
    out_path = Path(out).expanduser().resolve() if out else (rootp / RECEIPTS_REL / (receipt["id"] + ".json"))
    if out_path.exists() and out_path.is_dir():
        _err("NF-BRC-001", f"--out 不是普通文件路径：{out_path}", path=str(out_path))
    # 单文件写入也走跨进程锁+事务 journal：并发 generate 串行、崩溃可恢复、异常回滚
    jr = _receipt_txn_journal_root(rootp, out_path)
    lock = FileLock(jr / "generate.lock", timeout=30.0, lease=60.0)
    try:
        lock.acquire()
    except (LockTimeout, LockError) as exc:
        _err("NF-BRC-001", f"生产证明写入锁获取失败：{exc}", path=str(out_path))
    try:
        _recover_receipt_txn(jr)
        tx = FileTransaction(out_path.parent, journal_root=jr, lock_timeout=30.0, lease=60.0)
        tx.stage(out_path.name, canonical_bytes(receipt) + b"\n")
        try:
            receipt_tx = tx.commit(failpoint=_txn_failpoint)
        except (TxnError, LockError, LockTimeout) as exc:
            _err("NF-BRC-001", f"生产证明事务提交失败：{exc}", path=str(out_path))
        try:
            (jr / "journals" / (receipt_tx["txid"] + ".json")).unlink(missing_ok=True)
        except OSError:
            pass
    finally:
        lock.release()
    written = out_path.resolve()
    res = {"schema": GENERATE_SCHEMA, "action": "generate", "receipt_path": str(written), "id": receipt["id"],
           "receipt_digest": receipt["receipt_digest"], "receipt": receipt}
    res["generate_digest"] = digest({k: v for k, v in res.items() if k != "generate_digest"})
    return res


# --------------------------------------------------------------------------- verify / show / render / list
def _build_verify_result(scope_kind: str, receipt_path: str | None, rootp: Path, inspections: list[dict]) -> dict:
    items = []
    for ins in inspections:
        item: dict[str, Any] = {"receipt_path": ins["receipt_path"], "id": ins["id"], "state": ins["state"],
                                "valid": ins["valid"], "receipt_digest": ins["receipt_digest"], "counts": ins["counts"],
                                "issues": ins["issues"]}
        if ins.get("signature_check") is not None:
            item["signature_check"] = ins["signature_check"]
        items.append(item)
    valid = sum(1 for x in items if x["state"] == "current")
    invalid = sum(1 for x in items if x["state"] == "invalid")
    stale = sum(1 for x in items if x["state"] == "stale")
    issues = list(items[0]["issues"]) if len(items) == 1 else []
    if invalid:
        overall_state = "invalid"
    elif stale:
        overall_state = "stale"
    else:
        overall_state = "current"
    counts = {"receipts": len(items), "valid": valid, "invalid": invalid, "stale": stale,
              "inputs": sum(x["counts"]["inputs"] for x in items),
              "outputs": sum(x["counts"]["outputs"] for x in items),
              "steps": sum(x["counts"]["steps"] for x in items),
              "gates": sum(x["counts"]["gates"] for x in items),
              "issues": sum(len(x["issues"]) for x in items)}
    res: dict[str, Any] = {
        "schema": VERIFY_SCHEMA,
        "scope": {"kind": scope_kind, "receipt": receipt_path},
        "root": str(rootp),
        "verified": len(items) > 0 and valid == len(items) if scope_kind == "receipt" else valid == len(items),
        "state": overall_state,
        "receipt_path": receipt_path,
        "id": items[0]["id"] if scope_kind == "receipt" and len(items) == 1 else None,
        "receipt_digest": items[0]["receipt_digest"] if scope_kind == "receipt" and len(items) == 1 else None,
        "checks": list(VERIFY_CHECKS),
        "counts": counts,
        "issues": issues,
        "items": items,
    }
    if not items and scope_kind == "receipt":
        res["verified"] = False
    if scope_kind == "receipt" and len(items) == 1 and items[0].get("signature_check") is not None:
        res["signature_check"] = items[0]["signature_check"]
    res["verify_digest"] = digest(res)
    return res


def verify(receipt_ref: str | None = None, root: Path | str | None = None, *,
           trusted_public_keys: Any = None) -> dict:
    """独立只读校验。receipt_ref 为空时扫描 root/build-receipt/receipts/*.json。"""
    if receipt_ref is not None:
        rroot = Path(root).expanduser().resolve() if root is not None else None
        rpath = _locate_receipt(receipt_ref, rroot)
        rootp = _resolve_root_for_receipt(rpath, root)
        if not rpath.is_file():
            _err("NF-BRC-002", f"生产证明不存在：{rpath}", path=str(rpath))
        ins = _inspect(rpath, rootp, trusted_public_keys=trusted_public_keys)
        return _build_verify_result("receipt", str(rpath), rootp, [ins])
    rootp = _root(root)
    rdir = rootp / RECEIPTS_REL
    files = sorted(p for p in rdir.glob("*.json") if p.is_file()) if rdir.is_dir() else []
    inspections = [_inspect(p.resolve(), rootp, trusted_public_keys=trusted_public_keys) for p in files]
    return _build_verify_result("root", None, rootp, inspections)


def _failure_code(result: dict) -> str:
    return "NF-BRC-003" if result["state"] == "invalid" else "NF-BRC-004"


def show(receipt_ref: str, root: Path | str | None = None, *, trusted_public_keys: Any = None) -> dict:
    rroot = Path(root).expanduser().resolve() if root is not None else None
    rpath = _locate_receipt(receipt_ref, rroot)
    rootp = _resolve_root_for_receipt(rpath, root)
    ins = _inspect(rpath, rootp, trusted_public_keys=trusted_public_keys)
    vres = _build_verify_result("receipt", str(rpath), rootp, [ins])
    res: dict[str, Any] = {
        "schema": SHOW_SCHEMA,
        "receipt_path": str(rpath),
        "root": str(rootp),
        "state": ins["state"],
        "verified": ins["valid"],
        "id": ins["id"],
        "receipt_digest": ins["receipt_digest"],
        "receipt": ins["receipt"] if ins["valid"] else None,
        "checks": list(VERIFY_CHECKS),
        "issues": ins["issues"],
        "verify": vres,
    }
    if ins.get("signature_check") is not None:
        res["signature_check"] = ins["signature_check"]
    res["show_digest"] = digest(res)
    if not ins["valid"]:
        _err(_failure_code(vres), "生产证明校验未通过（show 只读 fail-closed）：" + _first_issue(vres), result=res)
    return res


def render(receipt_ref: str, root: Path | str | None = None, *, out: Path | str | None = None) -> dict:
    rroot = Path(root).expanduser().resolve() if root is not None else None
    rpath = _locate_receipt(receipt_ref, rroot)
    rootp = _resolve_root_for_receipt(rpath, root)
    ins = _inspect(rpath, rootp)
    vres = _build_verify_result("receipt", str(rpath), rootp, [ins])
    if not ins["valid"]:
        _err(_failure_code(vres), "生产证明校验未通过（render 只读 fail-closed）：" + _first_issue(vres), result=vres)
    receipt = ins["receipt"]
    text = receipt["human"]
    res: dict[str, Any] = {"schema": RENDER_SCHEMA, "id": receipt["id"], "receipt_digest": receipt["receipt_digest"],
                           "text": text}
    if out is not None:
        outp = Path(out).expanduser().resolve()
        if outp.exists() and outp.is_dir():
            _err("NF-BRC-001", f"--out 不是普通文件路径：{outp}", path=str(outp))
        _atomic_write(outp, (text + "\n").encode("utf-8"))
        res["out"] = str(outp)
    res["render_digest"] = digest({k: v for k, v in res.items() if k != "render_digest"})
    return res


def list_receipts(root: Path | str | None = None) -> dict:
    rootp = _root(root)
    rdir = rootp / RECEIPTS_REL
    files = sorted(p for p in rdir.glob("*.json") if p.is_file()) if rdir.is_dir() else []
    rows: list[dict] = []
    for p in files:
        ins = _inspect(p.resolve(), rootp)
        rec = ins["receipt"] if isinstance(ins["receipt"], dict) else {}
        order = rec.get("order") if isinstance(rec.get("order"), dict) else {}
        rows.append({"receipt_path": str(p.resolve()), "id": ins["id"], "state": ins["state"], "valid": ins["valid"],
                     "receipt_digest": ins["receipt_digest"], "order_id": order.get("id"), "created_at": rec.get("created_at"),
                     "by": rec.get("by"), "counts": ins["counts"], "issues": ins["issues"]})
    counts = {"receipts": len(rows), "valid": sum(1 for x in rows if x["state"] == "current"),
              "invalid": sum(1 for x in rows if x["state"] == "invalid"),
              "stale": sum(1 for x in rows if x["state"] == "stale")}
    res: dict[str, Any] = {"schema": LIST_SCHEMA, "root": str(rootp), "receipts": rows, "counts": counts}
    res["list_digest"] = digest(res)
    return res


def _first_issue(result: dict) -> str:
    if result.get("issues"):
        it = result["issues"][0]
        return it["code"] + " path=" + it["path"] + (" file=" + it["file"] if it.get("file") else "") + " — " + it["message"]
    return "unknown"
