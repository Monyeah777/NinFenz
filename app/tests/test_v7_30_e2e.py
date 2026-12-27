"""V7-30 大纲拖拽双向同步（outline move sync）e2e（14 道）。

覆盖 S1–S5 与方案 §3 的 14 项：S1 closed schema / 夹具 / §92 + §10；
S2 真实大纲文档 move-preview 只读零写、before/after 树；S3 层级编号重算、按编号派生 ID old→new、
全部 xref.to+label 更新且仍解析、正文 heading 同步、内容块不丢；S4 apply 写闸/计划校验/新 revision/
history/旧版本归档/receipt(pre_state 原始字节)；undo 精确恢复移动前字节；stale/tamper 零写；
S5 CLI/show/list/verify/确定性/性能/回归/LF。
"""
from __future__ import annotations

import base64
import copy
import json
import shutil
import sys
import time
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from conftest import CLI_DIR, REPO, SCHEMA_DIR, run_cli_inprocess as run_cli

sys.path.insert(0, str(CLI_DIR))
from nf_app import outline as ol  # noqa: E402
from nf_app.canonical import canonical_bytes, digest, sha256_hex  # noqa: E402
from nf_app.errors import AppError  # noqa: E402
import perf_gate

PLAN_DOC = REPO / ".nf-logs" / "plans" / "2026-12-15_V7-30_OUTLINE_DRAG_SYNC_TOP_BENCHMARK.md"
OL_SCHEMA_DIR = SCHEMA_DIR / "outline"
FX_DIR = REPO / "app" / "fixtures" / "outline"
FX_ROOT = FX_DIR / "root"
EXAMPLES = json.loads((FX_DIR / "examples.json").read_text(encoding="utf-8"))
DOC_ID = "outl_handbook"
SECTION_KEYS = {"id", "number", "title", "children", "blocks"}
BLOCK_TYPES = ("heading", "para", "note", "quote")
SCHEMA_FILES = sorted([
    "nf-outline-doc.schema.json", "nf-outline-move-preview.schema.json", "nf-outline-move-receipt.schema.json",
    "nf-outline-move-undo.schema.json", "nf-outline-move-apply-result.schema.json",
    "nf-outline-move-undo-result.schema.json", "nf-outline-show.schema.json", "nf-outline-list.schema.json",
    "nf-outline-verify.schema.json", "nf-outline-doc-create-result.schema.json",
])
OL_CODES = {"NF-OL-001": 1, "NF-OL-002": 2, "NF-OL-003": 1, "NF-OL-004": 3, "NF-OL-005": 3}
CODES = {c["code"]: c for c in json.loads((SCHEMA_DIR / "error_codes.json").read_text(encoding="utf-8"))["codes"]}
SCHEMA_BY_ID = {
    "nf-outline-doc/1": "nf-outline-doc.schema.json",
    "nf-outline-move-preview/1": "nf-outline-move-preview.schema.json",
    "nf-outline-move-receipt/1": "nf-outline-move-receipt.schema.json",
    "nf-outline-move-undo/1": "nf-outline-move-undo.schema.json",
    "nf-outline-move-apply-result/1": "nf-outline-move-apply-result.schema.json",
    "nf-outline-move-undo-result/1": "nf-outline-move-undo-result.schema.json",
    "nf-outline-show/1": "nf-outline-show.schema.json",
    "nf-outline-list/1": "nf-outline-list.schema.json",
    "nf-outline-verify/1": "nf-outline-verify.schema.json",
    "nf-outline-doc-create-result/1": "nf-outline-doc-create-result.schema.json",
}
VALIDATORS: dict[str, Draft202012Validator] = {}
BY = EXAMPLES["apply"]["by"]
AT = EXAMPLES["apply"]["at"]
REASON = EXAMPLES["apply"]["reason"]
UBY = EXAMPLES["undo"]["by"]
UAT = EXAMPLES["undo"]["at"]
UREASON = EXAMPLES["undo"]["reason"]
MOVE = ("sec-1.2", "sec-2", 1)


def _validator(name: str) -> Draft202012Validator:
    name = SCHEMA_BY_ID.get(name, name)
    if name not in VALIDATORS:
        schema = json.loads((OL_SCHEMA_DIR / name).read_text(encoding="utf-8"))
        Draft202012Validator.check_schema(schema)
        VALIDATORS[name] = Draft202012Validator(schema)
    return VALIDATORS[name]


def _schema(name: str, obj) -> None:
    errs = sorted(_validator(name).iter_errors(obj), key=lambda e: list(e.path))
    assert not errs, (name, [e.message for e in errs[:8]], json.dumps(obj, ensure_ascii=False)[:1200])


def _cli(root: Path, *args: str, human: bool = False, stdin: bytes | None = None):
    prefix = ("outline", "--root", str(root)) if human else ("--json", "outline", "--root", str(root))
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
    assert res.returncode == OL_CODES[code], (code, res.returncode, OL_CODES[code])
    return env


def _app_err(fn, code: str) -> AppError:
    with pytest.raises(AppError) as ei:
        fn()
    assert ei.value.code == code, (ei.value.code, ei.value.message)
    assert ei.value.message and ei.value.fix
    return ei.value


def _copy_root(tmp_path: Path) -> Path:
    root = tmp_path / "root"
    shutil.copytree(FX_ROOT, root)
    return root


def _snapshot(root: Path) -> dict[str, bytes]:
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()}


def _doc_path(root: Path) -> Path:
    return root / "outline-docs" / (DOC_ID + ".json")


def _load_doc(root: Path) -> dict:
    return json.loads(_doc_path(root).read_text(encoding="utf-8"))


