"""V6-20 离线包源静态契约：schema/错误码/公式/工具面/CLI/Studio/夹具/§10。"""

from __future__ import annotations

import json
import re
import xml.etree.ElementTree as ET
from pathlib import Path

from conftest import REPO

SCHEMA = REPO / "app" / "schema"
DRAFT = "https://json-schema.org/draft/2020-12/schema"
NAMES = [
    "nf-package-manifest", "nf-package-source", "nf-package-install", "nf-package-detail",
    "nf-package-installed-list", "nf-package-verify", "nf-package-audit", "nf-package-audit-list",
    "nf-package-operation",
]
READ_OPS = [
    "package-source-list", "package-source-show", "package-installed-list",
    "package-installed-show", "package-verify", "package-audit-list",
]
WRITE_OPS = ["package-install", "package-upgrade", "package-uninstall"]


def _load(name: str) -> dict:
    return json.loads((SCHEMA / (name + ".schema.json")).read_text(encoding="utf-8"))


def _walk(node):
    if isinstance(node, dict):
        yield node
        for v in node.values():
            yield from _walk(v)
    elif isinstance(node, list):
        for v in node:
            yield from _walk(v)


def _resolve(root, ref):
    cur = root
    for part in ref[2:].split("/"):
        cur = cur[part]
    return cur


def _src(rel: str) -> str:
    return (REPO / rel).read_text(encoding="utf-8")


