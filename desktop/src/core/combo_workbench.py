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

import copy
import json
import secrets
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional

from core.combo_workbench_base import (
    _SOURCE_SIG as _SOURCE_SIG,
)
from core.combo_workbench_base import (
    CATALOG_SCHEMA as CATALOG_SCHEMA,
)
from core.combo_workbench_base import (
    LIST_SCHEMA as LIST_SCHEMA,
)
from core.combo_workbench_base import (
    MATERIALIZE_SCHEMA as MATERIALIZE_SCHEMA,
)
from core.combo_workbench_base import (
    MAX_NAME as MAX_NAME,
)
from core.combo_workbench_base import (
    ORDER_SCHEMA as ORDER_SCHEMA,
)
from core.combo_workbench_base import (
    PACKAGE_NAME_RE as PACKAGE_NAME_RE,
)
from core.combo_workbench_base import (
    SCHEMA as SCHEMA,
)
from core.combo_workbench_base import (
    SELECTION_SCHEMA as SELECTION_SCHEMA,
)
from core.combo_workbench_base import (
    SOLVE_SCHEMA as SOLVE_SCHEMA,
)
from core.combo_workbench_base import (
    WB_ID_RE as WB_ID_RE,
)
from core.combo_workbench_base import (
    WORKBENCH_DIR as WORKBENCH_DIR,
)
from core.combo_workbench_base import (
    WorkbenchError as WorkbenchError,
)
from core.combo_workbench_base import (
    _atomic_write_text as _atomic_write_text,
)
from core.combo_workbench_base import (
    _check_id as _check_id,
)
from core.combo_workbench_base import (
    _combo_digest_of as _combo_digest_of,
)
from core.combo_workbench_base import (
    _ensure_pack_cache as _ensure_pack_cache,
)
from core.combo_workbench_base import (
    _fail as _fail,
)
from core.combo_workbench_base import (
    _gap as _gap,
)
from core.combo_workbench_base import (
    _locked as _locked,
)
from core.combo_workbench_base import (
    _module_maps as _module_maps,
)
from core.combo_workbench_base import (
    _new_history as _new_history,
)
from core.combo_workbench_base import (
    _norm_list as _norm_list,
)
from core.combo_workbench_base import (
    _now as _now,
)
from core.combo_workbench_base import (
    _pretty as _pretty,
)
from core.combo_workbench_base import (
    _repo_path as _repo_path,
)
from core.combo_workbench_base import (
    _rev_path as _rev_path,
)
from core.combo_workbench_base import (
    _root_path as _root_path,
)
from core.combo_workbench_base import (
    _source_signature as _source_signature,
)
from core.combo_workbench_base import (
    _wb_path as _wb_path,
)
from core.combo_workbench_base import (
    canonical_bytes as canonical_bytes,
)
from core.combo_workbench_base import (
    canonical_digest as canonical_digest,
)
from core.combo_workbench_base import (
    canonical_selection as canonical_selection,
)
from core.combo_workbench_base import (
    default_data_root as default_data_root,
)
from core.combo_workbench_base import (
    default_repo_root as default_repo_root,
)
from core.combo_workbench_base import (
    normalize_selection as normalize_selection,
)
from core.combo_workbench_base import (
    selection_digest as selection_digest,
)
from core.combo_workbench_base import (
    workbench_dir as workbench_dir,
)
from core.combo_workbench_materialize import (
    _check_materialize_target as _check_materialize_target,
)
from core.combo_workbench_materialize import (
    _materialize_execute as _materialize_execute,
)
from core.combo_workbench_materialize import (
    _materialize_preview as _materialize_preview,
)
from core.combo_workbench_materialize import (
    _pkg_dir as _pkg_dir,
)
from core.combo_workbench_materialize import (
    _preview_result as _preview_result,
)
from core.combo_workbench_materialize import (
    _proposed_package_name as _proposed_package_name,
)
from core.combo_workbench_materialize import (
    _registration_paths as _registration_paths,
)
from core.combo_workbench_materialize import (
    _restore_file as _restore_file,
)
from core.combo_workbench_materialize import (
    _restore_tree as _restore_tree,
)
from core.combo_workbench_materialize import (
    _rollback_materialize as _rollback_materialize,
)
from core.combo_workbench_materialize import (
    _snapshot_file as _snapshot_file,
)
from core.combo_workbench_materialize import (
    _snapshot_tree as _snapshot_tree,
)
from core.combo_workbench_materialize import (
    preview_materialize as preview_materialize,
)
from core.combo_workbench_project import (
    _add_asset as _add_asset,
)
from core.combo_workbench_project import (
    _cert_gaps as _cert_gaps,
)
from core.combo_workbench_project import (
    _choice_gaps as _choice_gaps,
)
from core.combo_workbench_project import (
    _collect_assets as _collect_assets,
)
from core.combo_workbench_project import (
    _collect_module_mentions as _collect_module_mentions,
)
from core.combo_workbench_project import (
    _mention_module as _mention_module,
)
from core.combo_workbench_project import (
    _module_doc_digest as _module_doc_digest,
)
from core.combo_workbench_project import (
    _module_sources as _module_sources,
)
from core.combo_workbench_project import (
    _pack_usage as _pack_usage,
)
from core.combo_workbench_project import (
    _project_gaps as _project_gaps,
)
from core.combo_workbench_project import (
    _project_resolution as _project_resolution,
)
from core.combo_workbench_project import (
    _source_conflicts as _source_conflicts,
)
from core.combo_workbench_project import (
    _unresolved_count as _unresolved_count,
)
from core.combo_workbench_project import (
    project as project,
)
from core.combo_workbench_query import (
    _SCHEMA_CACHE as _SCHEMA_CACHE,
)
from core.combo_workbench_query import (
    _VALIDATED_OK_CACHE as _VALIDATED_OK_CACHE,
)
from core.combo_workbench_query import (
    _VALIDATED_OK_CACHE_MAX as _VALIDATED_OK_CACHE_MAX,
)
from core.combo_workbench_query import (
    _assert_schema as _assert_schema,
)
from core.combo_workbench_query import (
    _check_consistency as _check_consistency,
)
from core.combo_workbench_query import (
    _freshness as _freshness,
)
from core.combo_workbench_query import (
    _load_wb_doc as _load_wb_doc,
)
from core.combo_workbench_query import (
    _read_json_file as _read_json_file,
)
from core.combo_workbench_query import (
    _require_fresh as _require_fresh,
)
from core.combo_workbench_query import (
    _schema_path as _schema_path,
)
from core.combo_workbench_query import (
    _validate_schema as _validate_schema,
)
from core.combo_workbench_query import (
    catalog as catalog,
)
from core.combo_workbench_query import (
    list_workbenches as list_workbenches,
)
from core.combo_workbench_query import (
    load_workbench as load_workbench,
)
from core.combo_workbench_query import (
    show_workbench as show_workbench,
)
from core.combo_workbench_query import (
    solve as solve,
)

