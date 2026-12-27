"""V7-09 人读读集（接手包）e2e（14 道）。

覆盖 S1–S5：schema/fixtures/错误码；从真实 nf-production-order/1 + 真实输入文件摘要 + V7-05 pending +
V7-07 active 冻结状态自动生成（非手写、确定性、不改源单）；缺件/关键缺口明确、无缺口写 gap-none；
关键输入带 path/digest/ref；目标/状态/做法/约束/下一步；不复制整单/巨大正文/敏感参数值；
word_count 按实际 Markdown 文本固定口径（200 词/分钟）≤1000 词/300 秒，超长只裁非关键并保留所有
critical 缺口与 next_steps；每 item ref 走既有 address-resolve 可解析且 path+pointer 可跳；
订单/输入/wiki/pending/冻结变化 → 新 handoff 且旧 verify stale；tamper/坏单/未知单 fail-closed；
CLI human/JSON/generate/show/verify/export；性能、docs CLI §71 / 方案 §10、既有 CLI 回归。
"""
from __future__ import annotations

import copy
import hashlib
import itertools
import json
import sys
import time
from pathlib import Path

import jsonschema
import pytest
from jsonschema import Draft202012Validator

from conftest import CLI_DIR, REPO, SCHEMA_DIR, run_cli_inprocess as run_cli

sys.path.insert(0, str(CLI_DIR))
from nf_app import order_handoff as oh  # noqa: E402
from nf_app import watch  # noqa: E402
from nf_app.canonical import canonical_text, digest  # noqa: E402
import perf_gate

PLAN = REPO / ".nf-logs" / "plans" / "2026-12-15_V7-09_HUMAN_HANDOFF_PACK_TOP_BENCHMARK.md"
OHSCHEMA = SCHEMA_DIR / "order-handoff" / "nf-order-handoff.schema.json"
FX = REPO / "app" / "fixtures" / "order-handoff"
AT = "2026-12-18T22:00:00+08:00"
AT_EDIT = "2026-12-18T22:01:00+08:00"
AT_RELEASE = "2026-12-18T22:02:00+08:00"
AT_PENDING = "2026-12-18T22:03:00+08:00"
AT_FREEZE = "2026-12-18T22:04:00+08:00"
AT_EDIT2 = "2026-12-18T22:05:00+08:00"
CODES = {c["code"]: c for c in json.loads((SCHEMA_DIR / "error_codes.json").read_text(encoding="utf-8"))["codes"]}
OH_CODES = [f"NF-OCH-{i:03d}" for i in range(1, 9)]
_SEQ = itertools.count(1)
KEYS = ["goal", "state", "gaps", "inputs", "recipe", "next_steps"]
TITLES = {"goal": "目标", "state": "当前状态", "gaps": "缺件与关键缺口", "inputs": "关键输入", "recipe": "做法与约束", "next_steps": "下一步"}


def _cli(root: Path, *args: str, human: bool = False, stdin: bytes | None = None):
    prefix = ("order-handoff", "--root", str(root)) if human else ("--json", "order-handoff", "--root", str(root))
    return run_cli(*prefix, *args, stdin=stdin)


def _ord(root: Path, *args: str):
    return run_cli("--json", "order", "--root", str(root), *args)


def _frz(root: Path, *args: str):
    return run_cli("--json", "order-freeze", "--root", str(root), *args)


def _ok(res) -> dict:
    env = res.envelope()
    assert env["ok"] is True, (env, res.stderr[:800])
    return env["result"]


def _err(res, code: str) -> dict:
    env = res.envelope()
    assert env["ok"] is False and env["error"]["code"] == code, (env, res.stderr[:800])
    assert env["error"].get("message") and env["error"].get("fix"), env
    assert res.returncode == CODES[code]["exit"], (code, res.returncode, CODES[code]["exit"])
    return env


def _write_json(path: Path, obj) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, sort_keys=True, indent=2) + "\n", encoding="utf-8")
    return path


