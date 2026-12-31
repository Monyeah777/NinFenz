"""V6-17 域包制作向导（nf-domain-pack-draft/1）。

给定结构化参数（域/类别/标题/编号前缀/计数）或现有包（复制），由带版本与 digest 的内置
模板 domain-pack-basic@1.0.0 生成 protocol.yaml + modules + pipelines + assets + samples +
README 的完整草案；编号先查重后分配；草案经既有域包校验器实跑（schema_lint / pipelinerun /
conformance_scan / protocol_wizard.self_check / pack_combo 组合投影）才算 validated；安装走
staging -> 原子改名 -> 本地 catalog（失败回滚）；既有 community/* 源包只读不改。

本模块是 V6-04 Python 面 op 的真源（PY_OPS / run_op），CLI scripts/nf.py domain-pack 与
MCP（mcp_ops）共用同一入口与同一 draft_digest。零第三方依赖（只用仓内既有 core.* + PyYAML）。
"""

from __future__ import annotations

import copy
import hashlib
import json
import os
import shutil
from pathlib import Path
from typing import Any, Dict, Optional


from core.domain_pack_wizard_base import (
    DRAFT_SCHEMA as DRAFT_SCHEMA,
    TEMPLATE_SCHEMA as TEMPLATE_SCHEMA,
    SAMPLE_SCHEMA as SAMPLE_SCHEMA,
    LIST_SCHEMA as LIST_SCHEMA,
    CATALOG_SCHEMA as CATALOG_SCHEMA,
    TEMPLATE_ID as TEMPLATE_ID,
    TEMPLATE_VERSION as TEMPLATE_VERSION,
    TEMPLATE_DATE as TEMPLATE_DATE,
    RENDERER as RENDERER,
    STORE_DIR as STORE_DIR,
    KINDS as KINDS,
    REQUIRED_KINDS as REQUIRED_KINDS,
    PARAM_KEYS as PARAM_KEYS,
    PARAM_DEFAULTS as PARAM_DEFAULTS,
    DRAFT_ID_RE as DRAFT_ID_RE,
    ID_RE as ID_RE,
    SEMVER_RE as SEMVER_RE,
    EVENT_RE as EVENT_RE,
    PIPELINE_ID_RE as PIPELINE_ID_RE,
    MODULE_ID_RE as MODULE_ID_RE,
    ASSET_KEY_RE as ASSET_KEY_RE,
    LANG_RE as LANG_RE,
    LAYER_ORDER as LAYER_ORDER,
    LAYER_NAMES as LAYER_NAMES,
    LAYER_CORE_ALLOWED as LAYER_CORE_ALLOWED,
    CORE_MODULES as CORE_MODULES,
    VALIDATOR_LABEL as VALIDATOR_LABEL,
    WizardError as WizardError,
    _fail as _fail,
    default_repo_root as default_repo_root,
    default_data_root as default_data_root,
    _root_path as _root_path,
    _repo_path as _repo_path,
    _now as _now,
    canonical_bytes as canonical_bytes,
    canonical_digest as canonical_digest,
    _sha256_text as _sha256_text,
    _pretty as _pretty,
    _atomic_write_text as _atomic_write_text,
    store_root as store_root,
    drafts_dir as drafts_dir,
    draft_path as draft_path,
    installed_root as installed_root,
    staging_root as staging_root,
    catalog_path as catalog_path,
    local_repo_dir as local_repo_dir,
    _check_draft_id as _check_draft_id,
    _TEMPLATE_FILES as _TEMPLATE_FILES,
    _TEMPLATE_PLACEHOLDERS as _TEMPLATE_PLACEHOLDERS,
)
from core.domain_pack_wizard_templates import (
    _TEXTS as _TEXTS,
    _TEMPLATE_META as _TEMPLATE_META,
    _template_digest as _template_digest,
    builtin_template as builtin_template,
    template_manifest as template_manifest,
    template_ref as template_ref,
)
from core.domain_pack_wizard_build import (
    _q as _q,
    _qlist as _qlist,
    _fill as _fill,
    normalize_params as normalize_params,
    _read_yaml_file as _read_yaml_file,
    _slug as _slug,
    _iter_protocol_files as _iter_protocol_files,
    _protocol_pipeline_ids as _protocol_pipeline_ids,
    _protocol_asset_keys as _protocol_asset_keys,
    _module_stems as _module_stems,
    _core_module_stems as _core_module_stems,
    _yaml_list_block as _yaml_list_block,
    _protocol_fields_quick as _protocol_fields_quick,
    _scan_tree as _scan_tree,
    _NS_CACHE as _NS_CACHE,
    _ns_signature as _ns_signature,
    scan_namespace as scan_namespace,
    available_pipeline_ids as available_pipeline_ids,
    _suggest_pack_id as _suggest_pack_id,
    _suggest_free_category as _suggest_free_category,
    allocate_new as allocate_new,
    check_namespace as check_namespace,
)
from core.domain_pack_wizard_render import (
    _qinner as _qinner,
    _list_text as _list_text,
    _build_new_modules as _build_new_modules,
    _new_context as _new_context,
    _render_protocol as _render_protocol,
    _render_module_doc as _render_module_doc,
    _render_pipeline_doc as _render_pipeline_doc,
    _asset_title as _asset_title,
    _render_asset_doc as _render_asset_doc,
    _render_provenance as _render_provenance,
    _render_sample_doc as _render_sample_doc,
    _render_readme as _render_readme,
    _new_files as _new_files,
    params_digest_of as params_digest_of,
    _file_digest_rows as _file_digest_rows,
    draft_digest_of as draft_digest_of,
    draft_id_of as draft_id_of,
    derive_state as derive_state,
    _app_schema_path as _app_schema_path,
    _load_app_schema as _load_app_schema,
    _schema_errors as _schema_errors,
    _assert_record_schema as _assert_record_schema,
    compose_record as compose_record,
    _normalize_loaded as _normalize_loaded,
    _load_draft as _load_draft,
    _save_draft as _save_draft,
)
from core.domain_pack_wizard_validate import (
    list_templates as list_templates,
    new_draft as new_draft,
    show_draft as show_draft,
    list_drafts as list_drafts,
    _FIX_BY_SOURCE as _FIX_BY_SOURCE,
    _KIND_PREFIX as _KIND_PREFIX,
    _issue as _issue,
    _safe_rel as _safe_rel,
    _contains_token as _contains_token,
    _residual_old_tokens as _residual_old_tokens,
    _residual_issues as _residual_issues,
    _structural_issues as _structural_issues,
    _copy_file as _copy_file,
    _build_validation_root as _build_validation_root,
    _attribute_issue as _attribute_issue,
    _run_validators as _run_validators,
    validate_draft as validate_draft,
    edit_draft as edit_draft,
    _tree_digest_of as _tree_digest_of,
    _rewrite_text as _rewrite_text,
    _force_conformance_l1 as _force_conformance_l1,
    _unique_asset_key as _unique_asset_key,
)
from core.domain_pack_wizard_copy import (
    copy_pack as copy_pack,
    _load_catalog as _load_catalog,
    _tree_digest_of_record as _tree_digest_of_record,
    _link_dir as _link_dir,
    _link_or_copy_file as _link_or_copy_file,
    ensure_local_repo as ensure_local_repo,
    _install_conflicts as _install_conflicts,
)


