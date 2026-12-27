"""V7-81 声明式 schema 生成器（nf-declarative-schema/1）e2e（14 道）。

覆盖：7 份 closed schema（source 子集 / manifest / form / generate / report / show / validate）
+ 5 错误码 NF-SCG-001..005 + 6 子命令 init|generate|check|verify|show|validate + 纯 Python + docs §143 + plan §10；
fixtures 最终 LF 字节摘要 + examples 重放；source 子集接受/明确拒绝；dry-run 零写/--write 四件+manifest
确定性/幂等/无时间戳/marker；import 生成 validator 合法接受 + required/type/pattern/enum/min/max/
minLength/maxLength/额外字段给 JSON Pointer path；生成 types __required_keys__/__optional_keys__/Literal/AST；
form 字段顺序/标签/控件/选项/必填/分组/约束/default 与 schema 一致；docs 标题/字段表/类型/必填/约束/示例；
check 只读 + 篡改/漂移逐 artifact 报告；改 schema 未 regen 四件全漂移、regen 四件全同步；篡改 marker/manifest/
digest/缺失/额外文件/重签 fail-closed；init/show/validate/CLI/性能/回归/hygiene。全程 in-process，无 sleep/重试。
"""
from __future__ import annotations

import ast
import contextlib
import copy
import importlib.util
import io
import json
import shutil
import sys
import time
import typing
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from conftest import CLI_DIR, FIXTURES, REPO, SCHEMA_DIR, run_cli_inprocess as run_cli

sys.path.insert(0, str(CLI_DIR))
from nf_app import cli as nf_cli  # noqa: E402
from nf_app import schema_gen as sg  # noqa: E402
from nf_app.canonical import canonical_bytes, loads_strict, sha256_hex  # noqa: E402
from nf_app.errors import AppError  # noqa: E402
import perf_gate

FX = FIXTURES / "schema_gen"
PROJECT = FX / "release_note"
SOURCE = PROJECT / "schema.json"
GEN = PROJECT / "generated"
EXAMPLES = FX / "examples.json"
SCHEMA_ROOT = SCHEMA_DIR / "schema_gen"
CLI_DOC = REPO / "app" / "docs" / "CLI.md"
PLAN_DOC = REPO / ".nf-logs" / "plans" / "2026-12-15_V7-81_DECLARATIVE_SCHEMA_GENERATOR_TOP_BENCHMARK.md"
MODULE = CLI_DIR / "nf_app" / "schema_gen.py"
CMD_MODULE = CLI_DIR / "nf_app" / "commands" / "schema_gen_cmd.py"
TEST_FILE = Path(__file__).resolve()
CODES_FILE = SCHEMA_DIR / "error_codes.json"
NL = bytes([10])
BOM = bytes([0xEF, 0xBB, 0xBF])

SCHEMA_FILES = [
    "nf-declarative-schema-source.schema.json",
    "nf-schema-gen-manifest.schema.json",
    "nf-schema-gen-form.schema.json",
    "nf-schema-gen-generate.schema.json",
    "nf-schema-gen-report.schema.json",
    "nf-schema-gen-show.schema.json",
    "nf-schema-gen-validate.schema.json",
    "nf-schema-gen-form-html.schema.json",
]
SUBCOMMANDS = ["init", "generate", "check", "verify", "show", "validate", "form-html"]
ERROR_CODES = {"NF-SCG-001": 2, "NF-SCG-002": 3, "NF-SCG-003": 3, "NF-SCG-004": 3, "NF-SCG-005": 1}
ARTIFACT_NAMES = ["types.py", "validator.py", "form.json", "docs.md"]
EXPECTED_FIELD_ORDER = ["title", "slug", "status", "priority", "summary", "pinned"]
EXPECTED_TESTS = [
    "test_t01_schemas_errorcodes_cli_docs_pure_python",
    "test_t02_fixtures_lf_bytes_examples_replay",
    "test_t03_source_subset_accept_reject",
    "test_t04_generate_four_artifacts_markers_manifest_deterministic",
    "test_t05_generated_validator_valid_and_path_errors",
    "test_t06_generated_types_required_optional_ast",
    "test_t07_form_fields_order_labels_widgets_options_sections",
    "test_t08_docs_fields_types_required_constraints_examples",
    "test_t09_check_readonly_tamper_artifact_drift_marker",
    "test_t10_source_changed_drift_then_regen_all_four",
    "test_t11_constraint_label_order_enum_required_regen_and_reproducible",
    "test_t12_tamper_matrix_missing_extra_resign_stale_expect_digest",
    "test_t13_cli_init_show_validate_human_readonly_errors",
    "test_t14_subprocess_perf_regression_hygiene_exactly_14",
]

VALIDATORS: dict = {}
PARSER = None


# ---------------------------------------------------------------- helpers
def _v(name: str):
    v = VALIDATORS.get(name)
    if v is None:
        v = Draft202012Validator(loads_strict((SCHEMA_ROOT / name).read_bytes()))
        VALIDATORS[name] = v
    return v


def _validate(name: str, value: object) -> None:
    errs = sorted(_v(name).iter_errors(value), key=lambda e: list(e.path))
    assert not errs, "%s 校验失败: %s" % (name, "; ".join(str(e.message) + " at /" + "/".join(str(p) for p in e.path) for e in errs[:4]))


def _invalid(name: str, value: object) -> None:
    assert not _v(name).is_valid(value), "schema %s 不应接受该坏形状: %s" % (name, str(value)[:300])


class _InProcResult:
    def __init__(self, code: int, out: str, err: str) -> None:
        self.returncode = code
        self.stdout = out
        self.stderr = err

    def envelope(self) -> dict:
        text = self.stdout.strip()
        assert text, "stdout 为空；stderr=%s" % self.stderr[:1000]
        assert chr(10) not in text, "--json 必须是单行 JSON: %r" % text[:300]
        env = json.loads(text)
        assert set(env) == {"ok", "exit", "result", "error"}, env
        assert env["exit"] == self.returncode, (env["exit"], self.returncode)
        assert env["ok"] is (env["exit"] == 0), env
        if env["exit"] != 0:
            assert env["error"] and env["error"]["code"] and env["error"]["message"] and env["error"]["fix"], env
        return env


def _run_raw(argv: list[str]) -> _InProcResult:
    global PARSER
    out = io.StringIO()
    err = io.StringIO()
    if PARSER is None:
        PARSER = nf_cli.build_parser()
    orig = nf_cli.build_parser
    nf_cli.build_parser = lambda: PARSER
    try:
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = nf_cli.main(list(argv))
            except SystemExit as exc:
                code = int(exc.code or 0)
    finally:
        nf_cli.build_parser = orig
    return _InProcResult(int(code or 0), out.getvalue(), err.getvalue())


def _argv(args: tuple, project=None, source=None, out=None) -> list[str]:
    argv = ["--json", "schema-gen", *args]
    if project is not None:
        argv += ["--project", str(project)]
    if source is not None:
        argv += ["--source", str(source)]
    if out is not None:
        argv += ["--out", str(out)]
    return argv


def _ok(*args: str, project=None, source=None, out=None) -> dict:
    env = _run_raw(_argv(args, project, source, out)).envelope()
    assert env["exit"] == 0 and env["ok"] is True and env["error"] is None, env
    return env["result"]


def _rej(code: str, *args: str, project=None, source=None, out=None, exit_code: int | None = None) -> dict:
    env = _run_raw(_argv(args, project, source, out)).envelope()
    assert env["ok"] is False and env["exit"] != 0, env
    assert env["error"]["code"] == code, (args, env["error"])
    if exit_code is not None:
        assert env["exit"] == exit_code, (args, env["exit"], exit_code)
    return env


def _source() -> dict:
    return loads_strict(SOURCE.read_bytes())


def _write_canonical(path: Path, obj) -> None:
    path.write_bytes(canonical_bytes(obj) + NL)


def _copy_project(tmp_path: Path, name: str = "proj") -> Path:
    dst = tmp_path / name
    shutil.copytree(PROJECT, dst)
    return dst


