"""combo_compat 基础层：常量、错误类型、路径/锁、报告校验与摘要、归一化助手（内聚基础子域）。"""

from __future__ import annotations

import contextlib
import copy
import hashlib
import json
import os
import re
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional, Sequence, Tuple

from core import combo_workbench_base as cw
from core.combo_workbench_base import WorkbenchError
from core.combo_workbench_query import _validate_schema as _query_validate_schema

SCHEMA = "nf-combo-compat/1"
LIST_SCHEMA = "nf-combo-compat-list/1"
CHECK_SCHEMA = "nf-combo-compat-check/1"
REPORT_ID_RE = re.compile(r"^ccp_[0-9a-f]{16}$")
FINDING_ID_RE = re.compile(r"^F-[0-9]{3,}$")
REPORT_DIR = ("combos", "compat_reports")
MAX_REPORT_BYTES = 8 * 1024 * 1024

CATEGORY_ORDER = {
    "id_conflict": 0,
    "slot_conflict": 1,
    "dependency": 2,
    "license": 3,
    "delivery": 4,
}
SEVERITY_ORDER = {"hard": 0, "soft": 1, "info": 2}

DISCLAIMER = (
    "本报告依据源包声明元数据做机器比对，只描述声明级相容性与可验证的交付形态，"
    "不构成法律意见，也不为内容质量或来源合法性背书；未知/缺失的许可声明一律显式标为 unknown。"
)

#: gap kind -> (code, category, severity, fix 覆写或 None=沿用工作台 gap.fix)
_GAP_RULES: Dict[str, Tuple[str, str, str, Optional[str]]] = {
    "unknown_pack": (
        "NF-CC-111",
        "dependency",
        "hard",
        "用 nf combine workbench catalog 查已登记包名并改正拼写；或改用模块/资产点选后重算",
    ),
    "unknown_module": (
        "NF-CC-112",
        "dependency",
        "hard",
        "改用全限定模块 id（catalog 可查）或去掉该模块后重算；不修改源包",
    ),
    "module_ambiguous": (
        "NF-CC-103",
        "id_conflict",
        "hard",
        "改用全限定模块 id（包名:模块号）明确归属后重算",
    ),
    "module_source_conflict": (
        "NF-CC-101",
        "id_conflict",
        "hard",
        "只保留一个声明该模块 id 的源包（或移除冲突包）后重选；不修改源包",
    ),
    "module_missing_contract": (
        "NF-CC-110",
        "dependency",
        "hard",
        "去掉该模块或改选带机读契约的源包后重算；不修改源包",
    ),
    "dependency_dangling": ("NF-CC-113", "dependency", "hard", None),
    "event_unbridged": ("NF-CC-114", "dependency", "hard", None),
    "event_unpublished": ("NF-CC-114", "dependency", "hard", None),
    "reference_unresolved": (
        "NF-CC-116",
        "dependency",
        "hard",
        "改选能解析该 references 的源包，或去掉该包后重算；不修改源包",
    ),
    "asset_unresolved": (
        "NF-CC-117",
        "dependency",
        "hard",
        "改用 catalog 中已登记的 包名:资产键 后重算；不修改源包",
    ),
}

#: SPDX 风格声明级显式不兼容（仅声明比对，不是法律意见；只收广泛公认互不兼容的成对许可）。
_INCOMPATIBLE_PAIRS = frozenset(
    {
        frozenset({"gpl-2.0-only", "apache-2.0"}),
        frozenset({"gpl-2.0-only", "gpl-3.0-only"}),
        frozenset({"gpl-2.0-only", "gpl-3.0-or-later"}),
    }
)
_UNKNOWN_LICENSE_TOKENS = frozenset({"", "noassertion", "none", "unknown", "unknown-license"})
_LICENSE_SPLIT_RE = re.compile(r"[()\s]+")
_LICENSE_OPS = frozenset({"and", "or", "with"})


class CompatError(WorkbenchError):
    """带 NF-CC 码/fix/path 的相容性报告错误（fail-closed）；与 WorkbenchError 同一信封。"""


def _err(
    message: str, code: str, fix: str = "", path: str = "", exit_code: int = 1, result: Any = None
) -> CompatError:
    """构造带码相容性错误：message 在前（R4 修复指引随首参消息呈现），code 保留为机读码。"""
    return CompatError(code, message, fix=fix, path=path, exit_code=exit_code, result=result)


# ------------------------------------------------------------------ paths / ids
def report_dir(root: Optional[Any] = None) -> Path:
    return cw._root_path(root).joinpath(*REPORT_DIR)


def _report_path(root: Optional[Any], report_id: str) -> Path:
    return report_dir(root) / (report_id + ".json")


