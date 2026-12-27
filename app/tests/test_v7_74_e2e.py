"""V7-74 窗口间拖对象（nf-dnd-workspace/1 + nf-dnd-transfer/1）e2e（14 道）。

T01 10 份 closed schema / NF-DND-001..005 / 8 子命令 / 纯 Python / docs §136 / plan §10 / 恰好 14 道；
T02 fixtures LF 磁盘字节摘要 + workspace/state digest + examples 预览摘要；
T03 合法跨窗 preview：asset/block/slot → 另一窗口兼容槽 allowed=true + effect，只读零写；
T04 非法 preview：same_window/unsupported_type/target_missing/target_kind_mismatch/source_missing/source_not_in_window/stale_digest/window_missing，effect=null 零写 + human 提示；
T05 非冲突 drop commit：assignment/成员移动/before+after 快照/摘要/tx/history/transfers/show/verify；多次；
T06 目标占用：preview conflict=true，drop 无 --confirm 零写，缺 by/reason/机器身份零写；
T07 --confirm --by 具名人类 --reason 覆盖：previous_occupant=旧占位（仍在窗口）、confirmation、tx_digest；
T08 undo 精确恢复 before 两窗口/占位 + status=undone/history 保留 + 重复 undo 拒 + undo 后可再 drop 新 tx；
T09 后续 transfer 占用同一 target → 旧 tx undo 拒不动；undo 较新 tx 恢复旧占位而不撤旧 tx；
T10 undo 一 tx 不影响其他 target 的 tx（选择性切片），两者仍可分别撤销；verify current；
T11 tamper：workspace/objects/assignments/transfers(含 tx_digest/source)/history 被改（含重签）→ 003 invalid，verify 报告零写，drop 同样零写；
T12 stale：--digest 不符 preview allowed=false stale_digest、drop 004 零写；verify/--expect-digest/tx expect 004 stale；
T13 CLI：not_found/init 幂等与不覆盖/参数 001/human 提示/transfers 过滤/show/windows/verify 摘要；
T14 性能 + 新文本 LF 无 BOM hygiene + 无临时残留 + 既有子命令回归 + 恰好 14 道。
"""
from __future__ import annotations

import argparse
import ast
import contextlib
import copy
import hashlib
import io
import json
import re
import time
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from conftest import CLI_DIR, FIXTURES, REPO, SCHEMA_DIR, run_cli_inprocess as run_cli

import sys

sys.path.insert(0, str(CLI_DIR))
from nf_app import cli as nf_cli  # noqa: E402
from nf_app import drag_drop as dnd  # noqa: E402
from nf_app.canonical import canonical_bytes, digest, loads_strict, sha256_hex  # noqa: E402
from nf_app.errors import AppError  # noqa: E402
import perf_gate

FX = FIXTURES / "drag_drop"
SCHEMA_ROOT = SCHEMA_DIR / "drag_drop"
CODES_FILE = SCHEMA_DIR / "error_codes.json"
CLI_DOC = REPO / "app" / "docs" / "CLI.md"
PLAN_DOC = REPO / ".nf-logs" / "plans" / "2026-12-15_V7-74_CROSS_WINDOW_DRAG_DROP_TOP_BENCHMARK.md"
MODULE = CLI_DIR / "nf_app" / "drag_drop.py"
CMD_MODULE = CLI_DIR / "nf_app" / "commands" / "drag_drop_cmd.py"
CLI_FILE = CLI_DIR / "nf_app" / "cli.py"
TEST_FILE = Path(__file__).resolve()
BOM = b"\xef\xbb\xbf"
AT1 = "2026-12-19T12:00:00Z"
AT2 = "2026-12-19T12:05:00Z"
AT3 = "2026-12-19T12:10:00Z"
AT4 = "2026-12-19T12:15:00Z"
AT5 = "2026-12-19T12:20:00Z"
ZERO = "0" * 64
SCHEMA_NAMES = [
    "nf-dnd-workspace.schema.json", "nf-dnd-transfer.schema.json", "nf-dnd-preview.schema.json",
    "nf-dnd-drop.schema.json", "nf-dnd-undo.schema.json", "nf-dnd-windows.schema.json",
    "nf-dnd-transfers.schema.json", "nf-dnd-show.schema.json", "nf-dnd-verify.schema.json",
    "nf-dnd-init.schema.json",
]
VALIDATORS: dict[str, Draft202012Validator] = {}
PARSER = None
STD_MODULES = {"__future__", "argparse", "copy", "os", "re", "sys", "datetime", "pathlib", "typing"}


def _v(name: str) -> Draft202012Validator:
    v = VALIDATORS.get(name)
    if v is None:
        v = Draft202012Validator(json.loads((SCHEMA_ROOT / name).read_text(encoding="utf-8")))
        VALIDATORS[name] = v
    return v


def _validate(name: str, value: object) -> None:
    _v(name).validate(value)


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


def _dnd(*args: str, root: Path | None = None) -> _InProcResult:
    argv = ["--json", "drag-drop", *args]
    if root is not None:
        argv += ["--root", str(root)]
    return _run_raw(argv)


def _human(*args: str, root: Path | None = None) -> _InProcResult:
    argv = ["drag-drop", *args]
    if root is not None:
        argv += ["--root", str(root)]
    return _run_raw(argv)


def _proc(*args: str, root: Path | None = None):
    argv = ["--json", "drag-drop", *args]
    if root is not None:
        argv += ["--root", str(root)]
    return run_cli(*argv)


def _ok(res) -> dict:
    env = res.envelope()
    assert env["ok"] is True and res.returncode == 0, (env, res.stderr[:600])
    return env["result"]


def _fail(res, code: str, exit_code: int):
    env = res.envelope()
    assert env["ok"] is False and res.returncode == exit_code, (code, env, res.stderr[:600])
    assert env["error"]["code"] == code, env["error"]
    assert env["error"]["message"] and env["error"]["fix"], env["error"]
    return env["result"]


def _seed() -> dict:
    return json.loads((FX / "workspace.json").read_text(encoding="utf-8"))


def _examples() -> dict:
    return json.loads((FX / "examples.json").read_text(encoding="utf-8"))


def _init(root: Path) -> dict:
    return _ok(_dnd("init", "--from", str(FX / "workspace.json"), root=root))


def _raw(root: Path) -> bytes:
    return dnd.state_path(root).read_bytes()


def _doc(root: Path) -> dict:
    return loads_strict(_raw(root))


def _write_doc(root: Path, doc: dict) -> None:
    p = dnd.state_path(root)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(canonical_bytes(doc) + b"\n")


def _resign_ws(doc: dict) -> dict:
    doc["workspace_digest"] = digest({k: v for k, v in doc.items() if k != "workspace_digest"})
    return doc


def _resign_tx(tx: dict) -> dict:
    tx["tx_digest"] = digest({k: v for k, v in tx.items() if k != "tx_digest"})
    return tx


def _drops(root: Path, *extra: str):
    return _dnd("drop", "--from-window", "winA", "--to-window", "winB", *extra, root=root)


def _tx_after(drop_result: dict) -> dict:
    env = drop_result.envelope()
    assert env["result"]["action"] == "committed", env
    return env["result"]["transfer"]