def test_schema_ids_closed_objects_required_fields_and_enums():
    ids = set()
    for n in NAMES:
        s = _load(n)
        assert s["$schema"] == DRAFT and s["$id"] == "https://ninfenz.dev/app/schema/" + n + ".schema.json"
        assert s["$id"] not in ids
        ids.add(s["$id"])
        assert s["type"] == "object" and s["additionalProperties"] is False
        assert s["required"]
        for node in _walk(s):
            if isinstance(node.get("$ref"), str):
                assert node["$ref"].startswith("#/"), node["$ref"]
                _resolve(s, node["$ref"])
    m = _load("nf-package-manifest")
    assert m["properties"]["schema"]["const"] == "nf-package-manifest/1"
    assert set(m["required"]) == {"schema", "id", "kind", "version", "release_version", "created_at", "files", "tree_digest"}
    assert set(m["properties"]["kind"]["enum"]) == {"domain-pack", "template"}
    f = m["$defs"]["file"]
    assert set(f["required"]) == {"path", "sha256", "size"}
    assert ".." in f["properties"]["path"]["pattern"] or "(?!" in f["properties"]["path"]["pattern"]
    assert m["$defs"]["manifestSignature"]["required"] == ["alg", "value", "public_key", "key_fingerprint"]
    assert set(m["$defs"]["manifestSignature"]["properties"]["alg"].values()) == {"ed25519"}

    sv = _load("nf-package-source")
    assert sv["properties"]["schema"]["const"] == "nf-package-source/1"
    assert set(sv["required"]) == {"schema", "source", "packages", "invalid", "generated_at", "source_digest"}
    pk = sv["$defs"]["package"]
    for k in ("id", "kind", "version", "digest", "tree_digest", "source_path", "release_version",
              "valid", "installable", "issues", "signature", "origin", "installed_versions", "upgrade_available"):
        assert k in pk["required"], k
    sig = sv["$defs"]["signature"]
    assert set(sig["properties"]["status"]["enum"]) == {"verified", "unknown", "invalid", "revoked"}
    assert set(sv["$defs"]["source"]["properties"]["kind"]["enum"]) == {"folder", "zip", "installed"}
    assert set(pk["properties"]["origin"]["enum"]) == {"source", "v6-20", "v6-17"}

    inst = _load("nf-package-install")
    assert inst["properties"]["schema"]["const"] == "nf-package-install/1"
    assert set(inst["required"]) == {"schema", "id", "package", "source", "signature", "installed",
                                     "previous", "upgraded_to", "derived_from", "requires", "files",
                                     "manifest", "install_digest"}
    assert inst["properties"]["id"]["pattern"] == "^pki_[0-9a-f]{16}$"
    assert inst["properties"]["install_digest"]["pattern"] == "^[0-9a-f]{64}$"
    assert set(inst["$defs"]["installed"]["properties"]["state"]["enum"]) == {"installed", "upgraded", "removed"}
    assert inst["$defs"]["signature"]["required"] == ["status", "signer", "fingerprint", "trust_root_digest", "reason"]

    de = _load("nf-package-detail")
    assert de["properties"]["schema"]["const"] == "nf-package-detail/1"
    assert set(de["properties"]["context"]["enum"]) == {"candidate", "installed"}
    for k in ("found", "context", "package", "source", "source_path", "manifest", "files", "signature",
              "valid", "installable", "issues", "installed_versions", "upgrade_available", "record"):
        assert k in de["required"], k

    il = _load("nf-package-installed-list")
    assert il["properties"]["schema"]["const"] == "nf-package-installed-list/1"
    ie = il["properties"]["installed"]["items"]
    for k in ("install_id", "id", "kind", "version", "digest", "tree_digest", "state", "source", "signature",
              "origin", "managed", "install_digest", "upgrade_available"):
        assert k in ie["required"], k
    assert set(ie["properties"]["origin"]["enum"]) == {"v6-20", "v6-17"}
    assert set(il["properties"]["upgrades"]["items"]["properties"]["signature_status"]["enum"]) == {
        "verified", "unknown", "invalid", "revoked"}

    v = _load("nf-package-verify")
    assert v["properties"]["schema"]["const"] == "nf-package-verify/1"
    assert set(v["properties"]["verdict"]["enum"]) == {"verified", "unverified", "failed"}
    assert set(v["properties"]["target"]["enum"]) == {"candidate", "installed"}
    assert set(v["properties"]["checks"]["required"]) == {"manifest", "files", "tree", "record", "signature"}

    a = _load("nf-package-audit")
    assert a["properties"]["schema"]["const"] == "nf-package-audit/1"
    assert set(a["properties"]["action"]["enum"]) == {"install", "upgrade", "uninstall"}
    for k in ("event_digest", "action", "at", "by", "package", "source", "signature", "install_id",
              "before", "after", "dependents"):
        assert k in a["required"], k
    al = _load("nf-package-audit-list")
    assert al["properties"]["schema"]["const"] == "nf-package-audit-list/1"
    assert set(al["required"]) == {"schema", "root", "count", "events", "generated_at"}

    op = _load("nf-package-operation")
    assert op["properties"]["schema"]["const"] == "nf-package-operation/1"
    assert set(op["properties"]["action"]["enum"]) == {"install", "upgrade", "uninstall"}
    for k in ("schema", "action", "ok", "id", "version", "from_version", "already", "record",
              "previous_record", "removed", "audit", "warnings", "dependents", "local_repo", "lock_advisory"):
        assert k in op["required"], k

    for name in NAMES:
        s = _load(name)
        for node in _walk(s):
            props = node.get("properties")
            if not isinstance(props, dict):
                continue
            for field, sub in props.items():
                if field.endswith("_digest") and sub.get("type") != "boolean":
                    if "$ref" in sub:
                        sub = _resolve(s, sub["$ref"])
                    if "type" in sub and isinstance(sub["type"], list):
                        sub = {"pattern": sub.get("pattern")}
                    assert sub.get("pattern") == "^[0-9a-f]{64}$", (name, field, sub)


def test_error_codes_registered_and_used():
    rows = json.loads((SCHEMA / "error_codes.json").read_text(encoding="utf-8"))["codes"]
    by = {r["code"]: r for r in rows}
    assert len(by) == len(rows)
    for i in range(1, 21):
        code = "NF-PKG-%03d" % i
        assert code in by, code
        assert by[code]["severity"] in ("error", "warn") and isinstance(by[code]["exit"], int)
        assert by[code]["message"].strip() and by[code]["fix"].strip(), code
    assert by["NF-PKG-020"]["severity"] == "warn" and by["NF-PKG-020"]["exit"] == 0
    src = _src("app/core/src/package_source.rs") + _src("app/cli/nf_app/commands/package_cmd.py")
    used = set(re.findall(r"NF-PKG-\d{3}", src))
    assert used <= set(by), sorted(used - set(by))
    for code in ["NF-PKG-%03d" % i for i in range(1, 21)]:
        assert code in used, code


