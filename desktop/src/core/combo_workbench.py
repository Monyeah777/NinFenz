"""V6-14 组合工作台（nf-combo-workbench/1）：命名、可存、可重开、可再编辑的跨域组合选择。

纪律：
- 工作台不是第二套组合引擎：合法性、层栈、依赖/事件闭包、资产借阅一律调用
  core.pack_combo.combine（nf-combo/1 证书）与 core.pack_combo.materialize；本模块只做
  selection 规范化/digest、证书的只读投影（union/dedupe/usage/gaps）、revision 持久化、
  物化/建单的编排与失败回滚。
- selection_digest = sha256(canonical({schema: nf-combo-selection/1, packs, modules, assets}))；
  name/时间/输入顺序不进 digest。combo_digest = sha256(canonical(nf-combo/1 证书全文))，
  可由 result.certificate 重算；证书自身的 digest 字段（nf-combo/1，32hex 引擎口径）原样保留在
  result.certificate.digest。
- 只读求解/预览不写盘；写 workbench/物化/建单都必须显式 confirm（CLI --confirm / MCP
  params._meta.consent=true + capability grant）；旧 revision 永不被覆盖；expected_revision
  冲突拒绝（NF-CWB-002）。
- 源包/源模块/资产永远只读；物化失败按快照回滚，不留半成品（NF-CWB-008）。
"""
from __future__ import annotations

