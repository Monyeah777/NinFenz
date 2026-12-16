"""V6-07 对象地址 CLI：address resolve / alias-add / index（只读 resolver + 只增 alias 表）。"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from .. import core
from ..canonical import digest as canonical_digest
from ..errors import AppError
from ..io_utils import ensure_dir, read_json, write_json_atomic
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


def _read_opt(path: Path) -> Any | None:
    if not path.is_file():
        return None
    try:
        return read_json(path)
    except Exception:
        return None


def _order_entry(doc: Any) -> dict | None:
    if not isinstance(doc, dict) or doc.get("schema") != "nf-production-order/1":
        return None
    try:
        d = canonical_digest(doc)
    except Exception:
        d = ""
    return {
        "id": doc.get("id"),
        "revision": doc.get("revision", 1),
        "title": doc.get("title", ""),
        "state": doc.get("state", ""),
        "canonical_digest": d,
        "slots": [i.get("slot") for i in (doc.get("inputs") or []) if isinstance(i, dict)],
    }


def build_store(root: Path) -> dict:
    """数据根 → address-resolve 的只读 store 快照。

    - orders: <root>/orders/*.json（nf-production-order/1）
    - revisions: <root>/orders/revisions/<id>/rN.json（旧 revision 快照）
    - runs: <root>/runs/**/run.json（order_ref.order_id/revision + run_dir 尾段 run_key）
    - documents/modules/assets/forbidden: 可选 <root>/address-store.json（读时快照）
    - aliases: <root>/address-aliases.json（append-only 别名表）
    """
    store: dict[str, Any] = {
        "orders": [], "revisions": [], "runs": [], "documents": [], "modules": [],
        "assets": [], "aliases": [], "forbidden": [],
    }
    orders_dir = root / "orders"
    if orders_dir.is_dir():
        for p in sorted(orders_dir.glob("*.json")):
            try:
                doc = read_json(p)
            except Exception:
                continue
            e = _order_entry(doc)
            if e is not None:
                store["orders"].append(e)
        rev_dir = orders_dir / "revisions"
        if rev_dir.is_dir():
            for p in sorted(rev_dir.glob("*/r*.json")):
                try:
                    doc = read_json(p)
                except Exception:
                    continue
                e = _order_entry(doc)
                if e is not None:
                    store["revisions"].append(e)

    runs_dir = root / "runs"
    if runs_dir.is_dir():
        for p in sorted(runs_dir.glob("**/run.json")):
            try:
                st = read_json(p)
            except Exception:
                continue
            if not isinstance(st, dict) or st.get("schema") != "nf-run/1":
                continue
            oref = st.get("order_ref") if isinstance(st.get("order_ref"), dict) else {}
            oid = oref.get("order_id")
            if not isinstance(oid, str) or not oid:
                continue
            try:
                rel = p.parent.relative_to(root).as_posix()
            except ValueError:
                rel = p.parent.name
            store["runs"].append({
                "order_id": oid,
                "revision": oref.get("revision"),
                "run_key": p.parent.name,
                "run_dir": rel,
                "run_id": st.get("run_id"),
                "plan_digest": st.get("plan_digest"),
                "status": st.get("status"),
                "canonical_digest": canonical_digest(st),
            })

    extra = _read_opt(root / "address-store.json")
    if isinstance(extra, dict):
        for key in ("documents", "modules", "assets", "forbidden"):
            v = extra.get(key)
            if isinstance(v, list):
                store[key] = v

    al = _read_opt(root / "address-aliases.json")
    if isinstance(al, list):
        store["aliases"] = al
    elif isinstance(al, dict) and isinstance(al.get("aliases"), list):
        store["aliases"] = al["aliases"]
    return store


def _human(r: dict) -> str:
    st = r.get("state")
    lines = [f"地址 {r.get('address')} → {st} · kind={r.get('kind')} id={r.get('id')} code={r.get('code') or '-'}"]
    if st in ("resolved", "moved") and isinstance(r.get("object"), dict):
        o = r["object"]
        lines.append(
            "对象: kind={} id={} revision={} digest={}".format(
                o.get("kind"), o.get("id"), o.get("revision", "-"),
                str(o.get("canonical_digest") or "-")[:16],
            )
        )
    if r.get("successor"):
        lines.append(f"successor: {r.get('successor')}")
    if r.get("message"):
        lines.append(f"说明: {r.get('message')}")
    if r.get("fix"):
        lines.append(f"修复: {r.get('fix')}")
    return "\n".join(lines)


def resolve_for_store(root: Path, address: str) -> dict:
    return core.call_ok("address-resolve", {"address": address, "store": build_store(root)})


def cmd_address_resolve(args) -> Outcome:
    root = _root(args)
    res = resolve_for_store(root, args.address)
    return Outcome(result=res, human=_human(res))


def cmd_address_alias_add(args) -> Outcome:
    root = _root(args)
    aliases_path = root / "address-aliases.json"
    cur = _read_opt(aliases_path)
    aliases = cur if isinstance(cur, list) else (cur.get("aliases") if isinstance(cur, dict) else []) or []
    alias = {
        "from": args.from_address,
        "to": args.to_address,
        "reason": getattr(args, "reason", None) or "identity moved",
        "at": getattr(args, "at", None) or now_iso(),
        "by": getattr(args, "by", None) or "user",
    }
    out = core.call_ok("address-alias-add", {"aliases": aliases, "alias": alias, "store": build_store(root)})
    ensure_dir(root)
    write_json_atomic(aliases_path, {"schema": "nf-address-alias-table/1", "aliases": out.get("aliases") or []}, canonical=True)
    human = f"已登记 alias：{alias['from']} → {alias['to']}（append-only；旧地址永久 moved）"
    return Outcome(result=out, human=human)


def cmd_address_index(args) -> Outcome:
    root = _root(args)
    out = core.call_ok("address-index", {"store": build_store(root)})
    return Outcome(result=out, human=f"address index: {out.get('count')} 个地址 · digest {out.get('digest')}")
