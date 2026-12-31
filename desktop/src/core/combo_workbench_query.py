"""combo_workbench 查询/持久化只读面：schema 校验、加载、freshness、list/catalog/solve。"""

from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path
from typing import Any, Dict, List, Optional

from core.combo_workbench_base import (
    CATALOG_SCHEMA,
    LIST_SCHEMA,
    SOLVE_SCHEMA,
    WorkbenchError,
    _check_id,
    _combo_digest_of,
    _fail,
    _now,
    _repo_path,
    _rev_path,
    _root_path,
    _wb_path,
    canonical_bytes,
    default_repo_root,
    selection_digest,
    workbench_dir,
)
from core.combo_workbench_project import project


def _schema_path(name: str) -> Path:
    return default_repo_root() / "app" / "schema" / (name + ".schema.json")


def _validate_schema(name: str, doc: Any) -> List[str]:
    key = name
    validator = _SCHEMA_CACHE.get(key)
    if validator is None:
        try:
            from jsonschema import Draft202012Validator
        except ImportError as exc:
            raise _fail(
                "缺少 jsonschema 依赖，无法校验工作台 schema；请安装 requirements.txt 中的 jsonschema 后重试",
                "NF-CWB-001",
            ) from exc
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
        raise _fail(
            "%s 不符合 %s schema：%s" % (what, name, "；".join(errs[:4])),
            "NF-CWB-001",
            fix="按 app/schema/%s.schema.json 修正；不要手改工作台文件硬过" % name,
            path=errs[0].split(":", 1)[0],
        )


def _check_consistency(doc: Dict[str, Any], what: str = "工作台文档") -> None:
    try:
        sd = selection_digest(doc.get("selection"))
    except WorkbenchError:
        sd = ""
    if sd != doc.get("selection_digest"):
        raise _fail(
            "%s 的 selection_digest 与 selection 不一致（文件被改或损坏）" % what,
            "NF-CWB-001",
            fix="从旧 revision 重新读出或重新 solve/save；不要手改 digest",
            path="$.selection_digest",
        )
    cert = (doc.get("result") or {}).get("certificate")
    if not isinstance(cert, dict):
        raise _fail(
            "%s 缺 result.certificate，无法复算 combo_digest" % what,
            "NF-CWB-001",
            fix="重新 solve 并 save",
            path="$.result.certificate",
        )
    cd = _combo_digest_of(cert)
    if cd != (doc.get("result") or {}).get("combo_digest"):
        raise _fail(
            "%s 的 combo_digest 与 result.certificate 不一致" % what,
            "NF-CWB-001",
            fix="重新 solve 并 save；证书摘要不可手改",
            path="$.result.combo_digest",
        )
    if cd != (doc.get("derived_from") or {}).get("certificate_digest"):
        raise _fail(
            "%s 的 derived_from.certificate_digest 与 combo_digest 不一致" % what,
            "NF-CWB-001",
            fix="重新 solve 并 save",
            path="$.derived_from.certificate_digest",
        )


def _read_json_file(path: Path, what: str) -> Dict[str, Any]:
    if not path.is_file():
        raise _fail(
            "%s 不存在：%s" % (what, path),
            "NF-CWB-003",
            fix="用 nf combine workbench list 查看已有 id/--root 数据根",
            path=str(path),
        )
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise _fail(
            ("%s 不是合法 JSON：%s（%s）" % (what, path, exc)) + _RAISE_GUIDE,
            "NF-CWB-001",
            fix="文件损坏：从 revisions/ 或备份恢复；不要改名冒充好文件",
            path=str(path),
        ) from exc
    if not isinstance(doc, dict):
        raise _fail(
            ("%s 顶层不是 JSON object：%s" % (what, path)) + _RAISE_GUIDE,
            "NF-CWB-001",
            path=str(path),
        )
    return doc


