"""V7-35 卡片回写源 e2e（14 道）。

S1 closed schema/fixtures/示例摘要/错误码；S2 真实 unit → 初始派生（多卡同源可读）；
S3 preview/edit --preview 两路：卡片 diff + writeback 源 diff + affected；only_card source_diff=null 零写；
S4 apply 写闸/分流：writeback 升源 revision、旧 text/digest 保留进 unit.history、卡 rebased、同源卡 stale+reproject；
only_card 只写卡、only_this_form=true/local override、unit 原始字节/digest/revision/history 绝对不变；
S5 stale（旧预览/卡/源变更）、tamper fail-closed、undo（writeback/only_card）、verify、CLI/perf/回归/LF。
"""
from __future__ import annotations

import copy
import hashlib
import json
import shutil
import sys
import time
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from conftest import CLI_DIR, REPO, SCHEMA_DIR, run_cli_inprocess as run_cli

sys.path.insert(0, str(CLI_DIR))
from nf_app import card_writeback as cw  # noqa: E402
from nf_app.canonical import digest, sha256_hex  # noqa: E402
from nf_app.errors import AppError  # noqa: E402
import perf_gate

PLAN_DOC = REPO / ".nf-logs" / "plans" / "2026-12-15_V7-35_CARD_WRITEBACK_SOURCE_TOP_BENCHMARK.md"
CLI_DOC = REPO / "app" / "docs" / "CLI.md"
SCHEMA_DIR_CWB = SCHEMA_DIR / "card_writeback"
FX_DIR = REPO / "app" / "fixtures" / "card_writeback"
FX_ROOT = FX_DIR / "root"
EXAMPLES = json.loads((FX_DIR / "examples.json").read_text(encoding="utf-8"))
SCHEMA_FILES = sorted([
    "nf-writeback-unit.schema.json", "nf-writeback-card.schema.json", "nf-writeback-preview.schema.json",
    "nf-writeback-receipt.schema.json", "nf-writeback-undo.schema.json", "nf-writeback-show.schema.json",
    "nf-writeback-verify.schema.json", "nf-writeback-derive-result.schema.json",
    "nf-writeback-apply-result.schema.json", "nf-writeback-reproject-result.schema.json",
    "nf-writeback-unit-create-result.schema.json",
])
SCHEMA_BY_ID = {
    "nf-writeback-unit/1": "nf-writeback-unit.schema.json",
    "nf-writeback-card/1": "nf-writeback-card.schema.json",
    "nf-writeback-preview/1": "nf-writeback-preview.schema.json",
    "nf-writeback-receipt/1": "nf-writeback-receipt.schema.json",
    "nf-writeback-undo/1": "nf-writeback-undo.schema.json",
    "nf-writeback-show/1": "nf-writeback-show.schema.json",
    "nf-writeback-verify/1": "nf-writeback-verify.schema.json",
    "nf-writeback-derive-result/1": "nf-writeback-derive-result.schema.json",
    "nf-writeback-apply-result/1": "nf-writeback-apply-result.schema.json",
    "nf-writeback-reproject-result/1": "nf-writeback-reproject-result.schema.json",
    "nf-writeback-unit-create-result/1": "nf-writeback-unit-create-result.schema.json",
}
WBS_CODES = {"NF-WBS-001": 1, "NF-WBS-002": 2, "NF-WBS-003": 3, "NF-WBS-004": 1, "NF-WBS-005": 3}
ALL_CODES = {c["code"]: c for c in json.loads((SCHEMA_DIR / "error_codes.json").read_text(encoding="utf-8"))["codes"]}
VALIDATORS: dict[str, Draft202012Validator] = {}

UID = "wu_launch"
CID = "wc_launch"
ALT = "wc_launch_alt"
NOTE = "wc_launch_note"
ORIG = EXAMPLES["original_text"]
NEW = EXAMPLES["writeback_text"]
LOCAL = EXAMPLES["only_card_text"]
LOCAL2 = EXAMPLES["local_second_text"]
BY = "human:editor"


# --------------------------------------------------------------------------- helpers
def _validator(name: str) -> Draft202012Validator:
    name = SCHEMA_BY_ID.get(name, name)
    if name not in VALIDATORS:
        schema = json.loads((SCHEMA_DIR_CWB / name).read_text(encoding="utf-8"))
        Draft202012Validator.check_schema(schema)
        VALIDATORS[name] = Draft202012Validator(schema)
    return VALIDATORS[name]


def _schema(name: str, obj) -> None:
    errs = sorted(_validator(name).iter_errors(obj), key=lambda e: list(e.path))
    assert not errs, (name, [e.message for e in errs[:8]], json.dumps(obj, ensure_ascii=False)[:1200])


def _cli(root: Path, *args: str, human: bool = False):
    prefix = ("card-writeback", "--root", str(root)) if human else ("--json", "card-writeback", "--root", str(root))
    return run_cli(*prefix, *args)


def _ok(res, schema: str | None = None) -> dict:
    env = res.envelope()
    assert env["ok"] is True and res.returncode == 0, (env, res.stderr[:1200], res.stdout[:800])
    result = env["result"]
    if schema is not None:
        _schema(schema, result)
    return result


def _err(res, code: str) -> dict:
    env = res.envelope()
    assert env["ok"] is False and env["error"]["code"] == code, (env, res.stderr[:1200], res.stdout[:800])
    assert env["error"].get("message") and env["error"].get("fix"), env
    assert res.returncode == WBS_CODES[code], (code, res.returncode, WBS_CODES[code])
    return env


def _fresh(tmp_path: Path, name: str = "root") -> Path:
    root = tmp_path / name
    shutil.copytree(FX_ROOT, root)
    return root