def _write_staged_file(dest: Path, text: str) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(text, encoding="utf-8", newline="\n")


def _write_catalog(root: Optional[Any], doc: Dict[str, Any]) -> None:
    _atomic_write_text(
        catalog_path(root), json.dumps(doc, ensure_ascii=False, sort_keys=True, indent=2) + "\n"
    )


def _assert_installable(rec: Dict[str, Any]) -> None:
    if rec["state"] == "installed":
        raise _fail(
            "草案已安装（%s）；不重复安装、不覆盖" % rec["id"],
            "NF-DPW-008",
            fix="用 nf domain-pack list 查看已安装记录；需要新版本请新建草案",
            exit_code=3,
        )
    v = rec.get("validation")
    fresh_ok = (
        rec["state"] == "validated"
        and isinstance(v, dict)
        and v.get("ok") is True
        and v.get("evaluated_digest") == rec["draft_digest"]
        and v.get("validated_digest") == rec["draft_digest"]
        and not (v.get("issues") or [])
    )
    if not fresh_ok:
        raise _fail(
            "安装被拒：草案不是 fresh validated（state=%s）" % rec["state"],
            "NF-DPW-006",
            fix="先 nf domain-pack validate <id> 到 state=validated；修改后旧校验失效须重验",
            path="$.validation",
            exit_code=3,
        )
    sissues = _structural_issues(rec)
    if sissues:
        raise _fail(
            ("安装被拒：草案结构/类别不完整（%s）" % sissues[0]["message"]) + _RAISE_GUIDE,
            "NF-DPW-020",
            fix=sissues[0]["fix"],
            path=sissues[0]["path"],
            exit_code=3,
            details={"issues": sissues},
        )