def test_manifest_registry_mcp_agree_and_consent():
    tools = json.loads((REPO / "app" / "nf-tools.json").read_text(encoding="utf-8"))
    ops = {o["name"]: o for o in tools["ops"]}
    reg = json.loads((REPO / "app" / "capability-registry.json").read_text(encoding="utf-8"))
    entries = {e["name"]: e for e in reg["entries"]}
    mcp = json.loads((REPO / "app" / "mcp-capability-tools.json").read_text(encoding="utf-8"))
    mtools = {t["name"]: t for t in mcp["tools"]}
    caps = json.loads((REPO / "protocol" / "capabilities.json").read_text(encoding="utf-8"))["capabilities"]
    assert mcp["registry_digest"] == reg["registry_digest"] == tools["registry_digest"]
    for name in READ_OPS:
        assert ops[name]["side_effect"] == "none" and name not in caps, name
        e = entries[name]
        assert e["side_effect"] == "none" and e["capability"] is None and e["consent_required"] is False
        assert e["annotations"]["readOnlyHint"] is True and mtools[name]["annotations"]["readOnlyHint"] is True
        assert e["surfaces"]["mcp"]["tool"] == name
    for name in WRITE_OPS:
        assert ops[name]["side_effect"] == "fs_write"
        e = entries[name]
        assert e["side_effect"] == "fs_write" and e["capability"] == "edit" and e["consent_required"] is True
        assert caps[name] == "edit" and e["annotations"]["readOnlyHint"] is False
        assert mtools[name]["annotations"]["readOnlyHint"] is False
        assert e["examples"] and any("output" in ex for ex in e["examples"]), name
    # 写能力必须有实跑捕获例（write-examples.json）
    fx = json.loads((REPO / "app" / "fixtures" / "capability-golden" / "write-examples.json").read_text(encoding="utf-8"))
    blob = json.dumps(fx, ensure_ascii=False)
    for leaked in ("C:\\Users", "C:/Users", "D:\\NinFenz", "D:/NinFenz", "AppData", "mon_7"):
        assert leaked not in blob, leaked
    for name in WRITE_OPS:
        assert name in fx["examples"], name
        exs = fx["examples"][name]
        assert exs and "output" in exs[0] and exs[0]["output"]["action"] in ("install", "upgrade", "uninstall")
        assert exs[0]["input"]["root"] == "$TMP/root"
    # 输入 schema 必填/类型
    assert entries["package-source-list"]["input_schema"]["required"] == ["source"]
    assert entries["package-installed-list"]["input_schema"]["required"] == ["root"]
    assert entries["package-verify"]["input_schema"]["required"] == ["id"]
    assert set(entries["package-install"]["input_schema"]["required"]) == {"root", "source", "id", "confirm"}
    assert set(entries["package-upgrade"]["input_schema"]["required"]) == {"root", "source", "id", "confirm"}
    assert set(entries["package-uninstall"]["input_schema"]["required"]) == {"root", "id", "confirm"}
    assert entries["package-install"]["input_schema"]["properties"]["confirm"]["type"] == "boolean"
    assert entries["package-uninstall"]["input_schema"]["properties"]["ack_dependents"]["type"] == "boolean"
    # 旧 reference-impact / pack-update 等保留
    for old in ("reference-impact", "pack-update", "pack-release-verify", "trust-root-verify"):
        assert old in entries, old
    # MCP 生成面含 9 个新工具
    for name in READ_OPS + WRITE_OPS:
        assert name in mtools and mtools[name]["inputSchema"] == entries[name]["input_schema"]
    msrc = _src("desktop/src/core/mcp_ops.py")
    assert "params._meta.consent = true" in msrc and "cap-check" in msrc


def test_fixtures_for_new_schemas_and_goldens():
    valid = REPO / "app" / "fixtures" / "schema" / "valid"
    invalid = REPO / "app" / "fixtures" / "schema" / "invalid"
    exp = json.loads((invalid / "EXPECTED.json").read_text(encoding="utf-8"))["fixtures"]
    import jsonschema
    for n in NAMES:
        vdocs = list((valid / n).glob("*.json"))
        assert vdocs, n
        assert len(list((invalid / n).glob("*.json"))) >= 2, n
        rows = [k for k in exp if k.startswith("invalid/" + n + "/")]
        assert len(rows) >= 2, n
        assert all(exp[k]["schema"] == n and exp[k]["codes"] for k in rows)
        schema = _load(n)
        for f in vdocs:
            jsonschema.Draft202012Validator(schema).validate(json.loads(f.read_text(encoding="utf-8")))
    # 关键值域夹具覆盖：source/install/operation/audit/verify 都有 valid
    for n in NAMES:
        assert any((valid / n).glob("*.json")), n


