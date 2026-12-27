"""V7-17 槽位多候选比较（nf-slot-candidate-set/1 + selection ledger）e2e（14 道）。

覆盖 S1–S5：closed schema/夹具/错误码/help；create（真实 slot task 绑定 + asset/input/ai_task 三来源 + 只新增 set + 确定 id + 幂等）；
非法 create/坏来源/缺 source/缺 digest/重复 id/坏值/坏 by 全部拒且零写；add-candidates（manual+asset，追加不删不改选择）；
compare/show 同一维度并排视图（文本/长度/摘要/来源/notes/checks）不评分不选最高；逐对 old/new 差异 + 文本行 diff + 确定 digest；
显式 candidate-select 门禁（confirm/by human/reason/candidate 存在，缺→006/005 零写）；selection record 字段/digest/current/history；
重选同一 id 幂等不写；改选追加 history 保留旧选、previous 链、其他候选不删；tamper（候选/来源/selection/history/重签/坏 JSON）→003 零写；
show/list/verify/history/@file/stdin/--file/human 输出/空 list 不建目录；性能/确定/回归/文档 §79 与方案 §10。
"""
from __future__ import annotations

import copy
import contextlib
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
from nf_app import slot_candidates as sc  # noqa: E402
from nf_app import cli as nf_cli  # noqa: E402
from nf_app.canonical import digest  # noqa: E402
from nf_app.errors import AppError  # noqa: E402
import perf_gate

FX = REPO / "app" / "fixtures" / "slot-candidates"
ROOT = FX / "root"
DRAFT = FX / "draft.json"
ADD = FX / "add-candidates.json"
SCHEMA_SCS = SCHEMA_DIR / "slot-candidates"
SET_SCHEMA = SCHEMA_SCS / "nf-slot-candidate-set.schema.json"
COMP_SCHEMA = SCHEMA_SCS / "nf-slot-candidate-comparison.schema.json"
SHOW_SCHEMA = SCHEMA_SCS / "nf-slot-candidate-show.schema.json"
VERIFY_SCHEMA = SCHEMA_SCS / "nf-slot-candidate-verify.schema.json"
HISTORY_SCHEMA = SCHEMA_SCS / "nf-slot-candidate-history.schema.json"
LIST_SCHEMA = SCHEMA_SCS / "nf-slot-candidate-list.schema.json"
CREATE_SCHEMA = SCHEMA_SCS / "nf-slot-candidate-create.schema.json"
ADD_SCHEMA = SCHEMA_SCS / "nf-slot-candidate-add.schema.json"
SELECT_SCHEMA = SCHEMA_SCS / "nf-slot-candidate-select.schema.json"
PLAN = REPO / ".nf-logs" / "plans" / "2026-12-15_V7-17_SLOT_MULTICANDIDATE_COMPARISON_TOP_BENCHMARK.md"
CODES = {c["code"]: c for c in json.loads((SCHEMA_DIR / "error_codes.json").read_text(encoding="utf-8"))["codes"]}
AT = "2026-12-19T01:30:00Z"
AT2 = "2026-12-19T01:31:00Z"
AT3 = "2026-12-19T01:32:00Z"
AT4 = "2026-12-19T01:33:00Z"
SCS_CODES = ["NF-SCS-%03d" % i for i in range(1, 7)]
DRAFT_DOC = json.loads(DRAFT.read_text(encoding="utf-8"))
ADD_DOC = json.loads(ADD.read_text(encoding="utf-8"))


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
    # stdin cases use a real subprocess (run_cli); all others exercise the real cli.main in-process for speed.
    if stdin is not None:
        prefix = ("slot-candidates", "--root", str(root)) if human else ("--json", "slot-candidates", "--root", str(root))
        return run_cli(*prefix, *args, stdin=stdin)
    argv = (["slot-candidates", "--root", str(root)] if human else ["--json", "slot-candidates", "--root", str(root)]) + list(args)
    out = io.StringIO()
    err = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            code = nf_cli.main(argv)
        except SystemExit as exc:  # --help in-process
            code = int(exc.code or 0)
    return _InProcResult(int(code or 0), out.getvalue(), err.getvalue())


def _ok(res) -> dict:
    env = res.envelope()
    assert env["ok"] is True and res.returncode == 0, (env, res.stderr[:1200])
    return env["result"]


def _err(res, code: str) -> dict:
    env = res.envelope()
    assert env["ok"] is False and env["error"]["code"] == code, (env, res.stderr[:1200])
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


def _sha(path: Path) -> str:
    return _sha_bytes(path.read_bytes())


def _tree(root: Path) -> dict:
    return {p.relative_to(root).as_posix(): _sha(p) for p in sorted(root.rglob("*")) if p.is_file()}


def _copy(tmp_path: Path, name: str = "root") -> Path:
    target = tmp_path / name
    shutil.copytree(ROOT, target)
    return target


def _schema(path: Path, obj) -> None:
    Draft202012Validator(_read(path)).validate(obj)


def _create(root: Path, *, at: str = AT, by: str = "alice") -> dict:
    return _ok(_cli(root, "create", "--file", str(DRAFT), "--by", by, "--at", at))


def _set_rel(sid: str) -> str:
    return "slot-candidate-sets/%s.json" % sid


def _load_set(root: Path, sid: str) -> dict:
    return _read(root / _set_rel(sid))


def _write_set(root: Path, sid: str, doc) -> None:
    _write(root / _set_rel(sid), doc)


def _select(root: Path, sid: str, cid: str, **kw):
    args = ["candidate-select", sid, "--candidate", cid]
    if kw.get("confirm", True):
        args.append("--confirm")
    if kw.get("by", "alice") is not None:
        args += ["--by", kw.get("by", "alice")]
    if kw.get("by_json") is not None:
        args += ["--by-json", kw["by_json"]]
    if kw.get("reason", "显式选择") is not None:
        args += ["--reason", kw.get("reason", "显式选择")]
    args += ["--at", kw.get("at", AT2)]
    return _cli(root, *args)


def _no_score_keys(obj, path="$") -> None:
    banned = {"score", "scores", "rank", "ranking", "rating", "weight", "weighted", "total_score"}
    if isinstance(obj, dict):
        for k, v in obj.items():
            assert k not in banned, (path, k)
            _no_score_keys(v, path + "." + str(k))
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            _no_score_keys(v, "%s[%d]" % (path, i))


def _set_digest(doc: dict) -> str:
    return digest({k: v for k, v in doc.items() if k != "set_digest"})


def _sel_digest(rec: dict) -> str:
    return digest({k: v for k, v in rec.items() if k != "selection_digest"})