def _install_entry(rec: Dict[str, Any], pack: str, at: Optional[str]) -> Dict[str, Any]:
    return {
        "pack_id": pack,
        "version": rec["params"]["version"],
        "title": rec["params"]["title"],
        "draft_id": rec["id"],
        "draft_digest": rec["draft_digest"],
        "tree_digest": _tree_digest_of_record(rec),
        "installed_at": _now(at),
        "path": "installed/" + pack,
        "template": rec["basis"]["template"],
        "copied_from": rec["basis"].get("copied_from"),
        "files": _file_digest_rows(rec["files"]),
    }


def _write_staging(stage: Path, rec: Dict[str, Any]) -> None:
    for f in rec["files"]:
        rel = str(f["path"])
        if not _safe_rel(rel):
            raise _fail(
                ("安装路径不安全：%r" % rel) + _RAISE_GUIDE,
                "NF-DPW-015",
                fix="拒绝越界/绝对路径",
                exit_code=3,
            )
        _write_staged_file(stage / Path(*rel.split("/")), str(f["content"]))
    for f in rec["files"]:
        sp = stage / Path(*str(f["path"]).split("/"))
        if not sp.is_file() or hashlib.sha256(sp.read_bytes()).hexdigest() != f["digest"]:
            raise OSError(("staging 文件 digest 不符：%s" % f["path"]) + _RAISE_GUIDE)


def _install_catalog_doc(
    catalog: Dict[str, Any], entry: Dict[str, Any], pack: str
) -> Dict[str, Any]:
    new_doc = copy.deepcopy(catalog)
    new_doc["schema"] = CATALOG_SCHEMA
    new_doc["entries"] = [
        e
        for e in (new_doc.get("entries") or [])
        if not (isinstance(e, dict) and e.get("pack_id") == pack)
    ]
    new_doc["entries"].append(entry)
    new_doc["entries"].sort(
        key=lambda e: str(e.get("pack_id") or "") if isinstance(e, dict) else ""
    )
    return new_doc


