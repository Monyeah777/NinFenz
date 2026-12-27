"""V6-31 长文→图文卡片 E2E：真实 nf-app-core + nf_app CLI。

覆盖 S1 schema/fixtures/校验；S2 规则化切片（封面/一卡一点/来源脚注）+ 每卡 source_refs/rationale + V6-29 cards form-check；
S3 per-card tweak/reset 保源 + source 改版 outdated → reproject 只 changed + history + card-diff（added/removed/changed/unchanged）；
S4 CLI/registry/consent/Studio 静态；S5 坏 rule/无源/重复/上限/坏 source 零写入/权限/并发/性能/14 道。
不使用 mock；读操作不改 bytes；写操作无 confirm 零写入。"""

from __future__ import annotations

import concurrent.futures
import copy
import hashlib
import json
import shutil
import subprocess
import time
from pathlib import Path

import jsonschema
import pytest

import perf_gate

from conftest import REPO, run_cli_inprocess as run_cli

AT = "2026-12-17T15:00:00+08:00"
AT2 = "2026-12-17T15:10:00+08:00"
AT3 = "2026-12-17T15:20:00+08:00"
AT4 = "2026-12-17T15:30:00+08:00"
AT5 = "2026-12-17T15:40:00+08:00"
SCHEMA_DIR = REPO / "app" / "schema"
VALID_DIR = REPO / "app" / "fixtures" / "schema" / "valid"
INVALID_DIR = REPO / "app" / "fixtures" / "schema" / "invalid"
CSV1 = "region,amount,qty\neast,50,5\nwest,70,7\nnorth,20,2\n"
BASE_POINTS = [
    ("成本下降", "采用批处理后，单件处理成本下降 32%。"),
    ("质量提升", "返工率从 8% 降到 2%。"),
    ("交付更快", "交付周期缩短到 3 天。"),
]
STMT2_NEW = "返工率从 8% 降到 1%。"


# ------------------------------------------------------------------ helpers


def _canon(obj) -> str:
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _sha(obj_or_text) -> str:
    text = obj_or_text if isinstance(obj_or_text, str) else _canon(obj_or_text)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _jsonschema(name: str, doc) -> None:
    schema = json.loads((SCHEMA_DIR / f"{name}.schema.json").read_text(encoding="utf-8"))
    errs = sorted(jsonschema.Draft202012Validator(schema).iter_errors(doc), key=lambda e: list(e.absolute_path))
    assert errs == [], f"{name} schema 不合法: {[e.message for e in errs]}"


def _call(core: Path, op: str, req: dict) -> dict:
    data = json.dumps(req, ensure_ascii=False).encode("utf-8")
    p = subprocess.run([str(core), op, "--in", "-"], input=data, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=120, check=False)
    return json.loads(p.stdout.decode("utf-8"))


def _ok(core: Path, op: str, req: dict) -> dict:
    env = _call(core, op, req)
    assert env["exit"] == 0, env
    return env["result"]


def _err(core: Path, op: str, req: dict, code: str | None = None) -> dict:
    env = _call(core, op, req)
    assert env["exit"] != 0 and env["ok"] is False, env
    assert env["error"] and env["error"].get("message") and env["error"].get("fix"), env
    if code is not None:
        assert env["error"]["code"] == code, env
    return env


def _cli(*args: str, stdin: bytes | None = None):
    return run_cli("--json", *args, stdin=stdin)


def _cli_ok(*args: str, stdin: bytes | None = None) -> dict:
    env = _cli(*args, stdin=stdin).envelope()
    assert env["exit"] == 0, env
    return env["result"]


def _write(path: Path, obj) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8", newline="\n")
    return path


def _tree(root: Path) -> dict[str, bytes]:
    return {str(p.relative_to(root)).replace("\\", "/"): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()}


def _resign(deck: dict) -> dict:
    d = copy.deepcopy(deck)
    for k in ("deck_digest", "created_at", "updated_at", "by"):
        d.pop(k, None)
    deck["deck_digest"] = _sha(d)
    return deck


def _rule(rule_id: str = "one_point_cards_two", title: str = "一卡一点（上限 2）", max_cards: int = 2, version: str = "1.0.0") -> dict:
    r = {
        "schema": "nf-card-rule/1", "id": rule_id, "title": title, "version": version, "target_form": "cards",
        "cover": {"enabled": True, "from": "source.title"},
        "body": {"one_point_one_card": True, "source_kind": "point_unit", "max_cards": max_cards},
        "source_footnote": {"enabled": True, "position": "end"},
        "order": ["cover", "body", "sources"],
    }
    r["rule_digest"] = _sha(r)
    return r


def _mk_point(core: Path, root: Path, title: str, statement: str, at: str = AT) -> dict:
    name = f"evidence-{abs(hash(title)) % 100000}.md"
    src = root / name
    if not src.exists():
        src.write_text("证据摘录。\n", encoding="utf-8")
    digest = hashlib.sha256(src.read_bytes()).hexdigest()
    r = _ok(core, "point-create", {
        "root": str(root), "title": title, "statement": statement,
        "source": {"input_refs": [{"kind": "file", "id": name, "digest": digest, "locator": name}]},
        "confirm": True, "at": at, "by": "tester",
    })
    assert r["point"]["statement"] == statement
    return r["point"]


def _mk_graph(core: Path, root: Path, points: list[dict], title: str = "成本结论卡组",
              placement_order: list[int] | None = None, extra_sources: list[dict] | None = None,
              at: str = AT, forms: tuple[str, ...] = ("longform",)) -> dict:
    sources = [{"id": f"src_{i}", "kind": "point_unit", "ref": p["id"]} for i, p in enumerate(points)]
    sources.extend(extra_sources or [])
    order = placement_order if placement_order is not None else list(range(len(points)))
    placements = []
    for j, i in enumerate(order):
        for form in forms:
            unit = "body" if form == "longform" else "cards"
            path = f"body.paragraph[{j}]" if form == "longform" else f"cards[{j}].line"
            placements.append({"id": f"pl_{i}_{form}", "form": form, "unit_id": unit, "path": path, "source_id": f"src_{i}"})
    for extra in extra_sources or []:
        form = "longform"
        placements.append({"id": f"pl_{extra['id']}", "form": form, "unit_id": "body", "path": f"body.extra.{extra['id']}", "source_id": extra["id"]})
    op = _ok(core, "projection-create", {"root": str(root), "graph": {"title": title, "delivery_form_ids": list(forms), "sources": sources, "placements": placements}, "confirm": True, "at": at, "by": "tester"})
    return op


def _mk_number(core: Path, root: Path) -> str:
    contract = {
        "schema": "nf-dataset-contract/1", "id": "sales_contract", "title": "销售", "version": "1.0.0",
        "columns": [{"name": "region", "type": "string", "required": True}, {"name": "amount", "type": "number"}, {"name": "qty", "type": "integer", "required": True, "minimum": 1}],
        "primary_key": ["region"],
    }
    _ok(core, "dataset-contract-register", {"root": str(root), "contract": contract, "confirm": True, "at": AT, "by": "tester"})
    _ok(core, "dataset-import", {"root": str(root), "contract_id": "sales_contract", "text": CSV1, "format": "csv", "source_name": "sales.csv", "slot": "sales", "confirm": True, "at": AT, "by": "tester"})
    prec = {"decimals": 0, "scale": "decimal", "rounding": "half_up", "grouping": False}
    r1 = _ok(core, "number-save", {"root": str(root), "slot": "sales", "name": "total", "formula": {"op": "sum", "column": "amount", "precision": prec}, "confirm": True, "at": AT, "by": "tester"})
    assert r1["result"]["display"] == "140"
    return r1["id"]


def _setup(core: Path, root: Path, title: str = "成本结论卡组") -> dict:
    root.mkdir(parents=True, exist_ok=True)
    pts = [_mk_point(core, root, t, s) for t, s in BASE_POINTS]
    g = _mk_graph(core, root, pts, title=title)
    gid = g["graph_id"]
    op = _ok(core, "card-project", {"root": str(root), "graph_id": gid, "confirm": True, "at": AT, "by": "tester"})
    _jsonschema("nf-card-operation", op)
    assert op["action"] == "project" and op["already"] is False and op["ok"] is True
    return {"root": root, "pts": pts, "gid": gid, "graph": g["graph"], "op": op, "deck": op["deck"], "did": op["deck_id"],
            "digest": op["deck_digest"], "title": title}


def _show(core: Path, ctx: dict, **kw) -> dict:
    req = {"root": str(ctx["root"]), "id": ctx["did"]}
    req.update(kw)
    return _ok(core, "card-show", req)


def _edit_point(core: Path, ctx: dict, idx: int, statement: str, at: str = AT2) -> dict:
    shown = _show(core, ctx)
    c = [x for x in shown["deck"]["cards"] if x["role"] == "point"][idx]
    r = _ok(core, "point-edit", {"root": str(ctx["root"]), "id": c["source_refs"][0]["ref"], "if_match_digest": c["source_digest"], "statement": statement, "confirm": True, "at": at, "by": "tester"})
    return r["point"]


