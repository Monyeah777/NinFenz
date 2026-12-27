"""V7-31 重复内容合并（duplicate content merge）e2e（14 道）。

覆盖 S1–S5 与方案 §3 的 14 项：S1 closed schema / 夹具 / §93 + §10；S2 多真实文档 exact/near 分组、每处
path/pointer/block_id 可定位、scan 只读零写不硬拦；S3 normalization/shingle/threshold 可复算 + explain +
similarity 0..1 + digest 确定；S4 merge-to-shared 真共享块（V7-24 兼容 shared-blocks/<sbl> + versions）+
组内出现替换为 shared_block_ref、其他块不变、receipt 逐路径 old/new + pre_state 原字节 + 历史；S5 undo 精确
字节 + 归档新建共享块 + stale/tamper + CLI/show/list/verify + 性能/回归/LF。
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
from nf_app import duplicate as dup  # noqa: E402
from nf_app import shared_block as sb  # noqa: E402
from nf_app.canonical import canonical_bytes, digest, sha256_hex  # noqa: E402
from nf_app.errors import AppError  # noqa: E402
import perf_gate

PLAN_DOC = REPO / ".nf-logs" / "plans" / "2026-12-15_V7-31_DUPLICATE_CONTENT_MERGE_TOP_BENCHMARK.md"
DUP_SCHEMA_DIR = SCHEMA_DIR / "duplicate"
FX_DIR = REPO / "app" / "fixtures" / "duplicate"
FX_ROOT = FX_DIR / "root"
DOCS_DIR = FX_ROOT / "duplicate-docs"
EXAMPLES = json.loads((FX_DIR / "examples.json").read_text(encoding="utf-8"))
SCHEMA_FILES = sorted([
    "nf-duplicate-doc.schema.json", "nf-duplicate-scan.schema.json", "nf-duplicate-plan.schema.json",
    "nf-duplicate-receipt.schema.json", "nf-duplicate-undo.schema.json", "nf-duplicate-merge-result.schema.json",
    "nf-duplicate-undo-result.schema.json", "nf-duplicate-show.schema.json", "nf-duplicate-list.schema.json",
    "nf-duplicate-verify.schema.json",
])
DUP_CODES = {"NF-DUP-001": 1, "NF-DUP-002": 2, "NF-DUP-003": 1, "NF-DUP-004": 3, "NF-DUP-005": 3}
CODES = {c["code"]: c for c in json.loads((SCHEMA_DIR / "error_codes.json").read_text(encoding="utf-8"))["codes"]}
SCHEMA_BY_ID = {
    "nf-duplicate-doc/1": "nf-duplicate-doc.schema.json",
    "nf-duplicate-scan/1": "nf-duplicate-scan.schema.json",
    "nf-duplicate-plan/1": "nf-duplicate-plan.schema.json",
    "nf-duplicate-receipt/1": "nf-duplicate-receipt.schema.json",
    "nf-duplicate-undo/1": "nf-duplicate-undo.schema.json",
    "nf-duplicate-merge-result/1": "nf-duplicate-merge-result.schema.json",
    "nf-duplicate-undo-result/1": "nf-duplicate-undo-result.schema.json",
    "nf-duplicate-show/1": "nf-duplicate-show.schema.json",
    "nf-duplicate-list/1": "nf-duplicate-list.schema.json",
    "nf-duplicate-verify/1": "nf-duplicate-verify.schema.json",
}
VALIDATORS: dict[str, Draft202012Validator] = {}
M = EXAMPLES["merge"]
BY, AT, REASON = M["by"], M["at"], M["reason"]
UBY, UAT, UREASON = EXAMPLES["undo"]["by"], EXAMPLES["undo"]["at"], EXAMPLES["undo"]["reason"]
GROUP_A, GROUP_B, GROUP_NEAR = [g["id"] for g in EXAMPLES["scan"]["groups"]]
BLOCK_KEYS_REF = {"id", "type", "block_id", "revision", "digest"}

# fixture 原文（与 app/fixtures/duplicate/root/duplicate-docs/*.json 一致；前导/尾随空白用于 exact 正规化）
A = "星桥平台的数据接入遵循统一登记、统一校验与统一审计三项原则，任何新数据源在进入生产环境前都必须完成登记。"
B = "每一次数据同步都会生成独立的审计记录，记录内容包括来源系统、目标表、同步时间以及处理的数据行数，便于事后追溯。"
C1 = "在本地开发环境中，可以使用离线模式启动控制台，此时所有校验仍会在本地执行，但不会向远端服务发送任何请求。"
C2 = "在本地开发环境中，可以使用离线模式启动控制台，此时所有校验仍会在本地执行，但不会向远端服务发送任何网络请求。"
C3 = "在本地开发环境中，可以使用离线模式启动控制台，此时所有校验仍会在本地执行，但不会向远端服务发送网络请求。"
A2 = "  " + A + "\n"


def _validator(name: str) -> Draft202012Validator:
    name = SCHEMA_BY_ID.get(name, name)
    if name not in VALIDATORS:
        schema = json.loads((DUP_SCHEMA_DIR / name).read_text(encoding="utf-8"))
        Draft202012Validator.check_schema(schema)
        VALIDATORS[name] = Draft202012Validator(schema)
    return VALIDATORS[name]


def _schema(name: str, obj) -> None:
    errs = sorted(_validator(name).iter_errors(obj), key=lambda e: list(e.path))
    assert not errs, (name, [e.message for e in errs[:8]], json.dumps(obj, ensure_ascii=False)[:1200])


def _cli(root: Path, *args: str, human: bool = False, stdin: bytes | None = None):
    prefix = ("duplicate", "--root", str(root)) if human else ("--json", "duplicate", "--root", str(root))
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
    assert res.returncode == DUP_CODES[code], (code, res.returncode, DUP_CODES[code])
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


def _docs(root: Path) -> dict[str, dict]:
    return {p.stem: json.loads(p.read_text(encoding="utf-8")) for p in sorted((root / "duplicate-docs").glob("*.json"))}


def _doc(root: Path, doc_id: str) -> dict:
    return json.loads((root / "duplicate-docs" / (doc_id + ".json")).read_text(encoding="utf-8"))


def _write_json(path: Path, obj) -> None:
    path.write_bytes((json.dumps(obj, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))


def _save_json(tmp_path: Path, name: str, obj) -> Path:
    p = tmp_path / name
    _write_json(p, obj)
    return p


def _ptr(doc: dict, pointer: str):
    assert pointer.startswith("/blocks/")
    return doc["blocks"][int(pointer.split("/")[-1])]


def _resign_plan(plan: dict) -> dict:
    p = copy.deepcopy(plan)
    p["id"] = "dpl_" + dup._dg({k: v for k, v in p.items() if k not in ("id", "plan_digest")})[:16]
    p["plan_digest"] = dup._dg({k: v for k, v in p.items() if k != "plan_digest"})
    return p


def _resign_receipt(rec: dict) -> dict:
    r = copy.deepcopy(rec)
    r["id"] = "drc_" + dup._dg({k: v for k, v in r.items() if k not in ("id", "receipt_digest")})[:16]
    r["receipt_digest"] = dup._dg({k: v for k, v in r.items() if k != "receipt_digest"})
    return r


def _resign_doc(doc: dict) -> dict:
    d = copy.deepcopy(doc)
    d["doc_digest"] = dup._doc_digest(d)
    return d


def _scan(root: Path = FX_ROOT, **kw) -> dict:
    s = dup.scan(root, **kw)
    _schema("nf-duplicate-scan/1", s)
    return s


def _merge(root: Path, group_id: str = GROUP_A, **kw) -> dict:
    args = dict(confirm=True, by=BY, at=AT, reason=REASON)
    args.update(kw)
    res = dup.merge(root, group_id, **args)
    _schema("nf-duplicate-merge-result/1", res)
    return res


def _undo(root: Path, receipt_id: str, **kw) -> dict:
    args = dict(confirm=True, by=UBY, at=UAT, reason=UREASON)
    args.update(kw)
    res = dup.undo(root, receipt_id, **args)
    _schema("nf-duplicate-undo-result/1", res)
    return res


def _assert_closed(schema, where: str = "") -> None:
    if isinstance(schema, dict):
        if schema.get("type") == "object" or "properties" in schema:
            assert schema.get("additionalProperties") is False, where
        for k, v in schema.items():
            _assert_closed(v, where + "/" + str(k))
    elif isinstance(schema, list):
        for i, v in enumerate(schema):
            _assert_closed(v, where + "/" + str(i))


def _add_doc(root: Path, doc_id: str, title: str, blocks: list[dict]) -> dict:
    doc = {"schema": "nf-duplicate-doc/1", "id": doc_id, "title": title, "revision": 1, "blocks": blocks,
           "doc_digest": ""}
    doc["doc_digest"] = dup._doc_digest(doc)
    p = root / "duplicate-docs" / (doc_id + ".json")
    p.parent.mkdir(parents=True, exist_ok=True)
    _write_json(p, doc)
    return doc


# Q01
def test_q01_schema_fixtures_help_errors_docs() -> None:
    assert SCHEMA_FILES == sorted(p.name for p in DUP_SCHEMA_DIR.glob("*.schema.json"))
    for name in SCHEMA_FILES:
        schema = json.loads((DUP_SCHEMA_DIR / name).read_text(encoding="utf-8"))
        _assert_closed(schema, name)
        _validator(name)  # Draft202012Validator.check_schema
        assert schema.get("additionalProperties") is False, name
    show = json.loads((DUP_SCHEMA_DIR / "nf-duplicate-show.schema.json").read_text(encoding="utf-8"))
    for k in ("scan", "plan", "receipt", "undo"):
        assert show["$defs"][k]["additionalProperties"] is False, k
    # 夹具：三份真实 nf-duplicate-doc/1 文档
    for d in EXAMPLES["documents"]:
        p = FX_ROOT / d["path"]
        raw = p.read_bytes()
        doc = json.loads(raw.decode("utf-8"))
        _schema("nf-duplicate-doc/1", doc)
        assert doc["id"] == d["id"] and doc["doc_digest"] == d["doc_digest"]
        assert dup._doc_digest(doc) == doc["doc_digest"]
        assert sha256_hex(raw) == d["sha256"] and len(raw) == d["bytes"]
        assert b"\r\n" not in raw
    assert sorted(p.name for p in DOCS_DIR.glob("*.json")) == ["doc_guide.json", "doc_handbook.json", "doc_release.json"]
    for p in [q for q in FX_DIR.rglob("*") if q.is_file()] + [q for q in DUP_SCHEMA_DIR.rglob("*") if q.is_file()]:
        raw = p.read_bytes()
        assert not raw.startswith(b"\xef\xbb\xbf"), p
        assert b"\r\n" not in raw, p
    scan = _scan()
    assert scan["id"] == EXAMPLES["scan"]["id"] and scan["scan_digest"] == EXAMPLES["scan"]["scan_digest"]
    assert scan["root_digest"] == EXAMPLES["scan"]["root_digest"]
    assert scan["counts"] == EXAMPLES["scan"]["counts"]
    assert [(g["id"], g["kind"], g["similarity_ppm"], [o["id"] for o in g["occurrences"]]) for g in scan["groups"]] == [
        (g["id"], g["kind"], g["similarity_ppm"], g["occurrences"]) for g in EXAMPLES["scan"]["groups"]]
    # 错误码登记
    for code, exit_code in DUP_CODES.items():
        assert code in CODES, code
        row = CODES[code]
        assert row["severity"] == "error" and row["exit"] == exit_code, row
        assert row["message"] and row["fix"], row
    for code in ("NF-SB-006", "NF-OL-004", "NF-TCP-004"):
        assert code in CODES, code
    top = run_cli("duplicate", "--help")
    assert top.returncode == 0, top.stderr[:500]
    for verb in ("scan", "merge", "show", "list", "undo", "verify"):
        assert verb in top.stdout, verb
        hv = run_cli("duplicate", verb, "--help")
        assert hv.returncode == 0, (verb, hv.stderr[:500])
    cli_md = (REPO / "app" / "docs" / "CLI.md").read_bytes()
    assert b"\r\n" not in cli_md
    cli_text = cli_md.decode("utf-8")
    assert "## 93." in cli_text and "nf duplicate" in cli_text
    assert "nf-duplicate-scan/1" in cli_text and "test_v7_31_e2e.py" in cli_text
    plan_doc = PLAN_DOC.read_bytes()
    assert b"\r\n" not in plan_doc
    plan_text = plan_doc.decode("utf-8")
    assert "## 10." in plan_text and EXAMPLES["merge"]["receipt_id"] in plan_text and "task-99" in plan_text
    # 新写/修改的代码/测试/方案/LF（app/schema、app/docs 不在 hygiene ROOTS，也一并核 LF）
    for rel in ("app/cli/nf_app/duplicate.py", "app/cli/nf_app/commands/duplicate_cmd.py",
                "app/tests/test_v7_31_e2e.py", "app/schema/error_codes.json", "app/docs/CLI.md",
                ".nf-logs/plans/2026-12-15_V7-31_DUPLICATE_CONTENT_MERGE_TOP_BENCHMARK.md"):
        raw = (REPO / rel).read_bytes()
        assert not raw.startswith(b"\xef\xbb\xbf"), rel
        assert b"\r\n" not in raw, rel


# Q02
def test_q02_exact_groups_locations_zero_write(tmp_path: Path) -> None:
    root = tmp_path / "root"
    shutil.copytree(FX_ROOT, root)
    before = _snapshot(root)
    scan = _scan(root)
    assert _snapshot(root) == before  # 只读零写（不建目录/不改文档）
    assert _scan(root) == scan  # 确定性
    assert not (root / "duplicate-scans").exists() and not (root / "shared-blocks").exists()
    c = scan["counts"]
    assert (c["documents"], c["blocks"], c["groups"], c["groups_exact"], c["groups_near"], c["occurrences"],
            c["skipped_tiny"], c["skipped_refs"]) == (3, 14, 3, 2, 1, 8, 2, 0)
    docs = _docs(root)
    by_id = {g["id"]: g for g in scan["groups"]}
    ga = by_id[GROUP_A]
    gb = by_id[GROUP_B]
    assert ga["kind"] == "exact" and gb["kind"] == "exact"
    assert ga["similarity"] == 1.0 and ga["similarity_ppm"] == 1_000_000
    assert gb["similarity"] == 1.0 and gb["similarity_ppm"] == 1_000_000
    assert [(o["doc_id"], o["block_id"]) for o in ga["occurrences"]] == [
        ("doc_guide", "g_intro"), ("doc_handbook", "h_intro"), ("doc_release", "r_intro")]
    assert [(o["doc_id"], o["block_id"]) for o in gb["occurrences"]] == [
        ("doc_guide", "g_audit"), ("doc_handbook", "h_audit")]
    assert [o["text"] for o in ga["occurrences"]] == [A, A2, A]
    assert [o["text"] for o in gb["occurrences"]] == [B, B]
    # 正规化后相同（handbook 副本有前导两空格 + 尾随换行）
    assert dup.normalize_text(A2) == dup.normalize_text(A)
    # 每条 occurrence 的 path/pointer/block_id 实际可解析
    seen_occ = set()
    for g in scan["groups"]:
        for o in g["occurrences"]:
            assert o["id"] not in seen_occ
            seen_occ.add(o["id"])
            p = root / o["path"]
            assert p.is_file() and o["path"] == "duplicate-docs/" + o["doc_id"] + ".json"
            doc = docs[o["doc_id"]]
            blk = _ptr(doc, o["pointer"])
            assert blk["id"] == o["block_id"] == _ptr(docs[o["doc_id"]], o["pointer"])["id"]
            assert blk["type"] in ("para", "note", "quote")
            assert blk["text"] == o["text"]
            assert sha256_hex(blk["text"].encode("utf-8")) == o["digest"]
            assert o["preview"] and len(o["preview"]) <= 120
    texts = [o["text"] for g in scan["groups"] for o in g["occurrences"]]
    assert "感谢使用。" not in texts  # tiny 文本（4 tokens < min_tokens 6）不分组
    assert not any(o["block_id"] == "h_title" for g in scan["groups"] for o in g["occurrences"])  # heading 不扫描
    assert not any(o["block_id"] in ("g_tip", "h_release", "r_note") for g in scan["groups"] for o in g["occurrences"])
    # CLI 同结果 + human
    cli_scan = _ok(_cli(root, "scan"), "nf-duplicate-scan/1")
    assert cli_scan == scan
    human = _cli(root, "scan", human=True)
    assert human.returncode == 0, human.stderr[:800]
    for needle in (GROUP_A, "exact", "duplicate-docs/doc_guide.json#/blocks/0", "similarity=1.000000", "只读零写"):
        assert needle in human.stdout, (needle, human.stdout[:2000])
    assert _snapshot(root) == before


# Q03
def test_q03_near_similarity_threshold_exclusion(tmp_path: Path) -> None:
    root = tmp_path / "root"
    shutil.copytree(FX_ROOT, root)
    scan = _scan(root)
    by_id = {g["id"]: g for g in scan["groups"]}
    gn = by_id[GROUP_NEAR]
    assert gn["kind"] == "near"
    assert [(o["doc_id"], o["block_id"]) for o in gn["occurrences"]] == [
        ("doc_guide", "g_offline"), ("doc_handbook", "h_offline"), ("doc_release", "r_offline")]
    assert [o["text"] for o in gn["occurrences"]] == [C1, C2, C3]
    assert 0 < gn["similarity"] < 1 and 0 < gn["similarity_ppm"] < 1_000_000
    assert gn["similarity_ppm"] == 836734 and gn["similarity"] == 0.836734
    method = scan["method"]
    assert method["shingle"] == 3 and method["threshold_ppm"] == 600000 and method["threshold"] == 0.6
    # 手工按 method 复算每对 Jaccard 与组分数（shingle 集合，CJK 逐字）
    sets = {o["id"]: dup.shingles(dup.tokenize(o["text"]), method["shingle"]) for o in gn["occurrences"]}
    ppms = {}
    for i in range(len(gn["occurrences"])):
        for j in range(i + 1, len(gn["occurrences"])):
            a, b = gn["occurrences"][i]["id"], gn["occurrences"][j]["id"]
            inter = len(sets[a] & sets[b])
            union = len(sets[a] | sets[b])
            ppms[(a, b)] = inter * 1_000_000 // union
            assert ppms[(a, b)] >= method["threshold_ppm"]  # 组内每对 >= threshold
            assert ppms[(a, b)] < 1_000_000  # 不是 exact
    assert gn["similarity_ppm"] == min(ppms.values())
    pairs = gn["explain"]["pairs"]
    assert len(pairs) == 3
    for p in pairs:
        assert p["jaccard_ppm"] == ppms[(p["a"], p["b"])]
        assert p["jaccard_ppm"] == p["intersection"] * 1_000_000 // p["union"]
    # 阈值排除：低于阈值不组 near
    assert _scan(root, threshold_ppm=900000)["groups"] == [by_id[GROUP_A], by_id[GROUP_B]]
    hi = _scan(root, threshold_ppm=900000)
    assert hi["counts"]["groups"] == 2 and hi["counts"]["groups_near"] == 0 and hi["counts"]["occurrences"] == 5
    assert hi["id"] != scan["id"] and hi["scan_digest"] != scan["scan_digest"]
    # 阈值放低不会把无关短段落并入：unrelated blocks 永不出现在任何组
    lo = _scan(root, threshold_ppm=300000)
    grouped_blocks = {o["block_id"] for g in lo["groups"] for o in g["occurrences"]}
    assert not ({"g_tip", "h_release", "r_note"} & grouped_blocks)
    assert {GROUP_A, GROUP_B, GROUP_NEAR} <= {g["id"] for g in lo["groups"]}
    # CLI --threshold 0.9 → 只有 2 个 exact 组
    cli_hi = _ok(_cli(root, "scan", "--threshold", "0.90"), "nf-duplicate-scan/1")
    assert cli_hi == hi
    # tiny 文本默认跳过；显式 --shingle 2 --min-tokens 4 时「感谢使用。」(4 tokens) 才成 exact 组
    tiny = _scan(root, shingle=2, min_tokens=4)
    tiny_groups = [g for g in tiny["groups"] if g["kind"] == "exact" and [o["text"] for o in g["occurrences"]] == ["感谢使用。", "感谢使用。"]]
    assert len(tiny_groups) == 1 and tiny["counts"]["skipped_tiny"] == 0
    assert _ok(_cli(root, "scan", "--shingle", "2", "--min-tokens", "4"), "nf-duplicate-scan/1") == tiny


# Q04
def test_q04_explain_reproducible_and_digest_deterministic(tmp_path: Path) -> None:
    scan = _scan()
    method = scan["method"]
    for g in scan["groups"]:
        assert g["kind"] in ("exact", "near")
        assert 0.0 <= g["similarity"] <= 1.0
        assert g["similarity"] == g["similarity_ppm"] / 1_000_000
        ex = g["explain"]
        assert ex["method"] == "jaccard(shingle_sets)"
        assert [m["occurrence"] for m in ex["members"]] == [o["id"] for o in g["occurrences"]]
        sets = {}
        for o, m in zip(g["occurrences"], ex["members"]):
            toks = dup.tokenize(o["text"])
            sh = dup.shingles(toks, method["shingle"])
            sets[o["id"]] = sh
            assert m["digest"] == o["digest"] == sha256_hex(o["text"].encode("utf-8"))
            assert m["tokens"] == len(toks) and m["tokens"] >= method["min_tokens"]
            assert m["shingles"] == len(sh) and m["shingles"] >= 1
        recomputed = []
        for p in ex["pairs"]:
            sa, sb = sets[p["a"]], sets[p["b"]]
            assert p["intersection"] == len(sa & sb) and p["union"] == len(sa | sb)
            assert p["jaccard_ppm"] == p["intersection"] * 1_000_000 // p["union"]
            recomputed.append(p["jaccard_ppm"])
        assert g["similarity_ppm"] == min(recomputed)
        if g["kind"] == "exact":
            assert g["similarity_ppm"] == 1_000_000
            assert all(dup.normalize_text(o["text"]) == dup.normalize_text(g["occurrences"][0]["text"]) for o in g["occurrences"])
        else:
            assert g["similarity_ppm"] >= method["threshold_ppm"] and g["similarity_ppm"] < 1_000_000
    # digest / id 复算
    assert scan["scan_digest"] == dup._dg({k: v for k, v in scan.items() if k != "scan_digest"})
    assert scan["id"] == "dup_" + dup._dg({k: v for k, v in scan.items() if k not in ("id", "scan_digest")})[:16]
    assert digest(dup._norm_values({"x": 0.6})) == dup._dg({"x": 0.6})
    assert _scan() == _scan()
    # 内存篡改（自洽性校验 fail-closed 004）
    bad = copy.deepcopy(scan)
    bad["groups"][2]["similarity"] = 0.5
    _app_err(lambda: dup._check_scan_shape(bad), "NF-DUP-004")
    bad = copy.deepcopy(scan)
    bad["groups"][2]["similarity_ppm"] = 500000
    _app_err(lambda: dup._check_scan_shape(bad), "NF-DUP-004")
    bad = copy.deepcopy(scan)
    bad["groups"][0]["occurrences"][0]["text"] = "改过的文本"
    _app_err(lambda: dup._check_scan_shape(bad), "NF-DUP-004")
    bad = copy.deepcopy(scan)
    bad["groups"][0]["occurrences"][0]["digest"] = "0" * 64
    _app_err(lambda: dup._check_scan_shape(bad), "NF-DUP-004")
    bad = copy.deepcopy(scan)
    bad["counts"]["occurrences"] = 99
    _app_err(lambda: dup._check_scan_shape(bad), "NF-DUP-004")
    bad = copy.deepcopy(scan)
    bad["method"]["threshold_ppm"] = 500000
    _app_err(lambda: dup._check_scan_shape(bad), "NF-DUP-004")
    bad = copy.deepcopy(scan)
    bad["method"]["normalization"] = "identity"
    _app_err(lambda: dup._check_scan_shape(bad), "NF-DUP-004")
    bad = copy.deepcopy(scan)
    bad["groups"][1]["id"] = "dg_" + "0" * 16
    _app_err(lambda: dup._check_scan_shape(bad), "NF-DUP-004")
    # 参数非法 001
    for kw in ({"shingle": 1}, {"shingle": 9}, {"min_tokens": 1}, {"min_tokens": 201},
               {"threshold_ppm": -1}, {"threshold_ppm": 1_000_001}):
        _app_err(lambda kw=kw: dup.scan(FX_ROOT, **kw), "NF-DUP-001")
    _err(_cli(FX_ROOT, "scan", "--threshold", "1.5"), "NF-DUP-001")
    _err(_cli(FX_ROOT, "scan", "--threshold", "0.1234567"), "NF-DUP-001")


# Q05
def test_q05_merge_creates_shared_block_and_refs_other_blocks_unchanged(tmp_path: Path) -> None:
    root = _copy_root(tmp_path)
    before = _docs(root)
    before_bytes = _snapshot(root)
    scan = _scan(root)
    g = next(x for x in scan["groups"] if x["id"] == GROUP_A)
    res = _merge(root, GROUP_A)
    assert res["schema"] == "nf-duplicate-merge-result/1" and res["merged"] is True
    assert res["receipt_id"] == M["receipt_id"] and res["receipt_digest"] == M["receipt_digest"]
    assert res["plan_id"] == M["plan_id"] and res["plan_digest"] == M["plan_digest"]
    assert res["block"]["id"] == M["block_id"] and res["block"]["digest"] == M["block_digest"]
    assert res["pre_root_digest"] == M["pre_root_digest"] and res["post_root_digest"] == M["post_root_digest"]
    assert res["merge_digest"] == M["merge_digest"]
    assert res["changes"] == M["changes"]
    # 真共享块：shared-blocks/<sbl>.json + versions/<sbl>/v1.json，V7-24 schema/校验/API 兼容
    bid = res["block"]["id"]
    bp = root / "shared-blocks" / (bid + ".json")
    vp = root / "shared-blocks" / "versions" / bid / "v1.json"
    assert bp.is_file() and vp.is_file() and bp.read_bytes() == vp.read_bytes() == canonical_bytes(json.loads(bp.read_text(encoding="utf-8")))
    block = json.loads(bp.read_text(encoding="utf-8"))
    assert block["schema"] == "nf-shared-block/1"
    assert block["id"] == bid == sb.block_id_for_title(block["title"])
    assert block["title"] == "duplicate merge " + GROUP_A
    assert block["body"] == A == g["occurrences"][0]["text"]
    assert block["revision"] == 1
    assert block["digest"] == digest({k: v for k, v in block.items() if k != "digest"}) == M["block_digest"]
    assert block["history"] == [{"revision": 1, "previous_digest": None, "by": BY, "at": AT, "changed": ["body"], "reason": REASON}]
    assert sb.show_block(root, bid)["block"] == block
    assert sb.verify(root)["verified"] is True and sb.verify(root, bid)["counts"]["blocks"] == 1
    # 文档：组内出现改为 shared_block_ref，去重文本；其他块逐块 deep-equal（canonical 表示也逐字节相同）
    after = _docs(root)
    for doc_id in ("doc_guide", "doc_handbook", "doc_release"):
        doc_after = after[doc_id]
        _schema("nf-duplicate-doc/1", doc_after)
        assert doc_after["doc_digest"] == dup._doc_digest(doc_after)
        assert doc_after["revision"] == before[doc_id]["revision"] + 1 == 2
        assert len(doc_after["blocks"]) == len(before[doc_id]["blocks"])
        replaced_idx = set()
        for o in g["occurrences"]:
            if o["doc_id"] != doc_id:
                continue
            idx = int(o["pointer"].split("/")[-1])
            replaced_idx.add(idx)
            old_blk = _ptr(before[doc_id], o["pointer"])
            blk = _ptr(doc_after, o["pointer"])
            assert set(blk) == BLOCK_KEYS_REF and blk["type"] == "shared_block_ref"
            assert blk["id"] == old_blk["id"] == o["block_id"]
            assert blk["block_id"] == bid and blk["revision"] == 1 and blk["digest"] == block["digest"]
            assert "text" not in blk  # 去重内联文本
            # 引用可解析回唯一共享块正文（单一来源）
            resolved = sb.show_block(root, blk["block_id"], revision=blk["revision"])["block"]
            assert resolved["digest"] == blk["digest"] and resolved["body"] == block["body"]
            # exact 组正规化后相同；单一来源 = 组内首个出现的原文（handbook 的空白变体被归一为 A）
            assert dup.normalize_text(resolved["body"]) == dup.normalize_text(old_blk["text"])
            assert o["text"] == old_blk["text"]
        assert replaced_idx == {int(o["pointer"].split("/")[-1]) for o in g["occurrences"] if o["doc_id"] == doc_id}
        for i, (old_blk, new_blk) in enumerate(zip(before[doc_id]["blocks"], doc_after["blocks"])):
            if i in replaced_idx:
                continue
            assert new_blk == old_blk  # 其他块（含 heading/tiny/unrelated）原样
            assert canonical_bytes(new_blk) == canonical_bytes(old_blk)
    # 被合并文本在该 doc 的内联块中不再存在
    for doc_id, doc_after in after.items():
        inline = "\n".join(b.get("text", "") for b in doc_after["blocks"])
        assert A not in inline and A2 not in inline
    # 其他块全文仍在
    assert after["doc_guide"]["blocks"][2]["text"].startswith("提示：")
    assert after["doc_release"]["blocks"][2]["text"].startswith("本次发布仅包含")
    assert after["doc_handbook"]["blocks"][0] == {"id": "h_title", "type": "heading", "text": "运维手册"}
    # 非目标组不受影响：exact B / near C 文本仍内联
    assert after["doc_guide"]["blocks"][1]["text"] == B
    assert after["doc_handbook"]["blocks"][3]["text"] == C2
    # 原 before 字节快照确实被改变，但 receipt.pre_state 保留了原字节
    rec = json.loads((root / "duplicate-receipts" / (res["receipt_id"] + ".json")).read_text(encoding="utf-8"))
    for d in rec["pre_state"]["docs"]:
        assert base64.b64decode(d["content_b64"]) == before_bytes[d["path"]]


# Q06
def test_q06_near_merge_receipt_pre_post_verify(tmp_path: Path) -> None:
    root = _copy_root(tmp_path)
    before = _snapshot(root)
    before_docs = _docs(root)
    scan = _scan(root)
    gn = next(x for x in scan["groups"] if x["id"] == GROUP_NEAR)
    res = _merge(root, GROUP_NEAR, by=BY, at=AT, reason=REASON)
    rec = json.loads((root / "duplicate-receipts" / (res["receipt_id"] + ".json")).read_text(encoding="utf-8"))
    plan = json.loads((root / "duplicate-plans" / (res["plan_id"] + ".json")).read_text(encoding="utf-8"))
    scan_arch = json.loads((root / "duplicate-scans" / (res["scan_id"] + ".json")).read_text(encoding="utf-8"))
    _schema("nf-duplicate-receipt/1", rec)
    _schema("nf-duplicate-plan/1", plan)
    _schema("nf-duplicate-scan/1", scan_arch)
    assert scan_arch == scan and plan["group"] == gn and rec["group"] == gn
    assert plan["scan_id"] == scan["id"] and plan["scan_digest"] == scan["scan_digest"]
    assert plan["plan_digest"] == dup._dg({k: v for k, v in plan.items() if k != "plan_digest"})
    assert plan["id"] == "dpl_" + dup._dg({k: v for k, v in plan.items() if k not in ("id", "plan_digest")})[:16]
    block = rec["shared_block"]
    assert block["body"] == C1  # near 组合并后的单一来源 = 组内首个出现原文
    assert block["id"] == plan["block_id"] == sb.block_id_for_title(plan["title"])
    assert block["digest"] == res["block"]["digest"]
    assert rec["id"] == "drc_" + dup._dg({k: v for k, v in rec.items() if k not in ("id", "receipt_digest")})[:16]
    assert rec["receipt_digest"] == dup._dg({k: v for k, v in rec.items() if k != "receipt_digest"})
    # 逐路径 old/new/digest
    assert [c["path"] for c in rec["changes"]] == ["duplicate-docs/doc_guide.json", "duplicate-docs/doc_handbook.json", "duplicate-docs/doc_release.json"]
    for ch in rec["changes"]:
        doc_id = ch["doc_id"]
        raw_before = before[ch["path"]]
        raw_after = (root / ch["path"]).read_bytes()
        assert ch["old"]["sha256"] == sha256_hex(raw_before) and ch["old"]["bytes"] == len(raw_before)
        assert ch["new"]["sha256"] == sha256_hex(raw_after) and ch["new"]["bytes"] == len(raw_after)
        assert ch["old"]["doc_digest"] == before_docs[doc_id]["doc_digest"]
        assert ch["old"]["revision"] == 1 and ch["new"]["revision"] == 2
        assert ch["new"]["doc_digest"] == json.loads(raw_after.decode("utf-8"))["doc_digest"]
        assert ch["old"]["sha256"] != ch["new"]["sha256"]
        assert len(ch["replaced"]) == 1
        r = ch["replaced"][0]
        assert r["after_ref"]["block_id"] == block["id"] and r["after_ref"]["digest"] == block["digest"]
        assert r["after_ref"]["id"] == r["block_id"]
        assert r["before_digest"] == sha256_hex(_ptr(before_docs[doc_id], r["pointer"])["text"].encode("utf-8"))
    assert rec["replaced"] == 3
    # pre_state 原始字节 / post_state 当前字节
    for d in rec["pre_state"]["docs"]:
        raw = base64.b64decode(d["content_b64"])
        assert raw == before[d["path"]] and sha256_hex(raw) == d["sha256"] and len(raw) == d["bytes"]
    for d in rec["post_state"]["docs"]:
        raw = (root / d["path"]).read_bytes()
        assert sha256_hex(raw) == d["sha256"] and len(raw) == d["bytes"] and raw.endswith(b"\n") and b"\r\n" not in raw
        assert json.loads(raw.decode("utf-8"))["doc_digest"] == d["doc_digest"]
    # 合并后：文档内出现了一个 ref（每组一次）；旧副本原文仍在 receipt.group；再扫描不再报该组，旧扫描仍可验证为 applied
    for doc_id in ("doc_guide", "doc_handbook", "doc_release"):
        doc_after = _doc(root, doc_id)
        refs = [b for b in doc_after["blocks"] if b["type"] == "shared_block_ref"]
        assert len(refs) == 1 and refs[0]["block_id"] == block["id"]
        assert all(b.get("text") != C2 for b in doc_after["blocks"])
    rescan = _scan(root)
    assert GROUP_NEAR not in {g["id"] for g in rescan["groups"]}
    assert rescan["counts"]["skipped_refs"] == 3
    assert {GROUP_A, GROUP_B} <= {g["id"] for g in rescan["groups"]}
    v = dup.verify(root)
    _schema("nf-duplicate-verify/1", v)
    assert v["verified"] is True and v["counts"] == {"scans": 1, "plans": 1, "receipts": 1, "undos": 0, "stale": 0, "invalid": 0}
    assert {(i["kind"], i["state"]) for i in v["items"]} == {("scan", "applied"), ("plan", "applied"), ("receipt", "applied")}
    # 同一计划重复 merge → 003 零写
    snap = _snapshot(root)
    _app_err(lambda: dup.merge(root, plan=plan, confirm=True, by=BY, at=AT, reason=REASON), "NF-DUP-003")
    assert _snapshot(root) == snap


# Q07
def test_q07_receipt_history_original_text_show_list(tmp_path: Path) -> None:
    root = _copy_root(tmp_path)
    res = _merge(root, GROUP_A)
    rec = json.loads((root / "duplicate-receipts" / (res["receipt_id"] + ".json")).read_text(encoding="utf-8"))
    plan = json.loads((root / "duplicate-plans" / (res["plan_id"] + ".json")).read_text(encoding="utf-8"))
    # 原文本/原快照可追：receipt.group occurrences 含逐处原文（含空白变体），pre_state 含整份文档原字节
    assert [(o["doc_id"], o["block_id"], o["text"]) for o in rec["group"]["occurrences"]] == [
        ("doc_guide", "g_intro", A), ("doc_handbook", "h_intro", A2), ("doc_release", "r_intro", A)]
    for o in rec["group"]["occurrences"]:
        p = root / o["path"]
        original = json.loads(base64.b64decode(next(d["content_b64"] for d in rec["pre_state"]["docs"] if d["path"] == o["path"])))
        assert _ptr(original, o["pointer"])["text"] == o["text"]
    block = rec["shared_block"]
    assert len(block["history"]) == 1 and block["history"][0]["by"] == BY and block["history"][0]["at"] == AT
    assert block["history"][0]["reason"] == REASON and block["history"][0]["changed"] == ["body"]
    # plan 不丢原文（组内全部 occurrence 文本 + body）
    assert plan["body"] == A and plan["group"] == rec["group"]
    # show：scan 已应用 / plan applied / receipt applied
    s_scan = dup.show(root, res["scan_id"])
    s_plan = dup.show(root, res["plan_id"])
    s_rec = dup.show(root, res["receipt_id"])
    for s in (s_scan, s_plan, s_rec):
        _schema("nf-duplicate-show/1", s)
        assert s["show_digest"] == dup._dg({k: v for k, v in s.items() if k != "show_digest"})
    assert s_scan["status"] == "applied" and s_scan["scan"]["id"] == res["scan_id"]
    assert s_plan["status"] == "applied" and s_plan["receipt"]["id"] == res["receipt_id"]
    assert s_rec["status"] == "applied" and s_rec["undo"] is None and s_rec["plan"]["id"] == res["plan_id"]
    assert s_rec["scan"]["id"] == res["scan_id"] and s_rec["current_root_digest"] == res["post_root_digest"]
    assert [g["id"] for g in s_scan["scan"]["groups"]] == [GROUP_A, GROUP_B, GROUP_NEAR]
    # list
    lst = dup.list_all(root)
    _schema("nf-duplicate-list/1", lst)
    assert lst["counts"] == {"scans": 1, "plans": 1, "receipts": 1, "undos": 0, "invalid": 0}
    assert lst["scans"][0]["id"] == res["scan_id"] and lst["scans"][0]["groups"] == 3
    assert lst["plans"][0]["id"] == res["plan_id"] and lst["plans"][0]["kind"] == "exact"
    assert lst["receipts"][0]["id"] == res["receipt_id"] and lst["receipts"][0]["block_id"] == res["block"]["id"]
    assert lst["invalid"] == [] and lst["list_digest"] == dup._dg({k: v for k, v in lst.items() if k != "list_digest"})
    # CLI show/list/human 同结果
    assert _ok(_cli(root, "show", res["receipt_id"]), "nf-duplicate-show/1") == s_rec
    cli_list = _ok(_cli(root, "list"), "nf-duplicate-list/1")
    assert cli_list == lst
    for verb, arg, needles in (
            ("show", res["receipt_id"], ("status=applied", "duplicate show", "receipt " + res["receipt_id"], "block=" + res["block"]["id"])),
            ("list", None, ("duplicate list", "scans=1", "receipts=1", "invalid=0")),
            ("show", res["plan_id"], ("status=applied", "plan " + res["plan_id"])),
            ("show", res["scan_id"], ("status=applied", "scan " + res["scan_id"]))):
        res_h = _cli(root, verb, *([arg] if arg else []), human=True)
        assert res_h.returncode == 0, res_h.stderr[:800]
        for needle in needles:
            assert needle in res_h.stdout, (verb, arg, needle, res_h.stdout[:1500])


# Q08
def test_q08_write_gate_stale_forged_plan_zero_write(tmp_path: Path) -> None:
    root = _copy_root(tmp_path)
    scan = _scan(root)
    plan = dup._make_plan(scan, GROUP_A)
    _schema("nf-duplicate-plan/1", plan)
    snap = _snapshot(root)
    # 缺 confirm / 缺 by / 空 by / 缺 reason / 空 reason → 003 零写
    _app_err(lambda: dup.merge(root, GROUP_A, confirm=False, by=BY, at=AT, reason=REASON), "NF-DUP-003")
    _app_err(lambda: dup.merge(root, GROUP_A, confirm=True, by=None, at=AT, reason=REASON), "NF-DUP-003")
    _app_err(lambda: dup.merge(root, GROUP_A, confirm=True, by="", at=AT, reason=REASON), "NF-DUP-003")
    _app_err(lambda: dup.merge(root, GROUP_A, confirm=True, by=BY, at=AT, reason=None), "NF-DUP-003")
    _app_err(lambda: dup.merge(root, GROUP_A, confirm=True, by=BY, at=AT, reason=""), "NF-DUP-003")
    _app_err(lambda: dup.merge(root, GROUP_A, confirm=True, by=BY, at=AT, reason="   "), "NF-DUP-001")
    _app_err(lambda: dup.merge(root, GROUP_A, confirm=True, by=" ", at=AT, reason=REASON), "NF-DUP-001")
    _app_err(lambda: dup.merge(root, GROUP_A, confirm=True, by=BY, at="not-a-time", reason=REASON), "NF-DUP-001")
    _app_err(lambda: dup.merge(root, GROUP_A, confirm=True, by=BY, at=AT, reason=REASON, expect_scan_digest="xyz"), "NF-DUP-001")
    # 未知组 / 坏组 id → 002 零写
    _app_err(lambda: dup.merge(root, "dg_" + "0" * 16, confirm=True, by=BY, at=AT, reason=REASON), "NF-DUP-002")
    _app_err(lambda: dup.merge(root, "not-a-group", confirm=True, by=BY, at=AT, reason=REASON), "NF-DUP-002")
    # expect-scan-digest 不符 → 005 stale 零写
    _app_err(lambda: dup.merge(root, GROUP_A, confirm=True, by=BY, at=AT, reason=REASON, expect_scan_digest="0" * 64), "NF-DUP-005")
    assert _snapshot(root) == snap
    # 内存篡改 plan（改 group 文本但不重签）→ 004 零写
    forged = copy.deepcopy(plan)
    forged["group"]["occurrences"][0]["text"] = "被篡改的重复段落文本，用于伪造合并来源。"
    _app_err(lambda: dup.merge(root, plan=forged, confirm=True, by=BY, at=AT, reason=REASON), "NF-DUP-004")
    # 自签伪造 plan（id/plan_digest 均按伪造内容重算）→ 004 零写
    forged2 = copy.deepcopy(plan)
    forged2["group"]["occurrences"][0]["text"] = "被篡改的重复段落文本，用于伪造合并来源。"
    forged2["body"] = forged2["group"]["occurrences"][0]["text"]
    forged2["body_digest"] = dup._dg(forged2["body"])
    forged2["body_sha256"] = sha256_hex(forged2["body"].encode("utf-8"))
    forged2["group"]["occurrences"][0]["digest"] = sha256_hex(forged2["body"].encode("utf-8"))
    forged2["group"]["id"] = dup._group_id("exact", forged2["group"]["occurrences"])
    forged2["group_id"] = forged2["group"]["id"]
    forged2["title"] = "duplicate merge " + forged2["group_id"]
    forged2["block_id"] = sb.block_id_for_title(forged2["title"])
    forged2["selected_occurrences"] = [o["id"] for o in forged2["group"]["occurrences"]]
    forged2 = _resign_plan(forged2)
    _app_err(lambda: dup.merge(root, plan=forged2, confirm=True, by=BY, at=AT, reason=REASON), "NF-DUP-004")
    # 伪造 plan: group 中 occurrence 文本变更且重签所有 occurrence/group/plan 但 scan 不匹配 → 004（上面已覆盖 self-signed）
    # 篡改 plan 的 summary 并重签但 group 不变 → 004（无法通过 _check_plan_shape 的内部派生校验）
    forged3 = copy.deepcopy(plan)
    forged3["summary"]["documents"] = 99
    forged3 = _resign_plan(forged3)
    _app_err(lambda: dup.merge(root, plan=forged3, confirm=True, by=BY, at=AT, reason=REASON), "NF-DUP-004")
    assert _snapshot(root) == snap
    # 合法 plan 但文档已变（追加空白/换行不改 doc_digest 但改原始字节 → root_digest 变）→ 005 stale 零写
    r2 = _copy_root(tmp_path / "stale")
    s2 = _scan(r2)
    p2 = dup._make_plan(s2, GROUP_A)
    dpath = r2 / "duplicate-docs" / "doc_guide.json"
    dpath.write_bytes(dpath.read_bytes() + b"\n")
    snap2 = _snapshot(r2)
    _app_err(lambda: dup.merge(r2, plan=p2, confirm=True, by=BY, at=AT, reason=REASON), "NF-DUP-005")
    # 不带 plan 的 --group 会按当前文档重新扫描（新计划/新摘要），不是 stale；旧 plan 才 stale
    _app_err(lambda: dup.verify(r2, plan=p2), "NF-DUP-005")
    _app_err(lambda: dup.verify(r2, scan=s2), "NF-DUP-005")
    assert _snapshot(r2) == snap2
    # 成功一次后同计划/同组重复 merge → 003 零写
    ok = _merge(root, GROUP_A)
    snap3 = _snapshot(root)
    _app_err(lambda: dup.merge(root, plan=plan, confirm=True, by=BY, at=AT, reason=REASON), "NF-DUP-003")
    _app_err(lambda: dup.merge(root, GROUP_A, confirm=True, by=BY, at=AT, reason=REASON), "NF-DUP-002")
    assert _snapshot(root) == snap3


# Q09
def test_q09_hint_only_non_blocking_zero_write(tmp_path: Path) -> None:
    root = _copy_root(tmp_path)
    before = _snapshot(root)
    # 1) scan 纯读：不写任何文件、不建目录、不自动改、不创建共享块
    scan = _scan(root)
    assert scan["counts"]["groups"] == 3
    assert _snapshot(root) == before
    assert not (root / "shared-blocks").exists() and not (root / "duplicate-scans").exists()
    _ok(_cli(root, "scan"), "nf-duplicate-scan/1")
    assert _snapshot(root) == before
    # 2) 提示不阻断保存：直接写入一份含大量重复/相似/极短文本的新文档（保存本身不需经过 duplicate 引擎），
    #    写入成功且后续 scan 正常报告新出现的重复，不抛错、不要求先合并。
    new_doc = _add_doc(root, "doc_appendix", "附录：常见问题", [
        {"id": "x_intro", "type": "para", "text": A},
        {"id": "x_offline", "type": "para", "text": C1},
        {"id": "x_tiny", "type": "note", "text": "感谢使用。"},
        {"id": "x_heading", "type": "heading", "text": "常见问题"},
        {"id": "x_unique", "type": "para", "text": "如果控制台无法连接远端服务，请先检查本机代理设置与防火墙规则，再重新启动客户端。"},
    ])
    assert (root / "duplicate-docs" / "doc_appendix.json").is_file()
    scan2 = _scan(root)
    assert scan2["counts"]["documents"] == 4 and scan2["counts"]["blocks"] == 19
    a_group = next(g for g in scan2["groups"] if g["kind"] == "exact" and len(g["occurrences"]) == 4)
    assert {o["doc_id"] for o in a_group["occurrences"]} == {"doc_guide", "doc_handbook", "doc_release", "doc_appendix"}
    assert a_group["similarity"] == 1.0
    # 旧 scan 是新扫描的过期提示，但不会阻止新文档保存/再次扫描
    _app_err(lambda: dup.verify(root, scan=scan), "NF-DUP-005")
    # 3) 从不自动合并：clash 之后 docs 仍是内联文本，无共享块
    assert _doc(root, "doc_appendix")["blocks"][0]["text"] == A
    assert not (root / "shared-blocks").exists()
    # 4) 空 root：list/verify 空清单且不建目录；scan 002 零写
    empty = tmp_path / "empty"
    empty.mkdir()
    assert dup.list_all(empty)["counts"] == {"scans": 0, "plans": 0, "receipts": 0, "undos": 0, "invalid": 0}
    v = dup.verify(empty)
    _schema("nf-duplicate-verify/1", v)
    assert v["verified"] is True and v["counts"] == {"scans": 0, "plans": 0, "receipts": 0, "undos": 0, "stale": 0, "invalid": 0}
    _app_err(lambda: dup.scan(empty), "NF-DUP-002")
    assert _snapshot(empty) == {}
    # 5) 缺 duplicate-docs/ → 002；空目录 → 002；均零写
    empty2 = tmp_path / "empty2"
    (empty2 / "duplicate-docs").mkdir(parents=True)
    _app_err(lambda: dup.scan(empty2), "NF-DUP-002")
    assert _snapshot(empty2) == {}
    # 6) 无 docs 目录时 show 未知 id → 002
    _app_err(lambda: dup.show(empty, "dup_" + "0" * 16), "NF-DUP-002")



# Q10
def test_q10_undo_exact_bytes_archives_shared_block(tmp_path: Path) -> None:
    root = _copy_root(tmp_path)
    original = _snapshot(root)
    res = _merge(root, GROUP_A)
    post = _snapshot(root)
    assert post != original
    bid = res["block"]["id"]
    assert (root / "shared-blocks" / (bid + ".json")).is_file()
    ur = _undo(root, res["receipt_id"])
    assert ur["undone"] is True and ur["restored_root_digest"] == M["pre_root_digest"]
    assert ur["undo_id"] == EXAMPLES["undo"]["undo_id"] and ur["undo_digest"] == EXAMPLES["undo"]["undo_digest"]
    assert ur["undo_result_digest"] == EXAMPLES["undo"]["undo_result_digest"]
    # 文档精确恢复为合并前全部字节（fixture 为 pretty JSON 含前导空格/尾随换行，非 canonical）
    for d in EXAMPLES["documents"]:
        raw = (root / d["path"]).read_bytes()
        assert raw == original[d["path"]]
        assert sha256_hex(raw) == d["sha256"] and len(raw) == d["bytes"]
    restored = _snapshot(root)
    for rel, raw in original.items():
        assert restored[rel] == raw
    # receipt / plan / scan 保留；undo 记录新增；新建共享块当前/版本文件从 shared-blocks/ 移走并归档到 duplicate-undos/<drc>/
    assert (root / "duplicate-receipts" / (res["receipt_id"] + ".json")).read_bytes() == post["duplicate-receipts/" + res["receipt_id"] + ".json"]
    assert (root / "duplicate-plans" / (res["plan_id"] + ".json")).read_bytes() == post["duplicate-plans/" + res["plan_id"] + ".json"]
    assert (root / "duplicate-scans" / (res["scan_id"] + ".json")).read_bytes() == post["duplicate-scans/" + res["scan_id"] + ".json"]
    up = root / "duplicate-undos" / (res["receipt_id"] + ".json")
    assert up.is_file()
    undo_rec = json.loads(up.read_text(encoding="utf-8"))
    _schema("nf-duplicate-undo/1", undo_rec)
    assert undo_rec["id"] == ur["undo_id"] and undo_rec["undo_digest"] == ur["undo_digest"]
    assert undo_rec["archived_shared_block"]["id"] == bid and undo_rec["archived_shared_block"]["digest"] == res["block"]["digest"]
    assert undo_rec["restored_root_digest"] == M["pre_root_digest"]
    ab = root / "duplicate-undos" / res["receipt_id"] / "shared-block.json"
    av = root / "duplicate-undos" / res["receipt_id"] / "shared-block-v1.json"
    assert ab.is_file() and av.is_file()
    block = json.loads(ab.read_text(encoding="utf-8"))
    rec_doc = json.loads((root / "duplicate-receipts" / (res["receipt_id"] + ".json")).read_text(encoding="utf-8"))
    assert block == rec_doc["shared_block"]
    assert av.read_bytes() == ab.read_bytes()
    assert not (root / "shared-blocks" / (bid + ".json")).exists()
    assert not (root / "shared-blocks" / "versions" / bid).exists()
    # shared-blocks/ 回到合并前一致状态（只剩空 versions/ 目录也可），V7-24 verify 通过
    assert sb.verify(root)["verified"] is True and sb.verify(root)["counts"]["blocks"] == 0
    # show/verify 状态
    s = dup.show(root, res["receipt_id"])
    _schema("nf-duplicate-show/1", s)
    assert s["status"] == "undone" and s["undo"]["id"] == ur["undo_id"]
    su = dup.show(root, ur["undo_id"])
    assert su["status"] == "undone"
    assert dup.show(root, res["plan_id"])["status"] == "undone"
    assert dup.show(root, res["scan_id"])["status"] == "current"
    v = dup.verify(root)
    assert v["verified"] is True and v["counts"] == {"scans": 1, "plans": 1, "receipts": 1, "undos": 1, "stale": 0, "invalid": 0}
    assert {(i["kind"], i["id"], i["state"]) for i in v["items"]} == {
        ("scan", res["scan_id"], "current"), ("plan", res["plan_id"], "undone"),
        ("receipt", res["receipt_id"], "undone"), ("undo", ur["undo_id"], "undone")}
    vt = dup.verify(root, res["receipt_id"])
    assert vt["verified"] is True and vt["items"][0]["state"] == "undone" and vt["counts"]["undos"] == 1
    assert dup.verify(root, ur["undo_id"])["items"][0]["state"] == "undone"
    assert dup.verify(root, res["plan_id"])["items"][0]["state"] == "undone"
    assert dup.verify(root, res["scan_id"])["items"][0]["state"] == "current"
    # 重复 undo / 缺 confirm → 003 零写
    snap = _snapshot(root)
    _app_err(lambda: _undo(root, res["receipt_id"]), "NF-DUP-003")
    _app_err(lambda: dup.undo(root, res["receipt_id"], confirm=False, by=UBY, at=UAT, reason=UREASON), "NF-DUP-003")
    assert _snapshot(root) == snap
    # undo 后同组重新 scan 得到同一 scan，但同计划重 merge → 003（回执仍在，不提供 redo 同计划）
    assert _scan(root) == _scan(FX_ROOT)
    _app_err(lambda: _merge(root, GROUP_A), "NF-DUP-003")


# Q11
def test_q11_undo_stale_after_change_and_shared_block_update(tmp_path: Path) -> None:
    root = _copy_root(tmp_path)
    res = _merge(root, GROUP_A)
    post = _snapshot(root)
    # 合并后改任一文档（只加尾随换行：doc_digest 不变但原始字节/root_digest 变）→ undo/verify stale 005 零写
    target = root / "duplicate-docs" / "doc_release.json"
    target.write_bytes(target.read_bytes() + b"\n")
    snap = _snapshot(root)
    _app_err(lambda: _undo(root, res["receipt_id"]), "NF-DUP-005")
    _app_err(lambda: dup.verify(root, res["receipt_id"]), "NF-DUP-005")
    v = dup.verify(root)
    _schema("nf-duplicate-verify/1", v)
    assert v["verified"] is True and v["counts"]["stale"] == 3
    assert {i["state"] for i in v["items"]} == {"stale"}  # scan/plan/receipt：文档被改后都成为 stale 历史证据
    assert _snapshot(root) == snap
    # 恢复刚刚的字节后可 undo
    target.write_bytes(post["duplicate-docs/doc_release.json"])
    assert _snapshot(root) == post
    assert dup.verify(root, res["receipt_id"])["items"][0]["state"] == "applied"
    # 合并后共享块被 V7-24 update 更新（合法 revision 2）→ 证据与 receipt 不符 tamper 004 零写
    r2 = _copy_root(tmp_path / "sb_update")
    res2 = _merge(r2, GROUP_A)
    snap2 = _snapshot(r2)
    upd = sb.update_block(r2, res2["block"]["id"], {"body": "共享块被更新后的正文，已经不同于合并回执记录的内容。"},
                          revision=1, confirm=True, by="editor", at="2026-12-19T09:56:00Z", reason="修改共享块")
    assert upd["revision"] == 2
    snap2b = _snapshot(r2)
    _app_err(lambda: _undo(r2, res2["receipt_id"]), "NF-DUP-004")
    _app_err(lambda: dup.verify(r2, res2["receipt_id"]), "NF-DUP-004")
    _app_err(lambda: dup.verify(r2), "NF-DUP-004")
    _app_err(lambda: dup.show(r2, res2["receipt_id"]), "NF-DUP-004")
    assert _snapshot(r2) == snap2b
    # 恢复共享块到合并后原状态（rev1）→ 可 undo
    for rel in ("shared-blocks/" + res2["block"]["id"] + ".json",
                "shared-blocks/versions/" + res2["block"]["id"] + "/v1.json"):
        (r2 / rel).write_bytes(snap2[rel])
    v2 = (r2 / "shared-blocks" / "versions" / res2["block"]["id"] / "v2.json")
    if v2.exists():
        v2.unlink()
    assert sb.verify(r2)["verified"] is True
    _undo(r2, res2["receipt_id"])
    assert _snapshot(r2)["duplicate-docs/doc_guide.json"] == _snapshot(FX_ROOT)["duplicate-docs/doc_guide.json"]
    # 合并后若共享块被一个 use 引用 → undo stale 005 零写（不破坏引用方）
    r3 = _copy_root(tmp_path / "sb_use")
    res3 = _merge(r3, GROUP_A)
    (r3 / "refs").mkdir(exist_ok=True)
    (r3 / "refs" / "reader.json").write_bytes(b"{\"id\":\"doc_ref\",\"body\":\"reader\"}\n")
    use = sb.use_block(r3, res3["block"]["id"], kind="document", target_id="doc_ref",
                       path="refs/reader.json", pointer="/body", mode="pinned", revision=1,
                       confirm=True, by="reader", at="2026-12-19T09:57:00Z")
    assert use["use"]["block_id"] == res3["block"]["id"]
    assert sb.refs_block(r3, res3["block"]["id"])["uses"][0]["use_id"] == use["use"]["id"]
    snap3 = _snapshot(r3)
    _app_err(lambda: _undo(r3, res3["receipt_id"]), "NF-DUP-005")
    assert _snapshot(r3) == snap3
    assert sb.verify(r3)["verified"] is True and sb.verify(r3)["counts"]["uses"] == 1


# Q12
def test_q12_tamper_scan_plan_receipt_undo_shared_block(tmp_path: Path) -> None:
    root = _copy_root(tmp_path)
    res = _merge(root, GROUP_A)
    rid, pid, sid, bid = res["receipt_id"], res["plan_id"], res["scan_id"], res["block"]["id"]
    recp = root / "duplicate-receipts" / (rid + ".json")
    plp = root / "duplicate-plans" / (pid + ".json")
    scp = root / "duplicate-scans" / (sid + ".json")
    bdp = root / "shared-blocks" / (bid + ".json")
    vdp = root / "shared-blocks" / "versions" / bid / "v1.json"
    orig = {p: p.read_bytes() for p in (recp, plp, scp, bdp, vdp)}
    # 改回执（by）→ show/verify/undo 004 零写
    rec = json.loads(orig[recp])
    rec["by"] = "mallory"
    _write_json(recp, rec)
    snap = _snapshot(root)
    _app_err(lambda: dup.show(root, rid), "NF-DUP-004")
    _app_err(lambda: dup.verify(root, rid), "NF-DUP-004")
    _app_err(lambda: dup.verify(root), "NF-DUP-004")
    _app_err(lambda: _undo(root, rid), "NF-DUP-004")
    assert _snapshot(root) == snap
    recp.write_bytes(orig[recp])
    # 自签伪造回执（id/receipt_digest 均复算）：证据与 plan/共享块不一致 → 004
    forged = copy.deepcopy(json.loads(orig[recp]))
    forged["by"] = "forger"
    forged = _resign_receipt(forged)
    fp = root / "duplicate-receipts" / (forged["id"] + ".json")
    _write_json(fp, forged)
    _app_err(lambda: dup.show(root, forged["id"]), "NF-DUP-004")
    _app_err(lambda: dup.verify(root), "NF-DUP-004")
    _app_err(lambda: _undo(root, forged["id"]), "NF-DUP-004")
    fp.unlink()
    # 改计划存档
    pl = json.loads(orig[plp])
    pl["body"] = "被改的合并正文，不同内容不同内容不同内容。"
    _write_json(plp, pl)
    snap = _snapshot(root)
    _app_err(lambda: dup.show(root, rid), "NF-DUP-004")
    _app_err(lambda: dup.verify(root), "NF-DUP-004")
    _app_err(lambda: _undo(root, rid), "NF-DUP-004")
    _app_err(lambda: dup.verify(root, plan=pl), "NF-DUP-004")
    assert _snapshot(root) == snap
    plp.write_bytes(orig[plp])
    # 改扫描存档
    sc = json.loads(orig[scp])
    sc["groups"][0]["occurrences"][0]["preview"] = "伪造预览"
    _write_json(scp, sc)
    snap = _snapshot(root)
    _app_err(lambda: dup.show(root, sid), "NF-DUP-004")
    _app_err(lambda: dup.verify(root), "NF-DUP-004")
    _app_err(lambda: _undo(root, rid), "NF-DUP-004")
    _app_err(lambda: dup.verify(root, scan=sc), "NF-DUP-004")
    assert _snapshot(root) == snap
    scp.write_bytes(orig[scp])
    # 改共享块正文（不复算 digest）→ 004
    bd = json.loads(orig[bdp])
    bd["body"] = "被篡改的共享块正文。"
    bdp.write_bytes(canonical_bytes(bd))
    snap = _snapshot(root)
    _app_err(lambda: dup.show(root, rid), "NF-DUP-004")
    _app_err(lambda: dup.verify(root), "NF-DUP-004")
    _app_err(lambda: _undo(root, rid), "NF-DUP-004")
    assert _snapshot(root) == snap
    bdp.write_bytes(orig[bdp])
    # 自洽改写共享块（digest/history/version 全部重算）：与 receipt 记录不符 → 004
    bd2 = json.loads(orig[bdp])
    bd2["body"] = "完全自洽但不同于回执的新正文。"
    bd2["digest"] = digest({k: v for k, v in bd2.items() if k != "digest"})
    bdp.write_bytes(canonical_bytes(bd2))
    vdp.write_bytes(canonical_bytes(bd2))
    snap = _snapshot(root)
    _app_err(lambda: dup.show(root, rid), "NF-DUP-004")
    _app_err(lambda: dup.verify(root), "NF-DUP-004")
    _app_err(lambda: _undo(root, rid), "NF-DUP-004")
    assert _snapshot(root) == snap
    bdp.write_bytes(orig[bdp])
    vdp.write_bytes(orig[vdp])
    # 缺共享块 → 004
    bdp.unlink()
    snap = _snapshot(root)
    _app_err(lambda: dup.verify(root), "NF-DUP-004")
    _app_err(lambda: _undo(root, rid), "NF-DUP-004")
    assert _snapshot(root) == snap
    bdp.write_bytes(orig[bdp])
    # 改文档但不重算 doc_digest → scan 004 零写；自洽改文档 → 旧归档 stale 005 零写
    r2 = _copy_root(tmp_path / "docs")
    d = _doc(r2, "doc_guide")
    d["blocks"][0]["text"] = "新文本，新文本，新文本，新文本，新文本，新文本，新文本。"
    _write_json(r2 / "duplicate-docs" / "doc_guide.json", d)
    snap2 = _snapshot(r2)
    _app_err(lambda: dup.scan(r2), "NF-DUP-004")
    assert _snapshot(r2) == snap2
    d2 = _resign_doc(d)
    _write_json(r2 / "duplicate-docs" / "doc_guide.json", d2)
    snap2 = _snapshot(r2)
    _app_err(lambda: dup.verify(r2, scan=_scan(FX_ROOT)), "NF-DUP-005")
    _app_err(lambda: dup.merge(r2, plan=dup._make_plan(_scan(FX_ROOT), GROUP_A), confirm=True, by=BY, at=AT, reason=REASON), "NF-DUP-005")
    assert _snapshot(r2) == snap2
    # 正常撤销后：改撤销记录 004；改归档共享块副本 004
    ur = _undo(root, rid)
    up = root / "duplicate-undos" / (rid + ".json")
    up_orig = up.read_bytes()
    uj = json.loads(up_orig)
    uj["reason"] = "手工改动撤销理由"
    _write_json(up, uj)
    snap = _snapshot(root)
    _app_err(lambda: dup.show(root, ur["undo_id"]), "NF-DUP-004")
    _app_err(lambda: dup.verify(root, ur["undo_id"]), "NF-DUP-004")
    _app_err(lambda: dup.verify(root), "NF-DUP-004")
    assert _snapshot(root) == snap
    up.write_bytes(up_orig)
    ab = root / "duplicate-undos" / rid / "shared-block.json"
    ab_orig = ab.read_bytes()
    ab.write_bytes(ab_orig + b" ")
    snap = _snapshot(root)
    _app_err(lambda: dup.verify(root, rid), "NF-DUP-004")
    _app_err(lambda: dup.verify(root), "NF-DUP-004")
    assert _snapshot(root) == snap
    ab.write_bytes(ab_orig)
    assert dup.verify(root)["counts"]["stale"] == 0
    # list 对坏存档不静默跳过
    bad = root / "duplicate-receipts" / "junk.json"
    bad.write_text("not json", encoding="utf-8")
    lst = dup.list_all(root)
    _schema("nf-duplicate-list/1", lst)
    assert lst["counts"]["invalid"] == 1 and lst["invalid"][0]["kind"] == "receipt"
    assert lst["invalid"][0]["file"] == "duplicate-receipts/junk.json"
    _app_err(lambda: dup.verify(root), "NF-DUP-004")
    bad.unlink()


# Q13
def test_q13_cli_full_flow_plan_stdin_and_errors(tmp_path: Path) -> None:
    root = _copy_root(tmp_path / "cli")
    scan = _scan(root)
    plan = dup._make_plan(scan, GROUP_A)
    plan_file = _save_json(tmp_path, "plan.json", plan)
    # scan CLI
    assert _ok(_cli(root, "scan"), "nf-duplicate-scan/1") == scan
    assert _ok(_cli(root, "scan", "--threshold", "0.6", "--shingle", "3", "--min-tokens", "6"), "nf-duplicate-scan/1") == scan
    # merge via --plan file, --expect-scan-digest
    res_file = _ok(_cli(root, "merge", "--plan", str(plan_file), "--expect-scan-digest", scan["scan_digest"],
                       "--confirm", "--by", BY, "--at", AT, "--reason", REASON), "nf-duplicate-merge-result/1")
    assert res_file["receipt_id"] == M["receipt_id"] and res_file["receipt_digest"] == M["receipt_digest"]
    assert res_file["merge_digest"] == M["merge_digest"]
    # show/verify/list CLI
    srec = _ok(_cli(root, "show", res_file["receipt_id"]), "nf-duplicate-show/1")
    assert srec["status"] == "applied" and srec["receipt"]["id"] == res_file["receipt_id"]
    assert _ok(_cli(root, "verify", res_file["receipt_id"]), "nf-duplicate-verify/1")["counts"]["receipts"] == 1
    assert _ok(_cli(root, "verify"), "nf-duplicate-verify/1")["counts"]["stale"] == 0
    lst = _ok(_cli(root, "list"), "nf-duplicate-list/1")
    assert lst["counts"]["receipts"] == 1 and lst["counts"]["invalid"] == 0
    # human readable
    for verb, args, needles in (
            ("scan", (), ("duplicate scan", "exact", GROUP_A)),
            ("merge", ("--plan", str(plan_file), "--confirm", "--by", BY, "--at", AT, "--reason", REASON), ("duplicate merge ✓", "shared block " + M["block_id"])),
            ("show", (res_file["receipt_id"],), ("status=applied", "duplicate show", "receipt " + M["receipt_id"])),
            ("verify", (res_file["receipt_id"],), ("duplicate verify ✓", "receipt " + M["receipt_id"])),
            ("list", (), ("duplicate list", "receipts=1"))):
        # scan/merge human 用独立副本（root 此时已合并，旧组 GROUP_A 已消失）
        if verb in ("merge", "scan"):
            hroot = _copy_root(tmp_path / ("human_" + verb))
            hv = _cli(hroot, verb, *args, human=True)
        else:
            hv = _cli(root, verb, *args, human=True)
        assert hv.returncode == 0, (verb, hv.stderr[:800], hv.stdout[:400])
        for needle in needles:
            assert needle in hv.stdout, (verb, needle, hv.stdout[:1500])
    # undo CLI with expect-receipt-digest
    ur = _ok(_cli(root, "undo", res_file["receipt_id"], "--expect-receipt-digest", res_file["receipt_digest"],
                  "--confirm", "--by", UBY, "--at", UAT, "--reason", UREASON), "nf-duplicate-undo-result/1")
    assert ur["undo_id"] == EXAMPLES["undo"]["undo_id"]
    for d in EXAMPLES["documents"]:
        assert (root / d["path"]).read_bytes() == (FX_ROOT / d["path"]).read_bytes()
    assert _ok(_cli(root, "verify", res_file["receipt_id"]), "nf-duplicate-verify/1")["counts"]["undos"] == 1
    # merge via stdin plan and via --group on fresh roots → 同一组同一 by/at/reason 得同 receipt
    r2 = _copy_root(tmp_path / "stdin")
    stdin_plan = (json.dumps(plan, ensure_ascii=False) + "\n").encode("utf-8")
    res_in = _ok(_cli(r2, "merge", "--plan", "-", "--confirm", "--by", BY, "--at", AT, "--reason", REASON, stdin=stdin_plan),
                 "nf-duplicate-merge-result/1")
    assert res_in["receipt_id"] == M["receipt_id"] and res_in["plan_digest"] == M["plan_digest"]
    r3 = _copy_root(tmp_path / "group")
    res_group = _ok(_cli(r3, "merge", "--group", GROUP_A, "--confirm", "--by", BY, "--at", AT, "--reason", REASON),
                    "nf-duplicate-merge-result/1")
    assert res_group["receipt_id"] == M["receipt_id"] and res_group["merge_digest"] == M["merge_digest"]
    # merge via inline plan JSON string
    r4 = _copy_root(tmp_path / "inline")
    res_inline = _ok(_cli(r4, "merge", "--plan", json.dumps(plan, ensure_ascii=False), "--confirm", "--by", BY, "--at", AT, "--reason", REASON),
                     "nf-duplicate-merge-result/1")
    assert res_inline["receipt_id"] == M["receipt_id"]
    # verify --scan / --plan CLI on fresh root
    r5 = _copy_root(tmp_path / "verify_ext")
    scan_file = _save_json(tmp_path, "scan.json", scan)
    vs = _ok(_cli(r5, "verify", "--scan", str(scan_file)), "nf-duplicate-verify/1")
    assert vs["scope"]["kind"] == "scan_input" and vs["items"][0]["state"] == "current"
    vp = _ok(_cli(r5, "verify", "--plan", str(plan_file)), "nf-duplicate-verify/1")
    assert vp["scope"]["kind"] == "plan_input" and vp["items"][0]["state"] == "preview"
    assert _ok(_cli(r5, "verify", "--scan", "-", stdin=scan_file.read_bytes()), "nf-duplicate-verify/1")["scope"]["kind"] == "scan_input"
    assert _snapshot(r5) == _snapshot(FX_ROOT)
    # CLI 错误码
    r6 = _copy_root(tmp_path / "cli_err")
    _err(_cli(r6, "merge", "--group", GROUP_A, "--by", BY, "--reason", REASON), "NF-DUP-003")
    _err(_cli(r6, "merge", "--group", GROUP_A, "--confirm", "--reason", REASON), "NF-DUP-003")
    _err(_cli(r6, "merge", "--group", GROUP_A, "--confirm", "--by", BY), "NF-DUP-003")
    _err(_cli(r6, "merge", "--group", "dg_" + "0" * 16, "--confirm", "--by", BY, "--reason", REASON), "NF-DUP-002")
    _err(_cli(r6, "merge", "--plan", str(plan_file), "--confirm", "--by", BY, "--reason", REASON, "--expect-scan-digest", "0" * 64), "NF-DUP-005")
    tp = copy.deepcopy(plan)
    tp["group"]["occurrences"][0]["text"] = "伪造文本"
    tp = _resign_plan(tp)
    tampered_plan = _save_json(tmp_path, "tampered_plan.json", tp)
    _err(_cli(r6, "merge", "--plan", str(tampered_plan), "--confirm", "--by", BY, "--reason", REASON), "NF-DUP-004")
    _err(_cli(r6, "undo", "drc_" + "0" * 16, "--confirm"), "NF-DUP-002")
    _err(_cli(r6, "undo", M["receipt_id"]), "NF-DUP-003")
    _err(_cli(r6, "show", "bogus-id"), "NF-DUP-001")
    _err(_cli(r6, "show", "dup_" + "0" * 16), "NF-DUP-002")
    _err(_cli(r6, "scan", "--threshold", "abc"), "NF-DUP-001")
    _err(_cli(r6, "merge", "--plan", str(tmp_path / "nope.json"), "--confirm", "--by", BY, "--reason", REASON), "NF-DUP-002")
    _err(_cli(r6, "verify", "--scan", str(scan_file), "--plan", str(plan_file)), "NF-DUP-001")
    assert _snapshot(r6) == _snapshot(FX_ROOT)


# Q14
def test_q14_performance_regression_lf(tmp_path: Path) -> None:
    # 40 docs × 8 blocks = 320 blocks；3 段 exact 各出现 40 次 + 1 段 near 出现 40 次（每份轻微变体）+ 4 段唯一
    _perf_env = perf_gate.preflight()
    perf_results: list = []
    root = tmp_path / "perf"
    docs_dir = root / "duplicate-docs"
    docs_dir.mkdir(parents=True)
    base_exact = [
        "星桥平台的数据接入遵循统一登记、统一校验与统一审计三项原则，任何新数据源在进入生产环境前都必须完成登记。",
        "每一次数据同步都会生成独立的审计记录，记录内容包括来源系统、目标表、同步时间以及处理的数据行数，便于事后追溯。",
        "发布前请核对版本号与变更说明，确认灰度范围与回滚方案均已准备完毕，任何例外都必须由负责人书面批准后备案。",
    ]
    base_near = "在本地开发环境中，可以使用离线模式启动控制台，此时所有校验仍会在本地执行，但不会向远端服务发送任何请求。"
    total_docs = 40
    for i in range(total_docs):
        def uniq(k: str) -> str:
            # 8 个由 sha256 派生的唯一 token：不同文档/段落的 shingle 无交集，确保不会被当成 near 重复
            return " ".join(sha256_hex(("v731-perf-" + k + "-" + str(i) + "-" + str(j)).encode("utf-8"))[:10] for j in range(8))
        blocks = [
            {"id": "p_exact_a", "type": "para", "text": base_exact[0]},
            {"id": "p_exact_b", "type": "para", "text": base_exact[1]},
            {"id": "p_exact_c", "type": "para", "text": base_exact[2]},
            {"id": "p_near", "type": "para", "text": base_near[:-1] + "补充说明" + str(i) + "。"},
            {"id": "p_u1", "type": "para", "text": "独特段落甲 " + uniq("a") + "。"},
            {"id": "p_u2", "type": "para", "text": "独特段落乙 " + uniq("b") + "。"},
            {"id": "p_u3", "type": "para", "text": "独特段落丙 " + uniq("c") + "。"},
            {"id": "p_u4", "type": "para", "text": "独特段落丁 " + uniq("d") + "。"},
        ]
        doc = {"schema": "nf-duplicate-doc/1", "id": "doc_perf_" + str(i).zfill(2), "title": "性能测试文档 " + str(i),
               "revision": 1, "blocks": blocks, "doc_digest": ""}
        doc["doc_digest"] = dup._doc_digest(doc)
        (docs_dir / (doc["id"] + ".json")).write_bytes((json.dumps(doc, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8"))
    t0 = time.perf_counter()
    scan = dup.scan(root)
    t_scan = time.perf_counter() - t0
    _schema("nf-duplicate-scan/1", scan)
    assert scan["counts"]["documents"] == 40 and scan["counts"]["blocks"] == 320
    ex = next(g for g in scan["groups"] if g["kind"] == "exact" and len(g["occurrences"]) == 40)
    near = next(g for g in scan["groups"] if g["kind"] == "near")
    assert len(near["occurrences"]) == 40 and near["similarity_ppm"] >= scan["method"]["threshold_ppm"]
    assert scan["counts"]["groups_exact"] == 3 and scan["counts"]["groups_near"] == 1
    perf_results.append(perf_gate.check_samples("v7_31_e2e.t_scan.max", budget_ms=10000.0, metric="max", samples_ms=[(t_scan) * 1000.0], environment=_perf_env))
    assert dup.scan(root) == scan  # 确定性
    t0 = time.perf_counter()
    res = dup.merge(root, ex["id"], confirm=True, by=BY, at=AT, reason=REASON)
    t_merge = time.perf_counter() - t0
    _schema("nf-duplicate-merge-result/1", res)
    assert res["summary"]["occurrences"] == 40 and len(res["changes"]) == 40 and res["summary"]["blocks_replaced"] == 40
    perf_results.append(perf_gate.check_samples("v7_31_e2e.t_merge.max", budget_ms=20000.0, metric="max", samples_ms=[(t_merge) * 1000.0], environment=_perf_env))
    t0 = time.perf_counter()
    v = dup.verify(root)
    t_verify = time.perf_counter() - t0
    assert v["verified"] is True and v["counts"]["stale"] == 0 and v["counts"]["receipts"] == 1
    perf_results.append(perf_gate.check_samples("v7_31_e2e.t_verify.max", budget_ms=20000.0, metric="max", samples_ms=[(t_verify) * 1000.0], environment=_perf_env))
    t0 = time.perf_counter()
    ur = dup.undo(root, res["receipt_id"], confirm=True, by=UBY, at=UAT, reason=UREASON)
    t_undo = time.perf_counter() - t0
    assert ur['undone'] is True, t_undo
    perf_results.append(perf_gate.check_samples("v7_31_e2e.t_undo.max", budget_ms=20000.0, metric="max", samples_ms=[(t_undo) * 1000.0], environment=_perf_env))
    # undo 后 40 份文档全部精确恢复
    assert dup.scan(root) == scan
    assert sb.verify(root)["verified"] is True and sb.verify(root)["counts"]["blocks"] == 0
    # 回归：前序命令/错误码/共享块验证仍可用（不因 V7-31 注册新增命令而坏）
    for args in (("outline", "--help"), ("term-change", "--help"), ("shared-block", "--help"), ("live-lint", "--help")):
        r = run_cli(*args)
        assert r.returncode == 0, (args, r.stderr[:400])
    for code, exit_code in DUP_CODES.items():
        assert CODES[code]["exit"] == exit_code
    # 新增文本 LF 无 BOM（hygiene 必跑项外的双保险）
    for rel in ("app/cli/nf_app/duplicate.py", "app/cli/nf_app/commands/duplicate_cmd.py",
                "app/tests/test_v7_31_e2e.py", "app/fixtures/duplicate/examples.json",
                "app/schema/duplicate/nf-duplicate-scan.schema.json", "app/docs/CLI.md",
                ".nf-logs/plans/2026-12-15_V7-31_DUPLICATE_CONTENT_MERGE_TOP_BENCHMARK.md"):
        raw = (REPO / rel).read_bytes()
        assert not raw.startswith(b"\xef\xbb\xbf") and b"\r\n" not in raw, rel
    perf_gate.enforce(perf_results)

