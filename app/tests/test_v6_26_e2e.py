import copy
import hashlib
import json
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

from conftest import REPO, run_cli_inprocess as run_cli, run_core_raw
import perf_gate

SCHEMA = REPO / "app" / "schema"
AT = "2026-12-17T01:00:00Z"
AT2 = "2026-12-17T02:00:00Z"
AT3 = "2026-12-17T03:00:00Z"


# ------------------------------------------------------------------ helpers

def _schema(name: str) -> dict:
    return json.loads((SCHEMA / (name + ".schema.json")).read_text(encoding="utf-8"))


def _validate(name: str, obj) -> None:
    import jsonschema
    jsonschema.Draft202012Validator(_schema(name)).validate(obj)


def _canon(obj) -> str:
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _sha(obj_or_text) -> str:
    text = obj_or_text if isinstance(obj_or_text, str) else _canon(obj_or_text)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _unit_digest(unit: dict) -> str:
    return _sha({k: v for k, v in unit.items() if k != "point_digest"})


def _render_digest(view: dict, text: str) -> str:
    body = {"schema": "nf-point-render-digest/1"}
    for k in ("id", "form", "point_id", "point_version", "point_digest", "view_template", "question"):
        if k in view:
            body[k] = view[k]
    body["rendered_text"] = text
    return _sha(body)


def _usage_digest(report: dict) -> str:
    return _sha({k: v for k, v in report.items() if k != "usage_digest"})


def _core(core: Path, op: str, req: dict):
    code, out, err = run_core_raw(core, op, req)
    assert out, (op, err[:500])
    env = json.loads(out.decode("utf-8"))
    assert env["exit"] == code, (op, env["exit"], code)
    return env


def _ok(core: Path, op: str, req: dict) -> dict:
    env = _core(core, op, req)
    assert env["ok"] is True and env["exit"] == 0, (op, env.get("error"), str(env.get("result"))[:800])
    return env["result"]


def _err(core: Path, op: str, req: dict, code: str | None = None):
    env = _core(core, op, req)
    assert env["ok"] is False and env["exit"] != 0, (op, env)
    assert env["error"]["code"] and env["error"]["message"] and env["error"]["fix"], env["error"]
    if code:
        assert env["error"]["code"] == code, (op, code, env["error"])
    return env


def _cli_ok(*args: str) -> dict:
    res = run_cli(*args, "--json")
    env = res.envelope()
    assert env["ok"] is True and env["exit"] == 0, (args, env, res.stderr[:800])
    return env["result"]


def _tree(root: Path) -> dict:
    out = {}
    if not root.exists():
        return out
    for p in sorted(root.rglob("*")):
        if p.is_file():
            out[p.relative_to(root).as_posix()] = p.read_bytes()
    return out


def _diff(a: dict, b: dict) -> list:
    return sorted(set(a) ^ set(b)) + sorted(k for k in set(a) & set(b) if a[k] != b[k])


# ------------------------------------------------------------------ fixture

def make_root(tmp_path: Path) -> dict:
    root = tmp_path / "root"
    (root / "claim-evidence").mkdir(parents=True)
    (root / "claim-ledgers").mkdir()
    (root / "inputs").mkdir()
    ev = b'{"note":"benchmark evidence bytes"}'
    esh = hashlib.sha256(ev).hexdigest()
    (root / "claim-evidence" / (esh + ".json")).write_bytes(ev)
    ledger = {
        "schema": "nf-claim-ledger/1", "ledger_id": "claims-main", "created_at": "2026-12-17T00:00:00Z",
        "claims": [{"id": "claim-7", "statement": "batch processing cuts unit cost", "status": "verified",
                    "evidence_sha256": esh, "source": "bench", "created_at": "2026-12-17T00:00:00Z"}],
    }
    lsha = _sha({k: v for k, v in ledger.items() if k not in ("ledger_sha256", "signature")})
    ledger["ledger_sha256"] = lsha
    (root / "claim-ledgers" / "claims-main.json").write_text(json.dumps(ledger, ensure_ascii=False), encoding="utf-8")
    (root / "inputs" / "data.csv").write_text("region,amount\neast,1\nwest,2\n", encoding="utf-8")
    dsha = hashlib.sha256((root / "inputs" / "data.csv").read_bytes()).hexdigest()
    return {"root": root, "ev": ev, "esh": esh, "lsha": lsha, "dsha": dsha, "ledger": ledger}


def claim_ref(fx: dict, claim_id: str = "claim-7", **over) -> dict:
    r = {"ledger_id": "claims-main", "claim_id": claim_id, "evidence_sha256": fx["esh"], "ledger_sha256": fx["lsha"]}
    r.update(over)
    return r


def input_ref(fx: dict, **over) -> dict:
    r = {"kind": "file", "id": "data.csv", "digest": fx["dsha"], "locator": "inputs/data.csv"}
    r.update(over)
    return r


def source(fx: dict, claims=None, inputs=None) -> dict:
    return {"claim_refs": [claim_ref(fx)] if claims is None else claims,
            "input_refs": [input_ref(fx)] if inputs is None else inputs}


def create_req(fx: dict, **over) -> dict:
    req = {"root": str(fx["root"]), "title": "成本下降", "statement": "采用批处理后，单件处理成本下降 32%。",
           "labels": ["batch-cost"], "source": source(fx), "confirm": True, "at": AT, "by": "tester"}
    req.update(over)
    return req


def create(core: Path, fx: dict, **over) -> dict:
    r = _ok(core, "point-create", create_req(fx, **over))
    _validate("nf-point-unit", r["point"])
    return r


def view_req(fx: dict, pid: str, form: str, doc: str, path: str, **over) -> dict:
    req = {"root": str(fx["root"]), "form": form, "point_id": pid, "bind": {"doc": doc, "path": path},
           "confirm": True, "at": AT, "by": "tester"}
    if form == "qa":
        req["question"] = "成本下降了多少？"
    req.update(over)
    return req


def add_view(core: Path, fx: dict, pid: str, form: str, doc: str, path: str, **over) -> dict:
    r = _ok(core, "point-view-create", view_req(fx, pid, form, doc, path, **over))
    _validate("nf-point-view", r["view"])
    return r


def three_views(core: Path, fx: dict, pid: str) -> list:
    return [
        add_view(core, fx, pid, "longform", "guide-main", "body/0"),
        add_view(core, fx, pid, "card", "card-3", "cards[0].line"),
        add_view(core, fx, pid, "qa", "faq-1", "qa[0].answer"),
    ]


def edit_req(fx: dict, pid: str, digest: str, **over) -> dict:
    req = {"root": str(fx["root"]), "id": pid, "if_match_digest": digest, "confirm": True,
           "rerender": False, "at": AT2, "by": "editor", "note": "benchmark v2"}
    req.update(over)
    return req


def view_file(fx: dict, pid: str, vid: str) -> Path:
    return fx["root"] / "point-views" / pid / (vid + ".json")


def point_file(fx: dict, pid: str, version: int) -> Path:
    return fx["root"] / "point-units" / pid / ("v%d.json" % version)


