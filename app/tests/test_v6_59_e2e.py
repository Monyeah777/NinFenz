"""V6-59 工作区可携带包（nf-workspace-bundle/1）S1–S5 e2e（14 道）。

1 schema/有效+反夹具/错误码/registry/docs/Studio 静态/生成器 --check；
2 单项目导出清单：生产单+做法+可解析 spec/graph+输入+run 目录+锁+历史摘要，不含无关订单/sentinel/无关文件；
3 确定性 zip：同 at/by 同 bundle_id/同 zip 字节、同路径幂等 already=true、异 at 不同 bundle_id、固定 mtime/权限、roundtrip；
4 verify 逐文件 sha256/bytes 与 manifest_digest；改 payload/改 manifest/删 payload/加清单外文件/删 manifest/坏 zip 全部 ok=false+issues，show/import 拒收零写；
5 坏 zip 安全：路径穿越/绝对路径/重名 entry/symlink/嵌套 zip 拒；导入零写；
6 另一空 root 导入 ready：逐文件恢复、zip+回执、verify imported 复核恢复文件、show/list、重复导入 already=true；
7 缺件：缺输入/缺 spec 清楚列在 manifest.missing；导入 status=incomplete、ready_for_continue=false、continuable=false（不冒充 ready）；补件后完整包 ready 并可从该 root 续跑；
8 冲突：目标已有不同内容文件/异内容已存 zip 拒收零写 NF-WSB-021；同内容已存在文件跳过、重复导入幂等；
9 show/list/导入后被改/被删检测 + invalid 列表不静默跳过；
10 权限矩阵/写门：缺 confirm/空 reason/坏请求/未知 order/未知 bundle_id/不覆盖已有异内容输出；读 op 零写 root；
11 导入另一个 root 后真实续跑/重建：既有 V6-39 rebuild verify → identical；既有 V6-40 impact analyze 识别 order/run output affected；
12 registry/MCP 元数据 parity + 写面 edit/consent/readOnly + CLI help/nf-tools；
13 性能：导出+verify+import+verify imported 预算；
14 回归：生成器 --check、surface-matrix 574 op、schema 365、计划 §10 与既有 V6-39/40/42 测试存在。

运行：python -X utf8 -m pytest app/tests/test_v6_59_e2e.py -q
"""
from __future__ import annotations

import copy
import hashlib
import json
import shutil
import subprocess
import sys
import time
import warnings
import zipfile
from pathlib import Path

import jsonschema
import pytest

from conftest import CLI_DIR, REPO, SCHEMA_DIR, run_cli_inprocess as run_cli

sys.path.insert(0, str(CLI_DIR))
from nf_app import core  # noqa: E402

import test_v6_39_e2e as t39  # noqa: E402
import perf_gate

FIX = REPO / "app" / "fixtures" / "workspace-bundle"
PLAN = REPO / ".nf-logs" / "plans" / "2026-12-15_V6-59_PORTABLE_WORKSPACE_BUNDLE_TOP_BENCHMARK.md"
AT = "2026-12-18T10:00:00+08:00"
AT2 = "2026-12-18T10:05:00+08:00"
AT3 = "2026-12-18T10:10:00+08:00"
OID = "po_wsb-0001"
OID2 = "po_other-0002"
BUNDLE_SCHEMAS = ["nf-workspace-bundle", "nf-workspace-bundle-export", "nf-workspace-bundle-import",
                  "nf-workspace-bundle-verify", "nf-workspace-bundle-show", "nf-workspace-bundle-list"]
OPS = ["workspace-bundle-export", "workspace-bundle-import", "workspace-bundle-show", "workspace-bundle-verify", "workspace-bundle-list"]
READ_OPS = ["workspace-bundle-show", "workspace-bundle-verify", "workspace-bundle-list"]
WRITE_OPS = ["workspace-bundle-export", "workspace-bundle-import"]
NEW64 = "f" * 64


# ---------------------------------------------------------------- helpers

def _canon(o) -> bytes:
    return json.dumps(o, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")


def _dg(o) -> str:
    return hashlib.sha256(_canon(o)).hexdigest()


def _sha(b) -> str:
    return hashlib.sha256(b if isinstance(b, (bytes, bytearray)) else str(b).encode("utf-8")).hexdigest()


def _load(p: Path):
    return json.loads(Path(p).read_text(encoding="utf-8"))


def _write(p: Path, obj) -> Path:
    p = Path(p)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")
    return p


def _js(name: str, doc) -> None:
    schema = _load(SCHEMA_DIR / f"{name}.schema.json")
    errs = sorted(jsonschema.Draft202012Validator(schema).iter_errors(doc), key=lambda e: list(e.absolute_path))
    assert errs == [], f"{name} 不合 schema: {[(list(e.absolute_path), e.message) for e in errs][:5]}"


def _ok(op: str, req: dict) -> dict:
    env = core.call(op, req)
    assert env["ok"] is True and env["exit"] == 0, (op, env.get("error"))
    return env["result"]


def _fail(op: str, req: dict, code: str | None = None) -> dict:
    env = core.call(op, req)
    assert env["ok"] is False and env["exit"] != 0 and isinstance(env.get("error"), dict), (op, env)
    e = env["error"]
    assert e.get("code") and e.get("message") and e.get("fix"), (op, e)
    if code is not None:
        assert e["code"] == code, (op, code, e)
    return env


def _cli(*args: str) -> dict:
    env = run_cli("--json", *args).envelope()
    assert env["ok"] is True and env["exit"] == 0, (args, env)
    return env["result"]


def _cli_err(*args: str) -> dict:
    env = run_cli("--json", *args).envelope()
    assert env["ok"] is False and env["exit"] != 0 and env.get("error"), (args, env)
    return env


def _tree(root: Path) -> dict[str, bytes]:
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()}


def _snap(root: Path) -> dict[str, str]:
    return {k: _sha(v) for k, v in _tree(root).items()}


def _read_zip(path: Path) -> dict[str, bytes]:
    with zipfile.ZipFile(path, "r") as z:
        return {n: z.read(n) for n in z.namelist()}


def _zip_names(path: Path) -> list[str]:
    with zipfile.ZipFile(path, "r") as z:
        return z.namelist()


def _write_zip(path: Path, mapping: dict, order: list[str] | None = None) -> None:
    names = order if order is not None else list(mapping)
    path.parent.mkdir(parents=True, exist_ok=True)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as z:
            for n in names:
                z.writestr(n, mapping[n])


def _recipe() -> dict:
    spec = t39._spec()
    graph = {"schema": "nf-pipeline-graph/2", "id": "g-demo", "version": "1.0.0", "title": "demo", "mode": "pro",
             "nodes": [], "edges": [], "weights": {}, "params": {}, "settings": {}}
    recipe = {"schema": "nf-recipe/1", "id": "rcp-demo", "version": "1.0.0", "title": "V6-59 demo recipe", "form": "longform",
              "refs": {"pack": {"id": "nf-forms-golden", "version": "1.0.0", "tree": "1" * 64},
                       "graph": {"id": "g-demo", "digest": t39._digest(graph)},
                       "spec": {"id": "rebuild-demo-spec", "digest": t39._digest(spec)}},
              "output_presets": ["md"]}
    return {"spec": spec, "graph": graph, "recipe": recipe}


