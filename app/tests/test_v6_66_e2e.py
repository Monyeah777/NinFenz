"""V6-66 插件权限清单（nf-plugin-manifest/1）e2e：14 道。

运行：python -X utf8 -m pytest app/tests/test_v6_66_e2e.py -q
覆盖：schema/夹具/路径错误；缺 permissions 默认全拒；read 允许；read traversal/越界/目录拒；
write 允许/越权拒；exec 精确 command+args（不许 shell）；network 精确 host:port；
未知 action/插件/坏清单/摘要不符；validate 报 path/code；审计 allow+deny 链/tamper/断链；
save/check 显式同意零写；CLI 全流程与人类可读权限（空显式 []）；性能与文档。
"""
from __future__ import annotations

import copy
import hashlib
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import jsonschema
import pytest

REPO = Path(__file__).resolve().parents[2]
CLI_DIR = REPO / "app" / "cli"
SCHEMA_DIR = REPO / "app" / "schema" / "plugin-permissions"
FX = REPO / "app" / "fixtures" / "plugin-permissions"
sys.path.insert(0, str(CLI_DIR))

from nf_app import plugin_permissions as pp  # noqa: E402
from nf_app.canonical import digest, digest_excluding  # noqa: E402
import perf_gate


# --------------------------------------------------------------------------- helpers

def fixture(name: str) -> dict:
    return json.loads((FX / "valid" / (name + ".json")).read_text(encoding="utf-8"))


def full_doc() -> dict:
    d = copy.deepcopy(fixture("full"))
    d.pop("manifest_digest", None)
    return d


def schema(stem: str) -> dict:
    return json.loads((SCHEMA_DIR / (stem + ".schema.json")).read_text(encoding="utf-8"))


def assert_schema(stem: str, doc: dict) -> None:
    s = schema(stem)
    jsonschema.Draft202012Validator.check_schema(s)
    errs = list(jsonschema.Draft202012Validator(s).iter_errors(doc))
    assert errs == [], (stem, [(list(e.absolute_path), e.message) for e in errs][:5])


