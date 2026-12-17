"""V6-08 做法卡 CLI：recipe card（只读派生）与 recipe start（走 order-new 建 draft，不 release/run）。"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from .. import core
from ..canonical import digest as canonical_digest
from ..errors import AppError
from ..io_utils import read_json, write_json_atomic
from .common import Outcome, now_iso


def _root(args) -> Path:
    explicit = getattr(args, "root", None)
    if explicit:
        return Path(explicit).expanduser().resolve()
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


def _read_json_arg(path: str | None, what: str) -> Any:
    if not path:
        return None
    p = Path(path)
    if not p.is_file():
        raise AppError("NF-CARD-008", message=f"{what} 文件不存在: {path}", fix="检查路径是否正确", path=str(p))
    try:
        return read_json(p)
    except Exception as exc:  # noqa: BLE001
        raise AppError("NF-E-002", message=f"{what} 不是合法 JSON: {exc}", fix="检查 JSON 语法", path=str(p)) from exc


def load_recipe(root: Path, arg: str) -> tuple[dict, dict | None]:
    """参数可以是 recipe JSON 文件路径，或数据根 <root>/recipes/*.json 里的 id。"""
    p = Path(arg)
    if p.is_file():
        doc = read_json(p)
        if not isinstance(doc, dict):
            raise AppError("NF-E-002", message="recipe 顶层必须是 JSON object", path=str(p))
        return doc, {"path": str(p)}
    rdir = root / "recipes"
    if rdir.is_dir():
        for f in sorted(rdir.glob("*.json")):
            try:
                doc = read_json(f)
            except Exception:  # noqa: BLE001
                continue
            if isinstance(doc, dict) and doc.get("id") == arg:
                return doc, {"path": str(f)}
    raise AppError("NF-CARD-008", message=f"recipe 不存在: {arg}（既不是文件，也不在 {rdir}）",
                   fix="传 recipe.json 路径，或把 recipe 放进 <root>/recipes/ 后用 id")


def build_card_req(recipe: dict, *, spec: Any = None, graph: Any = None, runs: Any = None,
                   example: Any = None, example_results: Any = None, owner: Any = None,
                   now: str | None = None, expected_source_digest: str | None = None) -> dict:
    req: dict[str, Any] = {"recipe": recipe}
    for k, v in (("spec", spec), ("graph", graph), ("runs", runs), ("example", example),
                 ("example_results", example_results), ("owner", owner)):
        if v is not None:
            req[k] = v
    req["now"] = now or now_iso()
    if expected_source_digest:
        req["expected_source_digest"] = expected_source_digest
    return req


def _find_ref_doc(root: Path, subdir: str, ref: Any) -> Any:
    """按 recipe.refs.<key> 的 id+digest 在 <root>/<subdir>/*.json 里找解析源（V6-11 新做法入库后可查）。"""
    if not isinstance(ref, dict) or not ref.get("id"):
        return None
    d = root / subdir
    if not d.is_dir():
        return None
    for f in sorted(d.glob("*.json")):
        try:
            doc = read_json(f)
        except Exception:  # noqa: BLE001
            continue
        if not isinstance(doc, dict) or doc.get("id") != ref.get("id"):
            continue
        if ref.get("digest") and canonical_digest(doc) != ref.get("digest"):
            continue
        return doc
    return None


def card_for_args(args) -> dict:
    root = _root(args)
    recipe, _origin = load_recipe(root, args.recipe)
    spec = _read_json_arg(getattr(args, "spec", None), "spec")
    graph = _read_json_arg(getattr(args, "graph", None), "graph")
    refs = recipe.get("refs") if isinstance(recipe.get("refs"), dict) else {}
    if spec is None:
        spec = _find_ref_doc(root, "specs", refs.get("spec"))
    if graph is None:
        graph = _find_ref_doc(root, "graphs", refs.get("graph"))
    runs = _read_json_arg(getattr(args, "runs", None), "runs")
    example = _read_json_arg(getattr(args, "example", None), "example")
    example_results = _read_json_arg(getattr(args, "example_results", None), "example_results")
    if example is None and example_results is None and recipe.get("id"):
        ev = root / "recipe-examples" / f"{recipe.get('id')}.json"
        if ev.is_file():
            try:
                ev_doc = read_json(ev)
            except Exception:  # noqa: BLE001
                ev_doc = None
            if isinstance(ev_doc, dict):
                example = ev_doc.get("example") if isinstance(ev_doc.get("example"), dict) else None
                example_results = ev_doc.get("example_results") if isinstance(ev_doc.get("example_results"), list) else None
    return core.call_ok("recipe-card", build_card_req(
        recipe,
        spec=spec,
        graph=graph,
        runs=runs,
        example=example,
        example_results=example_results,
        owner=_read_json_arg(getattr(args, "owner", None), "owner"),
        now=getattr(args, "now", None),
        expected_source_digest=getattr(args, "expected_source_digest", None),
    ))


def _human(card: dict) -> str:
    lines = [
        f"做法卡 {card.get('card_id')} · {card.get('title')} {card.get('recipe_ref', {}).get('version', '')}",
        f"status={card.get('status')} runnable={card.get('runnable')} · source_digest={card.get('source_digest')}",
        f"card_digest={card.get('card_digest')}",
        f"purpose: {card.get('purpose')}（from {card.get('purpose_from')}）",
    ]
    for i in card.get("inputs") or []:
        req = "必填" if i.get("required") else "可选"
        ex = " · example" if i.get("example") else ""
        lines.append(f"  input {i.get('slot')} · {i.get('name')} · {i.get('kind')} · {req} · from {i.get('from')}{ex}")
    for o in card.get("outputs") or []:
        lines.append(f"  output {o.get('label')}（{o.get('form')}）")
    for g in card.get("gates") or []:
        lines.append(f"  gate {g.get('step')} · block_on={g.get('block_on')} · {g.get('prompt')}")
    exm = card.get("example") or {}
    lines.append(f"  example: {exm.get('name') or '（无）'} · last_result={exm.get('last_result')} · expected={exm.get('expected_output_digest')}")
    lines.append(f"  cost_hint: {card.get('cost_hint', {}).get('basis')} · {card.get('cost_hint', {}).get('note')}")
    sg = card.get("signals") or {}
    lines.append(f"  signals({sg.get('window')}): runs={sg.get('runs')} latency p50={sg.get('latency', {}).get('p50_ms')} p95={sg.get('latency', {}).get('p95_ms')} errors={sg.get('errors', {}).get('rate')}")
    for gp in card.get("gaps") or []:
        lines.append(f"  gap {gp.get('code')} · {gp.get('path')} · {gp.get('message')} · fix: {gp.get('fix')}")
    return "\n".join(lines)


def cmd_recipe_card(args) -> Outcome:
    card = card_for_args(args)
    return Outcome(result=card, human=_human(card))


def cmd_recipe_start(args) -> Outcome:
    """「跑这个」正门：recipe → order-new 建 draft（不 release/run，缺输入留给 can-build 说）。"""
    root = _root(args)
    recipe, _origin = load_recipe(root, args.recipe)
    from . import order_cmd

    spec = _read_json_arg(getattr(args, "spec", None), "spec")
    recipe_digest = canonical_digest(recipe)
    form = recipe.get("form") or "longform"
    patch: dict[str, Any] = {
        "recipe": {"id": recipe.get("id"), "version": recipe.get("version"), "digest": recipe_digest},
        "targets": [{"form": form, "format": "md", "profile": "default", "required": True}],
    }
    if isinstance(spec, dict) and isinstance(spec.get("slots"), list):
        inputs = []
        for s in spec["slots"]:
            if not isinstance(s, dict) or not s.get("id"):
                continue
            k = str(s.get("kind") or "text")
            if k not in ("file", "text", "dataset", "url"):
                k = "text"
            inputs.append({"slot": str(s["id"]), "uri": None, "digest": None, "kind": k})
        if inputs:
            patch["inputs"] = inputs
    order_id = getattr(args, "order_id", None) or order_cmd._new_order_id(root)
    order_cmd._check_id(order_id)
    orders_dir = order_cmd._orders_dir(root)
    order_cmd.ensure_dir(orders_dir)
    path = orders_dir / f"{order_id}.json"
    with order_cmd._locked(orders_dir, order_id):
        if path.exists():
            raise AppError("NF-ORD-009", message=f"生产单已存在: {path}", fix="换一个 --id", path=str(path))
        req = {"id": order_id, "title": getattr(args, "title", None) or recipe.get("title") or recipe.get("id"),
               "at": getattr(args, "at", None) or now_iso(), "actor": getattr(args, "actor", "user") or "user",
               "patch": patch, "root": str(root)}
        # V6-29：--form 走注册表选择；未给（旧调用方）显式 legacy 兼容（recipe.form enum 不是交付形态注册表）。
        df_id = getattr(args, "delivery_form", None)
        if df_id:
            df: dict[str, Any] = {"id": df_id}
            if getattr(args, "form_version", None):
                df["version"] = args.form_version
            req["delivery_form"] = df
        else:
            req["legacy"] = True
        result = core.call_ok("order-new", req)
        write_json_atomic(path, result["order"], canonical=True)
        result["path"] = str(path)
    res = {"schema": "nf-recipe-start/1", "order": result["order"], "path": str(path),
           "recipe_card_digest": None, "from_recipe": {"id": recipe.get("id"), "version": recipe.get("version"),
                                                        "digest": recipe_digest}}
    human = "\n".join([
        f"已按做法 {'@'.join(str(x) for x in [recipe.get('id'), recipe.get('version')])} 建出 draft 生产单 {order_id}",
        f"path: {path}",
        "state=draft：未 release、未 run（下一步：order edit 绑输入/digest → release → can-build → dry-run → run）",
    ])
    return Outcome(result=res, human=human)
