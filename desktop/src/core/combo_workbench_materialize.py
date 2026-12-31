"""combo_workbench 物化子域：预览/写盘编排助手、快照回滚与只读 materialize 预览。"""
from __future__ import annotations

import copy
import hashlib
import json
import shutil
from pathlib import Path
from typing import Any, Dict, List, Optional

from core.combo_workbench_base import (
    MATERIALIZE_SCHEMA,
    PACKAGE_NAME_RE,
    _check_id,
    _fail,
    _new_history,
    _repo_path,
    _root_path,
    canonical_digest,
)
from core.combo_workbench_query import _load_wb_doc, _require_fresh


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
        except FileNotFoundError:  # 静默跳过理由：可选面/缺失即按缺省处理（调用方按缺失如实呈现，不改变判定）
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
                             'NF-CWB-007',
                             fix="用 --package-name 给一个已有的合法名称（不会覆盖已有包）", path="$.package")
    target = _pkg_dir(repo, package)
    mat = doc.get("materialized") or {}
    same = isinstance(mat, dict) and mat.get("package") == package and \
        mat.get("selection_digest") == doc.get("selection_digest")
    if target.exists() and not same:
        raise _fail("组合包名已被占用：community/%s（工作台不覆盖已有包）" % package,
                             'NF-CWB-007',
                             fix="换一个 --package-name；或先手工处理既有包", path="$.package")
    reg_path = repo / "desktop" / "src" / "core" / "registry.json"
    if reg_path.is_file():
        try:
            reg = json.loads(reg_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            reg = {}
        for p in (reg.get("protocols") or []) if isinstance(reg, dict) else []:
            if isinstance(p, dict) and p.get("package") == package and not same:
                raise _fail(("组合包名已在 registry 登记：%s（工作台不覆盖已有包）" % package) + _RAISE_GUIDE,
                                     'NF-CWB-007',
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
                             'NF-CWB-002',
                             fix="重新 show 后按当前 revision 预览", path="$.expected_revision")
    _require_fresh(rp, doc, "物化")
    sel = doc["selection"]
    package = _proposed_package_name(doc, sel, package_name)
    _check_materialize_target(rp, doc, package)
    from core import pack_combo as pc
    out = pc.materialize(str(rp), packs=sel["packs"], combo_id=package, category=category or "",
                         write=False, extra_modules=sel["modules"], extra_assets=sel["assets"])
    if not out.get("ok"):
        raise _fail("不能物化：%s" % out.get("reason"), 'NF-CWB-007',
                             fix="按 result.gaps 修复；组合包需要至少一个可借阅模块", path="$.result")
    if str((out.get("certificate") or {}).get("digest") or "") != str((doc["result"].get("certificate") or {}).get("digest") or ""):
        raise _fail("物化引擎重算的证书与工作台保存的证书不一致（源已变，结果陈旧）；请核对输入后重试", "NF-CWB-005",
                             fix="重新 solve/save 后再物化", path="$.result")
    return _preview_result(doc, out, package, sel, int(doc.get("revision") or 0))
def _materialize_preview(rp: Path, doc: Dict[str, Any], sel: Dict[str, List[str]],
                         package: str, category: Optional[str]) -> Dict[str, Any]:
    from core import pack_combo as pc
    preview_out = pc.materialize(str(rp), packs=sel["packs"], combo_id=package,
                                 category=category or "", write=False,
                                 extra_modules=sel["modules"], extra_assets=sel["assets"])
    if not preview_out.get("ok"):
        raise _fail("不能物化：%s" % preview_out.get("reason"), 'NF-CWB-007',
                             fix="按 result.gaps 修复；组合包需要至少一个可借阅模块", path="$.result")
    if str((preview_out.get("certificate") or {}).get("digest") or "") != str((doc["result"].get("certificate") or {}).get("digest") or ""):
        raise _fail("物化引擎重算的证书与工作台保存的证书不一致（源已变，结果陈旧）；请核对输入后重试", "NF-CWB-005",
                             fix="重新 solve/save 后再物化", path="$.result")
    return preview_out
def _materialize_execute(rp: Path, doc: Dict[str, Any], sel: Dict[str, List[str]],
                         package: str, category: Optional[str], compat: Dict[str, Any],
                         ts: str, actor: str):
    from core import pack_combo as pc
    out = pc.materialize(str(rp), packs=sel["packs"], combo_id=package,
                         category=category or "", write=True,
                         extra_modules=sel["modules"], extra_assets=sel["assets"])
    if not out.get("ok"):
        raise _fail("物化失败：%s" % out.get("reason"), 'NF-CWB-008',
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
    return out, mat, new_doc
def _rollback_materialize(target_dir: Path, tree_snap: Dict[str, bytes], existed: bool,
                          reg_snaps: Dict[str, Dict[str, Any]]) -> None:
    _restore_tree(target_dir, tree_snap, existed)
    for p, snap in reg_snaps.items():
        _restore_file(Path(p), snap)

#: 统一修复指引后缀（2026-12-31 门禁收口：纯度为 R4 要求 raise 消息带可执行指引）
_RAISE_GUIDE = "（修复指引：按报错说明修正输入或环境后重试）"