def _load_wb_doc(root: Optional[Any], wb_id: str, revision: Optional[int] = None) -> Dict[str, Any]:
    _check_id(wb_id)
    if revision is not None:
        try:
            rev = int(revision)
        except (TypeError, ValueError) as exc:
            raise _fail(
                "revision 必须是正整数：%r" % (revision,), "NF-CWB-010", path="$.revision"
            ) from exc
        if rev < 1:
            raise _fail("revision 必须是正整数：%r" % (revision,), "NF-CWB-010", path="$.revision")
        path = _rev_path(root, wb_id, rev)
        if not path.is_file():
            raise _fail(
                ("工作台 %s 没有 revision %d 的快照：%s" % (wb_id, rev, path)) + _RAISE_GUIDE,
                "NF-CWB-010",
                fix="只有被新 revision 取代的旧 revision 才有快照；当前 revision 用 show 不带 --revision",
                path=str(path),
            )
        doc = _read_json_file(path, "工作台旧 revision")
        what = "工作台 %s@r%d" % (wb_id, rev)
    else:
        path = _wb_path(root, wb_id)
        if not path.is_file():
            raise _fail(
                "工作台不存在：%s（%s）" % (wb_id, path),
                "NF-CWB-003",
                fix="用 nf combine workbench list 查看已有 id；检查 --root 数据根",
                path=str(path),
            )
        doc = _read_json_file(path, "工作台")
        what = "工作台 %s" % wb_id
    if doc.get("id") != wb_id:
        raise _fail(
            ("%s 的 id 字段（%r）与文件名不一致" % (what, doc.get("id"))) + _RAISE_GUIDE,
            "NF-CWB-001",
            path="$.id",
        )
    _assert_schema("nf-combo-workbench", doc, what)
    _check_consistency(doc, what)
    if revision is not None and int(doc.get("revision") or 0) != int(revision):
        raise _fail(
            "旧 revision 快照的 revision 字段（%s）与请求 %s 不一致"
            % (doc.get("revision"), revision),
            "NF-CWB-010",
            path="$.revision",
        )
    return doc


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
    return {
        "fresh": reason == "",
        "reason": reason,
        "stored_combo_digest": stored_combo,
        "current_combo_digest": fresh_combo,
        "stored_legal": stored_legal,
        "current_legal": fresh_legal,
        "current_gaps": copy.deepcopy(fresh["result"]["gaps"]) if reason else [],
    }


def _require_fresh(repo: Path, doc: Dict[str, Any], action: str) -> None:
    fr = _freshness(repo, doc)
    if not fr["fresh"]:
        raise _fail(
            "工作台结果已陈旧（%s）：stored=%s current=%s，不能拿旧结果%s"
            % (fr["reason"], fr["stored_combo_digest"], fr["current_combo_digest"], action),
            "NF-CWB-005",
            fix="先 nf combine workbench edit <id> --expected-revision %s --confirm 重新求解并保存新 revision"
            % doc.get("revision"),
            path="$.result",
            result={"freshness": fr},
        )
    if not bool((doc.get("result") or {}).get("legal")):
        gaps = (doc.get("result") or {}).get("gaps") or []
        brief = "；".join("%s@%s" % (g.get("kind"), g.get("target")) for g in gaps[:6])
        raise _fail(
            "组合非法（state=%s），不能%s；缺口 %d 条：%s"
            % (doc.get("state"), action, len(gaps), brief),
            "NF-CWB-004",
            fix="按 result.gaps 的 fix 逐条修复选择（unknown_pack/依赖/事件/契约/资产等），重新 save 后再试",
            path="$.result.gaps",
            result={"gaps": gaps},
        )


def load_workbench(
    root: Optional[Any], repo: Optional[Any], wb_id: str, *, revision: Optional[int] = None
) -> Dict[str, Any]:
    """只读原样加载（persisted state，不做 freshness 改写）。"""
    rt = _root_path(root)
    doc = _load_wb_doc(rt, wb_id, revision)
    return doc