import contextlib
import copy
import datetime as _dt
import hashlib
import json
import os
import re
import secrets
import shutil
import tempfile
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Dict, Iterable, Iterator, List, Optional, Sequence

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
        raise _fail("工作台 id 不合法：%r（需 cwb_<16 位小写 hex>）" % (wb_id,), "NF-CWB-011",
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
        raise _fail("工作台 %s 正被另一个写入者锁住：%s" % (wb_id, lock), "NF-CWB-012",
                             fix="等另一个写者完成；确认是残留锁后手工删除该 .lock 再试",
                             path=str(lock)) from exc
    except OSError as exc:
        raise _fail("创建写锁失败：%s：%s" % (lock, exc), "NF-CWB-012",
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
        except FileNotFoundError:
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
        raise _fail("selection.%s 必须是字符串数组（收到 %s）" % (field, type(raw).__name__), "NF-CWB-011",
                             fix="传 [\"...\"] 形式的数组", path="$.selection.%s" % field)
    out: set = set()
    for x in raw:
        if not isinstance(x, str):
            raise _fail("selection.%s 只能包含字符串（收到 %r）" % (field, x), "NF-CWB-011",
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
        raise _fail("selection 含未知字段：%s" % ", ".join(extra), "NF-CWB-011",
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
        except OSError:
            return
        h.update(("%s|%d|%d\n" % (p, st.st_size, st.st_mtime_ns)).encode("utf-8"))

    def scan_dir(d: str, suffix: str = "") -> None:
        try:
            entries = list(os.scandir(d))
        except OSError:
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


def project(repo_root: Any, raw_selection: Any, _canonical: bool = False) -> Dict[str, Any]:
    """把 selection 交给真实 pack_combo.combine，投影出 union/dedupe/usage/gaps。纯读。

    _canonical=True 表示 raw_selection 已由 canonical_selection 规范化（内部复用，避免重复源面 stat 签名）。
    """
    repo = _repo_path(repo_root)
    from core import pack_combo as pc
    sel = raw_selection if _canonical else canonical_selection(repo, raw_selection)
    prof = pc.profiles(str(repo))
    contracts = pc._module_contracts(str(repo))
    asset_index = pc._asset_index(str(repo))
    prof, all_mods, by_stem = _module_maps(repo)
    sel_digest = selection_digest(sel)

    # --- selection resolution diagnostics (只做选择解析；五条不变量仍由 cert 给)
    # 传给 combine 的 extra_modules 只含可解析 id：避免引擎的裸号后缀回退把未知/歧义 id
    # 静默落到同号的别包模块上。
    unknown_modules: List[str] = []
    ambiguous_modules: List[Dict[str, Any]] = []
    resolved_modules: List[str] = []
    for mid in sel["modules"]:
        rec = all_mods.get(mid) or contracts.get(mid)
        if rec and str(rec.get("id") or mid) == mid:
            resolved_modules.append(mid)
            continue
        if ":" not in mid and by_stem.get(mid):
            ambiguous_modules.append({"input": mid, "candidates": sorted(by_stem[mid])})
        else:
            unknown_modules.append(mid)
    resolved_modules = sorted(set(resolved_modules))
    cert = pc.combine(str(repo), packs=sel["packs"], extra_modules=resolved_modules,
                      extra_assets=sel["assets"])
    conflicts: List[Dict[str, Any]] = []
    owners: Dict[str, List[str]] = defaultdict(list)
    for pname in sel["packs"]:
        pr = prof.get(pname)
        if not pr:
            continue
        for rec in pr.get("module_recs") or []:
            mid = str(rec.get("id") or "")
            if mid:
                owners[mid].append(pname)
    # 同 id 冲突按**内容**判定（V6-15）：多包声明同一模块 id 时，模块文档字节摘要相同 = 同内容
    # 重复（去重为一份，不算冲突，交 V6-15 报告记 info）；不同内容/取不到定义摘要才是硬冲突 gap。
    def _module_doc_digest(pname: str, mid: str) -> str:
        # 注意：同名模块 id 在两个包里时 contract 表只留最后一份 rec（path 会串包）；必须按包目录
        # 扫 modules/*.md 找本包自己的定义文档，才能按内容判断「同 id 同内容 vs 不同内容」。
        from core import conformance_scan as _csc
        mdir = repo / "community" / pname / "modules"
        if not mdir.is_dir():
            return ""
        for p in sorted(mdir.glob("*.md")):
            try:
                text = p.read_text(encoding="utf-8")
            except OSError:
                continue
            fenced = _csc._fence_yaml(text, "machine_contract") or {}
            mc = fenced.get("machine_contract") if isinstance(fenced, dict) else None
            rid = str((mc or {}).get("id") or p.stem.split("_")[0])
            if rid == mid:
                try:
                    return hashlib.sha256(p.read_bytes()).hexdigest()
                except OSError:
                    return ""
        return ""

    for mid in sorted(owners):
        pack_owners = sorted(set(owners[mid]))
        if len(pack_owners) > 1:
            digs = [_module_doc_digest(pn, mid) for pn in pack_owners]
            if any(not d for d in digs) or len(set(digs)) > 1:
                conflicts.append({"module": mid, "packs": pack_owners})

    # --- gaps (全列，不截断；每条 kind/target/detail/fix)
    gaps: List[Dict[str, str]] = []
    for p in cert.get("unknown_packs") or []:
        gaps.append(_gap("unknown_pack", str(p), "包 %s 不在已登记协议包中" % p,
                         "用 nf combine workbench catalog 查已登记包名并修正拼写；或改用 --modules/--assets 组件级选择"))
    for m in unknown_modules:
        gaps.append(_gap("unknown_module", m, "所选模块 id %s 未在模块契约中找到" % m,
                         "用 catalog 查全限定模块 id（包名:模块号）；未知 id 不会被静默丢掉"))
    for a in ambiguous_modules:
        gaps.append(_gap("module_ambiguous", a["input"],
                         "裸模块号 %s 在多个包中同名：%s" % (a["input"], ", ".join(a["candidates"])),
                         "改用全限定模块 id（包名:模块号）明确归属"))
    for c in conflicts:
        gaps.append(_gap("module_source_conflict", c["module"],
                         "多个所选包都声明模块 %s：%s" % (c["module"], ", ".join(c["packs"])),
                         "只保留一个拥有该模块 id 的源包，或去掉冲突包后重选"))
    for m in cert.get("module_missing_contract") or []:
        gaps.append(_gap("module_missing_contract", str(m), "模块 %s 缺机读契约（machine_contract）" % m,
                         "补齐源包模块契约，或去掉该包/模块"))
    dep = cert.get("dependency_closure") or {}
    for d in dep.get("dangling") or []:
        gaps.append(_gap("dependency_dangling", str(d.get("needs")),
                         "模块 %s 依赖 %s：组合内无此模块且不是官方核心 13 件" % (d.get("module"), d.get("needs")),
                         "选入提供依赖 %s 的域包或模块（--packs/--modules）后重算" % d.get("needs")))
    unpublished = set(cert.get("events_unpublished") or [])
    for e in (cert.get("event_closure") or {}).get("unbridged") or []:
        # 每个 unbridged 都列 event_unbridged（覆盖证书 event_closure.unbridged）；
        # 若全仓无发布方，再显式列 event_unpublished（覆盖证书 events_unpublished）。
        gaps.append(_gap("event_unbridged", str(e), "订阅的事件 %s 在组合内/官方核心中无发布方" % e,
                         "选入发布 %s 的域包/模块，或改用已桥事件" % e))
        if e in unpublished:
            gaps.append(_gap("event_unpublished", str(e), "订阅的事件 %s 在全仓没有任何发布方" % e,
                             "去掉订阅该事件的模块，或选入/实现发布该事件的模块"))
    for r in cert.get("references_unresolved") or []:
        gaps.append(_gap("reference_unresolved", str(r.get("module_id")),
                         "包 %s 的 references 指向 %s:%s 无法解析" % (r.get("by"), r.get("source_package"), r.get("module_id")),
                         "检查源包 references 或改选能解析该引用的源包"))
    for a in cert.get("assets_unresolved") or []:
        gaps.append(_gap("asset_unresolved", str(a), "资产 %s 未在任何源包 provenance 台账中找到" % a,
                         "用 catalog 查 包名:资产键；资产键须在源包 assets/provenance.json 登记"))
    gaps.sort(key=lambda g: (g["kind"], g["target"], g["detail"]))
    extra_blocking = bool(unknown_modules or ambiguous_modules or conflicts)
    legal = bool(cert.get("legal")) and not extra_blocking

    # --- module union / dedupe / usage
    mention_counts: Counter = Counter()
    mention_sources: Dict[str, List[str]] = defaultdict(list)
    unknown_mentions = 0

    def _mention_module(mid: str, source: str) -> None:
        nonlocal unknown_mentions
        rec = all_mods.get(mid)
        if rec is None and mid in contracts and str((contracts.get(mid) or {}).get("id")) == mid:
            rec = contracts[mid]
        if rec is None:
            unknown_mentions += 1
            return
        full = str(rec.get("id") or mid)
        mention_counts[full] += 1
        mention_sources[full].append(source)

    for pname in sel["packs"]:
        pr = prof.get(pname)
        if not pr:
            continue
        for mid in pr.get("modules") or []:
            _mention_module(str(mid), "pack:" + pname)
    for mid in sel["modules"]:
        _mention_module(mid, "selection")
    for b in cert.get("modules_borrowed") or []:
        mid = str(b.get("module") or "")
        mention_counts[mid] += 1
        mention_sources[mid].append("borrowed:" + str(b.get("from") or b.get("by") or ""))
    raw_module_mentions = sum(mention_counts.values()) + unknown_mentions
    dup_modules = [{"id": mid, "count": c, "sources": sorted(mention_sources[mid])}
                   for mid, c in sorted(mention_counts.items()) if c > 1]
    unique_modules = len(cert.get("modules") or [])

    borrow_by_mod = {str(b.get("module") or ""): b for b in cert.get("modules_borrowed") or []}
    module_sources: Dict[str, Dict[str, Any]] = {}
    by_pack_counter: Counter = Counter()
    by_origin: Counter = Counter()
    for mid in cert.get("modules") or []:
        rec = contracts.get(mid) or all_mods.get(mid) or {}
        b = borrow_by_mod.get(mid)
        explicit = mid in sel["modules"] or (str(rec.get("stem") or "") in sel["modules"])
        origin = "borrowed" if b else ("explicit" if explicit else "pack")
        pack = str(rec.get("pack") or (b.get("from") if b else "") or "")
        module_sources[mid] = {"pack": pack, "layer": str(rec.get("layer") or ""),
                               "origin": origin, "explicit": bool(explicit),
                               "borrowed": bool(b), "borrow": copy.deepcopy(b) if b else None}
        by_pack_counter[pack] += 1
        by_origin[origin] += 1
    by_layer = {str(row.get("layer")): len(row.get("modules") or [])
                for row in cert.get("layer_stacks") or []}
    borrowed_details: List[Dict[str, Any]] = []
    for b in cert.get("modules_borrowed") or []:
        item = copy.deepcopy(b)
        if not item.get("why"):
            item["why"] = ("被 %s 的 references 只读借阅（asset_readonly 白名单）" % (b.get("by") or "<组件级>"))
        borrowed_details.append(item)
    borrowed_details.sort(key=lambda x: (str(x.get("by") or ""), str(x.get("module") or "")))

    # --- asset union / dedupe / usage
    asset_map: Dict[str, Dict[str, Any]] = {}
    asset_mentions: Dict[str, List[str]] = defaultdict(list)
    asset_unresolved_specs = list(cert.get("assets_unresolved") or [])

    def _add_asset(pack: str, key: str, origin: str, for_module: str = "") -> None:
        spec = "%s:%s" % (pack, key)
        if spec not in asset_map:
            rec = None
            pr = prof.get(pack) or {}
            for a in pr.get("assets") or []:
                if str(a.get("key")) == key:
                    rec = a
                    break
            if rec is None:
                rec = asset_index.get((pack, key)) or {}
            asset_map[spec] = {"spec": spec, "pack": pack, "key": key,
                               "module": str((rec or {}).get("module") or ""),
                               "file": str((rec or {}).get("file") or ""),
                               "for_module": for_module or str((rec or {}).get("module") or ""),
                               "mode": "asset_readonly", "origin": origin}
        elif origin == "explicit" and asset_map[spec]["origin"] == "pack":
            asset_map[spec]["origin"] = "explicit"
        if for_module and not asset_map[spec].get("for_module"):
            asset_map[spec]["for_module"] = for_module

    for pname in sel["packs"]:
        pr = prof.get(pname)
        if not pr:
            continue
        for a in pr.get("assets") or []:
            key = str(a.get("key") or "")
            if not key:
                continue
            asset_mentions["%s:%s" % (pname, key)].append("pack:" + pname)
            _add_asset(pname, key, "pack")
    for spec in sel["assets"]:
        pkg, sep, key = spec.partition(":")
        asset_mentions[spec].append("selection")
        if sep and key and (pkg, key) in asset_index:
            _add_asset(pkg, key, "explicit")
    for b in cert.get("assets_borrowed") or []:
        src = str(b.get("from") or "")
        key = str(b.get("key") or "")
        if src and key:
            _add_asset(src, key, "borrowed", for_module=str(b.get("for_module") or ""))
                
    dup_assets = [{"spec": spec, "count": len(srcs), "sources": sorted(srcs)}
                  for spec, srcs in sorted(asset_mentions.items()) if len(srcs) > 1]
    raw_assets = sum(len(v) for v in asset_mentions.values())
    union_assets = sorted(asset_map.values(), key=lambda x: x["spec"])
    assets_by_pack = Counter(a["pack"] for a in asset_map.values())
    for p in sel["packs"]:
        by_pack_counter.setdefault(p, 0)
    owners_all = set(by_pack_counter) | set(assets_by_pack)
    for b in cert.get("modules_borrowed") or []:
        owners_all.add(str(b.get("from") or ""))
    owners_all.discard("")
    by_pack = {p: int(by_pack_counter.get(p, 0)) for p in sorted(owners_all)}
    assets_by_pack_out = {p: int(assets_by_pack.get(p, 0)) for p in sorted(owners_all)}
    selected_refs = 0
    pack_usage: List[Dict[str, Any]] = []
    for p in sorted(owners_all):
        pr = prof.get(p) or {}
        if p in sel["packs"]:
            selected_refs += len(pr.get("references") or [])
        pack_usage.append({"pack": p, "selected": p in sel["packs"],
                           "declared_modules": len(pr.get("modules") or []),
                           "declared_assets": len(pr.get("assets") or []),
                           "modules_in_union": int(by_pack_counter.get(p, 0)),
                           "assets_in_union": int(assets_by_pack.get(p, 0)),
                           "borrowed_from": sum(1 for b in cert.get("modules_borrowed") or []
                                                if str(b.get("from") or "") == p)})
    unresolved_count = len(asset_unresolved_specs) + sum(
        1 for spec in sel["assets"] if not (spec.partition(":")[1] and
                                             (spec.partition(":")[0], spec.partition(":")[2]) in asset_index))

    result: Dict[str, Any] = {
        "legal": legal,
        "engine_legal": bool(cert.get("legal")),
        "combo_digest": _combo_digest_of(cert),
        "engine_certificate_digest": str(cert.get("digest") or ""),
        "unknown_packs": sorted(str(p) for p in (cert.get("unknown_packs") or [])),
        "union": {"modules": list(cert.get("modules") or []),
                  "assets": union_assets,
                  "counts": {"modules": len(cert.get("modules") or []),
                             "assets": len(union_assets)}},
        "dedupe": {"raw_module_mentions": int(raw_module_mentions),
                   "unique_modules": int(unique_modules),
                   "unknown_module_mentions": int(unknown_mentions),
                   "duplicates": dup_modules,
                   "raw_assets": int(raw_assets),
                   "unique_assets": len(union_assets),
                   "unresolved_asset_mentions": int(unresolved_count),
                   "duplicate_assets": dup_assets,
                   "borrowed_modules": len(cert.get("modules_borrowed") or []),
                   "borrowed_assets": len(cert.get("assets_borrowed") or [])},
        "usage": {"modules": len(cert.get("modules") or []),
                  "assets": len(union_assets),
                  "by_pack": by_pack,
                  "assets_by_pack": assets_by_pack_out,
                  "by_layer": by_layer,
                  "by_origin": {k: int(by_origin.get(k, 0)) for k in ("pack", "explicit", "borrowed")},
                  "borrowed": {"modules": len(cert.get("modules_borrowed") or []),
                               "assets": len(cert.get("assets_borrowed") or [])},
                  "references": int(selected_refs),
                  "modules_borrowed": borrowed_details,
                  "assets_borrowed": copy.deepcopy(cert.get("assets_borrowed") or []),
                  "pack_usage": pack_usage},
        "layer_stacks": copy.deepcopy(cert.get("layer_stacks") or []),
        "module_sources": module_sources,
        "gaps": gaps,
        "certificate": cert,
    }
    derived_from = {"source_packs": list(sel["packs"]),
                    "selected_modules": list(sel["modules"]),
                    "selected_assets": list(sel["assets"]),
                    "certificate_digest": result["combo_digest"],
                    "certificate_schema": "nf-combo/1",
                    "engine": "pack_combo.combine"}
    return {"selection": sel, "selection_digest": sel_digest, "result": result,
            "derived_from": derived_from}


# ------------------------------------------------------------------ persistence
_SCHEMA_CACHE: Dict[str, Any] = {}


def _schema_path(name: str) -> Path:
    return default_repo_root() / "app" / "schema" / (name + ".schema.json")


_VALIDATED_OK_CACHE: Dict[str, bool] = {}
_VALIDATED_OK_CACHE_MAX = 16


def _validate_schema(name: str, doc: Any) -> List[str]:
    key = name
    validator = _SCHEMA_CACHE.get(key)
    if validator is None:
        try:
            from jsonschema import Draft202012Validator
        except ImportError as exc:
            raise _fail("缺少 jsonschema 依赖，无法校验工作台 schema；请安装 requirements.txt 中的 jsonschema 后重试",
                         "NF-CWB-001") from exc
        schema = json.loads(_schema_path(name).read_text(encoding="utf-8"))
        validator = Draft202012Validator(schema)
        _SCHEMA_CACHE[key] = validator
    # 内容键短路：同一份文档（如 1,000 模块工作台）连续读取/生成/复算时不再重复跑整棵 jsonschema
    # （实测 1,000 模块工作台一次校验 ~180ms）；键 = schema 名 + canonical(doc) 的 sha256；
    # 只缓存「通过」，失败信息不缓存（诊断始终逐次现算）。
    memo = None
    try:
        memo = name + ":" + hashlib.sha256(canonical_bytes(doc)).hexdigest()
    except (TypeError, ValueError, RecursionError):
        memo = None
    if memo is not None and _VALIDATED_OK_CACHE.get(memo):
        return []
    errs = []
    for e in validator.iter_errors(doc):
        errs.append("%s: %s" % ("/".join(str(x) for x in e.absolute_path) or "$", e.message))
    errs.sort()
    if memo is not None and not errs:
        if len(_VALIDATED_OK_CACHE) >= _VALIDATED_OK_CACHE_MAX:
            _VALIDATED_OK_CACHE.clear()
        _VALIDATED_OK_CACHE[memo] = True
    return errs


def _assert_schema(name: str, doc: Any, what: str) -> None:
    errs = _validate_schema(name, doc)
    if errs:
        raise _fail("%s 不符合 %s schema：%s" % (what, name, "；".join(errs[:4])), "NF-CWB-001",
                             fix="按 app/schema/%s.schema.json 修正；不要手改工作台文件硬过" % name,
                             path=errs[0].split(":", 1)[0])


def _check_consistency(doc: Dict[str, Any], what: str = "工作台文档") -> None:
    try:
        sd = selection_digest(doc.get("selection"))
    except WorkbenchError:
        sd = ""
    if sd != doc.get("selection_digest"):
        raise _fail("%s 的 selection_digest 与 selection 不一致（文件被改或损坏）" % what, "NF-CWB-001",
                             fix="从旧 revision 重新读出或重新 solve/save；不要手改 digest",
                             path="$.selection_digest")
    cert = (doc.get("result") or {}).get("certificate")
    if not isinstance(cert, dict):
        raise _fail("%s 缺 result.certificate，无法复算 combo_digest" % what, "NF-CWB-001",
                             fix="重新 solve 并 save", path="$.result.certificate")
    cd = _combo_digest_of(cert)
    if cd != (doc.get("result") or {}).get("combo_digest"):
        raise _fail("%s 的 combo_digest 与 result.certificate 不一致" % what, "NF-CWB-001",
                             fix="重新 solve 并 save；证书摘要不可手改", path="$.result.combo_digest")
    if cd != (doc.get("derived_from") or {}).get("certificate_digest"):
        raise _fail("%s 的 derived_from.certificate_digest 与 combo_digest 不一致" % what, "NF-CWB-001",
                             fix="重新 solve 并 save", path="$.derived_from.certificate_digest")


def _read_json_file(path: Path, what: str) -> Dict[str, Any]:
    if not path.is_file():
        raise _fail("%s 不存在：%s" % (what, path), "NF-CWB-003",
                             fix="用 nf combine workbench list 查看已有 id/--root 数据根", path=str(path))
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise _fail("%s 不是合法 JSON：%s（%s）" % (what, path, exc), "NF-CWB-001",
                             fix="文件损坏：从 revisions/ 或备份恢复；不要改名冒充好文件", path=str(path)) from exc
    if not isinstance(doc, dict):
        raise _fail("%s 顶层不是 JSON object：%s" % (what, path), "NF-CWB-001", path=str(path))
    return doc


def _load_wb_doc(root: Optional[Any], wb_id: str, revision: Optional[int] = None) -> Dict[str, Any]:
    _check_id(wb_id)
    if revision is not None:
        try:
            rev = int(revision)
        except (TypeError, ValueError) as exc:
            raise _fail("revision 必须是正整数：%r" % (revision,), "NF-CWB-010", path="$.revision") from exc
        if rev < 1:
            raise _fail("revision 必须是正整数：%r" % (revision,), "NF-CWB-010", path="$.revision")
        path = _rev_path(root, wb_id, rev)
        if not path.is_file():
            raise _fail("工作台 %s 没有 revision %d 的快照：%s" % (wb_id, rev, path), "NF-CWB-010",
                                 fix="只有被新 revision 取代的旧 revision 才有快照；当前 revision 用 show 不带 --revision",
                                 path=str(path))
        doc = _read_json_file(path, "工作台旧 revision")
        what = "工作台 %s@r%d" % (wb_id, rev)
    else:
        path = _wb_path(root, wb_id)
        if not path.is_file():
            raise _fail("工作台不存在：%s（%s）" % (wb_id, path), "NF-CWB-003",
                                 fix="用 nf combine workbench list 查看已有 id；检查 --root 数据根",
                                 path=str(path))
        doc = _read_json_file(path, "工作台")
        what = "工作台 %s" % wb_id
    if doc.get("id") != wb_id:
        raise _fail("%s 的 id 字段（%r）与文件名不一致" % (what, doc.get("id")), "NF-CWB-001",
                             path="$.id")
    _assert_schema("nf-combo-workbench", doc, what)
    _check_consistency(doc, what)
    if revision is not None and int(doc.get("revision") or 0) != int(revision):
        raise _fail("旧 revision 快照的 revision 字段（%s）与请求 %s 不一致"
                             % (doc.get("revision"), revision), "NF-CWB-010", path="$.revision")
    return doc


def _new_history(action: str, rev: int, at: str, actor: str, sel_digest: str,
                 combo_digest: str, detail: str = "") -> Dict[str, Any]:
    return {"revision": int(rev), "action": action, "at": at, "actor": actor or "user",
            "selection_digest": sel_digest, "combo_digest": combo_digest, "detail": detail}


def _commit_revision(root: Optional[Any], old: Dict[str, Any], new: Dict[str, Any]) -> None:
    """先把旧 revision 存成不可变快照，再原子替换当前文件。"""
    old_rev = int(old.get("revision") or 0)
    snap = _rev_path(root, str(old.get("id")), old_rev)
    if snap.is_file():
        try:
            existing = json.loads(snap.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise _fail("旧 revision 快照损坏：%s（%s）" % (snap, exc), "NF-CWB-001",
                                 fix="不要覆盖历史；从备份恢复", path=str(snap)) from exc
        if canonical_bytes(existing) != canonical_bytes(old):
            raise _fail("旧 revision 快照与当前内容不一致（拒绝覆盖历史）：%s" % snap, "NF-CWB-001",
                                 fix="保留历史快照；查清是否两个写者绕过 expected_revision", path=str(snap))
    else:
        _atomic_write_text(snap, _pretty(old))
    _atomic_write_text(_wb_path(root, str(new["id"])), _pretty(new))


def _freshness(repo: Path, doc: Dict[str, Any]) -> Dict[str, Any]:
    fresh = project(repo, doc.get("selection") or {})
    stored_combo = (doc.get("result") or {}).get("combo_digest")
    stored_legal = bool((doc.get("result") or {}).get("legal"))
    fresh_combo = fresh["result"]["combo_digest"]
    fresh_legal = bool(fresh["result"]["legal"])
    if fresh["selection_digest"] != doc.get("selection_digest"):
        reason = "selection_mismatch"
    elif fresh_combo != stored_combo:
        reason = "source_changed"
    elif fresh_legal != stored_legal:
        reason = "legality_changed"
    else:
        reason = ""
    return {"fresh": reason == "", "reason": reason,
            "stored_combo_digest": stored_combo, "current_combo_digest": fresh_combo,
            "stored_legal": stored_legal, "current_legal": fresh_legal,
            "current_gaps": copy.deepcopy(fresh["result"]["gaps"]) if reason else []}


def _require_fresh(repo: Path, doc: Dict[str, Any], action: str) -> None:
    fr = _freshness(repo, doc)
    if not fr["fresh"]:
        raise _fail("工作台结果已陈旧（%s）：stored=%s current=%s，不能拿旧结果%s"
                             % (fr["reason"], fr["stored_combo_digest"], fr["current_combo_digest"], action),
                             "NF-CWB-005",
                             fix="先 nf combine workbench edit <id> --expected-revision %s --confirm 重新求解并保存新 revision" % doc.get("revision"),
                             path="$.result", result={"freshness": fr})
    if not bool((doc.get("result") or {}).get("legal")):
        gaps = (doc.get("result") or {}).get("gaps") or []
        brief = "；".join("%s@%s" % (g.get("kind"), g.get("target")) for g in gaps[:6])
        raise _fail("组合非法（state=%s），不能%s；缺口 %d 条：%s" % (doc.get("state"), action, len(gaps), brief),
                             "NF-CWB-004",
                             fix="按 result.gaps 的 fix 逐条修复选择（unknown_pack/依赖/事件/契约/资产等），重新 save 后再试",
                             path="$.result.gaps", result={"gaps": gaps})


def new_workbench(root: Optional[Any], repo: Optional[Any], name: str, selection: Any, *,
                  at: Optional[str] = None, actor: str = "user", confirm: bool = False,
                  nonce: Optional[str] = None) -> Dict[str, Any]:
    """命名新建：新 cwb_ id + revision 1；求解并落盘（需 confirm）。"""
    if confirm is not True:
        raise _fail("新建工作台是写操作，需要显式确认（--confirm / _meta.consent=true）", "NF-CWB-006",
                             fix="加 --confirm（CLI）或 params._meta.consent=true + capability grant（MCP）",
                             exit_code=2)
    if not isinstance(name, str) or not name.strip():
        raise _fail("name 不能为空（name 只是标签，不是身份）；请核对输入后重试", "NF-CWB-011", fix="给 --name <可读名称>", path="$.name")
    name = name.strip()
    if len(name) > MAX_NAME:
        raise _fail("name 超长（>%d）" % MAX_NAME, "NF-CWB-011", fix="缩短显示名", path="$.name")
    rp = _repo_path(repo)
    rt = _root_path(root)
    ts = _now(at)
    sel = canonical_selection(rp, selection)
    proj = project(rp, sel, _canonical=True)
    sd = proj["selection_digest"]
    combo = proj["result"]["combo_digest"]
    base_nonce = nonce if nonce is not None else secrets.token_hex(8)
    wb_id = ""
    for i in range(32):
        n = base_nonce if i == 0 else "%s-%d" % (base_nonce, i)
        cand = "cwb_" + canonical_digest({"schema": "nf-combo-workbench-id/1", "name": name,
                                          "selection": sel, "at": ts, "nonce": n})[:16]
        if not _wb_path(rt, cand).exists() and not _wb_path(rt, cand).exists() and not _rev_path(rt, cand, 1).exists():
            wb_id = cand
            break
    if not wb_id:
        raise _fail("生成唯一工作台 id 失败（重试 32 次）", "NF-CWB-001", fix="换 at/nonce 或稍后重试")
    legal = bool(proj["result"]["legal"])
    doc: Dict[str, Any] = {
        "schema": SCHEMA, "id": wb_id, "name": name, "revision": 1,
        "state": "solved" if legal else "blocked",
        "selection": sel, "selection_digest": sd,
        "result": proj["result"], "derived_from": proj["derived_from"],
        "materialized": None, "order_ref": None,
        "created_at": ts, "updated_at": ts,
        "history": [_new_history("created", 1, ts, actor, sd, combo, "new")],
    }
    _assert_schema("nf-combo-workbench", doc, "新建的工作台")
    with _locked(rt, wb_id):
        path = _wb_path(rt, wb_id)
        if path.exists():
            raise _fail("工作台 id 冲突：%s 已存在" % wb_id, "NF-CWB-002", fix="重试或换 nonce")
        _atomic_write_text(path, _pretty(doc))
    return doc


def _apply_edits(sel: Dict[str, List[str]], add: Optional[Dict[str, Any]],
                 remove: Optional[Dict[str, Any]]) -> Dict[str, List[str]]:
    out = {"packs": list(sel["packs"]), "modules": list(sel["modules"]), "assets": list(sel["assets"])}
    for field in ("packs", "modules", "assets"):
        adds = normalize_selection({field: (add or {}).get(field) or []})[field]
        rems = set(normalize_selection({field: (remove or {}).get(field) or []})[field])
        for x in adds:
            if x not in out[field]:
                out[field].append(x)
        out[field] = [x for x in out[field] if x not in rems]
    return normalize_selection(out)


def save_workbench(root: Optional[Any], repo: Optional[Any], wb_id: str, expected_revision: Any, *,
                   name: Optional[str] = None, selection: Optional[Any] = None,
                   add: Optional[Dict[str, Any]] = None, remove: Optional[Dict[str, Any]] = None,
                   at: Optional[str] = None, actor: str = "user", confirm: bool = False,
                   action: str = "") -> Dict[str, Any]:
    """再编辑/保存新 revision：必须给 expected_revision；改名/改选择都产出新 revision。"""
    if confirm is not True:
        raise _fail("保存工作台是写操作，需要显式确认（--confirm / _meta.consent=true）", "NF-CWB-006",
                             fix="加 --confirm（CLI）或 params._meta.consent=true + capability grant（MCP）", exit_code=2)
    _check_id(wb_id)
    try:
        exp = int(expected_revision)
    except (TypeError, ValueError) as exc:
        raise _fail("缺少合法的 expected_revision（收到 %r）" % (expected_revision,), "NF-CWB-002",
                             fix="传 --expected-revision <show 里的 revision>；无 expected_revision 的更新会静默丢更新，必须拒绝",
                             path="$.expected_revision") from exc
    rp = _repo_path(repo)
    rt = _root_path(root)
    ts = _now(at)
    with _locked(rt, wb_id):
        old = _load_wb_doc(rt, wb_id, None)
        cur_rev = int(old.get("revision") or 0)
        if exp != cur_rev:
            raise _fail("expected_revision=%d 与当前 revision=%d 不一致（并发写冲突，拒绝覆盖）" % (exp, cur_rev),
                                 "NF-CWB-002",
                                 fix="重新 show 看当前 revision，合并你的修改后再 save",
                                 path="$.expected_revision", result={"current_revision": cur_rev})
        new_name = old["name"] if name is None else name
        if not isinstance(new_name, str) or not new_name.strip():
            raise _fail("name 不能为空；请核对输入后重试", "NF-CWB-011", fix="给 --name <可读名称>", path="$.name")
        new_name = new_name.strip()
        if len(new_name) > MAX_NAME:
            raise _fail("name 超长（>%d）" % MAX_NAME, "NF-CWB-011", fix="缩短显示名", path="$.name")
        old_sel = old["selection"]
        if selection is not None:
            base = {"packs": [], "modules": [], "assets": []}
            for field in ("packs", "modules", "assets"):
                base[field] = list((selection or {}).get(field) or []) if isinstance(selection, dict) else []
            raw_sel = base
        elif add is not None or remove is not None:
            raw_sel = _apply_edits(old_sel, add, remove)
        else:
            raw_sel = old_sel
        sel = canonical_selection(rp, raw_sel)
        sel_changed = sel != old_sel or selection_digest(sel) != old["selection_digest"]
        proj = project(rp, sel, _canonical=True)
        sd = proj["selection_digest"]
        legal = bool(proj["result"]["legal"])
        new_rev = cur_rev + 1
        doc = copy.deepcopy(old)
        doc["name"] = new_name
        doc["revision"] = new_rev
        doc["parent_revision"] = cur_rev
        doc["prev_digest"] = canonical_digest(old)
        doc["selection"] = sel
        doc["selection_digest"] = sd
        doc["result"] = proj["result"]
        doc["derived_from"] = proj["derived_from"]
        if legal and not sel_changed and doc.get("order_ref"):
            doc["state"] = "ordered"
        elif legal and not sel_changed and doc.get("materialized"):
            doc["state"] = "materialized"
        else:
            doc["state"] = "solved" if legal else "blocked"
        if sel_changed:
            doc["materialized"] = None
            doc["order_ref"] = None
        doc["updated_at"] = ts
        act = action if action else ("edited" if sel_changed else ("renamed" if new_name != old["name"] else "saved"))
        detail = "selection changed" if sel_changed else ("renamed" if new_name != old["name"] else "saved")
        doc["history"] = list(old.get("history") or []) + [
            _new_history(act, new_rev, ts, actor, sd, proj["result"]["combo_digest"], detail)]
        _assert_schema("nf-combo-workbench", doc, "保存后的工作台")
        _commit_revision(rt, old, doc)
    return doc


def load_workbench(root: Optional[Any], repo: Optional[Any], wb_id: str, *,
                   revision: Optional[int] = None) -> Dict[str, Any]:
    """只读原样加载（persisted state，不做 freshness 改写）。"""
    rt = _root_path(root)
    doc = _load_wb_doc(rt, wb_id, revision)
    return doc


def show_workbench(root: Optional[Any], repo: Optional[Any], wb_id: str, *,
                   revision: Optional[int] = None) -> Dict[str, Any]:
    """只读展示：附 freshness；源变/证书变 -> state=stale（不写盘）。"""
    rt = _root_path(root)
    rp = _repo_path(repo)
    doc = _load_wb_doc(rt, wb_id, revision)
    fr = _freshness(rp, doc)
    out = copy.deepcopy(doc)
    out["freshness"] = fr
    if not fr["fresh"]:
        out["state"] = "stale"
    return out


def list_workbenches(root: Optional[Any]) -> Dict[str, Any]:
    """列出数据根下的工作台（坏文件进 invalid，不静默跳过；只读）。"""
    rt = _root_path(root)
    d = workbench_dir(rt)
    rows: List[Dict[str, Any]] = []
    invalid: List[Dict[str, Any]] = []
    if d.is_dir():
        for f in sorted(d.glob("*.json")):
            try:
                doc = json.loads(f.read_text(encoding="utf-8"))
                if not isinstance(doc, dict):
                    raise ValueError("顶层不是对象；请检查工作台文件为 JSON 对象后重试")
                wb_id = str(doc.get("id") or "")
                _check_id(wb_id)
                _assert_schema("nf-combo-workbench", doc, "工作台")
                rows.append({"id": wb_id, "name": doc.get("name"),
                             "revision": doc.get("revision"), "state": doc.get("state"),
                             "legal": bool((doc.get("result") or {}).get("legal")),
                             "selection_digest": doc.get("selection_digest"),
                             "combo_digest": (doc.get("result") or {}).get("combo_digest"),
                             "updated_at": doc.get("updated_at"),
                             "path": f.relative_to(rt).as_posix()})
            except Exception as exc:  # noqa: BLE001
                err = exc if isinstance(exc, WorkbenchError) else None
                invalid.append({"file": f.relative_to(rt).as_posix(),
                                "error": {"code": err.code if err else "NF-CWB-001",
                                          "message": err.message if err else str(exc)}})
    rows.sort(key=lambda r: r["id"])
    return {"schema": LIST_SCHEMA, "root": str(rt), "count": len(rows),
            "workbenches": rows, "invalid": invalid}


def catalog(repo: Optional[Any], query: Optional[str] = None) -> Dict[str, Any]:
    """可搜索目录（只读）：已登记 packs / modules / assets（来自 pack_combo.profiles）。"""
    rp = _repo_path(repo)
    from core import pack_combo as pc
    prof = pc.profiles(str(rp))
    packs: List[Dict[str, Any]] = []
    modules: List[Dict[str, Any]] = []
    assets: List[Dict[str, Any]] = []
    for pname in sorted(prof):
        pr = prof[pname]
        packs.append({"name": pname, "pipeline": pr.get("pipeline") or "",
                      "modules": sorted(pr.get("modules") or []),
                      "module_count": len(pr.get("modules") or []),
                      "assets": sorted("%s:%s" % (pname, a.get("key")) for a in pr.get("assets") or []),
                      "layers": {k: sorted(v) for k, v in sorted((pr.get("layers") or {}).items())},
                      "references": len(pr.get("references") or [])})
        for rec in pr.get("module_recs") or []:
            modules.append({"id": str(rec.get("id") or ""), "pack": str(rec.get("pack") or pname),
                            "layer": str(rec.get("layer") or ""),
                            "stem": str(rec.get("stem") or "")})
        for a in pr.get("assets") or []:
            assets.append({"spec": "%s:%s" % (pname, a.get("key")), "pack": pname,
                           "key": str(a.get("key") or ""), "module": str(a.get("module") or ""),
                           "file": str(a.get("file") or "")})
    modules.sort(key=lambda m: (m["id"], m["pack"]))
    assets.sort(key=lambda a: a["spec"])
    q = (query or "").strip().lower()
    if q:
        packs = [p for p in packs if q in p["name"].lower()]
        modules = [m for m in modules if q in m["id"].lower() or q in m["pack"].lower()]
        assets = [a for a in assets if q in a["spec"].lower()]
    return {"schema": CATALOG_SCHEMA, "root": str(rp),
            "counts": {"packs": len(packs), "modules": len(modules), "assets": len(assets)},
            "packs": packs, "modules": modules, "assets": assets}


def solve(repo: Optional[Any], *, root: Optional[Any] = None, wb_id: Optional[str] = None,
          revision: Optional[int] = None, selection: Optional[Any] = None,
          at: Optional[str] = None) -> Dict[str, Any]:
    """只读求解：给 id（取保存的 selection）或直接给 selection；不写任何文件。"""
    if wb_id:
        rt = _root_path(root)
        doc = _load_wb_doc(rt, wb_id, revision)
        sel_in = doc["selection"]
        wb_rev: Optional[int] = int(doc.get("revision") or 0)
        wb_name = str(doc.get("name") or "")
    else:
        if selection is None:
            raise _fail("solve 需要 --id 或 --packs/--modules/--assets 之一", "NF-CWB-011",
                                 fix="给工作台 id，或直接给选择数组", path="$")
        sel_in = selection
        wb_rev = None
        wb_name = ""
    rp = _repo_path(repo)
    proj = project(rp, sel_in)
    legal = bool(proj["result"]["legal"])
    out: Dict[str, Any] = {"schema": SOLVE_SCHEMA,
                           "workbench_id": wb_id or None,
                           "workbench_name": wb_name,
                           "revision": wb_rev,
                           "selection": proj["selection"],
                           "selection_digest": proj["selection_digest"],
                           "result": proj["result"],
                           "derived_from": proj["derived_from"],
                           "legal": legal,
                           "state": "solved" if legal else "blocked",
                           "solved_at": _now(at)}
    return out


# ------------------------------------------------------------------ materialize
def _pkg_dir(repo: Path, package: str) -> Path:
    return repo / "community" / package


def _snapshot_tree(d: Path) -> Dict[str, bytes]:
    out: Dict[str, bytes] = {}
    if d.is_dir():
        for f in sorted(d.rglob("*")):
            if f.is_file():
                out[f.relative_to(d).as_posix()] = f.read_bytes()
    return out


def _restore_tree(d: Path, snap: Dict[str, bytes], existed: bool) -> None:
    if not existed:
        if d.exists():
            shutil.rmtree(d)
        return
    if not d.is_dir():
        d.mkdir(parents=True, exist_ok=True)
    for f in sorted(d.rglob("*"), reverse=True):
        if f.is_file() and f.relative_to(d).as_posix() not in snap:
            f.unlink()
    for rel, data in snap.items():
        p = d / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        if not p.is_file() or p.read_bytes() != data:
            from core import atomic_write
            atomic_write.write_bytes(p, data)


def _snapshot_file(p: Path) -> Dict[str, Any]:
    if p.is_file():
        return {"existed": True, "bytes": p.read_bytes()}
    return {"existed": False, "bytes": None}


def _restore_file(p: Path, snap: Dict[str, Any]) -> None:
    if snap.get("existed"):
        p.parent.mkdir(parents=True, exist_ok=True)
        if not p.is_file() or p.read_bytes() != snap["bytes"]:
            from core import atomic_write
            atomic_write.write_bytes(p, snap["bytes"])
    else:
        try:
            p.unlink()
        except FileNotFoundError:
            pass


def _registration_paths(repo: Path) -> List[Path]:
    from core import domain_pack as dpk
    return [repo / dpk.DOC02_REL, repo / "verify.sh", repo / "desktop" / "src" / "core" / "registry.json"]


def _proposed_package_name(doc: Dict[str, Any], selection: Dict[str, List[str]],
                           package_name: Optional[str]) -> str:
    if package_name is not None and str(package_name).strip():
        return str(package_name).strip()
    mat = doc.get("materialized") or {}
    if isinstance(mat, dict) and mat.get("package") and mat.get("selection_digest") == doc.get("selection_digest"):
        return str(mat["package"])
    if selection["packs"]:
        return "组合包-" + "-".join(selection["packs"][:2])
    return "组合包-" + str(doc["id"])[4:12]


def _check_materialize_target(repo: Path, doc: Dict[str, Any], package: str) -> None:
    if not PACKAGE_NAME_RE.fullmatch(package):
        raise _fail("组合包名不合形：%r（需 2-40 位中文/字母/数字/_/-）" % package,
                             "NF-CWB-007",
                             fix="用 --package-name 给一个已有的合法名称（不会覆盖已有包）", path="$.package")
    target = _pkg_dir(repo, package)
    mat = doc.get("materialized") or {}
    same = isinstance(mat, dict) and mat.get("package") == package and \
        mat.get("selection_digest") == doc.get("selection_digest")
    if target.exists() and not same:
        raise _fail("组合包名已被占用：community/%s（工作台不覆盖已有包）" % package,
                             "NF-CWB-007",
                             fix="换一个 --package-name；或先手工处理既有包", path="$.package")
    reg_path = repo / "desktop" / "src" / "core" / "registry.json"
    if reg_path.is_file():
        try:
            reg = json.loads(reg_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            reg = {}
        for p in (reg.get("protocols") or []) if isinstance(reg, dict) else []:
            if isinstance(p, dict) and p.get("package") == package and not same:
                raise _fail("组合包名已在 registry 登记：%s（工作台不覆盖已有包）" % package,
                                     "NF-CWB-007",
                                     fix="换一个 --package-name", path="$.package")
                


def _preview_result(doc: Dict[str, Any], out: Dict[str, Any], package: str,
                   selection: Dict[str, List[str]], revision: int) -> Dict[str, Any]:
    return {"schema": MATERIALIZE_SCHEMA, "dry_run": True,
            "workbench_id": doc["id"], "revision": revision,
            "selection": selection, "selection_digest": doc["selection_digest"],
            "combo_digest": (doc.get("result") or {}).get("combo_digest"),
            "engine_certificate_digest": str((out.get("certificate") or {}).get("digest") or ""),
            "package": out.get("package"), "path": "community/" + str(out.get("package")),
            "pipeline": out.get("pipeline"), "category": out.get("category"),
            "layers": out.get("layers") or {}, "references": out.get("references"),
            "modules": out.get("modules"), "files": out.get("files"),
            "paths": list(out.get("paths") or []),
            "changed": out.get("changed"), "will_write": out.get("changed"),
            "written": 0, "package_digest": None, "registered": None}


def preview_materialize(root: Optional[Any], repo: Optional[Any], wb_id: str, *,
                        expected_revision: Optional[int] = None, package_name: Optional[str] = None,
                        category: Optional[str] = None) -> Dict[str, Any]:
    """物化预览（只读）：合法 + 当前 digest 才给将生成的包/文件/层栈。"""
    rt = _root_path(root)
    rp = _repo_path(repo)
    _check_id(wb_id)
    doc = _load_wb_doc(rt, wb_id, None)
    if expected_revision is not None and int(expected_revision) != int(doc.get("revision") or 0):
        raise _fail("expected_revision=%s 与当前 revision=%s 不一致" % (expected_revision, doc.get("revision")),
                             "NF-CWB-002",
                             fix="重新 show 后按当前 revision 预览", path="$.expected_revision")
    _require_fresh(rp, doc, "物化")
    sel = doc["selection"]
    package = _proposed_package_name(doc, sel, package_name)
    _check_materialize_target(rp, doc, package)
    from core import pack_combo as pc
    out = pc.materialize(str(rp), packs=sel["packs"], combo_id=package, category=category or "",
                         write=False, extra_modules=sel["modules"], extra_assets=sel["assets"])
    if not out.get("ok"):
        raise _fail("不能物化：%s" % out.get("reason"), "NF-CWB-007",
                             fix="按 result.gaps 修复；组合包需要至少一个可借阅模块", path="$.result")
    if str((out.get("certificate") or {}).get("digest") or "") != str((doc["result"].get("certificate") or {}).get("digest") or ""):
        raise _fail("物化引擎重算的证书与工作台保存的证书不一致（源已变，结果陈旧）；请核对输入后重试", "NF-CWB-005",
                             fix="重新 solve/save 后再物化", path="$.result")
    return _preview_result(doc, out, package, sel, int(doc.get("revision") or 0))


def materialize_workbench(root: Optional[Any], repo: Optional[Any], wb_id: str, *,
                          expected_revision: Optional[int] = None,
                          package_name: Optional[str] = None, category: Optional[str] = None,
                          at: Optional[str] = None, actor: str = "user", confirm: bool = False,
                          report_id: Optional[str] = None) -> Dict[str, Any]:
    """显式确认物化：V6-15 fresh 相容性报告硬/软门 -> pack_combo.materialize + combo_register；失败快照回滚。"""
    if confirm is not True:
        raise _fail("物化是写操作，需要显式确认（--write --confirm / _meta.consent=true）", "NF-CWB-006",
                             fix="先不带 --write 预览；确认写盘再加 --write --confirm", exit_code=2)
    rt = _root_path(root)
    rp = _repo_path(repo)
    _check_id(wb_id)
    ts = _now(at)
    with _locked(rt, wb_id):
        doc = _load_wb_doc(rt, wb_id, None)
        if expected_revision is not None and int(expected_revision) != int(doc.get("revision") or 0):
            raise _fail("expected_revision=%s 与当前 revision=%s 不一致" % (expected_revision, doc.get("revision")),
                                 "NF-CWB-002",
                                 fix="重新 show 后按当前 revision 重试", path="$.expected_revision")
        # V6-15：物化前必须有与当前 revision/selection/combo/源元数据一致的 fresh 相容性报告；
        # hard -> NF-CC-004、未 ack soft -> NF-CC-005、无/过期报告 -> NF-CC-006/003（在任何写盘前拒）。
        from core import combo_compat as _cc
        try:
            _require_fresh(rp, doc, "物化")
        except WorkbenchError as _exc:
            if _exc.code != "NF-CWB-004":
                raise
            # 组合本身非法（V6-14）：若已有与当前 revision 一致的 fresh 报告，走 V6-15 门给出
            # NF-CC-004 + report_id/report_digest/findings/fix；没有报告时沿用 NF-CWB-004（带 gaps）。
            try:
                _cc.gate_for(root, repo, wb_id, doc, report_id=report_id, action="物化")
            except WorkbenchError as _cexc:
                if _cexc.code == "NF-CC-006":
                    raise _exc
                raise
            raise _exc
        compat = _cc.gate_for(root, repo, wb_id, doc, report_id=report_id, action="物化")
        sel = doc["selection"]
        package = _proposed_package_name(doc, sel, package_name)
        _check_materialize_target(rp, doc, package)
        from core import pack_combo as pc
        preview_out = pc.materialize(str(rp), packs=sel["packs"], combo_id=package,
                                     category=category or "", write=False,
                                     extra_modules=sel["modules"], extra_assets=sel["assets"])
        if not preview_out.get("ok"):
            raise _fail("不能物化：%s" % preview_out.get("reason"), "NF-CWB-007",
                                 fix="按 result.gaps 修复；组合包需要至少一个可借阅模块", path="$.result")
        if str((preview_out.get("certificate") or {}).get("digest") or "") != str((doc["result"].get("certificate") or {}).get("digest") or ""):
            raise _fail("物化引擎重算的证书与工作台保存的证书不一致（源已变，结果陈旧）；请核对输入后重试", "NF-CWB-005",
                                 fix="重新 solve/save 后再物化", path="$.result")
        target_dir = _pkg_dir(rp, package)
        existed = target_dir.exists()
        tree_snap = _snapshot_tree(target_dir)
        reg_snaps = {str(p): _snapshot_file(p) for p in _registration_paths(rp)}
        try:
            out = pc.materialize(str(rp), packs=sel["packs"], combo_id=package,
                                 category=category or "", write=True,
                                 extra_modules=sel["modules"], extra_assets=sel["assets"])
            if not out.get("ok"):
                raise _fail("物化失败：%s" % out.get("reason"), "NF-CWB-008",
                                     fix="检查源包/registry/权限；未留下产物")
            packages_for_reg = list(sel["packs"])
            if not packages_for_reg:
                owners = sorted({str(m.get("pack") or "") for m in doc["result"].get("module_sources", {}).values()})
                packages_for_reg = [x for x in owners if x]
            reg = pc.combo_register(rp, opts=pc.ComboSpec(
                name=str(out["package"]), category=str(out["category"]), pipeline=str(out["pipeline"]),
                packages=packages_for_reg, refs=int(out.get("references") or 0), cert=out["certificate"]))
            files_list = list(out.get("paths") or [])
            pkg_digest = canonical_digest([{"path": rel,
                                            "sha256": hashlib.sha256((rp / rel).read_bytes()).hexdigest()}
                                           for rel in files_list])
            mat = {"package": str(out["package"]), "path": "community/" + str(out["package"]),
                   "pipeline": str(out.get("pipeline") or ""), "category": str(out.get("category") or ""),
                   "digest": pkg_digest,
                   "combo_digest": doc["result"]["combo_digest"],
                   "selection_digest": doc["selection_digest"],
                   "certificate_digest": doc["result"]["combo_digest"],
                   "files": int(out.get("files") or 0), "written": int(out.get("written") or 0),
                   "registered": {"section02": bool(reg.get("section02")),
                                  "domain_list": bool(reg.get("domain_list")),
                                  "protocols": str(reg.get("protocols") or "")},
                   "compat": compat,
                   "at": ts}
            new_rev = int(doc["revision"]) + 1
            new_doc = copy.deepcopy(doc)
            new_doc["revision"] = new_rev
            new_doc["parent_revision"] = int(doc["revision"])
            new_doc["prev_digest"] = canonical_digest(doc)
            new_doc["materialized"] = mat
            new_doc["state"] = "ordered" if doc.get("order_ref") else "materialized"
            new_doc["updated_at"] = ts
            new_doc["history"] = list(doc.get("history") or []) + [
                _new_history("materialized", new_rev, ts, actor, doc["selection_digest"],
                             doc["result"]["combo_digest"], "package=" + mat["package"])]
            _assert_schema("nf-combo-workbench", new_doc, "物化后的工作台")
            _commit_revision(rt, doc, new_doc)
        except WorkbenchError:
            _restore_tree(target_dir, tree_snap, existed)
            for p, snap in reg_snaps.items():
                _restore_file(Path(p), snap)
            raise
        except Exception as exc:  # noqa: BLE001
            _restore_tree(target_dir, tree_snap, existed)
            for p, snap in reg_snaps.items():
                _restore_file(Path(p), snap)
            raise _fail("物化/登记失败并已回滚，无半成品：%s: %s" % (type(exc).__name__, exc), "NF-CWB-008",
                                 fix="检查源包/registry/磁盘权限后重试；失败不应留下 community/<package>",
                                 result={"rolled_back": True}) from exc
    saved_preview = _preview_result(doc, out, package, sel, int(new_doc["revision"]))
    saved_preview["dry_run"] = False
    saved_preview["written"] = int(out.get("written") or 0)
    saved_preview["changed"] = int(out.get("changed") or 0)
    saved_preview["package_digest"] = mat["digest"]
    saved_preview["registered"] = mat["registered"]
    saved_preview["workbench"] = new_doc
    saved_preview["materialized"] = mat
    saved_preview["compat"] = compat
    return saved_preview


# ------------------------------------------------------------------ create order
def _create_order_via_cli(root: Path, order_id: Optional[str], title: str, patch: Dict[str, Any],
                          at: str, actor: str) -> Dict[str, Any]:
    """走 nf_app order_cmd.cmd_new（与 nf_app order new 同锁/同 schema/同 order-check）。"""
    cli_dir = str(default_repo_root() / "app" / "cli")
    import sys
    if cli_dir not in sys.path:
        sys.path.insert(0, cli_dir)
    import argparse
    try:
        from nf_app.commands import order_cmd
        from nf_app.errors import AppError
    except ImportError as exc:
        raise _fail("缺少 nf_app（app/cli 控制面），无法走订单命令；请确认 app/cli/nf_app 在场并可通过 PYTHONPATH 导入后重试",
                     "NF-CWB-009") from exc
    with tempfile.TemporaryDirectory() as td:
        pf = Path(td) / "patch.json"
        pf.write_text(json.dumps(patch, ensure_ascii=False, sort_keys=True), encoding="utf-8")
        ns = argparse.Namespace(root=str(root), order_id=order_id, title=title, from_file=str(pf),
                                at=at, actor=actor)
        try:
            outcome = order_cmd.cmd_new(ns)
            return outcome.result
        except AppError as exc:
            raise _fail("建单失败：%s %s" % (exc.code, exc.message), "NF-CWB-009",
                                 fix=exc.fix or "检查 order store / 核心二进制 / patch 字段",
                                 path=exc.path or "", result=exc.result) from exc


def _order_ref_of(order: Dict[str, Any], wb: Dict[str, Any], combo_digest: str,
                  at: str, compat: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    oid = str(order.get("id") or "")
    rev = int(order.get("revision") or 1)
    out = {"order_id": oid, "revision": rev,
           "workbench_revision": int(wb.get("revision") or 0),
           "selection_digest": wb["selection_digest"],
           "combo_digest": combo_digest,
           "certificate_digest": combo_digest,
           "address": "nf://order/%s@%d" % (oid, rev),
           "at": at}
    if compat is not None:
        out["compat"] = compat
    return out


def create_order(root: Optional[Any], repo: Optional[Any], wb_id: str, *,
                 expected_revision: Optional[int] = None, order_id: Optional[str] = None,
                 title: Optional[str] = None, patch: Optional[Dict[str, Any]] = None,
                 at: Optional[str] = None, actor: str = "user", confirm: bool = False,
                 report_id: Optional[str] = None) -> Dict[str, Any]:
    """从合法且当前、且过 V6-15 fresh 报告硬/软门的 solved 工作台建 order draft（不 release/run）。"""
    if confirm is not True:
        raise _fail("建生产单是写操作，需要显式确认（--confirm / _meta.consent=true）", "NF-CWB-006",
                             fix="加 --confirm（CLI）或 params._meta.consent=true + capability grant（MCP）", exit_code=2)
    rt = _root_path(root)
    rp = _repo_path(repo)
    _check_id(wb_id)
    ts = _now(at)
    if patch is not None and not isinstance(patch, dict):
        raise _fail("--from patch 必须是 JSON object", "NF-CWB-011", fix="传 {\"inputs\": [...], ...}", path="$.patch")
    user_patch: Dict[str, Any] = copy.deepcopy(patch) if patch else {}
    allowed = {"title", "intent", "inputs", "recipe", "parameters", "parameter_schema_digest",
               "targets", "gates", "tags"}
    bad = sorted(set(user_patch) - allowed)
    if bad:
        raise _fail("patch 含不允许/保留字段：%s" % ", ".join(bad), "NF-CWB-011",
                             fix="只用 title/intent/inputs/recipe/parameters/parameter_schema_digest/targets/gates/tags；combo_workbench 由工作台写入",
                             path="$.patch")
    with _locked(rt, wb_id):
        doc = _load_wb_doc(rt, wb_id, None)
        if expected_revision is not None and int(expected_revision) != int(doc.get("revision") or 0):
            raise _fail("expected_revision=%s 与当前 revision=%s 不一致" % (expected_revision, doc.get("revision")),
                                 "NF-CWB-002",
                                 fix="重新 show 后按当前 revision 重试", path="$.expected_revision")
        from core import combo_compat as _cc
        try:
            _require_fresh(rp, doc, "建生产单")
        except WorkbenchError as _exc:
            if _exc.code != "NF-CWB-004":
                raise
            try:
                _cc.gate_for(root, repo, wb_id, doc, report_id=report_id, action="建生产单")
            except WorkbenchError as _cexc:
                if _cexc.code == "NF-CC-006":
                    raise _exc
                raise
            raise _exc
        union_n = len((doc.get("result") or {}).get("union", {}).get("modules") or [])
        if union_n == 0:
            raise _fail("空组合（并集 0 模块）不能建生产单；请核对输入后重试", "NF-CWB-004",
                                 fix="至少选一个域包或模块，使并集非空", path="$.result.union")
        # V6-15：建单前必须有 fresh 相容性报告；hard/未 ack soft/无报告/过期一律拒（不建单）。
        from core import combo_compat as _cc
        compat = _cc.gate_for(root, repo, wb_id, doc, report_id=report_id, action="建生产单")
        combo = doc["result"]["combo_digest"]
        meta = {"workbench_id": wb_id, "workbench_revision": int(doc["revision"]),
                "selection_digest": doc["selection_digest"],
                "combo_digest": combo, "certificate_digest": combo,
                "source_packs": list(doc["selection"]["packs"]),
                "extra_modules": list(doc["selection"]["modules"]),
                "extra_assets": list(doc["selection"]["assets"]),
                "compat": compat}
        final_title = title or str(user_patch.get("title") or "") or str(doc.get("name") or wb_id)
        final_patch: Dict[str, Any] = dict(user_patch)
        final_patch["title"] = final_title
        if "intent" not in final_patch:
            final_patch["intent"] = ("由组合工作台 %s（%s@r%d）建单；selection_digest=%s；combo_digest=%s"
                                     % (doc.get("name"), wb_id, int(doc["revision"]), doc["selection_digest"], combo))
        tags = list(final_patch.get("tags") or [])
        for t in ("combo-workbench:" + wb_id, "combo:" + combo[:16]):
            if t not in tags:
                tags.append(t)
        final_patch["tags"] = tags
        final_patch["combo_workbench"] = meta
        created_order_path: Optional[Path] = None
        try:
            res = _create_order_via_cli(rt, order_id, final_title, final_patch, ts, actor)
            order = res.get("order") if isinstance(res, dict) else None
            if not isinstance(order, dict):
                raise _fail("order-new 未返回 order 对象；请核对输入后重试", "NF-CWB-009", fix="检查核心版本/order-new")
            created_order_path = rt / "orders" / (str(order.get("id") or "") + ".json")
            if order.get("state") != "draft":
                raise _fail("新建生产单不是 draft（实际 %r）；工作台不自动 release/run" % order.get("state"), "NF-CWB-009",
                                     fix="检查 order-new 实现")
            ref = _order_ref_of(order, doc, combo, ts, compat=compat)
            new_rev = int(doc["revision"]) + 1
            new_doc = copy.deepcopy(doc)
            new_doc["revision"] = new_rev
            new_doc["parent_revision"] = int(doc["revision"])
            new_doc["prev_digest"] = canonical_digest(doc)
            new_doc["order_ref"] = ref
            new_doc["state"] = "ordered"
            new_doc["updated_at"] = ts
            new_doc["history"] = list(doc.get("history") or []) + [
                _new_history("ordered", new_rev, ts, actor, doc["selection_digest"], combo,
                             "order=" + ref["order_id"])]
            _assert_schema("nf-combo-workbench", new_doc, "建单后的工作台")
            _commit_revision(rt, doc, new_doc)
        except Exception:
            if created_order_path is not None and created_order_path.is_file():
                try:
                    created_order_path.unlink()
                except OSError:
                    pass
            raise
    out = {"schema": ORDER_SCHEMA, "order": order, "view": res.get("view"),
           "canonical_digest": res.get("canonical_digest"),
           "frozen_digest": res.get("frozen_digest"), "path": res.get("path"),
           "workbench": new_doc, "order_ref": ref, "combo_workbench": meta,
           "links": {"order": ref["address"],
                     "recipe": (order.get("recipe") or {}).get("id") if isinstance(order.get("recipe"), dict) else None,
                     "recipe_card_hint": ("nf-app recipe card " + str((order.get("recipe") or {}).get("id"))) if isinstance(order.get("recipe"), dict) and order["recipe"].get("id") else None},
           "released": False, "ran": False}
    return out


__all__ = ["WorkbenchError", "SCHEMA", "default_repo_root", "default_data_root", "normalize_selection",
           "selection_digest", "canonical_selection", "project", "catalog", "solve", "new_workbench",
           "save_workbench", "load_workbench", "show_workbench", "list_workbenches",
           "preview_materialize", "materialize_workbench", "create_order", "workbench_dir",
           "PY_OPS", "run_op"]


# ------------------------------------------------------------------ Python-op surface (MCP/registry)
PY_OPS: Dict[str, str] = {
    "combo-workbench-catalog": "none",
    "combo-workbench-list": "none",
    "combo-workbench-show": "none",
    "combo-workbench-solve": "none",
    "combo-workbench-materialize-preview": "none",
    "combo-workbench-save": "fs_write",
    "combo-workbench-materialize": "fs_write",
    "combo-workbench-create-order": "fs_write",
    # V6-15 组合相容性报告（实现见 core.combo_compat；同一 registry/MCP/consent 面）
    "combo-workbench-compat": "none",
    "combo-workbench-compat-list": "none",
    "combo-workbench-compat-show": "none",
    "combo-workbench-compat-save": "fs_write",
    "combo-workbench-compat-ack": "fs_write",
}


def _req_selection(req: Dict[str, Any], keys=("packs", "modules", "assets")) -> Dict[str, Any]:
    def _one(key: str):
        raw = req.get(key)
        if raw is None:
            return []
        if isinstance(raw, str):
            return [x.strip() for x in raw.split(",") if x.strip()]
        return raw
    return {"packs": _one("packs"), "modules": _one("modules"), "assets": _one("assets")}


def run_op(name: str, req: Any = None) -> Dict[str, Any]:
    """registry 发布的 Python op（combo-workbench-*）：MCP / nf_op / 直接调用同一入口。"""
    if name not in PY_OPS:
        raise _fail("未知组合工作台 op：%r" % (name,), "NF-CWB-011", fix="只在 %s 内选" % ", ".join(sorted(PY_OPS)))
    if name.startswith("combo-workbench-compat"):
        from core import combo_compat as _cc
        return _cc.run_op(name, req)
    if req is None:
        req = {}
    if not isinstance(req, dict):
        raise _fail("op 请求体必须是 JSON object", "NF-CWB-011", fix="传 {root?, repo?, ...}")
    root = req.get("root") or None
    repo = req.get("repo") or None
    if name == "combo-workbench-catalog":
        return catalog(repo, query=req.get("query"))
    if name == "combo-workbench-list":
        return list_workbenches(root)
    if name == "combo-workbench-show":
        return show_workbench(root, repo, str(req.get("workbench_id") or ""), revision=req.get("revision"))
    if name == "combo-workbench-solve":
        wid = req.get("workbench_id") or req.get("id")
        if wid:
            return solve(repo, root=root, wb_id=str(wid), revision=req.get("revision"), at=req.get("at"))
        if not any(k in req for k in ("packs", "modules", "assets")):
            raise _fail("solve 需要 workbench_id 或 packs/modules/assets", "NF-CWB-011", fix="给 workbench_id，或直接给选择数组")
        return solve(repo, root=root, selection=_req_selection(req), at=req.get("at"))
    if name == "combo-workbench-materialize-preview":
        return preview_materialize(root, repo, str(req.get("workbench_id") or ""),
                                   expected_revision=req.get("expected_revision"),
                                   package_name=req.get("package_name"), category=req.get("category"))
    if name == "combo-workbench-save":
        wid = req.get("workbench_id") or req.get("id")
        if wid:
            sel = None
            if any(k in req for k in ("packs", "modules", "assets")):
                cur = load_workbench(root, repo, str(wid))["selection"]
                rs = _req_selection(req)
                sel = {"packs": rs["packs"] if "packs" in req else list(cur["packs"]),
                       "modules": rs["modules"] if "modules" in req else list(cur["modules"]),
                       "assets": rs["assets"] if "assets" in req else list(cur["assets"])}
            return save_workbench(root, repo, str(wid), req.get("expected_revision"),
                                  name=req.get("name"), selection=sel,
                                  add=req.get("add"), remove=req.get("remove"),
                                  at=req.get("at"), actor=str(req.get("actor") or "user"),
                                  confirm=req.get("confirm") is True,
                                  action=str(req.get("action") or "edited"))
        return new_workbench(root, repo, str(req.get("name") or ""), _req_selection(req),
                             at=req.get("at"), actor=str(req.get("actor") or "user"),
                             confirm=req.get("confirm") is True, nonce=req.get("nonce"))
    if name == "combo-workbench-materialize":
        return materialize_workbench(root, repo, str(req.get("workbench_id") or ""),
                                     expected_revision=req.get("expected_revision"),
                                     package_name=req.get("package_name"),
                                     category=req.get("category"),
                                     at=req.get("at"), actor=str(req.get("actor") or "user"),
                                     confirm=req.get("confirm") is True,
                                     report_id=req.get("report_id"))
    if name == "combo-workbench-create-order":
        return create_order(root, repo, str(req.get("workbench_id") or ""),
                            expected_revision=req.get("expected_revision"),
                            order_id=req.get("order_id"), title=req.get("title"),
                            patch=req.get("patch"), at=req.get("at"),
                            actor=str(req.get("actor") or "user"),
                            confirm=req.get("confirm") is True,
                            report_id=req.get("report_id"))
    raise _fail("未知组合工作台 op：%r" % (name,), "NF-CWB-011")