def _build_root(tmp_path: Path, tag: str = "root", *, oid: str = OID, save_rebuild: bool = True) -> dict:
    root = tmp_path / tag
    root.mkdir(parents=True, exist_ok=True)
    fx = _recipe()
    (root / "specs").mkdir(exist_ok=True)
    (root / "specs" / "rebuild-demo-spec.json").write_text(json.dumps(fx["spec"], ensure_ascii=False), encoding="utf-8")
    (root / "graphs").mkdir(exist_ok=True)
    (root / "graphs" / "g-demo.json").write_text(json.dumps(fx["graph"], ensure_ascii=False), encoding="utf-8")
    (root / "recipes").mkdir(exist_ok=True)
    (root / "recipes" / "rcp-demo.json").write_text(json.dumps(fx["recipe"], ensure_ascii=False, indent=2), encoding="utf-8")
    brief_b = t39.BRIEF.encode("utf-8")
    notes_b = t39.NOTES.encode("utf-8")
    (root / "brief.txt").write_bytes(brief_b)
    (root / "notes.md").write_bytes(notes_b)
    slots = ["SLT-01", "SLT-02"]
    inputs = [{"slot": slots[0], "uri": "brief.txt", "digest": _sha(brief_b), "kind": "file"},
              {"slot": slots[1], "uri": "notes.md", "digest": _sha(notes_b), "kind": "text"}]
    texts = {slots[0]: t39.BRIEF, slots[1]: t39.NOTES}
    planp = _write(tmp_path / f"{tag}-plan.json", t39._plan(slots))
    specp = _write(tmp_path / f"{tag}-spec.json", fx["spec"])
    inputsp = _write(tmp_path / f"{tag}-inputs.json", texts)
    patch = {"inputs": inputs, "recipe": {"id": "rcp-demo", "version": "1.0.0", "digest": _dg(fx["recipe"])},
             "parameters": {}, "targets": [{"form": "longform", "format": "md", "profile": "default", "required": True}], "gates": []}
    patchp = _write(tmp_path / f"{tag}-patch.json", patch)
    _cli("order", "new", "--root", str(root), "--id", oid, "--title", "V6-59 可携带包演示", "--from", str(patchp), "--at", AT, "--form", "longform")
    _cli("order", "release", oid, "--root", str(root), "--at", AT)
    run = _cli("order", "run", oid, "--root", str(root), "--plan", str(planp), "--spec", str(specp), "--inputs", str(inputsp), "--at", AT)
    assert run["run"]["status"] == "completed", run["run"]
    if save_rebuild:
        env = run_cli("--json", "rebuild", "verify", oid, "--root", str(root), "--at", AT, "--save", "--confirm", "--reason", "v6-59 history sample").envelope()
        assert env["ok"] is True, env
        saved = env["result"].get("saved") or env["result"]
        saved_rep = saved.get("report") or env["result"]
        assert saved_rep.get("verdict") == "identical", saved
    # ---- 无关项目数据（必须不被带进包）
    patch2 = dict(patch)
    patch2["recipe"] = {"id": "rcp-other", "version": "1.0.0", "digest": "9" * 64}
    patch2p = _write(tmp_path / f"{tag}-patch2.json", patch2)
    _cli("order", "new", "--root", str(root), "--id", OID2, "--title", "Other Project", "--from", str(patch2p), "--at", AT, "--form", "longform")
    _write(root / "recipes" / "rcp-other.json", {"schema": "nf-recipe/1", "id": "rcp-other", "version": "1.0.0", "title": "other",
                                                  "form": "other", "refs": {"pack": {"id": "nf-forms-golden", "version": "1.0.0", "tree": "1" * 64},
                                                  "graph": {"id": "g-other", "digest": "2" * 64}, "spec": {"id": "s-other", "digest": "3" * 64}}, "output_presets": ["md"]})
    (root / "secret").mkdir(exist_ok=True)
    (root / "secret" / "other-project-sentinel.txt").write_text("TOP SECRET OTHER PROJECT", encoding="utf-8")
    (root / "unrelated-root-file.txt").write_text("UNRELATED ROOT FILE", encoding="utf-8")
    (root / "runs" / OID2 / "r9").mkdir(parents=True, exist_ok=True)
    (root / "runs" / OID2 / "r9" / "result.md").write_text("other project output", encoding="utf-8")
    (root / "locks" / OID2).mkdir(parents=True, exist_ok=True)
    (root / "locks" / OID2 / "r1.json").write_text('{"other": true}', encoding="utf-8")
    (root / "input-locks" / OID2).mkdir(parents=True, exist_ok=True)
    (root / "input-locks" / OID2 / "head.json").write_text('{"other": true}', encoding="utf-8")
    return {"root": root, "oid": oid, "fx": fx, "brief_b": brief_b, "notes_b": notes_b, "run_dir": Path(run["run_dir"]),
            "brief_sha": _sha(brief_b), "notes_sha": _sha(notes_b)}


def _export(root: Path, oid: str = OID, **kw) -> dict:
    req = {"root": str(root), "order_id": oid, "confirm": True, "reason": "v6-59 e2e export", "by": "tester", "at": AT}
    req.update(kw)
    return _ok("workspace-bundle-export", req)


def _import(root: Path, zip_path: Path, **kw) -> dict:
    req = {"root": str(root), "zip": str(zip_path), "confirm": True, "reason": "v6-59 e2e import", "by": "tester", "at": AT}
    req.update(kw)
    return _ok("workspace-bundle-import", req)


def _zip_path(root: Path, exp: dict) -> Path:
    p = Path(exp["zip_path"])
    return p if p.is_absolute() else root / p


def _manifest(zip_path: Path) -> dict:
    return json.loads(zipfile.ZipFile(zip_path, "r").read("manifest.json"))


# ================================================================== 1

def test_01_schema_fixtures_errors_registry_docs_studio_generators():
    for stem in BUNDLE_SCHEMAS:
        schema = _load(SCHEMA_DIR / f"{stem}.schema.json")
        jsonschema.Draft202012Validator.check_schema(schema)
        valids = list((REPO / "app/fixtures/schema/valid" / stem).glob("*.json"))
        invalids = list((REPO / "app/fixtures/schema/invalid" / stem).glob("*.json"))
        assert valids and len(invalids) >= 2, stem
        for p in valids:
            _js(stem, _load(p))
        for p in invalids:
            assert list(jsonschema.Draft202012Validator(schema).iter_errors(_load(p))), p
    assert len(list(SCHEMA_DIR.glob("*.schema.json"))) == 383
    codes = {c["code"]: c for c in _load(SCHEMA_DIR / "error_codes.json")["codes"]}
    for code in ["NF-WSB-001", "NF-WSB-002", "NF-WSB-003", "NF-WSB-004", "NF-WSB-005", "NF-WSB-006", "NF-WSB-007",
                 "NF-WSB-010", "NF-WSB-011", "NF-WSB-012", "NF-WSB-013", "NF-WSB-014", "NF-WSB-015", "NF-WSB-016",
                 "NF-WSB-017", "NF-WSB-018", "NF-WSB-019", "NF-WSB-020", "NF-WSB-021", "NF-WSB-022", "NF-WSB-023",
                 "NF-WSB-024", "NF-WSB-025", "NF-WSB-026"]:
        assert code in codes, code
        assert codes[code]["message"] and codes[code]["fix"], code
    # fixtures README + manifest valid sample semantics
    assert (FIX / "README.md").is_file()
    man = _load(REPO / "app/fixtures/schema/valid/nf-workspace-bundle/valid.json")
    assert man["schema"] == "nf-workspace-bundle/1"
    body = {k: v for k, v in man.items() if k not in ("manifest_digest", "bundle_id")}
    assert _dg(body) == man["manifest_digest"] and man["bundle_id"] == "wsb_" + man["manifest_digest"][:16]
    reg = _load(REPO / "app/capability-registry.json")
    by = {e["name"]: e for e in reg["entries"]}
    for op in OPS:
        assert op in by and by[op]["surfaces"]["cli"] and by[op]["surfaces"]["mcp"], op
    for op in READ_OPS:
        assert by[op]["annotations"]["readOnlyHint"] is True and by[op]["side_effect"] == "none", op
        assert by[op]["consent_required"] is False and by[op]["capability"] is None, op
    for op in WRITE_OPS:
        assert by[op]["annotations"]["readOnlyHint"] is False and by[op]["side_effect"] == "fs_write", op
        assert by[op]["consent_required"] is True and by[op]["capability"] == "edit", op
    cli_doc = (REPO / "app/docs/CLI.md").read_text(encoding="utf-8")
    assert "## 55. `nf workspace-bundle` 子命令" in cli_doc and "nf-workspace-bundle/1" in cli_doc
    for tok in ("workspace-bundle-export", "workspace-bundle-import", "workspace-bundle-verify", "workspace-bundle-show", "workspace-bundle-list", "NF-WSB-021", "NF-WSB-014", "missing"):
        assert tok in cli_doc, tok
    contract = (REPO / "app/docs/CONTRACT.md").read_text(encoding="utf-8")
    assert "## 5.68 V6-59 工作区可携带包" in contract
    for tok in ("nf-workspace-bundle/1", "manifest_digest", "root_path", "NF-WSB-", "missing", "ready_for_continue"):
        assert tok in contract, tok
    win = REPO / "app" / "windows" / "src"
    svc = (win / "NFStudio.App.Core" / "WorkspaceBundleService.cs").read_text(encoding="utf-8")
    for op in OPS:
        assert f'Call("{op}"' in svc, op
    page = (win / "NFStudio.App" / "Pages" / "WorkspaceBundlePage.xaml").read_text(encoding="utf-8")
    pagecs = (win / "NFStudio.App" / "Pages" / "WorkspaceBundlePage.xaml.cs").read_text(encoding="utf-8")
    for tok in ("工作区可携带包", "AutomationProperties.LiveSetting", "AccessKey=", "MissingList", "BundleList", "ContinueText", "OnExport", "OnImport", "OnVerify", "OnList"):
        assert tok in page or tok in pagecs, tok
    for tok in ("ready_for_continue", "缺件", "incomplete", "workspace-bundle-export"):
        assert tok in page or tok in pagecs, tok
    assert "WorkspaceBundleService? WorkspaceBundles" in (win / "NFStudio.App" / "AppServices.cs").read_text(encoding="utf-8")
    assert "OnWorkspaceBundle" in (win / "NFStudio.App" / "MainWindow.xaml.cs").read_text(encoding="utf-8")
    assert 'x:Name="WorkspaceBundleNav"' in (win / "NFStudio.App" / "MainWindow.xaml").read_text(encoding="utf-8")
    for script in ("scripts/nf_tools.py", "scripts/nf_capabilities.py", "scripts/agent_tools.py", "scripts/nf_surface_matrix.py"):
        p = subprocess.run([sys.executable, "-X", "utf8", str(REPO / script), "--check"], cwd=str(REPO), capture_output=True, text=True, encoding="utf-8")
        assert p.returncode == 0, script + " --check 红：" + p.stdout + p.stderr
    p = subprocess.run([sys.executable, "-X", "utf8", str(REPO / "app/scripts/app_ops.py"), "--check"], cwd=str(REPO), capture_output=True, text=True, encoding="utf-8")
    assert p.returncode == 0, p.stdout + p.stderr
    env = run_cli("surface-matrix", "verify", "--json").envelope()
    assert env["ok"] is True and env["result"]["ops_total"] == 873