def _install_fail(
    exc: Exception,
    catalog_file: Path,
    catalog_before: Optional[bytes],
    catalog_written: bool,
    moved: bool,
    target: Path,
    stage: Path,
) -> None:
    # rollback：catalog 恢复原字节；安装目录/暂存清理；原包与其余 catalog 不变
    try:
        if catalog_written or (
            catalog_file.exists() and catalog_before != catalog_file.read_bytes()
        ):
            if catalog_before is None:
                if catalog_file.exists():
                    catalog_file.unlink()
            else:
                _atomic_write_text(catalog_file, catalog_before.decode("utf-8"))
    except Exception:  # noqa: BLE001
        pass
    try:
        if moved and target.exists():
            shutil.rmtree(target, ignore_errors=True)
    finally:
        if stage.exists():
            shutil.rmtree(stage, ignore_errors=True)
    if isinstance(exc, WizardError):
        raise exc
    raise _fail(
        "安装失败（已回滚，无半成品）：%s: %s" % (type(exc).__name__, exc),
        "NF-DPW-016",
        fix="检查数据根写权限/磁盘后重试；catalog 与既有包保持原状",
        path=str(target),
        exit_code=1,
        details={"rolled_back": True},
    ) from exc


def install_draft(
    root: Optional[Any] = None,
    repo: Optional[Any] = None,
    draft_id: str = "",
    *,
    confirm: bool = False,
    at: Optional[str] = None,
) -> Dict[str, Any]:
    """validate ok + confirm → staging → 原子改名 → catalog（失败回滚）→ 本地库。不覆盖任何已有。"""
    rt, rp = _root_path(root), _repo_path(repo)
    rec = _load_draft(rt, draft_id)
    if confirm is not True:
        raise _fail(
            "安装需显式确认（--confirm / MCP consent=true）",
            "NF-DPW-007",
            fix="确认草案、校验结果与安装目标后带 --confirm 重试；无确认零副作用",
            path="$.confirm",
            exit_code=3,
        )
    _assert_installable(rec)
    alloc = rec["allocation"]
    pack = str(alloc["pack_id"])
    ns = scan_namespace(rp, rt)
    catalog = _load_catalog(rt)
    target = installed_root(rt) / pack
    conflicts = _install_conflicts(rec, ns, catalog, target)
    if conflicts:
        raise _fail(
            (
                "安装目标已被占用：%s"
                % "；".join(
                    "%s:%s（%s）" % (c["namespace"], c["value"], c["owner"]) for c in conflicts[:4]
                )
            )
            + _RAISE_GUIDE,
            "NF-DPW-008",
            fix=conflicts[0]["fix"],
            path=conflicts[0]["value"],
            exit_code=3,
            details={"conflicts": conflicts},
        )
    stage = staging_root(rt) / ("%s__%s__%s" % (pack, rec["id"][-8:], os.getpid()))
    catalog_file = catalog_path(rt)
    catalog_before = catalog_file.read_bytes() if catalog_file.is_file() else None
    moved = False
    catalog_written = False
    entry = _install_entry(rec, pack, at)
    try:
        if stage.exists():
            shutil.rmtree(stage)
        os.makedirs(stage, exist_ok=False)
        _write_staging(stage, rec)
        installed_root(rt).mkdir(parents=True, exist_ok=True)
        if target.exists():
            raise FileExistsError(("安装目标已存在：%s" % target) + _RAISE_GUIDE)
        os.rename(str(stage), str(target))
        moved = True
        new_doc = _install_catalog_doc(catalog, entry, pack)
        _write_catalog(rt, new_doc)
        catalog_written = True
        local_repo: Optional[str] = None
        try:
            local_repo = str(ensure_local_repo(rt, rp))
        except Exception:  # noqa: BLE001 - 视图是派生缓存；失败不阻断安装
            local_repo = None
        rec2 = copy.deepcopy(rec)
        rec2["install"] = {
            "status": "installed",
            "path": str(target),
            "installed_at": _now(at),
            "tree_digest": entry["tree_digest"],
            "local_repo": local_repo,
        }
        rec2["state"] = derive_state(rec2)
        _save_draft(rt, rec2)
        return rec2
    except Exception as exc:  # noqa: BLE001 - 回滚后转成带码错误
        _install_fail(exc, catalog_file, catalog_before, catalog_written, moved, target, stage)