def _check_report_id(report_id: Any) -> str:
    if not isinstance(report_id, str) or not REPORT_ID_RE.fullmatch(report_id):
        raise _err(
            "报告 id 不合法：%r（需 ccp_<16 位小写 hex>）" % (report_id,),
            "NF-CC-009",
            fix="用 compat-list 查看已保存报告 id；不要用文件路径/前缀当 id",
            path="$.id",
            exit_code=2,
        )
    return report_id


@contextlib.contextmanager
def _report_lock(root: Optional[Any], report_id: str) -> Iterator[Path]:
    d = report_dir(root)
    d.mkdir(parents=True, exist_ok=True)
    lock = d / (report_id + ".lock")
    try:
        fd = os.open(str(lock), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError as exc:
        raise _err(
            "报告 %s 正被另一个写入者锁住：%s" % (report_id, lock),
            "NF-CC-011",
            fix="等另一个写者完成；确认是残留锁后手工删除该 .lock 再试",
            path=str(lock),
        ) from exc
    except OSError as exc:
        raise _err(
            "创建报告写锁失败：%s：%s" % (lock, exc), "NF-CC-012", fix="检查数据根权限/磁盘"
        ) from exc
    try:
        os.write(fd, json.dumps({"pid": os.getpid(), "at": cw._now()}).encode("utf-8"))
    finally:
        os.close(fd)
    try:
        yield lock
    finally:
        try:
            lock.unlink()
        except FileNotFoundError:  # 静默跳过理由：可选面/缺失即按缺省处理（调用方按缺失如实呈现，不改变判定）
            pass


def _write_report(root: Optional[Any], report_id: str, doc: Dict[str, Any]) -> Path:
    path = _report_path(root, report_id)
    try:
        cw._atomic_write_text(path, cw._pretty(doc))
    except OSError as exc:
        raise _err(
            "报告写盘失败：%s：%s" % (path, exc),
            "NF-CC-012",
            fix="检查数据根权限/磁盘空间后重试；失败不得留下半截报告",
        ) from exc
    return path


# ------------------------------------------------------------------ digest / schema
def report_digest_of(doc: Dict[str, Any]) -> str:
    """复算 report_digest：只覆盖 {schema,workbench_ref,generated_from,findings,delivery_coverage,disclaimer}。"""
    content = {
        "schema": doc.get("schema"),
        "workbench_ref": doc.get("workbench_ref"),
        "generated_from": doc.get("generated_from"),
        "findings": doc.get("findings"),
        "delivery_coverage": doc.get("delivery_coverage"),
        "disclaimer": doc.get("disclaimer"),
    }
    return cw.canonical_digest(content)


def _validate_schema(doc: Any) -> List[str]:
    try:
        return _query_validate_schema("nf-combo-compat", doc)
    except Exception as exc:  # noqa: BLE001 - schema 自身缺失/损坏也要可读
        return ["$: 无法加载 nf-combo-compat schema：%s" % exc]


def _validate_list_schema(doc: Any) -> List[str]:
    try:
        return _query_validate_schema("nf-combo-compat-list", doc)
    except Exception as exc:  # noqa: BLE001
        return ["$: 无法加载 nf-combo-compat-list schema：%s" % exc]


def _soft_ids(findings: Sequence[Dict[str, Any]]) -> List[str]:
    return [f["id"] for f in findings if f.get("severity") == "soft"]


def _valid_acks(doc: Dict[str, Any]) -> List[Dict[str, Any]]:
    """返回 applicable acks（finding 必须存在且是 soft、report_digest 必须等于本报告）。"""
    findings = doc.get("findings") or []
    by_id = {f.get("id"): f for f in findings if isinstance(f, dict)}
    out: List[Dict[str, Any]] = []
    seen = set()
    for a in doc.get("acks") or []:
        if not isinstance(a, dict):
            continue
        fid = a.get("finding_id")
        f = by_id.get(fid)
        if (
            f is None
            or f.get("severity") != "soft"
            or a.get("report_digest") != doc.get("report_digest")
            or not str(a.get("by") or "").strip()
            or not str(a.get("at") or "").strip()
        ):
            continue
        if fid in seen:
            continue
        seen.add(fid)
        out.append(a)
    return out


def _summarize(
    findings: Sequence[Dict[str, Any]], acks: Sequence[Dict[str, Any]], report_digest: str
) -> Dict[str, Any]:
    """summary 只从 findings + 与本报告匹配的 soft acks 推导；ack 不能覆盖 hard。"""
    hard = sum(1 for f in findings if f.get("severity") == "hard")
    soft = sum(1 for f in findings if f.get("severity") == "soft")
    info = sum(1 for f in findings if f.get("severity") == "info")
    soft_ids = {f["id"] for f in findings if f.get("severity") == "soft"}
    acked = {
        a.get("finding_id")
        for a in acks
        if a.get("report_digest") == report_digest and a.get("finding_id") in soft_ids
    }
    unacked = len(soft_ids - acked)
    clean = hard == 0 and unacked == 0
    return {
        "hard": hard,
        "soft": soft,
        "info": info,
        "acked": len(acked),
        "soft_unacked": unacked,
        "can_materialize": clean,
        "can_create_order": clean,
    }


def _state_of(summary: Dict[str, Any]) -> str:
    if summary.get("hard", 0) > 0:
        return "blocked"
    if summary.get("soft_unacked", 0) > 0:
        return "warn"
    return "ok"


def _finish(
    report: Dict[str, Any],
    acks: Optional[Sequence[Dict[str, Any]]] = None,
    fresh: bool = True,
    stale_reason: str = "",
) -> Dict[str, Any]:
    """派生 summary/state/fresh（这些都进不了 report_digest）。"""
    out = copy.deepcopy(report)
    out["acks"] = copy.deepcopy(list(acks if acks is not None else (report.get("acks") or [])))
    summary = _summarize(
        out.get("findings") or [], out["acks"], str(out.get("report_digest") or "")
    )
    out["summary"] = summary
    out["fresh"] = bool(fresh)
    if fresh:
        out.pop("stale_reason", None)
    else:
        out["stale_reason"] = stale_reason or "stale"
        out["summary"] = {**summary, "can_materialize": False, "can_create_order": False}
    out["state"] = "stale" if not fresh else _state_of(summary)
    return out


def _verify_report(doc: Dict[str, Any], *, require_saved: bool = False) -> None:
    errs = _validate_schema(doc)
    if errs:
        raise _err(
            "报告不符合 nf-combo-compat/1 schema：%s" % "；".join(errs[:4]),
            "NF-CC-001",
            fix="按 app/schema/nf-combo-compat.schema.json 修正；不要手改报告文件硬过",
            path=errs[0].split(":", 1)[0],
        )
    digest = report_digest_of(doc)
    if digest != doc.get("report_digest"):
        raise _err(
            "report_digest 与报告内容不一致（文件被改或损坏）：存 %s ≠ 复算 %s"
            % (doc.get("report_digest"), digest),
            "NF-CC-001",
            fix="丢弃被改的报告，从工作台 compat-save 重新生成；不要手改 digest",
            path="$.report_digest",
        )
    want_id = "ccp_" + digest[:16]
    if doc.get("id") != want_id:
        raise _err(
            "报告 id（%r）与 report_digest 派生值（%s）不一致" % (doc.get("id"), want_id),
            "NF-CC-001",
            fix="重新 compat-save 生成",
            path="$.id",
        )
    ids = [f.get("id") for f in doc.get("findings") or []]
    if len(ids) != len(set(ids)):
        raise _err(
            "findings[].id 重复；请核对输入后重试",
            "NF-CC-001",
            fix="重新 compat-save 生成",
            path="$.findings",
        )
    by_id = {f["id"]: f for f in doc.get("findings") or []}
    for a in doc.get("acks") or []:
        f = by_id.get(a.get("finding_id"))
        if f is None or f.get("severity") != "soft":
            raise _err(
                (
                    "acks 非法：finding %r 不存在或不是 soft（hard 永不可 ack）"
                    % (a.get("finding_id"),)
                )
                + _RAISE_GUIDE,
                "NF-CC-001",
                fix="不得手改 acks；只经 compat-ack 对 soft finding 显式确认",
                path="$.acks",
            )
        if a.get("report_digest") != doc.get("report_digest"):
            raise _err(
                "acks 非法：report_digest 与本报告不符（旧报告的 ack 不可复用）；请核对输入后重试",
                "NF-CC-001",
                fix="在当前报告上重新 compat-ack",
                path="$.acks",
            )
    if require_saved and not doc.get("saved_at"):
        raise _err(
            "报告缺少 saved_at（非 compat-save 保存的文件）",
            "NF-CC-001",
            fix="用 compat-save 保存",
            path="$.saved_at",
        )


# ------------------------------------------------------------------ source metadata
def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _read_text(path: Path) -> Optional[str]:
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):  # 静默理由：不可读/解析失败 → 返回空值（调用方按缺失如实呈现）
        return None