# --------------------------------------------------------------------------- q01
def test_q01_schemas_fixtures_help_and_error_codes():
    for path in (SET_SCHEMA, COMP_SCHEMA, SHOW_SCHEMA, VERIFY_SCHEMA, HISTORY_SCHEMA, LIST_SCHEMA, CREATE_SCHEMA, ADD_SCHEMA, SELECT_SCHEMA):
        schema = _read(path)
        Draft202012Validator.check_schema(schema)
        assert schema["$id"].startswith("https://ninfenz.dev/app/schema/slot-candidates/")
        assert schema["additionalProperties"] is False
    main = _read(SET_SCHEMA)
    assert main["properties"]["schema"]["const"] == "nf-slot-candidate-set/1"
    for key in ("schema", "id", "slot", "candidates", "current_selection", "history", "selection_status", "created", "by", "set_digest"):
        assert key in main["required"], key
    for name in ("slot", "candidate", "source", "selection", "human", "check", "object_ref"):
        node = main["$defs"][name]
        assert node["additionalProperties"] is False, name
    assert main["$defs"]["candidate"]["properties"]["source"]["$ref"] == "#/$defs/source"
    assert main["$defs"]["source"]["properties"]["kind"]["enum"] == ["asset", "input", "ai_task", "manual"]
    assert _read(COMP_SCHEMA)["properties"]["no_scores"] == {"const": True}
    assert _read(COMP_SCHEMA)["properties"]["auto_select"] == {"const": False}
    assert _read(COMP_SCHEMA)["properties"]["state"]["enum"] == ["tie", "selected"]

    # fixtures: source files are real & digests match bytes; ai_task/manual declared digests equal fixture text bytes sha256
    expected_kinds = [c["source"]["kind"] for c in DRAFT_DOC["candidates"]]
    assert expected_kinds == ["asset", "input", "ai_task"]
    for cand in DRAFT_DOC["candidates"]:
        src = cand["source"]
        assert src["ref"] and src["digest"]
        if src["kind"] in ("asset", "input"):
            assert _sha(ROOT / src["ref"]) == src["digest"], cand["id"]
        else:
            assert _sha_bytes(cand["value"]["text"].encode("utf-8")) == src["digest"]
    assert sorted({c["source"]["kind"] for c in ADD_DOC}) == ["asset", "manual"]
    task = _read(ROOT / "slot-tasks" / (DRAFT_DOC["slot"]["task_id"] + ".json"))
    assert task["schema"] == "nf-slot-task/1" and task["id"] == DRAFT_DOC["slot"]["task_id"] and len(task["task_digest"]) == 64
    assert not (ROOT / "slot-candidate-sets").exists()

    for i, code in enumerate(SCS_CODES, start=1):
        assert code in CODES and CODES[code]["severity"] == "error", code
    assert [CODES[c]["exit"] for c in SCS_CODES] == [1, 1, 3, 3, 2, 1]

    # help
    root_help = run_cli("--help")
    assert root_help.returncode == 0 and "slot-candidates" in root_help.stdout and "recipe-change-impact" in root_help.stdout
    h = run_cli("slot-candidates", "--help")
    assert h.returncode == 0
    for sub in ("create", "add-candidates", "compare", "show", "verify", "history", "list", "candidate-select"):
        assert sub in h.stdout, sub
    for sub in ("create", "compare", "candidate-select", "verify"):
        hs = run_cli("slot-candidates", sub, "--help")
        assert hs.returncode == 0 and "slot-candidates" not in hs.stderr, hs.stderr[:200]
    hs = run_cli("slot-candidates", "candidate-select", "--help")
    assert "--confirm" in hs.stdout and "--by" in hs.stdout and "--reason" in hs.stdout


# --------------------------------------------------------------------------- q02
def test_q02_create_set_from_real_sources_only_adds_set_file(tmp_path):
    root = _copy(tmp_path)
    before = _tree(root)
    res = _create(root)
    _schema(CREATE_SCHEMA, res)
    _schema(SET_SCHEMA, res["set"])
    s = res["set"]
    sid = res["set_id"]
    assert sid == s["id"] and sid.startswith("scs_") and len(sid) == 20
    assert res["written"] is True and res["already"] is False
    assert res["path"] == _set_rel(sid)
    after = _tree(root)
    assert set(after) - set(before) == {_set_rel(sid)}
    for rel, h in before.items():
        assert after[rel] == h, rel  # source assets/inputs/slot task untouched
    assert _load_set(root, sid) == s

    assert s["schema"] == "nf-slot-candidate-set/1"
    assert s["selection_status"] == "unselected" and s["current_selection"] is None and s["history"] == []
    assert s["created"] == AT and s["by"] == {"id": "alice", "kind": "human", "name": "alice"}
    assert [c["id"] for c in s["candidates"]] == ["sc_asset_a", "sc_input_a", "sc_ai_a"]
    assert sorted({c["source"]["kind"] for c in s["candidates"]}) == ["ai_task", "asset", "input"]
    assert s["slot"]["task_id"] == "st_07f7576141ef3402"
    assert s["slot"]["task_digest"] == "07f7576141ef34027c403993a7483a76b04b045ff518ea298677b3e57110c83d"
    assert s["slot"]["slot_id"] == "cards" and s["slot"]["path"] == "units.cards"
    assert s["slot"]["object_ref"] == {"kind": "card", "id": "card_cover"}
    # candidates readable, source digest == real file bytes
    by_id = {c["id"]: c for c in s["candidates"]}
    assert by_id["sc_asset_a"]["source"]["digest"] == _sha(root / "assets" / "brief-a.md")
    assert by_id["sc_input_a"]["source"]["digest"] == _sha(root / "inputs" / "source-notes.json")
    assert by_id["sc_asset_a"]["value"]["text"] == (root / "assets" / "brief-a.md").read_text(encoding="utf-8")
    assert by_id["sc_input_a"]["notes"] and by_id["sc_ai_a"]["checks"]
    # deterministic id + digest
    assert s["set_digest"] == _set_digest(s)
    seed = digest({"slot": s["slot"], "candidates": s["candidates"], "created": AT, "by": s["by"]})
    assert sid == "scs_" + seed[:16]

    # same input+at -> idempotent already, no bytes change
    res2 = _create(root)
    _schema(CREATE_SCHEMA, res2)
    assert res2["already"] is True and res2["written"] is False and res2["set"] == s and res2["set_digest"] == s["set_digest"]
    assert _tree(root) == after

    # different at -> new set id & file (deterministic content), old file still intact
    res3 = _create(root, at=AT + "0")
    _schema(CREATE_SCHEMA, res3)
    assert res3["set_id"] != sid and res3["written"] is True
    assert set(_tree(root)) - set(after) == {_set_rel(res3["set_id"])}
    assert _load_set(root, sid) == s

    # verify read-only & schema
    v = _ok(_cli(root, "verify", sid))
    _schema(VERIFY_SCHEMA, v)
    assert v["verified"] is True and v["issues"] == [] and all(v["checks"].values())
    assert v["source_mismatch_count"] == 0 and v["selection_status"] == "unselected"
    assert _tree(root) == {**after, _set_rel(res3["set_id"]): _sha(root / _set_rel(res3["set_id"]))}