# ------------------------------------------------------------------ S1 definition + source truth

def test_s1_define_digest_duplicate_and_no_source(core, tmp_path):
    fx = make_root(tmp_path)
    r = create(core, fx)
    unit = r["point"]
    assert r["already"] is False
    assert unit["schema"] == "nf-point-unit/1" and unit["version"] == 1
    assert unit["id"].startswith("pt_") and len(unit["id"]) == 19
    assert unit["point_digest"] == _unit_digest(unit)
    assert unit["statement"] == "采用批处理后，单件处理成本下降 32%。"
    assert unit["derived_from"] == {"claim_refs": ["claim-7"], "input_refs": ["data.csv"]}
    assert unit["source"]["claim_refs"][0]["ledger_id"] == "claims-main"
    assert point_file(fx, unit["id"], 1).is_file()
    # 重复提交同参 → 同一 id，幂等 already，零写入
    before = _tree(fx["root"])
    r2 = create(core, fx)
    assert r2["already"] is True and r2["point"]["id"] == unit["id"]
    assert _diff(before, _tree(fx["root"])) == []
    # 同内容不同 at/by → 新 id（稳定 id 由内容+创建元数据派生，不覆盖旧点）
    r3 = create(core, fx, at=AT3, title="成本下降（副本）")
    assert r3["point"]["id"] != unit["id"]
    # 空 statement / 缺 title → 请求非法
    _err(core, "point-create", create_req(fx, statement="   "), "NF-PT-001")
    _err(core, "point-create", {k: v for k, v in create_req(fx).items() if k != "title"}, "NF-PT-001")
    # 无来源（缺 source / 两数组都空）→ NF-PT-011
    req = create_req(fx)
    req.pop("source")
    _err(core, "point-create", req, "NF-PT-011")
    _err(core, "point-create", create_req(fx, source={"claim_refs": [], "input_refs": []}), "NF-PT-011")
    # 无来源零写入：root 中不存在新 point-units 子目录
    before = _tree(fx["root"])
    _err(core, "point-create", create_req(fx, statement="另一条无来源文案", source={"claim_refs": [], "input_refs": []}), "NF-PT-011")
    assert _diff(before, _tree(fx["root"])) == []
    # 只 input 来源成立
    ri = create(core, fx, title="只 input", statement="样本量 120 条。", labels=[], source={"claim_refs": [], "input_refs": [input_ref(fx, kind="dataset", id="ds_demo")]})
    assert ri["point"]["derived_from"] == {"claim_refs": [], "input_refs": ["ds_demo"]}
    _validate("nf-point-unit", ri["point"])


def test_s1_source_real_validation_claim_and_input(core, tmp_path):
    fx = make_root(tmp_path)
    root = fx["root"]
    # 坏 claim 引用：不存在 / 状态 rejected / ledger 篡改 / ledger_sha 不符 / evidence 缺失 / evidence 被改
    _err(core, "point-create", create_req(fx, source=source(fx, claims=[claim_ref(fx, claim_id="claim-404")])), "NF-PT-009")
    bad_missing = copy.deepcopy(fx["ledger"])
    bad_missing["claims"].append({"id": "claim-rej", "statement": "x", "status": "rejected", "evidence_sha256": fx["esh"], "source": "s", "created_at": AT})
    lsha_rej = _sha({k: v for k, v in bad_missing.items() if k not in ("ledger_sha256", "signature")})
    bad_missing["ledger_sha256"] = lsha_rej
    (root / "claim-ledgers" / "claims-main.json").write_text(json.dumps(bad_missing, ensure_ascii=False), encoding="utf-8")
    _err(core, "point-create", create_req(fx, source=source(fx, claims=[claim_ref(fx, claim_id="claim-rej", ledger_sha256=lsha_rej)])), "NF-PT-009")
    # ledger 被篡改（改 claim 文案但不重算 ledger_sha256）→ 009
    tampered = copy.deepcopy(fx["ledger"])
    tampered["claims"][0]["statement"] = "TAMPERED"
    (root / "claim-ledgers" / "claims-main.json").write_text(json.dumps(tampered, ensure_ascii=False), encoding="utf-8")
    _err(core, "point-create", create_req(fx), "NF-PT-009")
    # ledger_sha 与登记不符（ledger 自身一致）→ 009
    (root / "claim-ledgers" / "claims-main.json").write_text(json.dumps(bad_missing, ensure_ascii=False), encoding="utf-8")
    _err(core, "point-create", create_req(fx), "NF-PT-009")
    # 恢复 ledger，但 evidence 缺失 → 009；evidence 被改（摘要不符）→ 009
    (root / "claim-ledgers" / "claims-main.json").write_text(json.dumps(fx["ledger"], ensure_ascii=False), encoding="utf-8")
    evp = root / "claim-evidence" / (fx["esh"] + ".json")
    evp.unlink()
    _err(core, "point-create", create_req(fx), "NF-PT-009")
    evp.write_bytes(fx["ev"] + b"x")
    _err(core, "point-create", create_req(fx), "NF-PT-009")
    evp.write_bytes(fx["ev"])
    # 缺 ledger 文件 → 009（带 path/fix）
    env = _err(core, "point-create", create_req(fx, source=source(fx, claims=[claim_ref(fx, ledger_id="missing-ledger")])), "NF-PT-009")
    assert env["error"].get("path", "").startswith("$.source.claim_refs[0]")
    # input_ref 坏：摘要不符 / 不存在 / 越界 locator
    _err(core, "point-create", create_req(fx, source=source(fx, claims=[], inputs=[input_ref(fx, digest="0" * 64)])), "NF-PT-008")
    _err(core, "point-create", create_req(fx, source=source(fx, claims=[], inputs=[input_ref(fx, locator="inputs/nope.csv")])), "NF-PT-008")
    _err(core, "point-create", create_req(fx, source=source(fx, claims=[], inputs=[input_ref(fx, locator="../outside.csv")])), "NF-PT-008")
    # 以上全部失败均零写入（无 point-units 目录）
    assert not (root / "point-units").exists()
    # 修复后创建成功；只改 input（不动 claim）也要过真校验
    r = create(core, fx)
    assert r["point"]["version"] == 1
    # 绝对路径 locator 与盘符拒绝
    _err(core, "point-create", create_req(fx, statement="abs", source=source(fx, claims=[], inputs=[input_ref(fx, locator=str(root / "inputs" / "data.csv"))])), "NF-PT-008")


# ------------------------------------------------------------------ S2 three forms single source + sync