def test_docs_formula_contract_and_cli_registered():
    contract = _src("app/docs/CONTRACT.md")
    assert "### 5.31 V6-20 离线包源" in contract
    for t in ("nf-package-source/1", "nf-package-install/1", "nf-package-manifest/1", "nf-package-verify/1",
              "nf-package-operation/1", "nf-package-audit/1", "nf-package-installed-list/1"):
        assert t in contract, t
    assert 'install_id = "pki_" + sha256(canonical({schema:"nf-package-install-id/1",id,version,digest}))[:16]' in contract
    assert "install_digest = sha256(canonical(record 去掉 install_digest 与 installed.at))" in contract
    assert "event_digest = sha256(canonical(event 去掉 event_digest))" in contract
    assert "tree_digest = sha256(canonical(files))" in contract
    assert "digest = sha256(canonical(manifest 去掉 signature))" in contract
    for needle in ("NF-PKG-001", "NF-PKG-006", "NF-PKG-007", "NF-PKG-008", "NF-PKG-013", "NF-PKG-014",
                   "NF-PKG-016", "NF-PKG-020", "verified", "unknown", "revoked", "package-source-list",
                   "package-install", "package-upgrade", "package-uninstall", "local_repo", "PackageSourcePage",
                   "PackageSourceService", "V6-14", "V6-16", "V6-17", "V6-19", "consent_required",
                   "zipsec::read_zip", "evidence::verify_payload"):
        assert needle in contract, needle
    cli = _src("app/docs/CLI.md")
    assert "## 16. `nf package` 子命令（V6-20 离线包源）" in cli
    for needle in ("nf package source list", "nf package source show", "nf package installed", "nf package show",
                   "nf package verify", "nf package install", "nf package upgrade", "nf package uninstall",
                   "nf package audit", "`package-source-list`", "`package-install`", "`package-uninstall`",
                   "--confirm", "--trust-root", "NF-PKG-006", "NF-PKG-013", "旧单旧锁不变"):
        assert needle in cli, needle
    rs = _src("app/core/src/package_source.rs")
    for fn in ("pub fn package_source_list_op", "pub fn package_source_show_op", "pub fn package_installed_list_op",
               "pub fn package_installed_show_op", "pub fn package_verify_op", "pub fn package_install_op",
               "pub fn package_upgrade_op", "pub fn package_uninstall_op", "pub fn package_audit_list_op",
               "fn build_cand", "fn eval_signature_pre", "fn scan_folder", "fn scan_zip",
               "fn installed_scan", "fn rebuild_local_repo", "fn walk_source_files", "fn history_guard",
               "fn dependents_of", "fn check_requires"):
        assert fn in rs, fn
    mod = _src("app/core/src/ops/mod.rs")
    for op in READ_OPS + WRITE_OPS:
        assert '"' + op + '" => crate::package_source::' in mod, op
    assert "pub mod package_source;" in _src("app/core/src/lib.rs")
    csrc = _src("app/cli/nf_app/cli.py")
    assert "package_cmd" in csrc and "cmd_source_list" in csrc and "cmd_install" in csrc and "cmd_uninstall" in csrc
    for verb in ("source", "installed", "show", "verify", "install", "upgrade", "uninstall", "audit"):
        assert '"' + verb + '"' in csrc, verb
    assert "package-install" in _src("scripts/nf_tools.py") and "package-uninstall" in _src("scripts/nf_tools.py")
    assert "package-install" in _src("protocol/capabilities.json")


