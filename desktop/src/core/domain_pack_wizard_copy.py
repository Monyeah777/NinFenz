"""domain_pack_wizard 从既有包复制、本地仓库与安装辅助。"""

from __future__ import annotations

import json
import os
import re
import shutil
from pathlib import Path
from typing import Any, Dict, List, Optional

from core.domain_pack_wizard_base import (
    CATALOG_SCHEMA as CATALOG_SCHEMA,
)
from core.domain_pack_wizard_base import (
    SEMVER_RE as SEMVER_RE,
)
from core.domain_pack_wizard_base import (
    TEMPLATE_DATE as TEMPLATE_DATE,
)
from core.domain_pack_wizard_base import (
    _fail as _fail,
)
from core.domain_pack_wizard_base import (
    _repo_path as _repo_path,
)
from core.domain_pack_wizard_base import (
    _root_path as _root_path,
)
from core.domain_pack_wizard_base import (
    _sha256_text as _sha256_text,
)
from core.domain_pack_wizard_base import (
    canonical_digest as canonical_digest,
)
from core.domain_pack_wizard_base import (
    catalog_path as catalog_path,
)
from core.domain_pack_wizard_base import (
    draft_path as draft_path,
)
from core.domain_pack_wizard_base import (
    installed_root as installed_root,
)
from core.domain_pack_wizard_base import (
    local_repo_dir as local_repo_dir,
)
from core.domain_pack_wizard_build import (
    _slug as _slug,
)
from core.domain_pack_wizard_build import (
    _suggest_free_category as _suggest_free_category,
)
from core.domain_pack_wizard_build import (
    _suggest_pack_id as _suggest_pack_id,
)
from core.domain_pack_wizard_build import (
    available_pipeline_ids as available_pipeline_ids,
)
from core.domain_pack_wizard_build import (
    normalize_params as normalize_params,
)
from core.domain_pack_wizard_build import (
    scan_namespace as scan_namespace,
)
from core.domain_pack_wizard_render import (
    _file_digest_rows as _file_digest_rows,
)
from core.domain_pack_wizard_render import (
    _load_draft as _load_draft,
)
from core.domain_pack_wizard_render import (
    _render_asset_doc as _render_asset_doc,
)
from core.domain_pack_wizard_render import (
    _render_protocol as _render_protocol,
)
from core.domain_pack_wizard_render import (
    _render_sample_doc as _render_sample_doc,
)
from core.domain_pack_wizard_render import (
    _save_draft as _save_draft,
)
from core.domain_pack_wizard_render import (
    compose_record as compose_record,
)
from core.domain_pack_wizard_render import (
    draft_id_of as draft_id_of,
)
from core.domain_pack_wizard_templates import (
    builtin_template as builtin_template,
)
from core.domain_pack_wizard_templates import (
    template_ref as template_ref,
)
from core.domain_pack_wizard_validate import (
    _force_conformance_l1 as _force_conformance_l1,
)
from core.domain_pack_wizard_validate import (
    _rewrite_text as _rewrite_text,
)
from core.domain_pack_wizard_validate import (
    _structural_issues as _structural_issues,
)
from core.domain_pack_wizard_validate import (
    _tree_digest_of as _tree_digest_of,
)
from core.domain_pack_wizard_validate import (
    _unique_asset_key as _unique_asset_key,
)


def _copy_source(rt: Path, rp: Path, source_pack: str):
    import yaml

    src_names = str(source_pack or "").strip()
    if not src_names:
        raise _fail(
            "copy 需要 source_pack（community/<包名> 或本地已安装包名）",
            "NF-DPW-011",
            fix="用 nf domain-pack check --json 或 nf combine workbench catalog 查源包名",
            exit_code=2,
        )
    cand = [rp / "community" / src_names, installed_root(rt) / src_names]
    src_dir = next((d for d in cand if (d / "protocol.yaml").is_file()), None)
    if src_dir is None:
        raise _fail(
            "源包不存在或没有 protocol.yaml：%s" % src_names,
            "NF-DPW-011",
            fix="检查源包名与 --repo；不得对缺 protocol.yaml 的目录复制",
            exit_code=1,
        )
    before = _tree_digest_of(src_dir)
    try:
        src_doc = yaml.safe_load((src_dir / "protocol.yaml").read_text(encoding="utf-8")) or {}
    except Exception as exc:  # noqa: BLE001
        raise _fail(
            "源包 protocol.yaml 不可解析：%s（%s）" % (src_names, exc),
            "NF-DPW-011",
            fix="修复源包或换一个源包；不近似复制损坏包",
        ) from exc
    return src_names, src_dir, before, src_doc.get("package") or {}