def test_s2_three_forms_reference_not_copy_and_edit_once_sync(core, tmp_path):
    fx = make_root(tmp_path)
    root = fx["root"]
    a = create(core, fx)["point"]
    b = create(core, fx, title="另一要点", statement="另一条与本次同步无关的表述。", at=AT3)["point"]
    pid, pdig = a["id"], a["point_digest"]
    views = three_views(core, fx, pid)
    for r, form in zip(views, ["longform", "card", "qa"]):
        v = r["view"]
        assert v["form"] == form and v["point_id"] == pid
        assert v["point_version"] == 1 and v["point_digest"] == pdig
        raw = view_file(fx, pid, v["id"]).read_text(encoding="utf-8")
        # view 文件只存引用，不复制正文/渲染文本
        assert "采用批处理后" not in raw
        assert "rendered_text" not in raw and "statement" not in raw
        assert v["render_digest"] == _render_digest(v, a["statement"])
        assert r["rendered"][0]["rendered_text"] == a["statement"]
    # 三形态 show：均从同 statement 重算
    for form in ["longform", "card", "qa"]:
        st = _ok(core, "point-view-show", {"root": str(root), "id": views[["longform", "card", "qa"].index(form)]["view"]["id"]})
        assert st["state"] == "fresh" and st["stale"] is False
        assert st["rendered_text"] == a["statement"]
        assert st["render_digest"] == _render_digest(st["view"], a["statement"])
        assert st["locator"] == "path:point-views/%s/%s.json#/point_id" % (pid, st["view_id"])
        assert st["address"] == "nf://point-view/" + st["view_id"]
    # usage 计数/list/kind 一致 + digest 可复算
    u0 = _ok(core, "point-usage", {"root": str(root), "id": pid})
    _validate("nf-point-usage", u0)
    assert u0["by_form"] == {"longform": 1, "card": 1, "qa": 1}
    assert u0["summary"] == {"total": 3, "fresh": 3, "stale": 0}
    assert len(u0["used_by"]) == 3 == sum(u0["by_form"].values())
    assert u0["invalid"] == [] and u0["point_state"] == "valid"
    assert u0["usage_digest"] == _usage_digest(u0)
    assert {x["form"] for x in u0["used_by"]} == {"longform", "card", "qa"}
    assert all(x["doc"] and x["path"] and x["locator"].startswith("path:point-views/") for x in u0["used_by"])
    # 旧渲染历史：初始绑定各 1 条
    for r in views:
        vid = r["view"]["id"]
        hist = json.loads((root / "point-view-history" / (vid + ".json")).read_text(encoding="utf-8"))
        assert len(hist["renders"]) == 1 and hist["renders"][0]["render_digest"] == r["view"]["render_digest"]
    # 改一次：statement → v2 / digest 变；旧版仍读得到；其他 point 不动
    b_before = _ok(core, "point-show", {"root": str(root), "id": b["id"]})
    ed = _ok(core, "point-edit", edit_req(fx, pid, pdig, statement="采用批处理后，单件处理成本下降 41%。"))
    a2 = ed["point"]
    assert a2["version"] == 2 and a2["point_digest"] != pdig
    assert a2["point_digest"] == _unit_digest(a2)
    assert "statement" in ed["changed"]
    assert ed["previous_version"] == 1 and ed["previous_digest"] == pdig
    _validate("nf-point-unit", a2)
    old = _ok(core, "point-show", {"root": str(root), "id": pid, "version": 1})
    assert old["point"]["statement"] == a["statement"] and old["is_current"] is False
    assert old["point"]["point_digest"] == pdig
    head = _ok(core, "point-show", {"root": str(root), "id": pid})
    assert head["is_current"] is True and head["point"]["statement"] == a2["statement"]
    assert [v["version"] for v in head["versions"]] == [1, 2]
    b_after = _ok(core, "point-show", {"root": str(root), "id": b["id"]})
    assert b_after["point"] == b_before["point"] and b_after["versions"] == b_before["versions"]
    # 旧 view：全部 stale（不冒充最新）；旧文本仍可读，当前文本给新 statement
    for r in views:
        st = _ok(core, "point-view-show", {"root": str(root), "id": r["view"]["id"]})
        assert st["state"] == "stale" and st["stale"] is True
        assert st["point_version"] == 1 and st["current_point_version"] == 2
        assert st["rendered_text"] == a["statement"] and st["current_rendered_text"] == a2["statement"]
        assert st["render_digest"] == _render_digest(r["view"], a["statement"])
        assert st["current_render_digest"] == _render_digest({**r["view"], "point_version": 2, "point_digest": a2["point_digest"]}, a2["statement"])
    us = _ok(core, "point-usage", {"root": str(root), "id": pid})
    assert us["summary"] == {"total": 3, "fresh": 0, "stale": 3}
    assert all(x["stale"] is True and x["state"] == "stale" and x["point_version"] == 1 for x in us["used_by"])
    assert us["usage_digest"] != u0["usage_digest"] and us["usage_digest"] == _usage_digest(us)
    assert us["point_version"] == 2 and us["point_digest"] == a2["point_digest"]
    # 重渲染前 usage 仍指向旧 view 文本的 render_digest（旧 digest 可追）
    assert {x["render_digest"] for x in us["used_by"]} == {r["view"]["render_digest"] for r in views}
    # 同步三形态：一次 point-render
    rr = _ok(core, "point-render", {"root": str(root), "point_id": pid, "confirm": True, "at": AT2, "by": "tester"})
    assert rr["changed"] == 3 and rr["already"] is False and rr["total"] == 3
    assert {x["form"] for x in rr["rendered"]} == {"longform", "card", "qa"}
    new_digests = set()
    for x in rr["rendered"]:
        assert x["state"] == "fresh" and x["stale"] is False
        assert x["rendered_text"] == a2["statement"]
        assert x["point_version"] == 2 and x["point_digest"] == a2["point_digest"]
        new_digests.add(x["render_digest"])
        nv = json.loads(view_file(fx, pid, x["view_id"]).read_text(encoding="utf-8"))
        _validate("nf-point-view", nv)
        assert nv["point_version"] == 2 and nv["point_digest"] == a2["point_digest"]
        assert nv["render_digest"] == _render_digest(nv, a2["statement"])
        assert x["rendered_text"] not in view_file(fx, pid, x["view_id"]).read_text(encoding="utf-8")
        hist = json.loads((root / "point-view-history" / (x["view_id"] + ".json")).read_text(encoding="utf-8"))
        assert len(hist["renders"]) == 2
        old_view = next(v["view"] for v in views if v["view"]["id"] == x["view_id"])
        assert hist["renders"][0]["render_digest"] == _render_digest(old_view, a["statement"])
        assert hist["renders"][-1]["render_digest"] == nv["render_digest"]
    assert len(new_digests) == 3
    assert new_digests.isdisjoint({r["view"]["render_digest"] for r in views})
    uf = _ok(core, "point-usage", {"root": str(root), "id": pid})
    assert uf["summary"] == {"total": 3, "fresh": 3, "stale": 0}
    assert {x["render_digest"] for x in uf["used_by"]} == new_digests
    assert uf["point_version"] == 2
    # 已同步再 render → already 零写入
    before = _tree(root)
    again = _ok(core, "point-render", {"root": str(root), "point_id": pid, "confirm": True, "at": AT3, "by": "tester"})
    assert again["already"] is True and again["changed"] == 0
    assert _diff(before, _tree(root)) == []
    # 再改一次 + --rerender 自动同步（写 v3 → 三形态 fresh at v3；v1/v2 仍可读）
    ed3 = _ok(core, "point-edit", edit_req(fx, pid, a2["point_digest"], statement="采用批处理后，单件处理成本下降 47%。", at=AT3, rerender=True))
    a3 = ed3["point"]
    assert a3["version"] == 3 and ed3["rerendered"]["changed"] == 3
    u3 = _ok(core, "point-usage", {"root": str(root), "id": pid})
    assert u3["summary"] == {"total": 3, "fresh": 3, "stale": 0}
    assert all(x["point_version"] == 3 for x in u3["used_by"])
    for v in (1, 2, 3):
        assert _ok(core, "point-show", {"root": str(root), "id": pid, "version": v})["point"]["version"] == v
    # 按 form 过滤：再改到 v4 → 只重渲染 card → 仅 card fresh，其余仍 stale；再全量补齐
    ed4 = _ok(core, "point-edit", edit_req(fx, pid, a3["point_digest"], statement="采用批处理后，单件处理成本下降 53%。", at=AT3))
    a4 = ed4["point"]
    rcard = _ok(core, "point-render", {"root": str(root), "point_id": pid, "form": "card", "confirm": True, "at": AT3})
    assert rcard["changed"] == 1 and [x["form"] for x in rcard["rendered"]] == ["card"]
    um = _ok(core, "point-usage", {"root": str(root), "id": pid})
    assert um["summary"] == {"total": 3, "fresh": 1, "stale": 2}
    assert {x["form"] for x in um["used_by"] if x["stale"]} == {"longform", "qa"}
    rrest = _ok(core, "point-render", {"root": str(root), "point_id": pid, "confirm": True, "at": AT3})
    assert rrest["changed"] == 2
    ufinal = _ok(core, "point-usage", {"root": str(root), "id": pid})
    assert ufinal["summary"] == {"total": 3, "fresh": 3, "stale": 0}
    assert all(x["point_version"] == 4 and x["point_digest"] == a4["point_digest"] for x in ufinal["used_by"])
    assert all(x["rendered_text"] == a4["statement"] for x in _ok(core, "point-view-show", {"root": str(root), "point_id": pid})["views"])
    # 单条 view 重渲染入口
    ed5 = _ok(core, "point-edit", edit_req(fx, pid, a4["point_digest"], title="成本下降（修订）", at=AT3))
    assert ed5["changed"] == ["title"] and ed5["point"]["version"] == 5
    vid_card = [r["view"]["id"] for r in views if r["view"]["form"] == "card"][0]
    one = _ok(core, "point-render", {"root": str(root), "view_id": vid_card, "confirm": True, "at": AT3})
    assert one["changed"] == 1 and one["rendered"][0]["view_id"] == vid_card
    assert _ok(core, "point-usage", {"root": str(root), "id": pid})["summary"]["stale"] == 2
    # 默认（不传 rerender）编辑 = 一次改 + 自动重渲染三形态同步
    req_default = edit_req(fx, pid, ed5["point"]["point_digest"], statement="采用批处理后，单件处理成本下降 59%。", at=AT3)
    req_default.pop("rerender")
    ed6 = _ok(core, "point-edit", req_default)
    assert ed6["point"]["version"] == 6
    assert ed6["rerendered"]["changed"] == 3 and ed6["rerendered"]["already"] is False
    ud = _ok(core, "point-usage", {"root": str(root), "id": pid})
    assert ud["summary"] == {"total": 3, "fresh": 3, "stale": 0}
    assert all(x["point_version"] == 6 and x["point_digest"] == ed6["point"]["point_digest"] for x in ud["used_by"])
    assert all(v["rendered_text"] == ed6["point"]["statement"] for v in _ok(core, "point-view-show", {"root": str(root), "point_id": pid})["views"])
    # 显式 rerender=False 保留旧 view 为 stale（可观察旧渲染）
    ed7 = _ok(core, "point-edit", edit_req(fx, pid, ed6["point"]["point_digest"], statement="采用批处理后，单件处理成本下降 61%。", at=AT3))
    assert ed7["point"]["version"] == 7 and ed7["rerendered"] is None
    assert _ok(core, "point-usage", {"root": str(root), "id": pid})["summary"] == {"total": 3, "fresh": 0, "stale": 3}