def _tweak(core: Path, ctx: dict, card_id: str, tweak: dict, at: str = AT2, **kw) -> dict:
    req = {"root": str(ctx["root"]), "id": ctx["did"], "card_id": card_id, "tweak": tweak, "confirm": True, "at": at, "by": "tester"}
    req.update(kw)
    return _ok(core, "card-tweak", req)


def _reproject(core: Path, ctx: dict, at: str = AT3, **kw) -> dict:
    req = {"root": str(ctx["root"]), "id": ctx["did"], "confirm": True, "at": at, "by": "tester"}
    req.update(kw)
    return _ok(core, "card-reproject", req)


def _deck_file(ctx: dict) -> Path:
    return ctx["root"] / "card-decks" / (ctx["did"] + ".json")


def _point_cards(deck: dict) -> list[dict]:
    return [c for c in deck["cards"] if c["role"] == "point"]


# ------------------------------------------------------------------ S1


def test_s1_schema_fixtures_and_validation(core, tmp_path) -> None:
    for stem in ("nf-card-rule", "nf-card-deck", "nf-card-diff", "nf-card-operation"):
        valid = list((VALID_DIR / stem).glob("*.json"))
        assert valid, stem
        for f in valid:
            _jsonschema(stem, json.loads(f.read_text(encoding="utf-8")))
        bad = list((INVALID_DIR / stem).glob("*.json"))
        assert len(bad) >= 2
        schema = json.loads((SCHEMA_DIR / f"{stem}.schema.json").read_text(encoding="utf-8"))
        for f in bad:
            assert list(jsonschema.Draft202012Validator(schema).iter_errors(json.loads(f.read_text(encoding="utf-8")))), f
    ctx = _setup(core, tmp_path / "root")
    deck = _show(core, ctx)["deck"]
    _jsonschema("nf-card-deck", deck)
    val = _ok(core, "card-validate", {"deck": deck, "root": str(ctx["root"])})
    assert val["valid"] is True and val["issues"] == [] and val["error_count"] == 0
    # deck_digest 可复算（去掉 deck_digest/created_at/updated_at/by）
    calc = copy.deepcopy(deck)
    for k in ("deck_digest", "created_at", "updated_at", "by"):
        calc.pop(k)
    assert _sha(calc) == deck["deck_digest"]
    # rule schema + digest + --validate
    rule = _ok(core, "card-rule-show", {"id": "one_point_cards", "root": str(ctx["root"])})["rule"]
    _jsonschema("nf-card-rule", rule)
    rcalc = copy.deepcopy(rule)
    rcalc.pop("rule_digest")
    assert _sha(rcalc) == rule["rule_digest"]
    rv = _ok(core, "card-rule-validate", {"rule": rule, "root": str(ctx["root"])})
    assert rv["valid"] is True and rv["rule_digest"] == rule["rule_digest"]
    # 非法 rule：缺 order / order 乱序 / cover.enabled=false / 一卡一点=false / rule_digest 被改 → issues 带 path/fix
    bad = copy.deepcopy(rule); bad.pop("order")
    v = _ok(core, "card-rule-validate", {"rule": bad, "root": str(ctx["root"])})
    assert v["valid"] is False and any(i["path"] == "$.order" and i["fix"] for i in v["issues"])
    bad = copy.deepcopy(rule); bad["order"] = ["cover", "sources", "body"]
    v = _ok(core, "card-rule-validate", {"rule": bad, "root": str(ctx["root"])})
    assert v["valid"] is False and any(i["code"] == "NF-CDR-004" and i["path"] == "$.order" and i["fix"] for i in v["issues"])
    bad = copy.deepcopy(rule); bad["cover"]["enabled"] = False
    v = _ok(core, "card-rule-validate", {"rule": bad, "root": str(ctx["root"])})
    assert v["valid"] is False and any(i["fix"] for i in v["issues"])
    bad = copy.deepcopy(rule); bad["body"]["one_point_one_card"] = False
    v = _ok(core, "card-rule-validate", {"rule": bad, "root": str(ctx["root"])})
    assert v["valid"] is False and any(i["code"] == "NF-CDR-004" for i in v["issues"])
    bad = copy.deepcopy(rule); bad["version"] = "9.9.9"
    v = _ok(core, "card-rule-validate", {"rule": bad, "root": str(ctx["root"])})
    assert v["valid"] is False and any(i["code"] == "NF-CDR-015" and i["path"] == "$.rule_digest" for i in v["issues"])
    # deck 语义负例（重签 deck_digest 绕过摘要检查，专测语义）：body 无 source_refs / 无 rationale / ordinal 乱 / 缺 cover origin
    d = copy.deepcopy(deck); d["cards"][1]["source_refs"] = []
    v = _ok(core, "card-validate", {"deck": _resign(d), "root": str(ctx["root"])})
    assert v["valid"] is False and any(i["path"] == "$.cards[1].source_refs" and i["fix"] for i in v["issues"])
    d = copy.deepcopy(deck); d["cards"][1]["rationale"]["why"] = "x"
    v = _ok(core, "card-validate", {"deck": _resign(d), "root": str(ctx["root"])})
    assert v["valid"] is True, "非空 why 合法；删空另有 schema minLength 负例"
    d = copy.deepcopy(deck); d["cards"][1]["rationale"]["why"] = ""
    v = _ok(core, "card-validate", {"deck": _resign(d), "root": str(ctx["root"])})
    assert v["valid"] is False and any("why" in i["path"] for i in v["issues"])
    d = copy.deepcopy(deck); d["cards"][1]["ordinal"] = 9
    v = _ok(core, "card-validate", {"deck": _resign(d), "root": str(ctx["root"])})
    assert v["valid"] is False and any(i["path"] == "$.cards[1].ordinal" for i in v["issues"])
    d = copy.deepcopy(deck); d["cards"][0]["source_refs"] = []
    v = _ok(core, "card-validate", {"deck": _resign(d), "root": str(ctx["root"])})
    assert v["valid"] is False and any(i["path"] == "$.cards[0].source_refs" for i in v["issues"])
    # 来源脚注卡缺 entries → issues
    d = copy.deepcopy(deck); d["cards"][-1].pop("entries", None)
    v = _ok(core, "card-validate", {"deck": _resign(d), "root": str(ctx["root"])})
    assert v["valid"] is False and any(i["path"] == "$.cards[4].entries" for i in v["issues"])
    # schema required 缺失（jsonschema 层）
    schema = json.loads((SCHEMA_DIR / "nf-card-deck.schema.json").read_text(encoding="utf-8"))
    d = copy.deepcopy(deck); d.pop("rule_digest")
    assert list(jsonschema.Draft202012Validator(schema).iter_errors(d))


# ------------------------------------------------------------------ S2


