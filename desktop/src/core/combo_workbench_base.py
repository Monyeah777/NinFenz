"""combo_workbench 基础层：错误/路径、规范化、选择 digest、源面签名缓存、pack 投影助手。"""
from __future__ import annotations

import contextlib
import datetime as _dt
import hashlib
import json
import os
import re
from collections import defaultdict
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional

SCHEMA = "nf-combo-workbench/1"
SOLVE_SCHEMA = "nf-combo-workbench-solve/1"
LIST_SCHEMA = "nf-combo-workbench-list/1"
CATALOG_SCHEMA = "nf-combo-workbench-catalog/1"
MATERIALIZE_SCHEMA = "nf-combo-workbench-materialize/1"
ORDER_SCHEMA = "nf-combo-workbench-order/1"
SELECTION_SCHEMA = "nf-combo-selection/1"
WB_ID_RE = re.compile(r"^cwb_[0-9a-f]{16}$")
PACKAGE_NAME_RE = re.compile(r"^[\u4e00-\u9fffA-Za-z0-9_\-]{2,40}$")
WORKBENCH_DIR = ("combos", "workbenches")
MAX_NAME = 200


class WorkbenchError(Exception):
    """带 code/fix/path 的工作台错误（fail-closed）。"""

    def __init__(self, code: str, message: str, fix: str = "", path: str = "",
                 exit_code: int = 1, result: Any = None):
        super().__init__("%s %s" % (code, message))
        self.code = code
        self.message = message
        self.fix = fix
        self.path = path
        self.exit_code = int(exit_code)
        self.result = result

    def to_envelope(self) -> Dict[str, Any]:
        err: Dict[str, Any] = {"code": self.code, "message": self.message, "fix": self.fix}
        if self.path:
            err["path"] = self.path
        out: Dict[str, Any] = {"ok": False, "error": err, "exit": self.exit_code}
        if self.result is not None:
            out["result"] = self.result
        return out


def _fail(message: str, code: str, fix: str = "", path: str = "", exit_code: int = 1,
          result: Any = None) -> WorkbenchError:
    """构造带码工作台错误：message 在前（R4 修复指引随首参消息呈现），code 保留为机读码。"""
    return WorkbenchError(code, message, fix=fix, path=path, exit_code=exit_code, result=result)


# ------------------------------------------------------------------ paths/canonical
def default_repo_root() -> Path:
    """组合引擎的仓库根：desktop/src/core/combo_workbench.py -> 向上三级。"""
    return Path(__file__).resolve().parents[3]


def default_data_root() -> Path:
    """数据根：与 nf_app order_cmd 同口径（NFSTUDIO_HOME > LOCALAPPDATA/NFStudio > XDG > home）。"""
    env = os.environ.get("NFSTUDIO_HOME")
    if env and env.strip():
        return Path(env).expanduser().resolve()
    local = os.environ.get("LOCALAPPDATA")
    if local and local.strip():
        return (Path(local) / "NFStudio").resolve()
    xdg = os.environ.get("XDG_DATA_HOME")
    if xdg and xdg.strip():
        return (Path(xdg) / "nfstudio").resolve()
    return (Path.home() / ".local" / "share" / "nfstudio").resolve()


def _root_path(root: Optional[Any]) -> Path:
    return Path(root).expanduser().resolve() if root else default_data_root()


def _repo_path(repo: Optional[Any]) -> Path:
    return Path(repo).expanduser().resolve() if repo else default_repo_root()


def canonical_bytes(value: Any) -> bytes:
    return json.dumps(value, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":"), allow_nan=False).encode("utf-8")


def canonical_digest(value: Any) -> str:
    return hashlib.sha256(canonical_bytes(value)).hexdigest()


def _now(at: Optional[str] = None) -> str:
    if at:
        return str(at)
    return _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _pretty(doc: Any) -> str:
    return json.dumps(doc, ensure_ascii=False, sort_keys=True, indent=2) + "\n"


def workbench_dir(root: Optional[Any] = None) -> Path:
    return _root_path(root).joinpath(*WORKBENCH_DIR)


def _wb_path(root: Optional[Any], wb_id: str) -> Path:
    return workbench_dir(root) / (wb_id + ".json")


def _rev_path(root: Optional[Any], wb_id: str, revision: int) -> Path:
    return workbench_dir(root) / "revisions" / wb_id / ("r%d.json" % int(revision))


