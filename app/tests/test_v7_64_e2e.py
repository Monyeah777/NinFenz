"""V7-64 AI 来源着色（nf-source-coloring/1）e2e（14 道）。

T01 8 份 closed schema/error_codes NF-SCL-001..006/6 子命令+view 别名/CLI docs §126/plan §10/纯 Python AST/恰好 14 道；
T02 fixtures 按最终 LF 磁盘字节摘要/verify/list valid/recording text==文档原文/spans 精确连续覆盖；
T03 四类 kind 都存在且 label/symbol/color/pattern 互异；每 span 有 label/symbol/pattern/aria_label；aria 含可见文字标签；
T04 show --color on：view schema/颜色 style/ANSI/HTML style/legend/view_digest/正文由 segments 精确重建；
T05 show --color off 与 --no-color：无色值/ANSI/内联 style 仍保留正文+文字标签+符号+pattern+aria_label；只读零写；冲突 001；
T06 create 从零生成/幂等 already/同 id 异内容 006/非法输入 001/002 零写/无 temp 残留；
T07 jump 四类都返回真实来源 path/pointer/quote/digest+actor（ai_accepted 含 accepted_by/at）+真实定位节点/行；未知 span 005；
T08 export --with-provenance：HTML/JSON 含可见 span 标签/符号/图例/actor/来源/digest/aria metadata；JSON schema；
T09 export --without-provenance：纯正文与原文逐字节一致；结果无 legend/spans/metadata/html；两模式 text 相等、HTML 正文 span 顺序不丢字；
T10 tamper：改 text/kind/source/quote/quote_digest/label/aria/color/pattern/digest/legend/counts/actor → invalid 003；重签仍被语义检查拒绝；
T11 stale：改来源/改原文/删来源/删原文/来源 pointer 失效 → stale 004；--expect-digest 不符 → stale 004；show/jump/export 拒绝零写；
T12 list/verify all：坏记录进 invalid、来源变化进 stale 不静默跳过；verify_digest/list_digest 复算；缺记录 002/坏 id 001；
T13 真实 CLI：--json 信封/--root 前后位置/view 别名/human 可读（on ANSI、off 无 ANSI 标签仍在）/export stdout 纯正文与 HTML/错误码 exit/fix；
T14 性能 30 show + 30 jump <15s；新文本 LF 无 BOM；fixture 最终字节摘要；无 temp/undefined 落盘；V7-63 回归；恰好 14 道。
"""
from __future__ import annotations

import ast
import contextlib
import copy
import hashlib
import io
import json
import re
import shutil
import sys
import time
from html import unescape
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from conftest import CLI_DIR, FIXTURES, REPO, SCHEMA_DIR

sys.path.insert(0, str(CLI_DIR))
from nf_app import cli as nf_cli  # noqa: E402
from nf_app import collab_edit as ce  # noqa: E402
from nf_app import source_coloring as sc  # noqa: E402
from nf_app.canonical import canonical_bytes, digest, loads_strict, sha256_hex  # noqa: E402
from nf_app.errors import AppError  # noqa: E402
import perf_gate

FX = FIXTURES / "source_coloring"
ROOT_FX = FX / "root"
EX = json.loads((FX / "examples.json").read_text(encoding="utf-8"))
CID = EX["id"]
SCHEMA_ROOT = SCHEMA_DIR / "source_coloring"
CLI_DOC = REPO / "app" / "docs" / "CLI.md"
PLAN_DOC = REPO / ".nf-logs" / "plans" / "2026-12-15_V7-64_AI_PROVENANCE_COLORING_TOP_BENCHMARK.md"
MODULE = CLI_DIR / "nf_app" / "source_coloring.py"
CMD_MODULE = CLI_DIR / "nf_app" / "commands" / "source_coloring_cmd.py"
TEST_FILE = Path(__file__).resolve()
BOM = b"\xef\xbb\xbf"
CODES = {c["code"]: c for c in json.loads((SCHEMA_DIR / "error_codes.json").read_text(encoding="utf-8"))["codes"]}
SCL_CODES = ["NF-SCL-%03d" % i for i in range(1, 7)]
KINDS = ["human_written", "ai_candidate", "ai_accepted", "source_quote"]
COLORS = ["#2563EB", "#B45309", "#047857", "#7C3AED"]
SUBS = ["create", "show", "view", "list", "jump", "export", "verify"]
FORBIDDEN_IMPORT = {"subprocess", "tempfile", "shutil", "zipfile", "socket", "urllib", "requests", "http", "ftplib", "telnetlib", "openai", "anthropic", "ctypes"}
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
    base = ["source-coloring"] if human else ["--json", "source-coloring"]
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
        v = Draft202012Validator(json.loads((SCHEMA_ROOT / sc.SCHEMA_FILES[key]).read_text(encoding="utf-8")))
        VALIDATORS[key] = v
    return v


def _validate(key: str, doc) -> None:
    errs = sorted(_v(key).iter_errors(doc), key=lambda e: list(map(str, e.absolute_path)))
    assert not errs, (key, [(list(e.absolute_path), e.message[:220]) for e in errs[:5]])


def _fresh(tmp_path: Path, name: str = "root") -> Path:
    root = tmp_path / name
    shutil.copytree(ROOT_FX, root)
    return root


def _rec(root: Path) -> dict:
    return loads_strict((root / EX["record"]).read_bytes())


def _rewrite(root: Path, rec: dict) -> None:
    (root / EX["record"]).write_bytes(canonical_bytes(rec))


def _snapshot(root: Path) -> dict:
    out = {}
    for p in sorted(root.rglob("*")):
        if p.is_file():
            out[str(p.relative_to(root))] = hashlib.sha256(p.read_bytes()).hexdigest()
    return out


def _doc_bytes(root: Path | None = None) -> bytes:
    base = root or ROOT_FX
    return (base / "source-coloring-docs" / "brief.md").read_bytes()


def _cli_on_digest(res: dict) -> dict:
    return {k: v for k, v in res.items() if k != "view_digest"}


