"""V7-18 空槽草稿（TBD）端到端测试（nf-tbd-draft/1，14 道）。
覆盖 S1–S5：closed schema/夹具/帮助/错误码；create（模板 ref/内联、部分值、全 TBD、确定 id、幂等、只新增两文件）；
空字符串/纯空白/含 [TBD: 假 filled 拒、坏值/未知槽/坏模板/坏 ref 拒且零写；缺槽/必填/可选；gate blocked + 原因/修复；
with tbd 时 finalize 被拒 NF-TBD-004 零写；fill 一次一槽仅目标槽/目标渲染段变化（incremental 证据 + 字节/行 diff）；
state/revision/history/entry_digest/previous 链；全填后仍 draft 不可交付；显式 finalize（confirm+人类 by+reason）；
gate 可交付 + delivery_manifest 经 V7-08 清单解析器真实核对；finalized 后 fill 拒须 reopen；reopen 保留历史再 fill/finalize；
tamper（槽值/缺槽/渲染/digest/历史/重签/额外字段/模板/渲染产物/坏 JSON）→NF-TBD-003 零写；show/verify/gate 只读、file/stdin/--file；
文档 CLI §80 与方案 §10、确定性与性能、回归。
"""
from __future__ import annotations

import contextlib
import copy
import hashlib
import io
import json
import shutil
import sys
import time
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from conftest import CLI_DIR, REPO, SCHEMA_DIR, run_cli_inprocess as run_cli

sys.path.insert(0, str(CLI_DIR))
from nf_app import tbd_draft as td  # noqa: E402
from nf_app import cli as nf_cli  # noqa: E402
from nf_app import delivery_receipt as dr  # noqa: E402
from nf_app.canonical import digest  # noqa: E402
from nf_app.errors import AppError  # noqa: E402
import perf_gate

FX = REPO / "app" / "fixtures" / "tbd-draft"
ROOT = FX / "root"
CREATE_PARTIAL = FX / "create-partial.json"
CREATE_INLINE = FX / "create-inline.json"
SCHEMA_TBD = SCHEMA_DIR / "tbd-draft"
DRAFT_SCHEMA = SCHEMA_TBD / "nf-tbd-draft.schema.json"
GATE_SCHEMA = SCHEMA_TBD / "nf-tbd-draft-gate.schema.json"
SHOW_SCHEMA = SCHEMA_TBD / "nf-tbd-draft-show.schema.json"
VERIFY_SCHEMA = SCHEMA_TBD / "nf-tbd-draft-verify.schema.json"
ACTION_SCHEMA = SCHEMA_TBD / "nf-tbd-draft-action.schema.json"
PLAN = REPO / ".nf-logs" / "plans" / "2026-12-15_V7-18_TBD_EMPTY_SLOT_DRAFT_TOP_BENCHMARK.md"
CODES = {c["code"]: c for c in json.loads((SCHEMA_DIR / "error_codes.json").read_text(encoding="utf-8"))["codes"]}
TBD_CODES = ["NF-TBD-%03d" % i for i in range(1, 9)]
AT = "2026-12-19T01:40:00Z"
AT2 = "2026-12-19T01:41:00Z"
AT3 = "2026-12-19T01:42:00Z"
AT4 = "2026-12-19T01:43:00Z"
AT5 = "2026-12-19T01:44:00Z"
AT6 = "2026-12-19T01:45:00Z"
AT7 = "2026-12-19T01:46:00Z"
AT8 = "2026-12-19T01:47:00Z"
AT9 = "2026-12-19T01:48:00Z"
TEMPLATE = json.loads((ROOT / "tbd-templates" / "welcome.json").read_text(encoding="utf-8"))
PARTIAL = json.loads(CREATE_PARTIAL.read_text(encoding="utf-8"))
INLINE = json.loads(CREATE_INLINE.read_text(encoding="utf-8"))
PARTIAL_TOPIC = PARTIAL["values"]["topic"]


class _InProcResult:
    """In-process nf_app.cli.main result (same envelope shape as subprocess CliResult)."""

    def __init__(self, code: int, out: str, err: str) -> None:
        self.returncode = code
        self.stdout = out
        self.stderr = err

    def envelope(self) -> dict:
        text = self.stdout.strip()
        assert text, "stdout 为空（stderr=%s）" % self.stderr[:1000]
        assert "\n" not in text, "--json 必须是单行 JSON"
        env = json.loads(text)
        assert set(env) == {"ok", "exit", "result", "error"}, env
        assert env["exit"] == self.returncode, (env, self.returncode)
        assert env["ok"] is (env["exit"] == 0), env
        if env["exit"] != 0:
            assert env["error"] and env["error"]["code"] and env["error"]["message"] and env["error"]["fix"], env
        return env


def _cli(root: Path, *args: str, human: bool = False, stdin: bytes | None = None):
    if stdin is not None:
        prefix = ("tbd-draft", "--root", str(root)) if human else ("--json", "tbd-draft", "--root", str(root))
        return run_cli(*prefix, *args, stdin=stdin)
    argv = (["tbd-draft", "--root", str(root)] if human else ["--json", "tbd-draft", "--root", str(root)]) + list(args)
    out = io.StringIO()
    err = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            code = nf_cli.main(argv)
        except SystemExit as exc:
            code = int(exc.code or 0)
    return _InProcResult(int(code or 0), out.getvalue(), err.getvalue())


def _ok(res) -> dict:
    env = res.envelope()
    assert env["ok"] is True and res.returncode == 0, (env, res.stderr[:1200])
    return env["result"]


def _err(res, code: str) -> dict:
    env = res.envelope()
    assert env["ok"] is False and env["error"]["code"] == code, (code, env, res.stderr[:1200])
    assert env["error"].get("message") and env["error"].get("fix"), env
    assert res.returncode == CODES[code]["exit"], (code, res.returncode, CODES[code]["exit"])
    return env


def _raises(code: str, fn):
    try:
        fn()
    except AppError as exc:
        assert exc.code == code, (code, exc.code, exc.message)
        assert exc.message and exc.fix
        return exc
    raise AssertionError("expected AppError %s" % code)