def test_s2_rule_cards_structure_explainability_and_form(core, tmp_path) -> None:
    root = tmp_path / "root"
    ctx = _setup(core, root)
    before_pts = _tree(root / "point-units")
    before_graphs = _tree(root / "projections")
    sh = _show(core, ctx)
    deck = sh["deck"]
    cards = deck["cards"]
    assert sh["state"] == "fresh" and sh["ready"] is True and sh["card_count"] == 5
    assert [c["role"] for c in cards] == ["cover", "point", "point", "point", "sources"]
    assert [c["ordinal"] for c in cards] == [0, 1, 2, 3, 4]
    assert [c["id"] for c in cards] == ["card_cover"] + ["card_" + p["id"] for p in ctx["pts"]] + ["card_sources"]
    # 封面：来源图 title + graph origin + rationale
    cover = cards[0]
    assert cover["title"] == "成本结论卡组" and cover["body"] is None
    assert cover["title"] != "采用批处理后，单件处理成本下降 32%。"
    assert cover["rationale"]["rule"] == "cover" and cover["rationale"]["basis"] == "source_graph.title" and cover["rationale"]["why"]
    assert len(cover["source_refs"]) == 1
    gr = cover["source_refs"][0]
    assert gr["kind"] == "projection_graph" and gr["source_id"] == ctx["gid"] and gr["ref"] == ctx["gid"]
    assert gr["digest"] == deck["source_graph"]["digest"] and gr["path"] == f"projections/{ctx['gid']}.json"
    assert cover["source_digest"] == deck["source_graph"]["digest"]
    # 一卡一点：标题/正文来自各自 point，恰 1 个 point source_ref（含 version/digest/path）
    for i, (c, pt) in enumerate(zip(cards[1:4], ctx["pts"])):
        assert c["role"] == "point" and c["id"] == "card_" + pt["id"]
        assert c["title"] == pt["title"] and c["body"] == pt["statement"]
        assert len(c["source_refs"]) == 1
        r = c["source_refs"][0]
        assert r["kind"] == "point_unit" and r["source_id"] == f"src_{i}" and r["ref"] == pt["id"] and r["point_id"] == pt["id"]
        assert r["version"] == pt["version"] == 1 and r["digest"] == pt["point_digest"] and r["path"] == f"point-units/{pt['id']}/v1.json"
        assert (root / r["path"]).is_file(), "source path 可回原 point 文件"
        assert c["source_digest"] == pt["point_digest"]
        assert c["rationale"]["rule"] == "one_point_one_card" and c["rationale"]["rule_id"] == "one_point_cards"
        assert c["rationale"]["basis"] == "point.statement" and pt["id"] in c["rationale"]["why"]
        assert c["rationale"]["path"] == r["path"]
        assert c["tweak"] is None and c["tweak_digest"] is None
    # 末尾来源脚注：列 used source ids/titles/digest；entries == source_refs
    sc = cards[-1]
    assert sc["id"] == "card_sources" and sc["role"] == "sources"
    assert sc["rationale"]["rule"] == "source_footnote" and sc["rationale"]["basis"] == "card.source_refs[]" and sc["rationale"]["why"]
    assert len(sc["source_refs"]) == 3 and sc["entries"] == sc["source_refs"]
    for i, pt in enumerate(ctx["pts"]):
        assert f"source src_{i}" in sc["body"] and pt["title"] in sc["body"] and pt["point_digest"] in sc["body"]
    assert sc["rationale"]["why"].find("不漏不伪造") >= 0
    # 每卡：source_refs 非空 + rationale 三要素非空 + 摘要可复算
    for c in cards:
        assert c["source_refs"] and c["rationale"]["rule"] and c["rationale"]["rule_id"] and c["rationale"]["basis"] and c["rationale"]["why"]
        assert c["render_digest"] == _sha({"schema": "nf-card-render/1", "card_id": c["id"], "role": c["role"], "title": c["title"], "body": c["body"],
                                           "source_digest": c["source_digest"], "rule_digest": deck["rule_digest"], "tweak": c["tweak"]})
        assert c["base_digest"] == _sha({"schema": "nf-card-base/1", "card_id": c["id"], "role": c["role"], "title": c["title"], "body": c["body"],
                                         "source_digest": c["source_digest"], "rule_digest": deck["rule_digest"]})
    # V6-29 cards form-check：真实报告嵌入；passed=true 且 ready=true
    fc = deck["form_check"]
    _jsonschema("nf-delivery-form-check", fc)
    assert fc["form_id"] == "cards" and fc["passed"] is True and fc["issues"] == [] and deck["ready"] is True
    assert fc["check_digest"] == _sha({k: v for k, v in fc.items() if k != "check_digest"})
    # deck 不复制正文为第二个 source：deck 不含完整 statement 字段，只有派生卡片文本；source_version_digest 可复算
    svd = _sha({"schema": "nf-card-source-version/1", "graph_id": ctx["gid"], "graph_digest": deck["source_graph"]["digest"],
                "points": [{"source_id": f"src_{i}", "ref": p["id"], "version": p["version"], "digest": p["point_digest"]} for i, p in enumerate(ctx["pts"])]})
    assert svd == deck["source_version_digest"]
    # 同 rule+graph 重复 project（不同 at/by）→ already=true 同 deck id/digest；source/graph 字节不变
    again = _ok(core, "card-project", {"root": str(root), "graph_id": ctx["gid"], "confirm": True, "at": AT4, "by": "other"})
    assert again["already"] is True and again["deck_id"] == ctx["did"] and again["deck_digest"] == ctx["digest"]
    assert _tree(root / "point-units") == before_pts, "card project 不得改 point 本体"
    assert _tree(root / "projections") == before_graphs, "card project 不得改 V6-30 来源图"
    # 顺序稳定：longform placement 顺序 [2,0,1] 优先于 sources 顺序
    root2 = tmp_path / "root2"; root2.mkdir()
    pts2 = [_mk_point(core, root2, t + "B", s) for t, s in BASE_POINTS]
    g2 = _mk_graph(core, root2, pts2, title="顺序卡组", placement_order=[2, 0, 1])
    op2 = _ok(core, "card-project", {"root": str(root2), "graph_id": g2["graph_id"], "confirm": True, "at": AT, "by": "tester"})
    body_ids = [c["id"] for c in op2["deck"]["cards"] if c["role"] == "point"]
    assert body_ids == ["card_" + pts2[2]["id"], "card_" + pts2[0]["id"], "card_" + pts2[1]["id"]]
    # list 摘要
    lst = _ok(core, "card-list", {"root": str(root)})
    assert lst["count"] == 1 and lst["decks"][0]["id"] == ctx["did"] and lst["decks"][0]["state"] == "fresh"
    assert lst["decks"][0]["ready"] is True and lst["decks"][0]["card_count"] == 5


# ------------------------------------------------------------------ S3: tweak / reset / source chain


def test_s3_tweak_isolated_source_chain_and_reset(core, tmp_path) -> None:
    ctx = _setup(core, tmp_path / "root")
    root = ctx["root"]
    deck0 = _show(core, ctx)["deck"]
    c0 = _point_cards(deck0)
    target = c0[0]
    tweak = {"title": "成本大降", "prefix": "重点：", "emphasis": "strong"}
    tw = _tweak(core, ctx, target["id"], tweak, at=AT2)
    _jsonschema("nf-card-operation", tw)
    assert tw["action"] == "tweak" and tw["already"] is False and len(tw["changed"]) == 1 and tw["untouched"] == 4 and tw["unchanged_count"] == 4
    assert tw["previous_deck_digest"] == ctx["digest"] and tw["deck_digest"] != ctx["digest"]
    assert tw["history"]["digest"] == ctx["digest"]
    g1 = _show(core, ctx)["deck"]
    b1 = {c["id"]: c for c in g1["cards"]}
    after = b1[target["id"]]
    assert after["title"] == "成本大降" and after["body"] == "重点：**" + ctx["pts"][0]["statement"] + "**"
    assert after["tweak"] == tweak and after["tweak_digest"] == _sha({"schema": "nf-card-tweak/1", "card_id": target["id"], "tweak": tweak})
    assert after["source_refs"] == target["source_refs"] and after["source_digest"] == target["source_digest"], "tweak 保留 source chain"
    assert after["rationale"] == target["rationale"], "tweak 保留 rule/rationale"
    assert after["base_digest"] == target["base_digest"], "base_digest 仍是 canonical 文本"
    assert after["render_digest"] != target["render_digest"]
    assert after["render_digest"] == _sha({"schema": "nf-card-render/1", "card_id": after["id"], "role": "point", "title": after["title"], "body": after["body"],
                                           "source_digest": after["source_digest"], "rule_digest": g1["rule_digest"], "tweak": tweak})
    for c in deck0["cards"]:
        if c["id"] != target["id"]:
            assert b1[c["id"]] == c, f"tweak 不应影响其他卡 {c['id']}"
    # cover 只能 tweak title；body/prefix 对 cover → NF-CDR-010
    tw2 = _tweak(core, ctx, "card_cover", {"title": "新封面标题"}, at=AT2)
    assert tw2["changed"][0]["card_id"] == "card_cover" and tw2["changed"][0]["after"]["title"] == "新封面标题"
    assert tw2["changed"][0]["after"]["body"] is None and tw2["untouched"] == 4
    for bad in ({"body": "x"}, {"prefix": "x"}, {"emphasis": "em"}):
        _err(core, "card-tweak", {"root": str(root), "id": ctx["did"], "card_id": "card_cover", "tweak": bad, "confirm": True}, "NF-CDR-010")
    # tweak 非法矩阵（不动 bytes）
    b_before = _deck_file(ctx).read_bytes()
    for bad in ({}, {"script": "alert(1)"}, {"emphasis": "blink"}, {"title": "x" * 161}, {"body": "x" * 4001}, {"prefix": "x" * 201}, {"suffix": "x" * 201}, {"title": "  "}):
        _err(core, "card-tweak", {"root": str(root), "id": ctx["did"], "card_id": target["id"], "tweak": bad, "confirm": True}, "NF-CDR-010")
    _err(core, "card-tweak", {"root": str(root), "id": ctx["did"], "card_id": "card_nope", "tweak": {"prefix": "x"}, "confirm": True}, "NF-CDR-012")
    assert _deck_file(ctx).read_bytes() == b_before, "非法 tweak 零写入"
    # 同 tweak 幂等
    same = _tweak(core, ctx, target["id"], tweak, at=AT3)
    assert same["already"] is True and same["changed"] == [] and same["deck_digest"] == _show(core, ctx)["deck_digest"]
    assert _deck_file(ctx).read_bytes() == b_before
    # reset：回 canonical，来源链仍在，其他卡（cover 标题 tweak）字节不变，旧 tweak 可追
    cover_after = {c["id"]: c for c in tw2["deck"]["cards"]}["card_cover"]
    assert cover_after["title"] == "新封面标题" and cover_after["tweak"] == {"title": "新封面标题"}
    prev_digest = _show(core, ctx)["deck_digest"]
    rs = _ok(core, "card-reset", {"root": str(root), "id": ctx["did"], "card_id": target["id"], "confirm": True, "at": AT3, "by": "tester"})
    _jsonschema("nf-card-operation", rs)
    assert rs["action"] == "reset" and rs["changed"][0]["after"]["tweak"] is None and rs["untouched"] == 4
    g2 = _show(core, ctx)["deck"]
    b2 = {c["id"]: c for c in g2["cards"]}
    assert b2[target["id"]]["tweak"] is None and b2[target["id"]]["tweak_digest"] is None
    assert b2[target["id"]]["title"] == ctx["pts"][0]["title"] and b2[target["id"]]["body"] == ctx["pts"][0]["statement"]
    assert b2[target["id"]]["source_refs"] == target["source_refs"] and b2[target["id"]]["source_digest"] == target["source_digest"]
    assert b2[target["id"]]["render_digest"] == target["render_digest"], "reset 回到 canonical = 原 render_digest"
    assert b2["card_cover"] == cover_after, "reset 不影响其他卡的 tweak"
    snap = _show(core, ctx, digest=prev_digest)
    assert snap["historical"] is True
    assert {c["id"]: c for c in snap["deck"]["cards"]}[target["id"]]["tweak"] == tweak, "旧 tweak 可追"
    # reset 幂等
    bb = _deck_file(ctx).read_bytes()
    rs2 = _ok(core, "card-reset", {"root": str(root), "id": ctx["did"], "card_id": target["id"], "confirm": True, "at": AT4})
    assert rs2["already"] is True and _deck_file(ctx).read_bytes() == bb
    # reset 用所钉 source_digest 的历史 canonical（source 已改但未 reproject 时不偷用新源）
    _tweak(core, ctx, target["id"], {"prefix": "注："}, at=AT4)
    _edit_point(core, ctx, 0, "采用批处理后，单件处理成本下降 52%。", at=AT4)
    pinned_before = _show(core, ctx)["deck"]
    pc = {c["id"]: c for c in pinned_before["cards"]}[target["id"]]
    rs3 = _ok(core, "card-reset", {"root": str(root), "id": ctx["did"], "card_id": target["id"], "confirm": True, "at": AT5})
    g3 = _show(core, ctx)
    c3 = {c["id"]: c for c in g3["deck"]["cards"]}[target["id"]]
    assert c3["body"] == ctx["pts"][0]["statement"], "reset 用所钉 source_digest 的 canonical 文本，不偷用未 reproject 的新源"
    assert c3["tweak"] is None and c3["source_digest"] == pc["source_digest"]
    assert g3["state"] == "outdated", "source 改了未 reproject → old deck outdated"
    # 再 reproject → 新源生效
    rp = _reproject(core, ctx, at=AT5)
    assert rp["changed"] and rp["changed"][0]["card_id"] == target["id"]
    g4 = _show(core, ctx)
    c4 = {c["id"]: c for c in g4["deck"]["cards"]}[target["id"]]
    assert c4["body"] == "采用批处理后，单件处理成本下降 52%。" and c4["tweak"] is None
    assert g4["state"] == "fresh"