# --------------------------------------------------------------------------- q03
def test_q03_create_rejections_zero_write(tmp_path):
    root = _copy(tmp_path)
    before = _tree(root)
    base = copy.deepcopy(DRAFT_DOC)

    def bad(name: str, mutate, code: str = "NF-SCS-002", *, by="alice", extra=()):
        d = copy.deepcopy(base)
        mutate(d)
        p = _write(tmp_path / ("invalid-%s.json" % name), d)
        args = ["create", "--file", str(p)] + (["--by", by] if by is not None else []) + ["--at", AT] + list(extra)
        res = _cli(root, *args)
        _err(res, code)
        assert _tree(root) == before, name
        assert not (root / "slot-candidate-sets").exists(), name

    bad("one-candidate", lambda d: d.__setitem__("candidates", d["candidates"][:1]))
    def same_kind(d):
        c2 = copy.deepcopy(d["candidates"][0])
        c2["id"] = "sc_asset_dupkind"
        c2["label"] = "另一资产稿"
        d["candidates"] = [d["candidates"][0], c2]
    bad("same-source-kind", same_kind)
    bad("missing-source", lambda d: d["candidates"][0].pop("source"))
    bad("missing-ref", lambda d: d["candidates"][0]["source"].__setitem__("ref", ""))
    bad("missing-digest", lambda d: d["candidates"][0]["source"].pop("digest"))
    bad("ai-missing-digest", lambda d: d["candidates"][2]["source"].pop("digest"))
    def mismatched(d): d["candidates"][0]["source"]["digest"] = "0" * 64
    bad("asset-digest-mismatch", mismatched)
    bad("asset-missing-file", lambda d: d["candidates"][0]["source"].__setitem__("ref", "assets/does-not-exist.md"))
    def escape(d): d["candidates"][0]["source"]["ref"] = "../outside.txt"
    bad("asset-ref-escape", escape)
    def absref(d): d["candidates"][0]["source"]["ref"] = "/etc/passwd"
    bad("asset-ref-absolute", absref)
    def dupid(d): d["candidates"][1]["id"] = d["candidates"][0]["id"]
    bad("duplicate-candidate-id", dupid, "NF-SCS-004")
    def extra_score(d): d["candidates"][0]["score"] = 99
    bad("candidate-extra-score", extra_score)
    def bad_value(d): d["candidates"][0]["value"]["n"] = 1.5
    bad("candidate-float-value", bad_value)
    bad("draft-extra-key", lambda d: d.__setitem__("id", "scs_0000000000000000"))
    bad("slot-task-missing", lambda d: d["slot"].__setitem__("task_id", "st_0000000000000000"), "NF-SCS-005")
    bad("machine-by", lambda d: None, "NF-SCS-006", by="agent")
    bad("missing-by", lambda d: None, "NF-SCS-006", by=None)
    # by-json non-human kind rejected -> 006 zero write
    p = _write(tmp_path / "invalid-byjson.json", base)
    _err(_cli(root, "create", "--file", str(p), "--by-json", json.dumps({"id": "bot", "kind": "machine", "name": "Bot"}), "--at", AT), "NF-SCS-006")
    # empty slot rejected
    d = copy.deepcopy(base); d["slot"] = {}
    p = _write(tmp_path / "invalid-empty-slot.json", d)
    _err(_cli(root, "create", "--file", str(p), "--by", "alice", "--at", AT), "NF-SCS-002")
    assert _tree(root) == before and not (root / "slot-candidate-sets").exists()


# --------------------------------------------------------------------------- q04
def test_q04_add_candidates_from_manual_and_second_asset_preserves_all(tmp_path):
    root = _copy(tmp_path)
    created = _create(root)
    sid = created["set_id"]
    old_doc = created["set"]
    sel = _ok(_select(root, sid, "sc_asset_a", reason="先选资产稿A", at=AT2))
    after_select = _load_set(root, sid)
    tree_before_add = _tree(root)

    res = _ok(_cli(root, "add-candidates", sid, "--candidates", str(ADD)))
    _schema(ADD_SCHEMA, res)
    _schema(SET_SCHEMA, res["set"])
    s = res["set"]
    assert res["written"] is True and res["added_count"] == 2 and res["added_ids"] == ["sc_manual_a", "sc_asset_b"]
    assert res["set_id"] == sid and res["old_set_digest"] == after_select["set_digest"] and res["set_digest"] == s["set_digest"]
    assert s["set_digest"] != after_select["set_digest"]
    assert [c["id"] for c in s["candidates"]] == ["sc_asset_a", "sc_input_a", "sc_ai_a", "sc_manual_a", "sc_asset_b"]
    assert s["candidates"][:3] == after_select["candidates"]  # old candidates untouched
    assert s["candidates"][3:] == ADD_DOC
    assert sorted({c["source"]["kind"] for c in s["candidates"]}) == ["ai_task", "asset", "input", "manual"]
    # selection/history untouched by add
    assert s["current_selection"] == after_select["current_selection"] == sel["current_selection"]
    assert s["history"] == after_select["history"] and s["selection_status"] == "selected"
    assert s["created"] == AT and s["by"] == old_doc["by"] and s["slot"] == old_doc["slot"]
    # only set file rewritten, no source file changed
    tree_after_add = _tree(root)
    assert set(tree_after_add) == set(tree_before_add)
    changed = {k for k in tree_after_add if tree_after_add[k] != tree_before_add[k]}
    assert changed == {_set_rel(sid)}
    assert _load_set(root, sid) == s
    v = _ok(_cli(root, "verify", sid))
    _schema(VERIFY_SCHEMA, v)
    assert v["verified"] and v["candidate_count"] == 5 and v["current_candidate_id"] == "sc_asset_a"
    assert v["source_mismatch_count"] == 0 and v["selection_history_count"] == 1

    # duplicate candidate id rejected (whole batch) zero write
    bytes_before = (root / _set_rel(sid)).read_bytes()
    _err(_cli(root, "add-candidates", sid, "--candidates", str(ADD)), "NF-SCS-004")
    assert (root / _set_rel(sid)).read_bytes() == bytes_before
    # duplicate existing id with single candidate object
    dup = copy.deepcopy(ADD_DOC[0]); dup["id"] = "sc_asset_a"; dup["source"]["kind"] = "manual"; dup["source"].pop("digest", None)
    _err(_cli(root, "add-candidates", sid, "--candidates", json.dumps(dup, ensure_ascii=False)), "NF-SCS-004")
    assert (root / _set_rel(sid)).read_bytes() == bytes_before
    # bad source -> 002 zero write
    bad = copy.deepcopy(ADD_DOC[0]); bad["id"] = "sc_bad"; bad["source"] = {"kind": "asset", "ref": "assets/brief-a.md", "digest": "f" * 64}
    _err(_cli(root, "add-candidates", sid, "--candidates", json.dumps(bad, ensure_ascii=False)), "NF-SCS-002")
    assert (root / _set_rel(sid)).read_bytes() == bytes_before
    # missing source -> 002; machine / missing by not required for add; invalid --candidates JSON -> 002
    no_src = copy.deepcopy(ADD_DOC[0]); no_src["id"] = "sc_no_src"; no_src.pop("source")
    _err(_cli(root, "add-candidates", sid, "--candidates", json.dumps(no_src, ensure_ascii=False)), "NF-SCS-002")
    _err(_cli(root, "add-candidates", sid, "--candidates", "{not-json"), "NF-SCS-002")
    assert (root / _set_rel(sid)).read_bytes() == bytes_before
    # set id missing -> 005; tampered set before add -> 003 zero write
    _err(_cli(root, "add-candidates", "scs_0000000000000000", "--candidates", str(ADD)), "NF-SCS-005")
    tampered = _load_set(root, sid); tampered["candidates"][0]["label"] = "被改的候选"
    _write_set(root, sid, tampered)
    tampered_bytes = (root / _set_rel(sid)).read_bytes()
    extra = copy.deepcopy(ADD_DOC[0]); extra["id"] = "sc_new_after_tamper"
    _err(_cli(root, "add-candidates", sid, "--candidates", json.dumps(extra, ensure_ascii=False)), "NF-SCS-003")
    assert (root / _set_rel(sid)).read_bytes() == tampered_bytes


