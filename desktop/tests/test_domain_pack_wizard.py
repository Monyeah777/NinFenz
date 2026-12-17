"""V6-17 域包制作向导 S1-S5：草案模型/编号查重/完整生成/复制/现有校验实跑/本地安装原子回滚/
V6-14/15/16 链路/MCP registry consent/CLI/性能/负例矩阵。

真实引擎：schema_lint.scan / pipelinerun.sweep / conformance_scan.scan / protocol_wizard.self_check /
combo_workbench.project(pack_combo.combine) —— 不另造域包校验器。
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

REPO = Path(__file__).resolve().parents[2]
if str(REPO / "desktop" / "src") not in sys.path:
    sys.path.insert(0, str(REPO / "desktop" / "src"))

from core import combo_compat as cc  # noqa: E402
from core import combo_workbench as cw  # noqa: E402
from core import domain_pack_wizard as w  # noqa: E402

SCHEMA_DIR = REPO / "app" / "schema"


def _schema(name: str):
    return jsonschema.Draft202012Validator(
        json.loads((SCHEMA_DIR / (name + ".schema.json")).read_text(encoding="utf-8")))


def _params(tag: str, **kw) -> dict:
    p = {"domain": "测试" + tag + "域", "category": "测试" + tag + "域",
         "pack_id": "测试" + tag + "域包", "title": "测试" + tag + "域包",
         "description": "V6-17 测试草案：" + tag}
    p.update(kw)
    return p


def _run_nf_cli(*args, timeout=300):
    env = os.environ.copy()
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    proc = subprocess.run([sys.executable, "scripts/nf.py", *args], cwd=str(REPO), env=env,
                          capture_output=True, text=True, timeout=timeout, encoding="utf-8", errors="replace")
    out = (proc.stdout or "").strip()
    try:
        js = json.loads(out) if out else None
    except ValueError:
        js = None
    return proc.returncode, js, proc.stderr or ""


def _draft_file(root, did) -> Path:
    return w.draft_path(root, did)


def _tree_hashes(root: Path) -> dict:
    out = {}
    if not root.exists():
        return out
    for p in sorted(root.rglob("*")):
        if p.is_file():
            out[p.relative_to(root).as_posix()] = hashlib.sha256(p.read_bytes()).hexdigest()
    return out


def _core_binary() -> Path:
    for prof in ("release", "debug"):
        for nm in ("nf-app-core.exe", "nf-app-core"):
            cand = REPO / "app" / "core" / "target" / prof / nm
            if cand.is_file():
                return cand
    pytest.skip("nf-app-core 二进制不在场（V6-16 lock 链路需要）")


def _run_core(op: str, req: dict):
    payload = json.dumps(req, ensure_ascii=False).encode("utf-8")
    proc = subprocess.run([str(_core_binary()), op, "--in", "-"], input=payload,
                          capture_output=True, timeout=120)
    out = proc.stdout.decode("utf-8", "replace").strip()
    env = json.loads(out) if out else {}
    return proc.returncode, env


# ------------------------------------------------------------------ S1/S2: 生成/模板/确定性
def test_new_generates_complete_schema_valid_and_deterministic_draft(tmp_path):
    root = str(tmp_path / "data")
    rec = w.new_draft(root, str(REPO), _params("甲"), at="2026-12-17T00:00:00Z")
    _schema("nf-domain-pack-draft").validate(rec)
    assert rec["state"] == "draft" and rec["id"].startswith("dpd_") and len(rec["id"]) == 20
    assert rec["basis"]["copied_from"] is None and rec["install"] is None and rec["validation"] is None
    kinds = {f["kind"] for f in rec["files"]}
    assert kinds == set(w.KINDS), kinds
    for f in rec["files"]:
        assert f["content"].strip(), f["path"]
        assert f["digest"] == hashlib.sha256(f["content"].encode("utf-8")).hexdigest(), f["path"]
    # 参数摘要 / draft_digest 可复算（不含时间/路径/validation）
    assert rec["derived_from"]["params_digest"] == w.canonical_digest(rec["params"])
    assert rec["draft_digest"] == w.draft_digest_of(
        rec["basis"]["template"], rec["params"], rec["allocation"], rec["files"], None)
    alloc = rec["allocation"]
    assert alloc["module_ids"] == ["测试甲域:M01", "测试甲域:M02"]
    _ns0 = w.scan_namespace(str(REPO), root)
    assert alloc["pipeline_ids"] and alloc["pipeline_ids"][0] not in _ns0["pipeline_ids"]
    assert alloc["pipeline_ids"][0] not in _ns0["reserved_pipeline_ids"]
    assert alloc["asset_keys"] and all(k.startswith("DP") for k in alloc["asset_keys"])
    # 样例真实可消费：nf-domain-pack-sample/1 schema 通过 + inputs/outputs/provenance 明确
    samples = [json.loads(f["content"]) for f in rec["files"] if f["kind"] == "sample"]
    assert samples and all(s["schema"] == w.SAMPLE_SCHEMA for s in samples)
    for s in samples:
        _schema("nf-domain-pack-sample").validate(s)
        assert s["inputs"]["request"] and s["outputs"]["items"] and s["provenance"]["template"]["digest"]
        assert s["provenance"]["copied_from"] is None
    # protocol/README 双源
    prot = next(f["content"] for f in rec["files"] if f["path"] == "protocol.yaml")
    readme = next(f["content"] for f in rec["files"] if f["path"] == "README.md")
    assert rec["params"]["title"] in readme and alloc["pipeline_ids"][0] in readme
    assert str(len(alloc["asset_keys"])) in readme
    assert "module_id_range" in prot and "conformance: \"L1\"" in prot
    # 模板 manifest schema valid；digest = 模板内容（含 texts）canonical 摘要
    man = w.list_templates()
    _schema("nf-domain-pack-template").validate(man)
    tpl = w.builtin_template()
    assert man["digest"] == rec["basis"]["template"]["digest"] == tpl["digest"]
    assert man["id"] == w.TEMPLATE_ID and man["version"] == w.TEMPLATE_VERSION
    # 同参数 + 同模板（无论时间）→ 同 draft_digest / 同 id → 幂等返回
    rec2 = w.new_draft(root, str(REPO), _params("甲"), at="2030-01-01T00:00:00Z")
    assert rec2["draft_digest"] == rec["draft_digest"] and rec2["id"] == rec["id"]
    assert [f["digest"] for f in rec2["files"]] == [f["digest"] for f in rec["files"]]
    # 模板内容变更 → 新 digest；旧草案仍绑定旧模板 digest（模板升级不静默改已生成包）
    t2 = copy.deepcopy(tpl)
    t2["texts"]["protocol"] = t2["texts"]["protocol"] + "\n# changed\n"
    assert w.template_manifest(t2)["digest"] != tpl["digest"]
    assert w.show_draft(root, rec["id"])["basis"]["template"]["digest"] == tpl["digest"]


def test_number_allocation_conflicts_suggestions_and_namespace_check(tmp_path):
    root = str(tmp_path / "data")
    # pack_id 冲突（独占类别是新的）
    with pytest.raises(w.WizardError) as ei:
        w.new_draft(root, str(REPO), _params("冲突一", pack_id="文档解析与版面理解域包"))
    e = ei.value
    assert e.code == "NF-DPW-004" and e.exit_code == 3
    conflicts = e.details["conflicts"]
    assert any(c["namespace"] == "pack" and c["value"] == "文档解析与版面理解域包" for c in conflicts)
    assert e.details["suggestions"]["pack_ids"], "冲突必须给可用候选"
    assert not w.drafts_dir(root).exists() or not list(w.drafts_dir(root).glob("*.json")), "冲突零副作用"
    # category 冲突（pack_id 是新的）
    with pytest.raises(w.WizardError) as ei2:
        w.new_draft(root, str(REPO), _params("冲突二", category="量化金融", pack_id="量化金融新域包候选",
                                              module_prefix="量化金融:M"))
    assert ei2.value.code == "NF-DPW-004"
    assert any(c["namespace"] == "category" and c["value"] == "量化金融" for c in ei2.value.details["conflicts"])
    cat_sug = ei2.value.details["suggestions"]["categories"][0]
    assert cat_sug and cat_sug not in w.scan_namespace(REPO, root)["categories"]
    # module_prefix 与 category 不一致 → NF-DPW-003
    with pytest.raises(w.WizardError) as ei3:
        w.new_draft(root, str(REPO), _params("前缀", module_prefix="别的类别:M"))
    assert ei3.value.code == "NF-DPW-003" and "module_prefix" in ei3.value.message
    # 只读候选检查：可用号建议（pack/category/module/pipeline/asset）
    chk = w.check_namespace(_params("候选"), REPO, root)
    assert chk["ok"] is True and chk["allocation"]["pipeline_ids"]
    ns = w.scan_namespace(REPO, root)
    assert chk["allocation"]["pipeline_ids"][0] not in ns["pipeline_ids"]
    assert set(chk["allocation"]["pipeline_ids"]) <= set(chk["suggestions"]["pipeline_ids"] + chk["allocation"]["pipeline_ids"])
    assert chk["suggestions"]["pipeline_ids"] and len(chk["suggestions"]["pipeline_ids"]) == 3
    # 建议的 pack_id 真的可用（冲突后按候选重试即可生成）
    sug_pack = w.check_namespace(_params("候选", pack_id="文档解析与版面理解域包"), REPO, root)
    assert sug_pack["ok"] is False and sug_pack["conflicts"]
    good_pack = sug_pack["suggestions"]["pack_ids"][0]
    okrec = w.new_draft(root, str(REPO), _params("候选", pack_id=good_pack, category="候选重试域",
                                                module_prefix="候选重试域:M"))
    assert okrec["params"]["pack_id"] == good_pack
    # 模块号冲突：向命名空间注入已占模块号 → allocate_new 拒绝
    ns2 = copy.deepcopy(ns)
    ns2["module_ids"]["测试注入域:M01"] = "community/other"
    with pytest.raises(w.WizardError) as ei4:
        w.allocate_new(w.normalize_params(_params("注入")), ns2)
    assert any(c["namespace"] == "module" and c["value"] == "测试注入域:M01" for c in ei4.value.details["conflicts"])
    # 资产键冲突：注入已占键 → 自动用后缀候选（不撞）
    p5 = w.normalize_params(_params("资产"))
    a0 = w.allocate_new(p5, ns)
    key0 = a0["asset_keys"][0]
    ns3 = copy.deepcopy(ns)
    ns3["asset_keys"][key0] = "community/other"
    a1 = w.allocate_new(p5, ns3)
    assert a1["asset_keys"][0] != key0 and a1["asset_keys"][0] not in ns["asset_keys"]
    # 管线号建议来自全局查重（未占用 + 避让 P00-P80/官方）
    assert w.available_pipeline_ids(ns, 3)[0] == a0["pipeline_ids"][0]
    for pid in a0["pipeline_ids"]:
        assert pid not in ns["pipeline_ids"] and pid not in ns["reserved_pipeline_ids"]


# ------------------------------------------------------------------ S3: 现有校验器实跑 / issues path+fix
def test_validate_runs_existing_validators_and_issue_path_fix(tmp_path):
    root = str(tmp_path / "data")
    tag = "校验"
    rec = w.new_draft(root, str(REPO), _params(tag))
    val = w.validate_draft(root, str(REPO), rec["id"], at="2026-12-17T00:00:10Z")
    assert val["state"] == "validated" and val["validation"]["ok"] is True
    v = val["validation"]
    assert v["evaluated_digest"] == v["validated_digest"] == val["draft_digest"] == rec["draft_digest"]
    names = [c["name"] for c in v["checks"]]
    for need in ("draft.structure", "protocol.self_check", "schema_lint", "pipelinerun",
                 "conformance_scan", "v6_14_workbench"):
        assert need in names, names
    assert all(c["ok"] for c in v["checks"]) and v["issues"] == []
    assert "schema_lint" in v["validator"] and "pipelinerun" in v["validator"]
    _schema("nf-domain-pack-draft").validate(val)
    # 修改 protocol enum 值 → 既有 schema_lint/self_check 报 protocol.yaml 且带 path/fix
    pf = next(f for f in val["files"] if f["path"] == "protocol.yaml")
    bad_prot = pf["content"].replace('schema_version: "2"', 'schema_version: "9"')
    r1 = w.edit_draft(root, str(REPO), rec["id"], file_path="protocol.yaml", content=bad_prot)
    assert r1["state"] == "stale" and r1["draft_digest"] != val["draft_digest"]
    v1 = w.validate_draft(root, str(REPO), rec["id"])
    assert v1["state"] == "invalid" and v1["validation"]["ok"] is False and v1["validation"]["validated_digest"] is None
    issues = v1["validation"]["issues"]
    assert issues and all(i["path"] and i["message"] and i["fix"] and i["code"] for i in issues)
    assert any(i["path"] == "protocol.yaml" and i["source"] in ("schema_lint", "protocol.self_check") for i in issues)
    # 修回 → stale → 重验 → 绿
    w.edit_draft(root, str(REPO), rec["id"], file_path="protocol.yaml", content=pf["content"])
    mid = w.show_draft(root, rec["id"])
    assert mid["state"] == "stale"
    v2 = w.validate_draft(root, str(REPO), rec["id"])
    assert v2["state"] == "validated" and v2["validation"]["ok"] is True
    # 坏模块 machine_contract（enum 非法）→ path 指向该模块文件
    mf = next(f for f in v2["files"] if f["kind"] == "module")
    bad_mod = mf["content"].replace('conformance: "L1"', 'conformance: "L9"', 1)
    w.edit_draft(root, str(REPO), rec["id"], file_path=mf["path"], content=bad_mod)
    v3 = w.validate_draft(root, str(REPO), rec["id"])
    assert v3["state"] == "invalid"
    assert any(i["path"] == mf["path"] and i["source"] == "schema_lint" for i in v3["validation"]["issues"])
    w.edit_draft(root, str(REPO), rec["id"], file_path=mf["path"], content=mf["content"])
    v4 = w.validate_draft(root, str(REPO), rec["id"])
    assert v4["state"] == "validated"
    # 缺 required 字段：删掉模块 machine_contract 的 conformance 行 → schema_lint 报缺必填 + path
    missing_req = "\n".join(ln for ln in mf["content"].splitlines() if not ln.strip().startswith("conformance:"))
    assert missing_req != mf["content"]
    w.edit_draft(root, str(REPO), rec["id"], file_path=mf["path"], content=missing_req)
    vm = w.validate_draft(root, str(REPO), rec["id"])
    assert vm["state"] == "invalid"
    miss = [i for i in vm["validation"]["issues"] if i["path"] == mf["path"] and "conformance" in i["message"]]
    assert miss and miss[0]["fix"], [(i["path"], i["message"][:80]) for i in vm["validation"]["issues"]]
    w.edit_draft(root, str(REPO), rec["id"], file_path=mf["path"], content=mf["content"])
    v4 = w.validate_draft(root, str(REPO), rec["id"])
    assert v4["state"] == "validated"
    # 坏管线引用（未知模块）→ pipelinerun 报 path=pipelines/... 且 fix 非空
    plf = next(f for f in v4["files"] if f["kind"] == "pipeline")
    bad_pl = plf["content"].replace("测试校验域:M01", "测试校验域:M99")
    assert bad_pl != plf["content"]
    w.edit_draft(root, str(REPO), rec["id"], file_path=plf["path"], content=bad_pl)
    v5 = w.validate_draft(root, str(REPO), rec["id"])
    assert v5["state"] == "invalid"
    pl_issues = [i for i in v5["validation"]["issues"] if i["source"] == "pipelinerun"]
    assert pl_issues and pl_issues[0]["path"] == plf["path"]
    assert pl_issues[0]["fix"] and "管线" in pl_issues[0]["fix"]
    # 还原后重新 validated（供后续安装测试）
    w.edit_draft(root, str(REPO), rec["id"], file_path=plf["path"], content=plf["content"])
    v6 = w.validate_draft(root, str(REPO), rec["id"])
    assert v6["state"] == "validated"


# ------------------------------------------------------------------ S3: 编辑→stale→重验→安装门/原子/回滚
def test_edit_stale_install_gate_atomic_and_confirm(tmp_path):
    root = tmp_path / "data"
    rec = w.new_draft(str(root), str(REPO), _params("安装"))
    v = w.validate_draft(str(root), str(REPO), rec["id"])
    assert v["state"] == "validated"
    # 改参数（title）→ 重新渲染 → stale；旧 validated_digest 不再是当前 draft_digest
    e = w.edit_draft(str(root), str(REPO), rec["id"], params={"title": "测试安装域包（改）"})
    assert e["state"] == "stale" and e["validation"]["validated_digest"] != e["draft_digest"]
    assert e["id"] == rec["id"] and e["params"]["title"] == "测试安装域包（改）"
    # 未重验不能安装；无任何副作用
    with pytest.raises(w.WizardError) as ei:
        w.install_draft(str(root), str(REPO), rec["id"], confirm=True)
    assert ei.value.code == "NF-DPW-006" and ei.value.exit_code == 3
    assert not w.installed_root(root).exists() and not w.catalog_path(root).exists()
    # 重验 → validated
    v2 = w.validate_draft(str(root), str(REPO), rec["id"])
    assert v2["state"] == "validated"
    # 无 --confirm → NF-DPW-007，零落盘
    with pytest.raises(w.WizardError) as ei2:
        w.install_draft(str(root), str(REPO), rec["id"], confirm=False)
    assert ei2.value.code == "NF-DPW-007" and ei2.value.exit_code == 3
    assert not w.installed_root(root).exists() and not w.catalog_path(root).exists()
    # 手改 state=validated 也不能绕过（state 由事实推导）
    raw = json.loads(_draft_file(str(root), rec["id"]).read_text(encoding="utf-8"))
    tampered = copy.deepcopy(raw)
    tampered["state"] = "installed"
    _draft_file(str(root), rec["id"]).write_text(json.dumps(tampered, ensure_ascii=False), encoding="utf-8")
    assert w.show_draft(str(root), rec["id"])["state"] == "validated"
    # 确认安装 → 原子提交；文件字节/content digest 一致；catalog 可查
    before = _tree_hashes(w.installed_root(root))
    out = w.install_draft(str(root), str(REPO), rec["id"], confirm=True, at="2026-12-17T00:05:00Z")
    assert out["state"] == "installed" and out["install"]["status"] == "installed"
    target = Path(out["install"]["path"])
    assert target.is_dir() and target == w.installed_root(root) / "测试安装域包"
    assert _tree_hashes(target) == {f["path"]: f["digest"] for f in out["files"]}
    assert not before  # 之前没有安装目录
    cat = json.loads(w.catalog_path(root).read_text(encoding="utf-8"))
    assert cat["schema"] == w.CATALOG_SCHEMA and len(cat["entries"]) == 1
    ent = cat["entries"][0]
    assert ent["pack_id"] == "测试安装域包" and ent["draft_id"] == rec["id"]
    assert ent["tree_digest"] == out["install"]["tree_digest"]
    assert ent["draft_digest"] == out["draft_digest"]
    assert out["install"]["local_repo"] and Path(out["install"]["local_repo"]).is_dir()
    assert (Path(out["install"]["local_repo"]) / "community" / "测试安装域包" / "protocol.yaml").is_file()
    # 不重复安装 / 不覆盖
    with pytest.raises(w.WizardError) as ei3:
        w.install_draft(str(root), str(REPO), rec["id"], confirm=True)
    assert ei3.value.code == "NF-DPW-008"
    assert _tree_hashes(target) == {f["path"]: f["digest"] for f in out["files"]}
    # 已安装草案不可再改
    with pytest.raises(w.WizardError) as ei4:
        w.edit_draft(str(root), str(REPO), rec["id"], params={"title": "x"})
    assert ei4.value.code == "NF-DPW-023"
    # 安装后列表可见；无 staging 残留
    lst = w.list_drafts(str(root))
    _schema("nf-domain-pack-list").validate(lst)
    assert lst["count"] == 1 and lst["drafts"][0]["state"] == "installed" and lst["drafts"][0]["installed"] is True
    assert not list(w.staging_root(root).glob("*")) if w.staging_root(root).exists() else True
    assert not list((w.store_root(root) / "tmp").glob("validate-*")) if (w.store_root(root) / "tmp").exists() else True


def test_install_conflict_does_not_overwrite(tmp_path):
    root = tmp_path / "data"
    # 两个草案在生成时都看不到对方（草案不是已安装包）；同 pack_id/分配，不同 title → 不同 draft id
    a = w.new_draft(str(root), str(REPO), _params("并存", title="并存甲"))
    b = w.new_draft(str(root), str(REPO), _params("并存", title="并存乙"))
    assert a["id"] != b["id"] and a["allocation"] == b["allocation"]
    va = w.validate_draft(str(root), str(REPO), a["id"])
    vb = w.validate_draft(str(root), str(REPO), b["id"])
    assert va["state"] == "validated" and vb["state"] == "validated"
    ia = w.install_draft(str(root), str(REPO), a["id"], confirm=True)
    tree_a = _tree_hashes(Path(ia["install"]["path"]))
    cat_before = w.catalog_path(root).read_bytes()
    with pytest.raises(w.WizardError) as ei:
        w.install_draft(str(root), str(REPO), b["id"], confirm=True)
    assert ei.value.code == "NF-DPW-008" and ei.value.exit_code == 3
    assert ei.value.details["conflicts"] and all(c.get("value") and c.get("owner") for c in ei.value.details["conflicts"])
    assert _tree_hashes(Path(ia["install"]["path"])) == tree_a
    assert w.catalog_path(root).read_bytes() == cat_before
    assert w.show_draft(str(root), b["id"])["state"] == "validated"  # 没被改坏，仍可换号重来
    # 预置目标目录（同 pack 名占位带哨兵）→ 拒绝且哨兵原样
    c = w.new_draft(str(root), str(REPO), _params("占位"))
    w.validate_draft(str(root), str(REPO), c["id"])
    pre = w.installed_root(root) / "测试占位域包"
    pre.mkdir(parents=True, exist_ok=True)
    (pre / "SENTINEL.txt").write_text("keep", encoding="utf-8")
    with pytest.raises(w.WizardError) as ei2:
        w.install_draft(str(root), str(REPO), c["id"], confirm=True)
    assert ei2.value.code == "NF-DPW-008"
    assert (pre / "SENTINEL.txt").read_text(encoding="utf-8") == "keep"
    assert w.catalog_path(root).read_bytes() == cat_before


def test_install_failure_rolls_back_and_retry_succeeds(tmp_path, monkeypatch):
    root = tmp_path / "data"
    rec = w.new_draft(str(root), str(REPO), _params("回滚"))
    w.validate_draft(str(root), str(REPO), rec["id"])
    draft_before = _draft_file(str(root), rec["id"]).read_bytes()

    def boom(root_, doc):
        raise PermissionError("injected catalog permission failure")

    monkeypatch.setattr(w, "_write_catalog", boom)
    with pytest.raises(w.WizardError) as ei:
        w.install_draft(str(root), str(REPO), rec["id"], confirm=True)
    assert ei.value.code == "NF-DPW-016" and ei.value.details.get("rolled_back") is True
    assert not (w.installed_root(root) / "测试回滚域包").exists()
    assert not w.catalog_path(root).exists()
    assert _draft_file(str(root), rec["id"]).read_bytes() == draft_before
    assert w.show_draft(str(root), rec["id"])["state"] == "validated"
    staging = w.staging_root(root)
    assert not staging.exists() or not list(staging.glob("*"))
    monkeypatch.undo()
    ok = w.install_draft(str(root), str(REPO), rec["id"], confirm=True)
    assert ok["state"] == "installed" and (w.installed_root(root) / "测试回滚域包").is_dir()
    # staging 写盘中途失败（模拟无权限）→ 无半成品、catalog 不出现；修好后可重试
    rec2 = w.new_draft(str(root), str(REPO), _params("回滚二"))
    w.validate_draft(str(root), str(REPO), rec2["id"])
    cat_before = w.catalog_path(root).read_bytes()
    calls = {"n": 0}

    def partial_fail(dest, text):
        calls["n"] += 1
        if calls["n"] >= 2:
            raise PermissionError("injected staging write denied")
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(text, encoding="utf-8", newline="\n")

    monkeypatch.setattr(w, "_write_staged_file", partial_fail)
    with pytest.raises(w.WizardError) as ei2:
        w.install_draft(str(root), str(REPO), rec2["id"], confirm=True)
    assert ei2.value.code == "NF-DPW-016"
    assert not (w.installed_root(root) / "测试回滚二域包").exists()
    assert w.catalog_path(root).read_bytes() == cat_before
    assert w.show_draft(str(root), rec2["id"])["state"] == "validated"
    monkeypatch.undo()
    ok2 = w.install_draft(str(root), str(REPO), rec2["id"], confirm=True)
    assert ok2["state"] == "installed"
    cat = json.loads(w.catalog_path(root).read_text(encoding="utf-8"))
    assert sorted(e["pack_id"] for e in cat["entries"]) == ["测试回滚二域包", "测试回滚域包"]


def test_missing_or_crashing_validator_fails_closed(tmp_path, monkeypatch):
    root = str(tmp_path / "data")
    rec = w.new_draft(root, str(REPO), _params("校验器"))
    import core.schema_lint as sl
    real_scan = sl.scan

    def crash(_root):
        raise RuntimeError("injected validator crash")

    monkeypatch.setattr(sl, "scan", crash)
    bad = w.validate_draft(root, str(REPO), rec["id"])
    assert bad["state"] == "invalid" and bad["validation"]["ok"] is False
    iss = [i for i in bad["validation"]["issues"] if i["code"] == "NF-DPW-013"]
    assert iss and iss[0]["source"] == "schema_lint" and "校验器不可用" in iss[0]["message"] and iss[0]["fix"]
    assert any(c["name"] == "schema_lint" and c["ok"] is False for c in bad["validation"]["checks"])
    # 校验器恢复 → 重验通过（不缓存坏结果）
    monkeypatch.setattr(sl, "scan", real_scan)
    good = w.validate_draft(root, str(REPO), rec["id"])
    assert good["state"] == "validated" and good["validation"]["ok"] is True
    # 消费方投影异常也 fail-closed
    import core.combo_workbench as cwmod
    real_project = cwmod.project

    def crash2(*a, **k):
        raise RuntimeError("injected project crash")

    monkeypatch.setattr(cwmod, "project", crash2)
    bad2 = w.validate_draft(root, str(REPO), rec["id"])
    assert bad2["state"] == "invalid"
    assert any(i["source"] == "v6_14_workbench" and i["code"] == "NF-DPW-013" for i in bad2["validation"]["issues"])
    monkeypatch.setattr(cwmod, "project", real_project)
    assert w.validate_draft(root, str(REPO), rec["id"])["state"] == "validated"


# ------------------------------------------------------------------ S2/S5: 复制现有包 + 残留 + source 只读
def test_copy_from_existing_pack_rewrites_ids_keeps_source_and_provenance(tmp_path):
    root = str(tmp_path / "data")
    src_name = "文档解析与版面理解域包"
    src_dir = REPO / "community" / src_name
    before = _tree_hashes(src_dir)
    t0 = time.perf_counter()
    rec = w.copy_pack(root, str(REPO), src_name, pack_id="复制解析测试域包", category="复制解析测试域",
                      title="复制解析测试域包", at="2026-12-17T00:10:00Z")
    copy_ms = (time.perf_counter() - t0) * 1000
    cf = rec["basis"]["copied_from"]
    assert cf["pack"] == src_name and cf["id"] == src_name and cf["version"] == "1.0.0"
    assert cf["tree_digest"] == w._tree_digest_of(src_dir) == w.canonical_digest(sorted([
        [p.relative_to(src_dir).as_posix(), hashlib.sha256(p.read_bytes()).hexdigest()]
        for p in sorted(src_dir.rglob("*")) if p.is_file()]))
    assert cf["old_category"] == "文档解析与版面理解" and len(cf["old_module_ids"]) == 2
    assert rec["derived_from"]["copied_from"]["tree_digest"] == cf["tree_digest"]
    assert {f["kind"] for f in rec["files"]} == set(w.KINDS)
    alloc = rec["allocation"]
    assert alloc["pack_id"] == "复制解析测试域包" and alloc["category"] == "复制解析测试域"
    assert all(m.startswith("复制解析测试域:M") for m in alloc["module_ids"])
    assert all(p not in ("P37",) for p in alloc["pipeline_ids"])
    assert all(k.startswith("DP") for k in alloc["asset_keys"])
    # 旧 id/前缀/管线/资产键在生成正文中不残留（provenance copied_from / README 复制信息块除外——校验器同口径）
    assert w._residual_issues(rec) == [], w._residual_issues(rec)
    prot = next(f["content"] for f in rec["files"] if f["path"] == "protocol.yaml")
    assert "文档解析与版面理解" not in prot and "P37" not in prot
    # 模块文件名采用新哈希前缀；管线文件名不再带旧管线号
    modnames = [f["path"] for f in rec["files"] if f["kind"] == "module"]
    assert all(n.startswith("modules/Dp") for n in modnames)
    pipef = next(f["path"] for f in rec["files"] if f["kind"] == "pipeline")
    assert "P37" not in pipef
    # 源包只读：字节 sha 没变
    assert _tree_hashes(src_dir) == before
    # 复制草案实跑校验通过；校验后源包仍不变
    v = w.validate_draft(root, str(REPO), rec["id"])
    assert v["state"] == "validated", [(i["source"], i["path"], i["message"][:160]) for i in v["validation"]["issues"]]
    assert _tree_hashes(src_dir) == before
    assert copy_ms < 3000
    # 同参重复制幂等
    again = w.copy_pack(root, str(REPO), src_name, pack_id="复制解析测试域包", category="复制解析测试域",
                        title="复制解析测试域包")
    assert again["id"] == rec["id"] and again["draft_digest"] == rec["draft_digest"]
    # 复制残留负例：手改 README 加入旧 id → validate 报 NF-DPW-011 path=README.md 并拒绝
    rd = next(f for f in v["files"] if f["path"] == "README.md")["content"]
    w.edit_draft(root, str(REPO), rec["id"], file_path="README.md", content=rd + "\n旧源残留：文档解析与版面理解域包\n")
    bad = w.validate_draft(root, str(REPO), rec["id"])
    assert bad["state"] == "invalid"
    res = [i for i in bad["validation"]["issues"] if i["source"] == "copy.residual" and i["code"] == "NF-DPW-011"]
    assert res and res[0]["path"] == "README.md" and "旧 id" in res[0]["message"] and res[0]["fix"]
    # 新 category 等于旧 category → 冲突拒绝；新 pack 已存在 → 冲突 + 候选
    with pytest.raises(w.WizardError) as ei:
        w.copy_pack(root, str(REPO), src_name, pack_id="复制解析测试域包二", category="文档解析与版面理解",
                    title="复制解析测试域包二")
    assert ei.value.code == "NF-DPW-004"
    with pytest.raises(w.WizardError) as ei2:
        w.copy_pack(root, str(REPO), src_name, pack_id="视觉模型域包", category="另一个新测试域",
                    title="另一个新测试域包")
    assert ei2.value.code == "NF-DPW-004" and ei2.value.details["suggestions"]["pack_ids"]


# ------------------------------------------------------------------ S4/S5: V6-14/15/16 链路 + MCP/registry/consent + CLI
def test_workbench_selects_installed_pack_and_enters_v6_15_v6_16_chain(tmp_path):
    root = tmp_path / "data"
    p = {"domain": "链路集成域", "category": "v617-chain-cat", "pack_id": "v617-chain-demo",
         "title": "V617 链路集成域包", "module_prefix": "v617-chain-cat:M", "description": "V6-14/15/16 链路"}
    rec = w.new_draft(str(root), str(REPO), p)
    assert w.validate_draft(str(root), str(REPO), rec["id"])["state"] == "validated"
    inst = w.install_draft(str(root), str(REPO), rec["id"], confirm=True, at="2026-12-17T01:00:00Z")
    assert inst["state"] == "installed"
    view = inst["install"]["local_repo"]
    assert view and Path(view).is_dir()
    # V6-14 catalog/solve：本地视图里可见新包（与 107 源包并列的 junction 视图）
    cat = cw.catalog(view)
    names = [x["name"] for x in cat["packs"]]
    assert "v617-chain-demo" in names and len(names) >= 100, len(names)
    sol = cw.solve(view, selection={"packs": ["v617-chain-demo"], "modules": [], "assets": []})
    assert sol["legal"] is True and sol["result"]["gaps"] == []
    assert set(sol["result"]["union"]["modules"]) >= {"v617-chain-cat:M01", "v617-chain-cat:M02"}
    wb = cw.new_workbench(str(root), view, "V6-17 链路工作台",
                          {"packs": ["v617-chain-demo"], "modules": [], "assets": []},
                          confirm=True, at="2026-12-17T01:01:00Z", nonce="v617chain")
    assert wb["state"] == "solved"
    # V6-15 相容性报告：硬冲突 0；生成→保存→ack soft→ok
    rep = cc.generate_report(str(root), view, wb["id"])
    assert rep["summary"]["hard"] == 0 and rep["state"] in ("warn", "ok")
    saved = cc.save_report(str(root), view, wb["id"], at="2026-12-17T01:02:00Z", actor="v617-tester", confirm=True)
    assert saved["schema"] == "nf-combo-compat/1" and saved["id"].startswith("ccp_")
    cur = saved
    for f in list(saved["findings"]):
        if f["severity"] == "soft":
            cur = cc.ack_finding(str(root), view, saved["id"], f["id"], by="v617-tester",
                                 at="2026-12-17T01:03:00Z", confirm=True)
    assert cur["state"] == "ok" and cur["summary"]["hard"] == 0
    # V6-16 能力快照/依赖锁：recipe.refs.pack 引用已安装包（id/version/tree=install.tree_digest）→ lock.packages 含 pack
    req = {"recipe": {"id": "r_v617_chain", "version": "1.0.0",
                      "refs": {"pack": {"id": "v617-chain-demo", "version": inst["params"]["version"],
                                         "tree": inst["install"]["tree_digest"]}}},
           "plan": {"modules": []}, "used": ["assemble-run"], "at": "2026-12-17T01:04:00Z"}
    rc, env = _run_core("run-lock-build", req)
    assert rc == 0 and env.get("ok") is True, env.get("error")
    lock = env["result"]
    _schema("nf-run-lock").validate(lock)
    pack_rows = [x for x in lock["packages"] if x["kind"] == "pack"]
    assert pack_rows == [{"kind": "pack", "id": "v617-chain-demo", "version": inst["params"]["version"],
                          "digest": inst["install"]["tree_digest"], "tree": inst["install"]["tree_digest"]}]
    assert lock["pack_set_lock"]["packs"][0]["id"] == "v617-chain-demo"
    assert len(lock["lock_digest"]) == 64
    # 源包（107 个 community/*）未被触碰：抽查三个源包的 tree 与 repo git 状态无关（只读快照对比在 copy 测试覆盖）
    assert (REPO / "community" / "视觉模型域包" / "protocol.yaml").is_file()


def test_cli_end_to_end_and_mcp_registry_consent_same_digest(tmp_path, monkeypatch):
    # ---------- CLI：new → show → validate → install(no confirm→3) → install --confirm → list/repo
    root = str(tmp_path / "cli-data")
    rc, js, err = _run_nf_cli("domain-pack", "new", "--domain", "CLI测试域", "--category", "CLI测试域",
                              "--pack-id", "CLI测试域包", "--title", "CLI测试域包", "--root", root,
                              "--repo", str(REPO), "--json")
    assert rc == 0 and js and js["schema"] == "nf-domain-pack-draft/1" and js["state"] == "draft", (rc, js, err)
    did = js["id"]
    rc, shown, _ = _run_nf_cli("domain-pack", "show", did, "--root", root, "--json")
    assert rc == 0 and shown["draft_digest"] == js["draft_digest"]
    rc, bad, _ = _run_nf_cli("domain-pack", "install", did, "--root", root, "--json")
    assert rc == 3 and bad["error"]["code"] == "NF-DPW-007"
    rc, cold, _ = _run_nf_cli("domain-pack", "validate", did, "--root", root, "--json")
    assert rc == 0 and cold["state"] == "validated" and cold["validation"]["ok"] is True, (rc, cold and cold.get("validation"))
    rc, noinst, _ = _run_nf_cli("domain-pack", "install", did, "--root", root, "--confirm", "--root", root, "--json")
    assert rc == 0 and noinst["state"] == "installed"
    rc, lst, _ = _run_nf_cli("domain-pack", "list", "--root", root, "--json")
    assert rc == 0 and lst["schema"] == "nf-domain-pack-list/1" and lst["drafts"][0]["id"] == did
    rc, rep, _ = _run_nf_cli("domain-pack", "repo", "--root", root, "--repo", str(REPO), "--json")
    assert rc == 0 and Path(rep["path"]).is_dir() and rep["packs"] >= 100
    rc, badc, _ = _run_nf_cli("domain-pack", "new", "--domain", "x", "--category", "量化金融",
                              "--pack-id", "量化金融候选包CLI", "--module-prefix", "量化金融:M",
                              "--root", root, "--json")
    assert rc == 3 and badc["error"]["code"] == "NF-DPW-004" and badc["error"]["details"]["conflicts"]
    rc, tpl, _ = _run_nf_cli("domain-pack", "templates", "--json")
    assert rc == 0 and tpl["digest"] == w.list_templates()["digest"]
    # 参数文件 draft 别名
    pf = tmp_path / "params.json"
    pf.write_text(json.dumps(_params("参数文件"), ensure_ascii=False), encoding="utf-8")
    rc, jd, _ = _run_nf_cli("domain-pack", "draft", "--params-file", str(pf), "--root", str(tmp_path / "d2"), "--json")
    assert rc == 0 and jd["params"]["pack_id"] == "测试参数文件域包"
    # ---------- MCP/registry/consent：同一 Python 核心、同一 draft_digest
    from core import mcp_ingress as ing
    from core import mcp_ops
    gate = ing.Ingress({"require_consent_for_effects": True}, side_effects=dict(mcp_ops.SIDE_EFFECTS))
    rt = mcp_ops.OpsRuntime({}, schema_check=None, ingress=gate)

    def call(name, args, meta=None):
        params = {"name": name, "arguments": args}
        if meta:
            params["_meta"] = meta
        return rt.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": params})

    tools = {t["name"]: t for t in rt.handle({"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}})["result"]["tools"]}
    reg = json.loads((REPO / "app" / "capability-registry.json").read_text(encoding="utf-8"))
    reg_by = {e["name"]: e for e in reg["entries"]}
    manifest = {o["name"]: o for o in json.loads((REPO / "app" / "nf-tools.json").read_text(encoding="utf-8"))["ops"]}
    read_names = ["domain-pack-templates", "domain-pack-list", "domain-pack-show", "domain-pack-check"]
    write_names = ["domain-pack-new", "domain-pack-copy", "domain-pack-edit", "domain-pack-validate", "domain-pack-install"]
    for name in read_names + write_names:
        assert name in tools and name in reg_by and name in manifest, name
        if name in read_names:
            assert reg_by[name]["side_effect"] == "none" and manifest[name]["side_effect"] == "none"
            assert reg_by[name]["consent_required"] is False and tools[name]["annotations"]["readOnlyHint"] is True
        else:
            assert reg_by[name]["side_effect"] == "fs_write" and manifest[name]["side_effect"] == "fs_write"
            assert reg_by[name]["consent_required"] is True and tools[name]["annotations"]["readOnlyHint"] is False
            assert reg_by[name]["capability"] in ("edit", "pack")
    assert set(w.PY_OPS) == set(read_names + write_names)
    assert tools["domain-pack-list"]["inputSchema"] == reg_by["domain-pack-list"]["input_schema"]
    # 只读：MCP == Python 核心；nf_op 放行只读
    m1 = call("domain-pack-templates", {})
    assert m1["result"]["structuredContent"] == w.list_templates()
    m2 = call("domain-pack-check", {"params": _params("MCP候选"), "repo": str(REPO), "root": str(tmp_path / "mcp-data")})
    assert m2["result"]["structuredContent"]["ok"] is True
    nop = call("nf_op", {"op": "domain-pack-list", "payload": {"root": root}})
    assert nop["result"]["structuredContent"]["ok"] is True
    assert nop["result"]["structuredContent"]["result"]["count"] == 1
    write_via_nf_op = call("nf_op", {"op": "domain-pack-new", "payload": {"params": _params("MCP")}})
    assert write_via_nf_op["error"]["code"] == -32602 and "side_effect" in write_via_nf_op["error"]["message"]
    # 写：无 consent → 拒；有 consent 无 grant → NF-AUTH-001；有 grant → 成功；与 CLI/核心同 digest
    mroot = str(tmp_path / "mcp-data")
    new_args = {"root": mroot, "repo": str(REPO), "params": _params("M5")}
    denied = call("domain-pack-new", new_args)
    assert denied["error"]["code"] == -32602 and "consent" in denied["error"]["message"]
    assert not Path(mroot).exists()
    monkeypatch.delenv("NF_CAPABILITY_GRANT", raising=False)
    no_grant = call("domain-pack-new", new_args, meta={"consent": True})
    assert no_grant["error"]["code"] == -32602 and "NF-AUTH-001" in no_grant["error"]["message"]
    grant = tmp_path / "grant.json"
    grant.write_text(json.dumps({"schema": "nf-capability-grant/1", "session": "v617-mcp",
                                 "actor": {"kind": "human", "id": "tester"},
                                 "granted": ["edit", "pack"], "denied": []}), encoding="utf-8")
    monkeypatch.setenv("NF_CAPABILITY_GRANT", str(grant))
    ok = call("domain-pack-new", new_args, meta={"consent": True})
    assert "result" in ok, ok
    mrec = ok["result"]["structuredContent"]
    _schema("nf-domain-pack-draft").validate(mrec)
    direct = w.show_draft(mroot, mrec["id"])
    assert direct["draft_digest"] == mrec["draft_digest"]
    rc, cli_show, _ = _run_nf_cli("domain-pack", "show", mrec["id"], "--root", mroot, "--json")
    assert rc == 0 and cli_show["draft_digest"] == mrec["draft_digest"]
    # MCP validate/install（经 consent + grant，同一 input_schema/结果）
    mval = call("domain-pack-validate", {"root": mroot, "repo": str(REPO), "draft_id": mrec["id"]}, meta={"consent": True})
    assert "result" in mval and mval["result"]["structuredContent"]["state"] == "validated", mval
    minst = call("domain-pack-install", {"root": mroot, "repo": str(REPO), "draft_id": mrec["id"], "confirm": True},
                 meta={"consent": True})
    assert "result" in minst and minst["result"]["structuredContent"]["state"] == "installed", minst
    assert minst["result"]["structuredContent"]["draft_digest"] == mrec["draft_digest"]
    # 写 op 的 confirm 门槛：MCP install 无 confirm → 即使 consent+grant 也 NF-DPW-007
    mrec2 = call("domain-pack-new", {"root": mroot, "repo": str(REPO), "params": _params("M6")}, meta={"consent": True})
    did2 = mrec2["result"]["structuredContent"]["id"]
    call("domain-pack-validate", {"root": mroot, "repo": str(REPO), "draft_id": did2}, meta={"consent": True})
    noc = call("domain-pack-install", {"root": mroot, "repo": str(REPO), "draft_id": did2, "confirm": False}, meta={"consent": True})
    assert noc["error"]["code"] == -32602 and "NF-DPW-007" in noc["error"]["message"]


# ------------------------------------------------------------------ S5: 性能 / 路径安全 / 手改状态
def test_performance_budgets_warm(tmp_path):
    root = str(tmp_path / "perf")
    w.scan_namespace(str(REPO), root)  # warmup caches
    w.list_templates()
    t0 = time.perf_counter(); w.scan_namespace(str(REPO), root); scan_ms = (time.perf_counter() - t0) * 1000
    t0 = time.perf_counter(); rec = w.new_draft(root, str(REPO), _params("性能")); new_ms = (time.perf_counter() - t0) * 1000
    rec2 = w.new_draft(root, str(REPO), _params("性能二"))
    t0 = time.perf_counter(); rec2 = w.new_draft(root, str(REPO), _params("性能三")); new2_ms = (time.perf_counter() - t0) * 1000
    t0 = time.perf_counter(); rec = w.validate_draft(root, str(REPO), rec["id"]); val_ms = (time.perf_counter() - t0) * 1000
    t0 = time.perf_counter(); rec = w.validate_draft(root, str(REPO), rec["id"]); val2_ms = (time.perf_counter() - t0) * 1000
    t0 = time.perf_counter(); rec = w.install_draft(root, str(REPO), rec["id"], confirm=True); inst_ms = (time.perf_counter() - t0) * 1000
    print("V6-17 perf ms: namespace_warm=%.1f new_coldish=%.1f new_warm=%.1f validate_coldish=%.1f validate_warm=%.1f install=%.1f"
          % (scan_ms, new_ms, new2_ms, val_ms, val2_ms, inst_ms))
    assert rec["state"] == "installed"
    assert scan_ms <= 200, scan_ms           # 编号冲突查询预算 <=100ms（留 CI 余量 200ms 断言；实测见 §10）
    assert new_ms <= 300 and new2_ms <= 200, (new_ms, new2_ms)
    assert val_ms <= 1000 and val2_ms <= 1000, (val_ms, val2_ms)
    assert inst_ms <= 500, inst_ms


def test_path_safety_missing_kind_and_forged_validation_cannot_install(tmp_path):
    root = str(tmp_path / "data")
    rec = w.new_draft(str(root), str(REPO), _params("安全"))
    path = _draft_file(str(root), rec["id"])
    raw = json.loads(path.read_text(encoding="utf-8"))
    # 1) 路径逃逸：schema 拒绝（load/show 报 NF-DPW-001），无文件被写到 root 之外
    bad = copy.deepcopy(raw)
    bad["files"][0]["path"] = "../../evil.txt"
    path.write_text(json.dumps(bad, ensure_ascii=False), encoding="utf-8")
    with pytest.raises(w.WizardError) as ei:
        w.show_draft(str(root), rec["id"])
    assert ei.value.code == "NF-DPW-001"
    assert not (tmp_path / "evil.txt").exists()
    # 2) 缺类 + 伪造 validation(ok/fresh)：state 由事实推导为 validated 但 install 前结构门拒（NF-DPW-020），零目录/零 catalog
    bad2 = copy.deepcopy(raw)
    bad2["files"] = [f for f in bad2["files"] if f["kind"] != "sample"]
    bad2["draft_digest"] = w.draft_digest_of(bad2["basis"]["template"], bad2["params"],
                                              bad2["allocation"], bad2["files"], None)
    bad2["validation"] = {"ok": True, "evaluated_digest": bad2["draft_digest"],
                          "validated_digest": bad2["draft_digest"], "validated_at": "forged",
                          "validator": "forged", "issues": [], "checks": [{"name": "forged", "ok": True, "issues": 0}]}
    path.write_text(json.dumps(bad2, ensure_ascii=False), encoding="utf-8")
    with pytest.raises(w.WizardError) as ei2:
        w.install_draft(str(root), str(REPO), rec["id"], confirm=True)
    assert ei2.value.code in ("NF-DPW-020", "NF-DPW-015") and "sample" in ei2.value.message
    assert not (w.installed_root(root) / "测试安全域包").exists() and not w.catalog_path(root).exists()
    # 3) 伪造 validation + 缺类也过不了 validate（结构问题+校验器实跑结果为准）
    v = w.validate_draft(str(root), str(REPO), rec["id"])
    assert v["state"] == "invalid" and any(i["code"] == "NF-DPW-020" for i in v["validation"]["issues"])
