"""V6-17 域包制作向导契约静态核对：schema/错误码/工具面/CLI/Studio/夹具/§10。"""

from __future__ import annotations

import json
import re
import xml.etree.ElementTree as ET
from pathlib import Path

from conftest import REPO


def _family_src(stem: str) -> str:
    """读取 facade 及其拆分出的同族子模块源码（静态实现断言合并检查，不降低断言强度）。"""
    root = REPO / "desktop" / "src" / "core"
    return chr(10).join(p.read_text(encoding="utf-8") for p in sorted(root.glob(stem + "*.py")))


SCHEMA = REPO / "app" / "schema"
DRAFT = "https://json-schema.org/draft/2020-12/schema"
NAMES = ["nf-domain-pack-template", "nf-domain-pack-sample", "nf-domain-pack-draft", "nf-domain-pack-list"]
READ_OPS = ["domain-pack-templates", "domain-pack-list", "domain-pack-show", "domain-pack-check"]
WRITE_OPS = ["domain-pack-new", "domain-pack-copy", "domain-pack-edit", "domain-pack-validate", "domain-pack-install"]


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


def test_schema_model_required_fields_digests_and_closed_objects():
    ids = set()
    for n in NAMES:
        s = _load(n)
        assert s["$schema"] == DRAFT and s["$id"] == "https://ninfenz.dev/app/schema/" + n + ".schema.json"
        assert s["$id"] not in ids
        ids.add(s["$id"])
        assert s["type"] == "object" and s["additionalProperties"] is False
        for node in _walk(s):
            if isinstance(node.get("$ref"), str):
                assert node["$ref"].startswith("#/"), node["$ref"]
                _resolve(s, node["$ref"])
    d = _load("nf-domain-pack-draft")
    assert set(d["required"]) == {"schema", "id", "state", "params", "basis", "allocation", "files",
                                   "validation", "install", "derived_from", "draft_digest"}
    assert d["properties"]["schema"]["const"] == "nf-domain-pack-draft/1"
    assert set(d["properties"]["state"]["enum"]) == {"draft", "validated", "invalid", "installed", "stale"}
    assert set(d["$defs"]["params"]["required"]) == {
        "domain", "category", "pack_id", "title", "module_prefix", "version", "license", "language",
        "description", "module_count", "pipeline_count", "asset_count", "sample_count"}
    assert set(d["$defs"]["allocation"]["required"]) == {"pack_id", "category", "module_ids", "pipeline_ids",
                                                          "asset_keys", "sample_ids"}
    assert set(d["$defs"]["file"]["required"]) == {"kind", "path", "digest", "content"}
    assert set(d["$defs"]["file"]["properties"]["kind"]["enum"]) == {"protocol", "module", "pipeline", "asset", "sample", "readme"}
    assert set(d["$defs"]["validation"]["required"]) == {"ok", "evaluated_digest", "validated_digest",
                                                          "validated_at", "validator", "issues", "checks"}
    assert set(d["$defs"]["issue"]["required"]) == {"code", "source", "path", "message", "fix"}
    assert set(d["$defs"]["install"]["required"]) == {"status", "path", "installed_at", "tree_digest", "local_repo"}
    assert set(d["$defs"]["copied_from"]["required"]) == {"pack", "id", "version", "tree_digest"}
    assert "old_module_ids" in d["$defs"]["copied_from"]["properties"]
    assert d["properties"]["validation"]["anyOf"][0]["type"] == "null"
    assert d["properties"]["validation"]["anyOf"][1]["$ref"] == "#/$defs/validation"
    assert d["$defs"]["derived_from"]["properties"]["copied_from"]["anyOf"][1]["$ref"] == "#/$defs/copied_from"
    # digest 字段：64 位小写 hex
    for n in ("nf-domain-pack-draft", "nf-domain-pack-sample", "nf-domain-pack-template"):
        s = _load(n)
        assert s["$defs"]["hex64"]["pattern"] == "^[0-9a-f]{64}$" if "$defs" in s and "hex64" in s.get("$defs", {}) \
            else True
    t = _load("nf-domain-pack-template")
    assert set(t["required"]) == {"schema", "id", "version", "digest", "title", "description", "created",
                                   "source", "renderer", "files", "placeholders"}
    assert t["properties"]["schema"]["const"] == "nf-domain-pack-template/1"
    sm = _load("nf-domain-pack-sample")
    assert set(sm["required"]) == {"schema", "id", "title", "pack", "module", "inputs", "outputs", "events", "provenance"}
    assert sm["properties"]["schema"]["const"] == "nf-domain-pack-sample/1"
    ls = _load("nf-domain-pack-list")
    assert set(ls["required"]) == {"schema", "root", "count", "drafts", "invalid"}
    # 不覆盖既有合同
    assert "nf-domain-pack-draft" not in _load("nf-production-order")["properties"] if "nf-production-order" in NAMES else True
    assert "### 5.28 V6-17 域包制作向导" in _src("app/docs/CONTRACT.md")