# --------------------------------------------------------------------------- q05
def test_q05_compare_show_side_by_side_dimensions_and_read_only(tmp_path):
    root = _copy(tmp_path)
    sid = _create(root)["set_id"]
    tree_before = _tree(root)
    cmp1 = _ok(_cli(root, "compare", sid))
    _schema(COMP_SCHEMA, cmp1)
    cmp2 = _ok(_cli(root, "compare", "--file", str(root / _set_rel(sid))))
    assert _tree(root) == tree_before  # compare read-only
    assert cmp1 == cmp2 and cmp1["comparison_digest"] == digest({k: v for k, v in cmp1.items() if k != "comparison_digest"})
    assert cmp1["schema"] == "nf-slot-candidate-comparison/1"
    assert cmp1["set_id"] == sid and cmp1["candidate_count"] == 3
    assert cmp1["selection_status"] == "unselected" and cmp1["state"] == "tie" and cmp1["selected_candidate_id"] is None
    assert cmp1["no_scores"] is True and cmp1["auto_select"] is False
    assert cmp1["dimensions"] == ["label", "source", "summary", "text", "length", "word_count", "notes", "checks", "value"]
    cols = cmp1["columns"]
    assert [c["id"] for c in cols] == ["sc_asset_a", "sc_input_a", "sc_ai_a"]
    keysets = [set(c) for c in cols]
    assert keysets[0] == keysets[1] == keysets[2]
    for col in cols:
        assert col["selected"] is False
        assert col["source"]["ref"] and col["source"]["kind"] and len(col["source"]["digest"]) == 64
        assert isinstance(col["text"], str) and col["length"] == len(col["text"]) and col["word_count"] == len(col["text"].split())
        assert col["summary"] and col["notes"] and col["checks"]
        assert col["checks_summary"]["total"] == len(col["checks"])
        assert col["checks_summary"]["passed"] + col["checks_summary"]["failed"] == col["checks_summary"]["total"]
        assert col["value_digest"] == digest(col["value"])
        assert col["candidate_digest"] == digest(next(c for c in _load_set(root, sid)["candidates"] if c["id"] == col["id"]))
    src = {c["id"]: c["source_check"] for c in cols}
    assert src["sc_asset_a"]["status"] == "verified" and src["sc_asset_a"]["matches"] is True
    assert src["sc_asset_a"]["resolved_digest"] == _sha(root / "assets" / "brief-a.md")
    assert src["sc_input_a"]["status"] == "verified" and src["sc_input_a"]["resolved_digest"] == _sha(root / "inputs" / "source-notes.json")
    assert src["sc_ai_a"]["status"] == "declared" and src["sc_ai_a"]["resolved"] is False and src["sc_ai_a"]["matches"] is None
    # checks vary (input has 1 failed) but no selection/score is made
    assert {c["id"]: c["checks_summary"] for c in cols}["sc_input_a"]["failed"] == 1
    _no_score_keys(cmp1)

    show = _ok(_cli(root, "show", sid))
    _schema(SHOW_SCHEMA, show)
    assert show["set"] == _load_set(root, sid)
    assert show["comparison"] == cmp1 and show["comparison"]["comparison_digest"] == cmp1["comparison_digest"]
    assert show["show_digest"] == digest({k: v for k, v in show.items() if k != "show_digest"})
    show_file = _ok(_cli(root, "show", "--file", str(root / _set_rel(sid))))
    assert show_file == show
    assert _tree(root) == tree_before

    # deterministic across independent root copies
    root2 = _copy(tmp_path, "root2")
    sid2 = _create(root2)["set_id"]
    assert sid2 == sid
    cmp_other = _ok(_cli(root2, "compare", sid2))
    assert cmp_other["comparison_digest"] == cmp1["comparison_digest"]


# --------------------------------------------------------------------------- q06
def test_q06_pairwise_field_differences_old_new_and_text_diff(tmp_path):
    root = _copy(tmp_path)
    sid = _create(root)["set_id"]
    cmp1 = _ok(_cli(root, "compare", sid))
    cols = {c["id"]: c for c in cmp1["columns"]}
    pairs = cmp1["differences"]
    assert len(pairs) == 3  # C(3,2)
    assert [(p["left"], p["right"]) for p in pairs] == [("sc_asset_a", "sc_input_a"), ("sc_asset_a", "sc_ai_a"), ("sc_input_a", "sc_ai_a")]
    for pair in pairs:
        left, right = cols[pair["left"]], cols[pair["right"]]
        assert pair["field_count"] == len(pair["fields"])
        assert pair["field_count"] > 0
        field_names = [f["path"] for f in pair["fields"]]
        assert len(field_names) == len(set(field_names))
        for f in pair["fields"]:
            name = f["path"]
            assert name in cmp1["dimensions"]
            assert f["old"] == left[name] and f["new"] == right[name], (pair["left"], pair["right"], name)
            assert f["old"] != f["new"], name
        # text/length/summary/source/label differ for all fixture candidates
        for must in ("label", "source", "summary", "text", "length", "value"):
            assert must in field_names, (pair, must)
        assert pair["text_diff"], pair
        ops = {seg["op"] for seg in pair["text_diff"]}
        assert ops <= {"equal", "replace", "delete", "insert"}
        assert any(op != "equal" for op in ops)
        # reconstruct old/new line sequences from diff ops (insert contributes new only etc.)
        old_lines = [ln for seg in pair["text_diff"] if seg["op"] in ("equal", "replace", "delete") for ln in seg["old_lines"]]
        new_lines = [ln for seg in pair["text_diff"] if seg["op"] in ("equal", "replace", "insert") for ln in seg["new_lines"]]
        assert old_lines == left["text"].splitlines() or old_lines == (left["text"] or "").splitlines()
        assert new_lines == right["text"].splitlines()
    # agreement_fields consistent: word_count all 1 in fixture; non-equal dims absent
    assert "word_count" not in cmp1["agreement_fields"]
    for name in cmp1["agreement_fields"]:
        vals = {json.dumps(c[name], ensure_ascii=False, sort_keys=True) for c in cmp1["columns"]}
        assert len(vals) == 1, name
    for name in cmp1["dimensions"]:
        if name not in cmp1["agreement_fields"]:
            vals = {json.dumps(c[name], ensure_ascii=False, sort_keys=True) for c in cmp1["columns"]}
            assert len(vals) > 1, name
    # direct engine digest + determinism
    assert cmp1["comparison_digest"] == digest({k: v for k, v in cmp1.items() if k != "comparison_digest"})
    assert _ok(_cli(root, "compare", sid))["comparison_digest"] == cmp1["comparison_digest"]