def _copy_new_names(
    pack_id: Optional[str], category: Optional[str], title: Optional[str], slug_src: str
):
    new_pack = (
        str(pack_id).strip()
        if pack_id is not None and str(pack_id).strip()
        else ("新域域包-" + slug_src)
    )
    new_cat = (
        str(category).strip()
        if category is not None and str(category).strip()
        else ("新域-" + slug_src)
    )
    new_title = str(title).strip() if title is not None and str(title).strip() else new_pack
    return new_pack, new_cat, new_title


def _copy_source_modules(src_dir: Path, src_names: str, pkg: Dict[str, Any]):
    from core import conformance_scan as csc

    mod_files = sorted((src_dir / "modules").glob("*.md")) if (src_dir / "modules").is_dir() else []
    if not mod_files:
        raise _fail(
            "源包 %s 没有 modules/*.md（组合包/空包不能按域包模板复制）" % src_names,
            "NF-DPW-011",
            fix="选择带模块的域包作为复制源",
            exit_code=1,
        )
    range_ids = [str(x) for x in (pkg.get("module_id_range") or [])]
    if len(range_ids) != len(mod_files):
        raise _fail(
            "源包 %s 的 module_id_range(%d) 与 modules 文件数(%d) 不一致，无法完整改写"
            % (src_names, len(range_ids), len(mod_files)),
            "NF-DPW-011",
            fix="修复源包登记一致后再复制；不近似复制",
            exit_code=1,
        )
    src_mods: List[Dict[str, Any]] = []
    for i, mf in enumerate(mod_files):
        text = mf.read_text(encoding="utf-8")
        parsed = csc._fence_yaml(text, "machine_contract") or {}
        mc = parsed.get("machine_contract") if isinstance(parsed, dict) else None
        old_mid = (
            str((mc or {}).get("id") or range_ids[i]) if isinstance(mc, dict) else range_ids[i]
        )
        if old_mid not in range_ids:
            raise _fail(
                "源包模块文档 %s 的 id=%s 不在 protocol.module_id_range 内，无法完整改写"
                % (mf.name, old_mid),
                "NF-DPW-011",
                fix="修复源包登记一致后再复制",
                exit_code=1,
            )
        src_mods.append(
            {
                "old_id": old_mid,
                "file": mf.name,
                "text": text,
                "layer": str((mc or {}).get("layer") or "P40") if isinstance(mc, dict) else "P40",
                "name": str((mc or {}).get("name") or mf.stem.split("_", 1)[-1])
                if isinstance(mc, dict)
                else mf.stem,
                "publish": [str(x) for x in (((mc or {}).get("events") or {}).get("publish") or [])]
                if isinstance(mc, dict)
                else [],
            }
        )
    if len({m["old_id"] for m in src_mods}) != len(src_mods):
        raise _fail(
            "源包模块 id 重复，无法一一改写；请核对输入后重试",
            "NF-DPW-011",
            fix="修复源包后再复制",
            exit_code=1,
        )
    src_mods.sort(key=lambda m: range_ids.index(m["old_id"]))
    return src_mods, [m["old_id"] for m in src_mods]


def _copy_source_pipelines(src_dir: Path, src_names: str):
    pipe_files = (
        sorted((src_dir / "pipelines").glob("*.md")) if (src_dir / "pipelines").is_dir() else []
    )
    if not pipe_files:
        raise _fail(
            "源包 %s 没有 pipelines/*.md，无法完整复制" % src_names,
            "NF-DPW-011",
            fix="选择带管线的域包作为复制源",
            exit_code=1,
        )
    src_pipes: List[Dict[str, Any]] = []
    for pf in pipe_files:
        t = pf.read_text(encoding="utf-8")
        m = re.search(r"(?m)^\s*id:\s*(P[0-9]{2,3})\s*$", t)
        if not m:
            raise _fail(
                "源包管线文件 %s 缺 id，无法完整改写" % pf.name,
                "NF-DPW-011",
                fix="修复源包管线声明后再复制",
                exit_code=1,
            )
        src_pipes.append({"old_id": m.group(1), "file": pf.name, "text": t})
    if len({p["old_id"] for p in src_pipes}) != len(src_pipes):
        raise _fail(
            "源包管线 id 重复，无法一一改写；请核对输入后重试",
            "NF-DPW-011",
            fix="修复源包后再复制",
            exit_code=1,
        )
    return src_pipes, [p["old_id"] for p in src_pipes]


