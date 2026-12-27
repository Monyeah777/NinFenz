"""V6-68 域包契约测试套件 e2e：14 道。

运行：python -X utf8 -m pytest app/tests/test_v6_68_e2e.py -q

覆盖：报告/契约 schema 闭合；好包全跑（schema/样例/断言/可达性/引用/兼容）；目录/zip 可移植与只读；
坏 schema/坏 JSON/缺文件定位；样例断言 expected/actual；坏引用摘要；多失败全列；unreachable op/capability；
版本不兼容 + --profile；与 V6-17 向导同判据（同 helper/同 code/path）；报告 digest 复算/篡改/verify-report；
性能/错误码/文档 §62/方案 §10/既有 pack 命令回归。
"""
from __future__ import annotations

import copy
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
import zipfile
from pathlib import Path

import jsonschema
import pytest

REPO = Path(__file__).resolve().parents[2]
CLI_DIR = REPO / "app" / "cli"
SCHEMA_DIR = REPO / "app" / "schema" / "domain-pack-test"
FX = REPO / "app" / "fixtures" / "domain-pack-test"
BUNDLE = FX / "sample-bundle"
for p in (CLI_DIR, REPO / "desktop" / "src"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from nf_app import domain_pack_test as dpt  # noqa: E402
from nf_app.canonical import digest_excluding  # noqa: E402
from nf_app.errors import error_info  # noqa: E402
from core import domain_pack_wizard as w  # noqa: E402
import perf_gate

KINDS = {"schema", "sample", "assertion", "reachability", "reference", "compat"}


# --------------------------------------------------------------------------- helpers
def schema(stem: str) -> dict:
    return json.loads((SCHEMA_DIR / (stem + ".schema.json")).read_text(encoding="utf-8"))


def assert_schema(stem: str, doc) -> None:
    s = schema(stem)
    jsonschema.Draft202012Validator.check_schema(s)
    errs = list(jsonschema.Draft202012Validator(s).iter_errors(doc))
    assert errs == [], (stem, [(list(e.absolute_path), e.message) for e in errs][:5])


def copy_bundle(tmp_path: Path, name: str = "bundle") -> Path:
    dst = tmp_path / name
    shutil.copytree(BUNDLE, dst)
    return dst


def load_json(p: Path) -> dict:
    return json.loads(p.read_text(encoding="utf-8"))


def save_json(p: Path, doc: dict) -> None:
    p.write_text(json.dumps(doc, ensure_ascii=False, sort_keys=True, indent=2) + "\n", encoding="utf-8", newline="\n")


def pack_of(bundle: Path) -> dict:
    return load_json(bundle / "pack.json")


def contract_of(bundle: Path) -> dict:
    return load_json(bundle / "contract.json")


def reseal(rec: dict) -> dict:
    """按作者修改内容后重封：files[].digest + draft_digest + params_digest（复用向导同一摘要公式）。"""
    for f in rec["files"]:
        f["digest"] = hashlib.sha256(f["content"].encode("utf-8")).hexdigest()
    basis = rec["basis"]
    rec["draft_digest"] = w.draft_digest_of(basis["template"], rec["params"], rec["allocation"], rec["files"], basis.get("copied_from"))
    rec["derived_from"]["params_digest"] = w.params_digest_of(rec["params"])
    return rec


def sample_of(rec: dict) -> tuple[dict, dict]:
    f = next(f for f in rec["files"] if f["kind"] == "sample")
    return f, json.loads(f["content"])


def tree_hashes(root: Path) -> dict:
    return {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(root.rglob("*")) if p.is_file()}


def run_cli(*args: str, cwd: Path | None = None, timeout: int = 120):
    env = dict(os.environ)
    env["PYTHONPATH"] = str(CLI_DIR)
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    return subprocess.run([sys.executable, "-X", "utf8", "-m", "nf_app", *args], cwd=str(cwd or REPO),
                          capture_output=True, text=True, encoding="utf-8", env=env, timeout=timeout)


def envelope(proc) -> dict:
    text = proc.stdout.strip()
    lines = text.splitlines()
    assert len(lines) == 1, "pack test --json 必须是单行信封: %r" % proc.stdout[:400]
    env = json.loads(lines[0])
    assert set(env) == {"ok", "exit", "result", "error"}, env
    assert env["exit"] == proc.returncode, (env["exit"], proc.returncode)
    assert env["ok"] is (proc.returncode == 0), env
    return env


def cli_json(*args: str, cwd: Path | None = None):
    proc = run_cli(*args, "--json", cwd=cwd)
    return proc, envelope(proc)


def fail_checks(report: dict, kind: str | None = None) -> list[dict]:
    return [c for c in report["checks"] if c["status"] == "fail" and (kind is None or c["kind"] == kind)]


def zip_bundle(src: Path, dst: Path, prefix: str = "") -> Path:
    with zipfile.ZipFile(dst, "w", zipfile.ZIP_DEFLATED) as zf:
        for p in sorted(src.rglob("*")):
            if p.is_file():
                zi = zipfile.ZipInfo(prefix + p.relative_to(src).as_posix(), date_time=(1980, 1, 1, 0, 0, 0))
                zi.external_attr = 0o644 << 16
                zf.writestr(zi, p.read_bytes())
    return dst


# 1. 报告/契约 schema 闭合；好包报告与契约过 schema
def test_q01_report_and_contract_schema_closed():
    rep_s = schema("nf-domain-pack-test-report")
    con_s = schema("nf-domain-pack-contract")
    for s in (rep_s, con_s):
        jsonschema.Draft202012Validator.check_schema(s)
        assert s["$schema"].endswith("2020-12/schema")
        assert s["additionalProperties"] is False
    assert rep_s["properties"]["schema"] == {"const": "nf-domain-pack-test-report/1"}
    assert con_s["properties"]["schema"] == {"const": "nf-domain-pack-contract/1"}
    assert set(rep_s["required"]) == {"schema", "pack", "source", "checks", "summary", "ok", "report_digest"}
    ck = rep_s["$defs"]["check"]
    assert ck["additionalProperties"] is False
    assert set(ck["properties"]["kind"]["enum"]) == KINDS
    assert set(ck["properties"]["status"]["enum"]) == {"pass", "fail", "skip"}
    assert set(ck["required"]) == {"id", "kind", "status", "location", "message", "fix"}
    assert set(rep_s["$defs"]["location"]["required"]) == {"file", "path"}
    # schema 放子目录：不改变顶层 schema 计数契约
    assert not (REPO / "app" / "schema" / "nf-domain-pack-test-report.schema.json").exists()
    assert len(sorted(SCHEMA_DIR.glob("*.schema.json"))) == 2
    report = dpt.test_pack(str(BUNDLE))
    assert_schema("nf-domain-pack-test-report", report)
    contract = contract_of(BUNDLE)
    assert_schema("nf-domain-pack-contract", contract)
    # 闭合：未知字段被拒
    bad = copy.deepcopy(contract)
    bad["unknown_field"] = 1
    assert list(jsonschema.Draft202012Validator(con_s).iter_errors(bad)), "contract schema 必须闭合"
    bad_r = copy.deepcopy(report)
    bad_r["zzz"] = 1
    assert list(jsonschema.Draft202012Validator(rep_s).iter_errors(bad_r)), "report schema 必须闭合"


# 2. 好包通过：六类 kind 全跑；summery/digest 正确；复制到临时目录不改核心可跑；只读
def test_q02_good_bundle_passes_all_kinds_portable_and_readonly(tmp_path):
    before = tree_hashes(BUNDLE)
    rep = dpt.test_pack(str(BUNDLE))
    assert rep["ok"] is True and rep["summary"]["failed"] == 0 and rep["summary"]["skipped"] == 0
    assert rep["pack"]["id"] == "测试甲域包" and rep["pack"]["version"] == "0.1.0"
    assert rep["pack"]["digest"] == pack_of(BUNDLE)["draft_digest"]
    assert {c["kind"] for c in rep["checks"]} == KINDS
    assert len({c["id"] for c in rep["checks"]}) == len(rep["checks"])
    assert rep["summary"]["total"] == len(rep["checks"]) == rep["summary"]["passed"]
    assert tree_hashes(BUNDLE) == before, "只读：好包目录内容不得变化"
    # 作者自备：复制样例包到临时目录（不改核心）直接跑 CLI
    dst = tmp_path / "my-domain-pack"
    shutil.copytree(BUNDLE, dst)
    snap = tree_hashes(dst)
    proc, env = cli_json("pack", "test", str(dst), cwd=tmp_path)
    assert proc.returncode == 0 and env["ok"] is True and env["error"] is None, proc.stderr
    rep2 = env["result"]
    assert_schema("nf-domain-pack-test-report", rep2)
    assert rep2["ok"] is True and rep2["source"] == {"path": str(dst), "kind": "dir"}
    assert rep2["pack"] == rep["pack"]
    assert tree_hashes(dst) == snap, "只读：命令行不得改包内任何文件"
    # 同参同输出（report_digest 可复算/确定）
    rep3 = dpt.test_pack(str(dst))
    assert rep3["report_digest"] == rep2["report_digest"] == dpt.report_digest(rep2)


# 3. zip 输入等价 + 顶层目录前缀 + 危险 zip 拒绝（不解压不越界）
def test_q03_zip_input_equivalent_and_unsafe_zip_rejected(tmp_path):
    src = copy_bundle(tmp_path, "src")
    before = tree_hashes(src)
    z1 = zip_bundle(src, tmp_path / "pack.zip")
    rep_dir = dpt.test_pack(str(src))
    rep_zip = dpt.test_pack(str(z1))
    assert rep_zip["ok"] is True and rep_zip["source"]["kind"] == "zip"
    assert rep_zip["pack"] == rep_dir["pack"]
    assert [c["id"] for c in rep_zip["checks"]] == [c["id"] for c in rep_dir["checks"]]
    # zip 内单层顶层目录也接受
    z2 = zip_bundle(src, tmp_path / "wrapped.zip", prefix="my-pack/")
    proc, env = cli_json("pack", "test", str(z2), cwd=tmp_path)
    assert proc.returncode == 0 and env["result"]["ok"] is True, proc.stderr
    assert tree_hashes(src) == before
    # zip-slip：../ 条目直接拒绝（NF-DPT-003 exit 3，不落盘）
    evil = tmp_path / "evil.zip"
    with zipfile.ZipFile(evil, "w") as zf:
        zf.writestr("../evil.txt", "x")
        zf.writestr("pack.json", (src / "pack.json").read_bytes())
    proc, env = cli_json("pack", "test", str(evil), cwd=tmp_path)
    assert proc.returncode == 3 and env["error"]["code"] == "NF-DPT-003", env
    assert env["error"]["path"] and env["error"]["fix"]
    assert not (tmp_path / "evil.txt").exists() and not (tmp_path.parent / "evil.txt").exists()
    # 绝对路径条目同样拒绝
    evil2 = tmp_path / "evil2.zip"
    with zipfile.ZipFile(evil2, "w") as zf:
        zf.writestr("/abs.txt", "x")
    proc, env = cli_json("pack", "test", str(evil2), cwd=tmp_path)
    assert proc.returncode == 3 and env["error"]["code"] == "NF-DPT-003"
    # 符号链接的 pack.json 拒绝（Windows 无权限建链接时跳过该子断言）
    linkb = copy_bundle(tmp_path, "linkbundle")
    (linkb / "pack.json").unlink()
    try:
        os.symlink(str(src / "pack.json"), str(linkb / "pack.json"))
    except (OSError, NotImplementedError):
        pass
    else:
        proc, env = cli_json("pack", "test", str(linkb), cwd=tmp_path)
        assert proc.returncode == 3 and env["error"]["code"] == "NF-DPT-003"


# 4. schema 非法 manifest：逐错带 file/path/fix；多失败全列；向导判据 skip
def test_q04_schema_invalid_manifest_multiple_failures_located(tmp_path):
    b = copy_bundle(tmp_path)
    rec = pack_of(b)
    rec["files"][0]["path"] = 123
    rec["params"]["version"] = "not-semver"
    save_json(b / "pack.json", rec)
    proc, env = cli_json("pack", "test", str(b), cwd=tmp_path)
    assert proc.returncode == 1 and env["error"]["code"] == "NF-DPT-001", env
    rep = env["result"]
    assert_schema("nf-domain-pack-test-report", rep)
    assert rep["ok"] is False and rep["pack"] == {"id": "", "version": "", "digest": ""}
    fails = fail_checks(rep, "schema")
    paths = {c["location"]["path"] for c in fails}
    assert "$.files[0].path" in paths and "$.params.version" in paths, paths
    assert len(fails) >= 2, "多个 schema 失败必须全列"
    for c in fails:
        assert c["location"]["file"] == "pack.json" and c["location"]["path"].startswith("$")
        assert c["message"] and c["fix"], c
    assert any(c["status"] == "skip" and c["id"] == "wizard:validators" for c in rep["checks"])
    assert rep["summary"]["failed"] == len(fails)


# 5. 缺 pack.json / 坏 JSON / 不存在 / 类型不支持 / 坏 zip：不崩，定位准确
def test_q05_missing_malformed_and_bad_inputs_do_not_crash(tmp_path):
    empty = tmp_path / "empty"
    empty.mkdir()
    proc, env = cli_json("pack", "test", str(empty), cwd=tmp_path)
    assert proc.returncode == 1 and env["error"]["code"] == "NF-DPT-001"
    rep = env["result"]
    assert_schema("nf-domain-pack-test-report", rep)
    f = fail_checks(rep)[0]
    assert f["id"] == "input:pack.json" and f["location"] == {"file": "pack.json", "path": "$"}
    assert f["fix"] and rep["summary"]["failed"] == 1
    # 坏 JSON
    bad = tmp_path / "badjson"
    bad.mkdir()
    (bad / "pack.json").write_text("{not json", encoding="utf-8")
    proc, env = cli_json("pack", "test", str(bad), cwd=tmp_path)
    assert proc.returncode == 1 and env["error"]["code"] == "NF-DPT-001"
    f = fail_checks(env["result"])[0]
    assert f["id"] == "input:pack.json:json" and f["location"]["file"] == "pack.json"
    assert "JSON" in f["message"] and f["fix"]
    # 顶层非对象
    (bad / "pack.json").write_text("[1,2,3]", encoding="utf-8")
    proc, env = cli_json("pack", "test", str(bad), cwd=tmp_path)
    assert proc.returncode == 1 and fail_checks(env["result"])[0]["id"] == "input:pack.json:object"
    # 不存在 → NF-DPT-002 exit 2
    proc, env = cli_json("pack", "test", str(tmp_path / "nope"), cwd=tmp_path)
    assert proc.returncode == 2 and env["error"]["code"] == "NF-DPT-002" and env["error"]["fix"]
    # 类型不支持（.txt 文件）
    txt = tmp_path / "x.txt"
    txt.write_text("hi", encoding="utf-8")
    proc, env = cli_json("pack", "test", str(txt), cwd=tmp_path)
    assert proc.returncode == 2 and env["error"]["code"] == "NF-DPT-002"
    # 坏 zip
    z = tmp_path / "broken.zip"
    z.write_bytes(b"not a zip")
    proc, env = cli_json("pack", "test", str(z), cwd=tmp_path)
    assert proc.returncode == 2 and env["error"]["code"] == "NF-DPT-002"
    assert "Traceback" not in proc.stderr


# 6. 缺样例：与向导同判据失败（NF-DPW-020/015，同 wizard path），带位置/fix
def test_q06_missing_sample_fails_with_wizard_location(tmp_path):
    b = copy_bundle(tmp_path)
    rec = pack_of(b)
    rec["files"] = [f for f in rec["files"] if f["kind"] != "sample"]
    save_json(b / "pack.json", rec)
    rep = dpt.test_pack(str(b))
    assert rep["ok"] is False
    fails = fail_checks(rep)
    codes = {c.get("code") for c in fails}
    assert "NF-DPW-020" in codes and "NF-DPW-015" in codes, codes
    structural = [c for c in fails if c.get("detail", {}).get("wizard_check") == "draft.structure"]
    assert any(c["detail"]["wizard_path"] == "$.files" for c in structural)
    assert any(c["detail"]["wizard_path"] == "samples/" for c in structural)
    for c in structural:
        assert c["location"]["file"] and c["location"]["path"].startswith("$")
        assert c["message"] and c["fix"] and c["detail"]["wizard_code"] == c["code"]
    # reference:draft-digest 也检出旧摘要（比向导 load 规范化更严格，且不掩盖）
    assert any(c["id"] == "reference:draft-digest" and c["status"] == "fail" for c in rep["checks"])
    proc, env = cli_json("pack", "test", str(b), cwd=tmp_path)
    assert proc.returncode == 1 and env["error"]["code"] == "NF-DPT-001"
    assert_schema("nf-domain-pack-test-report", env["result"])


# 7. 样例失败：schema/events/断言 expected vs actual 可读
def test_q07_sample_fail_expected_actual(tmp_path):
    b = copy_bundle(tmp_path)
    rec = pack_of(b)
    f, sdoc = sample_of(rec)
    sdoc["outputs"]["items"] = []
    sdoc["events"] = ["not_published_event"]
    f["content"] = json.dumps(sdoc, ensure_ascii=False, sort_keys=True, indent=2) + "\n"
    reseal(rec)
    save_json(b / "pack.json", rec)
    rep = dpt.test_pack(str(b))
    assert rep["ok"] is False
    paths = "samples/sample_01.json"
    by = {c["id"]: c for c in rep["checks"]}
    schema_f = [c for c in fail_checks(rep, "sample") if c["id"].startswith("sample:%s:schema:" % paths)]
    assert any(c["location"]["path"] == "$.outputs.items" for c in schema_f), schema_f
    ev = by["sample:%s:events" % paths]
    assert ev["status"] == "fail" and ev["location"] == {"file": paths, "path": "$.events"}
    assert ev["expected"] and ev["actual"] == ["not_published_event"] and ev["fix"]
    a1 = by["assertion:sample-items-nonempty"]
    assert a1["status"] == "fail" and a1["expected"] == 1 and a1["actual"] == [] and a1["fix"]
    assert a1["location"] == {"file": paths, "path": "$.outputs.items"}
    a2 = by["assertion:sample-events-nonempty"]
    assert a2["status"] == "pass" and a2["expected"] == 1 and a2["actual"] == ["not_published_event"]
    for c in fail_checks(rep):
        assert c["message"] and c["fix"], c


# 8. 坏引用摘要：文件 digest 不符 + 样例 provenance.template 篡改（reference 类）
def test_q08_bad_reference_digest(tmp_path):
    # (a) files[].digest 与 content 不符 → 向导同判据 NF-DPW-015 定位到该文件
    b1 = copy_bundle(tmp_path, "b1")
    rec = pack_of(b1)
    target = next(f for f in rec["files"] if f["path"] == "README.md")
    old = target["digest"]
    target["digest"] = "0" * 64
    save_json(b1 / "pack.json", rec)
    rep = dpt.test_pack(str(b1))
    assert rep["ok"] is False
    hit = [c for c in fail_checks(rep) if c.get("detail", {}).get("wizard_path") == "README.md"]
    assert hit and any(c["code"] == "NF-DPW-015" for c in hit), hit
    for c in hit:
        assert c["location"]["file"] == "README.md"
    # (b) 样例 provenance.template 改错 + 重封 → reference 检查 expected/actual
    b2 = copy_bundle(tmp_path, "b2")
    rec2 = pack_of(b2)
    f2, sdoc2 = sample_of(rec2)
    good_template = copy.deepcopy(sdoc2["provenance"]["template"])
    sdoc2["provenance"]["template"]["digest"] = "1" * 64
    f2["content"] = json.dumps(sdoc2, ensure_ascii=False, sort_keys=True, indent=2) + "\n"
    reseal(rec2)
    save_json(b2 / "pack.json", rec2)
    rep2 = dpt.test_pack(str(b2))
    assert rep2["ok"] is False
    hit2 = [c for c in fail_checks(rep2, "reference") if c["id"] == "reference:samples/sample_01.json:template"]
    assert hit2, [c["id"] for c in fail_checks(rep2)]
    c = hit2[0]
    assert c["location"] == {"file": "samples/sample_01.json", "path": "$.provenance.template"}
    assert c["expected"] == good_template and c["actual"]["digest"] == "1" * 64
    assert c["message"] and c["fix"]


# 9. 断言失败：expected/actual/location/fix；多失败全列；好断言仍 pass
def test_q09_assertion_failures_multiple_listed(tmp_path):
    b = copy_bundle(tmp_path)
    con = contract_of(b)
    con["assertions"] = [
        {"id": "wrong-pack", "file": "samples/sample_01.json", "path": "$.pack", "op": "equals", "value": "另一个包",
         "message": "包名应与清单一致", "fix": "把样例 pack 改为本包 id"},
        {"id": "missing-path", "file": "samples/sample_01.json", "path": "$.outputs.missing", "op": "exists"},
        {"id": "too-many-items", "file": "samples/sample_01.json", "path": "$.outputs.items", "op": "max_length", "value": 0},
        {"id": "still-good", "file": "samples/sample_01.json", "path": "$.outputs.items", "op": "min_length", "value": 1},
    ]
    save_json(b / "contract.json", con)
    proc, env = cli_json("pack", "test", str(b), cwd=tmp_path)
    assert proc.returncode == 1 and env["error"]["code"] == "NF-DPT-001"
    rep = env["result"]
    assert_schema("nf-domain-pack-test-report", rep)
    fails = {c["id"]: c for c in fail_checks(rep, "assertion")}
    assert set(fails) == {"assertion:wrong-pack", "assertion:missing-path", "assertion:too-many-items"}, fails
    assert fails["assertion:wrong-pack"]["expected"] == "另一个包" and fails["assertion:wrong-pack"]["actual"] == "测试甲域包"
    assert fails["assertion:missing-path"]["actual"] is None and fails["assertion:missing-path"]["expected"] == "exists"
    assert fails["assertion:too-many-items"]["expected"] == 0 and len(fails["assertion:too-many-items"]["actual"]) == 1
    for c in fails.values():
        assert c["location"] == {"file": "samples/sample_01.json", "path": {"assertion:wrong-pack": "$.pack", "assertion:missing-path": "$.outputs.missing", "assertion:too-many-items": "$.outputs.items"}[c["id"]]}
        assert c["fix"] and c["message"]
    assert next(c for c in rep["checks"] if c["id"] == "assertion:still-good")["status"] == "pass"
    assert rep["summary"]["failed"] == 3
    # 断言引用包内不存在的文件 → 失败定位到该文件
    con["assertions"] = [{"id": "ghost", "file": "samples/nope.json", "path": "$.x", "op": "exists"}]
    save_json(b / "contract.json", con)
    rep2 = dpt.test_pack(str(b))
    g = next(c for c in rep2["checks"] if c["id"] == "assertion:ghost")
    assert g["status"] == "fail" and g["location"] == {"file": "samples/nope.json", "path": "$"} and g["expected"] and g["fix"]


# 10. 不可达 op / capability：fail 带 contract.json 路径与 fix；未知 registry 不静默通过
def test_q10_unreachable_op_and_capability(tmp_path):
    b = copy_bundle(tmp_path)
    con = contract_of(b)
    con["reachability"]["ops"].append("definitely-not-a-registered-op")
    con["reachability"]["capabilities"].append("root-access")
    save_json(b / "contract.json", con)
    rep = dpt.test_pack(str(b))
    assert rep["ok"] is False
    fails = fail_checks(rep, "reachability")
    by_id = {c["id"]: c for c in fails}
    op = by_id["reachability:op:definitely-not-a-registered-op"]
    cap = by_id["reachability:capability:root-access"]
    assert op["location"] == {"file": "contract.json", "path": "$.reachability.ops[2]"}
    assert cap["location"] == {"file": "contract.json", "path": "$.reachability.capabilities[2]"}
    assert op["expected"] == "registered op" and op["actual"] == "definitely-not-a-registered-op"
    assert cap["expected"] == "registered capability" and cap["actual"] == "root-access"
    assert "不可达" in op["message"] and "不可达" in cap["message"]
    assert op["fix"] and cap["fix"]
    # 已注册的仍 pass（不因一个坏项全红/漏报）
    assert next(c for c in rep["checks"] if c["id"] == "reachability:op:domain-pack-validate")["status"] == "pass"
    # 没有 reachability 声明 → skip（不静默 pass）
    b2 = copy_bundle(tmp_path, "b2")
    con2 = contract_of(b2)
    con2.pop("reachability")
    save_json(b2 / "contract.json", con2)
    rep2 = dpt.test_pack(str(b2))
    assert rep2["ok"] is True and next(c for c in rep2["checks"] if c["id"] == "reachability:declared")["status"] == "skip"
    assert rep2["summary"]["skipped"] >= 1


# 11. 版本不兼容（spec / capability）+ --profile 覆盖 + 非法 profile
def test_q11_version_incompatible_and_profile(tmp_path):
    # (a) spec 2.0.0 vs 内置 profile 1.x → incompatible
    b = copy_bundle(tmp_path)
    con = contract_of(b)
    con["compat"]["spec_version"] = "2.0.0"
    con["compat"]["requires"].append({"name": "nf.future-capability", "range": ">=1.0.0"})
    save_json(b / "contract.json", con)
    rep = dpt.test_pack(str(b))
    assert rep["ok"] is False
    fails = {c["id"]: c for c in fail_checks(rep, "compat")}
    spec = fails["compat:spec_range"]
    assert spec["location"] == {"file": "contract.json", "path": "$.compat.spec_version"}
    assert spec["actual"] == "2.0.0" and "supported_spec" in spec["expected"]
    assert spec["detail"]["verdict"] == "incompatible" and spec["detail"]["compatible"] is False
    miss = fails["compat:requires:nf.future-capability"]
    assert miss["actual"] == "missing"
    assert miss["location"]["path"] == "$.compat.requires[3].range"
    assert spec["fix"] and miss["fix"]
    # optional 缺失不阻塞：仍 pass
    assert next(c for c in rep["checks"] if c["id"] == "compat:requires:optional-telemetry")["status"] == "pass"
    # (b) --profile 显式给消费方：supported_spec 2.x + nf.future-capability + nf.domain-pack 2.x → compatible
    prof = {"schema": "nf-consumer-profile/1", "id": "e2e-consumer/2", "supported_spec": ">=2.0.0 <3.0.0",
            "capabilities": {"nf.domain-pack": ">=2.0.0", "nf.capability-index": ">=1.0.0", "nf.future-capability": ">=1.0.0"},
            "supports_adapters": [], "legacy_read": False}
    pp = tmp_path / "profile.json"
    save_json(pp, prof)
    rep2 = dpt.test_pack(str(b), profile_path=str(pp))
    # nf.domain-pack >=1.0.0 与 profile >=2.0.0 有交集 → 全部 compat pass
    assert rep2["ok"] is True, [c for c in rep2["checks"] if c["status"] == "fail"]
    assert all(c["status"] == "pass" for c in rep2["checks"] if c["kind"] == "compat")
    # (c) 非法 profile：不存在/坏 JSON/不满足 profile schema → NF-DPT-004 exit 2
    proc, env = cli_json("pack", "test", str(b), "--profile", str(tmp_path / "none.json"), cwd=tmp_path)
    assert proc.returncode == 2 and env["error"]["code"] == "NF-DPT-004"
    badp = tmp_path / "badprofile.json"
    badp.write_text("{bad", encoding="utf-8")
    proc, env = cli_json("pack", "test", str(b), "--profile", str(badp), cwd=tmp_path)
    assert proc.returncode == 2 and env["error"]["code"] == "NF-DPT-004"
    badp2 = tmp_path / "badprofile2.json"
    save_json(badp2, {"schema": "nf-consumer-profile/2", "id": "x", "supported_spec": ">=1.0.0", "legacy_read": False})
    proc, env = cli_json("pack", "test", str(b), "--profile", str(badp2), cwd=tmp_path)
    assert proc.returncode == 2 and env["error"]["code"] == "NF-DPT-004" and env["error"]["path"]


# 12. 与 V6-17 向导同判据：wizard accepted → pack test pass；改一条 → 同 code/同 path
def test_q12_wizard_parity_good_and_mutated(tmp_path):
    wroot = tmp_path / "data"
    params = {"domain": "测试乙域", "category": "测试乙域", "pack_id": "测试乙域包", "title": "测试乙域包",
              "description": "V6-68 parity"}
    rec = w.new_draft(str(wroot), str(REPO), params, at="2026-12-17T00:00:00Z")
    rec = w.validate_draft(str(wroot), str(REPO), rec["id"], at="2026-12-17T00:00:00Z")
    assert rec["state"] == "validated" and rec["validation"]["ok"] is True and rec["validation"]["issues"] == []
    good = tmp_path / "good"
    good.mkdir()
    save_json(good / "pack.json", rec)
    shutil.copyfile(BUNDLE / "contract.json", good / "contract.json")
    # contract 断言里的 pack/module 字面量是甲域的，换个只含 schema/reachability/compat 的契约避免误红
    con = contract_of(BUNDLE)
    con["assertions"] = []
    save_json(good / "contract.json", con)
    rep_good = dpt.test_pack(str(good))
    assert rep_good["ok"] is True, [(c["id"], c["message"]) for c in fail_checks(rep_good)]
    # 改一条向导判据可检的：删掉 sample 文件类（不更新 allocation.sample_ids）
    bad = copy.deepcopy(rec)
    bad["files"] = [f for f in bad["files"] if f["kind"] != "sample"]
    # 写回向导数据根同名草案文件，再用向导 load+validate 实跑（与 CLI 同 validate_draft 路径）
    dpath = w.draft_path(str(wroot), bad["id"])
    save_json(dpath, bad)
    rec_bad = w.validate_draft(str(wroot), str(REPO), bad["id"], at="2026-12-17T00:00:00Z")
    v = rec_bad["validation"]
    assert v["ok"] is False and v["issues"], "向导必须判定该变体失败"
    wiz_pairs = {(i["code"], i["path"]) for i in v["issues"]}
    assert ("NF-DPW-020", "$.files") in wiz_pairs and ("NF-DPW-015", "samples/") in wiz_pairs, wiz_pairs
    badb = tmp_path / "bad"
    badb.mkdir()
    save_json(badb / "pack.json", rec_bad)
    rep_bad = dpt.test_pack(str(badb))
    assert rep_bad["ok"] is False
    got_pairs = {(c.get("detail", {}).get("wizard_code"), c.get("detail", {}).get("wizard_path"))
                 for c in rep_bad["checks"] if c.get("detail", {}).get("checker") == "v6-17:domain_pack_wizard"}
    assert wiz_pairs <= got_pairs, (wiz_pairs - got_pairs)
    # 同错 code 与 path：逐条能对上
    for code, path in wiz_pairs:
        matches = [c for c in fail_checks(rep_bad) if c.get("code") == code and c.get("detail", {}).get("wizard_path") == path]
        assert matches, (code, path)
        assert matches[0]["code"] == code
        assert matches[0]["location"]["file"] and matches[0]["location"]["path"].startswith("$")


# 13. 报告 digest 复算 / 篡改检测 / verify-report CLI
def test_q13_report_digest_and_verify_report(tmp_path):
    rep = dpt.test_pack(str(BUNDLE))
    assert rep["report_digest"] == digest_excluding(rep, ["report_digest"]) == dpt.report_digest(rep)
    vr = dpt.verify_report(rep)
    assert vr["ok"] is True and vr["issues"] == [] and vr["report_digest"] == rep["report_digest"]
    # 篡改 check 内容但不改 digest → 摘要不符
    t = copy.deepcopy(rep)
    t["checks"][0]["message"] = "tampered"
    v2 = dpt.verify_report(t)
    assert v2["ok"] is False and any(i["code"] == "REPORT_DIGEST_MISMATCH" for i in v2["issues"])
    # 只重算 digest 但 summary/ok 被改 → 计数/ok 一致性仍拦
    t2 = copy.deepcopy(rep)
    t2["summary"]["failed"] = 1
    t2["report_digest"] = dpt.report_digest(t2)
    v3 = dpt.verify_report(t2)
    assert v3["ok"] is False and any(i["code"] == "REPORT_SUMMARY_MISMATCH" for i in v3["issues"])
    t3 = copy.deepcopy(rep)
    t3["ok"] = False
    t3["report_digest"] = dpt.report_digest(t3)
    v4 = dpt.verify_report(t3)
    assert v4["ok"] is False and any(i["code"] == "REPORT_OK_MISMATCH" for i in v4["issues"])
    # 失败 check 缺 fix 被拦
    t4 = copy.deepcopy(rep)
    t4["checks"][0]["status"] = "fail"
    t4["checks"][0]["fix"] = ""
    t4["summary"] = {"total": len(t4["checks"]), "passed": len(t4["checks"]) - 1, "failed": 1, "skipped": 0}
    t4["ok"] = False
    t4["report_digest"] = dpt.report_digest(t4)
    v5 = dpt.verify_report(t4)
    assert v5["ok"] is False and any(i["code"] == "REPORT_FAIL_WITHOUT_FIX" for i in v5["issues"])
    # CLI：--json 单行；verify-report 好报告 exit 0，坏报告 NF-DPT-005 exit 1
    proc, env = cli_json("pack", "test", str(BUNDLE), cwd=tmp_path)
    assert proc.returncode == 0 and env["result"]["report_digest"] == rep["report_digest"]
    rp = tmp_path / "report.json"
    rp.write_text(json.dumps(env["result"], ensure_ascii=False), encoding="utf-8")
    proc, env2 = cli_json("pack", "verify-report", "--file", str(rp), cwd=tmp_path)
    assert proc.returncode == 0 and env2["result"]["ok"] is True and env2["result"]["report_digest"] == rep["report_digest"]
    tampered = json.loads(rp.read_text(encoding="utf-8"))
    tampered["checks"][0]["message"] = "tampered"
    tp = tmp_path / "tampered.json"
    tp.write_text(json.dumps(tampered, ensure_ascii=False), encoding="utf-8")
    proc, env3 = cli_json("pack", "verify-report", "--file", str(tp), cwd=tmp_path)
    assert proc.returncode == 1 and env3["error"]["code"] == "NF-DPT-005"
    assert any(i["code"] == "REPORT_DIGEST_MISMATCH" for i in env3["result"]["issues"])
    # 源码可复算：report_digest=sha256(canonical(report 去 report_digest))
    raw = rep["report_digest"]
    assert raw == hashlib.sha256(json.dumps({k: v for k, v in rep.items() if k != "report_digest"}, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")).hexdigest()


# 14. 性能 / 只读 / 人读摘要 / 文档 §62+§10 / 错误码 / 既有 pack 命令回归 / 坏输入不崩
def test_q14_perf_human_docs_errorcodes_and_existing_pack_surface(tmp_path):
    _perf_env = perf_gate.preflight()
    perf_results: list = []
    b = copy_bundle(tmp_path)
    before = tree_hashes(b)
    t0 = time.time()
    proc = run_cli("pack", "test", str(b), "--json", cwd=tmp_path, timeout=60)
    elapsed = time.time() - t0
    assert proc.returncode == 0, proc.stderr
    perf_results.append(perf_gate.check_samples("v6_68_e2e.pack_test.max", budget_ms=20000.0, metric="max", samples_ms=[(elapsed) * 1000.0], environment=_perf_env))
    assert tree_hashes(b) == before, "只读：不得改输入包"
    env = envelope(proc)
    rep = env["result"]
    assert rep["ok"] is True and rep["summary"]["total"] >= 30
    # 人读摘要：标题/OK/各状态行/摘要/fix；非 JSON 单行
    hp = run_cli("pack", "test", str(b), cwd=tmp_path)
    assert hp.returncode == 0 and "nf pack test" in hp.stdout and "OK" in hp.stdout
    assert "PASS" in hp.stdout and "assertion:sample-items-nonempty" in hp.stdout and "report_digest=" in hp.stdout
    assert "skipped=0" in hp.stdout
    # 失败人读：stderr 有 NF-DPT-001，stdout 仍是可读结果（human summary）
    bad = copy_bundle(tmp_path, "bad")
    con = contract_of(bad)
    con["reachability"]["ops"].append("nope-op")
    save_json(bad / "contract.json", con)
    hp2 = run_cli("pack", "test", str(bad), cwd=tmp_path)
    assert hp2.returncode == 1 and "NF-DPT-001" in (hp2.stderr + hp2.stdout)
    # 错误码登记：001..005 + exit
    expected = {"NF-DPT-001": 1, "NF-DPT-002": 2, "NF-DPT-003": 3, "NF-DPT-004": 2, "NF-DPT-005": 1}
    for code, ex in expected.items():
        info = error_info(code)
        assert info["exit"] == ex and info["message"] and info["fix"], code
    # 既有 pack 命令未被破坏
    h = run_cli("pack", "--help", cwd=tmp_path)
    assert h.returncode == 0
    for sub in ("update", "apply", "rollback", "test", "verify-report"):
        assert sub in h.stdout, sub
    h2 = run_cli("pack", "test", "--help", cwd=tmp_path)
    assert h2.returncode == 0 and "--profile" in h2.stdout
    # 文档 §62 与方案 §10
    cli_doc = (REPO / "app" / "docs" / "CLI.md").read_text(encoding="utf-8")
    assert "## 62." in cli_doc and "nf pack test" in cli_doc and "nf-domain-pack-test-report/1" in cli_doc
    assert "nf-domain-pack-contract/1" in cli_doc and "report_digest" in cli_doc and "NF-DPT-001" in cli_doc
    plan_doc = (REPO / ".nf-logs" / "plans" / "2026-12-15_V6-68_DOMAIN_PACK_CONTRACT_TEST_SUITE_TOP_BENCHMARK.md").read_text(encoding="utf-8")
    assert "## 10." in plan_doc and "V6-68" in plan_doc and "test_v6_68_e2e.py" in plan_doc
    assert "§62" in plan_doc or "CLI.md" in plan_doc
    # schema 仍在子目录（不改变顶层 schema 计数契约）
    assert len(sorted(SCHEMA_DIR.glob("*.schema.json"))) == 2
    perf_gate.enforce(perf_results)