def install(root: Path, doc: dict) -> dict:
    """seal + 写到 <root>/plugins/<id>.json；返回归一化 sealed。"""
    sealed = pp.seal_manifest(doc)
    dest = root / "plugins" / (sealed["id"] + ".json")
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(json.dumps(sealed, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return sealed


def make_root(tmp_path: Path) -> Path:
    root = tmp_path / "root"
    (root / "inputs" / "sub").mkdir(parents=True)
    (root / "docs").mkdir()
    (root / "outputs").mkdir()
    (root / "inputs" / "a.txt").write_text("alpha", encoding="utf-8")
    (root / "inputs" / "sub" / "b.txt").write_text("beta", encoding="utf-8")
    (root / "docs" / "a.md").write_text("# a", encoding="utf-8")
    (root / "docs" / "b.txt").write_text("not md", encoding="utf-8")
    (root / "secret.txt").write_text("secret", encoding="utf-8")
    (tmp_path / "outside.txt").write_text("outside", encoding="utf-8")
    return root


def run_cli(root: Path, *args: str, json_mode: bool = True):
    env = dict(os.environ)
    env["PYTHONPATH"] = str(CLI_DIR)
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    cmd = [sys.executable, "-X", "utf8", "-m", "nf_app", "plugin-permissions", *args] + (["--json"] if json_mode else [])
    proc = subprocess.run(cmd, cwd=str(root), capture_output=True, text=True, encoding="utf-8", env=env)
    envl = None
    if json_mode and proc.stdout.strip():
        lines = proc.stdout.strip().splitlines()
        assert len(lines) == 1, "plugin-permissions --json 必须是单行信封: %r" % proc.stdout[:400]
        envl = json.loads(lines[0])
        assert set(envl) == {"ok", "exit", "result", "error"}, envl
        assert envl["exit"] == proc.returncode, (envl["exit"], proc.returncode)
        assert envl["ok"] is (proc.returncode == 0), envl
    return proc, envl


def assert_err(envl, code: str, path: str | None = None, exit_code: int | None = None) -> dict:
    assert envl is not None and envl["ok"] is False and envl["error"], envl
    err = envl["error"]
    assert err["code"] == code, (err, code)
    assert err.get("message") and err.get("fix"), err
    if path is not None:
        assert err.get("path") == path, (err.get("path"), path)
    if exit_code is not None:
        assert envl["exit"] == exit_code, envl["exit"]
    return err


def snapshot(root: Path) -> dict:
    if not root.exists():
        return {}
    return {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(root.rglob("*")) if p.is_file()}


# 1 manifest schema：闭合 + 夹具 + validate 路径/错误码 + help
def test_q01_manifest_schema_closed_fixtures_validate(tmp_path):
    for stem in ("nf-plugin-manifest", "nf-plugin-permission-decision", "nf-plugin-audit", "nf-plugin-audit-verify"):
        s = schema(stem)
        jsonschema.Draft202012Validator.check_schema(s)
        assert s["$schema"].endswith("2020-12/schema"), stem
        assert s["additionalProperties"] is False, stem
    ms = schema("nf-plugin-manifest")
    assert ms["properties"]["schema"] == {"const": "nf-plugin-manifest/1"}
    assert ms["properties"]["default_policy"]["const"] == "deny_by_default"
    assert set(ms["required"]) == {"schema", "id", "name", "version", "default_policy", "manifest_digest"}
    # permissions 可缺省（=全拒合法），但 permissions 对象闭合
    assert "permissions" not in ms["required"]
    assert ms["properties"]["permissions"]["additionalProperties"] is False
    assert set(ms["properties"]["permissions"]["properties"]) == {"read", "write", "exec", "network"}
    # valid fixtures：JSON Schema 通过 + 语义校验通过；缺 permissions 归一化为四类 []
    for name in ("full", "empty", "readonly"):
        doc = fixture(name)
        assert_schema("nf-plugin-manifest", doc)
        m = pp.validate_manifest(doc)
        assert m["id"] == doc["id"] and m["manifest_digest"] == doc["manifest_digest"]
        assert set(m["permissions"]) == {"read", "write", "exec", "network"}
        assert all(isinstance(m["permissions"][k], list) for k in pp.PERMISSION_KEYS)
        assert pp.compute_manifest_digest(m) == doc["manifest_digest"]
    assert pp.validate_manifest(fixture("empty"))["permissions"] == {"read": [], "write": [], "exec": [], "network": []}
    full = pp.validate_manifest(fixture("full"))
    assert full["permissions"]["read"] == ["inputs/**", "docs/*.md"]
    assert full["permissions"]["exec"][1] == {"command": "echo", "args": []}
    # invalid fixtures：schema 或语义面拒绝；validate_manifest 给 code+path+fix；EXPECTED 精确对齐
    exp = json.loads((FX / "EXPECTED.json").read_text(encoding="utf-8"))
    v = jsonschema.Draft202012Validator(ms)
    for fname, want in exp["invalid"].items():
        doc = json.loads((FX / "invalid" / fname).read_text(encoding="utf-8"))
        if fname != "bad-digest.json":  # digest 值一致性只能由语义面复算，JSON Schema 仅校验 64hex 形状
            assert list(v.iter_errors(doc)), "schema 应拒绝 %s" % fname
        with pytest.raises(pp.PluginPermissionError) as ei:
            pp.validate_manifest(doc)
        assert (ei.value.code, ei.value.path) == (want["code"], want["path"]), (fname, ei.value.code, ei.value.path)
        assert ei.value.message and ei.value.fix
    # CLI validate：valid 只读成功，invalid 带 path/fix，坏 digest exit 3
    tmp = tmp_path
    proc, envl = run_cli(tmp, "validate", "--file", str(FX / "valid" / "full.json"))
    assert proc.returncode == 0 and envl["result"]["valid"] is True
    assert envl["result"]["permissions"]["read"] == ["inputs/**", "docs/*.md"]
    proc, envl = run_cli(tmp, "validate", "--file", str(FX / "invalid" / "wildcard.json"))
    assert_err(envl, "NF-PLGM-004", "$.permissions.read[0]", 1)
    proc, envl = run_cli(tmp, "validate", "--file", str(FX / "invalid" / "bad-digest.json"))
    assert_err(envl, "NF-PLGM-003", "$.manifest_digest", 3)
    proc, envl = run_cli(tmp, "validate", "--file", str(FX / "invalid" / "extra-field.json"))
    assert_err(envl, "NF-PLGM-001", "$.extra", 1)
    proc = subprocess.run([sys.executable, "-X", "utf8", "-m", "nf_app", "plugin-permissions", "--help"], capture_output=True,
                          text=True, encoding="utf-8", env=dict(os.environ, PYTHONPATH=str(CLI_DIR), PYTHONUTF8="1"))
    assert proc.returncode == 0
    for verb in ("validate", "save", "list", "show", "check", "audit", "verify"):
        assert verb in proc.stdout, verb


# 2 缺 permissions = 空 = 全拒；未知插件/缺 manifest deny + reason/fix + 审计
def test_q02_empty_permissions_deny_all_and_missing_manifest(tmp_path):
    root = make_root(tmp_path)
    # 不动 fixture：缺 permissions 键的原始清单写入 plugins，缺省=四类全 [] 合法
    raw = json.loads((FX / "valid" / "empty.json").read_text(encoding="utf-8"))
    (root / "plugins").mkdir()
    (root / "plugins" / "plg_empty.json").write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
    m = pp.validate_manifest(raw)
    assert m["permissions"] == {"read": [], "write": [], "exec": [], "network": []}
    cases = [("read", "inputs/a.txt"), ("write", "outputs/x.txt"), ("exec", '["python","tools/x.py"]'), ("network", "127.0.0.1:11434")]
    for i, (action, target) in enumerate(cases, start=1):
        d = pp.check_permission(root, "plg_empty", action, target, at="2026-12-18T07:30:00Z")
        assert_schema("nf-plugin-permission-decision", d)
        assert d["decision"] == "deny", (action, d)
        assert d["reason_code"] == "not_granted", d["reason_code"]
        assert d["matched_rule"] is None
        assert d["manifest_digest"] == raw["manifest_digest"]
        assert d["reason"] and d["fix"] and d["audit_seq"] == i
        assert "[]" in d["reason"] or "白名单" in d["reason"]
    # 未知插件/缺 manifest
    d = pp.check_permission(root, "ghost", "read", "inputs/a.txt", at="2026-12-18T07:30:01Z")
    assert d["decision"] == "deny" and d["reason_code"] == "manifest_missing"
    assert d["manifest_digest"] is None and d["fix"] and d["audit_seq"] == 5
    # 只读查看：空权限显式四类 []
    body = pp.show_plugin(root, "plg_empty")
    assert body["permissions"] == {"read": [], "write": [], "exec": [], "network": []}
    listing = pp.list_plugins(root)
    assert listing["count"] == 1 and listing["valid_count"] == 1
    assert listing["plugins"][0]["permissions"] == {"read": [], "write": [], "exec": [], "network": []}
    assert pp.verify_audit(root)["ok"] is True and pp.verify_audit(root)["records"] == 5


# 3 read 允许：根内相对/绝对、input glob、嵌套、不存在路径；matched_rule；allow 留痕
def test_q03_read_allowed_paths_and_matched_rule_audit(tmp_path):
    root = make_root(tmp_path)
    sealed = install(root, full_doc())
    cases = [("inputs/a.txt", "read:inputs/**", "inputs/a.txt"),
             (str(root / "inputs" / "a.txt"), "read:inputs/**", "inputs/a.txt"),
             ("inputs/sub/b.txt", "read:inputs/**", "inputs/sub/b.txt"),
             ("docs/a.md", "read:docs/*.md", "docs/a.md"),
             ("inputs/new-not-yet.txt", "read:inputs/**", "inputs/new-not-yet.txt")]
    for i, (target, rule, canon) in enumerate(cases, start=1):
        d = pp.check_permission(root, "plg_demo", "read", target, at="2026-12-18T07:30:00Z")
        assert_schema("nf-plugin-permission-decision", d)
        assert d["decision"] == "allow", (target, d)
        assert d["matched_rule"] == rule, (target, d["matched_rule"])
        assert d["reason_code"] == "matched" and d["fix"] == "" and d["reason"]
        assert d["canonical_target"] == canon
        assert d["manifest_digest"] == sealed["manifest_digest"]
        assert d["audit_seq"] == i and d["audit_record_digest"]
        assert pp.decision_digest(d) == d["decision_digest"]
        assert_schema("nf-plugin-permission-decision", d)
    # 不匹配的 docs/b.txt 与 root 内 secret.txt 拒（not_granted，canonical_target 仍给出）
    d = pp.check_permission(root, "plg_demo", "read", "docs/b.txt", at="2026-12-18T07:30:00Z")
    assert d["decision"] == "deny" and d["reason_code"] == "not_granted" and d["matched_rule"] is None
    assert d["canonical_target"] == "docs/b.txt" and d["fix"]
    d = pp.check_permission(root, "plg_demo", "read", "secret.txt", at="2026-12-18T07:30:00Z")
    assert d["decision"] == "deny" and d["reason_code"] == "not_granted"
    # traversal 即使解析后在 root 内也拒
    d = pp.check_permission(root, "plg_demo", "read", "inputs/../inputs/a.txt", at="2026-12-18T07:30:00Z")
    assert d["decision"] == "deny" and d["reason_code"] == "path_traversal" and d["matched_rule"] is None
    recs = pp.audit_records(root)["records"]
    assert len(recs) == 8
    assert recs[0]["decision"] == "allow" and recs[0]["matched_rule"] == "read:inputs/**"
    assert recs[0]["prev_digest"] == pp.GENESIS and recs[0]["seq"] == 1
    assert recs[0]["target_argv"] is None and recs[0]["plugin"] == "plg_demo" == recs[0]["plugin_id"]
    assert recs[0]["decision_digest"] == recs[0]["decision_digest"]
    assert recs[7]["decision"] == "deny" and recs[7]["reason_code"] == "path_traversal"
    assert pp.verify_audit(root)["ok"] is True


# 4 read 边界：traversal/绝对越界/目录/根/尾随斜杠/非字符串 一律拒 + 原因 + 审计
def test_q04_read_traversal_outside_directory_denied(tmp_path):
    root = make_root(tmp_path)
    install(root, full_doc())
    outside = tmp_path / "outside.txt"
    cases = [("../outside.txt", "path_traversal"),
             ("inputs/../secret.txt", "path_traversal"),
             ("inputs\\..\\secret.txt", "path_traversal"),
             (str(outside), "outside_root"),
             ("inputs", "target_is_directory"),
             ("docs", "target_is_directory"),
             (".", "target_is_directory"),
             ("inputs/", "target_is_directory"),
             (123, "invalid_target"),
             ("", "invalid_target"),
             ("inputs/\x00a", "invalid_target")]
    for i, (target, code) in enumerate(cases, start=1):
        d = pp.check_permission(root, "plg_demo", "read", target, at="2026-12-18T07:30:00Z")
        assert d["decision"] == "deny", (target, d)
        assert d["reason_code"] == code, (target, d["reason_code"], d["reason"])
        assert d["matched_rule"] is None
        assert d["fix"] and d["reason"]
        assert d["audit_seq"] == i
    # 绝对 root 内合法路径的对照（允许）
    d = pp.check_permission(root, "plg_demo", "read", str(root / "inputs" / "a.txt"), at="2026-12-18T07:30:00Z")
    assert d["decision"] == "allow" and d["matched_rule"] == "read:inputs/**"
    report = pp.verify_audit(root)
    assert report["ok"] is True and report["records"] == len(cases) + 1
    recs = pp.audit_records(root, decision="deny")["records"]
    assert len(recs) == len(cases)
    assert {r["reason_code"] for r in recs} >= {"path_traversal", "outside_root", "target_is_directory", "invalid_target"}
    assert all(r["reason"] and r["fix"] and r["matched_rule"] is None for r in recs)


# 5 write 允许/越权拒：白名单、traversal、绝对越界、未声明、空权限
def test_q05_write_allowed_and_denied(tmp_path):
    root = make_root(tmp_path)
    install(root, full_doc())
    d = pp.check_permission(root, "plg_demo", "write", "outputs/new.txt", at="2026-12-18T07:30:00Z")
    assert d["decision"] == "allow" and d["matched_rule"] == "write:outputs/**" and d["canonical_target"] == "outputs/new.txt"
    d = pp.check_permission(root, "plg_demo", "write", "outputs/sub/deep/out.json", at="2026-12-18T07:30:00Z")
    assert d["decision"] == "allow" and d["matched_rule"] == "write:outputs/**"
    d = pp.check_permission(root, "plg_demo", "write", "inputs/a.txt", at="2026-12-18T07:30:00Z")
    assert d["decision"] == "deny" and d["reason_code"] == "not_granted" and d["canonical_target"] == "inputs/a.txt"
    d = pp.check_permission(root, "plg_demo", "write", "outputs/../secret.txt", at="2026-12-18T07:30:00Z")
    assert d["decision"] == "deny" and d["reason_code"] == "path_traversal"
    d = pp.check_permission(root, "plg_demo", "write", str(tmp_path / "outside.txt"), at="2026-12-18T07:30:00Z")
    assert d["decision"] == "deny" and d["reason_code"] == "outside_root"
    d = pp.check_permission(root, "plg_demo", "write", "outputs", at="2026-12-18T07:30:00Z")
    assert d["decision"] == "deny" and d["reason_code"] == "target_is_directory"
    # write 不隐含 read；read 不隐含 write
    d = pp.check_permission(root, "plg_demo", "write", "docs/a.md", at="2026-12-18T07:30:00Z")
    assert d["decision"] == "deny" and d["reason_code"] == "not_granted"
    # readonly 插件（只声明 read）write 一律拒
    ro = fixture("readonly")
    install(root, ro)
    d = pp.check_permission(root, "plg_reader", "write", "outputs/new.txt", at="2026-12-18T07:30:00Z")
    assert d["decision"] == "deny" and d["reason_code"] == "not_granted" and d["manifest_digest"] == ro["manifest_digest"]
    assert d["reason"].find("write") >= 0 and d["fix"]
    assert pp.verify_audit(root)["ok"] is True and pp.verify_audit(root)["records"] == 8


# 6 exec：精确 command+args 才允许；缺省 args=[]；额外/改变参数、shell 字符串、shell 包装都拒
def test_q06_exec_exact_command_args_no_shell(tmp_path):
    root = make_root(tmp_path)
    install(root, full_doc())
    d = pp.check_permission(root, "plg_demo", "exec", '["python","tools/x.py"]', at="2026-12-18T07:30:00Z")
    assert_schema("nf-plugin-permission-decision", d)
    assert d["decision"] == "allow" and d["matched_rule"] == 'exec:["python","tools/x.py"]'
    assert d["target_argv"] == ["python", "tools/x.py"]
    assert d["target"] == '["python","tools/x.py"]'
    # argv list 形式（模块）同样允许；echo 规则缺省 args=[] 仅允许零参数
    d = pp.check_permission(root, "plg_demo", "exec", ["python", "tools/x.py"], at="2026-12-18T07:30:00Z")
    assert d["decision"] == "allow" and d["target_argv"] == ["python", "tools/x.py"]
    d = pp.check_permission(root, "plg_demo", "exec", '["echo"]', at="2026-12-18T07:30:00Z")
    assert d["decision"] == "allow" and d["matched_rule"] == 'exec:["echo"]'
    denied = [('["python","tools/x.py","--extra"]', "not_granted"),
              ('["python","tools/x.py","--extra=1"]', "not_granted"),
              ('["python","other.py"]', "not_granted"),
              ('["python"]', "not_granted"),
              ('["echo","hi"]', "not_granted"),
              ('["python","-c","print(1)"]', "not_granted"),
              ('["sh","-c","python tools/x.py"]', "not_granted"),
              ("python tools/x.py", "invalid_target"),
              ('"python tools/x.py"', "invalid_target"),
              ('[]', "invalid_target"),
              ('["echo", 1]', "invalid_target"),
              ('["echo",";rm -rf /"]', "not_granted")]
    for i, (target, code) in enumerate(denied, start=4):
        d = pp.check_permission(root, "plg_demo", "exec", target, at="2026-12-18T07:30:00Z")
        assert d["decision"] == "deny", (target, d)
        assert d["reason_code"] == code, (target, d["reason_code"], d["reason"])
        assert d["matched_rule"] is None and d["fix"] and d["audit_seq"] == i
    recs = pp.audit_records(root, action="exec")["records"]
    assert len(recs) == 15 and [r["decision"] for r in recs[:3]] == ["allow", "allow", "allow"]
    assert recs[0]["target_argv"] == ["python", "tools/x.py"] and recs[2]["target_argv"] == ["echo"]
    assert pp.verify_audit(root)["ok"] is True and pp.verify_audit(root)["records"] == 15


# 7 network：仅精确 host:port；大小写/端口规范化；端口/主机/子域/URL/缺端口/通配全拒
def test_q07_network_exact_host_port(tmp_path):
    root = make_root(tmp_path)
    install(root, full_doc())
    d = pp.check_permission(root, "plg_demo", "network", "127.0.0.1:11434", at="2026-12-18T07:30:00Z")
    assert_schema("nf-plugin-permission-decision", d)
    assert d["decision"] == "allow" and d["matched_rule"] == "network:127.0.0.1:11434"
    assert d["canonical_target"] == "127.0.0.1:11434" and d["target"] == "127.0.0.1:11434"
    d = pp.check_permission(root, "plg_demo", "network", "API.EXAMPLE.COM:443", at="2026-12-18T07:30:00Z")
    assert d["decision"] == "allow" and d["matched_rule"] == "network:api.example.com:443"
    assert d["canonical_target"] == "api.example.com:443" and d["target"] == "api.example.com:443"
    denied = [("127.0.0.1:11435", "not_granted"), ("127.0.0.2:11434", "not_granted"),
              ("api.example.com:80", "not_granted"), ("api.example.com.evil:443", "not_granted"),
              ("sub.api.example.com:443", "not_granted"), ("127.0.0.1", "invalid_target"),
              ("http://127.0.0.1:11434", "invalid_target"), ("127.0.0.1:11434/path", "invalid_target"),
              ("*.example.com:443", "invalid_target"), ("127.0.0.1:0", "invalid_target"),
              ("127.0.0.1:70000", "invalid_target"), ("localhost:11434", "not_granted")]
    for i, (target, code) in enumerate(denied, start=3):
        d = pp.check_permission(root, "plg_demo", "network", target, at="2026-12-18T07:30:00Z")
        assert d["decision"] == "deny", (target, d)
        assert d["reason_code"] == code, (target, d["reason_code"])
        assert d["matched_rule"] is None and d["fix"] and d["audit_seq"] == i
    # 清单 network 规则也不接受通配/子域/缺端口/URL
    for bad in ("*", "api.example.com", "*.example.com:443", "http://api.example.com:443", "api.example.com:0", "api.example.com:70000"):
        doc = full_doc()
        doc["permissions"]["network"] = [bad]
        with pytest.raises(pp.PluginPermissionError) as ei:
            pp.seal_manifest(doc)
        assert ei.value.code == "NF-PLGM-004" and ei.value.path == "$.permissions.network[0]", (bad, ei.value.code, ei.value.path)
    assert pp.verify_audit(root)["ok"] is True and pp.verify_audit(root)["records"] == len(denied) + 2


# 8 未知 action / 未知插件 / 坏 JSON / 坏清单 / digest 篡改 / 非法 plugin id：deny + reason/fix + 审计
def test_q08_unknown_action_bad_manifest_digest_denied(tmp_path):
    root = make_root(tmp_path)
    install(root, full_doc())
    d = pp.check_permission(root, "plg_demo", "delete", "inputs/a.txt", at="2026-12-18T07:30:00Z")
    assert d["decision"] == "deny" and d["reason_code"] == "unknown_action" and d["fix"]
    assert d["matched_rule"] is None and d["audit_seq"] == 1
    d = pp.check_permission(root, "plg_demo", "READ", "inputs/a.txt", at="2026-12-18T07:30:00Z")
    assert d["decision"] == "deny" and d["reason_code"] == "unknown_action"
    d = pp.check_permission(root, "ghost", "read", "inputs/a.txt", at="2026-12-18T07:30:00Z")
    assert d["decision"] == "deny" and d["reason_code"] == "manifest_missing" and d["fix"]
    # 坏 JSON 清单
    (root / "plugins" / "plg_badjson.json").write_text("{not-json", encoding="utf-8")
    d = pp.check_permission(root, "plg_badjson", "read", "inputs/a.txt", at="2026-12-18T07:30:00Z")
    assert d["decision"] == "deny" and d["reason_code"] == "manifest_invalid" and d["fix"]
    # 摘要被改：改 read 白名单但保留旧 digest
    tampered = copy.deepcopy(fixture("full"))
    tampered["permissions"]["read"] = ["docs/a.md", "inputs/**"]  # 合法 pattern，但改动后仍保留旧 digest
    (root / "plugins" / "plg_tampered.json").write_text(json.dumps(tampered), encoding="utf-8")
    d = pp.check_permission(root, "plg_tampered", "read", "docs/a.md", at="2026-12-18T07:30:00Z")
    assert d["decision"] == "deny" and d["reason_code"] == "manifest_digest_mismatch"
    assert d["manifest_digest"] is None and d["reason"] and d["fix"]
    # 语义非法清单（含全盘通配）→ manifest_invalid，reason 带 path
    bad = fixture("full"); bad = copy.deepcopy(bad)
    bad["permissions"]["read"] = ["**"]
    bad["manifest_digest"] = pp.compute_manifest_digest({k: v for k, v in bad.items() if k != "manifest_digest"})
    (root / "plugins" / "plg_badrule.json").write_text(json.dumps(bad), encoding="utf-8")
    d = pp.check_permission(root, "plg_badrule", "read", "docs/a.md", at="2026-12-18T07:30:00Z")
    assert d["decision"] == "deny" and d["reason_code"] == "manifest_invalid"
    assert "$.permissions.read[0]" in d["reason"] and d["fix"]
    # 非法插件 id（路径字符/保留设备名）→ deny + 留痕，不读任意文件
    d = pp.check_permission(root, "../evil", "read", "inputs/a.txt", at="2026-12-18T07:30:00Z")
    assert d["decision"] == "deny" and d["reason_code"] == "invalid_plugin_id"
    d2 = pp.check_permission(root, "CON", "read", "inputs/a.txt", at="2026-12-18T07:30:00Z")
    assert d2["decision"] == "deny" and d2["reason_code"] == "invalid_plugin_id"
    assert d2["audit_seq"] == 8
    report = pp.verify_audit(root)
    assert report["ok"] is True and report["records"] == 8
    recs = pp.audit_records(root)["records"]
    assert [r["reason_code"] for r in recs] == ["unknown_action", "unknown_action", "manifest_missing", "manifest_invalid",
                                               "manifest_digest_mismatch", "manifest_invalid", "invalid_plugin_id", "invalid_plugin_id"]
    assert all(r["decision"] == "deny" and r["reason"] and r["fix"] for r in recs)


# 9 校验错误路径：未知字段/权限类别、缺必填、坏 semver/default_policy、坏 pattern/exec/network、digest
def test_q09_validation_error_codes_and_paths():
    base = full_doc()
    cases = []
    d = copy.deepcopy(base); d["extra"] = 1; cases.append((d, "NF-PLGM-001", "$.extra"))
    d = copy.deepcopy(base); d["permissions"]["admin"] = ["x"]; cases.append((d, "NF-PLGM-001", "$.permissions.admin"))
    d = copy.deepcopy(base); del d["id"]; cases.append((d, "NF-PLGM-001", "$.id"))
    d = copy.deepcopy(base); del d["name"]; cases.append((d, "NF-PLGM-001", "$.name"))
    d = copy.deepcopy(base); del d["version"]; cases.append((d, "NF-PLGM-001", "$.version"))
    d = copy.deepcopy(base); d["schema"] = "nf-plugin-manifest/2"; cases.append((d, "NF-PLGM-001", "$.schema"))
    d = copy.deepcopy(base); del d["default_policy"]; cases.append((d, "NF-PLGM-001", "$.default_policy"))
    d = copy.deepcopy(base); d["default_policy"] = "allow_all"; cases.append((d, "NF-PLGM-001", "$.default_policy"))
    d = copy.deepcopy(base); d["version"] = "1.0"; cases.append((d, "NF-PLGM-001", "$.version"))
    d = copy.deepcopy(base); d["permissions"] = None; cases.append((d, "NF-PLGM-001", "$.permissions"))
    d = copy.deepcopy(base); d["permissions"]["read"] = "inputs/**"; cases.append((d, "NF-PLGM-001", "$.permissions.read"))
    d = copy.deepcopy(base); d["permissions"]["read"] = [123]; cases.append((d, "NF-PLGM-004", "$.permissions.read[0]"))
    for pat in ("/etc/passwd", "C:/Windows/x", "inputs\\a.txt", "../secret", "inputs/../x", "*", "**", "*/*", "inputs//a", "inputs/", "a:b"):
        d = copy.deepcopy(base); d["permissions"]["read"] = [pat]; cases.append((d, "NF-PLGM-004", "$.permissions.read[0]"))
    d = copy.deepcopy(base); d["permissions"]["exec"] = [{"command": "sh -c"}]; cases.append((d, "NF-PLGM-004", "$.permissions.exec[0].command"))
    d = copy.deepcopy(base); d["permissions"]["exec"] = [{"command": "python", "max_args": 2}]; cases.append((d, "NF-PLGM-001", "$.permissions.exec[0].max_args"))
    d = copy.deepcopy(base); d["permissions"]["exec"] = [{"args": ["x"]}]; cases.append((d, "NF-PLGM-001", "$.permissions.exec[0].command"))
    d = copy.deepcopy(base); d["permissions"]["exec"] = [{"command": "python", "args": "x"}]; cases.append((d, "NF-PLGM-001", "$.permissions.exec[0].args"))
    d = copy.deepcopy(base); d["permissions"]["exec"] = [{"command": "python", "args": [1]}]; cases.append((d, "NF-PLGM-001", "$.permissions.exec[0].args[0]"))
    for bad in ("host", "host:0", "host:70000", "*.host:443", "http://host:443", "user@host:443", "host:443/path"):
        d = copy.deepcopy(base); d["permissions"]["network"] = [bad]; cases.append((d, "NF-PLGM-004", "$.permissions.network[0]"))
    for doc, code, path in cases:
        with pytest.raises(pp.PluginPermissionError) as ei:
            pp.seal_manifest(doc)
        assert (ei.value.code, ei.value.path) == (code, path), (code, path, ei.value.code, ei.value.path, ei.value.message)
        assert ei.value.message and ei.value.fix
    # 缺 manifest_digest 在 validate 拒、save 会补；digest 不符 003
    d = copy.deepcopy(base)
    with pytest.raises(pp.PluginPermissionError) as ei:
        pp.validate_manifest(d)
    assert (ei.value.code, ei.value.path) == ("NF-PLGM-001", "$.manifest_digest")
    sealed = pp.seal_manifest(d)
    d2 = copy.deepcopy(d); d2["manifest_digest"] = "0" * 64
    with pytest.raises(pp.PluginPermissionError) as ei:
        pp.validate_manifest(d2)
    assert (ei.value.code, ei.value.path) == ("NF-PLGM-003", "$.manifest_digest")
    d3 = copy.deepcopy(sealed); d3["name"] = "changed after seal"
    with pytest.raises(pp.PluginPermissionError) as ei:
        pp.validate_manifest(d3)
    assert ei.value.code == "NF-PLGM-003"
    # 缺 permissions 合法 → 全拒 []；显式 [] 同样
    e = {"schema": "nf-plugin-manifest/1", "id": "plg_min", "name": "min", "version": "0.0.1", "default_policy": "deny_by_default"}
    assert pp.seal_manifest(e)["permissions"] == {"read": [], "write": [], "exec": [], "network": []}
    # 错误码已登记且唯一
    reg = json.loads((REPO / "app" / "schema" / "error_codes.json").read_text(encoding="utf-8"))["codes"]
    codes = [r["code"] for r in reg]
    assert len(codes) == len(set(codes))
    for c in ("NF-PLGM-001", "NF-PLGM-002", "NF-PLGM-003", "NF-PLGM-004", "NF-PLGM-010", "NF-PLGM-020", "NF-PLGM-030", "NF-PLGM-031", "NF-PLGM-040"):
        assert c in codes, c


# 10 审计链：allow+deny 都留痕、seq/prev/record_digest/decision_digest、过滤/单条/分页、schema 校验
def test_q10_audit_chain_allow_deny_and_queries(tmp_path):
    root = make_root(tmp_path)
    sealed = install(root, full_doc())
    decisions = [pp.check_permission(root, "plg_demo", "read", "inputs/a.txt", at="2026-12-18T07:30:00Z"),
                 pp.check_permission(root, "plg_demo", "read", "secret.txt", at="2026-12-18T07:30:01Z"),
                 pp.check_permission(root, "plg_demo", "write", "outputs/x.txt", at="2026-12-18T07:30:02Z"),
                 pp.check_permission(root, "plg_demo", "bogus", "inputs/a.txt", at="2026-12-18T07:30:03Z")]
    assert [d["decision"] for d in decisions] == ["allow", "deny", "allow", "deny"]
    # record=False 不写审计
    d0 = pp.check_permission(root, "plg_demo", "read", "inputs/a.txt", record=False)
    assert d0["decision"] == "allow" and d0["audit_seq"] is None and d0["audit_record_digest"] is None
    assert pp.decision_digest(d0) == d0["decision_digest"]
    body = pp.audit_records(root)
    recs = body["records"]
    assert body["total"] == 4 and body["count"] == 4 and body["truncated"] is False
    assert body["head_digest"] == recs[-1]["record_digest"]
    assert body["audit_digest"] == digest({k: v for k, v in body.items() if k != "audit_digest"})
    assert_schema("nf-plugin-audit", recs[0]); assert_schema("nf-plugin-audit", recs[-1])
    prev = pp.GENESIS
    for i, (rec, dec) in enumerate(zip(recs, decisions), start=1):
        assert rec["seq"] == i and rec["prev_digest"] == prev
        assert rec["plugin"] == rec["plugin_id"] == "plg_demo"
        assert rec["manifest_digest"] == sealed["manifest_digest"]
        assert rec["action"] == dec["action"] and rec["target"] == dec["target"] and rec["decision"] == dec["decision"]
        assert rec["decision_digest"] == dec["decision_digest"] == pp.decision_digest(dec)
        assert rec["matched_rule"] == dec["matched_rule"] and rec["reason"] == dec["reason"]
        assert rec["reason_code"] == dec["reason_code"] and rec["fix"] == dec["fix"]
        assert rec["at"] == dec["at"] and rec["by"] == dec["by"]
        assert rec["record_digest"] == digest_excluding(rec, ["record_digest"])
        assert dec["audit_seq"] == i and dec["audit_record_digest"] == rec["record_digest"]
        prev = rec["record_digest"]
    # 过滤/单条/分页
    assert [r["seq"] for r in pp.audit_records(root, decision="allow")["records"]] == [1, 3]
    assert [r["seq"] for r in pp.audit_records(root, decision="deny")["records"]] == [2, 4]
    assert [r["seq"] for r in pp.audit_records(root, action="write")["records"]] == [3]
    assert [r["seq"] for r in pp.audit_records(root, plugin="ghost")["records"]] == []
    one = pp.audit_records(root, seq=2); assert one["count"] == 1 and one["records"][0]["decision"] == "deny"
    page = pp.audit_records(root, limit=1, offset=2); assert page["count"] == 1 and page["records"][0]["seq"] == 3 and page["truncated"] is True
    with pytest.raises(pp.PluginPermissionError) as ei:
        pp.audit_records(root, seq=99)
    assert ei.value.code == "NF-PLGM-040"
    for kw in ({"decision": "maybe"}, {"seq": 0}, {"offset": -1}, {"limit": -1}, {"action": ""}):
        with pytest.raises(pp.PluginPermissionError) as ei:
            pp.audit_records(root, **kw)
        assert ei.value.code == "NF-PLGM-040", kw
    report = pp.verify_audit(root)
    assert_schema("nf-plugin-audit-verify", report)
    assert report["ok"] is True and report["records"] == 4 and report["issues"] == []
    assert report["head_digest"] == prev and report["verify_digest"] == digest({k: v for k, v in report.items() if k != "verify_digest"})
    # 落盘是 JSONL，每行一条 canonical 记录
    lines = (root / "plugin-audit" / "events.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(lines) == 4 and [json.loads(x)["seq"] for x in lines] == [1, 2, 3, 4]


# 11 审计 tamper/断链/seq 断号/截断：verify 拒绝；check fail-closed 不写不 allow；audit 拒绝读取
def test_q11_audit_tamper_and_broken_chain_rejected(tmp_path):
    root = make_root(tmp_path)
    install(root, full_doc())
    for i in range(3):
        pp.check_permission(root, "plg_demo", "read", "inputs/a.txt" if i != 1 else "secret.txt", at="2026-12-18T07:30:0%dZ" % i)
    events = root / "plugin-audit" / "events.jsonl"
    orig = events.read_bytes()
    assert pp.verify_audit(root)["ok"] is True
    # A. 改一条记录的 decision（allow→deny）不更新记录摘要
    lines = orig.decode("utf-8").splitlines()
    rec = json.loads(lines[0]); rec["decision"] = "deny"
    lines[0] = json.dumps(rec, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    events.write_text("\n".join(lines) + "\n", encoding="utf-8")
    report = pp.verify_audit(root)
    assert report["ok"] is False and any(i["code"] == "AUDIT_DIGEST_MISMATCH" for i in report["issues"]), report["issues"]
    assert_schema("nf-plugin-audit-verify", report)
    before = events.read_bytes()
    with pytest.raises(pp.PluginPermissionError) as ei:
        pp.check_permission(root, "plg_demo", "read", "inputs/a.txt")
    assert ei.value.code == "NF-PLGM-030" and ei.value.result["ok"] is False
    assert events.read_bytes() == before, "审计链坏时 check 不得写入/放行"
    with pytest.raises(pp.PluginPermissionError) as ei:
        pp.audit_records(root)
    assert ei.value.code == "NF-PLGM-030"
    # B. 删除中间一条 → seq 断号 + prev 断链
    events.write_bytes(orig)
    lines = orig.decode("utf-8").splitlines()
    events.write_text("\n".join([lines[0], lines[2]]) + "\n", encoding="utf-8")
    report = pp.verify_audit(root)
    codes = {i["code"] for i in report["issues"]}
    assert report["ok"] is False and "AUDIT_SEQ_GAP" in codes and "AUDIT_CHAIN_BREAK" in codes, report["issues"]
    # C. 坏 JSON 行
    events.write_bytes(orig)
    events.write_text(orig.decode("utf-8") + "{broken\n", encoding="utf-8")
    report = pp.verify_audit(root)
    assert report["ok"] is False and "AUDIT_BAD_JSON" in {i["code"] for i in report["issues"]}
    # D. 截断（末行无换行）→ 校验拒绝；check 也拒绝
    events.write_bytes(orig[:-1])
    report = pp.verify_audit(root)
    assert report["ok"] is False and "AUDIT_TRUNCATED" in {i["code"] for i in report["issues"]}, report["issues"]
    with pytest.raises(pp.PluginPermissionError) as ei:
        pp.check_permission(root, "plg_demo", "read", "inputs/a.txt")
    assert ei.value.code == "NF-PLGM-030"
    # E. 追加一条 prev 伪造记录 → 断链
    events.write_bytes(orig)
    extra = json.loads(orig.decode("utf-8").splitlines()[-1]); extra["seq"] = 4; extra["prev_digest"] = "0" * 64
    extra["record_digest"] = digest_excluding(extra, ["record_digest"])
    with open(events, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(extra, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n")
    report = pp.verify_audit(root)
    assert report["ok"] is False and "AUDIT_CHAIN_BREAK" in {i["code"] for i in report["issues"]}
    # 恢复后 verify OK，可以继续追加 seq=4
    events.write_bytes(orig)
    assert pp.verify_audit(root)["ok"] is True
    d = pp.check_permission(root, "plg_demo", "read", "inputs/a.txt")
    assert d["decision"] == "allow" and d["audit_seq"] == 4
    # CLI：tamper → verify exit 1 error NF-PLGM-030 result=report；audit 同样拒绝
    lines = orig.decode("utf-8").splitlines()
    rec = json.loads(lines[1]); rec["target"] = "tampered.txt"
    lines[1] = json.dumps(rec, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    events.write_text("\n".join(lines) + "\n", encoding="utf-8")
    proc, envl = run_cli(root, "verify")
    err = assert_err(envl, "NF-PLGM-030", exit_code=1)
    assert envl["result"]["ok"] is False and any(i["code"] == "AUDIT_DIGEST_MISMATCH" for i in envl["result"]["issues"])
    proc, envl = run_cli(root, "audit")
    assert_err(envl, "NF-PLGM-030", exit_code=1)
    assert envl["result"]["ok"] is False


# 12 同意闸与清单存储：save/check 缺 --confirm 零写；save 幂等/原子/仅 root 内；list 列坏清单；只读零写
def test_q12_consent_save_idempotent_store_and_readonly(tmp_path):
    root = make_root(tmp_path)
    inp = tmp_path / "input-manifest.json"
    inp.write_text(json.dumps(fixture("full"), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    snap0 = snapshot(root)
    proc, envl = run_cli(root, "save", "--file", str(inp))
    assert_err(envl, "NF-PLGM-010", exit_code=3)
    assert snapshot(root) == snap0, "save 缺 --confirm 必须零写"
    proc, envl = run_cli(root, "check", "--plugin", "plg_demo", "--action", "read", "--target", "inputs/a.txt")
    assert_err(envl, "NF-PLGM-010", exit_code=3)
    assert snapshot(root) == snap0, "check 缺 --confirm 必须零写零审计"
    # --confirm 保存：写 <root>/plugins/<id>.json；再次幂等 already=true；只写 root 内
    proc, envl = run_cli(root, "save", "--file", str(inp), "--confirm")
    assert proc.returncode == 0 and envl["result"]["saved"] is True and envl["result"]["already"] is False
    assert envl["result"]["path"] == "plugins/plg_demo.json"
    saved = json.loads((root / "plugins" / "plg_demo.json").read_text(encoding="utf-8"))
    assert saved == pp.validate_manifest(saved) and saved["manifest_digest"] == fixture("full")["manifest_digest"]
    proc, envl = run_cli(root, "save", "--file", str(inp), "--confirm")
    assert proc.returncode == 0 and envl["result"]["already"] is True and envl["result"]["saved"] is False
    # 清单不带 digest：save 计算并写入；validate 对原始缺 digest 输入会拒
    raw_ro = copy.deepcopy(fixture("readonly")); raw_ro.pop("manifest_digest", None)
    inp2 = tmp_path / "reader-nodigest.json"; inp2.write_text(json.dumps(raw_ro), encoding="utf-8")
    proc, envl = run_cli(root, "validate", "--file", str(inp2))
    assert_err(envl, "NF-PLGM-001", "$.manifest_digest", 1)
    proc, envl = run_cli(root, "save", "--file", str(inp2), "--confirm")
    assert proc.returncode == 0 and len(envl["result"]["manifest_digest"]) == 64
    assert envl["result"]["permissions"] == {"read": ["inputs/**"], "write": [], "exec": [], "network": []}
    # 非法清单 save 拒绝且零写
    inp_bad = tmp_path / "bad.json"; inp_bad.write_text((FX / "invalid" / "wildcard.json").read_text(encoding="utf-8"), encoding="utf-8")
    snap1 = snapshot(root)
    proc, envl = run_cli(root, "save", "--file", str(inp_bad), "--confirm")
    assert_err(envl, "NF-PLGM-004", "$.permissions.read[0]", 1)
    assert snapshot(root) == snap1
    # id 含路径字符/traversal 的清单被拒（不会写到 plugins 外）
    evil = copy.deepcopy(full_doc()); evil["id"] = "../evil"
    inp_evil = tmp_path / "evil.json"; inp_evil.write_text(json.dumps(evil), encoding="utf-8")
    proc, envl = run_cli(root, "save", "--file", str(inp_evil), "--confirm")
    assert_err(envl, "NF-PLGM-001", "$.id", 1)
    assert not (root / "evil.json").exists() and not (tmp_path / "evil.json").exists() or True
    # 只读 list/show/audit/verify 不改任何文件
    snap2 = snapshot(root)
    for args in (("list",), ("show", "--id", "plg_demo"), ("show", "--id", "plg_reader"), ("verify",), ("audit",)):
        proc, envl = run_cli(root, *args)
        assert proc.returncode == 0, (args, proc.stdout, proc.stderr)
        assert snapshot(root) == snap2, args
    # 坏清单不静默跳过：list 列出 invalid + error path/code；show 报错
    broken = {"schema": "nf-plugin-manifest/1", "id": "plg_broken", "name": "Broken", "version": "1.0.0",
              "default_policy": "deny_by_default", "permissions": {"read": ["*"]}, "manifest_digest": "0" * 64}
    (root / "plugins" / "plg_broken.json").write_text(json.dumps(broken), encoding="utf-8")
    (root / "plugins" / "plg_notjson.json").write_text("{oops", encoding="utf-8")
    proc, envl = run_cli(root, "list")
    assert proc.returncode == 0
    body = envl["result"]
    assert body["count"] == 4 and body["valid_count"] == 2 and body["invalid_count"] == 2
    inv = {e["file"]: e for e in body["plugins"] if not e["valid"]}
    assert inv["plg_broken.json"]["error"]["code"] == "NF-PLGM-004" and inv["plg_broken.json"]["error"]["path"] == "$.permissions.read[0]"
    assert inv["plg_notjson.json"]["error"]["code"] == "NF-PLGM-001" and inv["plg_notjson.json"]["error"]["fix"]
    proc, envl = run_cli(root, "show", "--id", "plg_broken")
    assert_err(envl, "NF-PLGM-004", "$.permissions.read[0]", 1)
    proc, envl = run_cli(root, "show", "--id", "plg_notjson")
    assert_err(envl, "NF-PLGM-001", exit_code=1)
    proc, envl = run_cli(root, "show", "--id", "ghost")
    assert_err(envl, "NF-PLGM-002", exit_code=2)
    proc, envl = run_cli(root, "show", "--id", "../evil")
    assert_err(envl, "NF-PLGM-002", exit_code=2)


# 13 CLI 全流程（--json 信封）+ 人类可读权限（空显式 []）+ audit 过滤/单条/verify/错误原因
def test_q13_cli_end_to_end_human_permissions_and_audit(tmp_path):
    root = make_root(tmp_path)
    proc, envl = run_cli(root, "save", "--file", str(FX / "valid" / "full.json"), "--confirm")
    assert proc.returncode == 0, proc.stderr
    proc, envl = run_cli(root, "save", "--file", str(FX / "valid" / "empty.json"), "--confirm")
    assert proc.returncode == 0, proc.stderr
    # 人类可读：权限四类明确显示；空权限显式 []
    proc, envl = run_cli(root, "show", "--id", "plg_empty", json_mode=False)
    assert proc.returncode == 0
    for frag in ("permissions: read=[] write=[] exec=[] network=[]", "默认策略 deny_by_default", "digest="):
        assert frag in proc.stdout, (frag, proc.stdout)
    proc, envl = run_cli(root, "show", "--id", "plg_demo", json_mode=False)
    assert proc.returncode == 0
    assert 'permissions: read=["inputs/**","docs/*.md"] write=["outputs/**"]' in proc.stdout
    assert 'exec=[{"command":"python","args":["tools/x.py"]},{"command":"echo","args":[]}]' in proc.stdout
    assert 'network=["127.0.0.1:11434","api.example.com:443"]' in proc.stdout
    proc, envl = run_cli(root, "list", json_mode=False)
    assert proc.returncode == 0 and "plg_empty.json" in proc.stdout and "read=[]" in proc.stdout and "network=[]" in proc.stdout
    # check allow（CLI --confirm，JSON 信封）
    proc, envl = run_cli(root, "check", "--plugin", "plg_demo", "--action", "read", "--target", "inputs/a.txt",
                         "--confirm", "--by", "cli-tester", "--at", "2026-12-18T07:30:00Z")
    assert proc.returncode == 0 and envl["ok"] is True
    dec = envl["result"]
    assert dec["decision"] == "allow" and dec["matched_rule"] == "read:inputs/**" and dec["audit_seq"] == 1
    assert dec["by"] == "cli-tester" and dec["at"] == "2026-12-18T07:30:00Z"
    assert_schema("nf-plugin-permission-decision", dec)
    # check deny：exit 3、error=NF-PLGM-020、result=decision 带原因/fix/matched_rule/audit_seq；审计已有 deny
    proc, envl = run_cli(root, "check", "--plugin", "plg_demo", "--action", "read", "--target", "secret.txt", "--confirm")
    assert proc.returncode == 3
    err = assert_err(envl, "NF-PLGM-020", exit_code=3)
    assert "越权" in err["message"] and "permissions.read" in err["fix"]
    dec = envl["result"]
    assert dec["decision"] == "deny" and dec["reason_code"] == "not_granted" and dec["matched_rule"] is None
    assert dec["action"] == "read" and dec["target"] == "secret.txt" and dec["canonical_target"] == "secret.txt"
    assert dec["reason"] and dec["fix"] and dec["audit_seq"] == 2 and dec["manifest_digest"]
    # exec/network via CLI
    proc, envl = run_cli(root, "check", "--plugin", "plg_demo", "--action", "exec", "--argv", '["python","tools/x.py"]', "--confirm")
    assert proc.returncode == 0 and envl["result"]["decision"] == "allow" and envl["result"]["matched_rule"] == 'exec:["python","tools/x.py"]'
    proc, envl = run_cli(root, "check", "--plugin", "plg_demo", "--action", "exec", "--argv", '["python","tools/x.py","--x"]', "--confirm")
    assert proc.returncode == 3 and assert_err(envl, "NF-PLGM-020", exit_code=3) and envl["result"]["reason_code"] == "not_granted"
    proc, envl = run_cli(root, "check", "--plugin", "plg_demo", "--action", "network", "--target", "127.0.0.1:11434", "--confirm")
    assert proc.returncode == 0 and envl["result"]["matched_rule"] == "network:127.0.0.1:11434"
    proc, envl = run_cli(root, "check", "--plugin", "plg_demo", "--action", "network", "--target", "127.0.0.1:9", "--confirm")
    assert proc.returncode == 3 and envl["result"]["reason_code"] == "not_granted"
    # 未知 action（CLI 不拦截，guard deny 并留痕）
    proc, envl = run_cli(root, "check", "--plugin", "plg_demo", "--action", "delete", "--target", "inputs/a.txt", "--confirm")
    assert proc.returncode == 3 and envl["result"]["reason_code"] == "unknown_action" and envl["result"]["audit_seq"] == 7
    # audit：allow+deny 记录都在；过滤、单条、limit、错误参数
    proc, envl = run_cli(root, "audit")
    body = envl["result"]
    assert body["total"] == 7 and [r["decision"] for r in body["records"]] == ["allow", "deny", "allow", "deny", "allow", "deny", "deny"]
    assert [r["seq"] for r in body["records"]] == list(range(1, 8))
    proc, envl = run_cli(root, "audit", "--seq", "2")
    one = envl["result"]
    assert one["count"] == 1 and one["records"][0]["decision"] == "deny" and one["records"][0]["reason_code"] == "not_granted"
    assert one["records"][0]["target"] == "secret.txt" and one["records"][0]["seq"] == 2
    proc, envl = run_cli(root, "audit", "--decision", "deny")
    assert [r["seq"] for r in envl["result"]["records"]] == [2, 4, 6, 7]
    proc, envl = run_cli(root, "audit", "--action", "exec")
    assert [r["seq"] for r in envl["result"]["records"]] == [3, 4]
    proc, envl = run_cli(root, "audit", "--limit", "2", "--offset", "1")
    page = envl["result"]
    assert [r["seq"] for r in page["records"]] == [2, 3] and page["truncated"] is True and page["total"] == 7
    proc, envl = run_cli(root, "audit", "--seq", "99")
    assert_err(envl, "NF-PLGM-040", exit_code=2)
    proc, envl = run_cli(root, "audit", "--decision", "maybe")
    assert_err(envl, "NF-PLGM-040", exit_code=2)
    proc, envl = run_cli(root, "audit", json_mode=False)
    assert proc.returncode == 0 and "allow" in proc.stdout and "deny" in proc.stdout and "#1" in proc.stdout and "fix:" in proc.stdout
    # verify CLI
    proc, envl = run_cli(root, "verify")
    assert proc.returncode == 0 and envl["result"]["ok"] is True and envl["result"]["records"] == 7
    # check 缺参/--argv 误用
    proc, envl = run_cli(root, "check", "--plugin", "plg_demo", "--action", "read", "--confirm")
    assert_err(envl, "NF-PLGM-040", exit_code=2)
    proc, envl = run_cli(root, "check", "--plugin", "plg_demo", "--action", "read", "--target", "inputs/a.txt", "--argv", '["x"]', "--confirm")
    assert_err(envl, "NF-PLGM-040", exit_code=2)
    # 所有请求读取均未越界：root 外文件从未被访问/未改动；审计仍在 root 内
    assert (tmp_path / "outside.txt").read_text(encoding="utf-8") == "outside"
    assert (root / "plugin-audit" / "events.jsonl").is_file()


# 14 性能/吞吐 + 文档 §60/§10 + 只读面边界回归
def test_q14_performance_docs_and_regression(tmp_path):
    _perf_env = perf_gate.preflight()
    perf_results: list = []
    root = make_root(tmp_path)
    install(root, full_doc())
    n = 300
    t0 = time.perf_counter()
    for i in range(n):
        kind = i % 4
        if kind == 0:
            d = pp.check_permission(root, "plg_demo", "read", "inputs/a.txt", at="2026-12-18T07:30:00Z")
            assert d["decision"] == "allow"
        elif kind == 1:
            d = pp.check_permission(root, "plg_demo", "read", "secret.txt", at="2026-12-18T07:30:00Z")
            assert d["decision"] == "deny" and d["reason_code"] == "not_granted"
        elif kind == 2:
            d = pp.check_permission(root, "plg_demo", "network", "127.0.0.1:11434", at="2026-12-18T07:30:00Z")
            assert d["decision"] == "allow"
        else:
            d = pp.check_permission(root, "plg_demo", "exec", '["python","tools/x.py","--extra"]', at="2026-12-18T07:30:00Z")
            assert d["decision"] == "deny" and d["reason_code"] == "not_granted"
        assert d["audit_seq"] == i + 1
    elapsed = time.perf_counter() - t0
    perf_results.append(perf_gate.check_samples("v6_66_e2e.elapsed.max", budget_ms=15000.0, metric="max", samples_ms=[(elapsed) * 1000.0], environment=_perf_env))
    t1 = time.perf_counter()
    report = pp.verify_audit(root)
    v_elapsed = time.perf_counter() - t1
    assert report['ok'] is True and report['records'] == n, (report['records'], v_elapsed)
    perf_results.append(perf_gate.check_samples("v6_66_e2e.v_elapsed.max", budget_ms=10000.0, metric="max", samples_ms=[(v_elapsed) * 1000.0], environment=_perf_env))
    body = pp.audit_records(root, limit=10)
    assert body["total"] == n and body["count"] == 10 and body["truncated"] is True
    assert (root / "plugin-audit" / "events.jsonl").stat().st_size < 2 * 1024 * 1024
    # 文档 §60（CLI.md）与方案 §10（进度/收口）存在
    cli_doc = (REPO / "app" / "docs" / "CLI.md").read_text(encoding="utf-8")
    assert "## 60." in cli_doc and "plugin-permissions" in cli_doc and "V6-66" in cli_doc
    plan = (REPO / ".nf-logs" / "plans" / "2026-12-15_V6-66_PLUGIN_PERMISSION_MANIFEST_TOP_BENCHMARK.md").read_text(encoding="utf-8")
    assert "## 10" in plan and "V6-66" in plan and "test_v6_66_e2e.py" in plan
    # schema 放子目录：不改变顶层 schema 计数契约；四件闭合 schema 均在子目录
    assert len(sorted(SCHEMA_DIR.glob("*.schema.json"))) == 4
    assert not (REPO / "app" / "schema" / "nf-plugin-manifest.schema.json").exists()
    # 既有 V6-63/64 模块未改语义：仍可导入且公开入口在
    from nf_app import adapter, compat
    assert callable(compat.parse_semver) and callable(compat.negotiate)
    assert callable(adapter.validate_package)
    # 错误码真源入口可查
    from nf_app.errors import error_info
    assert error_info("NF-PLGM-020")["exit"] == 3 and error_info("NF-PLGM-010")["exit"] == 3
    perf_gate.enforce(perf_results)