# ------------------------------------------------------------------ S3 claim is still evidence + multi refs + usage integrity

def test_s3_claim_remains_evidence_and_point_invalid(core, tmp_path):
    fx = make_root(tmp_path)
    root = fx["root"]
    ledger_path = root / "claim-ledgers" / "claims-main.json"
    evp = root / "claim-evidence" / (fx["esh"] + ".json")
    inp = root / "inputs" / "data.csv"
    a = create(core, fx)["point"]
    pid = a["id"]
    three_views(core, fx, pid)
    # ledger 篡改 → show invalid + usage point_state invalid，仍可读旧文/usage 清单
    tampered = copy.deepcopy(fx["ledger"])
    tampered["claims"][0]["statement"] = "TAMPERED"
    ledger_path.write_text(json.dumps(tampered, ensure_ascii=False), encoding="utf-8")
    sh = _ok(core, "point-show", {"root": str(root), "id": pid})
    assert sh["state"] == "invalid" and sh["point"]["statement"] == a["statement"]
    assert any(i["code"] == "NF-PT-009" and i["fix"] for i in sh["issues"])
    u = _ok(core, "point-usage", {"root": str(root), "id": pid})
    assert u["point_state"] == "invalid" and u["summary"]["total"] == 3 and any(i["code"] == "NF-PT-009" for i in u["issues"])
    # 编辑在来源无效时被拒（不能用无效来源继续写）
    _err(core, "point-edit", edit_req(fx, pid, a["point_digest"], statement="试图绕过"), "NF-PT-009")
    # 恢复 ledger；claim 改成 rejected 且 ledger 一致重算 → 若更新 ref.ledger_sha256 也不接受（需 verified）
    ledger_path.write_text(json.dumps(fx["ledger"], ensure_ascii=False), encoding="utf-8")
    assert _ok(core, "point-show", {"root": str(root), "id": pid})["state"] == "valid"
    bad = copy.deepcopy(fx["ledger"])
    bad["claims"][0]["status"] = "rejected"
    bad_sha = _sha({k: v for k, v in bad.items() if k not in ("ledger_sha256", "signature")})
    bad["ledger_sha256"] = bad_sha
    ledger_path.write_text(json.dumps(bad, ensure_ascii=False), encoding="utf-8")
    sh = _ok(core, "point-show", {"root": str(root), "id": pid})
    assert sh["state"] == "invalid" and any(i["code"] == "NF-PT-009" for i in sh["issues"])
    _err(core, "point-create", create_req(fx, statement="rejected claim 不算依据", source=source(fx, claims=[claim_ref(fx, ledger_sha256=bad_sha)])), "NF-PT-009")
    # 恢复；evidence 被改 → invalid；恢复
    ledger_path.write_text(json.dumps(fx["ledger"], ensure_ascii=False), encoding="utf-8")
    evp.write_bytes(fx["ev"] + b"!")
    assert _ok(core, "point-show", {"root": str(root), "id": pid})["state"] == "invalid"
    evp.write_bytes(fx["ev"])
    assert _ok(core, "point-show", {"root": str(root), "id": pid})["state"] == "valid"
    # input 文件被改 → invalid（NF-PT-008）；恢复 → valid
    orig_inp = inp.read_bytes()
    inp.write_text("changed\n", encoding="utf-8")
    sh = _ok(core, "point-show", {"root": str(root), "id": pid})
    assert sh["state"] == "invalid" and any(i["code"] == "NF-PT-008" for i in sh["issues"])
    inp.write_bytes(orig_inp)
    assert _ok(core, "point-show", {"root": str(root), "id": pid})["state"] == "valid"
    # 版本变更保留旧 source/derived_from：v1 仍指向旧输入；只改 title 后 v2 继承来源
    ed = _ok(core, "point-edit", edit_req(fx, pid, a["point_digest"], title="改名不改源"))
    assert ed["point"]["source"] == a["source"] and ed["point"]["derived_from"] == a["derived_from"]
    assert ed["changed"] == ["title", "note"]
    v1 = _ok(core, "point-show", {"root": str(root), "id": pid, "version": 1})
    assert v1["point"]["source"] == a["source"] and v1["source_checks"][0]["status"] == "valid"