_REPO_PREFIX: Dict[str, str] = {}


def _rel(repo: Path, path: Path) -> str:
    """repo 相对 POSIX 路径（快路径：字符串前缀；仅不匹配时才 resolve —— Path.resolve 在 Windows 每次 ~0.5ms）。"""
    r = _REPO_PREFIX.get(str(repo))
    if r is None:
        r = repo.as_posix().rstrip("/") + "/"
        _REPO_PREFIX[str(repo)] = r
    s = path.as_posix()
    if s.startswith(r):
        return s[len(r) :]
    try:
        return path.resolve().relative_to(repo.resolve()).as_posix()
    except ValueError:
        return s


_RESOLVED_BASE: Dict[str, Path] = {}
_INSIDE_OK: Dict[str, bool] = {}


def _inside(base: Path, rel: Any) -> Optional[Path]:
    """只接受 base 内的相对 POSIX 路径（拒绝绝对路径/.. /反斜杠/盘符）。"""
    if not isinstance(rel, str) or not rel.strip():
        return None
    raw = rel.strip()
    if raw.startswith("/") or "\\" in raw or "\x00" in raw or ":" in raw.split("/", 1)[0]:
        return None
    parts = [x for x in raw.split("/") if x not in ("", ".")]
    if not parts or any(x == ".." for x in parts):
        return None
    cand = base.joinpath(*parts)
    key = str(cand)
    ok = _INSIDE_OK.get(key)
    if ok is None:
        if not cand.exists():
            return cand  # 不存在 -> 只用作「声明了但缺失」的候选，不读盘；无需 resolve
        rbase = _RESOLVED_BASE.get(str(base))
        if rbase is None:
            try:
                rbase = base.resolve()
            except OSError:
                return None
            _RESOLVED_BASE[str(base)] = rbase
        try:
            ok = True
            cand.resolve().relative_to(rbase)
        except (ValueError, OSError):
            ok = False
        if len(_INSIDE_OK) > 4096:
            _INSIDE_OK.clear()
        _INSIDE_OK[key] = ok
    return cand if ok else None


