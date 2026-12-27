"""V6-09 装配参数 CLI：order params show / set / diff；以及 order 命令用的 schema 校验 helper。"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .. import core
from ..errors import AppError
from .common import Outcome, now_iso


def _find_recipe(root: Path, recipe_ref: Any) -> dict | None:
    """按 order.recipe.id 在 <root>/recipes/*.json 找 recipe（有 parameter_schema 的契约源）。"""
    if not isinstance(recipe_ref, dict):
        return None
    rid = recipe_ref.get("id")
    if not isinstance(rid, str) or not rid:
        return None
    rdir = root / "recipes"
    if not rdir.is_dir():
        return None
    fallback = None
    for p in sorted(rdir.glob("*.json")):
        try:
            doc = json.loads(p.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            continue
        if isinstance(doc, dict) and doc.get("id") == rid:
            if doc.get("version") == recipe_ref.get("version"):
                return doc
            fallback = fallback or doc
    return fallback


def _schema_of(recipe: dict | None) -> dict | None:
    if not isinstance(recipe, dict):
        return None
    s = recipe.get("parameter_schema")
    return s if isinstance(s, dict) else None


def order_param_check(root: Path, doc: dict) -> dict | None:
    """按 recipe.parameter_schema 校验 order.parameters → nf-param-check/1，或 None（无 schema 不适用）。"""
    recipe = _find_recipe(root, doc.get("recipe"))
    schema = _schema_of(recipe)
    if schema is None:
        return None
    chk = core.call_ok("param-validate", {"schema": schema, "values": doc.get("parameters") or {}})
    exp = doc.get("parameter_schema_digest")
    if isinstance(exp, str) and exp and exp != chk.get("schema_digest"):
        chk["ok"] = False
        chk.setdefault("issues", []).append({
            "code": "NF-PARAM-010",
            "path": "$.parameter_schema_digest",
            "message": "参数 schema 已变（stale）：order 记录的 schema_digest 与当前 recipe.parameter_schema 不符",
            "fix": "重新确认参数并按新 schema 校验（order params set）；旧值不静默重写",
        })
        chk["parameters_digest"] = None
    return chk


def order_param_table(root: Path, doc: dict) -> dict | None:
    recipe = _find_recipe(root, doc.get("recipe"))
    if recipe is None:
        return None
    return core.call_ok("param-table", {"recipe": recipe})


def _raise_first(chk: dict, doc: dict) -> None:
    first = (chk.get("issues") or [{}])[0]
    raise AppError(
        first.get("code") or "NF-PARAM-001",
        message=first.get("message"),
        fix=first.get("fix"),
        path=first.get("path"),
        result={"schema": "nf-param-check/1", "order_id": doc.get("id"), **chk},
    )


def require_order_params(root: Path, doc: dict) -> dict | None:
    chk = order_param_check(root, doc)
    if chk is not None and not chk.get("ok"):
        _raise_first(chk, doc)
    return chk


def require_parameters_value(root: Path, recipe_ref: Any, values: Any) -> dict | None:
    """给待写入的 parameters 值做同一 schema 校验（order edit 的 parameters 补丁用）。"""
    schema = _schema_of(_find_recipe(root, recipe_ref))
    if schema is None:
        return None
    chk = core.call_ok("param-validate", {"schema": schema, "values": values})
    if not chk.get("ok"):
        _raise_first(chk, {"id": (recipe_ref or {}).get("id") if isinstance(recipe_ref, dict) else None})
    return chk


def _human(res: dict) -> str:
    lines = [
        f"参数 {res.get('order_id')} · revision {res.get('revision')} · state {res.get('state')}"
        f" · has_schema={res.get('has_schema')}",
        f"parameters_digest: {res.get('parameters_digest')} · schema_digest: {res.get('schema_digest')}",
        "effective: " + json.dumps(res.get("effective") or {}, ensure_ascii=False, sort_keys=True),
    ]
    if res.get("defaulted"):
        lines.append("defaulted: " + ", ".join(res["defaulted"]))
    if res.get("overridden"):
        lines.append("overridden: " + ", ".join(res["overridden"]))
    for i in res.get("issues") or []:
        lines.append(f"  issue {i.get('code')} · {i.get('path')} · {i.get('message')} · fix: {i.get('fix')}")
    return "\n".join(lines)


def cmd_params_show(args) -> Outcome:
    from . import order_cmd

    root = order_cmd._root(args)
    path = order_cmd._order_path(root, args.order_id)
    doc, _ = order_cmd._load_order(path)
    chk = order_param_check(root, doc)
    table = order_param_table(root, doc)
    params = doc.get("parameters") or {}
    res: dict[str, Any] = {
        "schema": "nf-order-params/1",
        "order_id": doc.get("id"),
        "revision": doc.get("revision"),
        "state": doc.get("state"),
        "has_schema": chk is not None,
        "parameters": params,
        "effective": (chk or {}).get("effective", params),
        "defaulted": (chk or {}).get("defaulted", []),
        "overridden": (chk or {}).get("overridden", sorted(params.keys())),
        "parameters_digest": (chk or {}).get("parameters_digest"),
        "schema_digest": (chk or {}).get("schema_digest"),
        "issues": (chk or {}).get("issues", []),
        "ok": (chk or {}).get("ok", None),
        "table": table,
    }
    return Outcome(result=res, human=_human(res))


def _parse_value(raw: str) -> Any:
    try:
        return json.loads(raw)
    except Exception:  # noqa: BLE001
        return raw


def cmd_params_set(args) -> Outcome:
    from . import order_cmd

    root = order_cmd._root(args)

    def _prepare(doc: dict) -> dict[str, Any]:
        # 全部读取/计算都在 _mutate 的订单锁内、基于锁内刚读到的最新 doc：
        # 不能先锁外读 parameters 再拼「完整 parameters 补丁」，否则并发 params set 会丢更新。
        if doc.get("state") != "draft":
            raise AppError("NF-ORD-002", message=f"state={doc.get('state')} 不允许改参数；released 后先 revise 产生新 revision",
                           fix="先 order revise，再 params set", path="$.state")
        cur = doc.get("parameters") or {}
        new = dict(cur) if isinstance(cur, dict) else {}
        f = getattr(args, "file", None)
        if f:
            try:
                data = json.loads(Path(f).read_text(encoding="utf-8"))
            except Exception as exc:  # noqa: BLE001
                raise AppError("NF-E-002", message=f"参数文件不是合法 JSON: {exc}", fix="传 JSON object 文件", path=f) from exc
            if not isinstance(data, dict):
                raise AppError("NF-PARAM-009", message="参数文件顶层必须是 JSON object", fix="传 {\"name\": value}")
            new = dict(data)
        for pair in getattr(args, "set_pairs", None) or []:
            k, sep, v = pair.partition("=")
            if not sep or not k:
                raise AppError("NF-E-003", message=f"--set 需要 KEY=VALUE：{pair}", fix="例：--set max_words=1500（VALUE 先按 JSON 解析，否则字符串）")
            new[k] = _parse_value(v)
        recipe = _find_recipe(root, doc.get("recipe"))
        schema = _schema_of(recipe)
        patch: dict[str, Any] = {"parameters": new}
        if schema is not None:
            chk = core.call_ok("param-validate", {"schema": schema, "values": new})
            if not chk.get("ok"):
                _raise_first(chk, doc)
            patch["parameter_schema_digest"] = chk.get("schema_digest")
        extra: dict[str, Any] = {"patch": patch, "at": getattr(args, "at", None) or now_iso(),
                                 "actor": getattr(args, "actor", "user") or "user"}
        if getattr(args, "expected_revision", None) is not None:
            extra["expected_revision"] = args.expected_revision
        if getattr(args, "expected_digest", None) is not None:
            extra["expected_digest"] = args.expected_digest
        return extra

    res = order_cmd._mutate(root, args.order_id, "order-edit", {}, prepare=_prepare)
    return Outcome(result=res, human=order_cmd._human(res))


def _load_for_diff(root: Path, order_id: str, revision: int | None) -> dict:
    from . import order_cmd

    if revision is not None:
        path = order_cmd._revision_path(root, order_id, revision)
    else:
        path = order_cmd._order_path(root, order_id)
    doc, _ = order_cmd._load_order(path)
    return doc


def cmd_params_diff(args) -> Outcome:
    from . import order_cmd

    root = order_cmd._root(args)
    left_doc = _load_for_diff(root, args.left, getattr(args, "left_revision", None))
    right_id = getattr(args, "right", None) or args.left
    right_doc = _load_for_diff(root, right_id, getattr(args, "right_revision", None))
    lc = order_param_check(root, left_doc)
    rc = order_param_check(root, right_doc)
    l_eff = (lc or {}).get("effective", left_doc.get("parameters") or {})
    r_eff = (rc or {}).get("effective", right_doc.get("parameters") or {})
    diff = core.call_ok("param-diff", {
        "left": l_eff, "right": r_eff,
        "left_defaulted": (lc or {}).get("defaulted", []),
        "right_defaulted": (rc or {}).get("defaulted", []),
    })
    out = {
        "schema": "nf-order-param-diff/1",
        "left": {"order_id": left_doc.get("id"), "revision": left_doc.get("revision"),
                 "parameters_digest": (lc or {}).get("parameters_digest") or diff.get("left_digest"),
                 "effective": l_eff, "defaulted": (lc or {}).get("defaulted", [])},
        "right": {"order_id": right_doc.get("id"), "revision": right_doc.get("revision"),
                  "parameters_digest": (rc or {}).get("parameters_digest") or diff.get("right_digest"),
                  "effective": r_eff, "defaulted": (rc or {}).get("defaulted", [])},
        "diff": diff,
    }
    lines = [f"参数差异 {out['left']['order_id']}@{out['left']['revision']} → {out['right']['order_id']}@{out['right']['revision']}"
             f" · same={diff.get('same')}"]
    for c in diff.get("changes") or []:
        lines.append(f"  {c.get('name')} [{c.get('kind')}] {c.get('old_source')}:{c.get('old')} → {c.get('new_source')}:{c.get('new')}")
    return Outcome(result=out, human="\n".join(lines))
