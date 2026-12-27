"""V7-26 引用重构（重命名/重编号）e2e（14 道）。

覆盖 S1–S5：closed schema 9 个 / fixtures / help / 错误码 NF-RF-001..005 / 文档 §88 + 方案 §10；
S2 预览：真实文档根 refactor-docs/*.json 结构化字段扫描（主题 ID / 章节号 / 术语三种 kind），
逐 path/pointer old→new、before/after digest、definition_refs、indexes、external[]、broken[]、summary、确定 plan_digest，只读零写；
S3 new 已存在（定义或引用）→ 冲突拒；external URL 只列不改；预先存在的断链也列出；正文 blocks[].text 永不盲改；
S4 apply 必须 --confirm + 具名 --by + 非空 --reason；tamper/stale 零写；全命中改写 old 残留 0、new 引用数一致、receipt/snapshot；
undo 一键恢复应用前内容树全部原始字节（含非 canonical 空白差异），receipt/plan/undo 保留，重复/已变更后 undo 拒；
S5 CLI preview|apply|show|list|undo|verify（--json/human/--root/stdin/错误信封）、确定性/性能/回归。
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
from nf_app import refactor as rf  # noqa: E402
from nf_app.canonical import canonical_bytes, digest, sha256_hex  # noqa: E402
from nf_app.errors import AppError  # noqa: E402
import perf_gate

PLAN_DOC = REPO / ".nf-logs" / "plans" / "2026-12-15_V7-26_REFERENCE_REFACTOR_TOP_BENCHMARK.md"
RF_SCHEMA_DIR = SCHEMA_DIR / "refactor"
FX_ROOT = REPO / "app" / "fixtures" / "refactor" / "root"
FX_PREVIEW = REPO / "app" / "fixtures" / "refactor" / "preview.json"
EXAMPLES = json.loads((REPO / "app" / "fixtures" / "refactor" / "examples.json").read_text(encoding="utf-8"))
EXPECTED = EXAMPLES["expected"]
RENAMES = EXAMPLES["renames"]
EXP = EXPECTED["renames"]
SCHEMA_FILES = sorted([
    "nf-refactor-doc.schema.json", "nf-refactor-plan.schema.json", "nf-refactor-receipt.schema.json",
    "nf-refactor-undo.schema.json", "nf-refactor-apply-result.schema.json", "nf-refactor-undo-result.schema.json",
    "nf-refactor-show.schema.json", "nf-refactor-list.schema.json", "nf-refactor-verify.schema.json",
])
RF_CODES = {"NF-RF-001": 1, "NF-RF-002": 2, "NF-RF-003": 3, "NF-RF-004": 1, "NF-RF-005": 3}
CODES = {c["code"]: c for c in json.loads((SCHEMA_DIR / "error_codes.json").read_text(encoding="utf-8"))["codes"]}
AT_A = EXAMPLES["at"]["apply"]
AT_U = EXAMPLES["at"]["undo"]
BY = EXAMPLES["by"]
REASON = EXAMPLES["reason"]
UBY = EXAMPLES["undo_by"]
UREASON = EXAMPLES["undo_reason"]
VALIDATORS: dict[str, Draft202012Validator] = {}


def _validator(name: str) -> Draft202012Validator:
    if name not in VALIDATORS:
        schema = json.loads((RF_SCHEMA_DIR / name).read_text(encoding="utf-8"))
        Draft202012Validator.check_schema(schema)
        VALIDATORS[name] = Draft202012Validator(schema)
    return VALIDATORS[name]


def _schema(name: str, obj) -> None:
    errs = sorted(_validator(name).iter_errors(obj), key=lambda e: list(e.path))
    assert not errs, (name, [e.message for e in errs[:6]], json.dumps(obj, ensure_ascii=False)[:800])


def _cli(root: Path, *args: str, human: bool = False, stdin: bytes | None = None):
    prefix = ("refactor", "--root", str(root)) if human else ("--json", "refactor", "--root", str(root))
    return run_cli(*prefix, *args, stdin=stdin)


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
    assert res.returncode == RF_CODES[code], (code, res.returncode, RF_CODES[code])
    return env


def _app_err(fn, code: str) -> AppError:
    with pytest.raises(AppError) as ei:
        fn()
    assert ei.value.code == code, (ei.value.code, ei.value.message)
    assert ei.value.message and ei.value.fix
    return ei.value


def _read(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def _write_json(path: Path, obj) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    return path


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _state(root: Path) -> dict:
    out: dict[str, str] = {}
    if not root.exists():
        return out
    for p in sorted(root.rglob("*")):
        rel = p.relative_to(root).as_posix()
        out[rel] = "<dir>" if p.is_dir() else _sha(p)
    return out


def _content(root: Path) -> dict:
    """refactor-docs 内容树（相对内容根路径 → 文件 sha256；含目录项忽略）。"""
    out: dict[str, str] = {}
    base = root / "refactor-docs"
    if not base.exists():
        return out
    for p in sorted(base.rglob("*")):
        if p.is_file():
            out[p.relative_to(base).as_posix()] = _sha(p)
    return out


def _copy_fixture(tmp_path: Path, name: str = "fx") -> Path:
    root = tmp_path / name
    shutil.copytree(FX_ROOT, root)
    return root


def _preview(root: Path, kind: str | None = None):
    r = RENAMES[kind or "id"]
    return rf.preview(root, kind or "id", r["old"], r["new"])


def _apply(root: Path, plan=None, *, at: str = AT_A, by: str = BY, reason: str = REASON) -> dict:
    if plan is None:
        plan = _preview(root)
    return rf.apply(root, plan, confirm=True, by=by, reason=reason, at=at)


def _swapped(*args, old, new):
    return [new if a == old else a for a in args]


# --------------------------------------------------------------------------- Q01

def test_q01_schema_fixture_help_error_codes_and_docs():
    files = sorted(p.name for p in RF_SCHEMA_DIR.glob("*.schema.json"))
    assert files == SCHEMA_FILES and len(files) == 9
    assert len(list(SCHEMA_DIR.glob("*.schema.json"))) == 383  # 子目录不改顶层计数
    for name in SCHEMA_FILES:
        schema = json.loads((RF_SCHEMA_DIR / name).read_text(encoding="utf-8"))
        assert schema["$schema"] == "https://json-schema.org/draft/2020-12/schema", name
        assert schema.get("additionalProperties") is False, name
        # 所有带 properties 的对象 schema 都 closed
        def walk(node):
            if isinstance(node, dict):
                if "properties" in node and node.get("type") == "object":
                    assert node.get("additionalProperties") is False, (name, node.get("title"))
                for v in node.values():
                    walk(v)
            elif isinstance(node, list):
                for v in node:
                    walk(v)
        walk(schema)
    # 文档夹具 closed + 有效
    before = _state(FX_ROOT)
    for fn in ("guide.json", "faq.json", "appendix.json"):
        doc = _read(FX_ROOT / "refactor-docs" / fn)
        _schema("nf-refactor-doc.schema.json", doc)
        assert (FX_ROOT / "refactor-docs" / fn).read_bytes() == canonical_bytes(doc)
    plan = _read(FX_PREVIEW)
    _schema("nf-refactor-plan.schema.json", plan)
    assert plan == _preview(FX_ROOT, "id") == _preview(FX_ROOT, "id")
    assert plan["id"] == EXPECTED["renames"]["id"]["plan_id"]
    assert plan["plan_digest"] == EXPECTED["renames"]["id"]["plan_digest"] == rf.plan_digest_of(plan)
    assert plan["plan_digest"] == digest({k: v for k, v in plan.items() if k not in ("id", "plan_digest")})
    assert plan["root_digest"] == EXPECTED["root_digest"]
    # 只读零写：verify / list / show（show 未 apply 的 rfp → 002）/ preview
    v = rf.verify(FX_ROOT)
    _schema("nf-refactor-verify.schema.json", v)
    assert v["verified"] is True and v["counts"] == {"docs": 3, "plans": 0, "receipts": 0, "undos": 0,
                                                    "applied": 0, "undone": 0}
    ls = rf.list_all(FX_ROOT)
    _schema("nf-refactor-list.schema.json", ls)
    assert ls["invalid"] == [] and ls["counts"] == {"docs": 3, "plans": 0, "receipts": 0, "undos": 0, "invalid": 0}
    assert {d["title"] for d in ls["docs"]} == {"发布指南", "FAQ", "附录"}
    _app_err(lambda: rf.show(FX_ROOT, plan["id"]), "NF-RF-002")
    assert _state(FX_ROOT) == before
    # help
    root_help = run_cli("refactor", "--help")
    assert root_help.returncode == 0 and "nf-refactor-plan/1" in root_help.stdout and "nf-refactor-doc/1" in root_help.stdout
    for sub in ("preview", "apply", "show", "list", "undo", "verify"):
        assert sub in root_help.stdout
        r = run_cli("refactor", sub, "--help")
        assert r.returncode == 0 and r.stdout.strip() and "Traceback" not in r.stderr, (sub, r.stderr[:500])
    # 错误码登记
    for code, exit_code in RF_CODES.items():
        assert code in CODES and CODES[code]["exit"] == exit_code and CODES[code]["severity"] == "error", code
        assert CODES[code]["message"] and CODES[code]["fix"]
    # 文档 §88 + 方案 §10
    cli_md = (REPO / "app" / "docs" / "CLI.md").read_text(encoding="utf-8")
    assert "## 88." in cli_md and "refactor" in cli_md and "nf-refactor-plan/1" in cli_md
    assert "NF-RF-005" in cli_md and "test_v7_26_e2e.py" in cli_md and "MCP/Studio 如实未做" in cli_md
    plan_md = PLAN_DOC.read_text(encoding="utf-8")
    assert "## 10." in plan_md and "V7-26" in plan_md and "task-94" in plan_md and "test_v7_26_e2e.py" in plan_md
    assert "refactor.py" in plan_md and "14" in plan_md


# --------------------------------------------------------------------------- Q02

def test_q02_rename_topic_id_scans_definition_xrefs_index_termrefs_see_also_external(tmp_path):
    root = _copy_fixture(tmp_path)
    before = _state(root)
    plan = _preview(root, "id")
    assert _state(root) == before  # 预览只读零写
    _schema("nf-refactor-plan.schema.json", plan)
    e = EXP["id"]
    assert plan["kind"] == "id" and plan["old"] == "sec-intro" and plan["new"] == "sec-overview"
    assert plan["id"] == e["plan_id"] and plan["plan_digest"] == e["plan_digest"]
    assert plan["root_digest"] == EXPECTED["root_digest"] == e["root_digest"]
    assert [t["path"] for t in plan["targets"]] == e["targets"] == ["refactor-docs/faq.json", "refactor-docs/guide.json"]
    assert plan["summary"] == e["summary"] == {"targets": 2, "occurrences": 8, "definition_refs": 1, "indexes": 1,
                                               "external": 2, "broken": 4}
    faq_t, guide_t = plan["targets"]
    assert [(o["pointer"], o["role"]) for o in faq_t["occurrences"]] == [
        ("$.xrefs[0].to", "xref"), ("$.topics[0].see_also[0]", "see_also")]
    assert [(o["pointer"], o["role"]) for o in guide_t["occurrences"]] == [
        ("$.topics[0].id", "definition"), ("$.xrefs[0].to", "xref"), ("$.xrefs[1].from", "xref"),
        ("$.index[0].topics[0]", "index_ref"), ("$.topics[1].see_also[0]", "see_also"),
        ("$.external_refs[0].from", "external_ref")]
    assert e["occurrence_pointers"]["refactor-docs/faq.json"] == [o["pointer"] for o in faq_t["occurrences"]]
    assert e["occurrence_pointers"]["refactor-docs/guide.json"] == [o["pointer"] for o in guide_t["occurrences"]]
    for t in plan["targets"]:
        src = root / t["path"]
        assert t["before_digest"] == sha256_hex(src.read_bytes()) == _sha(src)
        assert t["after_digest"] != t["before_digest"] and rf.HEX64_RE.fullmatch(t["after_digest"])
        assert len(t["occurrences"]) == e["target_occurrences"][t["path"]]
        for o in t["occurrences"]:
            assert o["old"] == o["before"] == "sec-intro"
            assert o["new"] == o["after"] == "sec-overview"
    assert plan["definition_refs"] == e["definition_refs"] == [
        {"path": "refactor-docs/guide.json", "pointer": "$.topics[0].id"}]
    assert plan["indexes"] == e["indexes"] == [
        {"path": "refactor-docs/guide.json", "pointer": "$.index[0].topics[0]", "before": "sec-intro",
         "after": "sec-overview"}]
    assert plan["summary"]["occurrences"] == sum(len(t["occurrences"]) for t in plan["targets"]) == 8
    # 没改任何文件；无关文档 appendix 不在 targets
    assert "refactor-docs/appendix.json" not in [t["path"] for t in plan["targets"]]
    assert _state(root) == before


# --------------------------------------------------------------------------- Q03

def test_q03_renumber_section_updates_section_refs_and_index_sections(tmp_path):
    root = _copy_fixture(tmp_path)
    before = _state(root)
    plan = _preview(root, "section")
    _schema("nf-refactor-plan.schema.json", plan)
    e = EXP["section"]
    assert plan["kind"] == "section" and plan["old"] == "1.1" and plan["new"] == "1.3"
    assert plan["plan_digest"] == e["plan_digest"] and plan["id"] == e["plan_id"]
    assert [t["path"] for t in plan["targets"]] == e["targets"] == ["refactor-docs/faq.json", "refactor-docs/guide.json"]
    assert plan["summary"] == e["summary"] == {"targets": 2, "occurrences": 5, "definition_refs": 1, "indexes": 2,
                                               "external": 2, "broken": 4}
    faq_t, guide_t = plan["targets"]
    assert [(o["pointer"], o["role"]) for o in faq_t["occurrences"]] == [
        ("$.section_refs[0].to", "section_ref"), ("$.index[0].sections[0]", "index_ref")]
    assert [(o["pointer"], o["role"]) for o in guide_t["occurrences"]] == [
        ("$.topics[0].section", "definition"), ("$.section_refs[0].to", "section_ref"),
        ("$.index[0].sections[0]", "index_ref")]
    assert plan["definition_refs"] == [{"path": "refactor-docs/guide.json", "pointer": "$.topics[0].section"}]
    assert len(plan["indexes"]) == 2 and all(x["before"] == "1.1" and x["after"] == "1.3" for x in plan["indexes"])
    # 章节号与主题 ID 语义分离：xrefs / see_also / termrefs.topic 不被当作章节号
    allptrs = [o["pointer"] for t in plan["targets"] for o in t["occurrences"]]
    assert not any(".xrefs" in p or "see_also" in p or "termrefs" in p for p in allptrs)
    assert _state(root) == before
    res = _apply(root, plan)
    _schema("nf-refactor-apply-result.schema.json", res)
    g = _read(root / "refactor-docs" / "guide.json")
    f = _read(root / "refactor-docs" / "faq.json")
    assert g["topics"][0]["section"] == "1.3" and g["topics"][1]["section"] == "1.2"
    assert g["section_refs"][0]["to"] == "1.3" and g["index"][0]["sections"][0] == "1.3"
    assert f["section_refs"][0]["to"] == "1.3" and f["index"][0]["sections"][0] == "1.3"
    assert f["topics"][1]["section"] == "2.2" and g["index"][1]["sections"] == ["1.2", "9.9"]
    assert g["topics"][0]["id"] == "sec-intro" and f["xrefs"][0]["to"] == "sec-intro"  # 不改 ID
    for doc in (g, f, _read(root / "refactor-docs" / "appendix.json")):
        assert rf._scan_doc(doc, "section", "1.1") == []
    assert rf.verify(root)["verified"] is True
    un = rf.undo(root, res["receipt_id"], confirm=True, by=UBY, reason=UREASON, at=AT_U)
    _schema("nf-refactor-undo-result.schema.json", un)
    assert _content(root) == {p: _sha(FX_ROOT / "refactor-docs" / p) for p in
                              ("guide.json", "faq.json", "appendix.json")}


# --------------------------------------------------------------------------- Q04

def test_q04_rename_term_updates_definitions_index_and_termrefs_never_prose(tmp_path):
    root = _copy_fixture(tmp_path)
    plan = _preview(root, "term")
    _schema("nf-refactor-plan.schema.json", plan)
    e = EXP["term"]
    assert plan["kind"] == "term" and plan["old"] == "知识库" and plan["new"] == "知识中枢"
    assert plan["plan_digest"] == e["plan_digest"] and plan["id"] == e["plan_id"]
    assert [t["path"] for t in plan["targets"]] == e["targets"] == [
        "refactor-docs/appendix.json", "refactor-docs/faq.json", "refactor-docs/guide.json"]
    assert plan["summary"] == e["summary"] == {"targets": 3, "occurrences": 6, "definition_refs": 1, "indexes": 2,
                                               "external": 2, "broken": 4}
    a, f, g = plan["targets"]
    assert [(o["pointer"], o["role"]) for o in a["occurrences"]] == [("$.termrefs[0].term", "termref")]
    assert [(o["pointer"], o["role"]) for o in f["occurrences"]] == [
        ("$.index[0].term", "index_term"), ("$.termrefs[0].term", "termref")]
    assert [(o["pointer"], o["role"]) for o in g["occurrences"]] == [
        ("$.terms[0].term", "definition"), ("$.index[0].term", "index_term"), ("$.termrefs[0].term", "termref")]
    assert plan["definition_refs"] == [{"path": "refactor-docs/guide.json", "pointer": "$.terms[0].term"}]
    assert [x["pointer"] for x in plan["indexes"]] == ["$.index[0].term", "$.index[0].term"]
    assert not any("blocks" in o["pointer"] for t in plan["targets"] for o in t["occurrences"])
    res = _apply(root, plan)
    assert res["occurrences"] == 6
    docs = {n: _read(root / "refactor-docs" / n) for n in ("guide.json", "faq.json", "appendix.json")}
    assert docs["guide.json"]["terms"][0]["term"] == "知识中枢"
    assert docs["guide.json"]["index"][0]["term"] == "知识中枢"
    assert docs["guide.json"]["termrefs"][0]["term"] == "知识中枢"
    assert docs["faq.json"]["index"][0]["term"] == "知识中枢"
    assert docs["faq.json"]["termrefs"][0]["term"] == "知识中枢"
    assert docs["appendix.json"]["termrefs"][0]["term"] == "知识中枢"
    # 正文永不盲改：三篇 blocks 中仍是旧术语（且没有新术语）
    for name, needle in (("guide.json", "本指南介绍 sec-intro 与术语“知识库”：正文不盲改。"),
                         ("faq.json", "知识库 旧称术语库；sec-intro 不变。"),
                         ("appendix.json", "附录提到 sec-install、1.2 与 知识库。")):
        texts = [b["text"] for t in docs[name]["topics"] for b in t["blocks"]]
        assert all("知识中枢" not in t for t in texts)
        assert any(needle in t or ("知识库" in t) for t in texts)
    assert docs["faq.json"]["termrefs"][1]["term"] == "未定义术语"  # broken 项不被改
    assert docs["guide.json"]["terms"] == [{"term": "知识中枢", "definition": "可检索的知识集合"}]
    for doc in docs.values():
        assert rf._scan_doc(doc, "term", "知识库") == []
    assert sum(len(rf._scan_doc(d, "term", "知识中枢")) for d in docs.values()) == 6
    assert rf.verify(root)["verified"] is True


# --------------------------------------------------------------------------- Q05

def test_q05_preview_exact_deterministic_roundtrip_and_zero_write(tmp_path):
    ra = _copy_fixture(tmp_path, "a")
    rb = _copy_fixture(tmp_path, "b")
    pa, pb = _preview(ra), _preview(rb)
    assert pa == pb == _read(FX_PREVIEW)
    assert pa["plan_digest"] == pb["plan_digest"] == rf.plan_digest_of(pa)
    assert pa["id"] == "rfp_" + pa["plan_digest"][:16]
    assert pa["plan_digest"] == digest({k: v for k, v in pa.items() if k not in ("id", "plan_digest")})
    # 与时间/root 路径无关
    time.sleep(0.01)
    assert _preview(ra)["plan_digest"] == pa["plan_digest"]
    # JSON 往返不改 digest（pretty 保存 → 读取 → apply 仍按对象摘要）
    saved = _write_json(tmp_path / "plan.json", pa)
    assert _read(saved) == pa
    assert rf.plan_digest_of(_read(saved)) == pa["plan_digest"]
    # 只读零写：preview/list/verify 不建目录不改文件
    before = _state(ra)
    _preview(ra)
    rf.list_all(ra)
    rf.verify(ra)
    assert _state(ra) == before
    # 空 root：只读命令零写且不建目录
    empty = tmp_path / "empty"
    _app_err(lambda: rf.preview(empty, "id", "a", "b"), "NF-RF-002")
    assert not empty.exists()
    ls = rf.list_all(empty)
    _schema("nf-refactor-list.schema.json", ls)
    assert ls["counts"] == {"docs": 0, "plans": 0, "receipts": 0, "undos": 0, "invalid": 0}
    assert ls["docs"] == [] and ls["plans"] == [] and ls["receipts"] == [] and ls["undos"] == [] and ls["invalid"] == []
    v = rf.verify(empty)
    _schema("nf-refactor-verify.schema.json", v)
    assert v["verified"] is True and v["counts"]["docs"] == 0
    assert not empty.exists()
    # 三种 kind 的 preview 摘要互不相同且确定
    digs = [rf.preview(ra, k, RENAMES[k]["old"], RENAMES[k]["new"])["plan_digest"] for k in ("id", "section", "term")]
    assert len(set(digs)) == 3 and [EXP[k]["plan_digest"] for k in ("id", "section", "term")] == digs
    # 每处 occurrence 精确 old/new/before/after，target after_digest 来自确定性 canonical 改写
    for k in ("id", "section", "term"):
        p = rf.preview(ra, k, RENAMES[k]["old"], RENAMES[k]["new"])
        for t in p["targets"]:
            doc = rf.loads_strict((ra / t["path"]).read_bytes())
            new_doc = copy.deepcopy(doc)
            for o in t["occurrences"]:
                assert o["old"] == p["old"] and o["new"] == p["new"] == o["after"] == o["new"]
                assert o["before"] == o["old"]
                rf._pointer_set(new_doc, o["pointer"], o["old"], o["new"])
            assert t["after_digest"] == sha256_hex(canonical_bytes(new_doc))


# --------------------------------------------------------------------------- Q06

def test_q06_collision_conflict_invalid_and_missing_old_zero_write(tmp_path):
    root = _copy_fixture(tmp_path)
    before = _state(root)

    def conflict(kind, old, new):
        e = _app_err(lambda: rf.preview(root, kind, old, new), "NF-RF-004")
        assert e.result["conflict"] is True and e.result["written"] is False
        assert _state(root) == before
        return e

    # new 已是定义 → 冲突
    conflict("id", "sec-intro", "sec-install")
    conflict("section", "1.1", "1.2")
    conflict("term", "知识库", "引用重构")
    # new 已被引用（断链/未定义引用）→ 也冲突，避免静默合并两个身份
    conflict("id", "sec-intro", "sec-dangling")
    conflict("id", "sec-intro", "sec-missing")
    conflict("section", "1.1", "9.9")
    conflict("term", "知识库", "未定义术语")
    # new 为 index 用到的术语但未在 terms 定义 → 冲突
    conflict("term", "知识库", "章节参考")
    # old 无定义 → 002
    for kind, old, new in (("id", "sec-nope", "sec-x"), ("id", "sec-dangling", "sec-x"),
                           ("section", "7.7", "7.8"), ("term", "不存在术语", "新术语")):
        e = _app_err(lambda k=kind, o=old, n=new: rf.preview(root, k, o, n), "NF-RF-002")
        assert e.result["written"] is False
        assert _state(root) == before
    # 非法 kind / old / new / 相同 → 001
    bads = [("chapter", "sec-intro", "sec-x"), ("id", "Sec-Intro", "sec-x"), ("id", "sec-intro", "Sec X"),
            ("id", "sec-intro", ""), ("section", "1.1", "1.a"), ("section", "1.1", "01.2"),
            ("term", "知识库", " "), ("term", "知识库", "知识库"), ("term", "", "x"), (None, "a", "b"),
            ("id", "sec-intro", "sec-intro")]
    for kind, old, new in bads:
        _app_err(lambda k=kind, o=old, n=new: rf.preview(root, k, o, n), "NF-RF-001")
        assert _state(root) == before
    # 冲突时也不会产生任何 plan/receipt 文件
    assert not (root / "refactor-plans").exists() and not (root / "refactor-receipts").exists()
    # apply 现场复算同样冲突/缺 old → 004/002 零写（confirm/by/reason 齐全）
    _app_err(lambda: rf.apply(root, kind="id", old="sec-intro", new="sec-install", confirm=True, by=BY,
                              reason=REASON, at=AT_A), "NF-RF-004")
    _app_err(lambda: rf.apply(root, kind="id", old="sec-nope", new="sec-x", confirm=True, by=BY,
                              reason=REASON, at=AT_A), "NF-RF-002")
    assert _state(root) == before


# --------------------------------------------------------------------------- Q07

def test_q07_external_and_preexisting_broken_listed_and_never_modified(tmp_path):
    root = _copy_fixture(tmp_path)
    plan = _preview(root, "id")
    _schema("nf-refactor-plan.schema.json", plan)
    assert plan["external"] == EXP["id"]["external"] == [
        {"path": "refactor-docs/faq.json", "pointer": "$.external_refs[0]", "from": "sec-faq",
         "url": "http://example.org/docs#faq"},
        {"path": "refactor-docs/guide.json", "pointer": "$.external_refs[0]", "from": "sec-intro",
         "url": "https://example.com/spec"}]
    assert plan["broken"] == EXP["id"]["broken"] == [
        {"path": "refactor-docs/faq.json", "pointer": "$.termrefs[1].term", "kind": "termref",
         "from": "sec-terms", "target": "未定义术语"},
        {"path": "refactor-docs/guide.json", "pointer": "$.index[1].sections[1]", "kind": "index_ref",
         "from": "安装", "target": "9.9"},
        {"path": "refactor-docs/guide.json", "pointer": "$.topics[0].see_also[1]", "kind": "see_also",
         "from": "sec-intro", "target": "sec-missing"},
        {"path": "refactor-docs/guide.json", "pointer": "$.xrefs[1].to", "kind": "xref",
         "from": "sec-intro", "target": "sec-dangling"}]
    assert plan["summary"]["external"] == 2 and plan["summary"]["broken"] == 4
    assert plan["external"] == rf.preview(root, "section", "1.1", "1.3")["external"]
    assert plan["broken"] == rf.preview(root, "term", "知识库", "知识中枢")["broken"]
    # 被 external/broken 点名的字段不在任何 target occurrences（不改外链/不改断链）
    hit = {o["pointer"] for t in plan["targets"] for o in t["occurrences"]}
    assert all(e["pointer"] not in hit for e in plan["external"])
    assert all(b["pointer"] not in hit for b in plan["broken"])
    # 断链/外链不阻止 apply（显式列出即可）
    res = _apply(root, plan)
    _schema("nf-refactor-apply-result.schema.json", res)
    g = _read(root / "refactor-docs" / "guide.json")
    f = _read(root / "refactor-docs" / "faq.json")
    assert g["external_refs"] == [{"from": "sec-overview", "url": "https://example.com/spec"}]  # URL 不改；from 随 ID 改
    assert f["external_refs"] == [{"from": "sec-faq", "url": "http://example.org/docs#faq"}]
    assert g["xrefs"][1]["to"] == "sec-dangling" and g["topics"][0]["see_also"][1] == "sec-missing"
    assert g["index"][1]["sections"] == ["1.2", "9.9"]
    assert f["termrefs"][1]["term"] == "未定义术语"
    # apply 后重新预览（换另一个旧→新）仍列出这些 external/broken
    # （选 section 重编号，不与已改 id 冲突；先确认 external 列表仍在）
    p2 = rf.preview(root, "section", "1.2", "1.4")
    assert p2["external"] == [{"path": "refactor-docs/faq.json", "pointer": "$.external_refs[0]", "from": "sec-faq",
                               "url": "http://example.org/docs#faq"},
                              {"path": "refactor-docs/guide.json", "pointer": "$.external_refs[0]",
                               "from": "sec-overview", "url": "https://example.com/spec"}]
    assert len(p2["broken"]) == 4
    assert rf.verify(root)["verified"] is True


# --------------------------------------------------------------------------- Q08

def test_q08_apply_gates_tampered_plan_and_stale_source_zero_write(tmp_path):
    root = _copy_fixture(tmp_path)
    plan = _preview(root)
    before = _state(root)

    def reject_004(**kw):
        args = dict(confirm=True, by=BY, reason=REASON, at=AT_A)
        args.update(kw)
        e = _app_err(lambda: rf.apply(root, plan, **args), "NF-RF-004")
        assert _state(root) == before
        return e

    # 缺 confirm / by / 空 reason
    reject_004(confirm=False)
    reject_004(by=None)
    reject_004(by="")
    reject_004(reason=None)
    reject_004(reason="")
    # 格式非法 → 001
    for kw in ({"by": "a\nb"}, {"by": "x" * 81}, {"reason": " " * 3}, {"reason": "x" * 301},
               {"at": "2026-12-19 04:40:00"}, {"at": "not-a-time"}, {"at": "2026-13-99T00:00:00Z"}):
        args = dict(confirm=True, by=BY, reason=REASON, at=AT_A)
        args.update(kw)
        _app_err(lambda a=args: rf.apply(root, plan, **a), "NF-RF-001")
        assert _state(root) == before

    # plan 结构非法 → 001
    for bad in ("not-a-plan", 123, [], {"schema": "nf-refactor-plan/1"},
                {**plan, "extra": 1}, {**plan, "targets": "nope"}):
        _app_err(lambda b=bad: rf.apply(root, b, confirm=True, by=BY, reason=REASON, at=AT_A), "NF-RF-001")
        assert _state(root) == before
    # 不给 plan 也不给 kind/old/new → 001
    _app_err(lambda: rf.apply(root, None, confirm=True, by=BY, reason=REASON, at=AT_A), "NF-RF-001")
    assert _state(root) == before

    # 篡改 plan（不重算摘要）→ 005 零写
    tams = []
    t1 = copy.deepcopy(plan); t1["new"] = "sec-other"; tams.append(t1)
    t2 = copy.deepcopy(plan); t2["old"] = "sec-faq"; tams.append(t2)
    t3 = copy.deepcopy(plan); t3["targets"][0]["occurrences"][0]["new"] = "sec-z"; tams.append(t3)
    t4 = copy.deepcopy(plan); t4["targets"][0]["after_digest"] = "0" * 64; tams.append(t4)
    t5 = copy.deepcopy(plan); t5["targets"] = t5["targets"][:1]; tams.append(t5)
    t6 = copy.deepcopy(plan); t6["summary"]["occurrences"] = 1; tams.append(t6)
    t7 = copy.deepcopy(plan); t7["root_digest"] = "1" * 64; tams.append(t7)
    t8 = copy.deepcopy(plan); t8["external"] = []; tams.append(t8)
    t9 = copy.deepcopy(plan); t9["plan_digest"] = "2" * 64; tams.append(t9)
    for t in tams:
        _app_err(lambda x=t: rf.apply(root, x, confirm=True, by=BY, reason=REASON, at=AT_A), "NF-RF-005")
        assert _state(root) == before
    # 自己重算摘要与 id 的重签 plan（摘要自洽但不等于当前源复算）→ 005 零写
    resigned = copy.deepcopy(plan)
    resigned["new"] = "sec-other"
    pd = rf.plan_digest_of(resigned)
    resigned["plan_digest"] = pd
    resigned["id"] = "rfp_" + pd[:16]
    _app_err(lambda: rf.apply(root, resigned, confirm=True, by=BY, reason=REASON, at=AT_A), "NF-RF-005")
    assert _state(root) == before

    # plan_digest 作为 --plan：当前复算不一致 → 003 stale 零写
    e = _app_err(lambda: rf.apply(root, "0" * 64, kind="id", old="sec-intro", new="sec-overview", confirm=True,
                                  by=BY, reason=REASON, at=AT_A), "NF-RF-003")
    assert e.result["stale"] is True and e.result["written"] is False
    assert _state(root) == before

    # stale：preview 后源文档被改（另一篇不相关文档）→ 003 零写
    appendix = root / "refactor-docs" / "appendix.json"
    d = _read(appendix)
    d["title"] = "附录（preview 之后被改）"
    appendix.write_bytes(canonical_bytes(d))
    after_edit = _state(root)
    e = _app_err(lambda: rf.apply(root, plan, confirm=True, by=BY, reason=REASON, at=AT_A), "NF-RF-003")
    assert e.result["stale"] is True and e.result["written"] is False
    assert e.result["current_root_digest"] == rf._docs_root_digest(rf._json_docs(rf._content_bytes(root)))
    assert _state(root) == after_edit
    e = _app_err(lambda: rf.apply(root, plan["plan_digest"], kind="id", old="sec-intro", new="sec-overview",
                                   confirm=True, by=BY, reason=REASON, at=AT_A), "NF-RF-003")
    assert e.result["stale"] is True
    assert _state(root) == after_edit
    # 当前重新 preview 是新摘要，可以 apply 成功
    fresh = _preview(root)
    assert fresh["plan_digest"] != plan["plan_digest"]
    ok = _apply(root, fresh)
    _schema("nf-refactor-apply-result.schema.json", ok)
    assert ok["receipt"]["plan_digest"] == fresh["plan_digest"]


# --------------------------------------------------------------------------- Q09

def test_q09_apply_all_hits_no_residual_receipt_snapshot_and_repeat_refused(tmp_path):
    root = _copy_fixture(tmp_path)
    pre = _content(root)
    plan = _preview(root)
    e = EXP["id"]
    res = _apply(root, plan)
    _schema("nf-refactor-apply-result.schema.json", res)
    _schema("nf-refactor-receipt.schema.json", res["receipt"])
    r = res["receipt"]
    assert res["written"] is True and res["already"] is False and res["applied"] is True
    assert res["receipt_id"] == r["id"] == e["receipt_id"]
    assert res["receipt_digest"] == r["receipt_digest"] == rf.receipt_digest_of(r) == e["receipt_digest"]
    assert res["result_digest"] == r["result_digest"] == e["result_digest"]
    assert res["result_tree_digest"] == r["result_tree_digest"] == e["result_tree_digest"]
    assert res["receipt_path"] == e["receipt_path"] == "refactor-receipts/" + r["id"] + ".json"
    assert res["plan_path"] == e["plan_path"] == "refactor-plans/" + plan["id"] + ".json"
    assert res["occurrences"] == 8 and r["occurrences"] == 8
    assert r["by"] == BY and r["at"] == AT_A and r["reason"] == REASON
    assert r["kind"] == "id" and r["old"] == "sec-intro" and r["new"] == "sec-overview"
    assert r["plan_id"] == plan["id"] and r["plan_digest"] == plan["plan_digest"] == e["plan_digest"]
    assert r["root_digest"] == plan["root_digest"]
    assert r["targets"] == res["targets"] == [
        {"path": t["path"], "before_digest": t["before_digest"], "after_digest": t["after_digest"],
         "occurrences": len(t["occurrences"])} for t in plan["targets"]]
    # 磁盘字节：存档 plan canonical、receipt canonical
    assert (root / "refactor-plans" / (plan["id"] + ".json")).read_bytes() == canonical_bytes(plan)
    assert (root / "refactor-receipts" / (r["id"] + ".json")).read_bytes() == canonical_bytes(r)
    # snapshot：pre_state 解码 == 应用前全部内容文件精确字节；post_state == 当前
    import base64
    pre_decoded = {f["path"]: base64.b64decode(f["content_b64"]) for f in r["pre_state"]["files"]}
    for rel, raw in pre_decoded.items():
        assert sha256_hex(raw) == pre[rel.split("refactor-docs/", 1)[1]]
    assert r["pre_state"]["tree_digest"] == digest({"schema": "nf-refactor-tree/1",
        "files": [{"path": f["path"], "sha256": f["sha256"]} for f in r["pre_state"]["files"]]})
    assert r["post_state"]["tree_digest"] == r["result_tree_digest"]
    for f in r["post_state"]["files"]:
        assert sha256_hex((root / f["path"]).read_bytes()) == f["sha256"]
    # 目标全部命中改写；无关文档字节不变
    after = _content(root)
    assert after["appendix.json"] == pre["appendix.json"]
    for t in plan["targets"]:
        assert sha256_hex((root / t["path"]).read_bytes()) == t["after_digest"]
    g = _read(root / "refactor-docs" / "guide.json")
    f_ = _read(root / "refactor-docs" / "faq.json")
    assert g["topics"][0]["id"] == "sec-overview"
    assert g["topics"][1]["see_also"][0] == "sec-overview"
    assert g["xrefs"][0]["to"] == "sec-overview" and g["xrefs"][1]["from"] == "sec-overview"
    assert g["index"][0]["topics"][0] == "sec-overview"
    assert g["external_refs"][0]["from"] == "sec-overview" and g["external_refs"][0]["url"] == "https://example.com/spec"
    assert f_["topics"][0]["see_also"][0] == "sec-overview" and f_["xrefs"][0]["to"] == "sec-overview"
    # 正文不盲改：文字里仍出现旧 ID（它属于 prose）
    assert "sec-intro" in g["topics"][0]["blocks"][0]["text"]
    # 结构面 old 残留为 0；new 引用数 == 计划命中数（无漏改/无多改）
    for doc in (g, f_, _read(root / "refactor-docs" / "appendix.json")):
        assert rf._scan_doc(doc, "id", "sec-intro") == []
    assert sum(len(rf._scan_doc(d, "id", "sec-overview")) for d in (g, f_, _read(root / "refactor-docs" / "appendix.json"))) == 8
    # 断链/外链原样
    assert g["xrefs"][1]["to"] == "sec-dangling" and g["topics"][0]["see_also"][1] == "sec-missing"
    assert g["index"][1]["sections"] == ["1.2", "9.9"] and f_["termrefs"][1]["term"] == "未定义术语"
    # verify 通过 applied=1
    v = rf.verify(root)
    _schema("nf-refactor-verify.schema.json", v)
    assert v["verified"] is True and v["counts"] == {"docs": 3, "plans": 1, "receipts": 1, "undos": 0,
                                                    "applied": 1, "undone": 0}
    # 重复 apply（同一 plan）→ 003 零写 already_applied
    after_state = _state(root)
    e2 = _app_err(lambda: rf.apply(root, plan, confirm=True, by=BY, reason=REASON, at=AT_A), "NF-RF-003")
    assert e2.result.get("already_applied") is True and e2.result["written"] is False
    assert _state(root) == after_state
    # 旧已不存在：现场复算 → 002 零写
    _app_err(lambda: rf.apply(root, kind="id", old="sec-intro", new="sec-overview", confirm=True, by=BY,
                              reason=REASON, at=AT_A), "NF-RF-002")
    assert _state(root) == after_state
    # 确定性：两副本同参数 → 所有文件字节一致（含 plan/receipt）
    root2 = _copy_fixture(tmp_path, "b")
    res2 = _apply(root2, _preview(root2))
    assert res2["receipt_digest"] == res["receipt_digest"]
    assert _state(root2) == _state(root)


# --------------------------------------------------------------------------- Q10

def test_q10_undo_restores_exact_pre_apply_bytes_keeps_receipt_history_and_refuses(tmp_path):
    root = _copy_fixture(tmp_path)
    pre = _content(root)
    plan = _preview(root)
    res = _apply(root, plan)
    assert _content(root) != pre
    u = rf.undo(root, res["receipt_id"], confirm=True, by=UBY, reason=UREASON, at=AT_U)
    _schema("nf-refactor-undo-result.schema.json", u)
    _schema("nf-refactor-undo.schema.json", u["undo"])
    assert u["written"] is True and u["restored"] is True
    assert u["restored_tree_digest"] == res["receipt"]["pre_state"]["tree_digest"]
    assert u["undone_tree_digest"] == res["receipt"]["post_state"]["tree_digest"]
    assert u["restored_files"] == 3 and u["undo_id"] == EXP["id"]["undo_id"]
    assert u["undo_digest"] == u["undo"]["undo_digest"] == rf.undo_digest_of(u["undo"]) == EXP["id"]["undo_digest"]
    assert u["undo_path"] == "refactor-undos/" + res["receipt_id"] + ".json"
    assert _content(root) == pre  # 内容树全部文件字节精确恢复（sha256 一致）
    # receipt / plan / undo 记录保留可追；undo 记录 canonical
    assert (root / "refactor-receipts" / (res["receipt_id"] + ".json")).read_bytes() == canonical_bytes(res["receipt"])
    assert (root / "refactor-plans" / (plan["id"] + ".json")).read_bytes() == canonical_bytes(plan)
    assert (root / "refactor-undos" / (res["receipt_id"] + ".json")).read_bytes() == canonical_bytes(u["undo"])
    v = rf.verify(root)
    assert v["verified"] is True and v["counts"] == {"docs": 3, "plans": 1, "receipts": 1, "undos": 1,
                                                    "applied": 0, "undone": 1}
    sh = rf.show(root, res["receipt_id"])
    _schema("nf-refactor-show.schema.json", sh)
    assert sh["status"] == "undone" and sh["plan"] == plan and sh["receipt"] == res["receipt"] and sh["undo"] == u["undo"]
    shp = rf.show(root, plan["id"])
    assert shp["status"] == "undone" and shp["plan"] == plan and shp["receipt"] == res["receipt"]
    ls = rf.list_all(root)
    assert ls["counts"] == {"docs": 3, "plans": 1, "receipts": 1, "undos": 1, "invalid": 0}
    assert ls["receipts"][0]["status"] == "undone" and ls["undos"][0]["id"] == u["undo_id"]
    # 重复 undo → 003 零写
    before = _state(root)
    e = _app_err(lambda: rf.undo(root, res["receipt_id"], confirm=True, by=UBY, reason=UREASON, at=AT_U), "NF-RF-003")
    assert e.result.get("already_undone") is True
    assert _state(root) == before

    # 缺 confirm → 004 零写；之后带 confirm 成功；用 plan id 也能 undo
    rx = _copy_fixture(tmp_path, "x")
    resx = _apply(rx, _preview(rx))
    bx = _state(rx)
    _app_err(lambda: rf.undo(rx, resx["receipt_id"], confirm=False, by=UBY, reason=UREASON, at=AT_U), "NF-RF-004")
    assert _state(rx) == bx
    ux = rf.undo(rx, resx["receipt_id"], confirm=True, by=UBY, reason=UREASON, at=AT_U)
    assert ux["undo_id"] == u["undo_id"] and _content(rx) == pre
    rz = _copy_fixture(tmp_path, "z")
    resz = _apply(rz, _preview(rz))
    uz = rf.undo(rz, resz["receipt"]["plan_id"], confirm=True, by=UBY, reason=UREASON, at=AT_U)
    assert uz["receipt_id"] == resz["receipt_id"] and _content(rz) == pre

    # 应用后又被改动 → undo 003 stale 零写（保留改动现场）
    ry = _copy_fixture(tmp_path, "y")
    resy = _apply(ry, _preview(ry))
    ap = ry / "refactor-docs" / "appendix.json"
    d = _read(ap)
    d["title"] = "apply 之后又被改"
    ap.write_bytes(canonical_bytes(d))
    by_ = _state(ry)
    e = _app_err(lambda: rf.undo(ry, resy["receipt_id"], confirm=True, by=UBY, reason=UREASON, at=AT_U), "NF-RF-003")
    assert e.result["stale"] is True and e.result["written"] is False
    assert _state(ry) == by_
    # 新增无关内容文件后 undo 也 stale（树摘要不再等于 post_state）
    rw = _copy_fixture(tmp_path, "w")
    resw = _apply(rw, _preview(rw))
    (rw / "refactor-docs" / "extra.json").write_bytes(b"{}")
    bw = _state(rw)
    _app_err(lambda: rf.undo(rw, resw["receipt_id"], confirm=True, by=UBY, at=AT_U), "NF-RF-003")
    assert _state(rw) == bw

    # expect-receipt-digest 不符 → 003 零写
    rv = _copy_fixture(tmp_path, "v")
    resv = _apply(rv, _preview(rv))
    bv = _state(rv)
    _app_err(lambda: rf.undo(rv, resv["receipt_id"], confirm=True, by=UBY, at=AT_U, expect_receipt_digest="0" * 64),
             "NF-RF-003")
    assert _state(rv) == bv
    uv = rf.undo(rv, resv["receipt_id"], confirm=True, by=UBY, at=AT_U, expect_receipt_digest=resv["receipt_digest"])
    assert uv["restored"] is True and _content(rv) == pre

    # 精确字节：源文档是非 canonical 的 pretty JSON（带缩进/尾部换行），apply 写 canonical，undo 必须恢复原始 pretty 字节
    rp = _copy_fixture(tmp_path, "p")
    gp = rp / "refactor-docs" / "guide.json"
    pretty = (json.dumps(_read(gp), ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    gp.write_bytes(pretty)
    pre_pretty = _content(rp)
    assert gp.read_bytes() == pretty and gp.read_bytes() != canonical_bytes(_read(gp))
    planp = _preview(rp)
    assert planp["targets"][1]["before_digest"] == sha256_hex(pretty)  # 摘要基于真实磁盘字节
    resp = _apply(rp, planp)
    assert gp.read_bytes() == canonical_bytes(_read(gp)) and gp.read_bytes() != pretty
    rf.undo(rp, resp["receipt_id"], confirm=True, by=UBY, reason=UREASON, at=AT_U)
    assert gp.read_bytes() == pretty  # 逐字节恢复
    assert _content(rp) == pre_pretty
    assert rf.verify(rp)["verified"] is True


# --------------------------------------------------------------------------- Q11

def test_q11_tamper_plan_receipt_undo_fail_closed_and_list_invalid(tmp_path):
    # (a) 篡改存档 plan（不重签）→ show/verify/undo 005 零写
    root = _copy_fixture(tmp_path, "a")
    plan = _preview(root)
    res = _apply(root, plan)
    pp = root / "refactor-plans" / (plan["id"] + ".json")
    tampered = copy.deepcopy(plan)
    tampered["targets"][0]["occurrences"][0]["new"] = "sec-evil"
    pp.write_bytes(canonical_bytes(tampered))
    before = _state(root)
    _app_err(lambda: rf.show(root, plan["id"]), "NF-RF-005")
    _app_err(lambda: rf.show(root, res["receipt_id"]), "NF-RF-005")
    _app_err(lambda: rf.verify(root), "NF-RF-005")
    _app_err(lambda: rf.undo(root, res["receipt_id"], confirm=True, by=UBY, reason=UREASON, at=AT_U), "NF-RF-005")
    assert _state(root) == before
    ls = rf.list_all(root)
    assert ls["invalid"] and any(x["file"].endswith(plan["id"] + ".json") for x in ls["invalid"])
    assert ls["invalid"][0]["code"] == "NF-RF-005"

    # (a2) 篡改存档 plan 并重签 plan_digest/id/文件名 → 仍被 pre_state 复算抓住 005
    root2 = _copy_fixture(tmp_path, "a2")
    plan2 = _preview(root2)
    res2 = _apply(root2, plan2)
    rs = copy.deepcopy(plan2)
    rs["new"] = "sec-other"
    for o in rs["targets"][0]["occurrences"]:
        o["new"] = "sec-other"
    pd = rf.plan_digest_of(rs)
    rs["plan_digest"] = pd
    rs["id"] = "rfp_" + pd[:16]
    (root2 / "refactor-plans" / (plan2["id"] + ".json")).unlink()
    (root2 / "refactor-plans" / (rs["id"] + ".json")).write_bytes(canonical_bytes(rs))
    before2 = _state(root2)
    # 重签后换了 plan id：旧 receipt 指向的存档 plan 缺失 → fail-closed 005 tamper（不是静默通过）
    _app_err(lambda: rf.verify(root2), "NF-RF-005")
    _app_err(lambda: rf.show(root2, res2["receipt_id"]), "NF-RF-005")
    assert _state(root2) == before2

    # (b) 篡改 receipt 字段（不重签）→ 005 零写
    root3 = _copy_fixture(tmp_path, "b")
    plan3 = _preview(root3)
    res3 = _apply(root3, plan3)
    rp = root3 / "refactor-receipts" / (res3["receipt_id"] + ".json")
    bad = copy.deepcopy(res3["receipt"])
    bad["by"] = "mallory"
    rp.write_bytes(canonical_bytes(bad))
    before3 = _state(root3)
    _app_err(lambda: rf.show(root3, res3["receipt_id"]), "NF-RF-005")
    _app_err(lambda: rf.verify(root3), "NF-RF-005")
    _app_err(lambda: rf.undo(root3, res3["receipt_id"], confirm=True, by=UBY, at=AT_U), "NF-RF-005")
    assert _state(root3) == before3
    # pretty-rewrite（同对象不同字节）也 005
    rp.write_bytes((json.dumps(bad, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
    _app_err(lambda: rf.verify(root3), "NF-RF-005")

    # (c) 篡改 receipt post_state 并重签 receipt_digest（乃至 id）→ 仍被 pre_state 复算/树摘要校验抓住 005
    root4 = _copy_fixture(tmp_path, "c")
    plan4 = _preview(root4)
    res4 = _apply(root4, plan4)
    rp4 = root4 / "refactor-receipts" / (res4["receipt_id"] + ".json")
    bad4 = copy.deepcopy(res4["receipt"])
    bad4["post_state"]["files"][0]["sha256"] = "0" * 64
    bad4["receipt_digest"] = rf.receipt_digest_of(bad4)
    rp4.write_bytes(canonical_bytes(bad4))
    _app_err(lambda: rf.verify(root4), "NF-RF-005")
    _app_err(lambda: rf.undo(root4, res4["receipt_id"], confirm=True, by=UBY, at=AT_U), "NF-RF-005")
    bad5 = copy.deepcopy(bad4)
    bad5["id"] = rf.receipt_id_for(bad5["plan_id"], bad5["plan_digest"], bad5["by"], bad5["at"], bad5["reason"])
    rp4.unlink()
    (root4 / "refactor-receipts" / (bad5["id"] + ".json")).write_bytes(canonical_bytes(bad5))
    _app_err(lambda: rf.verify(root4), "NF-RF-005")
    _app_err(lambda: rf.show(root4, bad5["id"]), "NF-RF-005")

    # (d) undo 之后篡改 undo 记录 → show/verify 005
    root6 = _copy_fixture(tmp_path, "e")
    plan6 = _preview(root6)
    res6 = _apply(root6, plan6)
    rf.undo(root6, res6["receipt_id"], confirm=True, by=UBY, reason=UREASON, at=AT_U)
    up = root6 / "refactor-undos" / (res6["receipt_id"] + ".json")
    u = _read(up)
    u["by"] = "mallory"
    up.write_bytes(canonical_bytes(u))
    before6 = _state(root6)
    _app_err(lambda: rf.verify(root6), "NF-RF-005")
    _app_err(lambda: rf.show(root6, res6["receipt_id"]), "NF-RF-005")
    _app_err(lambda: rf.undo(root6, res6["receipt_id"], confirm=True, by=UBY, at=AT_U), "NF-RF-005")
    assert _state(root6) == before6
    ls6 = rf.list_all(root6)
    assert ls6["invalid"] and any(x["file"].endswith(res6["receipt_id"] + ".json") for x in ls6["invalid"])

    # (e) 缺失 receipt → 002；非法目标 → 001；删掉存档 plan → verify/show 005
    _app_err(lambda: rf.undo(root, "rfa_0000000000000000", confirm=True, by=UBY, at=AT_U), "NF-RF-002")
    _app_err(lambda: rf.undo(root, "nope", confirm=True, by=UBY, at=AT_U), "NF-RF-001")
    _app_err(lambda: rf.undo(root, "rfp_0000000000000000", confirm=True, by=UBY, at=AT_U), "NF-RF-002")
    root7 = _copy_fixture(tmp_path, "f")
    plan7 = _preview(root7)
    res7 = _apply(root7, plan7)
    (root7 / "refactor-plans" / (plan7["id"] + ".json")).unlink()
    b7 = _state(root7)
    _app_err(lambda: rf.verify(root7), "NF-RF-005")
    _app_err(lambda: rf.show(root7, res7["receipt_id"]), "NF-RF-005")
    _app_err(lambda: rf.undo(root7, res7["receipt_id"], confirm=True, by=UBY, at=AT_U), "NF-RF-005")
    assert _state(root7) == b7


# --------------------------------------------------------------------------- Q12

def test_q12_verify_scopes_apply_undo_chain_and_stale_detection(tmp_path):
    fresh = rf.verify(FX_ROOT)
    _schema("nf-refactor-verify.schema.json", fresh)
    assert fresh["scope"] == {"kind": "all", "id": None}
    assert fresh["verify_digest"] == digest({k: v for k, v in fresh.items() if k != "verify_digest"})
    assert _state(FX_ROOT) == _state(FX_ROOT)

    root = _copy_fixture(tmp_path)
    plan = _preview(root)
    res = _apply(root, plan)
    v = rf.verify(root)
    assert v["counts"] == {"docs": 3, "plans": 1, "receipts": 1, "undos": 0, "applied": 1, "undone": 0}
    vt = rf.verify(root, res["receipt_id"])
    _schema("nf-refactor-verify.schema.json", vt)
    assert vt["scope"] == {"kind": "receipt", "id": res["receipt_id"]} and vt["counts"]["applied"] == 1
    vp = rf.verify(root, plan["id"])
    assert vp["scope"] == {"kind": "plan", "id": plan["id"]} and vp["counts"]["applied"] == 1
    _app_err(lambda: rf.verify(root, "bad-target"), "NF-RF-001")
    _app_err(lambda: rf.verify(root, "rfa_0000000000000000"), "NF-RF-002")
    _app_err(lambda: rf.verify(root, "rfp_0000000000000000"), "NF-RF-002")
    sh = rf.show(root, res["receipt_id"])
    assert sh["status"] == "applied"
    ls = rf.list_all(root)
    assert ls["receipts"][0]["status"] == "applied"

    # 应用后改动内容文档 → verify 003 stale；show/list 标 stale 不静默
    ap = root / "refactor-docs" / "appendix.json"
    orig_appendix = ap.read_bytes()
    d = _read(ap)
    d["title"] = "verify 之前被改"
    ap.write_bytes(canonical_bytes(d))
    e = _app_err(lambda: rf.verify(root), "NF-RF-003")
    assert e.result["stale"] is True
    _app_err(lambda: rf.verify(root, res["receipt_id"]), "NF-RF-003")
    assert rf.show(root, res["receipt_id"])["status"] == "stale"
    assert rf.list_all(root)["receipts"][0]["status"] == "stale"
    ap.write_bytes(orig_appendix)
    assert rf.verify(root)["verified"] is True

    # 撤销后 verify → undone=1
    u = rf.undo(root, res["receipt_id"], confirm=True, by=UBY, reason=UREASON, at=AT_U)
    v2 = rf.verify(root)
    assert v2["counts"] == {"docs": 3, "plans": 1, "receipts": 1, "undos": 1, "applied": 0, "undone": 1}
    # 撤销后又被改动（不是 pre_state）→ 003 stale
    orig = ap.read_bytes()
    ap.write_bytes(orig + b"\n")
    _app_err(lambda: rf.verify(root), "NF-RF-003")
    ap.write_bytes(orig)
    assert rf.verify(root)["verified"] is True

    # 连续两次重构（id 后 section）→ verify 两项皆 applied；撤销后一项 → 前一项 applied；再撤销 → 全 undone 且字节回到最初
    rc = _copy_fixture(tmp_path, "chain")
    initial = _content(rc)
    p1 = _preview(rc, "id")
    r1 = _apply(rc, p1)
    after1 = _content(rc)
    p2 = rf.preview(rc, "section", "1.1", "1.3")
    assert p2["root_digest"] != p1["root_digest"]
    r2 = rf.apply(rc, p2, confirm=True, by="carol", reason="重编号 1.1→1.3", at=AT_A)
    vc = rf.verify(rc)
    assert vc["counts"] == {"docs": 3, "plans": 2, "receipts": 2, "undos": 0, "applied": 2, "undone": 0}
    assert rf.show(rc, r1["receipt_id"])["status"] == "applied"
    assert rf.show(rc, r2["receipt_id"])["status"] == "applied"
    u2 = rf.undo(rc, r2["receipt_id"], confirm=True, by=UBY, reason="撤销第二步", at=AT_U)
    assert _content(rc) == after1
    vc2 = rf.verify(rc)
    assert vc2["counts"]["applied"] == 1 and vc2["counts"]["undone"] == 1
    assert rf.show(rc, r1["receipt_id"])["status"] == "applied"
    assert rf.show(rc, r2["receipt_id"])["status"] == "undone"
    # 第一份 receipt 的 post_state 已不是当前树，但作为第二份 pre_state 的链仍 applied（允许 undo 第一份？当前树是 r1.post → 已撤销 r2 后可以）
    u1 = rf.undo(rc, r1["receipt_id"], confirm=True, by=UBY, reason="撤销第一步", at=AT_U)
    assert _content(rc) == initial
    vc3 = rf.verify(rc)
    assert vc3["counts"] == {"docs": 3, "plans": 2, "receipts": 2, "undos": 2, "applied": 0, "undone": 2}
    assert _content(rc) == initial


# --------------------------------------------------------------------------- Q13

def test_q13_cli_json_human_root_stdin_digest_and_error_envelopes(tmp_path):
    root = _copy_fixture(tmp_path, "cli")
    plan = _ok(_cli(root, "preview", "id", "sec-intro", "sec-overview"), "nf-refactor-plan.schema.json")
    assert plan == _read(FX_PREVIEW) == _preview(root)
    # human preview 展示逐处 pointer old→new、external/broken、摘要
    hp = _cli(root, "preview", "id", "sec-intro", "sec-overview", human=True)
    assert hp.returncode == 0 and "sec-intro → sec-overview" in hp.stdout
    assert "$.topics[0].id" in hp.stdout and "$.xrefs[0].to" in hp.stdout and "$.index[0].topics[0]" in hp.stdout
    assert "EXTERNAL" in hp.stdout and "https://example.com/spec" in hp.stdout
    assert "BROKEN" in hp.stdout and "sec-dangling" in hp.stdout and "未定义术语" in hp.stdout
    assert plan["plan_digest"] in hp.stdout and "只读零写" in hp.stdout
    assert _state(root) == _state(FX_ROOT)
    # --plan 文件 + confirm/by/reason → 成功
    planfile = _write_json(tmp_path / "plan.json", plan)
    res = _ok(_cli(root, "apply", "--plan", str(planfile), "--confirm", "--by", BY, "--reason", REASON, "--at", AT_A),
              "nf-refactor-apply-result.schema.json")
    _schema("nf-refactor-receipt.schema.json", res["receipt"])
    assert res["receipt_id"] == EXP["id"]["receipt_id"] and res["receipt_digest"] == EXP["id"]["receipt_digest"]
    ha = _cli(root, "show", res["receipt_id"], human=True)
    assert ha.returncode == 0 and res["receipt_id"] in ha.stdout and "status=applied" in ha.stdout
    # show / list / verify --json
    sh = _ok(_cli(root, "show", res["receipt_id"]), "nf-refactor-show.schema.json")
    assert sh["status"] == "applied" and sh["receipt"] == res["receipt"] and sh["plan"] == plan
    shp = _ok(_cli(root, "show", plan["id"]), "nf-refactor-show.schema.json")
    assert shp["status"] == "applied" and shp["plan"] == plan
    ls = _ok(_cli(root, "list"), "nf-refactor-list.schema.json")
    assert ls["counts"] == {"docs": 3, "plans": 1, "receipts": 1, "undos": 0, "invalid": 0}
    hl = _cli(root, "list", human=True)
    assert hl.returncode == 0 and plan["id"] in hl.stdout and res["receipt_id"] in hl.stdout
    v = _ok(_cli(root, "verify"), "nf-refactor-verify.schema.json")
    assert v["verified"] is True and v["counts"]["applied"] == 1
    vr = _ok(_cli(root, "verify", res["receipt_id"]), "nf-refactor-verify.schema.json")
    assert vr["scope"] == {"kind": "receipt", "id": res["receipt_id"]}
    hv = _cli(root, "verify", human=True)
    assert hv.returncode == 0 and "verify 通过" in hv.stdout and v["verify_digest"] in hv.stdout
    # undo --confirm（human）；human 展示恢复摘要
    hu = _cli(root, "undo", res["receipt_id"], "--confirm", "--by", UBY, "--reason", UREASON, "--at", AT_U, human=True)
    assert hu.returncode == 0 and "已撤销引用重构" in hu.stdout and "restored_tree_digest=" in hu.stdout
    assert _content(root) == {p: _sha(FX_ROOT / "refactor-docs" / p) for p in ("guide.json", "faq.json", "appendix.json")}
    assert _ok(_cli(root, "verify"), "nf-refactor-verify.schema.json")["counts"]["undone"] == 1

    # --plan - 读 stdin
    r_stdin = _copy_fixture(tmp_path, "stdin")
    p = _preview(r_stdin)
    res_stdin = _ok(_cli(r_stdin, "apply", "--plan", "-", "--confirm", "--by", BY, "--reason", REASON, "--at", AT_A,
                         stdin=json.dumps(p).encode("utf-8")), "nf-refactor-apply-result.schema.json")
    assert res_stdin["receipt_digest"] == res["receipt_digest"]
    # --plan 内联 JSON
    r_inline = _copy_fixture(tmp_path, "inline")
    res_inline = _ok(_cli(r_inline, "apply", "--plan", json.dumps(p), "--confirm", "--by", BY, "--reason", REASON,
                          "--at", AT_A), "nf-refactor-apply-result.schema.json")
    assert res_inline["receipt_digest"] == res["receipt_digest"]
    # --plan <64hex plan_digest> + --kind/--old/--new
    r_dig = _copy_fixture(tmp_path, "digest")
    res_dig = _ok(_cli(r_dig, "apply", "--plan", p["plan_digest"], "--kind", "id", "--old", "sec-intro",
                       "--new", "sec-overview", "--confirm", "--by", BY, "--reason", REASON, "--at", AT_A),
                  "nf-refactor-apply-result.schema.json")
    assert res_dig["receipt_digest"] == res["receipt_digest"]
    # --kind/--old/--new 现场复算
    r_live = _copy_fixture(tmp_path, "live")
    res_live = _ok(_cli(r_live, "apply", "--kind", "id", "--old", "sec-intro", "--new", "sec-overview", "--confirm",
                        "--by", BY, "--reason", REASON, "--at", AT_A), "nf-refactor-apply-result.schema.json")
    assert res_live["receipt_digest"] == res["receipt_digest"]
    # --root 放在子命令前（human 模式）也可用
    r_pre = _copy_fixture(tmp_path, "pre")
    rp = run_cli("refactor", "--root", str(r_pre), "preview", "id", "sec-intro", "sec-overview")
    assert rp.returncode == 0 and "sec-overview" in rp.stdout

    # 错误信封 + 退出码
    r_err = _copy_fixture(tmp_path, "err")
    _err(_cli(r_err, "preview", "id", "sec-intro", "sec-install"), "NF-RF-004")
    _err(_cli(r_err, "preview", "id", "sec-nope", "sec-x"), "NF-RF-002")
    _err(_cli(r_err, "preview", "bogus", "sec-intro", "sec-x"), "NF-RF-001")
    _err(_cli(r_err, "apply", "--kind", "id", "--old", "sec-intro", "--new", "sec-overview"), "NF-RF-004")  # 缺 confirm
    _err(_cli(r_err, "apply", "--kind", "id", "--old", "sec-intro", "--new", "sec-overview", "--confirm"), "NF-RF-004")  # 缺 by
    _err(_cli(r_err, "apply", "--kind", "id", "--old", "sec-intro", "--new", "sec-overview", "--confirm", "--by", BY),
         "NF-RF-004")  # 缺 reason
    _err(_cli(r_err, "undo", "rfa_0000000000000000", "--confirm"), "NF-RF-002")
    _err(_cli(r_err, "show", "nope"), "NF-RF-001")
    _err(_cli(r_err, "verify", "nope"), "NF-RF-001")
    assert _state(r_err) == _state(FX_ROOT)  # 全部零写
    # stale / tamper 通过 CLI
    p0 = _ok(_cli(r_err, "preview", "id", "sec-intro", "sec-overview"), "nf-refactor-plan.schema.json")
    # 篡改后 apply → 005 零写
    bad = copy.deepcopy(p0); bad["new"] = "sec-hacked"
    _err(_cli(r_err, "apply", "--plan", json.dumps(bad), "--confirm", "--by", BY, "--reason", REASON, "--at", AT_A),
         "NF-RF-005")
    assert _state(r_err) == _state(FX_ROOT)
    # 源变化 → 003 零写
    time.sleep(0.002)
    ap = r_err / "refactor-docs" / "appendix.json"
    d = _read(ap); d["title"] = "CLI stale"; ap.write_bytes(canonical_bytes(d))
    st = _state(r_err)
    _err(_cli(r_err, "apply", "--plan", json.dumps(p0), "--confirm", "--by", BY, "--reason", REASON, "--at", AT_A),
         "NF-RF-003")
    assert _state(r_err) == st


# --------------------------------------------------------------------------- Q14

def _perf_root(root: Path) -> None:
    docs = root / "refactor-docs"
    docs.mkdir(parents=True)
    for i in range(20):
        topics = []
        for j, suffix in enumerate(("a", "b")):
            topics.append({
                "id": f"topic-{i}-{suffix}", "section": f"{i + 1}.{j + 1}", "title": f"Topic {i}-{suffix}",
                "blocks": [{"type": "para", "text": f"正文提到 topic-0-a 与 1.1 与 共同术语（不盲改）#{i}"}],
                "see_also": ["topic-0-a"] if i else [],
            })
        doc = {
            "schema": "nf-refactor-doc/1", "title": f"Doc {i}", "topics": topics,
            "xrefs": [{"from": f"topic-{i}-b", "to": "topic-0-a"} for _ in range(12)],
            "section_refs": [{"from": f"topic-{i}-b", "to": "1.1"} for _ in range(8)],
            "index": [{"term": "共同术语", "topics": ["topic-0-a"], "sections": ["1.1"]} for _ in range(5)],
            "terms": [{"term": "共同术语", "definition": "性能夹具共享术语"}] if i == 0 else [],
            "termrefs": [{"topic": f"topic-{i}-b", "term": "共同术语"} for _ in range(10)],
            "external_refs": [{"from": f"topic-{i}-a", "url": f"https://example.com/{i}"}],
        }
        (docs / f"doc{i:02d}.json").write_bytes(canonical_bytes(doc))


def test_q14_performance_determinism_and_regression(tmp_path):
    _perf_env = perf_gate.preflight()
    perf_results: list = []
    root = tmp_path / "perf"
    _perf_root(root)
    t0 = time.perf_counter()
    p_id = rf.preview(root, "id", "topic-0-a", "topic-0-z")
    _schema("nf-refactor-plan.schema.json", p_id)
    # 每篇：12 xrefs + 5 index.topics；另有 19 篇 ×2 see_also + guide 级 external_ref.from + 1 定义 = 380
    assert len(p_id["targets"]) == 20 and p_id["summary"]["occurrences"] == 20 * 12 + 20 * 5 + 19 * 2 + 1 + 1 == 380
    t_preview = time.perf_counter() - t0
    t1 = time.perf_counter()
    res = rf.apply(root, p_id, confirm=True, by=BY, reason=REASON, at=AT_A)
    t_apply = time.perf_counter() - t1
    t2 = time.perf_counter()
    rf.undo(root, res["receipt_id"], confirm=True, by=UBY, reason=UREASON, at=AT_U)
    t_undo = time.perf_counter() - t2
    perf_results.append(perf_gate.check_samples("v7_26_e2e.t_preview_t_apply_t_undo.max", budget_ms=15000.0, metric="max", samples_ms=[(t_preview + t_apply + t_undo) * 1000.0], environment=_perf_env))
    assert res["occurrences"] == 380
    assert rf.verify(root)["counts"]["undone"] == 1
    # section / term 也在一轮内完成
    p_sec = rf.preview(root, "section", "1.1", "1.9")
    _schema("nf-refactor-plan.schema.json", p_sec)
    r_sec = rf.apply(root, p_sec, confirm=True, by=BY, reason=REASON, at=AT_A)
    assert r_sec["occurrences"] == 20 * (8 + 5) + 1  # + doc0 topic-0-a section 定义
    rf.undo(root, r_sec["receipt_id"], confirm=True, by=UBY, reason=UREASON, at=AT_U)
    p_term = rf.preview(root, "term", "共同术语", "共同术语新")
    _schema("nf-refactor-plan.schema.json", p_term)
    r_term = rf.apply(root, p_term, confirm=True, by=BY, reason=REASON, at=AT_A)
    assert r_term["occurrences"] == 1 + 20 * 5 + 20 * 10
    rf.undo(root, r_term["receipt_id"], confirm=True, by=UBY, reason=UREASON, at=AT_U)
    assert rf.verify(root)["counts"] == {"docs": 20, "plans": 3, "receipts": 3, "undos": 3,
                                         "applied": 0, "undone": 3}
    perf_results.append(perf_gate.check_samples("v7_26_e2e.elapsed_t0.max", budget_ms=20000.0, metric="max", samples_ms=[(time.perf_counter() - t0) * 1000.0], environment=_perf_env))

    # 确定性：两副本同参数 apply → 全部文件字节一致
    ra, rb = tmp_path / "pa", tmp_path / "pb"
    _perf_root(ra)
    _perf_root(rb)
    pa, pb = rf.preview(ra, "id", "topic-0-a", "topic-0-z"), rf.preview(rb, "id", "topic-0-a", "topic-0-z")
    assert pa == pb and pa["plan_digest"] == p_id["plan_digest"]
    aa = rf.apply(ra, pa, confirm=True, by=BY, reason=REASON, at=AT_A)
    ab = rf.apply(rb, pb, confirm=True, by=BY, reason=REASON, at=AT_A)
    assert aa["receipt_digest"] == ab["receipt_digest"] and _state(ra) == _state(rb)

    # 回归：前序 CLI 面仍在、顶层 schema 计数不变、旧错误码仍在
    for name, needle in (("content-branch", "nf-content-doc/1"), ("shared-block", "nf-shared-block/1"),
                         ("param-snippet", "nf-param-snippet/1")):
        r = run_cli(name, "--help")
        assert r.returncode == 0 and needle in r.stdout and "Traceback" not in r.stderr, name
    top = run_cli("--help")
    assert top.returncode == 0 and "refactor" in top.stdout and "content-branch" in top.stdout
    assert len(list(SCHEMA_DIR.glob("*.schema.json"))) == 383
    for old in ("NF-CBM-001", "NF-CBM-005", "NF-SB-007", "NF-PARAM-001", "NF-HL-001"):
        assert old in CODES, old
    # 现有 fixtures 目录没有被改写：仍与 preview.json 的 root_digest 一致、LF/canonical 未变
    for fn in ("guide.json", "faq.json", "appendix.json"):
        raw = (FX_ROOT / "refactor-docs" / fn).read_bytes()
        assert raw == canonical_bytes(rf.loads_strict(raw)) and b"\r\n" not in raw
    assert rf.preview(FX_ROOT, "id", "sec-intro", "sec-overview")["plan_digest"] == EXP["id"]["plan_digest"]
    perf_gate.enforce(perf_results)