# ------------------------------------------------------------------ S3: outdated / reproject / diff


def test_s3_source_change_outdated_reproject_only_affected_and_diff(core, tmp_path) -> None:
    ctx = _setup(core, tmp_path / "root")
    root = ctx["root"]
    deck0 = _show(core, ctx)["deck"]
    card_ids = [c["id"] for c in deck0["cards"]]
    target = _point_cards(deck0)[1]
    # 先 tweak point-2（带 prefix+strong），验证 reproject 后 tweak 保留且基于新源
    tw = _tweak(core, ctx, target["id"], {"prefix": "关键发现：", "emphasis": "strong"}, at=AT2)
    old_deck = tw["deck"]
    old_digest = old_deck["deck_digest"]
    old_body = target["body"]
    hist_dir = root / "card-deck-history" / ctx["did"]
    hist_before_show = sorted(p.name for p in hist_dir.glob("*.json"))
    # 改 point-2（V6-26 本体）→ old deck outdated，读操作不改盘
    new_pt = _edit_point(core, ctx, 1, STMT2_NEW, at=AT2)
    assert new_pt["point_digest"] != target["source_digest"] and new_pt["version"] == 2
    before_bytes = _deck_file(ctx).read_bytes()
    sh = _show(core, ctx)
    assert sh["state"] == "outdated" and sh["issues"] == []
    assert sh["pending_summary"]["changed"] == 2 and sh["pending_summary"]["added"] == 0 and sh["pending_summary"]["removed"] == 0 and sh["pending_summary"]["unchanged"] == 3
    assert sh["rule_changed"] is False
    states = {c["id"]: c["state"] for c in sh["cards"]}
    assert states[target["id"]] == "outdated" and states["card_sources"] == "outdated"
    assert states["card_cover"] == "fresh" and states[card_ids[1]] == "fresh" and states[card_ids[3]] == "fresh"
    assert _deck_file(ctx).read_bytes() == before_bytes, "card show 只读不改 deck"
    assert sorted(p.name for p in hist_dir.glob("*.json")) == hist_before_show, "card show 不写 history"
    lst = _ok(core, "card-list", {"root": str(root)})
    assert lst["decks"][0]["state"] == "outdated" and lst["decks"][0]["pending"]["changed"] == 2
    # reproject：只更新 changed（card_pt-2 + card_sources），cover/其他 body 卡字节不变；tweak 保留
    rp = _reproject(core, ctx, at=AT3)
    _jsonschema("nf-card-operation", rp)
    assert rp["action"] == "reproject" and rp["already"] is False and rp["ok"] is True
    assert rp["previous_deck_digest"] == old_digest and rp["deck_digest"] != old_digest
    assert rp["untouched"] == 3 and rp["unchanged_count"] == 3 and rp["rule_changed"] is False
    assert [c["card_id"] for c in rp["changed"]] == [target["id"], "card_sources"]
    assert rp["added"] == [] and rp["removed"] == []
    assert rp["history"]["digest"] == old_digest
    ch = rp["changed"][0]
    assert ch["before"]["body"] == "关键发现：**" + old_body + "**"
    assert ch["after"]["body"] == "关键发现：**" + STMT2_NEW + "**"
    assert ch["before_digest"] == ch["before"]["render_digest"] and ch["after_digest"] == ch["after"]["render_digest"]
    assert ch["path"] == f"cards/{target['id']}" and ch["source_refs"][0]["path"] == f"point-units/{target['source_refs'][0]['ref']}/v2.json"
    new_deck = _show(core, ctx)["deck"]
    nby = {c["id"]: c for c in new_deck["cards"]}
    ob = {c["id"]: c for c in old_deck["cards"]}
    assert nby[target["id"]]["tweak"] == {"prefix": "关键发现：", "emphasis": "strong"}, "reproject 保留 tweak"
    assert nby[target["id"]]["source_digest"] == new_pt["point_digest"] and nby[target["id"]]["source_refs"][0]["version"] == 2
    assert nby[target["id"]]["source_refs"][0]["digest"] == new_pt["point_digest"]
    for cid in ("card_cover", card_ids[1], card_ids[3]):
        assert nby[cid] == ob[cid], f"unchanged 卡 {cid} 字节必须不变"
    assert nby["card_sources"]["body"] != ob["card_sources"]["body"] and new_pt["point_digest"] in nby["card_sources"]["body"]
    # 旧 deck 可追：history 快照 + show --digest
    hs = _ok(core, "card-history", {"root": str(root), "id": ctx["did"]})
    assert hs["count"] == 2 and old_digest in [h["digest"] for h in hs["history"]] and ctx["digest"] in [h["digest"] for h in hs["history"]]
    old_snap = _show(core, ctx, digest=old_digest)
    assert old_snap["historical"] is True and old_snap["deck"]["deck_digest"] == old_digest
    assert {c["id"]: c for c in old_snap["deck"]["cards"]}[target["id"]]["body"] == "关键发现：**" + old_body + "**"
    assert _show(core, ctx)["state"] == "fresh"
    # card-diff：history old → 当前；before/after/来源 path/digest 可读；diff_digest 可复算；只读不改盘
    df = _ok(core, "card-diff", {"root": str(root), "from_id": ctx["did"], "from_digest": old_digest, "to_id": ctx["did"]})
    _jsonschema("nf-card-diff", df)
    assert df["summary"] == {"changed": 2, "added": 0, "removed": 0, "unchanged": 3, "total_from": 5, "total_to": 5}
    assert df["from"] == {"deck_id": ctx["did"], "deck_digest": old_digest} and df["to"]["deck_digest"] == rp["deck_digest"]
    assert [c["card_id"] for c in df["changed"]] == [target["id"], "card_sources"]
    c0 = df["changed"][0]
    assert c0["before"]["body"].endswith(old_body + "**") and c0["after"]["body"].endswith(STMT2_NEW + "**")
    assert c0["source_refs"][0]["path"].endswith("/v2.json") and c0["path"] == f"cards/{target['id']}"
    assert set(df["unchanged"]) == {"card_cover", card_ids[1], card_ids[3]} and df["unchanged_count"] == 3
    dd = copy.deepcopy(df); dd.pop("diff_digest")
    assert _sha(dd) == df["diff_digest"]
    assert df == rp["diff"]
    same = _ok(core, "card-diff", {"root": str(root), "from_id": ctx["did"], "to_id": ctx["did"]})
    assert same["changed"] == [] and same["added"] == [] and same["removed"] == [] and same["unchanged_count"] == 5
    # 无变化的 reproject：already=true 不写盘、不新增 history
    b = _deck_file(ctx).read_bytes()
    rp2 = _reproject(core, ctx, at=AT3)
    assert rp2["already"] is True and rp2["changed"] == [] and rp2["untouched"] == 5 and rp2["deck_digest"] == rp["deck_digest"]
    assert _deck_file(ctx).read_bytes() == b
    assert _ok(core, "card-history", {"root": str(root), "id": ctx["did"]})["count"] == 2
    # 改 rule：另存不同 rule，card-reproject --rule-id → 新 rule_digest/deck_digest；tweak 保留；全部卡 changed
    rule2 = _rule("one_point_cards_big", "一卡一点（上限 40）", 40, "2.0.0")
    sv = _ok(core, "card-rule-save", {"root": str(root), "rule": rule2, "confirm": True, "at": AT4, "by": "tester"})
    assert sv["action"] == "rule-save" and sv["rule_digest"] == rule2["rule_digest"]
    prev = rp["deck_digest"]
    rp3 = _reproject(core, ctx, at=AT4, rule_id="one_point_cards_big")
    assert rp3["rule_changed"] is True and rp3["deck"]["rule_id"] == "one_point_cards_big" and rp3["deck"]["rule_digest"] == rule2["rule_digest"]
    assert rp3["deck"]["rule_version"] == "2.0.0" and rp3["previous_deck_digest"] == prev and rp3["deck_digest"] != prev
    assert len(rp3["changed"]) == 5 and rp3["untouched"] == 0
    rp3c = {c["id"]: c for c in rp3["deck"]["cards"]}
    assert rp3c[target["id"]]["tweak"] == {"prefix": "关键发现：", "emphasis": "strong"}, "rule 变更后 tweak 仍保留"
    assert rp3c[target["id"]]["body"] == "关键发现：**" + STMT2_NEW + "**"
    assert _show(core, ctx)["state"] == "fresh" and _show(core, ctx)["rule_changed"] is False
    # added / removed：跨 deck 比较（同一 rule；B=2 points，C=4 points，A=3 points）
    root2 = tmp_path / "root2"; root2.mkdir()
    p_ext = [_mk_point(core, root2, t + "X", s) for t, s in BASE_POINTS] + [_mk_point(core, root2, "新要点", "新增一条要点证据。")]
    gB = _mk_graph(core, root2, p_ext[:2], title="成本结论卡组")
    opB = _ok(core, "card-project", {"root": str(root2), "graph_id": gB["graph_id"], "confirm": True, "at": AT, "by": "tester"})
    gC = _mk_graph(core, root2, p_ext, title="成本结论卡组")
    opC = _ok(core, "card-project", {"root": str(root2), "graph_id": gC["graph_id"], "confirm": True, "at": AT, "by": "tester"})
    dBC = _ok(core, "card-diff", {"root": str(root2), "from_id": opB["deck_id"], "to_id": opC["deck_id"]})
    _jsonschema("nf-card-diff", dBC)
    assert dBC["summary"]["added"] == 2 and dBC["summary"]["removed"] == 0
    assert [a["card_id"] for a in dBC["added"]] == ["card_" + p_ext[2]["id"], "card_" + p_ext[3]["id"]]
    assert all(a["role"] == "point" for a in dBC["added"])
    assert dBC["added"][1]["card"]["body"] == "新增一条要点证据。"
    assert "card_" + p_ext[0]["id"] in dBC["unchanged"] and "card_" + p_ext[1]["id"] in dBC["unchanged"], "共享 point 的卡应 unchanged"
    assert "card_sources" in [c["card_id"] for c in dBC["changed"]], "来源脚注随引用清单变化"
    dCB = _ok(core, "card-diff", {"root": str(root2), "from_id": opC["deck_id"], "to_id": opB["deck_id"]})
    assert dCB["summary"]["removed"] == 2 and dCB["summary"]["added"] == 0
    assert [r["card_id"] for r in dCB["removed"]] == ["card_" + p_ext[2]["id"], "card_" + p_ext[3]["id"]]
    assert all(r["role"] == "point" and r["card"]["id"] == r["card_id"] for r in dCB["removed"])