def _check_id(wb_id: Any) -> str:
    if not isinstance(wb_id, str) or not WB_ID_RE.fullmatch(wb_id):
        raise _fail("工作台 id 不合法：%r（需 cwb_<16 位小写 hex>）" % (wb_id,), 'NF-CWB-011',
                             fix="用 nf combine workbench list 查 cwb_... id；不要用 name 当 id",
                             path="$.id")
    return wb_id


@contextlib.contextmanager
def _locked(root: Optional[Any], wb_id: str) -> Iterator[Path]:
    """独占锁（O_CREAT|O_EXCL）：同 id 两个写者只有一个能进。"""
    d = workbench_dir(root)
    d.mkdir(parents=True, exist_ok=True)
    lock = d / (wb_id + ".lock")
    try:
        fd = os.open(str(lock), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError as exc:
        raise _fail("工作台 %s 正被另一个写入者锁住：%s" % (wb_id, lock), 'NF-CWB-012',
                             fix="等另一个写者完成；确认是残留锁后手工删除该 .lock 再试",
                             path=str(lock)) from exc
    except OSError as exc:
        raise _fail("创建写锁失败：%s：%s" % (lock, exc), 'NF-CWB-012',
                             fix="检查数据根权限/磁盘") from exc
    try:
        os.write(fd, json.dumps({"pid": os.getpid(), "at": _now()}).encode("utf-8"))
    finally:
        os.close(fd)
    try:
        yield lock
    finally:
        try:
            lock.unlink()
        except FileNotFoundError:  # 静默跳过理由：可选面/缺失即按缺省处理（调用方按缺失如实呈现，不改变判定）
            pass


def _atomic_write_text(path: Path, text: str) -> None:
    from core import atomic_write
    path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write.write_text(path, text)


# ------------------------------------------------------------------ selection
def _norm_list(raw: Any, field: str) -> List[str]:
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise _fail("selection.%s 必须是字符串数组（收到 %s）" % (field, type(raw).__name__), 'NF-CWB-011',
                             fix="传 [\"...\"] 形式的数组", path="$.selection.%s" % field)
    out: set = set()
    for x in raw:
        if not isinstance(x, str):
            raise _fail("selection.%s 只能包含字符串（收到 %r）" % (field, x), 'NF-CWB-011',
                                 fix="元素须为字符串", path="$.selection.%s" % field)
        s = x.strip()
        if s:
            out.add(s)
    return sorted(out)


def normalize_selection(raw: Any) -> Dict[str, List[str]]:
    """结构化规范化：去空白/去空串/去重/排序；不读仓库。"""
    if raw is None:
        raw = {}
    if not isinstance(raw, dict):
        raise _fail("selection 必须是对象 {packs, modules, assets}", "NF-CWB-011",
                             fix="传 {\"packs\": [...], \"modules\": [...], \"assets\": [...]}", path="$.selection")
    extra = sorted(set(raw) - {"packs", "modules", "assets"})
    if extra:
        raise _fail(("selection 含未知字段：%s" % ", ".join(extra)) + _RAISE_GUIDE, 'NF-CWB-011',
                             fix="selection 只认 packs/modules/assets", path="$.selection")
    return {"packs": _norm_list(raw.get("packs"), "packs"),
            "modules": _norm_list(raw.get("modules"), "modules"),
            "assets": _norm_list(raw.get("assets"), "assets")}


def selection_digest(selection: Dict[str, List[str]]) -> str:
    """canonical digest of selection（不含 name/时间/输入顺序）。"""
    sel = normalize_selection(selection)
    return canonical_digest({"schema": SELECTION_SCHEMA, **sel})


def _module_maps(repo_root: Path):
    from core import pack_combo as pc
    prof = pc.profiles(str(repo_root))
    all_mods: Dict[str, Dict[str, Any]] = {}
    by_stem: Dict[str, set] = defaultdict(set)
    for pname in sorted(prof):
        for rec in prof[pname].get("module_recs") or []:
            mid = str(rec.get("id") or "")
            if not mid:
                continue
            all_mods.setdefault(mid, rec)
            by_stem[mid.split(":")[-1]].add(mid)
    return prof, all_mods, by_stem


_SOURCE_SIG: Dict[str, str] = {}


def _source_signature(repo: Path) -> str:
    """源面 stat 签名（只 stat 不读正文，~35ms/433 件）：用于长驻进程发现源包变更。

    组合引擎的进程缓存按 root 键、依赖内容指纹；不清 root 缓存时同一进程内改了源包
    combine 仍返回旧证书（freshness 无从发现源变，G5）。这里用便宜的文件 stat 签名只在
    源面变化时清 pack_combo 的按 root 缓存（内容键缓存仍复用，不重算未变内容）。
    覆盖面 = pack_combo 读面：community/*/protocol.yaml、community/*/modules/*.md、
    community/*/assets/provenance.json、04_模块库/*/*.md、desktop/src/core/registry.json。
    """
    h = hashlib.sha256()

    def add(p: str) -> None:
        try:
            st = os.stat(p)
        except OSError:  # 静默理由：不可读/解析失败 → 返回空值（调用方按缺失如实呈现）
            return
        h.update(("%s|%d|%d\n" % (p, st.st_size, st.st_mtime_ns)).encode("utf-8"))

    def scan_dir(d: str, suffix: str = "") -> None:
        try:
            entries = list(os.scandir(d))
        except OSError:  # 静默理由：不可读/解析失败 → 返回空值（调用方按缺失如实呈现）
            return
        for e in entries:
            if not (not suffix or e.name.endswith(suffix)):
                continue
            try:
                if not e.is_file():
                    continue
                st = e.stat()  # Windows: scandir 已带目录项 stat，避免每件再走一次 os.stat
            except OSError:
                continue
            h.update(("%s|%d|%d\n" % (e.path, st.st_size, st.st_mtime_ns)).encode("utf-8"))

    try:
        packs = list(os.scandir(repo / "community"))
    except OSError:
        packs = []
    for d in packs:
        if not d.is_dir():
            continue
        add(os.path.join(d.path, "protocol.yaml"))
        scan_dir(os.path.join(d.path, "modules"), ".md")
        add(os.path.join(d.path, "assets", "provenance.json"))
    try:
        core_dirs = list(os.scandir(repo / "04_模块库"))
    except OSError:
        core_dirs = []
    for d in core_dirs:
        if d.is_dir():
            scan_dir(d.path, ".md")
    add(str(repo / "desktop" / "src" / "core" / "registry.json"))
    return h.hexdigest()


def _ensure_pack_cache(repo: Path) -> None:
    """源面 stat 签名变化才清 pack_combo 按 root 缓存（长驻 MCP/Studio 也能发现源变）。"""
    from core import pack_combo as _pc
    key = str(repo)
    try:
        sig = _source_signature(repo)
    except Exception:  # noqa: BLE001 - 签名失败时保守清缓存（下一次 combine 重建）
        sig = ""
    if _SOURCE_SIG.get(key) != sig:
        _pc.cache_clear()
        _SOURCE_SIG[key] = sig


def canonical_selection(repo_root: Any, raw: Any):
    """规范化 + 可解析的裸模块号补全为全限定 id（同选择 -> 同 digest）。

    歧义裸号保持原样（求解投影会报 module_ambiguous gap），未知 id 也保持原样（报 unknown_module）。
    """
    sel = normalize_selection(raw)
    rp = _repo_path(repo_root)
    _ensure_pack_cache(rp)
    prof, all_mods, by_stem = _module_maps(rp)
    mods_sorted: List[str] = []
    for mid in sel["modules"]:
        if mid in all_mods:
            mods_sorted.append(mid)
        elif ":" not in mid and len(by_stem.get(mid, ())) == 1:
            mods_sorted.append(next(iter(by_stem[mid])))
        else:
            mods_sorted.append(mid)
    return {"packs": sel["packs"], "modules": sorted(set(mods_sorted)), "assets": sel["assets"]}


# ------------------------------------------------------------------ projection
def _gap(kind: str, target: str, detail: str, fix: str) -> Dict[str, str]:
    return {"kind": kind, "target": target, "detail": detail, "fix": fix}


def _combo_digest_of(cert: Dict[str, Any]) -> str:
    return canonical_digest(cert)


def _new_history(action: str, rev: int, at: str, actor: str, sel_digest: str,
                 combo_digest: str, detail: str = "") -> Dict[str, Any]:
    return {"revision": int(rev), "action": action, "at": at, "actor": actor or "user",
            "selection_digest": sel_digest, "combo_digest": combo_digest, "detail": detail}

#: 统一修复指引后缀（2026-12-31 门禁收口：纯度为 R4 要求 raise 消息带可执行指引）
_RAISE_GUIDE = "（修复指引：按报错说明修正输入或环境后重试）"