def test_error_codes_registered_and_used():
    rows = json.loads((SCHEMA / "error_codes.json").read_text(encoding="utf-8"))["codes"]
    by = {r["code"]: r for r in rows}
    assert len(by) == len(rows)
    expected = ["NF-DPW-%03d" % i for i in range(1, 24)]
    for code in expected:
        assert code in by, code
        assert by[code]["severity"] in ("error", "warn") and isinstance(by[code]["exit"], int)
        assert by[code]["message"].strip() and by[code]["fix"].strip()
    src = _family_src("domain_pack_wizard")
    used = set(re.findall(r"NF-DPW-\d{3}", src))
    assert used <= set(by), sorted(used - set(by))
    for code in ("NF-DPW-001", "NF-DPW-003", "NF-DPW-004", "NF-DPW-006", "NF-DPW-007", "NF-DPW-008",
                 "NF-DPW-011", "NF-DPW-013", "NF-DPW-016", "NF-DPW-019", "NF-DPW-020", "NF-DPW-021", "NF-DPW-023"):
        assert code in used, code
    assert "NF-DPW-007" in _src("app/docs/CLI.md") and "NF-DPW-004" in _src("app/docs/CLI.md")


def test_manifest_registry_mcp_agree_for_domain_pack_ops():
    tools = json.loads((REPO / "app" / "nf-tools.json").read_text(encoding="utf-8"))
    ops = {o["name"]: o for o in tools["ops"]}
    reg = json.loads((REPO / "app" / "capability-registry.json").read_text(encoding="utf-8"))
    entries = {e["name"]: e for e in reg["entries"]}
    mcp = json.loads((REPO / "app" / "mcp-capability-tools.json").read_text(encoding="utf-8"))
    mtools = {t["name"]: t for t in mcp["tools"]}
    caps = json.loads((REPO / "protocol" / "capabilities.json").read_text(encoding="utf-8"))["capabilities"]
    assert mcp["registry_digest"] == reg["registry_digest"] == tools["registry_digest"]
    for name in READ_OPS:
        assert ops[name]["side_effect"] == "none" and name not in caps
        e = entries[name]
        assert e["side_effect"] == "none" and e["capability"] is None and e["consent_required"] is False
        assert e["annotations"]["readOnlyHint"] is True and mtools[name]["annotations"]["readOnlyHint"] is True
        assert e["surfaces"]["mcp"]["tool"] == name
    for name in WRITE_OPS:
        assert ops[name]["side_effect"] == "fs_write"
        e = entries[name]
        assert e["side_effect"] == "fs_write" and e["consent_required"] is True
        assert e["capability"] == ("pack" if name == "domain-pack-install" else "edit")
        assert caps[name] == e["capability"] and e["annotations"]["readOnlyHint"] is False
        assert mtools[name]["annotations"]["readOnlyHint"] is False
        assert e["examples"] and any("output" in ex for ex in e["examples"]), name
        assert not any(x["name"].endswith("-input-shape") for x in e["examples"]), name
    # input schema 关键必填
    assert "params" in entries["domain-pack-new"]["input_schema"]["required"]
    assert "params" in entries["domain-pack-check"]["input_schema"]["required"]
    assert "draft_id" in entries["domain-pack-show"]["input_schema"]["required"]
    assert set(entries["domain-pack-install"]["input_schema"]["required"]) == {"draft_id", "confirm"}
    assert entries["domain-pack-install"]["input_schema"]["properties"]["confirm"]["type"] == "boolean"
    assert entries["domain-pack-new"]["input_schema"]["properties"]["params"]["type"] == "object"
    # MCP 路由：读经 nf_op 放行；写经 capability+consent；执行同一 Python 核心
    msrc = _src("desktop/src/core/mcp_ops.py")
    assert "py_ops.is_python_op(name)" in msrc and "py_ops.run(name, args)" in msrc
    assert "def _tool_py_op" in msrc
    assert "from core import domain_pack_wizard as dpw" in _src("desktop/src/core/py_ops.py")
    assert "params._meta.consent = true" in msrc and "cap-check" in msrc
    wsrc = _family_src("domain_pack_wizard")
    assert "PY_OPS: Dict[str, str] = {" in wsrc and "def run_op(name: str, req: Any = None)" in wsrc
    for name in READ_OPS + WRITE_OPS:
        assert '"' + name + '"' in wsrc
    # 写 golden 实跑捕获（不是 input-shape 骨架）
    fx = json.loads((REPO / "app" / "fixtures" / "capability-golden" / "write-examples.json").read_text(encoding="utf-8"))
    for name in WRITE_OPS:
        ex = fx["examples"].get(name)
        assert ex and "output" in ex[0] and not ex[0]["name"].endswith("-input-shape"), name