def _load_module(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    old = sys.dont_write_bytecode
    sys.dont_write_bytecode = True
    try:
        spec.loader.exec_module(mod)
    finally:
        sys.dont_write_bytecode = old
    return mod


def _tree(root: Path) -> dict:
    out = {}
    for p in sorted(root.rglob("*")):
        if p.is_file() and "__pycache__" not in p.parts and p.suffix != ".pyc":
            out[p.relative_to(root).as_posix()] = p.read_bytes()
    return out


def _expected_order() -> list[str]:
    return [f["name"] for f in sg.compile_schema(_source())["fields"]]


# ---------------------------------------------------------------- T01
def test_t01_schemas_errorcodes_cli_docs_pure_python() -> None:
    assert sorted(p.name for p in SCHEMA_ROOT.glob("*.json")) == sorted(SCHEMA_FILES)
    for name in SCHEMA_FILES:
        raw = (SCHEMA_ROOT / name).read_bytes()
        assert not raw.startswith(BOM) and b"\r" not in raw and raw.endswith(NL), name
        obj = loads_strict(raw)
        assert obj.get("$schema") == sg.SOURCE_SCHEMA_URL, name
        assert obj.get("additionalProperties") is False or "additionalProperties" in obj.get("properties", {}), name
        Draft202012Validator.check_schema(obj)
    src_meta = SCHEMA_ROOT / "nf-declarative-schema-source.schema.json"
    assert str(loads_strict(src_meta.read_bytes())["$id"]).endswith("nf-declarative-schema-source.schema.json")
    _validate("nf-declarative-schema-source.schema.json", _source())
    bad = copy.deepcopy(_source())
    bad["properties"]["title"]["oneOf"] = []
    _invalid("nf-declarative-schema-source.schema.json", bad)
    codes = {row["code"]: row for row in loads_strict(CODES_FILE.read_bytes())["codes"]}
    for code, exit_code in ERROR_CODES.items():
        assert code in codes, code
        assert codes[code]["exit"] == exit_code, code
        assert codes[code]["message"] and codes[code]["fix"], code
    # 纯 Python：核心模块/生成物只 import 标准库（生成物仅 typing / re）
    allowed_cli = {"__future__", "hashlib", "json", "keyword", "os", "re", "pathlib", "typing", "canonical", "errors"}
    tree = ast.parse(MODULE.read_bytes())
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                assert alias.name.split(".")[0] in allowed_cli, alias.name
        elif isinstance(node, ast.ImportFrom):
            root = (node.module or "").split(".")[0]
            assert root in allowed_cli, node.module
    for banned in ("jsonschema", "pydantic", "yaml", "requests", "jinja2"):
        assert banned not in MODULE.read_text(encoding="utf-8")
    gen_validator = ast.parse((GEN / "validator.py").read_bytes())
    for node in ast.walk(gen_validator):
        if isinstance(node, ast.Import):
            assert [a.name for a in node.names] == ["re"]
        elif isinstance(node, ast.ImportFrom):
            raise AssertionError("validator.py 不应 from-import: %s" % node.module)
    gen_types = ast.parse((GEN / "types.py").read_bytes())
    for node in ast.walk(gen_types):
        if isinstance(node, ast.ImportFrom):
            assert node.module == "typing", node.module
            assert not any(a.name == "annotations" for a in node.names), "types.py 不得用 future annotations（破坏 TypedDict 运行时 keys）"
    assert not any(isinstance(n, ast.ImportFrom) and n.module == "__future__" for n in ast.walk(gen_types))
    # CLI 子命令
    hr = _run_raw(["schema-gen", "--help"])
    assert hr.returncode == 0
    for sub in SUBCOMMANDS:
        assert sub in hr.stdout, sub
    assert "nf-declarative-schema/1" in hr.stdout
    # docs §143 + plan §10
    cli_text = CLI_DOC.read_text(encoding="utf-8")
    plan_text = PLAN_DOC.read_text(encoding="utf-8")
    assert "## 143. `nf schema-gen`" in cli_text and "V7-81" in cli_text and "nf-declarative-schema/1" in cli_text
    assert "## 10. 落地进度" in plan_text and "V7-81" in plan_text and "NF-SCG-001" in plan_text and "task-149" in plan_text
    # 恰好 14 道、名字精确
    names = [n.name for n in ast.parse(TEST_FILE.read_bytes()).body if isinstance(n, ast.FunctionDef) and n.name.startswith("test_")]
    assert names == EXPECTED_TESTS and len(names) == 14 and len(set(names)) == 14


# ---------------------------------------------------------------- T02
def test_t02_fixtures_lf_bytes_examples_replay(tmp_path: Path) -> None:
    ex = loads_strict(EXAMPLES.read_bytes())
    assert ex["schema"] == "nf-schema-gen-examples/1" and ex["project"] == "release_note"
    assert [f["path"] for f in ex["files"]] == ["release_note/schema.json", "release_note/generated/types.py",
                                                "release_note/generated/validator.py", "release_note/generated/form.json",
                                                "release_note/generated/docs.md", "release_note/generated/manifest.json"]
    for entry in ex["files"]:
        p = FX / entry["path"]
        raw = p.read_bytes()
        assert len(raw) == entry["bytes"], entry["path"]
        assert sha256_hex(raw) == entry["sha256"], entry["path"]
        assert not raw.startswith(BOM) and b"\r" not in raw and raw.endswith(NL), entry["path"]
    # fixtures 下所有文本均 UTF-8 无 BOM + LF + 以 LF 结尾
    for p in sorted(FX.rglob("*")):
        if p.is_file():
            raw = p.read_bytes()
            assert not raw.startswith(BOM) and b"\r" not in raw and raw.endswith(NL), p
            raw.decode("utf-8")
            if p.suffix == ".json":
                loads_strict(raw)
    src = _source()
    digest6 = sha256_hex(canonical_bytes(src) + NL)
    manifest = loads_strict((GEN / "manifest.json").read_bytes())
    assert manifest["source_sha256"] == sha256_hex(SOURCE.read_bytes())
    assert manifest["source_digest"] == digest6
    assert manifest["id"] == src["$id"] and manifest["title"] == src["title"] and manifest["version"] == src["version"]
    assert manifest["_generated"] == sg.marker(digest6)
    for entry in manifest["artifacts"]:
        raw = (GEN / entry["path"]).read_bytes()
        assert entry["sha256"] == sha256_hex(raw) and entry["bytes"] == len(raw), entry["kind"]
    assert [a["kind"] for a in manifest["artifacts"]] == ["types", "validator", "form", "docs"]
    # examples cases：valid_sample 与 source 示例一致；invalid 每个含期望 path/keyword（用生成 validator 重放）
    cases = ex["cases"]
    assert cases[0]["name"] == "valid_sample" and cases[0]["data"] == src["examples"][0]
    tmp = tmp_path / "replay"
    shutil.copytree(PROJECT, tmp)
    mod = _load_module(tmp / "generated" / "validator.py", "nf_v781_t02_validator")
    for case in cases:
        errs = mod.validate(case["data"])
        if case["expect_keyword"] is None:
            assert errs == [], case["name"]
        else:
            assert any(e["path"] == case["expect_path"] and e["keyword"] == case["expect_keyword"] for e in errs), (case["name"], errs)
    # 重放：从 fixture source 重新生成到临时目录与 fixture 生成物逐字节一致
    replay = tmp_path / "replay_from_source"
    replay.mkdir()
    shutil.copy2(SOURCE, replay / "schema.json")
    r = _ok("generate", "--write", project=replay)
    assert r["dry_run"] is False and r["changed"] is True
    for name in ARTIFACT_NAMES + ["manifest.json"]:
        assert (replay / "generated" / name).read_bytes() == (GEN / name).read_bytes(), name


# ---------------------------------------------------------------- T03
def test_t03_source_subset_accept_reject() -> None:
    src = _source()
    model = sg.compile_schema(src)
    assert [f["name"] for f in model["fields"]] == EXPECTED_FIELD_ORDER
    assert model["sections"] == [{"name": "基本信息", "field_names": ["title", "slug", "status"]},
                                 {"name": "内容设置", "field_names": ["priority", "summary"]},
                                 {"name": "发布选项", "field_names": ["pinned"]}]
    by = {f["name"]: f for f in model["fields"]}
    assert by["title"]["widget"] == "text" and by["slug"]["widget"] == "text"
    assert by["status"]["widget"] == "select" and by["priority"]["widget"] == "number"
    assert by["summary"]["widget"] == "textarea" and by["summary"]["label"] == "发布摘要"
    assert by["pinned"]["widget"] == "checkbox" and by["pinned"]["required"] is False
    assert by["status"]["options"] == [{"value": "draft", "label": "草稿"}, {"value": "review", "label": "待审"}, {"value": "final", "label": "定稿"}]

    def reject(mutate, needle: str, path_part: str = "$") -> None:
        obj = copy.deepcopy(src)
        mutate(obj)
        with pytest.raises(AppError) as ei:
            sg.compile_schema(obj)
        assert ei.value.code == "NF-SCG-001", (needle, ei.value.code, ei.value.message)
        assert needle in ei.value.message, (needle, ei.value.message)
        assert ei.value.fix and ei.value.path, ei.value
        assert path_part in (ei.value.path or ""), (path_part, ei.value.path)

    reject(lambda o: o.__setitem__("$defs", {}), "不支持的关键字", "$.$defs")
    reject(lambda o: o.__setitem__("oneOf", []), "不支持的关键字", "$.oneOf")
    reject(lambda o: o.__setitem__("additionalProperties", True), "additionalProperties", "$.additionalProperties")
    reject(lambda o: o.__setitem__("type", "array"), "只支持顶层 type=object", "$.type")
    reject(lambda o: o.__setitem__("$schema", "https://json-schema.org/draft-07/schema#"), "$schema", "$.$schema")
    reject(lambda o: o.__setitem__("$id", "Bad Id"), "$id", "$.$id")
    reject(lambda o: o.__setitem__("version", "1.0"), "version", "$.version")
    reject(lambda o: o["examples"].clear(), "examples", "$.examples")
    reject(lambda o: o["examples"][0].pop("title"), "不是合法样例", "$.examples[0]")
    reject(lambda o: o["properties"]["title"].__setitem__("oneOf", []), "不支持的关键字", "properties.title.oneOf")
    reject(lambda o: o["properties"]["title"].__setitem__("format", "email"), "不支持的关键字", "properties.title.format")
    reject(lambda o: o["properties"].__setitem__("extra", {"type": "object"}), "不受支持", "properties.extra.type")
    reject(lambda o: o["properties"]["priority"].__setitem__("type", "number"), "不受支持", "properties.priority.type")
    reject(lambda o: o["properties"]["title"].__setitem__("pattern", "[unclosed"), "不是合法正则", "properties.title.pattern")
    reject(lambda o: o["properties"]["priority"].__setitem__("pattern", "x"), "仅适用于 string", "properties.priority.pattern")
    reject(lambda o: o["properties"]["title"].__setitem__("minimum", 1), "仅适用于 integer", "properties.title.minimum")
    reject(lambda o: o["properties"]["title"].__setitem__("minLength", 61), "minLength 不能大于 maxLength", "properties.title.minLength")
    reject(lambda o: o["properties"]["priority"].__setitem__("minimum", 9), "minimum 不能大于 maximum", "properties.priority.minimum")
    reject(lambda o: o["required"].append("owner"), "required 引用了不存在的字段", "$.required[3]")
    reject(lambda o: o["required"].append("title"), "required 含重复字段", "$.required")
    reject(lambda o: o["properties"]["status"].__setitem__("enum", ["draft", "final", 1]), "enum[2] 类型必须与字段 type=string 一致", "properties.status.enum[2]")
    reject(lambda o: o["properties"]["status"].__setitem__("enum", ["draft", "draft"]), "enum 含重复值", "properties.status.enum")
    reject(lambda o: o["properties"]["slug"].__setitem__("enum", ["GOOD", "ALSO-BAD"]), "enum[0] 与字段约束不自洽", "properties.slug.enum[0]")
    reject(lambda o: o["properties"]["status"].__setitem__("default", "published"), "default 与字段约束不自洽", "properties.status.default")
    reject(lambda o: o["properties"]["priority"].__setitem__("default", 9), "default 与字段约束不自洽", "properties.priority.default")
    reject(lambda o: o["properties"]["title"]["x-form"].__setitem__("zzz", 1), "不支持的字段", "properties.title.x-form.zzz")
    reject(lambda o: o["properties"]["title"]["x-form"].__setitem__("widget", "stars"), "x-form.widget 不受支持", "properties.title.x-form.widget")
    reject(lambda o: o["properties"]["title"]["x-form"].__setitem__("widget", "number"), "只适用于 integer", "properties.title.x-form.widget")
    reject(lambda o: o["properties"]["priority"]["x-form"].__setitem__("widget", "select"), "需要字段声明 enum", "properties.priority.x-form.widget")
    reject(lambda o: o["properties"]["status"]["x-form"].__setitem__("widget", "text"), "enum 时 widget 必须是 select 或 radio", "properties.status.x-form.widget")
    reject(lambda o: o["properties"]["status"]["x-form"].__setitem__("options", [{"value": "draft", "label": "草稿"}, {"value": "final", "label": "定稿"}]), "value 集合必须与 enum 完全一致", "properties.status.x-form.options")
    reject(lambda o: o["properties"]["status"]["x-form"]["options"][0].__setitem__("value", "nope"), "不在 schema.enum 中", "properties.status.x-form.options[0].value")
    reject(lambda o: o["properties"]["status"]["x-form"].__setitem__("order", 1000), "x-form.order", "properties.status.x-form.order")
    reject(lambda o: o["properties"].__setitem__("class", {"type": "string"}), "字段名", "properties.class")
    # 接受：radio/email/label override/无 x-form 默认/order 重排
    ok = copy.deepcopy(src)
    ok["properties"]["status"]["x-form"]["widget"] = "radio"
    ok["properties"]["title"]["x-form"]["widget"] = "email"
    ok["properties"]["priority"]["x-form"]["order"] = 1
    ok["properties"]["priority"]["x-form"]["label"] = "优先级（1 最高）"
    del ok["properties"]["pinned"]["x-form"]
    m2 = sg.compile_schema(ok)
    assert [f["name"] for f in m2["fields"]][:2] == ["priority", "title"]
    f2 = {f["name"]: f for f in m2["fields"]}
    assert f2["priority"]["label"] == "优先级（1 最高）" and f2["status"]["widget"] == "radio"
    assert f2["title"]["widget"] == "email" and f2["pinned"]["widget"] == "checkbox" and f2["pinned"]["section"] == "General"


# ---------------------------------------------------------------- T04
def test_t04_generate_four_artifacts_markers_manifest_deterministic(tmp_path: Path) -> None:
    proj = tmp_path / "fresh"
    proj.mkdir()
    shutil.copy2(SOURCE, proj / "schema.json")
    before = _tree(proj)
    dry = _ok("generate", project=proj)
    _validate("nf-schema-gen-generate.schema.json", dry)
    assert dry["dry_run"] is True and dry["written"] == [] and dry["changed"] is True and dry["already"] is False
    assert [a["status"] for a in dry["artifacts"]] == ["new", "new", "new", "new"]
    assert dry["manifest"]["changed"] is True
    assert _tree(proj) == before and not (proj / "generated").exists(), "generate 无 --write 必须零写"
    src = _source()
    digest6 = sha256_hex(canonical_bytes(src) + NL)
    r = _ok("generate", "--write", project=proj)
    _validate("nf-schema-gen-generate.schema.json", r)
    assert r["dry_run"] is False and r["already"] is False and r["changed"] is True
    assert r["written"] == ARTIFACT_NAMES + ["manifest.json"], r["written"]
    assert r["source"]["digest"] == digest6 and r["source"]["sha256"] == sha256_hex(SOURCE.read_bytes())
    assert (proj / "schema.json").read_bytes() == SOURCE.read_bytes()
    gen = proj / "generated"
    assert sorted(p.name for p in gen.iterdir()) == sorted(ARTIFACT_NAMES + ["manifest.json"])
    m = loads_strict((gen / "manifest.json").read_bytes())
    _validate("nf-schema-gen-manifest.schema.json", m)
    assert list(m)[0] == "_generated" or m["_generated"] == sg.marker(digest6)
    assert m["_generated"] == sg.marker(digest6) and m["schema"] == "nf-schema-gen-manifest/1" and m["generator"] == "nf-declarative-schema/1"
    assert m["source_sha256"] == sha256_hex(SOURCE.read_bytes()) and m["source_digest"] == digest6
    assert "manifest_digest" not in m or set(m) == {"_generated", "schema", "generator", "id", "title", "version", "source_path",
                                                    "source_sha256", "source_digest", "source_bytes", "artifacts", "manifest_digest"}
    body = {k: v for k, v in m.items() if k != "manifest_digest"}
    assert m["manifest_digest"] == sha256_hex(canonical_bytes(body) + NL)
    assert m["artifacts"] == [{"kind": k, "path": n, "sha256": sha256_hex((gen / n).read_bytes()), "bytes": len((gen / n).read_bytes())}
                              for k, n in zip(["types", "validator", "form", "docs"], ARTIFACT_NAMES)]
    for name in ARTIFACT_NAMES:
        raw = (gen / name).read_bytes()
        assert not raw.startswith(BOM) and b"\r" not in raw and raw.endswith(NL), name
        assert b"generated_at" not in raw and b"timestamp" not in raw.lower(), name
        if name == "form.json":
            obj = loads_strict(raw)
            assert obj["_generated"] == sg.marker(digest6)
            assert obj["source_digest"] == digest6
            assert canonical_bytes(obj) + NL == raw
        else:
            first = raw.split(b"\n", 1)[0].decode("utf-8")
            assert first.startswith("# ") or first.startswith("<!-- ")
            assert sg.marker(digest6) in first, (name, first)
    assert loads_strict((gen / "manifest.json").read_bytes()) == m
    # 幂等：同源重复 generate --write 零写
    r2 = _ok("generate", "--write", project=proj)
    assert r2["changed"] is False and r2["already"] is True and r2["written"] == [] and r2["dry_run"] is False
    assert [a["status"] for a in r2["artifacts"]] == ["current", "current", "current", "current"]
    assert r2["manifest"]["changed"] is False
    # 可重现：另一目录从同源生成逐字节一致（无时间戳/随机/路径依赖）
    proj2 = tmp_path / "fresh2"
    proj2.mkdir()
    shutil.copy2(SOURCE, proj2 / "schema.json")
    _ok("generate", "--write", project=proj2)
    for name in ARTIFACT_NAMES + ["manifest.json"]:
        assert (proj2 / "generated" / name).read_bytes() == (gen / name).read_bytes(), name
    # 与已提交 fixture 生成物一致
    for name in ARTIFACT_NAMES + ["manifest.json"]:
        assert (gen / name).read_bytes() == (GEN / name).read_bytes(), name


# ---------------------------------------------------------------- T05
def test_t05_generated_validator_valid_and_path_errors(tmp_path: Path) -> None:
    proj = _copy_project(tmp_path)
    mod = _load_module(proj / "generated" / "validator.py", "nf_v781_t05_validator")
    assert mod.SOURCE_DIGEST == sha256_hex(canonical_bytes(_source()) + NL)
    valid = copy.deepcopy(_source()["examples"][0])
    assert mod.validate(valid) == [] and mod.is_valid(valid) is True and mod.errors(valid) == []
    ex = loads_strict(EXAMPLES.read_bytes())
    for case in ex["cases"]:
        errs = mod.validate(case["data"])
        if case["expect_keyword"] is None:
            assert errs == [], case["name"]
        else:
            hit = [e for e in errs if e["path"] == case["expect_path"] and e["keyword"] == case["expect_keyword"]]
            assert hit, (case["name"], errs)
            for e in errs:
                assert set(e) == {"path", "keyword", "message"}
                assert isinstance(e["path"], str) and (e["path"] == "" or e["path"].startswith("/"))
                assert e["keyword"] and e["message"]
    assert mod.is_valid([]) is False and mod.validate([])[0] == {"path": "", "keyword": "type", "message": "值必须是 object"}
    # 多错误同时给出且路径准确
    bad = copy.deepcopy(valid)
    bad.pop("slug")
    bad["title"] = 123
    bad["priority"] = 99
    bad["pinned"] = "yes"
    bad["extra"] = 1
    errs = mod.validate(bad)
    got = {(e["path"], e["keyword"]) for e in errs}
    assert ("/slug", "required") in got
    assert ("/title", "type") in got and ("/published", "enum") not in got
    assert ("/priority", "maximum") in got and ("/pinned", "type") in got
    assert ("/extra", "additionalProperties") in got
    before = copy.deepcopy(bad)
    mod.validate(bad)
    assert bad == before, "validate 不得修改输入"
    # required 缺失 status / 每个字段；bool 不是 integer；float 不是 integer
    for name in ("title", "slug", "status"):
        data = copy.deepcopy(valid)
        data.pop(name)
        assert any(e["path"] == "/" + name and e["keyword"] == "required" for e in mod.validate(data)), name
    data = copy.deepcopy(valid)
    data["priority"] = 3.0
    assert any(e["path"] == "/priority" and e["keyword"] == "type" for e in mod.validate(data))
    for name, value, kw in [("title", "A", "minLength"), ("title", "x" * 61, "maxLength"),
                            ("slug", "Has_Upper", "pattern"), ("status", "bogus", "enum"),
                            ("priority", 0, "minimum"), ("priority", 6, "maximum"),
                            ("summary", "x" * 201, "maxLength")]:
        data = copy.deepcopy(valid)
        data[name] = value
        assert any(e["path"] == "/" + name and e["keyword"] == kw for e in mod.validate(data)), (name, value[:20], kw)
    # 可选字段缺失仍合法
    minimal = {"title": "星桥 3.0", "slug": "xq-30", "status": "draft"}
    assert mod.validate(minimal) == []


# ---------------------------------------------------------------- T06
def test_t06_generated_types_required_optional_ast(tmp_path: Path) -> None:
    proj = _copy_project(tmp_path)
    path = proj / "generated" / "types.py"
    raw = path.read_bytes()
    mod = _load_module(path, "nf_v781_t06_types")
    cls = mod.ReleaseNote
    assert cls.__total__ is False
    assert cls.__required_keys__ == frozenset({"title", "slug", "status"})
    assert cls.__optional_keys__ == frozenset({"priority", "summary", "pinned"})
    assert set(cls.__annotations__) == set(EXPECTED_FIELD_ORDER)
    ann = cls.__annotations__
    assert typing.get_origin(ann["title"]) is typing.Required and typing.get_args(ann["title"]) == (str,)
    status_ann = ann["status"]
    assert typing.get_origin(status_ann) is typing.Required
    inner = typing.get_args(status_ann)[0]
    assert typing.get_origin(inner) is typing.Literal and typing.get_args(inner) == ("draft", "review", "final")
    assert typing.get_origin(ann["priority"]) is typing.NotRequired and typing.get_args(ann["priority"]) == (int,)
    assert typing.get_origin(ann["pinned"]) is typing.NotRequired and typing.get_args(ann["pinned"]) == (bool,)
    assert mod.SCHEMA_ID == "nf-generated:release-note" and mod.SCHEMA_VERSION == "1.0.0"
    assert mod.SOURCE_DIGEST == sha256_hex(canonical_bytes(_source()) + NL)
    assert mod.REQUIRED_FIELDS == ("title", "slug", "status")
    assert mod.OPTIONAL_FIELDS == ("priority", "summary", "pinned")
    assert mod.FIELD_ORDER == tuple(EXPECTED_FIELD_ORDER)
    assert cls.__name__ == "ReleaseNote"
    tree = ast.parse(raw)
    assert not any(isinstance(n, ast.ImportFrom) and n.module == "__future__" for n in ast.walk(tree))
    imports = [n for n in tree.body if isinstance(n, ast.ImportFrom)]
    assert len(imports) == 1 and imports[0].module == "typing"
    assert {a.name for a in imports[0].names} == {"Literal", "NotRequired", "Required", "TypedDict"}
    classes = [n for n in tree.body if isinstance(n, ast.ClassDef)]
    assert len(classes) == 1 and classes[0].name == "ReleaseNote"
    cl = classes[0]
    assert [b.id for b in cl.bases if isinstance(b, ast.Name)] == ["TypedDict"]
    assert any(k.arg == "total" and isinstance(k.value, ast.Constant) and k.value.value is False for k in cl.keywords)
    targets = [n.target.id for n in cl.body if isinstance(n, ast.AnnAssign)]
    assert targets == EXPECTED_FIELD_ORDER
    # source 修改 required 后重新生成，types 的 required/optional 跟着变
    src = _source()
    src["required"].append("summary")
    _write_canonical(proj / "schema.json", src)
    _ok("generate", "--write", project=proj)
    mod2 = _load_module(proj / "generated" / "types.py", "nf_v781_t06_types2")
    assert mod2.ReleaseNote.__required_keys__ == frozenset({"title", "slug", "status", "summary"})
    assert mod2.ReleaseNote.__optional_keys__ == frozenset({"priority", "pinned"})
    assert mod2.OPTIONAL_FIELDS == ("priority", "pinned")


# ---------------------------------------------------------------- T07
def test_t07_form_fields_order_labels_widgets_options_sections() -> None:
    raw = (GEN / "form.json").read_bytes()
    form = loads_strict(raw)
    _validate("nf-schema-gen-form.schema.json", form)
    assert canonical_bytes(form) + NL == raw
    digest6 = sha256_hex(canonical_bytes(_source()) + NL)
    assert form["_generated"] == sg.marker(digest6) and form["source_digest"] == digest6
    assert form["schema"] == "nf-schema-gen-form/1" and form["id"] == "nf-generated:release-note"
    assert form["title"] == "发布说明表单" and form["version"] == "1.0.0"
    assert form["field_count"] == 6 and form["required"] == ["title", "slug", "status"]
    names = [f["name"] for f in form["fields"]]
    assert names == EXPECTED_FIELD_ORDER == _expected_order() == list(form["required"]) + ["priority", "summary", "pinned"]
    assert [f["order"] for f in form["fields"]] == [0, 1, 2, 3, 4, 5]
    assert names != sorted(names), "x-form.order 必须驱动有效顺序（不是 canonical 源键序）"
    by = {f["name"]: f for f in form["fields"]}
    expected = {
        "title": {"label": "标题", "type": "string", "required": True, "widget": "text", "section": "基本信息",
                  "constraints": {"minLength": 2, "maxLength": 60}, "options": []},
        "slug": {"label": "短标识", "type": "string", "required": True, "widget": "text", "section": "基本信息",
                 "constraints": {"pattern": "^[a-z][a-z0-9-]{2,31}$", "minLength": 3, "maxLength": 32}, "options": []},
        "status": {"label": "状态", "type": "string", "required": True, "widget": "select", "section": "基本信息",
                   "constraints": {"enum": ["draft", "review", "final"]}, "default": "draft",
                   "options": [{"value": "draft", "label": "草稿"}, {"value": "review", "label": "待审"}, {"value": "final", "label": "定稿"}]},
        "priority": {"label": "优先级", "type": "integer", "required": False, "widget": "number", "section": "内容设置",
                     "constraints": {"minimum": 1, "maximum": 5}, "options": [], "default": 3},
        "summary": {"label": "发布摘要", "type": "string", "required": False, "widget": "textarea", "section": "内容设置",
                    "constraints": {"maxLength": 200}, "options": []},
        "pinned": {"label": "置顶", "type": "boolean", "required": False, "widget": "checkbox", "section": "发布选项",
                   "constraints": {}, "options": [], "default": False},
    }
    for name, exp in expected.items():
        got = by[name]
        for key, value in exp.items():
            assert got[key] == value, (name, key, got[key], value)
        assert got["description"]
    assert "default" not in by["title"] and "default" not in by["slug"] and "default" not in by["summary"]
    # 选项值顺序/标签与 schema enum 和 x-form.options 一致
    assert [o["value"] for o in by["status"]["options"]] == _source()["properties"]["status"]["enum"]
    assert by["status"]["options"] == [{"value": v, "label": l} for v, l in
                                       zip(_source()["properties"]["status"]["enum"], ["草稿", "待审", "定稿"])]
    # sections 分组与字段顺序/section 一致；首次出现顺序
    assert form["sections"] == [{"name": "基本信息", "field_names": ["title", "slug", "status"]},
                                {"name": "内容设置", "field_names": ["priority", "summary"]},
                                {"name": "发布选项", "field_names": ["pinned"]}]
    flattened = [n for s in form["sections"] for n in s["field_names"]]
    assert flattened == names
    for f in form["fields"]:
        assert f["name"] in next(s["field_names"] for s in form["sections"] if s["name"] == f["section"])
    assert form["schema"] == "nf-schema-gen-form/1"
    # closed schema 拒绝多字段
    bad = copy.deepcopy(form)
    bad["fields"][0]["extra"] = 1
    _invalid("nf-schema-gen-form.schema.json", bad)


# ---------------------------------------------------------------- T08
def test_t08_docs_fields_types_required_constraints_examples() -> None:
    raw = (GEN / "docs.md").read_bytes()
    assert not raw.startswith(BOM) and b"\r" not in raw and raw.endswith(NL)
    text = raw.decode("utf-8")
    digest6 = sha256_hex(canonical_bytes(_source()) + NL)
    lines = text.splitlines()
    assert lines[0] == "<!-- " + sg.marker(digest6) + " -->"
    assert "# 发布说明表单" in lines
    assert "`nf-declarative-schema/1`" in text and "`nf-generated:release-note`" in text and "`1.0.0`" in text
    assert "source_digest: `" + digest6 + "`" in text
    src = _source()
    model = sg.compile_schema(src)
    rows = {line.split("`")[1]: line for line in lines if line.startswith("| `") and "` |" in line}
    assert set(rows) == set(EXPECTED_FIELD_ORDER)
    assert list(rows) == EXPECTED_FIELD_ORDER, "docs 字段表顺序与有效顺序一致"
    by = {f["name"]: f for f in model["fields"]}
    for name, row in rows.items():
        f = by[name]
        cells = [c.strip() for c in row.strip("|").split("|")]
        assert cells[0] == "`" + name + "`" and cells[1] == f["label"], (name, cells)
        assert cells[2] == f["type"], (name, cells)
        assert cells[3] == ("是" if f["required"] else "否"), (name, cells)
        assert cells[4] == f["section"], (name, cells)
        assert f["description"] in cells[7], (name, cells)
    assert "minLength=2" in rows["title"] and "maxLength=60" in rows["title"]
    assert "pattern=`^[a-z][a-z0-9-]{2,31}$`" in rows["slug"] and "minLength=3" in rows["slug"] and "maxLength=32" in rows["slug"]
    assert "enum='draft' / 'review' / 'final'" in rows["status"] and '"draft"' in rows["status"]
    assert "minimum=1" in rows["priority"] and "maximum=5" in rows["priority"] and "| 3 |" in rows["priority"]
    assert "minimum=1" in rows["priority"] and "maximum=5" in rows["priority"] and "| 3 |" in rows["priority"]
    assert "maxLength=200" in rows["summary"] and "| — |" in rows["summary"]
    assert "| false |" in rows["pinned"]
    assert "## 表单分组" in text
    for sec in model["sections"]:
        assert "- **" + sec["name"] + "**: " + ", ".join("`" + n + "`" for n in sec["field_names"]) in lines
    # 机器可读约束 JSON 区：与 schema 一致
    marker_line = "## 约束（机器可读）"
    idx = lines.index(marker_line)
    fence_start = lines.index("```json", idx)
    fence_end = lines.index("```", fence_start + 1)
    machine = json.loads("\n".join(lines[fence_start + 1:fence_end]))
    assert list(machine) == EXPECTED_FIELD_ORDER
    for name, f in by.items():
        assert machine[name] == {"type": f["type"], "required": f["required"], "section": f["section"],
                                 "widget": f["widget"], "constraints": f["constraints"]}, name
    # 示例：与 source examples 逐值一致，包含全部字段
    ex_idx = lines.index("## 示例")
    ex_start = lines.index("```json", ex_idx)
    ex_end = lines.index("```", ex_start + 1)
    example = json.loads("\n".join(lines[ex_start + 1:ex_end]))
    assert example == src["examples"][0]
    assert set(example) == set(EXPECTED_FIELD_ORDER)
    assert example["title"] in text and example["summary"] in text
    assert "### 示例 1" in text


# ---------------------------------------------------------------- T09
def test_t09_check_readonly_tamper_artifact_drift_marker(tmp_path: Path) -> None:
    proj = _copy_project(tmp_path)
    snap = _tree(proj)
    r = _ok("check", project=proj)
    _validate("nf-schema-gen-report.schema.json", r)
    assert r["schema"] == "nf-schema-gen-check/1" and r["state"] == "current" and r["verified"] is True
    assert r["summary"]["current"] == 4 and r["summary"]["drift"] == 0 and r["summary"]["missing"] == 0 and r["issues"] == []
    assert r["manifest"]["status"] == "current" and r["manifest"]["digest_integrity"] is True
    assert r["manifest"]["manifest_digest"] == loads_strict((GEN / "manifest.json").read_bytes())["manifest_digest"]
    assert r["result_digest"] == sha256_hex(canonical_bytes({k: v for k, v in r.items() if k != "result_digest"}) + NL)
    v = _ok("verify", project=proj)
    _validate("nf-schema-gen-report.schema.json", v)
    assert v["schema"] == "nf-schema-gen-verify/1" and v["state"] == "current" and v["verified"] is True
    assert v["manifest"]["manifest_digest"] == r["manifest"]["manifest_digest"]
    assert _tree(proj) == snap, "check/verify 必须只读零写"
    # 篡改 docs.md 任一字节 → check/verify drift，精确到 artifact/path/mismatch/content/line
    docs = proj / "generated" / "docs.md"
    docs.write_bytes(docs.read_bytes() + b"TAMPER\n")
    env = _rej("NF-SCG-004", "check", project=proj, exit_code=3)
    rep = env["result"]
    _validate("nf-schema-gen-report.schema.json", rep)
    assert rep["state"] == "drift" and rep["verified"] is False
    hits = [i for i in rep["issues"] if i["code"] == "artifact_content_drift" and i["artifact"] == "docs.md"]
    assert len(hits) == 1, rep["issues"]
    hit = hits[0]
    assert hit["kind"] == "drift" and hit["path"] == "docs.md" and hit["mismatch"] == "content"
    assert hit["expected_sha256"] == sha256_hex((GEN / "docs.md").read_bytes())
    assert hit["actual_sha256"] == sha256_hex(docs.read_bytes()) and isinstance(hit["line"], int) and hit["line"] >= 1
    assert {a["path"]: a["status"] for a in rep["artifacts"]} == {"types.py": "current", "validator.py": "current",
                                                                  "form.json": "current", "docs.md": "drift"}
    assert rep["summary"]["current"] == 3 and rep["summary"]["drift"] == 1 and rep["summary"]["missing"] == 0
    assert docs.read_bytes().endswith(b"TAMPER\n"), "check 不得修复/回滚"
    vrep = _rej("NF-SCG-003", "verify", project=proj, exit_code=3)["result"]
    assert vrep["state"] == "invalid" and any(i["code"] == "artifact_sha256_mismatch" and i["artifact"] == "docs.md" for i in vrep["issues"])
    docs.write_bytes((GEN / "docs.md").read_bytes())
    assert _ok("check", project=proj)["state"] == "current"
    # 改 types.py 的 marker digest → invalid（NF-SCG-003），issue 指向 types.py mismatch=marker
    types = proj / "generated" / "types.py"
    orig = types.read_bytes()
    types.write_bytes(orig.replace(b"GENERATED from digest " + (_source_digest().encode()), b"GENERATED from digest " + b"0" * 64))
    env = _rej("NF-SCG-003", "verify", project=proj, exit_code=3)
    rep = env["result"]
    _validate("nf-schema-gen-report.schema.json", rep)
    assert rep["state"] == "invalid" and rep["verified"] is False
    mh = [i for i in rep["issues"] if i["artifact"] == "types.py" and i["mismatch"] == "marker"]
    assert mh and mh[0]["kind"] == "invalid" and mh[0]["code"] == "marker_digest_mismatch", rep["issues"]
    assert any(i["code"] == "artifact_sha256_mismatch" and i["artifact"] == "types.py" for i in rep["issues"])
    # check 是纯重算对比器：篡改生成物同样报 drift 004（verify 才做完整性分类 invalid 003）
    cdrift = _rej("NF-SCG-004", "check", project=proj)["result"]
    assert cdrift["state"] == "drift" and cdrift["summary"]["invalid_issues"] == 0
    assert any(i["code"] == "artifact_content_drift" and i["artifact"] == "types.py" for i in cdrift["issues"])
    types.write_bytes(orig)
    assert _ok("verify", project=proj)["state"] == "current"
    # 删掉 docs 首行 marker → marker_missing invalid
    docs.write_bytes(b"\n".join(docs.read_bytes().split(b"\n")[1:]))
    env = _rej("NF-SCG-003", "verify", project=proj)
    rep = env["result"]
    assert any(i["artifact"] == "docs.md" and i["code"] == "marker_missing" and i["mismatch"] == "marker" for i in rep["issues"])
    docs.write_bytes((GEN / "docs.md").read_bytes())
    assert _ok("verify", project=proj)["state"] == "current"


def _source_digest() -> str:
    return sha256_hex(canonical_bytes(_source()) + NL)


# ---------------------------------------------------------------- T10
def test_t10_source_changed_drift_then_regen_all_four(tmp_path: Path) -> None:
    proj = _copy_project(tmp_path)
    src = _source()
    src["properties"]["owner"] = {"type": "string", "title": "负责人", "description": "发布负责人。",
                                  "minLength": 1, "maxLength": 40,
                                  "x-form": {"widget": "text", "section": "责任信息", "order": 70}}
    src["required"].append("owner")
    src["examples"][0]["owner"] = "alice"
    _write_canonical(proj / "schema.json", src)
    # 仅改 source 未 regen → check 失败 drift，四件全部命中，且给具体 artifact/path/mismatch/line
    env = _rej("NF-SCG-004", "check", project=proj, exit_code=3)
    rep = env["result"]
    _validate("nf-schema-gen-report.schema.json", rep)
    assert rep["state"] == "drift" and rep["verified"] is False
    drift = [i for i in rep["issues"] if i["code"] == "artifact_content_drift"]
    assert {i["artifact"] for i in drift} == set(ARTIFACT_NAMES), drift
    for i in drift:
        assert i["kind"] == "drift" and i["mismatch"] == "content" and i["path"] == i["artifact"]
        assert isinstance(i["line"], int) and i["line"] >= 1 and i["expected_sha256"] != i["actual_sha256"]
    assert {a["path"]: a["status"] for a in rep["artifacts"]} == {n: "drift" for n in ARTIFACT_NAMES}
    assert rep["summary"]["current"] == 0 and rep["summary"]["drift"] == 4
    codes = {i["code"] for i in rep["issues"]}
    assert "source_changed" in codes and "manifest_content_drift" in codes, codes
    assert rep["manifest"]["status"] == "drift"
    # verify 报 stale/drift，不是 marker 篡改 invalid（marker 按 manifest 记录的旧 digest 校验）
    vrep = _rej("NF-SCG-004", "verify", project=proj, exit_code=3)["result"]
    _validate("nf-schema-gen-report.schema.json", vrep)
    assert vrep["state"] == "drift" and vrep["summary"]["invalid_issues"] == 0
    assert not any(i["mismatch"] == "marker" for i in vrep["issues"])
    # dry-run 不写；--write 重写四件 + manifest，全部同步
    tree_before = _tree(proj)
    dry = _ok("generate", project=proj)
    assert dry["dry_run"] is True and dry["changed"] is True and dry["written"] == []
    assert [a["status"] for a in dry["artifacts"]] == ["changed"] * 4 and dry["manifest"]["changed"] is True
    assert _tree(proj) == tree_before, "dry-run 零写"
    r = _ok("generate", "--write", project=proj)
    assert r["changed"] is True and r["written"] == ARTIFACT_NAMES + ["manifest.json"]
    assert [a["status"] for a in r["artifacts"]] == ["changed"] * 4
    assert _ok("check", project=proj)["state"] == "current"
    assert _ok("verify", project=proj)["state"] == "current"
    # 四件均反映 owner：types required；validator required+accept；form 字段与 section；docs 字段/约束
    gen = proj / "generated"
    tmod = _load_module(gen / "types.py", "nf_v781_t10_types")
    assert "owner" in tmod.ReleaseNote.__required_keys__ and tmod.REQUIRED_FIELDS[-1] == "owner"
    assert tmod.FIELD_ORDER[-1] == "owner"
    vmod = _load_module(gen / "validator.py", "nf_v781_t10_validator")
    old = copy.deepcopy(_source()["examples"][0])
    assert any(e["path"] == "/owner" and e["keyword"] == "required" for e in vmod.validate(old))
    assert vmod.validate(src["examples"][0]) == []
    short = copy.deepcopy(src["examples"][0])
    short["owner"] = ""
    assert any(e["path"] == "/owner" and e["keyword"] == "minLength" for e in vmod.validate(short))
    form = loads_strict((gen / "form.json").read_bytes())
    _validate("nf-schema-gen-form.schema.json", form)
    assert [f["name"] for f in form["fields"]][-1] == "owner" and form["field_count"] == 7
    of = form["fields"][-1]
    assert of["label"] == "负责人" and of["widget"] == "text" and of["required"] is True and of["section"] == "责任信息"
    assert of["constraints"] == {"minLength": 1, "maxLength": 40} and of["order"] == 6
    assert form["sections"][-1] == {"name": "责任信息", "field_names": ["owner"]}
    assert "owner" in form["required"]
    docs = (gen / "docs.md").read_text(encoding="utf-8")
    assert "| `owner` | 负责人 | string | 是 | 责任信息 |" in docs
    assert "minLength=1" in docs and "maxLength=40" in docs and "责任信息" in docs
    assert '"owner": "alice"' in docs
    # source 字节在 generate 前后不变
    assert (proj / "schema.json").read_bytes() == canonical_bytes(src) + NL


# ---------------------------------------------------------------- T11
def test_t11_constraint_label_order_enum_required_regen_and_reproducible(tmp_path: Path) -> None:
    proj = _copy_project(tmp_path)
    old = {n: (GEN / n).read_bytes() for n in ARTIFACT_NAMES}
    src = _source()
    props = src["properties"]
    props["title"]["minLength"] = 4
    props["title"]["maxLength"] = 40
    props["title"]["title"] = "文章标题"
    props["title"]["x-form"]["section"] = "头部"
    props["title"]["x-form"]["order"] = 35
    props["status"]["enum"] = ["draft", "final"]
    props["status"]["x-form"]["options"] = [{"value": "draft", "label": "草稿"}, {"value": "final", "label": "发布"}]
    props["summary"]["x-form"]["label"] = "内容摘要"
    props["summary"]["x-form"]["widget"] = "text"
    del props["pinned"]
    src["required"] = ["title", "slug", "status", "summary"]
    src["examples"] = [{"title": "星桥 3.0 正式版发布", "slug": "xingqiao-3-0", "status": "final",
                        "priority": 1, "summary": "检索更快，协作更稳，离线可用。"}]
    _write_canonical(proj / "schema.json", src)
    rep = _rej("NF-SCG-004", "check", project=proj)["result"]
    assert rep["state"] == "drift" and {i["artifact"] for i in rep["issues"] if i["code"] == "artifact_content_drift"} == set(ARTIFACT_NAMES)
    r = _ok("generate", "--write", project=proj)
    assert r["changed"] is True and r["written"] == ARTIFACT_NAMES + ["manifest.json"]
    assert _ok("check", project=proj)["state"] == "current"
    gen = proj / "generated"
    new = {n: (gen / n).read_bytes() for n in ARTIFACT_NAMES}
    for n in ARTIFACT_NAMES:
        assert new[n] != old[n], "改 schema 后每件必须更新: " + n
    tsrc = new["types.py"].decode("utf-8")
    assert "pinned" not in tsrc and "review" not in tsrc and "Literal['draft', 'final']" in tsrc
    assert "summary: Required[str]" in tsrc
    tmod = _load_module(gen / "types.py", "nf_v781_t11_types")
    assert tmod.ReleaseNote.__required_keys__ == frozenset({"title", "slug", "status", "summary"})
    assert tmod.ReleaseNote.__optional_keys__ == frozenset({"priority"})
    assert tmod.FIELD_ORDER == ("slug", "status", "title", "priority", "summary")
    form = loads_strict((gen / "form.json").read_bytes())
    _validate("nf-schema-gen-form.schema.json", form)
    assert [f["name"] for f in form["fields"]] == ["slug", "status", "title", "priority", "summary"], "order 变化驱动顺序"
    by = {f["name"]: f for f in form["fields"]}
    assert by["title"]["label"] == "文章标题" and by["title"]["section"] == "头部" and by["title"]["order"] == 2
    assert by["title"]["constraints"] == {"minLength": 4, "maxLength": 40}
    assert by["summary"]["label"] == "内容摘要" and by["summary"]["widget"] == "text" and by["summary"]["required"] is True
    assert by["status"]["options"] == [{"value": "draft", "label": "草稿"}, {"value": "final", "label": "发布"}]
    assert by["status"]["constraints"] == {"enum": ["draft", "final"]}
    assert "pinned" not in by and form["field_count"] == 5
    assert form["sections"] == [{"name": "基本信息", "field_names": ["slug", "status"]},
                                {"name": "头部", "field_names": ["title"]},
                                {"name": "内容设置", "field_names": ["priority", "summary"]}]
    docs = new["docs.md"].decode("utf-8")
    assert "文章标题" in docs and "内容摘要" in docs and "头部" in docs
    assert "minLength=4" in docs and "maxLength=40" in docs and "enum='draft' / 'final'" in docs
    assert "`pinned`" not in docs and "review" not in docs
    rows = [line.split("`")[1] for line in docs.splitlines() if line.startswith("| `") and "` |" in line]
    assert rows == ["slug", "status", "title", "priority", "summary"]
    vmod = _load_module(gen / "validator.py", "nf_v781_t11_validator")
    assert vmod.validate(src["examples"][0]) == []
    bad = copy.deepcopy(src["examples"][0])
    bad["status"] = "review"
    assert any(e["path"] == "/status" and e["keyword"] == "enum" for e in vmod.validate(bad))
    bad = copy.deepcopy(src["examples"][0])
    bad["title"] = "短名"
    assert any(e["path"] == "/title" and e["keyword"] == "minLength" for e in vmod.validate(bad))
    bad = copy.deepcopy(src["examples"][0])
    bad["pinned"] = True
    assert any(e["path"] == "/pinned" and e["keyword"] == "additionalProperties" for e in vmod.validate(bad))
    bad = copy.deepcopy(src["examples"][0])
    bad.pop("summary")
    assert any(e["path"] == "/summary" and e["keyword"] == "required" for e in vmod.validate(bad))
    # 幂等 + 删目录后从源重建逐字节一致（无陈旧残余）
    r2 = _ok("generate", "--write", project=proj)
    assert r2["already"] is True and r2["written"] == [] and r2["changed"] is False
    shutil.rmtree(gen)
    r3 = _ok("generate", "--write", project=proj)
    assert r3["changed"] is True and r3["written"] == ARTIFACT_NAMES + ["manifest.json"]
    for n in ARTIFACT_NAMES + ["manifest.json"]:
        if n in new:
            assert (gen / n).read_bytes() == new[n], n
    assert _ok("check", project=proj)["state"] == "current"
    assert _ok("verify", project=proj)["state"] == "current"


# ---------------------------------------------------------------- T12
def test_t12_tamper_matrix_missing_extra_resign_stale_expect_digest(tmp_path: Path) -> None:
    def fresh(name: str) -> Path:
        return _copy_project(tmp_path, name)

    # a) 改生成物内容 → invalid 003（manifest sha256 不符 + marker/内容问题）
    p = fresh("t_content")
    f = p / "generated" / "types.py"
    f.write_bytes(f.read_bytes() + b"# tamper\n")
    env = _rej("NF-SCG-003", "verify", project=p, exit_code=3)
    rep = env["result"]
    _validate("nf-schema-gen-report.schema.json", rep)
    assert rep["state"] == "invalid"
    assert any(i["artifact"] == "types.py" and i["mismatch"] == "sha256" and i["code"] == "artifact_sha256_mismatch" for i in rep["issues"])
    assert any(i["artifact"] == "types.py" and i["code"] == "artifact_content_drift" for i in rep["issues"])
    assert f.read_bytes().endswith(b"# tamper\n"), "verify 不修复"
    # b) 改 marker digest 仅一处
    p = fresh("t_marker")
    f = p / "generated" / "docs.md"
    orig = f.read_bytes()
    digest6 = _source_digest()
    f.write_bytes(orig.replace(digest6.encode(), b"a" * 64, 1))
    rep = _rej("NF-SCG-003", "verify", project=p)["result"]
    assert any(i["artifact"] == "docs.md" and i["mismatch"] == "marker" and i["code"] == "marker_digest_mismatch" for i in rep["issues"])
    # c) marker 整体删除
    p = fresh("t_marker_missing")
    f = p / "generated" / "validator.py"
    f.write_bytes(b"\n".join(f.read_bytes().split(b"\n")[1:]))
    rep = _rej("NF-SCG-003", "verify", project=p)["result"]
    assert any(i["artifact"] == "validator.py" and i["mismatch"] == "marker" and i["code"] == "marker_missing" for i in rep["issues"])
    # d) 改 manifest_digest → invalid 003
    p = fresh("t_manifest_digest")
    mp = p / "generated" / "manifest.json"
    mobj = loads_strict(mp.read_bytes())
    mobj["manifest_digest"] = "0" * 64
    _write_canonical(mp, mobj)
    rep = _rej("NF-SCG-003", "verify", project=p)["result"]
    assert any(i["code"] == "manifest_digest_mismatch" and i["artifact"] == "manifest.json" for i in rep["issues"])
    # e) 改 manifest 中 docs sha256 并重签 manifest_digest → invalid artifact_sha256_mismatch
    p = fresh("t_manifest_sha")
    mp = p / "generated" / "manifest.json"
    mobj = loads_strict(mp.read_bytes())
    mobj["artifacts"][3]["sha256"] = "1" * 64
    mobj["manifest_digest"] = sha256_hex(canonical_bytes({k: v for k, v in mobj.items() if k != "manifest_digest"}) + NL)
    _write_canonical(mp, mobj)
    rep = _rej("NF-SCG-003", "verify", project=p)["result"]
    assert any(i["code"] == "artifact_sha256_mismatch" and i["artifact"] == "docs.md" and i["mismatch"] == "sha256" for i in rep["issues"])
    # f) manifest 多余/缺失 artifact 条目（重签 manifest_digest，隔离 artifacts 校验）
    p = fresh("t_manifest_arts")
    mp = p / "generated" / "manifest.json"
    mobj = loads_strict(mp.read_bytes())
    mobj["artifacts"] = mobj["artifacts"][:3]
    mobj["manifest_digest"] = sha256_hex(canonical_bytes({k: v for k, v in mobj.items() if k != "manifest_digest"}) + NL)
    _write_canonical(mp, mobj)
    rep = _rej("NF-SCG-003", "verify", project=p)["result"]
    assert any(i["code"] == "manifest_artifacts_mismatch" and i["artifact"] == "manifest.json" for i in rep["issues"])
    p = fresh("t_manifest_extra_entry")
    mp = p / "generated" / "manifest.json"
    mobj = loads_strict(mp.read_bytes())
    mobj["artifacts"].append({"kind": "docs", "path": "extra.md", "sha256": "2" * 64, "bytes": 1})
    mobj["manifest_digest"] = sha256_hex(canonical_bytes({k: v for k, v in mobj.items() if k != "manifest_digest"}) + NL)
    _write_canonical(mp, mobj)
    rep = _rej("NF-SCG-003", "verify", project=p)["result"]
    assert any(i["code"] == "manifest_artifacts_mismatch" for i in rep["issues"])
    # g) manifest 非 JSON → invalid
    p = fresh("t_manifest_badjson")
    mp = p / "generated" / "manifest.json"
    mp.write_bytes(b"{bad json\n")
    rep = _rej("NF-SCG-003", "verify", project=p)["result"]
    assert any(i["code"] == "manifest_json_invalid" for i in rep["issues"])
    # h) 缺生成物 → drift 004 artifact_missing
    p = fresh("t_missing_artifact")
    (p / "generated" / "form.json").unlink()
    env = _rej("NF-SCG-004", "verify", project=p, exit_code=3)
    rep = env["result"]
    _validate("nf-schema-gen-report.schema.json", rep)
    assert rep["state"] == "drift"
    assert any(i["code"] == "artifact_missing" and i["artifact"] == "form.json" and i["mismatch"] == "missing" for i in rep["issues"])
    assert next(a for a in rep["artifacts"] if a["path"] == "form.json")["status"] == "missing"
    assert not (p / "generated" / "form.json").exists(), "verify 不得补齐缺失文件"
    # i) 缺 manifest → drift 004 manifest_missing
    p = fresh("t_missing_manifest")
    (p / "generated" / "manifest.json").unlink()
    rep = _rej("NF-SCG-004", "verify", project=p)["result"]
    assert any(i["code"] == "manifest_missing" and i["artifact"] == "manifest.json" for i in rep["issues"])
    assert rep["manifest"]["status"] == "missing"
    # j) 额外文件 → drift 004 extra_artifact
    p = fresh("t_extra")
    (p / "generated" / "extra.txt").write_bytes(b"extra\n")
    rep = _rej("NF-SCG-004", "verify", project=p)["result"]
    assert any(i["code"] == "extra_artifact" and i["artifact"] == "extra.txt" and i["mismatch"] == "extra" for i in rep["issues"])
    assert rep["extra_files"] == ["extra.txt"] and rep["summary"]["extra"] == 1
    # k) 重签篡改：改 docs 并同步 manifest sha/bytes/manifest_digest → 仍被重算发现（drift 004）
    p = fresh("t_resign")
    dp = p / "generated" / "docs.md"
    data = dp.read_bytes() + b"RESIGNED\n"
    dp.write_bytes(data)
    mp = p / "generated" / "manifest.json"
    mobj = loads_strict(mp.read_bytes())
    mobj["artifacts"][3]["sha256"] = sha256_hex(data)
    mobj["artifacts"][3]["bytes"] = len(data)
    mobj["manifest_digest"] = sha256_hex(canonical_bytes({k: v for k, v in mobj.items() if k != "manifest_digest"}) + NL)
    _write_canonical(mp, mobj)
    env = _rej("NF-SCG-004", "verify", project=p, exit_code=3)
    rep = env["result"]
    assert rep["state"] == "drift" and rep["summary"]["invalid_issues"] == 0
    assert any(i["code"] == "artifact_content_drift" and i["artifact"] == "docs.md" for i in rep["issues"])
    assert _rej("NF-SCG-004", "check", project=p)["result"]["state"] == "drift"
    # l) 校验 --expect-digest：正确通过；错误/非法 token 拒绝
    p = fresh("t_expect")
    cur = _ok("verify", project=p)
    md = cur["manifest"]["manifest_digest"]
    assert _ok("verify", "--expect-digest", md, project=p)["state"] == "current"
    rep = _rej("NF-SCG-004", "verify", "--expect-digest", "0" * 64, project=p)["result"]
    assert rep["state"] == "drift" and any(i["code"] == "expected_digest_mismatch" and i["path"] == "manifest_digest" for i in rep["issues"])
    env = _rej("NF-SCG-001", "verify", "--expect-digest", "xyz", project=p, exit_code=2)
    assert env["error"]["message"] and env["error"]["fix"]
    # m) source 改成非法 JSON/schema → 001 零写；恢复后可校验
    p = fresh("t_bad_source")
    sp = p / "schema.json"
    orig_src = sp.read_bytes()
    snap = _tree(p)
    sp.write_bytes(b"{not json\n")
    _rej("NF-SCG-001", "verify", project=p, exit_code=2)
    _rej("NF-SCG-001", "check", project=p, exit_code=2)
    _rej("NF-SCG-001", "generate", "--write", project=p, exit_code=2)
    after = _tree(p)
    after["schema.json"] = orig_src
    assert after == snap, "非法 source 的 check/verify/generate 必须零写"
    sp.write_bytes(orig_src)
    assert _ok("verify", project=p)["state"] == "current"
    # source 合法变化未 regen → 004 stale
    src = _source()
    src["title"] = "发布说明表单（改名）"
    _write_canonical(sp, src)
    assert _rej("NF-SCG-004", "verify", project=p)["result"]["state"] == "drift"


# ---------------------------------------------------------------- T13
def test_t13_cli_init_show_validate_human_readonly_errors(tmp_path: Path) -> None:
    proj = tmp_path / "demo"
    r = _ok("init", "demo-form", "--title", "演示表单", project=proj)
    assert r["schema"] == "nf-schema-gen-init/1" and r["action"] == "init" and r["changed"] is True
    assert r["written"] == ["schema.json"] and r["id"] == "nf-generated:demo-form" and r["title"] == "演示表单"
    assert r["version"] == "0.1.0" and r["source_sha256"] == r["source_digest"]
    assert sorted(p.name for p in proj.iterdir()) == ["schema.json"] and not (proj / "generated").exists()
    raw = (proj / "schema.json").read_bytes()
    assert not raw.startswith(BOM) and b"\r" not in raw and raw.endswith(NL)
    init_src = loads_strict(raw)
    assert init_src["$id"] == "nf-generated:demo-form" and init_src["required"] == ["name"]
    _validate("nf-declarative-schema-source.schema.json", init_src)
    assert r["source_digest"] == sha256_hex(canonical_bytes(init_src) + NL)
    env = _rej("NF-SCG-001", "init", "demo-form", project=proj, exit_code=2)
    assert (proj / "schema.json").read_bytes() == raw
    _rej("NF-SCG-001", "init", "Bad Name", project=tmp_path / "badinit")
    assert not (tmp_path / "badinit").exists()
    # init 后 show=ungenerated；generate dry-run 不建目录；--write 后可 show/check/verify
    show0 = _ok("show", project=proj)
    _validate("nf-schema-gen-show.schema.json", show0)
    assert show0["state"] == "ungenerated" and [f["name"] for f in show0["fields"]] == ["name"]
    assert show0["generated"]["present"] is False and show0["generated"]["artifact_status"] == {n: "missing" for n in ARTIFACT_NAMES}
    dry = _ok("generate", project=proj)
    assert dry["dry_run"] is True and not (proj / "generated").exists()
    _ok("generate", "--write", project=proj)
    assert _ok("check", project=proj)["state"] == "current"
    assert _ok("verify", project=proj)["state"] == "current"
    snap = _tree(proj)
    show1 = _ok("show", project=proj)
    _validate("nf-schema-gen-show.schema.json", show1)
    assert show1["state"] == "current" and show1["generated"]["present"] is True
    assert [f["label"] for f in show1["fields"]] == ["名称"] and show1["fields"][0]["required"] is True
    assert show1["show_digest"] == sha256_hex(canonical_bytes({k: v for k, v in show1.items() if k != "show_digest"}) + NL)
    assert _tree(proj) == snap, "show 必须只读"
    # 合法改 title → show state=stale exit0 + issues；check 004；regen 后 current
    init_src["title"] = "演示表单 v2"
    _write_canonical(proj / "schema.json", init_src)
    show2 = _ok("show", project=proj)
    _validate("nf-schema-gen-show.schema.json", show2)
    assert show2["state"] == "stale" and show2["issues"] and show2["title"] == "演示表单 v2"
    _rej("NF-SCG-004", "check", project=proj)
    _ok("generate", "--write", project=proj)
    assert _ok("show", project=proj)["state"] == "current"
    # validate 合法/非法/坏数据/缺数据
    good = tmp_path / "good.json"
    good.write_bytes('{"name": "示例"}\n'.encode("utf-8"))
    vr = _ok("validate", "--data", str(good), project=proj)
    _validate("nf-schema-gen-validate.schema.json", vr)
    assert vr["schema"] == "nf-schema-gen-validate/1" and vr["valid"] is True and vr["error_count"] == 0 and vr["errors"] == []
    assert vr["source_digest"] == show2["source"]["digest"]
    assert vr["result_digest"] == sha256_hex(canonical_bytes({k: v for k, v in vr.items() if k != "result_digest"}) + NL)
    bad = tmp_path / "bad.json"
    bad.write_bytes(b'{"name": 123, "extra": true}\n')
    env = _rej("NF-SCG-005", "validate", "--data", str(bad), project=proj, exit_code=1)
    vbad = env["result"]
    _validate("nf-schema-gen-validate.schema.json", vbad)
    assert vbad["valid"] is False and vbad["error_count"] == 2
    got = {(e["path"], e["keyword"]) for e in vbad["errors"]}
    assert ("/name", "type") in got and ("/extra", "additionalProperties") in got
    _rej("NF-SCG-002", "validate", "--data", str(tmp_path / "nope.json"), project=proj, exit_code=3)
    badjson = tmp_path / "badjson.json"
    badjson.write_bytes(b"{oops\n")
    _rej("NF-SCG-001", "validate", "--data", str(badjson), project=proj, exit_code=2)
    # 缺 source → 002；只读命令不创建目录
    missing = tmp_path / "does-not-exist"
    _rej("NF-SCG-002", "check", project=missing, exit_code=3)
    _rej("NF-SCG-002", "verify", project=missing, exit_code=3)
    _rej("NF-SCG-002", "show", project=missing, exit_code=3)
    _rej("NF-SCG-002", "generate", project=missing, exit_code=3)
    assert not missing.exists()
    # 非法 source（canonical 但 schema 非法）→ 001，带 path
    badproj = tmp_path / "badproj"
    badproj.mkdir()
    badproj.joinpath("schema.json").write_bytes(canonical_bytes({"$schema": sg.SOURCE_SCHEMA_URL}) + NL)
    env = _rej("NF-SCG-001", "check", project=badproj, exit_code=2)
    assert "缺少必填关键字" in env["error"]["message"] and env["error"]["path"]
    # --source / --out 覆盖
    alt = tmp_path / "alt"
    alt.mkdir()
    shutil.copy2(SOURCE, alt / "custom_source.json")
    outdir = alt / "out_generated"
    ra = _ok("generate", "--write", source=alt / "custom_source.json", out=outdir)
    assert ra["source"]["name"] == "custom_source.json"
    assert sorted(p.name for p in outdir.iterdir()) == sorted(ARTIFACT_NAMES + ["manifest.json"])
    assert loads_strict((outdir / "manifest.json").read_bytes())["source_path"] == "custom_source.json"
    ca = _ok("check", source=alt / "custom_source.json", out=outdir)
    assert ca["state"] == "current" and ca["manifest"]["status"] == "current"
    assert not (REPO / "generated").exists(), "默认项目目录不得被误写"


# ---------------------------------------------------------------- T14
def test_t14_subprocess_perf_regression_hygiene_exactly_14(tmp_path: Path) -> None:
    _perf_env = perf_gate.preflight()
    perf_results: list = []
    proj = _copy_project(tmp_path, "sub")
    rv = run_cli("--json", "schema-gen", "verify", "--project", str(proj))
    env = rv.envelope()
    assert env["ok"] is True and env["result"]["state"] == "current"
    _validate("nf-schema-gen-report.schema.json", env["result"])
    rcheck = run_cli("--json", "schema-gen", "check", "--project", str(proj)).envelope()
    assert rcheck["ok"] is True and rcheck["result"]["state"] == "current"
    # human 输出
    hc = run_cli("schema-gen", "check", "--project", str(proj))
    assert hc.returncode == 0 and "schema-gen check: state=current verified=true" in hc.stdout
    assert "types.py status=current" in hc.stdout and "result_digest:" in hc.stdout
    hv = run_cli("schema-gen", "verify", "--project", str(proj))
    assert hv.returncode == 0 and "schema-gen verify: state=current" in hv.stdout
    hs = run_cli("schema-gen", "show", "--project", str(proj))
    assert hs.returncode == 0 and "schema-gen show: nf-generated:release-note" in hs.stdout and "status" in hs.stdout
    hd = run_cli("schema-gen", "generate", "--project", str(proj))
    assert hd.returncode == 0 and "dry_run=true" in hd.stdout and "already=true" in hd.stdout and "written: (none)" in hd.stdout
    good = tmp_path / "good.json"
    good.write_text(json.dumps(_source()["examples"][0], ensure_ascii=False), encoding="utf-8")
    hval = run_cli("schema-gen", "validate", "--data", str(good), "--project", str(proj))
    assert hval.returncode == 0 and "schema-gen validate: valid=true errors=0" in hval.stdout
    # human 错误（drift）：只改 source 未 regen → verify exit 3、stderr NF-SCG-004、stdout 仍有报告
    hsrc = _source()
    hsrc["title"] = "发布说明表单（human drift）"
    _write_canonical(proj / "schema.json", hsrc)
    hbad = run_cli("schema-gen", "verify", "--project", str(proj))
    assert hbad.returncode == 3 and "NF-SCG-004" in hbad.stderr and '"state": "drift"' in hbad.stdout and "docs.md" in hbad.stdout
    # human 篡改生成物 → verify invalid NF-SCG-003 exit 3（fail-closed）
    hsrc = _source()
    _write_canonical(proj / "schema.json", hsrc)
    (proj / "generated" / "docs.md").write_bytes((proj / "generated" / "docs.md").read_bytes() + b"X\n")
    ht = run_cli("schema-gen", "verify", "--project", str(proj))
    assert ht.returncode == 3 and "NF-SCG-003" in ht.stderr and "docs.md" in ht.stdout
    # stdin validate（--data -）
    hstdin = run_cli("--json", "schema-gen", "validate", "--data", "-", "--project", str(proj),
                     stdin=json.dumps(_source()["examples"][0], ensure_ascii=False).encode("utf-8"))
    ein = hstdin.envelope()
    assert ein["ok"] is True and ein["result"]["valid"] is True
    # help/top-level
    help_r = run_cli("schema-gen", "--help")
    assert help_r.returncode == 0
    for sub in SUBCOMMANDS:
        assert sub in help_r.stdout, sub
    top = run_cli("--help")
    assert top.returncode == 0 and "schema-gen" in top.stdout
    # 性能（in-process，宽松阈值；无 sleep/重试）
    p = tmp_path / "perf"
    p.mkdir()
    shutil.copy2(SOURCE, p / "schema.json")
    t0 = time.perf_counter()
    pg = _ok("generate", "--write", project=p)
    d_generate = time.perf_counter() - t0
    t0 = time.perf_counter()
    pc = _ok("check", project=p)
    d_check = time.perf_counter() - t0
    t0 = time.perf_counter()
    pv = _ok("verify", project=p)
    d_verify = time.perf_counter() - t0
    t0 = time.perf_counter()
    ps = _ok("show", project=p)
    d_show = time.perf_counter() - t0
    assert pg["changed"] is True and pc["state"] == "current" and pv["state"] == "current" and ps["state"] == "current"
    perf_results.append(perf_gate.check_samples("v7_81_e2e.d_generate.max", budget_ms=2500.0, metric="max", samples_ms=[(d_generate) * 1000.0], environment=_perf_env))
    perf_results.append(perf_gate.check_samples("v7_81_e2e.d_check.max", budget_ms=1500.0, metric="max", samples_ms=[(d_check) * 1000.0], environment=_perf_env))
    perf_results.append(perf_gate.check_samples("v7_81_e2e.d_verify.max", budget_ms=1500.0, metric="max", samples_ms=[(d_verify) * 1000.0], environment=_perf_env))
    perf_results.append(perf_gate.check_samples("v7_81_e2e.d_show.max", budget_ms=1000.0, metric="max", samples_ms=[(d_show) * 1000.0], environment=_perf_env))
    assert not list(p.rglob("*.tmp")) and not list(p.rglob(".nf-tmp-*")), "无临时文件残留"
    # 旧命令回归（未改语义）
    rr = _run_raw(["--json", "recipe-pack", "list", "--root", str(tmp_path / "rpk_empty")]).envelope()
    assert rr["ok"] is True and rr["result"]["count"] == 0
    amx = _run_raw(["--json", "adapter-matrix", "verify"]).envelope()
    assert amx["ok"] is True and amx["result"]["state"] == "current"
    rvp = _run_raw(["--json", "review-pack", "list", "--root", str(tmp_path / "rvp_empty")]).envelope()
    assert rvp["ok"] is True and rvp["result"]["counts"]["packages"] == 0
    th = _run_raw(["task-thread", "--help"])
    assert th.returncode == 0 and "task-thread" in th.stdout
    assert not (tmp_path / "rpk_empty").exists() and not (tmp_path / "rvp_empty").exists()
    # hygiene：所有新写/修改文本 UTF-8 无 BOM + LF + LF 结尾（未从事后转换）
    new_files = [MODULE, CMD_MODULE, TEST_FILE, CLI_DIR / "nf_app" / "cli.py", CODES_FILE, CLI_DOC, PLAN_DOC]
    new_files += sorted(SCHEMA_ROOT.glob("*.json"))
    new_files += sorted(p for p in FX.rglob("*") if p.is_file())
    assert len(new_files) >= 7 + 7 + 7
    for path in new_files:
        raw = path.read_bytes()
        assert not raw.startswith(BOM), "带 BOM: %s" % path
        assert b"\r" not in raw, "含 CR/CRLF: %s" % path
        assert raw.endswith(NL), "未以 LF 结尾: %s" % path
        raw.decode("utf-8")
        if path.suffix == ".json":
            loads_strict(raw)
    assert not list(GEN.rglob("__pycache__")) and not list(GEN.rglob("*.pyc")), "fixture 生成物目录不应有字节码缓存"
    test_src = TEST_FILE.read_text(encoding="utf-8")
    assert ("time." + "sleep(") not in test_src and ("time" + "out=") not in test_src, "测试不加 sleep/重试/长等待"
    cli_text = CLI_DOC.read_text(encoding="utf-8")
    plan_text = PLAN_DOC.read_text(encoding="utf-8")
    assert "## 143. `nf schema-gen`" in cli_text and "NF-SCG-001..005" in cli_text
    assert "V7-81" in plan_text and "S1" in plan_text and "S5" in plan_text and "task-149" in plan_text
    # 恰好 14 道，名字精确
    names = [n.name for n in ast.parse(TEST_FILE.read_bytes()).body if isinstance(n, ast.FunctionDef) and n.name.startswith("test_")]
    assert names == EXPECTED_TESTS and len(names) == 14 and len(set(names)) == 14
    perf_gate.enforce(perf_results)