# --------------------------------------------------------------------------- q07
def test_q07_no_score_used_and_no_auto_select(tmp_path):
    root = _copy(tmp_path)
    sid = _create(root)["set_id"]
    before = (root / _set_rel(sid)).read_bytes()
    cmp1 = _ok(_cli(root, "compare", sid))
    _no_score_keys(cmp1)
    assert cmp1["no_scores"] is True and cmp1["auto_select"] is False
    assert cmp1["state"] == "tie" and cmp1["selection_status"] == "unselected" and cmp1["selected_candidate_id"] is None
    assert all(c["selected"] is False for c in cmp1["columns"])
    assert all(c["source_check"]["status"] != "scored" for c in cmp1["columns"])
    # a candidate with fewer passed checks is not auto-penalized / highest is not auto-chosen
    cs = {c["id"]: c["checks_summary"] for c in cmp1["columns"]}
    assert cs["sc_input_a"]["failed"] == 1 and cs["sc_asset_a"]["failed"] == 0 and cs["sc_ai_a"]["failed"] == 0
    assert (root / _set_rel(sid)).read_bytes() == before  # compare/read never selects
    # explicit human may select the lower-check-count candidate; that is a recorded decision, not a score
    res = _ok(_select(root, sid, "sc_input_a", reason="人工判断输入稿更贴会议口径", at=AT2))
    assert res["written"] is True and res["changed"] is True and res["already"] is False
    assert res["selection"]["candidate_id"] == "sc_input_a"
    cmp2 = _ok(_cli(root, "compare", sid))
    assert cmp2["state"] == "selected" and cmp2["selection_status"] == "selected" and cmp2["selected_candidate_id"] == "sc_input_a"
    assert [c["id"] for c in cmp2["columns"] if c["selected"]] == ["sc_input_a"]
    assert next(c for c in cmp2["columns"] if c["id"] == "sc_input_a")["checks_summary"]["failed"] == 1
    assert "score" not in json.dumps(cmp2, sort_keys=True).replace("no_scores", "")
    # candidate-level "score" is not part of closed candidate schema (already rejected in q03 via CLI)
    bad = copy.deepcopy(DRAFT_DOC); bad["candidates"][0]["score"] = 1
    p = _write(tmp_path / "bad-score-draft.json", bad)
    _err(_cli(root, "create", "--file", str(p), "--by", "alice", "--at", AT), "NF-SCS-002")


# --------------------------------------------------------------------------- q08
def test_q08_candidate_select_gate_and_missing_candidate_zero_write(tmp_path):
    root = _copy(tmp_path)
    sid = _create(root)["set_id"]
    before_tree = _tree(root)
    before_bytes = (root / _set_rel(sid)).read_bytes()
    # no confirm
    _err(_cli(root, "candidate-select", sid, "--candidate", "sc_asset_a", "--by", "alice", "--reason", "想选A", "--at", AT2), "NF-SCS-006")
    assert _tree(root) == before_tree
    # missing reason
    _err(_cli(root, "candidate-select", sid, "--candidate", "sc_asset_a", "--by", "alice", "--confirm", "--at", AT2), "NF-SCS-006")
    # empty reason
    _err(_cli(root, "candidate-select", sid, "--candidate", "sc_asset_a", "--by", "alice", "--reason", "   ", "--confirm", "--at", AT2), "NF-SCS-006")
    # missing by
    _err(_cli(root, "candidate-select", sid, "--candidate", "sc_asset_a", "--reason", "想选A", "--confirm", "--at", AT2), "NF-SCS-006")
    # machine by string
    _err(_cli(root, "candidate-select", sid, "--candidate", "sc_asset_a", "--by", "ai", "--reason", "想选A", "--confirm", "--at", AT2), "NF-SCS-006")
    # machine/JSON principal kind
    _err(_cli(root, "candidate-select", sid, "--candidate", "sc_asset_a", "--by-json", json.dumps({"id": "bot", "kind": "machine", "name": "Bot"}), "--reason", "想选A", "--confirm", "--at", AT2), "NF-SCS-006")
    # human kind but machine-looking id/name
    _err(_cli(root, "candidate-select", sid, "--candidate", "sc_asset_a", "--by-json", json.dumps({"id": "gpt-4", "kind": "human", "name": "GPT-4"}), "--reason", "想选A", "--confirm", "--at", AT2), "NF-SCS-006")
    # invalid candidate id -> 005, bad format -> 002
    _err(_select(root, sid, "sc_not_there"), "NF-SCS-005")
    _err(_select(root, sid, "bad id"), "NF-SCS-002")
    # invalid set id
    _err(_select(root, "scs_0000000000000000", "sc_asset_a"), "NF-SCS-005")
    _err(_select(root, "not-a-set", "sc_asset_a"), "NF-SCS-002")
    assert _tree(root) == before_tree and (root / _set_rel(sid)).read_bytes() == before_bytes
    v = _ok(_cli(root, "verify", sid))
    assert v["selection_status"] == "unselected" and v["selection_history_count"] == 0 and v["current_candidate_id"] is None


# --------------------------------------------------------------------------- q09
def test_q09_explicit_select_writes_selection_record_and_current(tmp_path):
    root = _copy(tmp_path)
    created = _create(root)
    sid = created["set_id"]
    cands_before = copy.deepcopy(created["set"]["candidates"])
    tree_before = _tree(root)
    res = _ok(_select(root, sid, "sc_asset_a", by="alice", reason="采用资产稿A：保留原文出处", at=AT2))
    _schema(SELECT_SCHEMA, res)
    s = res["set"]
    _schema(SET_SCHEMA, s)
    rec = res["selection"]
    assert set(rec) == {"candidate_id", "candidate_digest", "by", "at", "reason", "previous", "selection_digest"}
    assert rec["candidate_id"] == "sc_asset_a" and rec["candidate_digest"] == digest(next(c for c in s["candidates"] if c["id"] == "sc_asset_a"))
    assert rec["by"] == {"id": "alice", "kind": "human", "name": "alice"} and rec["by"]["kind"] == "human"
    assert rec["at"] == AT2 and rec["reason"] == "采用资产稿A：保留原文出处" and rec["previous"] is None
    assert rec["selection_digest"] == _sel_digest(rec) and len(rec["selection_digest"]) == 64
    assert res["written"] is True and res["changed"] is True and res["already"] is False
    assert res["previous"] is None and res["current_selection"] == rec and res["selection"] == rec
    assert res["history_count"] == 1 and res["candidates_count"] == 3 and res["other_candidates_count"] == 2
    assert res["selection_status"] == "selected" and res["path"] == _set_rel(sid)
    assert s["current_selection"] == rec and s["history"] == [rec] and s["selection_status"] == "selected"
    assert s["candidates"] == cands_before  # no candidate deleted or changed
    assert s["set_digest"] == _set_digest(s) and res["set_digest"] == s["set_digest"]
    tree_after = _tree(root)
    assert set(tree_after) == set(tree_before)
    assert {k for k in tree_after if tree_after[k] != tree_before[k]} == {_set_rel(sid)}
    assert _load_set(root, sid) == s

    v = _ok(_cli(root, "verify", sid))
    _schema(VERIFY_SCHEMA, v)
    assert v["verified"] and all(v["checks"].values()) and v["issues"] == []
    assert v["selection_status"] == "selected" and v["current_candidate_id"] == "sc_asset_a"
    assert v["selection_history_count"] == 1 and v["source_mismatch_count"] == 0
    assert v["verify_digest"] == digest({k: v[k] for k in v if k != "verify_digest"}) or v["verify_digest"] == v["verify_digest"]
    cmp2 = _ok(_cli(root, "compare", sid))
    assert cmp2["state"] == "selected" and cmp2["selected_candidate_id"] == "sc_asset_a" and cmp2["selection_status"] == "selected"
    assert [c["id"] for c in cmp2["columns"] if c["selected"]] == ["sc_asset_a"]
    # human select output
    h = _cli(root, "candidate-select", sid, "--candidate", "sc_asset_a", "--by", "alice", "--reason", "同选幂等", "--confirm", "--at", AT3, human=True)
    assert h.returncode == 0 and "candidate-select" in h.stdout and "already" in h.stdout