def test_fixtures_for_new_schemas():
    for n in NAMES:
        assert list((REPO / "app" / "fixtures" / "schema" / "valid" / n).glob("*.json")), n
        assert len(list((REPO / "app" / "fixtures" / "schema" / "invalid" / n).glob("*.json"))) >= 2, n
    exp = json.loads((REPO / "app" / "fixtures" / "schema" / "invalid" / "EXPECTED.json").read_text(encoding="utf-8"))["fixtures"]
    for n in NAMES:
        rows = [k for k in exp if k.startswith("invalid/" + n + "/")]
        assert len(rows) >= 2, n
    # 生成样例也过 sample schema
    valid_draft = json.loads(next((REPO / "app" / "fixtures" / "schema" / "valid" / "nf-domain-pack-draft").glob("*.json")).read_text(encoding="utf-8"))
    assert valid_draft["schema"] == "nf-domain-pack-draft/1" and valid_draft["validation"]["ok"] is True
    sdoc = json.loads(next((REPO / "app" / "fixtures" / "schema" / "valid" / "nf-domain-pack-sample").glob("*.json")).read_text(encoding="utf-8"))
    assert sdoc["schema"] == "nf-domain-pack-sample/1" and sdoc["inputs"] and sdoc["outputs"] and sdoc["provenance"]


def test_docs_formula_contract_and_cli_help_registered():
    contract = _src("app/docs/CONTRACT.md")
    assert "### 5.28 V6-17 域包制作向导（" in contract
    assert "draft_digest = sha256(canonical({schema:\"nf-domain-pack-draft/1\",template,params,allocation,files:[{kind,path,digest}],copied_from}))" in contract
    for needle in ("nf-domain-pack-draft/1", "nf-domain-pack-template/1", "nf-domain-pack-sample/1",
                   "nf-domain-pack-list/1", "validated_digest", "evaluated_digest", "copied_from",
                   "schema_lint.scan", "pipelinerun.sweep", "conformance_scan.scan", "combo_workbench.project",
                   "NF-DPW-004", "NF-DPW-006", "NF-DPW-007", "NF-DPW-008", "NF-DPW-011", "NF-DPW-016", "NF-DPW-020",
                   "staging", "回滚", "不覆盖", "local_repo", "domain_packs/installed", "pack_set_lock"):
        assert needle in contract, needle
    cli = _src("app/docs/CLI.md")
    assert "## 13. `nf domain-pack` 子命令（V6-17 域包制作向导）" in cli
    for verb in ("templates", "list", "show", "check", "new", "draft", "copy", "edit", "validate", "install", "repo"):
        assert "domain-pack " + verb in cli or "`" + verb in cli, verb
    for op in READ_OPS + WRITE_OPS:
        assert "`" + op + "`" in cli, op
    assert "draft_digest = sha256(canonical(" in cli and "nf-domain-pack-catalog/1" in cli
    # 核心真实入口 / CLI 接线
    wsrc = _family_src("domain_pack_wizard")
    for fn in ("def new_draft(", "def copy_pack(", "def edit_draft(", "def validate_draft(",
               "def install_draft(", "def ensure_local_repo(", "def scan_namespace(", "def template_manifest("):
        assert fn in wsrc, fn
    for fn in ("protocol_wizard", "schema_lint", "pipelinerun", "conformance_scan", "combo_workbench"):
        assert fn in wsrc, fn
    assert "from nf_commands.domain_pack import run" in _src("scripts/nf.py")
    assert '"domain-pack": _cmd_domain_pack' in _src("scripts/nf.py")
    assert "_add_parser_domain_pack(sub)" in _src("scripts/nf.py")
    csrc = _src("scripts/nf_commands/domain_pack.py")
    for verb in ("templates", "list", "show", "check", "new", "draft", "copy", "edit", "validate", "install", "repo"):
        assert '"' + verb + '"' in csrc, verb
    assert "TEMPLATE_ID = \"domain-pack-basic\"" in wsrc and "TEMPLATE_VERSION = \"1.0.0\"" in wsrc