def test_studio_package_source_ui_static_accessibility_and_links():
    app = REPO / "app" / "windows" / "src"
    xaml = (app / "NFStudio.App" / "Pages" / "PackageSourcePage.xaml").read_text(encoding="utf-8")
    cs = (app / "NFStudio.App" / "Pages" / "PackageSourcePage.xaml.cs").read_text(encoding="utf-8")
    zh = {d.attrib["name"]: (d.findtext("value") or "") for d in ET.parse(app / "NFStudio.App" / "Strings" / "zh-CN" / "Resources.resw").getroot().findall("data")}
    ux_ref = re.compile(r'UxText\.(?:Get|Format)\("([^"]+)"')
    copy = "\n".join(zh.get(k, "") for k in ux_ref.findall(cs))
    svc = (app / "NFStudio.App.Core" / "PackageSourceService.cs").read_text(encoding="utf-8")
    apps = "\n".join((app / "NFStudio.App" / n).read_text(encoding="utf-8") for n in ("AppServices.cs", "ServiceGraphBuilder.cs", "ServiceCatalog.cs"))
    main = (app / "NFStudio.App" / "MainWindow.xaml").read_text(encoding="utf-8")
    maincs = (app / "NFStudio.App" / "MainWindow.xaml.cs").read_text(encoding="utf-8")
    for needle in ("SourceBox", "TrustBox", "ListSourceButton", "ListInstalledButton", "ShowButton",
                   "VerifyButton", "InstallButton", "UpgradeButton", "UninstallButton", "AuditButton",
                   "SourceList", "InstalledList", "UpgradesList", "IdBox", "VersionBox", "ConfirmCheck",
                   "AckDependentsCheck", "DetailText", "SignatureText", "StatusText", "ErrorText",
                   "VerifyResultText", "OperationResultText", "DependentsText", "AuditList", "AvailableText",
                   "AutomationProperties.LiveSetting", "KeyDown=", "离线", "不联网", "来源", "签名", "版本",
                   "verified", "unknown", "旧单旧锁不变"):
        assert needle in xaml, needle
    assert xaml.count("AutomationProperties.Name=") >= 25
    assert "读屏" in cs and "不只颜色" in cs
    for needle in ("OnListSource", "OnListInstalled", "OnSourceSelected", "OnInstalledSelected",
                   "OnUpgradeSelected", "OnShow", "OnVerify", "OnInstall", "OnUpgrade", "OnUninstall", "OnAudit",
                   "OnSourceKeyDown", "OnInstalledKeyDown", "OnBack", "ConfirmOk", "ApplyOperation",
                   "signature=", "valid=", "installable=", "verdict=", "lock_advisory", "local_repo",
                   "old", "package-source-list", "package-install", "package-upgrade", "package-uninstall"):
        if needle in ("package-source-list", "package-install", "package-upgrade", "package-uninstall"):
            assert needle in svc or needle in cs, needle
        elif needle == "old":
            continue
        else:
            assert needle in cs or needle in copy, needle
    for needle in ("package-source-list", "package-source-show", "package-installed-list", "package-installed-show",
                   "package-verify", "package-audit-list", "package-install", "package-upgrade", "package-uninstall"):
        assert needle in svc, needle
    for m in ("SourceList", "SourceShow", "Installed", "Show", "Verify", "Install", "Upgrade", "Uninstall", "Audit"):
        assert "public CoreResponse " + m + "(" in svc, m
    assert "PackageSourceService? PackageSources" in apps and "new PackageSourceService(_client, home)" in apps
    assert "_next.PackageSources = new PackageSourceService(_client, home);" in apps
    assert "PackagesNav" in main and "OnPackages" in main and "PackageSourcePage" in maincs


def test_plan_progress_no_todo_rows_and_14_checks():
    plan = _src(".nf-logs/plans/2026-12-15_V6-20_OFFLINE_PACKAGE_SOURCE_TOP_BENCHMARK.md")
    plan10 = plan.split("## 10. 实施进度", 1)[1]
    assert "| S0 | done" in plan10
    for i in range(1, 6):
        m = re.search(r"^\| S%d \| ([^|]+) \|" % i, plan10, re.M)
        assert m, "缺 S%d 行" % i
        assert "todo" not in m.group(1) and "done" in m.group(1), (i, m.group(1))
    assert "14 道" in plan or "十四道" in plan
    for needle in ("nf-package-source/1", "nf-package-install/1", "nf-package-manifest/1",
                   "NF-PKG-006", "NF-PKG-013", "NF-PKG-016", "verified", "unknown", "revoked",
                   "100", "p95", "200", "UI smoke", "未跑", "WinUI", "偏差", "local_repo", "V6-14"):
        assert needle in plan10, needle
    for needle in ("七面镜子", "五条保证", "14 道内部检验题", "反模式", "实施进度"):
        assert needle in plan, needle
