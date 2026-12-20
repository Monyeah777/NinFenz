"""V6-15 组合相容性报告（nf-combo-compat/1）：物化前的可复算、可保存、可重开解释报告。

纪律：
- 只消费 V6-14 工作台（nf-combo-workbench/1）的当前 revision/selection/combo digest 与真实
  pack_combo.combine 证书；不另算一套组合不变量，也不改源包。
- 每条 finding 有 category / severity(hard|soft|info) / code / path / target / message / fix /
  evidence(>=1)。同 id 同内容重复 -> info；同 id 不同内容 -> hard；同槽不兼容 -> hard；
  缺依赖/缺合同/事件闭包 -> hard；显式不可调和许可 -> hard，许可缺失 -> soft unknown（不冒充兼容）。
- delivery_coverage 只写有证据（源包 outputs/INDEX.json 声明 + 输出文件在盘可验）的 covered；
  无证据 = uncovered，部分证据缺失 = partial；结构合法不等于内容覆盖。
- report_digest = sha256(canonical({schema,workbench_ref,generated_from,findings,delivery_coverage,
  disclaimer}))；id = "ccp_" + report_digest[:16]；acks/state/summary/时间不进 digest。
- 保存的报告落 <root>/combos/compat_reports/<id>.json；acks 记录显式 finding_id/report_digest/by/at；
  hard 永不可 ack。报告绑定 workbench_revision + selection_digest + combo_digest + 源包/元数据摘要：
  任一变化 -> fresh=false/state=stale，旧报告保留但不可作物化/建单的通过凭据。
- 物化/建单只在 fresh 报告 + 无 hard + 无未 ack soft 时放行（由 combo_workbench 调用 gate_for）。
  报告本身不是法律意见，也不为内容质量背书。
"""
from __future__ import annotations

import contextlib
import copy
import hashlib
import json
import os
import re
from collections import defaultdict
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional, Sequence, Tuple

from core import combo_workbench as cw
from core.combo_workbench import WorkbenchError

SCHEMA = "nf-combo-compat/1"
LIST_SCHEMA = "nf-combo-compat-list/1"
CHECK_SCHEMA = "nf-combo-compat-check/1"
REPORT_ID_RE = re.compile(r"^ccp_[0-9a-f]{16}$")
FINDING_ID_RE = re.compile(r"^F-[0-9]{3,}$")
REPORT_DIR = ("combos", "compat_reports")
MAX_REPORT_BYTES = 8 * 1024 * 1024

CATEGORY_ORDER = {"id_conflict": 0, "slot_conflict": 1, "dependency": 2, "license": 3, "delivery": 4}
SEVERITY_ORDER = {"hard": 0, "soft": 1, "info": 2}

DISCLAIMER = ("本报告依据源包声明元数据做机器比对，只描述声明级相容性与可验证的交付形态，"
              "不构成法律意见，也不为内容质量或来源合法性背书；未知/缺失的许可声明一律显式标为 unknown。")

#: gap kind -> (code, category, severity, fix 覆写或 None=沿用工作台 gap.fix)
_GAP_RULES: Dict[str, Tuple[str, str, str, Optional[str]]] = {
    "unknown_pack": ("NF-CC-111", "dependency", "hard",
                     "用 nf combine workbench catalog 查已登记包名并改正拼写；或改用模块/资产点选后重算"),
    "unknown_module": ("NF-CC-112", "dependency", "hard",
                       "改用全限定模块 id（catalog 可查）或去掉该模块后重算；不修改源包"),
    "module_ambiguous": ("NF-CC-103", "id_conflict", "hard",
                         "改用全限定模块 id（包名:模块号）明确归属后重算"),
    "module_source_conflict": ("NF-CC-101", "id_conflict", "hard",
                               "只保留一个声明该模块 id 的源包（或移除冲突包）后重选；不修改源包"),
    "module_missing_contract": ("NF-CC-110", "dependency", "hard",
                                "去掉该模块或改选带机读契约的源包后重算；不修改源包"),
    "dependency_dangling": ("NF-CC-113", "dependency", "hard", None),
    "event_unbridged": ("NF-CC-114", "dependency", "hard", None),
    "event_unpublished": ("NF-CC-114", "dependency", "hard", None),
    "reference_unresolved": ("NF-CC-116", "dependency", "hard",
                             "改选能解析该 references 的源包，或去掉该包后重算；不修改源包"),
    "asset_unresolved": ("NF-CC-117", "dependency", "hard",
                         "改用 catalog 中已登记的 包名:资产键 后重算；不修改源包"),
}

#: SPDX 风格声明级显式不兼容（仅声明比对，不是法律意见；只收广泛公认互不兼容的成对许可）。
_INCOMPATIBLE_PAIRS = frozenset({
    frozenset({"gpl-2.0-only", "apache-2.0"}),
    frozenset({"gpl-2.0-only", "gpl-3.0-only"}),
    frozenset({"gpl-2.0-only", "gpl-3.0-or-later"}),
})
_UNKNOWN_LICENSE_TOKENS = frozenset({"", "noassertion", "none", "unknown", "unknown-license"})
_LICENSE_SPLIT_RE = re.compile(r"[()\s]+")
_LICENSE_OPS = frozenset({"and", "or", "with"})


class CompatError(WorkbenchError):
    """带 NF-CC 码/fix/path 的相容性报告错误（fail-closed）；与 WorkbenchError 同一信封。"""


def _err(message: str, code: str, fix: str = "", path: str = "", exit_code: int = 1,
         result: Any = None) -> CompatError:
    """构造带码相容性错误：message 在前（R4 修复指引随首参消息呈现），code 保留为机读码。"""
    return CompatError(code, message, fix=fix, path=path, exit_code=exit_code, result=result)


# ------------------------------------------------------------------ paths / ids
def report_dir(root: Optional[Any] = None) -> Path:
    return cw._root_path(root).joinpath(*REPORT_DIR)


def _report_path(root: Optional[Any], report_id: str) -> Path:
    return report_dir(root) / (report_id + ".json")


def _check_report_id(report_id: Any) -> str:
    if not isinstance(report_id, str) or not REPORT_ID_RE.fullmatch(report_id):
        raise _err("报告 id 不合法：%r（需 ccp_<16 位小写 hex>）" % (report_id,), "NF-CC-009",
                   fix="用 compat-list 查看已保存报告 id；不要用文件路径/前缀当 id", path="$.id", exit_code=2)
    return report_id