# ================================================================== 2

def test_02_export_inventory_roles_history_and_no_unrelated(tmp_path: Path):
    d = _build_root(tmp_path)
    root = d["root"]
    exp = _export(root)
    _js("nf-workspace-bundle-export", exp)
    assert exp["complete"] is True and exp["ready_for_continue"] is True and exp["missing_count"] == 0 and exp["missing"] == []
    assert exp["external_ref_count"] >= 1
    assert exp["project"]["id"] == "prj-wsb-0001" and exp["project"]["name"] == "V6-59 可携带包演示"
    zpath = _zip_path(root, exp)
    assert zpath.is_file()
    names = _zip_names(zpath)
    assert names[0] == "manifest.json"
    man = _manifest(zpath)
    _js("nf-workspace-bundle", man)
    assert man["schema"] == "nf-workspace-bundle/1"
    assert man["bundle_id"] == exp["bundle_id"] == "wsb_" + man["manifest_digest"][:16]
    body = {k: v for k, v in man.items() if k not in ("manifest_digest", "bundle_id")}
    assert _dg(body) == man["manifest_digest"] == exp["manifest_digest"]
    order_doc = _load(root / "orders" / f"{OID}.json")
    assert man["order"]["id"] == OID and man["order"]["digest"] == _dg(order_doc)
    assert man["orders"] == [man["order"]]
    assert man["project_scope"]["kind"] == "production_order_closure"
    assert man["project_scope"]["root_order_id"] == OID and man["project_scope"]["included_order_ids"] == [OID]
    roles = man["included_roles"]
    assert roles["production_order"] == 1 and roles["recipes"] >= 1 and roles["inputs"] >= 2 and roles["runs"] >= 1
    assert roles["locks"] >= 2 and roles["history"] >= 4 and roles["specs"] >= 1 and roles["graphs"] >= 1
    rps = {f["root_path"]: f for f in man["files"]}
    assert f"orders/{OID}.json" in rps and rps[f"orders/{OID}.json"]["role"] == "production_order"
    assert "recipes/rcp-demo.json" in rps and rps["recipes/rcp-demo.json"]["role"] == "recipe"
    assert "specs/rebuild-demo-spec.json" in rps and "graphs/g-demo.json" in rps
    assert "brief.txt" in rps and rps["brief.txt"]["role"] == "input"
    assert any(k.startswith(f"inputs/workspace-bundle/{OID}/") and f["role"] == "input" for k, f in rps.items())
    assert any(k.endswith("/input-lock.json") and f["role"] == "lock" for k, f in rps.items())
    assert any(k.endswith("/lock.json") and f["role"] == "lock" for k, f in rps.items())
    assert any(k.endswith("/provenance.json") for k in rps) and any(k.endswith("/rebuild-source/inputs.json") for k in rps)
    assert any(k.startswith("runs/") and k.endswith("/result.md") for k in rps)
    hist = man["history_summary"]
    assert hist["order_history_events"] >= 3 and hist["last_action"] == "run_recorded"
    assert len(hist["runs"]) == 1 and hist["runs"][0]["status"] == "completed"
    assert hist["runs"][0]["result_digest"] and hist["runs"][0]["run_json_digest"] and hist["runs"][0]["run_dir"].startswith("runs/")
    assert hist["input_locks"] >= 1 and hist["run_locks"] >= 1 and hist["rebuild_reports"] >= 1
    hb = {k: v for k, v in hist.items() if k != "summary_digest"}
    assert _dg(hb) == hist["summary_digest"]
    assert any(f["role"] == "history" and f["root_path"].startswith("rebuild-reports/") for f in man["files"])
    # dependencies: pack external（不复制安装态域包）；input included；missing 为空
    assert any(dep["kind"] == "pack" and dep["status"] == "external" for dep in man["dependencies"])
    assert any(dep["kind"] == "input" and dep["status"] == "included" for dep in man["dependencies"])
    assert man["missing"] == [] and man["policy"]["unrelated_data"] == "excluded" and man["policy"]["tamper"] == "fail_closed"
    assert man["scope_limits"]
    # 逐文件 sha/bytes + zip 清单完全一致
    assert set(names) == {"manifest.json"} | {f["path"] for f in man["files"]}
    entries = _read_zip(zpath)
    for f in man["files"]:
        assert f["path"] == "payload/" + f["root_path"]
        data = entries[f["path"]]
        assert len(data) == f["bytes"] and _sha(data) == f["digest"], f["path"]
        if (root / f["root_path"]).is_file():
            assert data == (root / f["root_path"]).read_bytes(), f["root_path"]
        else:
            # 文本输入快照来自 run 的 rebuild-source/inputs.json；源 root 不存在此恢复落点，导入后按 manifest 字节恢复
            assert f["root_path"].startswith(f"inputs/workspace-bundle/{OID}/")
    # 不带无关项目/无关文件
    forbidden = ("po_other", "rcp-other", "other-project-sentinel", "unrelated-root-file", "secret/", "runs/po_other")
    joined = "\n".join(names) + "\n" + "\n".join(f["root_path"] for f in man["files"]) + "\n" + json.dumps(man, ensure_ascii=False)
    for tok in forbidden:
        assert tok not in joined, tok
    assert OID2 not in names


# ================================================================== 3