def _copy_source_assets(src_dir: Path, src_names: str, slug_src: str, first_old_module_id: str):
    asset_dir = src_dir / "assets"
    src_asset_files: List[str] = []
    if asset_dir.is_dir():
        src_asset_files = sorted(
            p.relative_to(asset_dir).as_posix()
            for p in asset_dir.rglob("*")
            if p.is_file() and p.name != "provenance.json"
        )
    src_prov: Dict[str, Any] = {}
    prov_path = asset_dir / "provenance.json"
    if prov_path.is_file():
        try:
            src_prov = json.loads(prov_path.read_text(encoding="utf-8")) or {}
        except ValueError as exc:
            raise _fail(
                "源包 assets/provenance.json 不可解析：%s" % exc,
                "NF-DPW-011",
                fix="修复源包 provenance 后再复制",
                exit_code=1,
            ) from exc
    src_assets: List[Dict[str, Any]] = []
    for entry in src_prov.get("assets") or []:
        if not isinstance(entry, dict):
            continue
        f = str(entry.get("file") or "")
        if not f or f not in src_asset_files:
            raise _fail(
                "源包 provenance 指向缺失资产文件：%r，无法完整复制" % f,
                "NF-DPW-011",
                fix="修复源包资产台账后再复制（不近似复制）",
                exit_code=1,
            )
        src_assets.append(dict(entry))
    listed = {str(a.get("file")) for a in src_assets}
    for rel in src_asset_files:
        if rel in listed:
            continue
        stem = rel.rsplit("/", 1)[-1].rsplit(".", 1)[0]
        src_assets.append(
            {
                "file": rel,
                "key": _unique_asset_key("DP%s_%s" % (slug_src, stem), set()),
                "version": "1.0",
                "status": "active",
                "module": first_old_module_id,
                "added": TEMPLATE_DATE,
                "source": "从 %s 复制的未登记资产（向导补 provenance）" % src_names,
            }
        )
    if not src_assets:
        src_assets.append(
            {
                "file": None,
                "key": "DOMAIN_ASSET",
                "version": "1.0",
                "status": "active",
                "module": first_old_module_id,
                "added": TEMPLATE_DATE,
                "source": "源包无资产：向导模板补齐占位资产",
            }
        )
    return asset_dir, src_assets, [str(a.get("key")) for a in src_assets]


def _copy_check_namespaces(
    ns: Dict[str, Any], new_pack: str, new_cat: str, old_cats: List[str], src_names: str
) -> None:
    conflicts: List[Dict[str, str]] = []
    if new_pack in ns["pack_ids"]:
        conflicts.append(
            {
                "namespace": "pack",
                "value": new_pack,
                "owner": ns["pack_ids"][new_pack],
                "fix": "换一个未占用的 --pack-id（新包目录名/唯一标识）",
            }
        )
    if new_cat in ns["categories"] or new_cat in ns["pack_ids"]:
        conflicts.append(
            {
                "namespace": "category",
                "value": new_cat,
                "owner": ns["categories"].get(new_cat) or ns["pack_ids"].get(new_cat, "namespace"),
                "fix": "换一个未占用的 --category（独占类别不可共用）",
            }
        )
    if new_cat in old_cats or any(new_cat == c for c in old_cats):
        conflicts.append(
            {
                "namespace": "category",
                "value": new_cat,
                "owner": "source:" + src_names,
                "fix": "新 category 不能等于旧 category；复制必须换新前缀",
            }
        )
    if conflicts:
        sug = {
            "pack_ids": [c for c in (_suggest_pack_id(new_pack, ns),) if c],
            "categories": [_suggest_free_category(new_cat, ns)],
            "pipeline_ids": available_pipeline_ids(ns, 3),
        }
        raise _fail(
            (
                "复制目标命名空间冲突：%s"
                % "；".join("%s:%s" % (c["namespace"], c["value"]) for c in conflicts[:4])
            )
            + _RAISE_GUIDE,
            "NF-DPW-004",
            fix=conflicts[0]["fix"],
            path="$.allocation",
            exit_code=3,
            details={"conflicts": conflicts, "suggestions": sug},
        )