# --------------------------------------------------------------------------- T01
def test_t01_schema_contract_codes_docs_ast_count() -> None:
    assert set(sc.SCHEMA_FILES) == {"record", "input", "view", "export", "verify", "list", "jump", "create"}
    for key, fname in sc.SCHEMA_FILES.items():
        path = SCHEMA_ROOT / fname
        assert path.is_file(), path
        data = path.read_bytes()
        assert not data.startswith(BOM) and b"\r\n" not in data, fname
        schema = json.loads(data.decode("utf-8"))
        assert schema["$schema"] == "https://json-schema.org/draft/2020-12/schema"
        assert schema["type"] == "object" and schema["additionalProperties"] is False, key
        Draft202012Validator.check_schema(schema)
    for code in SCL_CODES:
        assert code in CODES, code
        row = CODES[code]
        assert row["severity"] == "error" and row["message"] and row["fix"]
        assert row["exit"] == {"NF-SCL-001": 1, "NF-SCL-002": 2, "NF-SCL-003": 3, "NF-SCL-004": 3, "NF-SCL-005": 1, "NF-SCL-006": 1}[code]
    parser = nf_cli.build_parser()
    sub = next(a for a in parser._actions if a.dest == "command").choices["source-coloring"]
    sc_sub = next(a for a in sub._actions if getattr(a, "dest", "") == "source_coloring_cmd")
    for name in SUBS:
        assert name in sc_sub.choices, name
    assert "view" in sc_sub.choices and sc_sub.choices["view"] is sc_sub.choices["show"]
    doc = CLI_DOC.read_text(encoding="utf-8")
    assert "## 126. `nf source-coloring`" in doc
    for token in ["nf-source-coloring/1", "human_written", "ai_candidate", "ai_accepted", "source_quote", "--color on|off", "--no-color", "--with-provenance", "--without-provenance", "jump", "tamper", "stale", "MCP/Studio 如实未做"]:
        assert token in doc[doc.index("## 126. `nf source-coloring`"):], token
    plan = PLAN_DOC.read_text(encoding="utf-8")
    assert "## 10." in plan or "§10" in plan
    for token in ["NF-SCL-001", "NF-SCL-006", "source_coloring.py", "test_v7_64_e2e.py", "未接"]:
        assert token in plan[plan.rfind("## 10."):] or token in plan[plan.rfind("§10"):], token
    for path in (MODULE, CMD_MODULE):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        mods = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                mods.update(a.name.split(".")[0] for a in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                mods.add(node.module.split(".")[0])
        assert not (mods & FORBIDDEN_IMPORT), (path.name, mods & FORBIDDEN_IMPORT)
    fn_names = [n.name for n in ast.parse(TEST_FILE.read_text(encoding="utf-8")).body if isinstance(n, ast.FunctionDef) and n.name.startswith("test_")]
    assert len(fn_names) == 14, fn_names


# --------------------------------------------------------------------------- T02
def test_t02_fixtures_digests_verify_list_and_reconstruction() -> None:
    for rel, want in EX["files"].items():
        p = ROOT_FX / rel
        assert p.is_file(), rel
        data = p.read_bytes()
        assert not data.startswith(BOM) and b"\r\n" not in data, rel
        assert hashlib.sha256(data).hexdigest() == want, rel
    rec = _rec(ROOT_FX)
    _validate("record", rec)
    assert rec["id"] == CID and rec["coloring_digest"] == EX["coloring_digest"] == digest(sc._core(rec))
    assert rec["id"] == "scl_" + rec["coloring_digest"][:16]
    assert rec["text"] == EX["text"] and rec["text_digest"] == sha256_hex(rec["text"].encode("utf-8"))
    assert _doc_bytes() == rec["text"].encode("utf-8")
    cursor = 0
    for sp in rec["spans"]:
        assert sp["start"] == cursor and sp["end"] > sp["start"]
        assert sp["text"] == rec["text"][sp["start"]:sp["end"]]
        cursor = sp["end"]
    assert cursor == len(rec["text"]) and "".join(s["text"] for s in rec["spans"]) == rec["text"]
    assert rec["legend"] == EX["legend"] and rec["counts"] == EX["counts"]
    v = sc.verify(ROOT_FX, CID)
    _validate("verify", v)
    assert v["state"] == "valid" and v["valid"] is True and v["scope"] == "record" and v["target"] == CID
    assert v["verify_digest"] == digest({k: x for k, x in v.items() if k != "verify_digest"})
    va = sc.verify(ROOT_FX)
    _validate("verify", va)
    assert va["state"] == "valid" and va["scope"] == "all" and va["counts"]["records"] == 1
    la = sc.list_colorings(ROOT_FX)
    _validate("list", la)
    assert la["count"] == 1 and la["counts"] == {"valid": 1, "invalid": 0, "stale": 0} and la["invalid"] == [] and la["stale"] == []
    assert la["colorings"][0]["id"] == CID and la["colorings"][0]["valid"] is True and la["colorings"][0]["spans"] == 4
    assert la["list_digest"] == digest({k: x for k, x in la.items() if k != "list_digest"})


# --------------------------------------------------------------------------- T03
def test_t03_four_kinds_distinct_and_accessible_not_color_only() -> None:
    rec = _rec(ROOT_FX)
    legend = rec["legend"]
    assert [e["kind"] for e in legend] == KINDS
    for field in ("label", "symbol", "color", "pattern"):
        vals = [e[field] for e in legend]
        assert len(set(vals)) == 4, (field, vals)
    assert [e["color"] for e in legend] == COLORS
    assert set(e["pattern"] for e in legend) == {"solid", "dashed", "dotted", "double"}
    got_kinds = [s["kind"] for s in rec["spans"]]
    assert set(got_kinds) == set(KINDS) and got_kinds == KINDS
    by_kind = {e["kind"]: e for e in legend}
    for sp in rec["spans"]:
        lg = by_kind[sp["kind"]]
        assert sp["label"] == lg["label"] and sp["label"].strip()
        assert sp["symbol"] == lg["symbol"] and sp["symbol"].strip()
        assert sp["style"]["color"] == lg["color"] and sp["style"]["pattern"] == lg["pattern"]
        assert sp["style"]["pattern"] in {"solid", "dashed", "dotted", "double"}
        aria = sp["style"]["aria_label"]
        assert aria and aria.startswith(sp["label"] + "：") and sp["label"] in aria, aria
        assert sp["symbol"] not in ("", " ")
    # 标签/符号是文字编码，关闭颜色后依然在（非仅颜色）
    off = sc.show(ROOT_FX, CID, color="off")
    for sp in off["segments"]:
        assert sp["label"] and sp["symbol"] and sp["aria_label"] and sp["pattern"]
        assert "color" not in sp["style"]
    assert [s["kind"] for s in off["segments"]] == KINDS


# --------------------------------------------------------------------------- T04
def test_t04_show_color_on_style_ansi_html_and_exact_text() -> None:
    root = ROOT_FX
    on = sc.show(root, CID, color="on")
    _validate("view", on)
    assert on["color_mode"] == "on" and on["uses_color"] is True
    assert on["view_digest"] == digest(_cli_on_digest(on))
    rec = _rec(root)
    assert on["coloring_digest"] == rec["coloring_digest"] and on["text"] == rec["text"]
    assert "".join(s["text"] for s in on["segments"]) == rec["text"]
    for s, r in zip(on["segments"], rec["spans"]):
        assert s["style"].get("color") == r["style"]["color"] == [e["color"] for e in rec["legend"] if e["kind"] == r["kind"]][0]
        assert s["aria_label"] == r["style"]["aria_label"] and s["span_id"] == r["id"]
        assert s["style"]["pattern"] == r["style"]["pattern"] and s["css_class"] == "nf-kind-" + r["kind"]
    assert all("color" in e for e in on["legend"])
    assert [e["kind"] for e in on["legend"]] == KINDS and all(e["label"] and e["symbol"] and e["pattern"] for e in on["legend"])
    assert "\x1b[" in on["rendered_text"]
    for color in COLORS:
        assert color in on["html"] and color in json.dumps(on, ensure_ascii=False)
    assert 'style="color:#' in on["html"] and "aria-label=" in on["html"] and "nf-legend" in on["html"]
    for sp in rec["spans"]:
        assert sp["label"] in on["annotated_text"] and sp["symbol"] in on["annotated_text"]
    assert on["annotated_text"] != on["rendered_text"]


# --------------------------------------------------------------------------- T05
def test_t05_toggle_off_no_color_keeps_labels_readonly() -> None:
    root = ROOT_FX
    before = _snapshot(root)
    on = sc.show(root, CID, color="on")
    off = sc.show(root, CID, color="off")
    off2 = sc.show(root, CID, no_color=True)
    off3 = sc.show(root, CID, color="off", no_color=True)
    on2 = sc.show(root, CID)
    assert off == off2 == off3 and on == on2
    _validate("view", off)
    assert off["color_mode"] == "off" and off["uses_color"] is False
    raw = json.dumps(off, ensure_ascii=False)
    for color in COLORS + ["#000000", "rgb(", "\x1b["]:
        assert color not in raw, color
    assert "style=" not in off["html"] and "color:" not in off["html"]
    assert "\x1b[" not in off["rendered_text"] and off["rendered_text"] == off["annotated_text"]
    assert off["text"] == on["text"] == _doc_bytes().decode("utf-8")
    assert "".join(s["text"] for s in off["segments"]) == off["text"]
    assert [s["text"] for s in off["segments"]] == [s["text"] for s in on["segments"]]
    for s, so in zip(off["segments"], on["segments"]):
        assert "color" not in s["style"] and all(k in s["style"] for k in ("pattern", "aria_label"))
        assert s["label"] == so["label"] and s["symbol"] == so["symbol"] and s["pattern"] == so["pattern"] and s["aria_label"] == so["aria_label"]
        assert s["label"] and s["symbol"] and s["aria_label"]
    for e in off["legend"]:
        assert "color" not in e and e["label"] and e["symbol"] and e["pattern"]
    # off HTML 仍有可见标签与符号
    for sp in _rec(root)["spans"]:
        assert sp["label"] in off["html"] and sp["symbol"] in off["html"]
        assert sp["label"] in off["annotated_text"] and sp["symbol"] in off["annotated_text"]
    assert _snapshot(root) == before, "show 开关必须只读零写"
    _raises("NF-SCL-001", lambda: sc.show(root, CID, color="on", no_color=True))
    assert _snapshot(root) == before
    r = _err(_cli(root, "show", CID, "--color", "on", "--no-color"), "NF-SCL-001")
    assert r["result"] is None
    assert _snapshot(root) == before


# --------------------------------------------------------------------------- T06
def test_t06_create_from_scratch_idempotent_conflict_invalid_zero_write(tmp_path: Path) -> None:
    root = tmp_path / "root"
    shutil.copytree(ROOT_FX, root)
    (root / EX["record"]).unlink()
    shutil.rmtree(root / "source-colorings", ignore_errors=True)
    assert not (root / "source-colorings").exists()
    res = sc.create(root, input=EX["input"])
    _validate("create", res)
    assert res["action"] == "created" and res["already"] is False and res["id"] == CID
    assert res["result_digest"] == digest({k: v for k, v in res.items() if k != "result_digest"})
    rec_bytes = (root / EX["record"]).read_bytes()
    assert rec_bytes == (ROOT_FX / EX["record"]).read_bytes()
    assert rec_bytes == canonical_bytes(res["record"])
    assert not any(p.name.startswith(".nf-tmp-") for p in (root / "source-colorings").iterdir())
    res2 = sc.create(root, input=EX["input"])
    _validate("create", res2)
    assert res2["action"] == "already" and res2["already"] is True and res2["id"] == CID
    assert (root / EX["record"]).read_bytes() == rec_bytes
    # 同 id 异内容/损坏 → 006 零写
    (root / EX["record"]).write_bytes(b"{}\n")
    bad_before = (root / EX["record"]).read_bytes()
    _raises("NF-SCL-006", lambda: sc.create(root, input=EX["input"]))
    assert (root / EX["record"]).read_bytes() == bad_before
    (root / EX["record"]).unlink()
    # 非法输入（都不得留下记录）
    plan_path = root / EX["input"]
    good_plan = json.loads(plan_path.read_text(encoding="utf-8"))
    def bad(mut) -> None:
        plan = copy.deepcopy(good_plan)
        mut(plan)
        plan_path.write_bytes((json.dumps(plan, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
        with pytest.raises(AppError) as ei:
            sc.create(root, input=EX["input"])
        assert ei.value.code in ("NF-SCL-001", "NF-SCL-002"), ei.value.code
        assert not (root / EX["record"]).exists()
    bad(lambda p: p["spans"].pop(3))  # 未覆盖全文 / 缺 source_quote
    plan_path.write_bytes((json.dumps(good_plan, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
    bad(lambda p: p["spans"][0].update(start=1))  # 空隙
    bad(lambda p: p["spans"][1].update(actor={"kind": "human", "id": "human:alice"}))  # kind/actor 错配
    bad(lambda p: p["spans"][2].pop("accepted_by"))  # ai_accepted 缺人类接受者
    bad(lambda p: p["spans"][0]["source"].update(pointer="/lines/99"))  # 来源定位失败
    bad(lambda p: p.update(document="source-coloring-docs/missing.md"))
    plan_path.write_bytes((json.dumps(good_plan, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
    # 缺输入文件是 002
    with pytest.raises(AppError) as ei2:
        sc.create(root, input="source-coloring-inputs/nope.json")
    assert ei2.value.code == "NF-SCL-002"
    # 源/文档缺失 → 002 零写
    (root / "source-coloring-sources" / "release-guide.md").unlink()
    with pytest.raises(AppError) as ei3:
        sc.create(root, input=EX["input"])
    assert ei3.value.code == "NF-SCL-002" and not (root / EX["record"]).exists()


# --------------------------------------------------------------------------- T07
def test_t07_jump_all_four_kinds_real_source_actor_and_unknown(tmp_path: Path) -> None:
    root = _fresh(tmp_path)
    rec = _rec(root)
    seen = set()
    for sp in rec["spans"]:
        j = sc.jump(root, CID, sp["id"])
        _validate("jump", j)
        assert j["jump_digest"] == digest({k: v for k, v in j.items() if k != "jump_digest"})
        assert j["span_id"] == sp["id"] and j["kind"] == sp["kind"] and j["text"] == sp["text"] and j["start"] == sp["start"] and j["end"] == sp["end"]
        assert j["label"] == sp["label"] and j["symbol"] == sp["symbol"] and j["source"] == sp["source"]
        src = j["source"]
        assert set(src) == {"path", "pointer", "quote", "digest"}
        assert src["quote"] == sp["text"] and j["quote_digest"] == sp["quote_digest"] == sha256_hex(src["quote"].encode("utf-8"))
        raw = (root / src["path"]).read_bytes()
        assert sha256_hex(raw) == src["digest"], "jump 返回真实来源文件摘要"
        located = j["located"]
        assert located["path"] == src["path"] and located["pointer"] == src["pointer"]
        assert raw.decode("utf-8").split("\n")[int(src["pointer"].split("/")[-1])] == located["node"]
        assert located["node"][located["quote_offset"]: located["quote_offset"] + len(src["quote"])] == src["quote"]
        assert j["actor"] == sp["actor"] and j["trace"]["actor"] == sp["actor"] and j["trace"]["source"] == src
        assert j["trace"]["kind"] == sp["kind"] and j["trace"]["quote_digest"] == sp["quote_digest"]
        assert j["source_status"] == "ok" and j["coloring_id"] == CID and j["doc_id"] == rec["doc_id"]
        if sp["kind"] == "human_written":
            assert j["actor"]["kind"] == "human" and j["actor"]["id"] == "human:alice" and "accepted_by" not in j
        elif sp["kind"] == "ai_candidate":
            assert j["actor"]["kind"] == "ai" and j["actor"]["id"] == "agent:drafter" and "accepted_by" not in j
            assert src["path"] != rec["document"]["path"]
        elif sp["kind"] == "ai_accepted":
            assert j["actor"]["id"] == "agent:drafter" and j["accepted_by"] == {"kind": "human", "id": "human:alice"}
            assert j["accepted_at"] == "2026-12-19T12:00:00Z"
        elif sp["kind"] == "source_quote":
            assert j["actor"] == {"kind": "source", "id": "source:release-guide"} and "accepted_by" not in j
            assert src["path"] != rec["document"]["path"]
        seen.add(sp["kind"])
    assert seen == set(KINDS)
    res = _ok(_cli(root, "jump", CID, "sp2"))
    _validate("jump", res)
    assert res["kind"] == "ai_candidate" and res["source"]["path"] == "source-coloring-candidates/brief.ai.md"
    env = _err(_cli(root, "jump", CID, "sp99"), "NF-SCL-005")
    assert env["result"] is None
    _raises("NF-SCL-005", lambda: sc.jump(root, CID, "sp99"))
    _raises("NF-SCL-005", lambda: sc.jump(root, CID, "bogus"))


# --------------------------------------------------------------------------- T08
def test_t08_export_with_provenance_html_json_metadata() -> None:
    root = ROOT_FX
    rec = _rec(root)
    w = _ok(_cli(root, "export", CID, "--with-provenance"))
    _validate("export", w)
    assert w["mode"] == "with-provenance" and w["format"] == "html"
    assert w["export_digest"] == digest({k: v for k, v in w.items() if k != "export_digest"})
    assert w["text"] == rec["text"] and w["text_digest"] == rec["text_digest"]
    assert w["metadata"] == {"doc_id": rec["doc_id"], "title": rec["title"], "coloring_digest": rec["coloring_digest"]}
    assert len(w["spans"]) == 4 and w["legend"] == rec["legend"]
    for so, sp in zip(w["spans"], rec["spans"]):
        assert so["id"] == sp["id"] and so["kind"] == sp["kind"] and so["label"] == sp["label"] and so["symbol"] == sp["symbol"]
        assert so["aria_label"] == sp["style"]["aria_label"] and so["text"] == sp["text"]
        assert so["actor"] == sp["actor"] and so["source"] == sp["source"] and so["quote_digest"] == sp["quote_digest"]
    assert w["spans"][2]["accepted_by"] == {"kind": "human", "id": "human:alice"} and w["spans"][2]["accepted_at"] == "2026-12-19T12:00:00Z"
    html = w["html"]
    assert html.startswith('<article class="nf-export" data-mode="with-provenance"') and html.endswith("</article>")
    for needle in ["human_written", "ai_candidate", "ai_accepted", "source_quote", "人写", "AI 候选", "AI 已接受", "源引用", "✍", "◇", "◆", "❝",
                   "nf-legend", "nf-provenance", "data-actor=\"human:alice\"", "data-accepted-by=\"human:alice\"", "data-source-path=", "data-source-pointer=",
                   "data-source-digest=", "data-quote-digest=", "data-aria-label=", "aria-label=", "style=\"color:#", rec["coloring_digest"], "human:alice", "agent:drafter", "source:release-guide"]:
        assert needle in html, needle
    for sp in rec["spans"]:
        assert sp["source"]["digest"] in html, sp["id"]
        assert sp["quote_digest"] in html, sp["id"]
    # HTML 正文 span 顺序抽取得到原文（不丢字/漏 span），可见标记在独立 nf-mark 中
    texts = re.findall(r'<span class="nf-text">(.*?)</span>', html, flags=re.S)
    assert len(texts) == len(rec["spans"])
    assert "".join(unescape(t) for t in texts) == rec["text"]
    # --format json 同样带 legend/spans/metadata/html
    wj = _ok(_cli(root, "export", CID, "--with-provenance", "--format", "json"))
    _validate("export", wj)
    assert wj["format"] == "json" and wj["metadata"] == w["metadata"] and len(wj["spans"]) == 4 and wj["legend"] == rec["legend"]
    assert wj["html"] == w["html"] and wj["text"] == rec["text"]
    _raises("NF-SCL-001", lambda: sc.export(root, CID, with_provenance=True, without_provenance=False, fmt="text"))
    _raises("NF-SCL-001", lambda: sc.export(root, CID, with_provenance=True, without_provenance=True))


# --------------------------------------------------------------------------- T09
def test_t09_export_without_provenance_exact_plain_and_both_text_equal() -> None:
    root = ROOT_FX
    doc = _doc_bytes(root)
    rec = _rec(root)
    w = _ok(_cli(root, "export", CID, "--with-provenance"))
    wo = _ok(_cli(root, "export", CID, "--without-provenance"))
    _validate("export", wo)
    assert set(wo) == {"schema", "id", "mode", "format", "text", "text_digest", "export_digest"}, wo.keys()
    assert wo["mode"] == "without-provenance" and wo["format"] == "text" and wo["id"] == CID
    assert wo["text"] == rec["text"] and wo["text_digest"] == sha256_hex(wo["text"].encode("utf-8"))
    assert wo["text"].encode("utf-8") == doc, "纯正文必须与文档原文逐字节一致"
    assert wo["export_digest"] == digest({k: v for k, v in wo.items() if k != "export_digest"})
    for forbidden in ("legend", "spans", "metadata", "html", "annotated_text"):
        assert forbidden not in wo
    assert w["text"] == wo["text"] and w["text_digest"] == wo["text_digest"] and "".join(s["text"] for s in w["spans"]) == wo["text"]
    # 非 --json human export stdout：纯正文原样输出（无额外尾换行/标注），with 为带标注 HTML
    pure = _cli(root, "export", CID, "--without-provenance", human=True)
    assert pure.returncode == 0 and pure.stderr == ""
    assert pure.stdout.encode("utf-8") == doc
    annotated = _cli(root, "export", CID, "--with-provenance", human=True)
    assert annotated.returncode == 0 and annotated.stdout.startswith("<article") and "nf-provenance-list" in annotated.stdout
    assert "人写" in annotated.stdout and "AI 候选" in annotated.stdout and "AI 已接受" in annotated.stdout and "源引用" in annotated.stdout
    body = re.findall(r'<span class="nf-text">(.*?)</span>', annotated.stdout, flags=re.S)
    assert "".join(unescape(t) for t in body) == pure.stdout == wo["text"]
    wj = _ok(_cli(root, "export", CID, "--without-provenance", "--format", "json"))
    assert wj["format"] == "json" and wj["text"] == wo["text"] and set(wj) == set(wo)
    _raises("NF-SCL-001", lambda: sc.export(root, CID, with_provenance=False, without_provenance=True, fmt="html"))
    _raises("NF-SCL-001", lambda: sc.export(root, CID, with_provenance=False, without_provenance=False))


# --------------------------------------------------------------------------- T10
def test_t10_tamper_every_field_invalid_and_resigned_semantic(tmp_path: Path) -> None:
    base = _rec(ROOT_FX)
    mutations = {
        "text": lambda r: r.update(text=r["text"].replace("清单", "列表")),
        "kind": lambda r: r["spans"][0].update(kind="ai_candidate"),
        "source_path": lambda r: r["spans"][1]["source"].update(path="source-coloring-sources/release-guide.md"),
        "source_quote": lambda r: r["spans"][0]["source"].update(quote="改写后的引文"),
        "source_digest": lambda r: r["spans"][1]["source"].update(digest="0" * 64),
        "quote_digest": lambda r: r["spans"][0].update(quote_digest="0" * 64),
        "label": lambda r: r["spans"][1].update(label="AI 候选X"),
        "aria": lambda r: r["spans"][2]["style"].update(aria_label="随便的标签"),
        "color": lambda r: r["spans"][3]["style"].update(color="#000000"),
        "pattern": lambda r: r["spans"][3]["style"].update(pattern="dashed"),
        "coloring_digest": lambda r: r.update(coloring_digest="0" * 64),
        "legend_label": lambda r: r["legend"][0].update(label="人工"),
        "legend_color": lambda r: r["legend"][0].update(color="#000000"),
        "counts": lambda r: r["counts"].update(total=5),
        "actor_kind": lambda r: r["spans"][0].update(actor={"kind": "ai", "id": "agent:x"}),
        "accepted_by": lambda r: r["spans"][2].update(accepted_by={"kind": "ai", "id": "agent:x"}),
    }
    for name, mutate in mutations.items():
        root = _fresh(tmp_path, "r_" + name)
        rec = copy.deepcopy(base)
        mutate(rec)
        _rewrite(root, rec)
        res = sc.verify(root, CID)
        _validate("verify", res)
        assert res["state"] == "invalid" and res["valid"] is False, (name, res["issues"][:2])
        codes = {i["code"] for i in res["issues"]}
        assert any(i["state"] == "invalid" for i in res["issues"]), (name, res["issues"])
        if name not in ("coloring_digest",):
            assert "coloring_digest_mismatch" in codes or "schema_invalid" in codes, (name, codes)
        e = _raises("NF-SCL-003", lambda: sc.show(root, CID, color="off"))
        assert isinstance(e.result, dict) and e.result["state"] == "invalid"
        with pytest.raises(AppError) as ej:
            sc.jump(root, CID, "sp1")
        assert ej.value.code == "NF-SCL-003"
        with pytest.raises(AppError) as ee:
            sc.export(root, CID, with_provenance=False, without_provenance=True)
        assert ee.value.code == "NF-SCL-003"
        env = _err(_cli(root, "verify", CID), "NF-SCL-003")
        assert env["result"]["state"] == "invalid"
        lr = sc.list_colorings(root)
        assert lr["counts"]["invalid"] == 1 and CID in lr["invalid"] and lr["counts"]["valid"] == 0
    # 重签 coloring_digest/id 并把文件改名到新 id：语义检查仍必须拒绝
    root = _fresh(tmp_path, "r_resigned")
    rec = copy.deepcopy(base)
    rec["spans"][1]["label"] = "伪造标签"
    cd = digest(sc._core(rec))
    rec["coloring_digest"] = cd
    rec["id"] = "scl_" + cd[:16]
    assert rec["id"] != CID
    (root / EX["record"]).unlink()
    new_rel = "source-colorings/" + rec["id"] + ".json"
    (root / new_rel).write_bytes(canonical_bytes(rec))
    rv = sc.verify(root, rec["id"])
    assert rv["state"] == "invalid" and any(i["code"] == "span_label_mismatch" for i in rv["issues"]), rv["issues"]
    # 重签 text 篡改但原文未变 → document_changed stale（或 span_text_mismatch invalid）
    root2 = _fresh(tmp_path, "r_resigned_text")
    rec2 = copy.deepcopy(base)
    rec2["text"] = rec2["text"].replace("清单", "列表")
    rec2["spans"][0]["text"] = rec2["spans"][0]["text"].replace("清单", "列表")
    rec2["text_digest"] = sha256_hex(rec2["text"].encode("utf-8"))
    cd2 = digest(sc._core(rec2))
    rec2["coloring_digest"] = cd2
    rec2["id"] = "scl_" + cd2[:16]
    (root2 / EX["record"]).unlink()
    (root2 / ("source-colorings/" + rec2["id"] + ".json")).write_bytes(canonical_bytes(rec2))
    rv2 = sc.verify(root2, rec2["id"])
    assert rv2["state"] in ("invalid", "stale") and rv2["valid"] is False
    assert any(i["code"] == "document_changed" for i in rv2["issues"]), rv2["issues"]


# --------------------------------------------------------------------------- T11
def test_t11_stale_source_doc_deleted_pointer_expect_digest(tmp_path: Path) -> None:
    cand = "source-coloring-candidates/brief.ai.md"
    doc = "source-coloring-docs/brief.md"
    # 来源原文变 → stale 004；show/jump/export/verify 全拒绝
    root = _fresh(tmp_path, "stale_source")
    p = root / cand
    p.write_bytes(p.read_bytes().replace("可跳过".encode("utf-8"), "必须先".encode("utf-8")))
    before = _snapshot(root)
    v = sc.verify(root, CID)
    assert v["state"] == "stale" and v["valid"] is False and any(i["code"] == "source_digest_mismatch" for i in v["issues"])
    for call, code in [
        (lambda: sc.show(root, CID), "NF-SCL-004"),
        (lambda: sc.jump(root, CID, "sp2"), "NF-SCL-004"),
        (lambda: sc.export(root, CID, with_provenance=True, without_provenance=False), "NF-SCL-004"),
        (lambda: sc.export(root, CID, with_provenance=False, without_provenance=True), "NF-SCL-004"),
    ]:
        e = _raises(code, call)
        assert isinstance(e.result, dict) and e.result["state"] == "stale"
    assert _snapshot(root) == before
    env = _err(_cli(root, "verify", CID), "NF-SCL-004")
    assert env["result"]["state"] == "stale" and any(i["code"] == "source_digest_mismatch" for i in env["result"]["issues"])
    # 删来源 → source_missing stale
    root = _fresh(tmp_path, "stale_missing_source")
    (root / cand).unlink()
    v = sc.verify(root, CID)
    assert v["state"] == "stale" and any(i["code"] == "source_missing" for i in v["issues"]), v["issues"]
    # 改原文文档 → document_changed stale
    root = _fresh(tmp_path, "stale_doc")
    p = root / doc
    p.write_bytes(p.read_bytes() + b"x")
    v = sc.verify(root, CID)
    assert v["state"] == "stale" and any(i["code"] == "document_changed" for i in v["issues"]), v["issues"]
    _raises("NF-SCL-004", lambda: sc.show(root, CID, color="off"))
    # 删原文 → document_missing stale
    root = _fresh(tmp_path, "stale_doc_missing")
    (root / doc).unlink()
    v = sc.verify(root, CID)
    assert v["state"] == "stale" and any(i["code"] == "document_missing" for i in v["issues"]), v["issues"]
    # 来源 pointer 改了并重签 → 新 id 仍因 pointer 定位失败 stale
    root = _fresh(tmp_path, "stale_pointer")
    rec = copy.deepcopy(_rec(root))
    rec["spans"][1]["source"]["pointer"] = "/lines/99"
    cd = digest(sc._core(rec))
    rec["coloring_digest"] = cd
    rec["id"] = "scl_" + cd[:16]
    (root / EX["record"]).unlink()
    (root / ("source-colorings/" + rec["id"] + ".json")).write_bytes(canonical_bytes(rec))
    v = sc.verify(root, rec["id"])
    assert v["state"] == "stale" and any(i["code"] == "source_pointer_not_found" for i in v["issues"]), v["issues"]
    # --expect-digest 不符 → stale 004；符合 → valid
    root = _fresh(tmp_path, "expect")
    v = sc.verify(root, CID, expect_digest="0" * 64)
    assert v["state"] == "stale" and any(i["code"] == "expected_digest_mismatch" for i in v["issues"])
    _raises("NF-SCL-004", lambda: sc.show(root, CID, expect_digest="0" * 64))
    env = _err(_cli(root, "verify", CID, "--expect-digest", "0" * 64), "NF-SCL-004")
    assert any(i["code"] == "expected_digest_mismatch" for i in env["result"]["issues"])
    _raises("NF-SCL-004", lambda: sc.jump(root, CID, "sp1", expect_digest="0" * 64))
    _raises("NF-SCL-004", lambda: sc.export(root, CID, with_provenance=True, without_provenance=False, expect_digest="0" * 64))
    okv = sc.verify(root, CID, expect_digest=EX["coloring_digest"])
    assert okv["state"] == "valid"
    same = sc.show(root, CID, color="off", expect_digest=EX["coloring_digest"])
    assert same["id"] == CID
    _raises("NF-SCL-001", lambda: sc.verify(root, CID, expect_digest="not-a-digest"))
    _raises("NF-SCL-001", lambda: sc.verify(root, expect_digest=EX["coloring_digest"]))


# --------------------------------------------------------------------------- T12
def test_t12_list_verify_all_invalid_stale_not_silent_and_missing(tmp_path: Path) -> None:
    root = _fresh(tmp_path, "lister")
    la = sc.list_colorings(root)
    assert la["count"] == 1 and la["counts"] == {"valid": 1, "invalid": 0, "stale": 0}
    bad_id = "scl_0000000000000000"
    bad_path = root / "source-colorings" / (bad_id + ".json")
    bad_path.write_bytes(b"{broken")
    la = sc.list_colorings(root)
    _validate("list", la)
    assert la["count"] == 2 and la["counts"] == {"valid": 1, "invalid": 1, "stale": 0}
    assert la["invalid"] == [bad_id] and bad_id in [c["id"] for c in la["colorings"]]
    assert any(i["code"] == "record_unreadable" for c in la["colorings"] if c["id"] == bad_id for i in c["issues"])
    assert la["list_digest"] == digest({k: v for k, v in la.items() if k != "list_digest"})
    va = sc.verify(root)
    _validate("verify", va)
    assert va["scope"] == "all" and va["state"] == "invalid" and va["counts"]["records"] == 2 and va["counts"]["invalid"] == 1 and va["counts"]["valid"] == 1
    assert va["verify_digest"] == digest({k: v for k, v in va.items() if k != "verify_digest"})
    env = _err(_cli(root, "verify"), "NF-SCL-003")
    assert env["result"]["state"] == "invalid" and env["result"]["counts"]["invalid"] == 1
    bad_path.unlink()
    # 来源变化：list 进 stale 不静默；verify all stale 004
    p = root / "source-coloring-sources" / "release-guide.md"
    p.write_bytes(p.read_bytes() + b"\n+added\n")
    la = sc.list_colorings(root)
    assert la["counts"] == {"valid": 0, "invalid": 0, "stale": 1} and la["stale"] == [CID] and la["invalid"] == []
    assert la["colorings"][0]["state"] == "stale" and la["colorings"][0]["valid"] is False
    va = sc.verify(root)
    assert va["state"] == "stale" and va["counts"]["stale"] == 1
    env = _err(_cli(root, "verify"), "NF-SCL-004")
    assert env["result"]["state"] == "stale"
    # 缺失记录 → 002；坏 id → 001
    missing = "scl_1111111111111111"
    _raises("NF-SCL-002", lambda: sc.verify(root, missing))
    _err(_cli(root, "verify", missing), "NF-SCL-002")
    _raises("NF-SCL-001", lambda: sc.verify(root, "bad-id"))
    _raises("NF-SCL-001", lambda: sc.show(root, "bad-id"))
    _err(_cli(root, "show", "not-an-id"), "NF-SCL-001")
    # 空/缺失 root：list 与 verify all 返回空清单 exit0 不建目录
    empty = tmp_path / "empty_root"
    empty.mkdir()
    le = sc.list_colorings(empty)
    assert le["count"] == 0 and le["counts"] == {"valid": 0, "invalid": 0, "stale": 0} and not (empty / "source-colorings").exists()
    vempty = sc.verify(empty)
    assert vempty["state"] == "valid" and vempty["counts"]["records"] == 0 and not (empty / "source-colorings").exists()
    assert _ok(_cli(empty, "list"))["count"] == 0
    assert _ok(_cli(empty, "verify"))["state"] == "valid"


# --------------------------------------------------------------------------- T13
def test_t13_cli_envelopes_human_outputs_root_positions_view_alias(tmp_path: Path) -> None:
    root = _fresh(tmp_path)
    base = ["--json", "source-coloring", "--root", str(root)]
    # root 在子命令之前/之后均可
    r1 = _run_argv(base + ["show", CID, "--color", "off"])
    r2 = _run_argv(["--json", "source-coloring", "show", CID, "--color", "off", "--root", str(root)])
    assert _ok(r1) == _ok(r2) and _ok(r1)["color_mode"] == "off"
    # view 别名
    rv = _run_argv(["--json", "source-coloring", "--root", str(root), "view", CID, "--no-color"])
    assert _ok(rv) == _ok(r1)
    # 4 类在 human on/off 可读；on 有 ANSI；off 无 ANSI 且标签/符号仍在
    hon = _cli(root, "show", CID, human=True)
    hoff = _cli(root, "show", CID, "--color", "off", human=True)
    hno = _cli(root, "show", CID, "--no-color", human=True)
    assert hoff.returncode == hon.returncode == 0 and hoff.stderr == hno.stderr == ""
    assert "\x1b[" in hon.stdout and "\x1b[" not in hoff.stdout and "\x1b[" not in hno.stdout
    assert hoff.stdout == hno.stdout
    raw = _rec(root)
    for sp in raw["spans"]:
        for out in (hon.stdout, hoff.stdout):
            assert sp["label"] in out and sp["symbol"] in out, sp["label"]
    for token in ("legend:", "coloring_digest=", "view_digest=", "human_written", "source_quote"):
        assert token in hoff.stdout, token
    # human jump / verify / list / create-human 可读
    hj = _cli(root, "jump", CID, "sp3", human=True)
    assert hj.returncode == 0 and "accepted_by=human:alice" in hj.stdout and "source-coloring-docs/brief.md" in hj.stdout and "quote_digest=" in hj.stdout
    hv = _cli(root, "verify", CID, human=True)
    assert hv.returncode == 0 and "state=valid" in hv.stdout and "verify_digest=" in hv.stdout
    hl = _cli(root, "list", human=True)
    assert hl.returncode == 0 and "source-coloring list count=1 valid=1 invalid=0 stale=0" in hl.stdout and "list_digest=" in hl.stdout
    # human export stdout 已由 T09 覆盖；--help-list 全部 6 子命令
    hp = _run_argv(["source-coloring", "--help"])
    assert hp.returncode == 0 and all(s in hp.stdout for s in ("create", "show", "view", "list", "jump", "export", "verify"))
    # 错误信封：未知 span 005 exit1；缺记录 002 exit2；坏 --expect-digest 001 exit1
    e5 = _err(_cli(root, "jump", CID, "sp99"), "NF-SCL-005")
    assert e5["result"] is None and e5["error"]["code"] == "NF-SCL-005"
    e2 = _err(_cli(root, "show", "scl_2222222222222222"), "NF-SCL-002")
    assert e2["result"] is None
    e1 = _err(_cli(root, "verify", CID, "--expect-digest", "xyz"), "NF-SCL-001")
    assert e1["result"] is None
    # create 再次经 CLI：幂等 already，信封 ok
    rc = _ok(_cli(root, "create", "--input", EX["input"]))
    _validate("create", rc)
    assert rc["action"] == "already" and rc["id"] == CID
    hc = _cli(root, "create", "--input", EX["input"], human=True)
    assert hc.returncode == 0 and "action=already" in hc.stdout and "id=" + CID in hc.stdout


# --------------------------------------------------------------------------- T14
def test_t14_perf_hygiene_final_digests_no_temp_regression_count(tmp_path: Path) -> None:
    _perf_env = perf_gate.preflight()
    perf_results: list = []
    root = _fresh(tmp_path)
    started = time.perf_counter()
    for i in range(30):
        mode = "off" if i % 2 == 0 else "on"
        v = sc.show(root, CID, color=mode)
        assert v["color_mode"] == mode
        j = sc.jump(root, CID, "sp%d" % (i % 4 + 1))
        assert j["source_status"] == "ok"
    elapsed = time.perf_counter() - started
    perf_results.append(perf_gate.check_samples("v7_64_e2e.elapsed.max", budget_ms=15000.0, metric="max", samples_ms=[(elapsed) * 1000.0], environment=_perf_env))
    # 新文本/夹具 LF 无 BOM（未经事后转换）
    new_files = [MODULE, CMD_MODULE, TEST_FILE, REPO / "app" / "schema" / "error_codes.json"]
    new_files += sorted((SCHEMA_ROOT).glob("*.json"))
    new_files += sorted(p for p in FX.rglob("*") if p.is_file())
    for p in new_files:
        data = p.read_bytes()
        assert not data.startswith(BOM), f"{p} 带 BOM"
        assert b"\r\n" not in data, f"{p} 有 CRLF"
    # fixture 摘要基于最终 LF 磁盘字节；无 temp/undefined 落盘
    for rel, want in EX["files"].items():
        assert hashlib.sha256((ROOT_FX / rel).read_bytes()).hexdigest() == want, rel
    for p in FX.rglob("*"):
        name = p.name.lower()
        assert ".nf-tmp" not in name and "undefined" not in name and name not in ("temp", "tmp"), p
    # create 于副本产生与最终 fixture 相同字节（摘要稳定）
    root2 = tmp_path / "recreate"
    shutil.copytree(ROOT_FX, root2)
    rp = root2 / EX["record"]
    rp.unlink()
    sc.create(root2, input=EX["input"])
    assert rp.read_bytes() == (ROOT_FX / EX["record"]).read_bytes()
    # V7-63 回归：既有 collab-edit fixture 仍 valid（纯读）
    v63 = ce.verify(FIXTURES / "collab_edit" / "root")
    assert v63["state"] == "valid", v63.get("issues")
    # 恰好 14 道测试函数（本文件在收集阶段同时校验）
    tree = ast.parse(TEST_FILE.read_text(encoding="utf-8"))
    tests = [n.name for n in tree.body if isinstance(n, ast.FunctionDef) and n.name.startswith("test_")]
    assert len(tests) == 14, tests
    perf_gate.enforce(perf_results)