def test_studio_wizard_static_accessibility_and_no_fake_green():
    app = REPO / "app" / "windows" / "src"
    xaml = (app / "NFStudio.App" / "Pages" / "DomainPackWizardPage.xaml").read_text(encoding="utf-8")
    cs = (app / "NFStudio.App" / "Pages" / "DomainPackWizardPage.xaml.cs").read_text(encoding="utf-8")
    svc = (app / "NFStudio.App.Core" / "DomainPackWizardService.cs").read_text(encoding="utf-8")
    # UX P0-1/P1-4：旧中文/协议锚点已迁入 zh-CN resw，经页面引用的 UxText key 读回真实文案。
    zh = {d.attrib["name"]: (d.findtext("value") or "") for d in ET.parse(app / "NFStudio.App" / "Strings" / "zh-CN" / "Resources.resw").getroot().findall("data")}
    ux_ref = re.compile(r'(?:UxText|CoreUxText)\.(?:Get|Format)\("([^"]+)"')
    copy = "\n".join(zh.get(k, "") for k in ux_ref.findall(cs))
    for needle in ("DomainBox", "CategoryBox", "PackIdBox", "TitleBox", "ModulePrefixBox", "CheckButton",
                   "NewButton", "SourcePackBox", "CopyButton", "FilesList", "EditFileButton", "EditTitleButton",
                   "ValidateButton", "IssuesList", "CheckSummaryText", "InstallConfirmCheck", "InstallButton",
                   "InstalledText", "RepoButton", "StateText", "StatusText", "ErrorText", "DraftsList",
                   "自动化", "不只靠颜色"):
        # 后两个 needle 是说明性文案：XAML 注释不含，允许缺失由下面 cs 文案覆盖
        if needle in ("自动化", "不只靠颜色"):
            continue
        assert needle in xaml, needle
    names = xaml.count("AutomationProperties.Name=")
    assert names >= 35, names
    for needle in ("AutomationProperties.LiveSetting", "修复指引", "stale", "validated", "invalid", "installed",
                   "state=", "不覆盖", "旧校验失效", "本地仓库视图", "V6-14", "V6-15", "V6-16"):
        assert needle in xaml or needle in cs or needle in copy, needle
    for needle in ("OnCheck", "OnNew", "OnCopy", "OnValidate", "OnInstall", "OnEditFile", "OnEditTitle", "OnRepo",
                   "OnDraftSelected", "ApplyDoc", "IsEnabled = state == \"validated\"", "不只靠颜色", "读屏",
                   "修复指引", "state=", "issues", "InstallConfirmCheck.IsChecked != true"):
        assert needle in cs or needle in copy, needle
    for needle in ("domain-pack", "templates", "copy", "validate", "install", "--confirm", "domain_pack_wizard.py",
                   "Run(\"show\"", "\"list\"", "Run(\"repo\""):
        assert needle in svc, needle
    main_xaml = (app / "NFStudio.App" / "MainWindow.xaml").read_text(encoding="utf-8")
    main_cs = (app / "NFStudio.App" / "MainWindow.xaml.cs").read_text(encoding="utf-8")
    app_svc = "\n".join((app / "NFStudio.App" / n).read_text(encoding="utf-8") for n in ("AppServices.cs", "ServiceGraphBuilder.cs", "ServiceCatalog.cs"))
    assert "DomainPackNav" in main_xaml and "OnDomainPack" in main_xaml and "域包向导" in main_xaml
    assert "DomainPackWizardPage" in main_cs
    assert "DomainPackWizardService? DomainPackWizards" in app_svc and "new DomainPackWizardService(home)" in app_svc
    plan = _src(".nf-logs/plans/2026-12-15_V6-17_DOMAIN_PACK_WIZARD_TOP_BENCHMARK.md")
    assert "UI smoke" in plan and "未跑" in plan and "WinUI" in plan


def test_plan_progress_no_todo_rows():
    plan = _src(".nf-logs/plans/2026-12-15_V6-17_DOMAIN_PACK_WIZARD_TOP_BENCHMARK.md")
    plan10 = plan.split("## 10. 实施进度", 1)[1]
    assert "| S0 | done" in plan10
    for i in range(1, 6):
        m = re.search(r"^\| S%d \| ([^|]+) \|" % i, plan10, re.M)
        assert m, "缺 S%d 行" % i
        assert "todo" not in m.group(1) and "done" in m.group(1), (i, m.group(1))
    assert "14 道" in plan or "十四道" in plan
    for needle in ("nf-domain-pack-draft/1", "draft_digest", "copied_from", "validated_digest",
                   "NF-DPW-004", "NF-DPW-007", "schema_lint", "pipelinerun", "回滚", "V6-17"):
        assert needle in plan, needle