def _copy_allocate_ids(
    ns: Dict[str, Any],
    src_mods: List[Dict[str, Any]],
    old_pipeline_ids: List[str],
    old_asset_keys: List[str],
    new_cat: str,
    slug_new: str,
):
    new_pipe_ids = available_pipeline_ids(ns, len(old_pipeline_ids))
    if len(new_pipe_ids) < len(old_pipeline_ids):
        raise _fail(
            "可用管线号不足（需要 %d 个）" % len(old_pipeline_ids),
            "NF-DPW-004",
            fix="减少源包管线数量或清理占用",
            exit_code=3,
        )
    stem_prefix = "Dp" + slug_new
    new_mod_ids = ["%s:M%02d" % (new_cat, i + 1) for i in range(len(src_mods))]
    for i, mid in enumerate(new_mod_ids):
        if mid in ns["module_ids"]:
            raise _fail(
                ("新模块号已被占用：%s（属 %s）" % (mid, ns["module_ids"][mid])) + _RAISE_GUIDE,
                "NF-DPW-004",
                fix="换 --category 使类内段独占",
                exit_code=3,
            )
    for i in range(len(src_mods)):
        st = stem_prefix + "M%02d" % (i + 1)
        if st in ns["module_stems"] or st in ns["core_stems"]:
            raise _fail(
                ("新模块文件名裸号与已有冲突：%s" % st) + _RAISE_GUIDE,
                "NF-DPW-004",
                fix="换 --pack-id 改变哈希前缀",
                exit_code=3,
            )
    used_keys = set(ns["asset_keys"])
    new_asset_keys: List[str] = []
    for k in old_asset_keys:
        new_asset_keys.append(_unique_asset_key("DP%s_%s" % (slug_new.upper(), k), used_keys))
    return new_pipe_ids, new_mod_ids, new_asset_keys, stem_prefix


def _map_pair(mp: Dict[str, str], old: Any, new: Any) -> None:
    o, n = str(old or ""), str(new or "")
    if not o or not n or o == n:
        return
    if o in mp and mp[o] != n:
        return
    mp[o] = n


def _copy_mapping(
    old_cats: List[str],
    new_cat: str,
    old_name: str,
    new_title: str,
    old_pack_id: str,
    new_pack: str,
    src_dir_name: str,
    src_mods: List[Dict[str, Any]],
    new_mod_ids: List[str],
    src_pipes: List[Dict[str, Any]],
    new_pipe_ids: List[str],
    old_asset_keys: List[str],
    new_asset_keys: List[str],
):
    mp: Dict[str, str] = {}
    for c in old_cats:
        _map_pair(mp, c, new_cat)
    _map_pair(mp, old_name, new_title)
    _map_pair(mp, old_pack_id, new_title if old_name == old_pack_id else new_pack)
    _map_pair(mp, src_dir_name, new_pack)
    for i, om in enumerate(src_mods):
        _map_pair(mp, om["old_id"], new_mod_ids[i])
    for i, op in enumerate(src_pipes):
        _map_pair(mp, op["old_id"], new_pipe_ids[i])
    for i, ok in enumerate(old_asset_keys):
        _map_pair(mp, ok, new_asset_keys[i])
    return sorted(mp.items(), key=lambda kv: (-len(kv[0]), kv[0]))


def _copy_build_params(
    src_names: str,
    pkg: Dict[str, Any],
    old_version: str,
    old_pack_id: str,
    old_category: str,
    src_dir: Path,
    before: str,
    old_module_ids: List[str],
    old_pipeline_ids: List[str],
    old_asset_keys: List[str],
    new_pack: str,
    new_cat: str,
    new_title: str,
    new_mod_ids: List[str],
    new_pipe_ids: List[str],
    new_asset_keys: List[str],
    version: Optional[str],
    license: Optional[str],
    language: Optional[str],
    description: Optional[str],
):
    new_version = str(version).strip() if version is not None and str(version).strip() else "0.1.0"
    new_license = (
        str(license).strip()
        if license is not None and str(license).strip()
        else str(pkg.get("license") or "未声明")
    )
    new_language = (
        str(language).strip() if language is not None and str(language).strip() else "zh-CN"
    )
    new_desc = (
        str(description).strip()
        if description is not None and str(description).strip()
        else "从现有包 %s 复制并重写旧 id 的新域包草案" % src_names
    )
    params = normalize_params(
        {
            "domain": new_cat,
            "category": new_cat,
            "pack_id": new_pack,
            "title": new_title,
            "module_prefix": new_cat + ":M",
            "version": new_version,
            "license": new_license,
            "language": new_language,
            "description": new_desc,
            "module_count": len(new_mod_ids),
            "pipeline_count": len(new_pipe_ids),
            "asset_count": len(new_asset_keys),
            "sample_count": 1,
        }
    )
    cf: Dict[str, Any] = {
        "pack": src_dir.name,
        "id": old_pack_id,
        "version": old_version,
        "tree_digest": before,
        "old_category": old_category,
        "old_module_ids": old_module_ids,
        "old_pipeline_ids": old_pipeline_ids,
        "old_asset_keys": old_asset_keys,
    }
    allocation = {
        "pack_id": new_pack,
        "category": new_cat,
        "module_ids": new_mod_ids,
        "pipeline_ids": new_pipe_ids,
        "asset_keys": new_asset_keys,
        "sample_ids": ["S01"],
    }
    tpl = builtin_template()
    tref = template_ref(tpl)
    did = draft_id_of(tref, params, allocation, cf)
    return params, cf, allocation, tpl, tref, did