def test_03_deterministic_zip_idempotent_roundtrip(tmp_path: Path):
    d = _build_root(tmp_path)
    root = d["root"]
    outa = tmp_path / "a.zip"
    outb = tmp_path / "b.zip"
    a1 = _export(root, out=str(outa))
    a2 = _export(root, out=str(outa))
    b = _export(root, out=str(outb))
    assert a1["already"] is False and a2["already"] is True and b["already"] is False
    assert a1["bundle_id"] == a2["bundle_id"] == b["bundle_id"] and a1["manifest_digest"] == b["manifest_digest"]
    assert a1["zip_sha256"] == a2["zip_sha256"] == b["zip_sha256"] and outa.read_bytes() == outb.read_bytes()
    # 默认路径重复导出幂等
    h1 = _export(root)
    h2 = _export(root)
    assert h1["already"] is False and h2["already"] is True and h1["zip_sha256"] == h2["zip_sha256"]
    # 不同 at → 不同 manifest_digest/bundle_id/zip 字节（bundle_id 进 zip 的 manifest，内容确实不同）
    c = _export(root, at=AT2)
    assert c["bundle_id"] != h1["bundle_id"] and c["manifest_digest"] != h1["manifest_digest"]
    assert c["zip_sha256"] != h1["zip_sha256"]
    d2 = _export(root, at=AT2)
    assert d2["already"] is True and d2["bundle_id"] == c["bundle_id"] and d2["zip_sha256"] == c["zip_sha256"]
    # 显式 project_id/project_name 生效且进入 digest
    p = _export(root, project_id="my-project", project_name="My Project", out=str(tmp_path / "p.zip"))
    assert p["project"] == {"id": "my-project", "name": "My Project"} and p["bundle_id"] != h1["bundle_id"]
    assert _manifest(tmp_path / "p.zip")["project"] == p["project"]
    # roundtrip：zip 条目按 path 排序，manifest 第一；mtime 固定 1980-01-01；权限 0644；无 extra
    z = zipfile.ZipFile(outa)
    infos = z.infolist()
    assert infos[0].filename == "manifest.json"
    assert [i.filename for i in infos[1:]] == sorted(i.filename for i in infos[1:])
    for i in infos:
        assert i.date_time == (1980, 1, 1, 0, 0, 0), i.filename
        assert (i.external_attr >> 16) & 0o777 == 0o644, (i.filename, oct(i.external_attr >> 16))
        assert i.extra == b"", i.filename
    # CLI parity：同 at/by/out 结果与核心同 bundle_id/zip_sha256/manifest_digest
    out3 = tmp_path / "cli.zip"
    c3 = _cli("workspace-bundle", "--root", str(root), "export", OID, "--out", str(out3), "--confirm", "--reason", "v6-59 e2e export", "--by", "tester", "--at", AT)
    _js("nf-workspace-bundle-export", c3)
    assert c3["bundle_id"] == a1["bundle_id"] and c3["zip_sha256"] == a1["zip_sha256"] and c3["manifest_digest"] == a1["manifest_digest"]
    assert out3.read_bytes() == outa.read_bytes()


# ================================================================== 4

def test_04_verify_and_tamper_fail_closed(tmp_path: Path):
    d = _build_root(tmp_path)
    root = d["root"]
    exp = _export(root)
    zpath = _zip_path(root, exp)
    ver = _ok("workspace-bundle-verify", {"zip": str(zpath)})
    _js("nf-workspace-bundle-verify", ver)
    assert ver["ok"] is True and ver["source"] == "zip" and ver["files_checked"] == exp["file_count"]
    assert ver["restored_files_checked"] == 0 and ver["restored_ok"] is True and ver["missing"] == []
    assert ver["complete"] is True and ver["ready_for_continue"] is True and ver["issues"] == []
    assert ver["manifest_digest"] == ver["recomputed_manifest_digest"] == exp["manifest_digest"]
    vb = {k: v for k, v in ver.items() if k != "verify_digest"}
    assert _dg(vb) == ver["verify_digest"]
    base = _read_zip(zpath)
    man = json.loads(base["manifest.json"])

    def _verify_bad(zp: Path) -> dict:
        v = _ok("workspace-bundle-verify", {"zip": str(zp)})
        _js("nf-workspace-bundle-verify", v)
        assert v["ok"] is False and v["ready_for_continue"] is False and v["issues"], v
        vb = {k: x for k, x in v.items() if k != "verify_digest"}
        assert _dg(vb) == v["verify_digest"]
        return v

    def _import_reject(zp: Path, target: Path, code: str) -> dict:
        target.mkdir(parents=True, exist_ok=True)
        before = _tree(target)
        env = _fail("workspace-bundle-import", {"root": str(target), "zip": str(zp), "confirm": True, "reason": "tamper", "by": "tester", "at": AT})
        assert env["error"]["code"] == code, env["error"]
        assert _tree(target) == before, "拒收必须零写"
        return env

    # (a) 改 payload 字节 → NF-WSB-014；verify ok=false 仍 exit 0（CLI）；show/import 拒
    m = dict(base); m["payload/brief.txt"] = base["payload/brief.txt"] + b"TAMPER"
    z1 = tmp_path / "tamper_payload.zip"; _write_zip(z1, m)
    v = _verify_bad(z1); assert any(i["code"] == "NF-WSB-014" for i in v["issues"])
    _fail("workspace-bundle-show", {"zip": str(z1)}, "NF-WSB-014")
    _import_reject(z1, tmp_path / "t1", "NF-WSB-014")
    env = run_cli("--json", "workspace-bundle", "verify", "--zip", str(z1)).envelope()
    assert env["exit"] == 0 and env["ok"] is True and env["result"]["ok"] is False
    # (b) 改 manifest 不改 digest → NF-WSB-013
    m = json.loads(base["manifest.json"]); m["by"] = "evil"
    m2 = dict(base); m2["manifest.json"] = _canon(m)
    z2 = tmp_path / "tamper_manifest.zip"; _write_zip(z2, m2)
    v = _verify_bad(z2); assert any(i["code"] == "NF-WSB-013" for i in v["issues"])
    _fail("workspace-bundle-show", {"zip": str(z2)}, "NF-WSB-013")
    _import_reject(z2, tmp_path / "t2", "NF-WSB-013")
    # (c) 删 payload → NF-WSB-019（manifest 列了但 zip 没有）
    m = dict(base); del m["payload/brief.txt"]
    z3 = tmp_path / "missing_payload.zip"; _write_zip(z3, m)
    v = _verify_bad(z3); assert any(i["code"] == "NF-WSB-019" for i in v["issues"])
    _import_reject(z3, tmp_path / "t3", "NF-WSB-019")
    # (d) 多出清单外文件 → NF-WSB-016
    m = dict(base); m["payload/secret-other.txt"] = b"unrelated"
    z4 = tmp_path / "extra.zip"; _write_zip(z4, m)
    v = _verify_bad(z4); assert any(i["code"] == "NF-WSB-016" for i in v["issues"])
    _import_reject(z4, tmp_path / "t4", "NF-WSB-016")
    # (e) 缺 manifest.json → NF-WSB-011
    m = dict(base); del m["manifest.json"]
    z5 = tmp_path / "no_manifest.zip"; _write_zip(z5, m)
    v = _verify_bad(z5); assert any(i["code"] == "NF-WSB-011" for i in v["issues"])
    _import_reject(z5, tmp_path / "t5", "NF-WSB-011")
    # (f) 坏 zip → NF-WSB-010
    z6 = tmp_path / "not_a_zip.zip"; z6.write_bytes(b"this is not a zip file")
    v = _verify_bad(z6); assert any(i["code"] == "NF-WSB-010" for i in v["issues"])
    _fail("workspace-bundle-show", {"zip": str(z6)}, "NF-WSB-010")
    _import_reject(z6, tmp_path / "t6", "NF-WSB-010")
    # 原包与源 root 未被改动
    assert _sha(zpath.read_bytes()) == exp["zip_sha256"]
    assert _ok("workspace-bundle-verify", {"zip": str(zpath)})["ok"] is True


# ================================================================== 5