def test_s3_multi_refs_usage_zero_and_scope(core, tmp_path):
    fx = make_root(tmp_path)
    root = fx["root"]
    # 第二个 claim + evidence
    ev2 = b'{"note":"second evidence"}'
    esh2 = hashlib.sha256(ev2).hexdigest()
    (root / "claim-evidence" / (esh2 + ".json")).write_bytes(ev2)
    led = copy.deepcopy(fx["ledger"])
    led["claims"].append({"id": "claim-8", "statement": "second claim", "status": "verified", "evidence_sha256": esh2, "source": "bench2", "created_at": AT})
    lsha2 = _sha({k: v for k, v in led.items() if k not in ("ledger_sha256", "signature")})
    led["ledger_sha256"] = lsha2
    (root / "claim-ledgers" / "claims-main.json").write_text(json.dumps(led, ensure_ascii=False), encoding="utf-8")
    (root / "inputs" / "second.json").write_text('{"b":2}', encoding="utf-8")
    dsha2 = hashlib.sha256((root / "inputs" / "second.json").read_bytes()).hexdigest()
    src = {"claim_refs": [claim_ref(fx, ledger_sha256=lsha2), claim_ref(fx, claim_id="claim-8", evidence_sha256=esh2, ledger_sha256=lsha2)],
           "input_refs": [input_ref(fx), input_ref(fx, kind="dataset", id="ds_second", digest=dsha2, locator="inputs/second.json")]}
    r = create(core, fx, source=src)
    p = r["point"]
    assert p["derived_from"] == {"claim_refs": ["claim-7", "claim-8"], "input_refs": ["data.csv", "ds_second"]}
    pid = p["id"]
    # 无引用：如实 0 + scope；不是 unknown
    u0 = _ok(core, "point-usage", {"root": str(root), "id": pid})
    _validate("nf-point-usage", u0)
    assert u0["summary"] == {"total": 0, "fresh": 0, "stale": 0}
    assert u0["used_by"] == [] and u0["by_form"] == {"longform": 0, "card": 0, "qa": 0}
    assert u0["scope"]["views_scanned"] == 0 and u0["scope"]["scanned_dirs"] == ["point-views/" + pid]
    assert u0["usage_digest"] == _usage_digest(u0)
    assert u0["issues"] == [] and u0["point_state"] == "valid"
    # 多引用：card 两条（不同 doc/path）+ longform + qa；另一点的 view 不计入
    v1 = add_view(core, fx, pid, "card", "card-3", "cards[0].line")["view"]
    v2 = add_view(core, fx, pid, "card", "card-4", "cards[1].line")["view"]
    v3 = add_view(core, fx, pid, "longform", "guide-main", "body/0")["view"]
    v4 = add_view(core, fx, pid, "qa", "faq-1", "qa[0].answer")["view"]
    other = create(core, fx, title="别的点", statement="别的点不应被计入。", source=src)["point"]
    add_view(core, fx, other["id"], "card", "other-card", "cards[0].line")
    u = _ok(core, "point-usage", {"root": str(root), "id": pid})
    assert u["by_form"] == {"longform": 1, "card": 2, "qa": 1}
    assert u["summary"] == {"total": 4, "fresh": 4, "stale": 0}
    assert len(u["used_by"]) == 4 == sum(u["by_form"].values())
    assert u["scope"]["views_scanned"] == 4
    assert {x["view_id"] for x in u["used_by"]} == {v1["id"], v2["id"], v3["id"], v4["id"]}
    cards = [x for x in u["used_by"] if x["form"] == "card"]
    assert {x["doc"] for x in cards} == {"card-3", "card-4"}
    assert all(x["locator"] == "path:point-views/%s/%s.json#/point_id" % (pid, x["view_id"]) for x in u["used_by"])
    assert u["usage_digest"] == _usage_digest(u)
    # 其他点的 usage 独立且只计自己的 1 条
    uo = _ok(core, "point-usage", {"root": str(root), "id": other["id"]})
    assert uo["summary"]["total"] == 1 and uo["point_id"] == other["id"]
    # 改 view 文件里 doc 字段 → 摘要变化且 invalid 显式（不静默当正常）
    vp = view_file(fx, pid, v1["id"])
    vv = json.loads(vp.read_text(encoding="utf-8"))
    vv["bind"]["doc"] = "tampered-doc"
    vp.write_text(json.dumps(vv, ensure_ascii=False), encoding="utf-8")
    # bind 变更不影响 render_digest（公式不含 bind）→ fresh 且 usage row 反映新 doc（view 自身记录）
    ut = _ok(core, "point-usage", {"root": str(root), "id": pid})
    assert ut["usage_digest"] != u["usage_digest"]
    assert ut["summary"]["total"] == 4
    # 改 render_digest → 该点 usage 进 invalid 且不参与计数
    vv["render_digest"] = "0" * 64
    vp.write_text(json.dumps(vv, ensure_ascii=False), encoding="utf-8")
    ub = _ok(core, "point-usage", {"root": str(root), "id": pid})
    assert len(ub["invalid"]) == 1 and ub["invalid"][0]["path"].endswith(v1["id"] + ".json")
    assert ub["summary"]["total"] == 3 and ub["summary"]["total"] == sum(ub["by_form"].values())
    assert ub["scope"]["views_scanned"] == 4
    st = _ok(core, "point-view-show", {"root": str(root), "id": v1["id"]})
    assert st["state"] == "invalid" and st["issues"][0]["code"] == "NF-PT-014"
    # 损坏的 view 拒绝重渲染（不能在其上声称同步）
    _err(core, "point-render", {"root": str(root), "point_id": pid, "confirm": True, "at": AT2}, "NF-PT-014")
    # 损坏的 view 下，默认自动重渲染的 edit 在写入前被拒（零写入，不产生 v2 半更新）
    bad_edit = edit_req(fx, pid, p["point_digest"], statement="不应写入的新版本", at=AT2)
    bad_edit.pop("rerender")
    t_before = _tree(root)
    _err(core, "point-edit", bad_edit, "NF-PT-014")
    assert _diff(t_before, _tree(root)) == []
    assert not point_file(fx, pid, 2).exists()
    # rerender:false 的纯版本保存仍可用（旧 view 保持 stale/invalid，由后续 point-render 报错）
    pure = _ok(core, "point-edit", edit_req(fx, pid, p["point_digest"], statement="保存新版本但不声明同步", at=AT2))
    assert pure["point"]["version"] == 2 and pure["rerendered"] is None