def _copy_module_files(
    src_mods: List[Dict[str, Any]], new_mod_ids: List[str], pairs: List[tuple], stem_prefix: str
):
    from core import conformance_scan as csc

    files: List[Dict[str, str]] = []
    copied_mods_for_ctx: List[Dict[str, Any]] = []
    for i, om in enumerate(src_mods):
        ntext = _force_conformance_l1(_rewrite_text(om["text"], pairs))
        parsed = csc._fence_yaml(ntext, "machine_contract") or {}
        nmc = parsed.get("machine_contract") if isinstance(parsed, dict) else None
        if not isinstance(nmc, dict) or str(nmc.get("id")) != new_mod_ids[i]:
            raise _fail(
                "模块 %s 无法完整重写为新 id %s（machine_contract.id 不匹配）"
                % (om["file"], new_mod_ids[i]),
                "NF-DPW-011",
                fix="源包模块文档格式特殊；请换源包或手写模板草案",
                exit_code=1,
            )
        rest = om["file"].split("_", 1)[1] if "_" in om["file"] else om["file"]
        nrest = _rewrite_text(rest, pairs)
        nfname = "%sM%02d_%s" % (stem_prefix, i + 1, nrest)
        if not nfname.endswith(".md"):
            nfname += ".md"
        files.append({"kind": "module", "path": "modules/" + nfname, "content": ntext})
        copied_mods_for_ctx.append(
            {
                "id": new_mod_ids[i],
                "layer": str(nmc.get("layer") or om["layer"]),
                "name": str(nmc.get("name") or om["name"]),
                "desc": "从现有域包复制（新 id 已重写）；作者须补全本域语义",
                "publish": [str(x) for x in ((nmc.get("events") or {}).get("publish") or [])],
            }
        )
    return files, copied_mods_for_ctx


def _copy_pipeline_files(
    src_pipes: List[Dict[str, Any]], new_pipe_ids: List[str], pairs: List[tuple]
) -> List[Dict[str, str]]:
    files: List[Dict[str, str]] = []
    for i, op in enumerate(src_pipes):
        ptext = _rewrite_text(op["text"], pairs)
        if not re.search(r"(?m)^\s*id:\s*" + re.escape(new_pipe_ids[i]) + r"\s*$", ptext):
            raise _fail(
                "管线 %s 无法完整重写为新 id %s" % (op["file"], new_pipe_ids[i]),
                "NF-DPW-011",
                fix="源包管线声明格式特殊；请换源包",
                exit_code=1,
            )
        oname = op["file"]
        if oname.startswith(op["old_id"]):
            oname = new_pipe_ids[i] + oname[len(op["old_id"]) :]
        oname = _rewrite_text(oname, pairs)
        if not oname.startswith(new_pipe_ids[i]):
            oname = "%s_%s" % (new_pipe_ids[i], oname)
        files.append({"kind": "pipeline", "path": "pipelines/" + oname, "content": ptext})
    return files


def _copy_asset_files(
    asset_dir: Path,
    src_assets: List[Dict[str, Any]],
    new_asset_keys: List[str],
    pairs: List[tuple],
    mp: Dict[str, str],
    new_mod_ids: List[str],
    src_names: str,
):
    files: List[Dict[str, str]] = []
    new_assets: List[Dict[str, Any]] = []
    synthetic_assets: List[str] = []
    for old_entry, nk in zip(src_assets, new_asset_keys):
        omid0 = str(old_entry.get("module") or "")
        if not old_entry.get("file"):
            new_assets.append(
                {
                    "file": nk + ".md",
                    "key": nk,
                    "version": "1.0",
                    "status": "active",
                    "module": mp.get(omid0) or new_mod_ids[0],
                    "added": TEMPLATE_DATE,
                    "source": "源包无资产：向导模板补齐占位资产（作者须补全真实域知识）",
                }
            )
            synthetic_assets.append(nk)
            continue
        of = str(old_entry["file"])
        nf = "/".join(_rewrite_text(part, pairs) for part in of.split("/"))
        srcf = asset_dir / Path(*of.split("/"))
        try:
            atext = srcf.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            raise _fail(
                "资产文件不可读/非 UTF-8：%s（%s）" % (of, exc),
                "NF-DPW-011",
                fix="换一个纯文本资产源包或先修复源包",
                exit_code=1,
            ) from exc
        files.append(
            {"kind": "asset", "path": "assets/" + nf, "content": _rewrite_text(atext, pairs)}
        )
        omid = str(old_entry.get("module") or "")
        nmid = mp.get(omid) or new_mod_ids[0]
        new_assets.append(
            {
                "file": nf,
                "key": nk,
                "version": str(old_entry.get("version") or "1.0"),
                "status": str(old_entry.get("status") or "active"),
                "module": nmid,
                "added": str(old_entry.get("added") or TEMPLATE_DATE),
                "source": _rewrite_text(
                    str(old_entry.get("source") or "从 %s 复制" % src_names), pairs
                ),
            }
        )
    return files, new_assets, synthetic_assets