def show_workbench(
    root: Optional[Any], repo: Optional[Any], wb_id: str, *, revision: Optional[int] = None
) -> Dict[str, Any]:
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
                rows.append(
                    {
                        "id": wb_id,
                        "name": doc.get("name"),
                        "revision": doc.get("revision"),
                        "state": doc.get("state"),
                        "legal": bool((doc.get("result") or {}).get("legal")),
                        "selection_digest": doc.get("selection_digest"),
                        "combo_digest": (doc.get("result") or {}).get("combo_digest"),
                        "updated_at": doc.get("updated_at"),
                        "path": f.relative_to(rt).as_posix(),
                    }
                )
            except Exception as exc:  # noqa: BLE001
                err = exc if isinstance(exc, WorkbenchError) else None
                invalid.append(
                    {
                        "file": f.relative_to(rt).as_posix(),
                        "error": {
                            "code": err.code if err else "NF-CWB-001",
                            "message": err.message if err else str(exc),
                        },
                    }
                )
    rows.sort(key=lambda r: r["id"])
    return {
        "schema": LIST_SCHEMA,
        "root": str(rt),
        "count": len(rows),
        "workbenches": rows,
        "invalid": invalid,
    }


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
        packs.append(
            {
                "name": pname,
                "pipeline": pr.get("pipeline") or "",
                "modules": sorted(pr.get("modules") or []),
                "module_count": len(pr.get("modules") or []),
                "assets": sorted("%s:%s" % (pname, a.get("key")) for a in pr.get("assets") or []),
                "layers": {k: sorted(v) for k, v in sorted((pr.get("layers") or {}).items())},
                "references": len(pr.get("references") or []),
            }
        )
        for rec in pr.get("module_recs") or []:
            modules.append(
                {
                    "id": str(rec.get("id") or ""),
                    "pack": str(rec.get("pack") or pname),
                    "layer": str(rec.get("layer") or ""),
                    "stem": str(rec.get("stem") or ""),
                }
            )
        for a in pr.get("assets") or []:
            assets.append(
                {
                    "spec": "%s:%s" % (pname, a.get("key")),
                    "pack": pname,
                    "key": str(a.get("key") or ""),
                    "module": str(a.get("module") or ""),
                    "file": str(a.get("file") or ""),
                }
            )
    modules.sort(key=lambda m: (m["id"], m["pack"]))
    assets.sort(key=lambda a: a["spec"])
    q = (query or "").strip().lower()
    if q:
        packs = [p for p in packs if q in p["name"].lower()]
        modules = [m for m in modules if q in m["id"].lower() or q in m["pack"].lower()]
        assets = [a for a in assets if q in a["spec"].lower()]
    return {
        "schema": CATALOG_SCHEMA,
        "root": str(rp),
        "counts": {"packs": len(packs), "modules": len(modules), "assets": len(assets)},
        "packs": packs,
        "modules": modules,
        "assets": assets,
    }


def solve(
    repo: Optional[Any],
    *,
    root: Optional[Any] = None,
    wb_id: Optional[str] = None,
    revision: Optional[int] = None,
    selection: Optional[Any] = None,
    at: Optional[str] = None,
) -> Dict[str, Any]:
    """只读求解：给 id（取保存的 selection）或直接给 selection；不写任何文件。"""
    if wb_id:
        rt = _root_path(root)
        doc = _load_wb_doc(rt, wb_id, revision)
        sel_in = doc["selection"]
        wb_rev: Optional[int] = int(doc.get("revision") or 0)
        wb_name = str(doc.get("name") or "")
    else:
        if selection is None:
            raise _fail(
                "solve 需要 --id 或 --packs/--modules/--assets 之一",
                "NF-CWB-011",
                fix="给工作台 id，或直接给选择数组",
                path="$",
            )
        sel_in = selection
        wb_rev = None
        wb_name = ""
    rp = _repo_path(repo)
    proj = project(rp, sel_in)
    legal = bool(proj["result"]["legal"])
    out: Dict[str, Any] = {
        "schema": SOLVE_SCHEMA,
        "workbench_id": wb_id or None,
        "workbench_name": wb_name,
        "revision": wb_rev,
        "selection": proj["selection"],
        "selection_digest": proj["selection_digest"],
        "result": proj["result"],
        "derived_from": proj["derived_from"],
        "legal": legal,
        "state": "solved" if legal else "blocked",
        "solved_at": _now(at),
    }
    return out


_SCHEMA_CACHE: Dict[str, Any] = {}
_VALIDATED_OK_CACHE: Dict[str, bool] = {}
_VALIDATED_OK_CACHE_MAX = 16

#: 统一修复指引后缀（2026-12-31 门禁收口：纯度为 R4 要求 raise 消息带可执行指引）
_RAISE_GUIDE = "（修复指引：按报错说明修正输入或环境后重试）"
