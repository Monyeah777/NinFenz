"""V7-65 槽位任务模板（nf-slot-task-template/1 + nf-slot-task-instance/1）e2e（14 道）。

T01 10 份 closed schema/NF-STT-001..005/8 子命令(render 别名)/CLI docs §127/plan §10/纯 Python AST/恰好 14 道；
T02 fixtures 按最终 LF 磁盘字节摘要/verify/list/show valid/真实 JSON Schema 可校验/摘要复算；
T03 publish closed 定义：prompt 文本+版本+占位、constraints、真实 output_schema；只存任务定义，拒绝正文/候选/旧输出字段，无正文参数；
T04 SemVer 1.0.0→1.1.0→2.0.0 多版本可辨/旧版字节不变/同版同内容幂等/同版异内容冲突/无效 SemVer 拒绝；
T05 diff 结构化列 prompt/constraints/output_schema/slot_kind 变化 + digest 复算 + 缺/坏目标；
T06 instantiate docA/docB 真实新文档+不同标题变量 → 不同实例、同一模板版本+digest pin、constraints/schema 原样、无旧内容；
T07 缺/未知变量、残留占位、坏值、坏 schema、畸形占位、坏文档、坏引用全部拒绝零写；
T08 tamper 模板 version/prompt/constraints/schema/digest 等 → invalid 003（含重签后语义不合法仍拒）；
T09 tamper 实例 template_ref/variables/prompt/constraints/schema/doc_ref/digest 等 → invalid 003（含重签后与模板不成套仍拒）；
T10 stale：模板文件被改/删、doc_ref 文档被改/删、--expect-digest 不符 → stale 004；新版本不影响旧实例 pin；
T11 CLI 信封/root 前后位置/human 输出/instantiate 位置参数与 --template/render 别名/publish 不接受正文参数；
T12 list/instances 坏记录进 invalid 不静默、name 过滤、缺失目标 002、空 root exit0 不建目录；
T13 性能 30+30 verify、LF 无 BOM、fixture 最终摘要、无 temp/undefined、确定性重建、V7-64/V7-63 回归、恰好 14 道；
T14 端到端验收故事：从定义发布 3 版→不可变→diff→换两份新文档实例化→无旧内容→全套 verify→tamper/stale 拒绝→恢复 valid。
"""
from __future__ import annotations

import ast
import contextlib
import copy
import hashlib
import io
import json
import shutil
import sys
import time
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from conftest import CLI_DIR, FIXTURES, REPO, SCHEMA_DIR

sys.path.insert(0, str(CLI_DIR))
from nf_app import cli as nf_cli  # noqa: E402
from nf_app import collab_edit as ce  # noqa: E402
from nf_app import slot_task_template as stt  # noqa: E402
from nf_app import source_coloring as sc  # noqa: E402
from nf_app.canonical import canonical_bytes, digest, loads_strict, sha256_hex  # noqa: E402
from nf_app.errors import AppError  # noqa: E402
import perf_gate

FX = FIXTURES / "slot_task_template"
ROOT_FX = FX / "root"
EX = json.loads((FX / "examples.json").read_text(encoding="utf-8"))
SCHEMA_ROOT = SCHEMA_DIR / "slot_task_template"
CLI_DOC = REPO / "app" / "docs" / "CLI.md"
PLAN_DOC = REPO / ".nf-logs" / "plans" / "2026-12-15_V7-65_SLOT_TASK_TEMPLATE_TOP_BENCHMARK.md"
MODULE = CLI_DIR / "nf_app" / "slot_task_template.py"
CMD_MODULE = CLI_DIR / "nf_app" / "commands" / "slot_task_template_cmd.py"
TEST_FILE = Path(__file__).resolve()
BOM = b"\xef\xbb\xbf"
DRAFT = "https://json-schema.org/draft/2020-12/schema"
CODES = {c["code"]: c for c in json.loads((SCHEMA_DIR / "error_codes.json").read_text(encoding="utf-8"))["codes"]}
STT_CODES = ["NF-STT-%03d" % i for i in range(1, 6)]
SUBS = ["publish", "list", "show", "diff", "instantiate", "render", "instances", "verify"]
FORBIDDEN_IMPORT = {"subprocess", "tempfile", "shutil", "zipfile", "socket", "urllib", "requests", "http",
                    "ftplib", "telnetlib", "openai", "anthropic", "ctypes"}
TEMPLATE_KEYS = {"schema", "id", "name", "template_version", "slot_kind", "prompt", "constraints",
                 "output_schema", "created_at", "by", "template_digest"}
INSTANCE_KEYS = {"schema", "id", "template_ref", "doc_ref", "slot_id", "variables", "prompt", "constraints",
                 "output_schema", "created_at", "by", "instance_digest"}
MARKERS = EX["markers"]
OLD_MARKERS = [MARKERS["old_doc_a"], MARKERS["doc_a_title"], MARKERS["old_slot"], MARKERS["audience_a"]]
NEW_MARKERS = [MARKERS["new_doc_b"], MARKERS["doc_b_title"], MARKERS["new_slot"], MARKERS["audience_b"]]
VALIDATORS: dict[str, Draft202012Validator] = {}
_CACHED_PARSER = None


class _InProcResult:
    def __init__(self, code: int, out: str, err: str) -> None:
        self.returncode = code
        self.stdout = out
        self.stderr = err

    def envelope(self) -> dict:
        text = self.stdout.strip()
        assert text, "stdout 为空；stderr=%s" % self.stderr[:1000]
        assert "\n" not in text, "--json 必须是单行 JSON"
        env = json.loads(text)
        assert set(env) == {"ok", "exit", "result", "error"}, env
        assert env["exit"] == self.returncode, (env["exit"], self.returncode)
        assert env["ok"] is (env["exit"] == 0), env
        if env["exit"] != 0:
            assert env["error"] and env["error"]["code"] and env["error"]["message"] and env["error"]["fix"], env
        return env


def _run_argv(argv: list[str]) -> _InProcResult:
    global _CACHED_PARSER
    out = io.StringIO()
    err = io.StringIO()
    if _CACHED_PARSER is None:
        _CACHED_PARSER = nf_cli.build_parser()
    orig = nf_cli.build_parser
    nf_cli.build_parser = lambda: _CACHED_PARSER
    try:
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = nf_cli.main(list(argv))
            except SystemExit as exc:
                code = int(exc.code or 0)
    finally:
        nf_cli.build_parser = orig
    return _InProcResult(int(code or 0), out.getvalue(), err.getvalue())


def _cli(root: Path, *args: str, human: bool = False, root_last: bool = False) -> _InProcResult:
    base = ["slot-template"] if human else ["--json", "slot-template"]
    if root_last:
        return _run_argv(base + list(args) + ["--root", str(root)])
    return _run_argv(base + ["--root", str(root)] + list(args))


def _ok(res) -> dict:
    env = res.envelope()
    assert env["ok"] is True and res.returncode == 0, (env, res.stderr[:1200])
    return env["result"]


def _err(res, code: str) -> dict:
    env = res.envelope()
    assert env["ok"] is False and res.returncode == CODES[code]["exit"], (code, env, res.stderr[:800])
    assert env["error"]["code"] == code, env["error"]
    return env


def _raises(code: str, fn) -> AppError:
    with pytest.raises(AppError) as ei:
        fn()
    assert ei.value.code == code, (ei.value.code, ei.value.message)
    return ei.value


def _v(key: str) -> Draft202012Validator:
    v = VALIDATORS.get(key)
    if v is None:
        v = Draft202012Validator(json.loads((SCHEMA_ROOT / stt.SCHEMA_FILES[key]).read_text(encoding="utf-8")))
        VALIDATORS[key] = v
    return v


def _validate(key: str, doc) -> None:
    errs = sorted(_v(key).iter_errors(doc), key=lambda e: list(map(str, e.absolute_path)))
    assert not errs, (key, [(list(e.absolute_path), e.message[:220]) for e in errs[:5]])


def _fresh(tmp_path: Path, name: str = "root") -> Path:
    root = tmp_path / name
    shutil.copytree(ROOT_FX, root)
    return root


def _snapshot(root: Path) -> dict:
    out = {}
    for p in sorted(root.rglob("*")):
        if p.is_file():
            out[p.relative_to(root).as_posix()] = hashlib.sha256(p.read_bytes()).hexdigest()
    return out


def _tmpl(root: Path, ver: str) -> dict:
    return loads_strict((root / EX["templates"][ver]["path"]).read_bytes())


def _inst(root: Path, key: str) -> dict:
    return loads_strict((root / EX["instances"][key]["path"]).read_bytes())


def _def(root: Path, ver: str) -> dict:
    return loads_strict((root / EX["definitions"][ver]).read_bytes())


def _write_def(root: Path, fname: str, defn: dict) -> str:
    rel = "slot-task-definitions/" + fname
    (root / rel).write_bytes(canonical_bytes(defn))
    return rel


def _write_vars(root: Path, fname: str, obj: dict) -> str:
    rel = "slot-task-variables/" + fname
    (root / rel).write_bytes(canonical_bytes(obj))
    return rel


def _resign_template(rec: dict) -> dict:
    out = copy.deepcopy(rec)
    core = {k: v for k, v in out.items() if k not in ("id", "template_digest")}
    td = digest(core)
    out["template_digest"] = td
    out["id"] = "stt_" + td[:16]
    return out


def _resign_instance(rec: dict) -> dict:
    out = copy.deepcopy(rec)
    core = {k: v for k, v in out.items() if k not in ("id", "instance_digest")}
    dg = digest(core)
    out["instance_digest"] = dg
    out["id"] = "sti_" + dg[:16]
    return out


def _write_template(root: Path, ver: str, rec: dict) -> None:
    (root / EX["templates"][ver]["path"]).write_bytes(canonical_bytes(rec))


def _rewrite_reinst(root: Path, old_iid: str, rec: dict) -> str:
    out = _resign_instance(rec)
    old_path = root / "slot-task-instances" / (old_iid + ".json")
    if old_path.exists():
        old_path.unlink()
    (root / "slot-task-instances" / (out["id"] + ".json")).write_bytes(canonical_bytes(out))
    return out["id"]


def _codes(res: dict) -> set:
    return {i["code"] for i in res["issues"]}


def _inst_count(root: Path) -> int:
    d = root / "slot-task-instances"
    return len(list(d.glob("*.json"))) if d.is_dir() else 0