def _read(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _tree(root: Path) -> dict:
    if not root.exists():
        return {}
    return {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(root.rglob("*")) if p.is_file()}


def _write(root: Path, rel: str, text: str) -> Path:
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")
    return p


def _good_patch(root: Path, *, title: str = "接手测试单", intent: str = "完成一页人读接手清单", content: str = "brief content\n",
                inputs: list | None = None, recipe: bool = True, targets: list | None = None,
                gates: list | None = None, params: dict | None = None) -> dict:
    if inputs is None:
        f = _write(root, "inputs/brief.md", content)
        inputs = [{"slot": "brief", "uri": "inputs/brief.md", "digest": _sha(f), "kind": "file"}]
    return {
        "title": title,
        "intent": intent,
        "inputs": inputs,
        "recipe": {"id": "rcp_story", "version": "1.2.0", "digest": "c" * 64} if recipe else None,
        "parameters": {"audience": "kids", "rounds": 1} if params is None else params,
        "targets": targets if targets is not None else [{"form": "longform", "format": "docx", "profile": "default", "required": True}],
        "gates": gates if gates is not None else [{"id": "preflight", "mode": "block"}],
    }


def _new_order(root: Path, patches: Path, oid: str, patch: dict, at: str = AT) -> dict:
    pp = patches / f"new-{oid}-{next(_SEQ)}.json"
    _write_json(pp, patch)
    return _ok(_ord(root, "new", "--legacy", "--id", oid, "--from", str(pp), "--at", at))


def _edit_order(root: Path, patches: Path, oid: str, patch: dict, at: str = AT_EDIT) -> dict:
    pp = patches / f"edit-{oid}-{next(_SEQ)}.json"
    _write_json(pp, patch)
    return _ok(_ord(root, "edit", oid, "--from", str(pp), "--at", at))


def _release(root: Path, oid: str, at: str = AT_RELEASE) -> None:
    _ok(_ord(root, "release", oid, "--at", at))


def _freeze(root: Path, oid: str, reason: str = "冻结接手测试", by: str = "human:alice", at: str = AT_FREEZE) -> None:
    _ok(_frz(root, "freeze", oid, "--reason", reason, "--by", by, "--confirm", "--at", at))


def _section(h: dict, key: str) -> list[dict]:
    return next(s["items"] for s in h["sections"] if s["key"] == key)


def _gap_labels(h: dict) -> list[str]:
    return [it["label"] for it in _section(h, "gaps")]


def _next_labels(h: dict) -> list[str]:
    return [it["label"] for it in _section(h, "next_steps")]


def _generate(root: Path, oid: str) -> dict:
    return _ok(_cli(root, "generate", oid))


def _show(root: Path, oid: str) -> dict:
    return _ok(_cli(root, "show", oid))


def _verify(root: Path, oid: str) -> dict:
    return _ok(_cli(root, "verify", oid))


def _check_handoff(h: dict) -> None:
    assert oh.validate_handoff(h) == []
    assert h["word_count"] == oh.count_words(oh.render_markdown(h))
    assert h["estimated_read_seconds"] == oh.seconds_for_words(h["word_count"])
    assert h["word_count"] <= oh.MAX_WORDS == 1000
    assert h["estimated_read_seconds"] <= oh.MAX_READ_SECONDS == 300
    assert h["handoff_digest"] == oh.handoff_digest(h)
    assert [s["key"] for s in h["sections"]] == KEYS
    assert [s["title"] for s in h["sections"]] == [TITLES[k] for k in KEYS]
    if h["truncated"]:
        assert isinstance(h.get("omitted"), list) and h["omitted"]
        assert not [o for o in h["omitted"] if o["reason"] == "read_time_budget" and o["critical"]]
    else:
        assert not h.get("omitted")
    assert _section(h, "gaps")
    assert _section(h, "next_steps") and all(it["critical"] for it in _section(h, "next_steps"))


def _esc(seg: str) -> str:
    return seg.replace("~", "~0").replace("/", "~1")


def _ptr_get(doc, pointer: str):
    if pointer == "":
        return doc
    assert pointer.startswith("/"), pointer
    cur = doc
    for raw in pointer[1:].split("/"):
        seg = raw.replace("~1", "/").replace("~0", "~")
        if isinstance(cur, list):
            cur = cur[int(seg)]
        else:
            assert seg in cur, (pointer, seg)
            cur = cur[seg]
    return cur


def _assert_refs_and_pointers(root: Path, h: dict, resolve_cli: bool = False) -> None:
    assert oh.validate_handoff(h) == []
    refs: set[str] = set()
    oid = h["order_id"]
    rev = h["order_revision"]
    for sec in h["sections"]:
        for it in sec["items"]:
            ref = it.get("ref")
            assert ref and oh.REF_RE.fullmatch(ref), ref
            assert ref.startswith(f"nf://order/{oid}@{rev}"), ref
            refs.add(ref)
            assert it.get("path") and oh._path_safe(it["path"]), it
            p = root / it["path"]
            assert p.is_file(), (it["id"], it["path"])
            try:
                doc = _read(p)
            except Exception:
                continue  # 坏 pending/freeze 记录的 gap 只要求路径存在；指针在可读文件上验证
            _ptr_get(doc, it.get("pointer", ""))
    if resolve_cli:
        for ref in sorted(refs):
            res = _ok(run_cli("--json", "address", "resolve", "--root", str(root), ref))
            assert res["state"] == "resolved", (ref, res)
            if "/slot/" in ref:
                assert res["object"]["kind"] == "slot"
            else:
                assert res["object"]["kind"] == "order" and res["object"]["id"] == oid


def _write_pending(root: Path, oid: str, entries: list[dict]) -> Path:
    doc = {"schema": "nf-watch-pending/1", "order_id": oid, "entries": entries,
           "updated_at": entries[-1]["at"], "pending_digest": ""}
    doc["pending_digest"] = watch.pending_digest(doc)
    return _write_json(root / "watch-pending" / f"{oid}.json", doc)


def _pending_entry(i: int, digest_value: str, at: str = AT_PENDING) -> dict:
    return {"watch_id": f"wt_v709-{i:04d}", "event_id": f"we_v709-{i:04d}", "source": "input_file:inputs/brief.md",
            "reason": "source_changed", "action": "pending_rerun", "at": at, "by": "user",
            "old_digest": "b" * 64, "new_digest": digest_value, "protected_reason": None}


# --------------------------------------------------------------------------- q01

def test_q01_schema_fixtures_help_and_error_codes():
    schema = json.loads(OHSCHEMA.read_text(encoding="utf-8"))
    Draft202012Validator.check_schema(schema)
    assert schema["additionalProperties"] is False
    assert set(schema["required"]) <= set(schema["properties"])
    assert set(schema["properties"]["sections"]["items"]["$ref"].split("/")[-1] for _ in [0]) == {"section"}
    assert schema["properties"]["word_count"]["maximum"] == 1000
    assert schema["properties"]["estimated_read_seconds"]["maximum"] == 300
    valid = sorted((FX / "valid").glob("*.json"))
    assert [p.name for p in valid] == ["nf-order-handoff-draft.json", "nf-order-handoff-released.json", "nf-order-handoff-truncated.json"]
    for p in valid:
        doc = _read(p)
        Draft202012Validator(schema).validate(doc)
        assert oh.validate_handoff(doc) == [], p
    assert _read(FX / "valid" / "nf-order-handoff-truncated.json")["truncated"] is True
    invalid = sorted((FX / "invalid").glob("*.json"))
    assert len(invalid) == 8
    expected = {"inv-bad-digest.json": "NF-OCH-003"}
    for p in invalid:
        doc = _read(p)
        issues = oh.validate_handoff(doc)
        assert issues, p
        assert issues[0]["code"] == expected.get(p.name, "NF-OCH-001"), (p.name, issues[0])
        if p.name in ("inv-extra-field.json", "inv-bad-ref.json"):
            with pytest.raises(jsonschema.ValidationError):
                Draft202012Validator(schema).validate(doc)
    for code in OH_CODES:
        assert code in CODES and CODES[code]["message"] and CODES[code]["fix"]
        assert CODES[code]["exit"] in (1, 2, 3)
    assert CODES["NF-OCH-003"]["exit"] == 3 and CODES["NF-OCH-007"]["exit"] == 3 and CODES["NF-OCH-008"]["exit"] == 3
    assert CODES["NF-OCH-001"]["exit"] == 1 and CODES["NF-OCH-005"]["exit"] == 1 and CODES["NF-OCH-006"]["exit"] == 1
    assert CODES["NF-OCH-002"]["exit"] == 2 and CODES["NF-OCH-004"]["exit"] == 2
    assert oh.RECORD_SCHEMA == "nf-order-handoff/1" and oh.READING_WPM == 200
    help_text = run_cli("order-handoff", "--help").stdout
    for token in ("generate", "show", "verify", "export", "nf-order-handoff/1"):
        assert token in help_text, token
    for sub in ("generate", "show", "verify", "export"):
        r = run_cli("order-handoff", sub, "--help")
        assert r.returncode == 0 and sub in r.stdout, (sub, r.returncode, r.stdout[:200])


# --------------------------------------------------------------------------- q02

def test_q02_generate_from_real_order_data_deterministic_and_read_only(tmp_path: Path):
    root = tmp_path / "root"; patches = tmp_path / "patches"
    patch = _good_patch(root, title="接手生成测试", intent="把目标、缺口、做法和下一步自动列成一页",
                        params={"audience": "kids", "rounds": 2}, gates=[{"id": "preflight", "mode": "block"}])
    oid = "po_handoff-0002"
    _new_order(root, patches, oid, patch)
    of = root / "orders" / f"{oid}.json"
    before_bytes = of.read_bytes()
    tree_before = _tree(root)
    h1 = _generate(root, oid)
    h2 = _generate(root, oid)
    assert h1 == h2
    _check_handoff(h1)
    assert _tree(root) == tree_before and of.read_bytes() == before_bytes
    od = _read(of)
    assert h1["schema"] == "nf-order-handoff/1"
    assert h1["order_id"] == oid and h1["order_digest"] == digest(od)
    assert h1["order_state"] == "draft" and h1["order_revision"] == 1 and h1["next_action"] == "release"
    assert h1["title"] == patch["title"]
    assert h1["truncated"] is False and "omitted" not in h1
    goal = _section(h1, "goal")[0]
    assert goal["text"] == patch["intent"] and goal["critical"] is True
    st = _section(h1, "state")[0]["text"]
    assert "state=draft" in st and "尚未发布" in st and "运行记录 0 条" in st and "不是已交付" in st
    gaps = _section(h1, "gaps")
    assert len(gaps) == 1 and gaps[0]["id"] == "gap-none" and gaps[0]["label"] == "无关键缺口"
    inp = _section(h1, "inputs")[0]
    assert inp["label"] == "brief" and inp["critical"] is False
    assert inp["ref"] == f"nf://order/{oid}@1/slot/brief"
    assert inp["path"] == f"orders/{oid}.json" and inp["pointer"] == "/inputs/0"
    assert inp["uri"] == "inputs/brief.md" and inp["digest"] == patch["inputs"][0]["digest"]
    recipe = next(it for it in _section(h1, "recipe") if it["label"] == "做法引用")
    assert "rcp_story@1.2.0" in recipe["text"] and patch["recipe"]["digest"][:12] in recipe["text"]
    assert recipe["pointer"] == "/recipe" and recipe["critical"] is True
    gate = next(it for it in _section(h1, "recipe") if it["label"].startswith("阻断约束 preflight"))
    assert gate["critical"] is True and gate["pointer"] == "/gates/0"
    params = next(it for it in _section(h1, "recipe") if it["label"] == "参数")
    assert "audience=kids" in params["text"] and "rounds=2" in params["text"]
    assert any("nf order release" in it["text"] for it in _section(h1, "next_steps"))
    assert all(it["critical"] for it in _section(h1, "next_steps"))
    _assert_refs_and_pointers(root, h1)


# --------------------------------------------------------------------------- q03

def test_q03_missing_gaps_are_explicit_and_drive_next_action(tmp_path: Path):
    root = tmp_path / "root"; patches = tmp_path / "patches"
    oid = "po_handoff-0003"
    _new_order(root, patches, oid, {"title": "缺件草稿", "intent": "验证缺件明确列出"})
    h = _generate(root, oid)
    _check_handoff(h)
    assert h["order_state"] == "draft" and h["next_action"] == "bind_inputs"
    labels = _gap_labels(h)
    assert "缺输入" in labels and "缺做法" in labels and "缺必需产物" in labels
    assert "无关键缺口" not in labels and "缺目标说明" not in labels
    assert all(it["critical"] is True for it in _section(h, "gaps"))
    assert "先补关键缺口" in _next_labels(h) and "绑定输入" in _next_labels(h)
    assert any("inputs 为空" in it["text"] for it in _section(h, "gaps"))
    _assert_refs_and_pointers(root, h)

    # 只加了未绑定输入 -> fill_inputs；缺输入摘要逐条列出
    _edit_order(root, patches, oid, {"inputs": [{"slot": "brief", "uri": "inputs/brief.md", "digest": None, "kind": "file"}]})
    h2 = _generate(root, oid)
    _check_handoff(h2)
    assert h2["next_action"] == "fill_inputs"
    labels2 = _gap_labels(h2)
    assert "缺输入摘要" in labels2 and "缺输入" not in labels2
    assert "缺做法" in labels2 and "缺必需产物" in labels2
    assert any("digest=null" in it["text"] for it in _section(h2, "gaps"))
    inp = _section(h2, "inputs")[0]
    assert "digest 未绑定" in inp["text"] and inp["ref"].endswith("/slot/brief")

    # 补齐 recipe/target，但输入文件缺失 -> next_action 可到 release，关键缺口仍必须显示
    p3 = _good_patch(root, inputs=[{"slot": "brief", "uri": "inputs/missing.md", "digest": "d" * 64, "kind": "file"}])
    _edit_order(root, patches, oid, {"inputs": p3["inputs"], "recipe": p3["recipe"], "targets": p3["targets"]}, at=AT_EDIT2)
    h3 = _generate(root, oid)
    _check_handoff(h3)
    assert h3["next_action"] == "release" and h3["order_state"] == "draft"
    labels3 = _gap_labels(h3)
    assert "输入文件缺失" in labels3
    assert all(x not in labels3 for x in ("缺输入摘要", "缺做法", "缺必需产物"))
    assert any("nf order release" in it["text"] for it in _section(h3, "next_steps"))
    assert "先补关键缺口" in _next_labels(h3)
    assert any("missing.md" in it["text"] for it in _section(h3, "gaps"))
    _assert_refs_and_pointers(root, h3)


# --------------------------------------------------------------------------- q04

def test_q04_no_gaps_gap_none_and_refs_jump_to_objects(tmp_path: Path):
    root = tmp_path / "root"; patches = tmp_path / "patches"
    oid = "po_handoff-0004"
    _new_order(root, patches, oid, _good_patch(root, title="可跳接手页"))
    h = _generate(root, oid)
    _check_handoff(h)
    assert _gap_labels(h) == ["无关键缺口"]
    assert _section(h, "gaps")[0]["id"] == "gap-none"
    _assert_refs_and_pointers(root, h, resolve_cli=True)
    unique_refs = sorted({it["ref"] for s in h["sections"] for it in s["items"] if it.get("ref")})
    assert len(unique_refs) >= 2 and any("/slot/brief" in r for r in unique_refs)
    show = _show(root, oid)
    assert show["schema"] == "nf-order-handoff-show/1" and show["verified"] is True
    assert show["handoff"] == h and show["markdown"] == oh.render_markdown(h)
    assert show["refs_checked"] == len(unique_refs)
    assert show["checks"]["refs_resolvable"] is True and show["checks"]["live_match"] is True
    assert show["stale"] is False and show["order_path"] == f"orders/{oid}.json"
    verify = _verify(root, oid)
    assert verify["schema"] == "nf-order-handoff-verify/1" and verify["verified"] is True
    assert verify["mode"] == "live" and verify["stale"] is False and verify["live_checked"] is True
    assert verify["refs_checked"] == len(unique_refs)
    assert all(verify["checks"].values())


# --------------------------------------------------------------------------- q05

def test_q05_no_huge_body_no_secrets_no_whole_order_copy(tmp_path: Path):
    root = tmp_path / "root"; patches = tmp_path / "patches"
    oid = "po_handoff-0005"
    huge_intent = "简短目标" + "正文" * 2500 + "TAIL_GOAL_9f3a"
    huge_title = "标题开头" + "标题填充" * 400 + "TAIL_TITLE_7c2b"
    huge_params = {"audience": "kids", "api_token": "SECRET-TOKEN-xyz", "p_huge": "值" * 2000 + "TAIL_PARAM_zzz", "rounds": 7}
    url = "https://user:pass@example.com/file.md?token=SECRETQUERY_77&x=1"
    patch = _good_patch(root, title=huge_title, intent=huge_intent,
                        inputs=[{"slot": "remote", "uri": url, "digest": "a" * 64, "kind": "url"}], params=huge_params)
    _new_order(root, patches, oid, patch)
    of = root / "orders" / f"{oid}.json"
    order_bytes = of.read_bytes()
    h = _generate(root, oid)
    _check_handoff(h)
    _assert_refs_and_pointers(root, h)
    serialized = json.dumps(h, ensure_ascii=False)
    for leak in ("TAIL_GOAL_9f3a", "TAIL_TITLE_7c2b", "TAIL_PARAM_zzz", "SECRET-TOKEN-xyz", "SECRETQUERY_77", "user:pass", "pass@"):
        assert leak not in serialized, leak
    assert len(h["title"]) <= 160 and h["title"].endswith("…")
    goal = _section(h, "goal")[0]
    assert len(goal["text"]) <= 300 and goal["text"].endswith("…")
    assert "history" not in h and "parameters" not in h and "delivery_form" not in h
    params = next(it for it in _section(h, "recipe") if it["label"] == "参数")
    assert "api_token=***" in params["text"] and "SECRET" not in params["text"]
    assert "rounds=7" in params["text"] and len(params["text"]) <= 300
    inp = _section(h, "inputs")[0]
    assert inp["uri"].startswith("https://***@example.com/file.md?") and "token=***" in inp["uri"] and "x=1" in inp["uri"]
    assert h["truncated"] is True and h.get("omitted")
    reasons = {o["reason"] for o in h["omitted"]}
    assert reasons == {"detail_truncated"}
    fields = {o.get("field") for o in h["omitted"]}
    assert {"title", "text"} <= fields
    assert any(o.get("item_id") is None and o.get("field") == "title" for o in h["omitted"])
    assert len(serialized.encode("utf-8")) < len(order_bytes)
    assert of.read_bytes() == order_bytes


# --------------------------------------------------------------------------- q06

def test_q06_input_file_missing_stale_unsafe_are_gaps_and_stale_source(tmp_path: Path):
    root = tmp_path / "root"; patches = tmp_path / "patches"
    oid = "po_handoff-0006"
    _new_order(root, patches, oid, _good_patch(root, title="输入新鲜度"))
    h0 = _generate(root, oid)
    _check_handoff(h0)
    assert _gap_labels(h0) == ["无关键缺口"]
    out0 = tmp_path / "h0.json"; _write_json(out0, h0)
    brief = root / "inputs" / "brief.md"
    stored = _sha(brief)

    brief.write_text("changed content\n", encoding="utf-8")
    cur = _sha(brief)
    h1 = _generate(root, oid)
    _check_handoff(h1)
    labels = _gap_labels(h1)
    assert "输入已变更" in labels and "无关键缺口" not in labels
    gap = next(it for it in _section(h1, "gaps") if it["label"] == "输入已变更")
    assert cur[:12] in gap["text"] and stored[:12] in gap["text"]
    assert gap["critical"] is True and gap["ref"] == f"nf://order/{oid}@1/slot/brief"
    assert "文件摘要已变更" in _section(h1, "inputs")[0]["text"]
    assert h1["order_digest"] == h0["order_digest"] and h1["source_digest"] != h0["source_digest"]
    assert h1["handoff_digest"] != h0["handoff_digest"] and h1["next_action"] == "release"
    env = _err(_cli(root, "verify", "--file", str(out0)), "NF-OCH-007")
    assert env["result"]["stale"] is True and env["result"]["live_checked"] is True
    assert env["result"]["issues"][0]["code"] == "NF-OCH-007"
    _assert_refs_and_pointers(root, h1)

    brief.unlink()
    h2 = _generate(root, oid)
    _check_handoff(h2)
    assert "输入文件缺失" in _gap_labels(h2) and h2["next_action"] == "release"
    assert "文件缺失" in _section(h2, "inputs")[0]["text"]

    outside = tmp_path / "outside.md"
    outside.write_text("outside untouched\n", encoding="utf-8")
    _edit_order(root, patches, oid, {"inputs": [{"slot": "brief", "uri": "../outside.md", "digest": _sha(outside), "kind": "file"}]})
    h3 = _generate(root, oid)
    _check_handoff(h3)
    assert "输入路径越界" in _gap_labels(h3) and "无关键缺口" not in _gap_labels(h3)
    assert any("未读取" in it["text"] or "未校验" in it["text"] for it in _section(h3, "gaps"))
    assert outside.read_text(encoding="utf-8") == "outside untouched\n"

    _edit_order(root, patches, oid, {"inputs": [{"slot": "brief", "uri": "../outside.md", "digest": None, "kind": "file"}]}, at=AT_EDIT2)
    h4 = _generate(root, oid)
    _check_handoff(h4)
    assert "缺输入摘要" in _gap_labels(h4) and "输入路径越界" not in _gap_labels(h4)
    assert h4["next_action"] == "fill_inputs"


# --------------------------------------------------------------------------- q07

def test_q07_oversize_truncates_noncritical_keeps_all_critical_and_next_steps(tmp_path: Path):
    root = tmp_path / "root"; patches = tmp_path / "patches"
    oid = "po_handoff-0007"
    inputs: list[dict] = []
    for i in range(8):
        inputs.append({"slot": f"missing{i:02d}", "uri": f"inputs/m{i}.md", "digest": None, "kind": "file"})
    for i in range(30):
        f = _write(root, f"inputs/e{i}.md", f"extra file {i}\n")
        inputs.append({"slot": f"extra{i:02d}", "uri": f"inputs/e{i}.md", "digest": _sha(f), "kind": "file"})
    patch = _good_patch(root, title="超长接手测试：" + "说明" * 80, intent="目标说明：" + "目标正文" * 160,
                        inputs=inputs, params={f"p{i}": "值" * 80 for i in range(10)},
                        gates=[{"id": f"block{i}", "mode": "block"} for i in range(3)] + [{"id": "warn", "mode": "warn"}])
    _new_order(root, patches, oid, patch)
    h = _generate(root, oid)
    _check_handoff(h)
    _assert_refs_and_pointers(root, h)
    assert h["truncated"] is True and h.get("omitted")
    assert h["next_action"] == "fill_inputs" and h["order_state"] == "draft"
    assert h["word_count"] <= 1000 and h["estimated_read_seconds"] <= 300
    gaps = _section(h, "gaps")
    assert len(gaps) == 8 and all(it["label"] == "缺输入摘要" for it in gaps)
    assert all(it["critical"] is True for it in gaps)
    for i in range(8):
        assert f"missing{i:02d}" in " ".join(it["text"] for it in gaps), i
    nexts = _section(h, "next_steps")
    assert len(nexts) >= 2 and all(it["critical"] is True for it in nexts)
    assert "先补关键缺口" in _next_labels(h) and "补全输入摘要" in _next_labels(h)
    rec = _section(h, "recipe")
    block_items = [it for it in rec if "block" in it["text"]]
    assert len([it for it in block_items if it["label"].startswith("阻断约束")]) == 3
    assert all(it["critical"] is True for it in block_items if it["label"].startswith("阻断约束"))
    assert any(o["reason"] == "read_time_budget" and o["section"] == "inputs" and o["critical"] is False for o in h["omitted"])
    assert not any(o["reason"] == "read_time_budget" and o["critical"] for o in h["omitted"])
    assert "已截断" in oh.render_markdown(h)
    out = tmp_path / "big.json"; _write_json(out, h)
    assert _ok(_cli(root, "verify", "--file", str(out)))["verified"] is True
    assert _verify(root, oid)["verified"] is True

    # 极端：所有 inputs 都缺摘要时压缩也必须保留缺口语义（汇总或逐项）、下一步与预算
    root2 = tmp_path / "root2"; patches2 = tmp_path / "patches2"
    oid2 = "po_handoff-0007b"
    many = [{"slot": f"s{i:02d}", "uri": f"inputs/s{i}.md", "digest": None, "kind": "file"} for i in range(40)]
    _new_order(root2, patches2, oid2, _good_patch(root2, inputs=many, title="极端关键缺口"))
    hx = _generate(root2, oid2)
    _check_handoff(hx)
    gx = _section(hx, "gaps")
    assert gx and all(it["critical"] is True for it in gx)
    if len(gx) == 1 and gx[0]["label"] == "关键缺口汇总":
        assert "40" in gx[0]["text"]
    else:
        assert len(gx) == 40
    assert _section(hx, "next_steps") and all(it["critical"] for it in _section(hx, "next_steps"))
    assert hx["word_count"] <= 1000 and hx["estimated_read_seconds"] <= 300
    assert _verify(root2, oid2)["verified"] is True


# --------------------------------------------------------------------------- q08

def test_q08_changed_order_new_handoff_and_old_stale(tmp_path: Path):
    root = tmp_path / "root"; patches = tmp_path / "patches"
    oid = "po_handoff-0008"
    _new_order(root, patches, oid, _good_patch(root, title="旧标题", intent="旧目标"))
    out1 = tmp_path / "h1.json"
    h1 = _generate(root, oid); _write_json(out1, h1); _check_handoff(h1)
    assert _ok(_cli(root, "verify", "--file", str(out1)))["verified"] is True

    _edit_order(root, patches, oid, {"title": "新标题", "intent": "新目标"})
    h2 = _generate(root, oid); _check_handoff(h2)
    assert h2["title"] == "新标题" and _section(h2, "goal")[0]["text"] == "新目标"
    assert h2["order_digest"] != h1["order_digest"] and h2["handoff_digest"] != h1["handoff_digest"]
    env = _err(_cli(root, "verify", "--file", str(out1)), "NF-OCH-007")
    assert env["result"]["stale"] is True and env["result"]["live_order_digest"] == h2["order_digest"]
    assert env["result"]["issues"][0]["path"] == "$.order_digest"
    out2 = tmp_path / "h2.json"; _write_json(out2, h2)
    assert _ok(_cli(root, "verify", "--file", str(out2)))["verified"] is True

    _release(root, oid)
    h3 = _generate(root, oid); _check_handoff(h3)
    assert h3["order_state"] == "released" and h3["next_action"] == "run"
    st = _section(h3, "state")[0]["text"]
    assert "state=released" in st and "已发布" in st and "不等于已运行" in st
    assert any("nf order run" in it["text"] for it in _section(h3, "next_steps"))
    assert h3["order_digest"] != h2["order_digest"] and h3["handoff_digest"] != h2["handoff_digest"]
    env2 = _err(_cli(root, "verify", "--file", str(out2)), "NF-OCH-007")
    assert env2["result"]["stale"] is True and env2["result"]["live_order_digest"] == h3["order_digest"]
    assert _verify(root, oid)["verified"] is True
    show = _show(root, oid)
    assert show["handoff"]["order_state"] == "released" and show["handoff"]["next_action"] == "run"


# --------------------------------------------------------------------------- q09

def test_q09_tamper_digest_semantics_and_live_recompute_fail(tmp_path: Path):
    root = tmp_path / "root"; patches = tmp_path / "patches"
    oid = "po_handoff-0009"
    _new_order(root, patches, oid, _good_patch(root, title="篡改测试"))
    h = _generate(root, oid); _check_handoff(h)
    of = root / "orders" / f"{oid}.json"; obytes = of.read_bytes()
    good = tmp_path / "good.json"; _write_json(good, h)
    assert _ok(_cli(root, "verify", "--file", str(good)))["verified"] is True

    # 1) 改文本不改 digest -> 003
    t1 = copy.deepcopy(h)
    _section(t1, "gaps")[0]["text"] = _section(t1, "gaps")[0]["text"].replace("无缺件", "有缺件")
    p1 = tmp_path / "t1.json"; _write_json(p1, t1)
    _err(_cli(root, "verify", "--file", str(p1)), "NF-OCH-003")
    # 2) 只改 handoff_digest -> 003
    t2 = copy.deepcopy(h); t2["handoff_digest"] = "0" * 64
    p2 = tmp_path / "t2.json"; _write_json(p2, t2)
    _err(_cli(root, "verify", "--file", str(p2)), "NF-OCH-003")
    # 3) 改文本且同词数重算 digest，结构合法但不是真实生成结果 -> live 复算 003
    t3 = copy.deepcopy(h)
    _section(t3, "gaps")[0]["text"] = _section(t3, "gaps")[0]["text"].replace("无关键缺口", "有关键缺口") if False else _section(t3, "gaps")[0]["text"].replace("无缺件", "有缺件")
    assert oh.count_words(oh.render_markdown(t3)) == t3["word_count"]
    t3["handoff_digest"] = oh.handoff_digest(t3)
    assert oh.validate_handoff(t3) == []
    p3 = tmp_path / "t3.json"; _write_json(p3, t3)
    env = _err(_cli(root, "verify", "--file", str(p3)), "NF-OCH-003")
    assert env["result"]["verified"] is False and env["result"]["issues"][0]["code"] == "NF-OCH-003"
    # 4) word_count / estimated 改并重算 digest -> 001
    t4 = copy.deepcopy(h); t4["word_count"] += 1; t4["handoff_digest"] = oh.handoff_digest(t4)
    p4 = tmp_path / "t4.json"; _write_json(p4, t4)
    _err(_cli(root, "verify", "--file", str(p4)), "NF-OCH-001")
    t5 = copy.deepcopy(h); t5["estimated_read_seconds"] += 7; t5["handoff_digest"] = oh.handoff_digest(t5)
    p5 = tmp_path / "t5.json"; _write_json(p5, t5)
    _err(_cli(root, "verify", "--file", str(p5)), "NF-OCH-001")
    # 5) 删掉缺口 + 重算 digest -> 001；truncated 无 omitted -> 001
    t6 = copy.deepcopy(h); _section(t6, "gaps").clear(); t6["handoff_digest"] = oh.handoff_digest(t6)
    p6 = tmp_path / "t6.json"; _write_json(p6, t6)
    _err(_cli(root, "verify", "--file", str(p6)), "NF-OCH-001")
    t7 = copy.deepcopy(h); t7["truncated"] = True; t7["handoff_digest"] = oh.handoff_digest(t7)
    p7 = tmp_path / "t7.json"; _write_json(p7, t7)
    _err(_cli(root, "verify", "--file", str(p7)), "NF-OCH-001")
    # 6) fixtures：被改 digest / critical 缺口放进 omitted / extra field
    _err(_cli(root, "verify", "--file", str(FX / "invalid" / "inv-bad-digest.json")), "NF-OCH-003")
    _err(_cli(root, "verify", "--file", str(FX / "invalid" / "inv-critical-gap-omitted.json")), "NF-OCH-001")
    _err(_cli(root, "verify", "--file", str(FX / "invalid" / "inv-extra-field.json")), "NF-OCH-001")
    # 原始 valid 文件/订单始终未改，仍 verify 通过
    assert _ok(_cli(root, "verify", "--file", str(good)))["verified"] is True
    assert of.read_bytes() == obytes


# --------------------------------------------------------------------------- q10

def test_q10_unknown_bad_order_and_cli_parameter_errors(tmp_path: Path):
    root = tmp_path / "root"; patches = tmp_path / "patches"
    oid = "po_handoff-0010"
    _new_order(root, patches, oid, _good_patch(root))
    hfile = tmp_path / "h.json"; _write_json(hfile, _generate(root, oid))
    _err(_cli(root, "generate", "po_missing-0010"), "NF-OCH-004")
    _err(_cli(root, "generate", "bad id"), "NF-OCH-004")
    _err(_cli(root, "generate", oid + "/x"), "NF-OCH-004")
    _err(_cli(root, "verify", "po_missing-0010"), "NF-OCH-004")
    # 坏 JSON / 文件名与 id 不符 / order-check 失败
    badjson = root / "orders" / "po_badjson-0010.json"
    badjson.write_text("{not json", encoding="utf-8")
    _err(_cli(root, "generate", "po_badjson-0010"), "NF-OCH-004")
    valid_doc = _read(root / "orders" / f"{oid}.json")
    mismatch = copy.deepcopy(valid_doc)
    _write_json(root / "orders" / "po_mismatch-0010.json", mismatch)
    _err(_cli(root, "generate", "po_mismatch-0010"), "NF-OCH-004")
    invalid = copy.deepcopy(valid_doc)
    invalid["id"] = "po_invalidstate-0010"
    invalid["state"] = "bogus"
    _write_json(root / "orders" / "po_invalidstate-0010.json", invalid)
    _err(_cli(root, "generate", "po_invalidstate-0010"), "NF-OCH-005")
    # verify / export / 文件引用参数错
    _err(_cli(root, "verify"), "NF-OCH-006")
    _err(_cli(root, "verify", oid, "--file", str(hfile)), "NF-OCH-006")
    _err(_cli(root, "verify", "not-a-ref"), "NF-OCH-006")
    _err(_cli(root, "verify", "--file", str(tmp_path / "no-such.json")), "NF-OCH-002")
    bj = tmp_path / "bad-handoff.json"; bj.write_text("{bad", encoding="utf-8")
    _err(_cli(root, "verify", "--file", str(bj)), "NF-OCH-001")
    _err(_cli(root, "export", oid, "--format", "xml"), "NF-OCH-006")
    # 失败（未知/坏单）不写 root
    tree = _tree(root)
    _err(_cli(root, "generate", "po_unknown-0010"), "NF-OCH-004")
    _err(_cli(root, "generate", "po_invalidstate-0010"), "NF-OCH-005")
    assert _tree(root) == tree


# --------------------------------------------------------------------------- q11

def test_q11_pending_and_freeze_context_visible_critical_and_stale(tmp_path: Path):
    root = tmp_path / "root"; patches = tmp_path / "patches"
    oid = "po_handoff-0011"
    _new_order(root, patches, oid, _good_patch(root, title="状态上下文"))
    h0 = _generate(root, oid); _check_handoff(h0)
    assert _gap_labels(h0) == ["无关键缺口"]
    out0 = tmp_path / "h0.json"; _write_json(out0, h0)

    pending_path = _write_pending(root, oid, [_pending_entry(1, "d" * 64)])
    h1 = _generate(root, oid); _check_handoff(h1)
    assert "待重跑" in _gap_labels(h1) and "无关键缺口" not in _gap_labels(h1)
    gap = next(it for it in _section(h1, "gaps") if it["label"] == "待重跑")
    assert gap["critical"] is True and gap["path"] == f"watch-pending/{oid}.json" and gap["pointer"] == "/entries/0"
    assert "wt_v709-0001" in gap["text"] and "we_v709-0001" in gap["text"]
    assert "处理待重跑" in _next_labels(h1) and "先补关键缺口" in _next_labels(h1)
    assert h1["order_digest"] == h0["order_digest"] and h1["source_digest"] != h0["source_digest"]
    _assert_refs_and_pointers(root, h1)
    env = _err(_cli(root, "verify", "--file", str(out0)), "NF-OCH-007")
    assert env["result"]["stale"] is True and env["result"]["issues"][0]["path"] == "$.source_digest"
    out1 = tmp_path / "h1.json"; _write_json(out1, h1)
    assert _ok(_cli(root, "verify", "--file", str(out1)))["verified"] is True

    # pending 文件被改（digest 不符） -> 明确报损坏，不假装无缺口
    pd = _read(pending_path); pd["entries"][0]["reason"] = "tampered"; _write_json(pending_path, pd)
    h2 = _generate(root, oid); _check_handoff(h2)
    labels2 = _gap_labels(h2)
    assert "待重跑状态损坏" in labels2 and "待重跑" not in labels2
    assert all(it["critical"] for it in _section(h2, "gaps"))
    assert any("NF-WCH-010" in it["text"] for it in _section(h2, "gaps"))
    _err(_cli(root, "verify", "--file", str(out1)), "NF-OCH-007")
    pending_path.unlink()

    _release(root, oid)
    _freeze(root, oid)
    h3 = _generate(root, oid); _check_handoff(h3)
    assert h3["order_state"] == "released" and h3["next_action"] == "run"
    state_items = _section(h3, "state")
    assert any(it["label"] == "冻结状态" and "active 冻结" in it["text"] for it in state_items)
    assert "冻结约束" in _next_labels(h3) and "运行订单" in _next_labels(h3)
    assert _gap_labels(h3) == ["无关键缺口"]
    _assert_refs_and_pointers(root, h3)
    out3 = tmp_path / "h3.json"; _write_json(out3, h3)
    assert _ok(_cli(root, "verify", "--file", str(out3)))["verified"] is True

    # 额外坏冻结记录 -> 冻结状态损坏 critical，仍能显示 active 冻结
    badf = root / "order-freezes" / oid / "of_badbad-0011.json"
    badf.parent.mkdir(parents=True, exist_ok=True)
    badf.write_text("{bad", encoding="utf-8")
    h4 = _generate(root, oid); _check_handoff(h4)
    assert "冻结状态损坏" in _gap_labels(h4)
    assert any(it["label"] == "冻结状态" and "active 冻结" in it["text"] for it in _section(h4, "state"))
    assert "冻结约束" in _next_labels(h4)
    assert all(it["critical"] for it in _section(h4, "gaps"))
    badf.unlink()
    h5 = _generate(root, oid)
    assert h5 == h3, "删除坏的额外记录后应回到确定性 h3"

    # 绕过 guard 直接改 active 冻结中的订单内容 -> 冻结基线漂移 critical（不假装正常）
    op = root / "orders" / f"{oid}.json"
    od = _read(op); od["title"] = "被改的冻结单"; _write_json(op, od)
    h6 = _generate(root, oid); _check_handoff(h6)
    assert "冻结基线漂移" in _gap_labels(h6)
    assert any(it["label"] == "冻结状态" for it in _section(h6, "state"))
    assert all(it["critical"] for it in _section(h6, "gaps"))
    assert _section(h6, "next_steps") and all(it["critical"] for it in _section(h6, "next_steps"))


# --------------------------------------------------------------------------- q12

def test_q12_cli_human_json_export_readonly_and_confirm_gate(tmp_path: Path):
    root = tmp_path / "root"; patches = tmp_path / "patches"
    oid = "po_handoff-0012"
    _new_order(root, patches, oid, _good_patch(root, title="CLI 接手页", intent="验证 CLI human 与 export"))
    of = root / "orders" / f"{oid}.json"; obytes = of.read_bytes(); tree0 = _tree(root)
    h = _generate(root, oid); _check_handoff(h)

    r_gen = run_cli("order-handoff", "--root", str(root), "generate", oid)
    assert r_gen.returncode == 0
    assert r_gen.stdout.startswith("# 接手包 · CLI 接手页")
    assert "## 目标" in r_gen.stdout and "## 缺件与关键缺口" in r_gen.stdout and "验证 CLI human 与 export" in r_gen.stdout
    assert r_gen.stdout.replace("\r\n", "\n").strip() == oh.render_markdown(h).strip()
    r_show = run_cli("order-handoff", "--root", str(root), "show", oid)
    assert r_show.returncode == 0 and "# 接手包 · CLI 接手页" in r_show.stdout and "nf://order/" in r_show.stdout
    r_ver = _cli(root, "verify", oid, human=True)
    assert r_ver.returncode == 0 and "verified=True" in r_ver.stdout and "refs_checked=" in r_ver.stdout

    ex = _ok(_cli(root, "export", oid, "--format", "md"))
    assert ex["schema"] == "nf-order-handoff-export/1" and ex["format"] == "markdown"
    assert ex["written"] is False and ex["out"] is None
    assert ex["content"] == oh.render_markdown(h) and ex["bytes"] == len(ex["content"].encode("utf-8"))
    assert ex["word_count"] == h["word_count"] and ex["handoff_digest"] == h["handoff_digest"]
    exj = _ok(_cli(root, "export", oid, "--format", "json"))
    assert exj["format"] == "json" and json.loads(exj["content"]) == h
    assert exj["word_count"] == h["word_count"]
    assert _tree(root) == tree0 and of.read_bytes() == obytes

    out = tmp_path / "export" / "handoff.md"
    env = _err(_cli(root, "export", oid, "--format", "md", "--out", str(out)), "NF-OCH-008")
    assert not out.exists() and not out.parent.exists()
    assert _tree(root) == tree0
    ex2 = _ok(_cli(root, "export", oid, "--format", "md", "--out", str(out), "--confirm"))
    assert ex2["written"] is True and ex2["out"] == str(out.resolve())
    assert out.read_text(encoding="utf-8") == oh.render_markdown(h)
    assert ex2["bytes"] == out.stat().st_size
    outj = tmp_path / "export" / "handoff.json"
    ex3 = _ok(_cli(root, "export", oid, "--format", "json", "--out", str(outj), "--confirm"))
    assert ex3["written"] is True and _read(outj) == h
    assert _ok(_cli(root, "verify", "--file", str(outj)))["verified"] is True
    assert _ok(_cli(root, "verify", str(outj)))["verified"] is True
    assert _tree(root) == tree0 and of.read_bytes() == obytes


# --------------------------------------------------------------------------- q13

def test_q13_performance_and_basic_regression_lifecycle(tmp_path: Path):
    _perf_env = perf_gate.preflight()
    perf_results: list = []
    root = tmp_path / "root"; patches = tmp_path / "patches"
    oid = "po_handoff-0013"
    _new_order(root, patches, oid, _good_patch(root, title="性能单"))
    t0 = time.perf_counter()
    for _ in range(3):
        h = _generate(root, oid)
    s = _show(root, oid)
    v = _verify(root, oid)
    elapsed = time.perf_counter() - t0
    assert h["word_count"] <= 1000 and s["verified"] is True and v["verified"] is True
    perf_results.append(perf_gate.check_samples("v7_09_e2e.elapsed.max", budget_ms=30000.0, metric="max", samples_ms=[(elapsed) * 1000.0], environment=_perf_env))

    # 大单（多个输入）CLI 生成/显示/验证仍在宽限内，且 ≤300s 阅读预算
    root2 = tmp_path / "root2"; patches2 = tmp_path / "patches2"
    oid2 = "po_handoff-0013b"
    inputs = []
    for i in range(25):
        f = _write(root2, f"inputs/perf{i:02d}.md", f"perf {i}\n")
        inputs.append({"slot": f"slot{i:02d}", "uri": f"inputs/perf{i:02d}.md", "digest": _sha(f), "kind": "file"})
    _new_order(root2, patches2, oid2, _good_patch(root2, inputs=inputs, title="大单性能", params={f"p{i}": "x" * 50 for i in range(8)}))
    t1 = time.perf_counter()
    hb = _generate(root2, oid2)
    t_gen = time.perf_counter() - t1
    assert hb["word_count"] <= 1000 and hb["estimated_read_seconds"] <= 300
    t2 = time.perf_counter()
    sb = _show(root2, oid2); vb = _verify(root2, oid2)
    t_val = time.perf_counter() - t2
    assert sb["verified"] is True and vb["verified"] is True
    perf_results.append(perf_gate.check_samples("v7_09_e2e.t_gen.max", budget_ms=15000.0, metric="max", samples_ms=[(t_gen) * 1000.0], environment=_perf_env))
    perf_results.append(perf_gate.check_samples("v7_09_e2e.t_val.max", budget_ms=20000.0, metric="max", samples_ms=[(t_val) * 1000.0], environment=_perf_env))

    # 既有 order 生命周期不受影响
    _edit_order(root, patches, oid, {"title": "性能单-改"}, at=AT_EDIT)
    _release(root, oid)
    h3 = _generate(root, oid)
    assert h3["order_state"] == "released" and h3["next_action"] == "run"
    assert _ok(_ord(root, "show", oid))["order"]["id"] == oid
    assert any(o["id"] == oid for o in _ok(_ord(root, "list"))["orders"])
    perf_gate.enforce(perf_results)


# --------------------------------------------------------------------------- q14

def test_q14_docs_cli_plan_and_existing_cli_error_codes_regression():
    cli_text = (REPO / "app" / "docs" / "CLI.md").read_text(encoding="utf-8")
    assert "## 71. `nf order-handoff`" in cli_text
    sec = cli_text.split("## 71.", 1)[1]
    for needle in ("nf-order-handoff/1", "nf-order-handoff-verify/1", "order_handoff.py", "order_handoff_cmd.py",
                   "word_count", "estimated_read_seconds", "truncated", "omitted", "handoff_digest", "nf://order/",
                   "path", "pointer", "generate", "show", "verify", "export", "NF-OCH-001", "NF-OCH-008", "未做"):
        assert needle in sec, needle
    plan_text = PLAN.read_text(encoding="utf-8")
    assert "## 10. 收口" in plan_text
    sec10 = plan_text.split("## 10. 收口", 1)[1]
    for needle in ("V7-09", "S1", "S5", "order_handoff.py", "test_v7_09_e2e.py", "14 passed", "未做"):
        assert needle in sec10, needle
    codes = json.loads((SCHEMA_DIR / "error_codes.json").read_text(encoding="utf-8"))["codes"]
    by = {c["code"]: c for c in codes}
    assert len(codes) == len(by)
    assert all(code in by for code in OH_CODES)
    assert len([c for c in codes if c["code"].startswith("NF-OCH-")]) == 8
    for cmd in ("order", "production-template", "production-series", "order-batch", "order-branch", "watch",
                "order-merge", "order-freeze", "delivery-receipt", "address", "order-handoff"):
        r = run_cli(cmd, "--help")
        assert r.returncode == 0 and "usage" in r.stdout.lower(), cmd
    # 既有 V7-07/V7-08 schema 夹具仍可读（不改既有语义）
    for rel in ("order-freeze/nf-order-freeze.schema.json", "delivery-receipt/nf-delivery-receipt.schema.json",
                "delivery-receipt/nf-delivery-status.schema.json"):
        assert json.loads((SCHEMA_DIR / rel).read_text(encoding="utf-8"))["type"] == "object"
    assert not any(p.name == "nf-order-handoff.schema.json" for p in SCHEMA_DIR.glob("*.schema.json")), "不新增/不改顶层 schema 计数"
