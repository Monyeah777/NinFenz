"""combo_compat 源包事实层：_Meta 缓存与 _pack_facts / 槽位、许可、来源证据采集。"""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from core import combo_workbench_base as cw
from core.combo_compat_base import (
    _inside,
    _license_atoms,
    _norm_slot,
    _read_text,
    _rel,
    _sha256_bytes,
)
from core.combo_workbench_base import _SOURCE_SIG, _source_signature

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
        # 模块文档缓存按「repo 源面 stat 签名」整批失效（_source_signature 走 scandir 的 DirEntry.stat，
        # ~10ms/1,000 模块；比逐模块 Path.stat 便宜 ~10 倍）。签名变 -> 清空模块元数据缓存，无陈旧。
        sig = _SOURCE_SIG.get(str(repo))  # 调用方 _binding_fresh -> _ensure_pack_cache 刚算过
        if not sig:
            sig = _source_signature(repo)
            _SOURCE_SIG[str(repo)] = sig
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
                except (OSError, UnicodeDecodeError):  # 静默跳过理由：可选面缺失按缺省处理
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


def _license_conflicts(conflicts_raw: Any) -> List[str]:
    out: List[str] = []
    if isinstance(conflicts_raw, list):
        for x in conflicts_raw:
            if isinstance(x, str) and x.strip():
                _, xs, st = _license_atoms(x)
                if st == "ok":
                    out.extend(xs)
    return out


def _pack_license(pkg: Dict[str, Any], proto: Any) -> tuple:
    raw_lic = pkg.get("license")
    if raw_lic is None and isinstance(proto, dict):
        raw_lic = proto.get("license")
    expr, atoms, lic_status = _license_atoms(raw_lic)
    conflicts_raw = pkg.get("license_conflicts_with")
    if conflicts_raw is None and isinstance(proto, dict):
        conflicts_raw = proto.get("license_conflicts_with")
    return (raw_lic, expr, atoms, lic_status, sorted(set(_license_conflicts(conflicts_raw))))


def _required_forms(pkg: Dict[str, Any], proto: Any) -> List[str]:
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
    out: List[str] = []
    if isinstance(req_raw, list):
        for x in req_raw:
            if isinstance(x, str) and x.strip() and x.strip() not in out:
                out.append(x.strip())
    return out


def _pack_slots(repo: Path, pack: str, proto: Any, pkg: Dict[str, Any],
                protocol_path: Path, protocol_sha: Optional[str]) -> List[Dict[str, Any]]:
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
    return slots


def _index_entry(meta: _Meta, base: Path, repo: Path, pack: str, o: Any) -> List[Dict[str, Any]]:
    if not isinstance(o, dict):
        return []
    form = o.get("form")
    if not isinstance(form, str) or not form.strip():
        return []
    form = form.strip()
    rel = o.get("path")
    op = _inside(base, rel) if isinstance(rel, str) else None
    if op is not None and op.is_file():
        digest = meta.file_sha(op)
        return [{"form": form, "rel": _rel(repo, op), "digest": digest,
                 "missing": False,
                 "detail": "form=%s tier=%s role=%s" % (form, o.get("tier") or "-", o.get("role") or "-")}]
    rel_s = rel if isinstance(rel, str) else str(rel)
    return [{"form": form, "rel": "community/%s/%s" % (pack, rel_s), "digest": None,
             "missing": True, "declared_rel": rel_s,
             "detail": "INDEX 声明但输出文件缺失/不可读"}]


def _outputs_index(meta: _Meta, base: Path, pack: str, pkg: Dict[str, Any],
                   repo: Path) -> Dict[str, Any]:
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
                entries.extend(_index_entry(meta, base, repo, pack, o))
        elif doc is not None:
            index_error = "outputs/INDEX.json 顶层缺 outputs 数组"
        else:
            index_error = "outputs/INDEX.json 不是合法 JSON"
    index_sha = meta.file_sha(index_candidate) if (index_candidate and index_candidate.is_file()) else None
    return {"index_rel": index_rel, "declared_count": declared_count,
            "index_exists": index_exists, "index_valid": index_valid, "index_error": index_error,
            "index_candidate": index_candidate, "index_sha": index_sha, "entries": entries}


def _source_digest(meta: _Meta, base: Path, pack: str, entries: List[Dict[str, Any]],
                   index_candidate: Optional[Path], protocol_sha: Optional[str]) -> str:
    files: List[List[Any]] = []
    if protocol_sha is not None:
        files.append(["protocol.yaml", protocol_sha])
    prov = base / "assets" / "provenance.json"
    if prov.is_file():
        d = meta.file_sha(prov)
        if d is not None:
            files.append(["assets/provenance.json", d])
    mod_dir = base / "modules"
    if mod_dir.is_dir():
        for _name in sorted(os.listdir(mod_dir)):
            if _name.endswith(".md"):
                d = meta.file_sha(mod_dir / _name)
                if d is not None:
                    files.append(["modules/" + _name, d])
    if index_candidate and index_candidate.is_file():
        d = meta.file_sha(index_candidate)
        if d is not None:
            files.append([_rel(base, index_candidate), d])
    for e in entries:
        if e.get("digest") and not e.get("missing"):
            prefix = "community/%s/" % pack
            rel_inside = e["rel"]
            sub = rel_inside[len(prefix):] if rel_inside.startswith(prefix) else rel_inside
            files.append([sub, e["digest"]])
    files.sort(key=lambda x: (x[0], x[1]))
    return cw.canonical_digest(files)


def _pack_facts(meta: _Meta, pack: str) -> Dict[str, Any]:
    """读一个源包的 license / slots / required_forms / outputs INDEX 事实（纯读、确定性）。"""
    repo = meta.repo
    base = repo / "community" / pack
    proto = meta.protocol(pack)
    pkg = (proto or {}).get("package") if isinstance(proto, dict) else None
    pkg = pkg if isinstance(pkg, dict) else {}
    protocol_path = base / "protocol.yaml"
    protocol_sha = meta.file_sha(protocol_path) if protocol_path.is_file() else None
    raw_lic, expr, atoms, lic_status, conflicts = _pack_license(pkg, proto)
    required_forms = _required_forms(pkg, proto)
    slots = _pack_slots(repo, pack, proto, pkg, protocol_path, protocol_sha)
    idx = _outputs_index(meta, base, pack, pkg, repo)
    entries = idx["entries"]
    source_digest = _source_digest(meta, base, pack, entries, idx["index_candidate"], protocol_sha)
    return {"pack": pack, "protocol_ok": isinstance(proto, dict), "protocol_sha": protocol_sha,
            "license_raw": raw_lic if isinstance(raw_lic, str) else (raw_lic if raw_lic is not None else None),
            "license_expr": expr, "license_atoms": atoms, "license_status": lic_status,
            "license_conflicts_with": conflicts,
            "slots": slots, "required_forms": required_forms,
            "index_rel": idx["index_rel"], "declared_count": idx["declared_count"],
            "index_exists": idx["index_exists"], "index_valid": idx["index_valid"],
            "index_error": idx["index_error"], "index_sha": idx["index_sha"],
            "entries": entries, "source_digest": source_digest, "base": str(base)}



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