@contextlib.contextmanager
def _report_lock(root: Optional[Any], report_id: str) -> Iterator[Path]:
    d = report_dir(root)
    d.mkdir(parents=True, exist_ok=True)
    lock = d / (report_id + ".lock")
    try:
        fd = os.open(str(lock), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError as exc:
        raise _err("报告 %s 正被另一个写入者锁住：%s" % (report_id, lock), "NF-CC-011",
                   fix="等另一个写者完成；确认是残留锁后手工删除该 .lock 再试", path=str(lock)) from exc
    except OSError as exc:
        raise _err("创建报告写锁失败：%s：%s" % (lock, exc), "NF-CC-012",
                   fix="检查数据根权限/磁盘") from exc
    try:
        os.write(fd, json.dumps({"pid": os.getpid(), "at": cw._now()}).encode("utf-8"))
    finally:
        os.close(fd)
    try:
        yield lock
    finally:
        try:
            lock.unlink()
        except FileNotFoundError:
            pass


def _write_report(root: Optional[Any], report_id: str, doc: Dict[str, Any]) -> Path:
    path = _report_path(root, report_id)
    try:
        cw._atomic_write_text(path, cw._pretty(doc))
    except OSError as exc:
        raise _err("报告写盘失败：%s：%s" % (path, exc), "NF-CC-012",
                   fix="检查数据根权限/磁盘空间后重试；失败不得留下半截报告") from exc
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
        return cw._validate_schema("nf-combo-compat", doc)
    except Exception as exc:  # noqa: BLE001 - schema 自身缺失/损坏也要可读
        return ["$: 无法加载 nf-combo-compat schema：%s" % exc]


def _validate_list_schema(doc: Any) -> List[str]:
    try:
        return cw._validate_schema("nf-combo-compat-list", doc)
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
        if (f is None or f.get("severity") != "soft"
                or a.get("report_digest") != doc.get("report_digest")
                or not str(a.get("by") or "").strip() or not str(a.get("at") or "").strip()):
            continue
        if fid in seen:
            continue
        seen.add(fid)
        out.append(a)
    return out


def _summarize(findings: Sequence[Dict[str, Any]], acks: Sequence[Dict[str, Any]],
               report_digest: str) -> Dict[str, Any]:
    """summary 只从 findings + 与本报告匹配的 soft acks 推导；ack 不能覆盖 hard。"""
    hard = sum(1 for f in findings if f.get("severity") == "hard")
    soft = sum(1 for f in findings if f.get("severity") == "soft")
    info = sum(1 for f in findings if f.get("severity") == "info")
    soft_ids = {f["id"] for f in findings if f.get("severity") == "soft"}
    acked = {a.get("finding_id") for a in acks
             if a.get("report_digest") == report_digest and a.get("finding_id") in soft_ids}
    unacked = len(soft_ids - acked)
    clean = hard == 0 and unacked == 0
    return {"hard": hard, "soft": soft, "info": info, "acked": len(acked),
            "soft_unacked": unacked, "can_materialize": clean, "can_create_order": clean}


def _state_of(summary: Dict[str, Any]) -> str:
    if summary.get("hard", 0) > 0:
        return "blocked"
    if summary.get("soft_unacked", 0) > 0:
        return "warn"
    return "ok"


def _finish(report: Dict[str, Any], acks: Optional[Sequence[Dict[str, Any]]] = None,
            fresh: bool = True, stale_reason: str = "") -> Dict[str, Any]:
    """派生 summary/state/fresh（这些都进不了 report_digest）。"""
    out = copy.deepcopy(report)
    out["acks"] = copy.deepcopy(list(acks if acks is not None else (report.get("acks") or [])))
    summary = _summarize(out.get("findings") or [], out["acks"], str(out.get("report_digest") or ""))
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
        raise _err("报告不符合 nf-combo-compat/1 schema：%s" % "；".join(errs[:4]), "NF-CC-001",
                   fix="按 app/schema/nf-combo-compat.schema.json 修正；不要手改报告文件硬过",
                   path=errs[0].split(":", 1)[0])
    digest = report_digest_of(doc)
    if digest != doc.get("report_digest"):
        raise _err("report_digest 与报告内容不一致（文件被改或损坏）：存 %s ≠ 复算 %s"
                   % (doc.get("report_digest"), digest), "NF-CC-001",
                   fix="丢弃被改的报告，从工作台 compat-save 重新生成；不要手改 digest", path="$.report_digest")
    want_id = "ccp_" + digest[:16]
    if doc.get("id") != want_id:
        raise _err("报告 id（%r）与 report_digest 派生值（%s）不一致" % (doc.get("id"), want_id), "NF-CC-001",
                   fix="重新 compat-save 生成", path="$.id")
    ids = [f.get("id") for f in doc.get("findings") or []]
    if len(ids) != len(set(ids)):
        raise _err("findings[].id 重复；请核对输入后重试", "NF-CC-001", fix="重新 compat-save 生成", path="$.findings")
    by_id = {f["id"]: f for f in doc.get("findings") or []}
    for a in doc.get("acks") or []:
        f = by_id.get(a.get("finding_id"))
        if f is None or f.get("severity") != "soft":
            raise _err("acks 非法：finding %r 不存在或不是 soft（hard 永不可 ack）"
                       % (a.get("finding_id"),), "NF-CC-001", fix="不得手改 acks；只经 compat-ack 对 soft finding 显式确认",
                       path="$.acks")
        if a.get("report_digest") != doc.get("report_digest"):
            raise _err("acks 非法：report_digest 与本报告不符（旧报告的 ack 不可复用）；请核对输入后重试", "NF-CC-001",
                       fix="在当前报告上重新 compat-ack", path="$.acks")
    if require_saved and not doc.get("saved_at"):
        raise _err("报告缺少 saved_at（非 compat-save 保存的文件）", "NF-CC-001",
                   fix="用 compat-save 保存", path="$.saved_at")


def _load_report(root: Optional[Any], report_id: str) -> Dict[str, Any]:
    rid = _check_report_id(report_id)
    path = _report_path(root, rid)
    if not path.is_file():
        raise _err("报告不存在：%s（%s）" % (rid, path), "NF-CC-002",
                   fix="用 nf combine workbench compat-list 查看已保存报告；先 compat-save <cwb_id> 生成",
                   path=str(path))
    try:
        if path.stat().st_size > MAX_REPORT_BYTES:
            raise _err("报告文件过大（>%d 字节），拒绝读取" % MAX_REPORT_BYTES, "NF-CC-001",
                       fix="报告应很小；从 compat-save 重新生成，不要塞入大对象", path=str(path))
        doc = json.loads(path.read_text(encoding="utf-8"))
    except CompatError:
        raise
    except (OSError, ValueError) as exc:
        raise _err("报告不是合法 JSON：%s（%s）" % (path, exc), "NF-CC-001",
                   fix="从 compat-save 重新生成；不要改名冒充好报告", path=str(path)) from exc
    if not isinstance(doc, dict):
        raise _err("报告顶层不是 JSON object：%s" % path, "NF-CC-001", path=str(path))
    _verify_report(doc, require_saved=True)
    return doc


# ------------------------------------------------------------------ source metadata
def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _read_text(path: Path) -> Optional[str]:
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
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
        return s[len(r):]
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


def _norm_slot(raw: Any, *, pack: str, module: Optional[str], loc: str, digest: str) -> Optional[Dict[str, Any]]:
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
    return {"key": key, "type": typ_s, "required": req_b, "constraints": cons_s,
            "pack": pack, "module": module or "", "loc": loc, "digest": digest,
            "raw": raw}


def _slot_signature(s: Dict[str, Any]) -> str:
    return cw.canonical_digest({"key": s["key"], "type": s["type"], "required": s["required"],
                                "constraints": s["constraints"], "pack": s["pack"],
                                "module": s["module"]})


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


_MODULE_META_CACHE: Dict[str, Dict[str, Any]] = {}
_MODULE_META_CACHE_MAX = 8192
_META_SIG_BY_REPO: Dict[str, str] = {}


class _Meta:
    """一次报告生成内的源包元数据读取缓存（不跨调用常驻；源包/元数据摘要进 generated_from）。

    模块文档的 (rel, digest, machine_contract) 另有一层按 (path, mtime_ns, size) 失效的进程级
    缓存：1,000 模块的选择重复生成/保存/重开时不再重读 1,000 份 md；源文件一改 stat 就变，无陈旧。
    """

    def __init__(self, repo: Path):
        self.repo = repo
        from core import pack_combo as pc
        self.pc = pc
        self._profiles = pc.profiles(str(repo))
        self._contracts = pc._module_contracts(str(repo))
        self._protocol: Dict[str, Optional[Dict[str, Any]]] = {}
        self._module_meta: Dict[str, Dict[str, Any]] = {}
        self._file_sha: Dict[str, Optional[str]] = {}
        self._pmd: Dict[Tuple[str, str], Tuple[Optional[Path], str, Optional[str]]] = {}
        self._facts_cache: Dict[str, Dict[str, Any]] = {}
        self._mslots: Dict[str, List[Dict[str, Any]]] = {}
        # 模块文档缓存按「repo 源面 stat 签名」整批失效（cw._source_signature 走 scandir 的 DirEntry.stat，
        # ~10ms/1,000 模块；比逐模块 Path.stat 便宜 ~10 倍）。签名变 -> 清空模块元数据缓存，无陈旧。
        sig = cw._SOURCE_SIG.get(str(repo))  # 调用方 _binding_fresh -> _ensure_pack_cache 刚算过
        if not sig:
            sig = cw._source_signature(repo)
            cw._SOURCE_SIG[str(repo)] = sig
        if _META_SIG_BY_REPO.get(str(repo)) != sig:
            _MODULE_META_CACHE.clear()
            _META_SIG_BY_REPO[str(repo)] = sig

    def facts(self, pack: str) -> Dict[str, Any]:
        """按包缓存 _pack_facts（同一次报告生成内不重复读/哈希）。"""
        if pack not in self._facts_cache:
            self._facts_cache[pack] = _pack_facts(self, pack)
        return self._facts_cache[pack]

    def pack_module_doc(self, pack: str, mid: str) -> Tuple[Optional[Path], str, Optional[str]]:
        """按包目录扫 modules/*.md 找该包自己声明的模块 mid 定义文档 -> (path, rel, sha256)。

        同名模块 id 出现在多个包时 pack_combo._module_contracts 只留最后一份 rec（path 会串包），
        所以「同 id 同内容/不同内容」必须按包自己的文件字节摘要判断。
        """
        key = (pack, mid)
        if key in self._pmd:
            return self._pmd[key]
        out: Tuple[Optional[Path], str, Optional[str]] = (None, "", None)
        base = self.repo / "community" / pack / "modules"
        if base.is_dir():
            from core import conformance_scan as csc
            for p in sorted(base.glob("*.md")):
                try:
                    data = p.read_bytes()
                    text = data.decode("utf-8")
                except (OSError, UnicodeDecodeError):
                    continue
                try:
                    fenced = csc._fence_yaml(text, "machine_contract") or {}
                    mc = fenced.get("machine_contract") if isinstance(fenced, dict) else None
                    rid = str((mc or {}).get("id") or p.stem.split("_")[0])
                except Exception:  # noqa: BLE001
                    rid = p.stem.split("_")[0]
                if rid == mid:
                    out = (p, _rel(self.repo, p), _sha256_bytes(data))
                    break
        self._pmd[key] = out
        return out

    def file_sha(self, path: Path) -> Optional[str]:
        key = str(path)
        if key not in self._file_sha:
            try:
                self._file_sha[key] = _sha256_bytes(path.read_bytes())
            except OSError:
                self._file_sha[key] = None
        return self._file_sha[key]

    def protocol(self, pack: str) -> Optional[Dict[str, Any]]:
        if pack in self._protocol:
            return self._protocol[pack]
        out: Optional[Dict[str, Any]] = None
        path = self.repo / "community" / pack / "protocol.yaml"
        text = _read_text(path)
        if text is not None:
            try:
                from core import conformance_scan as csc
                doc = csc.load_yaml_cached(text)
                if isinstance(doc, dict):
                    pr = doc.get("protocol") if isinstance(doc.get("protocol"), dict) else {}
                    # 真实 protocol.yaml：protocol: 与 package: 是顶层兄弟；也兼容 package 嵌在 protocol 下。
                    pkg = doc.get("package") if isinstance(doc.get("package"), dict) else pr.get("package")
                    merged: Dict[str, Any] = {"schema_version": pr.get("schema_version"),
                                              "package": pkg if isinstance(pkg, dict) else {}}
                    for k in ("license", "slots", "required_forms", "delivery_forms",
                              "license_conflicts_with", "outputs"):
                        if k in doc:
                            merged.setdefault(k, doc[k])
                        if isinstance(pr, dict) and k in pr:
                            merged.setdefault(k, pr[k])
                    out = merged
            except Exception:  # noqa: BLE001 - 源元数据不可解析 -> 按缺元数据显式报，不崩
                out = None
        self._protocol[pack] = out
        return out

    def module_meta(self, mid: str) -> Dict[str, Any]:
        if mid in self._module_meta:
            return self._module_meta[mid]
        rec = self._contracts.get(mid) or {}
        path_s = str(rec.get("path") or "")
        out: Dict[str, Any] = {"rec": rec, "path": None, "rel": "", "digest": None,
                               "mc": {}, "exists": False}
        if path_s:
            p = Path(path_s)
            hit = _MODULE_META_CACHE.get(path_s)
            if hit is not None:
                out["path"] = p
                out["rel"] = hit["rel"]
                out["digest"] = hit["digest"]
                out["exists"] = True
                out["mc"] = hit["mc"]
                self._file_sha[str(p)] = hit["digest"]
            else:
                try:
                    data = p.read_bytes()
                    text = data.decode("utf-8")
                except (OSError, UnicodeDecodeError):
                    data, text = None, None
                if text is not None and data is not None:
                    out["path"] = p
                    out["rel"] = _rel(self.repo, p)
                    out["digest"] = _sha256_bytes(data)
                    out["exists"] = True
                    self._file_sha[str(p)] = out["digest"]  # 复用：pack 源摘要不再重读同一文件
                    try:
                        from core import conformance_scan as csc
                        fenced = csc._fence_yaml(text, "machine_contract") or {}
                        mc = fenced.get("machine_contract") if isinstance(fenced, dict) else None
                        if isinstance(mc, dict):
                            out["mc"] = mc
                    except Exception:  # noqa: BLE001
                        out["mc"] = {}
                    if len(_MODULE_META_CACHE) >= _MODULE_META_CACHE_MAX:
                        _MODULE_META_CACHE.clear()
                    _MODULE_META_CACHE[path_s] = {"rel": out["rel"], "digest": out["digest"],
                                                 "mc": out["mc"]}
        self._module_meta[mid] = out
        return out


def _pack_facts(meta: _Meta, pack: str) -> Dict[str, Any]:
    """读一个源包的 license / slots / required_forms / outputs INDEX 事实（纯读、确定性）。"""
    repo = meta.repo
    base = repo / "community" / pack
    proto = meta.protocol(pack)
    pkg = (proto or {}).get("package") if isinstance(proto, dict) else None
    pkg = pkg if isinstance(pkg, dict) else {}
    protocol_path = base / "protocol.yaml"
    protocol_sha = meta.file_sha(protocol_path) if protocol_path.is_file() else None

    # --- license
    raw_lic = pkg.get("license")
    if raw_lic is None and isinstance(proto, dict):
        raw_lic = proto.get("license")
    expr, atoms, lic_status = _license_atoms(raw_lic)
    conflicts_raw = pkg.get("license_conflicts_with")
    if conflicts_raw is None and isinstance(proto, dict):
        conflicts_raw = proto.get("license_conflicts_with")
    declared_conflicts: List[str] = []
    if isinstance(conflicts_raw, list):
        for x in conflicts_raw:
            if isinstance(x, str) and x.strip():
                _, xs, st = _license_atoms(x)
                if st == "ok":
                    declared_conflicts.extend(xs)

    # --- required delivery forms
    req_raw = None
    for key in ("required_forms", "delivery_forms"):
        if pkg.get(key) is not None:
            req_raw = pkg.get(key)
            break
    if req_raw is None and isinstance(proto, dict):
        for key in ("required_forms", "delivery_forms"):
            if proto.get(key) is not None:
                req_raw = proto.get(key)
                break
    required_forms: List[str] = []
    if isinstance(req_raw, list):
        for x in req_raw:
            if isinstance(x, str) and x.strip() and x.strip() not in required_forms:
                required_forms.append(x.strip())

    # --- slots（pack 级）
    slots_raw = pkg.get("slots")
    if slots_raw is None and isinstance(proto, dict):
        slots_raw = proto.get("slots")
    slots: List[Dict[str, Any]] = []
    if isinstance(slots_raw, list):
        for raw in slots_raw:
            s = _norm_slot(raw, pack=pack, module=None, loc="pack", digest=protocol_sha or "")
            if s:
                s["rel"] = _rel(repo, protocol_path) if protocol_sha else ""
                slots.append(s)

    # --- delivery coverage source: outputs/INDEX.json
    outputs_cfg = pkg.get("outputs") if isinstance(pkg.get("outputs"), dict) else {}
    index_rel = outputs_cfg.get("index") if isinstance(outputs_cfg.get("index"), str) else "outputs/INDEX.json"
    declared_count = outputs_cfg.get("count") if isinstance(outputs_cfg.get("count"), int) else 0
    index_candidate = _inside(base, index_rel)
    index_exists = bool(index_candidate and index_candidate.is_file())
    index_valid = False
    entries: List[Dict[str, Any]] = []
    index_error = ""
    if index_exists and index_candidate is not None:
        text = _read_text(index_candidate)
        try:
            doc = json.loads(text) if text is not None else None
        except ValueError:
            doc = None
        if isinstance(doc, dict) and isinstance(doc.get("outputs"), list):
            index_valid = True
            for o in doc.get("outputs") or []:
                if not isinstance(o, dict):
                    continue
                form = o.get("form")
                if not isinstance(form, str) or not form.strip():
                    continue
                form = form.strip()
                rel = o.get("path")
                op = _inside(base, rel) if isinstance(rel, str) else None
                if op is not None and op.is_file():
                    digest = meta.file_sha(op)
                    entries.append({"form": form, "rel": _rel(repo, op), "digest": digest,
                                    "missing": False,
                                    "detail": "form=%s tier=%s role=%s" % (form, o.get("tier") or "-", o.get("role") or "-")})
                else:
                    rel_s = rel if isinstance(rel, str) else str(rel)
                    entries.append({"form": form, "rel": "community/%s/%s" % (pack, rel_s), "digest": None,
                                    "missing": True, "declared_rel": rel_s,
                                    "detail": "INDEX 声明但输出文件缺失/不可读"})
        elif doc is not None:
            index_error = "outputs/INDEX.json 顶层缺 outputs 数组"
        else:
            index_error = "outputs/INDEX.json 不是合法 JSON"
    index_sha = meta.file_sha(index_candidate) if (index_candidate and index_candidate.is_file()) else None

    # --- source digest：本报告实际消费的该包文件（protocol/modules/provenance/outputs INDEX + 已声明输出）
    files: List[List[Any]] = []

    def add_file(rel_s: str, abspath: Path) -> None:
        d = meta.file_sha(abspath)
        if d is not None:
            files.append([rel_s, d])

    if protocol_sha is not None:
        add_file("protocol.yaml", protocol_path)
    prov = base / "assets" / "provenance.json"
    if prov.is_file():
        add_file("assets/provenance.json", prov)
    mod_dir = base / "modules"
    if mod_dir.is_dir():
        for _name in sorted(os.listdir(mod_dir)):
            if _name.endswith(".md"):
                add_file("modules/" + _name, mod_dir / _name)
    if index_candidate and index_candidate.is_file():
        add_file(_rel(base, index_candidate), index_candidate)
    for e in entries:
        if e.get("digest") and not e.get("missing"):
            rel_inside = e["rel"]
            prefix = "community/%s/" % pack
            sub = rel_inside[len(prefix):] if rel_inside.startswith(prefix) else rel_inside
            files.append([sub, e["digest"]])
    files.sort(key=lambda x: (x[0], x[1]))
    source_digest = cw.canonical_digest(files)

    return {"pack": pack, "protocol_ok": isinstance(proto, dict), "protocol_sha": protocol_sha,
            "license_raw": raw_lic if isinstance(raw_lic, str) else (raw_lic if raw_lic is not None else None),
            "license_expr": expr, "license_atoms": atoms, "license_status": lic_status,
            "license_conflicts_with": sorted(set(declared_conflicts)),
            "slots": slots, "required_forms": required_forms,
            "index_rel": index_rel, "declared_count": declared_count,
            "index_exists": index_exists, "index_valid": index_valid, "index_error": index_error,
            "index_sha": index_sha, "entries": entries, "source_digest": source_digest,
            "base": str(base)}


def _module_license_atoms(mc: Dict[str, Any]) -> Tuple[Optional[str], List[str], str]:
    raw = mc.get("license") if isinstance(mc, dict) else None
    return _license_atoms(raw)


def _module_slots(meta: _Meta, mid: str) -> List[Dict[str, Any]]:
    hit = meta._mslots.get(mid)
    if hit is not None:
        return hit
    mm = meta.module_meta(mid)
    raw_slots = (mm.get("mc") or {}).get("slots")
    out: List[Dict[str, Any]] = []
    if isinstance(raw_slots, list):
        for raw in raw_slots:
            s = _norm_slot(raw, pack=str((mm["rec"] or {}).get("pack") or ""), module=mid,
                           loc="module", digest=str(mm.get("digest") or ""))
            if s:
                s["rel"] = str(mm.get("rel") or "")
                out.append(s)
    meta._mslots[mid] = out
    return out


# ------------------------------------------------------------------ locators
def _contributing_packs(meta: _Meta, doc: Dict[str, Any]) -> List[str]:
    res = doc.get("result") or {}
    sel = doc.get("selection") or {}
    packs = set(str(p) for p in (sel.get("packs") or []))
    msrc = res.get("module_sources") or {}
    for mid in (res.get("union") or {}).get("modules") or []:
        src = msrc.get(mid) or {}
        p = str(src.get("pack") or "")
        if not p:
            rec = (meta._contracts.get(mid) or {})
            p = str(rec.get("pack") or "")
        if p:
            packs.add(p)
    for a in (res.get("union") or {}).get("assets") or []:
        p = str((a or {}).get("pack") or "")
        if p:
            packs.add(p)
    packs.discard("")
    return sorted(packs)


def _pack_loc(doc: Dict[str, Any], pack: str) -> str:
    sel = doc.get("selection") or {}
    sp = sel.get("packs") or []
    if pack in sp:
        return "selection.packs[%d]" % sp.index(pack)
    usage = (doc.get("result") or {}).get("usage") or {}
    for i, row in enumerate(usage.get("pack_usage") or []):
        if isinstance(row, dict) and row.get("pack") == pack:
            return "result.usage.pack_usage[%d]" % i
    return "result.usage.by_pack"


def _module_loc(doc: Dict[str, Any], mid: str) -> str:
    sel = doc.get("selection") or {}
    sm = sel.get("modules") or []
    if mid in sm:
        return "selection.modules[%d]" % sm.index(mid)
    union = ((doc.get("result") or {}).get("union") or {}).get("modules") or []
    if mid in union:
        return "result.union.modules[%d]" % union.index(mid)
    return "result.union.modules"


def _asset_loc(doc: Dict[str, Any], spec: str) -> str:
    sel = doc.get("selection") or {}
    sa = sel.get("assets") or []
    if spec in sa:
        return "selection.assets[%d]" % sa.index(spec)
    assets = ((doc.get("result") or {}).get("union") or {}).get("assets") or []
    specs = [str((a or {}).get("spec") or "") for a in assets]
    if spec in specs:
        return "result.union.assets[%d]" % specs.index(spec)
    return "result.union.assets"


# ------------------------------------------------------------------ findings builders
def _finding(category: str, severity: str, code: str, message: str, fix: str, path: str,
             target: str, evidence: List[Dict[str, Any]],
             gaps: Optional[List[Dict[str, str]]] = None) -> Dict[str, Any]:
    ev = [e for e in evidence if isinstance(e, dict) and e.get("kind") and e.get("digest")]
    if not ev:  # 不变量：无空证据（这里兜底记 certificate 之外由调用方保证）
        raise AssertionError("finding 必须有至少一条带 digest 的 evidence")
    f: Dict[str, Any] = {"category": category, "severity": severity, "code": code,
                         "message": message, "fix": fix, "path": path, "target": target,
                         "evidence": ev}
    if gaps:
        f["gaps"] = [{"kind": g["kind"], "target": g["target"]} for g in gaps]
    return f


def _cert_evidence(doc: Dict[str, Any]) -> Dict[str, Any]:
    res = doc.get("result") or {}
    return {"kind": "certificate", "digest": str(res.get("combo_digest") or ""),
            "path": "result.certificate",
            "detail": "nf-combo/1 证书 digest=%s legal=%s" % (res.get("engine_certificate_digest"), res.get("legal"))}


def _module_evidence(meta: _Meta, mid: str, pack: Optional[str] = None) -> Optional[Dict[str, Any]]:
    mm = meta.module_meta(mid)
    if not mm.get("digest"):
        return None
    rec = mm.get("rec") or {}
    ev = {"kind": "module", "module": mid, "digest": str(mm["digest"]), "path": str(mm.get("rel") or ""),
          "pack": pack or str(rec.get("pack") or ""), "detail": "模块契约/文档（%s）" % (rec.get("stem") or mid)}
    return ev


def _gap_evidence(meta: _Meta, doc: Dict[str, Any], g: Dict[str, Any]) -> List[Dict[str, Any]]:
    ev: List[Dict[str, Any]] = [_cert_evidence(doc)]
    kind, target = g.get("kind"), g.get("target")
    cert = (doc.get("result") or {}).get("certificate") or {}
    if kind == "module_source_conflict":
        for pname in _conflict_owner_packs(meta, doc, str(target)):
            _, rel_s, d = meta.pack_module_doc(pname, str(target))
            if d:
                ev.append({"kind": "module", "pack": pname, "module": str(target), "digest": d,
                           "path": rel_s, "detail": "同 id 声明来源（另一源包）"})
    elif kind == "module_ambiguous":
        for pname in sorted(meta._profiles):
            for rec in (meta._profiles[pname].get("module_recs") or []):
                if str(rec.get("id") or "").split(":")[-1] == str(target):
                    p = Path(str(rec.get("path") or ""))
                    d = meta.file_sha(p) if p.is_file() else None
                    if d:
                        ev.append({"kind": "module", "pack": pname, "module": str(rec.get("id")), "digest": d,
                                   "path": _rel(meta.repo, p), "detail": "裸号候选"})
    elif kind == "dependency_dangling":
        for drow in (cert.get("dependency_closure") or {}).get("dangling") or []:
            if str(drow.get("needs")) == str(target):
                me = _module_evidence(meta, str(drow.get("module")))
                if me:
                    ev.append(me)
    elif kind in ("event_unbridged", "event_unpublished"):
        for mid in ((doc.get("result") or {}).get("union") or {}).get("modules") or []:
            rec = meta._contracts.get(mid) or {}
            if str(target) in [str(x) for x in (rec.get("subscribe") or [])]:
                me = _module_evidence(meta, str(mid))
                if me:
                    ev.append(me)
    else:
        # 让 module 相关 gap 也带模块文档证据（如果有）
        if isinstance(target, str) and target in (meta._contracts or {}):
            me = _module_evidence(meta, target)
            if me:
                ev.append(me)
    return ev


def _conflict_owner_packs(meta: _Meta, doc: Dict[str, Any], mid: str) -> List[str]:
    packs: List[str] = []
    for pname in (doc.get("selection") or {}).get("packs") or []:
        pr = meta._profiles.get(pname) or {}
        if any(str(r.get("id")) == mid for r in (pr.get("module_recs") or [])):
            packs.append(pname)
    return sorted(set(packs))


def _gap_path(meta: _Meta, doc: Dict[str, Any], g: Dict[str, Any]) -> str:
    kind, target = g.get("kind"), str(g.get("target"))
    cert = (doc.get("result") or {}).get("certificate") or {}
    sel = doc.get("selection") or {}
    if kind == "unknown_pack":
        sp = sel.get("packs") or []
        return "selection.packs[%d]" % sp.index(target) if target in sp else "result.gaps"
    if kind in ("unknown_module", "module_ambiguous"):
        sm = sel.get("modules") or []
        return "selection.modules[%d]" % sm.index(target) if target in sm else "result.gaps"
    if kind == "module_source_conflict":
        owners = _conflict_owner_packs(meta, doc, target)
        return _pack_loc(doc, owners[0]) if owners else "result.gaps"
    if kind == "module_missing_contract":
        return _module_loc(doc, target)
    if kind == "dependency_dangling":
        for drow in (cert.get("dependency_closure") or {}).get("dangling") or []:
            if str(drow.get("needs")) == target:
                return _module_loc(doc, str(drow.get("module")))
        return "result.gaps"
    if kind in ("event_unbridged", "event_unpublished"):
        for mid in ((doc.get("result") or {}).get("union") or {}).get("modules") or []:
            rec = meta._contracts.get(mid) or {}
            if target in [str(x) for x in (rec.get("subscribe") or [])]:
                return _module_loc(doc, str(mid))
        un = (cert.get("event_closure") or {}).get("unbridged") or []
        return "result.certificate.event_closure.unbridged[%d]" % un.index(target) if target in un else "result.gaps"
    if kind == "reference_unresolved":
        for r in cert.get("references_unresolved") or []:
            if str(r.get("module_id")) == target:
                return _pack_loc(doc, str(r.get("by") or ""))
        return "result.gaps"
    if kind == "asset_unresolved":
        return _asset_loc(doc, target)
    return "result.gaps"


def _gap_findings(meta: _Meta, doc: Dict[str, Any]) -> List[Dict[str, Any]]:
    res = doc.get("result") or {}
    gaps = [g for g in (res.get("gaps") or []) if isinstance(g, dict)]
    event_gaps: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    rest: List[Dict[str, Any]] = []
    for g in gaps:
        if g.get("kind") in ("event_unbridged", "event_unpublished"):
            event_gaps[str(g.get("target"))].append(g)
        else:
            rest.append(g)
    out: List[Dict[str, Any]] = []
    # 事件：V6-14 对同一事件可能同时列 event_unbridged 与 event_unpublished（同一问题）-> 合并为一条
    for ev in sorted(event_gaps):
        gs = sorted(event_gaps[ev], key=lambda x: (str(x.get("kind")), str(x.get("detail"))))
        kinds = sorted({str(g.get("kind")) for g in gs})
        primary = next((g for g in gs if g.get("kind") == "event_unbridged"), gs[0])
        detail = str(primary.get("detail") or "")
        if "event_unpublished" in kinds and "event_unpublished" not in detail:
            detail += "；全仓没有任何发布方（event_unpublished）"
        fix = str(primary.get("fix") or "") or "选入发布该事件的模块，或去掉订阅该事件的模块后重算"
        if "event_unpublished" in kinds:
            fix = "去掉订阅该事件的模块，或选入/补齐发布该事件的模块后重算（不修改源包）"
        code = _GAP_RULES["event_unbridged"][0]
        out.append(_finding("dependency", "hard", code, detail, fix,
                            _gap_path(meta, doc, primary), ev, _gap_evidence(meta, doc, primary), gaps=gs))
    for g in rest:
        kind = str(g.get("kind"))
        rule = _GAP_RULES.get(kind)
        if rule is None:
            continue  # 未知 gap kind：工作台 schema 已封闭枚举，不会到这里
        code, category, severity, fix_override = rule
        fix = fix_override or str(g.get("fix") or "") or "按 V6-14 gaps 的修复指引改选择后重算"
        out.append(_finding(category, severity, code, str(g.get("detail") or ""), fix,
                            _gap_path(meta, doc, g), str(g.get("target")), _gap_evidence(meta, doc, g), gaps=[g]))
    return out


def _id_conflict_findings(meta: _Meta, doc: Dict[str, Any], existing_targets: set) -> List[Dict[str, Any]]:
    """同 id 冲突按内容判定：不同内容 hard（通常已由 module_source_conflict gap 覆盖）；同内容重复 info。"""
    out: List[Dict[str, Any]] = []
    dd = ((doc.get("result") or {}).get("dedupe") or {})
    cert_ev = _cert_evidence(doc)
    for dup in dd.get("duplicates") or []:
        mid = str(dup.get("id") or "")
        pack_srcs = sorted({str(s)[5:] for s in (dup.get("sources") or []) if str(s).startswith("pack:")})
        if len(pack_srcs) < 2:
            continue
        digs: List[Tuple[str, str, str]] = []
        for pname in pack_srcs:
            _, rel_s, d = meta.pack_module_doc(pname, mid)
            if d:
                digs.append((pname, d, rel_s))
        digests = {d for _, d, _ in digs}
        if digs and len(digs) == len(pack_srcs) and len(digests) == 1:
            ev = [{"kind": "module", "pack": pn, "module": mid, "digest": d, "path": rel,
                   "detail": "同 id 同内容（模块文档字节摘要相同）"} for pn, d, rel in digs]
            out.append(_finding("id_conflict", "info", "NF-CC-102",
                                "所选多个源包都声明模块 %s，且定义摘要相同（sha256=%s…）：视为同内容重复，去重为一份，不构成硬冲突"
                                % (mid, sorted(digests)[0][:16]),
                                "无需修改：工作台已去重为一份；若想消除重复来源，只保留一个声明该模块的源包后重算",
                                _pack_loc(doc, pack_srcs[0]), mid, ev + [cert_ev]))
        elif "module_source_conflict" not in existing_targets and (digs or len(pack_srcs) > 1):
            ev = [{"kind": "module", "pack": pn, "module": mid, "digest": d, "path": rel,
                   "detail": "同 id 不同内容"} for pn, d, rel in digs] + [cert_ev]
            out.append(_finding("id_conflict", "hard", "NF-CC-101",
                                "多个所选源包声明同 id 模块 %s 但定义内容不同（摘要不同）：同 id 不同内容 = 硬冲突"
                                % mid,
                                "只保留一个声明该模块 id 的源包（或移除冲突包）后重选；不修改源包",
                                _pack_loc(doc, pack_srcs[0]), mid, ev))
    # 同内容重复但 duplicates 未记录（极端受损工作台）不补造；不同内容必由 gap/上述分支出 hard。
    return out


def _slot_findings(meta: _Meta, doc: Dict[str, Any]) -> List[Dict[str, Any]]:
    res = doc.get("result") or {}
    union_mods = list((res.get("union") or {}).get("modules") or [])
    contrib = _contributing_packs(meta, doc)
    decls: List[Dict[str, Any]] = []
    for pack in contrib:
        pf = meta.facts(pack)
        for s in pf["slots"]:
            decls.append({**s, "path": _pack_loc(doc, pack)})
    for mid in union_mods:
        for s in _module_slots(meta, mid):
            decls.append({**s, "path": _module_loc(doc, mid)})
    groups: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for d in decls:
        groups[d["key"]].append(d)
    out: List[Dict[str, Any]] = []
    for key in sorted(groups):
        ds = groups[key]
        owners = {(d["pack"], d["module"]) for d in ds}
        if len(owners) < 2:
            continue
        conflicts: List[str] = []
        unknown_attrs: List[str] = []
        for attr, label in (("type", "类型"), ("required", "必填"), ("constraints", "约束")):
            vals = sorted({json.dumps(d[attr], ensure_ascii=False, sort_keys=True) for d in ds if d[attr] is not None})
            if len(vals) > 1:
                conflicts.append("%s 不一致（%s）" % (label, " vs ".join(vals)))
            elif len(vals) == 0 or any(d[attr] is None for d in ds):
                unknown_attrs.append(label)
        ev: List[Dict[str, Any]] = []
        for d in ds:
            kind = "module" if d["module"] else "pack"
            e: Dict[str, Any] = {"kind": kind, "pack": d["pack"], "digest": d["digest"] or cw.canonical_digest(ds),
                                 "path": d["rel"] or "", "detail": "slot=%s type=%s required=%s constraints=%s"
                                 % (key, d["type"], d["required"], d["constraints"])}
            if d["module"]:
                e["module"] = d["module"]
            ev.append(e)
        first = sorted(ds, key=lambda x: (x["pack"], x["module"], x["path"]))[0]
        path = first["path"]
        target = "slot:" + key
        if conflicts:
            out.append(_finding("slot_conflict", "hard", "NF-CC-120",
                                "槽 %s 被多个来源声明且不兼容：%s" % (key, "；".join(conflicts)),
                                "改选只保留一种槽声明（去掉冲突模块/源包）后重算；不修改源包。槽 %s 的类型/必填/约束只能有一种"
                                % key, path, target, ev))
        elif unknown_attrs:
            out.append(_finding("slot_conflict", "soft", "NF-CC-121",
                                "槽 %s 被多个来源声明，但 %s 在部分声明中缺失，无法判定兼容（unknown，不当作兼容）"
                                % (key, "、".join(unknown_attrs)),
                                "改选只保留一个声明该槽的来源后重算，或显式 ack 该 unknown 后继续（不把缺元数据当兼容）",
                                path, target, ev))
        else:
            out.append(_finding("slot_conflict", "info", "NF-CC-122",
                                "槽 %s 被多个来源以完全一致的声明（类型/必填/约束相同）共享：视为兼容重合，不阻断" % key,
                                "无需修改；如需消除重合，可只保留一个声明来源后重算", path, target, ev))
    return out


def _license_findings(meta: _Meta, doc: Dict[str, Any], facts: Dict[str, Dict[str, Any]],
                      contrib: List[str]) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    declared: Dict[str, Dict[str, Any]] = {}
    for pack in contrib:
        if pack not in meta._profiles:
            continue  # 未知包由 unknown_pack hard finding 负责；不对不存在的源包编造许可/交付结论
        pf = facts[pack]
        src_ev = {"kind": "source_pack", "pack": pack, "digest": pf["source_digest"],
                  "path": "community/" + pack, "detail": "源包元数据文件摘要"}
        proto_ev = {"kind": "protocol", "pack": pack, "digest": pf["protocol_sha"] or pf["source_digest"],
                    "path": "community/%s/protocol.yaml" % pack,
                    "detail": "license=%s" % (pf["license_raw"] if pf["license_raw"] is not None else "(缺失)")}
        path = _pack_loc(doc, pack)
        if pf["license_status"] == "unknown":
            raw_txt = "缺失" if pf["license_raw"] is None else "声明不可判定（%r）" % (pf["license_raw"],)
            out.append(_finding("license", "soft", "NF-CC-130",
                                "源包 %s 的许可声明 unknown（%s）：不视为兼容，也不断言冲突" % (pack, raw_txt),
                                "换选已声明许可的源包后重算；或理解未知许可风险后对 finding 显式 ack 再继续（非法律意见）",
                                path, "license:" + pack, [src_ev, proto_ev]))
        elif pf["license_status"] == "invalid":
            out.append(_finding("license", "soft", "NF-CC-130",
                                "源包 %s 的许可声明无法解析（%r）→ unknown（不视为兼容）" % (pack, pf["license_raw"]),
                                "改用可解析的 SPDX 风格 license 声明（改选择或换源包）后重算；或显式 ack 该 unknown",
                                path, "license:" + pack, [src_ev, proto_ev]))
        elif pf["license_status"] == "ok":
            declared[pack] = {"expr": pf["license_expr"], "atoms": set(pf["license_atoms"]),
                              "conflicts_with": set(pf.get("license_conflicts_with") or []),
                              "src_ev": src_ev, "proto_ev": proto_ev, "path": path}
    packs = sorted(declared)
    for i in range(len(packs)):
        for j in range(i + 1, len(packs)):
            a, b = packs[i], packs[j]
            da, db = declared[a], declared[b]
            hit = None
            for x in sorted(da["atoms"]):
                for y in sorted(db["atoms"]):
                    if frozenset({x, y}) in _INCOMPATIBLE_PAIRS:
                        hit = (x, y)
                        break
                if hit:
                    break
            if hit is None:
                for x in sorted(da["atoms"]):
                    if x in db["conflicts_with"]:
                        hit = (x, sorted(db["atoms"])[0] if db["atoms"] else x)
                        break
            if hit is None:
                for y in sorted(db["atoms"]):
                    if y in da["conflicts_with"]:
                        hit = (sorted(da["atoms"])[0] if da["atoms"] else y, y)
                        break
            target = "license:%s|%s" % (a, b)
            if hit is not None:
                out.append(_finding("license", "hard", "NF-CC-131",
                                    "源包 %s 声明 %s 与源包 %s 声明 %s 命中显式不兼容（%s × %s）——声明级比对，非法律意见"
                                    % (a, da["expr"], b, db["expr"], hit[0], hit[1]),
                                    "改选不冲突的源包/模块或去掉其中一个后重算；不修改源包。报告不做法律结论",
                                    da["path"], target, [da["src_ev"], da["proto_ev"], db["src_ev"], db["proto_ev"]]))
            elif da["atoms"] != db["atoms"]:
                out.append(_finding("license", "info", "NF-CC-132",
                                    "源包 %s 声明 %s 与源包 %s 声明 %s 不同；未命中显式不兼容规则，报告不做兼容/可再分发结论"
                                    % (a, da["expr"], b, db["expr"]),
                                    "无需修改；如需许可法律判断请人工复核（本报告不是法律意见）",
                                    da["path"], target, [da["src_ev"], da["proto_ev"], db["src_ev"], db["proto_ev"]]))
    return out


def _delivery(meta: _Meta, doc: Dict[str, Any], facts: Dict[str, Dict[str, Any]],
              contrib: List[str]) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """返回 (coverage, delivery findings)。"""
    findings: List[Dict[str, Any]] = []
    rows: Dict[str, Dict[str, Any]] = {}

    def row(form: str) -> Dict[str, Any]:
        return rows.setdefault(form, {"sources": set(), "missing": set(), "evidence": [],
                                      "gaps": [], "required_by": set()})

    for pack in contrib:
        if pack not in meta._profiles:
            continue  # 未知包由 unknown_pack hard finding 负责；不伪造其交付形态
        pf = facts[pack]
        path = _pack_loc(doc, pack)
        src_ev = {"kind": "source_pack", "pack": pack, "digest": pf["source_digest"],
                  "path": "community/" + pack, "detail": "源包元数据文件摘要"}
        if not pf["index_exists"] or not pf["index_valid"]:
            if pf["declared_count"] > 0 or pf["index_exists"]:
                why = ("缺失" if not pf["index_exists"] else (pf["index_error"] or "不可解析"))
                findings.append(_finding("delivery", "soft", "NF-CC-140",
                                         "源包 %s 声明 outputs（count=%s）但 %s：交付形态无法枚举，如实记未知（不写 covered）"
                                         % (pack, pf["declared_count"], why),
                                         "改选带可读 outputs/INDEX.json 的源包后重算；或显式 ack 该未知交付形态后继续",
                                         path, "outputs/INDEX.json", [src_ev]))
        for e in pf["entries"]:
            form = e["form"]
            r = row(form)
            if e.get("missing"):
                r["missing"].add(pack)
                r["gaps"].append("%s（%s 声明但缺失/不可读）" % (e["rel"], pack))
                findings.append(_finding("delivery", "soft", "NF-CC-142",
                                         "源包 %s 的 outputs/INDEX.json 声明了形态 %s 的输出 %s，但该文件缺失/不可读：证据不足"
                                         % (pack, form, e["rel"]),
                                         "改选输出文件齐全的源包后重算；或显式 ack 该交付形态缺口后继续",
                                         path, "output:%s:%s" % (pack, e["rel"]),
                                         [src_ev, {"kind": "outputs_index", "pack": pack,
                                                   "digest": pf["index_sha"] or pf["source_digest"],
                                                   "path": "community/%s/%s" % (pack, pf["index_rel"]),
                                                   "detail": "INDEX 声明了 %s" % e["rel"]}]))
            else:
                r["sources"].add(pack)
                r["evidence"].append({"kind": "output", "pack": pack, "digest": e["digest"],
                                      "path": e["rel"], "detail": e["detail"]})
        for form in pf["required_forms"]:
            row(form)["required_by"].add(pack)
    # required forms not covered -> finding（soft：可 ack 知悉）
    for form in sorted(rows):
        r = rows[form]
        if not r["required_by"]:
            continue
        covered = bool(r["sources"]) and not r["missing"]
        if covered:
            continue
        req_packs = sorted(r["required_by"])
        ev = [{"kind": "source_pack", "pack": p, "digest": facts[p]["source_digest"],
               "path": "community/" + p, "detail": "required_forms 含 %s" % form} for p in req_packs]
        findings.append(_finding("delivery", "soft", "NF-CC-141",
                                 "必需交付形态 %s 无已验证来源（uncovered）：%s 声明需要它，但没有可验证的输出证据"
                                 % (form, "、".join(req_packs)),
                                 "选入能产出 %s 的源包/模块后重新生成报告，或去掉该必需形态声明后重算" % form,
                                 _pack_loc(doc, req_packs[0]), "form:" + form, ev))
    coverage: List[Dict[str, Any]] = []
    for form in sorted(rows):
        r = rows[form]
        verified = bool(r["sources"])
        missing = bool(r["missing"])
        status = "covered" if (verified and not missing) else ("partial" if verified and missing else "uncovered")
        evs = sorted(r["evidence"], key=lambda e: (str(e.get("path")), str(e.get("pack")), str(e.get("digest"))))
        coverage.append({"form": form, "status": status, "sources": sorted(r["sources"]),
                         "gaps": sorted(set(r["gaps"])), "evidence": evs,
                         "required_by": sorted(r["required_by"])})
    return coverage, findings


def _metadata_fingerprint(meta: _Meta, doc: Dict[str, Any], facts: Dict[str, Dict[str, Any]],
                          contrib: List[str]) -> Dict[str, Any]:
    union_mods = list(((doc.get("result") or {}).get("union") or {}).get("modules") or [])
    packs: Dict[str, Any] = {}
    for p in contrib:
        pf = facts[p]
        packs[p] = {
            "source_digest": pf["source_digest"],
            "license": pf["license_expr"] if pf["license_status"] == "ok" else None,
            "license_status": pf["license_status"],
            "license_conflicts_with": pf["license_conflicts_with"],
            "required_forms": sorted(pf["required_forms"]),
            "slots": sorted((_slot_signature(s) for s in pf["slots"])),
            "index_rel": pf["index_rel"],
            "index_valid": pf["index_valid"],
            "index_sha": pf["index_sha"],
            "entries": sorted([[e["form"], e["rel"], bool(e["missing"]), e.get("digest") or ""]
                               for e in pf["entries"]]),
        }
    mods: Dict[str, Any] = {}
    for mid in union_mods:
        mm = meta.module_meta(mid)
        _, atoms, st = _module_license_atoms(mm.get("mc") or {})
        mods[str(mid)] = {"digest": mm.get("digest"), "license_status": st, "license_atoms": atoms,
                          "slots": sorted(_slot_signature(s) for s in _module_slots(meta, str(mid)))}
    return {"packs": packs, "modules": mods}


def _generate_from_doc(repo: Path, doc: Dict[str, Any]) -> Dict[str, Any]:
    """从已加载的工作台文档（已过 schema + digest 一致性）生成不含 acks/派生字段的规范报告。"""
    # 注意：调用方已先经 _binding_fresh -> cw._freshness -> cw.project -> _ensure_pack_cache 刷新源面缓存；
    # 这里不再重复 stat 全源面（大选择下 ~100ms/次）。
    sel_doc = doc.get("selection") or {}
    if not any((sel_doc.get(k) or []) for k in ("packs", "modules", "assets")):
        raise _err("工作台选择为空（packs/modules/assets 都未选），无法生成相容性报告", "NF-CC-010",
                   fix="先用 nf combine workbench edit <id> --add-packs/--add-modules ... --confirm 选入来源，再生成报告",
                   path="$.selection")
    meta = _Meta(repo)
    res = doc.get("result") or {}
    if not isinstance(res.get("certificate"), dict):
        raise _err("工作台缺 result.certificate，无法生成相容性报告", "NF-CC-010",
                   fix="重新 solve/save 工作台后再生成", path="$.result.certificate")
    contrib = _contributing_packs(meta, doc)
    # 先读并缓存 union 模块文档（摘要/契约/槽/许可一次读完并回填 file_sha），再聚合 pack facts，
    # 避免同一批 1,000 个模块文件被读两遍。
    for _mid in ((res.get("union") or {}).get("modules") or []):
        meta.module_meta(str(_mid))
    facts = {p: meta.facts(p) for p in contrib}

    raw: List[Dict[str, Any]] = []
    gap_findings = _gap_findings(meta, doc)
    raw.extend(gap_findings)
    existing_targets = {str(g.get("target")) for g in (res.get("gaps") or [])
                        if g.get("kind") == "module_source_conflict"}
    raw.extend(_id_conflict_findings(meta, doc, existing_targets))
    raw.extend(_slot_findings(meta, doc))
    raw.extend(_license_findings(meta, doc, facts, contrib))
    coverage, delivery_findings = _delivery(meta, doc, facts, contrib)
    raw.extend(delivery_findings)

    # 去重（同一 code+path+target 只留一条）
    seen = set()
    uniq: List[Dict[str, Any]] = []
    for f in raw:
        k = (f.get("code"), f.get("path"), f.get("target"))
        if k in seen:
            continue
        seen.add(k)
        uniq.append(f)
    uniq.sort(key=lambda f: (CATEGORY_ORDER.get(str(f.get("category")), 9),
                             SEVERITY_ORDER.get(str(f.get("severity")), 9),
                             str(f.get("code")), str(f.get("path")), str(f.get("target")),
                             str(f.get("message"))))
    findings: List[Dict[str, Any]] = []
    for i, f in enumerate(uniq, 1):
        g = dict(f)
        g["id"] = "F-%03d" % i
        findings.append(g)

    source_digests = sorted({facts[p]["source_digest"] for p in contrib})
    metadata_digest = cw.canonical_digest(_metadata_fingerprint(meta, doc, facts, contrib))
    generated_from = {"certificate_digest": str(res.get("combo_digest") or ""),
                      "engine_certificate_digest": str(res.get("engine_certificate_digest") or ""),
                      "source_digests": source_digests, "metadata_digest": metadata_digest}
    wb_ref = {"workbench_id": str(doc.get("id")), "workbench_revision": int(doc.get("revision") or 0),
              "selection_digest": str(doc.get("selection_digest")),
              "combo_digest": str((doc.get("result") or {}).get("combo_digest") or "")}
    content = {"schema": SCHEMA, "workbench_ref": wb_ref, "generated_from": generated_from,
               "findings": findings, "delivery_coverage": coverage, "disclaimer": DISCLAIMER}
    digest = cw.canonical_digest(content)
    report: Dict[str, Any] = dict(content)
    report["id"] = "ccp_" + digest[:16]
    report["report_digest"] = digest
    report["acks"] = []
    return _finish(report, [], True, "")


def _binding_fresh(repo: Path, doc: Dict[str, Any], cur: Dict[str, Any]) -> Tuple[bool, str]:
    if int(cur.get("revision") or 0) != int(doc.get("revision") or 0):
        return False, "workbench_revision_changed"
    if cur.get("selection_digest") != doc.get("selection_digest"):
        return False, "selection_changed"
    if (cur.get("result") or {}).get("combo_digest") != (doc.get("result") or {}).get("combo_digest"):
        return False, "source_changed"
    try:
        fr = cw._freshness(repo, doc)
    except WorkbenchError:
        raise
    except Exception as exc:  # noqa: BLE001
        return False, "source_unreadable: %s" % exc
    if not fr.get("fresh"):
        return False, str(fr.get("reason") or "source_changed")
    return True, ""


def _try_saved(root: Optional[Any], digest: str) -> Optional[Dict[str, Any]]:
    """按 digest 找已保存报告；损坏/不存在都当没有（generate 是只读、不应因旧报告坏而失败）。"""
    rid = "ccp_" + digest[:16]
    p = _report_path(root, rid)
    if not p.is_file():
        return None
    try:
        return _load_report(root, rid)
    except CompatError:
        return None


# ------------------------------------------------------------------ public API
def generate_report(root: Optional[Any], repo: Optional[Any], wb_id: str, *,
                    revision: Optional[int] = None) -> Dict[str, Any]:
    """只读生成 nf-combo-compat/1（不写盘）；附 fresh/state/summary（已有同 digest 报告的 acks 会被反映）。"""
    rt = cw._root_path(root)
    rp = cw._repo_path(repo)
    doc = cw.load_workbench(rt, rp, wb_id, revision=revision)
    cur = doc if revision is None else cw.load_workbench(rt, rp, wb_id)  # 当前 revision 只读/校验一次
    fresh, reason = _binding_fresh(rp, doc, cur)
    report = _generate_from_doc(rp, doc)
    saved = _try_saved(rt, report["report_digest"])
    acks = saved.get("acks") if saved else []
    return _finish(report, acks, fresh, reason)


def save_report(root: Optional[Any], repo: Optional[Any], wb_id: str, *,
                revision: Optional[int] = None, at: Optional[str] = None, actor: str = "user",
                confirm: bool = False) -> Dict[str, Any]:
    """生成并保存报告（写需 confirm）：绑定当前 workbench revision/selection/combo/源元数据；不覆盖既有 acks。"""
    if confirm is not True:
        raise _err("保存相容性报告是写操作，需要显式确认（--confirm / _meta.consent=true）", "NF-CC-007",
                   fix="加 --confirm（CLI）或 params._meta.consent=true + capability grant（MCP）",
                   exit_code=2)
    rt = cw._root_path(root)
    rp = cw._repo_path(repo)
    doc = cw.load_workbench(rt, rp, wb_id, revision=revision)
    cur = doc if revision is None else cw.load_workbench(rt, rp, wb_id)
    fresh, reason = _binding_fresh(rp, doc, cur)
    if not fresh:
        raise _err("工作台 %s@r%s 已陈旧（%s），不能保存 fresh 相容性报告" % (wb_id, doc.get("revision"), reason), "NF-CC-010",
                   fix="先 nf combine workbench edit <id> --expected-revision %s --confirm 重新求解并保存新 revision，再 compat-save"
                       % cur.get("revision"),
                   path="$.result", result={"freshness": {"fresh": False, "reason": reason}})
    report = _generate_from_doc(rp, doc)
    rid = report["id"]
    ts = cw._now(at)
    actor_s = str(actor or "user").strip() or "user"
    with _report_lock(rt, rid):
        existing = None
        p = _report_path(rt, rid)
        if p.is_file():
            existing = _load_report(rt, rid)  # 校验既有文件；损坏则拒绝覆盖
        report["acks"] = copy.deepcopy((existing or {}).get("acks") or [])
        report["saved_at"] = str((existing or {}).get("saved_at") or ts)
        report["saved_by"] = str((existing or {}).get("saved_by") or actor_s)
        out = _finish(report, report["acks"], True, "")
        # 保存的派生字段再校验一次（schema 约束 fresh/acks 一致）
        _verify_report(out, require_saved=True)
        _write_report(rt, rid, out)
    return out


def show_report(root: Optional[Any], repo: Optional[Any], report_id: str) -> Dict[str, Any]:
    """只读重开已保存报告：复算 digest，并按当前工作台/源重新判定 fresh/state（不改写文件）。"""
    rt = cw._root_path(root)
    rp = cw._repo_path(repo)
    saved = _load_report(rt, report_id)
    ref = saved.get("workbench_ref") or {}
    wb_id = str(ref.get("workbench_id") or "")
    fresh, reason = False, ""
    try:
        cur = cw.load_workbench(rt, rp, wb_id)
    except WorkbenchError as exc:
        cur = None
        reason = "workbench_missing" if getattr(exc, "code", "") == "NF-CWB-003" else "workbench_unreadable"
    if cur is not None:
        if int(cur.get("revision") or 0) != int(ref.get("workbench_revision") or 0):
            reason = "workbench_revision_changed"
        elif cur.get("selection_digest") != ref.get("selection_digest"):
            reason = "selection_changed"
        elif (cur.get("result") or {}).get("combo_digest") != ref.get("combo_digest"):
            reason = "source_changed"
        else:
            ok, why = _binding_fresh(rp, cur, cur)
            if not ok:
                reason = why
            else:
                regen = _generate_from_doc(rp, cur)
                if regen["report_digest"] != saved.get("report_digest"):
                    reason = "source_metadata_changed"
                else:
                    fresh, reason = True, ""
    return _finish(saved, saved.get("acks") or [], fresh, reason)


def check_report(root: Optional[Any], repo: Optional[Any], report_id: str) -> Dict[str, Any]:
    """等价于 show_report（完整性/绑定/fresh/state 判定）；CLI compat-check 用 exit code 报通过与否。"""
    return show_report(root, repo, report_id)


def list_reports(root: Optional[Any] = None, repo: Optional[Any] = None) -> Dict[str, Any]:
    """列出数据根下已保存报告（只读；坏文件进 invalid，不静默跳过）。"""
    rt = cw._root_path(root)
    d = report_dir(rt)
    rows: List[Dict[str, Any]] = []
    invalid: List[Dict[str, Any]] = []
    if d.is_dir():
        for f in sorted(d.glob("*.json")):
            try:
                doc = _load_report(rt, f.stem)
                row = {"id": doc["id"], "report_digest": doc["report_digest"],
                       "workbench_id": doc["workbench_ref"]["workbench_id"],
                       "workbench_revision": doc["workbench_ref"]["workbench_revision"],
                       "state": doc.get("state"), "fresh": bool(doc.get("fresh", True)),
                       "saved_at": doc.get("saved_at"), "saved_by": doc.get("saved_by"),
                       "hard": (doc.get("summary") or {}).get("hard"),
                       "soft": (doc.get("summary") or {}).get("soft"),
                       "path": f.relative_to(rt).as_posix()}
                if repo is not None:
                    shown = show_report(rt, repo, doc["id"])
                    row["fresh"] = bool(shown.get("fresh"))
                    row["state"] = shown.get("state")
                rows.append(row)
            except CompatError as exc:
                invalid.append({"file": f.relative_to(rt).as_posix(),
                                "error": {"code": exc.code, "message": exc.message}})
            except Exception as exc:  # noqa: BLE001
                invalid.append({"file": f.relative_to(rt).as_posix(),
                                "error": {"code": "NF-CC-001", "message": str(exc)}})
    rows.sort(key=lambda r: (str(r.get("workbench_id")), int(r.get("workbench_revision") or 0), r["id"]))
    return {"schema": LIST_SCHEMA, "root": str(rt), "count": len(rows), "reports": rows, "invalid": invalid}


def ack_finding(root: Optional[Any], repo: Optional[Any], report_id: str, finding_id: str, *,
                by: str = "local-user", at: Optional[str] = None, note: Optional[str] = None,
                confirm: bool = False) -> Dict[str, Any]:
    """对 soft finding 记录显式 ack（写需 confirm）；hard/info/未知 finding 拒绝；旧报告/stale 拒绝。"""
    if confirm is not True:
        raise _err("ack 是写操作，需要显式确认（--confirm / _meta.consent=true）", "NF-CC-007",
                   fix="加 --confirm（CLI）或 params._meta.consent=true + capability grant（MCP）",
                   exit_code=2)
    rt = cw._root_path(root)
    rp = cw._repo_path(repo)
    shown = show_report(rt, rp, report_id)
    rid = shown["id"]
    if not shown.get("fresh"):
        raise _err("报告 %s 已过期/绑定失效（%s），不能在其上记录 ack 作为通过凭据"
                   % (rid, shown.get("stale_reason") or "stale"), "NF-CC-003",
                   fix="按当前工作台 revision 重新 compat-save 生成报告，再对 soft finding ack",
                   path="$.report_id", result={"report_id": rid, "report_digest": shown.get("report_digest"),
                                               "state": shown.get("state"), "stale_reason": shown.get("stale_reason")})
    fid = str(finding_id or "").strip()
    by_id = {f["id"]: f for f in shown.get("findings") or []}
    f = by_id.get(fid)
    if f is None:
        raise _err("finding %r 不在报告 %s 中" % (fid, rid), "NF-CC-008",
                   fix="用 compat-show <report_id> 看 findings[].id（形如 F-001）", path="$.finding_id")
    if f.get("severity") == "hard":
        raise _err("finding %s 是 hard 冲突，永不可 ack：只能按 fix 改选择后重算" % fid, "NF-CC-008",
                   fix=f.get("fix") or "按 findings[].fix 修复后重新生成报告", path="$.finding_id",
                   result={"finding": f})
    if f.get("severity") != "soft":
        raise _err("finding %s 是 %s 级，无需/不可 ack（只对 soft 记录显式知悉）"
                   % (fid, f.get("severity")), "NF-CC-008", fix="只有 soft finding 需要 ack", path="$.finding_id")
    ts = cw._now(at)
    actor = str(by or "").strip() or "local-user"
    with _report_lock(rt, rid):
        saved = _load_report(rt, rid)  # 锁内重读，防并发丢失
        acks = list(saved.get("acks") or [])
        if any(a.get("finding_id") == fid for a in acks):
            out = _finish(saved, acks, True, "")
            return out  # 幂等：已有同 finding 的 ack，保留首个 who/when
        rec: Dict[str, Any] = {"finding_id": fid, "report_digest": saved["report_digest"],
                               "at": ts, "by": actor}
        if note:
            rec["note"] = str(note)
        acks.append(rec)
        saved["acks"] = acks
        out = _finish(saved, acks, True, "")
        _verify_report(out, require_saved=True)
        _write_report(rt, rid, out)
    return out


# ------------------------------------------------------------------ gate (called by V6-14 materialize/create-order)
def _finding_brief(f: Dict[str, Any]) -> Dict[str, Any]:
    out = {k: f.get(k) for k in ("id", "category", "severity", "code", "path", "target", "message", "fix")}
    if f.get("gaps"):
        out["gaps"] = f["gaps"]
    return out


def _gate_provenance(report: Dict[str, Any]) -> Dict[str, Any]:
    acks = [{"finding_id": a["finding_id"], "report_digest": a["report_digest"],
             "at": a["at"], "by": a["by"]} for a in _valid_acks(report)]
    return {"report_id": report["id"], "report_digest": report["report_digest"],
            "state": report.get("state"), "acks": acks}


def gate_for(root: Optional[Any], repo: Optional[Any], wb_id: str, doc: Dict[str, Any], *,
             report_id: Optional[str] = None, action: str = "物化") -> Dict[str, Any]:
    """V6-14 物化/建单前置硬/软门（在调用方锁内、_require_fresh 之后调用）。

    - 没有 fresh 报告 -> NF-CC-006；显式 report_id 绑定失效/过期 -> NF-CC-003；
    - hard>0 -> NF-CC-004（附 report id/digest + findings/fix；不写盘/不建单）；
    - 未 ack soft>0 -> NF-CC-005（附未 ack findings + ack 指引）；
    - 通过 -> 返回 provenance {report_id, report_digest, state, acks}。
    """
    rt = cw._root_path(root)
    rp = cw._repo_path(repo)
    ref_expected = {"workbench_id": str(doc.get("id")), "workbench_revision": int(doc.get("revision") or 0),
                    "selection_digest": str(doc.get("selection_digest")),
                    "combo_digest": str((doc.get("result") or {}).get("combo_digest") or "")}
    if report_id:
        saved = _load_report(rt, str(report_id))
    else:
        try:
            regen = _generate_from_doc(rp, doc)
        except CompatError:
            raise
        except Exception as exc:  # noqa: BLE001 - 报告生成失败不得放行
            raise _err("生成相容性报告失败，不能%s：%s" % (action, exc), "NF-CC-010",
                       fix="检查源包元数据/工作台后 compat-save 重试；报告生成失败不放行",
                       path="$.report_id") from exc
        expected_id = regen["id"]
        path = _report_path(rt, expected_id)
        if not path.is_file():
            # 是否有同一工作台的其他已保存报告（旧/stale）？给出更可读的提示但不放行。
            stale_ids = []
            d = report_dir(rt)
            if d.is_dir():
                for f in sorted(d.glob("ccp_*.json")):
                    try:
                        r = _load_report(rt, f.stem)
                    except CompatError:
                        continue
                    if (r.get("workbench_ref") or {}).get("workbench_id") == wb_id:
                        stale_ids.append(r["id"])
            raise _err("工作台 %s@r%s 没有 fresh 相容性报告，不能%s（需与当前 revision/selection/combo/源包元数据一致的 ccp_ 报告）"
                       % (wb_id, ref_expected["workbench_revision"], action),
                       "NF-CC-006",
                       fix="先 nf combine workbench compat-save <id> --confirm 生成并保存报告；再对 soft findings compat-ack",
                       path="$.report_id",
                       result={"workbench_id": wb_id, "workbench_revision": ref_expected["workbench_revision"],
                               "expected_report_id": expected_id, "stale_report_ids": stale_ids,
                               "summary": regen.get("summary")})
        saved = _load_report(rt, expected_id)

    ref = saved.get("workbench_ref") or {}
    bad = [k for k in ("workbench_id", "workbench_revision", "selection_digest", "combo_digest")
           if ref.get(k) != ref_expected.get(k)]
    if ref.get("workbench_id") != wb_id or bad:
        shown = _finish(saved, saved.get("acks") or [], False, "binding_mismatch")
        raise _err("报告 %s 绑定的工作台/revision/selection/combo 与当前 %s@r%s 不一致（%s）：stale，不可作%s的通过凭据"
                   % (saved["id"], wb_id, ref_expected["workbench_revision"], ",".join(bad) or "workbench_id", action),
                   "NF-CC-003",
                   fix="用当前 revision 重新 compat-save 并处理 findings/ack 后重试；旧报告保留审计但不放行",
                   path="$.report_id",
                   result={"report_id": saved["id"], "report_digest": saved["report_digest"],
                           "state": "stale", "fresh": False, "stale_reason": "binding_mismatch",
                           "summary": shown["summary"], "findings": [_finding_brief(f) for f in saved["findings"]],
                           "acks": saved.get("acks") or [], "expected": ref_expected, "report_ref": ref})
    ok, why = _binding_fresh(rp, doc, doc)
    regen = _generate_from_doc(rp, doc)
    if not ok or regen["report_digest"] != saved.get("report_digest"):
        reason = why or "source_metadata_changed"
        shown = _finish(saved, saved.get("acks") or [], False, reason)
        raise _err("报告 %s 已过期（%s）：源包/元数据或工作台结果已变，stale 报告不可作%s的通过凭据" % (saved["id"], reason, action),
                   "NF-CC-003",
                   fix="先 nf combine workbench edit/save 刷新工作台，再 compat-save 生成新报告并 ack；旧报告保留但不可作通过",
                   path="$.report_id",
                   result={"report_id": saved["id"], "report_digest": saved["report_digest"], "state": "stale",
                           "fresh": False, "stale_reason": reason, "summary": shown["summary"],
                           "findings": [_finding_brief(f) for f in saved["findings"]],
                           "acks": saved.get("acks") or []})
    report = _finish(saved, saved.get("acks") or [], True, "")
    summary = report["summary"]
    findings = report.get("findings") or []
    base_result = {"report_id": report["id"], "report_digest": report["report_digest"],
                   "state": report.get("state"), "summary": summary, "acks": report.get("acks") or []}
    if summary["hard"] > 0:
        hard = [f for f in findings if f.get("severity") == "hard"]
        raise _err("存在 %d 条 hard 相容性冲突，禁止%s（报告 %s / %s）：%s"
                   % (len(hard), action, report["id"], report["report_digest"][:16],
                      "；".join("%s %s@%s" % (f.get("id"), f.get("code"), f.get("target")) for f in hard[:6])),
                   "NF-CC-004",
                   fix="按 result.findings[].fix 改选择或补依赖后重新 solve/save 并 compat-save；hard 不可 ack，不写盘/不建单",
                   path="$.report_id",
                   result={**base_result, "findings": [_finding_brief(f) for f in hard],
                           "all_findings": [_finding_brief(f) for f in findings]})
    if summary["soft_unacked"] > 0:
        unacked_ids = {f["id"] for f in findings if f.get("severity") == "soft"} - {a["finding_id"] for a in _valid_acks(report)}
        unacked = [f for f in findings if f["id"] in unacked_ids]
        raise _err("存在 %d 条未显式 ack 的 soft 告警（报告 %s / %s），不能%s：%s"
                   % (len(unacked), report["id"], report["report_digest"][:16], action,
                      "；".join("%s %s@%s" % (f.get("id"), f.get("code"), f.get("target")) for f in unacked[:6])),
                   "NF-CC-005",
                   fix="逐条 nf combine workbench compat-ack %s --finding <id> --by <who> --confirm 后重试；或改选择消除告警"
                       % report["id"],
                   path="$.report_id",
                   result={**base_result, "findings": [_finding_brief(f) for f in unacked],
                           "unacked": sorted(unacked_ids)})
    return _gate_provenance(report)


# ------------------------------------------------------------------ Python-op surface (MCP/registry)
PY_OPS: Dict[str, str] = {
    "combo-workbench-compat": "none",
    "combo-workbench-compat-list": "none",
    "combo-workbench-compat-show": "none",
    "combo-workbench-compat-save": "fs_write",
    "combo-workbench-compat-ack": "fs_write",
}


def run_op(name: str, req: Any = None) -> Dict[str, Any]:
    if name not in PY_OPS:
        raise _err("未知相容性报告 op：%r" % (name,), "NF-CC-009", fix="只在 %s 内选" % ", ".join(sorted(PY_OPS)))
    if req is None:
        req = {}
    if not isinstance(req, dict):
        raise _err("op 请求体必须是 JSON object", "NF-CC-009", fix="传 {root?, repo?, ...}")
    root = req.get("root") or None
    repo = req.get("repo") or None
    if name == "combo-workbench-compat":
        return generate_report(root, repo, str(req.get("workbench_id") or req.get("id") or ""),
                               revision=req.get("revision"))
    if name == "combo-workbench-compat-list":
        return list_reports(root, repo)
    if name == "combo-workbench-compat-show":
        return show_report(root, repo, str(req.get("report_id") or req.get("id") or ""))
    if name == "combo-workbench-compat-save":
        return save_report(root, repo, str(req.get("workbench_id") or req.get("id") or ""),
                           revision=req.get("revision"), at=req.get("at"),
                           actor=str(req.get("actor") or "user"),
                           confirm=req.get("confirm") is True)
    if name == "combo-workbench-compat-ack":
        return ack_finding(root, repo, str(req.get("report_id") or req.get("id") or ""),
                           str(req.get("finding_id") or req.get("finding") or ""),
                           by=str(req.get("by") or "local-user"), at=req.get("at"),
                           note=req.get("note"), confirm=req.get("confirm") is True)
    raise _err("未知相容性报告 op：%r" % (name,), "NF-CC-009")


__all__ = ["CompatError", "SCHEMA", "LIST_SCHEMA", "DISCLAIMER", "REPORT_ID_RE", "report_dir",
           "report_digest_of", "generate_report", "save_report", "show_report", "check_report",
           "list_reports", "ack_finding", "gate_for", "PY_OPS", "run_op", "_generate_from_doc"]