def _load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _write(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes((json.dumps(obj, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))


def _unitf(root: Path, uid: str = UID) -> Path:
    return root / "writeback-units" / (uid + ".json")


def _cardf(root: Path, cid: str = CID) -> Path:
    return root / "writeback-cards" / (cid + ".json")


def _receiptf(root: Path, rid: str) -> Path:
    return root / "writeback-receipts" / (rid + ".json")


def _undof(root: Path, uid: str) -> Path:
    return root / "writeback-undos" / (uid + ".json")


def _tree(root: Path) -> dict[str, bytes]:
    return {str(p.relative_to(root)).replace("\\", "/"): p.read_bytes()
            for p in sorted(root.rglob("*")) if p.is_file()}


def _resign_unit(u: dict) -> dict:
    u["unit_digest"] = digest({k: v for k, v in u.items() if k != "unit_digest"})
    return u


def _resign_card(c: dict) -> dict:
    c["card_digest"] = digest({k: v for k, v in c.items() if k != "card_digest"})
    return c


def _expected_new_unit(unit: dict, new_text: str) -> dict:
    n = copy.deepcopy(unit)
    n["history"].append({"revision": unit["revision"], "text": unit["text"], "unit_digest": unit["unit_digest"]})
    n["revision"] = unit["revision"] + 1
    n["text"] = new_text
    n["unit_digest"] = digest({k: v for k, v in n.items() if k != "unit_digest"})
    return n


def _preview_wb(root: Path, new_text: str = NEW, card: str = CID) -> dict:
    return _ok(_cli(root, "preview", card, "--mode", "writeback", "--text", new_text), "nf-writeback-preview/1")


def _preview_oc(root: Path, new_text: str = LOCAL, card: str = CID) -> dict:
    return _ok(_cli(root, "preview", card, "--mode", "only_card", "--text", new_text), "nf-writeback-preview/1")


def _apply_wb(root: Path, new_text: str = NEW, card: str = CID, by: str = BY, reason: str = "回写要点单元"):
    p = _preview_wb(root, new_text, card)
    res = _ok(_cli(root, "apply", card, "--mode", "writeback", "--text", new_text,
                   "--preview-digest", p["preview_digest"], "--confirm", "--by", by, "--reason", reason),
              "nf-writeback-apply-result/1")
    return res, p


def _apply_oc(root: Path, new_text: str = LOCAL, card: str = CID, by: str = BY, reason: str = "仅改此卡，不回写源"):
    p = _preview_oc(root, new_text, card)
    res = _ok(_cli(root, "apply", card, "--mode", "only_card", "--text", new_text,
                   "--preview-digest", p["preview_digest"], "--confirm", "--by", by, "--reason", reason),
              "nf-writeback-apply-result/1")
    return res, p


def _derive(root: Path, cid: str, uid: str = UID) -> dict:
    return _ok(_cli(root, "derive", uid, "--card", cid, "--confirm"), "nf-writeback-derive-result/1")


def _reproject(root: Path, target: str = UID, by: str = BY, reason: str = "刷新受影响同源卡片"):
    return _ok(_cli(root, "reproject", target, "--confirm", "--by", by, "--reason", reason),
               "nf-writeback-reproject-result/1")


def _undo(root: Path, rid: str, by: str = BY, reason: str = "撤销最近一次卡片写入"):
    return _ok(_cli(root, "undo", rid, "--confirm", "--by", by, "--reason", reason), "nf-writeback-undo/1")


def _show(root: Path, target: str) -> dict:
    return _ok(_cli(root, "show", target), "nf-writeback-show/1")


def _verify(root: Path, target: str | None = None) -> dict:
    args = ["verify"] + ([target] if target else [])
    return _ok(_cli(root, *args), "nf-writeback-verify/1")


# --------------------------------------------------------------------------- 01 schema / fixtures / examples
def test_01_schema_fixtures_examples_errorcodes_docs() -> None:
    assert sorted(p.name for p in SCHEMA_DIR_CWB.glob("*.schema.json")) == SCHEMA_FILES
    for name in SCHEMA_FILES:
        sch = json.loads((SCHEMA_DIR_CWB / name).read_text(encoding="utf-8"))
        Draft202012Validator.check_schema(sch)

        def walk(o):
            if isinstance(o, dict):
                if o.get("type") == "object":
                    assert o.get("additionalProperties") is False, (name, o.get("title"))
                for v in o.values():
                    walk(v)
            elif isinstance(o, list):
                for v in o:
                    walk(v)

        walk(sch)
    unit = _load(_unitf(FX_ROOT))
    _schema("nf-writeback-unit/1", unit)
    assert unit["id"] == UID and unit["revision"] == 1 and unit["history"] == []
    assert unit["text"] == ORIG and unit["unit_digest"] == EXAMPLES["unit_digest"]
    assert digest({k: v for k, v in unit.items() if k != "unit_digest"}) == unit["unit_digest"]
    assert unit["unit_digest"] == "1b93d8a03bc5359cabb3a6fae47df63bd03c30530a4a94b8049230e7c7c72e1a"
    card = _load(_cardf(FX_ROOT))
    _schema("nf-writeback-card/1", card)
    assert card["text"] == unit["text"] and card["only_this_form"] is False and card["history"] == []
    assert card["provenance"] == {"derived_from_unit": True, "unit_id": UID,
                                  "unit_digest": unit["unit_digest"], "revision": 1}
    assert card["card_digest"] == EXAMPLES["cards"][CID]
    alt = _load(_cardf(FX_ROOT, ALT))
    _schema("nf-writeback-card/1", alt)
    assert alt["unit_id"] == UID and alt["text"] == unit["text"] and alt["id"] != card["id"]
    assert alt["card_digest"] == EXAMPLES["cards"][ALT]
    # fixture root only has the unit + two derived cards (no preview/receipt/undo residue)
    assert sorted(_tree(FX_ROOT)) == [
        "writeback-cards/wc_launch.json", "writeback-cards/wc_launch_alt.json", "writeback-units/wu_launch.json"]
    # examples: preview digests recomputed on the pristine fixture root
    p_wb = cw.preview(FX_ROOT, CID, mode="writeback", text=NEW)
    p_oc = cw.preview(FX_ROOT, CID, mode="only_card", text=LOCAL)
    _schema("nf-writeback-preview/1", p_wb)
    _schema("nf-writeback-preview/1", p_oc)
    assert p_wb["preview_digest"] == EXAMPLES["preview_writeback_digest"]
    assert p_oc["preview_digest"] == EXAMPLES["preview_only_card_digest"]
    assert p_wb["source_diff"]["new_unit_digest"] == EXAMPLES["writeback_new_unit_digest"]
    assert p_wb["source_diff"]["new_revision"] == 2
    # error codes registered with exit codes
    for code, exit_code in WBS_CODES.items():
        assert code in ALL_CODES, code
        assert ALL_CODES[code]["exit"] == exit_code and ALL_CODES[code]["severity"] == "error"
        assert ALL_CODES[code]["message"] and ALL_CODES[code]["fix"]
    all_code_names = [c["code"] for c in json.loads((SCHEMA_DIR / "error_codes.json").read_text(encoding="utf-8"))["codes"]]
    assert len(all_code_names) == len(set(all_code_names))
    # docs: CLI section 97 + plan progress section 10 mention this feature
    cli_text = CLI_DOC.read_text(encoding="utf-8")
    plan_text = PLAN_DOC.read_text(encoding="utf-8")
    assert "## 97." in cli_text and "nf card-writeback" in cli_text and "nf-writeback-unit/1" in cli_text
    assert "## 10." in plan_text and "V7-35" in plan_text


# --------------------------------------------------------------------------- 02 initial derive
def test_02_initial_derivation_from_real_unit_and_multiple_cards(tmp_path: Path) -> None:
    root = _fresh(tmp_path)
    unit_bytes = _unitf(root).read_bytes()
    before = _tree(root)
    _err(_cli(root, "derive", UID, "--card", "wc_new"), "NF-WBS-004")
    assert _tree(root) == before and _unitf(root).read_bytes() == unit_bytes
    res = _derive(root, "wc_new")
    assert res["action"] == "derive" and res["idempotent"] is False and res["unit_id"] == UID
    new = _load(_cardf(root, "wc_new"))
    _schema("nf-writeback-card/1", new)
    assert new["text"] == _load(_unitf(root))["text"] == ORIG
    assert new["only_this_form"] is False and new["history"] == []
    assert new["provenance"] == {"derived_from_unit": True, "unit_id": UID,
                                 "unit_digest": EXAMPLES["unit_digest"], "revision": 1}
    assert new["card_digest"] == res["card_digest"]
    assert digest({k: v for k, v in new.items() if k != "card_digest"}) == new["card_digest"]
    # derive a second card from the same real unit; both source refs resolve; unit bytes never change
    res2 = _derive(root, "wc_new2")
    new2 = _load(_cardf(root, "wc_new2"))
    _schema("nf-writeback-card/1", new2)
    assert new2["unit_id"] == UID and new2["id"] == "wc_new2" and new2["id"] != new["id"]
    assert new2["card_digest"] == res2["card_digest"] and new2["text"] == new["text"] == ORIG
    assert _unitf(root).read_bytes() == unit_bytes
    # idempotent re-derive writes nothing
    after = _tree(root)
    again = _derive(root, "wc_new")
    assert again["idempotent"] is True and again["card_digest"] == res["card_digest"]
    assert _tree(root) == after
    # normal card read: show card returns full card + resolved unit; unit read lists all cards
    shown = _show(root, "wc_new")
    assert shown["target_kind"] == "card" and shown["state"] == "current" and shown["stale"] is False
    assert shown["card"] == new and shown["unit"] == _load(_unitf(root))
    assert {s["card_id"] for s in shown["cards"]} == {CID, ALT, "wc_new", "wc_new2"}
    shown_u = _show(root, UID)
    assert shown_u["target_kind"] == "unit" and shown_u["state"] == "current" and shown_u["card"] is None
    assert shown_u["unit"] == _load(_unitf(root))
    assert len(shown_u["cards"]) == 4 and all(s["state"] == "current" for s in shown_u["cards"])
    assert _unitf(root).read_bytes() == unit_bytes


# --------------------------------------------------------------------------- 03 preview card diff read-only + edit alias
def test_03_preview_card_diff_readonly_deterministic_and_edit_alias(tmp_path: Path) -> None:
    root = _fresh(tmp_path)
    before = _tree(root)
    p = _preview_wb(root)
    assert p["card_id"] == CID and p["unit_id"] == UID and p["mode"] == "writeback"
    assert p["old_text"] == ORIG and p["new_text"] == NEW
    assert p["card_diff"] == {"old_text": ORIG, "new_text": NEW,
                              "old_card_digest": EXAMPLES["cards"][CID], "changed": True}
    assert p["base"] == {"card_digest": EXAMPLES["cards"][CID], "unit_digest": EXAMPLES["unit_digest"],
                         "unit_revision": 1}
    assert p["old_text"] != p["new_text"] and len(p["preview_digest"]) == 64
    assert _tree(root) == before  # preview creates nothing: no receipts, no undo, not even a directory
    assert not (root / "writeback-receipts").exists() and not (root / "writeback-undos").exists()
    p2 = _preview_wb(root)
    assert p2 == p
    # edit --preview is a read-only alias with the same deterministic result
    edit = _ok(_cli(root, "edit", CID, "--preview", "--mode", "writeback", "--text", NEW), "nf-writeback-preview/1")
    assert edit == p and _tree(root) == before
    # edit without --preview is rejected; it never writes
    _err(_cli(root, "edit", CID, "--mode", "writeback", "--text", NEW), "NF-WBS-001")
    _err(_cli(root, "preview", CID, "--mode", "writeback", "--text", ""), "NF-WBS-001")
    _err(_cli(root, "preview", CID, "--mode", "writeback", "--text", "   \n\t "), "NF-WBS-001")
    _err(_cli(root, "preview", CID, "--mode", "writeback", "--text", ORIG), "NF-WBS-001")
    _err(_cli(root, "preview", CID, "--mode", "bogus", "--text", NEW), "NF-WBS-001")
    assert _tree(root) == before


# --------------------------------------------------------------------------- 04 two-path previews + affected projections
def test_04_preview_two_paths_source_diff_and_affected_projections(tmp_path: Path) -> None:
    root = _fresh(tmp_path)
    before = _tree(root)
    unit = _load(_unitf(root))
    wb = _preview_wb(root)
    sd = wb["source_diff"]
    assert sd is not None
    expected_new_unit = _expected_new_unit(unit, NEW)
    assert sd == {"unit_id": UID, "old_text": ORIG, "new_text": NEW,
                  "old_unit_digest": unit["unit_digest"], "new_unit_digest": expected_new_unit["unit_digest"],
                  "old_revision": 1, "new_revision": 2}
    assert wb["expected"] == {"only_this_form": False, "source_changed": True,
                              "other_cards_stale_after_apply": [ALT]}
    assert wb["affected"] == [{"card_id": ALT, "only_this_form": False,
                               "action": "reproject_after_writeback", "current_text": ORIG,
                               "projected_text": NEW, "would_change": True}]
    oc = _preview_oc(root)
    assert oc["mode"] == "only_card" and oc["source_diff"] is None
    assert oc["affected"] == []
    assert oc["expected"] == {"only_this_form": True, "source_changed": False, "other_cards_stale_after_apply": []}
    assert oc["old_text"] == ORIG and oc["new_text"] == LOCAL
    assert oc["card_diff"]["old_card_digest"] == EXAMPLES["cards"][CID] and oc["card_diff"]["changed"] is True
    assert oc["preview_digest"] != wb["preview_digest"]
    # only_card preview source-diff absence does not mutate anything
    assert _tree(root) == before
    assert _unitf(root).read_text(encoding="utf-8") == before["writeback-units/wu_launch.json"].decode("utf-8")
    # edit --preview in only_card mode agrees with preview
    oc_edit = _ok(_cli(root, "edit", CID, "--preview", "--mode", "only_card", "--text", LOCAL),
                  "nf-writeback-preview/1")
    assert oc_edit == oc and _tree(root) == before


# --------------------------------------------------------------------------- 05 writeback write gate / bad input zero write
def test_05_apply_gates_and_bad_input_zero_write(tmp_path: Path) -> None:
    root = _fresh(tmp_path)
    p = _preview_wb(root)
    pd = p["preview_digest"]
    before = _tree(root)

    def raw_apply(*extra: str):
        return _cli(root, "apply", CID, "--mode", "writeback", "--text", NEW, *extra)

    # missing --confirm -> 004
    _err(raw_apply("--preview-digest", pd, "--by", BY, "--reason", "回写"), "NF-WBS-004")
    assert _tree(root) == before
    # missing / malformed --by -> 001
    _err(raw_apply("--preview-digest", pd, "--confirm", "--reason", "回写"), "NF-WBS-001")
    _err(raw_apply("--preview-digest", pd, "--confirm", "--by", "editor", "--reason", "回写"), "NF-WBS-001")
    _err(raw_apply("--preview-digest", pd, "--confirm", "--by", "human:", "--reason", "回写"), "NF-WBS-001")
    # missing / empty / whitespace / newline reason -> 001
    _err(raw_apply("--preview-digest", pd, "--confirm", "--by", BY), "NF-WBS-001")
    _err(raw_apply("--preview-digest", pd, "--confirm", "--by", BY, "--reason", ""), "NF-WBS-001")
    _err(raw_apply("--preview-digest", pd, "--confirm", "--by", BY, "--reason", "   "), "NF-WBS-001")
    _err(raw_apply("--preview-digest", pd, "--confirm", "--by", BY, "--reason", "line1\nline2"), "NF-WBS-001")
    # missing / malformed preview digest -> 001
    _err(raw_apply("--confirm", "--by", BY, "--reason", "回写"), "NF-WBS-001")
    _err(raw_apply("--preview-digest", "not-a-digest", "--confirm", "--by", BY, "--reason", "回写"), "NF-WBS-001")
    # well-formed but not the current preview (old / wrong text) -> 005
    _err(raw_apply("--preview-digest", "0" * 64, "--confirm", "--by", BY, "--reason", "回写"), "NF-WBS-005")
    _err(_cli(root, "apply", CID, "--mode", "writeback", "--text", NEW + "（改）", "--preview-digest", pd,
              "--confirm", "--by", BY, "--reason", "回写"), "NF-WBS-005")
    assert _tree(root) == before
    # other write commands gate on --confirm too
    _err(_cli(root, "derive", UID, "--card", "wc_gate"), "NF-WBS-004")
    _err(_cli(root, "reproject", UID, "--by", BY, "--reason", "刷新"), "NF-WBS-004")
    _err(_cli(root, "undo", "wr_" + "0" * 16, "--by", BY, "--reason", "撤销"), "NF-WBS-004")
    assert _tree(root) == before
    assert _show(root, CID)["state"] == "current"


# --------------------------------------------------------------------------- 06 writeback apply updates source / keeps old history / rebases card
def test_06_writeback_apply_updates_source_keeps_old_history_and_rebases_card(tmp_path: Path) -> None:
    root = _fresh(tmp_path)
    unit0 = _load(_unitf(root))
    card0 = _load(_cardf(root))
    alt_bytes0 = _cardf(root, ALT).read_bytes()
    reason = "回写要点单元：补充旧版历史说明"
    res, p = _apply_wb(root, NEW, reason=reason)
    assert res["applied"] is True and res["mode"] == "writeback" and res["source_changed"] is True
    assert res["receipt_path"] == "writeback-receipts/" + res["receipt_id"] + ".json"
    assert res["affected_card_ids"] == [ALT]
    assert _receiptf(root, res["receipt_id"]).is_file()
    # unit: new text, revision 2, old text/digest kept verbatim in history
    u = _load(_unitf(root))
    _schema("nf-writeback-unit/1", u)
    assert u["text"] == NEW and u["revision"] == 2
    assert u["history"] == [{"revision": 1, "text": ORIG, "unit_digest": unit0["unit_digest"]}]
    assert u["history"][0]["text"] == ORIG and u["history"][0]["unit_digest"] == unit0["unit_digest"]
    assert u["unit_digest"] == res["unit_digest"] == _expected_new_unit(unit0, NEW)["unit_digest"]
    assert digest({k: v for k, v in u.items() if k != "unit_digest"}) == u["unit_digest"]
    # old source can be reconstructed from the preserved history entry and its digest still verifies
    reconstructed_old = {"schema": "nf-writeback-unit/1", "id": UID, "title": unit0["title"],
                         "text": u["history"][0]["text"], "revision": 1, "history": []}
    assert digest(reconstructed_old) == unit0["unit_digest"] == EXAMPLES["unit_digest"]
    # edited card rebased to the new source
    c = _load(_cardf(root))
    _schema("nf-writeback-card/1", c)
    assert c["text"] == NEW and c["only_this_form"] is False and "override" not in c
    assert c["provenance"] == {"derived_from_unit": True, "unit_id": UID, "unit_digest": u["unit_digest"],
                               "revision": 2}
    assert c["card_digest"] == res["card_digest"]
    assert digest({k: v for k, v in c.items() if k != "card_digest"}) == c["card_digest"]
    assert len(c["history"]) == 1
    h = c["history"][0]
    assert h["action"] == "writeback" and h["by"] == BY and h["reason"] == reason
    assert h["previous_text"] == ORIG and h["new_text"] == NEW
    assert h["previous_only_this_form"] is False and h["new_only_this_form"] is False
    assert h["previous_unit_digest"] == unit0["unit_digest"] and h["new_unit_digest"] == u["unit_digest"]
    assert h["previous_unit_revision"] == 1 and h["new_unit_revision"] == 2
    assert h["source_changed"] is True and h["preview_digest"] == p["preview_digest"]
    assert h["receipt_id"] == res["receipt_id"]
    # receipt closed, records before/after for unit+card, by/reason/preview binding
    rc = _load(_receiptf(root, res["receipt_id"]))
    _schema("nf-writeback-receipt/1", rc)
    assert rc["mode"] == "writeback" and rc["by"] == BY and rc["reason"] == reason
    assert rc["preview_digest"] == p["preview_digest"] and rc["source_changed"] is True
    assert rc["previous"]["unit"] == {"text": ORIG, "revision": 1, "unit_digest": unit0["unit_digest"]}
    assert rc["applied"]["unit"] == {"text": NEW, "revision": 2, "unit_digest": u["unit_digest"]}
    assert rc["previous"]["card"]["card_digest"] == card0["card_digest"]
    assert rc["applied"]["card"] == {"text": NEW, "only_this_form": False, "card_digest": c["card_digest"]}
    assert rc["affected_card_ids"] == [ALT]
    assert rc["receipt_digest"] == res["receipt_digest"]
    assert digest({k: v for k, v in rc.items() if k != "receipt_digest"}) == rc["receipt_digest"]
    # other same-unit card is untouched on disk, now stale, and preview refuses until reproject
    assert _cardf(root, ALT).read_bytes() == alt_bytes0
    shown = _show(root, ALT)
    assert shown["state"] == "stale" and shown["stale"] is True
    assert shown["stale_reasons"] == ["source-unit-changed"]
    assert shown["card"]["text"] == ORIG and shown["unit"]["text"] == NEW
    shown_u = _show(root, UID)
    assert shown_u["state"] == "stale" and {s["card_id"]: s["state"] for s in shown_u["cards"]}[ALT] == "stale"
    assert {s["card_id"]: s["state"] for s in shown_u["cards"]}[CID] == "current"
    assert _show(root, CID)["state"] == "current"
    _err(_cli(root, "preview", ALT, "--mode", "writeback", "--text", "想改旧卡"), "NF-WBS-005")
    _err(_cli(root, "edit", ALT, "--preview", "--mode", "only_card", "--text", "想改旧卡"), "NF-WBS-005")
    # verification: full scan reports stale card but stays verified; target main card is current
    v = _verify(root)
    assert v["verified"] is True and v["counts"]["stale"] == 1 and v["counts"]["invalid"] == 0
    assert v["scope"] == {"kind": "all", "target": None}
    assert {i["id"]: i["state"] for i in v["items"] if i["kind"] == "card"}[ALT] == "stale"
    assert _verify(root, CID)["verified"] is True
    _err(_cli(root, "verify", ALT), "NF-WBS-005")
    _err(_cli(root, "verify", UID), "NF-WBS-005")


# --------------------------------------------------------------------------- 07 only_card apply: card only, source untouched, marked local override
def test_07_only_card_apply_marks_override_and_source_bytes_absolutely_unchanged(tmp_path: Path) -> None:
    root = _fresh(tmp_path)
    unit_before_raw = _unitf(root).read_bytes()
    unit_before = _load(_unitf(root))
    alt_before = _cardf(root, ALT).read_bytes()
    reason = "仅改此卡：本地措辞不回写"
    res, p = _apply_oc(root, LOCAL, reason=reason)
    assert res["mode"] == "only_card" and res["source_changed"] is False
    assert res["affected_card_ids"] == []
    assert res["unit_digest"] == unit_before["unit_digest"] and res["unit_revision"] == 1
    # absolute source invariance: raw file bytes, sha256, digest, revision, history all unchanged
    assert _unitf(root).read_bytes() == unit_before_raw
    assert hashlib.sha256(_unitf(root).read_bytes()).hexdigest() == hashlib.sha256(unit_before_raw).hexdigest()
    u = _load(_unitf(root))
    assert u == unit_before
    assert u["unit_digest"] == EXAMPLES["unit_digest"] and u["revision"] == 1 and u["history"] == []
    # card now local override, still provenance-linked to the real source
    c = _load(_cardf(root))
    _schema("nf-writeback-card/1", c)
    assert c["text"] == LOCAL and c["only_this_form"] is True
    assert c["provenance"] == {"derived_from_unit": True, "unit_id": UID,
                               "unit_digest": unit_before["unit_digest"], "revision": 1}
    assert c["override"] == {"kind": "local_override", "by": BY, "reason": reason,
                             "previous_text": ORIG, "unit_digest": unit_before["unit_digest"],
                             "unit_revision": 1}
    assert c["card_digest"] == res["card_digest"]
    assert digest({k: v for k, v in c.items() if k != "card_digest"}) == c["card_digest"]
    assert len(c["history"]) == 1
    h = c["history"][0]
    assert h["action"] == "only_card" and h["source_changed"] is False
    assert h["by"] == BY and h["reason"] == reason and h["preview_digest"] == p["preview_digest"]
    assert h["previous_text"] == ORIG and h["new_text"] == LOCAL
    assert h["previous_only_this_form"] is False and h["new_only_this_form"] is True
    assert h["previous_unit_digest"] == h["new_unit_digest"] == unit_before["unit_digest"]
    assert h["previous_unit_revision"] == h["new_unit_revision"] == 1
    assert h["receipt_id"] == res["receipt_id"]
    rc = _load(_receiptf(root, res["receipt_id"]))
    _schema("nf-writeback-receipt/1", rc)
    assert rc["mode"] == "only_card" and rc["source_changed"] is False
    assert rc["previous"]["unit"] == rc["applied"]["unit"] == {"text": ORIG, "revision": 1,
                                                              "unit_digest": unit_before["unit_digest"]}
    assert rc["previous"]["card"] == {"text": ORIG, "only_this_form": False,
                                      "card_digest": EXAMPLES["cards"][CID]}
    assert rc["applied"]["card"]["text"] == LOCAL and rc["applied"]["card"]["only_this_form"] is True
    assert rc["applied"]["card"]["override"] == c["override"]
    assert rc["applied"]["card"]["card_digest"] == c["card_digest"] and rc["affected_card_ids"] == []
    # sibling card untouched and still current; local override is not stale; verify all green
    assert _cardf(root, ALT).read_bytes() == alt_before
    assert _show(root, ALT)["state"] == "current"
    shown = _show(root, CID)
    assert shown["state"] == "current" and shown["stale"] is False and shown["card"] == c
    assert shown["unit"] == unit_before
    shown_u = _show(root, UID)
    assert shown_u["state"] == "current" and shown_u["stale"] is False
    states = {s["card_id"]: (s["only_this_form"], s["state"]) for s in shown_u["cards"]}
    assert states[CID] == (True, "current") and states[ALT] == (False, "current")
    v = _verify(root)
    assert v["verified"] is True and v["counts"]["stale"] == 0
    assert _verify(root, CID)["verified"] is True and _verify(root, UID)["verified"] is True


# --------------------------------------------------------------------------- 08 only_card gates + isolation from source writes
def test_08_only_card_validation_gate_zero_write_and_no_source_mutation(tmp_path: Path) -> None:
    root = _fresh(tmp_path)
    p = _preview_oc(root)
    pd = p["preview_digest"]
    before = _tree(root)

    def raw_apply(*extra: str):
        return _cli(root, "apply", CID, "--mode", "only_card", "--text", LOCAL, *extra)

    _err(raw_apply("--preview-digest", pd, "--by", BY, "--reason", "仅改此卡"), "NF-WBS-004")
    assert _tree(root) == before
    _err(raw_apply("--preview-digest", pd, "--confirm", "--reason", "仅改此卡"), "NF-WBS-001")
    _err(raw_apply("--preview-digest", pd, "--confirm", "--by", "human:", "--reason", "仅改此卡"), "NF-WBS-001")
    _err(raw_apply("--preview-digest", pd, "--confirm", "--by", BY), "NF-WBS-001")
    _err(raw_apply("--preview-digest", pd, "--confirm", "--by", BY, "--reason", "  "), "NF-WBS-001")
    _err(raw_apply("--confirm", "--by", BY, "--reason", "仅改此卡"), "NF-WBS-001")
    _err(raw_apply("--preview-digest", "f" * 64, "--confirm", "--by", BY, "--reason", "仅改此卡"), "NF-WBS-005")
    # a writeback preview digest must not authorize an only_card apply with same text
    _err(raw_apply("--preview-digest", _preview_wb(root)["preview_digest"], "--confirm", "--by", BY,
                   "--reason", "仅改此卡"), "NF-WBS-005")
    # source diff preview digest (mode writeback) also cannot be reused for only_card text
    assert _tree(root) == before
    assert _unitf(root).read_bytes() == before["writeback-units/wu_launch.json"]
    # now do a valid only_card apply; only card + receipt files appear, never a unit rewrite
    res, _ = _apply_oc(root)
    after = _tree(root)
    changed = {k for k in before if after.get(k) != before[k]}
    added = set(after) - set(before)
    assert changed == {"writeback-cards/wc_launch.json"}
    assert added == {"writeback-receipts/" + res["receipt_id"] + ".json"}
    assert "writeback-units/wu_launch.json" not in added
    assert _unitf(root).read_bytes() == before["writeback-units/wu_launch.json"]


# --------------------------------------------------------------------------- 09 affected / reproject incl local override untouched
def test_09_affected_projection_reproject_only_affected_preserves_local_override(tmp_path: Path) -> None:
    root = _fresh(tmp_path)
    # third card from same unit, turned into a local-only override
    _derive(root, NOTE)
    note_res, _ = _apply_oc(root, LOCAL2, card=NOTE, reason="第三张卡只做本地备注")
    note_bytes = _cardf(root, NOTE).read_bytes()
    # preview writeback now lists both same-unit cards: alt stales/reprojects, note keeps local override
    p = _preview_wb(root)
    by_id = {a["card_id"]: a for a in p["affected"]}
    assert set(by_id) == {ALT, NOTE}
    assert by_id[ALT] == {"card_id": ALT, "only_this_form": False, "action": "reproject_after_writeback",
                          "current_text": ORIG, "projected_text": NEW, "would_change": True}
    assert by_id[NOTE] == {"card_id": NOTE, "only_this_form": True, "action": "keep_local_override",
                           "current_text": LOCAL2, "projected_text": LOCAL2, "would_change": False}
    assert p["expected"]["other_cards_stale_after_apply"] == [ALT]
    # apply writeback: only edited card + unit + receipt written; alt and local note untouched on disk
    alt_bytes = _cardf(root, ALT).read_bytes()
    before_apply = _tree(root)
    res = _ok(_cli(root, "apply", CID, "--mode", "writeback", "--text", NEW, "--preview-digest", p["preview_digest"],
                   "--confirm", "--by", BY, "--reason", "回写并列出受影响投影"), "nf-writeback-apply-result/1")
    assert res["affected_card_ids"] == [ALT]
    assert _cardf(root, ALT).read_bytes() == alt_bytes
    assert _cardf(root, NOTE).read_bytes() == note_bytes
    after_apply = _tree(root)
    assert {k for k in set(after_apply) | set(before_apply) if after_apply.get(k) != before_apply.get(k)} == {
        "writeback-units/wu_launch.json", "writeback-cards/wc_launch.json",
        "writeback-receipts/" + res["receipt_id"] + ".json"}
    assert _show(root, ALT)["state"] == "stale"
    note_show = _show(root, NOTE)
    assert note_show["state"] == "current" and note_show["card"]["only_this_form"] is True
    assert note_show["card"]["override"]["kind"] == "local_override"
    # reproject gate + stale-free refresh
    snap = _tree(root)
    _err(_cli(root, "reproject", UID, "--by", BY, "--reason", "刷新"), "NF-WBS-004")
    _err(_cli(root, "reproject", UID, "--confirm", "--reason", "刷新"), "NF-WBS-001")
    _err(_cli(root, "reproject", UID, "--confirm", "--by", BY), "NF-WBS-001")
    _err(_cli(root, "reproject", "bad-target", "--confirm", "--by", BY, "--reason", "刷新"), "NF-WBS-001")
    _err(_cli(root, "reproject", "wc_missing", "--confirm", "--by", BY, "--reason", "刷新"), "NF-WBS-002")
    assert _tree(root) == snap
    rr = _reproject(root, UID, reason="只刷新受影响的同源派生卡")
    assert rr["idempotent"] is False and rr["unit_id"] == UID and rr["unit_revision"] == 2
    assert rr["affected_card_ids"] == [ALT] and rr["refreshed_card_ids"] == [ALT]
    assert set(rr["unaffected_card_ids"]) == {CID, NOTE}
    # replaced card content includes projected unit text; other cards' bytes untouched
    unit = _load(_unitf(root))
    alt = _load(_cardf(root, ALT))
    _schema("nf-writeback-card/1", alt)
    assert alt["text"] == unit["text"] == NEW and alt["only_this_form"] is False
    assert alt["provenance"] == {"derived_from_unit": True, "unit_id": UID,
                                 "unit_digest": unit["unit_digest"], "revision": 2}
    assert len(alt["history"]) == 1
    h = alt["history"][0]
    assert h["action"] == "reproject" and h["by"] == BY and h["reason"] == "只刷新受影响的同源派生卡"
    assert h["previous_text"] == ORIG and h["new_text"] == NEW
    assert h["previous_unit_digest"] == EXAMPLES["unit_digest"] and h["new_unit_digest"] == unit["unit_digest"]
    assert h["previous_unit_revision"] == 1 and h["new_unit_revision"] == 2
    assert h["source_changed"] is False and h["preview_digest"] is None and h["receipt_id"] is None
    assert digest({k: v for k, v in alt.items() if k != "card_digest"}) == alt["card_digest"]
    assert alt["card_digest"] != EXAMPLES["cards"][ALT]
    assert _cardf(root, NOTE).read_bytes() == note_bytes
    assert _load(_cardf(root, NOTE))["history"][0]["action"] == "only_card"
    assert note_res["mode"] == "only_card"
    # idempotent second reproject writes nothing
    snap2 = _tree(root)
    again = _reproject(root, ALT)
    assert again["idempotent"] is True and again["affected_card_ids"] == [] and again["refreshed_card_ids"] == []
    assert set(again["unaffected_card_ids"]) == {CID, ALT, NOTE}
    assert _tree(root) == snap2
    # all current now; local override still marked only_this_form
    v = _verify(root)
    assert v["verified"] is True and v["counts"]["units"] == 1 and v["counts"]["cards"] == 3
    assert v["counts"]["receipts"] == 2 and v["counts"]["undos"] == 0 and v["counts"]["stale"] == 0
    assert _verify(root, UID)["verified"] is True and _verify(root, ALT)["verified"] is True
    shown_u = _show(root, UID)
    assert shown_u["state"] == "current" and shown_u["stale"] is False
    assert {s["card_id"]: (s["only_this_form"], s["state"]) for s in shown_u["cards"]} == {
        CID: (False, "current"), ALT: (False, "current"), NOTE: (True, "current")}


# --------------------------------------------------------------------------- 10 stale old previews after card/source changes
def test_10_old_previews_go_stale_after_card_or_source_changes_zero_write(tmp_path: Path) -> None:
    # A: preview for NEW, then another preview NEW2 is applied; replaying the first preview must fail 005 zero write
    root = _fresh(tmp_path, "root_a")
    p_old = _preview_wb(root, NEW)
    res, p_new = _apply_wb(root, NEW + "（第二稿）")
    assert p_old["preview_digest"] != p_new["preview_digest"]
    snap = _tree(root)
    _err(_cli(root, "apply", CID, "--mode", "writeback", "--text", NEW, "--preview-digest", p_old["preview_digest"],
              "--confirm", "--by", BY, "--reason", "旧预览重放"), "NF-WBS-005")
    _err(_cli(root, "apply", CID, "--mode", "writeback", "--text", NEW + "（第二稿）",
              "--preview-digest", p_old["preview_digest"], "--confirm", "--by", BY, "--reason", "旧预览重放"), "NF-WBS-005")
    assert _tree(root) == snap
    assert _load(_cardf(root))["text"] == NEW + "（第二稿）"
    assert _load(_unitf(root))["revision"] == 2
    # B: only_card preview becomes stale after the card changes (same args replayed)
    root_b = _fresh(tmp_path, "root_b")
    p_oc = _preview_oc(root_b, LOCAL)
    res_b, _ = _apply_oc(root_b, LOCAL)
    snap_b = _tree(root_b)
    _err(_cli(root_b, "apply", CID, "--mode", "only_card", "--text", LOCAL, "--preview-digest", p_oc["preview_digest"],
              "--confirm", "--by", BY, "--reason", "旧 only_card 预览重放"), "NF-WBS-005")
    _err(_cli(root_b, "apply", CID, "--mode", "writeback", "--text", LOCAL, "--preview-digest", p_oc["preview_digest"],
              "--confirm", "--by", BY, "--reason", "跨模式旧预览重放"), "NF-WBS-005")
    assert _tree(root_b) == snap_b
    c_b = _load(_cardf(root_b))
    assert c_b["only_this_form"] is True and c_b["history"][0]["receipt_id"] == res_b["receipt_id"]
    # C: source changes via another card's writeback; old preview of the first card is stale (005) zero write
    root_c = _fresh(tmp_path, "root_c")
    p_c = _preview_wb(root_c, NEW, card=CID)
    _alt_res, _ = _apply_wb(root_c, NEW + "（从同源另一张卡回写）", card=ALT)
    snap_c = _tree(root_c)
    _err(_cli(root_c, "apply", CID, "--mode", "writeback", "--text", NEW, "--preview-digest", p_c["preview_digest"],
              "--confirm", "--by", BY, "--reason", "源已变的旧预览"), "NF-WBS-005")
    _err(_cli(root_c, "edit", CID, "--preview", "--mode", "writeback", "--text", NEW), "NF-WBS-005")
    assert _tree(root_c) == snap_c
    assert _load(_unitf(root_c))["text"] == NEW + "（从同源另一张卡回写）"
    # D: self-consistent external source edit also stales the card's preview (stale reason source-unit-changed)
    root_d = _fresh(tmp_path, "root_d")
    p_d = _preview_wb(root_d)
    u = _load(_unitf(root_d))
    u["text"] = ORIG + "（外部直接改源）"
    u["revision"] = 2
    u["history"].append({"revision": 1, "text": ORIG, "unit_digest": EXAMPLES["unit_digest"]})
    _resign_unit(u)
    _write(_unitf(root_d), u)
    snap_d = _tree(root_d)
    _err(_cli(root_d, "apply", CID, "--mode", "writeback", "--text", NEW, "--preview-digest", p_d["preview_digest"],
              "--confirm", "--by", BY, "--reason", "外部改源后旧预览"), "NF-WBS-005")
    assert _tree(root_d) == snap_d
    shown = _show(root_d, CID)
    assert shown["state"] == "stale" and shown["stale_reasons"] == ["source-unit-changed"]


# --------------------------------------------------------------------------- 11 tamper fail-closed
def test_11_tamper_card_unit_history_receipt_undo_fail_closed(tmp_path: Path) -> None:
    # (a) card text edited without re-signing card_digest
    root = _fresh(tmp_path, "t_card")
    c = _load(_cardf(root))
    c["text"] = c["text"] + "（篡改）"
    _write(_cardf(root), c)
    snap = _tree(root)
    _err(_cli(root, "show", CID), "NF-WBS-003")
    _err(_cli(root, "preview", CID, "--mode", "writeback", "--text", NEW), "NF-WBS-003")
    _err(_cli(root, "verify"), "NF-WBS-003")
    assert _tree(root) == snap
    # (b) unit text edited without re-signing unit_digest
    root = _fresh(tmp_path, "t_unit")
    u = _load(_unitf(root))
    u["text"] = u["text"] + "（篡改）"
    _write(_unitf(root), u)
    snap = _tree(root)
    _err(_cli(root, "show", UID), "NF-WBS-003")
    _err(_cli(root, "preview", CID, "--mode", "writeback", "--text", NEW), "NF-WBS-003")
    _err(_cli(root, "verify"), "NF-WBS-003")
    assert _tree(root) == snap
    # (c) self-consistent re-signed card with non-only text differing from unit is still rejected
    root = _fresh(tmp_path, "t_resigned_card")
    c = _load(_cardf(root))
    c["text"] = c["text"] + "（重签篡改）"
    _resign_card(c)
    _write(_cardf(root), c)
    snap = _tree(root)
    _err(_cli(root, "show", CID), "NF-WBS-003")
    _err(_cli(root, "verify"), "NF-WBS-003")
    _err(_cli(root, "verify", CID), "NF-WBS-003")
    assert _tree(root) == snap
    # (d) unit history entry edited AND unit_digest re-signed: historical digest chain catches it
    root = _fresh(tmp_path, "t_history")
    _apply_wb(root, NEW)
    u = _load(_unitf(root))
    u["history"][0]["text"] = "被篡改的旧原文"
    _resign_unit(u)
    _write(_unitf(root), u)
    snap = _tree(root)
    _err(_cli(root, "verify"), "NF-WBS-003")
    _err(_cli(root, "show", UID), "NF-WBS-003")
    assert _tree(root) == snap
    # (e) receipt tampered (reason changed, digest not re-signed)
    root = _fresh(tmp_path, "t_receipt")
    res, _ = _apply_wb(root, NEW)
    rc = _load(_receiptf(root, res["receipt_id"]))
    rc["reason"] = "被篡改的原因"
    _write(_receiptf(root, res["receipt_id"]), rc)
    snap = _tree(root)
    _err(_cli(root, "verify"), "NF-WBS-003")
    _err(_cli(root, "undo", res["receipt_id"], "--confirm", "--by", BY, "--reason", "撤销"), "NF-WBS-003")
    assert _tree(root) == snap
    # (e2) receipt reason changed AND receipt_digest re-signed, but derived id now mismatches -> still caught
    root = _fresh(tmp_path, "t_receipt_resigned")
    res, _ = _apply_wb(root, NEW)
    rc = _load(_receiptf(root, res["receipt_id"]))
    rc["reason"] = "被篡改但重签"
    rc["receipt_digest"] = digest({k: v for k, v in rc.items() if k != "receipt_digest"})
    _write(_receiptf(root, res["receipt_id"]), rc)
    _err(_cli(root, "verify"), "NF-WBS-003")
    # (f) undo record tampered
    root = _fresh(tmp_path, "t_undo")
    res, _ = _apply_wb(root, NEW)
    un = _undo(root, res["receipt_id"])
    uf = _undof(root, un["id"])
    rec = _load(uf)
    rec["reason"] = "被篡改的撤销原因"
    _write(uf, rec)
    snap = _tree(root)
    _err(_cli(root, "verify"), "NF-WBS-003")
    assert _tree(root) == snap
    # (g) bad JSON / duplicate key in a card archive is tamper, zero write
    root = _fresh(tmp_path, "t_json")
    path = _cardf(root, ALT)
    path.write_bytes(b'{"schema": "nf-writeback-card/1", "schema": "nf-writeback-card/1"}\n')
    snap = _tree(root)
    _err(_cli(root, "verify"), "NF-WBS-003")
    _err(_cli(root, "show", ALT), "NF-WBS-003")
    assert _tree(root) == snap


# --------------------------------------------------------------------------- 12 undo writeback + only_card
def test_12_undo_writeback_and_only_card_restore_prior_state_keep_history_and_records(tmp_path: Path) -> None:
    root = _fresh(tmp_path, "undo_wb")
    unit0 = _load(_unitf(root))
    card0 = _load(_cardf(root))
    res, p = _apply_wb(root, NEW, reason="回写待撤销")
    unit_after = _load(_unitf(root))
    card_after = _load(_cardf(root))
    receipt_before = _load(_receiptf(root, res["receipt_id"]))
    snap_applied = _tree(root)
    # confirm/by/reason gates zero write
    _err(_cli(root, "undo", res["receipt_id"], "--by", BY, "--reason", "撤销回写"), "NF-WBS-004")
    _err(_cli(root, "undo", res["receipt_id"], "--confirm", "--reason", "撤销回写"), "NF-WBS-001")
    _err(_cli(root, "undo", res["receipt_id"], "--confirm", "--by", "editor", "--reason", "撤销回写"), "NF-WBS-001")
    _err(_cli(root, "undo", res["receipt_id"], "--confirm", "--by", BY, "--reason", " "), "NF-WBS-001")
    _err(_cli(root, "undo", "wr_" + "0" * 16, "--confirm", "--by", BY, "--reason", "撤销回写"), "NF-WBS-002")
    assert _tree(root) == snap_applied
    un = _undo(root, res["receipt_id"], by="human:reviewer", reason="撤销回写：恢复回写前文本")
    assert un["mode"] == "writeback" and un["source_restored"] is True
    assert un["receipt_id"] == res["receipt_id"] and un["receipt_digest"] == res["receipt_digest"]
    assert un["card_id"] == CID and un["unit_id"] == UID and un["restored_unit_revision"] == 3
    assert un["by"] == "human:reviewer" and un["reason"] == "撤销回写：恢复回写前文本"
    assert _undof(root, un["id"]).is_file()
    _schema("nf-writeback-undo/1", _load(_undof(root, un["id"])))
    assert digest({k: v for k, v in un.items() if k != "undo_digest"}) == un["undo_digest"]
    # receipt and its undo record both remain archived
    assert _load(_receiptf(root, res["receipt_id"])) == receipt_before
    # unit restored to old text with a NEW revision; both old states kept in history
    u = _load(_unitf(root))
    _schema("nf-writeback-unit/1", u)
    assert u["text"] == ORIG and u["revision"] == 3
    assert u["history"] == [
        {"revision": 1, "text": ORIG, "unit_digest": unit0["unit_digest"]},
        {"revision": 2, "text": NEW, "unit_digest": unit_after["unit_digest"]},
    ]
    assert u["unit_digest"] == un["restored_unit_digest"] and u["revision"] == un["restored_unit_revision"]
    assert digest({k: v for k, v in u.items() if k != "unit_digest"}) == u["unit_digest"]
    # card restored to prior text/only flag, provenance rebased to restored unit, history appended (not rewritten)
    c = _load(_cardf(root))
    _schema("nf-writeback-card/1", c)
    assert c["text"] == ORIG and c["only_this_form"] is False and "override" not in c
    assert c["provenance"] == {"derived_from_unit": True, "unit_id": UID, "unit_digest": u["unit_digest"],
                               "revision": 3}
    assert c["card_digest"] == un["restored_card_digest"]
    assert [h["action"] for h in c["history"]] == ["writeback", "undo"]
    assert c["history"][0] == card_after["history"][0]
    hu = c["history"][1]
    assert hu["by"] == "human:reviewer" and hu["reason"] == "撤销回写：恢复回写前文本"
    assert hu["previous_text"] == NEW and hu["new_text"] == ORIG
    assert hu["previous_unit_digest"] == unit_after["unit_digest"] and hu["new_unit_digest"] == u["unit_digest"]
    assert hu["previous_unit_revision"] == 2 and hu["new_unit_revision"] == 3
    assert hu["source_changed"] is True and hu["preview_digest"] is None and hu["receipt_id"] == res["receipt_id"]
    assert c["card_digest"] != card_after["card_digest"] and c["card_digest"] != card0["card_digest"]
    # repeated undo of same receipt is stale zero write
    snap = _tree(root)
    _err(_cli(root, "undo", res["receipt_id"], "--confirm", "--by", BY, "--reason", "重复撤销"), "NF-WBS-005")
    assert _tree(root) == snap
    # sibling card became stale again because unit digest changed on undo; reproject refreshes to restored text
    assert _show(root, ALT)["state"] == "stale"
    rr = _reproject(root, UID, reason="撤销后刷新同源卡")
    assert rr["affected_card_ids"] == [ALT]
    assert _load(_cardf(root, ALT))["text"] == ORIG
    v = _verify(root)
    assert v["verified"] is True and v["counts"]["undos"] == 1 and v["counts"]["stale"] == 0
    assert _verify(root, UID)["verified"] is True

    # only_card undo: card restored; source unit raw bytes never touched by apply or undo
    root2 = _fresh(tmp_path, "undo_oc")
    unit_raw0 = _unitf(root2).read_bytes()
    res2, p2 = _apply_oc(root2, LOCAL, reason="仅改此卡待撤销")
    assert _unitf(root2).read_bytes() == unit_raw0
    un2 = _undo(root2, res2["receipt_id"], reason="撤销仅改此卡")
    assert un2["mode"] == "only_card" and un2["source_restored"] is False
    assert un2["restored_unit_revision"] == 1 and un2["restored_unit_digest"] == EXAMPLES["unit_digest"]
    assert _unitf(root2).read_bytes() == unit_raw0
    u2 = _load(_unitf(root2))
    assert u2 == unit0 and u2["history"] == [] and u2["revision"] == 1
    c2 = _load(_cardf(root2))
    _schema("nf-writeback-card/1", c2)
    assert c2["text"] == ORIG and c2["only_this_form"] is False and "override" not in c2
    assert c2["provenance"] == card0["provenance"]
    assert [h["action"] for h in c2["history"]] == ["only_card", "undo"]
    h2 = c2["history"][1]
    assert h2["previous_text"] == LOCAL and h2["new_text"] == ORIG
    assert h2["previous_only_this_form"] is True and h2["new_only_this_form"] is False
    assert h2["source_changed"] is False and h2["previous_unit_digest"] == h2["new_unit_digest"] == u2["unit_digest"]
    assert h2["receipt_id"] == res2["receipt_id"] and h2["preview_digest"] is None
    assert c2["card_digest"] == un2["restored_card_digest"]
    v2 = _verify(root2)
    assert v2["verified"] is True and v2["counts"]["stale"] == 0 and v2["counts"]["undos"] == 1
    assert _show(root2, CID)["state"] == "current"
    _err(_cli(root2, "undo", res2["receipt_id"], "--confirm", "--by", BY, "--reason", "重复撤销"), "NF-WBS-005")

    # undo refuses after a further card write (not applied-state any more), zero write
    root3 = _fresh(tmp_path, "undo_after_edit")
    res3, _ = _apply_oc(root3, LOCAL, reason="第一次仅改此卡")
    res4, _ = _apply_oc(root3, LOCAL2, reason="第二次仅改此卡")
    snap3 = _tree(root3)
    _err(_cli(root3, "undo", res3["receipt_id"], "--confirm", "--by", BY, "--reason", "旧回执撤销"), "NF-WBS-005")
    assert _tree(root3) == snap3
    # the latest receipt can still be undone, restoring the first override state
    un4 = _undo(root3, res4["receipt_id"], reason="撤销第二次仅改此卡")
    assert un4["mode"] == "only_card"
    c4 = _load(_cardf(root3))
    assert c4["text"] == LOCAL and c4["only_this_form"] is True and c4["override"]["previous_text"] == ORIG
    assert _load(_unitf(root3)) == unit0
    assert _verify(root3)["verified"] is True


# --------------------------------------------------------------------------- 13 human CLI / help / verify / perf / docs
def test_13_cli_human_help_verify_perf_and_docs(tmp_path: Path) -> None:
    _perf_env = perf_gate.preflight()
    perf_results: list = []
    root = _fresh(tmp_path)
    # help surfaces: root help lists subcommand; subcommand help lists all verbs
    hr = run_cli("card-writeback", "--help")
    assert hr.returncode == 0, hr.stderr[:1000]
    for verb in ("derive", "show", "preview", "edit", "apply", "reproject", "undo", "verify"):
        assert verb in hr.stdout, verb
    root_help = run_cli("--help")
    assert root_help.returncode == 0 and "card-writeback" in root_help.stdout
    # human preview contains both diff sides, source diff and affected hints; preview stays read-only
    before = _tree(root)
    hp = _cli(root, "preview", CID, "--mode", "writeback", "--text", NEW, human=True)
    assert hp.returncode == 0, hp.stderr[:1200]
    assert "card diff" in hp.stdout and "- " + ORIG in hp.stdout and "+ " + NEW in hp.stdout
    assert "source diff " + UID in hp.stdout and "revision 1→2" in hp.stdout
    assert ALT in hp.stdout and "reproject_after_writeback" in hp.stdout
    assert "preview_digest=" in hp.stdout and _tree(root) == before
    hp_oc = _cli(root, "preview", CID, "--mode", "only_card", "--text", LOCAL, human=True)
    assert hp_oc.returncode == 0 and "source diff: (none" in hp_oc.stdout
    assert "only_this_form→true" in hp_oc.stdout and _tree(root) == before
    # full mixed flow: derive third card + only_card it; writeback main; reproject affected; verify all current
    _derive(root, NOTE)
    _apply_oc(root, LOCAL2, card=NOTE, reason="本地备注")
    _apply_wb(root, NEW, reason="回写主卡")
    _reproject(root, UID, reason="刷新受影响主卡")
    v = _verify(root)
    assert v["schema"] == "nf-writeback-verify/1" and v["verified"] is True
    assert v["scope"] == {"kind": "all", "target": None}
    assert v["counts"] == {"units": 1, "cards": 3, "receipts": 2, "undos": 0, "stale": 0, "invalid": 0}
    assert v["checks"] == ["unit-closed", "unit-digest-chain", "card-closed", "card-digest", "card-history-chain",
                           "provenance-resolves", "receipt-closed", "receipt-digest", "undo-closed", "undo-digest"]
    assert {i["kind"] for i in v["items"]} == {"unit", "card", "receipt"}
    assert all(i["state"] == "current" for i in v["items"])
    assert digest({k: x for k, x in v.items() if k != "verify_digest"}) == v["verify_digest"]
    assert _verify(root, UID)["verified"] is True
    assert _verify(root, CID)["verified"] is True
    assert _verify(root, NOTE)["verified"] is True
    # human show / apply output smoke
    hs = _cli(root, "show", NOTE, human=True)
    assert hs.returncode == 0 and "only_this_form=true" in hs.stdout and "local_override" in hs.stdout
    # performance + determinism: 25 in-process previews on a small root are fast and identical
    t0 = time.perf_counter()
    digests = []
    for _ in range(25):
        pp = cw.preview(root, NOTE, mode="only_card", text=LOCAL + "（再改）")
        digests.append(pp["preview_digest"])
    elapsed = time.perf_counter() - t0
    assert len(set(digests)) == 1, elapsed
    perf_results.append(perf_gate.check_samples("v7_35_e2e.elapsed.max", budget_ms=3000.0, metric="max", samples_ms=[(elapsed) * 1000.0], environment=_perf_env))
    # docs/story present and UTF-8
    cli_text = CLI_DOC.read_text(encoding="utf-8")
    plan_text = PLAN_DOC.read_text(encoding="utf-8")
    assert "## 97." in cli_text and "card-writeback" in cli_text and "only_this_form" in cli_text
    assert "## 10." in plan_text and "S1" in plan_text and "S5" in plan_text
    perf_gate.enforce(perf_results)


# --------------------------------------------------------------------------- 14 regression / prior feature / LF hygiene
def test_14_regression_prior_cli_and_lf_hygiene() -> None:
    new_files = [
        REPO / "app" / "cli" / "nf_app" / "card_writeback.py",
        REPO / "app" / "cli" / "nf_app" / "commands" / "card_writeback_cmd.py",
        Path(__file__).resolve(),
        FX_DIR / "examples.json",
    ]
    new_files += [SCHEMA_DIR_CWB / name for name in SCHEMA_FILES]
    new_files += sorted(p for p in FX_ROOT.rglob("*") if p.is_file())
    for path in new_files:
        data = path.read_bytes()
        assert not data.startswith(b"\xef\xbb\xbf"), (str(path), "BOM")
        assert b"\r\n" not in data, (str(path), "CRLF")
        data.decode("utf-8")
    # no generated residue under repo fixture root; fixture is still pristine (no receipts/undos)
    assert sorted(_tree(FX_ROOT)) == [
        "writeback-cards/wc_launch.json", "writeback-cards/wc_launch_alt.json", "writeback-units/wu_launch.json"]
    # V7-34 prior feature still works read-only on its own fixture root (no cross-store semantics changed)
    lv_root = REPO / "app" / "fixtures" / "length_variant" / "root"
    lv_examples = json.loads((REPO / "app" / "fixtures" / "length_variant" / "examples.json").read_text(encoding="utf-8"))
    lv_res = run_cli("--json", "length-variant", "--root", str(lv_root), "show", lv_examples["set_id"])
    env = lv_res.envelope()
    assert env["ok"] is True and env["result"]["state"] == "current", env
    assert env["result"]["schema"] == "nf-length-variant-show/1"
    # V7-35 CLI does not know unrelated commands as its subcommands and a bogus verb is usage error
    bad = run_cli("--json", "card-writeback", "--root", str(FX_ROOT), "no-such-verb")
    assert bad.returncode != 0
    # error registry remains a valid closed JSON with new codes appended once
    text = (SCHEMA_DIR / "error_codes.json").read_text(encoding="utf-8")
    data = json.loads(text)
    assert data["schema"] == "nf-app-error-codes/1"
    codes = [c["code"] for c in data["codes"]]
    assert codes.count("NF-WBS-001") == 1 and codes.count("NF-WBS-005") == 1
    assert "\r\n" not in text
    # local repo has no undefined/temp residue created by this feature
    assert not (REPO / "undefined").exists()