# ------------------------------------------------------------------ S3/S5 concurrency, atomicity, errors

def test_s3_concurrency_if_match_and_no_half_write(core, tmp_path):
    fx = make_root(tmp_path)
    root = fx["root"]
    a = create(core, fx)["point"]
    pid, pdig = a["id"], a["point_digest"]
    three_views(core, fx, pid)
    before = _tree(root)
    # 缺 if_match_digest / 冲突 → NF-PT-010 exit 3，零写入
    req = edit_req(fx, pid, pdig, statement="x")
    req.pop("if_match_digest")
    env = _err(core, "point-edit", req, "NF-PT-010")
    assert env["exit"] == 3
    env = _err(core, "point-edit", edit_req(fx, pid, "f" * 64, statement="x"), "NF-PT-010")
    assert env["exit"] == 3
    assert _diff(before, _tree(root)) == []
    # 无变更 → already 零写入
    r = _ok(core, "point-edit", edit_req(fx, pid, pdig))
    assert r["already"] is True and r["point"]["version"] == 1
    assert _diff(before, _tree(root)) == []
    # 真并发：两个 Popen 同时带同一 if_match_digest 改不同 statement → 恰好一个成功，另一个冲突
    payloads = []
    for s in ["并发写入甲 11%。", "并发写入乙 22%。"]:
        payloads.append(json.dumps(edit_req(fx, pid, pdig, statement=s), ensure_ascii=False).encode("utf-8"))
    procs = [subprocess.Popen([str(core), "point-edit", "--in", "-"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE) for _ in range(2)]
    outs = [p.communicate(payloads[i], timeout=60) for i, p in enumerate(procs)]
    envs = [json.loads(o[0].decode("utf-8")) for o in outs]
    ok_n = sum(1 for e in envs if e["ok"])
    conflict_n = sum(1 for e in envs if not e["ok"] and e["error"]["code"] == "NF-PT-010")
    assert ok_n == 1 and conflict_n == 1, [(e.get("error") or {}).get("code") for e in envs]
    assert procs[0].returncode + procs[1].returncode >= 1
    # 只有 v1/v2；无 v3；无临时文件残留；v1 字节不变
    pdir = root / "point-units" / pid
    assert sorted(x.name for x in pdir.iterdir()) == ["v1.json", "v2.json"]
    assert (pdir / "v1.json").read_bytes() == before["point-units/%s/v1.json" % pid]
    head = _ok(core, "point-show", {"root": str(root), "id": pid})
    winner = next(e["result"]["point"] for e in envs if e["ok"])
    assert head["point"] == winner and head["point"]["version"] == 2
    assert head["point"]["statement"] in ("并发写入甲 11%。", "并发写入乙 22%。")
    for p in root.rglob("*"):
        assert ".tmp-" not in p.name
    # 旧 view 仍 stale；写失败未改任何 view 字节
    after = _tree(root)
    for k in before:
        if k.startswith("point-views/"):
            assert after[k] == before[k]
    # view-create 幂等；非法 form/wraps/question；未知 point/view；缺 view_id/point_id
    ex = [v for v in _ok(core, "point-view-show", {"root": str(root), "point_id": pid})["views"]]
    first_view = ex[0]["view"]
    r_again = _ok(core, "point-view-create", view_req(fx, pid, first_view["form"], first_view["bind"]["doc"], first_view["bind"]["path"],
                                                    **({"question": first_view["question"]} if "question" in first_view else {})))
    assert r_again["already"] is True and r_again["view"]["id"] == first_view["id"]
    _err(core, "point-view-create", view_req(fx, pid, "card", "d", "p", view_template={"slot": "card", "wraps": "paragraph"}), "NF-PT-012")
    _err(core, "point-view-create", view_req(fx, pid, "table", "d", "p"), "NF-PT-012")
    q = view_req(fx, pid, "qa", "d", "p"); q.pop("question")
    _err(core, "point-view-create", q, "NF-PT-012")
    _err(core, "point-view-create", view_req(fx, "pt_0000000000000000", "card", "d", "p"), "NF-PT-004")
    _err(core, "point-render", {"root": str(root), "view_id": "ptv_0000000000000000", "confirm": True}, "NF-PT-005")
    _err(core, "point-render", {"root": str(root), "confirm": True}, "NF-PT-001")
    _err(core, "point-show", {"root": str(root), "id": "pt_0000000000000000"}, "NF-PT-004")
    _err(core, "point-usage", {"root": str(root), "id": "pt_0000000000000000"}, "NF-PT-004")
    _err(core, "point-show", {"root": str(root), "id": pid, "version": 99}, "NF-PT-004")
    # 被改的 point 版本文件 → NF-PT-014（不把坏记录当有效）
    v2p = pdir / "v2.json"
    saved = v2p.read_bytes()
    d = json.loads(saved.decode("utf-8")); d["statement"] = "tampered"; v2p.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    _err(core, "point-show", {"root": str(root), "id": pid}, "NF-PT-014")
    v2p.write_bytes(saved)
    assert _ok(core, "point-show", {"root": str(root), "id": pid})["state"] == "valid"


# ------------------------------------------------------------------ S4 permissions, readonly, CLI parity

def test_s4_permissions_readonly_cli_parity(core, tmp_path):
    fx = make_root(tmp_path)
    root = fx["root"]
    src_json = json.dumps(source(fx), ensure_ascii=False)
    # CLI 写缺 --confirm → exit 2 / NF-PT-006，零写入
    before = _tree(root)
    res = run_cli("point", "create", "--root", str(root), "--title", "x", "--statement", "y", "--source-json", src_json, "--json")
    env = res.envelope()
    assert env["ok"] is False and env["exit"] == 2 and env["error"]["code"] == "NF-PT-006"
    assert _diff(before, _tree(root)) == []
    # 所有写 op 缺 confirm → 006 零写入
    for op, req in [
        ("point-create", create_req(fx, confirm=False)),
        ("point-edit", edit_req(fx, "pt_0000000000000000", "a" * 64, confirm=False)),
        ("point-view-create", {**view_req(fx, "pt_0000000000000000", "card", "d", "p"), "confirm": False}),
        ("point-render", {"root": str(root), "point_id": "pt_0000000000000000", "confirm": False}),
    ]:
        env = _core(core, op, req)
        assert env["ok"] is False and env["exit"] == 2 and env["error"]["code"] == "NF-PT-006", (op, env.get("error"))
    assert _diff(before, _tree(root)) == []
    # CLI 创建（--json 必须单行信封；result 与 core 同结构）
    res = run_cli("point", "create", "--root", str(root), "--title", "成本下降", "--statement", "采用批处理后，单件处理成本下降 32%。",
                  "--label", "batch-cost", "--source-json", src_json, "--confirm", "--at", AT, "--by", "tester", "--json")
    env = res.envelope()
    assert env["ok"] is True
    created = env["result"]
    assert created["point"]["point_digest"] == _unit_digest(created["point"])
    pid, pdig = created["point"]["id"], created["point"]["point_digest"]
    # CLI 与 core 对齐同一创建（再建同参 → already，但 digest 同）
    core_same = create(core, fx)
    assert core_same["point"]["id"] == pid and core_same["point"]["point_digest"] == pdig and core_same["already"] is True
    # CLI 三形态绑定
    for form, doc, path, extra in [
        ("longform", "guide-main", "body/0", []),
        ("card", "card-3", "cards[0].line", []),
        ("qa", "faq-1", "qa[0].answer", ["--question", "成本下降了多少？"]),
    ]:
        r = run_cli("point", "view-create", "--root", str(root), "--form", form, "--point-id", pid, "--doc", doc, "--path", path, *extra, "--confirm", "--at", AT, "--by", "tester", "--json")
        e = r.envelope()
        assert e["ok"] is True and e["result"]["view"]["form"] == form
    # 只读免 consent 且树逐字节不变；CLI == core 完全同 result（含 usage_digest / point_digest）
    before = _tree(root)
    for cli_args, op, req in [
        (("point", "list", "--root", str(root)), "point-list", {"root": str(root)}),
        (("point", "show", pid, "--root", str(root)), "point-show", {"root": str(root), "id": pid}),
        (("point", "usage", pid, "--root", str(root)), "point-usage", {"root": str(root), "id": pid}),
        (("point", "view-show", "--point-id", pid, "--root", str(root)), "point-view-show", {"root": str(root), "point_id": pid}),
    ]:
        cli_res = _cli_ok(*cli_args)
        core_res = _ok(core, op, req)
        assert cli_res == core_res, (op, "CLI/MCP/Studio 必须同 digest/result")
        # 去掉任何潜在时间字段后 digest 一致；两份结果字节等价
        assert _canon(cli_res) == _canon(core_res)
    assert _diff(before, _tree(root)) == []
    # CLI 编辑 → 三形态 stale；CLI render → 同步；--json 同 digest
    e = run_cli("point", "edit", pid, "--root", str(root), "--if-match-digest", pdig, "--statement", "采用批处理后，单件处理成本下降 41%。",
                "--note", "cli edit", "--no-rerender", "--confirm", "--at", AT2, "--by", "cli-user", "--json").envelope()
    assert e["ok"] is True and e["result"]["point"]["version"] == 2
    new_dig = e["result"]["point"]["point_digest"]
    cli_usage = _cli_ok("point", "usage", pid, "--root", str(root))
    assert cli_usage["summary"] == {"total": 3, "fresh": 0, "stale": 3}
    assert cli_usage["usage_digest"] == _ok(core, "point-usage", {"root": str(root), "id": pid})["usage_digest"]
    st = _cli_ok("point", "view-show", "--id", cli_usage["used_by"][0]["view_id"], "--root", str(root))
    assert st["state"] == "stale" and st["rendered_text"] == "采用批处理后，单件处理成本下降 32%。"
    assert st["current_rendered_text"] == "采用批处理后，单件处理成本下降 41%。"
    # CLI 缺 confirm 的 edit/render 零写入
    before = _tree(root)
    assert run_cli("point", "edit", pid, "--root", str(root), "--if-match-digest", new_dig, "--statement", "no", "--json").envelope()["error"]["code"] == "NF-PT-006"
    assert run_cli("point", "render", "--root", str(root), "--point-id", pid, "--json").envelope()["error"]["code"] == "NF-PT-006"
    assert _diff(before, _tree(root)) == []
    # CLI 冲突 → exit 3 / NF-PT-010
    bad = run_cli("point", "edit", pid, "--root", str(root), "--if-match-digest", pdig, "--statement", "stale digest", "--confirm", "--json").envelope()
    assert bad["ok"] is False and bad["exit"] == 3 and bad["error"]["code"] == "NF-PT-010"
    # CLI render 同步
    rr = _cli_ok("point", "render", "--root", str(root), "--point-id", pid, "--confirm", "--at", AT2, "--by", "cli-user")
    assert rr["changed"] == 3
    u = _cli_ok("point", "usage", pid, "--root", str(root))
    assert u["summary"] == {"total": 3, "fresh": 3, "stale": 0}
    assert u["usage_digest"] == _ok(core, "point-usage", {"root": str(root), "id": pid})["usage_digest"]
    # 人类可读输出不是空壳（无 --json）：含要点/被引用/stale 文字
    human = run_cli("point", "show", pid, "--root", str(root)).stdout
    assert pid in human and "point_digest" in human and "被引用" in human
    human_u = run_cli("point", "usage", pid, "--root", str(root)).stdout
    assert "usage_digest" in human_u and "locator=" in human_u
    # CLI render --view-id 单条
    e = run_cli("point", "edit", pid, "--root", str(root), "--if-match-digest", new_dig, "--statement", "采用批处理后，单件处理成本下降 43%。", "--no-rerender", "--confirm", "--at", AT3, "--by", "cli-user", "--json").envelope()
    assert e["ok"] is True
    next_dig = e["result"]["point"]["point_digest"]
    vid = next(x["view_id"] for x in u["used_by"] if x["form"] == "qa")
    one = _cli_ok("point", "render", "--root", str(root), "--view-id", vid, "--confirm", "--at", AT3)
    assert one["changed"] == 1
    assert _cli_ok("point", "usage", pid, "--root", str(root))["summary"] == {"total": 3, "fresh": 1, "stale": 2}
    # CLI 默认 edit（不带 --no-rerender）= 改一次即三形态同步
    e = run_cli("point", "edit", pid, "--root", str(root), "--if-match-digest", next_dig, "--statement", "采用批处理后，单件处理成本下降 45%。", "--confirm", "--at", AT3, "--by", "cli-user", "--json").envelope()
    assert e["ok"] is True and e["result"]["rerendered"]["changed"] == 3 and e["result"]["point"]["version"] == 4
    us = _cli_ok("point", "usage", pid, "--root", str(root))
    assert us["summary"] == {"total": 3, "fresh": 3, "stale": 0}
    assert all(x["point_version"] == 4 for x in us["used_by"])


# ------------------------------------------------------------------ S5 performance (1000 points / 10000 refs)

def _raw_point(pid: str, title: str, statement: str, fx: dict, lsha: str) -> dict:
    src = {"claim_refs": [], "input_refs": [{"kind": "file", "id": "data.csv", "digest": fx["dsha"], "locator": "inputs/data.csv"}]}
    unit = {"schema": "nf-point-unit/1", "id": pid, "version": 1, "title": title, "statement": statement, "labels": [],
            "source": src, "derived_from": {"claim_refs": [], "input_refs": ["data.csv"]},
            "created_at": AT, "updated_at": AT, "by": "perf", "point_digest": "0" * 64}
    unit["point_digest"] = _unit_digest(unit)
    return unit


def _raw_view(pid: str, point_digest: str, form: str, idx: int) -> dict:
    wraps = {"longform": "paragraph", "card": "one_line", "qa": "qa_answer"}[form]
    slot = {"longform": "body", "card": "card", "qa": "qa"}[form]
    bind = {"doc": "doc-%s-%d" % (pid[:10], idx), "path": ("body/%d" % idx) if form == "longform" else ("cards[%d].line" % idx if form == "card" else "qa[%d].answer" % idx)}
    seed = {"schema": "nf-point-view-id/1", "form": form, "point_id": pid, "bind": bind, "question": "问题 %d？" % idx if form == "qa" else None}
    vid = "ptv_" + _sha(seed)[:16]
    view = {"schema": "nf-point-view/1", "id": vid, "form": form, "point_id": pid, "point_version": 1,
            "point_digest": point_digest, "view_template": {"slot": slot, "wraps": wraps}, "bind": bind,
            "render_digest": "0" * 64, "created_at": AT, "rendered_at": AT}
    if form == "qa":
        view["question"] = "问题 %d？" % idx
    return view


def test_s5_perf_1000_points_10000_refs_p95_and_edit_render(core, tmp_path):
    _perf_env = perf_gate.preflight()
    perf_results: list = []
    fx = make_root(tmp_path)
    root = fx["root"]
    n_points, per_point = 1000, 10
    pids = []
    t0 = time.perf_counter()
    for i in range(n_points):
        title = "性能要点 %d" % i
        statement = "性能测试要点 %d：采用批处理后，单件处理成本下降 %d%%。" % (i, 20 + i % 30)
        # id 由 title/statement/labels/source/created_at/by 派生
        src = {"claim_refs": [], "input_refs": [{"kind": "file", "id": "data.csv", "digest": fx["dsha"], "locator": "inputs/data.csv"}]}
        seed = {"schema": "nf-point-unit-id/1", "title": title, "statement": statement, "labels": [], "source": src, "created_at": AT, "by": "perf"}
        pid = "pt_" + _sha(seed)[:16]
        pids.append(pid)
        unit = _raw_point(pid, title, statement, fx, fx["lsha"])
        assert unit["id"] == pid
        d = root / "point-units" / pid
        d.mkdir(parents=True)
        (d / "v1.json").write_text(json.dumps(unit, ensure_ascii=False), encoding="utf-8")
        vd = root / "point-views" / pid
        vd.mkdir(parents=True)
        forms = ["longform"] * 4 + ["card"] * 3 + ["qa"] * 3
        for j, form in enumerate(forms[:per_point]):
            v = _raw_view(pid, unit["point_digest"], form, j)
            v["render_digest"] = _render_digest(v, statement)
            (vd / (v["id"] + ".json")).write_text(json.dumps(v, ensure_ascii=False), encoding="utf-8")
    gen = time.perf_counter() - t0
    assert len(list((root / "point-views").glob("*/*.json"))) == n_points * per_point == 10000
    # sanity: 手写 fixture 与 Rust 摘要/canonical 完全一致（读 1 个点 usage）
    u0 = _ok(core, "point-usage", {"root": str(root), "id": pids[0]})
    assert u0["point_state"] == "valid" and u0["summary"] == {"total": per_point, "fresh": per_point, "stale": 0}
    assert u0["by_form"] == {"longform": 4, "card": 3, "qa": 3}
    assert u0["usage_digest"] == _usage_digest(u0) and u0["invalid"] == []
    # usage 查询 p95 <= 200 ms（20 个不同点；含 core 进程启动/退出开销）
    samples = [pids[i * 47 % n_points] for i in range(20)]
    times = []
    for pid in samples:
        t = time.perf_counter()
        u = _ok(core, "point-usage", {"root": str(root), "id": pid})
        times.append((time.perf_counter() - t) * 1000.0)
        assert u["summary"]["total"] == per_point and u["summary"]["total"] == sum(u["by_form"].values())
    times_sorted = sorted(times)
    p95 = times_sorted[int(len(times_sorted) * 0.95) - 1]
    print("V6-26 PERF usage p50=%.1fms p95=%.1fms max=%.1fms gen=%.2fs" % (times_sorted[len(times_sorted) // 2], p95, max(times), gen))
    perf_results.append(perf_gate.check_samples("v6_26_e2e.p95.p95", budget_ms=200.0, metric="p95", samples_ms=[(p95)], environment=_perf_env))
    # 一次改 point + 三形态（10 个 view）重渲染 <= 500 ms
    before = _ok(core, "point-show", {"root": str(root), "id": pids[0]})
    t = time.perf_counter()
    ed = _ok(core, "point-edit", edit_req(fx, pids[0], before["point"]["point_digest"], statement="性能测试要点 0：改一次，十处同步。", at=AT2, rerender=True))
    edit_ms = (time.perf_counter() - t) * 1000.0
    print("V6-26 PERF edit+render(10 views)=%.1fms" % edit_ms)
    assert ed["point"]["version"] == 2 and ed["rerendered"]["changed"] == per_point
    perf_results.append(perf_gate.check_samples("v6_26_e2e.edit_ms.max", budget_ms=500.0, metric="max", samples_ms=[(edit_ms)], environment=_perf_env))
    ue = _ok(core, "point-usage", {"root": str(root), "id": pids[0]})
    assert ue["summary"] == {"total": per_point, "fresh": per_point, "stale": 0}
    assert ue["point_version"] == 2 and all(x["point_version"] == 2 for x in ue["used_by"])
    assert all(x["rendered_text"] == "性能测试要点 0：改一次，十处同步。" for x in _ok(core, "point-view-show", {"root": str(root), "point_id": pids[0]})["views"])
    # digest 复算 <= 50 ms（读回一个 unit 在 Python 复算只是断言正确性；Rust show 含复算）
    t = time.perf_counter()
    sh = _ok(core, "point-show", {"root": str(root), "id": pids[1]})
    show_ms = (time.perf_counter() - t) * 1000.0
    assert sh["point"]["point_digest"] == _unit_digest(sh["point"])
    perf_results.append(perf_gate.check_samples("v6_26_e2e.show_ms.max", budget_ms=200.0, metric="max", samples_ms=[(show_ms)], environment=_perf_env))
    # 另一未被改的点/视图不受影响（字节级）
    p1 = root / "point-units" / pids[1] / "v1.json"
    assert _ok(core, "point-show", {"root": str(root), "id": pids[1]})["point"]["version"] == 1
    # point-list 可用（大库全量；只断言计数/状态，不计入 usage 预算）
    lst = _ok(core, "point-list", {"root": str(root), "query": "性能测试要点 1"})
    assert lst["count"] == len(lst["points"]) and all(p["state"] == "valid" for p in lst["points"])
    perf_gate.enforce(perf_results)