def _copy_readme_text(
    src_dir: Path,
    pairs: List[tuple],
    new_title: str,
    new_pipe_ids: List[str],
    new_asset_keys: List[str],
    src_names: str,
    old_pack_id: str,
    old_version: str,
    tree_digest: str,
) -> str:
    src_readme = src_dir / "README.md"
    if src_readme.is_file():
        rtext = _rewrite_text(src_readme.read_text(encoding="utf-8"), pairs)
    else:
        rtext = "# %s\n" % new_title
    sync_block = (
        "\n\n## 向导复制信息\n\n- 新包名：%s\n- 管线：%s\n- 资产数：%d\n"
        "- copied_from：%s（id=%s, version=%s, tree_digest=%s）\n"
        "- 旧 id 已重写为新前缀；源包只读未改（复制前后 tree digest 一致）。\n"
        % (
            new_title,
            "、".join(new_pipe_ids),
            len(new_asset_keys),
            src_dir.name,
            old_pack_id,
            old_version,
            tree_digest,
        )
    )
    return rtext.rstrip() + sync_block


def copy_pack(
    root: Optional[Any] = None,
    repo: Optional[Any] = None,
    source_pack: str = "",
    *,
    pack_id: Optional[str] = None,
    title: Optional[str] = None,
    category: Optional[str] = None,
    version: Optional[str] = None,
    license: Optional[str] = None,
    language: Optional[str] = None,
    description: Optional[str] = None,
    at: Optional[str] = None,
) -> Dict[str, Any]:
    """从现有域包复制为新 id 的完整草案：旧 id/前缀/管线/资产键全部重写，残留即失败；源包只读。"""
    rt, rp = _root_path(root), _repo_path(repo)
    src_names, src_dir, before, pkg = _copy_source(rt, rp, source_pack)
    old_pack_id = str(pkg.get("id") or src_dir.name)
    old_name = str(pkg.get("name") or old_pack_id)
    old_version = str(pkg.get("version") or "1.0.0")
    if not SEMVER_RE.fullmatch(old_version):
        old_version = "1.0.0"
    old_cats = [str(c) for c in (pkg.get("categories") or []) if str(c).strip()]
    if not old_cats:
        raise _fail(
            "源包 %s 缺 categories，无法确定旧前缀并完整重写" % src_names,
            "NF-DPW-011",
            fix="选择带独占类别的域包作为复制源",
            exit_code=1,
        )
    old_category = old_cats[0]
    ns = scan_namespace(rp, rt)
    slug_src = _slug(src_dir.name)
    new_pack, new_cat, new_title = _copy_new_names(pack_id, category, title, slug_src)
    src_mods, old_module_ids = _copy_source_modules(src_dir, src_names, pkg)
    src_pipes, old_pipeline_ids = _copy_source_pipelines(src_dir, src_names)
    asset_dir, src_assets, old_asset_keys = _copy_source_assets(
        src_dir, src_names, slug_src, src_mods[0]["old_id"]
    )
    _copy_check_namespaces(ns, new_pack, new_cat, old_cats, src_names)
    slug_new = _slug(new_pack)
    new_pipe_ids, new_mod_ids, new_asset_keys, stem_prefix = _copy_allocate_ids(
        ns, src_mods, old_pipeline_ids, old_asset_keys, new_cat, slug_new
    )
    pairs = _copy_mapping(
        old_cats,
        new_cat,
        old_name,
        new_title,
        old_pack_id,
        new_pack,
        src_dir.name,
        src_mods,
        new_mod_ids,
        src_pipes,
        new_pipe_ids,
        old_asset_keys,
        new_asset_keys,
    )
    mp = dict(pairs)
    params, cf, allocation, tpl, tref, did = _copy_build_params(
        src_names,
        pkg,
        old_version,
        old_pack_id,
        old_category,
        src_dir,
        before,
        old_module_ids,
        old_pipeline_ids,
        old_asset_keys,
        new_pack,
        new_cat,
        new_title,
        new_mod_ids,
        new_pipe_ids,
        new_asset_keys,
        version,
        license,
        language,
        description,
    )
    module_files, copied_mods_for_ctx = _copy_module_files(
        src_mods, new_mod_ids, pairs, stem_prefix
    )
    files: List[Dict[str, str]] = module_files + _copy_pipeline_files(
        src_pipes, new_pipe_ids, pairs
    )
    asset_files, new_assets, synthetic_assets = _copy_asset_files(
        asset_dir, src_assets, new_asset_keys, pairs, mp, new_mod_ids, src_names
    )
    files += asset_files
    prov_doc = {
        "schema_version": "1",
        "tier": "local",
        "generated_by": "nf-domain-pack-wizard",
        "template": tref,
        "copied_from": cf,
        "assets": new_assets,
    }
    files.append(
        {
            "kind": "asset",
            "path": "assets/provenance.json",
            "content": json.dumps(prov_doc, ensure_ascii=False, sort_keys=True, indent=2) + "\n",
        }
    )
    ctx = {
        "params": params,
        "allocation": allocation,
        "template": tref,
        "slug": slug_new,
        "stem": stem_prefix,
        "draft_id": did,
        "params_digest": canonical_digest(params),
        "copied_from": cf,
        "modules": copied_mods_for_ctx,
    }
    for sk in synthetic_assets:
        idx = new_asset_keys.index(sk)
        files.append(
            {
                "kind": "asset",
                "path": "assets/" + sk + ".md",
                "content": _render_asset_doc(ctx, tpl, idx, sk),
            }
        )
    files.append(
        {"kind": "protocol", "path": "protocol.yaml", "content": _render_protocol(ctx, tpl)}
    )
    for idx in range(len(allocation["sample_ids"])):
        files.append(
            {
                "kind": "sample",
                "path": "samples/sample_%02d.json" % (idx + 1),
                "content": _render_sample_doc(ctx, idx),
            }
        )
    rtext = _copy_readme_text(
        src_dir,
        pairs,
        new_title,
        new_pipe_ids,
        new_asset_keys,
        src_names,
        old_pack_id,
        old_version,
        cf["tree_digest"],
    )
    files.append({"kind": "readme", "path": "README.md", "content": rtext})
    for f in files:
        f["digest"] = _sha256_text(f["content"])
    rec = compose_record(tref, params, allocation, files, cf, draft_id=did)
    sissues = _structural_issues(rec)
    if sissues:
        raise _fail(
            ("复制无法完整重写/生成（%d 项）：%s" % (len(sissues), sissues[0]["message"]))
            + _RAISE_GUIDE,
            "NF-DPW-011",
            fix=sissues[0]["fix"],
            path=sissues[0]["path"],
            exit_code=1,
            details={"issues": sissues, "conflicts": []},
        )
    after = _tree_digest_of(src_dir)
    if after != before:
        raise _fail(
            "源包在复制过程中被修改（%s）" % src_names,
            "NF-DPW-019",
            fix="复制必须只读源包；检查并发写者后重试",
            exit_code=1,
            details={"before": before, "after": after},
        )
    path = draft_path(rt, did)
    if path.exists():
        existing = _load_draft(rt, did)
        if existing["draft_digest"] == rec["draft_digest"]:
            return existing
        raise _fail(
            "草案 id 冲突：%s 已存在且内容不同" % did,
            "NF-DPW-005",
            fix="显式换 --pack-id/--category 或删除旧草案后重试",
            path="$.id",
            exit_code=3,
        )
    _save_draft(rt, rec)
    return rec