def test_05_zip_security_traversal_dupe_symlink_nested(tmp_path: Path):
    d = _build_root(tmp_path)
    root = d["root"]
    exp = _export(root)
    zpath = _zip_path(root, exp)
    base = _read_zip(zpath)

    def _expect(zp: Path, code: str):
        v = _ok("workspace-bundle-verify", {"zip": str(zp)})
        _js("nf-workspace-bundle-verify", v)
        assert v["ok"] is False and any(i["code"] == code for i in v["issues"]), (code, v["issues"][:3])
        target = tmp_path / ("sec_" + zp.stem)
        target.mkdir()
        env = _fail("workspace-bundle-import", {"root": str(target), "zip": str(zp), "confirm": True, "reason": "bad zip", "at": AT})
        assert env["error"]["code"] == code, env["error"]
        assert _tree(target) == {}, "坏 zip 拒收必须零写"

    # path traversal
    m = dict(base); m["../evil.txt"] = b"escape"
    p = tmp_path / "trav.zip"; _write_zip(p, m); _expect(p, "NF-WSB-015")
    # absolute path
    m = dict(base); m["/abs-evil.txt"] = b"escape"
    p = tmp_path / "abs.zip"; _write_zip(p, m); _expect(p, "NF-WSB-015")
    # duplicate entry (raw zip with same name twice)
    p = tmp_path / "dupe.zip"
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        with zipfile.ZipFile(p, "w", compression=zipfile.ZIP_DEFLATED) as z:
            for n in list(base):
                z.writestr(n, base[n])
            z.writestr("payload/brief.txt", b"dupe")
    _expect(p, "NF-WSB-017")
    # symlink entry
    p = tmp_path / "symlink.zip"
    with zipfile.ZipFile(p, "w", compression=zipfile.ZIP_DEFLATED) as z:
        for n in list(base):
            z.writestr(n, base[n])
        info = zipfile.ZipInfo("payload/link")
        info.create_system = 3
        info.external_attr = (0o120777 << 16)
        z.writestr(info, "brief.txt")
    _expect(p, "NF-WSB-015")
    # nested zip entry
    m = dict(base); m["payload/nested.bin"] = b"PK\x03\x04" + b"\x00" * 26
    p = tmp_path / "nested.zip"; _write_zip(p, m); _expect(p, "NF-WSB-018")


# ================================================================== 6

def test_06_import_other_root_ready_verify_show_list_idempotent(tmp_path: Path):
    d = _build_root(tmp_path)
    root = d["root"]
    exp = _export(root)
    zpath = _zip_path(root, exp)
    man = _manifest(zpath)
    fresh = tmp_path / "fresh-root"
    fresh.mkdir()
    imp = _cli("workspace-bundle", "--root", str(fresh), "import", str(zpath), "--confirm", "--reason", "e2e import other root", "--by", "tester", "--at", AT)
    _js("nf-workspace-bundle-import", imp)
    assert imp["accepted"] is True and imp["already"] is False and imp["status"] == "ready"
    assert imp["complete"] is True and imp["ready_for_continue"] is True and imp["continuable"] is True
    assert imp["missing"] == [] and imp["missing_count"] == 0 and imp["conflicts"] == []
    assert imp["files_total"] == len(man["files"]) == exp["file_count"]
    assert imp["files_written"] == imp["files_total"] and imp["files_already"] == 0 and imp["files_restored"] == imp["files_total"]
    assert imp["order"]["id"] == OID and imp["bundle_id"] == exp["bundle_id"] and imp["manifest_digest"] == exp["manifest_digest"]
    ib = {k: v for k, v in imp.items() if k != "import_digest"}
    assert _dg(ib) == imp["import_digest"]
    for f in man["files"]:
        target = fresh / f["root_path"]
        assert target.is_file(), f["root_path"]
        data = target.read_bytes()
        assert len(data) == f["bytes"] and _sha(data) == f["digest"], f["root_path"]
        if (root / f["root_path"]).is_file():
            assert data == (root / f["root_path"]).read_bytes(), f["root_path"]
        else:
            assert f["root_path"].startswith(f"inputs/workspace-bundle/{OID}/")
            assert data == t39.NOTES.encode("utf-8")
    assert (fresh / "workspace-bundles" / f"{exp['bundle_id']}.zip").read_bytes() == zpath.read_bytes()
    rec = fresh / imp["receipt_path"]
    assert rec.is_file() and _load(rec)["import_digest"] == imp["import_digest"]
    # verify imported：复核恢复后的文件
    ver = _ok("workspace-bundle-verify", {"root": str(fresh), "bundle_id": exp["bundle_id"]})
    _js("nf-workspace-bundle-verify", ver)
    assert ver["ok"] is True and ver["source"] == "imported" and ver["restored_ok"] is True
    assert ver["files_checked"] == imp["files_total"] and ver["restored_files_checked"] == imp["files_total"]
    assert ver["complete"] is True and ver["ready_for_continue"] is True and ver["issues"] == []
    # show imported
    sh = _ok("workspace-bundle-show", {"root": str(fresh), "bundle_id": exp["bundle_id"]})
    _js("nf-workspace-bundle-show", sh)
    assert sh["source"] == "imported" and sh["import_status"] == "ready" and sh["manifest"] == man
    assert sh["summary"]["manifest_digest"] == exp["manifest_digest"] and sh["summary"]["ready_for_continue"] is True
    assert sh["summary"]["file_count"] == len(man["files"]) and sh["summary"]["dependencies_count"] == len(man["dependencies"])
    # list imported
    lst = _ok("workspace-bundle-list", {"root": str(fresh)})
    _js("nf-workspace-bundle-list", lst)
    assert lst["count"] == 1 and lst["invalid"] == [] and lst["bundles"][0]["bundle_id"] == exp["bundle_id"]
    b0 = lst["bundles"][0]
    assert b0["imported"] is True and b0["import_status"] == "ready" and b0["ready_for_continue"] is True and b0["project_id"] == "prj-wsb-0001"
    # 重复导入同内容：already=true、不重写、文件不变
    before = _snap(fresh)
    imp2 = _import(fresh, zpath, at=AT2)
    assert imp2["already"] is True and imp2["status"] == "ready" and imp2["files_written"] == 0
    assert imp2["files_already"] == imp2["files_total"] == len(man["files"])
    # 回执不因重复导入（同内容）而异内容覆盖
    assert rec.is_file() and _load(rec)["import_digest"] == imp["import_digest"]
    after = _snap(fresh)
    assert after == before
    # CLI verify/show/list 只读同样一致
    cv = _cli("workspace-bundle", "verify", "--root", str(fresh), "--bundle-id", exp["bundle_id"])
    assert cv["ok"] is True and cv["verify_digest"] == ver["verify_digest"]
    cl = _cli("workspace-bundle", "--root", str(fresh), "list")
    assert cl["count"] == 1 and cl["list_digest"] == lst["list_digest"]


# ================================================================== 7