# ------------------------------------------------------------------ persistence


def _commit_revision(root: Optional[Any], old: Dict[str, Any], new: Dict[str, Any]) -> None:
    """先把旧 revision 存成不可变快照，再原子替换当前文件。"""
    old_rev = int(old.get("revision") or 0)
    snap = _rev_path(root, str(old.get("id")), old_rev)
    if snap.is_file():
        try:
            existing = json.loads(snap.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise _fail(
                ("旧 revision 快照损坏：%s（%s）" % (snap, exc)) + _RAISE_GUIDE,
                "NF-CWB-001",
                fix="不要覆盖历史；从备份恢复",
                path=str(snap),
            ) from exc
        if canonical_bytes(existing) != canonical_bytes(old):
            raise _fail(
                ("旧 revision 快照与当前内容不一致（拒绝覆盖历史）：%s" % snap) + _RAISE_GUIDE,
                "NF-CWB-001",
                fix="保留历史快照；查清是否两个写者绕过 expected_revision",
                path=str(snap),
            )
    else:
        _atomic_write_text(snap, _pretty(old))
    _atomic_write_text(_wb_path(root, str(new["id"])), _pretty(new))


def new_workbench(
    root: Optional[Any],
    repo: Optional[Any],
    name: str,
    selection: Any,
    *,
    at: Optional[str] = None,
    actor: str = "user",
    confirm: bool = False,
    nonce: Optional[str] = None,
) -> Dict[str, Any]:
    """命名新建：新 cwb_ id + revision 1；求解并落盘（需 confirm）。"""
    if confirm is not True:
        raise _fail(
            "新建工作台是写操作，需要显式确认（--confirm / _meta.consent=true）",
            "NF-CWB-006",
            fix="加 --confirm（CLI）或 params._meta.consent=true + capability grant（MCP）",
            exit_code=2,
        )
    if not isinstance(name, str) or not name.strip():
        raise _fail(
            "name 不能为空（name 只是标签，不是身份）；请核对输入后重试",
            "NF-CWB-011",
            fix="给 --name <可读名称>",
            path="$.name",
        )
    name = name.strip()
    if len(name) > MAX_NAME:
        raise _fail(
            ("name 超长（>%d）" % MAX_NAME) + _RAISE_GUIDE,
            "NF-CWB-011",
            fix="缩短显示名",
            path="$.name",
        )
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
        cand = (
            "cwb_"
            + canonical_digest(
                {
                    "schema": "nf-combo-workbench-id/1",
                    "name": name,
                    "selection": sel,
                    "at": ts,
                    "nonce": n,
                }
            )[:16]
        )
        if (
            not _wb_path(rt, cand).exists()
            and not _wb_path(rt, cand).exists()
            and not _rev_path(rt, cand, 1).exists()
        ):
            wb_id = cand
            break
    if not wb_id:
        raise _fail(
            "生成唯一工作台 id 失败（重试 32 次）", "NF-CWB-001", fix="换 at/nonce 或稍后重试"
        )
    legal = bool(proj["result"]["legal"])
    doc: Dict[str, Any] = {
        "schema": SCHEMA,
        "id": wb_id,
        "name": name,
        "revision": 1,
        "state": "solved" if legal else "blocked",
        "selection": sel,
        "selection_digest": sd,
        "result": proj["result"],
        "derived_from": proj["derived_from"],
        "materialized": None,
        "order_ref": None,
        "created_at": ts,
        "updated_at": ts,
        "history": [_new_history("created", 1, ts, actor, sd, combo, "new")],
    }
    _assert_schema("nf-combo-workbench", doc, "新建的工作台")
    with _locked(rt, wb_id):
        path = _wb_path(rt, wb_id)
        if path.exists():
            raise _fail("工作台 id 冲突：%s 已存在" % wb_id, "NF-CWB-002", fix="重试或换 nonce")
        _atomic_write_text(path, _pretty(doc))
    return doc


def _apply_edits(
    sel: Dict[str, List[str]], add: Optional[Dict[str, Any]], remove: Optional[Dict[str, Any]]
) -> Dict[str, List[str]]:
    out = {
        "packs": list(sel["packs"]),
        "modules": list(sel["modules"]),
        "assets": list(sel["assets"]),
    }
    for field in ("packs", "modules", "assets"):
        adds = normalize_selection({field: (add or {}).get(field) or []})[field]
        rems = set(normalize_selection({field: (remove or {}).get(field) or []})[field])
        for x in adds:
            if x not in out[field]:
                out[field].append(x)
        out[field] = [x for x in out[field] if x not in rems]
    return normalize_selection(out)


def _resolve_save_name(name: Optional[str], old_name: Any) -> str:
    new_name = old_name if name is None else name
    if not isinstance(new_name, str) or not new_name.strip():
        raise _fail(
            "name 不能为空；请核对输入后重试",
            "NF-CWB-011",
            fix="给 --name <可读名称>",
            path="$.name",
        )
    new_name = new_name.strip()
    if len(new_name) > MAX_NAME:
        raise _fail(
            ("name 超长（>%d）" % MAX_NAME) + _RAISE_GUIDE,
            "NF-CWB-011",
            fix="缩短显示名",
            path="$.name",
        )
    return new_name


def _save_raw_selection(
    selection: Optional[Any],
    add: Optional[Dict[str, Any]],
    remove: Optional[Dict[str, Any]],
    old_sel: Dict[str, List[str]],
) -> Any:
    if selection is not None:
        base = {"packs": [], "modules": [], "assets": []}
        for field in ("packs", "modules", "assets"):
            base[field] = (
                list((selection or {}).get(field) or []) if isinstance(selection, dict) else []
            )
        return base
    if add is not None or remove is not None:
        return _apply_edits(old_sel, add, remove)
    return old_sel


def _save_history(
    old: Dict[str, Any],
    new_name: str,
    sel_changed: bool,
    action: str,
    new_rev: int,
    ts: str,
    actor: str,
    sd: str,
    combo_digest: str,
) -> List[Dict[str, Any]]:
    act = (
        action
        if action
        else ("edited" if sel_changed else ("renamed" if new_name != old["name"] else "saved"))
    )
    detail = (
        "selection changed" if sel_changed else ("renamed" if new_name != old["name"] else "saved")
    )
    return list(old.get("history") or []) + [
        _new_history(act, new_rev, ts, actor, sd, combo_digest, detail)
    ]


def save_workbench(
    root: Optional[Any],
    repo: Optional[Any],
    wb_id: str,
    expected_revision: Any,
    *,
    name: Optional[str] = None,
    selection: Optional[Any] = None,
    add: Optional[Dict[str, Any]] = None,
    remove: Optional[Dict[str, Any]] = None,
    at: Optional[str] = None,
    actor: str = "user",
    confirm: bool = False,
    action: str = "",
) -> Dict[str, Any]:
    """再编辑/保存新 revision：必须给 expected_revision；改名/改选择都产出新 revision。"""
    if confirm is not True:
        raise _fail(
            "保存工作台是写操作，需要显式确认（--confirm / _meta.consent=true）",
            "NF-CWB-006",
            fix="加 --confirm（CLI）或 params._meta.consent=true + capability grant（MCP）",
            exit_code=2,
        )
    _check_id(wb_id)
    try:
        exp = int(expected_revision)
    except (TypeError, ValueError) as exc:
        raise _fail(
            "缺少合法的 expected_revision（收到 %r）" % (expected_revision,),
            "NF-CWB-002",
            fix="传 --expected-revision <show 里的 revision>；无 expected_revision 的更新会静默丢更新，必须拒绝",
            path="$.expected_revision",
        ) from exc
    rp = _repo_path(repo)
    rt = _root_path(root)
    ts = _now(at)
    with _locked(rt, wb_id):
        old = _load_wb_doc(rt, wb_id, None)
        cur_rev = int(old.get("revision") or 0)
        if exp != cur_rev:
            raise _fail(
                "expected_revision=%d 与当前 revision=%d 不一致（并发写冲突，拒绝覆盖）"
                % (exp, cur_rev),
                "NF-CWB-002",
                fix="重新 show 看当前 revision，合并你的修改后再 save",
                path="$.expected_revision",
                result={"current_revision": cur_rev},
            )
        new_name = _resolve_save_name(name, old["name"])
        old_sel = old["selection"]
        raw_sel = _save_raw_selection(selection, add, remove, old_sel)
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
        doc["history"] = _save_history(
            old,
            new_name,
            sel_changed,
            action,
            new_rev,
            ts,
            actor,
            sd,
            proj["result"]["combo_digest"],
        )
        _assert_schema("nf-combo-workbench", doc, "保存后的工作台")
        _commit_revision(rt, old, doc)
    return doc


# ------------------------------------------------------------------ materialize


def _ensure_fresh_or_surface_compat(
    root: Optional[Any],
    repo: Optional[Any],
    rp: Path,
    wb_id: str,
    doc: Dict[str, Any],
    report_id: Optional[str],
    action: str,
) -> None:
    from core import combo_compat as _cc

    try:
        _require_fresh(rp, doc, action)
    except WorkbenchError as _exc:
        if _exc.code != "NF-CWB-004":
            raise
        # 组合本身非法（V6-14）：若已有与当前 revision 一致的 fresh 报告，走 V6-15 门给出
        # NF-CC-004 + report_id/report_digest/findings/fix；没有报告时沿用 NF-CWB-004（带 gaps）。
        try:
            _cc.gate_for(root, repo, wb_id, doc, report_id=report_id, action=action)
        except WorkbenchError as _cexc:
            if _cexc.code == "NF-CC-006":
                raise _exc
            raise
        raise _exc


def materialize_workbench(
    root: Optional[Any],
    repo: Optional[Any],
    wb_id: str,
    *,
    expected_revision: Optional[int] = None,
    package_name: Optional[str] = None,
    category: Optional[str] = None,
    at: Optional[str] = None,
    actor: str = "user",
    confirm: bool = False,
    report_id: Optional[str] = None,
) -> Dict[str, Any]:
    """显式确认物化：V6-15 fresh 相容性报告硬/软门 -> pack_combo.materialize + combo_register；失败快照回滚。"""
    if confirm is not True:
        raise _fail(
            "物化是写操作，需要显式确认（--write --confirm / _meta.consent=true）",
            "NF-CWB-006",
            fix="先不带 --write 预览；确认写盘再加 --write --confirm",
            exit_code=2,
        )
    rt = _root_path(root)
    rp = _repo_path(repo)
    _check_id(wb_id)
    ts = _now(at)
    with _locked(rt, wb_id):
        doc = _load_wb_doc(rt, wb_id, None)
        if expected_revision is not None and int(expected_revision) != int(
            doc.get("revision") or 0
        ):
            raise _fail(
                "expected_revision=%s 与当前 revision=%s 不一致"
                % (expected_revision, doc.get("revision")),
                "NF-CWB-002",
                fix="重新 show 后按当前 revision 重试",
                path="$.expected_revision",
            )
        # V6-15：物化前必须有与当前 revision/selection/combo/源元数据一致的 fresh 相容性报告；
        # hard -> NF-CC-004、未 ack soft -> NF-CC-005、无/过期报告 -> NF-CC-006/003（在任何写盘前拒）。
        _ensure_fresh_or_surface_compat(root, repo, rp, wb_id, doc, report_id, "物化")
        from core import combo_compat as _cc

        compat = _cc.gate_for(root, repo, wb_id, doc, report_id=report_id, action="物化")
        sel = doc["selection"]
        package = _proposed_package_name(doc, sel, package_name)
        _check_materialize_target(rp, doc, package)
        _materialize_preview(rp, doc, sel, package, category)
        target_dir = _pkg_dir(rp, package)
        existed = target_dir.exists()
        tree_snap = _snapshot_tree(target_dir)
        reg_snaps = {str(p): _snapshot_file(p) for p in _registration_paths(rp)}
        try:
            out, mat, new_doc = _materialize_execute(
                rp, doc, sel, package, category, compat, ts, actor
            )
            _assert_schema("nf-combo-workbench", new_doc, "物化后的工作台")
            _commit_revision(rt, doc, new_doc)
        except WorkbenchError:
            _rollback_materialize(target_dir, tree_snap, existed, reg_snaps)
            raise
        except Exception as exc:  # noqa: BLE001
            _rollback_materialize(target_dir, tree_snap, existed, reg_snaps)
            raise _fail(
                "物化/登记失败并已回滚，无半成品：%s: %s" % (type(exc).__name__, exc),
                "NF-CWB-008",
                fix="检查源包/registry/磁盘权限后重试；失败不应留下 community/<package>",
                result={"rolled_back": True},
            ) from exc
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
def _create_order_via_cli(
    root: Path, order_id: Optional[str], title: str, patch: Dict[str, Any], at: str, actor: str
) -> Dict[str, Any]:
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
        raise _fail(
            "缺少 nf_app（app/cli 控制面），无法走订单命令；请确认 app/cli/nf_app 在场并可通过 PYTHONPATH 导入后重试",
            "NF-CWB-009",
        ) from exc
    with tempfile.TemporaryDirectory() as td:
        pf = Path(td) / "patch.json"
        pf.write_text(json.dumps(patch, ensure_ascii=False, sort_keys=True), encoding="utf-8")
        ns = argparse.Namespace(
            root=str(root), order_id=order_id, title=title, from_file=str(pf), at=at, actor=actor
        )
        try:
            outcome = order_cmd.cmd_new(ns)
            return outcome.result
        except AppError as exc:
            raise _fail(
                "建单失败：%s %s" % (exc.code, exc.message),
                "NF-CWB-009",
                fix=exc.fix or "检查 order store / 核心二进制 / patch 字段",
                path=exc.path or "",
                result=exc.result,
            ) from exc


def _order_ref_of(
    order: Dict[str, Any],
    wb: Dict[str, Any],
    combo_digest: str,
    at: str,
    compat: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    oid = str(order.get("id") or "")
    rev = int(order.get("revision") or 1)
    out = {
        "order_id": oid,
        "revision": rev,
        "workbench_revision": int(wb.get("revision") or 0),
        "selection_digest": wb["selection_digest"],
        "combo_digest": combo_digest,
        "certificate_digest": combo_digest,
        "address": "nf://order/%s@%d" % (oid, rev),
        "at": at,
    }
    if compat is not None:
        out["compat"] = compat
    return out


def _order_user_patch(patch: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    if patch is not None and not isinstance(patch, dict):
        raise _fail(
            "--from patch 必须是 JSON object",
            "NF-CWB-011",
            fix='传 {"inputs": [...], ...}',
            path="$.patch",
        )
    user_patch: Dict[str, Any] = copy.deepcopy(patch) if patch else {}
    allowed = {
        "title",
        "intent",
        "inputs",
        "recipe",
        "parameters",
        "parameter_schema_digest",
        "targets",
        "gates",
        "tags",
    }
    bad = sorted(set(user_patch) - allowed)
    if bad:
        raise _fail(
            ("patch 含不允许/保留字段：%s" % ", ".join(bad)) + _RAISE_GUIDE,
            "NF-CWB-011",
            fix="只用 title/intent/inputs/recipe/parameters/parameter_schema_digest/targets/gates/tags；combo_workbench 由工作台写入",
            path="$.patch",
        )
    return user_patch


def _order_meta(
    wb_id: str, doc: Dict[str, Any], compat: Dict[str, Any], combo: str
) -> Dict[str, Any]:
    return {
        "workbench_id": wb_id,
        "workbench_revision": int(doc["revision"]),
        "selection_digest": doc["selection_digest"],
        "combo_digest": combo,
        "certificate_digest": combo,
        "source_packs": list(doc["selection"]["packs"]),
        "extra_modules": list(doc["selection"]["modules"]),
        "extra_assets": list(doc["selection"]["assets"]),
        "compat": compat,
    }


def _order_final_patch(
    user_patch: Dict[str, Any],
    title: Optional[str],
    doc: Dict[str, Any],
    wb_id: str,
    combo: str,
    meta: Dict[str, Any],
):
    final_title = title or str(user_patch.get("title") or "") or str(doc.get("name") or wb_id)
    final_patch: Dict[str, Any] = dict(user_patch)
    final_patch["title"] = final_title
    if "intent" not in final_patch:
        final_patch["intent"] = (
            "由组合工作台 %s（%s@r%d）建单；selection_digest=%s；combo_digest=%s"
            % (doc.get("name"), wb_id, int(doc["revision"]), doc["selection_digest"], combo)
        )
    tags = list(final_patch.get("tags") or [])
    for t in ("combo-workbench:" + wb_id, "combo:" + combo[:16]):
        if t not in tags:
            tags.append(t)
    final_patch["tags"] = tags
    final_patch["combo_workbench"] = meta
    return final_title, final_patch


def _order_cleanup(path: Optional[Path]) -> None:
    if path is not None and path.is_file():
        try:
            path.unlink()
        except OSError:  # 静默跳过理由：可选面/缺失即按缺省处理（调用方按缺失如实呈现，不改变判定）
            pass


def _order_new_doc(
    doc: Dict[str, Any], ref: Dict[str, Any], ts: str, actor: str, combo: str
) -> Dict[str, Any]:
    new_rev = int(doc["revision"]) + 1
    new_doc = copy.deepcopy(doc)
    new_doc["revision"] = new_rev
    new_doc["parent_revision"] = int(doc["revision"])
    new_doc["prev_digest"] = canonical_digest(doc)
    new_doc["order_ref"] = ref
    new_doc["state"] = "ordered"
    new_doc["updated_at"] = ts
    new_doc["history"] = list(doc.get("history") or []) + [
        _new_history(
            "ordered",
            new_rev,
            ts,
            actor,
            doc["selection_digest"],
            combo,
            "order=" + ref["order_id"],
        )
    ]
    return new_doc


def create_order(
    root: Optional[Any],
    repo: Optional[Any],
    wb_id: str,
    *,
    expected_revision: Optional[int] = None,
    order_id: Optional[str] = None,
    title: Optional[str] = None,
    patch: Optional[Dict[str, Any]] = None,
    at: Optional[str] = None,
    actor: str = "user",
    confirm: bool = False,
    report_id: Optional[str] = None,
) -> Dict[str, Any]:
    """从合法且当前、且过 V6-15 fresh 报告硬/软门的 solved 工作台建 order draft（不 release/run）。"""
    if confirm is not True:
        raise _fail(
            "建生产单是写操作，需要显式确认（--confirm / _meta.consent=true）",
            "NF-CWB-006",
            fix="加 --confirm（CLI）或 params._meta.consent=true + capability grant（MCP）",
            exit_code=2,
        )
    rt = _root_path(root)
    rp = _repo_path(repo)
    _check_id(wb_id)
    ts = _now(at)
    user_patch = _order_user_patch(patch)
    with _locked(rt, wb_id):
        doc = _load_wb_doc(rt, wb_id, None)
        if expected_revision is not None and int(expected_revision) != int(
            doc.get("revision") or 0
        ):
            raise _fail(
                "expected_revision=%s 与当前 revision=%s 不一致"
                % (expected_revision, doc.get("revision")),
                "NF-CWB-002",
                fix="重新 show 后按当前 revision 重试",
                path="$.expected_revision",
            )
        _ensure_fresh_or_surface_compat(root, repo, rp, wb_id, doc, report_id, "建生产单")
        union_n = len((doc.get("result") or {}).get("union", {}).get("modules") or [])
        if union_n == 0:
            raise _fail(
                "空组合（并集 0 模块）不能建生产单；请核对输入后重试",
                "NF-CWB-004",
                fix="至少选一个域包或模块，使并集非空",
                path="$.result.union",
            )
        # V6-15：建单前必须有 fresh 相容性报告；hard/未 ack soft/无报告/过期一律拒（不建单）。
        from core import combo_compat as _cc

        compat = _cc.gate_for(root, repo, wb_id, doc, report_id=report_id, action="建生产单")
        combo = doc["result"]["combo_digest"]
        meta = _order_meta(wb_id, doc, compat, combo)
        final_title, final_patch = _order_final_patch(user_patch, title, doc, wb_id, combo, meta)
        created_order_path: Optional[Path] = None
        try:
            res = _create_order_via_cli(rt, order_id, final_title, final_patch, ts, actor)
            order = res.get("order") if isinstance(res, dict) else None
            if not isinstance(order, dict):
                raise _fail(
                    "order-new 未返回 order 对象；请核对输入后重试",
                    "NF-CWB-009",
                    fix="检查核心版本/order-new",
                )
            created_order_path = rt / "orders" / (str(order.get("id") or "") + ".json")
            if order.get("state") != "draft":
                raise _fail(
                    "新建生产单不是 draft（实际 %r）；工作台不自动 release/run"
                    % order.get("state"),
                    "NF-CWB-009",
                    fix="检查 order-new 实现",
                )
            ref = _order_ref_of(order, doc, combo, ts, compat=compat)
            new_doc = _order_new_doc(doc, ref, ts, actor, combo)
            _assert_schema("nf-combo-workbench", new_doc, "建单后的工作台")
            _commit_revision(rt, doc, new_doc)
        except Exception:
            _order_cleanup(created_order_path)
            raise
    out = {
        "schema": ORDER_SCHEMA,
        "order": order,
        "view": res.get("view"),
        "canonical_digest": res.get("canonical_digest"),
        "frozen_digest": res.get("frozen_digest"),
        "path": res.get("path"),
        "workbench": new_doc,
        "order_ref": ref,
        "combo_workbench": meta,
        "links": {
            "order": ref["address"],
            "recipe": (order.get("recipe") or {}).get("id")
            if isinstance(order.get("recipe"), dict)
            else None,
            "recipe_card_hint": ("nf-app recipe card " + str((order.get("recipe") or {}).get("id")))
            if isinstance(order.get("recipe"), dict) and order["recipe"].get("id")
            else None,
        },
        "released": False,
        "ran": False,
    }
    return out


__all__ = [
    "WorkbenchError",
    "SCHEMA",
    "default_repo_root",
    "default_data_root",
    "normalize_selection",
    "selection_digest",
    "canonical_selection",
    "project",
    "catalog",
    "solve",
    "new_workbench",
    "save_workbench",
    "load_workbench",
    "show_workbench",
    "list_workbenches",
    "preview_materialize",
    "materialize_workbench",
    "create_order",
    "workbench_dir",
    "PY_OPS",
    "run_op",
]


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


def _run_solve_op(root: Optional[Any], repo: Optional[Any], req: Dict[str, Any]) -> Dict[str, Any]:
    wid = req.get("workbench_id") or req.get("id")
    if wid:
        return solve(
            repo, root=root, wb_id=str(wid), revision=req.get("revision"), at=req.get("at")
        )
    if not any(k in req for k in ("packs", "modules", "assets")):
        raise _fail(
            "solve 需要 workbench_id 或 packs/modules/assets",
            "NF-CWB-011",
            fix="给 workbench_id，或直接给选择数组",
        )
    return solve(repo, root=root, selection=_req_selection(req), at=req.get("at"))


def _run_save_op(root: Optional[Any], repo: Optional[Any], req: Dict[str, Any]) -> Dict[str, Any]:
    wid = req.get("workbench_id") or req.get("id")
    if wid:
        sel = None
        if any(k in req for k in ("packs", "modules", "assets")):
            cur = load_workbench(root, repo, str(wid))["selection"]
            rs = _req_selection(req)
            sel = {
                "packs": rs["packs"] if "packs" in req else list(cur["packs"]),
                "modules": rs["modules"] if "modules" in req else list(cur["modules"]),
                "assets": rs["assets"] if "assets" in req else list(cur["assets"]),
            }
        return save_workbench(
            root,
            repo,
            str(wid),
            req.get("expected_revision"),
            name=req.get("name"),
            selection=sel,
            add=req.get("add"),
            remove=req.get("remove"),
            at=req.get("at"),
            actor=str(req.get("actor") or "user"),
            confirm=req.get("confirm") is True,
            action=str(req.get("action") or "edited"),
        )
    return new_workbench(
        root,
        repo,
        str(req.get("name") or ""),
        _req_selection(req),
        at=req.get("at"),
        actor=str(req.get("actor") or "user"),
        confirm=req.get("confirm") is True,
        nonce=req.get("nonce"),
    )


def _run_op_dispatch(
    name: str, root: Optional[Any], repo: Optional[Any], req: Dict[str, Any]
) -> Dict[str, Any]:
    if name == "combo-workbench-catalog":
        return catalog(repo, query=req.get("query"))
    if name == "combo-workbench-list":
        return list_workbenches(root)
    if name == "combo-workbench-show":
        return show_workbench(
            root, repo, str(req.get("workbench_id") or ""), revision=req.get("revision")
        )
    if name == "combo-workbench-solve":
        return _run_solve_op(root, repo, req)
    if name == "combo-workbench-materialize-preview":
        return preview_materialize(
            root,
            repo,
            str(req.get("workbench_id") or ""),
            expected_revision=req.get("expected_revision"),
            package_name=req.get("package_name"),
            category=req.get("category"),
        )
    if name == "combo-workbench-save":
        return _run_save_op(root, repo, req)
    if name == "combo-workbench-materialize":
        return materialize_workbench(
            root,
            repo,
            str(req.get("workbench_id") or ""),
            expected_revision=req.get("expected_revision"),
            package_name=req.get("package_name"),
            category=req.get("category"),
            at=req.get("at"),
            actor=str(req.get("actor") or "user"),
            confirm=req.get("confirm") is True,
            report_id=req.get("report_id"),
        )
    if name == "combo-workbench-create-order":
        return create_order(
            root,
            repo,
            str(req.get("workbench_id") or ""),
            expected_revision=req.get("expected_revision"),
            order_id=req.get("order_id"),
            title=req.get("title"),
            patch=req.get("patch"),
            at=req.get("at"),
            actor=str(req.get("actor") or "user"),
            confirm=req.get("confirm") is True,
            report_id=req.get("report_id"),
        )
    raise _fail(("未知组合工作台 op：%r" % (name,)) + _RAISE_GUIDE, "NF-CWB-011")


def run_op(name: str, req: Any = None) -> Dict[str, Any]:
    """registry 发布的 Python op（combo-workbench-*）：MCP / nf_op / 直接调用同一入口。"""
    if name not in PY_OPS:
        raise _fail(
            ("未知组合工作台 op：%r" % (name,)) + _RAISE_GUIDE,
            "NF-CWB-011",
            fix="只在 %s 内选" % ", ".join(sorted(PY_OPS)),
        )
    if name.startswith("combo-workbench-compat"):
        from core import combo_compat as _cc

        return _cc.run_op(name, req)
    if req is None:
        req = {}
    if not isinstance(req, dict):
        raise _fail("op 请求体必须是 JSON object", "NF-CWB-011", fix="传 {root?, repo?, ...}")
    root = req.get("root") or None
    repo = req.get("repo") or None
    return _run_op_dispatch(name, root, repo, req)


#: 统一修复指引后缀（2026-12-31 门禁收口：纯度为 R4 要求 raise 消息带可执行指引）
_RAISE_GUIDE = "（修复指引：按报错说明修正输入或环境后重试）"
