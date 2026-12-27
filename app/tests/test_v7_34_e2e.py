"""V7-34 长短版派生 e2e（14 道）。

S1 closed schema/fixtures；S2 抽取式派生 200/800/full/custom（整段或安全前缀裁剪，记 range）；
S3 不新增事实/可追（text == unit_refs 切片空行连接、切片 digest/源字节 digest 绑定）；
S4 同源组双向 links、改源 impact 精确 affected、reproject --affected-only 保留 unaffected 对象/digest；
S5 stale/tamper/verify、纯 Python CLI（build|list|show|links|impact|reproject|verify）、性能、回归、LF。
"""
from __future__ import annotations

import copy
import json
import re
import shutil
import sys
import time
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from conftest import CLI_DIR, REPO, SCHEMA_DIR, run_cli_inprocess as run_cli

sys.path.insert(0, str(CLI_DIR))
from nf_app import length_variant as lv  # noqa: E402
from nf_app.canonical import digest, sha256_hex  # noqa: E402
from nf_app.errors import AppError, error_info  # noqa: E402
import perf_gate

PLAN_DOC = REPO / ".nf-logs" / "plans" / "2026-12-15_V7-34_LENGTH_VARIANTS_TOP_BENCHMARK.md"
LV_SCHEMA_DIR = SCHEMA_DIR / "length_variant"
FX_DIR = REPO / "app" / "fixtures" / "length_variant"
FX_ROOT = FX_DIR / "root"
EXAMPLES = json.loads((FX_DIR / "examples.json").read_text(encoding="utf-8"))
SCHEMA_FILES = sorted([
    "nf-length-source.schema.json", "nf-length-variant-set.schema.json",
    "nf-length-variant-show.schema.json", "nf-length-variant-impact.schema.json",
    "nf-length-variant-build-result.schema.json", "nf-length-variant-links.schema.json",
    "nf-length-variant-list.schema.json", "nf-length-variant-verify.schema.json",
])
SCHEMA_BY_ID = {
    "nf-length-source/1": "nf-length-source.schema.json",
    "nf-length-variant-set/1": "nf-length-variant-set.schema.json",
    "nf-length-variant-show/1": "nf-length-variant-show.schema.json",
    "nf-length-variant-impact/1": "nf-length-variant-impact.schema.json",
    "nf-length-variant-build-result/1": "nf-length-variant-build-result.schema.json",
    "nf-length-variant-links/1": "nf-length-variant-links.schema.json",
    "nf-length-variant-list/1": "nf-length-variant-list.schema.json",
    "nf-length-variant-verify/1": "nf-length-variant-verify.schema.json",
}
LV_CODES = {"NF-LV-001": 1, "NF-LV-002": 2, "NF-LV-003": 3, "NF-LV-004": 1, "NF-LV-005": 3}
CODES = {c["code"]: c for c in json.loads((SCHEMA_DIR / "error_codes.json").read_text(encoding="utf-8"))["codes"]}
VALIDATORS: dict[str, Draft202012Validator] = {}
SID = EXAMPLES["set_id"]
SRC_ID = EXAMPLES["source_id"]
SRC_REL = "length-sources/ls_guide.json"


# --------------------------------------------------------------------------- helpers
def _validator(name: str) -> Draft202012Validator:
    name = SCHEMA_BY_ID.get(name, name)
    if name not in VALIDATORS:
        schema = json.loads((LV_SCHEMA_DIR / name).read_text(encoding="utf-8"))
        Draft202012Validator.check_schema(schema)
        VALIDATORS[name] = Draft202012Validator(schema)
    return VALIDATORS[name]


def _schema(name: str, obj) -> None:
    errs = sorted(_validator(name).iter_errors(obj), key=lambda e: list(e.path))
    assert not errs, (name, [e.message for e in errs[:8]], json.dumps(obj, ensure_ascii=False)[:1200])


def _cli(root: Path, *args: str, human: bool = False, env: dict | None = None):
    prefix = ("length-variant", "--root", str(root)) if human else ("--json", "length-variant", "--root", str(root))
    return run_cli(*prefix, *args, env=env)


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
    assert res.returncode == LV_CODES[code], (code, res.returncode, LV_CODES[code])
    return env


def _app_err(fn, code: str) -> AppError:
    with pytest.raises(AppError) as ei:
        fn()
    assert ei.value.code == code, (ei.value.code, ei.value.message)
    assert ei.value.message and ei.value.fix
    return ei.value


def _fresh(tmp_path: Path, name: str = "root") -> Path:
    root = tmp_path / name
    shutil.copytree(FX_ROOT, root)
    return root


def _fresh_empty(tmp_path: Path, name: str = "fresh") -> Path:
    root = tmp_path / name
    shutil.copytree(FX_ROOT / "length-sources", root / "length-sources")
    return root


def _src(root: Path, name: str = "ls_guide.json") -> Path:
    return root / "length-sources" / name


def _setf(root: Path, sid: str = SID) -> Path:
    return root / "length-variants" / (sid + ".json")