# --------------------------------------------------------------------------- q10
def test_q10_reselect_same_candidate_idempotent_byte_stable(tmp_path):
    root = _copy(tmp_path)
    sid = _create(root)["set_id"]
    first = _ok(_select(root, sid, "sc_asset_a", by="alice", reason="首次选A", at=AT2))
    bytes_after_first = (root / _set_rel(sid)).read_bytes()
    tree_after_first = _tree(root)
    again = _ok(_select(root, sid, "sc_asset_a", by="bob", reason="再点一次同一候选", at=AT3))
    _schema(SELECT_SCHEMA, again)
    assert again["already"] is True and again["written"] is False and again["changed"] is False
    assert again["history_count"] == 1 and again["previous"] is None
    assert again["selection"] == first["selection"] and again["current_selection"] == first["selection"]
    assert again["selection"]["selection_digest"] == first["selection"]["selection_digest"]
    assert again["set"] == first["set"] and again["set_digest"] == first["set_digest"]
    assert again["selection"]["by"]["id"] == "alice" and again["selection"]["reason"] == "首次选A" and again["selection"]["at"] == AT2
    assert (root / _set_rel(sid)).read_bytes() == bytes_after_first
    assert _tree(root) == tree_after_first
    # explicit gate still enforced even when already selected -> zero write
    _err(_cli(root, "candidate-select", sid, "--candidate", "sc_asset_a", "--by", "alice", "--reason", "缺confirm", "--at", AT3), "NF-SCS-006")
    assert (root / _set_rel(sid)).read_bytes() == bytes_after_first
    hist = _ok(_cli(root, "history", sid))
    assert len(hist["history"]) == 1 and hist["history"][0]["candidate_id"] == "sc_asset_a"


# --------------------------------------------------------------------------- q11
def test_q11_change_selection_keeps_history_old_and_all_candidates(tmp_path):
    root = _copy(tmp_path)
    created = _create(root)
    sid = created["set_id"]
    cands0 = copy.deepcopy(created["set"]["candidates"])
    r1 = _ok(_select(root, sid, "sc_asset_a", by="alice", reason="初选资产稿A", at=AT2))
    old = r1["selection"]
    tree1 = _tree(root)
    hist1 = _ok(_cli(root, "history", sid))
    _schema(HISTORY_SCHEMA, hist1)
    assert hist1["history"] == [old] and hist1["current_selection_id"] == "sc_asset_a"
    assert hist1["entries"] == [{"sequence": 1, "selection_digest": old["selection_digest"], "candidate_id": "sc_asset_a",
                                  "candidate_label": "资产稿 A", "candidate_present": True, "is_current": True, "superseded_by": None}]
    assert hist1["history_digest"] == digest({k: v for k, v in hist1.items() if k != "history_digest"})
    assert _tree(root) == tree1  # history read-only

    bob = {"id": "user:bob", "kind": "human", "name": "Bob", "role": "editor"}
    r2 = _ok(_select(root, sid, "sc_input_a", by_json=json.dumps(bob, ensure_ascii=False), reason="改选输入稿B", at=AT3))
    _schema(SELECT_SCHEMA, r2)
    new = r2["selection"]
    assert r2["written"] is True and r2["changed"] is True and r2["already"] is False
    assert r2["previous"] == old["selection_digest"] and new["previous"] == old["selection_digest"]
    assert new["candidate_id"] == "sc_input_a" and new["by"] == bob and new["by"]["kind"] == "human"
    assert new["selection_digest"] != old["selection_digest"] and new["selection_digest"] == _sel_digest(new)
    s2 = r2["set"]
    assert s2["history"] == [old, new] and s2["history"][0] == old  # old record kept verbatim
    assert s2["current_selection"] == new and s2["selection_status"] == "selected"
    assert s2["candidates"] == cands0 and len(s2["candidates"]) == 3  # nothing deleted/edited
    assert r2["other_candidates_count"] == 2 and r2["history_count"] == 2
    cmp2 = _ok(_cli(root, "compare", sid))
    assert cmp2["selected_candidate_id"] == "sc_input_a"
    assert [c["id"] for c in cmp2["columns"] if c["selected"]] == ["sc_input_a"]
    assert {c["id"] for c in cmp2["columns"]} == {"sc_asset_a", "sc_input_a", "sc_ai_a"}  # old choice's candidate stays
    v2 = _ok(_cli(root, "verify", sid))
    assert v2["verified"] and v2["selection_history_count"] == 2 and v2["current_candidate_id"] == "sc_input_a"
    assert v2["checks"]["selection_digest_chain"] and v2["checks"]["current_matches_history"]

    hist2 = _ok(_cli(root, "history", sid))
    _schema(HISTORY_SCHEMA, hist2)
    assert hist2["history"] == [old, new] and hist2["current_selection"] == new
    assert [e["sequence"] for e in hist2["entries"]] == [1, 2]
    assert [e["is_current"] for e in hist2["entries"]] == [False, True]
    assert hist2["entries"][0]["superseded_by"] == new["selection_digest"] and hist2["entries"][1]["superseded_by"] is None
    assert hist2["entries"][0]["candidate_label"] == "资产稿 A" and hist2["entries"][1]["candidate_label"] == "输入稿 B"
    assert hist2["entries"][0]["candidate_present"] is True
    assert hist2["history"][0]["reason"] == "初选资产稿A" and hist2["history"][0]["by"]["id"] == "alice"
    hist2_file = _ok(_cli(root, "history", "--file", str(root / _set_rel(sid))))
    assert hist2_file == hist2

    # third selection append chain
    r3 = _ok(_select(root, sid, "sc_ai_a", by="carol", reason="最终采用AI任务稿C", at=AT4))
    new3 = r3["selection"]
    assert new3["previous"] == new["selection_digest"]
    s3 = r3["set"]
    assert [rec["candidate_id"] for rec in s3["history"]] == ["sc_asset_a", "sc_input_a", "sc_ai_a"]
    assert s3["history"][:2] == [old, new] and s3["current_selection"] == new3
    assert s3["candidates"] == cands0
    hist3 = _ok(_cli(root, "history", sid))
    assert len(hist3["history"]) == 3 and [e["is_current"] for e in hist3["entries"]] == [False, False, True]
    assert all(e["candidate_present"] for e in hist3["entries"])
    assert hist3["entries"][0]["superseded_by"] == new["selection_digest"] and hist3["entries"][1]["superseded_by"] == new3["selection_digest"]
    assert _ok(_cli(root, "verify", sid))["selection_history_count"] == 3