def _load_catalog(root: Optional[Any]) -> Dict[str, Any]:
    p = catalog_path(root)
    if not p.is_file():
        return {"schema": CATALOG_SCHEMA, "entries": []}
    try:
        doc = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise _fail(
            "本地安装清单 catalog.json 不可读/非 JSON：%s" % exc,
            "NF-DPW-016",
            fix="从备份恢复 catalog.json；不覆盖损坏清单；检查数据根权限",
            path=str(p),
        ) from exc
    if not isinstance(doc, dict) or not isinstance(doc.get("entries"), list):
        raise _fail(
            "本地安装清单 catalog.json 结构非法（entries 非数组）；请核对输入后重试",
            "NF-DPW-016",
            fix="从备份恢复 catalog.json；不覆盖损坏清单",
            path=str(p),
        )
    return doc


def _tree_digest_of_record(rec: Dict[str, Any]) -> str:
    return canonical_digest(_file_digest_rows(rec["files"]))


def _link_dir(target: Path, link: Path) -> None:
    if os.path.lexists(str(link)):
        return
    link.parent.mkdir(parents=True, exist_ok=True)
    if os.name == "nt":
        try:
            import _winapi

            _winapi.CreateJunction(str(target), str(link))
            return
        except (OSError, AttributeError):  # 静默跳过理由：可选面/缺失即按缺省处理（调用方按缺失如实呈现，不改变判定）
            pass
    try:
        os.symlink(str(target), str(link), target_is_directory=True)
        return
    except OSError:
        shutil.copytree(target, link)