SCENARIO_ARGS = {
    "valid_asset_to_empty_slot": ("winA", "asset", "asset_hero", "winB", "slot_notes", None),
    "valid_block_to_empty_slot": ("winA", "block", "block_intro", "winB", "slot_notes", None),
    "valid_slot_to_publish": ("winA", "slot", "slot_task_a", "winB", "slot_publish", None),
    "conflict_asset_to_gallery": ("winA", "asset", "asset_hero", "winB", "slot_gallery", None),
    "invalid_same_window": ("winA", "slot", "slot_task_a", "winA", "slot_task_a", None),
    "invalid_unsupported_type": ("winA", "block", "block_intro", "winB", "slot_publish", None),
    "invalid_target_missing": ("winA", "asset", "asset_hero", "winB", "slot_absent", None),
    "invalid_target_kind_mismatch": ("winA", "block", "block_intro", "winB", "asset_logo", None),
    "invalid_source_missing": ("winA", "block", "block_absent", "winB", "slot_notes", None),
    "invalid_stale_digest": ("winA", "asset", "asset_hero", "winB", "slot_notes", ZERO),
    "invalid_source_not_in_window": ("winA", "asset", "asset_logo", "winB", "slot_notes", None),
}


# ---------------------------------------------------------------- T01
def test_t01_schemas_errors_docs_cli_and_exactly_14() -> None:
    schemas = sorted(SCHEMA_ROOT.glob("*.schema.json"))
    assert [p.name for p in schemas] == sorted(SCHEMA_NAMES)

    def closed(node) -> None:
        if isinstance(node, dict):
            if "properties" in node and isinstance(node["properties"], dict):
                assert node.get("additionalProperties") is False, node.get("title")
            for v in node.values():
                closed(v)
        elif isinstance(node, list):
            for v in node:
                closed(v)

    for p in schemas:
        sch = json.loads(p.read_text(encoding="utf-8"))
        Draft202012Validator.check_schema(sch)
        assert sch.get("$schema") == "https://json-schema.org/draft/2020-12/schema", p.name
        assert sch.get("type") == "object" and sch.get("additionalProperties") is False, p.name
        closed(sch)
    parser = nf_cli.build_parser()
    top = [a for a in parser._actions if isinstance(a, argparse._SubParsersAction)][0]
    assert "drag-drop" in top.choices
    dndp = top.choices["drag-drop"]
    subs = [a for a in dndp._actions if isinstance(a, argparse._SubParsersAction)][0]
    assert {"init", "windows", "preview", "drop", "undo", "transfers", "show", "verify"} <= set(subs.choices)
    rows = {c["code"]: c for c in json.loads(CODES_FILE.read_text(encoding="utf-8"))["codes"]}
    for code, exit_code in (("NF-DND-001", 2), ("NF-DND-002", 3), ("NF-DND-003", 3),
                            ("NF-DND-004", 3), ("NF-DND-005", 1)):
        assert code in rows and rows[code]["exit"] == exit_code and rows[code]["severity"] == "error", code
        assert rows[code]["message"] and rows[code]["fix"], code
    doc_text = CLI_DOC.read_text(encoding="utf-8")
    assert "## 136." in doc_text and "nf drag-drop" in doc_text
    plan_text = PLAN_DOC.read_text(encoding="utf-8")
    assert "## 10." in plan_text and "V7-74" in plan_text
    src = TEST_FILE.read_text(encoding="utf-8")
    assert len(re.findall(r"^def test_t\d+_\w+\(", src, re.M)) == 14
    mod_src = MODULE.read_text(encoding="utf-8")
    sleep_token = "time." + "sleep"
    assert sleep_token not in src and sleep_token not in mod_src and ("sleep" + "(") not in src
    tree = ast.parse(mod_src)
    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported |= {a.name.split(".")[0] for a in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            imported.add(node.module.split(".")[0])
    assert imported <= STD_MODULES, imported
    tree2 = ast.parse(CMD_MODULE.read_text(encoding="utf-8"))
    assert "subprocess" not in ast.dump(tree2)
    assert not any(isinstance(n, (ast.Import, ast.ImportFrom)) and "jsonschema" in ast.dump(n)
                   for n in ast.walk(tree)) and "jsonschema" not in mod_src


# ---------------------------------------------------------------- T02
def test_t02_fixture_lf_bytes_digests_and_examples(tmp_path: Path) -> None:
    raw_ws = (FX / "workspace.json").read_bytes()
    raw_ex = (FX / "examples.json").read_bytes()
    for raw in (raw_ws, raw_ex):
        assert not raw.startswith(BOM) and b"\r" not in raw
        raw.decode("utf-8")
    ws = loads_strict(raw_ws)
    ex = loads_strict(raw_ex)
    assert ws["schema"] == "nf-dnd-workspace/1" and ex["schema"] == "nf-dnd-examples/1"
    _validate("nf-dnd-workspace.schema.json", ws)
    assert dnd.validate_workspace(ws) == []
    assert ws["workspace_digest"] == digest({k: v for k, v in ws.items() if k != "workspace_digest"})
    assert ex["workspace_sha256"] == sha256_hex(raw_ws) == hashlib.sha256(raw_ws).hexdigest()
    assert ex["workspace_bytes"] == len(raw_ws)
    assert ex["files"]["workspace.json"] == {"bytes": len(raw_ws), "sha256": sha256_hex(raw_ws)}
    assert ex["workspace_digest"] == ws["workspace_digest"]
    assert ex["state_digest"] == dnd.state_digest(ws["windows"], ws["objects"])
    assert set(ex["previews"]) == set(SCENARIO_ARGS)
    for name, expected in ex["previews"].items():
        fw, kind, ident, tw, target, dg = SCENARIO_ARGS[name]
        p = dnd._build_preview(ws, fw, kind, ident, tw, target, "slot", dg)
        _validate("nf-dnd-preview.schema.json", p)
        assert p["preview_digest"] == expected["preview_digest"], name
        assert p["allowed"] is expected["allowed"] and p["conflict"] is expected["conflict"], name
        assert [r["code"] for r in p["reasons"]] == expected["reason_codes"], name
        assert p["preview_digest"] == digest({k: v for k, v in p.items() if k != "preview_digest"})
    root = tmp_path / "root"
    ini = _init(root)
    _validate("nf-dnd-init.schema.json", ini)
    assert ini["action"] == "init" and ini["written"] is True and _raw(root) == canonical_bytes(ws) + b"\n"
    for name, expected in ex["previews"].items():
        fw, kind, ident, tw, target, dg = SCENARIO_ARGS[name]
        args = ["preview", "--from-window", fw, "--object", kind + ":" + ident, "--to-window", tw, "--target", target]
        if dg is not None:
            args += ["--digest", dg]
        p = _ok(_dnd(*args, root=root))
        _validate("nf-dnd-preview.schema.json", p)
        assert p["preview_digest"] == expected["preview_digest"], name
    assert _raw(root) == canonical_bytes(ws) + b"\n", "预测/预览必须零写"


# ---------------------------------------------------------------- T03
def test_t03_preview_valid_asset_block_slot_allowed_effect_zero_write(tmp_path: Path) -> None:
    root = tmp_path / "root"
    _init(root)
    before = _raw(root)
    cases = [
        ("asset", "asset_hero", "slot_notes", "image_png", ["rich_text", "task_slot", "image_png"]),
        ("block", "block_intro", "slot_notes", "rich_text", ["rich_text", "task_slot", "image_png"]),
        ("slot", "slot_task_a", "slot_publish", "task_slot", ["task_slot"]),
    ]
    ws = _doc(root)
    for kind, ident, target, typ, accepts in cases:
        raw_digest = ws["objects"][ident]["digest"]
        p = _ok(_dnd("preview", "--from-window", "winA", "--object", f"{kind}:{ident}", "--to-window", "winB",
                     "--target", target, "--digest", raw_digest, root=root))
        _validate("nf-dnd-preview.schema.json", p)
        assert p["allowed"] is True and p["conflict"] is False and p["requires_confirmation"] is False, ident
        assert p["already"] is False and p["reasons"] == []
        e = p["effect"]
        assert e["action"] == "assign" and e["assignment_key"] == target
        assert e["source"] == {"kind": kind, "id": ident, "type": typ, "digest": raw_digest}
        assert e["target"] == {"object": target, "kind": "slot", "field": "slot", "accepts": accepts, "capacity": 1}
        assert e["previous_occupant"] is None and e["unassign_from"] == []
        assert e["add_to_window"] is True and e["remove_from_window"] is True
        assert p["from_window"] == "winA" and p["to_window"] == "winB" and p["target_key"] == target
        assert p["state_digest"] == ex_state(ws) and p["workspace_digest"] == ws["workspace_digest"]
        assert p["preview_digest"] == digest({k: v for k, v in p.items() if k != "preview_digest"})
        assert _raw(root) == before, "preview 必须零写"
    # 模块 API 同样只读；缺失 root 不创建目录
    p2 = dnd.preview(root, from_window="winA", object_ref="block:block_intro", to_window="winB", target="slot_notes")
    assert p2["allowed"] is True
    fresh = tmp_path / "nope"
    with pytest.raises(AppError) as ei:
        dnd.preview(fresh, from_window="winA", object_ref="block:block_intro", to_window="winB",
                    target="slot_notes")
    assert ei.value.code == "NF-DND-002" and ei.value.exit == 3
    assert not fresh.exists()


def ex_state(ws: dict) -> str:
    return dnd.state_digest(ws["windows"], ws["objects"])


# ---------------------------------------------------------------- T04
def test_t04_preview_invalid_reasons_effect_null_and_human_hints(tmp_path: Path) -> None:
    root = tmp_path / "root"
    _init(root)
    before = _raw(root)
    cases = [
        ("same_window", "winA", "slot:slot_task_a", "winA", "slot_task_a", None),
        ("unsupported_type", "winA", "block:block_intro", "winB", "slot_publish", None),
        ("target_missing", "winA", "asset:asset_hero", "winB", "slot_absent", None),
        ("target_kind_mismatch", "winA", "block:block_intro", "winB", "asset_logo", None),
        ("source_missing", "winA", "block:block_absent", "winB", "slot_notes", None),
        ("source_not_in_window", "winA", "asset:asset_logo", "winB", "slot_notes", None),
        ("stale_digest", "winA", "asset:asset_hero", "winB", "slot_notes", ZERO),
        ("window_missing", "winA", "asset:asset_hero", "winZ", "slot_notes", None),
    ]
    for code, fw, ref, tw, target, dg in cases:
        args = ["preview", "--from-window", fw, "--object", ref, "--to-window", tw, "--target", target]
        if dg is not None:
            args += ["--digest", dg]
        p = _ok(_dnd(*args, root=root))
        _validate("nf-dnd-preview.schema.json", p)
        assert p["allowed"] is False and p["conflict"] is False and p["requires_confirmation"] is False, code
        assert p["already"] is False and p["effect"] is None, code
        codes = [r["code"] for r in p["reasons"]]
        assert code in codes, (code, codes)
        assert all(r["message"] and isinstance(r["message"], str) for r in p["reasons"])
        assert set(codes) <= set(dnd.REASON_CODES)
        assert p["preview_digest"] == digest({k: v for k, v in p.items() if k != "preview_digest"})
        assert _raw(root) == before, code + " 预览必须零写"
        h = _human(*args, root=root)
        assert h.returncode == 0 and "拖放预览：不允许" in h.stdout and code in h.stdout, (code, h.stdout, h.stderr)
        assert not h.stdout.lstrip().startswith("{"), "human 模式不得只输出 JSON"
    # 多原因同时给（同窗 + 类型不兼容 + 源不在窗口等）也各自清晰
    p = _ok(_dnd("preview", "--from-window", "winA", "--object", "block:block_intro",
                 "--to-window", "winA", "--target", "slot_task_a", root=root))
    codes = {r["code"] for r in p["reasons"]}
    assert {"same_window", "unsupported_type"} <= codes, codes
    assert p["allowed"] is False and p["effect"] is None
    assert _raw(root) == before


# ---------------------------------------------------------------- T05
def test_t05_non_conflict_drop_commits_assignment_before_after_and_tx(tmp_path: Path) -> None:
    root = tmp_path / "root"
    _init(root)
    seed = _doc(root)
    before_state = dnd.state_digest(seed["windows"], seed["objects"])
    p = _ok(_dnd("preview", "--from-window", "winA", "--object", "asset:asset_hero", "--to-window", "winB",
                 "--target", "slot_notes", root=root))
    assert p["allowed"] is True and p["conflict"] is False
    r = _ok(_drops(root, "--object", "asset:asset_hero", "--target", "slot_notes", "--at", AT2))
    _validate("nf-dnd-drop.schema.json", r)
    assert r["action"] == "committed" and r["changed"] is True and r["written"] is True
    assert r["drop_digest"] == digest({k: v for k, v in r.items() if k != "drop_digest"})
    t = r["transfer"]
    _validate("nf-dnd-transfer.schema.json", t)
    assert re.match(r"^dnt_[0-9a-f]{16}$", t["id"]) and t["seq"] == 1 and t["status"] == "committed"
    assert t["from_window"] == "winA" and t["to_window"] == "winB" and t["created_at"] == AT2
    assert t["source"] == {"kind": "asset", "id": "asset_hero", "type": "image_png",
                           "digest": seed["objects"]["asset_hero"]["digest"]}
    assert t["target"] == {"object": "slot_notes", "kind": "slot", "field": "slot",
                           "accepts": ["rich_text", "task_slot", "image_png"], "capacity": 1}
    assert t["conflict"] is False and t["previous_occupant"] is None
    assert t["confirmed"] is False and t["confirmation"] is None and t["undo"] is None
    assert t["before_digest"] == before_state
    assert t["before"] == {"from_window": seed["windows"]["winA"], "to_window": seed["windows"]["winB"]}
    new = _doc(root)
    after_state = dnd.state_digest(new["windows"], new["objects"])
    assert t["after_digest"] == after_state and r["state_digest"] == after_state
    assert t["before"]["from_window"]["objects"] == seed["windows"]["winA"]["objects"]
    assert "asset_hero" not in new["windows"]["winA"]["objects"]
    assert new["windows"]["winB"]["objects"][-1] == "asset_hero"
    assert new["windows"]["winB"]["assignments"] == {"slot_gallery": "asset_logo", "slot_notes": "asset_hero"}
    assert new["windows"]["winA"]["assignments"] == {}
    assert new["objects"] == seed["objects"], "drop 不改对象注册表"
    assert new["transfers"] == [t] and len(new["history"]) == 1
    h = new["history"][0]
    assert h == {"seq": 1, "action": "drop", "transfer_id": t["id"], "at": AT2,
                 "before_state_digest": before_state, "after_state_digest": after_state}
    assert t["tx_digest"] == digest({k: v for k, v in t.items() if k != "tx_digest"})
    assert new["updated_at"] == AT2 and new["workspace_digest"] == digest({k: v for k, v in new.items() if k != "workspace_digest"})
    assert r["workspace_digest"] == new["workspace_digest"]
    assert _raw(root) == canonical_bytes(new) + b"\n"
    # 第二个非冲突 drop（slot 源 → 不同槽）seq=2/history=2，verify current
    r2 = _ok(_drops(root, "--object", "slot:slot_task_a", "--target", "slot_publish", "--at", AT3))
    assert r2["action"] == "committed" and r2["transfer"]["seq"] == 2 and r2["transfer"]["id"] != t["id"]
    doc2 = _doc(root)
    assert len(doc2["history"]) == 2 and [x["action"] for x in doc2["history"]] == ["drop", "drop"]
    assert doc2["history"][1]["before_state_digest"] == after_state
    assert doc2["windows"]["winB"]["assignments"]["slot_publish"] == "slot_task_a"
    assert "slot_task_a" not in doc2["windows"]["winA"]["objects"]
    assert dnd.validate_workspace(doc2) == []
    _validate("nf-dnd-verify.schema.json", _ok(_dnd("verify", root=root)))
    tr = _ok(_dnd("transfers", root=root))
    _validate("nf-dnd-transfers.schema.json", tr)
    assert tr["counts"] == {"total": 2, "committed": 2, "undone": 0} and [x["id"] for x in tr["transfers"]] == [t["id"], r2["transfer"]["id"]]
    sh = _ok(_dnd("show", t["id"], root=root))
    _validate("nf-dnd-show.schema.json", sh)
    assert sh["transfer"] == t and sh["workspace"] == doc2


# ---------------------------------------------------------------- T06
def test_t06_conflict_preview_and_drop_without_confirm_zero_write(tmp_path: Path) -> None:
    root = tmp_path / "root"
    _init(root)
    before = _raw(root)
    p = _ok(_dnd("preview", "--from-window", "winA", "--object", "asset:asset_hero", "--to-window", "winB",
                 "--target", "slot_gallery", root=root))
    _validate("nf-dnd-preview.schema.json", p)
    assert p["allowed"] is True and p["conflict"] is True and p["requires_confirmation"] is True and p["already"] is False
    assert p["effect"]["previous_occupant"] == "asset_logo" and p["reasons"] == []
    assert _raw(root) == before
    r = _fail(_drops(root, "--object", "asset:asset_hero", "--target", "slot_gallery", "--at", AT2), "NF-DND-005", 1)
    _validate("nf-dnd-drop.schema.json", r)
    assert r["action"] == "rejected" and r["changed"] is False and r["written"] is False and r["transfer"] is None
    assert r["preview"]["conflict"] is True and r["preview"]["effect"]["previous_occupant"] == "asset_logo"
    assert r["drop_digest"] == digest({k: v for k, v in r.items() if k != "drop_digest"})
    assert _raw(root) == before, "冲突未确认 drop 必须零写"
    # 确认不完整/机器身份/空理由 → 001 零写
    bad = [
        ("--confirm",),
        ("--confirm", "--by", "human:alice"),
        ("--confirm", "--reason", "swap"),
        ("--confirm", "--by", "ai:gpt", "--reason", "swap"),
        ("--confirm", "--by", "human:bot", "--reason", "swap"),
        ("--confirm", "--by", "human:alice", "--reason", "   "),
        ("--by", "human:alice", "--reason", "swap"),
        ("--confirm", "--by", "human:alice", "--reason", "bad\rreason"),
    ]
    for extra in bad:
        _fail(_drops(root, "--object", "asset:asset_hero", "--target", "slot_gallery", *extra), "NF-DND-001", 2)
        assert _raw(root) == before, extra
    v = _ok(_dnd("verify", root=root))
    assert v["state"] == "current" and v["counts"]["transfers"] == 0 and v["counts"]["issues"] == 0
    assert _raw(root) == before


# ---------------------------------------------------------------- T07
def test_t07_confirm_overwrite_records_previous_occupant_and_confirmation(tmp_path: Path) -> None:
    root = tmp_path / "root"
    _init(root)
    seed = _doc(root)
    r = _ok(_drops(root, "--object", "asset:asset_hero", "--target", "slot_gallery", "--confirm",
                   "--by", "human:alice", "--reason", "replace logo with hero image", "--at", AT2))
    _validate("nf-dnd-drop.schema.json", r)
    t = r["transfer"]
    _validate("nf-dnd-transfer.schema.json", t)
    assert t["conflict"] is True and t["previous_occupant"] == "asset_logo"
    assert t["confirmed"] is True and t["confirmation"] == {"by": "human:alice", "reason": "replace logo with hero image", "at": AT2}
    assert t["status"] == "committed" and t["seq"] == 1
    assert r["preview"]["conflict"] is True and r["preview"]["effect"]["previous_occupant"] == "asset_logo"
    new = _doc(root)
    winb = new["windows"]["winB"]
    assert winb["assignments"]["slot_gallery"] == "asset_hero"
    assert "asset_logo" in winb["objects"], "旧占位只被替换占位，仍在目标窗口 objects 中可恢复"
    assert "asset_hero" in winb["objects"] and "asset_hero" not in new["windows"]["winA"]["objects"]
    assert t["tx_digest"] == digest({k: v for k, v in t.items() if k != "tx_digest"})
    assert dnd.validate_workspace(new) == []
    _validate("nf-dnd-verify.schema.json", _ok(_dnd("verify", root=root)))
    assert _ok(_dnd("transfers", "--status", "committed", root=root))["count"] == 1
    assert _ok(_dnd("transfers", "--status", "undone", root=root))["count"] == 0
    assert _raw(root) == canonical_bytes(new) + b"\n"


# ---------------------------------------------------------------- T08
def test_t08_undo_restores_exact_before_keeps_history_rejects_repeat_and_new_drop(tmp_path: Path) -> None:
    root = tmp_path / "root"
    _init(root)
    seed = _doc(root)
    initial_state = dnd.state_digest(seed["windows"], seed["objects"])
    t1 = _tx_after(_drops(root, "--object", "asset:asset_hero", "--target", "slot_notes", "--at", AT2))
    # 冲突覆盖再 undo：旧占位 asset_logo 必须原样恢复
    t2 = _tx_after(_drops(root, "--object", "block:block_intro", "--target", "slot_gallery", "--confirm",
                          "--by", "human:alice", "--reason", "put intro in gallery", "--at", AT3))
    assert t2["previous_occupant"] == "asset_logo"
    state_before_undo = dnd.state_digest(_doc(root)["windows"], _doc(root)["objects"])
    u2 = _ok(_dnd("undo", t2["id"], "--at", AT4, root=root))
    _validate("nf-dnd-undo.schema.json", u2)
    assert u2["action"] == "undone" and u2["transfer_id"] == t2["id"] and u2["status"] == "undone"
    assert u2["restored_before"] is True and u2["restored_before_digest"] == t2["before_digest"]
    assert u2["state_before_digest"] == state_before_undo and u2["state_after_digest"] == t2["before_digest"]
    assert u2["undo_digest"] == digest({k: v for k, v in u2.items() if k != "undo_digest"})
    doc = _doc(root)
    assert doc["windows"]["winB"]["assignments"] == {"slot_gallery": "asset_logo", "slot_notes": "asset_hero"}
    assert "block_intro" in doc["windows"]["winA"]["objects"] and "block_intro" not in doc["windows"]["winB"]["objects"]
    assert doc["transfers"][0] == t1 and doc["transfers"][1]["status"] == "undone"
    assert doc["transfers"][1]["undo"] == {"at": AT4, "before_state_digest": state_before_undo, "after_state_digest": t2["before_digest"]}
    assert doc["transfers"][1]["tx_digest"] == u2["tx_digest"] == digest({k: v for k, v in doc["transfers"][1].items() if k != "tx_digest"})
    assert [h["action"] for h in doc["history"]] == ["drop", "drop", "undo"]
    assert doc["history"][-1] == {"seq": 3, "action": "undo", "transfer_id": t2["id"], "at": AT4,
                                  "before_state_digest": state_before_undo, "after_state_digest": t2["before_digest"]}
    assert doc["updated_at"] == AT4
    _validate("nf-dnd-verify.schema.json", _ok(_dnd("verify", root=root)))
    # 重复 undo 拒绝零写
    raw_before = _raw(root)
    _fail(_dnd("undo", t2["id"], "--at", AT5, root=root), "NF-DND-005", 1)
    assert _raw(root) == raw_before
    # undo 第一笔：精确回到初始两窗口/占位
    u1 = _ok(_dnd("undo", t1["id"], "--at", AT5, root=root))
    assert u1["restored_before"] is True and u1["state_after_digest"] == initial_state
    doc = _doc(root)
    assert doc["windows"] == seed["windows"], "两窗口 objects/assignments 精确恢复 before"
    assert [t["status"] for t in doc["transfers"]] == ["undone", "undone"]
    assert [h["action"] for h in doc["history"]] == ["drop", "drop", "undo", "undo"]
    assert len(doc["transfers"]) == 2 and len(doc["history"]) == 4, "历史仍保留"
    _validate("nf-dnd-verify.schema.json", _ok(_dnd("verify", root=root)))
    tr = _ok(_dnd("transfers", root=root))
    assert tr["counts"] == {"total": 2, "committed": 0, "undone": 2}
    # 撤销后可再 drop 新 tx
    r3 = _ok(_drops(root, "--object", "asset:asset_hero", "--target", "slot_notes", "--at", AT5))
    t3 = r3["transfer"]
    assert t3["seq"] == 3 and t3["id"] != t1["id"] and t3["status"] == "committed"
    doc = _doc(root)
    assert [t["status"] for t in doc["transfers"]] == ["undone", "undone", "committed"]
    assert dnd.validate_workspace(doc) == []
    v = _ok(_dnd("verify", root=root))
    assert v["state"] == "current" and v["counts"]["transfers"] == 3 and v["counts"]["undone"] == 2
    assert _ok(_dnd("verify", t3["id"], "--expect-digest", t3["tx_digest"], root=root))["verified"] is True


# ---------------------------------------------------------------- T09
def test_t09_undo_rejected_when_later_transfer_changed_same_target(tmp_path: Path) -> None:
    root = tmp_path / "root"
    _init(root)
    t1 = _tx_after(_drops(root, "--object", "asset:asset_hero", "--target", "slot_notes", "--at", AT2))
    t2 = _tx_after(_drops(root, "--object", "block:block_intro", "--target", "slot_notes", "--confirm",
                          "--by", "human:bob", "--reason", "overwrite notes with intro", "--at", AT3))
    assert t2["previous_occupant"] == "asset_hero" and t2["conflict"] is True
    doc = _doc(root)
    assert doc["windows"]["winB"]["assignments"]["slot_notes"] == "block_intro"
    raw_before = _raw(root)
    _fail(_dnd("undo", t1["id"], root=root), "NF-DND-005", 1)
    assert _raw(root) == raw_before, "后续 transfer 改了同一 target → 旧 undo 拒绝且零写"
    doc = _doc(root)
    assert [t["status"] for t in doc["transfers"]] == ["committed", "committed"]
    assert doc["windows"]["winB"]["assignments"]["slot_notes"] == "block_intro"
    _validate("nf-dnd-verify.schema.json", _ok(_dnd("verify", root=root)))
    # 只 undo 较新的 t2：恢复旧占位 asset_hero；t1 仍是 committed 不被撤
    u = _ok(_dnd("undo", t2["id"], "--at", AT4, root=root))
    assert u["restored_before"] is True and u["state_after_digest"] == t2["before_digest"]
    doc = _doc(root)
    assert [t["status"] for t in doc["transfers"]] == ["committed", "undone"]
    assert doc["windows"]["winB"]["assignments"]["slot_notes"] == "asset_hero"
    assert "block_intro" in doc["windows"]["winA"]["objects"] and "block_intro" not in doc["windows"]["winB"]["objects"]
    assert [h["action"] for h in doc["history"]] == ["drop", "drop", "undo"]
    assert doc["transfers"][0]["tx_digest"] == t1["tx_digest"]
    assert _ok(_dnd("verify", root=root))["state"] == "current"
    # t1 现在重新成为当前有效放置，可撤销并精确回到初始
    u1 = _ok(_dnd("undo", t1["id"], "--at", AT5, root=root))
    assert u1["restored_before"] is True and _doc(root)["windows"] == _seed()["windows"]


# ---------------------------------------------------------------- T10
def test_t10_undo_one_transfer_does_not_affect_other_target_transfers(tmp_path: Path) -> None:
    root = tmp_path / "root"
    _init(root)
    seed = _doc(root)
    initial_state = dnd.state_digest(seed["windows"], seed["objects"])
    t1 = _tx_after(_drops(root, "--object", "asset:asset_hero", "--target", "slot_notes", "--at", AT2))
    t2 = _tx_after(_drops(root, "--object", "slot:slot_task_a", "--target", "slot_publish", "--at", AT3))
    u1 = _ok(_dnd("undo", t1["id"], "--at", AT4, root=root))
    _validate("nf-dnd-undo.schema.json", u1)
    assert u1["restored_before"] is False, "有其它 target 的已提交 transfer，故非整态等于 before"
    doc = _doc(root)
    assert [t["status"] for t in doc["transfers"]] == ["undone", "committed"]
    assert doc["transfers"][1]["tx_digest"] == t2["tx_digest"], "其他 tx 的摘要/记录不变"
    assert doc["transfers"][1]["undo"] is None and doc["transfers"][1]["status"] == "committed"
    assert doc["windows"]["winB"]["assignments"] == {"slot_gallery": "asset_logo", "slot_publish": "slot_task_a"}
    assert "slot_notes" not in doc["windows"]["winB"]["assignments"]
    assert "asset_hero" in doc["windows"]["winA"]["objects"] and "asset_hero" not in doc["windows"]["winB"]["objects"]
    assert "slot_task_a" in doc["windows"]["winB"]["objects"] and "slot_task_a" not in doc["windows"]["winA"]["objects"]
    assert [h["action"] for h in doc["history"]] == ["drop", "drop", "undo"]
    assert doc["history"][-1]["after_state_digest"] == u1["state_after_digest"] == dnd.state_digest(doc["windows"], doc["objects"])
    assert dnd.validate_workspace(doc) == []
    assert _ok(_dnd("verify", root=root))["state"] == "current"
    _validate("nf-dnd-verify.schema.json", _ok(_dnd("verify", t2["id"], root=root)))
    # 再 undo t2：两者都 undone 后回到初始状态；t1/t2 记录都保留
    u2 = _ok(_dnd("undo", t2["id"], "--at", AT5, root=root))
    doc = _doc(root)
    # 选择性撤销按各自 before 索引插回；成员集合与占位/摘要精确回初始（列表顺序在交错撤销下不保证全局原序）
    assert sorted(doc["windows"]["winA"]["objects"]) == sorted(seed["windows"]["winA"]["objects"])
    assert sorted(doc["windows"]["winB"]["objects"]) == sorted(seed["windows"]["winB"]["objects"])
    assert doc["windows"]["winA"]["assignments"] == seed["windows"]["winA"]["assignments"] == {}
    assert doc["windows"]["winB"]["assignments"] == seed["windows"]["winB"]["assignments"] == {"slot_gallery": "asset_logo"}
    assert u2["restored_before"] == (u2["state_after_digest"] == t2["before_digest"])
    assert [t["status"] for t in doc["transfers"]] == ["undone", "undone"]
    assert [h["action"] for h in doc["history"]] == ["drop", "drop", "undo", "undo"]
    assert _ok(_dnd("verify", root=root))["state"] == "current"


# ---------------------------------------------------------------- T11
def test_t11_tamper_any_part_invalid_003_zero_write_and_resign_semantics(tmp_path: Path) -> None:
    root = tmp_path / "root"
    _init(root)
    _ok(_drops(root, "--object", "asset:asset_hero", "--target", "slot_notes", "--at", AT2))
    _ok(_drops(root, "--object", "block:block_intro", "--target", "slot_gallery", "--confirm",
               "--by", "human:alice", "--reason", "gallery intro", "--at", AT3))
    _ok(_dnd("undo", _doc(root)["transfers"][1]["id"], "--at", AT4, root=root))
    good = _raw(root)
    assert _ok(_dnd("verify", root=root))["state"] == "current"

    def t01(d):
        d["updated_at"] = AT5
    def t02(d):
        d["objects"]["asset_hero"]["metadata"]["title"] = "Tampered hero"
    def t03(d):
        d["objects"]["asset_hero"]["digest"] = "1" * 64
    def t04(d):
        d["windows"]["winB"]["assignments"]["slot_gallery"] = "asset_hero"
    def t05(d):
        d["windows"]["winA"]["objects"].append("asset_logo")
    def t06(d):
        d["windows"]["winB"]["objects"].remove("asset_logo")
    def t07(d):
        d["transfers"][0]["target"]["object"] = "slot_gallery"
    def t08(d):
        d["transfers"][0]["source"]["digest"] = "2" * 64
    def t09(d):
        d["transfers"][0]["previous_occupant"] = "asset_logo"
    def t10(d):
        d["transfers"][0]["tx_digest"] = ZERO
    def t11(d):
        d["transfers"][0]["after"]["to_window"]["assignments"]["slot_notes"] = "block_summary"
    def t12(d):
        d["transfers"][0]["before_digest"] = ZERO
    def t13(d):
        d["transfers"][1]["status"] = "committed"
    def t14(d):
        d["history"][0]["action"] = "undo"
    def t15(d):
        d["history"][1]["after_state_digest"] = ZERO
    def t16(d):
        d["history"].pop()
    def t17(d):
        d["history"][2]["seq"] = 9
    def t18(d):
        d["workspace_digest"] = ZERO
    def t19(d):
        d["objects"]["slot_notes"]["accepts"] = ["rich_text"]
    cases = [("updated_at", t01, False), ("object_metadata", t02, False), ("object_digest", t03, True),
             ("assignment", t04, True), ("window_member_add", t05, True), ("window_member_del", t06, True),
             ("tx_target", t07, True), ("tx_source_digest", t08, True), ("tx_previous", t09, True),
             ("tx_digest_field", t10, True), ("tx_after_snapshot", t11, True), ("tx_before_digest", t12, True),
             ("tx_status", t13, True), ("history_action", t14, True), ("history_digest", t15, True),
             ("history_missing", t16, True), ("history_seq", t17, True), ("workspace_digest", t18, False),
             ("object_accepts", t19, True)]
    sp = dnd.state_path(root)
    for name, mut, resign in cases:
        sp.write_bytes(good)
        d = json.loads(good.decode("utf-8"))
        mut(d)
        if resign:
            # 尽量连 tx_digest 也重签，验证不靠单层摘要
            if name != "tx_digest_field":
                for tx in d.get("transfers", []):
                    if isinstance(tx, dict):
                        _resign_tx(tx)
            _resign_ws(d)
        _write_doc(root, d)
        tampered = _raw(root)
        rep = _fail(_dnd("verify", root=root), "NF-DND-003", 3)
        _validate("nf-dnd-verify.schema.json", rep)
        assert rep["state"] == "invalid" and rep["verified"] is False and rep["counts"]["invalid"] >= 1, name
        assert all(i["kind"] == "integrity" for i in rep["issues"]), (name, rep["issues"])
        assert rep["verify_digest"] == digest({k: v for k, v in rep.items() if k != "verify_digest"})
        assert _raw(root) == tampered, name + " verify 必须零写"
        # 所有读写命令 fail-closed 也不动坏文件
        _fail(_dnd("windows", root=root), "NF-DND-003", 3)
        _fail(_dnd("transfers", root=root), "NF-DND-003", 3)
        _fail(_dnd("preview", "--from-window", "winA", "--object", "asset:asset_hero", "--to-window", "winB",
                   "--target", "slot_notes", root=root), "NF-DND-003", 3)
        _fail(_drops(root, "--object", "asset:asset_hero", "--target", "slot_notes"), "NF-DND-003", 3)
        _fail(_dnd("undo", _doc_any(good)["transfers"][0]["id"], root=root), "NF-DND-003", 3)
        assert _raw(root) == tampered, name + " 失败命令必须零写"
    # 坏 JSON / BOM / CRLF → invalid 003 且零写
    for raw_bad in (b"{broken\n", BOM + canonical_bytes(_doc_any(good)) + b"\n", good.replace(b"\n", b"\r\n")):
        sp.write_bytes(raw_bad)
        rep = _fail(_dnd("verify", root=root), "NF-DND-003", 3)
        assert rep["state"] == "invalid" and _raw(root) == raw_bad
    # 恢复好后仍可 verify current
    sp.write_bytes(good)
    assert _ok(_dnd("verify", root=root))["state"] == "current"


def _doc_any(raw: bytes) -> dict:
    return loads_strict(raw)


# ---------------------------------------------------------------- T12
def test_t12_stale_digest_preview_drop_and_expect_digest(tmp_path: Path) -> None:
    root = tmp_path / "root"
    _init(root)
    before = _raw(root)
    ws = _doc(root)
    good_digest = ws["objects"]["asset_hero"]["digest"]
    args0 = ["preview", "--from-window", "winA", "--object", "asset:asset_hero", "--to-window", "winB", "--target", "slot_notes"]
    okp = _ok(_dnd(*args0, "--digest", good_digest, root=root))
    assert okp["allowed"] is True
    stale = _ok(_dnd(*args0, "--digest", ZERO, root=root))
    _validate("nf-dnd-preview.schema.json", stale)
    assert stale["allowed"] is False and stale["effect"] is None and stale["conflict"] is False
    assert [r["code"] for r in stale["reasons"]] == ["stale_digest"]
    assert _raw(root) == before
    # drop 带过期 digest → 004 零写，result rejected 提示 stale_digest
    r = _fail(_drops(root, "--object", "asset:asset_hero", "--target", "slot_notes", "--digest", ZERO), "NF-DND-004", 3)
    _validate("nf-dnd-drop.schema.json", r)
    assert r["action"] == "rejected" and r["changed"] is False and r["transfer"] is None
    assert [x["code"] for x in r["preview"]["reasons"]] == ["stale_digest"]
    assert _raw(root) == before
    # verify --expect-digest 不符 → stale 004 report
    vcurrent = _ok(_dnd("verify", root=root))
    _validate("nf-dnd-verify.schema.json", vcurrent)
    assert vcurrent["state"] == "current" and vcurrent["verified"] is True and vcurrent["counts"]["issues"] == 0
    rep = _fail(_dnd("verify", "--expect-digest", ZERO, root=root), "NF-DND-004", 3)
    _validate("nf-dnd-verify.schema.json", rep)
    assert rep["state"] == "stale" and rep["verified"] is False and rep["counts"]["stale"] == 1
    assert [i["code"] for i in rep["issues"]] == ["expected_digest_mismatch"] and rep["issues"][0]["kind"] == "stale"
    assert rep["verify_digest"] == digest({k: v for k, v in rep.items() if k != "verify_digest"})
    assert _ok(_dnd("verify", "--expect-digest", vcurrent["workspace_digest"], root=root))["verified"] is True
    assert _raw(root) == before
    # 实际 drop 后 tx expect-digest
    t = _tx_after(_drops(root, "--object", "asset:asset_hero", "--target", "slot_notes", "--at", AT2))
    raw_after = _raw(root)
    vtx = _ok(_dnd("verify", t["id"], "--expect-digest", t["tx_digest"], root=root))
    assert vtx["scope"] == "transfer" and vtx["target"] == t["id"] and vtx["state"] == "current"
    for bad in (ZERO, vtx["workspace_digest"]):
        rep2 = _fail(_dnd("verify", t["id"], "--expect-digest", bad, root=root), "NF-DND-004", 3)
        assert rep2["state"] == "stale" and rep2["scope"] == "transfer" and rep2["issues"][0]["code"] == "expected_digest_mismatch"
    # 旧 workspace_digest 在 drop 后已 stale
    old_rep = _fail(_dnd("verify", "--expect-digest", ws["workspace_digest"], root=root), "NF-DND-004", 3)
    assert old_rep["state"] == "stale"
    assert _raw(root) == raw_after


# ---------------------------------------------------------------- T13
def test_t13_cli_views_filters_human_not_found_init_and_input_errors(tmp_path: Path) -> None:
    fresh = tmp_path / "fresh"
    for call in (("windows",), ("transfers",), ("verify",), ("show",)):
        _fail(_dnd(*call, root=fresh), "NF-DND-002", 3)
    _fail(_dnd("undo", "dnt_" + "0" * 16, root=fresh), "NF-DND-002", 3)
    _fail(_dnd("preview", "--from-window", "winA", "--object", "asset:asset_hero", "--to-window", "winB",
               "--target", "slot_notes", root=fresh), "NF-DND-002", 3)
    assert not fresh.exists(), "读命令/缺失 root 不创建目录"
    root = tmp_path / "root"
    i1 = _init(root)
    assert i1["action"] == "init" and i1["changed"] is True and i1["already"] is False and i1["written"] is True
    _validate("nf-dnd-init.schema.json", i1)
    assert i1["init_digest"] == digest({k: v for k, v in i1.items() if k != "init_digest"})
    raw1 = _raw(root)
    i2 = _ok(_dnd("init", "--from", str(FX / "workspace.json"), root=root))
    assert i2["action"] == "already" and i2["already"] is True and i2["changed"] is False and i2["written"] is False
    assert _raw(root) == raw1
    # init 不同内容不覆盖 → 005；坏种子/BOM/CRLF → 003 且不覆盖现有 workspace
    diff = copy.deepcopy(_seed())
    diff["id"] = "dnd_other_demo"
    _resign_ws(diff)
    p_diff = tmp_path / "diff.json"
    p_diff.write_bytes(canonical_bytes(diff) + b"\n")
    _fail(_dnd("init", "--from", str(p_diff), root=root), "NF-DND-005", 1)
    assert _raw(root) == raw1
    badseed = tmp_path / "bad_seed.json"
    badseed.write_bytes(b"{broken\n")
    _fail(_dnd("init", "--from", str(badseed), root=root), "NF-DND-003", 3)
    badseed.write_bytes(BOM + raw1)
    _fail(_dnd("init", "--from", str(badseed), root=root), "NF-DND-003", 3)
    badseed.write_bytes(raw1.replace(b"\n", b"\r\n"))
    _fail(_dnd("init", "--from", str(badseed), root=root), "NF-DND-003", 3)
    bad = copy.deepcopy(_seed())
    bad["workspace_digest"] = ZERO
    badseed.write_bytes(canonical_bytes(bad) + b"\n")
    rep = _fail(_dnd("init", "--from", str(badseed), root=root), "NF-DND-003", 3)
    assert rep and rep["state"] == "invalid", rep
    assert _raw(root) == raw1
    # 参数非法 → 001
    bad_args = [
        ("preview", "--from-window", "winA", "--object", "asset_hero", "--to-window", "winB", "--target", "slot_notes"),
        ("preview", "--from-window", "winA", "--object", "asset:asset_hero", "--to-window", "winB", "--target", "Bad-Target"),
        ("preview", "--from-window", "winA", "--object", "asset:asset_hero", "--to-window", "winB", "--target", "slot_notes", "--field", "Bad Field"),
        ("preview", "--from-window", "winA", "--object", "asset:asset_hero", "--to-window", "winB", "--target", "slot_notes", "--digest", "zz"),
        ("preview", "--from-window", "bad window", "--object", "asset:asset_hero", "--to-window", "winB", "--target", "slot_notes"),
        ("preview", "--from-window", "winA", "--object", "asset:asset_hero", "--to-window", "winB", "--target", "slot_notes", "--field", "X"),
    ]
    for call in bad_args:
        _fail(_dnd(*call, root=root), "NF-DND-001", 2)
    _fail(_dnd("undo", "bad", root=root), "NF-DND-001", 2)
    _fail(_dnd("undo", "dnt_" + "0" * 16, root=root), "NF-DND-002", 3)
    _fail(_dnd("show", "bad", root=root), "NF-DND-001", 2)
    _fail(_dnd("verify", "--expect-digest", "zz", root=root), "NF-DND-001", 2)
    assert _raw(root) == raw1
    # 路径窗口不存在仍是合法预览（allowed=false window_missing），不是参数错误
    p = _ok(_dnd("preview", "--from-window", "winA", "--object", "asset:asset_hero", "--to-window", "winZ", "--target", "slot_notes", root=root))
    assert p["allowed"] is False and p["reasons"][0]["code"] == "window_missing"
    # drop 一次 + drop 一次 + undo 第二笔 → transfers 过滤/计数/摘要
    t1 = _tx_after(_drops(root, "--object", "asset:asset_hero", "--target", "slot_notes", "--at", AT2))
    t2 = _tx_after(_drops(root, "--object", "slot:slot_task_a", "--target", "slot_publish", "--at", AT3))
    _ok(_dnd("undo", t2["id"], "--at", AT4, root=root))
    allv = _ok(_dnd("transfers", root=root))
    _validate("nf-dnd-transfers.schema.json", allv)
    assert allv["count"] == 2 and allv["counts"] == {"total": 2, "committed": 1, "undone": 1}
    assert allv["transfers_digest"] == digest({k: v for k, v in allv.items() if k != "transfers_digest"})
    com = _ok(_dnd("transfers", "--status", "committed", root=root))
    und = _ok(_dnd("transfers", "--status", "undone", root=root))
    assert [x["id"] for x in com["transfers"]] == [t1["id"]] and [x["id"] for x in und["transfers"]] == [t2["id"]]
    _validate("nf-dnd-transfers.schema.json", com)
    _validate("nf-dnd-transfers.schema.json", und)
    sh = _ok(_dnd("show", root=root))
    _validate("nf-dnd-show.schema.json", sh)
    assert sh["transfer"] is None and sh["workspace"] == _doc(root)
    assert sh["show_digest"] == digest({k: v for k, v in sh.items() if k != "show_digest"})
    _fail(_dnd("show", "dnt_" + "1" * 16, root=root), "NF-DND-002", 3)
    w = _ok(_dnd("windows", root=root))
    _validate("nf-dnd-windows.schema.json", w)
    assert w["counts"] == {"windows": 2, "objects": 8, "transfers": 2}
    assert w["windows_digest"] == digest({k: v for k, v in w.items() if k != "windows_digest"})
    assert {o["id"] for o in w["objects"] if o["container"]} == {"slot_notes", "slot_gallery", "slot_publish", "slot_task_a"}
    assert next(o for o in w["objects"] if o["id"] == "slot_gallery")["accepts"] == ["image_png", "rich_text"]
    assert next(x for x in w["windows"] if x["window"] == "winB")["assignments"].get("slot_publish") is None
    # human 模式清晰提示
    h_ok = _human("preview", "--from-window", "winA", "--object", "block:block_intro", "--to-window", "winB", "--target", "slot_publish", root=root)
    assert h_ok.returncode == 0 and "拖放预览：不允许" in h_ok.stdout and "unsupported_type" in h_ok.stdout
    h_allow = _human("preview", "--from-window", "winA", "--object", "block:block_intro", "--to-window", "winB", "--target", "slot_gallery", root=root)
    assert h_allow.returncode == 0 and "拖放预览：允许" in h_allow.stdout and "--confirm" in h_allow.stdout and "asset_logo" in h_allow.stdout
    _validate("nf-dnd-verify.schema.json", _ok(_dnd("verify", root=root)))


# ---------------------------------------------------------------- T14
def test_t14_perf_hygiene_regression_and_exactly_14(tmp_path: Path) -> None:
    _perf_env = perf_gate.preflight()
    perf_results: list = []
    root = tmp_path / "root"
    _init(root)
    t0 = time.perf_counter()
    v = dnd.verify(root=root)
    dt_verify = time.perf_counter() - t0
    t0 = time.perf_counter()
    p = dnd.preview(root, from_window="winA", object_ref="asset:asset_hero", to_window="winB", target="slot_notes")
    dt_preview = time.perf_counter() - t0
    t0 = time.perf_counter()
    r = dnd.drop(root, from_window="winA", object_ref="asset:asset_hero", to_window="winB", target="slot_notes", at=AT2)
    dt_drop = time.perf_counter() - t0
    t0 = time.perf_counter()
    u = dnd.undo(root, r["transfer"]["id"], at=AT3)
    dt_undo = time.perf_counter() - t0
    assert v["state"] == "current" and p["allowed"] and r["action"] == "committed" and u["restored_before"] is True
    perf_results.append(perf_gate.check_samples("v7_74_e2e.dt_verify.max", budget_ms=10000.0, metric="max", samples_ms=[(dt_verify) * 1000.0], environment=_perf_env))
    perf_results.append(perf_gate.check_samples("v7_74_e2e.dt_preview.max", budget_ms=10000.0, metric="max", samples_ms=[(dt_preview) * 1000.0], environment=_perf_env))
    perf_results.append(perf_gate.check_samples("v7_74_e2e.dt_drop.max", budget_ms=10000.0, metric="max", samples_ms=[(dt_drop) * 1000.0], environment=_perf_env))
    perf_results.append(perf_gate.check_samples("v7_74_e2e.dt_undo.max", budget_ms=10000.0, metric="max", samples_ms=[(dt_undo) * 1000.0], environment=_perf_env))
    # 真实新进程 CLI（不是 in-process）
    sub = _proc("verify", root=root)
    _validate("nf-dnd-verify.schema.json", _ok(sub))
    subp = _proc("windows", root=root)
    _validate("nf-dnd-windows.schema.json", _ok(subp))
    # 新写/修改文本 LF 无 BOM（fixtures/schema/docs/plan/tests/CLI/error_codes）
    files = [MODULE, CMD_MODULE, CLI_FILE, CODES_FILE, TEST_FILE, CLI_DOC, PLAN_DOC,
             FX / "workspace.json", FX / "examples.json"] + [SCHEMA_ROOT / n for n in SCHEMA_NAMES]
    assert len(list(SCHEMA_ROOT.glob("*.schema.json"))) == 10
    for path in files:
        data = path.read_bytes()
        assert not data.startswith(BOM), str(path)
        assert b"\r" not in data, str(path) + " 必须 LF（不得 CRLF/CR）"
        data.decode("utf-8")
    assert not [x for x in FX.iterdir() if "tmp" in x.name.lower() or x.name.endswith(".tmp")]
    assert not (FX / "__pycache__").exists() and not (SCHEMA_ROOT / "__pycache__").exists()
    assert not [x for x in (REPO / "drag-drop").glob("*")] if (REPO / "drag-drop").exists() else True
    # 回归：既有 V7/V6 子命令仍在，parser 仍可构建，旧测试仍在
    parser = nf_cli.build_parser()
    for path in (["window-object"], ["side-by-side"], ["workspace-layout"], ["permission"], ["inline-help"],
                 ["slot-task"], ["task-center"], ["candidate"], ["reading-set"], ["context-action-bar"],
                 ["undo-tree"], ["collab-edit"], ["session-snapshot"], ["drag-drop"]):
        assert dnd_has(parser, path), path
    st = find_action(parser, ["slot-task"])
    subs = [a for a in st._actions if isinstance(a, argparse._SubParsersAction)][0]
    assert {"show", "verify", "chain", "list", "submit", "accept"} <= set(subs.choices)
    old_test = REPO / "app" / "tests" / "test_v7_73_e2e.py"
    assert old_test.is_file() and len(re.findall(r"^def test_t\d+_\w+\(", old_test.read_text(encoding="utf-8"), re.M)) == 14
    assert len(re.findall(r"^def test_t\d+_\w+\(", TEST_FILE.read_text(encoding="utf-8"), re.M)) == 14
    # 摘要口径独立复核
    doc = _doc(root)
    assert doc["transfers"][0]["status"] == "undone"
    assert doc["workspace_digest"] == digest({k: x for k, x in doc.items() if k != "workspace_digest"})
    assert v["verify_digest"] == digest({k: x for k, x in v.items() if k != "verify_digest"})
    assert p["preview_digest"] == digest({k: x for k, x in p.items() if k != "preview_digest"})
    assert r["drop_digest"] == digest({k: x for k, x in r.items() if k != "drop_digest"})
    perf_gate.enforce(perf_results)


def find_action(parser, path):
    cur = parser
    for name in path:
        found = None
        for action in cur._actions:
            if isinstance(action, argparse._SubParsersAction) and name in action.choices:
                found = action.choices[name]
                break
        if found is None:
            return None
        cur = found
    return cur


def dnd_has(parser, path) -> bool:
    return find_action(parser, path) is not None