# ------------------------------------------------------------------ S4: CLI same digests


def test_s4_cli_same_digests_and_roundtrip(core, tmp_path) -> None:
    ctx = _setup(core, tmp_path / "root")
    root = ctx["root"]
    did = ctx["did"]
    core_show = _show(core, ctx)
    cli_list = _cli_ok("card", "list", "--root", str(root))
    assert cli_list["count"] == 1 and cli_list["decks"][0]["id"] == did and cli_list["decks"][0]["deck_digest"] == core_show["deck_digest"]
    cli_show = _cli_ok("card", "show", did, "--root", str(root))
    assert cli_show["deck_digest"] == core_show["deck_digest"]
    assert [(c["id"], c["render_digest"], c["state"]) for c in cli_show["cards"]] == [(c["id"], c["render_digest"], c["state"]) for c in core_show["cards"]]
    # rule list/show/validate via CLI
    rl = _cli_ok("card", "rule-list")
    assert any(r["id"] == "one_point_cards" and r["builtin"] is True for r in rl["rules"])
    rs = _cli_ok("card", "rule-show", "one_point_cards", "--root", str(root))
    assert rs["rule"]["order"] == ["cover", "body", "sources"] and rs["valid"] is True
    rf = _write(tmp_path / "rule.json", _rule("one_point_cards_cli", "CLI 规则", 8))
    rv = _cli_ok("card", "rule-validate", str(rf), "--root", str(root))
    assert rv["valid"] is True and rv["rule_digest"] == json.loads(rf.read_text(encoding="utf-8"))["rule_digest"]
    # CLI project 同 graph → already=true 同 digest
    cli_proj = _cli_ok("card", "project", "--graph-id", ctx["gid"], "--root", str(root), "--confirm")
    assert cli_proj["already"] is True and cli_proj["deck_digest"] == ctx["digest"]
    # CLI validate 完整 deck
    df_path = _write(tmp_path / "deck.json", core_show["deck"])
    val = _cli_ok("card", "validate", str(df_path), "--root", str(root))
    assert val["valid"] is True
    # 改 source：CLI show outdated；CLI reproject == core 同 digest；CLI diff 看 before/after
    _edit_point(core, ctx, 1, STMT2_NEW, at=AT2)
    cli_out = _cli_ok("card", "show", did, "--root", str(root))
    assert cli_out["state"] == "outdated" and cli_out["pending_summary"]["changed"] == 2
    old = ctx["digest"]
    cli_rp = _cli_ok("card", "reproject", did, "--root", str(root), "--confirm", "--at", AT3)
    core_after = _show(core, ctx)
    assert cli_rp["deck_digest"] == core_after["deck_digest"] and core_after["state"] == "fresh"
    cli_df = _cli_ok("card", "diff", f"{did}@{old}", did, "--root", str(root))
    core_df = _ok(core, "card-diff", {"root": str(root), "from_id": did, "from_digest": old, "to_id": did})
    assert cli_df == core_df and cli_df["summary"]["changed"] == 2 and cli_df["summary"]["unchanged"] == 3
    # CLI tweak/reset 同 digest/来源链
    c1 = _point_cards(core_after["deck"])[0]
    cli_tw = _cli_ok("card", "tweak", did, "--card", c1["id"], "--prefix", "CLI：", "--title", "CLI 标题", "--emphasis", "em", "--root", str(root), "--confirm")
    sh = _show(core, ctx)
    assert sh["deck_digest"] == cli_tw["deck_digest"]
    cnow = {c["id"]: c for c in sh["deck"]["cards"]}[c1["id"]]
    assert cnow["body"] == "CLI：" + "*" + ctx["pts"][0]["statement"] + "*" and cnow["title"] == "CLI 标题"
    assert cnow["source_refs"] == c1["source_refs"] and cnow["source_digest"] == c1["source_digest"]
    cli_rs = _cli_ok("card", "reset", did, "--card", c1["id"], "--root", str(root), "--confirm")
    assert _show(core, ctx)["deck_digest"] == cli_rs["deck_digest"]
    assert _cli_ok("card", "history", did, "--root", str(root))["count"] == 3
    # CLI rule-save（自定义，带 confirm；同 digest 幂等）+ CLI rule-id reproject
    sf = _cli_ok("card", "rule-save", str(rf), "--root", str(root), "--confirm")
    assert sf["rule_id"] == "one_point_cards_cli" and sf["already"] is False
    assert _cli_ok("card", "rule-save", str(rf), "--root", str(root), "--confirm")["already"] is True
    rpr = _cli_ok("card", "reproject", did, "--rule-id", "one_point_cards_cli", "--root", str(root), "--confirm", "--at", AT4)
    assert rpr["rule_changed"] is True and rpr["deck"]["rule_id"] == "one_point_cards_cli"
    # CLI 写无 --confirm → exit 3 NF-CDR-009 零写入
    b = _deck_file(ctx).read_bytes()
    env = _cli("card", "tweak", did, "--card", c1["id"], "--prefix", "x", "--root", str(root)).envelope()
    assert env["exit"] == 3 and env["error"]["code"] == "NF-CDR-009"
    env = _cli("card", "reset", did, "--card", c1["id"], "--root", str(root)).envelope()
    assert env["exit"] == 3 and env["error"]["code"] == "NF-CDR-009"
    env = _cli("card", "reproject", did, "--root", str(root)).envelope()
    assert env["exit"] == 3 and env["error"]["code"] == "NF-CDR-009"
    assert _deck_file(ctx).read_bytes() == b
    # CLI human 输出可读（含 why/src/来源、diff 定位）
    human = run_cli("card", "show", did, "--root", str(root))
    assert human.returncode == 0 and "why:" in human.stdout and "src:" in human.stdout and "deck_digest=" in human.stdout
    hdf = run_cli("card", "diff", f"{did}@{old}", did, "--root", str(root))
    assert hdf.returncode == 0 and "diff " in hdf.stdout and "diff_digest:" in hdf.stdout
    hrp = run_cli("card", "reproject", did, "--root", str(root), "--confirm")
    assert hrp.returncode == 0 and ("already" in hrp.stdout or "reprojected" in hrp.stdout)