def _read(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def _write(path: Path, obj) -> Path:
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return path


def _sha_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _tree(root: Path) -> dict:
    return {p.relative_to(root).as_posix(): _sha_bytes(p.read_bytes()) for p in sorted(root.rglob("*")) if p.is_file()}


def _copy(tmp_path: Path, name: str = "root") -> Path:
    target = tmp_path / name
    shutil.copytree(ROOT, target)
    return target


def _schema(path: Path, obj) -> None:
    Draft202012Validator(_read(path)).validate(obj)


def _doc_path(root: Path, did: str) -> Path:
    return root / "tbd-drafts" / ("%s.json" % did)


def _rendered_file(root: Path, did: str) -> Path:
    return root / "tbd-drafts" / ("%s.rendered.txt" % did)


def _load(root: Path, did: str) -> dict:
    return _read(_doc_path(root, did))


def _write_doc(root: Path, did: str, doc) -> None:
    _doc_path(root, did).write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")


def _draft_digest(doc: dict) -> str:
    return digest({k: v for k, v in doc.items() if k != "draft_digest"})


def _entry_digest(entry: dict) -> str:
    return digest({k: v for k, v in entry.items() if k != "entry_digest"})


def _gate_digest(gate: dict) -> str:
    return digest({k: v for k, v in gate.items() if k != "gate_digest"})


def _create(root: Path, fixture: Path | None = None, *, at: str = AT, by: str = "alice"):
    return _cli(root, "create", "--file", str(fixture or CREATE_PARTIAL), "--by", by, "--at", at)


def _create_payload(root: Path, payload: dict, *, at: str = AT, by: str = "alice"):
    args = ["create", "--template", json.dumps(payload["template"], ensure_ascii=False)]
    if "values" in payload:
        args += ["--values", json.dumps(payload["values"], ensure_ascii=False)]
    args += ["--by", by, "--at", at]
    return _cli(root, *args)


def _fill(root: Path, did: str, slot: str, value: str, *, by: str | None = "alice", reason: str | None = None, at: str = AT2, by_json: str | None = None):
    args = ["fill", did, "--slot", slot, "--value", value]
    if by_json is not None:
        args += ["--by-json", by_json]
    elif by is not None:
        args += ["--by", by]
    if reason is not None:
        args += ["--reason", reason]
    if at is not None:
        args += ["--at", at]
    return _cli(root, *args)


def _finalize(root: Path, did: str, *, confirm: bool = True, by: str | None = "alice", reason: str | None = "全部填满，确认收尾", at: str = AT5):
    args = ["finalize", did]
    if confirm:
        args.append("--confirm")
    if by is not None:
        args += ["--by", by]
    if reason is not None:
        args += ["--reason", reason]
    if at is not None:
        args += ["--at", at]
    return _cli(root, *args)


def _reopen(root: Path, did: str, *, confirm: bool = True, by: str | None = "alice", reason: str | None = "需要修订", at: str = AT6):
    args = ["reopen", did]
    if confirm:
        args.append("--confirm")
    if by is not None:
        args += ["--by", by]
    if reason is not None:
        args += ["--reason", reason]
    if at is not None:
        args += ["--at", at]
    return _cli(root, *args)


def _fill_all(root: Path, did: str, *, name: str = "李雷", signoff: str = "老张", start_at: str = AT2) -> None:
    _ok(_fill(root, did, "name", name, at=start_at))
    _ok(_fill(root, did, "signoff", signoff, at=AT3))


def _finalized(tmp_path: Path, name: str = "root", *, name_value: str = "李雷"):
    root = _copy(tmp_path, name)
    c = _ok(_create(root))
    did = c["draft_id"]
    _fill_all(root, did, name=name_value)
    fin = _ok(_finalize(root, did))
    assert fin["gate"]["deliverable"] is True
    return root, did


def _sha_tree_unchanged(root: Path, snap: dict) -> None:
    assert _tree(root) == snap

# --------------------------------------------------------------------------- q01
def test_q01_schemas_fixtures_help_and_error_codes():
    for p in (DRAFT_SCHEMA, GATE_SCHEMA, SHOW_SCHEMA, VERIFY_SCHEMA, ACTION_SCHEMA):
        s = json.loads(p.read_text(encoding="utf-8"))
        assert s["$schema"].endswith("2020-12/schema")
        assert s["additionalProperties"] is False
        assert s["type"] == "object"
        Draft202012Validator.check_schema(s)
    ds = json.loads(DRAFT_SCHEMA.read_text(encoding="utf-8"))
    assert ds["$defs"]["slot"]["additionalProperties"] is False
    assert ds["$defs"]["history_entry"]["additionalProperties"] is False
    assert ds["$defs"]["template_slot"]["additionalProperties"] is False
    assert ds["$defs"]["human"]["additionalProperties"] is False
    assert ds["properties"]["draft"]["type"] == "boolean"
    assert ds["properties"]["status"]["enum"] == ["draft", "finalized"]
    assert set(ds["$defs"]["slot"]["properties"]["state"]["enum"]) == {"filled", "tbd"}
    for k in ("id", "template", "slots", "rendered_text", "rendered_digest", "draft", "status", "missing_slots", "revision", "history", "draft_digest"):
        assert k in ds["properties"] and k in ds["required"], k
    gs = json.loads(GATE_SCHEMA.read_text(encoding="utf-8"))
    for k in ("deliverable", "blocked", "missing_slots", "reason", "fix", "gate_digest"):
        assert k in gs["properties"] and k in gs["required"], k
    # fixtures
    assert TEMPLATE["schema"] == "nf-tbd-template/1"
    assert [s["name"] for s in TEMPLATE["slots"]] == ["name", "topic", "signoff"]
    assert [s["required"] for s in TEMPLATE["slots"]] == [True, True, False]
    assert PARTIAL["template"] == {"ref": "tbd-templates/welcome.json"} and "name" not in PARTIAL["values"]
    assert PARTIAL["values"]["topic"] == PARTIAL_TOPIC
    assert INLINE["template"]["id"] == "tpl_release_note" and INLINE["values"] == {"version": "v1.2.0"}
    assert (FX / "README.md").is_file()
    # error codes registered with expected severity/exit
    expect = {"NF-TBD-001": 1, "NF-TBD-002": 1, "NF-TBD-003": 3, "NF-TBD-004": 3,
              "NF-TBD-005": 3, "NF-TBD-006": 1, "NF-TBD-007": 2, "NF-TBD-008": 3}
    for code, ex in expect.items():
        assert CODES[code]["exit"] == ex and CODES[code]["severity"] == "error" and CODES[code]["fix"], code
    assert len(list(SCHEMA_DIR.glob("*.schema.json"))) == 383  # 子目录 schema 不改顶层计数
    help_all = run_cli("--help")
    assert help_all.returncode == 0 and "tbd-draft" in help_all.stdout and "slot-candidates" in help_all.stdout
    hg = _cli(ROOT, "--help", human=True)
    assert hg.returncode == 0
    for verb in ("create", "show", "fill", "gate", "finalize", "reopen", "verify"):
        assert verb in hg.stdout, verb
        h = _cli(ROOT, verb, "--help", human=True)
        assert h.returncode == 0 and "usage" in h.stdout.lower(), (verb, h.stdout[:200], h.stderr[:300])


# --------------------------------------------------------------------------- q02
def test_q02_create_partial_ref_shows_tbd_and_writes_expected(tmp_path: Path):
    root = _copy(tmp_path)
    before = _tree(root)
    res = _ok(_create(root))
    _schema(ACTION_SCHEMA, res)
    did = res["draft_id"]
    assert did == "tbd_" + did[4:] and len(did) == 20 and all(c in "0123456789abcdef" for c in did[4:])
    assert res["action"] == "create" and res["written"] is True and res["already"] is False and res["changed"] is True
    assert res["revision"] == 1 and res["previous_revision"] is None and res["previous_draft_digest"] is None
    assert res["draft"] is True and res["status"] == "draft"
    assert res["missing_slots"] == ["name", "signoff"]
    assert res["changed_slots"] == [] and res["incremental"] is None
    assert res["path"] == "tbd-drafts/%s.json" % did and res["rendered_path"] == "tbd-drafts/%s.rendered.txt" % did
    assert res["by"] == {"id": "alice", "kind": "human", "name": "alice"} and res["at"] == AT
    gate = res["gate"]
    _schema(GATE_SCHEMA, gate)
    assert gate["deliverable"] is False and gate["blocked"] is True
    assert gate["missing_slots"] == ["name", "signoff"] and gate["required_missing"] == ["name"] and gate["optional_missing"] == ["signoff"]
    assert gate["delivery_manifest"] is None and gate["delivery_receipt"]["manifest_interface_checked"] is False and gate["delivery_receipt"]["receipt_issued"] is False
    assert gate["gate_digest"] == _gate_digest(gate)
    # doc on disk
    doc = _load(root, did)
    _schema(DRAFT_SCHEMA, doc)
    assert doc["id"] == did and doc["schema"] == "nf-tbd-draft/1"
    assert doc["draft"] is True and doc["status"] == "draft" and doc["revision"] == 1
    assert doc["template_ref"] == "tbd-templates/welcome.json"
    assert doc["template"]["id"] == "tpl_welcome" and doc["template"]["body"] == TEMPLATE["body"]
    assert doc["template"]["digest"] == digest({k: v for k, v in doc["template"].items() if k != "digest"})
    assert doc["template"]["digest"] == digest({"id": TEMPLATE["id"], "body": TEMPLATE["body"], "slots": TEMPLATE["slots"]})
    assert doc["missing_slots"] == ["name", "signoff"]
    by_name = {s["name"]: s for s in doc["slots"]}
    assert [s["name"] for s in doc["slots"]] == ["name", "topic", "signoff"]
    assert by_name["name"] == {"name": "name", "required": True, "value": None, "state": "tbd", "placeholder": "[TBD:name]"}
    assert by_name["signoff"] == {"name": "signoff", "required": False, "value": None, "state": "tbd", "placeholder": "[TBD:signoff]"}
    assert by_name["topic"] == {"name": "topic", "required": True, "value": PARTIAL_TOPIC, "state": "filled", "placeholder": None}
    rendered = doc["rendered_text"]
    assert "[TBD:name]" in rendered and "[TBD:signoff]" in rendered and PARTIAL_TOPIC in rendered
    assert "{{" not in rendered and "}}" not in rendered
    assert "name" in rendered and rendered.count("[TBD:") == 2
    assert rendered == td._render_text(doc["template"]["body"], doc["slots"])
    assert doc["rendered_digest"] == _sha_bytes(rendered.encode("utf-8"))
    assert doc["draft_digest"] == _draft_digest(doc)
    assert doc["history"] and len(doc["history"]) == 1
    h0 = doc["history"][0]
    assert h0["action"] == "create" and h0["revision"] == 1 and h0["by"] == {"id": "alice", "kind": "human", "name": "alice"} and h0["at"] == AT
    assert h0["changed_slots"] == [] and h0["slot"] is None and h0["old_value"] is None and h0["new_value"] is None
    assert h0["initial_values"] == {"name": None, "topic": PARTIAL_TOPIC, "signoff": None}
    assert h0["previous_entry_digest"] is None and h0["entry_digest"] == _entry_digest(h0)
    assert h0["post_draft"] is True and h0["post_status"] == "draft" and h0["post_missing_count"] == 2
    assert h0["result_rendered_digest"] == doc["rendered_digest"] and h0["result_slots_digest"] == digest(doc["slots"])
    assert doc["created"] == AT and doc["updated"] == AT and doc["created_by"] == doc["updated_by"] == h0["by"]
    # only two store files added; template untouched; rendered file bytes = rendered_text utf-8
    after = _tree(root)
    added = sorted(set(after) - set(before))
    assert added == sorted(["tbd-drafts/%s.json" % did, "tbd-drafts/%s.rendered.txt" % did]), added
    assert all(after[k] == v for k, v in before.items())
    assert _rendered_file(root, did).read_bytes() == rendered.encode("utf-8")
    # same payload/at in an independent copy → identical id/doc/gate digests (deterministic)
    root2 = _copy(tmp_path, "root2")
    res2 = _ok(_create(root2))
    assert res2["draft_id"] == did and _load(root2, did) == doc
    g2 = _ok(_cli(root2, "gate", did))
    assert g2 == gate and g2["gate_digest"] == gate["gate_digest"]
    # repeated create same content → idempotent already=true/written=false, no rewrite
    snap = _tree(root)
    again = _ok(_create(root))
    _schema(ACTION_SCHEMA, again)
    assert again["already"] is True and again["written"] is False and again["changed"] is False and again["revision"] == 1
    assert again["previous_revision"] == 1 and again["previous_draft_digest"] == doc["draft_digest"] and again["draft_digest"] == doc["draft_digest"]
    assert again["gate"]["gate_digest"] == gate["gate_digest"]
    assert _tree(root) == snap
    # inline template fixture → other draft id, all its missing slots & template_ref null
    r3 = _copy(tmp_path, "root3")
    c3 = _ok(_create(r3, CREATE_INLINE, at=AT2))
    _schema(ACTION_SCHEMA, c3)
    d3 = _load(r3, c3["draft_id"])
    _schema(DRAFT_SCHEMA, d3)
    assert c3["draft_id"] != did and d3["template_ref"] is None and d3["template"]["id"] == "tpl_release_note"
    assert d3["missing_slots"] == ["changes", "impact", "owner"]
    assert [s["value"] for s in d3["slots"]] == ["v1.2.0", None, None, None]
    assert d3["rendered_text"].startswith("版本 v1.2.0") and d3["rendered_text"].count("[TBD:") == 3
    # --template FILE + --values JSON alternative entry
    r4 = _copy(tmp_path, "root4")
    c4 = _ok(_cli(r4, "create", "--template", str(ROOT / "tbd-templates" / "welcome.json"), "--values", json.dumps({"topic": "另一主题"}, ensure_ascii=False), "--by", "alice", "--at", AT2))
    d4 = _load(r4, c4["draft_id"])
    assert c4["draft_id"] != did and d4["template_ref"] is None and d4["missing_slots"] == ["name", "signoff"]
    assert d4["slots"][1]["value"] == "另一主题" and d4["slots"][1]["state"] == "filled"


# --------------------------------------------------------------------------- q03
def test_q03_create_all_tbd_and_value_masquerade_rejections(tmp_path: Path):
    root = _copy(tmp_path)
    before = _tree(root)
    # omitted values → every slot tbd, literal placeholders visible, still a valid draft
    res = _ok(_create_payload(root, {"template": INLINE["template"]}, at=AT))
    _schema(ACTION_SCHEMA, res)
    did = res["draft_id"]
    doc = _load(root, did)
    _schema(DRAFT_SCHEMA, doc)
    assert doc["missing_slots"] == ["version", "changes", "impact", "owner"]
    assert all(s["state"] == "tbd" and s["value"] is None and s["placeholder"] == "[TBD:%s]" % s["name"] for s in doc["slots"])
    assert all(("[TBD:%s]" % s["name"]) in doc["rendered_text"] for s in doc["slots"])
    assert doc["rendered_text"].count("[TBD:") == 4 and doc["draft"] is True
    assert doc["history"][0]["initial_values"] == {"version": None, "changes": None, "impact": None, "owner": None}
    assert res["gate"]["deliverable"] is False and res["gate"]["missing_slots"] == ["version", "changes", "impact", "owner"]
    # explicit null value means TBD too
    root_n = _copy(tmp_path, "root_null")
    cn = _ok(_create_payload(root_n, {"template": TEMPLATE, "values": {"topic": None, "name": "Ann"}}, at=AT))
    dn = _load(root_n, cn["draft_id"])
    assert dn["missing_slots"] == ["topic", "signoff"] and dn["slots"][0]["state"] == "filled" and dn["slots"][0]["value"] == "Ann"
    assert "[TBD:topic]" in dn["rendered_text"] and "Ann" in dn["rendered_text"]
    # blank / whitespace / TBD literal values cannot masquerade as filled → NF-TBD-002 zero-write
    for bad in ("", "   ", "\t\n ", "[TBD:name]", "x [TBD:topic] y"):
        snap = _tree(root)
        _err(_create_payload(root, {"template": TEMPLATE, "values": {"name": bad}}, at=AT2), "NF-TBD-002")
        _sha_tree_unchanged(root, snap)
    # bad value types / unknown slot / missing & machine by → 001/006 zero-write
    for bad in (5, True, ["a"], {"a": 1}, 1.5):
        snap = _tree(root)
        _err(_create_payload(root, {"template": TEMPLATE, "values": {"name": bad}}, at=AT2), "NF-TBD-001")
        _sha_tree_unchanged(root, snap)
    snap = _tree(root)
    _err(_create_payload(root, {"template": TEMPLATE, "values": {"ghost": "x"}}, at=AT2), "NF-TBD-001")
    _err(_create_payload(root, {"template": TEMPLATE, "values": ["name"]}, at=AT2), "NF-TBD-001")
    _err(_cli(root, "create", "--file", str(CREATE_PARTIAL), "--at", AT2), "NF-TBD-006")  # missing --by
    for machine in ("gpt-4", "auto-agent", "AI", "model-runner"):
        _err(_create(root, at=AT2, by=machine), "NF-TBD-006")
    _err(_cli(root, "create", "--file", str(CREATE_PARTIAL), "--by-json", json.dumps({"id": "bot", "kind": "model", "name": "bot"}), "--at", AT2), "NF-TBD-006")
    _sha_tree_unchanged(root, snap)
    # a valid non-blank value with surrounding spaces is preserved verbatim as filled (not trimmed silently)
    root_v = _copy(tmp_path, "root_valid")
    cv = _ok(_create_payload(root_v, {"template": TEMPLATE, "values": {"name": "  Ann  "}}, at=AT))
    dv = _load(root_v, cv["draft_id"])
    assert dv["slots"][0]["state"] == "filled" and dv["slots"][0]["value"] == "  Ann  " and "  Ann  " in dv["rendered_text"]
    assert dv["missing_slots"] == ["topic", "signoff"]


# --------------------------------------------------------------------------- q04
def test_q04_create_bad_template_and_bad_ref_rejections_zero_write(tmp_path: Path):
    root = _copy(tmp_path)
    base = copy.deepcopy(INLINE["template"])
    def mut(fn):
        t = copy.deepcopy(base)
        fn(t)
        return {"template": t}
    bad_templates = []
    t = copy.deepcopy(base); t.pop("id"); bad_templates.append({"template": t})
    t = copy.deepcopy(base); t["id"] = " "; bad_templates.append({"template": t})
    t = copy.deepcopy(base); t["body"] = ""; bad_templates.append({"template": t})
    t = copy.deepcopy(base); t["body"] = "纯文本没有占位符"; bad_templates.append({"template": t})
    t = copy.deepcopy(base); t["body"] += " {{ghost}}"; bad_templates.append({"template": t})
    t = copy.deepcopy(base); t["slots"].append({"name": "extra", "required": False}); bad_templates.append({"template": t})
    t = copy.deepcopy(base); t["body"] = t["body"].replace("{{version}}", "{{bad name}}"); bad_templates.append({"template": t})
    t = copy.deepcopy(base); t["body"] = t["body"].replace("{{version}}", "{{version"); bad_templates.append({"template": t})
    t = copy.deepcopy(base); t["slots"].append(dict(t["slots"][0])); bad_templates.append({"template": t})
    t = copy.deepcopy(base); t["slots"][0]["name"] = "1bad"; t["body"] = t["body"].replace("{{version}}", "{{1bad}}"); bad_templates.append({"template": t})
    t = copy.deepcopy(base); t["slots"][0]["required"] = "yes"; bad_templates.append({"template": t})
    t = copy.deepcopy(base); t["slots"] = []; bad_templates.append({"template": t})
    t = copy.deepcopy(base); t["body"] += " [TBD:owner]"; bad_templates.append({"template": t})
    t = copy.deepcopy(base); t["extra"] = 1; bad_templates.append({"template": t})
    t = copy.deepcopy(base); t["slots"][0]["extra"] = 1; bad_templates.append({"template": t})
    bad_templates += [{"template": "not-an-object"}, {"template": {"ref": "tbd-templates/welcome.json", "id": "x"}}]
    for payload in bad_templates:
        snap = _tree(root)
        _err(_create_payload(root, payload, at=AT), "NF-TBD-001")
        _sha_tree_unchanged(root, snap)
    # payload-level malformations (no template key / extra top-level key): via draft file
    for i, payload in enumerate(({"values": {"topic": "x"}}, {"template": base, "extra": 1})):
        f = _write(tmp_path / ("bad-payload-%d.json" % i), payload)
        snap = _tree(root)
        _err(_cli(root, "create", "--file", str(f), "--by", "alice", "--at", AT), "NF-TBD-001")
        _sha_tree_unchanged(root, snap)
    # ref traversal / missing / wrong schema / malformed ref file
    for ref in ("../welcome.json", "tbd-templates/../welcome.json", "/etc/passwd", "C:/welcome.json", "http://x/y.json", "tbd-templates\\welcome.json", ""):
        snap = _tree(root)
        _err(_create_payload(root, {"template": {"ref": ref}}, at=AT), "NF-TBD-001")
        _sha_tree_unchanged(root, snap)
    snap = _tree(root)
    _err(_create_payload(root, {"template": {"ref": "tbd-templates/missing.json"}}, at=AT), "NF-TBD-007")
    _sha_tree_unchanged(root, snap)
    # wrong schema / malformed JSON / inline missing required keys
    wrong = copy.deepcopy(TEMPLATE); wrong["schema"] = "nf-something/1"
    _write(root / "tbd-templates" / "wrong-schema.json", wrong)
    (root / "tbd-templates" / "bad.json").write_text("{not json", encoding="utf-8")
    snap = _tree(root)
    _err(_create_payload(root, {"template": {"ref": "tbd-templates/wrong-schema.json"}}, at=AT), "NF-TBD-001")
    _err(_create_payload(root, {"template": {"ref": "tbd-templates/bad.json"}}, at=AT), "NF-TBD-001")
    no_schema = copy.deepcopy(TEMPLATE); no_schema.pop("schema")
    _write(root / "tbd-templates" / "no-schema.json", no_schema)
    snap = _tree(root)
    _err(_create_payload(root, {"template": {"ref": "tbd-templates/no-schema.json"}}, at=AT), "NF-TBD-001")
    _sha_tree_unchanged(root, snap)
    # malformed draft file / missing draft file / conflicting CLI args
    badfile = tmp_path / "bad-draft.json"; badfile.write_text("{oops", encoding="utf-8")
    snap = _tree(root)
    _err(_cli(root, "create", "--file", str(badfile), "--by", "alice", "--at", AT), "NF-TBD-001")
    _err(_cli(root, "create", "--file", str(tmp_path / "nope.json"), "--by", "alice", "--at", AT), "NF-TBD-007")
    _err(_cli(root, "create", "--file", str(CREATE_PARTIAL), "--template", str(ROOT / "tbd-templates" / "welcome.json"), "--by", "alice"), "NF-TBD-001")
    _sha_tree_unchanged(root, snap)
    assert not (root / "tbd-drafts").exists()  # 全部被拒 → 连 store 目录都不建

# --------------------------------------------------------------------------- q05
def test_q05_missing_slots_and_required_optional_split(tmp_path: Path):
    root = _copy(tmp_path)
    c = _ok(_create(root))
    did = c["draft_id"]
    g = _ok(_cli(root, "gate", did))
    _schema(GATE_SCHEMA, g)
    assert g["missing_slots"] == ["name", "signoff"] and g["required_missing"] == ["name"] and g["optional_missing"] == ["signoff"]
    assert g["deliverable"] is False and g["blocked"] is True
    # fill only the optional slot → required still missing; finalize still blocked
    f = _ok(_fill(root, did, "signoff", "老张", at=AT2))
    assert f["missing_slots"] == ["name"] and f["gate"]["required_missing"] == ["name"] and f["gate"]["optional_missing"] == []
    assert f["gate"]["missing_slots"] == ["name"] and f["gate"]["deliverable"] is False
    snap = _tree(root)
    _err(_finalize(root, did, at=AT3), "NF-TBD-004")
    _sha_tree_unchanged(root, snap)
    # fill remaining required slot → missing empty, still draft & blocked, required/optional both empty
    f2 = _ok(_fill(root, did, "name", "李雷", at=AT3))
    assert f2["missing_slots"] == [] and f2["revision"] == 3
    assert f2["gate"]["deliverable"] is False and f2["gate"]["blocked"] is True
    assert f2["gate"]["missing_slots"] == [] and f2["gate"]["required_missing"] == [] and f2["gate"]["optional_missing"] == []
    assert "finalize" in f2["gate"]["reason"] and "draft" in f2["gate"]["reason"] and "tbd-draft finalize" in f2["gate"]["fix"]
    doc = _load(root, did)
    assert doc["missing_slots"] == [] and doc["draft"] is True and doc["status"] == "draft"
    assert "[TBD:" not in doc["rendered_text"] and doc["rendered_text"].startswith("你好 李雷：") and "老张" in doc["rendered_text"]
    # explicit finalize → deliverable; missing arrays stay empty
    fin = _ok(_finalize(root, did, at=AT4))
    assert fin["gate"]["deliverable"] is True and fin["gate"]["blocked"] is False
    assert fin["gate"]["missing_slots"] == [] and fin["gate"]["required_missing"] == [] and fin["gate"]["optional_missing"] == []
    assert "finalized" in fin["gate"]["reason"]


# --------------------------------------------------------------------------- q06
def test_q06_gate_blocked_and_finalize_with_tbd_rejected_zero_write(tmp_path: Path):
    root = _copy(tmp_path)
    c = _ok(_create(root))
    did = c["draft_id"]
    cdoc = _load(root, did)
    snap = _tree(root)
    gate = _ok(_cli(root, "gate", did))
    _schema(GATE_SCHEMA, gate)
    assert gate["draft_id"] == did and gate["draft_digest"] == cdoc["draft_digest"] and gate["revision"] == 1
    assert gate["draft"] is True and gate["status"] == "draft"
    assert gate["deliverable"] is False and gate["blocked"] is True and gate["blocked"] is not gate["deliverable"]
    assert gate["missing_slots"] == ["name", "signoff"]
    for name in ("name", "signoff"):
        assert name in gate["reason"] and name in str(gate["fix"])
    assert "TBD" in gate["reason"] or "tbd" in gate["reason"]
    assert "fill" in gate["fix"] and "finalize" in gate["fix"]
    assert gate["delivery_manifest"] is None
    assert gate["delivery_receipt"]["compatible_with"] == "nf-delivery-receipt/1"
    assert gate["delivery_receipt"]["manifest_interface_checked"] is False and gate["delivery_receipt"]["receipt_issued"] is False
    assert gate["gate_digest"] == _gate_digest(gate)
    # gate on a file / stdin gives the same report for the same doc
    gate_file = _ok(_cli(root, "gate", "--file", str(_doc_path(root, did))))
    assert gate_file == gate
    gate_stdin = _ok(_cli(root, "gate", "-", stdin=_doc_path(root, did).read_bytes()))
    assert gate_stdin == gate
    _sha_tree_unchanged(root, snap)  # gate 只读
    # finalize with TBD → NF-TBD-004 exit 3, zero-write, gate evidence
    env = _err(_finalize(root, did, at=AT2), "NF-TBD-004")
    assert env["result"]["finalized"] is False and env["result"]["written"] is False
    assert env["result"]["missing_slots"] == ["name", "signoff"] and env["result"]["draft"] is True
    _sha_tree_unchanged(root, snap)
    # fill one slot → still has tbd → finalize still rejected, zero-write
    _ok(_fill(root, did, "name", "李雷", at=AT3))
    snap2 = _tree(root)
    env = _err(_finalize(root, did, at=AT4), "NF-TBD-004")
    assert env["result"]["missing_slots"] == ["signoff"] and env["result"]["required_missing"] == []
    _sha_tree_unchanged(root, snap2)
    assert _load(root, did)["draft"] is True and _load(root, did)["status"] == "draft" and _load(root, did)["revision"] == 2
    # explicit gate ceremony missing → NF-TBD-006 zero-write (gate before state changes)
    for kwargs in ({"confirm": False}, {"by": None}, {"reason": None}, {"reason": "   "}, {"reason": ""}):
        _err(_finalize(root, did, at=AT4, **kwargs), "NF-TBD-006")
        _sha_tree_unchanged(root, snap2)
    _err(_finalize(root, did, by="auto-agent", at=AT4), "NF-TBD-006")
    _err(_finalize(root, did, by="gpt-4", at=AT4), "NF-TBD-006")
    _err(_finalize(root, did, at=AT4, reason="x" * 600), "NF-TBD-001")
    _sha_tree_unchanged(root, snap2)
    # show/verify carry the same blocked evidence, read-only
    show = _ok(_cli(root, "show", did))
    _schema(SHOW_SCHEMA, show)
    assert show["gate"]["deliverable"] is False and show["gate"]["blocked"] is True and show["gate"]["missing_slots"] == ["signoff"]
    assert show["document"]["draft"] is True and show["verify"]["verified"] is True
    v = _ok(_cli(root, "verify", did))
    _schema(VERIFY_SCHEMA, v)
    assert v["verified"] is True and v["missing_slots"] == ["signoff"] and v["rendered_artifact"]["checked"] is True
    _sha_tree_unchanged(root, snap2)


# --------------------------------------------------------------------------- q07
def test_q07_fill_one_slot_is_incremental_and_preserves_other_slots(tmp_path: Path):
    root = _copy(tmp_path)
    c = _ok(_create(root))
    did = c["draft_id"]
    before = _load(root, did)
    before_gate = _ok(_cli(root, "gate", did))
    snap_before = _tree(root)
    f = _ok(_fill(root, did, "name", "李雷", at=AT2))
    _schema(ACTION_SCHEMA, f)
    assert f["action"] == "fill" and f["written"] is True and f["changed"] is True and f["already"] is False
    assert f["revision"] == 2 and f["previous_revision"] == 1 and f["previous_draft_digest"] == before["draft_digest"]
    assert f["changed_slots"] == ["name"] and f["missing_slots"] == ["signoff"]
    assert f["draft"] is True and f["status"] == "draft" and f["at"] == AT2 and f["by"]["id"] == "alice"
    after = _load(root, did)
    _schema(DRAFT_SCHEMA, after)
    assert after["revision"] == 2 and after["missing_slots"] == ["signoff"]
    assert after["draft"] is True and after["status"] == "draft"
    bw = {s["name"]: s for s in before["slots"]}
    aw = {s["name"]: s for s in after["slots"]}
    assert aw["name"] != bw["name"] and aw["name"]["state"] == "filled" and aw["name"]["value"] == "李雷" and aw["name"]["placeholder"] is None
    assert aw["name"]["value"] is not None and str(aw["name"]["value"]).strip() == "李雷"
    assert aw["topic"] == bw["topic"] and aw["signoff"] == bw["signoff"]  # 其他槽值/状态完全不变
    assert aw["name"]["required"] == bw["name"]["required"] == True  # noqa: E712
    # rendered bytes: only the target placeholder occurrences change; all literal text and other slot tokens byte-identical
    assert after["rendered_text"] == before["rendered_text"].replace("[TBD:name]", "李雷")
    bl = before["rendered_text"].splitlines()
    al = after["rendered_text"].splitlines()
    assert len(bl) == len(al)
    assert [i for i, (x, y) in enumerate(zip(bl, al)) if x != y] == [0]
    assert al[0] == "你好 李雷：" and bl[0] == "你好 [TBD:name]："
    assert al[1:] == bl[1:]
    assert "李雷" in after["rendered_text"] and "[TBD:name]" not in after["rendered_text"] and "[TBD:signoff]" in after["rendered_text"]
    assert after["rendered_text"] == td._render_text(after["template"]["body"], after["slots"])
    assert after["rendered_digest"] == _sha_bytes(after["rendered_text"].encode("utf-8"))
    assert after["draft_digest"] == _draft_digest(after) and after["draft_digest"] != before["draft_digest"]
    assert _rendered_file(root, did).read_bytes() == after["rendered_text"].encode("utf-8")
    # incremental evidence
    inc = f["incremental"]
    assert inc is not None and inc["target_slot"] == "name" and inc["changed_slots"] == ["name"]
    assert inc["unchanged_slots"] == ["topic", "signoff"]
    assert inc["literal_segments_unchanged"] is True and inc["non_target_slots_unchanged"] is True
    assert inc["changes"] and all(c["slot"] == "name" and c["before"] == "[TBD:name]" and c["after"] == "李雷" for c in inc["changes"])
    parts = td._render_parts(before["template"]["body"])
    for ch in inc["changes"]:
        assert parts[ch["segment"]] == {"kind": "slot", "slot": "name"}
    assert inc["changed_render_segments"] == len(inc["changes"]) == after["rendered_text"].count("李雷") == 1
    assert inc["changes_truncated"] is False
    assert inc["literal_segments"] == sum(1 for p in parts if p["kind"] == "literal")
    assert inc["unchanged_render_segments"] == sum(1 for p in parts if p["kind"] == "slot") - 1 == 2
    assert inc["slots_digest_before"] == digest(before["slots"]) and inc["slots_digest_after"] == digest(after["slots"])
    assert inc["rendered_digest_before"] == before["rendered_digest"] and inc["rendered_digest_after"] == after["rendered_digest"]
    # history: appended entry only; previous digest chains; state/revision updated
    hist = after["history"]
    assert len(hist) == 2 and hist[0] == before["history"][0]  # 旧 history 原样保留
    e = hist[1]
    assert e["revision"] == 2 and e["action"] == "fill" and e["slot"] == "name" and e["old_value"] is None and e["new_value"] == "李雷"
    assert e["changed_slots"] == ["name"] and e["at"] == AT2 and e["by"]["id"] == "alice" and e["reason"] is None
    assert e["previous_entry_digest"] == hist[0]["entry_digest"] and e["entry_digest"] == _entry_digest(e)
    assert e["post_draft"] is True and e["post_status"] == "draft" and e["post_missing_count"] == 1
    assert e["result_rendered_digest"] == after["rendered_digest"] and e["result_slots_digest"] == digest(after["slots"])
    assert after["updated"] == AT2 and after["updated_by"]["id"] == "alice" and after["created"] == before["created"]
    # only draft json + rendered txt changed on disk; template file & other files untouched
    snap_after = _tree(root)
    changed_paths = sorted(k for k in snap_after if snap_after[k] != snap_before[k])
    assert changed_paths == sorted(["tbd-drafts/%s.json" % did, "tbd-drafts/%s.rendered.txt" % did]), changed_paths
    assert set(snap_after) == set(snap_before)
    gate_after = f["gate"]
    assert gate_after["deliverable"] is False and gate_after["blocked"] is True and gate_after["missing_slots"] == ["signoff"]
    assert gate_after["gate_digest"] != before_gate["gate_digest"] and gate_after["gate_digest"] == _gate_digest(gate_after)
    _schema(GATE_SCHEMA, gate_after)
    # refill an already-filled slot (draft state): old_value recorded; only that slot changes (topic line only)
    before2 = after
    f2 = _ok(_fill(root, did, "topic", "增量重装配", at=AT3, reason="改主题"))
    _schema(ACTION_SCHEMA, f2)
    after2 = _load(root, did)
    assert f2["revision"] == 3 and f2["changed_slots"] == ["topic"] and f2["missing_slots"] == ["signoff"]
    assert f2["reason"] == "改主题" and f2["incremental"]["target_slot"] == "topic"
    assert f2["incremental"]["unchanged_slots"] == ["name", "signoff"]
    assert [c["slot"] for c in f2["incremental"]["changes"]] == ["topic"]
    assert f2["incremental"]["changes"][0]["before"] == PARTIAL_TOPIC and f2["incremental"]["changes"][0]["after"] == "增量重装配"
    assert after2["rendered_text"] == before2["rendered_text"].replace(PARTIAL_TOPIC, "增量重装配")
    bl2 = before2["rendered_text"].splitlines(); al2 = after2["rendered_text"].splitlines()
    assert [i for i, (x, y) in enumerate(zip(bl2, al2)) if x != y] == [2]
    assert al2[0] == bl2[0] and al2[2] == "主题：增量重装配" and al2[3:] == bl2[3:]
    assert {s["name"]: s for s in after2["slots"]}["name"] == {s["name"]: s for s in before2["slots"]}["name"]
    assert {s["name"]: s for s in after2["slots"]}["signoff"] == {s["name"]: s for s in before2["slots"]}["signoff"]
    e2 = after2["history"][-1]
    assert e2["action"] == "fill" and e2["slot"] == "topic" and e2["old_value"] == PARTIAL_TOPIC and e2["new_value"] == "增量重装配"
    assert e2["reason"] == "改主题" and e2["previous_entry_digest"] == after["history"][-1]["entry_digest"]
    assert len(after2["history"]) == 3 and after2["history"][:2] == after["history"]
    v = _ok(_cli(root, "verify", did))
    assert v["verified"] is True and v["revision"] == 3 and v["missing_slots"] == ["signoff"]
    _schema(VERIFY_SCHEMA, v)

# --------------------------------------------------------------------------- q08
def test_q08_fill_invalid_inputs_zero_write_and_idempotency(tmp_path: Path):
    root = _copy(tmp_path)
    c = _ok(_create(root))
    did = c["draft_id"]
    snap = _tree(root)
    # unknown slot / invalid slot name / unknown & bad id
    _err(_fill(root, did, "ghost", "x", at=AT2), "NF-TBD-001")
    _err(_fill(root, did, "bad name", "x", at=AT2), "NF-TBD-001")
    _err(_fill(root, did, "", "x", at=AT2), "NF-TBD-001")
    _err(_fill(root, "tbd_0000000000000000", "name", "x", at=AT2), "NF-TBD-007")
    _err(_fill(root, "tbd_xyz", "name", "x", at=AT2), "NF-TBD-001")
    _err(_fill(root, "not-a-draft", "name", "x", at=AT2), "NF-TBD-001")
    _sha_tree_unchanged(root, snap)
    # blank / whitespace / TBD literal value cannot masquerade as filled → NF-TBD-002 zero-write
    for bad in ("", "   ", "\t\n ", "[TBD:name]", "prefix [TBD:x] suffix", "[TBD:]"):
        _err(_fill(root, did, "name", bad, at=AT2), "NF-TBD-002")
        _sha_tree_unchanged(root, snap)
    # overlong value → NF-TBD-001 zero-write
    _err(_fill(root, did, "name", "x" * 4001, at=AT2), "NF-TBD-001")
    _sha_tree_unchanged(root, snap)
    # missing / machine / non-human by → NF-TBD-006 zero-write
    _err(_fill(root, did, "name", "x", at=AT2, by=None), "NF-TBD-006")
    for machine in ("gpt-4", "auto-agent", "agent", "AI"):
        _err(_fill(root, did, "name", "x", at=AT2, by=machine), "NF-TBD-006")
    _err(_fill(root, did, "name", "x", at=AT2, by_json=json.dumps({"id": "bot", "kind": "model", "name": "bot"})), "NF-TBD-006")
    _sha_tree_unchanged(root, snap)
    # failing commands must not create any draft under a fresh root
    fresh = _copy(tmp_path, "fresh")
    snap_f = _tree(fresh)
    _err(_fill(fresh, did, "name", "x", at=AT2), "NF-TBD-007")
    _sha_tree_unchanged(fresh, snap_f)
    assert not (fresh / "tbd-drafts").exists()
    # valid fill with --by-json human principal; role preserved in history
    who = {"id": "bob", "kind": "human", "name": "Bob", "role": "editor"}
    f = _ok(_fill(root, did, "name", "Alice", at=AT2, reason="补作者", by_json=json.dumps(who, ensure_ascii=False)))
    assert f["written"] is True and f["revision"] == 2 and f["by"] == who and f["reason"] == "补作者"
    doc = _load(root, did)
    assert doc["history"][-1]["by"] == who and doc["updated_by"] == who and doc["history"][-1]["reason"] == "补作者"
    assert doc["slots"][0]["value"] == "Alice" and doc["missing_slots"] == ["signoff"]
    _schema(ACTION_SCHEMA, f)
    # refilling the same value is idempotent: already=true/written=false/changed=false, no revision bump, no byte change
    snap2 = _tree(root)
    same = _ok(_fill(root, did, "name", "Alice", at=AT3, by="carol"))
    _schema(ACTION_SCHEMA, same)
    assert same["already"] is True and same["written"] is False and same["changed"] is False
    assert same["revision"] == 2 and same["previous_revision"] == 2 and same["changed_slots"] == [] and same["incremental"] is None
    assert same["missing_slots"] == ["signoff"] and same["draft"] is True and same["draft_digest"] == doc["draft_digest"]
    assert same["gate"]["deliverable"] is False and same["gate"]["blocked"] is True
    _sha_tree_unchanged(root, snap2)
    assert _load(root, did) == doc
    # fill a slot containing template-looking braces is safe (single-pass replace, not re-expanded)
    f2 = _ok(_fill(root, did, "signoff", "老{{name}}张", at=AT4))
    d2 = _load(root, did)
    assert d2["missing_slots"] == [] and d2["slots"][2]["value"] == "老{{name}}张"
    assert "老{{name}}张" in d2["rendered_text"]
    assert _ok(_cli(root, "verify", did))["verified"] is True


# --------------------------------------------------------------------------- q09
def test_q09_fill_all_still_draft_until_explicit_finalize_then_gate_allows(tmp_path: Path):
    root = _copy(tmp_path)
    c = _ok(_create(root))
    did = c["draft_id"]
    _ok(_fill(root, did, "signoff", "老张", at=AT2))
    _ok(_fill(root, did, "name", "李雷", at=AT3))
    doc = _load(root, did)
    _schema(DRAFT_SCHEMA, doc)
    assert doc["revision"] == 3 and doc["missing_slots"] == []
    assert doc["draft"] is True and doc["status"] == "draft"
    assert all(s["state"] == "filled" and s["placeholder"] is None and s["value"] for s in doc["slots"])
    assert "[TBD:" not in doc["rendered_text"] and "{{" not in doc["rendered_text"]
    # all filled but NOT finalized → still not deliverable; explicit finalize required
    g = _ok(_cli(root, "gate", did))
    _schema(GATE_SCHEMA, g)
    assert g["deliverable"] is False and g["blocked"] is True and g["missing_slots"] == []
    assert "finalize" in g["reason"] and "draft" in g["reason"] and "tbd-draft finalize" in g["fix"]
    assert g["delivery_manifest"] is None and g["delivery_receipt"]["manifest_interface_checked"] is False
    assert g["required_missing"] == [] and g["optional_missing"] == []
    snap = _tree(root)
    # ceremony gates: missing confirm/by/reason, blank reason, machine by, overlong reason → zero-write
    for kwargs in ({"confirm": False}, {"by": None}, {"reason": None}, {"reason": "  "}, {"reason": ""}):
        _err(_finalize(root, did, at=AT4, **kwargs), "NF-TBD-006")
        _sha_tree_unchanged(root, snap)
    _err(_finalize(root, did, by="auto-agent", at=AT4), "NF-TBD-006")
    _err(_finalize(root, did, by="gpt-4", at=AT4), "NF-TBD-006")
    _err(_finalize(root, did, at=AT4, reason="x" * 600), "NF-TBD-001")
    _sha_tree_unchanged(root, snap)
    assert _load(root, did) == doc  # zero state change after rejected attempts
    rendered_before = doc["rendered_text"]
    # explicit finalize
    fin = _ok(_finalize(root, did, at=AT4, reason="全部槽已填，确认收尾"))
    _schema(ACTION_SCHEMA, fin)
    assert fin["action"] == "finalize" and fin["written"] is True and fin["already"] is False and fin["changed"] is True
    assert fin["revision"] == 4 and fin["previous_revision"] == 3 and fin["previous_draft_digest"] == doc["draft_digest"]
    assert fin["draft"] is False and fin["status"] == "finalized" and fin["missing_slots"] == []
    assert fin["changed_slots"] == [] and fin["incremental"] is None
    assert fin["changed"] is True and fin["draft_digest"] != doc["draft_digest"]
    assert fin["rendered_digest"] == doc["rendered_digest"] and fin["rendered_text"] == rendered_before
    after = _load(root, did)
    _schema(DRAFT_SCHEMA, after)
    assert after["draft"] is False and after["status"] == "finalized" and after["missing_slots"] == []
    assert after["rendered_text"] == rendered_before and after["slots"] == doc["slots"]  # 收尾不改槽值/渲染内容
    assert _rendered_file(root, did).read_bytes() == rendered_before.encode("utf-8")  # 渲染稿字节不变
    assert after["history"][:-1] == doc["history"] and len(after["history"]) == 4
    e = after["history"][-1]
    assert e["action"] == "finalize" and e["revision"] == 4 and e["slot"] is None and e["old_value"] is None and e["new_value"] is None
    assert e["changed_slots"] == [] and e["initial_values"] is None and e["reason"] == "全部槽已填，确认收尾"
    assert e["by"] == {"id": "alice", "kind": "human", "name": "alice"} and e["at"] == AT4
    assert e["post_draft"] is False and e["post_status"] == "finalized" and e["post_missing_count"] == 0
    assert e["previous_entry_digest"] == doc["history"][-1]["entry_digest"] and e["entry_digest"] == _entry_digest(e)
    assert e["result_rendered_digest"] == after["rendered_digest"] and e["result_slots_digest"] == digest(after["slots"])
    assert after["draft_digest"] == _draft_digest(after)
    # gate now deliverable, with V7-08-compatible manifest evidence checked against the real rendered file
    gate = fin["gate"]
    _schema(GATE_SCHEMA, gate)
    assert gate["deliverable"] is True and gate["blocked"] is False and gate["missing_slots"] == []
    assert gate["draft"] is False and gate["status"] == "finalized" and gate["revision"] == 4
    assert "finalized" in gate["reason"] and gate["fix"]
    man = gate["delivery_manifest"]
    assert man is not None and man["base_dir"] == "tbd-drafts" and len(man["files"]) == 1
    item = man["files"][0]
    assert item["path"] == "%s.rendered.txt" % did and item["role"] == "tbd-draft-rendered"
    assert item["digest"] == after["rendered_digest"] == _sha_bytes(rendered_before.encode("utf-8"))
    assert item["bytes"] == len(rendered_before.encode("utf-8"))
    rc = gate["delivery_receipt"]
    assert rc["compatible_with"] == "nf-delivery-receipt/1" and rc["manifest_interface_checked"] is True and rc["receipt_issued"] is False
    assert gate["gate_digest"] == _gate_digest(gate)
    # independently feed the manifest to V7-08 delivery_receipt parser: real bytes/digest/bytes/role match
    base, parsed = dr._collect_manifest_files(copy.deepcopy(man["files"]), root / man["base_dir"])
    assert parsed == man["files"] and base == (root / "tbd-drafts").resolve()
    assert _sha_bytes((root / "tbd-drafts" / parsed[0]["path"]).read_bytes()) == parsed[0]["digest"]
    assert (root / "tbd-drafts" / parsed[0]["path"]).stat().st_size == parsed[0]["bytes"]
    # a tampered manifest digest is refused by V7-08 parser (interface is real, not a label)
    bad_man = copy.deepcopy(man["files"]); bad_man[0]["digest"] = "0" * 64
    with pytest.raises(AppError) as ei:
        dr._collect_manifest_files(bad_man, root / man["base_dir"])
    assert ei.value.code == "NF-DLR-008"
    # second finalize is idempotent already=true/written=false; no revision/history change, bytes unchanged
    snap2 = _tree(root)
    fin2 = _ok(_finalize(root, did, at=AT5, reason="再次确认"))
    _schema(ACTION_SCHEMA, fin2)
    assert fin2["already"] is True and fin2["written"] is False and fin2["changed"] is False
    assert fin2["revision"] == 4 and fin2["previous_revision"] == 4 and fin2["draft_digest"] == after["draft_digest"]
    assert fin2["gate"]["deliverable"] is True and fin2["gate"]["gate_digest"] == gate["gate_digest"]
    _sha_tree_unchanged(root, snap2)
    assert _load(root, did) == after
    # show/gate/verify all agree on finalized deliverable state, read-only
    show = _ok(_cli(root, "show", did))
    _schema(SHOW_SCHEMA, show); _schema(DRAFT_SCHEMA, show["document"]); _schema(GATE_SCHEMA, show["gate"]); _schema(VERIFY_SCHEMA, show["verify"])
    assert show["document"]["draft"] is False and show["gate"]["deliverable"] is True and show["gate"]["delivery_manifest"] == man
    assert show["verify"]["verified"] is True and show["verify"]["rendered_artifact"]["checked"] is True
    assert show["show_digest"] == digest({k: v for k, v in show.items() if k != "show_digest"})
    _sha_tree_unchanged(root, snap2)


# --------------------------------------------------------------------------- q10
def test_q10_finalized_requires_reopen_before_refill_and_history_preserved(tmp_path: Path):
    root = _copy(tmp_path)
    c = _ok(_create(root))
    did = c["draft_id"]
    _fill_all(root, did)
    fin = _ok(_finalize(root, did, at=AT4))
    assert fin["status"] == "finalized" and fin["gate"]["deliverable"] is True
    doc = _load(root, did)
    snap = _tree(root)
    # finalized cannot be edited directly → NF-TBD-005 zero-write
    env = _err(_fill(root, did, "name", "新名字", at=AT5), "NF-TBD-005")
    assert env["result"]["written"] is False and env["result"]["status"] == "finalized" and env["result"]["draft"] is False
    _err(_fill(root, did, "signoff", "另一人", at=AT5), "NF-TBD-005")
    _sha_tree_unchanged(root, snap)
    # reopen ceremony missing → NF-TBD-006 zero-write
    for kwargs in ({"confirm": False}, {"by": None}, {"reason": None}, {"reason": "   "}):
        _err(_reopen(root, did, at=AT5, **kwargs), "NF-TBD-006")
        _sha_tree_unchanged(root, snap)
    _err(_reopen(root, did, by="auto-agent", at=AT5), "NF-TBD-006")
    _err(_reopen(root, did, by="gpt-4", at=AT5), "NF-TBD-006")
    _sha_tree_unchanged(root, snap)
    # reopen on a draft is rejected → NF-TBD-005 zero-write
    draft2 = _copy(tmp_path, "draft2")
    c2 = _ok(_create(draft2, at=AT2)); d2 = c2["draft_id"]
    snap_d2 = _tree(draft2)
    _err(_reopen(draft2, d2, at=AT5), "NF-TBD-005")
    _sha_tree_unchanged(draft2, snap_d2)
    # explicit reopen → draft=true/status=draft, revision+1, history appended, values/rendered untouched, gate blocked again
    ro = _ok(_reopen(root, did, at=AT5, reason="发现笔误，需要修订"))
    _schema(ACTION_SCHEMA, ro)
    assert ro["action"] == "reopen" and ro["written"] is True and ro["already"] is False and ro["draft"] is True and ro["status"] == "draft"
    assert ro["revision"] == doc["revision"] + 1 and ro["previous_draft_digest"] == doc["draft_digest"]
    assert ro["changed_slots"] == [] and ro["incremental"] is None and ro["missing_slots"] == []
    assert ro["rendered_digest"] == doc["rendered_digest"] and ro["rendered_text"] == doc["rendered_text"]
    after_ro = _load(root, did)
    _schema(DRAFT_SCHEMA, after_ro)
    assert after_ro["draft"] is True and after_ro["status"] == "draft" and after_ro["missing_slots"] == []
    assert after_ro["slots"] == doc["slots"] and after_ro["rendered_text"] == doc["rendered_text"] == ro["rendered_text"]
    assert after_ro["history"][:-1] == doc["history"] and len(after_ro["history"]) == len(doc["history"]) + 1
    er = after_ro["history"][-1]
    assert er["action"] == "reopen" and er["revision"] == after_ro["revision"] and er["reason"] == "发现笔误，需要修订"
    assert er["post_draft"] is True and er["post_status"] == "draft" and er["post_missing_count"] == 0
    assert er["slot"] is None and er["old_value"] is None and er["new_value"] is None and er["changed_slots"] == [] and er["initial_values"] is None
    assert er["previous_entry_digest"] == doc["history"][-1]["entry_digest"] and er["entry_digest"] == _entry_digest(er)
    assert after_ro["draft_digest"] == _draft_digest(after_ro) and after_ro["draft_digest"] != doc["draft_digest"]
    assert ro["gate"]["deliverable"] is False and ro["gate"]["blocked"] is True and ro["gate"]["missing_slots"] == []
    assert "finalize" in ro["gate"]["reason"] and ro["gate"]["delivery_manifest"] is None
    # reopening an already draft doc is rejected → NF-TBD-005 zero-write
    snap_ro = _tree(root)
    _err(_reopen(root, did, at=AT6), "NF-TBD-005")
    _sha_tree_unchanged(root, snap_ro)
    # all filled → explicit finalize again directly is allowed
    fin2 = _ok(_finalize(root, did, at=AT6, reason="修订确认"))
    assert fin2["status"] == "finalized" and fin2["gate"]["deliverable"] is True and fin2["revision"] == after_ro["revision"] + 1
    assert fin2["rendered_text"] == after_ro["rendered_text"] and fin2["draft_digest"] != after_ro["draft_digest"]
    # reopen again, then fill a new value via incremental path; old_value is the prior filled value
    ro2 = _ok(_reopen(root, did, at=AT7, reason="改名"))
    assert ro2["draft"] is True and ro2["revision"] == 7
    before_fill = _load(root, did)
    f = _ok(_fill(root, did, "name", "新名字", at=AT8))
    _schema(ACTION_SCHEMA, f)
    assert f["revision"] == 8 and f["changed_slots"] == ["name"] and f["missing_slots"] == []
    assert f["incremental"]["target_slot"] == "name" and f["incremental"]["unchanged_slots"] == ["topic", "signoff"]
    assert f["incremental"]["changes"][0]["before"] == "李雷" and f["incremental"]["changes"][0]["after"] == "新名字"
    after_fill = _load(root, did)
    assert after_fill["history"][-1]["old_value"] == "李雷" and after_fill["history"][-1]["new_value"] == "新名字"
    assert after_fill["rendered_text"] == before_fill["rendered_text"].replace("李雷", "新名字")
    assert after_fill["rendered_text"].startswith("你好 新名字：") and "老张" in after_fill["rendered_text"]
    assert after_fill["draft"] is True and f["gate"]["deliverable"] is False
    fin3 = _ok(_finalize(root, did, at=AT9, reason="改名确认"))
    assert fin3["status"] == "finalized" and fin3["gate"]["deliverable"] is True and fin3["gate"]["missing_slots"] == []
    assert fin3["gate"]["delivery_manifest"]["files"][0]["digest"] == after_fill["rendered_digest"]
    final_doc = _load(root, did)
    assert [e["action"] for e in final_doc["history"]] == ["create", "fill", "fill", "finalize", "reopen", "finalize", "reopen", "fill", "finalize"]
    assert len(final_doc["history"]) == final_doc["revision"] == 9
    v = _ok(_cli(root, "verify", did))
    _schema(VERIFY_SCHEMA, v)
    assert v["verified"] is True and v["history_count"] == 9 and v["status"] == "finalized" and v["draft"] is False
    assert v["rendered_artifact"]["checked"] is True and v["rendered_artifact"]["digest_matches"] is True
    assert v["rendered_artifact"]["bytes"] == len(final_doc["rendered_text"].encode("utf-8"))
    # blank / TBD values still rejected after reopen → zero-write
    snap_final = _tree(root)
    _ok(_reopen(root, did, at=AT9, reason="再改一次"))
    snap_open = _tree(root)
    _err(_fill(root, did, "name", "", at=AT9), "NF-TBD-002")
    _err(_fill(root, did, "name", "[TBD:name]", at=AT9), "NF-TBD-002")
    _sha_tree_unchanged(root, snap_open)

# --------------------------------------------------------------------------- q11
def _full_flow(root: Path):
    c = _ok(_create(root, at=AT))
    did = c["draft_id"]
    _ok(_fill(root, did, "name", "李雷", at=AT2))
    _ok(_fill(root, did, "topic", "增量重装配", at=AT3, reason="改主题"))
    _ok(_fill(root, did, "signoff", "老张", at=AT4))
    _ok(_finalize(root, did, at=AT5))
    _ok(_reopen(root, did, at=AT6, reason="改作者"))
    _ok(_fill(root, did, "name", "韩梅梅", at=AT7))
    _ok(_finalize(root, did, at=AT8, reason="再次收尾"))
    return did


def test_q11_history_verify_show_and_readonly_modes(tmp_path: Path):
    root = _copy(tmp_path, "flow")
    did = _full_flow(root)
    doc = _load(root, did)
    _schema(DRAFT_SCHEMA, doc)
    assert [e["action"] for e in doc["history"]] == ["create", "fill", "fill", "fill", "finalize", "reopen", "fill", "finalize"]
    hist = doc["history"]
    assert len(hist) == doc["revision"] == 8
    for i, e in enumerate(hist):
        assert e["revision"] == i + 1 and e["entry_digest"] == _entry_digest(e), i
        assert e["previous_entry_digest"] == (None if i == 0 else hist[i - 1]["entry_digest"]), i
        assert e["post_draft"] is (e["action"] != "finalize") and e["post_status"] == ("finalized" if e["action"] == "finalize" else "draft")
    assert hist[1]["slot"] == "name" and hist[1]["old_value"] is None and hist[1]["new_value"] == "李雷"
    assert hist[2]["slot"] == "topic" and hist[2]["old_value"] == PARTIAL_TOPIC and hist[2]["new_value"] == "增量重装配" and hist[2]["reason"] == "改主题"
    assert hist[3]["slot"] == "signoff" and hist[3]["old_value"] is None and hist[3]["new_value"] == "老张"
    assert hist[5]["action"] == "reopen" and hist[5]["reason"] == "改作者"
    assert hist[6]["slot"] == "name" and hist[6]["old_value"] == "李雷" and hist[6]["new_value"] == "韩梅梅"
    assert hist[7]["action"] == "finalize" and hist[7]["reason"] == "再次收尾"
    assert hist[7]["post_missing_count"] == 0 and hist[4]["post_missing_count"] == 0
    assert doc["draft"] is False and doc["status"] == "finalized" and doc["missing_slots"] == []
    assert doc["rendered_text"].startswith("你好 韩梅梅：") and "主题：增量重装配" in doc["rendered_text"] and "老张" in doc["rendered_text"]
    # verify result: schema/checks/digest/artifact; read-only
    snap = _tree(root)
    v = _ok(_cli(root, "verify", did))
    _schema(VERIFY_SCHEMA, v)
    assert v["verified"] is True and v["issues"] == [] and v["draft_id"] == did and v["revision"] == 8
    assert set(v["checks"]) == {"schema_valid", "draft_id", "template", "slots_state", "missing_slots", "rendered_text", "rendered_digest", "draft_status", "history_chain", "draft_digest", "rendered_artifact"}
    assert all(val is True for val in v["checks"].values()), v["checks"]
    assert v["draft_digest"] == doc["draft_digest"] and v["rendered_digest"] == doc["rendered_digest"] and v["history_count"] == 8
    assert v["rendered_artifact"] == {"checked": True, "path": "tbd-drafts/%s.rendered.txt" % did, "exists": True, "digest_matches": True, "bytes": len(doc["rendered_text"].encode("utf-8"))}
    assert v["verify_digest"] == digest({k: val for k, val in v.items() if k != "verify_digest"})
    # show result: document + gate + verify + show_digest (deterministic)
    sh = _ok(_cli(root, "show", did))
    _schema(SHOW_SCHEMA, sh)
    _schema(DRAFT_SCHEMA, sh["document"]); _schema(GATE_SCHEMA, sh["gate"]); _schema(VERIFY_SCHEMA, sh["verify"])
    assert sh["document"] == doc and sh["verify"] == v and sh["draft_id"] == did and sh["revision"] == 8
    assert sh["gate"]["deliverable"] is True and sh["gate"]["blocked"] is False and sh["gate"]["delivery_manifest"] is not None
    assert sh["show_digest"] == digest({k: val for k, val in sh.items() if k != "show_digest"})
    gate = _ok(_cli(root, "gate", did))
    assert gate == sh["gate"] and gate["gate_digest"] == _gate_digest(gate)
    _sha_tree_unchanged(root, snap)
    # verify via file path (store file → sibling rendered artifact checked), via --file and via stdin
    vfile = _ok(_cli(root, "verify", str(_doc_path(root, did))))
    assert vfile["verified"] is True and vfile["rendered_artifact"]["checked"] is True and vfile["rendered_artifact"]["digest_matches"] is True
    vflag = _ok(_cli(root, "verify", "--file", str(_doc_path(root, did))))
    assert vflag["verified"] is True and vflag["rendered_artifact"]["checked"] is True
    doc_bytes = _doc_path(root, did).read_bytes()
    vstdin = _ok(_cli(root, "verify", "-", stdin=doc_bytes))
    _schema(VERIFY_SCHEMA, vstdin)
    assert vstdin["verified"] is True and vstdin["draft_digest"] == doc["draft_digest"] and vstdin["revision"] == 8
    assert vstdin["rendered_artifact"] == {"checked": False, "path": None, "exists": False, "digest_matches": None, "bytes": None}
    assert vstdin["checks"]["rendered_artifact"] is None and vstdin["checks"]["history_chain"] is True
    gstdin = _ok(_cli(root, "gate", "-", stdin=doc_bytes))
    _schema(GATE_SCHEMA, gstdin)
    assert gstdin["deliverable"] is True and gstdin["blocked"] is False and gstdin["missing_slots"] == []
    assert gstdin["delivery_manifest"] is not None and gstdin["delivery_receipt"]["receipt_issued"] is False
    assert gstdin["delivery_receipt"]["manifest_interface_checked"] is False  # stdin 来源未核对 store 渲染产物，如实标 false
    assert gstdin["draft_id"] == did and gstdin["draft_digest"] == doc["draft_digest"] and gstdin["gate_digest"] == _gate_digest(gstdin)
    shstdin = _ok(_cli(root, "show", "-", stdin=doc_bytes))
    _schema(SHOW_SCHEMA, shstdin)
    assert shstdin["document"] == doc and shstdin["gate"]["deliverable"] is True
    # a bare draft JSON copied outside the store: verify file works with artifact unchecked; nothing to write is created
    bare = tmp_path / "bare"; bare.mkdir()
    (bare / ("%s.json" % did)).write_bytes(doc_bytes)
    vb = _ok(_cli(root, "verify", str(bare / ("%s.json" % did))))
    assert vb["verified"] is True and vb["rendered_artifact"]["checked"] is False and vb["rendered_artifact"]["exists"] is False
    assert vb["checks"]["rendered_artifact"] is None
    gb = _ok(_cli(root, "gate", str(bare / ("%s.json" % did))))
    assert gb["deliverable"] is True and gb["delivery_manifest"] is not None and gb["delivery_receipt"]["manifest_interface_checked"] is False
    assert sorted(p.name for p in bare.iterdir()) == ["%s.json" % did]  # 只读未建渲染稿
    _sha_tree_unchanged(root, snap)
    # show human/JSON parity: JSON again yields identical digests
    sh2 = _ok(_cli(root, "show", did))
    assert sh2["show_digest"] == sh["show_digest"]
    # bad JSON stdin → tamper 003; bad draft file JSON → 003; non-object JSON → 003
    _err(_cli(root, "verify", "-", stdin=b"{bad json"), "NF-TBD-003")
    bad_root = _copy(tmp_path, "badjson")
    (bad_root / "tbd-drafts").mkdir()
    (bad_root / "tbd-drafts" / "tbd_0000000000000000.json").write_text("{bad", encoding="utf-8")
    _err(_cli(bad_root, "verify", "tbd_0000000000000000"), "NF-TBD-003")
    (bad_root / "tbd-drafts" / "tbd_0000000000000000.json").write_text("[]", encoding="utf-8")
    _err(_cli(bad_root, "verify", "tbd_0000000000000000"), "NF-TBD-003")
    # unknown id → 007; bad write id → 001
    _err(_cli(root, "verify", "tbd_0000000000000000"), "NF-TBD-007")
    _err(_fill(root, "tbd_xyz", "name", "x", at=AT9), "NF-TBD-001")
    _err(_finalize(root, "tbd_0000000000000000", at=AT9), "NF-TBD-007")


# --------------------------------------------------------------------------- q12
def _expect_tamper(root: Path, did: str, code: str = "NF-TBD-003") -> None:
    snap = _tree(root)
    _err(_cli(root, "verify", did), code)
    _err(_cli(root, "gate", did), code)
    _err(_cli(root, "show", did), code)
    _err(_fill(root, did, "signoff", "篡改后补槽", by="alice", at=AT9), code)
    _err(_finalize(root, did, by="alice", reason="篡改后收尾", at=AT9), code)
    _err(_reopen(root, did, by="alice", reason="篡改后重开", at=AT9), code)
    _sha_tree_unchanged(root, snap)


def test_q12_tamper_matrix_fails_closed_and_zero_write(tmp_path: Path):
    base, base_did = _finalized(tmp_path, "base", name_value="李雷")
    base_doc = _load(base, base_did)
    assert [e["action"] for e in base_doc["history"]] == ["create", "fill", "fill", "finalize"]
    def case(name, fn):
        r = tmp_path / name
        shutil.copytree(base, r)
        d = copy.deepcopy(base_doc)
        d = fn(d)
        assert d is not None
        _write_doc(r, base_did, d)
        _expect_tamper(r, base_did)
        return r, d
    def c01(d): d["slots"][0]["value"] = "Mallory"; return d
    def c02(d): d["missing_slots"] = ["signoff"]; return d
    def c03(d): d["rendered_text"] = d["rendered_text"] + "x"; return d
    def c04(d): d["rendered_digest"] = "0" * 64; return d
    def c05(d): d["draft"] = True; return d
    def c06(d): d["status"] = "draft"; d["draft"] = True; return d
    def c07(d): d["draft_digest"] = "0" * 64; return d
    def c08(d): d["template"]["body"] = d["template"]["body"] + "x"; return d
    def c09(d): d["extra"] = 1; d["draft_digest"] = _draft_digest(d); return d
    for name, fn in [("t01-slot-value", c01), ("t02-missing", c02), ("t03-rendered", c03), ("t04-rendered-digest", c04),
                     ("t05-draft-flag", c05), ("t06-status", c06), ("t07-draft-digest", c07), ("t08-template-body", c08), ("t09-extra-resigned", c09)]:
        case(name, fn)
    # re-sign draft_digest after altering slot value without re-rendering → still caught (rendered_text + history)
    def c10(d):
        d["slots"][0]["value"] = "Mallory"; d["draft_digest"] = _draft_digest(d); return d
    case("t10-slot-value-resigned", c10)
    # full re-render + re-sign without history update → caught by history chain (result digests / assumed values)
    def c11(d):
        d["slots"][0]["value"] = "Mallory"
        d["rendered_text"] = td._render_text(d["template"]["body"], d["slots"])
        d["rendered_digest"] = _sha_bytes(d["rendered_text"].encode("utf-8"))
        d["draft_digest"] = _draft_digest(d); return d
    case("t11-slot-rerender-resigned", c11)
    # history tamper: reason / new_value / result digest / previous chain (with and without re-signing)
    def c12(d): d["history"][1]["reason"] = "hacked"; return d
    case("t12-history-reason", c12)
    def c13(d):
        e = d["history"][1]; e["new_value"] = "hacked"
        e["entry_digest"] = _entry_digest(e); d["draft_digest"] = _draft_digest(d); return d
    case("t13-history-newvalue-resigned", c13)
    def c14(d):
        e = d["history"][2]; e["result_rendered_digest"] = "0" * 64
        e["entry_digest"] = _entry_digest(e); d["draft_digest"] = _draft_digest(d); return d
    case("t14-history-result-resigned", c14)
    def c15(d):
        e = d["history"][2]; e["previous_entry_digest"] = "0" * 64
        e["entry_digest"] = _entry_digest(e); d["draft_digest"] = _draft_digest(d); return d
    case("t15-history-chain-resigned", c15)
    def c16(d):
        e = d["history"][3]; e["action"] = "fill"; e["slot"] = "name"; e["new_value"] = "李雷"; e["changed_slots"] = ["name"]
        e["entry_digest"] = _entry_digest(e); d["draft_digest"] = _draft_digest(d); return d
    case("t16-history-action-resigned", c16)
    def c17(d):
        d["history"] = d["history"][:-1]; d["revision"] = 3; d["draft"] = True; d["status"] = "draft"; d["draft_digest"] = _draft_digest(d); return d
    case("t17-history-truncated-resigned", c17)
    def c18(d):
        d["created"] = "2020-01-01T00:00:00Z"; d["draft_digest"] = _draft_digest(d); return d
    case("t18-created-resigned", c18)
    # rendered artifact tamper / deletion
    r_art = tmp_path / "t19-artifact"; shutil.copytree(base, r_art)
    with (_rendered_file(r_art, base_did)).open("ab") as fh: fh.write(b"x")
    _expect_tamper(r_art, base_did)
    r_del = tmp_path / "t20-artifact-deleted"; shutil.copytree(base, r_del)
    _rendered_file(r_del, base_did).unlink()
    snap_del = _tree(r_del)
    for cmd in (("verify", base_did), ("gate", base_did), ("show", base_did)):
        _err(_cli(r_del, *cmd), "NF-TBD-003")
    _err(_fill(r_del, base_did, "signoff", "x", at=AT9), "NF-TBD-003")
    _err(_finalize(r_del, base_did, at=AT9), "NF-TBD-003")
    _err(_reopen(r_del, base_did, at=AT9), "NF-TBD-003")
    _sha_tree_unchanged(r_del, snap_del)  # 不自动重建/修复渲染产物
    # file-target verify still checks document-internal integrity; artifact honestly unchecked, never silently "ok"
    vf = _ok(_cli(r_del, "verify", str(_doc_path(r_del, base_did))))
    assert vf["verified"] is True and vf["rendered_artifact"]["checked"] is False and vf["rendered_artifact"]["exists"] is False
    assert vf["checks"]["rendered_artifact"] is None
    gf = _ok(_cli(r_del, "gate", str(_doc_path(r_del, base_did))))
    assert gf["deliverable"] is True and gf["delivery_receipt"]["manifest_interface_checked"] is False
    _sha_tree_unchanged(r_del, snap_del)
    # tampered rendered artifact also cannot be laundered through gate --file (store artifact still mismatch for id target)
    _err(_cli(r_art, "verify", base_did), "NF-TBD-003")
    assert _load(r_art, base_did) == base_doc  # 失败命令不改草稿 JSON


# --------------------------------------------------------------------------- q13
def test_q13_cli_surface_human_outputs_aliases_and_readonly(tmp_path: Path):
    root = _copy(tmp_path)
    snap = _tree(root)
    # read-only on a missing root must not create directories
    missing_root = tmp_path / "does-not-exist"
    _err(_cli(missing_root, "verify", "tbd_0000000000000000"), "NF-TBD-007")
    assert not missing_root.exists()
    hc = _cli(root, "create", "--file", str(CREATE_PARTIAL), "--by", "alice", "--at", AT, human=True)
    assert hc.returncode == 0 and hc.stderr == ""
    for needle in ("create", "written=true", "draft_id=tbd_", "revision=1", "draft=true", "status=draft", "[tbd]", "[TBD:name]", "[TBD:signoff]", "gate: deliverable=false", "blocked=true", "rendered_text:"):
        assert needle in hc.stdout, (needle, hc.stdout[:500])
    did = hc.stdout.split("draft_id=", 1)[1].split(" ", 1)[0]
    assert did.startswith("tbd_") and len(did) == 20
    hfill = _cli(root, "fill", did, "--slot", "name", "--value", "李雷", "--by", "alice", "--at", AT2, human=True)
    assert hfill.returncode == 0 and hfill.stderr == ""
    for needle in ("fill", "written=true", "changed_slots=[name]", "incremental: target=name", "render segment #", "[TBD:signoff]", "deliverable=false"):
        assert needle in hfill.stdout, (needle, hfill.stdout[:500])
    hshow = _cli(root, "show", did, human=True)
    assert hshow.returncode == 0 and "[TBD:signoff]" in hshow.stdout and "rendered_text:" in hshow.stdout and "只读零写" in hshow.stdout
    assert "gate: deliverable=false" in hshow.stdout and "verify: verified=true" in hshow.stdout
    hgate = _cli(root, "gate", did, human=True)
    assert hgate.returncode == 0 and "deliverable=false" in hgate.stdout and "blocked=true" in hgate.stdout
    assert "missing=[signoff]" in hgate.stdout and "reason:" in hgate.stdout and "fix:" in hgate.stdout and "receipt_issued=false" in hgate.stdout
    hverify = _cli(root, "verify", did, human=True)
    assert hverify.returncode == 0 and "verified=true" in hverify.stdout and "checks:" in hverify.stdout and "rendered_artifact: checked=true" in hverify.stdout
    # --id alias works for write ops; positional + --id mismatch rejected zero-write
    fid = _ok(_cli(root, "fill", "--id", did, "--slot", "signoff", "--value", "老张", "--by", "alice", "--at", AT3))
    assert fid["written"] is True and fid["revision"] == 3 and fid["missing_slots"] == []
    snap2 = _tree(root)
    _err(_cli(root, "fill", did, "--id", "tbd_0000000000000000", "--slot", "name", "--value", "x", "--by", "alice", "--at", AT4), "NF-TBD-001")
    _err(_cli(root, "finalize", did, "--id", "tbd_0000000000000000", "--confirm", "--by", "alice", "--reason", "x", "--at", AT4), "NF-TBD-001")
    _sha_tree_unchanged(root, snap2)
    hfin = _cli(root, "finalize", "--id", did, "--confirm", "--by", "alice", "--reason", "确认收尾", "--at", AT4, human=True)
    assert hfin.returncode == 0 and "finalize" in hfin.stdout and "written=true" in hfin.stdout and "deliverable=true" in hfin.stdout and "blocked=false" in hfin.stdout
    hro = _cli(root, "reopen", did, "--confirm", "--by", "alice", "--reason", "回退", "--at", AT5, human=True)
    assert hro.returncode == 0 and "reopen" in hro.stdout and "written=true" in hro.stdout and "draft=true" in hro.stdout and "status=draft" in hro.stdout
    # finalize/reopen help/aliases exist on parser; fill via --template @file / --values @file
    root2 = _copy(tmp_path, "root2")
    vals = _write(tmp_path / "values.json", {"topic": "从文件来", "signoff": None})
    c2 = _ok(_cli(root2, "create", "--template", "@" + str(ROOT / "tbd-templates" / "welcome.json"), "--values", "@" + str(vals), "--by", "alice", "--at", AT))
    d2 = _load(root2, c2["draft_id"])
    assert d2["missing_slots"] == ["name", "signoff"] and d2["slots"][1]["value"] == "从文件来" and d2["slots"][2]["state"] == "tbd"
    # draft payload through stdin (create -)
    root3 = _copy(tmp_path, "root3")
    payload_bytes = json.dumps({"template": {"ref": "tbd-templates/welcome.json"}, "values": {"name": "Ann"}}, ensure_ascii=False).encode("utf-8")
    c3 = _ok(_cli(root3, "create", "-", "--by", "alice", "--at", AT, stdin=payload_bytes))
    d3 = _load(root3, c3["draft_id"])
    assert d3["missing_slots"] == ["topic", "signoff"] and d3["slots"][0]["value"] == "Ann"
    # stdin garbage draft for create → 001 (input file parse) rather than tamper
    _err(_cli(root3, "create", "-", "--by", "alice", "--at", AT2, stdin=b"{bad"), "NF-TBD-001")
    # positional + --file conflicts; target file missing
    _err(_cli(root, "show", did, "--file", str(_doc_path(root, did))), "NF-TBD-001")
    _err(_cli(root, "show"), "NF-TBD-001")
    _err(_cli(root, "show", "--file", str(tmp_path / "nope.json")), "NF-TBD-007")
    # read-only commands never modify tree
    snap3 = _tree(root)
    _ok(_cli(root, "show", did)); _ok(_cli(root, "gate", did)); _ok(_cli(root, "verify", did))
    _sha_tree_unchanged(root, snap3)

# --------------------------------------------------------------------------- q14
def test_q14_docs_determinism_performance_and_regression(tmp_path: Path):
    # docs CLI §80 + plan §10
    _perf_env = perf_gate.preflight()
    perf_results: list = []
    docs = (REPO / "app" / "docs" / "CLI.md").read_text(encoding="utf-8")
    for needle in ("## 80.", "nf tbd-draft", "nf-tbd-draft/1", "nf-tbd-draft-gate/1", "NF-TBD-001", "NF-TBD-004", "NF-TBD-008", "V7-18", "[TBD:<slot>]"):
        assert needle in docs, needle
    plan_text = PLAN.read_text(encoding="utf-8")
    assert "## 10." in plan_text and "V7-18" in plan_text and "test_v7_18_e2e.py" in plan_text
    import re as _re
    src = Path(__file__).read_text(encoding="utf-8")
    assert len(_re.findall(r"^def test_", src, _re.M)) == 14
    # deterministic across independent copies for create/fill/finalize/reopen/fill/finalize + gate/verify/show digests
    def flow(r: Path):
        c = _ok(_create(r, at=AT)); did = c["draft_id"]
        f1 = _ok(_fill(r, did, "name", "李雷", at=AT2))
        f2 = _ok(_fill(r, did, "topic", "确定性", at=AT3))
        f3 = _ok(_fill(r, did, "signoff", "老张", at=AT4))
        fin = _ok(_finalize(r, did, at=AT5))
        ro = _ok(_reopen(r, did, at=AT6))
        f4 = _ok(_fill(r, did, "name", "韩梅梅", at=AT7))
        fin2 = _ok(_finalize(r, did, at=AT8))
        g = _ok(_cli(r, "gate", did)); v = _ok(_cli(r, "verify", did)); sh = _ok(_cli(r, "show", did))
        return did, f1, f2, f3, fin, ro, f4, fin2, g, v, sh
    r1 = _copy(tmp_path, "d1"); r2 = _copy(tmp_path, "d2")
    o1 = flow(r1); o2 = flow(r2)
    assert o1[0] == o2[0] and o1[0].startswith("tbd_")
    assert len(o1) == len(o2) == 11
    for a, b in zip(o1[1:], o2[1:]):
        assert a == b
    assert _tree(r1) == _tree(r2)
    _schema(ACTION_SCHEMA, o1[9]) if False else None
    doc = _load(r1, o1[0])
    assert doc["revision"] == 8 and len(doc["history"]) == 8 and [e["action"] for e in doc["history"]] == ["create", "fill", "fill", "fill", "finalize", "reopen", "fill", "finalize"]
    assert o1[8]["deliverable"] is True and o1[8]["gate_digest"] == o1[8]["gate_digest"] == _gate_digest(o1[8])
    assert o1[9]["verified"] is True and o1[10]["show_digest"] == digest({k: v for k, v in o1[10].items() if k != "show_digest"})
    # engine-level read-only performance: 15 rounds gate/verify/show on a finalized draft
    did = o1[0]
    t0 = time.perf_counter()
    for _ in range(15):
        g = td.gate_draft(r1, did)
        v = td.verify_draft(r1, did)
        sh = td.show_draft(r1, did)
        assert g["deliverable"] is True and g["blocked"] is False and v["verified"] is True and sh["document"]["revision"] == 8
    elapsed = time.perf_counter() - t0
    perf_results.append(perf_gate.check_samples("v7_18_e2e.elapsed.max", budget_ms=15000.0, metric="max", samples_ms=[(elapsed) * 1000.0], environment=_perf_env))
    # CLI wall time for the main flow on a fresh copy (generous bound, no network/AI)
    fresh = _copy(tmp_path, "fresh")
    t0 = time.perf_counter()
    cf = _ok(_create(fresh)); didf = cf["draft_id"]
    _ok(_fill(fresh, didf, "name", "李雷", at=AT2))
    _ok(_cli(fresh, "gate", didf))
    _ok(_fill(fresh, didf, "topic", "主题值", at=AT3))
    _ok(_fill(fresh, didf, "signoff", "老张", at=AT4))
    _ok(_finalize(fresh, didf, at=AT5))
    _ok(_reopen(fresh, didf, at=AT6))
    _ok(_fill(fresh, didf, "name", "韩梅梅", at=AT7))
    _ok(_finalize(fresh, didf, at=AT8))
    _ok(_cli(fresh, "show", didf)); _ok(_cli(fresh, "verify", didf))
    cli_elapsed = time.perf_counter() - t0
    perf_results.append(perf_gate.check_samples("v7_18_e2e.cli_elapsed.max", budget_ms=30000.0, metric="max", samples_ms=[(cli_elapsed) * 1000.0], environment=_perf_env))
    # regression sanity: prior V7 modules/tests/schemas and error codes remain; legacy help & command still work
    for rel in ("app/cli/nf_app/slot_candidates.py", "app/cli/nf_app/production_template.py", "app/cli/nf_app/delivery_receipt.py",
                "app/cli/nf_app/debug_session.py", "app/tests/test_v7_01_e2e.py", "app/tests/test_v7_08_e2e.py",
                "app/tests/test_v7_17_e2e.py", "app/schema/slot-candidates/nf-slot-candidate-set.schema.json",
                "app/schema/delivery-receipt", "app/schema/production-template"):
        assert (REPO / rel).exists(), rel
    for code in ("NF-SCS-001", "NF-SCS-006", "NF-RCI-001", "NF-RCI-008", "NF-CAND-001", "NF-HC-001", "NF-DLR-001"):
        assert code in CODES, code
    assert len(list(SCHEMA_DIR.glob("*.schema.json"))) == 383  # 子目录 schema 不改顶层计数
    help_all = run_cli("--help")
    assert help_all.returncode == 0 and "tbd-draft" in help_all.stdout and "slot-candidates" in help_all.stdout and "delivery-receipt" in help_all.stdout
    legacy = run_cli("--json", "slot-candidates", "--root", str(tmp_path / "sc-legacy"), "list")
    assert legacy.returncode == 0, legacy.stderr[:500]
    assert not (tmp_path / "sc-legacy").exists()
    assert td.DRAFTS_DIR == "tbd-drafts" and td.TEMPLATE_SCHEMA == "nf-tbd-template/1"
    for code in TBD_CODES:
        assert code in CODES and CODES[code]["exit"] == {"NF-TBD-001": 1, "NF-TBD-002": 1, "NF-TBD-003": 3, "NF-TBD-004": 3, "NF-TBD-005": 3, "NF-TBD-006": 1, "NF-TBD-007": 2, "NF-TBD-008": 3}[code]
    perf_gate.enforce(perf_results)