def test_07_missing_dependencies_incomplete_not_ready_then_complete_continues(tmp_path: Path):
    d = _build_root(tmp_path, "src")
    root = d["root"]
    brief = (root / "brief.txt").read_bytes(); spec = (root / "specs" / "rebuild-demo-spec.json").read_bytes()
    (root / "brief.txt").unlink(); (root / "specs" / "rebuild-demo-spec.json").unlink()
    exp = _export(root)
    _js("nf-workspace-bundle-export", exp)
    assert exp["complete"] is False and exp["ready_for_continue"] is False and exp["missing_count"] >= 2
    kinds = {(m["kind"], m["reason"]) for m in exp["missing"]}
    assert ("input", "input_not_found") in kinds and ("spec", "artifact_not_found_in_project_store") in kinds
    zpath = _zip_path(root, exp); man = _manifest(zpath)
    _js("nf-workspace-bundle", man)
    assert man["missing"] == exp["missing"] and len(man["missing"]) == exp["missing_count"]
    for m in man["missing"]:
        assert m["needed_by"] and m["reason"]
        assert "expected_digest" in m and "actual_digest" in m and "ref" in m and "slot" in m and "path" in m
    # 导入缺件包：可恢复已有文件，但 status=incomplete / 不 ready / 不 continuable
    miss = tmp_path / "miss-root"; miss.mkdir()
    imp = _import(miss, zpath)
    _js("nf-workspace-bundle-import", imp)
    assert imp["accepted"] is True and imp["status"] == "incomplete" and imp["complete"] is False
    assert imp["ready_for_continue"] is False and imp["continuable"] is False
    assert imp["missing_count"] == exp["missing_count"] and imp["missing"] == exp["missing"]
    assert imp["files_written"] == imp["files_total"] == len(man["files"])
    assert (miss / f"orders/{OID}.json").is_file() and not (miss / "brief.txt").exists()
    ver = _ok("workspace-bundle-verify", {"root": str(miss), "bundle_id": exp["bundle_id"]})
    assert ver["ok"] is True and ver["restored_ok"] is True and ver["complete"] is False and ver["ready_for_continue"] is False
    assert len(ver["missing"]) == exp["missing_count"]
    sh = _ok("workspace-bundle-show", {"root": str(miss), "bundle_id": exp["bundle_id"]})
    assert sh["import_status"] == "incomplete" and sh["summary"]["complete"] is False and sh["summary"]["ready_for_continue"] is False
    lst = _ok("workspace-bundle-list", {"root": str(miss)})
    assert lst["bundles"][0]["imported"] is True and lst["bundles"][0]["import_status"] == "incomplete" and lst["bundles"][0]["ready_for_continue"] is False
    # CLI 人读输出必须明确未就绪
    miss2 = tmp_path / "miss-root-cli"; miss2.mkdir()
    proc = run_cli("workspace-bundle", "--root", str(miss2), "import", str(zpath), "--confirm", "--reason", "incomplete human output")
    assert proc.returncode == 0
    assert "status=incomplete" in proc.stdout and "未就绪" in proc.stdout and "ready_for_continue=False" in proc.stdout
    # 缺件不冒充可续跑：导入后的 root 直接 rebuild verify 不应 identical（缺 spec/输入）
    env = run_cli("--json", "rebuild", "verify", OID, "--root", str(miss), "--at", AT).envelope()
    assert not (env["ok"] and (env.get("result") or {}).get("verdict") == "identical"), env.get("result", {}).get("verdict") if env.get("result") else env.get("error")
    # 补件后重新导出 → 完整包
    (root / "brief.txt").write_bytes(brief); (root / "specs" / "rebuild-demo-spec.json").write_bytes(spec)
    exp2 = _export(root, at=AT2)
    assert exp2["complete"] is True and exp2["ready_for_continue"] is True and exp2["missing"] == []
    assert exp2["bundle_id"] != exp["bundle_id"]
    z2 = _zip_path(root, exp2)
    # 在缺件 root 上导入完整包：已有同内容跳过、缺的补上 → ready
    imp2 = _import(miss, z2, at=AT3)
    assert imp2["status"] == "ready" and imp2["ready_for_continue"] is True and imp2["continuable"] is True and imp2["missing"] == []
    assert imp2["files_already"] >= len(man["files"]) - 1 and imp2["files_written"] >= 1
    ver2 = _ok("workspace-bundle-verify", {"root": str(miss), "bundle_id": exp2["bundle_id"]})
    assert ver2["ok"] is True and ver2["restored_ok"] is True and ver2["complete"] is True and ver2["ready_for_continue"] is True
    # 从恢复后的 root 继续：rebuild verify identical
    env2 = run_cli("--json", "rebuild", "verify", OID, "--root", str(miss), "--at", AT3).envelope()
    assert env2["ok"] is True and env2["result"]["verdict"] == "identical", env2.get("error")


# ================================================================== 8

def test_08_conflict_rejected_zero_write_and_same_content_skipped(tmp_path: Path):
    d = _build_root(tmp_path)
    root = d["root"]; exp = _export(root); zpath = _zip_path(root, exp); man = _manifest(zpath)
    # 目标 root 已有不同内容文件 → NF-WSB-021 零写
    conflict = tmp_path / "conflict-root"; conflict.mkdir()
    (conflict / "brief.txt").write_bytes(b"OTHER PROJECT CONTENT - MUST NOT BE OVERWRITTEN")
    (conflict / "mine.txt").write_text("keep me", encoding="utf-8")
    before = _tree(conflict)
    env = _fail("workspace-bundle-import", {"root": str(conflict), "zip": str(zpath), "confirm": True, "reason": "conflict", "at": AT}, "NF-WSB-021")
    assert "brief.txt" in env["error"]["message"] and env["error"].get("fix")
    assert _tree(conflict) == before, "冲突拒收必须零写（不得覆盖原文件/不得恢复其它文件）"
    assert (conflict / "brief.txt").read_bytes() == b"OTHER PROJECT CONTENT - MUST NOT BE OVERWRITTEN"
    assert not (conflict / "orders").exists() and not (conflict / "workspace-bundles").exists()
    # 已存 zip 异内容同样冲突拒收零写
    zconf = tmp_path / "zipconf-root"; (zconf / "workspace-bundles").mkdir(parents=True)
    (zconf / "workspace-bundles" / f"{exp['bundle_id']}.zip").write_bytes(b"different bytes")
    before = _tree(zconf)
    env = _fail("workspace-bundle-import", {"root": str(zconf), "zip": str(zpath), "confirm": True, "reason": "zip conflict", "at": AT}, "NF-WSB-021")
    assert _tree(zconf) == before and not (zconf / "orders").exists()
    # 目标已有同内容的部分文件 → 跳过并补齐其余 → ready；重复导入幂等
    partial = tmp_path / "partial-root"; (partial / "orders").mkdir(parents=True)
    (partial / "orders" / f"{OID}.json").write_bytes((root / "orders" / f"{OID}.json").read_bytes())
    (partial / "brief.txt").write_bytes((root / "brief.txt").read_bytes())
    imp = _import(partial, zpath)
    assert imp["status"] == "ready" and imp["files_already"] == 2 and imp["files_written"] == imp["files_total"] - 2
    assert (partial / "orders" / f"{OID}.json").read_bytes() == (root / "orders" / f"{OID}.json").read_bytes()
    before = _snap(partial)
    imp2 = _import(partial, zpath, at=AT2)
    assert imp2["already"] is True and imp2["files_written"] == 0 and imp2["files_already"] == imp2["files_total"] == len(man["files"])
    assert _snap(partial) == before


# ================================================================== 9

