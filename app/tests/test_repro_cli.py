"""V6-10 一键复现包（Repro Bundle）验收：14 道检验的机检落点。

覆盖：BagIt/RO-Crate 结构、确定性、干净 root 导入+一键重建、篡改/缺件/路径安全矩阵、
参数随包一致、重建差异 path/expected/actual、gate 不跳过、包/原数据只读、三面同报告。
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
from datetime import datetime
from pathlib import Path

import jsonschema
import pytest

from conftest import REPO, run_cli, run_core_raw
from nf_app.canonical import canonical_bytes, digest as dg
from repro_fixture import (
    AT, TEXTS, export_bundle, make_source, recompute_ids, refresh_crate_files,
    reseal_bag, sha, write_canonical,
)

SCHEMA = REPO / "app" / "schema"


def _schema(name: str) -> dict:
    return json.loads((SCHEMA / f"{name}.schema.json").read_text(encoding="utf-8"))


def _validate(name: str, obj) -> None:
    jsonschema.Draft202012Validator(_schema(name)).validate(obj)


def _ok(res, code: int = 0) -> dict:
    env = res.envelope()
    assert env["exit"] == code and env["ok"] is (code == 0), (env, res.stderr[:1500])
    return env["result"]


def _err(res, exit_code: int | None = None, code: str | None = None) -> dict:
    env = res.envelope()
    assert env["exit"] != 0 and env["ok"] is False, env
    if exit_code is not None:
        assert env["exit"] == exit_code, (env, res.stderr[:1000])
    if code is not None:
        assert env["error"]["code"] == code, env
    return env


def _export(src: dict, out: Path, *extra: str) -> dict:
    return _ok(export_bundle(src, out, *extra), 0)


def _tree(root: Path) -> dict[str, bytes]:
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()}


def _copy(src: Path, dst: Path) -> Path:
    shutil.copytree(src, dst)
    return dst


def _epoch(iso: str) -> int:
    return int(datetime.fromisoformat(iso).timestamp())


# ---------------------------------------------------------------- 1 / 5 / 6 / 11 / 12


def test_export_verify_bagit_structure_crate_closure_and_full_snapshot(tmp_path: Path, core):
    src = make_source(tmp_path)
    bundle = tmp_path / "bundle"
    res = _export(src, bundle)
    # 导出结果：同一对象 + 元信息
    assert res["ok"] is True and res["state"] == "complete" and res["written"] is True
    assert res["bundle_dir"] == str(bundle.resolve())
    assert res["bundle_id"].startswith("rb_") and len(res["bundle_id"]) == 19
    assert len(res["repro_digest"]) == 64 and res["missing"] == []
    for name in ("bagit.txt", "bag-info.txt", "manifest-sha256.txt", "tagmanifest-sha256.txt"):
        assert (bundle / name).is_file(), name
    assert (bundle / "data").is_dir()
    for name in ("data/ro-crate-metadata.json", "data/nf-repro.json", "data/order.json",
                 "data/recipe/recipe.json", "data/spec.json", "data/plan.json", "data/run/run.json",
                 "data/inputs.json", "data/capability-snapshot.json"):
        assert (bundle / name).is_file(), name

    # ---- BagIt：bagit.txt 固定两行；manifest 逐文件覆盖 payload；tagmanifest 覆盖 tags（不含自身） ----
    assert (bundle / "bagit.txt").read_bytes() == b"BagIt-Version: 1.0\nTag-File-Character-Encoding: UTF-8\n"
    manifest_lines = (bundle / "manifest-sha256.txt").read_text(encoding="utf-8").splitlines()
    man = {}
    for ln in manifest_lines:
        digest_hex, path = ln.split("  ", 1)
        assert len(digest_hex) == 64 and path.startswith("data/")
        man[path] = digest_hex
    payload_files = sorted("data/" + p.relative_to(bundle / "data").as_posix()
                           for p in (bundle / "data").rglob("*") if p.is_file())
    assert sorted(man) == payload_files
    for rel in payload_files:
        assert man[rel] == sha((bundle / rel).read_bytes()), rel
    tag_lines = (bundle / "tagmanifest-sha256.txt").read_text(encoding="utf-8").splitlines()
    tags = {}
    for ln in tag_lines:
        digest_hex, path = ln.split("  ", 1)
        tags[path] = digest_hex
        assert path != "tagmanifest-sha256.txt" and not path.startswith("data/")
        assert tags[path] == sha((bundle / path).read_bytes()), path
    root_tags = sorted(p.name for p in bundle.iterdir() if p.is_file() and p.name != "tagmanifest-sha256.txt")
    assert sorted(tags) == root_tags == ["bag-info.txt", "bagit.txt", "manifest-sha256.txt"]
    info = dict(ln.split(": ", 1) for ln in (bundle / "bag-info.txt").read_text(encoding="utf-8").splitlines())
    for k in ("Source-Organization", "NF-Order-Id", "NF-Revision", "NF-Bundle-Id", "NF-Repro-Digest", "Source-Date-Epoch"):
        assert info[k]
    nf = json.loads((bundle / "data/nf-repro.json").read_text(encoding="utf-8"))
    _validate("nf-repro-bundle", nf)
    assert info["NF-Order-Id"] == nf["order_ref"]["order_id"] == src["order_id"]
    assert info["NF-Revision"] == str(nf["order_ref"]["revision"]) == "1"
    assert info["NF-Bundle-Id"] == nf["bundle_id"] and info["NF-Repro-Digest"] == nf["repro_digest"]
    assert info["Source-Date-Epoch"] == str(nf["source_date_epoch"]) == str(_epoch(AT))

    # ---- 一单快照完整（不靠外部文件） ----
    order = json.loads((bundle / "data/order.json").read_text(encoding="utf-8"))
    assert dg(order) == nf["order_ref"]["canonical_digest"]
    frozen = {k: order.get(k) for k in ("inputs", "recipe", "parameters", "targets", "gates")}
    assert dg(frozen) == nf["order_ref"]["frozen_digest"]
    assert order["state"] == "released" and order["revision"] == nf["order_ref"]["revision"]
    recipe = json.loads((bundle / "data/recipe/recipe.json").read_text(encoding="utf-8"))
    assert dg(recipe) == nf["recipe_ref"]["digest"] == order["recipe"]["digest"]
    assert nf["recipe_ref"]["id"] == recipe["id"] and nf["recipe_ref"]["version"] == recipe["version"]
    assert dg(json.loads((bundle / "data/spec.json").read_text(encoding="utf-8"))) == nf["spec_digest"]
    assert dg(json.loads((bundle / "data/plan.json").read_text(encoding="utf-8"))) == nf["plan_digest"]
    run_json = json.loads((bundle / "data/run/run.json").read_text(encoding="utf-8"))
    assert run_json["run_id"] == nf["run_ref"]["run_id"] == nf["plan_digest"][:16]
    assert run_json["plan_digest"] == nf["plan_digest"] and run_json["status"] == nf["run_status"] == "completed"
    assert nf["rebuild"]["command"] == "nf bundle rebuild <this-dir> --out <fresh-root>"
    assert nf["rebuild"]["deterministic"] == "SOURCE_DATE_EPOCH" and "outputs" in nf["rebuild"]["expected"]
    kinds = {sv["kind"] for sv in nf["source_versions"]}
    assert {"pack", "spec", "graph", "module", "asset"} <= kinds
    # 参数随包一致
    assert nf["parameters_effective"] == {"tone": "formal"}
    assert nf["parameters_digest"] == dg(nf["parameters_effective"]) == dg({"tone": "formal"})
    assert nf["parameter_schema_digest"] == dg(recipe["parameter_schema"])
    # 能力快照：digest 可复算 + 文件字节一致
    cap = json.loads((bundle / "data/capability-snapshot.json").read_text(encoding="utf-8"))
    cap_body = {k: v for k, v in cap.items() if k != "registry_digest"}
    assert cap["registry_digest"] == dg(cap_body) == nf["capability_snapshot"]["registry_digest"]
    assert sha((bundle / "data/capability-snapshot.json").read_bytes()) == nf["capability_snapshot"]["snapshot_sha256"]
    assert nf["capability_snapshot"]["tool_versions"]["nf-app-core"] == "0.1.0"
    # 输入全带：digest 与字节一致
    assert [i["slot"] for i in nf["inputs"]] == ["SLT-01", "SLT-02", "SLT-03"]
    for i in nf["inputs"]:
        p = bundle / "data" / i["path"]
        assert i["included"] is True and p.is_file()
        assert sha(p.read_bytes()) == i["digest"] and len(p.read_bytes()) == i["bytes"]
        assert p.read_text(encoding="utf-8") == TEXTS[i["slot"]]
    # 输出清单全：path/sha256/bytes/mediaType/compare_rule；不仅 artifact_digest；两种规则都出现
    out_paths = [o["path"] for o in nf["outputs"]]
    actual_outs = sorted("outputs/" + p.relative_to(bundle / "data/outputs").as_posix()
                         for p in (bundle / "data/outputs").rglob("*") if p.is_file())
    assert sorted(out_paths) == actual_outs
    rules = {o["compare_rule"] for o in nf["outputs"]}
    assert rules == {"exact_bytes", "canonical_json"}
    by_path = {o["path"]: o for o in nf["outputs"]}
    assert by_path["outputs/result.md"]["compare_rule"] == "exact_bytes"
    assert by_path["outputs/result.md"]["mediaType"] == "text/markdown"
    assert by_path["outputs/result.meta.json"]["compare_rule"] == "canonical_json"
    assert by_path["outputs/provenance.json"]["mediaType"] == "application/json"
    for o in nf["outputs"]:
        raw = (bundle / "data" / o["path"]).read_bytes()
        assert o["bytes"] == len(raw) and o["sha256"] == sha(raw)
    assert "outputs/result.md" in out_paths and len(out_paths) >= 8

    # ---- RO-Crate：Root Dataset / File 实体 / CreateAction / SoftwareApplication / license / conformsTo / 无悬空 ----
    crate = json.loads((bundle / "data/ro-crate-metadata.json").read_text(encoding="utf-8"))
    graph = crate["@graph"]
    nodes = {n["@id"]: n for n in graph}
    assert len(nodes) == len(graph), "RO-Crate @id 不得重复"
    assert nodes["./"]["@type"] == "Dataset" and nodes["./"]["license"] and nodes["./"]["conformsTo"]
    assert "ro/crate/1.2" in json.dumps(nodes["ro-crate-metadata.json"]["conformsTo"])
    assert nodes["ro-crate-metadata.json"]["about"]["@id"] == "./"
    apps = [n for n in graph if n.get("@type") == "SoftwareApplication"]
    assert apps and apps[0]["name"] == "nf-app-core" and apps[0]["softwareVersion"]
    actions = [n for n in graph if n.get("@type") == "CreateAction"]
    assert actions and actions[0]["agent"]["@id"] in nodes
    assert nodes[actions[0]["agent"]["@id"]]["@type"] == "SoftwareApplication"
    assert actions[0]["object"]["@id"] == "order.json"
    # 每个 payload（除 metadata 自身）都有 File 实体且 name/contentSize/sha256 对得上
    payload = {p.relative_to(bundle / "data").as_posix() for p in (bundle / "data").rglob("*") if p.is_file()}
    payload.discard("ro-crate-metadata.json")
    file_entities = {n["@id"]: n for n in graph if n.get("@type") == "File"}
    assert set(file_entities) == payload
    for rel, raw in _tree(bundle / "data").items():
        if rel == "ro-crate-metadata.json":
            continue
        e = file_entities[rel]
        assert e["name"] == rel.rsplit("/", 1)[-1]
        assert e["contentSize"] == len(raw) and e["sha256"] == sha(raw)
    has_part = {x["@id"] for x in nodes["./"]["hasPart"]}
    assert has_part == set(file_entities)

    def refs(v, out):
        if isinstance(v, dict):
            if set(v) == {"@id"}:
                out.add(v["@id"])
            else:
                for x in v.values():
                    refs(x, out)
        elif isinstance(v, list):
            for x in v:
                refs(x, out)
    ref_ids: set[str] = set()
    for n in graph:
        for k, v in n.items():
            if k != "@id":
                refs(v, ref_ids)
    assert not (ref_ids - set(nodes)), f"RO-Crate 悬空 @id: {sorted(ref_ids - set(nodes))}"
    for n in graph:
        if n.get("@type") == "File":
            assert n["@id"] in nodes  # 自身可解析

    # ---- verify：报告 = 同一 digest；只读不改包 ----
    before = _tree(bundle)
    ver = _ok(run_cli("bundle", "verify", str(bundle), "--json"))
    _validate("nf-repro-verify", ver)
    assert ver["ok"] is True and ver["verdict"] == "pass"
    assert ver["bag_valid"] and ver["crate_valid"] and ver["bundle_valid"]
    assert ver["bundle_id"] == nf["bundle_id"] and ver["repro_digest"] == nf["repro_digest"]
    assert ver["missing"] == [] and ver["divergences"] == []
    assert [o["state"] for o in ver["outputs"]] == ["matched"] * len(nf["outputs"])
    assert _tree(bundle) == before, "verify 必须只读"
    # 核心 op 与 CLI 同一报告（三面同 digest 的机检底）
    core_exe = Path(os.environ["NF_APP_CORE"])
    code, out, err = run_core_raw(core_exe, "repro-verify", {"dir": str(bundle.resolve())})
    assert code == 0, err[:500]
    assert json.loads(out)["result"] == ver, "core repro-verify 与 CLI bundle verify 必须同报告"
    # registry：读/写能力分桶与 consent 门
    reg = json.loads((REPO / "app" / "capability-registry.json").read_text(encoding="utf-8"))
    by = {e["name"]: e for e in reg["entries"]}
    assert by["repro-verify"]["annotations"]["readOnlyHint"] is True and by["repro-verify"]["consent_required"] is False
    assert by["repro-export"]["capability"] == "export" and by["repro-export"]["consent_required"] is True
    assert by["repro-import"]["capability"] == "import" and by["repro-import"]["consent_required"] is True
    assert by["repro-rebuild"]["capability"] == "run" and by["repro-rebuild"]["side_effect"] == "fs_write"

    # ---- 无本机绝对路径泄漏 ----
    root_bytes = str(src["root"].resolve()).encode("utf-8")
    base_bytes = str(tmp_path.resolve()).encode("utf-8")
    for rel, raw in _tree(bundle).items():
        assert root_bytes not in raw, f"{rel} 泄漏了源 root 绝对路径"
        assert base_bytes not in raw, f"{rel} 泄漏了临时目录绝对路径"
        # 路径型字段不应出现盘符/绝对 POSIX 路径（正文内容除外；这里只查清单与元数据 JSON/标签）


# ---------------------------------------------------------------- 4


def test_export_deterministic_across_repeats_and_moved_root_and_epoch(tmp_path: Path):
    src = make_source(tmp_path)
    b1, b2 = tmp_path / "b1", tmp_path / "b2"
    r1 = _export(src, b1)
    r2 = _export(src, b2)
    assert _tree(b1) == _tree(b2), "同源打包两次必须逐文件逐字节相同"
    assert r1["bundle_id"] == r2["bundle_id"] and r1["repro_digest"] == r2["repro_digest"]
    # 换一个源 root 路径（内容相同；不读原工作区）
    root2 = tmp_path / "moved-root"
    shutil.copytree(src["root"], root2)
    src2 = dict(src, root=root2)
    b3 = tmp_path / "b3"
    _export(src2, b3)
    assert _tree(b1) == _tree(b3), "同源同内容但 root 路径不同：包字节必须相同（无本机绝对路径）"
    # 显式 source_date_epoch：两次相同；改 epoch → bundle_id 变、repro_digest 不变（不含时间）、输出字节不变
    e1, e2 = 1767225600, 1767229200
    b4, b5 = tmp_path / "b4", tmp_path / "b5"
    res4 = _export(src, b4, "--source-date-epoch", str(e1))
    res5 = _export(src, b5, "--source-date-epoch", str(e2))
    assert res4["source_date_epoch"] == e1 and res5["source_date_epoch"] == e2
    nf4 = json.loads((b4 / "data/nf-repro.json").read_text(encoding="utf-8"))
    nf5 = json.loads((b5 / "data/nf-repro.json").read_text(encoding="utf-8"))
    assert nf4["repro_digest"] == nf5["repro_digest"] == res4["repro_digest"] == res5["repro_digest"]
    assert nf4["bundle_id"] != nf5["bundle_id"], "bundle_id 覆盖 source_date_epoch"
    assert _tree(b4 / "data/outputs") == _tree(b5 / "data/outputs")
    assert nf4["outputs"] == nf5["outputs"]
    # 显式 epoch 第二次导出仍完全一致
    _export(src, tmp_path / "b4b", "--source-date-epoch", str(e1))
    assert _tree(b4) == _tree(tmp_path / "b4b")
    # mtime 归一：文件 mtime == source_date_epoch（不随本机当前时间漂移）
    for p in b4.rglob("*"):
        if p.is_file():
            assert abs(int(p.stat().st_mtime) - e1) <= 1, (p, p.stat().st_mtime, e1)


# ---------------------------------------------------------------- 3 / 12


def test_clean_root_import_then_one_click_rebuild_matches_outputs(tmp_path: Path):
    src = make_source(tmp_path)
    bundle = tmp_path / "bundle"
    _export(src, bundle)
    moved = _copy(bundle, tmp_path / "moved-bundle")  # 「另一台机」只拿包
    fresh = tmp_path / "fresh-root"
    src_before = _tree(src["root"])
    bundle_before = _tree(moved)

    imp = _ok(run_cli("bundle", "import", str(moved), "--root", str(fresh), "--json"))
    _validate("nf-repro-import", imp)
    nf = json.loads((bundle / "data/nf-repro.json").read_text(encoding="utf-8"))
    assert imp["ok"] is True and imp["order_id"] == src["order_id"] and imp["revision"] == 1
    assert imp["bundle_id"] == nf["bundle_id"] and imp["repro_digest"] == nf["repro_digest"]
    assert Path(imp["order_path"]).is_file() and Path(imp["order_path"]).read_bytes() == (moved / "data/order.json").read_bytes()
    assert Path(imp["recipe_path"]).is_file() and Path(imp["spec_path"]).is_file()
    assert Path(imp["run_dir"]).is_dir() and (Path(imp["run_dir"]) / "run.json").is_file()
    assert Path(imp["bundle_store"]).is_dir() and (Path(imp["bundle_store"]) / "bagit.txt").is_file()
    assert len(imp["files"]) > 20
    assert _tree(moved) == bundle_before, "import 不得改包"

    # 一键重建（导入后，同一 fresh root）
    reb = _ok(run_cli("bundle", "rebuild", str(moved), "--out", str(fresh), "--json"))
    _validate("nf-repro-rebuild", reb)
    assert reb["ok"] is True and reb["verdict"] == "pass" and reb["state"] == "complete"
    assert reb["bundle_id"] == nf["bundle_id"] and reb["repro_digest"] == nf["repro_digest"]
    sm = reb["summary"]
    assert sm["total"] == len(nf["outputs"]) == sm["matched"] and sm["differs"] == sm["missing"] == sm["extra"] == 0
    assert all(o["state"] == "matched" for o in reb["outputs"])
    assert reb["capability_registry_match"] is True and reb["dry_run_verdict"] == "ready"
    rebuilt_dir = Path(reb["run_dir"])
    assert rebuilt_dir.is_dir() and rebuilt_dir.is_relative_to(fresh)
    # 逐项输出：按声明规则（exact_bytes / canonical_json）与记录 digest 一致
    for o in nf["outputs"]:
        rel = o["path"][len("outputs/"):]
        actual = (rebuilt_dir / rel).read_bytes()
        assert sha(actual) == o["sha256"] and len(actual) == o["bytes"], rel
        assert actual == (moved / "data" / o["path"]).read_bytes(), rel
    # 重建后的 order 快照与包内同 digest（真实 order-record-run 入口还原）
    fresh_order = json.loads((fresh / "orders" / f"{src['order_id']}.json").read_text(encoding="utf-8"))
    assert dg(fresh_order) == nf["order_ref"]["canonical_digest"]
    assert fresh_order == json.loads((moved / "data/order.json").read_text(encoding="utf-8"))
    # 原工作区与包都未被写
    assert _tree(src["root"]) == src_before, "rebuild 不得改源 root"
    assert _tree(moved) == bundle_before, "rebuild 不得改包"
    # 导入幂等（同字节 no-op）
    imp2 = _ok(run_cli("bundle", "import", str(moved), "--root", str(fresh), "--json"))
    assert imp2["files"] == imp["files"] and _tree(moved) == bundle_before


def test_rebuild_without_separate_import_and_second_rebuild_into_fresh(tmp_path: Path):
    src = make_source(tmp_path)
    bundle = tmp_path / "bundle"
    _export(src, bundle)
    nf = json.loads((bundle / "data/nf-repro.json").read_text(encoding="utf-8"))
    fresh = tmp_path / "brand-new"
    assert not fresh.exists()
    reb = _ok(run_cli("bundle", "rebuild", str(bundle), "--out", str(fresh), "--json"))
    assert reb["ok"] is True and reb["summary"]["differs"] == 0
    assert all(o["state"] == "matched" for o in reb["outputs"])
    assert (fresh / "orders" / f"{src['order_id']}.json").is_file()
    # fresh root 的 order show 与包的 order_ref 同 digest（可继续走既有 order 入口）
    shown = _ok(run_cli("order", "show", src["order_id"], "--root", str(fresh), "--json"))
    assert shown["canonical_digest"] == nf["order_ref"]["canonical_digest"]
    # 再重建一次到同一 fresh（新 run 目录，不覆盖旧 run / order / 包）
    reb2 = _ok(run_cli("bundle", "rebuild", str(bundle), "--out", str(fresh), "--json"))
    assert reb2["ok"] is True and reb2["run_dir"] != reb["run_dir"]
    assert Path(reb2["run_dir"]).is_dir() and Path(reb["run_dir"]).is_dir()


# ---------------------------------------------------------------- 8


def test_missing_inputs_and_unpinned_asset_listed_together_and_fail_closed(tmp_path: Path):
    src = make_source(tmp_path, unpinned_asset=True)
    bundle = tmp_path / "incomplete"
    env = _err(export_bundle(src, bundle, "--digest-only"), 1, "NF-REPRO-004")
    res = env["result"]
    assert res["ok"] is False and res["state"] == "incomplete" and res["written"] is True
    assert (bundle / "data/nf-repro.json").is_file(), "不完整包仍写出（诚实声明），但绝不算成功"
    nf = json.loads((bundle / "data/nf-repro.json").read_text(encoding="utf-8"))
    assert nf["state"] == "incomplete"
    miss = nf["missing"]
    kinds = sorted(m["kind"] for m in miss)
    assert kinds == ["asset", "input", "input", "input"], miss
    for m in miss:
        for k in ("kind", "slot", "reason", "expected_digest", "digest", "where", "fix"):
            assert k in m, (k, m)
        assert m["expected_digest"] == m["digest"] and m["fix"] and m["where"]
    input_missing = [m for m in miss if m["kind"] == "input"]
    assert {m["slot"] for m in input_missing} == {"SLT-01", "SLT-02", "SLT-03"}
    assert all(m["reason"] == "digest_only_not_included" for m in input_missing)
    assert all(m["expected_digest"] in {i["digest"] for i in nf["inputs"]} for m in input_missing)
    asset_missing = [m for m in miss if m["kind"] == "asset"]
    assert asset_missing[0]["where"].startswith("recipe.refs.assets") and "logo" in asset_missing[0]["where"]
    assert all(i["included"] is False and i["path"] is None for i in nf["inputs"])

    # verify：结构有效但 ok=false（缺件走 missing[]），exit 1
    env_v = _err(run_cli("bundle", "verify", str(bundle), "--json"), 1)
    vr = env_v["result"]
    _validate("nf-repro-verify", vr)
    assert vr["ok"] is False and vr["bag_valid"] and vr["crate_valid"] and vr["bundle_valid"]
    assert vr["state"] == "incomplete" and len(vr["missing"]) == 4
    assert any(d["code"] == "NF-REPRO-004" for d in vr["divergences"])

    # import / rebuild 都 fail-closed；rebuild 不写任何重建产物（连 out 目录都不建）
    fresh = tmp_path / "fresh-missing"
    env_i = _err(run_cli("bundle", "import", str(bundle), "--root", str(fresh), "--json"), 1, "NF-REPRO-004")
    assert not (fresh / "orders").exists()
    out = tmp_path / "out-missing"
    env_r = _err(run_cli("bundle", "rebuild", str(bundle), "--out", str(out), "--json"), 1, "NF-REPRO-004")
    rr = env_r["result"]
    _validate("nf-repro-rebuild", rr)
    assert rr["ok"] is False and rr["state"] == "incomplete" and rr["outputs"] == []
    assert len(rr["missing"]) == 4 and rr["summary"]["matched"] == 0
    assert not out.exists(), "缺件必须 fail-closed：不得写出任何部分输出"
    assert "NF-REPRO-004" in env_i["error"]["message"] or env_i["error"]["code"] == "NF-REPRO-004"


def test_missing_dependency_via_inventory_and_digest_only_bundle_verifies_as_incomplete(tmp_path: Path):
    src = make_source(tmp_path)
    inv = {
        "schema": "nf-can-build-inventory/1",
        "packs": [{"id": "demo-pack", "version": "1.0.0"}],
        "modules": [{"id": "mod-aa", "version": "1.0.0", "provides": ["SLT-01", "SLT-02"]},
                    {"id": "mod-bb", "version": "1.0.0", "provides": ["SLT-03"]}],
        "assets": [],  # 缺 recipe.refs.assets[0] 的 tone
        "gates": [],
        "recipes": [{"id": "rcp-repro", "version": "1.0.0", "digest": dg(src["recipe"])}],
    }
    inv_path = tmp_path / "inventory.json"
    inv_path.write_text(json.dumps(inv, ensure_ascii=False), encoding="utf-8")
    bundle = tmp_path / "bundle-inv"
    env = _err(export_bundle(src, bundle, "--inventory", str(inv_path)), 1, "NF-REPRO-004")
    nf = json.loads((bundle / "data/nf-repro.json").read_text(encoding="utf-8"))
    assert nf["inventory_ref"] == {"digest": dg(inv), "path": "inventory.json"}
    miss = nf["missing"]
    assert any(m["kind"] == "asset" and m["reason"] == "dependency_not_in_inventory" and "tone" in m["where"] for m in miss), miss
    assert all(m["reason"] != "digest_only_not_included" for m in miss)
    assert nf["inputs"] and all(i["included"] for i in nf["inputs"])
    # verify 仍把该包视为结构完整、只是缺件
    env_v = _err(run_cli("bundle", "verify", str(bundle), "--json"), 1)
    vr = env_v["result"]
    assert vr["bag_valid"] and vr["crate_valid"] and vr["bundle_valid"] and vr["state"] == "incomplete"


# ---------------------------------------------------------------- 2 / 9


def test_tamper_matrix_detects_payload_delete_manifest_crate_and_metadata(tmp_path: Path):
    src = make_source(tmp_path)
    bundle = tmp_path / "bundle"
    _export(src, bundle)

    # a) 改 payload 一字节 → 报具体 path / digest / size
    t = _copy(bundle, tmp_path / "t-payload")
    p = t / "data/outputs/result.md"
    p.write_bytes(p.read_bytes() + b"x")
    env = _err(run_cli("bundle", "verify", str(t), "--json"), 1, "NF-REPRO-001")
    divs = env["result"]["divergences"]
    hit = [d for d in divs if d["path"] == "data/outputs/result.md" and d["code"] == "NF-REPRO-001"]
    assert hit, divs
    assert hit[0]["expected"]["sha256"] != hit[0]["actual"]["sha256"]
    assert hit[0]["actual"]["bytes"] == len(p.read_bytes())
    assert env["result"]["bag_valid"] is False

    # b) 删一文件
    t = _copy(bundle, tmp_path / "t-delete")
    (t / "data/outputs/S01/artifact.json").unlink()
    env = _err(run_cli("bundle", "verify", str(t), "--json"))
    assert env["result"]["bag_valid"] is False
    assert any("artifact.json" in d["path"] or "artifact.json" in d["message"] for d in env["result"]["divergences"])
    # 删一个清单外文件也失败
    t = _copy(bundle, tmp_path / "t-extra")
    (t / "data/evil.txt").write_text("x", encoding="utf-8")
    env = _err(run_cli("bundle", "verify", str(t), "--json"))
    assert any("data/evil.txt" in d["path"] or "data/evil.txt" in d["message"] for d in env["result"]["divergences"])

    # c) 改 manifest
    t = _copy(bundle, tmp_path / "t-manifest")
    mf = t / "manifest-sha256.txt"
    txt = mf.read_text(encoding="utf-8")
    mf.write_text(txt.replace("data/outputs/result.md", "data/outputs/resultX.md", 1), encoding="utf-8")
    env = _err(run_cli("bundle", "verify", str(t), "--json"))
    assert env["result"]["bag_valid"] is False
    assert any(d["path"] in ("manifest-sha256.txt", "data/outputs/resultX.md", "data/outputs/result.md") for d in env["result"]["divergences"])

    # d) 改 ro-crate-metadata 并重封（bag 自洽）→ crate_valid=false（悬空/摘要不符）
    t = _copy(bundle, tmp_path / "t-crate")
    cp = t / "data/ro-crate-metadata.json"
    crate = json.loads(cp.read_text(encoding="utf-8"))
    for n in crate["@graph"]:
        if n.get("@id") == "order.json":
            n["sha256"] = "0" * 64
    cp.write_text(json.dumps(crate, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    reseal_bag(t)
    env = _err(run_cli("bundle", "verify", str(t), "--json"), 1, "NF-REPRO-001")
    vr = env["result"]
    assert vr["bag_valid"] is True and vr["crate_valid"] is False and vr["ok"] is False
    assert any(d["stage"] == "crate" and "order.json" in d["path"] for d in vr["divergences"])
    # 改 @id 成悬空引用（重封后）也拒
    t2 = _copy(bundle, tmp_path / "t-crate-dangling")
    cp = t2 / "data/ro-crate-metadata.json"
    crate = json.loads(cp.read_text(encoding="utf-8"))
    crate["@graph"][1]["about"] = {"@id": "no-such-entity.json"}
    cp.write_text(json.dumps(crate, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    reseal_bag(t2)
    env = _err(run_cli("bundle", "verify", str(t2), "--json"))
    assert env["result"]["crate_valid"] is False
    assert any("no-such-entity.json" in d["path"] for d in env["result"]["divergences"])

    # e) 改 nf-repro.json（repro_digest）并重封 → bundle_valid=false
    t = _copy(bundle, tmp_path / "t-nf")
    np_ = t / "data/nf-repro.json"
    nf = json.loads(np_.read_text(encoding="utf-8"))
    nf["repro_digest"] = "0" * 64
    write_canonical(np_, nf)
    refresh_crate_files(t)
    reseal_bag(t)
    env = _err(run_cli("bundle", "verify", str(t), "--json"))
    vr = env["result"]
    assert vr["bag_valid"] is True and vr["bundle_valid"] is False
    assert any(d["path"] == "$.repro_digest" and d["code"] == "NF-REPRO-006" for d in vr["divergences"])
    assert env["error"]["code"] == "NF-REPRO-006"

    # f) 改 plan.json（重封使 bag 自洽）→ 必须发现 plan_digest 对不上（不能拿修改后的计划重建）
    t = _copy(bundle, tmp_path / "t-plan")
    pp = t / "data/plan.json"
    plan = json.loads(pp.read_text(encoding="utf-8"))
    plan["settings"]["seed"] = 43
    write_canonical(pp, plan)
    reseal_bag(t)
    env = _err(run_cli("bundle", "verify", str(t), "--json"))
    vr = env["result"]
    assert vr["bundle_valid"] is False
    assert any(d["path"] == "$.plan_digest" for d in vr["divergences"]), vr["divergences"][:4]
    # 改 order.json 的 parameters（重封）→ 参数/order 摘要对不上（不静默采用新参数）
    t = _copy(bundle, tmp_path / "t-order-params")
    op = t / "data/order.json"
    order = json.loads(op.read_text(encoding="utf-8"))
    order["parameters"] = {"tone": "friendly"}
    write_canonical(op, order)
    reseal_bag(t)
    env = _err(run_cli("bundle", "verify", str(t), "--json"))
    assert env["result"]["bundle_valid"] is False
    assert any(d["path"] == "$.order_ref.canonical_digest" for d in env["result"]["divergences"])


# ---------------------------------------------------------------- 9 / 11 / 12


def _forge_output_expectation(bundle: Path, *, mutate) -> None:
    """改 payload 输出并让 nf-repro/RO-Crate/BagIt 自洽（用于检验 rebuild 的比较规则本身）。"""
    nf_path = bundle / "data/nf-repro.json"
    nf = json.loads(nf_path.read_text(encoding="utf-8"))
    mutate(bundle, nf)
    recompute_ids(nf)
    write_canonical(nf_path, nf)
    refresh_crate_files(bundle)
    reseal_bag(bundle)


def test_rebuild_detects_declared_output_differs_and_unexpected_extra(tmp_path: Path):
    src = make_source(tmp_path)
    bundle = tmp_path / "bundle"
    _export(src, bundle)

    # 让包自洽地声明一个与真实重建结果不同的 outputs/result.md（原字节 + X）
    t = _copy(bundle, tmp_path / "forged-differs")
    def mutate_differs(b: Path, nf: dict) -> None:
        p = b / "data/outputs/result.md"
        p.write_bytes(p.read_bytes() + b"X")
        raw = p.read_bytes()
        for o in nf["outputs"]:
            if o["path"] == "outputs/result.md":
                o["sha256"], o["bytes"] = sha(raw), len(raw)
    _forge_output_expectation(t, mutate=mutate_differs)
    ver = _ok(run_cli("bundle", "verify", str(t), "--json"))
    assert ver["ok"] is True, "自洽的伪造声明应通过静态 verify（重建比较才是判据）"
    env = _err(run_cli("bundle", "rebuild", str(t), "--out", str(tmp_path / "fresh-differs"), "--json"), 1, "NF-REPRO-002")
    rep = env["result"]
    _validate("nf-repro-rebuild", rep)
    assert rep["ok"] is False and rep["verdict"] == "fail" and rep["summary"]["differs"] >= 1
    row = [o for o in rep["outputs"] if o["path"] == "outputs/result.md"][0]
    assert row["state"] == "differs" and row["rule"] == "exact_bytes"
    assert row["expected_sha256"] != row["actual_sha256"]
    assert row["actual_sha256"] == sha((src["run_dir"] / "result.md").read_bytes())
    d = [x for x in rep["divergences"] if x["code"] == "NF-REPRO-002" and x["path"] == "result.md"][0]
    assert d["expected"]["sha256"] != d["actual"]["sha256"] and d["fix"]

    # 真结果多一个文件：把声明里的 S02/artifact.json 删掉并同步 payload/RO-Crate → rebuild 报 extra
    t2 = _copy(bundle, tmp_path / "forged-extra")
    def mutate_extra(b: Path, nf: dict) -> None:
        nf["outputs"] = [o for o in nf["outputs"] if o["path"] != "outputs/S02/artifact.json"]
        (b / "data/outputs/S02/artifact.json").unlink()
        cp = b / "data/ro-crate-metadata.json"
        crate = json.loads(cp.read_text(encoding="utf-8"))
        crate["@graph"] = [n for n in crate["@graph"] if n.get("@id") != "outputs/S02/artifact.json"]
        for n in crate["@graph"]:
            if n.get("@id") == "./":
                n["hasPart"] = [x for x in n["hasPart"] if x.get("@id") != "outputs/S02/artifact.json"]
            if n.get("@type") == "CreateAction":
                n["result"] = [x for x in n["result"] if x.get("@id") != "outputs/S02/artifact.json"]
        cp.write_text(json.dumps(crate, ensure_ascii=False, sort_keys=True, separators=(",", ":")), encoding="utf-8")
    _forge_output_expectation(t2, mutate=mutate_extra)
    ver2 = _ok(run_cli("bundle", "verify", str(t2), "--json"))
    assert ver2["ok"] is True
    env2 = _err(run_cli("bundle", "rebuild", str(t2), "--out", str(tmp_path / "fresh-extra"), "--json"), 1, "NF-REPRO-002")
    rep2 = env2["result"]
    extra_rows = [o for o in rep2["outputs"] if o["state"] == "extra"]
    assert [o["path"] for o in extra_rows] == ["outputs/S02/artifact.json"]
    assert rep2["summary"]["extra"] == 1
    assert any(x["code"] == "NF-REPRO-002" and x["path"] == "S02/artifact.json" for x in rep2["divergences"])


def test_gate_is_not_skipped_by_rebuild(tmp_path: Path):
    src = make_source(tmp_path, gate=True)
    bundle = tmp_path / "bundle-gate"
    _export(src, bundle)
    nf = json.loads((bundle / "data/nf-repro.json").read_text(encoding="utf-8"))
    assert nf["run_status"] == "completed"  # 源 run 经人显式确认过 gate 才 completed
    out1 = tmp_path / "fresh-noconfirm"
    env = _err(run_cli("bundle", "rebuild", str(bundle), "--out", str(out1), "--json"), 1, "NF-REPRO-003")
    rep = env["result"]
    assert rep["ok"] is False and rep["verdict"] == "fail"
    gate_divs = [d for d in rep["divergences"] if d["code"] == "NF-REPRO-003" and "gate" in (d["path"] + d["message"]).lower()]
    assert gate_divs and "awaiting_gate" in gate_divs[0]["message"]
    sm = rep["summary"]
    assert sm["matched"] < sm["total"] and (sm["differs"] + sm["missing"] + sm["extra"]) >= 1
    assert any(o["state"] != "matched" for o in rep["outputs"])
    # 人显式 --confirm-gates 后才完成，并按规则比对一致
    out2 = tmp_path / "fresh-confirm"
    ok = _ok(run_cli("bundle", "rebuild", str(bundle), "--out", str(out2), "--confirm-gates", "--json"))
    assert ok["ok"] is True and ok["summary"]["differs"] == 0 and ok["summary"]["missing"] == 0
    assert ok["summary"]["matched"] == len(nf["outputs"])
    assert all(o["state"] == "matched" for o in ok["outputs"])


# ---------------------------------------------------------------- 7 / 10 / 13


def test_parameters_effective_and_digest_are_part_of_the_bundle(tmp_path: Path):
    src_a = make_source(tmp_path, tone="formal", tag="src-a")
    src_b = make_source(tmp_path, tone="friendly", tag="src-b")
    b_a, b_b = tmp_path / "bundle-a", tmp_path / "bundle-b"
    _export(src_a, b_a)
    _export(src_b, b_b)
    nf_a = json.loads((b_a / "data/nf-repro.json").read_text(encoding="utf-8"))
    nf_b = json.loads((b_b / "data/nf-repro.json").read_text(encoding="utf-8"))
    assert nf_a["parameters_effective"] == {"tone": "formal"} and nf_b["parameters_effective"] == {"tone": "friendly"}
    assert nf_a["parameters_digest"] == dg({"tone": "formal"})
    assert nf_b["parameters_digest"] == dg({"tone": "friendly"})
    assert nf_a["parameters_digest"] != nf_b["parameters_digest"]
    assert nf_a["parameter_schema_digest"] == nf_b["parameter_schema_digest"] == dg(src_a["recipe"]["parameter_schema"])
    assert nf_a["repro_digest"] != nf_b["repro_digest"], "改参数后 repro_digest 必须变"
    # 改参数且让摘要自洽：改 nf-repro 的 effective 但不改 order → verify 参数不一致（不能 same digest）
    t = _copy(b_a, tmp_path / "bundled-param-tamper")
    p = t / "data/nf-repro.json"
    nf = json.loads(p.read_text(encoding="utf-8"))
    nf["parameters_effective"] = {"tone": "friendly"}
    recompute_ids(nf)
    write_canonical(p, nf)
    refresh_crate_files(t)
    reseal_bag(t)
    env = _err(run_cli("bundle", "verify", str(t), "--json"))
    assert env["result"]["bundle_valid"] is False
    assert any(d["code"] == "NF-REPRO-009" for d in env["result"]["divergences"]), env["result"]["divergences"][:4]


def test_path_safety_manifest_traversal_hardlink_conflicts_and_overlap(tmp_path: Path):
    src = make_source(tmp_path)
    bundle = tmp_path / "bundle"
    _export(src, bundle)
    nf = json.loads((bundle / "data/nf-repro.json").read_text(encoding="utf-8"))

    # 硬链接 → walk_files fail-closed（exit 3；NF-REPRO-005）
    t = _copy(bundle, tmp_path / "t-hard")
    os.link(t / "data/order.json", t / "data/order-link.json")
    env = _err(run_cli("bundle", "verify", str(t), "--json"), 3, "NF-REPRO-005")
    assert env["result"]["bag_valid"] is False
    assert any("link" in d["message"].lower() or "硬链" in d["message"] for d in env["result"]["divergences"])
    _err(run_cli("bundle", "import", str(t), "--root", str(tmp_path / "f-hard"), "--json"))
    _err(run_cli("bundle", "rebuild", str(t), "--out", str(tmp_path / "r-hard"), "--json"))

    # manifest 路径逃逸 ../：拒绝且不读出/写出任何 escape 文件
    t = _copy(bundle, tmp_path / "t-dotdot")
    mf = t / "manifest-sha256.txt"
    mf.write_text(mf.read_text(encoding="utf-8") + ("0" * 64) + "  data/../escape.txt\n", encoding="utf-8")
    env = _err(run_cli("bundle", "verify", str(t), "--json"))
    blob = json.dumps(env, ensure_ascii=False)
    assert "escape.txt" in blob and ("不安全" in blob or "data/.." in blob)
    assert not (t / "escape.txt").exists() and not (t.parent / "escape.txt").exists()
    _err(run_cli("bundle", "import", str(t), "--root", str(tmp_path / "f-dotdot"), "--json"))

    # nf-repro outputs[].path 逃逸（schema pattern 直接拒）
    t = _copy(bundle, tmp_path / "t-outpath")
    np_ = t / "data/nf-repro.json"
    nfv = json.loads(np_.read_text(encoding="utf-8"))
    nfv["outputs"][0]["path"] = "outputs/../escape.txt"
    recompute_ids(nfv)
    write_canonical(np_, nfv)
    refresh_crate_files(t)
    reseal_bag(t)
    env = _err(run_cli("bundle", "verify", str(t), "--json"))
    assert env["result"]["bundle_valid"] is False
    assert any("outputs[0].path" in d["path"] or "outputs/../" in d["message"] or "路径" in d["message"] for d in env["result"]["divergences"])

    # 导入冲突：已有不同内容 → NF-REPRO-008 (exit 3)，不覆盖
    fresh = tmp_path / "fresh-conflict"
    _ok(run_cli("bundle", "import", str(bundle), "--root", str(fresh), "--json"))
    op = fresh / "orders" / f"{src['order_id']}.json"
    op.write_text("{}", encoding="utf-8")
    env = _err(run_cli("bundle", "import", str(bundle), "--root", str(fresh), "--json"), 3, "NF-REPRO-008")
    assert op.read_text(encoding="utf-8") == "{}", "冲突时绝不覆盖已有文件"

    # 输出与包目录重叠 / 包内目标 → NF-REPRO-008；导出到非空目录也拒绝
    _err(run_cli("bundle", "rebuild", str(bundle), "--out", str(bundle), "--json"), 3, "NF-REPRO-008")
    _err(run_cli("bundle", "rebuild", str(bundle), "--out", str(bundle / "inside"), "--json"), 3, "NF-REPRO-008")
    _err(run_cli("bundle", "import", str(bundle), "--root", str(bundle / "inside2"), "--json"), 3, "NF-REPRO-008")
    _err(export_bundle(src, bundle), 3, "NF-REPRO-008")  # --out 非空，不覆盖已有包
    assert (bundle / "bagit.txt").is_file() and _tree(bundle) == _tree(bundle)

    # 导出：draft 单 / 非 completed run 不可打包
    draft_root = tmp_path / "draft-root"
    patch = tmp_path / "draft-patch.json"
    patch.write_text(json.dumps({"inputs": [{"slot": "SLT-01", "uri": "a.md", "digest": "a" * 64, "kind": "text"}]}), encoding="utf-8")
    _ok(run_cli("order", "new", "--legacy", "--root", str(draft_root), "--id", "po_draft-0001", "--title", "草稿",
                "--from", str(patch), "--at", AT, "--json"))
    env = _err(run_cli("bundle", "export", "po_draft-0001", "--root", str(draft_root),
                       "--out", str(tmp_path / "draft-bundle"), "--json"), 1, "NF-REPRO-007")
    assert not (tmp_path / "draft-bundle").exists()


def test_export_refuses_local_absolute_input_uri(tmp_path: Path):
    """快照里的寻址字段若是本机绝对路径 → 拒绝写包（NF-REPRO-010 exit 3），不静默脱敏换 digest。"""
    # 在标准源的基础上把 order.json 的 inputs[].uri 改成绝对路径并重跑 run（保持单/运行/证据自洽）
    src = make_source(tmp_path)
    root = src["root"]
    order_path = root / "orders" / f"{src['order_id']}.json"
    order = json.loads(order_path.read_text(encoding="utf-8"))
    abs_uri = str(root / "SLT-01.md")
    # release 后不能直接改；用真实 revise→edit→release→rerun 流程得到新 revision 的合法单
    _ok(run_cli("order", "revise", src["order_id"], "--root", str(root), "--at", AT, "--json"))
    patch = tmp_path / "abs-patch.json"
    inputs = [dict(i) for i in order["inputs"]]
    inputs[0]["uri"] = abs_uri
    patch.write_text(json.dumps({"inputs": inputs}, ensure_ascii=False), encoding="utf-8")
    _ok(run_cli("order", "edit", src["order_id"], "--root", str(root), "--from", str(patch), "--at", AT, "--json"))
    _ok(run_cli("order", "release", src["order_id"], "--root", str(root), "--at", AT, "--json"))
    run = _ok(run_cli("order", "run", src["order_id"], "--root", str(root), "--plan", str(src["plan_path"]),
                      "--spec", str(src["spec_path"]), "--inputs", str(src["inputs_path"]), "--mode", "all",
                      "--at", AT, "--json"))
    assert run["run"]["status"] == "completed"
    out = tmp_path / "abs-bundle"
    env = _err(run_cli("bundle", "export", src["order_id"], "--root", str(root), "--out", str(out), "--json"), 3, "NF-REPRO-010")
    assert "绝对路径" in env["error"]["message"]
    assert not (out / "data").exists()


def test_capability_snapshot_mismatch_blocks_rebuild_without_writes(tmp_path: Path):
    """依赖闭包：记录的能力快照与当前工具链 registry digest 不符 → rebuild 阻断（NF-REPRO-006），不写 fresh root。"""
    src = make_source(tmp_path)
    bundle = tmp_path / "bundle"
    _export(src, bundle)
    t = _copy(bundle, tmp_path / "forged-cap")
    cp = t / "data" / "capability-snapshot.json"
    cap = json.loads(cp.read_text(encoding='utf-8'))
    cap["version"] = "cap-other-toolchain"
    body = {k: v for k, v in cap.items() if k != "registry_digest"}
    cap["registry_digest"] = dg(body)
    write_canonical(cp, cap)
    np_ = t / "data" / "nf-repro.json"
    nf = json.loads(np_.read_text(encoding='utf-8'))
    nf["capability_snapshot"]["registry_digest"] = cap["registry_digest"]
    nf["capability_snapshot"]["registry_version"] = cap["version"]
    nf["capability_snapshot"]["snapshot_sha256"] = sha(cp.read_bytes())
    recompute_ids(nf)
    write_canonical(np_, nf)
    refresh_crate_files(t)
    reseal_bag(t)
    assert _ok(run_cli('bundle', 'verify', str(t), '--json'))['ok'] is True, '自洽伪造的能力快照应通过静态 verify'
    out = tmp_path / "fresh-cap"
    env = _err(run_cli('bundle', 'rebuild', str(t), '--out', str(out), '--json'), 1, 'NF-REPRO-006')
    rep = env["result"]
    assert rep["ok"] is False and rep["capability_registry_match"] is False
    assert any(d["code"] == "NF-REPRO-006" and d["path"] == "$.capability_snapshot.registry_digest" for d in rep["divergences"])
    assert rep["outputs"] == [] and rep["summary"]["matched"] == 0
    assert not out.exists(), "能力不符时不得开始重建写盘"