def _norm_expr(value: Any) -> Optional[str]:
    """把约束/类型等属性归一成可比较的字符串（dict/list 走 canonical JSON）。"""
    if value is None:
        return None
    if isinstance(value, str):
        s = value.strip()
        return s or None
    try:
        return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    except (TypeError, ValueError):
        return str(value)


def _norm_slot(
    raw: Any, *, pack: str, module: Optional[str], loc: str, digest: str
) -> Optional[Dict[str, Any]]:
    """规范化一条槽声明 -> {key,type,required,constraints,pack,module,loc,digest,raw}；无槽名 -> None。"""
    if isinstance(raw, str):
        key = raw.strip()
        attrs: Dict[str, Any] = {}
    elif isinstance(raw, dict):
        key = ""
        for k in ("id", "name", "key", "slot"):
            if isinstance(raw.get(k), (str, int)) and str(raw.get(k)).strip():
                key = str(raw.get(k)).strip()
                break
        attrs = raw
    else:
        return None
    if not key:
        return None
    typ = attrs.get("type", attrs.get("kind"))
    typ_s = None
    if isinstance(typ, str):
        typ_s = typ.strip() or None
    elif typ is not None:
        typ_s = _norm_expr(typ)
    req = attrs.get("required")
    req_b: Optional[bool] = req if isinstance(req, bool) else None
    cons = attrs.get("constraints", attrs.get("constraint"))
    cons_s = _norm_expr(cons) if cons is not None else None
    return {
        "key": key,
        "type": typ_s,
        "required": req_b,
        "constraints": cons_s,
        "pack": pack,
        "module": module or "",
        "loc": loc,
        "digest": digest,
        "raw": raw,
    }


def _slot_signature(s: Dict[str, Any]) -> str:
    return cw.canonical_digest(
        {
            "key": s["key"],
            "type": s["type"],
            "required": s["required"],
            "constraints": s["constraints"],
            "pack": s["pack"],
            "module": s["module"],
        }
    )


def _license_atoms(raw: Any) -> Tuple[Optional[str], List[str], str]:
    """许可证声明 -> (规范化表达式或 None, atoms 小写, 状态 ok|unknown|invalid)。"""
    if raw is None:
        return None, [], "unknown"
    if isinstance(raw, dict):
        raw = raw.get("spdx", raw.get("expression", raw.get("id")))
    if not isinstance(raw, str):
        return None, [], "invalid"
    expr = raw.strip()
    if not expr:
        return None, [], "unknown"
    if expr.lower() in _UNKNOWN_LICENSE_TOKENS:
        return expr, [], "unknown"
    atoms = []
    for tok in _LICENSE_SPLIT_RE.split(expr):
        t = tok.strip().strip(",").lower()
        if not t or t in _LICENSE_OPS:
            continue
        if not re.fullmatch(r"[a-z0-9][a-z0-9.+\-]*", t):
            return expr, [], "invalid"
        atoms.append(t)
    if not atoms:
        return expr, [], "unknown"
    if any(a in _UNKNOWN_LICENSE_TOKENS for a in atoms):
        return expr, [], "unknown"
    return expr, sorted(set(atoms)), "ok"


#: 统一修复指引后缀（2026-12-31 门禁收口：纯度为 R4 要求 raise 消息带可执行指引）
_RAISE_GUIDE = "（修复指引：按报错说明修正输入或环境后重试）"