def test_09_show_list_and_imported_tamper_missing_detection(tmp_path: Path):
    d = _build_root(tmp_path)
    root = d["root"]; exp = _export(root); zpath = _zip_path(root, exp); man = _manifest(zpath)
    sh = _ok("workspace-bundle-show", {"zip": str(zpath)})
    _js("nf-workspace-bundle-show", sh)
    assert sh["source"] == "zip" and sh["bundle_id"] == exp["bundle_id"] and sh["manifest"] == man
    assert sh["summary"]["order_id"] == OID and sh["summary"]["file_count"] == len(man["files"])
    assert sh["import_status"] is None
    sb = {k: v for k, v in sh.items() if k != "show_digest"}
    assert _dg(sb) == sh["show_digest"]
    # 选择器校验
    for op in ("workspace-bundle-verify", "workspace-bundle-show"):
        _fail(op, {}, "NF-WSB-001")
        _fail(op, {"zip": str(zpath), "bundle_id": exp["bundle_id"]}, "NF-WSB-001")
        _fail(op, {"root": str(root), "bundle_id": "wsb_0000000000000000"}, "NF-WSB-025")
        _fail(op, {"root": str(root), "bundle_id": "wsb_nothex"}, "NF-WSB-001")
    _fail("workspace-bundle-verify", {"zip": str(tmp_path / "nope.zip")}, "NF-WSB-010")
    _fail("workspace-bundle-show", {"root": str(root), "bundle_id": "wsb_" + "0" * 16}, "NF-WSB-025")
    # source root 的 list：包已导出但未导入
    lst = _ok("workspace-bundle-list", {"root": str(root)})
    _js("nf-workspace-bundle-list", lst)
    assert lst["count"] == 1 and lst["invalid"] == [] and lst["bundles"][0]["imported"] is False and lst["bundles"][0]["import_status"] is None
    lb = {k: v for k, v in lst.items() if k != "list_digest"}
    assert _dg(lb) == lst["list_digest"]
    # 导入另一 root，然后篡改恢复后的文件
    fresh = tmp_path / "fresh"; fresh.mkdir()
    _import(fresh, zpath)
    order_p = fresh / "orders" / f"{OID}.json"
    orig = order_p.read_bytes()
    order_p.write_bytes(orig + b" ")
    ver = _ok("workspace-bundle-verify", {"root": str(fresh), "bundle_id": exp["bundle_id"]})
    assert ver["ok"] is False and ver["restored_ok"] is False and ver["ready_for_continue"] is False
    assert any(i["code"] == "NF-WSB-014" and i["path"] == f"orders/{OID}.json" for i in ver["issues"])
    # 删恢复文件 → NF-WSB-019
    order_p.write_bytes(orig)
    (fresh / "brief.txt").unlink()
    ver = _ok("workspace-bundle-verify", {"root": str(fresh), "bundle_id": exp["bundle_id"]})
    assert ver["ok"] is False and any(i["code"] == "NF-WSB-019" and i["path"] == "brief.txt" for i in ver["issues"])
    # show imported 仍可读 manifest（verify 才是完整复核）；import_status 由回执给出
    shi = _ok("workspace-bundle-show", {"root": str(fresh), "bundle_id": exp["bundle_id"]})
    assert shi["source"] == "imported" and shi["manifest"] == man and shi["import_status"] == "ready"
    # list 漏坏包/错名包不静默跳过
    wbdir = fresh / "workspace-bundles"
    (wbdir / "wsb_deadbeefdeadbeef.zip").write_bytes(b"garbage")
    mism = wbdir / "wsb_0000000000000000.zip"
    shutil.copy2(wbdir / f"{exp['bundle_id']}.zip", mism)
    lst2 = _ok("workspace-bundle-list", {"root": str(fresh)})
    _js("nf-workspace-bundle-list", lst2)
    inv_codes = {i["code"] for i in lst2["invalid"]}
    assert "NF-WSB-010" in inv_codes and "NF-WSB-025" in inv_codes, lst2["invalid"]
    assert lst2["count"] == 1 and lst2["bundles"][0]["bundle_id"] == exp["bundle_id"]
    # 错名包用错名 bundle_id 复核：文件名与 manifest.bundle_id 不符 → ok=false + NF-WSB-025
    vm = _ok("workspace-bundle-verify", {"root": str(fresh), "bundle_id": "wsb_0000000000000000"})
    assert vm["ok"] is False and any(i["code"] == "NF-WSB-025" for i in vm["issues"])


# ================================================================== 10

def test_10_permissions_write_gate_and_zero_write_reads(tmp_path: Path):
    d = _build_root(tmp_path)
    root = d["root"]
    zpath = tmp_path / "pre-export.zip"
    exp = _export(root, out=str(zpath))
    snap_before = _snap(root)
    # export 写门
    e = _fail("workspace-bundle-export", {"root": str(root), "order_id": OID, "reason": "x", "at": AT}, "NF-WSB-004"); assert e["exit"] == 3
    e = _fail("workspace-bundle-export", {"root": str(root), "order_id": OID, "confirm": True, "reason": "   ", "at": AT}, "NF-WSB-005"); assert e["exit"] == 3
    _fail("workspace-bundle-export", {"root": str(root), "order_id": "../escape", "confirm": True, "reason": "x"}, "NF-WSB-001")
    _fail("workspace-bundle-export", {"root": str(root), "order_id": "po_missing-9999", "confirm": True, "reason": "x", "at": AT}, "NF-WSB-003")
    _fail("workspace-bundle-export", {"order_id": OID, "confirm": True, "reason": "x"}, "NF-WSB-001")
    _fail("workspace-bundle-export", {"root": str(root), "order_id": OID, "confirm": "yes", "reason": "x"}, "NF-WSB-004")
    assert _snap(root) == snap_before, "写门拒绝必须零写"
    # 导出到已有异内容文件 → NF-WSB-006 不覆盖
    existing = tmp_path / "existing.zip"; existing.write_bytes(b"old content")
    _fail("workspace-bundle-export", {"root": str(root), "order_id": OID, "out": str(existing), "confirm": True, "reason": "x", "at": AT}, "NF-WSB-006")
    assert existing.read_bytes() == b"old content"
    # import 写门
    fresh = tmp_path / "fresh"; fresh.mkdir()
    for req, code in [
        ({"root": str(fresh), "zip": str(zpath), "reason": "x", "at": AT}, "NF-WSB-022"),
        ({"root": str(fresh), "zip": str(zpath), "confirm": True, "reason": " ", "at": AT}, "NF-WSB-023"),
        ({"root": str(fresh), "zip": str(tmp_path / "nope.zip"), "confirm": True, "reason": "x", "at": AT}, "NF-WSB-010"),
        ({"root": str(fresh), "zip": str(zpath), "confirm": "yes", "reason": "x"}, "NF-WSB-022"),
    ]:
        e = _fail("workspace-bundle-import", req, code); assert e["exit"] == 3, (code, e["exit"])
    assert _tree(fresh) == {}, "写门/坏 zip 拒绝必须零写"
    # 读 op 零写 root
    _ok("workspace-bundle-verify", {"zip": str(zpath)})
    _ok("workspace-bundle-show", {"zip": str(zpath)})
    _ok("workspace-bundle-list", {"root": str(root)})
    assert _snap(root) == snap_before, "verify/show/list 只读必须零写 root"
    # CLI --confirm/--reason 缺省同样拒（exit 3）
    env = _cli_err("workspace-bundle", "--root", str(root), "export", OID, "--reason", "x")
    assert env["exit"] == 3 and env["error"]["code"] == "NF-WSB-004"
    env = _cli_err("workspace-bundle", "--root", str(fresh), "import", str(zpath), "--confirm")
    assert env["exit"] == 3 and env["error"]["code"] == "NF-WSB-023"
    assert _tree(fresh) == {}
    # 坏请求类型/参数
    _fail("workspace-bundle-export", {"root": 123, "order_id": OID, "confirm": True, "reason": "x"}, "NF-WSB-001")
    _fail("workspace-bundle-list", {"root": ""}, "NF-WSB-001")
    assert _snap(root) == snap_before


# ================================================================== 11

def test_11_continue_rebuild_and_impact_after_import(tmp_path: Path):
    d = _build_root(tmp_path)
    root = d["root"]; exp = _export(root); zpath = _zip_path(root, exp)
    fresh = tmp_path / "other-machine-root"; fresh.mkdir()
    imp = _import(fresh, zpath)
    assert imp["status"] == "ready" and imp["ready_for_continue"] is True
    # 既有 V6-39 重建验证：在新 root 隔离重建 → identical、无 blockers、逐项 equal
    env = run_cli("--json", "rebuild", "verify", OID, "--root", str(fresh), "--at", AT3).envelope()
    assert env["ok"] is True and env["exit"] == 0, env.get("error")
    rep = env["result"]
    assert rep["verdict"] == "identical" and rep["blockers"] == []
    assert rep["order_id"] == OID and rep["entries"]
    assert rep["summary"]["different"] == 0 and rep["summary"]["missing"] == 0 and rep["summary"]["extra"] == 0
    assert rep["isolation"]["original_unchanged"] is True and rep["isolation"]["temp_root_cleaned"] is True
    assert all(e["state"] == "equal" for e in rep["entries"])
    assert {e["kind"] for e in rep["entries"]} == {"slot", "file", "output"}
    # 既有 V6-40 影响面：在新 root 读恢复后的 run/input-lock 证据
    ci = _ok("impact-analyze", {"root": str(fresh), "kind": "input", "target": "SLT-02", "old_digest": d["notes_sha"], "new_digest": NEW64, "at": AT3})
    assert ci["schema"] == "nf-change-impact/1"
    assert ci["affected"], ci
    assert any(a["id"] == OID or (a.get("artifact") or {}).get("id") == OID for a in ci["affected"]), "影响面应识别恢复后的生产单"
    assert any(a["kind"] == "output" for a in ci["affected"]), "影响面应包含 run output"
    assert ci["report_digest"] and ci["summary"] and ci["rebuild_plan"] is not None
    # 源侧已保存的重建报告与目标侧 rebuilt manifest 一致（历史摘要随包携带，可对照）
    rb_src = next((root / "rebuild-reports").glob("*.json"))
    assert _load(rb_src)["rebuild_manifest_digest"] == rep["rebuild_manifest_digest"] or _load(rb_src)["baseline_manifest_digest"] == rep["baseline_manifest_digest"]