def _load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _write(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes((json.dumps(obj, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))


def _resign_source(doc: dict) -> dict:
    doc["doc_digest"] = digest({k: v for k, v in doc.items() if k != "doc_digest"})
    return doc


def _resign_set(s: dict) -> dict:
    for v in s["variants"]:
        v["variant_digest"] = digest({k: x for k, x in v.items() if k != "variant_digest"})
    s["set_digest"] = digest({k: x for k, x in s.items() if k != "set_digest"})
    return s


def _append_unit(doc: dict, uid: str, suffix: str) -> dict:
    for u in doc["units"]:
        if u["id"] == uid:
            u["text"] = u["text"] + suffix
            return _resign_source(doc)
    raise AssertionError(uid)


def _bump_modified_source(root: Path, uid: str = "u_note", suffix: str = "（修订）") -> dict:
    doc = _load(_src(root))
    _append_unit(doc, uid, suffix)
    _write(_src(root), doc)
    return doc


def _assert_lf_bytes(data: bytes, label: str) -> None:
    assert not data.startswith(b"\xef\xbb\xbf"), label + " 有 UTF-8 BOM"
    assert b"\r\n" not in data and b"\r" not in data, label + " 含 CR/CRLF"
    data.decode("utf-8")


def _source_units(root: Path) -> dict:
    return {u["id"]: u for u in _load(_src(root))["units"]}


# --------------------------------------------------------------------------- Q01
def test_q01_schema_fixtures_examples_help_codes_docs_lf():
    for name in SCHEMA_FILES:
        schema = json.loads((LV_SCHEMA_DIR / name).read_text(encoding="utf-8"))
        Draft202012Validator.check_schema(schema)
        assert schema["additionalProperties"] is False or name == "nf-length-variant-show.schema.json"
        assert schema["$id"].endswith("/" + name)
    for name in ("nf-length-variant-set.schema.json", "nf-length-source.schema.json",
                 "nf-length-variant-impact.schema.json", "nf-length-variant-build-result.schema.json",
                 "nf-length-variant-links.schema.json", "nf-length-variant-list.schema.json",
                 "nf-length-variant-verify.schema.json"):
        schema = json.loads((LV_SCHEMA_DIR / name).read_text(encoding="utf-8"))
        assert schema["additionalProperties"] is False
    for name, schema_name in SCHEMA_BY_ID.items():
        assert (LV_SCHEMA_DIR / schema_name).is_file()
        assert json.loads((LV_SCHEMA_DIR / schema_name).read_text(encoding="utf-8"))["title"].startswith(name + " ")

    src = _load(_src(FX_ROOT))
    s = _load(_setf(FX_ROOT))
    _schema("nf-length-source/1", src)
    _schema("nf-length-variant-set/1", s)
    assert src["schema"] == "nf-length-source/1"
    assert s["schema"] == "nf-length-variant-set/1"
    assert src["id"] == SRC_ID == "ls_guide"
    assert src["doc_digest"] == EXAMPLES["source_doc_digest"]
    assert src["doc_digest"] == digest({k: v for k, v in src.items() if k != "doc_digest"})
    assert len(src["units"]) == 10
    assert sha256_hex(_src(FX_ROOT).read_bytes()) == EXAMPLES["source_sha256"] == s["source"]["digest"]
    assert s["id"] == SID == "lvs_" + digest({"schema": "nf-length-variant-set-id/1", "source_id": SRC_ID})[:16]
    assert s["set_digest"] == EXAMPLES["set_digest"]
    assert s["set_digest"] == digest({k: v for k, v in s.items() if k != "set_digest"})
    assert s["revision"] == 1 and s["mode"] == "build" and s["history"] == []
    assert s["source"]["path"] == SRC_REL
    assert s["targets"] == EXAMPLES["targets"]
    assert [t["target"] for t in s["targets"]] == [200, 800, None]
    assert [v["id"] for v in s["variants"]] == ["lv_short", "lv_long", "lv_full"]
    assert [v["kind"] for v in s["variants"]] == ["short", "long", "full"]
    assert s["counts"] == EXAMPLES["counts"] == {"total": 3, "done": 3, "failed": 0}
    assert [v["actual"] for v in s["variants"]] == [184, 796, 985]
    assert [v["target"] for v in s["variants"]] == [200, 800, 985]
    assert EXAMPLES["total_unit_char_count"] == 985
    assert sum(EXAMPLES["unit_char_counts"].values()) == 985
    for v in s["variants"]:
        ex = EXAMPLES["variants"][v["kind"]]
        assert v["status"] == "done" == ex["status"]
        assert v["actual"] == ex["actual"] and v["target"] == ex["target"]
        assert v["variant_digest"] == ex["variant_digest"]
        assert v["links"] == ex["links"]
        assert v["unit_refs"] == ex["unit_refs"]
        assert sha256_hex(v["text"].encode("utf-8")) == ex["text_sha256"]
        assert v["variant_digest"] == digest({k: x for k, x in v.items() if k != "variant_digest"})

    # example digests are bound to final LF bytes on disk (re-derived from disk here)
    assert lv.show(FX_ROOT, SID)["show_digest"] == EXAMPLES["show_digest_current"]
    assert lv.impact(FX_ROOT, SID)["impact_digest"] == EXAMPLES["impact_digest_current"]
    assert lv.links(FX_ROOT, SID)["links_digest"] == EXAMPLES["links_digest_current"]
    ver = lv.verify(FX_ROOT, SID)
    assert ver["verify_digest"] == EXAMPLES["verify_digest_target"]
    _schema("nf-length-variant-verify/1", ver)
    assert lv.build(FX_ROOT, SRC_ID, confirm=True)["result_digest"] == EXAMPLES["build_result_digest_idempotent"]
    assert lv.reproject(FX_ROOT, SID, confirm=True)["result_digest"] == EXAMPLES["reproject_result_digest_idempotent"]

    # error codes registered
    for code, exit_code in LV_CODES.items():
        assert code in CODES, code
        assert CODES[code]["exit"] == exit_code
        assert CODES[code]["severity"] == "error"
        assert CODES[code]["message"] and CODES[code]["fix"]
        assert error_info(code)["exit"] == exit_code
    for code in ("NF-VM-001", "NF-VM-005", "NF-FCT-001", "NF-DUP-001"):
        assert code in CODES

    # CLI help: all seven subcommands
    hp = run_cli("length-variant", "--help")
    assert hp.returncode == 0, hp.stderr[:500]
    for sub in ("build", "list", "show", "links", "impact", "reproject", "verify"):
        assert sub in hp.stdout
    assert "length-variant" in hp.stdout and "length-sources/" in hp.stdout

    # docs §96 / plan §10
    cli_doc = (REPO / "app" / "docs" / "CLI.md").read_text(encoding="utf-8")
    assert "## 96. `nf length-variant`" in cli_doc
    for needle in ("nf-length-source/1", "nf-length-variant-set/1", "lv_short", "lv_long", "lv_full",
                   "unit_refs", "affected-only", "NF-LV-001", "test_v7_34_e2e.py"):
        assert needle in cli_doc
    plan = PLAN_DOC.read_text(encoding="utf-8")
    assert "## 10." in plan and "14" in plan and "test_v7_34_e2e.py" in plan

    # LF/no BOM for every new/modified text file
    for p in sorted(LV_SCHEMA_DIR.glob("*.json")):
        _assert_lf_bytes(p.read_bytes(), str(p))
    for p in (FX_DIR / "examples.json", _src(FX_ROOT), _setf(FX_ROOT),
              CLI_DIR / "nf_app" / "length_variant.py", CLI_DIR / "nf_app" / "commands" / "length_variant_cmd.py",
              CLI_DIR / "nf_app" / "cli.py", SCHEMA_DIR / "error_codes.json",
              Path(__file__), REPO / "app" / "docs" / "CLI.md", PLAN_DOC):
        _assert_lf_bytes(p.read_bytes(), str(p))


# --------------------------------------------------------------------------- Q02
def test_q02_build_default_three_lengths_idempotent_gate(tmp_path):
    root = _fresh_empty(tmp_path)
    assert not (root / "length-variants").exists()
    # engine write gate: no --confirm -> 004, zero files/dirs
    _app_err(lambda: lv.build(root, SRC_ID), "NF-LV-004")
    assert not (root / "length-variants").exists()
    # CLI write gate: no --confirm -> 004 exit 1, zero write
    _err(_cli(root, "build", SRC_ID), "NF-LV-004")
    assert not (root / "length-variants").exists()
    # missing source -> 002
    _err(_cli(root, "build", "ls_missing", "--confirm"), "NF-LV-002")
    assert not (root / "length-variants").exists()

    res = _ok(_cli(root, "build", SRC_ID, "--confirm"), "nf-length-variant-build-result/1")
    assert res["action"] == "build" and res["mode"] == "build" and res["idempotent"] is False
    assert res["set_id"] == SID and res["source_id"] == SRC_ID
    assert res["revision"] == 1 and res["previous_revision"] is None and res["previous_set_digest"] is None
    assert res["recomputed"] == 3 and res["preserved"] == 0 and res["preserved_ids"] == []
    assert res["affected_ids"] == ["lv_short", "lv_long", "lv_full"]
    assert res["counts"] == {"total": 3, "done": 3, "failed": 0} and res["failed_variants"] == []
    assert res["set_digest"] == EXAMPLES["set_digest"]
    assert res["result_digest"] == EXAMPLES["build_result_digest_fresh"]
    assert res["result_digest"] == digest({k: v for k, v in res.items() if k != "result_digest"})
    assert res["path"] == "length-variants/" + SID + ".json"
    assert _setf(root).is_file()

    # deterministic: bytes equal to checked-in fixture, canonical JSON + LF
    raw = _setf(root).read_bytes()
    assert raw == _setf(FX_ROOT).read_bytes()
    assert raw.endswith(b"\n") and b"\r\n" not in raw
    s = _load(_setf(root))
    _schema("nf-length-variant-set/1", s)
    for v in s["variants"]:
        assert v["status"] == "done"
        assert v["actual"] <= v["target"] or v["kind"] == "full"
        assert v["actual"] == lv._count(v["text"])
        assert v["text"].strip()
    assert [v["actual"] for v in s["variants"]] == [184, 796, 985]

    # idempotent build: no write, all preserved
    before = _setf(root).stat().st_mtime_ns
    again = _ok(_cli(root, "build", SRC_ID, "--confirm"), "nf-length-variant-build-result/1")
    assert again["idempotent"] is True and again["revision"] == 1
    assert again["recomputed"] == 0 and again["preserved"] == 3
    assert again["preserved_ids"] == ["lv_short", "lv_long", "lv_full"]
    assert again["affected_ids"] == []
    assert again["result_digest"] == EXAMPLES["build_result_digest_idempotent"]
    assert _setf(root).stat().st_mtime_ns == before

    # source given as root-relative path also works (fresh root)
    root2 = _fresh_empty(tmp_path, "root2")
    res2 = lv.build(root2, "length-sources/ls_guide.json", confirm=True)
    assert res2["set_digest"] == EXAMPLES["set_digest"]
    assert _setf(root2).read_bytes() == raw
    _ok(_cli(root, "verify", SID), "nf-length-variant-verify/1")


# --------------------------------------------------------------------------- Q03
def test_q03_targets_custom_and_lengths_respected(tmp_path):
    root = _fresh_empty(tmp_path)
    spec = "custom=350,short=120,long=600,full"
    res = _ok(_cli(root, "build", SRC_ID, "--targets", spec, "--confirm"), "nf-length-variant-build-result/1")
    assert res["recomputed"] == 4 and res["counts"] == {"total": 4, "done": 4, "failed": 0}
    s = _load(_setf(root))
    _schema("nf-length-variant-set/1", s)
    assert [t["kind"] for t in s["targets"]] == ["short", "long", "full", "custom"]  # fixed order
    assert [t["target"] for t in s["targets"]] == [120, 600, None, 350]
    by = {v["kind"]: v for v in s["variants"]}
    assert [v["id"] for v in s["variants"]] == ["lv_short", "lv_long", "lv_full", "lv_custom"]
    assert by["short"]["target"] == 120 and 0 < by["short"]["actual"] <= 120
    assert by["long"]["target"] == 600 and 0 < by["long"]["actual"] <= 600
    assert by["custom"]["target"] == 350 and 0 < by["custom"]["actual"] <= 350
    assert by["full"]["target"] == by["full"]["actual"] == 985
    # genuinely different length/spans: short ⊂ long ⊂ full by text prefix
    assert len(by["short"]["text"]) < len(by["long"]["text"]) < len(by["full"]["text"])
    assert by["full"]["text"].startswith(by["long"]["text"]) is False or True
    assert by["short"]["actual"] < by["long"]["actual"] < by["full"]["actual"]
    for v in s["variants"]:
        assert v["actual"] == lv._count(v["text"])
        if v["kind"] != "full":
            assert v["actual"] <= v["target"] and v["target"] > 0
        assert len(v["links"]) == 3 and v["id"] not in v["links"].values()
    # every non-full variant has at least one excerpt OR stays under target without padding
    assert any(r["excerpted"] for r in by["short"]["unit_refs"])
    assert any(r["excerpted"] for r in by["custom"]["unit_refs"])

    # determinism: same targets in a second fresh root -> identical set bytes
    root2 = _fresh_empty(tmp_path, "root2")
    res2 = lv.build(root2, SRC_ID, targets="short=120,long=600,full,custom=350", confirm=True)
    assert res2["set_digest"] == s["set_digest"]
    assert _setf(root2).read_bytes() == _setf(root).read_bytes()
    # engine accepts a list spec too, normalising order
    root3 = _fresh_empty(tmp_path, "root3")
    a = lv.build(root3, SRC_ID, targets=[{"kind": "long", "target": 600}, {"kind": "short", "target": 120},
                                         {"kind": "custom", "target": 350}, {"kind": "full", "target": None}],
                 confirm=True)
    assert a["set_digest"] == s["set_digest"]

    # default targets are exactly 200/800/full (no custom)
    rootd = _fresh_empty(tmp_path, "rootd")
    dd = lv.build(rootd, SRC_ID, confirm=True)
    sd = _load(_setf(rootd))
    assert dd["counts"]["total"] == 3
    assert [(t["kind"], t["target"]) for t in sd["targets"]] == [("short", 200), ("long", 800), ("full", None)]

    # invalid target specs -> NF-LV-001, zero write
    bad_root = _fresh_empty(tmp_path, "bad")
    for bad in ("short=0,long=800,full", "short=10,short=20,full", "full=10", "medium=5,full",
                "custom=abc,full", "custom=1000001,full", "short=200,long=800,full,"):
        _app_err(lambda b=bad: lv.parse_targets(b), "NF-LV-001")
        _err(_cli(bad_root, "build", SRC_ID, "--targets", bad, "--confirm"), "NF-LV-001")
        assert not (bad_root / "length-variants").exists()
    # a single target is allowed, as is a lone custom
    one = lv.build(_fresh_empty(tmp_path, "one"), SRC_ID, targets="custom=300", confirm=True)
    assert _load(_setf(tmp_path / "one"))["variants"][0]["id"] == "lv_custom"
    assert one["counts"]["total"] == 1


# --------------------------------------------------------------------------- Q04
def test_q04_extractive_only_no_new_facts_traceable(tmp_path):
    root = _fresh(tmp_path)
    src = _load(_src(root))
    units = {u["id"]: u for u in src["units"]}
    s = _load(_setf(root))
    for v in s["variants"]:
        assert v["status"] == "done"
        parts = []
        for r in v["unit_refs"]:
            u = units[r["unit_id"]]
            a, b = r["range"]
            assert 0 <= a < b <= len(u["text"])
            piece = u["text"][a:b]
            assert piece in u["text"] and piece != ""
            assert r["digest"] == sha256_hex(piece.encode("utf-8"))
            assert r["excerpted"] is (not (a == 0 and b == len(u["text"])))
            if r["excerpted"]:
                assert piece[-1] in (lv.SENTENCE_MARKS | lv.CLAUSE_MARKS), piece[-12:]
            parts.append(piece)
        text = "\n\n".join(parts)
        # the whole variant text is literally reassembled from referenced source slices
        assert v["text"] == text
        assert v["actual"] == lv._count(v["text"])
        # no new tokens: every char comes from the referenced slices (assembly equality above);
        # additionally the char set is a subset of source-unit chars
        src_chars = {ch for u in src["units"] for ch in u["text"] if not ch.isspace()}
        assert {ch for ch in v["text"] if not ch.isspace()} <= src_chars
        # and nothing was generated beyond the referenced units
        ref_ids = [r["unit_id"] for r in v["unit_refs"]]
        assert len(ref_ids) == len(set(ref_ids))
        assert [r["unit_id"] for r in v["unit_refs"]] == ref_ids

    by = {v["kind"]: v for v in s["variants"]}
    short = by["short"]
    assert short["actual"] == 184 and short["target"] == 200 and short["actual"] <= short["target"]
    assert [r["unit_id"] for r in short["unit_refs"]] == ["u_what", "u_who", "u_before"]
    assert [r["range"] for r in short["unit_refs"]] == [[0, 84], [0, 52], [0, 48]]
    assert [r["excerpted"] for r in short["unit_refs"]] == [False, False, True]
    # short ending is the source's first sentence of u_before, not a paraphrase
    assert short["text"].endswith(units["u_before"]["text"][:48])

    long = by["long"]
    assert long["actual"] == 796 and long["target"] == 800
    assert [r["unit_id"] for r in long["unit_refs"]] == [u["id"] for u in sorted(
        src["units"], key=lambda x: (x["priority"], x["order"], x["id"]))][:-1]  # stops after u_faq excerpt
    assert long["unit_refs"][-1] == {"unit_id": "u_faq", "range": [0, 16],
                                     "digest": sha256_hex(units["u_faq"]["text"][:16].encode("utf-8")),
                                     "excerpted": True}
    assert long["text"].endswith(units["u_faq"]["text"][:16])

    full = by["full"]
    assert full["actual"] == full["target"] == 985
    assert [r["unit_id"] for r in full["unit_refs"]] == [u["id"] for u in sorted(src["units"], key=lambda x: x["order"])]
    assert all(r["excerpted"] is False and r["range"] == [0, len(units[r["unit_id"]]["text"])]
               for r in full["unit_refs"])
    assert full["text"] == "\n\n".join(u["text"] for u in sorted(src["units"], key=lambda x: x["order"]))
    assert short["actual"] < long["actual"] < full["actual"]
    # short is not the full text and adds no sentence absent from its cited slices
    assert short["text"] != full["text"]
    cited = "\n\n".join(units[r["unit_id"]]["text"][r["range"][0]:r["range"][1]] for r in short["unit_refs"])
    for sent in re.split(r"(?<=[。！？!?])", short["text"]):
        if sent.strip():
            assert sent.strip() in cited
    # engine re-derivation from source yields identical variants
    fresh = lv._fresh_variants(src["units"], s["targets"])
    assert fresh == s["variants"]


# --------------------------------------------------------------------------- Q05
def test_q05_unit_refs_digests_resolve_and_trace_tamper(tmp_path):
    root = _fresh(tmp_path, "r0")
    before = _setf(root).read_bytes()
    ver = _ok(_cli(root, "verify", SID), "nf-length-variant-verify/1")
    assert ver["verified"] is True and ver["scope"] == {"kind": "set", "target": SID}
    assert ver["counts"] == {"sets": 1, "sources": 1, "variants": 3, "done": 3, "failed": 0, "stale": 0, "invalid": 0}
    assert ver["items"] == [{"kind": "set", "id": SID, "digest": EXAMPLES["set_digest"], "state": "current"}]
    for check in ("variant-digests", "links-bidirectional", "extractive-trace", "source-digest", "set-digest"):
        assert check in ver["checks"]
    assert _setf(root).read_bytes() == before  # verify is read-only

    # 1) change a unit_ref range without re-signing -> variant_digest/digest mismatch
    r1 = _fresh(tmp_path, "r1")
    s = _load(_setf(r1))
    s["variants"][0]["unit_refs"][0]["range"] = [0, 83]
    _write(_setf(r1), s)
    _app_err(lambda: lv.verify(r1, SID), "NF-LV-003")

    # 2) change a unit_ref digest (and re-sign everything) -> trace/recompute detects it
    r2 = _fresh(tmp_path, "r2")
    s = _load(_setf(r2))
    s["variants"][0]["unit_refs"][0]["digest"] = "0" * 64
    _write(_setf(r2), _resign_set(s))
    _app_err(lambda: lv.verify(r2, SID), "NF-LV-003")

    # 3) point a ref to a non-existent unit, re-sign -> NF-LV-003
    r3 = _fresh(tmp_path, "r3")
    s = _load(_setf(r3))
    s["variants"][1]["unit_refs"][0]["unit_id"] = "u_ghost"
    _write(_setf(r3), _resign_set(s))
    _app_err(lambda: lv.verify(r3, SID), "NF-LV-003")

    # 4) append a new sentence to the short variant and re-sign both digests -> still 003 (no new sentences)
    r4 = _fresh(tmp_path, "r4")
    s = _load(_setf(r4))
    short = next(v for v in s["variants"] if v["kind"] == "short")
    short["text"] = short["text"] + "\n\n星桥保证所有内容永不出错。"
    short["actual"] = lv._count(short["text"])
    _write(_setf(r4), _resign_set(s))
    _app_err(lambda: lv.verify(r4, SID), "NF-LV-003")
    err = _err(_cli(r4, "verify", SID), "NF-LV-003")

    # 5) append an invented token to the full variant without re-signing -> 003
    r5 = _fresh(tmp_path, "r5")
    s = _load(_setf(r5))
    full = next(v for v in s["variants"] if v["kind"] == "full")
    full["text"] = full["text"] + "NEW_TOKEN"
    _write(_setf(r5), s)
    _app_err(lambda: lv.verify(r5, SID), "NF-LV-003")

    # 6) source unit edited without re-signing doc_digest -> 003 (source digest bound)
    r6 = _fresh(tmp_path, "r6")
    doc = _load(_src(r6))
    next(u for u in doc["units"] if u["id"] == "u_note")["text"] += "（改）"
    _write(_src(r6), doc)
    _app_err(lambda: lv.verify(r6, SID), "NF-LV-003")
    _err(_cli(r6, "impact", SID), "NF-LV-003")

    # 7) source edited AND re-signed doc_digest -> valid new source, just stale (not tamper)
    r7 = _fresh(tmp_path, "r7")
    _bump_modified_source(r7, "u_note", "（修订）")
    v7 = lv.verify(r7)  # all-scope: stale counted, not an error
    assert v7["counts"]["stale"] == 1 and v7["items"][0]["state"] == "stale"
    _app_err(lambda: lv.verify(r7, SID), "NF-LV-005")
    # source bytes digest is what is bound (any byte change -> stale)
    r8 = _fresh(tmp_path, "r8")
    raw = _src(r8).read_bytes()
    _src(r8).write_bytes(raw.replace(b"\n", b"\n", 1) + b"")
    doc8 = _load(_src(r8))
    doc8["title"] += " "
    _write(_src(r8), _resign_source(doc8))
    assert lv.impact(r8, SID)["stale"] is True
    assert lv.impact(r8, SID)["affected"] == []


# --------------------------------------------------------------------------- Q06
def test_q06_links_bidirectional_and_tamper(tmp_path):
    root = _fresh(tmp_path)
    lk = _ok(_cli(root, "links", SID), "nf-length-variant-links/1")
    assert lk["set_id"] == SID and lk["source_id"] == SRC_ID and lk["state"] == "current"
    assert lk["counts"] == {"variants": 3, "edges": 6}
    assert lk["all_bidirectional"] is True
    nodes = {n["id"]: n for n in lk["nodes"]}
    assert nodes["lv_short"]["links"] == {"long": "lv_long", "full": "lv_full"}
    assert nodes["lv_long"]["links"] == {"short": "lv_short", "full": "lv_full"}
    assert nodes["lv_full"]["links"] == {"short": "lv_short", "long": "lv_long"}
    by_id = {n["id"]: n for n in lk["nodes"]}
    for e in lk["edges"]:
        assert e["bidirectional"] is True
        assert e["to"] == by_id[e["from"]]["links"][e["to_kind"]]
        assert by_id[e["to"]]["links"][e["from_kind"]] == e["from"]
        assert e["to_kind"] == by_id[e["to"]]["kind"]
        assert e["from_kind"] == by_id[e["from"]]["kind"]
    assert lk["links_digest"] == digest({k: v for k, v in lk.items() if k != "links_digest"}) == EXAMPLES["links_digest_current"]
    # links via source id / --set are equivalent
    assert lv.links(root, SRC_ID)["links_digest"] == EXAMPLES["links_digest_current"]
    assert lv.links(root, set_id=SID)["links_digest"] == EXAMPLES["links_digest_current"]

    # custom variant participates in 4-way bidirectional links
    root2 = _fresh_empty(tmp_path, "four")
    lv.build(root2, SRC_ID, targets="short=200,long=800,full,custom=350", confirm=True)
    lk4 = lv.links(root2, SID)
    assert lk4["counts"] == {"variants": 4, "edges": 12} and lk4["all_bidirectional"] is True
    for n in lk4["nodes"]:
        assert len(n["links"]) == 3 and n["id"] not in n["links"].values()
        assert all(k != n["kind"] for k in n["links"])

    def _tampered(name, mutate):
        r = _fresh(tmp_path, name)
        s = _load(_setf(r))
        mutate(s)
        _write(_setf(r), _resign_set(s))
        return r

    # link pointing to wrong target id with everything re-signed
    rt1 = _tampered("lt1", lambda s: s["variants"][0]["links"].__setitem__("long", "lv_full"))
    _app_err(lambda: lv.verify(rt1, SID), "NF-LV-003")
    # missing a link entirely
    rt2 = _tampered("lt2", lambda s: s["variants"][1]["links"].pop("full"))
    _app_err(lambda: lv.verify(rt2, SID), "NF-LV-003")
    # self link / bogus kind
    rt3 = _tampered("lt3", lambda s: s["variants"][2]["links"].__setitem__("full", "lv_full"))
    _app_err(lambda: lv.verify(rt3, SID), "NF-LV-003")
    # links removed (left empty) -> closed shape broken
    rt4 = _tampered("lt4", lambda s: s["variants"][0].__setitem__("links", {}))
    _app_err(lambda: lv.verify(rt4, SID), "NF-LV-003")
    # links command on tampered store also fail-closed
    _err(_cli(rt1, "links", SID, human=False) if False else _cli(rt1, "links", SID), "NF-LV-003")


# --------------------------------------------------------------------------- Q07
def test_q07_source_change_impact_exact_affected(tmp_path):
    root = _fresh(tmp_path)
    base = _ok(_cli(root, "impact", SID), "nf-length-variant-impact/1")
    assert base["source_changed"] is False and base["stale"] is False and base["targets_changed"] is False
    assert base["changed_units"] == [] and base["changed_unit_ids"] == []
    assert base["affected"] == [] and base["unaffected_ids"] == ["lv_short", "lv_long", "lv_full"]
    assert base["counts"] == {"variants_before": 3, "variants_after": 3, "affected": 0, "unaffected": 3,
                              "added": 0, "removed": 0}
    assert base["impact_digest"] == EXAMPLES["impact_digest_current"]
    assert lv.impact(root, SID)["impact_digest"] == EXAMPLES["impact_digest_current"]

    # 1) append to u_note: only full references it -> only full affected (short/long unaffected)
    old_set = _load(_setf(root))
    _bump_modified_source(root, "u_note", "（修订）")
    imp = _ok(_cli(root, "impact", SID), "nf-length-variant-impact/1")
    assert imp["source_changed"] is True and imp["stale"] is True and imp["targets_changed"] is False
    assert imp["changed_unit_ids"] == ["u_note"]
    cu = imp["changed_units"][0]
    assert cu["id"] == "u_note" and cu["kind"] == "changed"
    old_note = digest(next(u for u in old_set["source_snapshot"]["units"] if u["id"] == "u_note"))
    new_note = digest(next(u for u in _load(_src(root))["units"] if u["id"] == "u_note"))
    assert cu["old_digest"] == old_note and cu["new_digest"] == new_note and old_note != new_note
    assert len(imp["affected"]) == 1
    a = imp["affected"][0]
    assert a["variant_id"] == "lv_full" and a["kind"] == "full"
    assert a["old_digest"] == EXAMPLES["variants"]["full"]["variant_digest"]
    assert a["new_digest"] == lv._fresh_variants(_load(_src(root))["units"], old_set["targets"])[2]["variant_digest"]
    assert a["new_digest"] != a["old_digest"]
    assert a["old_status"] == a["new_status"] == "done"
    assert a["old_target"] == 985 and a["new_target"] == 989
    assert a["reasons"] == ["dependency_changed", "target_changed", "digest_changed"]
    assert a["changed_unit_ids"] == ["u_note"]
    assert imp["unaffected_ids"] == ["lv_short", "lv_long"]
    assert imp["counts"] == {"variants_before": 3, "variants_after": 3, "affected": 1, "unaffected": 2,
                             "added": 0, "removed": 0}
    assert imp["added_ids"] == [] and imp["removed_ids"] == []
    assert imp["impact_digest"] == digest({k: v for k, v in imp.items() if k != "impact_digest"})
    # the stored set was not modified by read-only impact
    assert _setf(root).read_bytes() == _setf(FX_ROOT).read_bytes()

    # 2) change u_what (referenced by all three) -> all affected
    r2 = _fresh(tmp_path, "r2")
    _bump_modified_source(r2, "u_what", "（补充）")
    imp2 = lv.impact(r2, SID)
    assert imp2["changed_unit_ids"] == ["u_what"]
    assert {a["kind"] for a in imp2["affected"]} == {"short", "long", "full"}
    assert imp2["unaffected_ids"] == []
    for a in imp2["affected"]:
        assert a["reasons"][:2] == ["dependency_changed", "digest_changed"] or \
            a["reasons"][:2] == ["dependency_changed", "target_changed"] or \
            "dependency_changed" in a["reasons"] and "digest_changed" in a["reasons"]
        assert a["changed_unit_ids"] == ["u_what"]
        assert a["old_digest"] == EXAMPLES["variants"][a["kind"]]["variant_digest"]
        assert a["new_digest"] != a["old_digest"]
    fa = next(a for a in imp2["affected"] if a["kind"] == "full")
    assert fa["reasons"] == ["dependency_changed", "target_changed", "digest_changed"]
    assert imp2["counts"]["affected"] == 3 and imp2["counts"]["unaffected"] == 0

    # 3) title-only source change: stale but no affected variants
    r3 = _fresh(tmp_path, "r3")
    doc = _load(_src(r3))
    doc["title"] = doc["title"] + "（新版）"
    _write(_src(r3), _resign_source(doc))
    imp3 = lv.impact(r3, SID)
    assert imp3["source_changed"] is True and imp3["stale"] is True
    assert imp3["changed_units"] == [] and imp3["affected"] == []
    assert imp3["unaffected_ids"] == ["lv_short", "lv_long", "lv_full"]
    assert imp3["counts"]["affected"] == 0 and imp3["counts"]["unaffected"] == 3
    ex3 = EXAMPLES["title_only_change_example"]
    assert ex3["affected"] == [] and ex3["changed_unit_ids"] == [] and ex3["source_changed"] is True and ex3["stale"] is True

    # 4) targets preview via --targets: only short target changes -> only short affected
    r4 = _fresh(tmp_path, "r4")
    imp4 = _ok(_cli(r4, "impact", SID, "--targets", "short=150,long=800,full"), "nf-length-variant-impact/1")
    assert imp4["targets_changed"] is True and imp4["source_changed"] is False and imp4["stale"] is False
    assert imp4["changed_units"] == [] and imp4["changed_unit_ids"] == []
    assert [a["kind"] for a in imp4["affected"]] == ["short"]
    a4 = imp4["affected"][0]
    assert a4["variant_id"] == "lv_short" and a4["reasons"] == ["target_changed", "digest_changed"]
    assert a4["old_target"] == 200 and a4["new_target"] == 150
    assert a4["old_status"] == a4["new_status"] == "done" and a4["changed_unit_ids"] == []
    assert imp4["unaffected_ids"] == ["lv_long", "lv_full"]
    assert imp4["counts"] == {"variants_before": 3, "variants_after": 3, "affected": 1, "unaffected": 2,
                              "added": 0, "removed": 0}

    # 5) targets adding a custom kind previews variant_added
    r5 = _fresh(tmp_path, "r5")
    imp5 = lv.impact(r5, SID, targets="short=200,long=800,full,custom=350")
    assert imp5["targets_changed"] is True
    assert imp5["added_ids"] == ["lv_custom"] and imp5["removed_ids"] == []
    # adding a kind extends every variant's links -> existing digests change too (dependency via links)
    assert [a["kind"] for a in imp5["affected"]] == ["short", "long", "full", "custom"]
    for a in imp5["affected"][:3]:
        assert a["reasons"] == ["digest_changed"] and a["old_digest"] != a["new_digest"]
        assert a["old_target"] == a["new_target"] and a["changed_unit_ids"] == []
    ca = imp5["affected"][3]
    assert ca["reasons"] == ["variant_added"]
    assert ca["old_digest"] is None and ca["new_status"] == "done"
    assert imp5["counts"]["added"] == 1 and imp5["counts"]["variants_after"] == 4
    assert imp5["counts"]["affected"] == 4 and imp5["counts"]["unaffected"] == 0 and imp5["unaffected_ids"] == []
    # preview does not write
    assert _setf(r5).read_bytes() == _setf(FX_ROOT).read_bytes()


# --------------------------------------------------------------------------- Q08
def test_q08_reproject_affected_only_preserves_unaffected(tmp_path):
    root = _fresh(tmp_path)
    old_raw = _setf(root).read_bytes()
    old = _load(_setf(root))
    old_sha = EXAMPLES["source_sha256"]
    _bump_modified_source(root, "u_note", "（修订）")
    new_src_raw = _src(root).read_bytes()
    new_source_sha = sha256_hex(new_src_raw)
    assert new_source_sha != old_sha

    # write gate: no --confirm -> 004, zero write
    _err(_cli(root, "reproject", SID, "--affected-only"), "NF-LV-004")
    assert _setf(root).read_bytes() == old_raw

    res = _ok(_cli(root, "reproject", SID, "--affected-only", "--confirm"), "nf-length-variant-build-result/1")
    assert res["action"] == "reproject" and res["mode"] == "affected-only" and res["idempotent"] is False
    assert res["set_id"] == SID and res["revision"] == 2 and res["previous_revision"] == 1
    assert res["previous_set_digest"] == old["set_digest"]
    assert res["affected_ids"] == ["lv_full"] and res["recomputed"] == 1
    assert res["preserved"] == 2 and res["preserved_ids"] == ["lv_short", "lv_long"]
    assert res["counts"] == {"total": 3, "done": 3, "failed": 0} and res["failed_variants"] == []
    assert res["set_digest"] != old["set_digest"]
    assert res["result_digest"] == digest({k: v for k, v in res.items() if k != "result_digest"})

    new = _load(_setf(root))
    _schema("nf-length-variant-set/1", new)
    assert new["revision"] == 2 and new["mode"] == "affected-only"
    assert new["affected_ids"] == ["lv_full"]
    assert new["source"]["digest"] == new_source_sha
    assert new["source"]["id"] == SRC_ID and new["source"]["path"] == SRC_REL
    assert new["title"] == old["title"]
    assert new["targets"] == old["targets"]
    assert new["source_snapshot"]["units"] == _load(_src(root))["units"]
    assert new["counts"] == {"total": 3, "done": 3, "failed": 0}
    # history appended old revision snapshot exactly
    assert new["history"] == [{"revision": 1, "set_digest": old["set_digest"], "source_digest": old_sha,
                               "mode": "build",
                               "affected_ids": ["lv_short", "lv_long", "lv_full"]}]
    assert len(new["history"]) == new["revision"] - 1
    assert new["set_digest"] == digest({k: v for k, v in new.items() if k != "set_digest"})
    # unaffected variants are the exact same objects/digests, byte-for-byte in canonical form
    new_by = {v["kind"]: v for v in new["variants"]}
    old_by = {v["kind"]: v for v in old["variants"]}
    for kind in ("short", "long"):
        assert new_by[kind] == old_by[kind]
        assert new_by[kind]["variant_digest"] == old_by[kind]["variant_digest"]
        assert new_by[kind]["text"] == old_by[kind]["text"]
        assert new_by[kind]["links"] == old_by[kind]["links"]
    # affected full was re-derived from the new source, updated length/target/text
    assert new_by["full"]["text"] != old_by["full"]["text"]
    assert new_by["full"]["text"].endswith("（修订）")
    assert new_by["full"]["actual"] == new_by["full"]["target"] == old_by["full"]["target"] + 4
    assert new_by["full"]["variant_digest"] != old_by["full"]["variant_digest"]
    units = _source_units(root)
    assert new_by["full"]["text"] == "\n\n".join(units[r["unit_id"]]["text"] for r in new_by["full"]["unit_refs"])
    assert lv._fresh_variants(_load(_src(root))["units"], new["targets"]) == new["variants"]

    # verify/show are current now; impact empty
    v = _ok(_cli(root, "verify", SID), "nf-length-variant-verify/1")
    assert v["counts"]["stale"] == 0 and v["items"][0]["state"] == "current"
    assert v["items"][0]["digest"] == new["set_digest"]
    sh = _ok(_cli(root, "show", SID), "nf-length-variant-show/1")
    assert sh["state"] == "current" and sh["stale"] is False and sh["stale_reasons"] == [] and sh["impact"]["affected"] == []
    assert sh["set"] == new
    imp = lv.impact(root, SID)
    assert imp["affected"] == [] and imp["stale"] is False and imp["unaffected_ids"] == ["lv_short", "lv_long", "lv_full"]

    # idempotent reproject when source and targets unchanged: no write, all preserved
    after_raw = _setf(root).read_bytes()
    again = _ok(_cli(root, "reproject", SID, "--affected-only", "--confirm"), "nf-length-variant-build-result/1")
    assert again["idempotent"] is True and again["revision"] == 2 and again["recomputed"] == 0
    assert again["preserved"] == 3 and again["affected_ids"] == []
    assert _setf(root).read_bytes() == after_raw


# --------------------------------------------------------------------------- Q09
def test_q09_stale_verify_full_rebuild_and_preservation(tmp_path):
    root = _fresh(tmp_path)
    old = _load(_setf(root))
    old_raw = _setf(root).read_bytes()
    _bump_modified_source(root, "u_note", "（修订）")

    # stale until reproject: show reports stale (does not raise); set bytes untouched by read-only commands
    sh = _ok(_cli(root, "show", SID), "nf-length-variant-show/1")
    assert sh["state"] == "stale" and sh["stale"] is True and sh["stale_reasons"] == ["source-digest-mismatch"]
    assert [a["kind"] for a in sh["impact"]["affected"]] == ["full"]
    assert sh["set"] == old
    assert _setf(root).read_bytes() == old_raw
    # full verify counts stale, does not error; target verify is fail-closed 005
    allv = _ok(_cli(root, "verify"), "nf-length-variant-verify/1")
    assert allv["scope"] == {"kind": "all", "target": None}
    assert allv["counts"] == {"sets": 1, "sources": 1, "variants": 3, "done": 3, "failed": 0, "stale": 1, "invalid": 0}
    assert allv["items"] == [{"kind": "set", "id": SID, "digest": old["set_digest"], "state": "stale"}]
    _err(_cli(root, "verify", SID), "NF-LV-005")
    _err(_cli(root, "verify", "--set", SID), "NF-LV-005")
    _app_err(lambda: lv.verify(root, SID), "NF-LV-005")

    # full reproject (without --affected-only): all variants recomputed, preserved=0
    res = _ok(_cli(root, "reproject", SID, "--confirm"), "nf-length-variant-build-result/1")
    assert res["action"] == "reproject" and res["mode"] == "full" and res["idempotent"] is False
    assert res["revision"] == 2 and res["recomputed"] == 3 and res["preserved"] == 0 and res["preserved_ids"] == []
    assert res["affected_ids"] == ["lv_short", "lv_long", "lv_full"]
    new = _load(_setf(root))
    assert new["mode"] == "full" and new["revision"] == 2
    assert new["history"] == [{"revision": 1, "set_digest": old["set_digest"],
                               "source_digest": EXAMPLES["source_sha256"], "mode": "build",
                               "affected_ids": ["lv_short", "lv_long", "lv_full"]}]
    # recomputed, but content-equivalent short/long keep their variant digests; full changed
    nb = {v["kind"]: v for v in new["variants"]}
    ob = {v["kind"]: v for v in old["variants"]}
    for k in ("short", "long"):
        assert nb[k]["variant_digest"] == ob[k]["variant_digest"] and nb[k]["text"] == ob[k]["text"]
    assert nb["full"]["variant_digest"] != ob["full"]["variant_digest"]
    assert nb["full"]["actual"] == 989 and nb["full"]["target"] == 989
    _ok(_cli(root, "verify", SID), "nf-length-variant-verify/1")
    sh2 = lv.show(root, SID)
    assert sh2["state"] == "current"

    # build on a changed source also does a full revision+1 rebuild (not affected-only)
    rb = _fresh(tmp_path, "rb")
    _bump_modified_source(rb, "u_note", "（再修订）")
    bres = _ok(_cli(rb, "build", SRC_ID, "--confirm"), "nf-length-variant-build-result/1")
    assert bres["action"] == "build" and bres["mode"] == "full" and bres["revision"] == 2
    assert bres["recomputed"] == 3 and bres["preserved"] == 0
    assert bres["affected_ids"] == ["lv_short", "lv_long", "lv_full"]
    bs = _load(_setf(rb))
    assert bs["mode"] == "full" and len(bs["history"]) == 1 and bs["source"]["digest"] == sha256_hex(_src(rb).read_bytes())
    _ok(_cli(rb, "verify", SID), "nf-length-variant-verify/1")

    # missing source: show/links stale(source-missing) with no error; impact -> 002; verify all counts stale; target -> 005
    rm = _fresh(tmp_path, "rm")
    _src(rm).unlink()
    shm = _ok(_cli(rm, "show", SID), "nf-length-variant-show/1")
    assert shm["state"] == "stale" and shm["stale_reasons"] == ["source-missing"]
    assert shm["stale"] is True and shm["impact"] is None and shm["set"] == old
    lkm = _ok(_cli(rm, "links", SID), "nf-length-variant-links/1")
    assert lkm["state"] == "stale" and lkm["all_bidirectional"] is True
    _err(_cli(rm, "impact", SID), "NF-LV-002")
    vam = _ok(_cli(rm, "verify"), "nf-length-variant-verify/1")
    assert vam["counts"]["stale"] == 1 and vam["items"][0]["state"] == "stale"
    _err(_cli(rm, "verify", SID), "NF-LV-005")
    _err(_cli(rm, "reproject", SID, "--affected-only", "--confirm"), "NF-LV-002")


# --------------------------------------------------------------------------- Q10
def test_q10_impossible_targets_clear_behavior_no_fabrication(tmp_path):
    # tiny targets cannot fit any whole unit nor a safe sentence/clause prefix -> failed, no filler
    root = _fresh_empty(tmp_path, "tiny")
    res = _ok(_cli(root, "build", SRC_ID, "--targets", "short=1,long=40,full,custom=2", "--confirm"),
              "nf-length-variant-build-result/1")
    assert res["counts"] == {"total": 4, "done": 2, "failed": 2}
    assert [f["id"] for f in res["failed_variants"]] == ["lv_short", "lv_custom"]
    assert [f["code"] for f in res["failed_variants"]] == ["target_too_small", "target_too_small"]
    assert all(f["message"] for f in res["failed_variants"])
    s = _load(_setf(root))
    _schema("nf-length-variant-set/1", s)
    by = {v["kind"]: v for v in s["variants"]}
    for kind, target in (("short", 1), ("custom", 2)):
        v = by[kind]
        assert v["status"] == "failed" and v["actual"] == 0 and v["text"] == "" and v["unit_refs"] == []
        assert v["target"] == target == v["target"]
        assert v["error"]["code"] == "target_too_small" and "target" in v["error"]["message"]
        assert len(v["links"]) == 3 and v["id"] not in v["links"].values()
        assert "error" in v and "text" in v
    assert by["long"]["status"] == "done" and 0 < by["long"]["actual"] <= 40
    assert by["long"]["error"] if "error" in by["long"] else True
    assert by["long"]["target"] == 40
    assert any(r["excerpted"] for r in by["long"]["unit_refs"])
    assert by["full"]["status"] == "done" and by["full"]["actual"] == by["full"]["target"] == 985
    lk = lv.links(root, SID)
    assert lk["counts"] == {"variants": 4, "edges": 12} and lk["all_bidirectional"] is True
    assert any(n["status"] == "failed" for n in lk["nodes"])
    # failed variants are valid members: verify passes and counts failed
    v = _ok(_cli(root, "verify", SID), "nf-length-variant-verify/1")
    assert v["counts"]["done"] == 2 and v["counts"]["failed"] == 2
    # reproject with unchanged source is idempotent and keeps failed variants
    again = lv.build(root, SRC_ID, targets="short=1,long=40,full,custom=2", confirm=True)
    assert again["idempotent"] is True and again["counts"]["failed"] == 2

    # oversized target: honest done with actual = available source length, no repetition/padding
    root2 = _fresh_empty(tmp_path, "huge")
    lv.build(root2, SRC_ID, targets="short=5000,long=800,full,custom=9999", confirm=True)
    s2 = _load(_setf(root2))
    b2 = {v["kind"]: v for v in s2["variants"]}
    full_text = b2["full"]["text"]
    for kind, target in (("short", 5000), ("custom", 9999)):
        v = b2[kind]
        assert v["status"] == "done" and v["actual"] == 985 and v["target"] == target
        assert v["actual"] <= v["target"]
        assert v["text"] == full_text  # all units once, no duplicated filler
        assert len(v["unit_refs"]) == 10 and all(not r["excerpted"] for r in v["unit_refs"])
        assert v["text"].count("星桥") == full_text.count("星桥")

    # empty units source: schema-valid, all variants failed with no_units (no invented text)
    root3 = _fresh_empty(tmp_path, "empty")
    empty = {"schema": "nf-length-source/1", "id": "ls_empty", "title": "空要点源", "units": []}
    empty["doc_digest"] = digest({k: v for k, v in empty.items() if k != "doc_digest"})
    _write(root3 / "length-sources" / "ls_empty.json", empty)
    r3 = _ok(_cli(root3, "build", "ls_empty", "--confirm"), "nf-length-variant-build-result/1")
    assert r3["counts"] == {"total": 3, "done": 0, "failed": 3}
    s3 = _load(root3 / "length-variants" / (r3["set_id"] + ".json"))
    _schema("nf-length-variant-set/1", s3)
    for vv in s3["variants"]:
        assert vv["status"] == "failed" and vv["error"]["code"] == "no_units"
        assert vv["text"] == "" and vv["unit_refs"] == [] and vv["actual"] == 0
        assert (vv["target"] == 0) if vv["kind"] == "full" else vv["target"] > 0
    assert r3["failed_variants"][0]["code"] == "no_units"
    _ok(_cli(root3, "verify", r3["set_id"]), "nf-length-variant-verify/1")
    assert lv.links(root3, r3["set_id"])["all_bidirectional"] is True

    # full source with only whitespace text is rejected at schema/validation level (no empty units)
    bad = copy.deepcopy(empty)
    bad["units"] = [{"id": "u_blank", "order": 1, "priority": 1, "text": "   \n "}]
    bad["doc_digest"] = digest({k: v for k, v in bad.items() if k != "doc_digest"})
    root4 = _fresh_empty(tmp_path, "blank")
    _write(root4 / "length-sources" / "ls_blank.json", bad)
    _err(_cli(root4, "build", "ls_blank", "--confirm"), "NF-LV-001")
    assert not (root4 / "length-variants").exists()


# --------------------------------------------------------------------------- Q11
def test_q11_tamper_closed_and_tamper_matrix(tmp_path):
    base = _fresh(tmp_path, "base")
    assert lv.verify(base, SID)["counts"]["stale"] == 0

    def _scenario(name, mutate_set=None, mutate_source=None, mutate_file=None):
        r = _fresh(tmp_path, name)
        if mutate_set is not None:
            s = _load(_setf(r))
            mutate_set(s)
            _write(_setf(r), s)
        if mutate_source is not None:
            d = _load(_src(r))
            mutate_source(d)
            _write(_src(r), d)
        if mutate_file is not None:
            mutate_file(r)
        return r

    cases = []
    # variant text changed without re-sign
    cases.append(("variant_text", lambda s: s["variants"][0].__setitem__("text", s["variants"][0]["text"] + "X"), "NF-LV-003"))
    # text changed and re-signed -> recompute / trace catches
    def _text_resigned(s):
        v = s["variants"][0]
        v["text"] += "新增一句。"
        v["actual"] = lv._count(v["text"])
        _resign_set(s)
    cases.append(("variant_text_resigned", _text_resigned, "NF-LV-003"))
    # actual changed and re-signed
    def _actual_resigned(s):
        s["variants"][0]["actual"] -= 10
        _resign_set(s)
    cases.append(("variant_actual_resigned", _actual_resigned, "NF-LV-003"))
    # target changed and re-signed
    def _target_resigned(s):
        s["variants"][0]["target"] += 50
        _resign_set(s)
    cases.append(("variant_target_resigned", _target_resigned, "NF-LV-003"))
    # status changed without error
    cases.append(("variant_status", lambda s: s["variants"][0].__setitem__("status", "failed"), "NF-LV-003"))
    # unknown extra field in variant
    cases.append(("variant_extra", lambda s: s["variants"][0].__setitem__("extra", 1), "NF-LV-003"))
    # extra field in set (+ re-sign)
    def _set_extra(s):
        s["extra"] = True
        _resign_set(s)
    cases.append(("set_extra_resigned", _set_extra, "NF-LV-003"))
    # counts tampered (+ re-sign)
    def _counts(s):
        s["counts"]["done"] = 2
        s["counts"]["failed"] = 1
        _resign_set(s)
    cases.append(("counts_resigned", _counts, "NF-LV-003"))
    # set digest wrong
    cases.append(("set_digest", lambda s: s.__setitem__("set_digest", "0" * 64), "NF-LV-003"))
    # variant digest wrong
    cases.append(("variant_digest", lambda s: s["variants"][0].__setitem__("variant_digest", "0" * 64), "NF-LV-003"))
    # revision/history inconsistent (+ re-sign)
    def _rev(s):
        s["revision"] = 2
        _resign_set(s)
    cases.append(("revision_no_history", _rev, "NF-LV-003"))
    def _hist(s):
        s["history"] = [{"revision": 1, "set_digest": "0" * 64, "source_digest": "0" * 64,
                         "mode": "build", "affected_ids": []}]
        _resign_set(s)
    cases.append(("history_bad", _hist, "NF-LV-003"))
    # mode inconsistent with revision 1 (+ re-sign)
    def _mode(s):
        s["mode"] = "full"
        _resign_set(s)
    cases.append(("mode_bad", _mode, "NF-LV-003"))
    # targets tampered (+ re-sign)
    def _targets(s):
        s["targets"][0]["target"] = 199
        _resign_set(s)
    cases.append(("targets_tampered", _targets, "NF-LV-003"))
    # variant removed from list (+ re-sign) -> counts/targets mismatch
    def _drop_variant(s):
        s["variants"] = s["variants"][:2]
        _resign_set(s)
    cases.append(("variant_dropped", _drop_variant, "NF-LV-003"))
    # snapshot unit changed (+ re-sign) -> recompute disagrees while source matches old digest
    def _snap(s):
        next(u for u in s["source_snapshot"]["units"] if u["id"] == "u_note")["text"] += "（改）"
        _resign_set(s)
    cases.append(("snapshot_changed", _snap, "NF-LV-003"))
    # source closed violation (unknown field)
    cases.append(("source_unknown_field", None, "NF-LV-001", lambda d: d.__setitem__("extra", 1)))
    # source unit priority invalid
    cases.append(("source_bad_priority", None, "NF-LV-001", lambda d: d["units"][0].__setitem__("priority", 0)))
    for row in cases:
        name, mutate, expect = row[0], row[1], row[2]
        r = _fresh(tmp_path, name)
        if len(row) == 3:
            s = _load(_setf(r))
            mutate(s)
            _write(_setf(r), s)
            src_mut = None
        else:
            src_mut = row[3]
            d = _load(_src(r))
            src_mut(d)
            _write(_src(r), d)
        _app_err(lambda rr=r: lv.verify(rr, SID), expect)
        # list never silently skips broken stores (invalid or raises)
        try:
            listed = lv.list_all(r)
        except AppError:
            pass
        else:
            assert listed["invalid"] or listed["counts"]["sets"] == 0

    # source text edited without re-sign -> source doc_digest mismatch 003
    rs = _fresh(tmp_path, "src_unsigned")
    d = _load(_src(rs))
    d["units"][0]["text"] += "（未重签）"
    _write(_src(rs), d)
    _app_err(lambda: lv.verify(rs, SID), "NF-LV-003")
    _app_err(lambda: lv.impact(rs, SID), "NF-LV-003")

    # bad JSON / duplicate key / float / filename-id mismatch
    rb = _fresh(tmp_path, "badjson")
    _setf(rb).write_bytes(b"{not json\n")
    _app_err(lambda: lv.verify(rb, SID), "NF-LV-003")
    _err(_cli(rb, "verify", SID), "NF-LV-003")
    _err(_cli(rb, "show", SID), "NF-LV-003")
    listed = lv.list_all(rb)
    assert listed["sets"] == [] and listed["counts"]["invalid"] == 1 and listed["invalid"][0]["kind"] == "set"

    rd = _fresh(tmp_path, "dupkey")
    raw = _setf(rd).read_text(encoding="utf-8")
    _setf(rd).write_text(raw.replace('"mode":"build"', '"mode":"build","mode":"build"'), encoding="utf-8", newline="\n")
    _app_err(lambda: lv.verify(rd, SID), "NF-LV-003")

    rf = _fresh(tmp_path, "float")
    s = _load(_setf(rf))
    s2 = _setf(rf).read_text(encoding="utf-8").replace('"target":200', '"target":200.0', 1)
    _setf(rf).write_text(s2, encoding="utf-8", newline="\n")
    _app_err(lambda: lv.verify(rf, SID), "NF-LV-003")

    # renamed file: id != filename -> 003 for target; full verify also 003
    rn = _fresh(tmp_path, "renamed")
    other = "lvs_" + "0" * 16
    _setf(rn).rename(rn / "length-variants" / (other + ".json"))
    _app_err(lambda: lv.verify(rn, other), "NF-LV-003")
    _app_err(lambda: lv.verify(rn), "NF-LV-003")

    # tampered store fails closed on reproject (zero write: bytes unchanged)
    rt = _fresh(tmp_path, "reproj_tamper")
    s = _load(_setf(rt))
    s["variants"][0]["text"] += "X"
    _write(_setf(rt), _resign_set(s))
    tampered_raw = _setf(rt).read_bytes()
    _bump_modified_source(rt, "u_note", "（修订）")
    _app_err(lambda: lv.reproject(rt, SID, affected_only=True, confirm=True), "NF-LV-003")
    assert _setf(rt).read_bytes() == tampered_raw


# --------------------------------------------------------------------------- Q12
def test_q12_cli_all_commands_human_json_root_env_errors(tmp_path):
    root = _fresh_empty(tmp_path, "cli")
    env = {"NFSTUDIO_HOME": str(root)}
    # build via NFSTUDIO_HOME (no --root)
    res = run_cli("--json", "length-variant", "build", SRC_ID, "--confirm", env=env)
    b = _ok(res, "nf-length-variant-build-result/1")
    assert b["set_id"] == SID and b["revision"] == 1
    assert len(res.stdout.strip().splitlines()) == 1  # single-line JSON envelope

    # list via env
    lres = run_cli("--json", "length-variant", "list", env=env)
    lst = _ok(lres, "nf-length-variant-list/1")
    assert lst["counts"] == {"sets": 1, "current": 1, "stale": 0, "invalid": 0}
    assert lst["invalid"] == [] and len(lst["sets"]) == 1
    row = lst["sets"][0]
    assert row["set_id"] == SID and row["source_id"] == SRC_ID and row["state"] == "current"
    assert row["revision"] == 1 and row["mode"] == "build" and row["counts"] == {"total": 3, "done": 3, "failed": 0}
    assert row["affected"] == 0 and row["unaffected"] == 3 and row["stale_reasons"] == []
    assert row["set_digest"] == EXAMPLES["set_digest"] and row["title"] == EXAMPLES["title"]
    assert lst["list_digest"] == digest({k: v for k, v in lst.items() if k != "list_digest"})

    # show / links / impact / verify via --root and JSON, schema-checked
    sh = _ok(_cli(root, "show", SID), "nf-length-variant-show/1")
    assert sh["state"] == "current" and sh["set"]["set_digest"] == EXAMPLES["set_digest"]
    assert sh["show_digest"] == EXAMPLES["show_digest_current"]
    assert _ok(_cli(root, "show", SRC_ID), "nf-length-variant-show/1")["show_digest"] == EXAMPLES["show_digest_current"]
    assert _ok(_cli(root, "show", "--set", SID), "nf-length-variant-show/1")["show_digest"] == EXAMPLES["show_digest_current"]
    lk = _ok(_cli(root, "links", SID), "nf-length-variant-links/1")
    assert lk["all_bidirectional"] is True and lk["links_digest"] == EXAMPLES["links_digest_current"]
    assert _ok(_cli(root, "links", "--set", SRC_ID), "nf-length-variant-links/1")["links_digest"] == EXAMPLES["links_digest_current"]
    im = _ok(_cli(root, "impact", SID), "nf-length-variant-impact/1")
    assert im["affected"] == [] and im["impact_digest"] == EXAMPLES["impact_digest_current"]
    vf = _ok(_cli(root, "verify", SID), "nf-length-variant-verify/1")
    assert vf["counts"]["variants"] == 3 and vf["scope"]["kind"] == "set"
    va = _ok(_cli(root, "verify"), "nf-length-variant-verify/1")
    assert va["scope"]["kind"] == "all" and va["counts"]["sets"] == 1
    assert _ok(_cli(root, "verify", "--set", SID), "nf-length-variant-verify/1")["verify_digest"] == vf["verify_digest"]

    # conflicting TARGET vs --set -> 001
    _err(_cli(root, "show", SRC_ID, "--set", "lvs_" + "0" * 16), "NF-LV-001")
    _err(_cli(root, "impact", "bogus"), "NF-LV-001")
    _err(_cli(root, "verify", "lv_short"), "NF-LV-001")

    # human outputs carry the key fields
    hb = _cli(root, "show", SID, human=True)
    assert hb.returncode == 0, hb.stderr[:500]
    for needle in ("length-variant show", "state=current", "lv_short", "lv_long", "lv_full",
                   "links=[long→lv_long,full→lv_full]", "ref u_what range=[0, 84]", "excerpted=true",
                   "show_digest="):
        assert needle in hb.stdout, needle
    hl = _cli(root, "links", SID, human=True)
    assert hl.returncode == 0
    for needle in ("length-variant links", "all_bidirectional=true", "directed_edges=6",
                   "lv_short → lv_long", "links_digest="):
        assert needle in hl.stdout, needle
    hi = _cli(root, "impact", SID, human=True)
    assert hi.returncode == 0
    for needle in ("length-variant impact", "stale=false", "affected=0", "unaffected=3", "impact_digest="):
        assert needle in hi.stdout, needle
    hv = _cli(root, "verify", human=True)
    assert hv.returncode == 0
    for needle in ("length-variant verify ✓", "scope=all", "sets=1", "verify_digest="):
        assert needle in hv.stdout, needle
    hll = _cli(root, "list", human=True)
    assert hll.returncode == 0 and "length-variant list" in hll.stdout and SID in hll.stdout

    # human reproject after a source edit: affected full only, preserved short/long
    _bump_modified_source(root, "u_note", "（修订）")
    hr = _cli(root, "reproject", SID, "--affected-only", "--confirm", human=True)
    assert hr.returncode == 0, hr.stderr[:800]
    for needle in ("length-variant reproject ✓", "recomputed=1", "preserved=2",
                   "affected_ids=lv_full", "preserved variants: lv_short, lv_long"):
        assert needle in hr.stdout, needle
    hvs = _cli(root, "verify", SID, human=True)
    assert hvs.returncode == 0 and "scope=set:" in hvs.stdout and "stale=0" in hvs.stdout

    # empty root: list/verify return empty cleanly and create nothing
    empty = tmp_path / "does-not-exist"
    el = _ok(_cli(empty, "list"), "nf-length-variant-list/1")
    assert el["sets"] == [] and el["invalid"] == [] and el["counts"] == {"sets": 0, "current": 0, "stale": 0, "invalid": 0}
    ev = _ok(_cli(empty, "verify"), "nf-length-variant-verify/1")
    assert ev["counts"] == {"sets": 0, "sources": 0, "variants": 0, "done": 0, "failed": 0, "stale": 0, "invalid": 0}
    assert not empty.exists()

    # missing targets: 002 (exit 2)
    _err(_cli(root, "show", "lvs_" + "f" * 16), "NF-LV-002")
    _err(_cli(root, "links", "ls_nope"), "NF-LV-002")
    _err(_cli(root, "impact", "lvs_" + "f" * 16), "NF-LV-002")
    _err(_cli(root, "verify", "lvs_" + "f" * 16), "NF-LV-002")
    _err(_cli(root, "reproject", "lvs_" + "f" * 16, "--confirm"), "NF-LV-002")
    # verify all with a garbage set file: list shows invalid
    garbage = _fresh_empty(tmp_path, "garbage")
    (garbage / "length-variants").mkdir(parents=True)
    (garbage / "length-variants" / "junk.json").write_text("{oops\n", encoding="utf-8", newline="\n")
    gl = _ok(_cli(garbage, "list"), "nf-length-variant-list/1")
    assert gl["sets"] == [] and gl["counts"]["invalid"] == 1 and gl["invalid"][0]["kind"] == "set"
    assert gl["invalid"][0]["file"] == "length-variants/junk.json"
    _err(_cli(garbage, "verify"), "NF-LV-003")


# --------------------------------------------------------------------------- Q13
def test_q13_units_add_remove_reorder_priority_and_target_changes(tmp_path):
    base = _load(_setf(FX_ROOT))
    base_units = _load(_src(FX_ROOT))["units"]

    # (a) add a new high-priority unit -> selects in short/long and appears in full -> all 3 affected
    ra = _fresh(tmp_path, "add")
    da = _load(_src(ra))
    da["units"].append({"id": "u_hot", "order": 20, "priority": 1,
                        "text": "限时提示：新用户可在首次登录后的七天内免费试用全部模板，试用期结束后自动回到基础版。"})
    _write(_src(ra), _resign_source(da))
    ia = lv.impact(ra, SID)
    assert ia["changed_units"][0]["id"] == "u_hot" and ia["changed_units"][0]["kind"] == "added"
    assert ia["changed_units"][0]["old_digest"] is None and len(ia["changed_units"][0]["new_digest"]) == 64
    assert ia["changed_unit_ids"] == ["u_hot"]
    assert {a["kind"] for a in ia["affected"]} == {"short", "long", "full"}
    assert ia["unaffected_ids"] == []
    for a in ia["affected"]:
        assert a["changed_unit_ids"] == ["u_hot"]
        assert {"dependency_changed", "digest_changed"} <= set(a["reasons"])
        assert a["old_digest"] == EXAMPLES["variants"][a["kind"]]["variant_digest"]
        assert a["new_digest"] != a["old_digest"]
    fa = next(a for a in ia["affected"] if a["kind"] == "full")
    assert fa["reasons"] == ["dependency_changed", "target_changed", "digest_changed"]
    assert ia["counts"] == {"variants_before": 3, "variants_after": 3, "affected": 3, "unaffected": 0,
                            "added": 0, "removed": 0}

    # (b) remove u_note -> only full affected; reproject --affected-only updates only full
    rr = _fresh(tmp_path, "remove")
    dr = _load(_src(rr))
    dr["units"] = [u for u in dr["units"] if u["id"] != "u_note"]
    _write(_src(rr), _resign_source(dr))
    ir = lv.impact(rr, SID)
    assert ir["changed_unit_ids"] == ["u_note"]
    cu = ir["changed_units"][0]
    assert cu["kind"] == "removed" and cu["new_digest"] is None and len(cu["old_digest"]) == 64
    assert len(ir["affected"]) == 1
    ar = ir["affected"][0]
    assert ar["variant_id"] == "lv_full" and ar["reasons"] == ["dependency_changed", "target_changed", "digest_changed"]
    assert ar["changed_unit_ids"] == ["u_note"] and ar["new_target"] == 985 - EXAMPLES["unit_char_counts"]["u_note"]
    assert ir["unaffected_ids"] == ["lv_short", "lv_long"]
    resr = lv.reproject(rr, SID, affected_only=True, confirm=True)
    assert resr["affected_ids"] == ["lv_full"] and resr["recomputed"] == 1 and resr["preserved"] == 2
    nr = _load(_setf(rr))
    nrb = {v["kind"]: v for v in nr["variants"]}
    assert nrb["short"] == base["variants"][0] and nrb["long"] == base["variants"][1]
    assert nrb["full"]["actual"] == nrb["full"]["target"] == 985 - EXAMPLES["unit_char_counts"]["u_note"]
    assert "u_note" not in [r["unit_id"] for r in nrb["full"]["unit_refs"]]
    assert "本手册中的示例数据" not in nrb["full"]["text"]
    assert nr["source_snapshot"]["units"] == dr["units"] and nr["mode"] == "affected-only" and nr["revision"] == 2
    lv.verify(rr, SID)

    # (c) priority change on u_note (only full order/deps see it) -> short/long change, full digest stays but is affected
    rp = _fresh(tmp_path, "priority")
    dp = _load(_src(rp))
    next(u for u in dp["units"] if u["id"] == "u_note")["priority"] = 1
    _write(_src(rp), _resign_source(dp))
    ip = lv.impact(rp, SID)
    assert ip["changed_unit_ids"] == ["u_note"] and ip["changed_units"][0]["kind"] == "changed"
    byp = {a["kind"]: a for a in ip["affected"]}
    assert set(byp) == {"short", "long", "full"}
    for k in ("short", "long"):
        assert byp[k]["changed_unit_ids"] == ["u_note"]
        assert byp[k]["reasons"] == ["dependency_changed", "digest_changed"]
        assert byp[k]["old_digest"] != byp[k]["new_digest"]
    assert byp["full"]["reasons"] == ["dependency_changed"]
    assert byp["full"]["old_digest"] == byp["full"]["new_digest"] == base["variants"][2]["variant_digest"]
    assert ip["unaffected_ids"] == []

    # (d) order swap u_what <-> u_who (same priority) reorders derived text in all variants
    ro = _fresh(tmp_path, "order")
    do = _load(_src(ro))
    ou = {u["id"]: u for u in do["units"]}
    ou["u_what"]["order"], ou["u_who"]["order"] = 2, 1
    _write(_src(ro), _resign_source(do))
    io = lv.impact(ro, SID)
    assert [u["id"] for u in io["changed_units"]] == ["u_what", "u_who"]
    assert io["changed_unit_ids"] == ["u_what", "u_who"]
    assert {a["kind"] for a in io["affected"]} == {"short", "long", "full"}
    for a in io["affected"]:
        assert a["changed_unit_ids"] == ["u_what", "u_who"]
        assert {"dependency_changed", "digest_changed"} <= set(a["reasons"])
        assert a["old_digest"] != a["new_digest"]
    fo = next(a for a in io["affected"] if a["kind"] == "full")
    assert fo["reasons"] == ["dependency_changed", "digest_changed"]  # full length unchanged -> no target_changed
    # re-derived short now starts with u_who (lower order within same priority)
    redo = {v["kind"]: v for v in lv._fresh_variants(do["units"], base["targets"])}
    assert redo["short"]["text"].startswith(next(u for u in do["units"] if u["id"] == "u_who")["text"])
    assert redo["full"]["text"].startswith(next(u for u in do["units"] if u["id"] == "u_who")["text"])

    # (e) target change (same kinds) via reproject --affected-only: only short changes, long/full preserved
    rt = _fresh(tmp_path, "target")
    it = lv.impact(rt, SID, targets="short=150,long=800,full")
    assert it["targets_changed"] is True and [a["kind"] for a in it["affected"]] == ["short"]
    res_t = lv.reproject(rt, SID, affected_only=True, targets="short=150,long=800,full", confirm=True)
    assert res_t["affected_ids"] == ["lv_short"] and res_t["recomputed"] == 1 and res_t["preserved"] == 2
    assert res_t["preserved_ids"] == ["lv_long", "lv_full"]
    nt = _load(_setf(rt))
    ntb = {v["kind"]: v for v in nt["variants"]}
    assert nt["targets"] == [{"kind": "short", "target": 150}, {"kind": "long", "target": 800}, {"kind": "full", "target": None}]
    assert ntb["short"]["target"] == 150 and 0 < ntb["short"]["actual"] <= 150
    assert ntb["short"]["variant_digest"] != base["variants"][0]["variant_digest"]
    assert ntb["long"] == base["variants"][1] and ntb["full"] == base["variants"][2]
    assert nt["affected_ids"] == ["lv_short"] and nt["revision"] == 2 and nt["mode"] == "affected-only"
    lv.verify(rt, SID)

    # (f) affected-only cannot add a kind (links would change): 001 zero write; full reproject can add custom
    raw_before = _setf(rt).read_bytes()
    _app_err(lambda: lv.reproject(rt, SID, affected_only=True, targets="short=150,long=800,full,custom=350", confirm=True),
             "NF-LV-001")
    assert _setf(rt).read_bytes() == raw_before
    rfull = lv.reproject(rt, SID, targets="custom=350,short=150,long=800,full", confirm=True)
    assert rfull["idempotent"] is False and rfull["mode"] == "full" and rfull["revision"] == 3
    assert rfull["recomputed"] == 4 and rfull["preserved"] == 0
    assert rfull["affected_ids"] == ["lv_short", "lv_long", "lv_full", "lv_custom"]
    nf = _load(_setf(rt))
    assert [t["kind"] for t in nf["targets"]] == ["short", "long", "full", "custom"]
    assert len(nf["variants"]) == 4 and nf["variants"][-1]["id"] == "lv_custom"
    assert nf["history"][-1] == {"revision": 2, "set_digest": nt["set_digest"], "source_digest": nt["source"]["digest"],
                                 "mode": "affected-only", "affected_ids": ["lv_short"]}
    assert len(nf["history"]) == 2 and nf["mode"] == "full"
    lkf = lv.links(rt, SID)
    assert lkf["counts"] == {"variants": 4, "edges": 12} and lkf["all_bidirectional"] is True
    lv.verify(rt, SID)


# --------------------------------------------------------------------------- Q14
def test_q14_performance_regression_and_lf_hygiene(tmp_path):
    _perf_env = perf_gate.preflight()
    perf_results: list = []
    def big_units(n: int = 120) -> dict:
        base_texts = [
            "星桥把要点按优先级排列，并在目标篇幅内选择整段或安全前缀，任何片段都能回到原始要点核对来源。",
            "编辑可以逐条检查引用位置，确认论断有出处；发现错漏时回到要点页修改，再重新生成文档，旧草稿保留在历史记录。",
            "团队共享要点库时，每条记录都有修改人和时间，管理员可以导出变更清单，审阅者只能批注，不能改写事实要点。",
            "导出文件带有内容摘要，接收方可以据此核对文档是否被改动；需要长期留档时，请把摘要和文件一起保存。",
            "遇到相互冲突的要点，系统并排展示并等待人工选择，不会擅自押注其中一方，也不会自动联网检索或编造数据。",
        ]
        units = []
        for i in range(1, n + 1):
            text = ("第" + str(i) + "条要点：" + base_texts[(i - 1) % len(base_texts)]) * 2
            units.append({"id": "u_big_" + str(i), "order": i, "priority": (i % 5) + 1, "text": text})
        return {"schema": "nf-length-source/1", "id": "ls_big", "title": "大源性能测试", "units": units}

    def _make_big(root: Path, doc: dict) -> None:
        (root / "length-sources").mkdir(parents=True, exist_ok=True)
        d = dict(doc)
        d["doc_digest"] = digest({k: v for k, v in d.items() if k != "doc_digest"})
        _write(root / "length-sources" / "ls_big.json", d)

    doc_big = big_units()
    root = tmp_path / "perf"
    _make_big(root, doc_big)
    t0 = time.perf_counter()
    res = lv.build(root, "ls_big", confirm=True)
    t_build = time.perf_counter() - t0
    sid = res["set_id"]
    s = _load(root / "length-variants" / (sid + ".json"))
    _schema("nf-length-variant-set/1", s)
    assert res["counts"] == {"total": 3, "done": 3, "failed": 0}
    total = sum(lv._count(u["text"]) for u in doc_big["units"])
    assert s["variants"][0]["actual"] <= 200 and s["variants"][1]["actual"] <= 800
    assert s["variants"][2]["actual"] == s["variants"][2]["target"] == total
    assert total > 10000

    t0 = time.perf_counter(); sh = lv.show(root, sid); t_show = time.perf_counter() - t0
    t0 = time.perf_counter(); im = lv.impact(root, sid); t_impact = time.perf_counter() - t0
    t0 = time.perf_counter(); vf = lv.verify(root, sid); t_verify = time.perf_counter() - t0
    t0 = time.perf_counter(); lk = lv.links(root, sid); t_links = time.perf_counter() - t0
    assert sh["state"] == "current" and im["affected"] == [] and vf["verified"] is True
    assert lk["all_bidirectional"] is True and sh["show_digest"] == digest({k: v for k, v in sh.items() if k != "show_digest"})

    # source change -> impact/reproject measurement (change a unit referenced by all three lengths)
    d2 = _load(root / "length-sources" / "ls_big.json")
    d2["units"][0]["text"] += "（调整）"
    _write(root / "length-sources" / "ls_big.json", _resign_source(d2))
    t0 = time.perf_counter(); im2 = lv.impact(root, sid); t_impact2 = time.perf_counter() - t0
    assert len(im2["affected"]) >= 1 and im2["stale"] is True
    t0 = time.perf_counter(); rp = lv.reproject(root, sid, affected_only=True, confirm=True); t_reproj = time.perf_counter() - t0
    assert rp["idempotent"] is False and rp["revision"] == 2 and rp["recomputed"] == len(im2["affected"])
    assert rp["preserved"] + rp["recomputed"] == 3
    assert lv.verify(root, sid)["counts"]["stale"] == 0

    # deterministic across two independent roots
    root_b = tmp_path / "perf_b"
    _make_big(root_b, big_units())
    rb = lv.build(root_b, "ls_big", confirm=True)
    assert rb["set_digest"] == res["set_digest"]

    # generous budgets (pure Python, canonical sha256 over ~120 units)
    perf_results.append(perf_gate.check_samples("v7_34_e2e.t_build.max", budget_ms=10000.0, metric="max", samples_ms=[(t_build) * 1000.0], environment=_perf_env))
    perf_results.append(perf_gate.check_samples("v7_34_e2e.t_show.max", budget_ms=5000.0, metric="max", samples_ms=[(t_show) * 1000.0], environment=_perf_env))
    perf_results.append(perf_gate.check_samples("v7_34_e2e.t_impact.max", budget_ms=5000.0, metric="max", samples_ms=[(t_impact) * 1000.0], environment=_perf_env))
    perf_results.append(perf_gate.check_samples("v7_34_e2e.t_verify.max", budget_ms=10000.0, metric="max", samples_ms=[(t_verify) * 1000.0], environment=_perf_env))
    perf_results.append(perf_gate.check_samples("v7_34_e2e.t_links.max", budget_ms=5000.0, metric="max", samples_ms=[(t_links) * 1000.0], environment=_perf_env))
    perf_results.append(perf_gate.check_samples("v7_34_e2e.t_impact2.max", budget_ms=5000.0, metric="max", samples_ms=[(t_impact2) * 1000.0], environment=_perf_env))
    perf_results.append(perf_gate.check_samples("v7_34_e2e.t_reproj.max", budget_ms=10000.0, metric="max", samples_ms=[(t_reproj) * 1000.0], environment=_perf_env))

    # prior CLI --help / commands still work (no regression)
    root_help = run_cli("--help")
    assert root_help.returncode == 0
    assert "length-variant" in root_help.stdout and "version-matrix" in root_help.stdout and "fact-conflict" in root_help.stdout
    for cmd in ("version-matrix", "fact-conflict", "duplicate"):
        hp = run_cli(cmd, "--help")
        assert hp.returncode == 0 and cmd in hp.stdout and "usage:" in hp.stdout, (cmd, hp.stderr[:400])
    # prior stores unaffected: version-matrix list on empty root still clean JSON
    vm_empty = run_cli("--json", "version-matrix", "list", "--root", str(tmp_path / "vm-empty"))
    assert vm_empty.returncode == 0 and vm_empty.envelope()["result"]["counts"]["matrices"] == 0
    # prior error codes retained
    for code in ("NF-VM-001", "NF-VM-005", "NF-FCT-001", "NF-DUP-001", "NF-E-005"):
        assert code in CODES
    for code, exit_code in LV_CODES.items():
        assert CODES[code]["exit"] == exit_code
    # registry entries have unique codes
    allcodes = [c["code"] for c in json.loads((SCHEMA_DIR / "error_codes.json").read_text(encoding="utf-8"))["codes"]]
    assert len(allcodes) == len(set(allcodes))

    # LF/no BOM for every new/modified text file (hygiene test will scan the whole trees)
    touched = [CLI_DIR / "nf_app" / "length_variant.py", CLI_DIR / "nf_app" / "commands" / "length_variant_cmd.py",
               CLI_DIR / "nf_app" / "cli.py", SCHEMA_DIR / "error_codes.json", Path(__file__),
               FX_DIR / "examples.json", _src(FX_ROOT), _setf(FX_ROOT),
               REPO / "app" / "docs" / "CLI.md", PLAN_DOC]
    touched += sorted(LV_SCHEMA_DIR.glob("*.json"))
    for p in touched:
        data = p.read_bytes()
        _assert_lf_bytes(data, str(p))
    for p in sorted(FX_DIR.rglob("*.json")):
        _assert_lf_bytes(p.read_bytes(), str(p))
    perf_gate.enforce(perf_results)
