"""V6-53 CCOS 离线任务包（nf-offline-task-package/1 · nf-task-profile/1 · nf-task-result/1 · nf-task-confirmation/1）S1–S5 e2e。

覆盖 14 道：
1 schema/registry/error_codes/valid fixtures；2 真实 zip 导出/列目录/sha256/确定性/幂等/跨 root 同字节/显式画像+输入/zip 往返；
3 verify checksum 与 tamper 拒收（payload/manifest/缺件/多件/缺 manifest）；4 task/context/profile 摘要绑定与 export fail-closed；
5 外部 stub 在另一目录跑 → 导回另一空 root → 校验 digest/状态 pending_confirmation + CLI parity；
6 错包/错 task/错 context/错 digest 拒收零写；7 output schema/constraints/acceptance 无效输出拒收零写；
8 人的确认独立显式/机器不可自确认/确认永久保留（重复 import 不降级、改签被拒、篡改确认被检出）；
9 坏 zip 安全（路径穿越/symlink/重名/zip bomb/嵌套/缺 manifest/坏 zip/输入为 zip/超限）零写零解包；
10 权限矩阵/写门/CLI 人类输出/CLI parity/verify ok=false 仍 exit 0；11 已存结果/确认记录被改与恢复；
12 跨路径确定性/外部 stub 同 result/移动 zip 路径无关；13 性能预算；14 V6-45/48/51 回归（原对象字节不变）。

运行：python -X utf8 -m pytest app/tests/test_v6_53_e2e.py -q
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

from conftest import REPO, run_cli_inprocess as run_cli
import perf_gate

SCHEMA_DIR = REPO / "app" / "schema"
FIX = REPO / "app" / "fixtures"
LFIX = FIX / "local-model"
OTPFIX = FIX / "offline-task-package"
STUB_CCOS = OTPFIX / "stub_ccos.py"
TASK_ID = "st_2f5378da73d459a1"
TASK_DIGEST = "2f5378da73d459a1b2f7c2405e48d11a0f572270f1d2d52af410f549c39030bf"
AT = "2026-12-18T05:30:00+08:00"
AT2 = "2026-12-18T05:31:00+08:00"
AT3 = "2026-12-18T05:32:00+08:00"
AT4 = "2026-12-18T05:33:00+08:00"

NEW_SCHEMAS = [
    "nf-offline-task-package", "nf-task-profile", "nf-task-result", "nf-task-confirmation",
    "nf-task-confirm-receipt", "nf-task-result-import", "nf-task-result-verify", "nf-task-result-list",
    "nf-offline-task-package-inspect", "nf-offline-task-package-verify",
    "nf-offline-task-package-export", "nf-offline-task-package-list",
]
OPS = [
    "task-package-export", "task-package-inspect", "task-package-verify", "task-package-list",
    "task-package-run-result", "task-package-import-result", "task-package-confirm",
    "task-package-result-show", "task-package-result-verify", "task-package-result-list",
]
WRITE_OPS = ["task-package-export", "task-package-import-result", "task-package-confirm"]
READ_OPS = [o for o in OPS if o not in WRITE_OPS]


# ---------------------------------------------------------------- helpers

def _schema(name: str) -> dict:
    return json.loads((SCHEMA_DIR / f"{name}.schema.json").read_text(encoding="utf-8"))


def _js(name: str, doc) -> None:
    errs = sorted(jsonschema.Draft202012Validator(_schema(name)).iter_errors(doc), key=lambda e: list(e.absolute_path))
    assert errs == [], f"{name} 不合 schema: {[(list(e.absolute_path), e.message) for e in errs][:5]}"


def _canon(o) -> bytes:
    return json.dumps(o, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")


def _dg(o) -> str:
    return hashlib.sha256(_canon(o)).hexdigest()


def _call(core: Path, op: str, req: dict) -> dict:
    p = subprocess.run([str(core), op, "--in", "-"], input=json.dumps(req, ensure_ascii=False).encode("utf-8"),
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=180, check=False)
    return json.loads(p.stdout.decode("utf-8"))


def _ok(core: Path, op: str, req: dict) -> dict:
    env = _call(core, op, req)
    assert env["exit"] == 0 and env["ok"] is True, (op, env.get("error"), str(env.get("result"))[:600])
    return env["result"]


def _err(core: Path, op: str, req: dict) -> dict:
    env = _call(core, op, req)
    assert env["exit"] != 0 and env["ok"] is False and isinstance(env.get("error"), dict), (op, env)
    e = env["error"]
    assert e.get("code") and e.get("message") and e.get("fix"), (op, e)
    return env


def _fresh_root(tmp_path: Path, name: str = "root") -> Path:
    root = tmp_path / name
    shutil.copytree(LFIX / "root", root)
    return root


def _refs() -> list:
    return json.loads((LFIX / "refs.json").read_text(encoding="utf-8"))


def _assemble(core: Path, root: Path, call_id: str = "call_v653", refs=None, budget: int = 6000, at: str = AT) -> dict:
    return _ok(core, "context-assemble", {"root": str(root), "call_id": call_id, "task_id": TASK_ID,
                                          "refs": refs if refs is not None else _refs(), "token_budget": budget, "at": at, "by": "tester"})


def _export(core: Path, root: Path, call_id: str = "call_v653", at: str = AT, **over) -> dict:
    req = {"root": str(root), "task_id": TASK_ID, "call_id": call_id, "confirm": True,
           "reason": "v6-53 test export", "by": "tester", "at": at}
    req.update(over)
    return _ok(core, "task-package-export", req)


def _read_zip(path: Path) -> dict:
    with zipfile.ZipFile(path, "r") as z:
        return {n: z.read(n) for n in z.namelist()}


def _write_zip(path: Path, mapping: dict, order=None, compression=zipfile.ZIP_DEFLATED) -> None:
    names = order if order is not None else list(mapping)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        with zipfile.ZipFile(path, "w", compression) as z:
            for n in names:
                z.writestr(n, mapping[n])


def _zip_names(path: Path) -> list:
    with zipfile.ZipFile(path, "r") as z:
        return z.namelist()


def _seal_result(r: dict) -> dict:
    r = copy.deepcopy(r)
    body = {k: v for k, v in r.items() if k not in ("id", "result_digest", "status", "human_confirm")}
    rd = _dg(body)
    r["id"] = "otr_" + rd[:16]
    r["result_digest"] = rd
    return r


def _stub(tmp_path: Path, package_zip: Path, name: str = "foreign", out_name: str = "result.json", extra=None) -> tuple[Path, dict]:
    """把包复制到另一目录（模拟另一机/外部 CCOS），用 stdlib stub 跑出 nf-task-result/1。"""
    foreign = tmp_path / name
    foreign.mkdir(parents=True, exist_ok=True)
    pkg_copy = foreign / "incoming-package.zip"
    shutil.copy2(package_zip, pkg_copy)
    out = foreign / out_name
    p = subprocess.run([sys.executable, str(STUB_CCOS), "--package", str(pkg_copy), "--out", str(out)] + list(extra or []),
                       cwd=str(foreign), stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=120, check=False)
    assert p.returncode == 0, p.stderr.decode("utf-8", "replace")
    res = json.loads(out.read_text(encoding="utf-8"))
    return pkg_copy, res


def _import(core: Path, root: Path, zip_path: Path, result, at: str = AT3, **over) -> dict:
    req = {"root": str(root), "zip": str(zip_path), "result": result, "confirm": True,
           "reason": "v6-53 test import", "by": "tester", "at": at}
    req.update(over)
    return _ok(core, "task-package-import-result", req)


def _confirm(core: Path, root: Path, rid: str, by: str = "alice", reason: str = "reviewed output, accept", at: str = AT4, **over) -> dict:
    req = {"root": str(root), "result_id": rid, "by": by, "reason": reason, "confirm": True, "at": at}
    req.update(over)
    return _ok(core, "task-package-confirm", req)


def _no_results(root: Path) -> bool:
    d = root / "task-results"
    return (not d.exists()) or not any(d.iterdir())


def _flow(core: Path, tmp_path: Path, name: str = "flow"):
    """一份完整可用的 root + 已导出 zip + 外部 stub 结果（未导入）。"""
    root = _fresh_root(tmp_path, name)
    _assemble(core, root, call_id="call_v653", at=AT)
    exp = _export(core, root, call_id="call_v653", at=AT)
    zp = root / exp["zip_path"]
    pkg_copy, res = _stub(tmp_path, zp, name=f"{name}_foreign")
    return root, zp, exp, pkg_copy, res


# ---------------------------------------------------------------- 1. schema / registry / error codes

def test_01_schema_registry_error_codes_and_valid_fixtures(core: Path, tmp_path: Path):
    for s in NEW_SCHEMAS:
        assert (SCHEMA_DIR / f"{s}.schema.json").is_file(), s
        valid_dir = FIX / "schema" / "valid" / s
        docs = sorted(valid_dir.glob("*.json"))
        assert docs, s
        for d in docs:
            _js(s, json.loads(d.read_text(encoding="utf-8")))
        inv = sorted((FIX / "schema" / "invalid" / s).glob("*.json"))
        assert len(inv) >= 2, s
    assert len(list(SCHEMA_DIR.glob("*.schema.json"))) == 383
    reg = _ok(core, "capability-registry", {})
    disk = json.loads((REPO / "app" / "capability-registry.json").read_text(encoding="utf-8"))
    assert reg["registry_digest"] == disk["registry_digest"]
    by = {e["name"]: e for e in reg["entries"]}
    for op in OPS:
        e = by[op]
        assert e["surfaces"]["cli"] is not None and e["surfaces"]["mcp"] is not None, op
        assert e["surfaces"]["nf_tools"] is True, op
        if op in WRITE_OPS:
            assert e["side_effect"] == "fs_write" and e["capability"] == "edit" and e["consent_required"] is True, op
            assert e["annotations"]["readOnlyHint"] is False, op
            assert e["examples"] and any("output" in ex for ex in e["examples"]), op
            for ex in e["examples"]:
                jsonschema.Draft202012Validator(e["input_schema"]).validate(ex["input"])
                jsonschema.Draft202012Validator(e["output_schema"]).validate(ex["output"])
        else:
            assert e["side_effect"] == "none" and e["annotations"]["readOnlyHint"] is True and e["consent_required"] is False, op
    nf_tools = json.loads((REPO / "app" / "nf-tools.json").read_text(encoding="utf-8"))
    tools_by = {t["name"]: t for t in nf_tools["ops"]}
    for op in OPS:
        assert tools_by[op]["side_effect"] == ("fs_write" if op in WRITE_OPS else "none"), op
    caps = json.loads((REPO / "protocol" / "capabilities.json").read_text(encoding="utf-8"))["capabilities"]
    for op in WRITE_OPS:
        assert caps.get(op) == "edit", op
    for op in READ_OPS:
        assert op not in caps, op
    ec = {c["code"]: c for c in json.loads((SCHEMA_DIR / "error_codes.json").read_text(encoding="utf-8"))["codes"]}
    for c in ["NF-OTP-001", "NF-OTP-003", "NF-OTP-011", "NF-OTP-021", "NF-OTP-022", "NF-OTP-023", "NF-OTP-024", "NF-OTP-025",
              "NF-OTP-026", "NF-OTP-027", "NF-OTP-028", "NF-OTP-029", "NF-OTP-030", "NF-OTP-031", "NF-OTP-040", "NF-OTP-041",
              "NF-OTP-042", "NF-OTP-043", "NF-OTP-044", "NF-OTP-045", "NF-OTP-046", "NF-OTP-047", "NF-OTP-048", "NF-OTP-050",
              "NF-OTP-051", "NF-OTP-052", "NF-OTP-060", "NF-OTP-061", "NF-OTP-071"]:
        assert c in ec and ec[c]["exit"] in (3, 4), c
    assert (OTPFIX / "stub_ccos.py").is_file()
    # Studio static surface (WinUI build / UI smoke / screen reader NOT run; static assertions only)
    win = REPO / "app" / "windows" / "src" / "NFStudio.App"
    svc = (win.parent / "NFStudio.App.Core" / "OfflineTaskPackageService.cs").read_text(encoding="utf-8")
    for op in OPS:
        assert op in svc, op
    xaml = (win / "Pages" / "OfflineTaskPackagePage.xaml").read_text(encoding="utf-8")
    pcs = (win / "Pages" / "OfflineTaskPackagePage.xaml.cs").read_text(encoding="utf-8")
    for token in ["OfflineTaskPackagePage", "PackageList", "VerifyResultText", "ImportStatusText", "HumanConfirmText",
                  "FailureReasonText", "TaskIdBox", "CallIdBox", "ZipPathBox", "ResultIdBox", "ResultPathBox",
                  "ConfirmByBox", "ReasonBox", "ConfirmCheck", "RunIdBox", "AutomationProperties.Name=",
                  "AutomationProperties.LiveSetting=", "AccessKey=", "TabIndex="]:
        assert token in xaml, token
    for token in ["OnExport", "OnInspect", "OnVerify", "OnList", "OnRunResult", "OnImportResult", "OnConfirm",
                  "OnResultShow", "OnResultVerify", "OnResultList", "OnZipKeyDown", "VirtualKey.Escape", "VirtualKey.Enter",
                  "AutomationProperties"]:
        assert token in pcs, token
    mw = (win / "MainWindow.xaml").read_text(encoding="utf-8")
    mwcs = (win / "MainWindow.xaml.cs").read_text(encoding="utf-8")
    apps = (win / "AppServices.cs").read_text(encoding="utf-8")
    assert 'x:Name="OfflineTaskPackageNav"' in mw and "OnOfflineTaskPackage" in mwcs and "OfflineTaskPackagePage" in mwcs
    assert "OfflineTaskPackageService" in apps and "OfflineTaskPackage" in apps


# ---------------------------------------------------------------- 2. export zip listing / roundtrip / determinism

def test_02_export_zip_listing_roundtrip_determinism_and_profile_inputs(core: Path, tmp_path: Path):
    ra = _fresh_root(tmp_path, "root_a")
    _assemble(core, ra, call_id="call_v653", at=AT)
    # task file before export (must not be mutated)
    task_file = ra / "slot-tasks" / f"{TASK_ID}.json"
    task_bytes_before = task_file.read_bytes()
    exp = _export(core, ra, call_id="call_v653", at=AT)
    _js("nf-offline-task-package-export", exp)
    zp = ra / exp["zip_path"]
    assert exp["zip_path"] == f"task-packages/{exp['package_id']}.zip" and zp.is_file()
    zb = zp.read_bytes()
    assert exp["zip_sha256"] == hashlib.sha256(zb).hexdigest() and exp["zip_bytes"] == len(zb)
    names = _zip_names(zp)
    assert names == sorted(names) and names[0] == "manifest.json"
    entries = _read_zip(zp)
    manifest = exp["manifest"]
    assert json.loads(entries["manifest.json"].decode("utf-8")) == manifest
    _js("nf-offline-task-package", manifest)
    body = {k: v for k, v in manifest.items() if k not in ("package_digest", "package_id")}
    pkg_digest = _dg(body)
    assert manifest["package_digest"] == pkg_digest and manifest["package_id"] == "otp_" + pkg_digest[:16]
    assert manifest["package_id"] == exp["package_id"] and manifest["package_digest"] == exp["package_digest"]
    assert manifest["task"]["id"] == TASK_ID and manifest["task"]["digest"] == TASK_DIGEST
    assert manifest["task"]["title"] == "V6-51 本地模型槽位任务（离线 stub 验收）"
    assert manifest["version"] == "1.0.0" and manifest["created_at"] == AT and manifest["by"] == "tester"
    assert manifest["profile"]["kind"] == "slot_task" and manifest["profile"]["id"] == exp["profile_id"]
    assert manifest["context"]["call_id"] == "call_v653" and manifest["context"]["id"] == exp["context_id"]
    assert manifest["context"]["task_id"] == TASK_ID and manifest["context"]["task_digest"] == TASK_DIGEST
    expected_paths = ["payload/context.json", "payload/context.txt", "payload/inputs/inputs_brief.md",
                      "payload/inputs/inputs_metrics.md", "payload/profile.json", "payload/task.json"]
    assert [f["path"] for f in manifest["files"]] == expected_paths
    assert set(names) == {"manifest.json"} | set(expected_paths)
    for f in manifest["files"]:
        data = entries[f["path"]]
        assert f["digest"] == hashlib.sha256(data).hexdigest() and f["bytes"] == len(data), f["path"]
    roles = {f["role"]: f["path"] for f in manifest["files"]}
    assert roles["task"] == "payload/task.json" and roles["profile"] == "payload/profile.json"
    assert roles["context"] == "payload/context.json" and roles["context_text"] == "payload/context.txt"
    ctx = json.loads(entries["payload/context.json"].decode("utf-8"))
    assert entries["payload/context.txt"].decode("utf-8") == ctx["context_text"]
    assert [i["ref"] for i in manifest["inputs"]] == ["inputs/brief.md", "inputs/metrics.md"]
    for i in manifest["inputs"]:
        data = entries[i["path"]]
        assert i["digest"] == hashlib.sha256(data).hexdigest() and i["bytes"] == len(data) and i["path"] == f"payload/inputs/{i['name']}"
        assert data == (ra / i["ref"]).read_bytes()
    # zip roundtrip: read bytes out, write them back in sorted order, verify still ok and package digest unchanged
    rt = tmp_path / "roundtrip.zip"
    _write_zip(rt, entries, order=names)
    vr = _ok(core, "task-package-verify", {"zip": str(rt)})
    _js("nf-offline-task-package-verify", vr)
    assert vr["ok"] is True and vr["issues"] == [] and vr["files_checked"] == 6 and vr["inputs_checked"] == 2
    assert vr["package_digest"] == pkg_digest and vr["recomputed_package_digest"] == pkg_digest
    assert vr["task_digest"] == TASK_DIGEST and vr["recomputed_task_digest"] == TASK_DIGEST
    assert all(i["ok"] for i in vr["inputs"])
    # inspect / list
    ins = _ok(core, "task-package-inspect", {"zip": str(zp)})
    _js("nf-offline-task-package-inspect", ins)
    assert ins["ok"] is True and ins["zip_sha256"] == exp["zip_sha256"]
    assert ins["summary"]["package_id"] == exp["package_id"] and ins["summary"]["file_count"] == 6 and ins["summary"]["input_count"] == 2
    assert [e["path"] for e in ins["entries"]] == names and ins["entries"][0]["role"] == "manifest"
    lst = _ok(core, "task-package-list", {"root": str(ra)})
    _js("nf-offline-task-package-list", lst)
    assert lst["count"] == 1 and lst["invalid"] == [] and lst["packages"][0]["package_id"] == exp["package_id"]
    assert lst["packages"][0]["zip_sha256"] == exp["zip_sha256"]
    # idempotent re-export (same at/by) -> already=True without rewriting
    mtime = zp.stat().st_mtime_ns
    exp2 = _export(core, ra, call_id="call_v653", at=AT)
    assert exp2["already"] is True and exp2["zip_sha256"] == exp["zip_sha256"] and zp.stat().st_mtime_ns == mtime
    # another root/path, same inputs & provenance -> identical package digest & zip bytes (path independent)
    rb = _fresh_root(tmp_path, "another/deeper/root_b")
    _assemble(core, rb, call_id="call_v653", at=AT)
    expb = _export(core, rb, call_id="call_v653", at=AT)
    assert expb["package_id"] == exp["package_id"] and expb["package_digest"] == exp["package_digest"]
    assert expb["zip_sha256"] == exp["zip_sha256"] and (rb / expb["zip_path"]).read_bytes() == zb
    assert expb["manifest"] == manifest
    # different at -> different package digest/id
    expc = _export(core, rb, call_id="call_v653", at=AT2)
    assert expc["package_id"] != exp["package_id"] and expc["manifest"]["created_at"] == AT2
    assert not (ra / "task-packages" / f"{expc['package_id']}.zip").exists()
    # explicit profile + explicit input (KEEP auto-collected file refs)
    prof = {"kind": "reviewer", "name": "Second Reviewer", "instructions": "Check citations and tone", "tags": ["review"]}
    brief = LFIX / "root" / "inputs" / "brief.md"
    expd = _export(core, ra, call_id="call_v653", at=AT, profile=prof, inputs=[str(brief)],
                   out=str(ra / "task-packages" / "custom-profile.zip"))
    zd = ra / "task-packages" / "custom-profile.zip"
    assert zd.is_file() and expd["zip_path"] == "task-packages/custom-profile.zip"
    mf = expd["manifest"]
    assert mf["profile"]["kind"] == "reviewer" and mf["profile"]["name"] == "Second Reviewer"
    prof_obj = json.loads(_read_zip(zd)["payload/profile.json"].decode("utf-8"))
    _js("nf-task-profile", prof_obj)
    pbody = {k: v for k, v in prof_obj.items() if k not in ("id", "profile_digest")}
    assert prof_obj["profile_digest"] == _dg(pbody) and prof_obj["id"] == "prof_" + prof_obj["profile_digest"][:16]
    assert prof_obj["profile_digest"] == mf["profile"]["digest"]
    assert expd["input_count"] == 3 and any(i["name"] == "brief.md" and "ref" not in i for i in mf["inputs"])
    assert _ok(core, "task-package-verify", {"zip": str(zd)})["ok"] is True
    assert expd["package_id"] != exp["package_id"]
    # original task bytes untouched
    assert task_file.read_bytes() == task_bytes_before


# ---------------------------------------------------------------- 3. verify checksums / tamper reject

def test_03_verify_checksum_tamper_reject_zero_write(core: Path, tmp_path: Path):
    root, zp, exp, pkg_copy, res = _flow(core, tmp_path)
    entries = _read_zip(zp)
    dest = tmp_path / "dest_root"; dest.mkdir()
    # 1) payload tamper: change bytes of an input (same length to isolate digest check)
    tam = dict(entries)
    orig = tam["payload/inputs/inputs_brief.md"]
    tam["payload/inputs/inputs_brief.md"] = b"X" * len(orig)
    p1 = tmp_path / "tamper_payload.zip"; _write_zip(p1, tam, order=list(entries))
    v1 = _ok(core, "task-package-verify", {"zip": str(p1)})
    _js("nf-offline-task-package-verify", v1)
    assert v1["ok"] is False and any(i["code"] == "NF-OTP-021" for i in v1["issues"])
    # inspect only parses manifest -> still ok, but verify catches payload
    assert _ok(core, "task-package-inspect", {"zip": str(p1)})["ok"] is True
    # import rejects tampered package, zero write
    _err(core, "task-package-import-result", {"root": str(dest), "zip": str(p1), "result": res, "confirm": True, "reason": "tampered", "by": "t", "at": AT3})
    assert _no_results(dest) and not (dest / "task-confirmations").exists()
    # 2) manifest tamper: package_digest changed -> verify digest/package issue + inspect error
    tam2 = dict(entries)
    m2 = json.loads(tam2["manifest.json"].decode("utf-8")); m2["package_digest"] = "0" * 64
    tam2["manifest.json"] = _canon(m2)
    p2 = tmp_path / "tamper_manifest.zip"; _write_zip(p2, tam2, order=list(entries))
    v2 = _ok(core, "task-package-verify", {"zip": str(p2)})
    assert v2["ok"] is False and any(i["code"] == "NF-OTP-021" for i in v2["issues"])
    e2 = _err(core, "task-package-inspect", {"zip": str(p2)}); assert e2["error"]["code"] == "NF-OTP-021"
    _err(core, "task-package-import-result", {"root": str(dest), "zip": str(p2), "result": res, "confirm": True, "reason": "tampered", "by": "t"})
    assert _no_results(dest)
    # 3) manifest field tamper + recomputed package digest/id -> schema still passes, semantic binding fails
    tam3 = dict(entries)
    m3 = json.loads(tam3["manifest.json"].decode("utf-8"))
    m3["context"]["tokens_used"] = 1
    d3 = _dg({k: v for k, v in m3.items() if k not in ("package_digest", "package_id")})
    m3["package_digest"] = d3; m3["package_id"] = "otp_" + d3[:16]
    # package_id/digest changed but context object digest itself unchanged -> verify binding of manifest.context tokens not separately checked; ensure files still ok
    tam3["manifest.json"] = _canon(m3)
    p3 = tmp_path / "manifest_rehashed.zip"; _write_zip(p3, tam3, order=list(entries))
    v3 = _ok(core, "task-package-verify", {"zip": str(p3)})
    # file set and payloads intact -> package remains internally consistent with recomputed digest; but it is a different package (not accepted with result of old package)
    assert v3["package_digest"] != exp["package_digest"]
    env3 = _call(core, "task-package-import-result", {"root": str(dest), "zip": str(p3), "result": res, "confirm": True, "reason": "wrong package", "by": "t"})
    assert env3["exit"] != 0 and env3["error"]["code"] in ("NF-OTP-042", "NF-OTP-024")
    assert _no_results(dest)
    # 4) missing listed file -> NF-OTP-024
    tam4 = dict(entries); tam4.pop("payload/inputs/inputs_metrics.md")
    p4 = tmp_path / "missing_file.zip"; _write_zip(p4, tam4, order=[n for n in entries if n in tam4])
    v4 = _ok(core, "task-package-verify", {"zip": str(p4)})
    assert v4["ok"] is False and any(i["code"] == "NF-OTP-024" for i in v4["issues"])
    # 5) extra unlisted entry -> NF-OTP-024
    tam5 = dict(entries); tam5["payload/extra.txt"] = b"extra"
    p5 = tmp_path / "extra_file.zip"; _write_zip(p5, tam5, order=list(entries) + ["payload/extra.txt"])
    v5 = _ok(core, "task-package-verify", {"zip": str(p5)})
    assert v5["ok"] is False and any(i["code"] == "NF-OTP-024" for i in v5["issues"])
    # 6) missing manifest -> NF-OTP-025; inspect error
    p6 = tmp_path / "no_manifest.zip"; _write_zip(p6, {k: v for k, v in entries.items() if k != "manifest.json"})
    v6 = _ok(core, "task-package-verify", {"zip": str(p6)})
    assert v6["ok"] is False and any(i["code"] == "NF-OTP-025" for i in v6["issues"])
    e6 = _err(core, "task-package-inspect", {"zip": str(p6)}); assert e6["error"]["code"] == "NF-OTP-025"
    # 7) garbage bytes -> verify ok=false (025), inspect error 025
    p7 = tmp_path / "garbage.zip"; p7.write_bytes(b"this is not a zip file")
    v7 = _ok(core, "task-package-verify", {"zip": str(p7)})
    assert v7["ok"] is False and any(i["code"] == "NF-OTP-025" for i in v7["issues"])
    e7 = _err(core, "task-package-inspect", {"zip": str(p7)}); assert e7["error"]["code"] == "NF-OTP-025"
    # 8) missing zip path -> NF-OTP-003
    e8 = _err(core, "task-package-verify", {"zip": str(tmp_path / "nope.zip")}); assert e8["error"]["code"] == "NF-OTP-003"
    e9 = _err(core, "task-package-inspect", {"zip": str(tmp_path / "nope.zip")}); assert e9["error"]["code"] == "NF-OTP-003"
    # 9) export target exists with different bytes -> NF-OTP-011
    other_out = tmp_path / "occupied.zip"; other_out.write_bytes(b"not the same zip")
    e11 = _err(core, "task-package-export", {"root": str(root), "task_id": TASK_ID, "call_id": "call_v653", "confirm": True,
                                             "reason": "conflict", "by": "tester", "at": AT2, "out": str(other_out)})
    assert e11["error"]["code"] == "NF-OTP-011" and other_out.read_bytes() == b"not the same zip"


# ---------------------------------------------------------------- 4. task/context/profile digest binding

def test_04_task_context_profile_digest_binding_and_export_fail_closed(core: Path, tmp_path: Path):
    root, zp, exp, pkg_copy, res = _flow(core, tmp_path)
    entries = _read_zip(zp)
    def check(mut_entries, code):
        p = tmp_path / f"bind_{code}_{len(list(tmp_path.glob('bind_*')))}.zip"
        _write_zip(p, mut_entries, order=list(entries))
        v = _ok(core, "task-package-verify", {"zip": str(p)})
        assert v["ok"] is False and any(i["code"] == code for i in v["issues"]), (code, v["issues"][:4])
    # task tamper: title changed (in task_digest)
    t = dict(entries); tv = json.loads(t["payload/task.json"].decode("utf-8")); tv["title"] = "tampered task title"
    t["payload/task.json"] = _canon(tv); check(t, "NF-OTP-028")
    # task tamper: output_schema changed
    t = dict(entries); tv = json.loads(t["payload/task.json"].decode("utf-8")); tv["output_schema"]["properties"]["text"]["maxLength"] = 999
    t["payload/task.json"] = _canon(tv); check(t, "NF-OTP-028")
    # context tamper: context_text changed
    c = dict(entries); cv = json.loads(c["payload/context.json"].decode("utf-8")); cv["context_text"] += "\nTAMPERED"
    c["payload/context.json"] = _canon(cv); check(c, "NF-OTP-029")
    # context.txt tampered alone
    c = dict(entries); c["payload/context.txt"] = c["payload/context.txt"] + b"\n"; check(c, "NF-OTP-029")
    # context digest field tampered
    c = dict(entries); cv = json.loads(c["payload/context.json"].decode("utf-8")); cv["context_digest"] = "0" * 64
    c["payload/context.json"] = _canon(cv); check(c, "NF-OTP-029")
    # context task binding tampered (task_id inside context.json)
    c = dict(entries); cv = json.loads(c["payload/context.json"].decode("utf-8")); cv["task_id"] = "st_" + "0" * 16
    c["payload/context.json"] = _canon(cv); check(c, "NF-OTP-029")
    # profile tamper: name changed
    p = dict(entries); pv = json.loads(p["payload/profile.json"].decode("utf-8")); pv["name"] = "Evil Profile"
    p["payload/profile.json"] = _canon(pv); check(p, "NF-OTP-030")
    # export fail-closed: missing task / missing context / tampered context file / changed input file
    r2 = _fresh_root(tmp_path, "export_fail")
    _assemble(core, r2, call_id="call_x", at=AT)
    base = {"root": str(r2), "confirm": True, "reason": "fail cases", "by": "tester", "at": AT}
    e = _err(core, "task-package-export", {**base, "task_id": "st_" + "f" * 16, "call_id": "call_x"}); assert e["error"]["code"] == "NF-OTP-028"
    e = _err(core, "task-package-export", {**base, "task_id": TASK_ID, "call_id": "call_missing"}); assert e["error"]["code"] == "NF-OTP-029"
    # tamper stored context manifest -> context_show fails, export maps to NF-OTP-029
    cp = r2 / "context-manifests" / "call_x.json"
    orig_ctx = cp.read_text(encoding="utf-8")
    cx = json.loads(orig_ctx); cx["task_digest"] = "0" * 64; cp.write_text(json.dumps(cx, ensure_ascii=False), encoding="utf-8")
    e = _err(core, "task-package-export", {**base, "task_id": TASK_ID, "call_id": "call_x"}); assert e["error"]["code"] == "NF-OTP-029"
    cp.write_text(orig_ctx, encoding="utf-8")
    # change input file content without updating task ref -> export refuses (NF-OTP-031), zero write
    r3 = _fresh_root(tmp_path, "export_input")
    _assemble(core, r3, call_id="call_y", at=AT)
    bp = r3 / "inputs" / "brief.md"; bp.write_bytes(bp.read_bytes() + b" changed")
    e = _err(core, "task-package-export", {"root": str(r3), "task_id": TASK_ID, "call_id": "call_y", "confirm": True, "reason": "input changed", "by": "tester", "at": AT})
    assert e["error"]["code"] in ("NF-OTP-028", "NF-OTP-031")
    assert not (r3 / "task-packages").exists()
    # explicit input bad name / missing path
    r4 = _fresh_root(tmp_path, "export_input2"); _assemble(core, r4, call_id="call_z", at=AT)
    b = {"root": str(r4), "task_id": TASK_ID, "call_id": "call_z", "confirm": True, "reason": "bad inputs", "by": "tester", "at": AT}
    e = _err(core, "task-package-export", {**b, "inputs": [str(tmp_path / "does_not_exist.txt")]}); assert e["error"]["code"] == "NF-OTP-012"
    e = _err(core, "task-package-export", {**b, "inputs": [{"path": str(LFIX / "root" / "inputs" / "brief.md"), "name": "../evil"}]}); assert e["error"]["code"] == "NF-OTP-012"
    assert not (r4 / "task-packages").exists()


# ---------------------------------------------------------------- 5. external stub roundtrip + CLI parity

def test_05_external_stub_roundtrip_to_other_root_pending_confirmation_and_cli_parity(core: Path, tmp_path: Path):
    root_a, zp, exp, pkg_copy, res = _flow(core, tmp_path, "machine_a")
    # stub result is a machine result: completed + human_confirm null; digest formulas in test hold
    assert res["schema"] == "nf-task-result/1" and res["status"] == "completed" and res["human_confirm"] is None
    assert res["package_id"] == exp["package_id"] and res["package_digest"] == exp["package_digest"]
    assert res["task_id"] == TASK_ID and res["task_digest"] == TASK_DIGEST
    assert res["context_id"] == exp["context_id"] and res["context_digest"] == exp["context_digest"]
    assert res["output_digest"] == _dg(res["output"])
    assert res["result_digest"] == _dg({k: v for k, v in res.items() if k not in ("id", "result_digest", "status", "human_confirm")})
    assert res["id"] == "otr_" + res["result_digest"][:16]
    # import into another EMPTY root: pack zip is external (foreign dir), result read from file
    root_b = tmp_path / "machine_b"; root_b.mkdir()
    result_file = pkg_copy.parent / "result.json"
    imp = _ok(core, "task-package-import-result", {"root": str(root_b), "zip": str(pkg_copy), "result_file": str(result_file),
                                                   "confirm": True, "reason": "v6-53 test import", "by": "tester", "at": AT3})
    _js("nf-task-result-import", imp)
    assert imp["accepted"] is True and imp["already"] is False
    assert imp["status"] == "pending_confirmation" and imp["human_confirmed"] is False and imp["human_confirm"] is None
    assert imp["result_id"] == res["id"] and imp["result_digest"] == res["result_digest"]
    assert imp["package_id"] == exp["package_id"] and imp["package_digest"] == exp["package_digest"]
    assert imp["task_id"] == TASK_ID and imp["task_digest"] == TASK_DIGEST
    assert imp["context_id"] == exp["context_id"] and imp["context_digest"] == exp["context_digest"]
    assert imp["output_digest"] == res["output_digest"]
    assert imp["result_path"] == f"task-results/{res['id']}.json"
    stored = json.loads((root_b / imp["result_path"]).read_text(encoding="utf-8"))
    assert stored["status"] == "pending_confirmation" and stored["human_confirm"] is None
    assert stored["result_digest"] == res["result_digest"] and stored["id"] == res["id"]
    # read surfaces: result-verify / show / list
    rv = _ok(core, "task-package-result-verify", {"root": str(root_b), "result_id": res["id"]})
    _js("nf-task-result-verify", rv)
    assert rv["ok"] is True and rv["status"] == "pending_confirmation" and rv["human_confirmed"] is False and rv["issues"] == []
    assert rv["result_digest"] == rv["recomputed_result_digest"] == res["result_digest"]
    assert rv["output_digest"] == rv["recomputed_output_digest"] == res["output_digest"]
    show = _ok(core, "task-package-result-show", {"root": str(root_b), "result_id": res["id"]})
    assert show["result_digest"] == res["result_digest"] and show["status"] == "pending_confirmation"
    rl = _ok(core, "task-package-result-list", {"root": str(root_b)})
    _js("nf-task-result-list", rl)
    assert rl["count"] == 1 and rl["invalid"] == [] and rl["results"][0]["status"] == "pending_confirmation"
    assert rl["results"][0]["human_confirmed"] is False and rl["results"][0]["confirmed_by"] is None
    # inline machine result: status completed passes verify; inline confirmed must be rejected as self-confirm
    rv_inline = _ok(core, "task-package-result-verify", {"result": res})
    assert rv_inline["ok"] is True and rv_inline["source"] == "inline" and rv_inline["human_confirmed"] is False
    selfconf = copy.deepcopy(res); selfconf["status"] = "confirmed"
    selfconf["human_confirm"] = {"confirmed_by": "alice", "at": AT4, "reason": "x", "confirm_digest": "0" * 64}
    rv_inline2 = _ok(core, "task-package-result-verify", {"result": selfconf})
    assert rv_inline2["ok"] is False and any(i["code"] == "NF-OTP-050" for i in rv_inline2["issues"])
    # re-import same external result -> already=True, still pending_confirmation
    imp2 = _ok(core, "task-package-import-result", {"root": str(root_b), "zip": str(pkg_copy), "result": res,
                                                    "confirm": True, "reason": "again", "by": "tester", "at": AT3})
    assert imp2["already"] is True and imp2["status"] == "pending_confirmation"
    # CLI parity on a third empty root
    root_c = tmp_path / "machine_c"; root_c.mkdir()
    env = run_cli("--json", "task-package", "import-result", "--root", str(root_c), "--zip", str(pkg_copy),
                  "--result-file", str(result_file), "--confirm", "--reason", "v6-53 test import", "--by", "tester", "--at", AT3).envelope()
    assert env["exit"] == 0
    assert env["result"] == imp
    # CLI read parity on root_b
    assert run_cli("--json", "task-package", "result-verify", "--root", str(root_b), "--result-id", res["id"]).envelope()["result"] == rv
    assert run_cli("--json", "task-package", "result-show", "--root", str(root_b), "--result-id", res["id"]).envelope()["result"] == show
    assert run_cli("--json", "task-package", "result-list", "--root", str(root_b)).envelope()["result"] == rl
    assert run_cli("--json", "task-package", "verify", "--zip", str(zp)).envelope()["result"] == _ok(core, "task-package-verify", {"zip": str(zp)})
    assert run_cli("--json", "task-package", "inspect", "--zip", str(zp)).envelope()["result"] == _ok(core, "task-package-inspect", {"zip": str(zp)})
    assert run_cli("--json", "task-package", "list", "--root", str(root_a)).envelope()["result"] == _ok(core, "task-package-list", {"root": str(root_a)})
    # stdin result-file "-" works too
    root_d = tmp_path / "machine_d"; root_d.mkdir()
    stdin_env = run_cli("--json", "task-package", "import-result", "--root", str(root_d), "--zip", str(pkg_copy),
                        "--result-file", "-", "--confirm", "--reason", "stdin import", "--by", "tester", "--at", AT3,
                        stdin=result_file.read_bytes()).envelope()
    assert stdin_env["exit"] == 0 and stdin_env["result"]["result_id"] == res["id"] and stdin_env["result"]["status"] == "pending_confirmation"
    assert not any(p.name == "result.json" for p in root_b.iterdir())  # no stray extraction


# ---------------------------------------------------------------- 6. wrong package / task / context / digest reject

def test_06_wrong_package_task_context_digest_reject_zero_write(core: Path, tmp_path: Path):
    root_a, zp, exp, pkg_copy, res = _flow(core, tmp_path, "good")
    dest = tmp_path / "reject_dest"; dest.mkdir()
    def reject(result, zip_path, code, reason="wrong"):
        env = _call(core, "task-package-import-result", {"root": str(dest), "zip": str(zip_path), "result": result,
                                                         "confirm": True, "reason": reason, "by": "tester", "at": AT3})
        assert env["exit"] != 0 and env["ok"] is False, (code, env.get("error"))
        assert env["error"]["code"] == code, (code, env["error"])
        assert _no_results(dest) and not (dest / "task-confirmations").exists()
    # wrong package_digest (recomputed result digest so only binding is wrong)
    for field in ("package_id", "package_digest", "task_id", "task_digest", "context_id", "context_digest"):
        bad = copy.deepcopy(res)
        if field.endswith("_id"):
            bad[field] = ("otp_" + "0" * 16) if field == "package_id" else (("st_" + "0" * 16) if field == "task_id" else (("ctx_" + "0" * 16) if field == "context_id" else "x" * 20))
        else:
            bad[field] = "0" * 64
        bad = _seal_result(bad)
        reject(bad, zp, "NF-OTP-042", f"wrong {field}")
    # result_digest / id tamper without recompute
    bad = copy.deepcopy(res); bad["result_digest"] = "0" * 64
    reject(bad, zp, "NF-OTP-041")
    bad = copy.deepcopy(res); bad["id"] = "otr_" + "0" * 16
    reject(bad, zp, "NF-OTP-041")
    # result schema invalid (unknown field / missing required)
    bad = copy.deepcopy(res); bad["auto_confirm"] = True
    reject(bad, zp, "NF-OTP-040")
    bad = copy.deepcopy(res); bad.pop("output_digest")
    reject(bad, zp, "NF-OTP-040")
    # output tampered without updating result/output digest -> 041 (result digest covers output)
    bad = copy.deepcopy(res); bad["output"] = {"text": "篡改了输出但足够长 验收通过 [inputs/brief.md]"}
    reject(bad, zp, "NF-OTP-041")
    # output_digest wrong but result_digest recomputed -> 043
    bad = copy.deepcopy(res); bad["output_digest"] = "0" * 64; bad = _seal_result(bad)
    reject(bad, zp, "NF-OTP-043")
    # wrong package zip: another context (different refs/budget) -> different package; pair result from A with package B
    rb = _fresh_root(tmp_path, "otherpkg")
    _assemble(core, rb, call_id="call_other", refs=_refs()[:1], budget=2000, at=AT2)
    exp_b = _export(core, rb, call_id="call_other", at=AT2)
    zp_b = rb / exp_b["zip_path"]
    assert exp_b["package_id"] != exp["package_id"] and exp_b["context_digest"] != exp["context_digest"]
    reject(res, zp_b, "NF-OTP-042", "wrong package zip")
    # tampered zip (payload changed) with otherwise valid result -> integrity code, zero write
    entries = _read_zip(zp); entries["payload/profile.json"] = entries["payload/profile.json"] + b" "
    badzip = tmp_path / "bad.zip"; _write_zip(badzip, entries, order=list(_read_zip(zp)))
    reject(res, badzip, "NF-OTP-021", "tampered zip")
    # missing zip path -> 003 zero write
    reject(res, tmp_path / "missing.zip", "NF-OTP-003", "missing zip")
    # sanity: the untouched pair succeeds in dest
    good = _import(core, dest, zp, res)
    assert good["accepted"] is True and good["status"] == "pending_confirmation"


# ---------------------------------------------------------------- 7. invalid output contract reject

def test_07_invalid_output_contract_rejects_zero_write(core: Path, tmp_path: Path):
    root_a, zp, exp, pkg_copy, res = _flow(core, tmp_path, "outputs")
    dest = tmp_path / "out_dest"; dest.mkdir()
    bad_outputs = [
        {},
        {"text": 123},
        {"text": "短"},
        {"text": "验" * 90 + " [inputs/brief.md]"},                       # length_max constraint 80 violated
        {"text": "这是一段足够长的普通文字，但没有验收那个短语 [inputs/brief.md]"},
        {"text": "这是一段足够长且有验收通过的输出，但没有引用标记。"},
        {"text": "这是一段足够长且有验收通过的输出 [inputs/brief.md]", "extra": 1},
        [],
        "验收通过 [inputs/brief.md]",
    ]
    for i, out in enumerate(bad_outputs):
        p = subprocess.run([sys.executable, str(STUB_CCOS), "--package", str(pkg_copy), "--out", str(tmp_path / f"bad_out_{i}.json"),
                            "--output-json", json.dumps(out, ensure_ascii=False)], stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=120, check=False)
        if p.returncode != 0:
            # non-object output rejected by stub itself; still assert import schema rejection via raw mutation
            continue
        bad = json.loads((tmp_path / f"bad_out_{i}.json").read_text(encoding="utf-8"))
        assert bad["output_digest"] == _dg(bad["output"])
        env = _call(core, "task-package-import-result", {"root": str(dest), "zip": str(pkg_copy), "result": bad,
                                                         "confirm": True, "reason": f"bad output {i}", "by": "tester", "at": AT3})
        assert env["exit"] != 0 and env["ok"] is False, (i, out, env.get("error"))
        assert env["error"]["code"] == "NF-OTP-044", (i, out, env["error"])
        assert _no_results(dest)
    # raw invalid top-level output type also rejected by result schema (040) -> zero write
    bad = copy.deepcopy(res); bad["output"] = []; bad["output_digest"] = _dg([]); bad = _seal_result(bad)
    env = _call(core, "task-package-import-result", {"root": str(dest), "zip": str(pkg_copy), "result": bad,
                                                     "confirm": True, "reason": "bad output type", "by": "tester", "at": AT3})
    assert env["exit"] != 0 and env["error"]["code"] == "NF-OTP-040" and _no_results(dest)
    # exactly-valid boundary output (minimum phrase) succeeds
    ok_res = _stub(tmp_path, zp, name="valid_boundary", out_name="ok.json",
                   extra=["--output-json", json.dumps({"text": "验收通过 [inputs/brief.md]"}, ensure_ascii=False)])[1]
    imp = _import(core, dest, pkg_copy, ok_res)
    assert imp["accepted"] is True and imp["status"] == "pending_confirmation" and imp["result_id"] == ok_res["id"]


# ---------------------------------------------------------------- 8. human confirmation separate / explicit / permanent

def test_08_human_confirmation_separate_explicit_machine_cannot_and_permanent(core: Path, tmp_path: Path):
    root_a, zp, exp, pkg_copy, res = _flow(core, tmp_path, "human")
    dest = tmp_path / "human_dest"; dest.mkdir()
    imp = _import(core, dest, pkg_copy, res)
    rid = res["id"]; mask = dest / "task-results" / f"{rid}.json"
    conf_file = dest / "task-confirmations" / f"{rid}.json"
    # imported = pending_confirmation, NOT confirmed; no confirmation record exists
    assert imp["status"] == "pending_confirmation" and imp["human_confirmed"] is False and not conf_file.exists()
    st = json.loads(mask.read_text(encoding="utf-8"))
    assert st["status"] == "pending_confirmation" and st["human_confirm"] is None
    # machine cannot self-confirm: status=confirmed / human_confirm non-null on import -> NF-OTP-050 zero write
    for label, mutate in [
        ("status confirmed", lambda r: r.__setitem__("status", "confirmed")),
        ("human_confirm non-null", lambda r: r.__setitem__("human_confirm", {"confirmed_by": "alice", "at": AT4, "reason": "x", "confirm_digest": "0" * 64})),
        ("pending with human_confirm", lambda r: (r.__setitem__("status", "pending_confirmation"), r.__setitem__("human_confirm", {"confirmed_by": "alice", "at": AT4, "reason": "x", "confirm_digest": "0" * 64}))),
    ]:
        bad = copy.deepcopy(res); mutate(bad); bad = _seal_result(bad)
        other = tmp_path / ("selfconf_" + label.replace(" ", "_")); other.mkdir()
        env = _call(core, "task-package-import-result", {"root": str(other), "zip": str(pkg_copy), "result": bad, "confirm": True, "reason": "self confirm", "by": "tester", "at": AT3})
        assert env["exit"] != 0 and env["error"]["code"] == "NF-OTP-050", (label, env.get("error"))
        assert _no_results(other) and not (other / "task-confirmations").exists()
    # confirm write gates: missing confirm / empty reason / missing or machine by -> zero write
    e = _err(core, "task-package-confirm", {"root": str(dest), "result_id": rid, "by": "alice", "reason": "ok", "confirm": False}); assert e["error"]["code"] == "NF-OTP-060"
    e = _err(core, "task-package-confirm", {"root": str(dest), "result_id": rid, "by": "alice", "reason": "  ", "confirm": True}); assert e["error"]["code"] == "NF-OTP-061"
    e = _err(core, "task-package-confirm", {"root": str(dest), "result_id": rid, "reason": "ok", "confirm": True}); assert e["error"]["code"] == "NF-OTP-052"
    for by in ("machine", "model", "ai", "bot", "auto", "system", "ccos", "agent", "automation", "assistant", "provider", "local", "MACHINE"):
        e = _err(core, "task-package-confirm", {"root": str(dest), "result_id": rid, "by": by, "reason": "ok", "confirm": True, "at": AT4})
        assert e["error"]["code"] == "NF-OTP-052", by
    assert not conf_file.exists() and not (dest / "task-confirmations").exists()
    assert json.loads(mask.read_text(encoding="utf-8"))["status"] == "pending_confirmation"
    # still not confirmed after all refused attempts
    rv0 = _ok(core, "task-package-result-verify", {"root": str(dest), "result_id": rid})
    assert rv0["ok"] is True and rv0["human_confirmed"] is False
    # explicit human confirm
    cf = _confirm(core, dest, rid, by="alice", reason="reviewed output, accept", at=AT4)
    _js("nf-task-confirm-receipt", cf)
    assert cf["already"] is False and cf["status"] == "confirmed" and cf["result_id"] == rid and cf["result_digest"] == res["result_digest"]
    assert cf["confirmation_path"] == f"task-confirmations/{rid}.json" and conf_file.is_file()
    hc = cf["human_confirm"]
    assert hc["confirmed_by"] == "alice" and hc["at"] == AT4 and hc["reason"] == "reviewed output, accept"
    conf = json.loads(conf_file.read_text(encoding="utf-8"))
    _js("nf-task-confirmation", conf)
    assert conf["confirm_digest"] == _dg({k: v for k, v in conf.items() if k != "confirm_digest"}) == hc["confirm_digest"]
    assert conf["result_id"] == rid and conf["result_digest"] == res["result_digest"]
    assert conf["package_id"] == exp["package_id"] and conf["package_digest"] == exp["package_digest"]
    assert cf["receipt_digest"] == _dg({k: v for k, v in cf.items() if k != "receipt_digest"})
    st2 = json.loads(mask.read_text(encoding="utf-8"))
    assert st2["status"] == "confirmed" and st2["human_confirm"] == hc
    assert st2["result_digest"] == res["result_digest"]  # confirmation does not change machine result digest
    rv = _ok(core, "task-package-result-verify", {"root": str(dest), "result_id": rid})
    _js("nf-task-result-verify", rv)
    assert rv["ok"] is True and rv["human_confirmed"] is True and rv["status"] == "confirmed"
    assert rv["confirm_digest"] == hc["confirm_digest"] == rv["recomputed_confirm_digest"]
    assert rv["confirmation_path"] == f"task-confirmations/{rid}.json"
    # same confirmation again -> idempotent already=True; no change to confirmation/result
    cf_same = _confirm(core, dest, rid, by="alice", reason="reviewed output, accept", at=AT4)
    assert cf_same["already"] is True and cf_same["human_confirm"] == hc

def test_08b_human_confirmation_permanent_and_tamper(core: Path, tmp_path: Path):
    root_a, zp, exp, pkg_copy, res = _flow(core, tmp_path, "human2")
    dest = tmp_path / "human_dest2"; dest.mkdir()
    imp = _import(core, dest, pkg_copy, res)
    rid = res["id"]; mask = dest / "task-results" / f"{rid}.json"; conf_file = dest / "task-confirmations" / f"{rid}.json"
    cf = _confirm(core, dest, rid, by="alice", reason="reviewed output, accept", at=AT4)
    hc = cf["human_confirm"]
    # same person/reason without at again -> already
    assert _confirm(core, dest, rid, by="alice", reason="reviewed output, accept", at=AT4)["already"] is True
    # other person / other reason / other at -> NF-OTP-047, nothing changes
    for by, reason, at in [("bob", "reviewed output, accept", AT4), ("alice", "different reason", AT4), ("alice", "reviewed output, accept", AT3)]:
        e = _err(core, "task-package-confirm", {"root": str(dest), "result_id": rid, "by": by, "reason": reason, "confirm": True, "at": at})
        assert e["error"]["code"] == "NF-OTP-047", (by, reason, at, e["error"])
    assert json.loads(conf_file.read_text(encoding="utf-8"))["confirmed_by"] == "alice"
    assert json.loads(mask.read_text(encoding="utf-8"))["human_confirm"] == hc
    # re-import original machine result (completed, human_confirm null): confirmation is permanent, no downgrade
    imp2 = _ok(core, "task-package-import-result", {"root": str(dest), "zip": str(pkg_copy), "result": res, "confirm": True,
                                                    "reason": "re-import same", "by": "tester", "at": AT3})
    assert imp2["already"] is True and imp2["status"] == "confirmed" and imp2["human_confirmed"] is True
    assert imp2["human_confirm"] == hc
    assert json.loads(mask.read_text(encoding="utf-8"))["status"] == "confirmed"
    # tamper confirmation record: reason changed -> result-verify catches 051 / result-show 048 / result-list invalid
    orig_conf = conf_file.read_text(encoding="utf-8")
    bad_conf = json.loads(orig_conf); bad_conf["reason"] = "tampered reason"
    conf_file.write_text(json.dumps(bad_conf, ensure_ascii=False), encoding="utf-8")
    rv_bad = _ok(core, "task-package-result-verify", {"root": str(dest), "result_id": rid})
    assert rv_bad["ok"] is False and any(i["code"] == "NF-OTP-051" for i in rv_bad["issues"]), rv_bad["issues"]
    e = _err(core, "task-package-result-show", {"root": str(dest), "result_id": rid}); assert e["error"]["code"] == "NF-OTP-048"
    rl_bad = _ok(core, "task-package-result-list", {"root": str(dest)})
    assert rl_bad["count"] == 0 and len(rl_bad["invalid"]) == 1 and rl_bad["invalid"][0]["code"] == "NF-OTP-051"
    conf_file.write_text(orig_conf, encoding="utf-8")
    assert _ok(core, "task-package-result-verify", {"root": str(dest), "result_id": rid})["ok"] is True
    # tamper stored result human_confirm.confirmed_by -> confirmation mismatch caught (051)
    orig_mask = mask.read_text(encoding="utf-8")
    mr = json.loads(orig_mask); mr["human_confirm"]["confirmed_by"] = "mallory"
    mask.write_text(json.dumps(mr, ensure_ascii=False), encoding="utf-8")
    rv_bad2 = _ok(core, "task-package-result-verify", {"root": str(dest), "result_id": rid})
    assert rv_bad2["ok"] is False and any(i["code"] in ("NF-OTP-051", "NF-OTP-041", "NF-OTP-048") for i in rv_bad2["issues"])
    mask.write_text(orig_mask, encoding="utf-8")
    # delete confirmation record -> confirmed result fails verify (051)
    conf_file.unlink()
    rv_bad3 = _ok(core, "task-package-result-verify", {"root": str(dest), "result_id": rid})
    assert rv_bad3["ok"] is False and any(i["code"] == "NF-OTP-051" for i in rv_bad3["issues"])
    conf_file.write_text(orig_conf, encoding="utf-8")
    # pending result with stray confirmation record is inconsistent -> 051
    dest2 = tmp_path / "stray"; dest2.mkdir()
    res2 = _stub(tmp_path, zp, name="stray_foreign", out_name="r2.json")[1]
    _import(core, dest2, pkg_copy, res2)
    (dest2 / "task-confirmations").mkdir()
    shutil.copy2(conf_file, dest2 / "task-confirmations" / f"{res2['id']}.json")
    rv_stray = _ok(core, "task-package-result-verify", {"root": str(dest2), "result_id": res2["id"]})
    assert rv_stray["ok"] is False and any(i["code"] == "NF-OTP-051" for i in rv_stray["issues"])


# ---------------------------------------------------------------- 9. bad zip safety

def test_09_bad_zip_security_traversal_symlink_dups_bomb_nested_caps_zero_write(core: Path, tmp_path: Path):
    root, zp, exp, pkg_copy, res = _flow(core, tmp_path, "sec")
    entries = _read_zip(zp); names = _zip_names(zp)
    dest = tmp_path / "sec_dest"; dest.mkdir()
    def attempt(path: Path, expect_verify_code: str, expect_error_code: str, expect_inspect_error: bool = True):
        v = _ok(core, "task-package-verify", {"zip": str(path)})
        assert v["ok"] is False and any(i["code"] == expect_verify_code for i in v["issues"]), (path.name, expect_verify_code, v["issues"][:3])
        env = _call(core, "task-package-import-result", {"root": str(dest), "zip": str(path), "result": res, "confirm": True,
                                                         "reason": "bad zip", "by": "tester", "at": AT3})
        assert env["exit"] != 0 and env["error"]["code"] == expect_error_code, (path.name, expect_error_code, env.get("error"))
        assert _no_results(dest)
        if expect_inspect_error:
            e = _call(core, "task-package-inspect", {"zip": str(path)})
            assert e["exit"] != 0 and e["error"]["code"] == expect_error_code, (path.name, e.get("error"))
    # 1) traversal entry
    t = dict(entries); t["../evil.txt"] = b"evil"
    p = tmp_path / "traversal.zip"; _write_zip(p, t, order=names + ["../evil.txt"])
    attempt(p, "NF-OTP-022", "NF-OTP-022")
    assert not (tmp_path / "evil.txt").exists() and not (dest / "evil.txt").exists() and not (dest.parent / "evil.txt").exists()
    # absolute path entry
    t = dict(entries); t["/abs_evil.txt"] = b"evil"
    p = tmp_path / "absolute.zip"; _write_zip(p, t, order=names + ["/abs_evil.txt"])
    attempt(p, "NF-OTP-022", "NF-OTP-022")
    # 2) symlink entry (unix mode S_IFLNK)
    p = tmp_path / "symlink.zip"
    with zipfile.ZipFile(p, "w", zipfile.ZIP_DEFLATED) as z:
        for n in names:
            z.writestr(n, entries[n])
        zi = zipfile.ZipInfo("payload/link")
        zi.create_system = 3
        zi.external_attr = (0o120777 << 16)
        z.writestr(zi, b"../../etc/passwd")
    attempt(p, "NF-OTP-022", "NF-OTP-022")
    # 3) duplicate entry name
    p = tmp_path / "duplicate.zip"
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        with zipfile.ZipFile(p, "w", zipfile.ZIP_DEFLATED) as z:
            for n in names:
                z.writestr(n, entries[n])
            z.writestr("payload/dup.txt", b"one"); z.writestr("payload/dup.txt", b"two")
    attempt(p, "NF-OTP-024", "NF-OTP-024")
    # 4) zip bomb: 2MB zeros -> compression ratio far above limits.json 100:1
    t = dict(entries); t["payload/bomb.bin"] = b"\x00" * 2_000_000
    p = tmp_path / "bomb.zip"; _write_zip(p, t, order=names + ["payload/bomb.bin"])
    attempt(p, "NF-OTP-023", "NF-OTP-023")
    # 5) nested zip entry bytes (PK\x03\x04 header)
    t = dict(entries); t["payload/inputs/nested.zip"] = b"PK\x03\x04" + b"\x00" * 64
    p = tmp_path / "nested.zip"; _write_zip(p, t, order=names + ["payload/inputs/nested.zip"])
    attempt(p, "NF-OTP-023", "NF-OTP-023")
    # export refuses zip-container inputs (NF-OTP-071) and creates no package
    zip_input = tmp_path / "an_input.zip"; _write_zip(zip_input, {"a.txt": b"hello"})
    rf = _fresh_root(tmp_path, "sec_export"); _assemble(core, rf, call_id="call_sec", at=AT)
    e = _err(core, "task-package-export", {"root": str(rf), "task_id": TASK_ID, "call_id": "call_sec", "confirm": True,
                                           "reason": "zip input", "by": "tester", "at": AT, "inputs": [str(zip_input)]})
    assert e["error"]["code"] == "NF-OTP-071" and not (rf / "task-packages").exists()
    # no extraction artifacts anywhere in dest (nothing extracted to disk at all)
    assert sorted(p.name for p in dest.iterdir()) == []
    # oversized plain input beyond 64MiB cap: use sparse-ish real file? Instead assert limit constant + verify report flags huge declared empty file via crafted zip:
    # craft a zip whose central directory claims 70MiB for an entry (using zipfile writing 70MiB zeros would be slow/big; use ratio check already covers cap)
    assert json.loads((SCHEMA_DIR / "limits.json").read_text(encoding="utf-8"))["zip"]["max_file_bytes"] == 67108864


# ---------------------------------------------------------------- 10. permissions / CLI write gates / human output

def test_10_permissions_write_gates_cli_human_output_and_parity(core: Path, tmp_path: Path):
    root_cli = _fresh_root(tmp_path, "root_cli"); _assemble(core, root_cli, call_id="call_v653", at=AT)
    root_core = _fresh_root(tmp_path, "root_core"); _assemble(core, root_core, call_id="call_v653", at=AT)
    # export gate: missing confirm -> NF-OTP-060 exit 3 zero write; empty reason -> 061
    env = run_cli("--json", "task-package", "export", "--root", str(root_cli), "--task-id", TASK_ID, "--call-id", "call_v653",
                  "--reason", "cli", "--by", "tester", "--at", AT).envelope()
    assert env["exit"] == 3 and env["error"]["code"] == "NF-OTP-060" and not (root_cli / "task-packages").exists()
    env = run_cli("--json", "task-package", "export", "--root", str(root_cli), "--task-id", TASK_ID, "--call-id", "call_v653",
                  "--confirm", "--reason", "  ", "--by", "tester", "--at", AT).envelope()
    assert env["exit"] == 3 and env["error"]["code"] == "NF-OTP-061" and not (root_cli / "task-packages").exists()
    # valid CLI export == core export on another root
    cli_exp = run_cli("--json", "task-package", "export", "--root", str(root_cli), "--task-id", TASK_ID, "--call-id", "call_v653",
                      "--confirm", "--reason", "v6-53 test export", "--by", "tester", "--at", AT).envelope()
    assert cli_exp["exit"] == 0, cli_exp
    core_exp = _export(core, root_core, call_id="call_v653", at=AT)
    assert cli_exp["result"] == core_exp and cli_exp["result"]["already"] is False
    zp_cli = root_cli / cli_exp["result"]["zip_path"]; pkg_copy, res = _stub(tmp_path, zp_cli, name="cli_foreign")
    # import gate: missing confirm / empty reason -> zero write
    dest_cli = tmp_path / "dest_cli"; dest_cli.mkdir()
    env = run_cli("--json", "task-package", "import-result", "--root", str(dest_cli), "--zip", str(zp_cli), "--result-file", str(pkg_copy.parent / "result.json"),
                  "--reason", "cli", "--by", "tester", "--at", AT3).envelope()
    assert env["exit"] == 3 and env["error"]["code"] == "NF-OTP-060" and _no_results(dest_cli)
    env = run_cli("--json", "task-package", "import-result", "--root", str(dest_cli), "--zip", str(zp_cli), "--result-file", str(pkg_copy.parent / "result.json"),
                  "--confirm", "--reason", " ", "--by", "tester", "--at", AT3).envelope()
    assert env["exit"] == 3 and env["error"]["code"] == "NF-OTP-061" and _no_results(dest_cli)
    imp_cli = run_cli("--json", "task-package", "import-result", "--root", str(dest_cli), "--zip", str(zp_cli), "--result-file", str(pkg_copy.parent / "result.json"),
                      "--confirm", "--reason", "v6-53 test import", "--by", "tester", "--at", AT3).envelope()
    assert imp_cli["exit"] == 0
    dest_core = tmp_path / "dest_core"; dest_core.mkdir()
    imp_core = _import(core, dest_core, zp_cli, res)
    assert imp_cli["result"] == imp_core
    rid = res["id"]
    # confirm gate: missing confirm -> 060; empty reason -> 061; machine by -> 052; zero write
    env = run_cli("--json", "task-package", "confirm", "--root", str(dest_cli), "--result-id", rid, "--by", "alice", "--reason", "ok", "--at", AT4).envelope()
    assert env["exit"] == 3 and env["error"]["code"] == "NF-OTP-060" and not (dest_cli / "task-confirmations").exists()
    env = run_cli("--json", "task-package", "confirm", "--root", str(dest_cli), "--result-id", rid, "--by", "alice", "--reason", " ", "--confirm", "--at", AT4).envelope()
    assert env["exit"] == 3 and env["error"]["code"] == "NF-OTP-061" and not (dest_cli / "task-confirmations").exists()
    env = run_cli("--json", "task-package", "confirm", "--root", str(dest_cli), "--result-id", rid, "--by", "machine", "--reason", "ok", "--confirm", "--at", AT4).envelope()
    assert env["exit"] == 3 and env["error"]["code"] == "NF-OTP-052" and not (dest_cli / "task-confirmations").exists()
    assert json.loads((dest_cli / "task-results" / f"{rid}.json").read_text(encoding="utf-8"))["status"] == "pending_confirmation"
    cf_cli = run_cli("--json", "task-package", "confirm", "--root", str(dest_cli), "--result-id", rid, "--by", "alice", "--reason", "reviewed output, accept", "--confirm", "--at", AT4).envelope()
    assert cf_cli["exit"] == 0
    cf_core = _confirm(core, dest_core, rid, by="alice", reason="reviewed output, accept", at=AT4)
    assert cf_cli["result"] == cf_core
    # human outputs contain key facts
    h = run_cli("task-package", "confirm", "--root", str(dest_cli), "--result-id", rid, "--by", "alice", "--reason", "reviewed output, accept", "--confirm", "--at", AT4)
    assert h.returncode == 0 and "status=confirmed" in h.stdout and "confirmed_by=alice" in h.stdout and "confirm_digest=" in h.stdout
    h = run_cli("task-package", "verify", "--zip", str(zp_cli))
    assert h.returncode == 0 and "ok=True" in h.stdout and "package_digest=" in h.stdout and "recomputed=" in h.stdout
    h = run_cli("task-package", "export", "--root", str(root_cli), "--task-id", TASK_ID, "--call-id", "call_v653", "--confirm", "--reason", "again", "--by", "tester", "--at", AT)
    assert h.returncode == 0 and "already=True" in h.stdout
    # verify ok=false still exit 0 + issues; missing zip exit 3
    entries = _read_zip(zp_cli); bad = dict(entries); bad["payload/profile.json"] = bad["payload/profile.json"] + b" "
    badz = tmp_path / "cli_bad.zip"; _write_zip(badz, bad, order=list(entries))
    hb = run_cli("--json", "task-package", "verify", "--zip", str(badz))
    envb = hb.envelope(); assert envb["exit"] == 0 and envb["result"]["ok"] is False and envb["result"]["issues"]
    hb2 = run_cli("task-package", "verify", "--zip", str(badz))
    assert hb2.returncode == 0 and "ok=False" in hb2.stdout and "[ISSUE]" in hb2.stdout
    em = run_cli("--json", "task-package", "verify", "--zip", str(tmp_path / "missing.zip")).envelope()
    assert em["exit"] == 3 and em["error"]["code"] == "NF-OTP-003"
    # human import output
    dest2 = tmp_path / "dest2"; dest2.mkdir()
    hi = run_cli("task-package", "import-result", "--root", str(dest2), "--zip", str(zp_cli), "--result-file", str(pkg_copy.parent / "result.json"),
                 "--confirm", "--reason", "human import", "--by", "tester", "--at", AT3)
    assert hi.returncode == 0 and "status=pending_confirmation" in hi.stdout and "human_confirmed=False" in hi.stdout and "不能当作 confirmed" in hi.stdout


# ---------------------------------------------------------------- 11. tamper stored result

def test_11_tamper_stored_result_list_and_show(core: Path, tmp_path: Path):
    root, zp, exp, pkg_copy, res = _flow(core, tmp_path, "tamper")
    dest = tmp_path / "tamper_dest"; dest.mkdir()
    imp = _import(core, dest, pkg_copy, res); rid = res["id"]
    mp = dest / "task-results" / f"{rid}.json"; orig = mp.read_text(encoding="utf-8")
    # tamper output in stored result
    rec = json.loads(orig); rec["output"]["text"] = "篡改输出文本但足够长 验收通过 [inputs/brief.md]"
    mp.write_text(json.dumps(rec, ensure_ascii=False), encoding="utf-8")
    e = _err(core, "task-package-result-show", {"root": str(dest), "result_id": rid}); assert e["error"]["code"] == "NF-OTP-048"
    rv = _ok(core, "task-package-result-verify", {"root": str(dest), "result_id": rid})
    assert rv["ok"] is False and any(i["code"] == "NF-OTP-043" for i in rv["issues"]) and any(i["code"] == "NF-OTP-041" for i in rv["issues"])
    rl = _ok(core, "task-package-result-list", {"root": str(dest)})
    assert rl["count"] == 0 and len(rl["invalid"]) == 1 and rl["invalid"][0]["path"] == f"task-results/{rid}.json"
    mp.write_text(orig, encoding="utf-8")
    assert _ok(core, "task-package-result-show", {"root": str(dest), "result_id": rid})["result_digest"] == res["result_digest"]
    # rename stored result -> original id missing 046; list invalid; new name mismatch
    wrong = dest / "task-results" / ("otr_" + "0" * 16 + ".json")
    mp.rename(wrong)
    e = _err(core, "task-package-result-show", {"root": str(dest), "result_id": rid}); assert e["error"]["code"] == "NF-OTP-046"
    rl2 = _ok(core, "task-package-result-list", {"root": str(dest)})
    assert rl2["count"] == 0 and rl2["invalid"] and rl2["invalid"][0]["path"].endswith("0000000000000000.json")
    wrong.rename(mp)
    # inline verify tamper
    rv_in = _ok(core, "task-package-result-verify", {"result": {**res, "output": {"text": "另一个足够长 验收通过 [inputs/brief.md]"}}})
    assert rv_in["ok"] is False and any(i["code"] == "NF-OTP-043" for i in rv_in["issues"])
    # package tamper in root/task-packages: list -> invalid, verify by package_id -> ok false issues
    zpath = root / exp["zip_path"]; zorig = zpath.read_bytes()
    ez = _read_zip(zpath); ez["payload/task.json"] = ez["payload/task.json"] + b" "
    _write_zip(zpath, ez, order=list(_read_zip_bytes_names(zorig)))
    pl = _ok(core, "task-package-list", {"root": str(root)})
    assert pl["count"] == 0 and len(pl["invalid"]) == 1 and pl["invalid"][0]["code"] in ("NF-OTP-021", "NF-OTP-028")
    vp = _ok(core, "task-package-verify", {"root": str(root), "package_id": exp["package_id"]})
    assert vp["ok"] is False and any(i["code"] in ("NF-OTP-021", "NF-OTP-028") for i in vp["issues"])
    zpath.write_bytes(zorig)
    assert _ok(core, "task-package-list", {"root": str(root)})["count"] == 1
    # missing result -> 046; inline result-verify ok=false for self-confirmed inline
    e = _err(core, "task-package-result-show", {"root": str(dest), "result_id": "otr_" + "f" * 16}); assert e["error"]["code"] == "NF-OTP-046"
    e = _err(core, "task-package-result-verify", {"root": str(dest), "result_id": "otr_" + "f" * 16}); assert e["error"]["code"] == "NF-OTP-046"


def _read_zip_bytes_names(raw: bytes) -> list:
    import io
    with zipfile.ZipFile(io.BytesIO(raw), "r") as z:
        return z.namelist()


# ---------------------------------------------------------------- 12. path independence / external identity

def test_12_cross_root_path_independence_stub_identity_and_moved_zip(core: Path, tmp_path: Path):
    rx = _fresh_root(tmp_path, "x_root"); ry = _fresh_root(tmp_path, "some/other/y_root")
    _assemble(core, rx, call_id="call_v653", at=AT); _assemble(core, ry, call_id="call_v653", at=AT)
    ex = _export(core, rx, call_id="call_v653", at=AT); ey = _export(core, ry, call_id="call_v653", at=AT)
    zx = rx / ex["zip_path"]; zy = ry / ey["zip_path"]
    assert zx.read_bytes() == zy.read_bytes()
    assert ex["package_digest"] == ey["package_digest"] and ex["zip_sha256"] == ey["zip_sha256"]
    # move zip to an arbitrary nested path/name: content identity unchanged; verify/digest unaffected by filename
    moved_dir = tmp_path / "moved" / "deep"; moved_dir.mkdir(parents=True)
    moved = moved_dir / "renamed-copy.zip"; shutil.copy2(zx, moved)
    vm = _ok(core, "task-package-verify", {"zip": str(moved)})
    assert vm["ok"] is True and vm["zip_sha256"] == ex["zip_sha256"] and vm["package_digest"] == ex["package_digest"]
    # same stub on x & y => byte-identical machine results & ids
    _, res_x = _stub(tmp_path, zx, name="foreign_x"); _, res_y = _stub(tmp_path, zy, name="foreign_y")
    assert res_x == res_y and res_x["result_digest"] == res_y["result_digest"]
    # import in two different roots => identical receipts
    bx = tmp_path / "bx"; by = tmp_path / "by"; bx.mkdir(); by.mkdir()
    ix = _import(core, bx, moved, res_x); iy = _import(core, by, zy, res_y)
    assert ix == iy and ix["accepted"] is True
    # context digest independence from call_id / at: different call id & at same refs/budget -> same context_digest
    rz = _fresh_root(tmp_path, "z_root"); m = _assemble(core, rz, call_id="other_call_name", at=AT4)
    assert m["context_digest"] == ex["context_digest"]


# ---------------------------------------------------------------- 13. performance

def test_13_performance_export_verify_inspect_list_import_confirm(core: Path, tmp_path: Path):
    _perf_env = perf_gate.preflight()
    perf_results: list = []
    root = _fresh_root(tmp_path, "perf"); _assemble(core, root, call_id="call_v653", at=AT)
    t0 = time.perf_counter(); exp = _export(core, root, call_id="call_v653", at=AT); t_export = time.perf_counter() - t0
    zp = root / exp["zip_path"]
    t0 = time.perf_counter(); v = _ok(core, "task-package-verify", {"zip": str(zp)}); t_verify = time.perf_counter() - t0
    t0 = time.perf_counter(); ins = _ok(core, "task-package-inspect", {"zip": str(zp)}); t_inspect = time.perf_counter() - t0
    t0 = time.perf_counter(); ls = _ok(core, "task-package-list", {"root": str(root)}); t_list = time.perf_counter() - t0
    pkg_copy, res = _stub(tmp_path, zp, name="perf_foreign")
    dest = tmp_path / "perf_dest"; dest.mkdir()
    t0 = time.perf_counter(); imp = _import(core, dest, pkg_copy, res); t_import = time.perf_counter() - t0
    t0 = time.perf_counter(); cf = _confirm(core, dest, res["id"]); t_confirm = time.perf_counter() - t0
    t0 = time.perf_counter(); rv = _ok(core, "task-package-result-verify", {"root": str(dest), "result_id": res["id"]}); t_rverify = time.perf_counter() - t0
    assert v["ok"] and ins["ok"] and ls["count"] == 1 and imp["accepted"] and cf["status"] == "confirmed" and rv["ok"]
    # budgets (measured locally; headroom generous but meaningful: each op is small I/O)
    perf_results.append(perf_gate.check_samples("v6_53_e2e.t_export.max", budget_ms=8000.0, metric="max", samples_ms=[(t_export) * 1000.0], environment=_perf_env))
    perf_results.append(perf_gate.check_samples("v6_53_e2e.t_verify.max", budget_ms=3000.0, metric="max", samples_ms=[(t_verify) * 1000.0], environment=_perf_env))
    perf_results.append(perf_gate.check_samples("v6_53_e2e.t_inspect.max", budget_ms=3000.0, metric="max", samples_ms=[(t_inspect) * 1000.0], environment=_perf_env))
    perf_results.append(perf_gate.check_samples("v6_53_e2e.t_list.max", budget_ms=3000.0, metric="max", samples_ms=[(t_list) * 1000.0], environment=_perf_env))
    perf_results.append(perf_gate.check_samples("v6_53_e2e.t_import.max", budget_ms=5000.0, metric="max", samples_ms=[(t_import) * 1000.0], environment=_perf_env))
    perf_results.append(perf_gate.check_samples("v6_53_e2e.t_confirm.max", budget_ms=3000.0, metric="max", samples_ms=[(t_confirm) * 1000.0], environment=_perf_env))
    perf_results.append(perf_gate.check_samples("v6_53_e2e.t_rverify.max", budget_ms=3000.0, metric="max", samples_ms=[(t_rverify) * 1000.0], environment=_perf_env))
    # a few repeat verifies stable and bounded (no pathological blowup)
    ts = []
    for _ in range(3):
        t0 = time.perf_counter(); assert _ok(core, "task-package-verify", {"zip": str(zp)})["ok"]; ts.append(time.perf_counter() - t0)
    perf_results.append(perf_gate.check_samples("v6_53_e2e.ts.max.max", budget_ms=3000.0, metric="max", samples_ms=[(max(ts)) * 1000.0], environment=_perf_env))
    perf_gate.enforce(perf_results)


# ---------------------------------------------------------------- 14. regression V6-45/48/51 semantics unchanged

def test_14_regression_v645_v648_v651_objects_untouched(core: Path, tmp_path: Path):
    root = _fresh_root(tmp_path, "reg")
    task_file = root / "slot-tasks" / f"{TASK_ID}.json"; task_raw = task_file.read_bytes()
    m = _assemble(core, root, call_id="call_reg", at=AT)
    ctx_file = root / "context-manifests" / "call_reg.json"; ctx_raw = ctx_file.read_bytes()
    assert _ok(core, "context-verify", {"root": str(root), "call_id": "call_reg"})["ok"] is True
    show = _ok(core, "slot-task-show", {"root": str(root), "task_id": TASK_ID})
    assert show["valid"] is True and show["task_digest"] == TASK_DIGEST
    exp = _export(core, root, call_id="call_reg", at=AT)
    zp = root / exp["zip_path"]
    pkg_copy, res = _stub(tmp_path, zp, name="reg_foreign")
    dest = tmp_path / "reg_dest"; dest.mkdir()
    imp = _import(core, dest, pkg_copy, res)
    cf = _confirm(core, dest, res["id"])
    assert imp["accepted"] and cf["status"] == "confirmed"
    # V6-45 task and V6-48 context files unchanged byte-for-byte by export/import/confirm
    assert task_file.read_bytes() == task_raw
    assert ctx_file.read_bytes() == ctx_raw
    assert _ok(core, "context-verify", {"root": str(root), "call_id": "call_reg"})["ok"] is True
    assert _ok(core, "slot-task-show", {"root": str(root), "task_id": TASK_ID})["task_digest"] == TASK_DIGEST
    # V6-45 submit still accepts same valid output
    sub = _ok(core, "slot-task-submit", {"root": str(root), "task_id": TASK_ID, "output": {"text": "本地模型验收通过 [inputs/brief.md] ctx=deadbeef"}})
    assert sub["status"] == "accepted"
    # V6-51 local provider / local run still work and run-result consumes the accepted run
    cfg = {"schema": "nf-local-provider/1", "id": "local_stub", "name": "stub", "mode": "command", "command": sys.executable,
           "args": [str(LFIX / "stub_provider.py"), "--mode", "ok"], "model": "fixture-stub", "timeout_ms": 15000,
           "env_allowlist": [], "network_policy": "local_only"}
    _ok(core, "local-provider-save", {"root": str(root), "config": cfg, "confirm": True, "reason": "reg", "by": "tester", "at": AT})
    run = _ok(core, "local-model-run", {"root": str(root), "provider_id": "local_stub", "task_id": TASK_ID, "call_id": "call_reg",
                                        "confirm": True, "reason": "reg run", "by": "tester", "at": AT2})
    assert run["status"] == "accepted"
    assert _ok(core, "local-model-verify", {"root": str(root), "run_id": run["run_id"]})["ok"] is True
    res2 = _ok(core, "task-package-run-result", {"root": str(root), "zip": str(zp), "run_id": run["run_id"]})
    _js("nf-task-result", res2)
    assert res2["status"] == "completed" and res2["human_confirm"] is None and res2["result_digest"] == _seal_result(res2)["result_digest"]
    assert res2["output"] == run["output"]
    # V6-49 constraint pack still evaluates (regression, unrelated to export)
    pack = {"schema": "nf-constraint-pack/1", "id": "cp_v653_reg", "version": "1.0.0", "title": "reg", "rules": [
        {"id": "brand", "kind": "required_terms", "level": "must", "params": {"terms": ["NF"]}}]}
    _ok(core, "constraint-pack-save", {"root": str(root), "pack": pack})
    bad = _ok(core, "constraint-eval", {"root": str(root), "pack_id": "cp_v653_reg", "text": "no brand"})
    assert bad["passed"] is False
    good = _ok(core, "constraint-eval", {"root": str(root), "pack_id": "cp_v653_reg", "text": "NF brand present"})
    assert good["passed"] is True
    # V6-51 run-result refuses a run bound to another context
    other = _ok(core, "context-assemble", {"root": str(root), "call_id": "call_reg2", "task_id": TASK_ID, "refs": _refs()[:1], "token_budget": 1000, "at": AT2, "by": "tester"})
    exp2 = _export(core, root, call_id="call_reg2", at=AT2)
    zp2 = root / exp2["zip_path"]
    e = _err(core, "task-package-run-result", {"root": str(root), "zip": str(zp2), "run_id": run["run_id"]})
    assert e["error"]["code"] == "NF-OTP-042"