# ================================================================== 12

def test_12_registry_mcp_metadata_parity_and_cli_help():
    reg = _load(REPO / "app/capability-registry.json")
    mcp = _load(REPO / "app/mcp-capability-tools.json")
    nf_tools = _load(REPO / "app/nf-tools.json")
    assert mcp["registry_digest"] == reg["registry_digest"]
    names = {t["name"] for t in mcp["tools"]}
    by = {e["name"]: e for e in reg["entries"]}
    tools_by = {t["name"]: t for t in mcp["tools"]}
    ops_by = {o["name"]: o for o in nf_tools["ops"]}
    for op in OPS:
        assert op in names and op in by and op in ops_by, op
        tool = tools_by[op]
        assert tool["inputSchema"] == by[op]["input_schema"], op
        assert tool.get("annotations") == by[op]["annotations"], op
    for op in READ_OPS:
        assert by[op]["side_effect"] == "none" and ops_by[op]["side_effect"] == "none" and ops_by[op]["documented"] is True, op
        assert by[op]["annotations"]["readOnlyHint"] is True and by[op]["annotations"]["destructiveHint"] is False, op
        assert by[op]["consent_required"] is False and by[op]["capability"] is None, op
    for op in WRITE_OPS:
        assert by[op]["side_effect"] == "fs_write" and ops_by[op]["side_effect"] == "fs_write" and ops_by[op]["documented"] is True, op
        assert by[op]["annotations"]["readOnlyHint"] is False and by[op]["annotations"]["destructiveHint"] is False, op
        assert by[op]["consent_required"] is True and by[op]["capability"] == "edit", op
        assert any(e["name"].endswith("-real") for e in by[op]["examples"]), (op, "缺实跑 golden 例")
    caps = _load(REPO / "protocol" / "capabilities.json")["capabilities"]
    assert caps["workspace-bundle-export"] == "edit" and caps["workspace-bundle-import"] == "edit"
    for op in READ_OPS:
        assert op not in caps, f"读 op 不应在能力桶：{op}"
    # input schema 形状：写 op confirm+reason 必填；verify/show 允许 zip 或 bundle_id
    assert set(by["workspace-bundle-export"]["input_schema"]["required"]) >= {"root", "order_id", "confirm", "reason"}
    assert set(by["workspace-bundle-import"]["input_schema"]["required"]) >= {"root", "zip", "confirm", "reason"}
    for op in ("workspace-bundle-verify", "workspace-bundle-show"):
        assert by[op]["input_schema"].get("anyOf"), op
        assert "confirm" not in by[op]["input_schema"].get("properties", {}), op
    # CLI help
    proc = subprocess.run([sys.executable, "-X", "utf8", "-m", "nf_app", "workspace-bundle", "--help"], cwd=str(REPO),
                          env={**__import__("os").environ, "PYTHONPATH": str(CLI_DIR)}, capture_output=True, text=True, encoding="utf-8")
    assert proc.returncode == 0 and "export" in proc.stdout and "import" in proc.stdout and "verify" in proc.stdout
    # agent-tools 也由生成器纳入（ops 面）
    at = _load(REPO / "app" / "agent-tools.json")
    text = json.dumps(at, ensure_ascii=False)
    for op in OPS:
        assert op in text, op


# ================================================================== 13

def test_13_performance_export_verify_import_roundtrip(tmp_path: Path):
    _perf_env = perf_gate.preflight()
    perf_results: list = []
    d = _build_root(tmp_path)
    root = d["root"]
    t0 = time.perf_counter()
    exp = _export(root)
    t_export = time.perf_counter() - t0
    zpath = _zip_path(root, exp)
    t1 = time.perf_counter()
    ver = _ok("workspace-bundle-verify", {"zip": str(zpath)})
    t_verify = time.perf_counter() - t1
    fresh = tmp_path / "fresh"; fresh.mkdir()
    t2 = time.perf_counter()
    imp = _import(fresh, zpath)
    t_import = time.perf_counter() - t2
    t3 = time.perf_counter()
    ver2 = _ok("workspace-bundle-verify", {"root": str(fresh), "bundle_id": exp["bundle_id"]})
    t_verify2 = time.perf_counter() - t3
    assert ver["ok"] is True and ver2["ok"] is True and imp["status"] == "ready"
    perf_results.append(perf_gate.check_samples("v6_59_e2e.t_export.max", budget_ms=5000.0, metric="max", samples_ms=[(t_export) * 1000.0], environment=_perf_env))
    perf_results.append(perf_gate.check_samples("v6_59_e2e.t_verify.max", budget_ms=3000.0, metric="max", samples_ms=[(t_verify) * 1000.0], environment=_perf_env))
    perf_results.append(perf_gate.check_samples("v6_59_e2e.t_import.max", budget_ms=5000.0, metric="max", samples_ms=[(t_import) * 1000.0], environment=_perf_env))
    perf_results.append(perf_gate.check_samples("v6_59_e2e.t_verify2.max", budget_ms=3000.0, metric="max", samples_ms=[(t_verify2) * 1000.0], environment=_perf_env))
    # 第二次导出幂等 + list 不慢
    t4 = time.perf_counter()
    exp2 = _export(root)
    assert exp2["already"] is True and exp2["zip_sha256"] == exp["zip_sha256"]
    lst = _ok("workspace-bundle-list", {"root": str(root)})
    assert lst["count"] == 1
    perf_results.append(perf_gate.check_samples("v6_59_e2e.elapsed_t4.max", budget_ms=4000.0, metric="max", samples_ms=[(time.perf_counter() - t4) * 1000.0], environment=_perf_env))
    perf_gate.enforce(perf_results)


# ================================================================== 14

def test_14_regression_generators_surface_matrix_plan_and_existing_tests():
    for script in ("scripts/nf_tools.py", "scripts/nf_capabilities.py", "scripts/agent_tools.py", "scripts/nf_surface_matrix.py"):
        p = subprocess.run([sys.executable, "-X", "utf8", str(REPO / script), "--check"], cwd=str(REPO), capture_output=True, text=True, encoding="utf-8")
        assert p.returncode == 0, script + " --check 红：" + p.stdout + p.stderr
    env = run_cli("surface-matrix", "verify", "--json").envelope()
    assert env["ok"] is True and env["result"]["ops_total"] == 873
    env2 = run_cli("surface-matrix", "coverage", "--json").envelope()
    cov = env2["result"]
    assert cov["ops_total"] == 873 and cov["by_surface"]["studio"]["present"] == 432
    assert cov["by_surface"]["cli"]["coverage_pct"] == 100.0 and cov["by_surface"]["mcp"]["coverage_pct"] == 100.0
    assert len(list(SCHEMA_DIR.glob("*.schema.json"))) == 383
    for stem in BUNDLE_SCHEMAS:
        assert (SCHEMA_DIR / f"{stem}.schema.json").is_file()
    for t in ("test_v6_39_e2e.py", "test_v6_40_e2e.py", "test_v6_42_e2e.py", "test_v6_53_e2e.py"):
        assert (REPO / "app" / "tests" / t).is_file(), t
    plan = PLAN.read_text(encoding="utf-8")
    assert "V6-59 结果 / 偏差" in plan or "V6-59 结果/偏差" in plan
    for tok in ("WinUI 构建", "未跑", "workspace-bundle", "NF-WSB-", "14 道"):
        assert tok in plan, tok
    # desktop MCP 测试存在（consent/grant）
    mcp_test = (REPO / "desktop" / "tests" / "test_mcp_ops.py").read_text(encoding="utf-8")
    assert "class TestWorkspaceBundleMcp" in mcp_test