def _save_json(tmp_path: Path, name: str, obj) -> Path:
    p = tmp_path / name
    p.write_bytes((json.dumps(obj, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
    return p


def _preview(root: Path, from_id: str = MOVE[0], parent: str | None = MOVE[1], index: int = MOVE[2],
             **kw) -> dict:
    plan = ol.preview(root, from_id, parent, index, **kw)
    _schema("nf-outline-move-preview/1", plan)
    return plan


def _apply(root: Path, plan: dict | None = None, **kw) -> dict:
    args = dict(confirm=True, by=BY, at=AT, reason=REASON)
    args.update(kw)
    res = ol.apply(root, plan, **args) if plan is not None else ol.apply(root, None, **args)
    _schema("nf-outline-move-apply-result/1", res)
    return res


def _apply_move(root: Path, from_id: str, parent: str | None, index: int, **kw) -> dict:
    args = dict(from_id=from_id, parent=parent, index=index, confirm=True, by=BY, at=AT, reason=REASON)
    args.update(kw)
    res = ol.apply(root, None, **args)
    _schema("nf-outline-move-apply-result/1", res)
    return res


def _undo(root: Path, target: str, **kw) -> dict:
    args = dict(confirm=True, by=UBY, at=UAT, reason=UREASON)
    args.update(kw)
    res = ol.undo(root, target, **args)
    _schema("nf-outline-move-undo-result/1", res)
    return res


def _walk(sections: list, parent: str | None = None, depth: int = 1):
    for s in sections:
        yield s, parent, depth
        yield from _walk(s["children"], s["id"], depth + 1)


def _by_title(sections: list, title: str) -> dict:
    for s, _p, _d in _walk(sections):
        if s["title"] == title:
            return s
    raise AssertionError("section not found: " + title)


def _expected_numbers(sections: list, prefix: str | None = None):
    for i, s in enumerate(sections):
        number = str(i + 1) if prefix is None else prefix + "." + str(i + 1)
        yield s, number
        yield from _expected_numbers(s["children"], number)


def _content_blocks(sections: list) -> list[tuple]:
    out = []
    for s, _p, _d in _walk(sections):
        for b in s["blocks"]:
            if b["type"] != "heading":
                out.append((b["id"], b["type"], b["text"]))
    return out


def _flatten_pre_order(sections: list) -> list[dict]:
    out = []
    for s, _p, _d in _walk(sections):
        out.append(s)
    return out


def _resign_plan(plan: dict) -> dict:
    p = copy.deepcopy(plan)
    p.pop("id", None)
    p.pop("preview_digest", None)
    p["id"] = "omp_" + digest(p)[:16]
    p["preview_digest"] = digest(p)
    return p


def _plain_tree(nodes: list) -> list:
    return [[n["id"], n["number"], n["children"] and _plain_tree(n["children"])] for n in nodes]


# Q01
def test_q01_schema_fixtures_help_errors_docs() -> None:
    assert SCHEMA_FILES == sorted(p.name for p in OL_SCHEMA_DIR.glob("*.schema.json"))
    for name in SCHEMA_FILES:
        schema = json.loads((OL_SCHEMA_DIR / name).read_text(encoding="utf-8"))
        _validator(name)
        assert schema.get("additionalProperties") is False, name
    show = json.loads((OL_SCHEMA_DIR / "nf-outline-show.schema.json").read_text(encoding="utf-8"))
    for k in ("doc", "preview", "receipt", "undo"):
        assert show["$defs"][k]["additionalProperties"] is False, k
    doc = _load_doc(FX_ROOT)
    _schema("nf-outline-doc/1", doc)
    assert doc["schema"] == "nf-outline-doc/1" and doc["id"] == DOC_ID and doc["revision"] == 1
    assert doc["history"] == [] and doc["doc_digest"] == EXAMPLES["doc"]["doc_digest"]
    assert digest({k: v for k, v in doc.items() if k != "doc_digest"}) == doc["doc_digest"]
    assert sha256_hex(_doc_path(FX_ROOT).read_bytes()) == EXAMPLES["doc"]["doc_sha256"]
    assert _doc_path(FX_ROOT).stat().st_size == EXAMPLES["doc"]["bytes"]
    for p in [q for q in FX_DIR.rglob("*") if q.is_file()] + [q for q in OL_SCHEMA_DIR.rglob("*") if q.is_file()]:
        assert b"\r\n" not in p.read_bytes(), p
    plan = _preview(FX_ROOT)
    assert plan["id"] == EXAMPLES["preview"]["id"] and plan["preview_digest"] == EXAMPLES["preview"]["preview_digest"]
    assert plan["summary"] == EXAMPLES["preview"]["summary"]
    assert plan["summary"]["sections"] == 10 and plan["summary"]["content_blocks"] == 10 and plan["summary"]["xrefs"] == 9
    assert plan["from_after"] == EXAMPLES["preview"]["from_after"]
    assert plan["content_hash_before"] == EXAMPLES["preview"]["content_hash_before"]
    assert plan["content_hash_before"] == plan["content_hash_after"]
    assert [[c["number_before"], c["number_after"]] for c in plan["numbering_changes"]] == EXAMPLES["preview"]["numbering_changes"]
    assert [[c["id_before"], c["id_after"]] for c in plan["id_changes"]] == EXAMPLES["preview"]["id_changes"]
    assert [[c["id"], c["to_before"], c["to_after"], c["label_before"], c["label_after"]]
            for c in plan["xref_changes"]] == EXAMPLES["preview"]["xref_changes"]
    assert [[c["block_id"], c["text_before"], c["text_after"]]
            for c in plan["body_heading_changes"]] == EXAMPLES["preview"]["body_heading_changes"]
    for code, exit_code in OL_CODES.items():
        assert code in CODES, code
        row = CODES[code]
        assert row["severity"] == "error" and row["exit"] == exit_code, row
        assert row["message"] and row["fix"], row
    for code in ("NF-TCP-001", "NF-TCP-004", "NF-RF-005", "NF-CBM-004"):
        assert code in CODES, code
    top = run_cli("outline", "--help")
    assert top.returncode == 0, top.stderr[:500]
    for verb in ("move-preview", "move-apply", "show", "list", "undo", "verify"):
        assert verb in top.stdout, verb
        hv = run_cli("outline", verb, "--help")
        assert hv.returncode == 0, (verb, hv.stderr[:500])
    cli_md = (REPO / "app" / "docs" / "CLI.md").read_bytes()
    assert b"\r\n" not in cli_md
    cli_text = cli_md.decode("utf-8")
    assert "## 92." in cli_text and "nf outline" in cli_text
    assert "nf-outline-move-preview/1" in cli_text and "test_v7_30_e2e.py" in cli_text
    plan_doc = PLAN_DOC.read_bytes()
    assert b"\r\n" not in plan_doc
    plan_text = plan_doc.decode("utf-8")
    assert "## 10." in plan_text and "omr_ef40f32284e1b546" in plan_text and "task-98" in plan_text


# Q02
def test_q02_valid_reorder_preview_tree_zero_write_deterministic(tmp_path: Path) -> None:
    root = _copy_root(tmp_path)
    before = _snapshot(root)
    plan = _preview(root)
    assert _snapshot(root) == before  # preview 只读零写（不建目录/不改文档）
    assert _preview(root) == plan  # 确定性
    b = plan["before_tree"]
    a = plan["after_tree"]
    assert [[n["id"], n["number"], n["title"]] for n in b] == [
        ["sec-1", "1", "概述"], ["sec-2", "2", "操作指南"], ["sec-3", "3", "附录"]]
    assert [[n["id"], n["number"], n["title"]] for n in a] == [
        ["sec-1", "1", "概述"], ["sec-2", "2", "操作指南"], ["sec-3", "3", "附录"]]
    assert [n["id"] for n in b[0]["children"]] == ["sec-1.1", "sec-1.2"]
    assert [n["id"] for n in a[0]["children"]] == ["sec-1.1"]
    assert [n["id"] for n in b[1]["children"]] == ["sec-2.1", "sec-2.2"]
    assert [[n["id"], n["number"], n["title"]] for n in a[1]["children"]] == [
        ["sec-2.1", "2.1", "安装"], ["sec-2.2", "2.2", "架构"], ["sec-2.3", "2.3", "配置"]]
    moved = a[1]["children"][1]
    assert moved["id"] == "sec-2.2" and moved["title"] == "架构"
    assert [(c["id"], c["number"], c["title"]) for c in moved["children"]] == [("sec-2.2.1", "2.2.1", "组件")]
    assert [c["title"] for c in a[1]["children"][2]["children"]] == ["基础配置", "高级配置"]
    assert [c["id"] for c in a[1]["children"][2]["children"]] == ["sec-2.3.1", "sec-2.3.2"]
    assert [c["title"] for c in b[1]["children"][1]["children"]] == ["基础配置", "高级配置"]
    assert plan["to"] == {"parent": "sec-2", "parent_after": "sec-2", "index": 1}
    assert plan["from"] == "sec-1.2" and plan["from_after"] == "sec-2.2"
    assert plan["base_revision"] == 1 and plan["base_doc_digest"] == EXAMPLES["doc"]["doc_digest"]
    # CLI 同一 plan；human 可读树
    res = _cli(root, "move-preview", "--id", "sec-1.2", "--parent", "sec-2", "--index", "1")
    cli_plan = _ok(res, "nf-outline-move-preview/1")
    assert cli_plan["preview_digest"] == plan["preview_digest"] and cli_plan == plan
    human = _cli(root, "move-preview", "--id", "sec-1.2", "--parent", "sec-2", "--index", "1", human=True)
    assert human.returncode == 0, human.stderr[:800]
    for needle in ("before_tree:", "after_tree:", "2.2 架构  [sec-2.2]", "2.3 配置  [sec-2.3]", "preview_digest="):
        assert needle in human.stdout, (needle, human.stdout[:1500])
    # root / 缺省 parent 等价；顶层移动
    plan_root = _preview(root, "sec-2.2", "root", 0)
    assert plan_root["to"]["parent"] is None and plan_root["from_after"] == "sec-1"
    assert [n["title"] for n in plan_root["after_tree"]] == ["配置", "概述", "操作指南", "附录"]
    assert [n["title"] for n in plan_root["after_tree"][1]["children"]] == ["范围", "架构"]
    assert [n["title"] for n in plan_root["after_tree"][1]["children"][1]["children"]] == ["组件"]
    assert _preview(root, "sec-2.2", None, 0) == plan_root
    assert _snapshot(root) == before


# Q03
def test_q03_numbers_recomputed_hierarchically(tmp_path: Path) -> None:
    root = _copy_root(tmp_path)
    _apply(root, _preview(root))
    doc = _load_doc(root)
    _schema("nf-outline-doc/1", doc)
    pairs = list(_expected_numbers(doc["sections"]))
    assert [s["number"] for s, _n in pairs] == ["1", "1.1", "2", "2.1", "2.2", "2.2.1", "2.3", "2.3.1", "2.3.2", "3"]
    for s, n in pairs:
        assert s["number"] == n, s["id"]
        assert s["id"] == "sec-" + n, s["id"]
        assert s["blocks"][0]["type"] == "heading" and s["blocks"][0]["text"] == n + " " + s["title"]
    assert _by_title(doc["sections"], "架构")["number"] == "2.2"
    assert _by_title(doc["sections"], "组件")["number"] == "2.2.1"
    assert _by_title(doc["sections"], "配置")["number"] == "2.3"
    assert _by_title(doc["sections"], "基础配置")["number"] == "2.3.1"
    assert _by_title(doc["sections"], "高级配置")["number"] == "2.3.2"
    # 多种合法 move 场景：迁到顶层、嵌入叶子、把带子树节点移到末尾
    for move in (("sec-2.2", None, 0), ("sec-2.2.2", "sec-1.1", 0), ("sec-1.1", "sec-2", 2)):
        r = _copy_root(tmp_path / ("case_" + "_".join(str(x) for x in move)))
        p = _preview(r, *move)
        assert p["from_after"] == ol._move_sections(_load_doc(r), *move)["from_after"]
        _apply(r, p)
        d = _load_doc(r)
        for s, n in _expected_numbers(d["sections"]):
            assert s["number"] == n and s["id"] == "sec-" + n
            assert s["blocks"][0]["text"] == n + " " + s["title"]
        assert ol._content_hash(d["sections"]) == p["content_hash_before"] == p["content_hash_after"]
    # 把嵌套叶子后插入到另一个父的末尾
    r2 = _copy_root(tmp_path / "case_leaf_end")
    p2 = _preview(r2, "sec-1.2.1", "sec-2.2", 2)
    _apply(r2, p2)
    d2 = _load_doc(r2)
    titles = [s["title"] for s in _by_title(d2["sections"], "配置")["children"]]
    assert titles == ["基础配置", "高级配置", "组件"]
    assert [c["number"] for c in _by_title(d2["sections"], "配置")["children"]] == ["2.2.1", "2.2.2", "2.2.3"]


# Q04
def test_q04_id_mapping_derived_from_number(tmp_path: Path) -> None:
    root = _copy_root(tmp_path)
    plan = _preview(root)
    exp = EXAMPLES["preview"]["id_changes"]
    assert [[c["id_before"], c["id_after"]] for c in plan["id_changes"]] == exp
    assert [c["id_after"] for c in plan["id_changes"]] == [c["id_after"] for c in plan["numbering_changes"]]
    for c in plan["id_changes"]:
        assert c["id_before"][4:] != c["id_after"][4:]
        assert c["id_after"] == "sec-" + c["id_after"][4:]
        assert c["id_before"] == "sec-" + c["id_before"][4:]
    # after_tree 中 old→new 一一对应；未受影响节点 id 不变
    before_ids = {s["id"] for s, _p, _d in _walk(plan["before_tree"])}
    after_ids = {s["id"] for s, _p, _d in _walk(plan["after_tree"])}
    mapping = {c["id_before"]: c["id_after"] for c in plan["id_changes"]}
    assert len(mapping) == 5 and len(after_ids) == 10 and len(before_ids) == 10
    assert set(mapping.values()) <= after_ids and set(mapping.keys()) <= before_ids
    assert after_ids - set(mapping.values()) == before_ids - set(mapping.keys()) == {"sec-1", "sec-1.1", "sec-2", "sec-2.1", "sec-3"}
    assert mapping["sec-1.2"] == "sec-2.2" and mapping["sec-2.2"] == "sec-2.3"
    _apply(root, plan)
    doc = _load_doc(root)
    ids_by_title = {s["title"]: s["id"] for s, _p, _d in _walk(doc["sections"])}
    assert ids_by_title["架构"] == "sec-2.2" and ids_by_title["配置"] == "sec-2.3"
    assert ids_by_title["组件"] == "sec-2.2.1" and ids_by_title["基础配置"] == "sec-2.3.1"
    assert ids_by_title["高级配置"] == "sec-2.3.2"
    assert ids_by_title["安装"] == "sec-2.1" and ids_by_title["范围"] == "sec-1.1" and ids_by_title["附录"] == "sec-3"
    # 相同标题在不同层级也各自映射正确：把 1.2.1 移走后只改它自己的 id
    r = _copy_root(tmp_path / "one")
    p = _preview(r, "sec-1.2.1", "sec-1.1", 0)
    assert [(c["id_before"], c["id_after"]) for c in p["id_changes"]] == [("sec-1.2.1", "sec-1.1.1")]
    assert p["from_after"] == "sec-1.1.1"
    assert [c["number_before"] for c in p["numbering_changes"]] == ["1.2.1"]
    assert [c["label_after"] for c in p["xref_changes"]] == ["1.1.1 组件"]


# Q05
def test_q05_xrefs_updated_and_still_resolve(tmp_path: Path) -> None:
    root = _copy_root(tmp_path)
    old_doc = _load_doc(root)
    plan = _preview(root)
    assert [[c["id"], c["to_before"], c["to_after"], c["label_before"], c["label_after"]]
            for c in plan["xref_changes"]] == EXAMPLES["preview"]["xref_changes"]
    assert plan["summary"]["xref_changes"] == 7 and plan["summary"]["xrefs"] == 9 and plan["summary"]["xrefs_resolved"] == 9
    _apply(root, plan)
    doc = _load_doc(root)
    by_id = {s["id"]: s for s, _p, _d in _walk(doc["sections"])}
    block_ids = {b["id"] for s, _p, _d in _walk(doc["sections"]) for b in s["blocks"]}
    assert len(doc["xrefs"]) == 9
    for xr in doc["xrefs"]:
        assert xr["to"] in by_id, xr
        assert xr["from"] in block_ids, xr
        target = by_id[xr["to"]]
        assert xr["label"] == target["number"] + " " + target["title"], xr
    new_by_xrid = {x["id"]: x for x in doc["xrefs"]}
    assert new_by_xrid["xr_scope_arch"]["to"] == "sec-2.2" and new_by_xrid["xr_scope_arch"]["label"] == "2.2 架构"
    assert new_by_xrid["xr_intro_arch"]["to"] == "sec-2.2" and new_by_xrid["xr_intro_arch"]["label"] == "2.2 架构"
    assert new_by_xrid["xr_arch_comp"]["to"] == "sec-2.2.1" and new_by_xrid["xr_arch_comp"]["label"] == "2.2.1 组件"
    assert new_by_xrid["xr_comp_arch"]["to"] == "sec-2.2"
    assert new_by_xrid["xr_2a_arch"]["to"] == "sec-2.2" and new_by_xrid["xr_2a_arch"]["label"] == "2.2 架构"
    assert new_by_xrid["xr_install_config"]["to"] == "sec-2.3" and new_by_xrid["xr_install_config"]["label"] == "2.3 配置"
    assert new_by_xrid["xr_config_basic"]["to"] == "sec-2.3.1" and new_by_xrid["xr_config_basic"]["label"] == "2.3.1 基础配置"
    # 未受影响 xref 保持原样
    old_by_xrid = {x["id"]: x for x in old_doc["xrefs"]}
    for xid in ("xr_2a_scope", "xr_2a_install"):
        assert new_by_xrid[xid] == old_by_xrid[xid], xid
    changed = {c["id"] for c in plan["xref_changes"]}
    assert changed == {"xr_scope_arch", "xr_intro_arch", "xr_arch_comp", "xr_comp_arch", "xr_2a_arch",
                       "xr_install_config", "xr_config_basic"}
    for xid in changed:
        assert new_by_xrid[xid] != old_by_xrid[xid]
    # xref 目标语义：同一标题的章节仍是同一逻辑目标
    assert by_id[new_by_xrid["xr_arch_comp"]["to"]]["title"] == "组件"
    # 文档中 xref.to 被改坏（断链）→ 文档校验 001，preview 零写
    bad = _copy_root(tmp_path / "badxref")
    d = _load_doc(bad)
    d["xrefs"][0]["to"] = "sec-9.9"
    d["doc_digest"] = digest({k: v for k, v in d.items() if k != "doc_digest"})
    _doc_path(bad).write_bytes((json.dumps(d, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
    snap = _snapshot(bad)
    e = _app_err(lambda: ol.preview(bad, *MOVE), "NF-OL-001")
    assert "xref.to" in e.message
    assert _snapshot(bad) == snap


# Q06
def test_q06_body_heading_sync(tmp_path: Path) -> None:
    root = _copy_root(tmp_path)
    old_doc = _load_doc(root)
    old_blocks = {b["id"]: b for s, _p, _d in _walk(old_doc["sections"]) for b in s["blocks"]}
    plan = _preview(root)
    assert [[c["block_id"], c["text_before"], c["text_after"]]
            for c in plan["body_heading_changes"]] == EXAMPLES["preview"]["body_heading_changes"]
    assert plan["summary"]["body_heading_changes"] == 5
    for c in plan["body_heading_changes"]:
        assert old_blocks[c["block_id"]]["text"] == c["text_before"]
        assert c["text_after"].endswith(" " + c["text_before"].split(" ", 1)[1])
    _apply(root, plan)
    doc = _load_doc(root)
    new_blocks = {b["id"]: b for s, _p, _d in _walk(doc["sections"]) for b in s["blocks"]}
    assert set(new_blocks) == set(old_blocks)
    changed = {c["block_id"] for c in plan["body_heading_changes"]}
    for bid, b in old_blocks.items():
        if bid in changed:
            assert b["type"] == new_blocks[bid]["type"] == "heading"
            assert new_blocks[bid]["text"] == dict((c["block_id"], c["text_after"]) for c in plan["body_heading_changes"])[bid]
            assert new_blocks[bid]["text"] != b["text"]
        else:
            assert new_blocks[bid] == b, bid
    for s, _p, _d in _walk(doc["sections"]):
        hd = s["blocks"][0]
        assert hd["type"] == "heading" and hd["text"] == s["number"] + " " + s["title"]
        assert sum(1 for b in s["blocks"] if b["type"] == "heading") == 1
    assert new_blocks["hd_arch"]["text"] == "2.2 架构"
    assert new_blocks["hd_comp"]["text"] == "2.2.1 组件"
    assert new_blocks["hd_config"]["text"] == "2.3 配置"
    assert new_blocks["hd_basic"]["text"] == "2.3.1 基础配置"
    assert new_blocks["hd_adv"]["text"] == "2.3.2 高级配置"
    assert new_blocks["hd_1_1"]["text"] == "1.1 范围" and new_blocks["hd_install"]["text"] == "2.1 安装"
    # 正文段落文本不被盲改（仅 heading 数字同步 + xref 表更新）
    for bid, b in old_blocks.items():
        if b["type"] != "heading":
            assert new_blocks[bid]["text"] == b["text"]


# Q07
def test_q07_content_blocks_not_lost(tmp_path: Path) -> None:
    root = _copy_root(tmp_path)
    old_doc = _load_doc(root)
    old_content = _content_blocks(old_doc["sections"])
    plan = _preview(root)
    assert plan["content_hash_before"] == plan["content_hash_after"] == EXAMPLES["preview"]["content_hash_before"]
    assert plan["block_counts_before"] == plan["block_counts_after"] == {"heading": 10, "para": 10, "note": 0, "quote": 0}
    assert plan["summary"]["content_preserved"] is True and plan["summary"]["content_blocks"] == 10
    assert len(old_content) == 10
    _apply(root, plan)
    doc = _load_doc(root)
    new_content = _content_blocks(doc["sections"])
    assert sorted(new_content) == sorted(old_content)
    assert len(new_content) == len(old_content) == 10
    assert sorted(b["id"] for s, _p, _d in _walk(doc["sections"]) for b in s["blocks"]) == \
        sorted(b["id"] for s, _p, _d in _walk(old_doc["sections"]) for b in s["blocks"])
    old_counts = {t: sum(1 for s, _p, _d in _walk(old_doc["sections"]) for b in s["blocks"] if b["type"] == t) for t in BLOCK_TYPES}
    new_counts = {t: sum(1 for s, _p, _d in _walk(doc["sections"]) for b in s["blocks"] if b["type"] == t) for t in BLOCK_TYPES}
    assert new_counts == old_counts == {"heading": 10, "para": 10, "note": 0, "quote": 0}
    assert ol._content_hash(doc["sections"]) == ol._content_hash(old_doc["sections"]) == plan["content_hash_before"]
    # 移动带多层子树的节点同样不丢块
    r2 = _copy_root(tmp_path / "subtree")
    p2 = _preview(r2, "sec-1.2", None, 0)
    assert p2["summary"]["content_blocks"] == 10
    _apply(r2, p2)
    d2 = _load_doc(r2)
    assert sorted(_content_blocks(d2["sections"])) == sorted(old_content)
    assert sorted(x["id"] for x in d2["xrefs"]) == sorted(x["id"] for x in old_doc["xrefs"])
    assert ol.verify(r2)["verified"] is True


# Q08
def test_q08_invalid_move_cycle_self_descendant_zero_write(tmp_path: Path) -> None:
    root = _copy_root(tmp_path)
    before = _snapshot(root)
    cycle_cases = [("sec-1.2", "sec-1.2", 0), ("sec-1.2", "sec-1.2.1", 0), ("sec-1", "sec-1.2.1", 0),
                   ("sec-1", "sec-1.2", 1)]
    for from_id, parent, index in cycle_cases:
        e = _app_err(lambda: ol.preview(root, from_id, parent, index), "NF-OL-001")
        assert ("环" in e.message) or ("自身" in e.message), e.message
        _err(_cli(root, "move-preview", "--id", from_id, "--parent", parent, "--index", str(index)), "NF-OL-001")
        _app_err(lambda: ol.apply(root, None, from_id=from_id, parent=parent, index=index, confirm=True,
                                  by=BY, at=AT, reason=REASON), "NF-OL-001")
    assert _snapshot(root) == before
    assert not (root / "outline-plans").exists() and not (root / "outline-receipts").exists()


# Q09
def test_q09_bad_parent_index_unknown_noop_illegal_zero_write(tmp_path: Path) -> None:
    root = _copy_root(tmp_path)
    before = _snapshot(root)
    bad = [("sec-1.2", "sec-2", 99), ("sec-1.2", "sec-2", -1), ("sec-1.2", "sec-2", True),
           ("sec-1.2", "sec-2", "0"), ("sec-1.2", "sec-99", 0), ("sec-1.2", "bogus", 0), ("sec-1.2", 123, 0),
           ("sec-99", "sec-2", 0), ("bad", "sec-2", 0), ("", "sec-2", 0), ("sec-1.2", "sec-2", 2.0)]
    for from_id, parent, index in bad:
        e = _app_err(lambda: ol.preview(root, from_id, parent, index), "NF-OL-001")
        assert e.message
    # no-op（先 detach 再 insert 后顺序/层级完全不变）
    for from_id, parent, index in [("sec-1.1", "sec-1", 0), ("sec-2", None, 1), ("sec-2.2", "sec-2", 1),
                                    ("sec-3", "root", 2)]:
        e = _app_err(lambda: ol.preview(root, from_id, parent, index), "NF-OL-001")
        assert "no-op" in e.message, e.message
    # CLI 也拒：越界 / 环 / no-op（exit 1、code NF-OL-001）
    _err(_cli(root, "move-preview", "--id", "sec-1.2", "--parent", "sec-2", "--index", "99"), "NF-OL-001")
    _err(_cli(root, "move-preview", "--id", "sec-1.2", "--parent", "sec-1.2.1", "--index", "0"), "NF-OL-001")
    _err(_cli(root, "move-preview", "--id", "sec-2", "--parent", "root", "--index", "1"), "NF-OL-001")
    _app_err(lambda: ol.apply(root, None, from_id="sec-1.2", parent="sec-2", index=99, confirm=True,
                              by=BY, at=AT, reason=REASON), "NF-OL-001")
    _app_err(lambda: ol.apply(root, None, from_id="sec-1.1", parent="sec-1", index=0, confirm=True,
                              by=BY, at=AT, reason=REASON), "NF-OL-001")
    assert _snapshot(root) == before
    # 合法边界：detach 后 index==len 允许（插到末尾）；index 0 允许
    p_end = _preview(root, "sec-1.2", "sec-2", 2)
    assert p_end["from_after"] == "sec-2.3"
    p_zero = _preview(root, "sec-1.2", "sec-2", 0)
    assert p_zero["from_after"] == "sec-2.1"
    # 同父内换位（不是 no-op）
    p_swap = _preview(root, "sec-1.1", "sec-1", 1)
    assert p_swap["from_after"] == "sec-1.2"
    assert [c["title"] for c in p_swap["after_tree"][0]["children"]] == ["架构", "范围"]
    assert _snapshot(root) == before


# Q10
def test_q10_apply_gates_stale_tamper_zero_write(tmp_path: Path) -> None:
    root = _copy_root(tmp_path)
    plan = _preview(root)
    before = _snapshot(root)

    def try_apply(**kw):
        args = dict(confirm=True, by=BY, at=AT, reason=REASON)
        args.update(kw)
        return ol.apply(root, plan, **args)

    _app_err(lambda: try_apply(confirm=False), "NF-OL-003")
    _app_err(lambda: try_apply(by=None), "NF-OL-003")
    _app_err(lambda: try_apply(by=""), "NF-OL-003")
    _app_err(lambda: try_apply(by=" bad "), "NF-OL-001")
    _app_err(lambda: try_apply(reason=None), "NF-OL-003")
    _app_err(lambda: try_apply(reason=""), "NF-OL-003")
    _app_err(lambda: try_apply(reason="   "), "NF-OL-001")
    _app_err(lambda: try_apply(reason="x" * 301), "NF-OL-001")
    _app_err(lambda: try_apply(at="not-a-time"), "NF-OL-001")
    _app_err(lambda: try_apply(expect_plan_digest="xyz"), "NF-OL-001")
    _app_err(lambda: ol.apply(root, None, confirm=True, by=BY, at=AT, reason=REASON), "NF-OL-001")  # 缺 move 参数
    assert _snapshot(root) == before
    # CLI 写闸
    base = ["move-apply", "--id", "sec-1.2", "--parent", "sec-2", "--index", "1"]
    _err(_cli(root, *base), "NF-OL-003")
    _err(_cli(root, *base, "--confirm"), "NF-OL-003")
    _err(_cli(root, *base, "--confirm", "--by", BY), "NF-OL-003")
    _err(_cli(root, *base, "--confirm", "--by", BY, "--reason", "   "), "NF-OL-001")
    assert _snapshot(root) == before

    # stale: expect_plan_digest 不符
    stale = _copy_root(tmp_path / "stale_expect")
    p = _preview(stale)
    snap = _snapshot(stale)
    _app_err(lambda: ol.apply(stale, p, confirm=True, by=BY, at=AT, reason=REASON,
                              expect_plan_digest="0" * 64), "NF-OL-005")
    assert _snapshot(stale) == snap
    # stale: preview 后文档被改（追加尾随换行也视为 stale）
    st = _copy_root(tmp_path / "stale_ws")
    p = _preview(st)
    with open(_doc_path(st), "ab") as fh:
        fh.write(b"\n")
    snap = _snapshot(st)
    e = _app_err(lambda: ol.apply(st, p, confirm=True, by=BY, at=AT, reason=REASON), "NF-OL-005")
    assert "stale" in e.message
    assert _snapshot(st) == snap
    _err(_cli(st, "move-apply", "--id", "sec-1.2", "--parent", "sec-2", "--index", "1", "--confirm",
              "--by", BY, "--at", AT, "--reason", REASON, "--expect-plan-digest", p["preview_digest"]), "NF-OL-005")
    assert _snapshot(st) == snap

    # tamper plan（内存）：改字段不改摘要 → 004
    tf = _copy_root(tmp_path / "tamper_plan")
    pf = _preview(tf)
    snap = _snapshot(tf)
    tp = copy.deepcopy(pf)
    tp["to"]["index"] = 0
    _app_err(lambda: ol.apply(tf, tp, confirm=True, by=BY, at=AT, reason=REASON), "NF-OL-004")
    tp2 = _resign_plan(tp)
    e = _app_err(lambda: ol.apply(tf, tp2, confirm=True, by=BY, at=AT, reason=REASON), "NF-OL-004")
    assert "重算" in e.message or "不一致" in e.message
    tp3 = copy.deepcopy(pf)
    tp3["summary"]["xref_changes"] = 0
    _app_err(lambda: ol.apply(tf, _resign_plan(tp3), confirm=True, by=BY, at=AT, reason=REASON), "NF-OL-004")
    tp4 = copy.deepcopy(pf)
    tp4["extra"] = 1
    _app_err(lambda: ol.apply(tf, tp4, confirm=True, by=BY, at=AT, reason=REASON), "NF-OL-004")
    assert _snapshot(tf) == snap
    _err(_cli(tf, "move-apply", "--plan", str(_save_json(tmp_path, "tamper_plan.json", tp)), "--confirm",
              "--by", BY, "--at", AT, "--reason", REASON), "NF-OL-004")
    assert _snapshot(tf) == snap

    # duplicate apply（同一计划只能一次；apply 后或 undo 后都拒）
    dup = _copy_root(tmp_path / "dup")
    pdup = _preview(dup)
    _apply(dup, pdup)
    snap = _snapshot(dup)
    _app_err(lambda: ol.apply(dup, pdup, confirm=True, by=BY, at=AT, reason=REASON), "NF-OL-003")
    _err(_cli(dup, "move-apply", "--plan", str(_save_json(tmp_path, "pdup.json", pdup)), "--confirm",
              "--by", BY, "--reason", REASON, "--at", AT), "NF-OL-003")
    assert _snapshot(dup) == snap


# Q11
def test_q11_receipt_history_versions_verify_show_list(tmp_path: Path) -> None:
    root = _copy_root(tmp_path)
    raw0 = _doc_path(root).read_bytes()
    plan = _preview(root)
    res = _apply(root, plan)
    raw1 = _doc_path(root).read_bytes()
    assert raw1 != raw0 and raw1.endswith(b"\n") and b"\r\n" not in raw1
    doc = _load_doc(root)
    _schema("nf-outline-doc/1", doc)
    assert doc["revision"] == 2 and len(doc["history"]) == 1
    h = doc["history"][0]
    assert h == {"revision": 2, "action": "move", "plan_id": plan["id"], "receipt_id": res["receipt_id"],
                 "from": "sec-1.2", "from_after": "sec-2.2", "parent_before": "sec-2", "parent_after": "sec-2",
                 "index": 1, "by": BY, "at": AT, "reason": REASON, "previous_digest": plan["base_doc_digest"]}
    assert res["receipt_id"] == EXAMPLES["apply"]["receipt_id"]
    assert res["receipt_digest"] == EXAMPLES["apply"]["receipt_digest"]
    assert res["revision"] == 2 and res["post_doc_digest"] == doc["doc_digest"] == EXAMPLES["apply"]["post_doc_digest"]
    assert res["post_doc_sha256"] == sha256_hex(raw1) == EXAMPLES["apply"]["post_doc_sha256"]
    assert res["apply_digest"] == EXAMPLES["apply"]["apply_digest"]
    assert res["apply_digest"] == digest({k: v for k, v in res.items() if k != "apply_digest"})
    plan_archive = root / "outline-plans" / (plan["id"] + ".json")
    rec_path = root / "outline-receipts" / (res["receipt_id"] + ".json")
    ver_path = root / res["old_version_path"]
    assert plan_archive.is_file() and rec_path.is_file() and ver_path.is_file()
    assert ver_path.read_bytes() == raw0
    assert not (root / "outline-undos").exists()
    rec = json.loads(rec_path.read_text(encoding="utf-8"))
    _schema("nf-outline-move-receipt/1", rec)
    assert rec["id"] == res["receipt_id"] and rec["plan_id"] == plan["id"] and rec["preview"] == plan
    assert base64.b64decode(rec["pre_state"]["content_b64"]) == raw0
    assert rec["pre_state"]["sha256"] == sha256_hex(raw0) and rec["pre_state"]["bytes"] == len(raw0)
    assert rec["post_state"]["sha256"] == sha256_hex(raw1) and rec["post_state"]["doc_digest"] == doc["doc_digest"]
    assert rec["post_state"]["revision"] == 2 and rec["by"] == BY and rec["at"] == AT and rec["reason"] == REASON
    assert rec["receipt_digest"] == digest({k: v for k, v in rec.items() if k != "receipt_digest"})
    assert rec["id"] == ol.receipt_id_for(rec["plan_id"], rec["plan_digest"], rec["by"], rec["at"], rec["reason"])
    assert json.loads(plan_archive.read_text(encoding="utf-8")) == plan
    assert rec["changes"] == [{"path": "outline-docs/outl_handbook.json", "before_sha256": sha256_hex(raw0),
                               "after_sha256": sha256_hex(raw1)}]
    v = ol.verify(root)
    _schema("nf-outline-verify/1", v)
    assert v["verified"] is True
    assert v["counts"] == {"docs": 1, "plans": 1, "receipts": 1, "undos": 0, "stale": 0, "invalid": 0}
    assert {it["kind"] + ":" + it["state"] for it in v["items"]} == {"doc:current", "plan:applied", "receipt:applied"}
    assert v["scope"] == {"kind": "all"}
    assert v["verify_digest"] == digest({k: v2 for k, v2 in v.items() if k != "verify_digest"})
    for target, kind in ((DOC_ID, "doc"), (plan["id"], "plan"), (res["receipt_id"], "receipt")):
        vt = ol.verify(root, target)
        _schema("nf-outline-verify/1", vt)
        assert vt["scope"] == {"kind": kind, "target": target} and vt["counts"]["stale"] == 0
    sd = ol.show(root, DOC_ID)
    _schema("nf-outline-show/1", sd)
    assert sd["target_kind"] == "doc" and sd["status"] == "current" and sd["doc"] == doc
    sp = ol.show(root, plan["id"])
    _schema("nf-outline-show/1", sp)
    assert sp["status"] == "applied" and sp["plan"] == plan and sp["receipt"] == rec and "undo" not in sp
    sr = ol.show(root, res["receipt_id"])
    _schema("nf-outline-show/1", sr)
    assert sr["status"] == "applied" and sr["receipt"] == rec and sr["current_doc_digest"] == doc["doc_digest"]
    assert sr["show_digest"] == digest({k: v2 for k, v2 in sr.items() if k != "show_digest"})
    ls = ol.list_all(root)
    _schema("nf-outline-list/1", ls)
    assert ls["counts"] == {"docs": 1, "plans": 1, "receipts": 1, "undos": 0, "invalid": 0}
    assert ls["docs"][0]["id"] == DOC_ID and ls["docs"][0]["sections"] == 10 and ls["docs"][0]["xrefs"] == 9
    assert ls["docs"][0]["revision"] == 2 and ls["docs"][0]["sha256"] == sha256_hex(raw1)
    assert ls["plans"][0]["status"] == "applied" and ls["receipts"][0]["status"] == "applied" and ls["invalid"] == []
    assert ls["list_digest"] == digest({k: v2 for k, v2 in ls.items() if k != "list_digest"})
    _ok(_cli(root, "show", res["receipt_id"]), "nf-outline-show/1")
    _ok(_cli(root, "show", DOC_ID), "nf-outline-show/1")
    lc = _ok(_cli(root, "list"), "nf-outline-list/1")
    assert lc["counts"]["receipts"] == 1
    vc = _ok(_cli(root, "verify"), "nf-outline-verify/1")
    assert vc["counts"]["receipts"] == 1 and vc["verified"] is True
    _ok(_cli(root, "verify", res["receipt_id"]), "nf-outline-verify/1")
    _ok(_cli(root, "verify", plan["id"]), "nf-outline-verify/1")
    # 外部 preview 计划 verify --plan
    fresh = _copy_root(tmp_path / "fresh")
    pf = _preview(fresh)
    vp = ol.verify(fresh, plan=pf)
    _schema("nf-outline-verify/1", vp)
    assert vp["scope"] == {"kind": "plan_input", "target": pf["id"]} and vp["counts"]["plans"] == 1
    # 空 root：list 返回空清单且不建目录
    empty = tmp_path / "empty_root"
    el = ol.list_all(empty)
    _schema("nf-outline-list/1", el)
    assert el["counts"] == {"docs": 0, "plans": 0, "receipts": 0, "undos": 0, "invalid": 0}
    assert not empty.exists()


# Q12
def test_q12_undo_exact_bytes_retained_repeat(tmp_path: Path) -> None:
    root = _copy_root(tmp_path)
    raw0 = _doc_path(root).read_bytes()
    plan = _preview(root)
    res = _apply(root, plan)
    u = _undo(root, res["receipt_id"])
    raw2 = _doc_path(root).read_bytes()
    assert raw2 == raw0  # 精确字节（含原缩进/LF 格式）
    assert u["restored_bytes"] == len(raw0) == EXAMPLES["undo"]["restored_bytes"]
    assert u["restored_sha256"] == sha256_hex(raw0) == EXAMPLES["undo"]["restored_sha256"]
    assert u["undo_id"] == EXAMPLES["undo"]["undo_id"] and u["undo_digest"] == EXAMPLES["undo"]["undo_digest"]
    assert u["undo_result_digest"] == EXAMPLES["undo"]["undo_result_digest"]
    assert u["restored_revision"] == 1 and u["restored_doc_digest"] == plan["base_doc_digest"]
    assert u["files"] == [{"path": "outline-docs/outl_handbook.json", "sha256": sha256_hex(raw0), "bytes": len(raw0)}]
    doc = _load_doc(root)
    _schema("nf-outline-doc/1", doc)
    assert doc["revision"] == 1 and doc["history"] == [] and doc["doc_digest"] == plan["base_doc_digest"]
    # receipt/plan/旧版本归档保留
    assert (root / "outline-plans" / (plan["id"] + ".json")).is_file()
    assert (root / "outline-receipts" / (res["receipt_id"] + ".json")).is_file()
    assert (root / "outline-docs" / "versions" / DOC_ID / "v1.json").read_bytes() == raw0
    upath = root / "outline-undos" / (res["receipt_id"] + ".json")
    assert upath.is_file() and u["undo_path"] == "outline-undos/" + res["receipt_id"] + ".json"
    undo_rec = json.loads(upath.read_text(encoding="utf-8"))
    _schema("nf-outline-move-undo/1", undo_rec)
    assert undo_rec["id"] == u["undo_id"] and undo_rec["undo_digest"] == u["undo_digest"]
    assert undo_rec["by"] == UBY and undo_rec["at"] == UAT and undo_rec["reason"] == UREASON
    assert undo_rec["doc_id"] == DOC_ID and undo_rec["restored_revision"] == 1
    assert undo_rec["undo_digest"] == digest({k: v for k, v in undo_rec.items() if k != "undo_digest"})
    assert ol.show(root, res["receipt_id"])["status"] == "undone"
    assert ol.show(root, plan["id"])["status"] == "undone"
    su = ol.show(root, u["undo_id"])
    _schema("nf-outline-show/1", su)
    assert su["status"] == "undone" and su["undo"] == undo_rec and su["target_kind"] == "undo"
    v = ol.verify(root)
    _schema("nf-outline-verify/1", v)
    assert v["counts"] == {"docs": 1, "plans": 1, "receipts": 1, "undos": 1, "stale": 0, "invalid": 0}
    assert {it["kind"] + ":" + it["state"] for it in v["items"]} == {
        "doc:current", "plan:undone", "receipt:undone", "undo:undone"}
    assert ol.verify(root, u["undo_id"])["counts"]["undos"] == 1
    ls = ol.list_all(root)
    assert ls["undos"][0]["status"] == "undone" and ls["receipts"][0]["status"] == "undone"
    assert ls["plans"][0]["status"] == "undone" and ls["counts"]["invalid"] == 0
    # 重复 undo / 缺 confirm → 003 零写
    snap = _snapshot(root)
    _app_err(lambda: _undo(root, res["receipt_id"]), "NF-OL-003")
    _app_err(lambda: ol.undo(root, res["receipt_id"]), "NF-OL-003")
    _err(_cli(root, "undo", res["receipt_id"], "--confirm", "--by", UBY, "--at", UAT, "--reason", UREASON), "NF-OL-003")
    assert _snapshot(root) == snap
    # undo 后同一文档状态再按当前文档重算同一个 move → 同一 plan_id，已有回执 → 重复 apply 003 零写
    _app_err(lambda: ol.apply(root, None, from_id="sec-1.2", parent="sec-2", index=1, confirm=True,
                              by=BY, at=AT, reason=REASON), "NF-OL-003")
    assert _snapshot(root) == snap
    # undo 后可以重新 preview 另一个 move 并 apply（revision 再次 1→2；旧版本归档仍是原始字节）
    p2 = _preview(root, "sec-3", None, 0)
    assert p2["id"] != plan["id"] and p2["from_after"] == "sec-1"
    r2 = _apply(root, p2)
    d2 = _load_doc(root)
    assert d2["revision"] == 2 and len(d2["history"]) == 1 and d2["history"][0]["plan_id"] == p2["id"]
    assert (root / "outline-docs" / "versions" / DOC_ID / "v1.json").read_bytes() == raw0
    assert r2["receipt_id"] != res["receipt_id"]
    v2 = ol.verify(root)
    _schema("nf-outline-verify/1", v2)
    assert v2["verified"] is True and v2["counts"]["receipts"] == 2 and v2["counts"]["undos"] == 1


# Q13
def test_q13_stale_after_change_and_tamper_zero_write(tmp_path: Path) -> None:
    root = _copy_root(tmp_path / "stale")
    plan = _preview(root)
    res = _apply(root, plan)
    raw1 = _doc_path(root).read_bytes()
    _doc_path(root).write_bytes(raw1 + b"\n")  # 有效文档同一语义、字节已变（apply 后再改）
    snap = _snapshot(root)
    e = _app_err(lambda: _undo(root, res["receipt_id"]), "NF-OL-005")
    assert ("stale" in e.message) or ("不等于" in e.message), e.message
    _err(_cli(root, "undo", res["receipt_id"], "--confirm"), "NF-OL-005")
    _app_err(lambda: ol.verify(root, res["receipt_id"]), "NF-OL-005")
    _app_err(lambda: ol.verify(root, plan["id"]), "NF-OL-005")
    assert _snapshot(root) == snap
    v = ol.verify(root)
    _schema("nf-outline-verify/1", v)
    assert v["verified"] is True and v["counts"]["stale"] >= 2 and v["counts"]["receipts"] == 1
    _doc_path(root).write_bytes(raw1)  # 恢复
    # 改回执（by 改了）→ id 派生/摘要不符 → 004，零写
    recp = root / "outline-receipts" / (res["receipt_id"] + ".json")
    rec_orig = recp.read_bytes()
    rec = json.loads(rec_orig)
    rec["by"] = "mallory"
    recp.write_bytes((json.dumps(rec, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
    snap = _snapshot(root)
    _app_err(lambda: ol.show(root, res["receipt_id"]), "NF-OL-004")
    _app_err(lambda: ol.verify(root, res["receipt_id"]), "NF-OL-004")
    _app_err(lambda: ol.verify(root), "NF-OL-004")
    _app_err(lambda: _undo(root, res["receipt_id"]), "NF-OL-004")
    _err(_cli(root, "verify"), "NF-OL-004")
    assert _snapshot(root) == snap
    recp.write_bytes(rec_orig)
    # 改计划存档
    plp = root / "outline-plans" / (plan["id"] + ".json")
    pl_orig = plp.read_bytes()
    pl = json.loads(pl_orig)
    pl["to"]["index"] = 0
    plp.write_bytes((json.dumps(pl, ensure_ascii=False) + "\n").encode("utf-8"))
    snap = _snapshot(root)
    _app_err(lambda: ol.show(root, res["receipt_id"]), "NF-OL-004")
    _app_err(lambda: ol.verify(root), "NF-OL-004")
    _app_err(lambda: _undo(root, res["receipt_id"]), "NF-OL-004")
    assert _snapshot(root) == snap
    plp.write_bytes(pl_orig)
    # 撤销后改撤销记录
    u = _undo(root, res["receipt_id"])
    up = root / "outline-undos" / (res["receipt_id"] + ".json")
    u_orig = up.read_bytes()
    uj = json.loads(u_orig)
    uj["reason"] = "手工改动"
    up.write_bytes((json.dumps(uj, ensure_ascii=False) + "\n").encode("utf-8"))
    snap = _snapshot(root)
    _app_err(lambda: ol.show(root, u["undo_id"]), "NF-OL-004")
    _app_err(lambda: ol.verify(root, u["undo_id"]), "NF-OL-004")
    _app_err(lambda: ol.verify(root), "NF-OL-004")
    assert _snapshot(root) == snap
    up.write_bytes(u_orig)
    assert ol.verify(root)["counts"]["stale"] == 0
    # 自签伪造回执（id 与 receipt_digest 均按伪造内容复算）→ 证据不一致 004
    recf = json.loads(rec_orig)
    recf["by"] = "forger"
    recf["id"] = ol.receipt_id_for(recf["plan_id"], recf["plan_digest"], recf["by"], recf["at"], recf["reason"])
    recf["receipt_digest"] = digest({k: v for k, v in recf.items() if k != "receipt_digest"})
    forged_path = root / "outline-receipts" / (recf["id"] + ".json")
    forged_path.write_bytes((json.dumps(recf, ensure_ascii=False) + "\n").encode("utf-8"))
    snap = _snapshot(root)
    _app_err(lambda: ol.show(root, recf["id"]), "NF-OL-004")
    _app_err(lambda: ol.verify(root), "NF-OL-004")
    _app_err(lambda: _undo(root, recf["id"]), "NF-OL-004")
    assert _snapshot(root) == snap
    forged_path.unlink()
    # 改文档（title 改了但不复算 doc_digest）
    r2 = _copy_root(tmp_path / "doctamper")
    d = _load_doc(r2)
    d["title"] = "被改标题"
    _doc_path(r2).write_bytes((json.dumps(d, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
    snap = _snapshot(r2)
    _app_err(lambda: ol.preview(r2, *MOVE), "NF-OL-004")
    _app_err(lambda: ol.verify(r2), "NF-OL-004")
    _err(_cli(r2, "move-preview", "--id", "sec-1.2", "--parent", "sec-2", "--index", "1"), "NF-OL-004")
    assert _snapshot(r2) == snap
    # 自签新文档（title 与 doc_digest 一致复算）是有效的另一份文档 → 旧计划 stale 005 零写
    r3 = _copy_root(tmp_path / "resign")
    p3 = _preview(r3)
    d = _load_doc(r3)
    d["title"] = "被改标题"
    d["doc_digest"] = digest({k: v for k, v in d.items() if k != "doc_digest"})
    _doc_path(r3).write_bytes((json.dumps(d, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
    snap = _snapshot(r3)
    _app_err(lambda: ol.apply(r3, p3, confirm=True, by=BY, at=AT, reason=REASON), "NF-OL-005")
    _app_err(lambda: ol.verify(r3, plan=p3), "NF-OL-005")
    assert _snapshot(r3) == snap
    # list 对坏存档不静默跳过
    bad = root / "outline-receipts" / "junk.json"
    bad.write_text("not json", encoding="utf-8")
    ls = ol.list_all(root)
    _schema("nf-outline-list/1", ls)
    assert ls["counts"]["invalid"] == 1 and ls["invalid"][0]["kind"] == "receipt"
    assert ls["invalid"][0]["file"] == "outline-receipts/junk.json"
    bad.unlink()


# Q14
def test_q14_cli_performance_regression_lf(tmp_path: Path) -> None:
    _perf_env = perf_gate.preflight()
    perf_results: list = []
    root = _copy_root(tmp_path / "cli")
    plan = _preview(root)
    plan_file = _save_json(tmp_path, "plan.json", plan)
    cli_plan = _ok(_cli(root, "move-preview", "--id", "sec-1.2", "--parent", "sec-2", "--index", "1"),
                   "nf-outline-move-preview/1")
    assert cli_plan == plan
    res = _ok(_cli(root, "move-apply", "--plan", str(plan_file), "--expect-plan-digest", plan["preview_digest"],
                   "--confirm", "--by", BY, "--at", AT, "--reason", REASON), "nf-outline-move-apply-result/1")
    assert res["receipt_id"] == EXAMPLES["apply"]["receipt_id"]
    rec_path = root / "outline-receipts" / (res["receipt_id"] + ".json")
    _schema("nf-outline-move-receipt/1", json.loads(rec_path.read_text(encoding="utf-8")))
    sr = _ok(_cli(root, "show", res["receipt_id"]), "nf-outline-show/1")
    assert sr["status"] == "applied"
    vv = _ok(_cli(root, "verify", res["receipt_id"]), "nf-outline-verify/1")
    assert vv["verified"] is True and vv["counts"]["receipts"] == 1
    human = _cli(root, "show", res["receipt_id"], human=True)
    assert human.returncode == 0 and "status=applied" in human.stdout and "outline show" in human.stdout
    ur = _ok(_cli(root, "undo", res["receipt_id"], "--expect-receipt-digest", res["receipt_digest"], "--confirm",
                  "--by", UBY, "--at", UAT, "--reason", UREASON), "nf-outline-move-undo-result/1")
    assert ur["undo_id"] == EXAMPLES["undo"]["undo_id"]
    assert _doc_path(root).read_bytes() == _doc_path(FX_ROOT).read_bytes()
    _schema("nf-outline-move-undo/1", json.loads((root / "outline-undos" / (res["receipt_id"] + ".json")).read_text(encoding="utf-8")))
    assert _ok(_cli(root, "verify", res["receipt_id"]), "nf-outline-verify/1")["counts"]["undos"] == 1
    lst = _ok(_cli(root, "list"), "nf-outline-list/1")
    assert lst["counts"]["undos"] == 1 and lst["counts"]["invalid"] == 0
    # CLI 错误码
    r = _copy_root(tmp_path / "cli_err")
    tp = copy.deepcopy(plan)
    tp["to"]["index"] = 0
    tp_file = _save_json(tmp_path, "tamper_plan.json", tp)
    _err(_cli(r, "move-apply", "--plan", str(tp_file), "--confirm", "--by", BY, "--reason", REASON), "NF-OL-004")
    _err(_cli(r, "move-apply", "--plan", str(plan_file), "--confirm", "--by", BY, "--reason", REASON,
              "--expect-plan-digest", "0" * 64), "NF-OL-005")
    _err(_cli(r, "move-apply", "--plan", str(plan_file), "--by", BY, "--reason", REASON), "NF-OL-003")
    _err(_cli(r, "move-preview", "--id", "sec-1.2", "--parent", "sec-1.2.1", "--index", "0"), "NF-OL-001")
    _err(_cli(r, "show", "omr_0000000000000000"), "NF-OL-002")
    _err(_cli(r, "show", "garbage"), "NF-OL-001")
    assert _snapshot(r) == _snapshot(FX_ROOT)
    # apply 按当前文档重算 + --plan - stdin
    r2 = _copy_root(tmp_path / "cli_recompute")
    res2 = _ok(_cli(r2, "move-apply", "--id", "sec-1.2", "--parent", "sec-2", "--index", "1", "--confirm",
                    "--by", BY, "--at", AT, "--reason", REASON), "nf-outline-move-apply-result/1")
    assert res2["receipt_id"] == EXAMPLES["apply"]["receipt_id"]
    r3 = _copy_root(tmp_path / "cli_stdin")
    res3 = _ok(_cli(r3, "move-apply", "--plan", "-", "--confirm", "--by", BY, "--at", AT, "--reason", REASON,
                    stdin=json.dumps(plan, ensure_ascii=False).encode("utf-8")), "nf-outline-move-apply-result/1")
    assert res3["receipt_id"] == res2["receipt_id"]
    p3 = _preview(r3, "sec-2.2", None, 0)
    vp = ol.verify(r3, plan=p3)
    _schema("nf-outline-verify/1", vp)
    assert vp["scope"] == {"kind": "plan_input", "target": p3["id"]}
    vpc = _ok(_cli(r3, "verify", "--plan", _save_json(tmp_path, "external_plan.json", p3)),
              "nf-outline-verify/1")
    assert vpc["verified"] is True

    # ---- 性能：310 sections / 620 blocks / 310 xrefs 的大纲
    def make_big(n_chapters: int = 10, n_sections: int = 6, n_sub: int = 4) -> list:
        sections = []
        for c in range(1, n_chapters + 1):
            subs = []
            for s in range(1, n_sections + 1):
                kids = []
                for t in range(1, n_sub + 1):
                    num = str(c) + "." + str(s) + "." + str(t)
                    title = "小节 " + num
                    kids.append({"id": "sec-" + num, "number": num, "title": title, "children": [],
                                 "blocks": [{"id": "hd_big_" + str(c) + "_" + str(s) + "_" + str(t), "type": "heading",
                                             "text": num + " " + title},
                                            {"id": "blk_big_" + str(c) + "_" + str(s) + "_" + str(t), "type": "para",
                                             "text": "第 " + num + " 节正文，引用见后续说明。"}]})
                num = str(c) + "." + str(s)
                title = "小节 " + num
                subs.append({"id": "sec-" + num, "number": num, "title": title, "children": kids,
                             "blocks": [{"id": "hd_big_" + str(c) + "_" + str(s), "type": "heading", "text": num + " " + title},
                                        {"id": "blk_big_" + str(c) + "_" + str(s), "type": "para", "text": "第 " + num + " 节说明。"}]})
            num = str(c)
            title = "章 " + num
            sections.append({"id": "sec-" + num, "number": num, "title": title, "children": subs,
                             "blocks": [{"id": "hd_big_" + str(c), "type": "heading", "text": num + " " + title},
                                        {"id": "blk_big_" + str(c), "type": "para", "text": "第 " + num + " 章概述。"}]})
        return sections

    sections = make_big()
    all_secs = [(s["id"], s["number"], s["title"], s["blocks"][1]["id"]) for s, _p, _d in _walk(sections)]
    xrefs = []
    for i, (sid, num, title, bid) in enumerate(all_secs):
        target = all_secs[(i * 7 + 3) % len(all_secs)]
        xrefs.append({"id": "xr_big_" + str(i), "from": bid, "to": target[0], "label": target[1] + " " + target[2]})
    big_doc = {"schema": "nf-outline-doc/1", "id": "outl_big", "title": "大型手册", "revision": 1,
               "sections": sections, "xrefs": xrefs, "history": [], "doc_digest": ""}
    big_doc["doc_digest"] = digest({k: v for k, v in big_doc.items() if k != "doc_digest"})
    br = tmp_path / "big_root"
    (br / "outline-docs").mkdir(parents=True)
    big_path = br / "outline-docs" / "outl_big.json"
    big_path.write_bytes((json.dumps(big_doc, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
    orig_big = big_path.read_bytes()
    t0 = time.perf_counter()
    pb = ol.preview(br, "sec-3.2", "sec-7", 1)
    t_prev = time.perf_counter() - t0
    _schema("nf-outline-move-preview/1", pb)
    assert ol.preview(br, "sec-3.2", "sec-7", 1) == pb
    assert pb["summary"]["sections"] == 310 and pb["summary"]["content_blocks"] == 310
    assert pb["summary"]["xrefs"] == 310 and pb["summary"]["xrefs_resolved"] == 310
    assert pb["summary"]["content_preserved"] is True
    assert pb["content_hash_before"] == pb["content_hash_after"]
    assert len(pb["id_changes"]) > 20 and len(pb["xref_changes"]) > 20
    assert len(pb["body_heading_changes"]) == len(pb["id_changes"])
    t0 = time.perf_counter()
    rb = _apply(br, pb)
    t_app = time.perf_counter() - t0
    t0 = time.perf_counter()
    vb = ol.verify(br)
    t_ver = time.perf_counter() - t0
    _schema("nf-outline-verify/1", vb)
    assert vb["verified"] is True and vb["counts"]["docs"] == 1 and vb["counts"]["receipts"] == 1
    assert vb["counts"]["stale"] == 0
    t0 = time.perf_counter()
    _undo(br, rb["receipt_id"])
    t_undo = time.perf_counter() - t0
    assert big_path.read_bytes() == orig_big == (br / "outline-docs" / "versions" / "outl_big" / "v1.json").read_bytes()
    perf_results.append(perf_gate.check_samples("v7_30_e2e.t_prev.max", budget_ms=5000.0, metric="max", samples_ms=[(t_prev) * 1000.0], environment=_perf_env))
    perf_results.append(perf_gate.check_samples("v7_30_e2e.t_app.max", budget_ms=5000.0, metric="max", samples_ms=[(t_app) * 1000.0], environment=_perf_env))
    perf_results.append(perf_gate.check_samples("v7_30_e2e.t_ver.max", budget_ms=10000.0, metric="max", samples_ms=[(t_ver) * 1000.0], environment=_perf_env))
    perf_results.append(perf_gate.check_samples("v7_30_e2e.t_undo.max", budget_ms=5000.0, metric="max", samples_ms=[(t_undo) * 1000.0], environment=_perf_env))

    # 前序回归：命令/错误码仍可用；空 root list 不建目录
    assert run_cli("term-change", "--help").returncode == 0
    assert run_cli("refactor", "--help").returncode == 0
    assert run_cli("--help").returncode == 0
    empty = tmp_path / "zero_root"
    el = _ok(_cli(empty, "list"), "nf-outline-list/1")
    assert el["counts"]["docs"] == 0 and not empty.exists()

    # 新增/修改文本一律 LF 无 BOM
    touched = [REPO / "app" / "cli" / "nf_app" / "outline.py",
               REPO / "app" / "cli" / "nf_app" / "commands" / "outline_cmd.py",
               REPO / "app" / "cli" / "nf_app" / "cli.py",
               REPO / "app" / "tests" / "test_v7_30_e2e.py",
               REPO / "app" / "schema" / "error_codes.json",
               REPO / "app" / "docs" / "CLI.md", PLAN_DOC]
    touched += sorted(OL_SCHEMA_DIR.glob("*.json")) + sorted(FX_DIR.rglob("*"))
    for p in touched:
        if p.is_file():
            data = p.read_bytes()
            assert not data.startswith(b"\xef\xbb\xbf"), p
            assert b"\r\n" not in data, p
            data.decode("utf-8")
    perf_gate.enforce(perf_results)