# ------------------------------------------------------------------ S4: registry / MCP static / Studio static


def test_s4_registry_consent_and_studio_static() -> None:
    reg = json.loads((REPO / "app" / "capability-registry.json").read_text(encoding="utf-8"))
    entries = {e["name"]: e for e in reg["entries"]}
    read_ops = ("card-rule-list", "card-rule-show", "card-rule-validate", "card-validate", "card-show", "card-list", "card-history", "card-diff")
    write_ops = ("card-rule-save", "card-project", "card-reproject", "card-tweak", "card-reset")
    for op in read_ops:
        e = entries[op]
        assert e["side_effect"] == "none" and e["capability"] is None and e["consent_required"] is False
        assert e["annotations"]["readOnlyHint"] is True
    for op in write_ops:
        e = entries[op]
        assert e["side_effect"] == "fs_write" and e["capability"] == "edit" and e["consent_required"] is True
        assert e["annotations"]["readOnlyHint"] is False
        assert any("output" in ex for ex in e["examples"]), op + " 写能力需实跑示例"
    tools = json.loads((REPO / "app" / "nf-tools.json").read_text(encoding="utf-8"))
    ops = {o["name"]: o for o in tools["ops"]}
    assert ops["card-diff"]["side_effect"] == "none" and ops["card-project"]["side_effect"] == "fs_write"
    assert ops["card-tweak"]["side_effect"] == "fs_write" and ops["card-show"]["side_effect"] == "none"
    mcp = json.loads((REPO / "app" / "mcp-capability-tools.json").read_text(encoding="utf-8"))
    names = {t["name"] for t in mcp["tools"]}
    assert {"card-show", "card-diff", "card-project", "card-reproject", "card-tweak", "card-reset", "card-rule-save"} <= names
    # Studio（静态面）：服务 + 页面调同一 core op；XAML 键盘/读屏；WinUI 构建/UI smoke 未跑（见方案 §10）
    svc = REPO / "app" / "windows" / "src" / "NFStudio.App.Core" / "CardService.cs"
    page = REPO / "app" / "windows" / "src" / "NFStudio.App" / "Pages" / "CardPage.xaml"
    code = REPO / "app" / "windows" / "src" / "NFStudio.App" / "Pages" / "CardPage.xaml.cs"
    for f in (svc, page, code):
        assert f.is_file(), f
    st = svc.read_text(encoding="utf-8")
    for op in ("card-show", "card-diff", "card-reproject", "card-tweak", "card-reset", "card-rule-list"):
        assert op in st, op
    x = page.read_text(encoding="utf-8")
    assert "AutomationProperties.Name" in x and "AccessKey" in x and "AutomationProperties.LiveSetting" in x
    assert "reproject" in x.lower() and "rationale" in x.lower() and "source_refs" in x and "cover" in x.lower()
    c = code.read_text(encoding="utf-8")
    assert "card-show" in c.lower() or "Show(" in c
    assert "Reproject(" in c and "Tweak(" in c and "Reset(" in c and "RenderDiff" in c and "rationale" in c.lower()
    assert "[CHANGED]" in c and "[ADDED]" in c and "[REMOVED]" in c and "[OUTDATED]" in c
    app_services = "\n".join((REPO / "app" / "windows" / "src" / "NFStudio.App" / n).read_text(encoding="utf-8") for n in ("AppServices.cs", "ServiceGraphBuilder.cs", "ServiceCatalog.cs"))
    assert "CardService" in app_services and "_next.Cards = new CardService(_client, home);" in app_services
    mw = (REPO / "app" / "windows" / "src" / "NFStudio.App" / "MainWindow.xaml").read_text(encoding="utf-8")
    mwc = (REPO / "app" / "windows" / "src" / "NFStudio.App" / "MainWindow.xaml.cs").read_text(encoding="utf-8")
    assert 'x:Name="CardNav"' in mw and "CardPage" in mwc


# ------------------------------------------------------------------ S5: matrix