# --------------------------------------------------------------------------- T01
def test_t01_schema_contract_codes_docs_ast_and_count() -> None:
    assert set(stt.SCHEMA_FILES) == {"template", "definition", "instance", "publish", "show", "diff",
                                     "verify", "list", "instances", "instantiate"}
    assert len(list(SCHEMA_ROOT.glob("*.json"))) == 10
    for key, fname in stt.SCHEMA_FILES.items():
        path = SCHEMA_ROOT / fname
        assert path.is_file(), path
        data = path.read_bytes()
        assert not data.startswith(BOM) and b"\r\n" not in data, fname
        schema = json.loads(data.decode("utf-8"))
        assert schema["$schema"] == DRAFT, fname
        assert schema["type"] == "object" and schema["additionalProperties"] is False, key
        Draft202012Validator.check_schema(schema)
    assert json.loads((SCHEMA_ROOT / stt.SCHEMA_FILES["template"]).read_text(encoding="utf-8"))["properties"]["schema"]["const"] == "nf-slot-task-template/1"
    assert json.loads((SCHEMA_ROOT / stt.SCHEMA_FILES["definition"]).read_text(encoding="utf-8"))["properties"]["schema"]["const"] == "nf-slot-task-template-publish/1"
    assert json.loads((SCHEMA_ROOT / stt.SCHEMA_FILES["instance"]).read_text(encoding="utf-8"))["properties"]["schema"]["const"] == "nf-slot-task-instance/1"
    assert set(json.loads((SCHEMA_ROOT / stt.SCHEMA_FILES["template"]).read_text(encoding="utf-8"))["required"]) == TEMPLATE_KEYS
    assert set(json.loads((SCHEMA_ROOT / stt.SCHEMA_FILES["instance"]).read_text(encoding="utf-8"))["required"]) == INSTANCE_KEYS
    for code in STT_CODES:
        assert code in CODES, code
        row = CODES[code]
        assert row["severity"] == "error" and row["message"] and row["fix"], code
        assert row["exit"] == {"NF-STT-001": 1, "NF-STT-002": 2, "NF-STT-003": 3, "NF-STT-004": 3, "NF-STT-005": 1}[code]
    parser = nf_cli.build_parser()
    sub = next(a for a in parser._actions if a.dest == "command").choices["slot-template"]
    st_sub = next(a for a in sub._actions if getattr(a, "dest", "") == "slot_template_cmd")
    for name in SUBS:
        assert name in st_sub.choices, name
    assert st_sub.choices["render"] is st_sub.choices["instantiate"]
    for forbidden in ("--doc", "--content", "--text", "--body", "--document"):
        for pname in ("publish", "list", "show", "diff", "instances", "verify"):
            cp = st_sub.choices[pname]
            opts = {o for a in cp._actions for o in a.option_strings}
            assert forbidden not in opts, (pname, forbidden)
    doc = CLI_DOC.read_text(encoding="utf-8")
    marker = "## 127."
    assert marker in doc and "nf slot-template" in doc[doc.index(marker):]
    tail = doc[doc.index(marker):]
    for token in ["nf-slot-task-template/1", "nf-slot-task-instance/1", "SemVer", "1.0.0", "1.1.0", "2.0.0",
                  "prompt", "placeholders", "constraints", "output_schema", "template_digest", "instance_digest",
                  "template_ref", "doc_ref", "publish", "list", "show", "diff", "instantiate", "instances", "verify",
                  "tamper", "stale", "MCP/Studio 如实未做", "NF-STT-001", "NF-STT-005", "未接"]:
        assert token in tail, token
    plan = PLAN_DOC.read_text(encoding="utf-8")
    assert "## 10." in plan
    ptail = plan[plan.rfind("## 10."):]
    for token in ["NF-STT-001", "NF-STT-005", "slot_task_template.py", "slot_task_template_cmd.py",
                  "test_v7_65_e2e.py", "slot_task_template/", "14 道", "未接"]:
        assert token in ptail, token
    for path in (MODULE, CMD_MODULE):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        mods = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                mods.update(a.name.split(".")[0] for a in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                mods.add(node.module.split(".")[0])
        assert not (mods & FORBIDDEN_IMPORT), (path.name, mods & FORBIDDEN_IMPORT)
    fn_names = [n.name for n in ast.parse(TEST_FILE.read_text(encoding="utf-8")).body
                if isinstance(n, ast.FunctionDef) and n.name.startswith("test_")]
    assert len(fn_names) == 14, fn_names


# --------------------------------------------------------------------------- T02
def test_t02_fixtures_final_lf_digests_verify_list_show_and_real_schema() -> None:
    for rel, want in EX["files"].items():
        p = ROOT_FX / rel
        assert p.is_file(), rel
        data = p.read_bytes()
        assert not data.startswith(BOM) and b"\r\n" not in data, rel
        assert hashlib.sha256(data).hexdigest() == want, rel
    assert len(EX["templates"]) == 3 and len(EX["instances"]) == 2
    for ver in ("1.0.0", "1.1.0", "2.0.0"):
        t = _tmpl(ROOT_FX, ver)
        _validate("template", t)
        assert set(t) == TEMPLATE_KEYS, t.keys()
        core = {k: v for k, v in t.items() if k not in ("id", "template_digest")}
        assert t["template_digest"] == digest(core) == EX["templates"][ver]["template_digest"]
        assert t["id"] == "stt_" + t["template_digest"][:16] == EX["templates"][ver]["id"]
        assert t["name"] == "outline-slot" and t["template_version"] == ver and t["slot_kind"] == "outline"
        assert t["by"] == "human:editor" and isinstance(t["output_schema"], dict)
        assert t["prompt"]["version"] == EX["templates"][ver]["prompt_version"]
        assert t["prompt"]["placeholders"] == ["audience", "doc_title", "slot_id"]
        assert t["constraints"] and all(c["id"] and c["kind"] and c["field"].startswith("/") for c in t["constraints"])
        Draft202012Validator.check_schema(t["output_schema"])
        assert t["output_schema"]["$schema"] == DRAFT and t["output_schema"]["type"] == "object"
    v11 = Draft202012Validator(_tmpl(ROOT_FX, "1.1.0")["output_schema"])
    good11 = {"title": "提纲", "text": "这是一段足够长的提纲正文内容，用于验证真实 JSON Schema 可校验。"}
    assert list(v11.iter_errors(good11)) == []
    assert list(v11.iter_errors({"title": "提纲"}))
    assert list(v11.iter_errors({**good11, "extra": 1}))
    v20 = Draft202012Validator(_tmpl(ROOT_FX, "2.0.0")["output_schema"])
    good20 = {"title": "提纲", "text": "这是一段足够长的结构化提纲正文内容。", "points": [{"heading": "要点", "detail": "说明"}]}
    assert list(v20.iter_errors(good20)) == []
    assert list(v20.iter_errors({k: v for k, v in good20.items() if k != "points"}))
    assert list(v20.iter_errors({**good20, "points": []}))
    assert list(v20.iter_errors({**good20, "points": [{"heading": "缺 detail"}]}))
    pin = EX["instances"]["docA"]["template_ref"]
    assert pin == EX["instances"]["docB"]["template_ref"]
    assert pin == {"name": "outline-slot", "version": "1.1.0", "digest": _tmpl(ROOT_FX, "1.1.0")["template_digest"]}
    t11 = _tmpl(ROOT_FX, "1.1.0")
    for key in ("docA", "docB"):
        i = _inst(ROOT_FX, key)
        _validate("instance", i)
        assert set(i) == INSTANCE_KEYS, i.keys()
        core = {k: v for k, v in i.items() if k not in ("id", "instance_digest")}
        assert i["instance_digest"] == digest(core) == EX["instances"][key]["instance_digest"]
        assert i["id"] == "sti_" + i["instance_digest"][:16] == EX["instances"][key]["id"]
        assert i["template_ref"] == pin
        assert i["doc_ref"]["digest"] == sha256_hex((ROOT_FX / i["doc_ref"]["path"]).read_bytes())
        assert i["doc_ref"] == EX["instances"][key]["doc_ref"]
        assert i["constraints"] == t11["constraints"] and i["output_schema"] == t11["output_schema"]
        assert i["prompt"] == EX["instances"][key]["prompt"] and i["prompt"]["version"] == "1.1"
        assert "{{" not in i["prompt"]["text"] and "}}" not in i["prompt"]["text"]
        assert i["created_at"] == ("2026-12-19T12:30:00Z" if key == "docA" else "2026-12-19T12:31:00Z")
    assert _inst(ROOT_FX, "docA")["id"] != _inst(ROOT_FX, "docB")["id"]
    before = _snapshot(ROOT_FX)
    vt = stt.verify(ROOT_FX, "outline-slot@1.1.0")
    _validate("verify", vt)
    assert vt["state"] == "valid" and vt["valid"] is True and vt["kind"] == "template" and vt["scope"] == "target"
    assert vt["counts"] == {"records": 1, "templates": 1, "instances": 0, "valid": 1, "invalid": 0, "stale": 0}
    assert vt["items"][0]["digest"] == t11["template_digest"] and vt["target"] == "outline-slot@1.1.0"
    assert vt["verify_digest"] == digest({k: v for k, v in vt.items() if k != "verify_digest"})
    vi = stt.verify(ROOT_FX, EX["instances"]["docA"]["id"])
    _validate("verify", vi)
    assert vi["state"] == "valid" and vi["kind"] == "instance" and vi["valid"] is True
    assert vi["items"][0]["digest"] == EX["instances"]["docA"]["instance_digest"]
    assert vi["verify_digest"] == digest({k: v for k, v in vi.items() if k != "verify_digest"})
    va = stt.verify(ROOT_FX)
    _validate("verify", va)
    assert va["state"] == "valid" and va["scope"] == "all" and va["valid"] is True
    assert va["counts"] == {"records": 5, "templates": 3, "instances": 2, "valid": 5, "invalid": 0, "stale": 0}
    assert va["verify_digest"] == digest({k: v for k, v in va.items() if k != "verify_digest"})
    la = stt.list_templates(ROOT_FX)
    _validate("list", la)
    assert la["count"] == 3 and la["counts"] == {"valid": 3, "invalid": 0} and la["invalid"] == []
    assert [e["version"] for e in la["templates"]] == ["1.0.0", "1.1.0", "2.0.0"]
    assert la["names"] == [{"name": "outline-slot", "versions": ["1.0.0", "1.1.0", "2.0.0"], "latest": "2.0.0"}]
    assert len({e["id"] for e in la["templates"]}) == 3 and len({e["template_digest"] for e in la["templates"]}) == 3
    assert all(e["state"] == "valid" and e["valid"] is True for e in la["templates"])
    assert la["list_digest"] == digest({k: v for k, v in la.items() if k != "list_digest"})
    li = stt.list_instances(ROOT_FX)
    _validate("instances", li)
    assert li["count"] == 2 and li["counts"] == {"valid": 2, "invalid": 0, "stale": 0}
    assert li["invalid"] == [] and li["stale"] == [] and all(e["state"] == "valid" for e in li["instances"])
    assert li["list_digest"] == digest({k: v for k, v in li.items() if k != "list_digest"})
    sh = stt.show(ROOT_FX, "outline-slot@1.1.0")
    _validate("show", sh)
    assert sh["template"] == t11 and sh["template_digest"] == t11["template_digest"] and sh["name"] == "outline-slot"
    assert sh["show_digest"] == digest({k: v for k, v in sh.items() if k != "show_digest"})
    assert _snapshot(ROOT_FX) == before, "verify/list/show 必须只读零写"


# --------------------------------------------------------------------------- T03
def test_t03_publish_definition_only_task_definition_and_real_schema(tmp_path: Path) -> None:
    root = _fresh(tmp_path)
    shutil.rmtree(root / "slot-task-templates")
    shutil.rmtree(root / "slot-task-instances")
    res = stt.publish(root, input=EX["definitions"]["1.0.0"])
    _validate("publish", res)
    assert res["action"] == "created" and res["already"] is False and res["name"] == "outline-slot" and res["version"] == "1.0.0"
    t = res["template"]
    _validate("template", t)
    assert res["path"] == EX["templates"]["1.0.0"]["path"] and res["id"] == t["id"] == EX["templates"]["1.0.0"]["id"]
    assert res["template_digest"] == t["template_digest"] == EX["templates"]["1.0.0"]["template_digest"]
    assert res["result_digest"] == digest({k: v for k, v in res.items() if k != "result_digest"})
    assert set(t) == TEMPLATE_KEYS
    assert t["name"] == "outline-slot" and t["template_version"] == "1.0.0" and t["slot_kind"] == "outline"
    assert t["prompt"]["version"] == "1.0"
    assert t["prompt"]["placeholders"] == ["audience", "doc_title", "slot_id"]
    for ph in ("{{doc_title}}", "{{slot_id}}", "{{audience}}"):
        assert ph in t["prompt"]["text"]
    dfn = _def(root, "1.0.0")
    assert t["constraints"] == dfn["constraints"]
    assert t["output_schema"] == dfn["output_schema"]
    assert t["created_at"] == "2026-12-19T12:00:00Z" and t["by"] == "human:editor"
    # 真实 JSON Schema 可校验（Draft 2020-12）
    val = Draft202012Validator(t["output_schema"])
    good = {"title": "提纲", "text": "这是一段足够长的提纲正文，用于真实 schema 校验。"}
    assert list(val.iter_errors(good)) == []
    assert list(val.iter_errors({"title": "只有标题"}))
    assert list(val.iter_errors({**good, "old_output": 1}))
    raw = (root / res["path"]).read_bytes()
    assert raw == canonical_bytes(t) == (ROOT_FX / EX["templates"]["1.0.0"]["path"]).read_bytes()
    assert not any(p.name.startswith(".nf-tmp-") for p in (root / "slot-task-templates" / "outline-slot").iterdir())
    # 同版同内容幂等 already，不重写
    before = _snapshot(root)
    res2 = stt.publish(root, input=EX["definitions"]["1.0.0"])
    _validate("publish", res2)
    assert res2["action"] == "already" and res2["already"] is True and res2["template_digest"] == t["template_digest"]
    assert (root / res["path"]).read_bytes() == raw and _snapshot(root) == before
    # 模板只存任务定义：不带走任何旧文档标题/正文/槽位/受众；顶层没有旧正文/候选/旧输出字段
    text_raw = raw.decode("utf-8")
    for marker in [MARKERS["old_doc_a"], MARKERS["new_doc_b"], MARKERS["doc_a_title"], MARKERS["doc_b_title"],
                   MARKERS["old_slot"], MARKERS["new_slot"], MARKERS["audience_a"], MARKERS["audience_b"],
                   "旧文档 A 专属标记", "新文档 B 专属标记"]:
        assert marker not in text_raw, marker
    for forbidden in ("document", "content", "body", "text_body", "candidate", "candidates", "output", "old_text", "old_output", "result"):
        assert forbidden not in t, forbidden
    assert set(t["prompt"]) <= {"version", "text", "placeholders"}
    # 再发布 1.1.0 / 2.0.0 也都不带旧内容
    for ver in ("1.1.0", "2.0.0"):
        rr = stt.publish(root, input=EX["definitions"][ver])
        assert rr["action"] == "created" and rr["version"] == ver
        for marker in [MARKERS["old_doc_a"], MARKERS["new_doc_b"], MARKERS["doc_a_title"], MARKERS["doc_b_title"],
                       MARKERS["old_slot"], MARKERS["new_slot"], MARKERS["audience_a"], MARKERS["audience_b"]]:
            assert marker not in (root / rr["path"]).read_text(encoding="utf-8"), (ver, marker)
    # 同版本异内容冲突 005 零写（模板旧字节不改）
    b10 = (root / EX["templates"]["1.0.0"]["path"]).read_bytes()
    conflict = _def(root, "1.0.0")
    conflict["prompt"]["text"] = conflict["prompt"]["text"] + "（冲突改写）"
    rel = _write_def(root, "conflict-1.0.0.json", conflict)
    _raises("NF-STT-005", lambda: stt.publish(root, input=rel))
    assert (root / EX["templates"]["1.0.0"]["path"]).read_bytes() == b10
    _err(_cli(root, "publish", "--input", rel), "NF-STT-005")
    assert (root / EX["templates"]["1.0.0"]["path"]).read_bytes() == b10
    # 定义 closed：document/content/body/candidate/output 等旧正文/候选/旧输出字段一律 001 零写
    for i, extra in enumerate(("document", "content", "body", "candidate", "candidates", "output", "old_text", "old_output", "result")):
        bad = _def(root, "1.0.0")
        bad["template_version"] = "1.3.0"
        bad["created_at"] = "2026-12-19T13:00:00Z"
        bad[extra] = "旧文档正文/旧候选/旧输出不得进入模板"
        rel = _write_def(root, "extra-%d.json" % i, bad)
        e = _raises("NF-STT-001", lambda: stt.publish(root, input=rel))
        assert e.code == "NF-STT-001"
        assert not (root / "slot-task-templates" / "outline-slot" / "1.3.0.json").exists()
    # publish 参数不接受正文（CLI 无 --doc/--content 等；给了 argparse 拒收 exit2 且零写）
    before = _snapshot(root)
    for arg in (["--doc", "slot-task-docs/docA.md"], ["--content", "旧正文"], ["--text", "正文"], ["--body", "正文"]):
        rv = _run_argv(["--json", "slot-template", "--root", str(root), "publish", "--input", EX["definitions"]["1.0.0"]] + arg)
        assert rv.returncode == 2, (arg, rv.returncode, rv.stdout[:200])
        aenv = json.loads(rv.stdout)
        assert aenv["ok"] is False and aenv["exit"] == 2 and aenv["result"] is None and aenv["error"]["code"] == "NF-E-003", aenv
    assert _snapshot(root) == before
    # 坏 output_schema/畸形占位零写 001
    bads = [
        ("bad-schema-bogus", lambda d: d["output_schema"]["properties"]["title"].update(type="bogus")),
        ("bad-schema-noschema", lambda d: d["output_schema"].pop("$schema")),
        ("bad-schema-array", lambda d: d["output_schema"].update(type="array")),
        ("bad-schema-empty-props", lambda d: d["output_schema"].update(properties={})),
        ("bad-prompt-malformed", lambda d: d["prompt"].update(text="为 {{ doc_title }} 槽位 {{slot_id}} 受众 {{audience}} 起草")),
        ("bad-prompt-brace", lambda d: d["prompt"].update(text=d["prompt"]["text"] + " {{bad-name}}")),
        ("bad-prompt-residual", lambda d: d["prompt"].update(text=d["prompt"]["text"] + " }}")),
        ("bad-prompt-decl", lambda d: d["prompt"].update(placeholders=["doc_title", "slot_id"])),
        ("bad-prompt-text", lambda d: d["prompt"].update(text="   ")),
        ("bad-prompt-version", lambda d: d["prompt"].update(version="版本一")),
        ("bad-constraint-kind", lambda d: d["constraints"][0].update(kind="bogus")),
        ("bad-constraint-limit", lambda d: d["constraints"][0].update(limit=-1)),
    ]
    for i, (name, mut) in enumerate(bads):
        bad = _def(root, "1.0.0")
        bad["template_version"] = "1.3.0"
        bad["created_at"] = "2026-12-19T13:00:00Z"
        mut(bad)
        rel = _write_def(root, "bad-%d-%s.json" % (i, name), bad)
        _raises("NF-STT-001", lambda: stt.publish(root, input=rel))
        assert not (root / "slot-task-templates" / "outline-slot" / "1.3.0.json").exists(), name


# --------------------------------------------------------------------------- T04
def test_t04_semver_versions_immutable_idempotent_conflict_and_invalid(tmp_path: Path) -> None:
    root = _fresh(tmp_path)
    shutil.rmtree(root / "slot-task-templates")
    shutil.rmtree(root / "slot-task-instances")
    r10 = stt.publish(root, input=EX["definitions"]["1.0.0"])
    b10 = (root / r10["path"]).read_bytes()
    r11 = stt.publish(root, input=EX["definitions"]["1.1.0"])
    b11 = (root / r11["path"]).read_bytes()
    assert (root / r10["path"]).read_bytes() == b10, "发布新版本不得修改旧版字节"
    r20 = stt.publish(root, input=EX["definitions"]["2.0.0"])
    assert (root / r10["path"]).read_bytes() == b10 and (root / r11["path"]).read_bytes() == b11
    assert len({r10["id"], r11["id"], r20["id"]}) == 3
    assert len({r10["template_digest"], r11["template_digest"], r20["template_digest"]}) == 3
    assert r10["id"] == EX["templates"]["1.0.0"]["id"] and r11["id"] == EX["templates"]["1.1.0"]["id"]
    assert r20["id"] == EX["templates"]["2.0.0"]["id"]
    la = stt.list_templates(root)
    _validate("list", la)
    assert [e["version"] for e in la["templates"]] == ["1.0.0", "1.1.0", "2.0.0"]
    assert la["names"][0]["versions"] == ["1.0.0", "1.1.0", "2.0.0"] and la["names"][0]["latest"] == "2.0.0"
    assert [e["prompt_version"] for e in la["templates"]] == ["1.0", "1.1", "2.0"]
    # 同版同内容幂等
    before = _snapshot(root)
    for ver in ("1.0.0", "1.1.0", "2.0.0"):
        rr = stt.publish(root, input=EX["definitions"][ver])
        assert rr["action"] == "already" and rr["already"] is True
    assert (root / r10["path"]).read_bytes() == b10 and (root / r11["path"]).read_bytes() == b11
    assert _snapshot(root) == before
    # 同版异内容冲突 005 零写（旧字节原样）
    tmpl_before = {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
                   for p in (root / "slot-task-templates").rglob("*") if p.is_file()}
    conflict = _def(root, "1.1.0")
    conflict["prompt"]["text"] = conflict["prompt"]["text"] + "（异内容）"
    rel = _write_def(root, "conflict-1.1.0.json", conflict)
    _raises("NF-STT-005", lambda: stt.publish(root, input=rel))
    _err(_cli(root, "publish", "--input", rel), "NF-STT-005")
    assert (root / r11["path"]).read_bytes() == b11
    # 损坏既有版本同样 005 不覆盖
    p11 = root / r11["path"]
    p11.write_bytes(b"{}\n")
    _raises("NF-STT-005", lambda: stt.publish(root, input=EX["definitions"]["1.1.0"]))
    assert p11.read_bytes() == b"{}\n"
    p11.write_bytes(b11)
    assert {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in (root / "slot-task-templates").rglob("*") if p.is_file()} == tmpl_before
    # 无效 SemVer 拒绝 001 零写
    tdir = root / "slot-task-templates" / "outline-slot"
    names_before = sorted(p.name for p in tdir.iterdir())
    bad_versions = ["1.1", "v1.0.0", "01.0.0", "1.0.0-01", "1.0.0.0", "1.0.0-", "1.0.0+", "", "1.0.0 ", "1.0", "a.b.c", "1..0"]
    for i, badver in enumerate(bad_versions):
        d = _def(root, "1.0.0")
        d["template_version"] = badver
        d["created_at"] = "2026-12-19T13:10:00Z"
        rel = _write_def(root, "bad-semver-%d.json" % i, d)
        e = _raises("NF-STT-001", lambda: stt.publish(root, input=rel))
        if i == 0:
            env = _err(_cli(root, "publish", "--input", rel), "NF-STT-001")
            assert env["result"] is None
    assert sorted(p.name for p in tdir.iterdir()) == names_before, "无效 SemVer 不得落盘"
    # 合法 prerelease/build 接受且按 SemVer 优先级排序（prerelease < release，build 被忽略于优先级）
    d1 = _def(root, "1.0.0")
    d1["template_version"] = "1.2.0-rc.1"
    d1["created_at"] = "2026-12-19T13:20:00Z"
    rel1 = _write_def(root, "pre-1.2.0-rc.1.json", d1)
    assert stt.publish(root, input=rel1)["action"] == "created"
    d2 = _def(root, "1.0.0")
    d2["template_version"] = "1.2.0+build.5"
    d2["created_at"] = "2026-12-19T13:21:00Z"
    rel2 = _write_def(root, "build-1.2.0.json", d2)
    assert stt.publish(root, input=rel2)["action"] == "created"
    la2 = stt.list_templates(root, name="outline-slot")
    _validate("list", la2)
    versions = [e["version"] for e in la2["templates"]]
    assert versions == ["1.0.0", "1.1.0", "1.2.0-rc.1", "1.2.0+build.5", "2.0.0"], versions
    assert la2["names"][0]["latest"] == "2.0.0" and la2["counts"] == {"valid": 5, "invalid": 0}
    assert (root / r10["path"]).read_bytes() == b10, "全程旧版字节不变"


# --------------------------------------------------------------------------- T05
def test_t05_diff_structured_prompt_constraints_schema_and_digest(tmp_path: Path) -> None:
    d1 = stt.diff(ROOT_FX, "outline-slot", "1.0.0", "1.1.0")
    _validate("diff", d1)
    assert d1["name"] == "outline-slot" and d1["same"] is False
    assert d1["changed_fields"] == ["prompt", "constraints"]
    assert d1["from"] == {"version": "1.0.0", "template_digest": EX["templates"]["1.0.0"]["template_digest"], "id": EX["templates"]["1.0.0"]["id"]}
    assert d1["to"] == {"version": "1.1.0", "template_digest": EX["templates"]["1.1.0"]["template_digest"], "id": EX["templates"]["1.1.0"]["id"]}
    p = d1["changes"]["prompt"]
    assert p["changed"] is True and p["text_changed"] is True and p["version_changed"] is True and p["placeholders_changed"] is False
    assert p["from"] == _tmpl(ROOT_FX, "1.0.0")["prompt"] and p["to"] == _tmpl(ROOT_FX, "1.1.0")["prompt"]
    c = d1["changes"]["constraints"]
    assert c["changed"] is True and c["added"] == ["c_text_min"] and c["removed"] == [] and c["modified"] == ["c_text_max"]
    assert c["from"] == _tmpl(ROOT_FX, "1.0.0")["constraints"] and c["to"] == _tmpl(ROOT_FX, "1.1.0")["constraints"]
    s = d1["changes"]["output_schema"]
    assert s["changed"] is False and s["added_properties"] == [] and s["changed_properties"] == [] and s["required_added"] == [] and s["other_changes"] is False
    assert d1["changes"]["slot_kind"] == {"changed": False, "from": "outline", "to": "outline"}
    assert d1["diff_digest"] == digest({k: v for k, v in d1.items() if k != "diff_digest"})
    d2 = stt.diff(ROOT_FX, "outline-slot", "1.1.0", "2.0.0")
    _validate("diff", d2)
    assert d2["changed_fields"] == ["prompt", "constraints", "output_schema"]
    assert d2["changes"]["constraints"]["added"] == ["c_points_required", "c_title_pattern"]
    assert d2["changes"]["constraints"]["removed"] == [] and d2["changes"]["constraints"]["modified"] == ["c_text_max"]
    s2 = d2["changes"]["output_schema"]
    assert s2["changed"] is True and s2["added_properties"] == ["points"] and s2["changed_properties"] == ["text"]
    assert s2["removed_properties"] == [] and s2["required_added"] == ["points"] and s2["required_removed"] == []
    assert s2["other_changes"] is True and s2["from"]["title"] == "outline-v1" and s2["to"]["title"] == "outline-v2"
    assert d2["diff_digest"] == digest({k: v for k, v in d2.items() if k != "diff_digest"})
    d3 = stt.diff(ROOT_FX, "outline-slot", "1.0.0", "2.0.0")
    _validate("diff", d3)
    assert d3["changed_fields"] == ["prompt", "constraints", "output_schema"]
    assert d3["changes"]["constraints"]["added"] == ["c_text_min", "c_points_required", "c_title_pattern"]
    assert d3["changes"]["output_schema"]["added_properties"] == ["points"]
    before = _snapshot(ROOT_FX)
    cli_diff = _ok(_cli(ROOT_FX, "diff", "outline-slot", "1.0.0", "1.1.0"))
    _validate("diff", cli_diff)
    assert cli_diff == d1
    assert _snapshot(ROOT_FX) == before, "diff 只读零写"
    hd = _cli(ROOT_FX, "diff", "outline-slot", "1.1.0", "2.0.0", human=True)
    assert hd.returncode == 0 and "changed_fields=prompt,constraints,output_schema" in hd.stdout
    assert "output_schema: changed=true" in hd.stdout and "added_properties=points" in hd.stdout and "diff_digest=" in hd.stdout
    # 缺/坏目标与参数
    _raises("NF-STT-002", lambda: stt.diff(ROOT_FX, "outline-slot", "1.0.0", "9.9.9"))
    _raises("NF-STT-002", lambda: stt.diff(ROOT_FX, "missing-name", "1.0.0", "1.1.0"))
    _raises("NF-STT-001", lambda: stt.diff(ROOT_FX, "outline-slot", "v1.0.0", "1.1.0"))
    _raises("NF-STT-001", lambda: stt.diff(ROOT_FX, "outline-slot", "1.0.0", "1.0.0"))
    _raises("NF-STT-001", lambda: stt.diff(ROOT_FX, "Bad Name", "1.0.0", "1.1.0"))
    _err(_cli(ROOT_FX, "diff", "outline-slot", "1.0.0", "9.9.9"), "NF-STT-002")
    # 被篡改版本：diff 先校验 → 003
    root = _fresh(tmp_path)
    rec = _tmpl(root, "1.0.0")
    rec["prompt"]["text"] = rec["prompt"]["text"] + "（篡改）"
    _write_template(root, "1.0.0", rec)
    e = _raises("NF-STT-003", lambda: stt.diff(root, "outline-slot", "1.0.0", "1.1.0"))
    assert isinstance(e.result, dict) and e.result["state"] == "invalid"
    _err(_cli(root, "diff", "outline-slot", "1.0.0", "1.1.0"), "NF-STT-003")


# --------------------------------------------------------------------------- T06
def test_t06_instantiate_doc_a_doc_b_distinct_same_pin_no_old_content(tmp_path: Path) -> None:
    root = _fresh(tmp_path)
    shutil.rmtree(root / "slot-task-instances")
    docs_before = {p: p.read_bytes() for p in (root / "slot-task-docs").glob("*")}
    vars_before = {p: p.read_bytes() for p in (root / "slot-task-variables").glob("*")}
    tmpl_before = {p: p.read_bytes() for p in (root / "slot-task-templates").rglob("*.json")}
    a = stt.instantiate(root, "outline-slot@1.1.0", doc="slot-task-docs/docA.md", slot_id=MARKERS["old_slot"],
                        variables="slot-task-variables/docA.json", by="human:editor", at="2026-12-19T12:30:00Z")
    _validate("instantiate", a)
    assert a["action"] == "created" and a["already"] is False
    assert a["id"] == EX["instances"]["docA"]["id"] and a["instance_digest"] == EX["instances"]["docA"]["instance_digest"]
    assert a["path"] == EX["instances"]["docA"]["path"]
    assert a["result_digest"] == digest({k: v for k, v in a.items() if k != "result_digest"})
    ia = a["instance"]
    _validate("instance", ia)
    assert (root / a["path"]).read_bytes() == canonical_bytes(ia) == (ROOT_FX / EX["instances"]["docA"]["path"]).read_bytes()
    assert set(ia) == INSTANCE_KEYS
    ta = _tmpl(root, "1.1.0")
    assert ia["template_ref"] == {"name": "outline-slot", "version": "1.1.0", "digest": ta["template_digest"]}
    assert ia["template_ref"]["digest"] == EX["templates"]["1.1.0"]["template_digest"]
    assert ia["constraints"] == ta["constraints"] and ia["output_schema"] == ta["output_schema"]
    assert ia["doc_ref"] == {"path": "slot-task-docs/docA.md", "digest": sha256_hex((root / "slot-task-docs/docA.md").read_bytes())}
    assert ia["slot_id"] == MARKERS["old_slot"]
    assert ia["variables"] == {"audience": MARKERS["audience_a"], "doc_title": MARKERS["doc_a_title"], "slot_id": MARKERS["old_slot"]}
    assert ia["prompt"]["version"] == "1.1" and ia["prompt"] == EX["instances"]["docA"]["prompt"]
    assert "{{" not in ia["prompt"]["text"] and "}}" not in ia["prompt"]["text"]
    for needle in (MARKERS["doc_a_title"], MARKERS["old_slot"], MARKERS["audience_a"]):
        assert needle in ia["prompt"]["text"], needle
    assert "旧文档 A 专属标记" not in ia["prompt"]["text"]
    # docB 不同新文档 + 不同标题/受众/槽位变量
    b = stt.instantiate(root, "outline-slot@1.1.0", doc="slot-task-docs/docB.md", slot_id=MARKERS["new_slot"],
                        variables="slot-task-variables/docB.json", by="human:editor", at="2026-12-19T12:31:00Z")
    _validate("instantiate", b)
    assert b["action"] == "created" and b["id"] == EX["instances"]["docB"]["id"] and b["instance_digest"] == EX["instances"]["docB"]["instance_digest"]
    ib = b["instance"]
    _validate("instance", ib)
    assert (root / b["path"]).read_bytes() == canonical_bytes(ib) == (ROOT_FX / EX["instances"]["docB"]["path"]).read_bytes()
    assert ib["prompt"] == EX["instances"]["docB"]["prompt"]
    for needle in (MARKERS["doc_b_title"], MARKERS["new_slot"], MARKERS["audience_b"]):
        assert needle in ib["prompt"]["text"], needle
    # 同模板版本+digest pin、constraints/output_schema 成套原样；实例彼此不同
    assert ia["template_ref"] == ib["template_ref"] == a["template_ref"] == b["template_ref"]
    assert ia["constraints"] == ib["constraints"] == ta["constraints"]
    assert ia["output_schema"] == ib["output_schema"] == ta["output_schema"]
    assert ia["id"] != ib["id"] and ia["instance_digest"] != ib["instance_digest"]
    assert ia["doc_ref"] != ib["doc_ref"] and ia["variables"] != ib["variables"] and ia["prompt"] != ib["prompt"]
    assert ia["slot_id"] != ib["slot_id"] and ia["created_at"] != ib["created_at"]
    # 不带走旧内容：模板（三版）不含任何文档标题/正文标记/槽位/受众；docB 实例不含 docA 旧信息也不内嵌正文
    for ver in ("1.0.0", "1.1.0", "2.0.0"):
        raw_t = (root / EX["templates"][ver]["path"]).read_text(encoding="utf-8")
        for marker in OLD_MARKERS + NEW_MARKERS + ["OLD-DOC-A", "NEW-DOC-B", "旧文档 A 专属标记", "新文档 B 专属标记"]:
            assert marker not in raw_t, (ver, marker)
    raw_b = (root / b["path"]).read_text(encoding="utf-8")
    for marker in OLD_MARKERS + [MARKERS["old_doc_a"], "旧文档 A 专属标记", MARKERS["new_doc_b"]]:
        assert marker not in raw_b, marker
    raw_a = (root / a["path"]).read_text(encoding="utf-8")
    for marker in NEW_MARKERS + [MARKERS["new_doc_b"], "新文档 B 专属标记"]:
        assert marker not in raw_a, marker
    # doc_ref 只有 path/digest，没有内嵌正文
    assert set(ia["doc_ref"]) == {"path", "digest"} and set(ib["doc_ref"]) == {"path", "digest"}
    # 输入文档/变量/模板全部只读不变
    assert {p: p.read_bytes() for p in (root / "slot-task-docs").glob("*")} == docs_before
    assert {p: p.read_bytes() for p in (root / "slot-task-variables").glob("*")} == vars_before
    assert {p: p.read_bytes() for p in (root / "slot-task-templates").rglob("*.json")} == tmpl_before
    # 相同输入同 --at 幂等 already；同模板同文档不同槽位 → 不同实例、同 template pin
    snap = _snapshot(root)
    a2 = stt.instantiate(root, "outline-slot@1.1.0", doc="slot-task-docs/docA.md", slot_id=MARKERS["old_slot"],
                         variables="slot-task-variables/docA.json", by="human:editor", at="2026-12-19T12:30:00Z")
    assert a2["action"] == "already" and a2["already"] is True and a2["instance_digest"] == a["instance_digest"]
    assert _snapshot(root) == snap
    c = stt.instantiate(root, "outline-slot@1.1.0", doc="slot-task-docs/docA.md", slot_id="slot-a-02",
                        variables="slot-task-variables/docA.json", by="human:editor", at="2026-12-19T12:32:00Z")
    assert c["action"] == "created" and c["instance"]["id"] != ia["id"] and c["instance"]["template_ref"] == ia["template_ref"]
    assert c["instance"]["slot_id"] == "slot-a-02" and "slot-a-02" in c["instance"]["prompt"]["text"]
    assert "slot-a-01" not in c["instance"]["prompt"]["text"]
    assert c["instance"]["prompt"]["text"] != ia["prompt"]["text"]
    assert _inst_count(root) == 3
    inst_dir = root / "slot-task-instances"
    assert not any(p.name.startswith(".nf-tmp-") for p in inst_dir.iterdir())
    v = stt.verify(root)
    assert v["state"] == "valid" and v["counts"] == {"records": 6, "templates": 3, "instances": 3, "valid": 6, "invalid": 0, "stale": 0}


# --------------------------------------------------------------------------- T07
def test_t07_reject_missing_unknown_variables_residual_bad_schema_doc_ref(tmp_path: Path) -> None:
    root = _fresh(tmp_path)
    shutil.rmtree(root / "slot-task-instances")
    good = {"doc_title": MARKERS["doc_a_title"], "audience": MARKERS["audience_a"]}
    base_args = dict(doc="slot-task-docs/docA.md", slot_id=MARKERS["old_slot"], by="human:editor", at="2026-12-19T12:30:00Z")

    def inst(vars_rel: str, **over):
        kw = dict(base_args)
        kw.update(over)
        return stt.instantiate(root, kw.pop("ref", "outline-slot@1.1.0"), variables=vars_rel, **kw)

    # 缺变量/未知变量/slot_id 冲突/残留占位与坏值 → 001 零写
    missing = _write_vars(root, "missing.json", {"doc_title": MARKERS["doc_a_title"]})
    e = _raises("NF-STT-001", lambda: inst(missing))
    assert "缺少变量" in e.message and "audience" in e.message
    _err(_cli(root, "instantiate", "outline-slot@1.1.0", "--doc", "slot-task-docs/docA.md", "--slot-id", MARKERS["old_slot"],
              "--variables", missing, "--by", "human:editor", "--at", "2026-12-19T12:30:00Z"), "NF-STT-001")
    unknown = _write_vars(root, "unknown.json", {**good, "extra": "x"})
    e = _raises("NF-STT-001", lambda: inst(unknown))
    assert "未知变量" in e.message and "extra" in e.message
    conflict = _write_vars(root, "slot-conflict.json", {**good, "slot_id": "slot-x"})
    _raises("NF-STT-001", lambda: inst(conflict))
    bad_values = ["", "x{{y}}", "x}}", "a\rb", "a\x00b", 123, "x" * 4001, None, ["x"], {"a": 1}]
    for i, val in enumerate(bad_values):
        rel = _write_vars(root, "badval-%d.json" % i, {**good, "audience": val})
        _raises("NF-STT-001", lambda: inst(rel))
    bad_keys = _write_vars(root, "badkey.json", {**good, "Bad-Key": "x"})
    _raises("NF-STT-001", lambda: inst(bad_keys))
    assert _inst_count(root) == 0, "拒绝时不得创建实例"
    # 缺变量文件 002 / 坏 JSON 002 / 非对象 001
    _raises("NF-STT-002", lambda: inst("slot-task-variables/nope.json"))
    (root / "slot-task-variables" / "broken.json").write_bytes(b"{broken")
    _raises("NF-STT-002", lambda: inst("slot-task-variables/broken.json"))
    arr = _write_vars(root, "array.json", ["doc_title", "audience"])
    _raises("NF-STT-001", lambda: inst(arr))
    # 残留/畸形占位：publish 阶段即拒绝，不产生模板
    def try_bad_template(i: int, mutate) -> None:
        d = _def(root, "1.1.0")
        d["template_version"] = "1.2.0"
        d["created_at"] = "2026-12-19T13:30:00Z"
        mutate(d)
        rel = _write_def(root, "bad-prompt-%d.json" % i, d)
        _raises("NF-STT-001", lambda: stt.publish(root, input=rel))
        assert not (root / "slot-task-templates" / "outline-slot" / "1.2.0.json").exists()
    try_bad_template(0, lambda d: d["prompt"].update(text="为 {{ doc_title }} 的槽位 {{slot_id}} 受众 {{audience}} 起草"))
    try_bad_template(1, lambda d: d["prompt"].update(text=d["prompt"]["text"] + " {{bad-name}}"))
    try_bad_template(2, lambda d: d["prompt"].update(text=d["prompt"]["text"] + " }}"))
    try_bad_template(3, lambda d: d["prompt"].update(placeholders=["doc_title", "slot_id"]))
    try_bad_template(4, lambda d: d["prompt"].update(placeholders=["doc_title", "slot_id", "audience", "doc_title"]))
    try_bad_template(5, lambda d: d["prompt"].pop("placeholders"))
    # 坏 schema 定义 → 001 零写
    for i, mutate in enumerate([
        lambda d: d["output_schema"].pop("$schema"),
        lambda d: d["output_schema"].update(type="array"),
        lambda d: d["output_schema"].update(properties={}),
        lambda d: d["output_schema"]["properties"]["text"].update(type="not-a-type"),
        lambda d: d.pop("output_schema"),
    ]):
        d = _def(root, "1.1.0")
        d["template_version"] = "1.2.0"
        d["created_at"] = "2026-12-19T13:30:00Z"
        mutate(d)
        rel = _write_def(root, "bad-schema-%d.json" % i, d)
        _raises("NF-STT-001", lambda: stt.publish(root, input=rel))
    assert not (root / "slot-task-templates" / "outline-slot" / "1.2.0.json").exists()
    # 坏文档：缺失 002、路径非法 001、CRLF/BOM/空/非 UTF-8 001 零写
    _raises("NF-STT-002", lambda: inst(missing, doc="slot-task-docs/missing.md"))
    _err(_cli(root, "instantiate", "outline-slot@1.1.0", "--doc", "slot-task-docs/missing.md", "--slot-id", MARKERS["old_slot"],
              "--variables", missing, "--by", "human:editor"), "NF-STT-002")
    _raises("NF-STT-001", lambda: inst(missing, doc="other/docA.md"))
    _raises("NF-STT-001", lambda: inst(missing, doc="../docA.md"))
    for name, data in [("crlf.md", b"# x\r\n\r\ntext\r\n"), ("bom.md", BOM + b"# x\ntext\n"), ("empty.md", b""),
                       ("spaces.md", b"  \n\n"), ("utf8bad.md", b"\xff\xfe\x00"), ("nul.md", b"# x\n\nab\x00cd\n")]:
        (root / "slot-task-docs" / name).write_bytes(data)
        _raises("NF-STT-001", lambda: inst(missing, doc="slot-task-docs/" + name))
    assert _inst_count(root) == 0, "坏文档/坏变量拒绝必须零写"
    # 坏引用/坏参数
    good_vars = _write_vars(root, "good.json", good)
    for ref in ["outline-slot", "outline-slot@1.1", "Outline@1.0.0", "outline-slot@v1.1.0", "outline-slot@1.1.0@x", "outline-slot@01.1.0", ""]:
        _raises("NF-STT-001", lambda: inst(good_vars, ref=ref))
    e = _raises("NF-STT-002", lambda: inst(good_vars, ref="outline-slot@9.9.9"))
    assert e.code == "NF-STT-002"
    for bad_slot in ["", "bad slot", " slot", "-bad", "a" * 49, "槽位一"]:
        _raises("NF-STT-001", lambda: inst(good_vars, slot_id=bad_slot))
    for bad_by in ["ai:bot", "editor", "human:", "human:bad name"]:
        _raises("NF-STT-001", lambda: inst(good_vars, by=bad_by))
    for bad_at in ["yesterday", "2026-99-99T00:00:00Z", "2026-12-19T12:30:00+08:00", "2026-12-19 12:30:00"]:
        _raises("NF-STT-001", lambda: inst(good_vars, at=bad_at))
    assert _inst_count(root) == 0, "全部拒绝后仍不得有实例"
    # 对照：同样参数用 good.json 可以成功（证明上面的拒绝不是因为环境坏了）
    ok = inst(good_vars)
    assert ok["action"] == "created" and _inst_count(root) == 1


# --------------------------------------------------------------------------- T08
def test_t08_tamper_template_fields_and_resigned_semantic_invalid(tmp_path: Path) -> None:
    base = _tmpl(ROOT_FX, "1.1.0")
    plain = {
        "version": lambda r: r.update(template_version="2.0.1"),
        "prompt_text": lambda r: r["prompt"].update(text=r["prompt"]["text"] + "（篡改）"),
        "prompt_version": lambda r: r["prompt"].update(version="9.9"),
        "constraints_limit": lambda r: r["constraints"][0].update(limit=9999),
        "schema_required": lambda r: r["output_schema"]["required"].append("evil"),
        "digest": lambda r: r.update(template_digest="0" * 64),
        "id": lambda r: r.update(id="stt_" + "0" * 16),
        "name": lambda r: r.update(name="outline-slot-x"),
        "slot_kind": lambda r: r.update(slot_kind="other"),
        "created_at": lambda r: r.update(created_at="2026-12-19T13:00:00Z"),
        "by": lambda r: r.update(by="human:mallory"),
        "prompt_placeholders": lambda r: r["prompt"].update(placeholders=["doc_title", "slot_id"]),
        "remove_prompt": lambda r: r.pop("prompt"),
    }
    good_args = dict(doc="slot-task-docs/docA.md", slot_id=MARKERS["old_slot"], variables="slot-task-variables/docA.json",
                     by="human:editor", at="2026-12-19T12:30:00Z")
    for name, mutate in plain.items():
        root = _fresh(tmp_path, "p_" + name)
        rec = copy.deepcopy(base)
        mutate(rec)
        _write_template(root, "1.1.0", rec)
        res = stt.verify(root, "outline-slot@1.1.0")
        _validate("verify", res)
        assert res["state"] == "invalid" and res["valid"] is False and res["kind"] == "template", (name, res["issues"][:2])
        assert any(i["state"] == "invalid" for i in res["issues"]), name
        e = _raises("NF-STT-003", lambda: stt.show(root, "outline-slot@1.1.0"))
        assert isinstance(e.result, dict) and e.result["state"] == "invalid"
        _raises("NF-STT-003", lambda: stt.instantiate(root, "outline-slot@1.1.0", **good_args))
        assert _inst_count(root) == 2, (name, "tamper template 时 instantiate 必须零写")
        _raises("NF-STT-003", lambda: stt.diff(root, "outline-slot", "1.0.0", "1.1.0"))
        env = _err(_cli(root, "verify", "outline-slot@1.1.0"), "NF-STT-003")
        assert env["result"]["state"] == "invalid"
        la = stt.list_templates(root)
        _validate("list", la)
        assert "outline-slot@1.1.0" in la["invalid"] and la["counts"]["invalid"] == 1, (name, la["counts"], la["invalid"])
        bad = [e for e in la["templates"] if e["version"] == "1.1.0"][0]
        assert bad["state"] == "invalid" and bad["valid"] is False and bad["issues"]
    # 重签 template_digest/id 后语义仍不合法 → 仍 invalid
    resigned = {
        "semver": (lambda r: r.update(template_version="v1.1.0"), "semver_invalid"),
        "prompt_undeclared": (lambda r: r["prompt"].update(text=r["prompt"]["text"] + " {{undeclared}}"), "prompt_invalid"),
        "prompt_decl": (lambda r: r["prompt"].update(placeholders=["doc_title", "slot_id"]), "prompt_invalid"),
        "constraint_kind": (lambda r: r["constraints"][0].update(kind="bogus"), "constraint_invalid"),
        "constraint_dup": (lambda r: r["constraints"].append(dict(r["constraints"][0])), "constraint_invalid"),
        "constraint_regex": (lambda r: r["constraints"].append({"id": "c_bad_re", "kind": "pattern", "field": "/title", "pattern": "["}), "constraint_invalid"),
        "schema_array": (lambda r: r["output_schema"].update(type="array"), "output_schema_invalid"),
        "schema_bad_type": (lambda r: r["output_schema"]["properties"]["text"].update(type="not-a-type"), "output_schema_invalid"),
        "schema_no_dialect": (lambda r: r["output_schema"].pop("$schema"), "output_schema_invalid"),
        "by_bot": (lambda r: r.update(by="ai:bot"), "by_invalid"),
        "created_at": (lambda r: r.update(created_at="not-a-time"), "created_at_invalid"),
        "slot_kind": (lambda r: r.update(slot_kind="Bad Kind"), "schema_invalid"),
    }
    for name, (mutate, want_code) in resigned.items():
        root = _fresh(tmp_path, "rs_" + name)
        rec = copy.deepcopy(base)
        mutate(rec)
        rec = _resign_template(rec)
        _write_template(root, "1.1.0", rec)
        res = stt.verify(root, "outline-slot@1.1.0")
        _validate("verify", res)
        assert res["state"] == "invalid", (name, res["state"], res["issues"][:3])
        codes = _codes(res)
        assert want_code in codes or "schema_invalid" in codes, (name, want_code, codes)
    # 路径 name/version 与记录不一致（把 1.0.0 文件写到 2.0.0 路径）→ invalid path_mismatch
    root = _fresh(tmp_path, "path_mismatch")
    (root / EX["templates"]["2.0.0"]["path"]).write_bytes((root / EX["templates"]["1.0.0"]["path"]).read_bytes())
    res = stt.verify(root, "outline-slot@2.0.0")
    assert res["state"] == "invalid" and "path_mismatch" in _codes(res)


# --------------------------------------------------------------------------- T09
def test_t09_tamper_instance_fields_and_resigned_inconsistent_invalid(tmp_path: Path) -> None:
    base = _inst(ROOT_FX, "docA")
    iid = EX["instances"]["docA"]["id"]
    plain = {
        "tref_version": lambda r: r["template_ref"].update(version="2.0.0"),
        "tref_digest": lambda r: r["template_ref"].update(digest="0" * 64),
        "tref_name": lambda r: r["template_ref"].update(name="other-slot"),
        "variables_doc_title": lambda r: r["variables"].update(doc_title="被篡改的标题"),
        "variables_slot_id": lambda r: r["variables"].update(slot_id="slot-x"),
        "slot_id": lambda r: r.update(slot_id="slot-x"),
        "prompt_text": lambda r: r["prompt"].update(text=r["prompt"]["text"] + "（篡改）"),
        "prompt_version": lambda r: r["prompt"].update(version="2.0"),
        "constraints": lambda r: r["constraints"][0].update(limit=1),
        "output_schema": lambda r: r["output_schema"]["required"].append("evil"),
        "doc_digest": lambda r: r["doc_ref"].update(digest="0" * 64),
        "doc_path": lambda r: r["doc_ref"].update(path="slot-task-docs/docB.md"),
        "instance_digest": lambda r: r.update(instance_digest="0" * 64),
        "id": lambda r: r.update(id="sti_" + "0" * 16),
        "created_at": lambda r: r.update(created_at="2026-01-01T00:00:00Z"),
        "by": lambda r: r.update(by="human:mallory"),
        "extra_candidate": lambda r: r.update(candidate="旧候选正文"),
        "remove_prompt": lambda r: r.pop("prompt"),
    }
    for name, mutate in plain.items():
        root = _fresh(tmp_path, "ip_" + name)
        rec = copy.deepcopy(base)
        mutate(rec)
        (root / EX["instances"]["docA"]["path"]).write_bytes(canonical_bytes(rec))
        res = stt.verify(root, iid)
        _validate("verify", res)
        assert res["state"] == "invalid" and res["valid"] is False and res["kind"] == "instance", (name, res["state"], res["issues"][:2])
        env = _err(_cli(root, "verify", iid), "NF-STT-003")
        assert env["result"]["state"] == "invalid"
        li = stt.list_instances(root)
        _validate("instances", li)
        assert iid in li["invalid"] and li["counts"]["invalid"] == 1, (name, li["counts"], li["invalid"])
        assert li["counts"]["valid"] == 1
    # 重签 instance_digest/id 后：与模板/variables/prompt/schema 不成套 → invalid；pin 引用被换 → stale
    resigned = {
        "variables_doc_title": (lambda r: r["variables"].update(doc_title="改了的标题"), "invalid", "prompt_mismatch"),
        "prompt_text": (lambda r: r["prompt"].update(text=r["prompt"]["text"] + "!"), "invalid", "prompt_mismatch"),
        "prompt_version": (lambda r: r["prompt"].update(version="2.0"), "invalid", "prompt_version_mismatch"),
        "prompt_version_missing": (lambda r: r["prompt"].pop("version"), "invalid", "prompt_version_mismatch"),
        "constraints_limit": (lambda r: r["constraints"][0].update(limit=1), "invalid", "constraints_mismatch"),
        "output_schema": (lambda r: r["output_schema"]["required"].append("evil"), "invalid", "output_schema_mismatch"),
        "variables_extra": (lambda r: r["variables"].update(evil="x"), "invalid", "variables_mismatch"),
        "variables_brace": (lambda r: r["variables"].update(audience="bad {{x}}"), "invalid", "variable_value_invalid"),
        "slot_id": (lambda r: r.update(slot_id="slot-z"), "invalid", "slot_id_mismatch"),
        "tref_digest": (lambda r: r["template_ref"].update(digest="0" * 64), "stale", "template_changed"),
        "tref_version": (lambda r: r["template_ref"].update(version="2.0.0"), "stale", "template_changed"),
        "tref_name": (lambda r: r["template_ref"].update(name="other-slot"), "stale", "template_missing"),
        "doc_digest": (lambda r: r["doc_ref"].update(digest="0" * 64), "stale", "doc_changed"),
        "doc_path": (lambda r: r["doc_ref"].update(path="slot-task-docs/docB.md"), "stale", "doc_changed"),
    }
    for name, (mutate, want_state, want_code) in resigned.items():
        root = _fresh(tmp_path, "irs_" + name)
        rec = copy.deepcopy(base)
        mutate(rec)
        new_id = _rewrite_reinst(root, iid, rec)
        res = stt.verify(root, new_id)
        _validate("verify", res)
        assert res["state"] == want_state and res["valid"] is False, (name, res["state"], res["issues"][:3])
        assert want_code in _codes(res), (name, want_code, _codes(res))
        if want_state == "invalid":
            env = _err(_cli(root, "verify", new_id), "NF-STT-003")
            assert env["result"]["state"] == "invalid"
        else:
            env = _err(_cli(root, "verify", new_id), "NF-STT-004")
            assert env["result"]["state"] == "stale"


# --------------------------------------------------------------------------- T10
def test_t10_stale_template_doc_expect_digest_and_version_pin(tmp_path: Path) -> None:
    aid = EX["instances"]["docA"]["id"]
    bid = EX["instances"]["docB"]["id"]
    # 模板文件被改（改字段未重签）→ 实例 stale 004；模板自身 invalid 003
    root = _fresh(tmp_path, "stale_tmpl")
    trec = _tmpl(root, "1.1.0")
    trec["prompt"]["text"] = trec["prompt"]["text"] + "（外部改动）"
    _write_template(root, "1.1.0", trec)
    before = _snapshot(root)
    res = stt.verify(root, aid)
    _validate("verify", res)
    assert res["state"] == "stale" and res["valid"] is False and res["kind"] == "instance"
    assert "template_changed" in _codes(res) and all(i["state"] == "stale" for i in res["issues"] if i["code"] == "template_changed")
    tv = stt.verify(root, "outline-slot@1.1.0")
    assert tv["state"] == "invalid"
    li = stt.list_instances(root)
    assert li["counts"] == {"valid": 0, "invalid": 0, "stale": 2} and set(li["stale"]) == {aid, bid} and li["invalid"] == []
    env = _err(_cli(root, "verify", aid), "NF-STT-004")
    assert env["result"]["state"] == "stale"
    _err(_cli(root, "verify", "outline-slot@1.1.0"), "NF-STT-003")
    envl = _ok(_cli(root, "instances"))
    assert envl["counts"] == {"valid": 0, "invalid": 0, "stale": 2} and set(envl["stale"]) == {aid, bid}
    e = _raises("NF-STT-003", lambda: stt.instantiate(root, "outline-slot@1.1.0", doc="slot-task-docs/docA.md", slot_id="slot-new", variables="slot-task-variables/docA.json", by="human:editor"))
    assert e.code == "NF-STT-003"
    assert _snapshot(root) == before, "stale verify/list 只读零写"
    # 模板文件仅字节变化（追加换行/空白）→ 实例 stale（not canonical）
    root = _fresh(tmp_path, "stale_tmpl_bytes")
    tp = root / EX["templates"]["1.1.0"]["path"]
    tp.write_bytes(tp.read_bytes() + b"\n")
    res = stt.verify(root, aid)
    assert res["state"] == "stale" and "template_changed" in _codes(res)
    # 模板文件缺失 → 实例 stale template_missing；模板 verify/show/instantiate → 002
    root = _fresh(tmp_path, "stale_tmpl_missing")
    (root / EX["templates"]["1.1.0"]["path"]).unlink()
    res = stt.verify(root, aid)
    _validate("verify", res)
    assert res["state"] == "stale" and "template_missing" in _codes(res)
    li = stt.list_instances(root)
    assert li["counts"] == {"valid": 0, "invalid": 0, "stale": 2} and set(li["stale"]) == {aid, bid}
    _raises("NF-STT-002", lambda: stt.verify(root, "outline-slot@1.1.0"))
    _raises("NF-STT-002", lambda: stt.show(root, "outline-slot@1.1.0"))
    _raises("NF-STT-002", lambda: stt.instantiate(root, "outline-slot@1.1.0", doc="slot-task-docs/docA.md", slot_id="slot-new", variables="slot-task-variables/docA.json", by="human:editor"))
    _err(_cli(root, "verify", aid), "NF-STT-004")
    # doc_ref 新文档被改 → 实例 B stale doc_changed；实例 A 仍 valid
    root = _fresh(tmp_path, "stale_doc")
    dp = root / "slot-task-docs" / "docB.md"
    dp.write_bytes(dp.read_bytes() + "- 新增条目\n".encode("utf-8"))
    resb = stt.verify(root, bid)
    _validate("verify", resb)
    assert resb["state"] == "stale" and "doc_changed" in _codes(resb)
    assert stt.verify(root, aid)["state"] == "valid"
    assert stt.verify(root, "outline-slot@1.1.0")["state"] == "valid"
    li = stt.list_instances(root)
    assert li["counts"] == {"valid": 1, "invalid": 0, "stale": 1} and li["stale"] == [bid]
    # 新文档缺失 → stale doc_missing
    dp.unlink()
    resb = stt.verify(root, bid)
    assert resb["state"] == "stale" and "doc_missing" in _codes(resb)
    # --expect-digest 不符 → stale expected_digest_mismatch；符合 → valid；非法 → 001
    root = _fresh(tmp_path, "expect")
    z = "0" * 64
    vt = stt.verify(root, "outline-slot@1.1.0", expect_digest=z)
    _validate("verify", vt)
    assert vt["state"] == "stale" and "expected_digest_mismatch" in _codes(vt)
    env = _err(_cli(root, "verify", "outline-slot@1.1.0", "--expect-digest", z), "NF-STT-004")
    assert env["result"]["state"] == "stale"
    _raises("NF-STT-004", lambda: stt.show(root, "outline-slot@1.1.0", expect_digest=z))
    assert stt.verify(root, "outline-slot@1.1.0", expect_digest=EX["templates"]["1.1.0"]["template_digest"])["state"] == "valid"
    assert stt.show(root, "outline-slot@1.1.0", expect_digest=EX["templates"]["1.1.0"]["template_digest"])["version"] == "1.1.0"
    vi = stt.verify(root, aid, expect_digest=z)
    assert vi["state"] == "stale" and "expected_digest_mismatch" in _codes(vi)
    env = _err(_cli(root, "verify", aid, "--expect-digest", z), "NF-STT-004")
    assert env["result"]["state"] == "stale"
    assert stt.verify(root, aid, expect_digest=EX["instances"]["docA"]["instance_digest"])["state"] == "valid"
    _raises("NF-STT-001", lambda: stt.verify(root, "outline-slot@1.1.0", expect_digest="xyz"))
    _raises("NF-STT-001", lambda: stt.verify(root, expect_digest=z))
    _err(_cli(root, "verify", "outline-slot@1.1.0", "--expect-digest", "xyz"), "NF-STT-001")
    # 新版本 publish 不影响旧实例 pin（1.1.0→2.0.1），旧模板字节不变
    b11 = (root / EX["templates"]["1.1.0"]["path"]).read_bytes()
    dnew = _def(root, "2.0.0")
    dnew["template_version"] = "2.0.1"
    dnew["created_at"] = "2026-12-19T12:40:00Z"
    rel = _write_def(root, "outline-slot-2.0.1.json", dnew)
    rnew = stt.publish(root, input=rel)
    assert rnew["action"] == "created" and rnew["version"] == "2.0.1"
    assert (root / EX["templates"]["1.1.0"]["path"]).read_bytes() == b11
    va = stt.verify(root, aid)
    assert va["state"] == "valid" and va["items"][0]["digest"] == EX["instances"]["docA"]["instance_digest"]
    inst = _inst(root, "docA")
    assert inst["template_ref"] == {"name": "outline-slot", "version": "1.1.0", "digest": EX["templates"]["1.1.0"]["template_digest"]}
    assert stt.verify(root, "outline-slot@1.1.0")["state"] == "valid"
    assert stt.verify(root, "outline-slot@2.0.1")["state"] == "valid"


# --------------------------------------------------------------------------- T11
def test_t11_cli_envelopes_positions_human_outputs_aliases_and_no_body_arg(tmp_path: Path) -> None:
    root = _fresh(tmp_path)
    base1 = ["--json", "slot-template", "--root", str(root), "list"]
    base2 = ["--json", "slot-template", "list", "--root", str(root)]
    r1 = _run_argv(base1)
    r2 = _run_argv(base2)
    lr = _ok(r1)
    assert lr == _ok(r2) == stt.list_templates(root)
    _validate("list", lr)
    # publish（已存在 → already）
    pr = _ok(_cli(root, "publish", "--input", EX["definitions"]["1.0.0"]))
    _validate("publish", pr)
    assert pr["action"] == "already" and pr["id"] == EX["templates"]["1.0.0"]["id"]
    hp = _cli(root, "publish", "--input", EX["definitions"]["1.0.0"], human=True)
    assert hp.returncode == 0 and "slot-template publish action=already" in hp.stdout and "name=outline-slot@1.0.0" in hp.stdout
    assert "template_digest=" in hp.stdout and "prompt_version=1.0" in hp.stdout and "output_schema_type=object" in hp.stdout
    # list human
    hl = _cli(root, "list", human=True)
    assert hl.returncode == 0 and "slot-template list count=3" in hl.stdout and "1.0.0" in hl.stdout and "1.1.0" in hl.stdout
    assert "2.0.0" in hl.stdout and "latest=2.0.0" in hl.stdout and "list_digest=" in hl.stdout
    # show / human
    sr = _ok(_cli(root, "show", "outline-slot@1.1.0"))
    _validate("show", sr)
    assert sr == stt.show(root, "outline-slot@1.1.0")
    hs = _cli(root, "show", "outline-slot@1.1.0", human=True)
    assert hs.returncode == 0 and "slot-template show outline-slot@1.1.0" in hs.stdout and "prompt:" in hs.stdout
    assert "prompt_version=1.1" in hs.stdout and "output_schema.properties=text,title" in hs.stdout and "show_digest=" in hs.stdout
    # diff
    dr = _ok(_cli(root, "diff", "outline-slot", "1.0.0", "1.1.0"))
    _validate("diff", dr)
    assert dr == stt.diff(root, "outline-slot", "1.0.0", "1.1.0")
    # instantiate：位置参数 / --template / render 别名
    shutil.rmtree(root / "slot-task-instances")
    common = ["--doc", "slot-task-docs/docA.md", "--slot-id", MARKERS["old_slot"], "--variables", "slot-task-variables/docA.json",
              "--by", "human:editor", "--at", "2026-12-19T12:30:00Z"]
    ia = _ok(_cli(root, "instantiate", "outline-slot@1.1.0", *common))
    _validate("instantiate", ia)
    assert ia["action"] == "created" and ia["id"] == EX["instances"]["docA"]["id"]
    ir = _ok(_cli(root, "render", "outline-slot@1.1.0", *common))
    _validate("instantiate", ir)
    assert ir["action"] == "already" and ir["already"] is True and ir["id"] == ia["id"]
    ib = _ok(_cli(root, "instantiate", "--template", "outline-slot@1.1.0", "--doc", "slot-task-docs/docB.md",
                  "--slot-id", MARKERS["new_slot"], "--variables", "slot-task-variables/docB.json",
                  "--by", "human:editor", "--at", "2026-12-19T12:31:00Z"))
    assert ib["action"] == "created" and ib["id"] == EX["instances"]["docB"]["id"]
    ia2 = _ok(_cli(root, "instantiate", "outline-slot@1.1.0", "--template", "outline-slot@1.1.0", *common))
    assert ia2["action"] == "already"
    _err(_cli(root, "instantiate", "outline-slot@1.1.0", "--template", "outline-slot@1.0.0", *common), "NF-STT-001")
    hi = _cli(root, "instantiate", "outline-slot@1.1.0", *common, human=True)
    assert hi.returncode == 0 and "slot-template instantiate action=already" in hi.stdout and "prompt:" in hi.stdout and "instance_digest=" in hi.stdout
    # instances / human / verify
    li = _ok(_cli(root, "instances"))
    _validate("instances", li)
    assert li == stt.list_instances(root) and li["count"] == 2 and li["counts"]["valid"] == 2
    hli = _cli(root, "instances", human=True)
    assert hli.returncode == 0 and "slot-template instances count=2 valid=2 invalid=0 stale=0" in hli.stdout and "list_digest=" in hli.stdout
    va = _ok(_cli(root, "verify"))
    _validate("verify", va)
    assert va["state"] == "valid" and va["counts"] == {"records": 5, "templates": 3, "instances": 2, "valid": 5, "invalid": 0, "stale": 0}
    vt = _ok(_cli(root, "verify", "outline-slot@1.1.0"))
    assert vt["state"] == "valid" and vt["kind"] == "template"
    vi = _ok(_cli(root, "verify", EX["instances"]["docA"]["id"]))
    assert vi["state"] == "valid" and vi["kind"] == "instance"
    hv = _cli(root, "verify", "outline-slot@1.1.0", human=True)
    assert hv.returncode == 0 and "state=valid" in hv.stdout and "verify_digest=" in hv.stdout and "template" in hv.stdout
    # 帮助列出全部子命令与 render 别名
    hp2 = _run_argv(["slot-template", "--help"])
    assert hp2.returncode == 0
    for name in ("publish", "list", "show", "diff", "instantiate", "instances", "verify", "render"):
        assert name in hp2.stdout, name
    # 错误信封：缺/坏目标、expect-digest
    e2 = _err(_cli(root, "show", "outline-slot@9.9.9"), "NF-STT-002")
    assert e2["result"] is None
    e1 = _err(_cli(root, "show", "bad-ref"), "NF-STT-001")
    assert e1["result"] is None
    e4 = _err(_cli(root, "verify", "outline-slot@1.1.0", "--expect-digest", "0" * 64), "NF-STT-004")
    assert e4["result"]["state"] == "stale"
    _err(_cli(root, "diff", "outline-slot", "1.0.0", "1.0.0"), "NF-STT-001")
    _err(_cli(root, "verify", "--expect-digest", "0" * 64), "NF-STT-001")
    # publish 不能带正文参数
    for arg in (["--doc", "slot-task-docs/docA.md"], ["--content", "旧正文"], ["--body", "正文"]):
        rv = _run_argv(["--json", "slot-template", "--root", str(root), "publish", "--input", EX["definitions"]["1.0.0"]] + arg)
        assert rv.returncode == 2, (arg, rv.returncode, rv.stdout[:200])
        aenv = json.loads(rv.stdout)
        assert aenv["ok"] is False and aenv["exit"] == 2 and aenv["result"] is None and aenv["error"]["code"] == "NF-E-003", aenv


# --------------------------------------------------------------------------- T12
def test_t12_list_instances_invalid_not_silent_filters_missing_and_empty_root(tmp_path: Path) -> None:
    root = _fresh(tmp_path, "lister")
    bad_t = root / "slot-task-templates" / "outline-slot" / "9.9.9.json"
    bad_t.write_bytes(b"{broken")
    la = stt.list_templates(root)
    _validate("list", la)
    assert la["count"] == 4 and la["counts"] == {"valid": 3, "invalid": 1}
    assert la["invalid"] == ["outline-slot@9.9.9"]
    ent = [e for e in la["templates"] if e["version"] == "9.9.9"][0]
    assert ent["state"] == "invalid" and ent["valid"] is False and ent["issues"][0]["code"] == "record_unreadable"
    assert la["list_digest"] == digest({k: v for k, v in la.items() if k != "list_digest"})
    va = stt.verify(root)
    _validate("verify", va)
    assert va["state"] == "invalid" and va["counts"] == {"records": 6, "templates": 4, "instances": 2, "valid": 5, "invalid": 1, "stale": 0}
    env = _err(_cli(root, "verify"), "NF-STT-003")
    assert env["result"]["state"] == "invalid" and env["result"]["counts"]["invalid"] == 1
    cl = _ok(_cli(root, "list"))
    assert cl["count"] == 4 and cl["counts"] == {"valid": 3, "invalid": 1} and cl["invalid"] == ["outline-slot@9.9.9"]
    bad_t.unlink()
    # 坏实例进 invalid 不静默
    bad_i_id = "sti_0000000000000000"
    bad_i = root / "slot-task-instances" / (bad_i_id + ".json")
    bad_i.write_bytes(b"{broken")
    li = stt.list_instances(root)
    _validate("instances", li)
    assert li["count"] == 3 and li["counts"] == {"valid": 2, "invalid": 1, "stale": 0}
    assert li["invalid"] == [bad_i_id] and li["stale"] == []
    ie = [e for e in li["instances"] if e["id"] == bad_i_id][0]
    assert ie["state"] == "invalid" and ie["valid"] is False and ie["issues"][0]["code"] == "record_unreadable"
    assert li["list_digest"] == digest({k: v for k, v in li.items() if k != "list_digest"})
    va = stt.verify(root)
    assert va["state"] == "invalid" and va["counts"] == {"records": 6, "templates": 3, "instances": 3, "valid": 5, "invalid": 1, "stale": 0}
    env = _err(_cli(root, "verify"), "NF-STT-003")
    assert env["result"]["state"] == "invalid"
    ci = _ok(_cli(root, "instances"))
    assert ci["counts"] == {"valid": 2, "invalid": 1, "stale": 0} and ci["invalid"] == [bad_i_id]
    bad_i.unlink()
    # name 过滤
    lf = stt.list_templates(root, name="outline-slot")
    assert lf["count"] == 3 and lf["filter"] == {"name": "outline-slot"} and lf["counts"]["valid"] == 3
    le = stt.list_templates(root, name="other-name")
    _validate("list", le)
    assert le["count"] == 0 and le["templates"] == [] and le["names"] == [] and le["invalid"] == []
    _raises("NF-STT-001", lambda: stt.list_templates(root, name="Bad Name"))
    _err(_cli(root, "list", "--name", "Bad Name"), "NF-STT-001")
    # 缺失目标 002；目标格式非法 001
    _raises("NF-STT-002", lambda: stt.verify(root, "outline-slot@9.9.9"))
    _raises("NF-STT-002", lambda: stt.verify(root, "sti_0000000000000000"))
    _raises("NF-STT-002", lambda: stt.show(root, "outline-slot@9.9.9"))
    _raises("NF-STT-002", lambda: stt.diff(root, "outline-slot", "1.0.0", "9.9.9"))
    _raises("NF-STT-001", lambda: stt.verify(root, "not-a-ref"))
    _raises("NF-STT-001", lambda: stt.verify(root, "sti_bad"))
    _err(_cli(root, "show", "outline-slot@9.9.9"), "NF-STT-002")
    _err(_cli(root, "verify", "not-a-ref"), "NF-STT-001")
    # 空/缺失 root：list/instances/verify 返回空清单 exit0，不建目录
    empty = tmp_path / "empty_root"
    empty.mkdir()
    l0 = stt.list_templates(empty)
    _validate("list", l0)
    assert l0["count"] == 0 and l0["counts"] == {"valid": 0, "invalid": 0} and l0["templates"] == [] and l0["names"] == []
    i0 = stt.list_instances(empty)
    _validate("instances", i0)
    assert i0["count"] == 0 and i0["counts"] == {"valid": 0, "invalid": 0, "stale": 0} and i0["instances"] == []
    v0 = stt.verify(empty)
    _validate("verify", v0)
    assert v0["state"] == "valid" and v0["valid"] is True and v0["counts"] == {"records": 0, "templates": 0, "instances": 0, "valid": 0, "invalid": 0, "stale": 0}
    assert _ok(_cli(empty, "list"))["count"] == 0
    assert _ok(_cli(empty, "instances"))["count"] == 0
    assert _ok(_cli(empty, "verify"))["state"] == "valid"
    assert not (empty / "slot-task-templates").exists() and not (empty / "slot-task-instances").exists() and not (empty / "slot-task-docs").exists()


# --------------------------------------------------------------------------- T13
def test_t13_perf_hygiene_final_digests_determinism_regression_and_count(tmp_path: Path) -> None:
    _perf_env = perf_gate.preflight()
    perf_results: list = []
    root = _fresh(tmp_path, "perf")
    aid = EX["instances"]["docA"]["id"]
    started = time.perf_counter()
    for _ in range(30):
        r1 = stt.verify(root, aid)
        assert r1["state"] == "valid" and r1["kind"] == "instance"
        r2 = stt.verify(root, "outline-slot@1.1.0")
        assert r2["state"] == "valid" and r2["kind"] == "template"
    elapsed = time.perf_counter() - started
    perf_results.append(perf_gate.check_samples("v7_65_e2e.elapsed.max", budget_ms=15000.0, metric="max", samples_ms=[(elapsed) * 1000.0], environment=_perf_env))
    # 新写/修改文本（模块/测试/schema/error_codes/fixtures/docs/plan）LF 无 BOM 未做事后转换
    new_files = [MODULE, CMD_MODULE, TEST_FILE, SCHEMA_DIR / "error_codes.json", CLI_DOC, PLAN_DOC]
    new_files += sorted(SCHEMA_ROOT.glob("*.json"))
    new_files += sorted(p for p in FX.rglob("*") if p.is_file())
    for p in new_files:
        data = p.read_bytes()
        assert not data.startswith(BOM), "%s 带 BOM" % p
        assert b"\r\n" not in data, "%s 有 CRLF（Windows 默认换行）" % p
        data.decode("utf-8")
    # fixture 摘要基于最终 LF 磁盘字节
    for rel, want in EX["files"].items():
        assert hashlib.sha256((ROOT_FX / rel).read_bytes()).hexdigest() == want, rel
    # 无 temp/undefined 落盘
    for p in FX.rglob("*"):
        name = p.name.lower()
        assert ".nf-tmp" not in name and "undefined" not in name and name not in ("temp", "tmp"), p
    assert not any(p.name.startswith(".nf-tmp-") for p in ROOT_FX.rglob("*"))
    # 从定义确定性重建（发布 3 版 + 换两份新文档实例化）→ 与最终 fixture 逐字节一致
    rebuilt = []
    for nm in ("det1", "det2"):
        r = _fresh(tmp_path, nm)
        shutil.rmtree(r / "slot-task-templates")
        shutil.rmtree(r / "slot-task-instances")
        for ver in ("1.0.0", "1.1.0", "2.0.0"):
            rr = stt.publish(r, input=EX["definitions"][ver])
            assert rr["action"] == "created"
        for key, doc, slot, varsf, at in [
            ("docA", "slot-task-docs/docA.md", MARKERS["old_slot"], "slot-task-variables/docA.json", "2026-12-19T12:30:00Z"),
            ("docB", "slot-task-docs/docB.md", MARKERS["new_slot"], "slot-task-variables/docB.json", "2026-12-19T12:31:00Z"),
        ]:
            ii = stt.instantiate(r, "outline-slot@1.1.0", doc=doc, slot_id=slot, variables=varsf, by="human:editor", at=at)
            assert ii["action"] == "created" and ii["id"] == EX["instances"][key]["id"]
        rebuilt.append(r)
    for rel in EX["files"]:
        if rel.startswith("slot-task-templates/") or rel.startswith("slot-task-instances/"):
            want = (ROOT_FX / rel).read_bytes()
            assert (rebuilt[0] / rel).read_bytes() == want == (rebuilt[1] / rel).read_bytes(), rel
    # V7-64 / V7-63 回归：既有 fixture 仍 valid（纯读）
    v64 = sc.verify(FIXTURES / "source_coloring" / "root")
    assert v64["state"] == "valid", v64.get("issues")
    v63 = ce.verify(FIXTURES / "collab_edit" / "root")
    assert v63["state"] == "valid", v63.get("issues")
    # 恰好 14 道测试函数
    tree = ast.parse(TEST_FILE.read_text(encoding="utf-8"))
    tests = [n.name for n in tree.body if isinstance(n, ast.FunctionDef) and n.name.startswith("test_")]
    assert len(tests) == 14, tests
    perf_gate.enforce(perf_results)


# --------------------------------------------------------------------------- T14
def test_t14_end_to_end_acceptance_story_publish_diff_instantiate_verify_restore(tmp_path: Path) -> None:
    root = _fresh(tmp_path, "story")
    shutil.rmtree(root / "slot-task-templates")
    shutil.rmtree(root / "slot-task-instances")
    # 1) 从定义发布 1.0.0 → 1.1.0 → 2.0.0；旧版字节不动；重复发布幂等
    p10 = _ok(_cli(root, "publish", "--input", EX["definitions"]["1.0.0"]))
    _validate("publish", p10)
    assert p10["action"] == "created" and p10["version"] == "1.0.0"
    b10 = (root / p10["path"]).read_bytes()
    assert _ok(_cli(root, "publish", "--input", EX["definitions"]["1.0.0"]))["action"] == "already"
    p11 = _ok(_cli(root, "publish", "--input", EX["definitions"]["1.1.0"]))
    assert p11["action"] == "created" and (root / p10["path"]).read_bytes() == b10
    b11 = (root / p11["path"]).read_bytes()
    p20 = _ok(_cli(root, "publish", "--input", EX["definitions"]["2.0.0"]))
    assert p20["action"] == "created" and (root / p10["path"]).read_bytes() == b10 and (root / p11["path"]).read_bytes() == b11
    # 2) 多版本可辨 + diff 结构化
    lr = _ok(_cli(root, "list"))
    _validate("list", lr)
    assert [e["version"] for e in lr["templates"]] == ["1.0.0", "1.1.0", "2.0.0"]
    dd = _ok(_cli(root, "diff", "outline-slot", "1.0.0", "2.0.0"))
    _validate("diff", dd)
    assert dd["changed_fields"] == ["prompt", "constraints", "output_schema"]
    assert dd["changes"]["output_schema"]["added_properties"] == ["points"] and dd["changes"]["output_schema"]["required_added"] == ["points"]
    # 3) show：模板含提示版本、占位、约束、真实 schema
    sh = _ok(_cli(root, "show", "outline-slot@1.1.0"))
    _validate("show", sh)
    t11 = sh["template"]
    assert t11["prompt"]["version"] == "1.1" and "{{doc_title}}" in t11["prompt"]["text"] and "{{slot_id}}" in t11["prompt"]["text"]
    assert t11["constraints"] and Draft202012Validator.check_schema(t11["output_schema"]) is None
    # 4) 换文档：docA → docB 真实新文档 + 不同标题/受众/槽位变量 → 不同实例、同一模板版本+digest pin
    docs_before = {p.name: p.read_bytes() for p in (root / "slot-task-docs").glob("*")}
    ia = _ok(_cli(root, "instantiate", "outline-slot@1.1.0", "--doc", "slot-task-docs/docA.md", "--slot-id", MARKERS["old_slot"],
                  "--variables", "slot-task-variables/docA.json", "--by", "human:editor", "--at", "2026-12-19T12:30:00Z"))
    ib = _ok(_cli(root, "instantiate", "outline-slot@1.1.0", "--doc", "slot-task-docs/docB.md", "--slot-id", MARKERS["new_slot"],
                  "--variables", "slot-task-variables/docB.json", "--by", "human:editor", "--at", "2026-12-19T12:31:00Z"))
    _validate("instantiate", ia)
    _validate("instantiate", ib)
    a_inst, b_inst = ia["instance"], ib["instance"]
    _validate("instance", a_inst)
    _validate("instance", b_inst)
    assert a_inst["id"] == EX["instances"]["docA"]["id"] and b_inst["id"] == EX["instances"]["docB"]["id"]
    assert a_inst["template_ref"] == b_inst["template_ref"] == {"name": "outline-slot", "version": "1.1.0", "digest": t11["template_digest"]}
    assert a_inst["constraints"] == b_inst["constraints"] == t11["constraints"]
    assert a_inst["output_schema"] == b_inst["output_schema"] == t11["output_schema"]
    assert a_inst["id"] != b_inst["id"] and a_inst["prompt"]["text"] != b_inst["prompt"]["text"]
    assert MARKERS["doc_b_title"] in b_inst["prompt"]["text"] and MARKERS["new_slot"] in b_inst["prompt"]["text"]
    assert MARKERS["old_doc_a"] not in json.dumps(b_inst, ensure_ascii=False)
    assert MARKERS["doc_a_title"] not in json.dumps(b_inst, ensure_ascii=False)
    assert MARKERS["old_slot"] not in json.dumps(b_inst, ensure_ascii=False)
    for ver in ("1.0.0", "1.1.0", "2.0.0"):
        raw_t = (root / EX["templates"][ver]["path"]).read_text(encoding="utf-8")
        assert MARKERS["old_doc_a"] not in raw_t and MARKERS["doc_a_title"] not in raw_t and MARKERS["old_slot"] not in raw_t
    assert {p.name: p.read_bytes() for p in (root / "slot-task-docs").glob("*")} == docs_before
    # 5) 全套 verify valid
    va = _ok(_cli(root, "verify"))
    _validate("verify", va)
    assert va["state"] == "valid" and va["counts"] == {"records": 5, "templates": 3, "instances": 2, "valid": 5, "invalid": 0, "stale": 0}
    li = _ok(_cli(root, "instances"))
    _validate("instances", li)
    assert li["counts"] == {"valid": 2, "invalid": 0, "stale": 0}
    # 6) tamper 实例 prompt → invalid 003；恢复后 valid
    bp = root / EX["instances"]["docB"]["path"]
    orig_b = bp.read_bytes()
    tam = copy.deepcopy(b_inst)
    tam["prompt"]["text"] = tam["prompt"]["text"] + "（被篡改）"
    bp.write_bytes(canonical_bytes(tam))
    _err(_cli(root, "verify", b_inst["id"]), "NF-STT-003")
    _err(_cli(root, "verify"), "NF-STT-003")
    bp.write_bytes(orig_b)
    assert _ok(_cli(root, "verify"))["state"] == "valid"
    # 7) tamper 模板 1.0.0 → invalid 003（未被实例 pin，实例仍 valid）；恢复
    t10p = root / EX["templates"]["1.0.0"]["path"]
    orig10 = t10p.read_bytes()
    tam10 = _tmpl(root, "1.0.0")
    tam10["prompt"]["text"] = tam10["prompt"]["text"] + "（被篡改）"
    t10p.write_bytes(canonical_bytes(tam10))
    _err(_cli(root, "verify", "outline-slot@1.0.0"), "NF-STT-003")
    _err(_cli(root, "verify"), "NF-STT-003")
    assert stt.verify(root, a_inst["id"])["state"] == "valid"
    t10p.write_bytes(orig10)
    assert _ok(_cli(root, "verify"))["state"] == "valid"
    # 8) tamper 实例 pin 的模板 1.1.0 → 模板 invalid 003、实例 stale 004；恢复后 valid
    t11p = root / EX["templates"]["1.1.0"]["path"]
    orig11 = t11p.read_bytes()
    tam11 = _tmpl(root, "1.1.0")
    tam11["output_schema"]["required"].append("evil")
    t11p.write_bytes(canonical_bytes(tam11))
    _err(_cli(root, "verify", "outline-slot@1.1.0"), "NF-STT-003")
    _err(_cli(root, "verify", a_inst["id"]), "NF-STT-004")
    assert _ok(_cli(root, "instances"))["counts"] == {"valid": 0, "invalid": 0, "stale": 2}
    t11p.write_bytes(orig11)
    va2 = _ok(_cli(root, "verify"))
    assert va2["state"] == "valid" and va2["counts"]["valid"] == 5
    assert (root / t11p.relative_to(root)).read_bytes() == orig11
