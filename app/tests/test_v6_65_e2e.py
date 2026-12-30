"""V6-65 能力索引自动生成 e2e（14 道）。

运行：python -X utf8 -m pytest app/tests/test_v6_65_e2e.py -q
覆盖：schema/全 ops/分组；读写例子实跑（golden 写例 + registry 读例）；verify OK；registry 变更
过期；新增 op 自动；删除 op；篡改 index/llms/AGENT_START；llms 生成区 digest/指针/不手抄；
坏 registry/缺 example/源例子变化 fail-closed；CLI show/search/verify 只读与路径校验；性能。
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
from pathlib import Path

import jsonschema
import pytest

from conftest import CLI_DIR, REPO, run_cli_inprocess as run_cli

sys.path.insert(0, str(CLI_DIR))
sys.path.insert(0, str(REPO / "scripts"))
from nf_app import capability_index as ci  # noqa: E402
from nf_app import core  # noqa: E402
from nf_app.canonical import canonical_bytes  # noqa: E402
import perf_gate

PLAN = REPO / ".nf-logs" / "plans" / "2026-12-15_V6-65_CAPABILITY_INDEX_AUTOGEN_TOP_BENCHMARK.md"
INDEX = REPO / ci.INDEX_REL
SCHEMA_PATH = REPO / ci.SCHEMA_REL
EXAMPLES_PATH = REPO / ci.EXAMPLES_REL
GENERATOR_SRC = CLI_DIR / "nf_app" / "capability_index.py"
SCRIPT_SRC = REPO / "scripts" / "nf_capability_index.py"
OP_KEYS = ["name", "title", "kind", "read_write", "domain", "description", "summary", "capability",
           "side_effect", "consent_required", "status", "deprecated", "annotations", "input_schema",
           "example", "example_status", "digest", "llms"]


def _load(path) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _sha_obj(v) -> str:
    return hashlib.sha256(canonical_bytes(v)).hexdigest()


def _sha_file(path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _index() -> dict:
    return _load(INDEX)


def _registry() -> dict:
    return _load(REPO / ci.REGISTRY_REL)


def _redigest(reg: dict) -> dict:
    reg["registry_digest"] = _sha_obj({k: v for k, v in reg.items() if k != "registry_digest"})
    return reg


def _clone(tmp_path: Path) -> Path:
    dst = tmp_path / "repo"
    for rel in (ci.REGISTRY_REL, ci.GOLDEN_REL, ci.EXAMPLES_REL, ci.INDEX_REL, ci.LLMS_REL,
                ci.AGENT_START_REL, ci.SCHEMA_REL):
        s = REPO / rel
        d = dst / rel
        d.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(s, d)
    return dst


def _write_json(path: Path, obj) -> None:
    path.write_text(json.dumps(obj, ensure_ascii=False, sort_keys=True, indent=1) + "\n", encoding="utf-8")


def _cli(*args: str, cwd: Path | None = None):
    return run_cli("capability-index", *args, "--json", cwd=cwd)


def _script(*args: str, cwd: Path | None = None):
    env = dict(os.environ)
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    env["PYTHONPATH"] = str(CLI_DIR)
    return subprocess.run([sys.executable, "-X", "utf8", str(SCRIPT_SRC), *args], cwd=str(cwd or REPO),
                          capture_output=True, text=True, encoding="utf-8", env=env, timeout=180)


def _run_example(o: dict, work: Path) -> str:
    """与 example.runner 同一语义：读例 cwd=仓库根；写例 cwd=临时沙箱（setup.copy_fixture→$TMP/root，不写仓库）。"""
    ex = o["example"]
    op = o["name"]
    work.mkdir(parents=True, exist_ok=True)
    tmp = str(work).replace("\\", "/")
    (work / "root").mkdir(parents=True, exist_ok=True)
    if ex["kind"] == "write":
        sandbox = work / "sandbox"
        sandbox.mkdir(parents=True, exist_ok=True)
        (sandbox / "root").mkdir(exist_ok=True)
        setup = ex.get("setup") or {}
        cf = setup.get("copy_fixture")
        if cf:
            assert cf["to"] == "$TMP/root" and cf["from"].startswith("app/fixtures/")
            src = (REPO / cf["from"]).resolve()
            assert str(src).startswith(str((REPO / "app" / "fixtures").resolve()) + os.sep)
            shutil.copytree(src, sandbox / "root", dirs_exist_ok=True)
        tmp = str(sandbox).replace("\\", "/")
        req = ci._subst(copy.deepcopy(ex["input"]), tmp, REPO)
        old = os.getcwd()
        try:
            os.chdir(str(sandbox))
            env = core.call(op, req, timeout=30)
        finally:
            os.chdir(old)
    else:
        req = ci._subst(copy.deepcopy(ex["input"]), tmp, REPO)
        env = core.call(op, req, timeout=30)
    assert env.get("ok") is True, (op, env.get("error"))
    norm = ci._normalize(env["result"], tmp, REPO)
    return _sha_obj(norm)


# ------------------------------------------------------------------ 01
def test_01_index_schema_and_digest():
    doc = _index()
    schema = _load(SCHEMA_PATH)
    jsonschema.Draft202012Validator.check_schema(schema)
    errs = sorted(jsonschema.Draft202012Validator(schema).iter_errors(doc), key=lambda e: list(e.absolute_path))
    assert errs == [], [(list(e.absolute_path), e.message) for e in errs[:5]]
    assert doc["schema"] == "nf-capability-index/1"
    assert doc["index_id"] == "ci_" + doc["index_digest"][:16]
    assert ci.index_digest_of(doc) == doc["index_digest"]
    reg = _registry()
    reg_digest = _sha_obj({k: v for k, v in reg.items() if k != "registry_digest"})
    assert doc["generated_from"]["registry"]["digest"] == reg_digest == reg["registry_digest"]
    assert doc["generated_from"]["registry"]["entries"] == len(reg["entries"])
    assert doc["generator"]["path"] == "scripts/nf_capability_index.py"
    assert (REPO / doc["generator"]["path"]).is_file() and (REPO / doc["generator"]["module"]).is_file()
    assert doc["generated_from"]["schema"]["sha256"] == _sha_file(SCHEMA_PATH)
    region = ci.extract_region((REPO / ci.LLMS_REL).read_text(encoding="utf-8"))
    assert region is not None
    assert hashlib.sha256(region.encode("utf-8")).hexdigest() == doc["llms"]["region_sha256"]


# ------------------------------------------------------------------ 02
def test_02_all_ops_fields_groups_and_digests():
    doc = _index()
    reg = _registry()
    entries = reg["entries"]
    by = {e["name"]: e for e in entries}
    ops = doc["ops"]
    names = [o["name"] for o in ops]
    assert names == sorted(by), "索引必须全量覆盖当前 registry 全部 op，且按 name 排序"
    assert len(names) == len(set(names)) == len(entries) == doc["counts"]["ops"] == 884
    assert doc["counts"]["read"] == sum(1 for e in entries if e["annotations"]["readOnlyHint"]) == 635
    assert doc["counts"]["write"] == doc["counts"]["ops"] - doc["counts"]["read"] == 249
    group_names: list[str] = []
    for g in doc["groups"]:
        assert g["count"] == len(g["ops"])
        assert g["read"] + g["write"] == g["count"]
        assert g["ops"] == sorted(g["ops"])
        for n in g["ops"]:
            assert n in by and by[n]["name"].split("-", 1)[0] == g["domain"]
            assert ci._domain(n) == g["domain"]
        group_names += g["ops"]
    assert sorted(group_names) == names
    assert len(doc["groups"]) == doc["counts"]["groups"]
    for o in ops:
        for k in OP_KEYS:
            assert k in o, (o.get("name"), k)
        e = by[o["name"]]
        rw = "read" if e["annotations"]["readOnlyHint"] is True else "write"
        assert o["kind"] == o["read_write"] == rw, o["name"]
        assert o["description"] == o["summary"] == e["summary"]
        assert o["digest"] == _sha_obj(e), o["name"]
        assert o["input_schema"]["sha256"] == _sha_obj(e["input_schema"])
        assert o["input_schema"]["ref"].endswith("/input_schema") and len(o["input_schema"]["required"]) == len(set(o["input_schema"]["required"]))
        assert set(o["input_schema"]["required"]) <= set(o["input_schema"]["properties"]) | set(e["input_schema"].get("required") or [])
        assert o["llms"]["path"] == "llms.txt" and o["example_status"] in ("verified", "not_included", "missing")
        assert (o["example"] is not None) == (o["example_status"] == "verified")
    assert doc["counts"]["examples"] == sum(1 for o in ops if o["example"] is not None)
    assert doc["counts"]["ops_without_example"] == 884 - doc["counts"]["examples"]


# ------------------------------------------------------------------ 03
def test_03_executable_read_examples_all_run(tmp_path):
    doc = _index()
    read_ex = [o for o in doc["ops"] if o["example"] is not None and o["kind"] == "read"]
    assert len(read_ex) == doc["counts"]["read_examples"] == 16
    expected_names = {"canonical", "capability-get", "capability-list", "capability-registry",
                      "graph-compile", "graph-validate", "import-sniff", "map-suggest", "pack-diff",
                      "pack-hash", "pack-verify", "project-validate", "protocol-render", "protocol-validate",
                      "spec-validate", "validate"}
    assert {o["name"] for o in read_ex} == expected_names
    for o in read_ex:
        ex = o["example"]
        assert ex["id"] == "%s::%s" % (o["name"], ex["example_name"])
        assert ex["op"] == o["name"] and ex["kind"] == "read" and ex["source"] == "registry"
        assert ex["expect_ok"] is True and ex["expect_exit"] == 0
        assert ex["input_digest"] == _sha_obj(ex["input"])
        got = _run_example(o, tmp_path / o["name"])
        assert got == ex["expected_digest"], "只读例子实跑摘要不符：%s" % o["name"]


# ------------------------------------------------------------------ 04
def test_04_executable_write_examples_golden_consent(tmp_path):
    doc = _index()
    write_ex = [o for o in doc["ops"] if o["example"] is not None and o["kind"] == "write"]
    assert len(write_ex) == doc["counts"]["write_examples"] == 45
    assert {o["name"] for o in write_ex} >= {"audit-append", "diff-accept", "slot-task-create", "trust-root-add", "var-freeze"}
    assert sum(1 for o in write_ex if o["consent_required"]) > 0
    blob = json.dumps([o["example"]["input"] for o in write_ex], ensure_ascii=False)
    for leaked in ("C:\\Users", "C:/Users", "D:\\NinFenz", "D:/NinFenz", "AppData"):
        assert leaked not in blob, leaked
    setup_ops = [o["name"] for o in write_ex if (o["example"].get("setup") or {}).get("copy_fixture")]
    assert len(setup_ops) >= 7, setup_ops
    assert all(isinstance(o["example"].get("setup"), dict) for o in write_ex)
    setup_blob = json.dumps([o["example"].get("setup") for o in write_ex], ensure_ascii=False)
    for leaked in ("C:\\Users", "C:/Users", "D:\\NinFenz", "D:/NinFenz", "AppData"):
        assert leaked not in setup_blob, leaked
    for o in write_ex:
        ex = o["example"]
        assert ex["source"] == "captured-golden", o["name"]
        assert ex["kind"] == "write" and ex["op"] == o["name"]
        assert ex["input_digest"] == _sha_obj(ex["input"])
        got = _run_example(o, tmp_path / o["name"])
        assert got == ex["expected_digest"], "写例子实跑摘要不符：%s" % o["name"]


# ------------------------------------------------------------------ 05
def test_05_included_examples_complete_fixture_and_honest_nulls():
    doc = _index()
    fx = _load(EXAMPLES_PATH)
    assert fx["schema"] == "nf-capability-index-examples/1"
    assert fx["runner"] == "nf_app.core.call"
    fixture_names = set(fx["examples"])
    included = {o["name"]: o for o in doc["ops"] if o["example"] is not None}
    assert set(included) == fixture_names
    assert len(included) == fx["count"] == doc["counts"]["examples"] == doc["generated_from"]["examples"]["count"] == 61
    assert doc["generated_from"]["examples"]["sha256"] == _sha_file(EXAMPLES_PATH)
    for name, o in included.items():
        row = fx["examples"][name]
        assert row["example_name"] == o["example"]["example_name"]
        assert row["source"] == o["example"]["source"]
        assert row["input_digest"] == o["example"]["input_digest"] == _sha_obj(o["example"]["input"])
        assert row["expected_digest"] == o["example"]["expected_digest"]
        assert len(o["example"]["expected_digest"]) == 64
    for o in doc["ops"]:
        if o["name"] not in fixture_names:
            assert o["example"] is None and o["example_status"] == "not_included", o["name"]
    assert doc["counts"]["examples_missing"] == 0
    assert doc["counts"]["read_examples"] + doc["counts"]["write_examples"] == doc["counts"]["examples"]


# ------------------------------------------------------------------ 06
def test_06_verify_ok_cli_parity_script_check_and_docs():
    doc = _index()
    report = ci.verify(REPO)
    assert report["ok"] is True and report["issues"] == [] and report["stale"] is False
    assert report["mode"] == "verify" and report["schema_checked"] is True
    assert report["index_digest"] == report["expected_index_digest"] == doc["index_digest"]
    assert report["counts"] == {"expected_ops": 884, "stored_ops": 884}
    assert ci.check(REPO)["ok"] is True
    env = _cli("verify")
    assert env.returncode == 0
    j = env.envelope()
    assert j["ok"] is True and j["result"]["ok"] is True and j["result"]["issues"] == []
    assert j["result"]["expected_index_digest"] == doc["index_digest"]
    p = _script("--check", "--json")
    assert p.returncode == 0, p.stderr
    assert json.loads(p.stdout)["ok"] is True
    p = _script("--verify", "--json")
    assert p.returncode == 0 and json.loads(p.stdout)["result"]["ok"] is True
    # 文档：CLI §59 + 方案 §10
    cli_doc = (REPO / "app" / "docs" / "CLI.md").read_text(encoding="utf-8")
    assert "## 59." in cli_doc and "capability-index" in cli_doc and "V6-65" in cli_doc
    plan = PLAN.read_text(encoding="utf-8")
    assert "## 10." in plan and "V6-65" in plan


# ------------------------------------------------------------------ 07
def test_07_stale_registry_change_verify_fails_then_write_heals(tmp_path):
    repo = _clone(tmp_path)
    reg = _load(repo / ci.REGISTRY_REL)
    entry = next(e for e in reg["entries"] if e["name"] == "canonical")
    entry["summary"] = entry["summary"] + " [v6-65 stale probe]"
    _write_json(repo / ci.REGISTRY_REL, _redigest(reg))
    before = _sha_file(repo / ci.INDEX_REL)
    r = ci.verify(repo)
    assert r["ok"] is False and r["stale"] is True
    codes = {i["code"] for i in r["issues"]}
    assert {"CI-STALE-REGISTRY", "CI-STALE-OPS-CHANGED", "CI-STALE-INDEX"} <= codes, codes
    assert "canonical" in r["ops"]["changed"]
    env = _cli("verify", "--repo", str(repo))
    assert env.returncode == 1
    j = env.envelope()
    assert j["error"]["code"] == "NF-CIDX-001" and j["result"]["ok"] is False
    assert "CI-STALE-REGISTRY" in {i["code"] for i in j["result"]["issues"]}
    p = _script("--check", "--repo", str(repo), "--json")
    assert p.returncode == 1 and json.loads(p.stdout)["ok"] is False
    assert _sha_file(repo / ci.INDEX_REL) == before, "verify/--check 必须只读"
    wr = ci.write(repo)
    assert wr["ok"] is True and ci.INDEX_REL in wr["changed"]
    assert ci.check(repo)["ok"] is True and ci.verify(repo)["ok"] is True
    healed = next(o for o in _load(repo / ci.INDEX_REL)["ops"] if o["name"] == "canonical")
    assert "[v6-65 stale probe]" in healed["description"]


# ------------------------------------------------------------------ 08
def test_08_new_op_auto_included_without_manual_list(tmp_path):
    repo = _clone(tmp_path)
    reg = _load(repo / ci.REGISTRY_REL)
    fake = copy.deepcopy(next(e for e in reg["entries"] if e["name"] == "canonical"))
    fake["name"] = "v853-fake-probe"
    fake["title"] = "V853 Fake Probe"
    fake["summary"] = "fake op added by v6-65 e2e: proves new op auto inclusion"
    fake["examples"] = []
    reg["entries"].append(fake)
    _write_json(repo / ci.REGISTRY_REL, _redigest(reg))
    r = ci.check(repo)
    assert r["ok"] is False
    assert "CI-STALE-OPS-ADDED" in {i["code"] for i in r["issues"]}
    assert "v853-fake-probe" in r["ops"]["added"]
    wr = ci.write(repo)
    assert wr["ok"] is True and wr["counts"]["ops"] == 885
    doc = _load(repo / ci.INDEX_REL)
    names = [o["name"] for o in doc["ops"]]
    assert "v853-fake-probe" in names and len(names) == 885
    new = next(o for o in doc["ops"] if o["name"] == "v853-fake-probe")
    assert new["kind"] == "read" and new["example"] is None and new["example_status"] == "not_included"
    assert any(g["domain"] == "v853" and g["ops"] == ["v853-fake-probe"] for g in doc["groups"])
    assert ci.check(repo)["ok"] is True and ci.verify(repo)["ok"] is True
    # 生成器不硬编码 op 名单
    src = GENERATOR_SRC.read_text(encoding="utf-8") + SCRIPT_SRC.read_text(encoding="utf-8")
    assert "v853-fake-probe" not in src and "action-apply" not in src and "slot-task-create" not in src
    first = (repo / ci.INDEX_REL).read_bytes()
    wr2 = ci.write(repo)
    assert wr2["changed"] == [] and (repo / ci.INDEX_REL).read_bytes() == first


# ------------------------------------------------------------------ 09
def test_09_removed_op_stale_then_write_excludes_it(tmp_path):
    repo = _clone(tmp_path)
    reg = _load(repo / ci.REGISTRY_REL)
    reg["entries"] = [e for e in reg["entries"] if e["name"] != "canonical"]
    _write_json(repo / ci.REGISTRY_REL, _redigest(reg))
    r = ci.check(repo)
    assert r["ok"] is False
    assert "CI-STALE-OPS-REMOVED" in {i["code"] for i in r["issues"]}
    assert "canonical" in r["ops"]["removed"]
    wr = ci.write(repo)
    assert wr["ok"] is True and wr["counts"]["ops"] == 883 and wr["counts"]["read_examples"] == 15
    doc = _load(repo / ci.INDEX_REL)
    assert "canonical" not in [o["name"] for o in doc["ops"]]
    assert doc["counts"]["examples"] == 60
    # 夹具里 canonical 的旧捕获变成孤儿：不阻塞、不进索引；写后 check/verify 为绿
    assert ci.check(repo)["ok"] is True and ci.verify(repo)["ok"] is True
    region = ci.extract_region((repo / ci.LLMS_REL).read_text(encoding="utf-8"))
    assert "ops=883" in region and "entries=883" in region


# ------------------------------------------------------------------ 10
def test_10_tamper_index_llms_agent_start_detected():
    with tempfile_tmp() as tmp_path:
        repo = _clone(tmp_path / "a")
        doc = _load(repo / ci.INDEX_REL)
        doc["ops"][0]["description"] = doc["ops"][0]["description"] + " TAMPERED"
        _write_json(repo / ci.INDEX_REL, doc)
        r = ci.verify(repo)
        assert r["ok"] is False
        codes = {i["code"] for i in r["issues"]}
        assert {"CI-TAMPER-DIGEST", "CI-STALE-INDEX"} <= codes, codes
        env = _cli("verify", "--repo", str(repo))
        assert env.returncode == 1 and env.envelope()["error"]["code"] == "NF-CIDX-001"

        repo2 = _clone(tmp_path / "b")
        lp = repo2 / ci.LLMS_REL
        txt = lp.read_text(encoding="utf-8")
        assert "ops=884" in txt
        lp.write_text(txt.replace("ops=884", "ops=999", 1), encoding="utf-8")
        r2 = ci.verify(repo2)
        codes2 = {i["code"] for i in r2["issues"]}
        assert r2["ok"] is False and {"CI-STALE-LLMS", "CI-TAMPER-LLMS-DIGEST"} <= codes2, codes2

        repo3 = _clone(tmp_path / "c")
        ap = repo3 / ci.AGENT_START_REL
        atxt = ap.read_text(encoding="utf-8")
        digest = _index()["index_digest"]
        assert digest in atxt
        ap.write_text(atxt.replace(digest, "0" * 64), encoding="utf-8")
        r3 = ci.verify(repo3)
        codes3 = {i["code"] for i in r3["issues"]}
        assert r3["ok"] is False and {"CI-STALE-AGENT-START", "CI-TAMPER-AGENT-DIGEST"} <= codes3, codes3

        # 去掉 index_digest 字段 → 篡改
        repo4 = _clone(tmp_path / "d")
        d4 = _load(repo4 / ci.INDEX_REL)
        del d4["index_digest"]
        _write_json(repo4 / ci.INDEX_REL, d4)
        r4 = ci.verify(repo4)
        assert r4["ok"] is False and "CI-TAMPER-DIGEST" in {i["code"] for i in r4["issues"]}
    assert ci.verify(REPO)["ok"] is True


class tempfile_tmp:
    """小包装：with tempfile_tmp() as tmp_path 给 test_10 用（避免额外夹具参数）。"""

    def __enter__(self):
        import tempfile
        self._td = tempfile.TemporaryDirectory(prefix="v853-tamper-")
        return Path(self._td.name)

    def __exit__(self, *exc):
        self._td.cleanup()
        return False


# ------------------------------------------------------------------ 11
def test_11_llms_and_agent_start_generated_digest_pointer_no_manual_list(tmp_path):
    doc = _index()
    llms_text = (REPO / ci.LLMS_REL).read_text(encoding="utf-8")
    region = ci.extract_region(llms_text)
    assert region is not None and llms_text.count(ci.LLMS_BEGIN) == 1 and llms_text.count(ci.LLMS_END) == 1
    for needle in (doc["index_digest"], doc["index_id"], doc["generated_from"]["registry"]["digest"],
                   "app/capability-index.json", "ops=884", "read=635", "write=249", "可跑例子=61",
                   "--write", "verify", "search", "不手抄"):
        assert needle in region, needle
    assert len(region.splitlines()) <= 30, "llms 生成区应是摘要，不是手抄全量 op 清单"
    names = [o["name"] for o in doc["ops"]]
    hits = [n for n in names if n in region]
    assert len(hits) < 20, hits
    for absent in ("slot-task-create", "action-apply", "my-action-save", "trust-root-add"):
        assert absent not in region, absent
    atext = (REPO / ci.AGENT_START_REL).read_text(encoding="utf-8")
    areg = ci.extract_region(atext)
    assert areg is not None and doc["index_digest"] in areg and doc["index_id"] in areg
    assert "nf capability-index show" in areg and "不手抄" in areg or "不是手写清单" in areg
    # 可复现：克隆上两次 --write 幂等；篡改生成区后 --write 恢复原字节；删索引后 --write 重建同字节
    repo = _clone(tmp_path)
    w1 = ci.write(repo)
    assert w1["changed"] == []
    for rel in (ci.INDEX_REL, ci.LLMS_REL, ci.AGENT_START_REL):
        assert _sha_file(repo / rel) == _sha_file(REPO / rel), rel
    lp = repo / ci.LLMS_REL
    original = lp.read_text(encoding="utf-8")
    lp.write_text(original.replace("ops=884", "ops=1", 1), encoding="utf-8")
    assert ci.check(repo)["ok"] is False
    w2 = ci.write(repo)
    assert w2["changed"] == [ci.LLMS_REL] and lp.read_text(encoding="utf-8") == original
    (repo / ci.INDEX_REL).unlink()
    w3 = ci.write(repo)
    assert w3["changed"] == [ci.INDEX_REL]
    assert _sha_file(repo / ci.INDEX_REL) == _sha_file(INDEX)


# ------------------------------------------------------------------ 12
def test_12_bad_registry_missing_example_source_changed_fail_closed(tmp_path):
    # 坏 JSON
    repo = _clone(tmp_path / "badjson")
    (repo / ci.REGISTRY_REL).write_text("{ this is not json", encoding="utf-8")
    r = ci.check(repo)
    assert r["ok"] is False and any(i["code"] == "CI-REG-JSON" for i in r["issues"])
    with pytest.raises(ci.CapIndexError):
        ci.write(repo)
    env = _cli("verify", "--repo", str(repo))
    assert env.returncode == 2 and env.envelope()["error"]["code"] == "NF-CIDX-002"
    # 坏 schema
    repo = _clone(tmp_path / "badschema")
    reg = _load(repo / ci.REGISTRY_REL)
    reg["schema"] = "nf-capability-registry/999"
    _write_json(repo / ci.REGISTRY_REL, reg)
    r = ci.check(repo)
    assert r["ok"] is False and any(i["code"] == "CI-REG-SCHEMA" for i in r["issues"])
    # registry 被改但 digest 未重算
    repo = _clone(tmp_path / "baddigest")
    reg = _load(repo / ci.REGISTRY_REL)
    reg["entries"][0]["summary"] = reg["entries"][0]["summary"] + " x"
    _write_json(repo / ci.REGISTRY_REL, reg)
    r = ci.check(repo)
    assert r["ok"] is False and any(i["code"] == "CI-REG-DIGEST" for i in r["issues"])
    # 重名 op
    repo = _clone(tmp_path / "dupname")
    reg = _load(repo / ci.REGISTRY_REL)
    reg["entries"].append(copy.deepcopy(reg["entries"][0]))
    _write_json(repo / ci.REGISTRY_REL, _redigest(reg))
    r = ci.check(repo)
    assert r["ok"] is False and any(i["code"] == "CI-REG-NAME" for i in r["issues"])
    # 缺 example（golden 里的 audit-append 例子被删空）
    repo = _clone(tmp_path / "missing")
    g = _load(repo / ci.GOLDEN_REL)
    assert g["examples"]["audit-append"]
    g["examples"]["audit-append"] = []
    _write_json(repo / ci.GOLDEN_REL, g)
    r = ci.verify(repo)
    assert r["ok"] is False
    miss = [i for i in r["issues"] if i["code"] == "CI-EXAMPLE-MISSING"]
    assert miss and "audit-append" in miss[0]["message"] and miss[0]["path"] == "ops[audit-append].example"
    with pytest.raises(ci.CapIndexError):
        ci.write(repo)
    env = _cli("verify", "--repo", str(repo))
    assert env.returncode == 1 and env.envelope()["error"]["code"] == "NF-CIDX-001"
    # 源例子 input 变了（夹具 input_digest 不符）
    repo = _clone(tmp_path / "changed")
    fx = _load(repo / ci.EXAMPLES_REL)
    fx["examples"]["audit-append"]["input_digest"] = "0" * 64
    _write_json(repo / ci.EXAMPLES_REL, fx)
    r = ci.verify(repo)
    assert r["ok"] is False and any(i["code"] == "CI-EXAMPLE-SOURCE-CHANGED" for i in r["issues"])
    # 夹具缺失/非法 → fail-closed（不静默退化成 0 例）
    repo = _clone(tmp_path / "nofx")
    (repo / ci.EXAMPLES_REL).write_text("{broken", encoding="utf-8")
    r = ci.verify(repo)
    assert r["ok"] is False and any(i["code"] == "CI-EXAMPLES-FIXTURE-MISSING" for i in r["issues"])
    with pytest.raises(ci.CapIndexError):
        ci.write(repo)


# ------------------------------------------------------------------ 13
def test_13_cli_show_search_verify_read_only_and_validation(tmp_path):
    watched = [INDEX, REPO / ci.LLMS_REL, REPO / ci.AGENT_START_REL, SCHEMA_PATH]
    before = [(p.stat().st_mtime_ns, _sha_file(p)) for p in watched]
    env = _cli("show")
    assert env.returncode == 0
    body = env.envelope()["result"]
    assert body["counts"]["ops"] == 884 == body["ops_total"] == body["ops_shown"] == len(body["ops"])
    assert len(body["groups"]) == 153 and body["index_digest"] == _index()["index_digest"]
    env = _cli("show", "--op", "canonical")
    one = env.envelope()["result"]
    assert [o["name"] for o in one["ops"]] == ["canonical"] and one["ops"][0]["example"]["expected_digest"]
    env = _cli("show", "--domain", "agent")
    dom = env.envelope()["result"]
    assert dom["ops"] and all(o["domain"] == "agent" for o in dom["ops"]) and dom["ops_shown"] == len(dom["ops"])
    env = _cli("show", "--summary")
    summ = env.envelope()["result"]
    assert summ["ops"] == [] and summ["ops_total"] == 884 and summ["counts"]["examples"] == 61
    env = _cli("search", "canonical")
    res = env.envelope()["result"]
    assert res["total"] >= 1 and res["ops"][0]["name"] == "canonical" and res["ops"][0]["has_example"] is True
    assert res["ops"][0]["example_id"].startswith("canonical::")
    env = _cli("search", "write action")
    assert env.returncode == 0 and env.envelope()["result"]["total"] >= 1
    env = _cli("search", "zzz-no-such-op-v853")
    assert env.returncode == 0 and env.envelope()["result"]["total"] == 0 and env.envelope()["result"]["count"] == 0
    # 非法参数 / 路径穿越 / 不存在
    for args, code in ((["show", "--op", "../../etc/passwd"], "NF-CIDX-003"),
                       (["show", "--op", "no-such-op-v853"], "NF-CIDX-003"),
                       (["show", "--domain", "../x"], "NF-CIDX-003"),
                       (["search", ""], "NF-CIDX-003"),
                       (["search", "canonical", "--limit", "0"], "NF-CIDX-003"),
                       (["search", "canonical", "--limit", "999"], "NF-CIDX-003")):
        e = _cli(*args)
        assert e.returncode == 2, (args, e.stdout[:300])
        assert e.envelope()["error"]["code"] == code, args
    e = _cli("show", "--repo", str(tmp_path / "nope"))
    assert e.returncode == 2 and e.envelope()["error"]["code"] == "NF-CIDX-002"
    # 只读：show/search/verify 不改任何文件
    assert _cli("verify").returncode == 0
    env = _cli("show", "--repo", str(_clone(tmp_path)))
    assert env.returncode == 0
    after = [(p.stat().st_mtime_ns, _sha_file(p)) for p in watched]
    assert before == after, "CLI 只读面不得改 index/llms/AGENT_START/schema"
    # 人读输出 + 脚本 CLI 对齐
    h = run_cli("capability-index", "show", "--op", "canonical")
    assert h.returncode == 0 and "canonical" in h.stdout and "index_digest" in h.stdout
    p = _script("--show", "--op", "canonical", "--json")
    assert p.returncode == 0 and json.loads(p.stdout)["result"]["ops"][0]["name"] == "canonical"
    p = _script("--search", "canonical", "--json")
    assert p.returncode == 0 and json.loads(p.stdout)["result"]["ops"][0]["name"] == "canonical"


# ------------------------------------------------------------------ 14
def test_14_performance_858_and_large_synthetic_index(tmp_path):
    _perf_env = perf_gate.preflight()
    perf_results: list = []
    t0 = time.perf_counter()
    assert ci.check(REPO)["ok"] is True
    t_check = time.perf_counter() - t0
    t0 = time.perf_counter()
    assert ci.verify(REPO)["ok"] is True
    t_verify = time.perf_counter() - t0
    t0 = time.perf_counter()
    s = ci.search(REPO, "task", limit=20)
    t_search = time.perf_counter() - t0
    assert s["count"] == 20
    perf_results.append(perf_gate.check_samples("v6_65_e2e.t_check.max", budget_ms=3000.0, metric="max", samples_ms=[(t_check) * 1000.0], environment=_perf_env))
    perf_results.append(perf_gate.check_samples("v6_65_e2e.t_verify.max", budget_ms=6000.0, metric="max", samples_ms=[(t_verify) * 1000.0], environment=_perf_env))
    perf_results.append(perf_gate.check_samples("v6_65_e2e.t_search.max", budget_ms=1000.0, metric="max", samples_ms=[(t_search) * 1000.0], environment=_perf_env))
    assert INDEX.stat().st_size < 4 * 1024 * 1024
    t0 = time.perf_counter()
    env = _cli("verify")
    t_cli = time.perf_counter() - t0
    assert env.returncode == 0, 'CLI verify 子进程耗时 %.3fs' % t_cli
    perf_results.append(perf_gate.check_samples("v6_65_e2e.t_cli.max", budget_ms=20000.0, metric="max", samples_ms=[(t_cli) * 1000.0], environment=_perf_env))
    # 大索引（860 + 2400 fake ops = 3284）：生成/校验/搜索仍在预算内
    repo = _clone(tmp_path)
    reg = _load(repo / ci.REGISTRY_REL)
    tpl = copy.deepcopy(next(e for e in reg["entries"] if e["name"] == "canonical"))
    for i in range(2400):
        e = copy.deepcopy(tpl)
        e["name"] = "perf-%04d" % i
        e["title"] = "Perf %04d" % i
        e["summary"] = "synthetic perf op %04d" % i
        e["examples"] = []
        reg["entries"].append(e)
    _write_json(repo / ci.REGISTRY_REL, _redigest(reg))
    t0 = time.perf_counter()
    wr = ci.write(repo)
    t_write_big = time.perf_counter() - t0
    assert wr["ok"] is True and wr["counts"]["ops"] == 3284
    t0 = time.perf_counter()
    big = ci.verify(repo)
    t_verify_big = time.perf_counter() - t0
    assert big["ok"] is True, big["issues"][:3]
    doc = _load(repo / ci.INDEX_REL)
    assert doc["counts"]["ops"] == 3284 and len({o["name"] for o in doc["ops"]}) == 3284
    assert len(doc["groups"]) == 153 + 1 and sum(g["count"] for g in doc["groups"]) == 3284
    t0 = time.perf_counter()
    hit = ci.search(repo, "perf-2399")
    t_search_big = time.perf_counter() - t0
    assert [o["name"] for o in hit["ops"]] == ["perf-2399"]
    perf_results.append(perf_gate.check_samples("v6_65_e2e.t_write_big.max", budget_ms=30000.0, metric="max", samples_ms=[(t_write_big) * 1000.0], environment=_perf_env))
    perf_results.append(perf_gate.check_samples("v6_65_e2e.t_verify_big.max", budget_ms=30000.0, metric="max", samples_ms=[(t_verify_big) * 1000.0], environment=_perf_env))
    perf_results.append(perf_gate.check_samples("v6_65_e2e.t_search_big.max", budget_ms=2000.0, metric="max", samples_ms=[(t_search_big) * 1000.0], environment=_perf_env))
    assert (repo / ci.INDEX_REL).stat().st_size < 16 * 1024 * 1024
    perf_gate.enforce(perf_results)