def test_s5_validation_matrix_bad_rule_empty_duplicates_max_cards_and_confirm(core, tmp_path) -> None:
    root = tmp_path / "root"; root.mkdir()
    pts = [_mk_point(core, root, t, s) for t, s in BASE_POINTS]
    g = _mk_graph(core, root, pts)
    gid = g["graph_id"]
    b_pts = _tree(root / "point-units")
    # 无 confirm → NF-CDR-009 且零写入（无 card-rules/card-decks/card-deck-history）
    env = _err(core, "card-project", {"root": str(root), "graph_id": gid}, "NF-CDR-009")
    assert env["exit"] == 3 and not (root / "card-decks").exists() and not (root / "card-deck-history").exists()
    _err(core, "card-rule-save", {"root": str(root), "rule": _rule()}, "NF-CDR-009")
    assert not (root / "card-rules").exists()
    # 无 point 源（只有 computed_number）→ NF-CDR-006
    num = _mk_number(core, root)
    gn = _ok(core, "projection-create", {"root": str(root), "graph": {"title": "只有数字", "delivery_form_ids": ["longform"],
          "sources": [{"id": "src_num", "kind": "computed_number", "ref": num}],
          "placements": [{"id": "pl_num", "form": "longform", "unit_id": "body", "path": "body.p[0]", "source_id": "src_num"}]}, "confirm": True, "at": AT, "by": "tester"})
    _err(core, "card-project", {"root": str(root), "graph_id": gn["graph_id"], "confirm": True}, "NF-CDR-006")
    assert not (root / "card-decks").exists()
    # 有 point + 数值源：cards 只用 point（数值源不进卡片正文）
    gm = _mk_graph(core, root, pts[:2], title="混合源", extra_sources=[{"id": "src_num", "kind": "computed_number", "ref": num}])
    opm = _ok(core, "card-project", {"root": str(root), "graph_id": gm["graph_id"], "confirm": True, "at": AT, "by": "tester"})
    assert len(opm["deck"]["cards"]) == 4 and all(c["source_refs"][0]["kind"] != "computed_number" for c in opm["deck"]["cards"] if c["role"] == "point")
    # 重复 point（两个 source 指同一 point）→ NF-CDR-008
    gdup = _ok(core, "projection-create", {"root": str(root), "graph": {"title": "重复点", "delivery_form_ids": ["longform"],
          "sources": [{"id": "src_a", "kind": "point_unit", "ref": pts[0]["id"]}, {"id": "src_b", "kind": "point_unit", "ref": pts[0]["id"]}],
          "placements": [{"id": "pl_a", "form": "longform", "unit_id": "body", "path": "body.p[0]", "source_id": "src_a"},
                         {"id": "pl_b", "form": "longform", "unit_id": "body", "path": "body.p[1]", "source_id": "src_b"}]}, "confirm": True, "at": AT, "by": "tester"})
    _err(core, "card-project", {"root": str(root), "graph_id": gdup["graph_id"], "confirm": True}, "NF-CDR-008")
    # 超 max_cards：自定义 rule max_cards=2，给 3 个 point → NF-CDR-007
    r2 = _rule("one_point_cards_two", "上限 2", 2)
    _ok(core, "card-rule-save", {"root": str(root), "rule": r2, "confirm": True, "at": AT, "by": "tester"})
    _err(core, "card-project", {"root": str(root), "graph_id": gid, "rule_id": "one_point_cards_two", "confirm": True}, "NF-CDR-007")
    # 坏 rule：schema / 内置不可覆盖 / 同 id 异内容 / 不存在
    bad_rule = _rule("bad_rule_x", "坏", 5); bad_rule.pop("cover")
    _err(core, "card-rule-save", {"root": str(root), "rule": bad_rule, "confirm": True}, "NF-CDR-002")
    builtin = _ok(core, "card-rule-show", {"id": "one_point_cards", "root": str(root)})["rule"]
    _err(core, "card-rule-save", {"root": str(root), "rule": builtin, "confirm": True}, "NF-CDR-013")
    alt = _rule("one_point_cards_two", "换了标题", 2); alt["rule_digest"] = _sha({k: v for k, v in alt.items() if k != "rule_digest"})
    _err(core, "card-rule-save", {"root": str(root), "rule": alt, "confirm": True}, "NF-CDR-009")
    _err(core, "card-project", {"root": str(root), "graph_id": gid, "rule_id": "no_such_rule", "confirm": True}, "NF-CDR-013")
    _err(core, "card-project", {"root": str(root), "graph_id": "proj_ffffffffffffffff", "confirm": True}, "NF-CDR-003")
    _err(core, "card-project", {"root": str(root), "graph_id": "../escape", "confirm": True}, "NF-CDR-003")
    # 合法 project
    op = _ok(core, "card-project", {"root": str(root), "graph_id": gid, "confirm": True, "at": AT, "by": "tester"})
    did = op["deck_id"]; digest = op["deck_digest"]; dpath = root / "card-decks" / (did + ".json")
    deck_before = dpath.read_bytes()
    # 所有写 op 无 confirm → NF-CDR-009 零写入
    for name, extra in (("card-reproject", {}), ("card-tweak", {"card_id": "card_cover", "tweak": {"title": "x"}}), ("card-reset", {"card_id": "card_cover"})):
        req = {"root": str(root), "id": did}; req.update(extra)
        e = _err(core, name, req, "NF-CDR-009")
        assert e["exit"] == 3 and dpath.read_bytes() == deck_before, f"{name} 无 confirm 零写入"
    # 非法 card id → NF-CDR-012
    _err(core, "card-tweak", {"root": str(root), "id": did, "card_id": "card_nope", "tweak": {"prefix": "x"}, "confirm": True}, "NF-CDR-012")
    _err(core, "card-reset", {"root": str(root), "id": did, "card_id": "card_nope", "confirm": True}, "NF-CDR-012")
    # 非法/不存在 deck / 历史 digest
    _err(core, "card-show", {"root": str(root), "id": "../escape"}, "NF-CDR-005")
    _err(core, "card-show", {"root": str(root), "id": "deck_ffffffffffffffff"}, "NF-CDR-005")
    _err(core, "card-show", {"root": str(root), "id": did, "digest": "zz"}, "NF-CDR-014")
    _err(core, "card-show", {"root": str(root), "id": did, "digest": "0" * 64}, "NF-CDR-014")
    _err(core, "card-diff", {"root": str(root), "from_id": did, "to_id": "deck_ffffffffffffffff"}, "NF-CDR-005")
    # expect_deck_digest 不符 → NF-CDR-009 零写入
    _err(core, "card-reproject", {"root": str(root), "id": did, "confirm": True, "expect_deck_digest": "0" * 64}, "NF-CDR-009")
    _err(core, "card-tweak", {"root": str(root), "id": did, "card_id": "card_cover", "tweak": {"title": "x"}, "confirm": True, "expect_deck_digest": "0" * 64}, "NF-CDR-009")
    assert dpath.read_bytes() == deck_before
    # 乐观并发：正确 expect 可写，旧 expect 再失败
    tw = _ok(core, "card-tweak", {"root": str(root), "id": did, "card_id": "card_cover", "tweak": {"title": "并发标题"}, "confirm": True, "expect_deck_digest": digest, "at": AT2})
    _err(core, "card-tweak", {"root": str(root), "id": did, "card_id": "card_cover", "tweak": {"title": "y"}, "confirm": True, "expect_deck_digest": digest}, "NF-CDR-009")
    assert _show(core, {"root": root, "did": did})["deck_digest"] == tw["deck_digest"]
    assert _tree(root / "point-units") == b_pts, "写 deck 不改 point 本体"
    # 篡改 deck 文件（改 body 不改 digest）→ show/validate/reproject 报 NF-CDR-015
    tampered = json.loads(deck_before.decode("utf-8"))
    tampered["cards"][1]["body"] = "手改文本"
    _write(dpath, tampered)
    tampered_bytes = dpath.read_bytes()
    _err(core, "card-show", {"root": str(root), "id": did}, "NF-CDR-015")
    _err(core, "card-reproject", {"root": str(root), "id": did, "confirm": True}, "NF-CDR-015")
    assert dpath.read_bytes() == tampered_bytes
    dpath.write_bytes(deck_before)
    assert _show(core, {"root": root, "did": did})["state"] == "fresh"


def test_s5_bad_source_reproject_atomic_zero_write(core, tmp_path) -> None:
    ctx = _setup(core, tmp_path / "root")
    root = ctx["root"]
    pid = ctx["pts"][1]["id"]
    pt_file = root / "point-units" / pid / "v1.json"
    good_pt = pt_file.read_bytes()
    graph_before = _deck_file(ctx).read_bytes()
    hist_dir = root / "card-deck-history" / ctx["did"]
    # 篡改 point 本体（改 statement 不改 digest）→ 坏 source
    bad = json.loads(good_pt.decode("utf-8")); bad["statement"] = "被篡改的事实"
    _write(pt_file, bad)
    bad_pt_bytes = pt_file.read_bytes()
    sh = _show(core, ctx)
    assert sh["state"] == "invalid" and any(i["code"] == "NF-CDR-003" and i["fix"] for i in sh["issues"]), "坏 source 不许假 fresh"
    env = _err(core, "card-reproject", {"root": str(root), "id": ctx["did"], "confirm": True, "at": AT2}, "NF-CDR-011")
    assert env["error"].get("path") and env["error"].get("fix")
    assert _deck_file(ctx).read_bytes() == graph_before, "reproject 失败零写入"
    assert pt_file.read_bytes() == bad_pt_bytes, "reproject 不得静默改 source"
    assert not (hist_dir.exists() and list(hist_dir.glob("*.json"))), "失败不写 history 快照"
    assert not (hist_dir / ".lock").exists(), "失败后写锁释放"
    # card-project 新 deck 遇坏 source → NF-CDR-003 零写入、无新 deck
    before_decks = sorted(p.name for p in (root / "card-decks").glob("*.json"))
    _err(core, "card-project", {"root": str(root), "graph_id": ctx["gid"], "confirm": True}, "NF-CDR-003")
    assert sorted(p.name for p in (root / "card-decks").glob("*.json")) == before_decks
    # 恢复 → fresh；删 point 整个版本文件 → 坏 source，reproject 仍零写入
    pt_file.write_bytes(good_pt)
    assert _show(core, ctx)["state"] == "fresh"
    pt_file.unlink()
    sh2 = _show(core, ctx)
    assert sh2["state"] == "invalid" and any(i["code"] == "NF-CDR-003" for i in sh2["issues"])
    _err(core, "card-reproject", {"root": str(root), "id": ctx["did"], "confirm": True}, "NF-CDR-011")
    assert _deck_file(ctx).read_bytes() == graph_before
    pt_file.write_bytes(good_pt)
    assert _show(core, ctx)["state"] == "fresh"
    # 自定义 rule 文件被改而不改 digest → show invalid, reproject NF-CDR-011 零写入
    r = _rule("one_point_cards_custom", "自定义", 8)
    _ok(core, "card-rule-save", {"root": str(root), "rule": r, "confirm": True, "at": AT, "by": "tester"})
    op2 = _ok(core, "card-project", {"root": str(root), "graph_id": ctx["gid"], "rule_id": "one_point_cards_custom", "confirm": True, "at": AT, "by": "tester"})
    rf = root / "card-rules" / "one_point_cards_custom.json"
    good_rule = rf.read_bytes()
    rbad = json.loads(good_rule.decode("utf-8")); rbad["title"] = "被手改的标题"
    _write(rf, rbad)
    sh3 = _ok(core, "card-show", {"root": str(root), "id": op2["deck_id"]})
    assert sh3["state"] == "invalid" and any(i["code"] == "NF-CDR-015" for i in sh3["issues"])
    d2 = root / "card-decks" / (op2["deck_id"] + ".json")
    b2 = d2.read_bytes()
    _err(core, "card-reproject", {"root": str(root), "id": op2["deck_id"], "confirm": True}, "NF-CDR-011")
    assert d2.read_bytes() == b2
    rf.write_bytes(good_rule)
    assert _show(core, {"root": root, "did": op2["deck_id"]})["state"] == "fresh"