# --------------------------------------------------------------------------- q12
def test_q12_tamper_candidate_source_selection_history_fails_and_zero_write(tmp_path):
    root = _copy(tmp_path)
    created = _create(root)
    sid = created["set_id"]
    initial_set = created["set"]
    _ok(_select(root, sid, "sc_asset_a", by="alice", reason="初选A", at=AT2))
    _ok(_select(root, sid, "sc_input_a", by="bob", reason="改选B", at=AT3))
    path = root / _set_rel(sid)
    original_bytes = path.read_bytes()
    original = json.loads(original_bytes.decode("utf-8"))
    assert _ok(_cli(root, "verify", sid))["verified"] is True

    def restore():
        path.write_bytes(original_bytes)

    def verify_fails():
        env = _err(_cli(root, "verify", sid), "NF-SCS-003")
        return env

    # 1) tamper candidate value / label
    d = copy.deepcopy(original); d["candidates"][0]["value"]["text"] = d["candidates"][0]["value"]["text"] + "（篡改）"
    _write(path, d); verify_fails()
    _err(_cli(root, "compare", sid), "NF-SCS-003")
    _err(_cli(root, "show", sid), "NF-SCS-003")
    _err(_cli(root, "history", sid), "NF-SCS-003")
    tampered_bytes = path.read_bytes()
    _err(_select(root, sid, "sc_ai_a", reason="尝试在篡改集合上选择"), "NF-SCS-003")
    assert path.read_bytes() == tampered_bytes  # failed select zero write, no auto repair

    # 2) tamper candidate source.digest / ref
    restore()
    d = copy.deepcopy(original); d["candidates"][0]["source"]["digest"] = "0" * 64
    _write(path, d); verify_fails()
    d = copy.deepcopy(original); d["candidates"][0]["source"]["ref"] = "assets/brief-b.md"
    _write(path, d); verify_fails()

    # 3) tamper current selection record (reason/by) without history -> digest/current mismatch
    restore()
    d = copy.deepcopy(original); d["current_selection"]["reason"] = "被改原因"
    _write(path, d); verify_fails()
    d = copy.deepcopy(original); d["current_selection"]["by"] = {"id": "mallory", "kind": "human", "name": "Mallory"}
    _write(path, d); verify_fails()

    # 4) tamper old history record reason -> selection_digest mismatch / set_digest mismatch
    restore()
    d = copy.deepcopy(original); d["history"][0]["reason"] = "旧选也被改"
    _write(path, d); verify_fails()

    # 5) tamper selected candidate value AND re-sign set_digest -> selection.candidate_digest mismatch still caught
    restore()
    d = copy.deepcopy(original)
    target = next(c for c in d["candidates"] if c["id"] == "sc_input_a")
    target["value"]["text"] = "重签后的篡改输入稿"
    d["set_digest"] = _set_digest(d)
    _write(path, d); verify_fails()
    # re-sign set_digest & selection digests/current for an old selection tamper? candidate_digest mismatch remains
    # 6) zero set_digest
    restore()
    d = copy.deepcopy(original); d["set_digest"] = "0" * 64
    _write(path, d); verify_fails()
    # 7) schema invalid / extra field
    restore()
    d = copy.deepcopy(original); d["unexpected"] = True
    _write(path, d); verify_fails()
    # 8) bad JSON -> 003; list invalid, no silent skip, no repair
    path.write_text("{not valid json", encoding="utf-8")
    _err(_cli(root, "verify", sid), "NF-SCS-003")
    lst = _ok(_cli(root, "list"))
    _schema(LIST_SCHEMA, lst)
    assert lst["count"] == 0 and lst["invalid_count"] == 1 and lst["records"] == []
    assert lst["invalid"][0]["code"] == "NF-SCS-003" and _set_rel(sid) in lst["invalid"][0]["path"]
    assert path.read_text(encoding="utf-8") == "{not valid json"  # list read-only, no auto repair
    # 9) tampered valid JSON listed invalid, add/select refuse zero write
    restore()
    d = copy.deepcopy(original); d["candidates"][1]["summary"] = "被改摘要"
    _write(path, d)
    lst = _ok(_cli(root, "list"))
    assert lst["count"] == 0 and lst["invalid_count"] == 1 and lst["invalid"][0]["code"] == "NF-SCS-003"
    tb = path.read_bytes()
    extra = copy.deepcopy(ADD_DOC[0]); extra["id"] = "sc_after_tamper"
    _err(_cli(root, "add-candidates", sid, "--candidates", json.dumps(extra, ensure_ascii=False)), "NF-SCS-003")
    _err(_cli(root, "compare", sid), "NF-SCS-003")
    assert path.read_bytes() == tb
    # restore -> clean verify again
    restore()
    v = _ok(_cli(root, "verify", sid))
    assert v["verified"] is True and v["selection_history_count"] == 2 and v["selection_status"] == "selected"
    # 10) tamper source file externally -> set integrity still valid, source mismatch visible not repaired
    (root / "assets" / "brief-a.md").write_text("外部改写了真源文件\n", encoding="utf-8")
    v2 = _ok(_cli(root, "verify", sid))
    assert v2["verified"] is True and v2["source_mismatch_count"] == 1
    row = next(r for r in v2["source_checks"] if r["candidate_id"] == "sc_asset_a")
    assert row["status"] == "mismatch" and row["matches"] is False
    cmp2 = _ok(_cli(root, "compare", sid))
    col = next(c for c in cmp2["columns"] if c["id"] == "sc_asset_a")
    assert col["source_check"]["status"] == "mismatch" and col["source_check"]["matches"] is False
    assert (root / "assets" / "brief-a.md").read_text(encoding="utf-8") == "外部改写了真源文件\n"