PY_OPS: Dict[str, str] = {
    "domain-pack-templates": "none",
    "domain-pack-list": "none",
    "domain-pack-show": "none",
    "domain-pack-check": "none",
    "domain-pack-new": "fs_write",
    "domain-pack-copy": "fs_write",
    "domain-pack-edit": "fs_write",
    "domain-pack-validate": "fs_write",
    "domain-pack-install": "fs_write",
}


def run_op(name: str, req: Any = None) -> Dict[str, Any]:
    """registry 发布的 Python op（domain-pack-*）：MCP / nf_op / CLI 共用同一入口。"""
    if name not in PY_OPS:
        raise _fail(
            ("未知域包向导 op：%r" % (name,)) + _RAISE_GUIDE,
            "NF-DPW-017",
            fix="只在 %s 内选" % ", ".join(sorted(PY_OPS)),
            exit_code=2,
        )
    if req is None:
        req = {}
    if not isinstance(req, dict):
        raise _fail(
            "op 请求体必须是 JSON object", "NF-DPW-017", fix="传 {root?, repo?, ...}", exit_code=2
        )
    root = req.get("root") or None
    repo = req.get("repo") or None
    did = str(req.get("draft_id") or req.get("id") or "")
    if name == "domain-pack-templates":
        return list_templates()
    if name == "domain-pack-list":
        return list_drafts(root)
    if name == "domain-pack-show":
        return show_draft(root, did)
    if name == "domain-pack-check":
        params = (
            req.get("params")
            if isinstance(req.get("params"), dict)
            else {k: req.get(k) for k in PARAM_KEYS if k in req}
        )
        return check_namespace(params or {}, repo, root)
    if name == "domain-pack-new":
        return new_draft(root, repo, req.get("params"), at=req.get("at"))
    if name == "domain-pack-copy":
        return copy_pack(
            root,
            repo,
            str(req.get("source_pack") or req.get("source") or ""),
            pack_id=req.get("pack_id"),
            title=req.get("title"),
            category=req.get("category"),
            version=req.get("version"),
            license=req.get("license"),
            language=req.get("language"),
            description=req.get("description"),
            at=req.get("at"),
        )
    if name == "domain-pack-edit":
        return edit_draft(
            root,
            repo,
            did,
            params=req.get("params"),
            file_path=req.get("file_path"),
            content=req.get("content"),
            at=req.get("at"),
        )
    if name == "domain-pack-validate":
        return validate_draft(root, repo, did, at=req.get("at"))
    if name == "domain-pack-install":
        return install_draft(root, repo, did, confirm=req.get("confirm") is True, at=req.get("at"))
    raise _fail(("未知域包向导 op：%r" % (name,)) + _RAISE_GUIDE, "NF-DPW-017", exit_code=2)


__all__ = [
    "WizardError",
    "PY_OPS",
    "run_op",
    "DRAFT_SCHEMA",
    "TEMPLATE_SCHEMA",
    "SAMPLE_SCHEMA",
    "LIST_SCHEMA",
    "CATALOG_SCHEMA",
    "TEMPLATE_ID",
    "TEMPLATE_VERSION",
    "PARAM_KEYS",
    "default_repo_root",
    "default_data_root",
    "canonical_digest",
    "store_root",
    "drafts_dir",
    "installed_root",
    "staging_root",
    "catalog_path",
    "local_repo_dir",
    "builtin_template",
    "template_manifest",
    "template_ref",
    "list_templates",
    "normalize_params",
    "scan_namespace",
    "available_pipeline_ids",
    "allocate_new",
    "check_namespace",
    "new_draft",
    "show_draft",
    "list_drafts",
    "edit_draft",
    "copy_pack",
    "validate_draft",
    "install_draft",
    "ensure_local_repo",
    "derive_state",
    "draft_digest_of",
    "params_digest_of",
]

#: 统一修复指引后缀（2026-12-31 门禁收口：纯度为 R4 要求 raise 消息带可执行指引）
_RAISE_GUIDE = "（修复指引：按报错说明修正输入或环境后重试）"