def _link_or_copy_file(src: Path, dst: Path) -> None:
    if not src.is_file() or os.path.lexists(str(dst)):
        return
    dst.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.link(src, dst)
    except OSError:
        shutil.copyfile(src, dst)


def ensure_local_repo(root: Optional[Any] = None, repo: Optional[Any] = None) -> Path:
    """本地仓库视图（读）：community/<107 源包 junction + 本次本地安装包> + 只读核心镜像。

    供 V6-14 组合工作台/ V6-15 相容性报告选中本地安装包：
      nf combine workbench catalog --repo <root>/domain_packs/local_repo
    视图是派生缓存：安装成功是事实；视图构建失败不阻断安装（install.local_repo=null）。
    """
    rt, rp = _root_path(root), _repo_path(repo)
    view = local_repo_dir(rt)
    view.mkdir(parents=True, exist_ok=True)
    comm = view / "community"
    comm.mkdir(exist_ok=True)
    wanted: Dict[str, Path] = {}
    for base in (rp / "community", installed_root(rt)):
        if base.is_dir():
            for d in sorted(base.iterdir()):
                if d.is_dir() and (d / "protocol.yaml").is_file():
                    wanted.setdefault(d.name, d)
    for name, target in wanted.items():
        _link_dir(target, comm / name)
    for sub in ("04_模块库", "03_管线库", "protocol", "05_资产库"):
        if (rp / sub).is_dir():
            _link_dir(rp / sub, view / sub)
    _link_or_copy_file(
        rp / "desktop" / "src" / "core" / "registry.json",
        view / "desktop" / "src" / "core" / "registry.json",
    )
    _link_or_copy_file(rp / "02_联动注册表.md", view / "02_联动注册表.md")
    _link_or_copy_file(rp / "verify.sh", view / "verify.sh")
    return view


def _install_conflicts(
    rec: Dict[str, Any], ns: Dict[str, Any], catalog: Dict[str, Any], target: Path
) -> List[Dict[str, str]]:
    alloc = rec["allocation"]
    out: List[Dict[str, str]] = []
    if alloc["pack_id"] in ns["pack_ids"]:
        out.append(
            {
                "namespace": "pack",
                "value": alloc["pack_id"],
                "owner": ns["pack_ids"][alloc["pack_id"]],
                "fix": "换 pack_id（不能覆盖已有 community 包或本地已安装包）",
            }
        )
    if alloc["category"] in ns["categories"]:
        out.append(
            {
                "namespace": "category",
                "value": alloc["category"],
                "owner": ns["categories"][alloc["category"]],
                "fix": "换 category（独占类别不可共用；已有包不覆盖）",
            }
        )
    for mid in alloc["module_ids"]:
        if mid in ns["module_ids"]:
            out.append(
                {
                    "namespace": "module",
                    "value": mid,
                    "owner": ns["module_ids"][mid],
                    "fix": "换模块号/类别；不能与既有模块重号",
                }
            )
    for pid in alloc["pipeline_ids"]:
        if pid in ns["pipeline_ids"]:
            out.append(
                {
                    "namespace": "pipeline",
                    "value": pid,
                    "owner": ns["pipeline_ids"][pid],
                    "fix": "换管线号（全库唯一且避让层位/官方 id）",
                }
            )
    for key in alloc["asset_keys"]:
        if key in ns["asset_keys"]:
            out.append(
                {
                    "namespace": "asset",
                    "value": key,
                    "owner": ns["asset_keys"][key],
                    "fix": "换资产键；键全局唯一",
                }
            )
    for e in catalog.get("entries") or []:
        if isinstance(e, dict) and e.get("pack_id") == alloc["pack_id"]:
            out.append(
                {
                    "namespace": "pack",
                    "value": alloc["pack_id"],
                    "owner": "local-catalog",
                    "fix": "本地 catalog 已有同名包；不覆盖",
                }
            )
    if target.exists():
        out.append(
            {
                "namespace": "install_path",
                "value": str(target),
                "owner": "filesystem",
                "fix": "安装目标目录已存在；不覆盖任何已有目录",
            }
        )
    return out


#: 统一修复指引后缀（2026-12-31 门禁收口：纯度为 R4 要求 raise 消息带可执行指引）
_RAISE_GUIDE = "（修复指引：按报错说明修正输入或环境后重试）"