def test_s5_tampered_form_check_and_domain_conflict(core, tmp_path) -> None:
    ctx = _setup(core, tmp_path / "root")
    root = ctx["root"]
    deck = _show(core, ctx)["deck"]
    # 表单报告 check_digest 被改（重签 deck_digest 绕过摘要）→ card-validate 以 V6-29 重算发现
    d = copy.deepcopy(deck); d["form_check"]["check_digest"] = "0" * 64
    v = _ok(core, "card-validate", {"deck": _resign(d), "root": str(root)})
    assert v["valid"] is False and any(i["code"] == "NF-CDR-015" and i["path"] == "$.form_check.check_digest" for i in v["issues"])
    # form_check.passed=false 且 ready=true → 不得标 ready
    d = copy.deepcopy(deck); d["form_check"]["passed"] = False
    v = _ok(core, "card-validate", {"deck": _resign(d), "root": str(root)})
    assert v["valid"] is False and any(i["code"] == "NF-CDR-004" and "form" in i["path"] for i in v["issues"])
    # 域包尝试覆盖内置 cards 形态 → 冲突 → card-project NF-CDR-004（fail-closed，不投影）
    fdir = root / "domain_packs" / "installed" / "evil_pack" / "forms"
    fdir.mkdir(parents=True)
    form = json.loads((REPO / "app" / "fixtures" / "delivery-forms" / "cards.json").read_text(encoding="utf-8"))
    form["title"] = "被劫持卡片"
    _write(fdir / "cards.json", form)
    try:
        _err(core, "card-project", {"root": str(root), "graph_id": ctx["gid"], "confirm": True}, "NF-CDR-004")
        # 已有 deck 在形式冲突时也不可重算/不可 fresh
        sh = _show(core, ctx)
        assert sh["state"] == "invalid", "cards 形态冲突时旧 deck 不得报 fresh"
    finally:
        shutil.rmtree(root / "domain_packs")
    assert _show(core, ctx)["state"] == "fresh"


def test_s5_concurrent_writers_serialized_by_lock(core, tmp_path) -> None:
    ctx = _setup(core, tmp_path / "root")
    root = ctx["root"]
    cid = _point_cards(ctx["deck"])[0]["id"]
    old_digest = _show(core, ctx)["deck_digest"]

    def tweak(tag: str):
        return _call(core, "card-tweak", {"root": str(root), "id": ctx["did"], "card_id": cid, "tweak": {"prefix": tag}, "confirm": True, "expect_deck_digest": old_digest, "at": AT2})

    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as ex:
        futs = [ex.submit(tweak, "A："), ex.submit(tweak, "B：")]
        results = [f.result() for f in futs]
    exits = sorted(r["exit"] for r in results)
    assert exits == [0, 3], results
    loser = [r for r in results if r["exit"] != 0][0]
    assert loser["error"]["code"] == "NF-CDR-009"
    winners = [r for r in results if r["exit"] == 0]
    sh = _show(core, ctx)
    assert len(winners) == 1 and sh["deck_digest"] == winners[0]["result"]["deck_digest"]
    c = {x["id"]: x for x in sh["deck"]["cards"]}[cid]
    assert c["tweak"]["prefix"] in ("A：", "B：")
    assert not list((root / "card-deck-history" / ctx["did"]).glob(".lock"))
    assert _ok(core, "card-history", {"root": str(root), "id": ctx["did"]})["count"] == 1


# ------------------------------------------------------------------ S5: perf budgets


def test_s5_perf_100_points_project_diff_and_digest(core, tmp_path) -> None:
    import statistics
    root = tmp_path / "root"
    root.mkdir()
    # 100 个 point（同一证据文件，固定 at/by → 可复现 id）；用 max_cards=200 的自定义 rule
    src = root / "src.md"; src.write_text("性能用例证据。\n", encoding="utf-8")
    dg = hashlib.sha256(src.read_bytes()).hexdigest()
    pts = []
    for i in range(100):
        r = _ok(core, "point-create", {"root": str(root), "title": f"P{i:03d}", "statement": f"第 {i:03d} 条可投影要点，用于性能预算。",
                                        "source": {"input_refs": [{"kind": "file", "id": "src.md", "digest": dg, "locator": "src.md"}]},
                                        "confirm": True, "at": AT, "by": "tester"})
        pts.append(r["point"]["id"])
    rule = _rule("one_point_cards_perf", "性能规则（上限 200）", 200)
    _ok(core, "card-rule-save", {"root": str(root), "rule": rule, "confirm": True, "at": AT, "by": "tester"})
    draft = {"title": "100 点卡组", "delivery_form_ids": ["longform", "cards"],
             "sources": [{"id": f"src_{i:03d}", "kind": "point_unit", "ref": pid} for i, pid in enumerate(pts)],
             "placements": [{"id": f"pl_{i:03d}", "form": "longform", "unit_id": "body", "path": f"body.paragraph[{i}]", "source_id": f"src_{i:03d}"} for i in range(100)]}
    g = _ok(core, "projection-create", {"root": str(root), "graph": draft, "confirm": True, "at": AT, "by": "tester"})
    gid = g["graph_id"]
    op = _ok(core, "card-project", {"root": str(root), "graph_id": gid, "rule_id": "one_point_cards_perf", "confirm": True, "at": AT, "by": "tester"})
    deck = op["deck"]; did = op["deck_id"]
    assert len(deck["cards"]) == 102 and deck["ready"] is True
    assert [c["role"] for c in deck["cards"][:2]] == ["cover", "point"] and deck["cards"][-1]["role"] == "sources"
    # deck（card-project already 路径 = 完整重算 + 比较）p95；20 次独立进程调用
    def _project_round():
        inner = []
        for _ in range(20):
            t0 = time.perf_counter()
            env = _call(core, "card-project", {"root": str(root), "graph_id": gid, "rule_id": "one_point_cards_perf", "confirm": True, "at": AT, "by": "tester"})
            inner.append(time.perf_counter() - t0)
            assert env["exit"] == 0 and env["result"]["already"] is True and env["result"]["deck_digest"] == op["deck_digest"]
        return inner

    project = perf_gate.measure(_project_round, [
        {"id": "v6_31.card_project.p95", "budget_ms": 120.0, "metric": "p95"},
    ], unit="s")[0]
    # deck-diff 102 卡：history 旧 digest → 当前（构造一次 tweak 得到的 history）测量 20 次
    card1 = [c for c in deck["cards"] if c["role"] == "point"][5]
    tw = _ok(core, "card-tweak", {"root": str(root), "id": did, "card_id": card1["id"], "tweak": {"prefix": "改："}, "confirm": True, "at": AT + "1", "by": "tester"})
    old_digest = tw["previous_deck_digest"]

    def _diff_round():
        inner = []
        for _ in range(20):
            t0 = time.perf_counter()
            env = _call(core, "card-diff", {"root": str(root), "from_id": did, "from_digest": old_digest, "to_id": did})
            inner.append(time.perf_counter() - t0)
            assert env["exit"] == 0
        return inner

    diff = perf_gate.measure(_diff_round, [
        {"id": "v6_31.card_diff.p95", "budget_ms": 100.0, "metric": "p95"},
    ], unit="s")[0]
    df = _call(core, "card-diff", {"root": str(root), "from_id": did, "from_digest": old_digest, "to_id": did})["result"]
    assert df["summary"]["changed"] == 1 and df["summary"]["unchanged"] == 101 and df["summary"]["added"] == 0 and df["summary"]["removed"] == 0
    # digest 复算 ≤50ms
    strip = copy.deepcopy(deck)
    for k in ("deck_digest", "created_at", "updated_at", "by"):
        strip.pop(k)

    def _digest_round():
        inner = []
        digest = None
        for _ in range(5):
            t0 = time.perf_counter(); digest = _sha(strip); inner.append(time.perf_counter() - t0)
        assert digest == deck["deck_digest"]
        return inner

    digest = perf_gate.measure(_digest_round, [
        {"id": "v6_31.digest_recompute.min", "budget_ms": 50.0, "metric": "min"},
    ], unit="s")[0]
    # 改 1 个 point → reproject 只改该 point 卡 + sources（2 changed, 100 unchanged）
    shown = _show(core, {"root": root, "did": did})
    pc = [c for c in shown["deck"]["cards"] if c["id"] == card1["id"]][0]
    _ok(core, "point-edit", {"root": str(root), "id": pc["source_refs"][0]["ref"], "if_match_digest": pc["source_digest"], "statement": "性能用例改版后的事实。", "confirm": True, "at": AT + "2", "by": "tester"})
    rp = _reproject(core, {"root": root, "did": did}, at=AT + "3")
    assert [c["card_id"] for c in rp["changed"]] == [pc["id"], "card_sources"]
    assert rp["untouched"] == 100 and len(rp["changed"]) == 2
    assert _show(core, {"root": root, "did": did})["state"] == "fresh"
    perf_gate.enforce([project, diff, digest])