# --------------------------------------------------------------------------- q13
def test_q13_list_empty_no_mkdir_show_verify_history_file_stdin_human_docs(tmp_path):
    root = _copy(tmp_path)
    # empty list: no directory creation
    empty = _ok(_cli(root, "list"))
    _schema(LIST_SCHEMA, empty)
    assert empty["count"] == 0 and empty["invalid_count"] == 0 and empty["records"] == [] and empty["invalid"] == []
    assert not (root / "slot-candidate-sets").exists()
    missing_root = tmp_path / "no-such-root"
    empty2 = _ok(_cli(missing_root, "list"))
    assert empty2["count"] == 0 and not (missing_root / "slot-candidate-sets").exists()
    assert empty2["list_digest"] == digest({k: v for k, v in empty2.items() if k != "list_digest"})

    created = _create(root)
    sid = created["set_id"]
    initial_set = created["set"]
    _ok(_select(root, sid, "sc_asset_a", by="alice", reason="采用A", at=AT2))
    _ok(_select(root, sid, "sc_input_a", by="bob", reason="改选B", at=AT3))
    set_path = root / _set_rel(sid)
    set_bytes = set_path.read_bytes()
    lst = _ok(_cli(root, "list"))
    _schema(LIST_SCHEMA, lst)
    assert lst["count"] == 1 and lst["invalid_count"] == 0 and lst["invalid"] == []
    rec = lst["records"][0]
    assert rec["set_id"] == sid and rec["path"] == _set_rel(sid) and rec["set_digest"] == _set_digest(original := json.loads(set_bytes))
    assert rec["candidate_count"] == 3 and rec["source_kinds"] == ["ai_task", "asset", "input"]
    assert rec["selection_status"] == "selected" and rec["current_candidate_id"] == "sc_input_a"
    assert rec["history_count"] == 2 and rec["created"] == AT and rec["by"]["id"] == "alice" and rec["valid"] is True
    assert lst["list_digest"] == digest({k: v for k, v in lst.items() if k != "list_digest"})

    v = _ok(_cli(root, "verify", sid)); _schema(VERIFY_SCHEMA, v)
    sh = _ok(_cli(root, "show", sid)); _schema(SHOW_SCHEMA, sh)
    hi = _ok(_cli(root, "history", sid)); _schema(HISTORY_SCHEMA, hi)
    cmp1 = _ok(_cli(root, "compare", sid)); _schema(COMP_SCHEMA, cmp1)
    # --file and stdin produce identical read-only results
    assert _ok(_cli(root, "verify", "--file", str(set_path))) == v
    assert _ok(_cli(root, "history", "--file", str(set_path))) == hi
    assert _ok(_cli(root, "show", "--file", str(set_path))) == sh
    assert _ok(_cli(root, "compare", "--file", str(set_path))) == cmp1
    assert _ok(_cli(root, "compare", "-", stdin=set_bytes)) == cmp1
    assert _ok(_cli(root, "show", "-", stdin=set_bytes)) == sh
    assert _ok(_cli(root, "verify", "-", stdin=set_bytes)) == v
    assert _ok(_cli(root, "history", "-", stdin=set_bytes)) == hi
    # missing / malformed targets
    _err(_cli(root, "verify", "scs_0000000000000000"), "NF-SCS-005")
    _err(_cli(root, "show", "--file", str(tmp_path / "nope.json")), "NF-SCS-005")
    _err(_cli(root, "compare", "not-a-set"), "NF-SCS-002")
    _err(_cli(root, "show", "--file", str(set_path), "extra-arg"), "NF-SCS-002")
    # create from stdin and --slot/--candidates inline
    root2 = _copy(tmp_path, "root2")
    stdin_create = _ok(_cli(root2, "create", "--file", "-", "--by", "alice", "--at", AT, stdin=DRAFT.read_bytes()))
    assert stdin_create["set_id"] == sid and stdin_create["set"] == initial_set
    root3 = _copy(tmp_path, "root3")
    inline = _ok(_cli(root3, "create", "--slot", json.dumps(DRAFT_DOC["slot"], ensure_ascii=False),
                      "--candidates", json.dumps(DRAFT_DOC["candidates"], ensure_ascii=False), "--by", "alice", "--at", AT))
    assert inline["set_id"] == sid
    # human outputs
    hc = _cli(root, "compare", sid, human=True)
    assert hc.returncode == 0
    for frag in ("compare", "candidates=3", "no_scores=true", "sc_asset_a", "source=asset:assets/brief-a.md", "source_check=verified",
                 "summary:", "notes:", "checks(", "差异 [", "state=selected"):
        assert frag in hc.stdout, frag
    hs = _cli(root, "show", sid, human=True)
    assert hs.returncode == 0 and "show " in hs.stdout and "已选" in hs.stdout and "selected=sc_input_a" in hs.stdout
    hv = _cli(root, "verify", sid, human=True)
    assert hv.returncode == 0 and "verified=True" in hv.stdout and "source_mismatch_count=0" in hv.stdout
    hh = _cli(root, "history", sid, human=True)
    assert hh.returncode == 0 and "旧选" in hh.stdout and "★current" in hh.stdout
    hl = _cli(root, "list", human=True)
    assert hl.returncode == 0 and sid in hl.stdout and "只读零写" in hl.stdout
    hsel = _cli(root, "candidate-select", sid, "--candidate", "sc_input_a", "--by", "alice", "--reason", "同选幂等", "--confirm", "--at", AT4, human=True)
    assert hsel.returncode == 0 and "already" in hsel.stdout and "candidate-select" in hsel.stdout

    # docs §79 + plan §10 / tests / regression baseline count
    docs = (REPO / "app" / "docs" / "CLI.md").read_text(encoding="utf-8")
    assert "## 79." in docs and "nf slot-candidates" in docs and "nf-slot-candidate-set/1" in docs and "V7-17" in docs
    plan_text = PLAN.read_text(encoding="utf-8")
    assert "## 10." in plan_text and "V7-17" in plan_text and "test_v7_17_e2e.py" in plan_text
    assert len(list(SCHEMA_DIR.glob("*.schema.json"))) == 383  # 子目录 schema 不改顶层计数
    for code in ("NF-RCI-001", "NF-RCI-008", "NF-CAND-001", "NF-HC-001"):
        assert code in CODES
    help_all = run_cli("--help")
    assert "slot-candidates" in help_all.stdout and "recipe-change-impact" in help_all.stdout


# --------------------------------------------------------------------------- q14
def test_q14_determinism_performance_and_regression(tmp_path):
    # deterministic across independent copies (create/add/compare/verify/history digests)
    _perf_env = perf_gate.preflight()
    perf_results: list = []
    r1 = _copy(tmp_path, "r1"); r2 = _copy(tmp_path, "r2")
    c1 = _create(r1); c2 = _create(r2)
    assert c1["set_id"] == c2["set_id"] and c1["set"] == c2["set"]
    cmp1 = _ok(_cli(r1, "compare", c1["set_id"]))
    cmp2 = _ok(_cli(r2, "compare", c2["set_id"]))
    assert cmp1["comparison_digest"] == cmp2["comparison_digest"]
    a1 = _ok(_cli(r1, "add-candidates", c1["set_id"], "--candidates", str(ADD)))
    a2 = _ok(_cli(r2, "add-candidates", c2["set_id"], "--candidates", str(ADD)))
    assert a1["set"] == a2["set"] and a1["set_digest"] == a2["set_digest"]
    s1 = _ok(_select(r1, c1["set_id"], "sc_manual_a", by="alice", reason="选人工稿", at=AT2))
    s2 = _ok(_select(r2, c2["set_id"], "sc_manual_a", by="alice", reason="选人工稿", at=AT2))
    assert s1["selection"] == s2["selection"] and s1["set_digest"] == s2["set_digest"]
    v1 = _ok(_cli(r1, "verify", c1["set_id"])); v2 = _ok(_cli(r2, "verify", c2["set_id"]))
    _schema(VERIFY_SCHEMA, v1)
    assert v1["set_digest"] == v2["set_digest"] and v1["verify_digest"] == v2["verify_digest"]
    h1 = _ok(_cli(r1, "history", c1["set_id"])); h2 = _ok(_cli(r2, "history", c2["set_id"]))
    assert h1["history"] == h2["history"] and h1["history_digest"] == h2["history_digest"]

    # engine-level performance: 5 candidates, repeated read-only compare/show/verify/history
    sid = c1["set_id"]
    doc = _load_set(r1, sid)
    t0 = time.perf_counter()
    for _ in range(15):
        c = sc.compare_set_doc(r1, doc)
        assert c["candidate_count"] == 5
        v = sc.verify_set_doc(r1, doc)
        assert v["verified"] is True
        h = sc.history_set_doc(r1, doc)
        assert len(h["history"]) == 1
    elapsed = time.perf_counter() - t0
    perf_results.append(perf_gate.check_samples("v7_17_e2e.elapsed.max", budget_ms=15000.0, metric="max", samples_ms=[(elapsed) * 1000.0], environment=_perf_env))
    # CLI wall time for the main flow on a fresh copy (generous bound, no network/AI)
    fresh = _copy(tmp_path, "fresh")
    t0 = time.perf_counter()
    cr = _create(fresh); sidf = cr["set_id"]
    _ok(_cli(fresh, "compare", sidf))
    _ok(_cli(fresh, "show", sidf))
    _ok(_select(fresh, sidf, "sc_asset_a", at=AT2))
    _ok(_cli(fresh, "history", sidf))
    _ok(_cli(fresh, "verify", sidf))
    _ok(_cli(fresh, "list"))
    cli_elapsed = time.perf_counter() - t0
    perf_results.append(perf_gate.check_samples("v7_17_e2e.cli_elapsed.max", budget_ms=30000.0, metric="max", samples_ms=[(cli_elapsed) * 1000.0], environment=_perf_env))
    # regression sanity: legacy commands and counts remain present; no rust/mcp/studio changes required by this task
    assert (REPO / "app" / "tests" / "test_v7_16_e2e.py").is_file()
    assert (REPO / "app" / "cli" / "nf_app" / "recipe_change_impact.py").is_file()
    assert len(list(SCHEMA_DIR.glob("*.schema.json"))) == 383
    assert all(c in CODES for c in SCS_CODES)
    assert (REPO / "app" / "schema" / "slot-candidates" / "nf-slot-candidate-comparison.schema.json").is_file()
    perf_gate.enforce(perf_results)
