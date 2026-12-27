"""V7-60 单次成本上限（nf-cost-ledger/1）e2e（14 道）。

T01 8 份 closed schema / 夹具摘要复算 / 7 错误码 / 子命令 help / docs §122 / plan §10 / 纯 Python AST / 恰好 14 道；
T02 create order+task 限额、确定性 id/ledger_digest、canonical LF 落盘、幂等、冲突 007、非法/负值/未知 task 零写、订单级模式；
T03 authorize under allowed：remaining/projected/边界恰好等于 limit 仍 allowed、只读零写、非法参数零写；
T04 authorize over denied：which/kind/limit/used/remaining/estimated/projected/over_by/reason，task 与 order 同时生效、多条 breaches、CLI 006；
T05 record 实际 usage：累计 order/by_task totals、failed 的 tokens+cost+error 照记、--usage-id 幂等、坏输入零写；
T06 达线/超限 → limit_reached / stopped + stop{which,kind,limit,used,over_by,at,message,breaches}；overage 如实；境界=恰好达到；
T07 达线/停止后 authorize/record 一律拒绝且零写（fail 也拒），CLI 006，limit_reached 同拒；
T08 bill/status 回看：逐次 usage（含 failed）、per-task subtotal、totals、remaining/overage、stop、history、human、多次一致、只读；
T09 raise 人工闸（confirm/具名人类/reason/机器身份）+ history 旧值 + 提高后仍 stop/逐步恢复 active + CLI；
T10 limit_reached → raise 恢复 active、提高不足仍 halted、恰等于 used 仍 limit_reached、降低/不变拒、超限后 overage；
T11 task limit 与 order limit 同时生效（最严者先触发；任一达线整单停手）；无 task cap 仅订单限额；任务间不串账；
T12 verify/tamper：各类字段篡改（含重算摘要）→ invalid 003，坏 JSON 002，--expect-digest → stale 004，show/status/bill 同样 fail-closed；
T13 CLI：in-process 与真实子进程、--json 单行信封、human、--root 位置、raise/raise-limit 别名、错误码/exit；
T14 性能（120 次 record < 25s 等）、新文本 LF 无 BOM、fixture canonical 摘要、V7-59/V7-58 回归 smoke、无 temp 落盘。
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
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from conftest import CLI_DIR, REPO, SCHEMA_DIR, run_cli_inprocess as run_cli

sys.path.insert(0, str(CLI_DIR))
from nf_app import cli as nf_cli  # noqa: E402
from nf_app import context_budget as cb  # noqa: E402
from nf_app import cost_limit as cl  # noqa: E402
from nf_app import provider_trial as pt  # noqa: E402
from nf_app.canonical import canonical_bytes, digest, sha256_hex  # noqa: E402
from nf_app.errors import AppError  # noqa: E402
import perf_gate

FX = REPO / "app" / "fixtures" / "cost_limit"
ROOT_FX = FX / "root"
EX = json.loads((FX / "examples.json").read_text(encoding="utf-8"))
SCHEMA_ROOT = SCHEMA_DIR / "cost_limit"
CLI_DOC = REPO / "app" / "docs" / "CLI.md"
PLAN_DOC = REPO / ".nf-logs" / "plans" / "2026-12-15_V7-60_COST_LIMIT_TOP_BENCHMARK.md"
MODULE = CLI_DIR / "nf_app" / "cost_limit.py"
CMD_MODULE = CLI_DIR / "nf_app" / "commands" / "cost_limit_cmd.py"
TEST_FILE = Path(__file__).resolve()
LID = EX["ledger_id"]
TA = "att_0123456789abcdef"
TB = "att_fedcba9876543210"
TC = "att_1111111111111111"
ST_TASK = "st_2222222222222222"
AT0 = "2026-12-19T05:59:00Z"
AT1 = "2026-12-19T06:00:01Z"
AT2 = "2026-12-19T06:00:02Z"
AT3 = "2026-12-19T06:00:03Z"
AT4 = "2026-12-19T06:00:04Z"
AT5 = "2026-12-19T06:05:00Z"
AT6 = "2026-12-19T06:06:00Z"
AT7 = "2026-12-19T06:07:00Z"
AT8 = "2026-12-19T06:08:00Z"
USAGE_RE = re.compile(r"^cus_[a-z0-9][a-z0-9_-]{0,31}$")
HEX_RE = re.compile(r"^[0-9a-f]{64}$")
BOM = b"\xef\xbb\xbf"
DRAFT = "https://json-schema.org/draft/2020-12/schema"
TITLES = {
    "doc": "nf-cost-ledger/1", "create": "nf-cost-create/1", "authorize": "nf-cost-authorize/1",
    "record": "nf-cost-record/1", "status": "nf-cost-status/1", "bill": "nf-cost-bill/1",
    "raise": "nf-cost-raise/1", "verify": "nf-cost-verify/1",
}
SUBS = ["create", "authorize", "record", "status", "bill", "raise", "verify"]
CODES = {c["code"]: c for c in json.loads((SCHEMA_DIR / "error_codes.json").read_text(encoding="utf-8"))["codes"]}
CST_CODES = ["NF-CST-%03d" % i for i in range(1, 8)]
FORBIDDEN_IMPORT = {"subprocess", "tempfile", "shutil", "zipfile", "socket", "urllib", "requests", "http",
                    "ftplib", "telnetlib", "openai", "anthropic", "ctypes"}
ZERO = {"tokens": 0, "amount_micro": 0, "tokens_in": 0, "tokens_out": 0, "usage_count": 0, "failed_count": 0}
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
    if root_last:
        base = ["cost-limit"] if human else ["--json", "cost-limit"]
        return _run_argv(base + list(args) + ["--root", str(root)])
    if human:
        return _run_argv(["cost-limit", "--root", str(root)] + list(args))
    return _run_argv(["--json", "cost-limit", "--root", str(root)] + list(args))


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
        v = Draft202012Validator(json.loads((SCHEMA_ROOT / cl.SCHEMA_FILES[key]).read_text(encoding="utf-8")))
        VALIDATORS[key] = v
    return v


def _validate(key: str, doc) -> None:
    errs = sorted(_v(key).iter_errors(doc), key=lambda e: list(map(str, e.absolute_path)))
    assert not errs, (key, [(list(e.absolute_path), e.message[:200]) for e in errs[:5]])


def _copy(tmp_path: Path, name: str = "root") -> Path:
    dst = tmp_path / name
    shutil.copytree(ROOT_FX, dst)
    return dst


def _put(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(canonical_bytes(obj))


def _read(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _tree(root: Path) -> dict:
    if not root.exists():
        return {}
    return {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(root.rglob("*")) if p.is_file()}


def _doc_path(root: Path, lid: str = LID) -> Path:
    return root / "cost-ledgers" / (lid + ".json")


def _doc(root: Path, lid: str = LID) -> dict:
    return _read(_doc_path(root, lid))


def _seal(doc: dict) -> dict:
    doc["ledger_digest"] = digest({k: v for k, v in doc.items() if k != "ledger_digest"})
    return doc


def _rehash_usage(doc: dict, i: int) -> None:
    u = doc["usage"][i]
    u["entry_digest"] = digest({k: v for k, v in u.items() if k != "entry_digest"})


def _rehash_hist(doc: dict, i: int) -> None:
    h = doc["history"][i]
    h["entry_digest"] = digest({k: v for k, v in h.items() if k != "entry_digest"})


def _ledger(tmp_path: Path, name: str, **kw):
    root = tmp_path / name
    opts = dict(order_id="po_v760-" + name, currency="USD", at=AT0)
    opts.update(kw)
    res = cl.create(root, **opts)
    return root, res["id"], res


# --------------------------------------------------------------------------- T01
def test_t01_schema_fixtures_codes_help_docs_ast() -> None:
    assert set(cl.SCHEMA_FILES) == set(TITLES)
    assert len(list(SCHEMA_ROOT.glob("*.json"))) == 8
    for key, title in TITLES.items():
        path = SCHEMA_ROOT / cl.SCHEMA_FILES[key]
        raw = path.read_bytes()
        assert not raw.startswith(BOM) and b"\r\n" not in raw, path
        doc = json.loads(raw.decode("utf-8"))
        assert doc["$schema"] == DRAFT and doc["title"] == title, key
        assert doc["type"] == "object" and doc["additionalProperties"] is False, key
        assert doc.get("required"), key
        Draft202012Validator.check_schema(doc)
    main = json.loads((SCHEMA_ROOT / cl.SCHEMA_FILES["doc"]).read_text(encoding="utf-8"))
    for k in ("schema", "id", "order_id", "currency", "limits", "usage", "totals", "state", "stop", "history", "ledger_digest"):
        assert k in main["properties"], k
    assert main["properties"]["state"]["enum"] == ["active", "limit_reached", "stopped"]
    for name in ("account", "limits", "totals", "stop", "breach", "usage_entry", "history_entry", "actor", "change"):
        assert main["$defs"][name]["additionalProperties"] is False, name
    for code in CST_CODES:
        assert code in CODES and CODES[code]["severity"] == "error" and CODES[code]["message"] and CODES[code]["fix"], code
    assert [CODES[c]["exit"] for c in CST_CODES] == [1, 2, 3, 3, 1, 1, 1]
    for sub in SUBS + ["raise-limit"]:
        res = _run_argv(["cost-limit", sub, "--help"])
        assert res.returncode == 0 and sub in res.stdout, (sub, res.stderr[:300])
    top = _run_argv(["cost-limit", "--help"])
    assert top.returncode == 0
    for sub in SUBS + ["raise-limit"]:
        assert sub in top.stdout, sub
    full = _run_argv(["--help"])
    assert full.returncode == 0 and "cost-limit" in full.stdout
    cli_text = CLI_DOC.read_text(encoding="utf-8")
    bt = chr(96)
    assert "## 122. " + bt + "nf cost-limit" + bt in cli_text and "nf-cost-ledger/1" in cli_text and "MCP/Studio" in cli_text
    plan_text = PLAN_DOC.read_text(encoding="utf-8")
    assert "## 10." in plan_text and "test_v7_60_e2e.py" in plan_text and "14 passed" in plan_text, "plan §10 需记录执行结果与 14 passed"
    for mod in (MODULE, CMD_MODULE):
        tree = ast.parse(mod.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            names: list[str] = []
            if isinstance(node, ast.Import):
                names = [a.name.split(".")[0] for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                names = [node.module.split(".")[0]]
            for n in names:
                assert n not in FORBIDDEN_IMPORT, (mod.name, n)
    # fixture tree: LF/no BOM + sha256/bytes match examples; canonical ledger; schema/verify/bill/status valid
    disk = {p.relative_to(ROOT_FX).as_posix(): p for p in sorted(ROOT_FX.rglob("*")) if p.is_file()}
    assert set(EX["files"]) == set(disk), set(EX["files"]) ^ set(disk)
    for rel, meta in EX["files"].items():
        raw = disk[rel].read_bytes()
        assert hashlib.sha256(raw).hexdigest() == meta["sha256"] and len(raw) == meta["bytes"], rel
        assert not raw.startswith(BOM) and b"\r\n" not in raw, rel
        raw.decode("utf-8")
    ex_raw = (FX / "examples.json").read_bytes()
    assert not ex_raw.startswith(BOM) and b"\r\n" not in ex_raw
    doc = _read(_doc_path(ROOT_FX))
    assert _doc_path(ROOT_FX).read_bytes() == canonical_bytes(doc)
    _validate("doc", doc)
    assert doc["id"] == LID == cl.ledger_id_for(EX["order_id"], EX["currency"])
    assert doc["ledger_digest"] == EX["ledger_digest"] == digest({k: v for k, v in doc.items() if k != "ledger_digest"})
    assert doc["state"] == "stopped" and doc["stop"] == EX["stop"] and doc["totals"] == EX["totals"] and doc["limits"] == EX["limits"]
    assert [u["id"] for u in doc["usage"]] == EX["usage_ids"] and [u["status"] for u in doc["usage"]] == EX["usage_statuses"]
    assert doc["history"][1]["action"] == "raise" and doc["history"][1]["changes"] == EX["raise"]["changes"]
    for u in doc["usage"]:
        assert u["entry_digest"] == digest({k: v for k, v in u.items() if k != "entry_digest"})
        assert HEX_RE.fullmatch(u["entry_digest"]) and USAGE_RE.fullmatch(u["id"])
    rep = cl.verify(ROOT_FX, LID)
    _validate("verify", rep)
    assert rep["state"] == "valid" and rep["valid"] is True and rep["stale"] is False and rep["issues"] == []
    assert all(rep["checks"].values()) and rep["counts"] == {"errors": 0, "stale": 0, "issues": 0}
    bill = cl.bill(ROOT_FX, LID)
    _validate("bill", bill)
    assert bill["bill_digest"] == EX["bill_digest"] and bill["usage_count"] == 4 and bill["state"] == "stopped"
    st = cl.status(ROOT_FX, LID)
    _validate("status", st)
    assert st["status_digest"] == EX["status_digest"] and st["state"] == "stopped" and st["stop"] == EX["stop"]
    tree = ast.parse(TEST_FILE.read_text(encoding="utf-8"))
    tests = [n.name for n in tree.body if isinstance(n, ast.FunctionDef) and n.name.startswith("test_")]
    assert len(tests) == 14, tests


# --------------------------------------------------------------------------- T02
def test_t02_create_order_and_task_limits_deterministic_idempotent(tmp_path: Path) -> None:
    root = tmp_path / "r"
    res = cl.create(
        root, order_id="po_v760-0001", currency="USD", order_tokens=10000, order_amount_micro=500000,
        task_limits={TA: {"tokens": 4000, "amount_micro": 120000}, TB: {"amount_micro": 100000}},
        declared_tasks=[ST_TASK], at=AT0,
    )
    _validate("create", res)
    doc = res["doc"]
    _validate("doc", doc)
    assert res["schema"] == "nf-cost-create/1" and res["action"] == "create"
    assert res["written"] is True and res["already"] is False and res["changed"] is True
    assert doc["schema"] == "nf-cost-ledger/1" and doc["id"] == cl.ledger_id_for("po_v760-0001", "USD") == res["id"]
    assert doc["id"].startswith("cst_") and len(doc["id"]) == 20
    assert res["path"] == "cost-ledgers/" + doc["id"] + ".json"
    assert doc["order_id"] == "po_v760-0001" and doc["currency"] == "USD"
    assert doc["limits"]["order"] == {"tokens": 10000, "amount_micro": 500000}
    assert doc["limits"]["tasks"] == {TA: {"tokens": 4000, "amount_micro": 120000}, TB: {"amount_micro": 100000}, ST_TASK: {}}
    assert doc["state"] == "active" and doc["stop"] is None and doc["usage"] == []
    assert doc["totals"] == {"order": ZERO, "by_task": {}}
    assert res["history_count"] == 1 and res["state"] == "active" and res["totals"] == doc["totals"]
    h = doc["history"][0]
    assert h["seq"] == 1 and h["action"] == "create" and h["by"] == {"id": "system", "kind": "system", "name": "nf cost-limit create"}
    assert h["limits_before"] == {"order": {}, "tasks": {}} and h["limits_after"] == doc["limits"]
    assert h["totals_at"] == doc["totals"] and h["state_before"] == "active" and h["state_after"] == "active"
    got = {(c["scope"], c["task_id"], c["kind"], c["from"], c["to"]) for c in h["changes"]}
    assert got == {
        ("order", None, "tokens", None, 10000), ("order", None, "amount_micro", None, 500000),
        ("task", TA, "tokens", None, 4000), ("task", TA, "amount_micro", None, 120000),
        ("task", TB, "amount_micro", None, 100000),
    }, h["changes"]
    assert h["entry_digest"] == digest({k: v for k, v in h.items() if k != "entry_digest"})
    assert doc["ledger_digest"] == digest({k: v for k, v in doc.items() if k != "ledger_digest"})
    raw = _doc_path(root, doc["id"]).read_bytes()
    assert raw == canonical_bytes(doc) and not raw.startswith(BOM) and b"\r\n" not in raw
    # idempotent re-create (same limits, different at) -> already, zero write
    tree = _tree(root)
    res2 = cl.create(
        root, order_id="po_v760-0001", currency="USD", order_tokens=10000, order_amount_micro=500000,
        task_limits={TA: {"tokens": 4000, "amount_micro": 120000}, TB: {"amount_micro": 100000}},
        declared_tasks=[ST_TASK], at=AT3,
    )
    _validate("create", res2)
    assert res2["written"] is False and res2["already"] is True and res2["changed"] is False and res2["doc"] == doc
    assert _tree(root) == tree
    # same order/currency different limits -> conflict 007 zero write
    _raises("NF-CST-007", lambda: cl.create(root, order_id="po_v760-0001", currency="USD", order_tokens=9999, at=AT0))
    assert _tree(root) == tree
    # same order different currency -> distinct ledger
    other = cl.create(root, order_id="po_v760-0001", currency="EUR", order_tokens=100, at=AT0)
    _validate("create", other)
    assert other["id"] != doc["id"] and other["currency"] == "EUR" and other["state"] == "active"
    # order-only ledger: no declared tasks -> any valid task accepted under order cap
    root2 = tmp_path / "orderonly"
    r2 = cl.create(root2, order_id="po_v760-order", currency="CNY", order_tokens=500, at=AT0)
    assert r2["doc"]["limits"]["tasks"] == {} and r2["id"] != doc["id"]
    a = cl.authorize(root2, r2["id"], task_id=TC, estimated_tokens=500, at=AT1)
    assert a["allowed"] is True and a["remaining"]["task"] == {"tokens": None, "amount_micro": None}
    u = cl.record_usage(root2, r2["id"], task_id=TC, purpose="p", tokens_in=500, at=AT1)
    assert u["state"] == "limit_reached" and u["stop"]["which"] == "order.tokens" and u["stop"]["task_id"] is None
    # declared ledger rejects unknown task zero write
    before = _tree(root)
    _raises("NF-CST-001", lambda: cl.authorize(root, doc["id"], task_id=TC, estimated_tokens=1, at=AT1))
    _raises("NF-CST-001", lambda: cl.record_usage(root, doc["id"], task_id=TC, purpose="p", tokens_in=1, at=AT1))
    assert _tree(root) == before
    # invalid create inputs -> NF-CST-001, zero write (root not created)
    bad_root = tmp_path / "bad"

    def bad(**kw) -> None:
        opts = dict(order_id="po_v760-bad", currency="USD", order_tokens=100, at=AT0)
        opts.update(kw)
        _raises("NF-CST-001", lambda: cl.create(bad_root, **opts))
        assert _tree(bad_root) == {} and not (bad_root / "cost-ledgers").exists()

    bad(order_tokens=None)
    bad(order_tokens=-1)
    bad(order_tokens=1.5)
    bad(order_tokens=True)
    bad(order_tokens="100")
    bad(order_amount_micro=-5)
    bad(order_tokens=None, task_limits={TA: {"tokens": -1}})
    bad(order_tokens=None, task_limits={TA: {"amount_micro": -5}})
    bad(order_tokens=None, task_limits={TA: {"tokens": True}})
    bad(order_tokens=None, task_limits={TA: {"foo": 1}})
    bad(order_tokens=None, task_limits={"not-a-task": {"tokens": 1}})
    bad(order_tokens=None, task_limits={TA: "x"})
    bad(order_tokens=None, declared_tasks=[TA])
    bad(order_tokens=None, declared_tasks=["bad"])
    bad(order_id="PO_BAD")
    bad(order_id="po_a")
    bad(currency="usd")
    bad(currency="US")
    bad(currency="USDT")
    bad(at="2026-12-19 06:00:00")


# --------------------------------------------------------------------------- T03
def test_t03_authorize_allow_under_and_boundary(tmp_path: Path) -> None:
    root, lid, _ = _ledger(tmp_path, "auth-allow", order_tokens=1000, order_amount_micro=100000,
                           task_limits={TA: {"tokens": 600, "amount_micro": 50000}}, at=AT0)
    tree = _tree(root)
    d = cl.authorize(root, lid, task_id=TA, estimated_tokens=500, estimated_cost_micro=30000, at=AT1)
    _validate("authorize", d)
    assert d["schema"] == "nf-cost-authorize/1" and d["allowed"] is True and d["decision"] == "allowed"
    assert d["reason"] == "within_limits" and d["state"] == "active" and d["task_id"] == TA
    assert d["estimated"] == {"tokens": 500, "amount_micro": 30000}
    assert d["used"] == {"order": ZERO, "task": ZERO}
    assert d["remaining"] == {"order": {"tokens": 1000, "amount_micro": 100000}, "task": {"tokens": 600, "amount_micro": 50000}}
    assert d["projected"] == {"order": {"tokens": 500, "amount_micro": 30000}, "task": {"tokens": 500, "amount_micro": 30000}}
    assert d["limit"] is None and d["breaches"] == [] and d["stop"] is None and d["checked_at"] == AT1
    assert d["authorize_digest"] == digest({k: v for k, v in d.items() if k != "authorize_digest"})
    assert "authorize allowed" in d["human"] and "denied" not in d["human"]
    # boundary: projected == limit exactly is still allowed (record after it will halt)
    b = cl.authorize(root, lid, task_id=TA, estimated_tokens=600, estimated_cost_micro=50000, at=AT1)
    _validate("authorize", b)
    assert b["allowed"] is True and b["limit"] is None and b["breaches"] == []
    # zero estimates = check-only
    z = cl.authorize(root, lid, task_id=TA, at=AT1)
    assert z["allowed"] is True and z["estimated"] == {"tokens": 0, "amount_micro": 0} and z["projected"]["task"] == {"tokens": 0, "amount_micro": 0}
    # deterministic repeated call; read-only
    assert cl.authorize(root, lid, task_id=TA, estimated_tokens=500, estimated_cost_micro=30000, at=AT1) == d
    assert _tree(root) == tree
    # after some usage the remaining is computed from actual totals
    cl.record_usage(root, lid, task_id=TA, purpose="outline", tokens_in=250, tokens_out=50, amount_micro=20000, at=AT1)
    d2 = cl.authorize(root, lid, task_id=TA, estimated_tokens=300, estimated_cost_micro=30000, at=AT2)
    _validate("authorize", d2)
    assert d2["allowed"] is True
    assert d2["used"]["order"]["tokens"] == 300 and d2["used"]["order"]["amount_micro"] == 20000
    assert d2["used"]["task"]["tokens"] == 300 and d2["used"]["task"]["amount_micro"] == 20000
    assert d2["remaining"] == {"order": {"tokens": 700, "amount_micro": 80000}, "task": {"tokens": 300, "amount_micro": 30000}}
    assert d2["projected"] == {"order": {"tokens": 600, "amount_micro": 50000}, "task": {"tokens": 600, "amount_micro": 50000}}
    assert d2["limit"] is None and d2["allowed"] is True
    # order-only ledger task remaining null
    root2, lid2, _ = _ledger(tmp_path, "auth-allow2", order_tokens=500, at=AT0)
    d3 = cl.authorize(root2, lid2, task_id=TC, estimated_tokens=500, at=AT1)
    _validate("authorize", d3)
    assert d3["allowed"] is True and d3["remaining"] == {"order": {"tokens": 500, "amount_micro": None}, "task": {"tokens": None, "amount_micro": None}}
    # task with amount-only limit: large token estimate does not breach tokens (no task token cap, no order token cap)
    root3, lid3, _ = _ledger(tmp_path, "auth-allow3", order_tokens=None, task_limits={TB: {"amount_micro": 100}}, at=AT0)
    d4 = cl.authorize(root3, lid3, task_id=TB, estimated_tokens=999999, estimated_cost_micro=100, at=AT1)
    assert d4["allowed"] is True and d4["limit"] is None and d4["breaches"] == []
    # invalid estimate shapes / task / missing ledger / stale / bad at -> zero write
    snap = _tree(root)
    _raises("NF-CST-001", lambda: cl.authorize(root, lid, task_id=TA, estimated_tokens=-1, at=AT2))
    _raises("NF-CST-001", lambda: cl.authorize(root, lid, task_id=TA, estimated_tokens=1.5, at=AT2))
    _raises("NF-CST-001", lambda: cl.authorize(root, lid, task_id=TA, estimated_cost_micro=-5, at=AT2))
    _raises("NF-CST-001", lambda: cl.authorize(root, lid, task_id=TA, estimated_tokens=True, at=AT2))
    _raises("NF-CST-001", lambda: cl.authorize(root, lid, task_id="not-a-task", estimated_tokens=1, at=AT2))
    _raises("NF-CST-001", lambda: cl.authorize(root, lid, task_id=TA, estimated_tokens=1, at="bad"))
    _raises("NF-CST-002", lambda: cl.authorize(root, "cst_" + "0" * 16, task_id=TA, estimated_tokens=1, at=AT2))
    _raises("NF-CST-001", lambda: cl.authorize(root, lid, task_id=TA, estimated_tokens=1, expect_digest="zz", at=AT2))
    _raises("NF-CST-004", lambda: cl.authorize(root, lid, task_id=TA, estimated_tokens=1, expect_digest="0" * 64, at=AT2))
    assert _tree(root) == snap


# --------------------------------------------------------------------------- T04
def test_t04_authorize_denied_over_limit_details(tmp_path: Path) -> None:
    root, lid, _ = _ledger(tmp_path, "auth-deny", order_tokens=1000, order_amount_micro=100000,
                           task_limits={TA: {"tokens": 600, "amount_micro": 50000}}, declared_tasks=[TB], at=AT0)
    cl.record_usage(root, lid, task_id=TA, purpose="outline", tokens_in=400, tokens_out=50, amount_micro=30000, at=AT1)
    snap = _tree(root)
    # task token breach
    d = cl.authorize(root, lid, task_id=TA, estimated_tokens=151, at=AT2)
    _validate("authorize", d)
    assert d["allowed"] is False and d["decision"] == "denied" and d["reason"] == "projected_exceeds_limit" and d["state"] == "active"
    assert d["limit"] == {"which": "task.%s.tokens" % TA, "scope": "task", "task_id": TA, "kind": "tokens", "limit": 600,
                          "used": 450, "remaining": 150, "estimated": 151, "projected": 601, "over_by": 1,
                          "reason": "projected_exceeds_limit"}, d["limit"]
    assert d["breaches"] == [d["limit"]] and d["stop"] is None
    assert d["remaining"] == {"order": {"tokens": 550, "amount_micro": 70000}, "task": {"tokens": 150, "amount_micro": 20000}}
    assert d["projected"] == {"order": {"tokens": 601, "amount_micro": 30000}, "task": {"tokens": 601, "amount_micro": 30000}}
    assert d["authorize_digest"] == digest({k: v for k, v in d.items() if k != "authorize_digest"})
    assert "authorize denied" in d["human"] and "which=task.%s.tokens" % TA in d["human"] and "over_by=1" in d["human"]
    # task amount breach
    d2 = cl.authorize(root, lid, task_id=TA, estimated_cost_micro=20001, at=AT2)
    _validate("authorize", d2)
    assert d2["allowed"] is False and len(d2["breaches"]) == 1
    assert d2["limit"]["which"] == "task.%s.amount_micro" % TA and d2["limit"]["kind"] == "amount_micro"
    assert d2["limit"]["limit"] == 50000 and d2["limit"]["used"] == 30000 and d2["limit"]["remaining"] == 20000
    assert d2["limit"]["estimated"] == 20001 and d2["limit"]["projected"] == 50001 and d2["limit"]["over_by"] == 1
    # two breaches at once (task tokens + task amount), deterministic order tokens first
    d3 = cl.authorize(root, lid, task_id=TA, estimated_tokens=151, estimated_cost_micro=20001, at=AT2)
    _validate("authorize", d3)
    assert d3["allowed"] is False and [b["which"] for b in d3["breaches"]] == ["task.%s.tokens" % TA, "task.%s.amount_micro" % TA]
    assert d3["limit"] == d3["breaches"][0] and [b["over_by"] for b in d3["breaches"]] == [1, 1]
    assert [b["reason"] for b in d3["breaches"]] == ["projected_exceeds_limit", "projected_exceeds_limit"]
    # order token breach for a declared task with no task-specific cap
    d4 = cl.authorize(root, lid, task_id=TB, estimated_tokens=551, at=AT2)
    _validate("authorize", d4)
    assert d4["allowed"] is False and len(d4["breaches"]) == 1
    assert d4["limit"]["which"] == "order.tokens" and d4["limit"]["scope"] == "order" and d4["limit"]["task_id"] is None
    assert d4["limit"]["limit"] == 1000 and d4["limit"]["used"] == 450 and d4["limit"]["remaining"] == 550
    assert d4["limit"]["estimated"] == 551 and d4["limit"]["projected"] == 1001 and d4["limit"]["over_by"] == 1
    # order amount breach for task B
    d5 = cl.authorize(root, lid, task_id=TB, estimated_cost_micro=70001, at=AT2)
    _validate("authorize", d5)
    assert d5["allowed"] is False and d5["limit"]["which"] == "order.amount_micro" and d5["limit"]["kind"] == "amount_micro"
    assert d5["limit"]["limit"] == 100000 and d5["limit"]["used"] == 30000 and d5["limit"]["remaining"] == 70000
    assert d5["limit"]["estimated"] == 70001 and d5["limit"]["projected"] == 100001 and d5["limit"]["over_by"] == 1
    # combined: order tokens + task tokens + task amount breached together (order.limits come first)
    d6 = cl.authorize(root, lid, task_id=TA, estimated_tokens=551, estimated_cost_micro=20001, at=AT2)
    _validate("authorize", d6)
    assert d6["allowed"] is False and [b["which"] for b in d6["breaches"]] == [
        "order.tokens", "task.%s.tokens" % TA, "task.%s.amount_micro" % TA]
    assert d6["limit"] == d6["breaches"][0]
    # exact remaining is allowed (not > limit)
    a = cl.authorize(root, lid, task_id=TA, estimated_tokens=150, estimated_cost_micro=20000, at=AT2)
    assert a["allowed"] is True and a["limit"] is None and a["breaches"] == []
    # order cap stricter than task cap: order.tokens binds first
    root2, lid2, _ = _ledger(tmp_path, "auth-deny2", order_tokens=100, task_limits={TA: {"tokens": 500}}, at=AT0)
    d7 = cl.authorize(root2, lid2, task_id=TA, estimated_tokens=101, at=AT1)
    assert d7["allowed"] is False and [b["which"] for b in d7["breaches"]] == ["order.tokens"]
    assert d7["limit"]["limit"] == 100 and d7["limit"]["used"] == 0 and d7["limit"]["remaining"] == 100
    assert d7["limit"]["projected"] == 101 and d7["limit"]["over_by"] == 1
    assert cl.authorize(root2, lid2, task_id=TA, estimated_tokens=100, at=AT1)["allowed"] is True
    # read-only: all calls above did not touch the ledger
    assert _tree(root) == snap
    # CLI denial -> NF-CST-006 exit1 with full authorize doc as result; zero write
    env = _err(_cli(root, "authorize", lid, "--task", TA, "--estimated-tokens", "151", "--estimated-cost-micro", "20001", "--at", AT2), "NF-CST-006")
    res = env["result"]
    _validate("authorize", res)
    assert res["allowed"] is False and res["schema"] == "nf-cost-authorize/1" and res["limit"]["which"] == "task.%s.tokens" % TA
    assert res["limit"]["over_by"] == 1 and "denied" in env["error"]["message"] and "over_by=1" in env["error"]["message"]
    assert _tree(root) == snap
    good = _ok(_cli(root, "authorize", lid, "--task", TA, "--estimated-tokens", "150", "--estimated-cost-micro", "20000", "--at", AT2))
    _validate("authorize", good)
    assert good["allowed"] is True and good["limit"] is None
    assert _tree(root) == snap


# --------------------------------------------------------------------------- T05
def test_t05_record_actual_usage_totals_and_failed_costs(tmp_path: Path) -> None:
    root, lid, _ = _ledger(tmp_path, "record", order_tokens=100000, order_amount_micro=10000000,
                           task_limits={TA: {"tokens": 50000, "amount_micro": 5000000}}, declared_tasks=[TB], at=AT0)
    r1 = cl.record_usage(root, lid, task_id=TA, purpose="outline", provider="provider-a", ref_text="trial:tr-a",
                         tokens_in=1200, tokens_out=300, amount_micro=36000, at=AT1)
    _validate("record", r1)
    u = r1["usage"]
    _validate("doc", r1["doc"])
    assert r1["schema"] == "nf-cost-record/1" and r1["action"] == "record"
    assert r1["written"] is True and r1["already"] is False and r1["changed"] is True
    assert r1["state_before"] == "active" and r1["state"] == "active" and r1["stop_triggered"] is False and r1["stop"] is None
    assert u["id"] == r1["usage_id"] and USAGE_RE.fullmatch(u["id"])
    assert u["task_id"] == TA and u["purpose"] == "outline" and u["provider"] == "provider-a" and u["ref"] == "trial:tr-a"
    assert u["status"] == "succeeded" and "error" not in u and u["tokens_in"] == 1200 and u["tokens_out"] == 300 and u["tokens"] == 1500
    assert u["amount_micro"] == 36000 and u["at"] == AT1
    assert u["entry_digest"] == digest({k: v for k, v in u.items() if k != "entry_digest"})
    acct1 = {"tokens": 1500, "amount_micro": 36000, "tokens_in": 1200, "tokens_out": 300, "usage_count": 1, "failed_count": 0}
    assert r1["totals"] == {"order": acct1, "by_task": {TA: acct1}}
    assert r1["remaining"]["order"] == {"tokens": 98500, "amount_micro": 9964000}
    assert r1["remaining"]["by_task"][TA] == {"tokens": 48500, "amount_micro": 4964000}
    assert r1["overage"]["order"] == {"tokens": 0, "amount_micro": 0}
    assert r1["ledger_digest_before"] != r1["ledger_digest"] and r1["usage_count"] == 1
    assert r1["record_digest"] == digest({k: v for k, v in r1.items() if k != "record_digest"})
    assert _doc_path(root, lid).read_bytes() == canonical_bytes(r1["doc"])
    # failed call: error required + tokens/cost still counted
    r2 = cl.record_usage(root, lid, task_id=TA, purpose="outline.retry", provider="provider-b",
                         tokens_in=700, tokens_out=100, amount_micro=42000, status="failed", error="provider timeout", at=AT2)
    _validate("record", r2)
    u2 = r2["usage"]
    assert u2["status"] == "failed" and u2["error"] == "provider timeout" and u2["tokens"] == 800 and u2["amount_micro"] == 42000
    assert r2["totals"]["order"] == {"tokens": 2300, "amount_micro": 78000, "tokens_in": 1900, "tokens_out": 400,
                                     "usage_count": 2, "failed_count": 1}
    assert r2["totals"]["by_task"][TA]["failed_count"] == 1 and r2["totals"]["by_task"][TA]["tokens"] == 2300
    assert r2["state"] == "active" and r2["stop"] is None
    # another task's usage updates order + own subtotal only
    r3 = cl.record_usage(root, lid, task_id=TB, purpose="draft", tokens_in=900, tokens_out=250, amount_micro=36000, at=AT3)
    assert r3["totals"]["by_task"][TB] == {"tokens": 1150, "amount_micro": 36000, "tokens_in": 900, "tokens_out": 250,
                                           "usage_count": 1, "failed_count": 0}
    assert r3["totals"]["by_task"][TA] == r2["totals"]["by_task"][TA]
    assert r3["totals"]["order"] == {"tokens": 3450, "amount_micro": 114000, "tokens_in": 2800, "tokens_out": 650,
                                     "usage_count": 3, "failed_count": 1}
    assert r3["state"] == "active" and r3["remaining"]["by_task"][TB] == {"tokens": None, "amount_micro": None}
    # explicit usage id: same content -> already zero write; different content -> 007 zero write
    r4 = cl.record_usage(root, lid, task_id=TA, purpose="outline", tokens_in=10, tokens_out=5, amount_micro=100,
                         usage_id="cus_retry_0001", at=AT4)
    _validate("record", r4)
    assert r4["written"] is True and r4["already"] is False and r4["usage"]["id"] == "cus_retry_0001"
    tree1 = _tree(root)
    r4b = cl.record_usage(root, lid, task_id=TA, purpose="outline", tokens_in=10, tokens_out=5, amount_micro=100,
                          usage_id="cus_retry_0001", at=AT4)
    _validate("record", r4b)
    assert r4b["written"] is False and r4b["already"] is True and r4b["changed"] is False and r4b["stop_triggered"] is False
    assert r4b["doc"] == r4["doc"] and r4b["usage"] == r4["usage"] and r4b["usage_count"] == 4 and _tree(root) == tree1
    _raises("NF-CST-007", lambda: cl.record_usage(root, lid, task_id=TA, purpose="outline", tokens_in=11, tokens_out=5,
                                                  amount_micro=100, usage_id="cus_retry_0001", at=AT4))
    assert _tree(root) == tree1
    # invalid usage args -> NF-CST-001/004, zero write
    snap = _tree(root)

    def bad(**kw) -> None:
        opts = dict(task_id=TA, purpose="outline", tokens_in=10, at=AT5)
        opts.update(kw)
        _raises(kw.pop("_code", "NF-CST-001"), lambda: cl.record_usage(root, lid, **{k: v for k, v in opts.items() if not k.startswith("_")}))

    bad(tokens_in=0, tokens_out=0, amount_micro=0)
    bad(tokens_in=-1)
    bad(tokens_out=-1)
    bad(amount_micro=-1)
    bad(tokens_in=1.5)
    bad(tokens_in=True)
    bad(purpose="")
    bad(purpose="x" * 121)
    bad(status="done")
    bad(status="failed", error=None)
    bad(status="failed", error="   ")
    bad(status="succeeded", error="should not be here")
    bad(status="failed", error="x" * 2001)
    bad(usage_id="bad")
    bad(task_id=TC)
    bad(task_id="bad")
    bad(at="bad")
    bad(expect_digest="zz")
    bad(expect_digest="0" * 64, _code="NF-CST-004")
    assert _tree(root) == snap
    _raises("NF-CST-002", lambda: cl.record_usage(root, "cst_" + "0" * 16, task_id=TA, purpose="x", tokens_in=1, at=AT5))
    rep = cl.verify(root, lid)
    _validate("verify", rep)
    assert rep["state"] == "valid" and rep["issues"] == [] and rep["ledger_state"] == "active"


# --------------------------------------------------------------------------- T06
def test_t06_reach_limit_stops_with_explanation(tmp_path: Path) -> None:
    root, lid, _ = _ledger(tmp_path, "reach", order_tokens=1000, order_amount_micro=100000,
                           task_limits={TA: {"tokens": 600, "amount_micro": 50000}}, declared_tasks=[TB], at=AT0)
    cl.record_usage(root, lid, task_id=TA, purpose="outline", tokens_in=300, tokens_out=150, amount_micro=30000, at=AT1)
    u = cl.record_usage(root, lid, task_id=TA, purpose="revise", tokens_in=120, tokens_out=30, amount_micro=20000, at=AT2)
    _validate("record", u)
    assert u["state_before"] == "active" and u["state"] == "limit_reached" and u["stop_triggered"] is True
    st = u["stop"]
    assert st["which"] == "task.%s.tokens" % TA and st["scope"] == "task" and st["task_id"] == TA and st["kind"] == "tokens"
    assert st["limit"] == 600 and st["used"] == 600 and st["over_by"] == 0 and st["at"] == AT2
    assert [b["which"] for b in st["breaches"]] == ["task.%s.tokens" % TA, "task.%s.amount_micro" % TA]
    assert all(b["over_by"] == 0 and b["remaining"] == 0 and b["used"] == b["limit"] for b in st["breaches"])
    assert "used=600" in st["message"] and "limit=600" in st["message"] and "已达上限" in st["message"] and "raise" in st["message"]
    acct = {"tokens": 600, "amount_micro": 50000, "tokens_in": 420, "tokens_out": 180, "usage_count": 2, "failed_count": 0}
    assert u["totals"] == {"order": acct, "by_task": {TA: acct}}
    assert u["overage"] == {"order": {"tokens": 0, "amount_micro": 0}, "by_task": {TA: {"tokens": 0, "amount_micro": 0}, TB: {"tokens": 0, "amount_micro": 0}}}
    assert u["remaining"]["order"] == {"tokens": 400, "amount_micro": 50000}
    assert u["remaining"]["by_task"][TA] == {"tokens": 0, "amount_micro": 0}
    assert u["human"].startswith("usage recorded") and "limit_reached" in u["human"] and "STOP which=task.%s.tokens" % TA in u["human"]
    stt = cl.status(root, lid)
    _validate("status", stt)
    assert stt["state"] == "limit_reached" and stt["active"] is False and stt["accepts_spend"] is False and stt["stop"] == st
    tv = stt["by_task"][TA]
    assert tv["own_state"] == "limit_reached" and tv["can_spend"] is False and tv["remaining"] == {"tokens": 0, "amount_micro": 0}
    assert tv["overage"] == {"tokens": 0, "amount_micro": 0} and tv["effective_remaining"] == {"tokens": 0, "amount_micro": 0}
    assert stt["by_task"][TB]["can_spend"] is False
    # order-level exact reach -> limit_reached with order.tokens stop
    root2, lid2, _ = _ledger(tmp_path, "reach-order", order_tokens=1000, at=AT0)
    u2 = cl.record_usage(root2, lid2, task_id=TC, purpose="single", tokens_in=800, tokens_out=200, amount_micro=1, at=AT1)
    _validate("record", u2)
    s2 = u2["stop"]
    assert u2["state"] == "limit_reached" and s2["which"] == "order.tokens" and s2["scope"] == "order" and s2["task_id"] is None
    assert s2["kind"] == "tokens" and s2["limit"] == 1000 and s2["used"] == 1000 and s2["over_by"] == 0 and s2["at"] == AT1
    assert [b["which"] for b in s2["breaches"]] == ["order.tokens"]
    assert u2["remaining"]["order"] == {"tokens": 0, "amount_micro": None} and u2["overage"]["order"] == {"tokens": 0, "amount_micro": 0}
    # overage -> stopped with truthful overage; remaining clamps to 0
    root3, lid3, _ = _ledger(tmp_path, "over", order_tokens=None, order_amount_micro=10000, at=AT0)
    u3 = cl.record_usage(root3, lid3, task_id=TC, purpose="call", tokens_in=100, tokens_out=50, amount_micro=12000, at=AT1)
    _validate("record", u3)
    s3 = u3["stop"]
    assert u3["state"] == "stopped" and u3["stop_triggered"] is True
    assert s3["which"] == "order.amount_micro" and s3["kind"] == "amount_micro" and s3["limit"] == 10000 and s3["used"] == 12000
    assert s3["over_by"] == 2000 and s3["at"] == AT1 and s3["task_id"] is None
    assert [b["which"] for b in s3["breaches"]] == ["order.amount_micro"] and s3["breaches"][0]["over_by"] == 2000
    assert u3["totals"]["order"]["amount_micro"] == 12000  # overage recorded truthfully
    assert u3["overage"]["order"] == {"tokens": 0, "amount_micro": 2000}
    assert u3["remaining"]["order"] == {"tokens": None, "amount_micro": 0}
    assert "已超限" in s3["message"] and "12000" in s3["message"] and "10000" in s3["message"] and "2000" in s3["message"] and "raise" in s3["message"]
    st3 = cl.status(root3, lid3)
    assert st3["state"] == "stopped" and st3["stop"] == s3 and st3["overage"]["order"]["amount_micro"] == 2000
    bl3 = cl.bill(root3, lid3)
    assert bl3["overage"]["order"]["amount_micro"] == 2000 and bl3["stop"] == s3 and bl3["usage"][0]["amount_micro"] == 12000
    for r, l in ((root, lid), (root2, lid2), (root3, lid3)):
        rep = cl.verify(r, l)
        _validate("verify", rep)
        assert rep["state"] == "valid" and rep["issues"] == []
        assert cl.bill(r, l)["stop"] == cl.status(r, l)["stop"]


# --------------------------------------------------------------------------- T07
def test_t07_after_stop_authorize_and_record_denied_zero_write(tmp_path: Path) -> None:
    root = _copy(tmp_path)
    st0 = _doc(root)["stop"]
    snap = _tree(root)
    # authorize denied already_stopped with which/limit/used/over_by explanation
    a = cl.authorize(root, LID, task_id=TA, estimated_tokens=1, estimated_cost_micro=1, at=AT5)
    _validate("authorize", a)
    lim = a["limit"]
    assert a["allowed"] is False and a["decision"] == "denied" and a["reason"] == "already_stopped" and a["state"] == "stopped"
    assert lim["which"] == EX["expected"]["stop_which"] == "task.%s.tokens" % TA
    assert lim["kind"] == "tokens" and lim["limit"] == 4000 and lim["used"] == 4120 and lim["remaining"] == 0
    assert lim["over_by"] == 120 and lim["reason"] == "already_stopped" and lim["estimated"] == 1 and lim["projected"] == 4121
    assert [b["which"] for b in a["breaches"]] == ["task.%s.tokens" % TA, "task.%s.amount_micro" % TA]
    assert a["stop"] == st0 and a["authorize_digest"] == digest({k: v for k, v in a.items() if k != "authorize_digest"})
    assert "authorize denied" in a["human"] and "already_stopped" in a["human"] and "STOP which=" in a["human"]
    # zero estimate is also denied (no spend allowed)
    z = cl.authorize(root, LID, task_id=TA, at=AT5)
    assert z["allowed"] is False and z["reason"] == "already_stopped" and z["limit"]["which"] == lim["which"]
    # another declared task is also denied (whole ledger halted)
    ab = cl.authorize(root, LID, task_id=TB, estimated_tokens=1, at=AT5)
    assert ab["allowed"] is False and ab["reason"] == "already_stopped" and ab["state"] == "stopped"
    assert ab["limit"]["which"] == "task.%s.tokens" % TA and ab["estimated"]["tokens"] == 1
    assert _tree(root) == snap
    # record denied: success attempt and failed attempt alike -> NF-CST-006, zero write
    for call in (
        lambda: cl.record_usage(root, LID, task_id=TA, purpose="more", tokens_in=1, amount_micro=1, at=AT5),
        lambda: cl.record_usage(root, LID, task_id=TB, purpose="more", tokens_in=1, at=AT5),
        lambda: cl.record_usage(root, LID, task_id=TA, purpose="failed", tokens_in=1, status="failed", error="timeout", at=AT5),
    ):
        e = _raises("NF-CST-006", call)
        assert e.exit == 1 and e.result["allowed"] is False and e.result["reason"] == "already_stopped"
        _validate("authorize", e.result)
        assert "record 拒绝且零写" in e.message and "raise" in e.message
    assert _tree(root) == snap
    stt = cl.status(root, LID)
    assert stt["usage_count"] == 4 and stt["state"] == "stopped" and stt["stop"] == st0 and stt["ledger_digest"] == EX["ledger_digest"]
    # CLI deny paths: authorize/record -> NF-CST-006 exit1, result is structured denial, zero write
    env = _err(_cli(root, "authorize", LID, "--task", TA, "--estimated-tokens", "1", "--at", AT5), "NF-CST-006")
    _validate("authorize", env["result"])
    assert env["result"]["reason"] == "already_stopped" and env["result"]["limit"]["which"] == lim["which"]
    env2 = _err(_cli(root, "record", LID, "--task", TA, "--purpose", "more", "--tokens-in", "1", "--at", AT5), "NF-CST-006")
    _validate("authorize", env2["result"])
    assert env2["result"]["allowed"] is False and "已停止" in env2["error"]["message"] and "record 拒绝且零写" in env2["error"]["message"]
    assert _tree(root) == snap
    # limit_reached (exact) also denies everything afterwards
    root2, lid2, _ = _ledger(tmp_path, "reached-deny", order_tokens=100, at=AT0)
    cl.record_usage(root2, lid2, task_id=TC, purpose="x", tokens_in=100, at=AT1)
    snap2 = _tree(root2)
    a2 = cl.authorize(root2, lid2, task_id=TC, at=AT2)
    _validate("authorize", a2)
    assert a2["allowed"] is False and a2["reason"] == "already_stopped" and a2["state"] == "limit_reached"
    assert a2["limit"]["which"] == "order.tokens" and a2["limit"]["over_by"] == 0 and a2["limit"]["reason"] == "already_stopped"
    e = _raises("NF-CST-006", lambda: cl.record_usage(root2, lid2, task_id=TC, purpose="x", tokens_in=1, at=AT2))
    assert e.result["state"] == "limit_reached" and e.result["reason"] == "already_stopped"
    assert _tree(root2) == snap2


# --------------------------------------------------------------------------- T08
def test_t08_bill_review_itemized_subtotals_totals_remaining_stop(tmp_path: Path) -> None:
    root = _copy(tmp_path)
    doc = _doc(root)
    bill = cl.bill(root, LID)
    _validate("bill", bill)
    assert bill["schema"] == "nf-cost-bill/1" and bill["id"] == LID and bill["order_id"] == EX["order_id"]
    assert bill["currency"] == "USD" and bill["integrity"] == "valid" and bill["path"] == EX["ledger_path"]
    assert bill["state"] == "stopped" and bill["active"] is False and bill["accepts_spend"] is False
    assert bill["usage_count"] == 4 and bill["failed_usage_count"] == 1
    assert [u["id"] for u in bill["usage"]] == EX["usage_ids"] and [u["status"] for u in bill["usage"]] == EX["usage_statuses"]
    assert bill["usage"] == doc["usage"]
    failed = bill["usage"][1]
    assert failed["status"] == "failed" and failed["error"] == "provider timeout" and failed["provider"] == "provider-b"
    assert failed["tokens_in"] == 700 and failed["tokens_out"] == 100 and failed["tokens"] == 800 and failed["amount_micro"] == 42000
    assert failed["id"] == EX["failed_usage_id"] and failed["purpose"] == "outline.retry"
    assert bill["totals"] == EX["totals"] and bill["limits"] == EX["limits"]
    assert bill["totals"]["order"] == {"tokens": 5270, "amount_micro": 162000, "tokens_in": 4200, "tokens_out": 1070,
                                       "usage_count": 4, "failed_count": 1}
    assert bill["totals"]["by_task"][TA] == EX["expected"]["task_a_totals"] == {
        "tokens": 4120, "amount_micro": 126000, "tokens_in": 3300, "tokens_out": 820, "usage_count": 3, "failed_count": 1}
    assert bill["totals"]["by_task"][TB] == EX["expected"]["task_b_totals"] == {
        "tokens": 1150, "amount_micro": 36000, "tokens_in": 900, "tokens_out": 250, "usage_count": 1, "failed_count": 0}
    tv = bill["by_task"][TA]
    assert tv["declared"] is True and tv["usage_count"] == 3 and tv["failed_count"] == 1 and tv["tokens"] == 4120 and tv["amount_micro"] == 126000
    assert tv["limits"] == {"tokens": 4000, "amount_micro": 120000} and tv["remaining"] == {"tokens": 0, "amount_micro": 0}
    assert tv["overage"] == {"tokens": 120, "amount_micro": 6000} and tv["own_state"] == "stopped" and tv["can_spend"] is False
    assert tv["effective_remaining"] == {"tokens": 0, "amount_micro": 0}
    tbv = bill["by_task"][TB]
    assert tbv["declared"] is True and tbv["usage_count"] == 1 and tbv["failed_count"] == 0 and tbv["tokens"] == 1150 and tbv["amount_micro"] == 36000
    assert tbv["limits"] == {"tokens": None, "amount_micro": 100000} and tbv["remaining"] == {"tokens": None, "amount_micro": 64000}
    assert tbv["overage"] == {"tokens": 0, "amount_micro": 0} and tbv["own_state"] == "active" and tbv["can_spend"] is False
    assert tbv["effective_remaining"] == {"tokens": 4730, "amount_micro": 64000}
    assert bill["remaining"]["order"] == {"tokens": 4730, "amount_micro": 338000}
    assert bill["remaining"]["by_task"] == {TA: {"tokens": 0, "amount_micro": 0}, TB: {"tokens": None, "amount_micro": 64000}}
    assert bill["overage"]["order"] == {"tokens": 0, "amount_micro": 0}
    assert bill["overage"]["by_task"] == {TA: {"tokens": 120, "amount_micro": 6000}, TB: {"tokens": 0, "amount_micro": 0}}
    assert bill["stop"] == EX["stop"] == doc["stop"]
    assert bill["stop"]["which"] == EX["expected"]["stop_which"] and bill["stop"]["used"] == 4120 and bill["stop"]["limit"] == 4000
    assert bill["stop"]["over_by"] == 120 and bill["stop"]["at"] == "2026-12-19T06:03:00Z"
    assert "已超限" in bill["stop"]["message"] and "raise" in bill["stop"]["message"]
    assert bill["history"] == doc["history"] and bill["history_count"] == 2
    h = bill["history"][1]
    assert h["action"] == "raise" and h["by"]["kind"] == "human" and h["by"]["id"] == "alice" and h["reason"] == EX["raise"]["reason"]
    assert h["changes"] == EX["raise"]["changes"] and h["limits_before"]["order"]["tokens"] == 5000 and h["limits_after"]["order"]["tokens"] == 10000
    assert h["state_before"] == "active" and h["state_after"] == "active"
    human = bill["human"]
    for token in ("cost-ledger bill", LID, TA, TB, "failed", "provider timeout", "which=task.%s.tokens" % TA,
                  "overage", "subtotal task", "raise", "alice", "state=stopped", "cus_"):
        assert token in human, token
    assert bill["bill_digest"] == digest({k: v for k, v in bill.items() if k != "bill_digest"}) == EX["bill_digest"]
    # repeated review is identical (no current timestamp in bill/status)
    bill2 = cl.bill(root, LID)
    assert bill2 == bill and bill2["bill_digest"] == bill["bill_digest"]
    _validate("bill", bill2)
    st1 = cl.status(root, LID)
    st2 = cl.status(root, LID)
    _validate("status", st1)
    assert st1 == st2 and st1["status_digest"] == digest({k: v for k, v in st1.items() if k != "status_digest"}) == EX["status_digest"]
    assert st1["state"] == "stopped" and st1["stop"] == EX["stop"] and st1["history"] == doc["history"]
    assert st1["by_task"] == bill["by_task"] and st1["remaining"] == bill["remaining"] and st1["overage"] == bill["overage"]
    assert st1["human"].startswith("cost-ledger status") and "STOP which=" in st1["human"] and "overage:" in st1["human"]
    snap = _tree(root)
    cl.bill(root, LID)
    cl.status(root, LID)
    assert _tree(root) == snap
    # active ledger bill: itemized usage with stop none, subtotal can_spend true
    root2, lid2, _ = _ledger(tmp_path, "bill-active", order_tokens=1000, order_amount_micro=100000,
                             task_limits={TA: {"tokens": 600}}, at=AT0)
    cl.record_usage(root2, lid2, task_id=TA, purpose="outline", tokens_in=100, tokens_out=20, amount_micro=1000, at=AT1)
    bl = cl.bill(root2, lid2)
    _validate("bill", bl)
    assert bl["state"] == "active" and bl["stop"] is None and bl["active"] is True and bl["accepts_spend"] is True
    assert bl["usage_count"] == 1 and len(bl["usage"]) == 1
    assert bl["usage"][0]["task_id"] == TA and bl["usage"][0]["status"] == "succeeded" and bl["usage"][0]["tokens"] == 120
    assert bl["by_task"][TA]["can_spend"] is True and bl["by_task"][TA]["own_state"] == "active"
    assert bl["remaining"]["by_task"][TA] == {"tokens": 480, "amount_micro": None}
    assert "stop=none" in bl["human"]
    _validate("status", cl.status(root2, lid2))


# --------------------------------------------------------------------------- T09
def test_t09_raise_gate_history_and_resume(tmp_path: Path) -> None:
    root = _copy(tmp_path)
    base = _doc(root)
    snap = _tree(root)
    reason = "追加额度以继续收尾"

    def good(**kw):
        opts = dict(confirm=True, by="alice", reason=reason, at=AT5)
        opts.update(kw)
        return cl.raise_limits(root, LID, **opts)

    # gate / policy refusals zero write
    gate_cases = [
        dict(confirm=False, order_tokens=11000), dict(confirm=None, order_tokens=11000),
        dict(by=None, order_tokens=11000), dict(by="", order_tokens=11000), dict(by="   ", order_tokens=11000),
        dict(by="gpt-4", order_tokens=11000), dict(by="ai:reviewer", order_tokens=11000), dict(by="bot", order_tokens=11000),
        dict(by={"id": "ai", "kind": "system", "name": "auto"}, order_tokens=11000),
        dict(by={"id": "bot", "kind": "human", "name": "x"}, order_tokens=11000),
        dict(by={"id": "alice", "kind": "model", "name": "alice"}, order_tokens=11000),
        dict(reason=None, order_tokens=11000), dict(reason="   ", order_tokens=11000), dict(reason="x" * 1001, order_tokens=11000),
    ]
    for kw in gate_cases:
        _raises("NF-CST-005", lambda kw=kw: good(**kw))
    no_change = [
        dict(order_tokens=10000), dict(order_tokens=9000), dict(order_tokens=4000),
        dict(order_amount_micro=500000), dict(order_amount_micro=100), dict(task_tokens={TA: 4000}),
        dict(task_tokens={TA: 3999}), dict(task_amounts={TA: 120000}), dict(task_amounts={TA: 100000}),
    ]
    for kw in no_change:
        _raises("NF-CST-005", lambda kw=kw: good(**kw))
    invalid_cases = [
        dict(), dict(order_tokens=-1), dict(task_tokens={TB: 5000}), dict(task_tokens={TC: 5000}),
        dict(task_tokens={TA: -1}), dict(task_tokens={"bad": 5000}), dict(order_tokens=11000, at="bad"),
        dict(order_tokens=11000, expect_digest="zz"),
    ]
    for kw in invalid_cases:
        _raises("NF-CST-001", lambda kw=kw: good(**kw))
    _raises("NF-CST-004", lambda: good(order_tokens=11000, expect_digest="0" * 64))
    assert _tree(root) == snap and cl.status(root, LID)["usage_count"] == 4
    # raise order tokens only -> still stopped by task token cap
    r1 = good(order_tokens=11000)
    _validate("raise", r1)
    assert r1["schema"] == "nf-cost-raise/1" and r1["action"] == "raise" and r1["written"] is True and r1["already"] is False
    assert r1["state_before"] == "stopped" and r1["state"] == "stopped" and r1["resumed"] is False and r1["still_stopped"] is True
    assert r1["stop"]["which"] == "task.%s.tokens" % TA and r1["stop"]["limit"] == 4000 and r1["stop"]["over_by"] == 120 and r1["stop"]["at"] == AT5
    assert r1["changes"] == [{"scope": "order", "task_id": None, "kind": "tokens", "from": 10000, "to": 11000}]
    assert r1["history_count"] == 3
    h = r1["history_entry"]
    assert h["seq"] == 3 and h["action"] == "raise" and h["by"] == {"id": "alice", "kind": "human", "name": "alice"}
    assert h["reason"] == reason and h["changes"] == r1["changes"] and h["limits_before"]["order"]["tokens"] == 10000
    assert h["limits_after"]["order"]["tokens"] == 11000 and h["totals_at"] == r1["totals"] and h["state_before"] == "stopped" and h["state_after"] == "stopped"
    assert h["entry_digest"] == digest({k: v for k, v in h.items() if k != "entry_digest"})
    assert r1["doc"]["history"][:2] == base["history"] and r1["doc"]["history"][2] == h  # old entries untouched
    assert r1["limits"]["tasks"] == base["limits"]["tasks"]
    assert r1["remaining"]["order"] == {"tokens": 5730, "amount_micro": 338000}
    assert cl.verify(root, LID)["state"] == "valid"
    # raise task tokens to 4200 -> token breach cleared but amount still over -> stopped on amount
    r2 = good(task_tokens={TA: 4200}, at=AT6)
    _validate("raise", r2)
    assert r2["state_before"] == "stopped" and r2["state"] == "stopped" and r2["resumed"] is False and r2["still_stopped"] is True
    assert r2["stop"]["which"] == "task.%s.amount_micro" % TA and r2["stop"]["task_id"] == TA and r2["stop"]["kind"] == "amount_micro"
    assert r2["stop"]["limit"] == 120000 and r2["stop"]["used"] == 126000 and r2["stop"]["over_by"] == 6000 and r2["stop"]["at"] == AT6
    assert r2["changes"] == [{"scope": "task", "task_id": TA, "kind": "tokens", "from": 4000, "to": 4200}]
    assert r2["history_entry"]["seq"] == 4 and r2["history_entry"]["by"]["kind"] == "human"
    assert r2["remaining"]["by_task"][TA] == {"tokens": 80, "amount_micro": 0}
    assert r2["overage"]["by_task"][TA] == {"tokens": 0, "amount_micro": 6000}
    # raise task amount to 130000 -> now used < all limits -> active/resumed
    r3 = good(task_amounts={TA: 130000}, by={"id": "alice", "kind": "human", "name": "Alice", "role": "owner"}, at=AT7)
    _validate("raise", r3)
    assert r3["state_before"] == "stopped" and r3["state"] == "active" and r3["resumed"] is True and r3["still_stopped"] is False and r3["stop"] is None
    assert r3["changes"] == [{"scope": "task", "task_id": TA, "kind": "amount_micro", "from": 120000, "to": 130000}]
    assert r3["history_entry"]["by"] == {"id": "alice", "kind": "human", "name": "Alice", "role": "owner"} and r3["history_count"] == 5
    assert r3["remaining"]["order"] == {"tokens": 5730, "amount_micro": 338000}
    assert r3["remaining"]["by_task"][TA] == {"tokens": 80, "amount_micro": 4000}
    assert r3["overage"]["by_task"][TA] == {"tokens": 0, "amount_micro": 0}
    assert r3["doc"]["history"][:4] == r2["doc"]["history"]
    assert r3["human"].startswith("raise limits") and "resumed=True" in r3["human"] and "state stopped -> active" in r3["human"]
    for seq, kind, frm, to in ((3, "tokens", 10000, 11000), (4, "tokens", 4000, 4200), (5, "amount_micro", 120000, 130000)):
        hh = r3["doc"]["history"][seq - 1]
        assert hh["seq"] == seq and hh["changes"][0]["kind"] == kind and hh["changes"][0]["from"] == frm and hh["changes"][0]["to"] == to
        assert hh["by"]["kind"] == "human" and hh["reason"] == reason and HEX_RE.fullmatch(hh["entry_digest"])
    rep = cl.verify(root, LID)
    _validate("verify", rep)
    assert rep["state"] == "valid" and rep["ledger_state"] == "active" and rep["issues"] == [], rep["issues"]
    # after resume: authorize boundary against new limits
    a = cl.authorize(root, LID, task_id=TA, estimated_tokens=80, estimated_cost_micro=4000, at=AT8)
    _validate("authorize", a)
    assert a["allowed"] is True and a["remaining"]["task"] == {"tokens": 80, "amount_micro": 4000}
    a2 = cl.authorize(root, LID, task_id=TA, estimated_tokens=81, estimated_cost_micro=4000, at=AT8)
    assert a2["allowed"] is False and a2["limit"]["which"] == "task.%s.tokens" % TA and a2["limit"]["remaining"] == 80
    assert a2["limit"]["projected"] == 4201 and a2["limit"]["over_by"] == 1
    a3 = cl.authorize(root, LID, task_id=TB, estimated_tokens=10, at=AT8)
    assert a3["allowed"] is True
    u = cl.record_usage(root, LID, task_id=TA, purpose="finish", tokens_in=40, tokens_out=10, amount_micro=1000, at=AT8)
    assert u["state_before"] == "active" and u["state"] == "active" and u["stop"] is None and u["stop_triggered"] is False
    assert u["remaining"]["by_task"][TA] == {"tokens": 30, "amount_micro": 3000}
    assert cl.verify(root, LID)["state"] == "valid"
    # CLI: missing --confirm -> 005 zero write; raise-limit alias succeeds
    root2 = _copy(tmp_path, "cli-root")
    snap2 = _tree(root2)
    _err(_cli(root2, "raise", LID, "--order-token-limit", "11000", "--by", "alice", "--reason", "x", "--at", AT5), "NF-CST-005")
    _err(_cli(root2, "raise", LID, "--order-token-limit", "11000", "--confirm", "--by", "gpt-4", "--reason", "x", "--at", AT5), "NF-CST-005")
    _err(_cli(root2, "raise", LID, "--order-token-limit", "11000", "--confirm", "--by", "alice", "--reason", "   ", "--at", AT5), "NF-CST-005")
    assert _tree(root2) == snap2
    ok = _ok(_cli(root2, "raise-limit", LID, "--task-token-limit", TA + "=4200", "--confirm", "--by", "alice",
                  "--reason", "提高任务 token 额度", "--at", AT5))
    _validate("raise", ok)
    assert ok["state"] == "stopped" and ok["changes"] == [{"scope": "task", "task_id": TA, "kind": "tokens", "from": 4000, "to": 4200}]
    assert ok["history_entry"]["seq"] == 3 and ok["history_entry"]["by"]["id"] == "alice"


# --------------------------------------------------------------------------- T10
def test_t10_raise_edge_states_limit_reached_to_active(tmp_path: Path) -> None:
    root, lid, _ = _ledger(tmp_path, "raise-reached", order_tokens=1000, at=AT0)
    cl.record_usage(root, lid, task_id=TC, purpose="x", tokens_in=1000, at=AT1)
    st = cl.status(root, lid)
    assert st["state"] == "limit_reached" and st["stop"]["which"] == "order.tokens" and st["stop"]["over_by"] == 0
    snap = _tree(root)
    _raises("NF-CST-005", lambda: cl.raise_limits(root, lid, order_tokens=1000, confirm=True, by="alice", reason="same", at=AT2))
    _raises("NF-CST-005", lambda: cl.raise_limits(root, lid, order_tokens=999, confirm=True, by="alice", reason="lower", at=AT2))
    assert _tree(root) == snap
    # limit_reached -> new limit 1500 > used 1000 -> active/resumed
    r = cl.raise_limits(root, lid, order_tokens=1500, confirm=True, by="alice", reason="resume after top-up", at=AT2)
    _validate("raise", r)
    assert r["state_before"] == "limit_reached" and r["state"] == "active" and r["resumed"] is True and r["still_stopped"] is False and r["stop"] is None
    assert r["remaining"]["order"] == {"tokens": 500, "amount_micro": None}
    assert r["changes"] == [{"scope": "order", "task_id": None, "kind": "tokens", "from": 1000, "to": 1500}]
    assert r["history_entry"]["state_before"] == "limit_reached" and r["history_entry"]["state_after"] == "active"
    # raise while active: stays active, resumed=false, history still appended
    r2 = cl.raise_limits(root, lid, order_tokens=1600, confirm=True, by="alice", reason="more headroom", at=AT3)
    _validate("raise", r2)
    assert r2["state_before"] == "active" and r2["state"] == "active" and r2["resumed"] is False and r2["still_stopped"] is False
    assert r2["changes"] == [{"scope": "order", "task_id": None, "kind": "tokens", "from": 1500, "to": 1600}]
    assert r2["history_count"] == 3
    # record 700 -> used 1700 > 1600 -> stopped over_by 100
    u = cl.record_usage(root, lid, task_id=TC, purpose="y", tokens_in=700, at=AT4)
    _validate("record", u)
    assert u["state"] == "stopped" and u["stop"]["which"] == "order.tokens" and u["stop"]["limit"] == 1600
    assert u["stop"]["used"] == 1700 and u["stop"]["over_by"] == 100 and u["stop"]["at"] == AT4
    assert u["overage"]["order"] == {"tokens": 100, "amount_micro": 0} and u["remaining"]["order"] == {"tokens": 0, "amount_micro": None}
    # raise to 1650 (> old 1600 but still < used 1700) -> still stopped, overage shrinks to 50
    r3 = cl.raise_limits(root, lid, order_tokens=1650, confirm=True, by="alice", reason="partial top up", at=AT5)
    _validate("raise", r3)
    assert r3["state_before"] == "stopped" and r3["state"] == "stopped" and r3["resumed"] is False and r3["still_stopped"] is True
    assert r3["stop"]["limit"] == 1650 and r3["stop"]["used"] == 1700 and r3["stop"]["over_by"] == 50 and r3["stop"]["at"] == AT5
    assert r3["overage"]["order"]["tokens"] == 50
    # raise to exactly used 1700 -> accepted (1700>1650) but used==limit -> still halted as limit_reached
    r4 = cl.raise_limits(root, lid, order_tokens=1700, confirm=True, by="alice", reason="exact used", at=AT6)
    _validate("raise", r4)
    assert r4["state_before"] == "stopped" and r4["state"] == "limit_reached" and r4["resumed"] is False and r4["still_stopped"] is True
    assert r4["stop"]["limit"] == 1700 and r4["stop"]["used"] == 1700 and r4["stop"]["over_by"] == 0 and r4["stop"]["at"] == AT6
    assert r4["overage"]["order"]["tokens"] == 0
    # deny record while limit_reached
    snap4 = _tree(root)
    _raises("NF-CST-006", lambda: cl.record_usage(root, lid, task_id=TC, purpose="z", tokens_in=1, at=AT6))
    assert _tree(root) == snap4 and "NF-CST-006" not in cl.verify(root, lid)["issues"]
    # raise to 1750 -> active; record 40 active; record 10 hits exactly 1750 -> limit_reached; further record denied zero write
    r5 = cl.raise_limits(root, lid, order_tokens=1750, confirm=True, by="alice", reason="final top up", at=AT7)
    assert r5["state_before"] == "limit_reached" and r5["state"] == "active" and r5["resumed"] is True and r5["stop"] is None
    u2 = cl.record_usage(root, lid, task_id=TC, purpose="finish", tokens_in=40, at=AT7)
    assert u2["state"] == "active" and u2["totals"]["order"]["tokens"] == 1740 and u2["remaining"]["order"]["tokens"] == 10
    u3 = cl.record_usage(root, lid, task_id=TC, purpose="finish2", tokens_in=10, at=AT8)
    _validate("record", u3)
    assert u3["state"] == "limit_reached" and u3["stop"]["used"] == 1750 and u3["stop"]["limit"] == 1750 and u3["stop"]["over_by"] == 0 and u3["stop"]["at"] == AT8
    snap5 = _tree(root)
    _raises("NF-CST-006", lambda: cl.record_usage(root, lid, task_id=TC, purpose="over", tokens_in=1, at=AT8))
    assert _tree(root) == snap5
    rep = cl.verify(root, lid)
    _validate("verify", rep)
    assert rep["state"] == "valid" and rep["ledger_state"] == "limit_reached" and rep["issues"] == [], rep["issues"]
    doc = _doc(root, lid)
    # old values retained: 1000->1500->1600->1650->1700->1750
    got = [(h["seq"], h["action"], h["changes"][0]["from"] if h["action"] == "raise" else None, h["changes"][0]["to"] if h["action"] == "raise" else None)
           for h in doc["history"]]
    assert got == [(1, "create", None, None), (2, "raise", 1000, 1500), (3, "raise", 1500, 1600), (4, "raise", 1600, 1650),
                   (5, "raise", 1650, 1700), (6, "raise", 1700, 1750)], got
    for h in doc["history"][1:]:
        assert h["by"]["kind"] == "human" and h["by"]["id"] == "alice" and h["limits_before"]["order"]["tokens"] == h["changes"][0]["from"]
        assert h["limits_after"]["order"]["tokens"] == h["changes"][0]["to"]
    for i in range(1, len(doc["history"])):
        assert doc["history"][i]["limits_before"] == doc["history"][i - 1]["limits_after"]
    assert doc["history"][-1]["limits_after"] == doc["limits"] and doc["limits"]["order"]["tokens"] == 1750
    stt = cl.status(root, lid)
    assert stt["stop"]["at"] == AT8 and stt["usage_count"] == 4 and stt["history_count"] == 6


# --------------------------------------------------------------------------- T11
def test_t11_task_vs_order_limits_most_restrictive(tmp_path: Path) -> None:
    root, lid, _ = _ledger(tmp_path, "mix", order_tokens=1000, order_amount_micro=100000,
                           task_limits={TA: {"tokens": 5000, "amount_micro": 60000}, TB: {"tokens": 300, "amount_micro": 50000}},
                           declared_tasks=[TC], at=AT0)
    cl.record_usage(root, lid, task_id=TA, purpose="long", tokens_in=600, tokens_out=300, amount_micro=20000, at=AT1)
    a = cl.authorize(root, lid, task_id=TA, estimated_tokens=101, at=AT2)
    _validate("authorize", a)
    assert a["allowed"] is False and [b["which"] for b in a["breaches"]] == ["order.tokens"]
    assert a["limit"]["limit"] == 1000 and a["limit"]["used"] == 900 and a["limit"]["remaining"] == 100
    assert a["limit"]["projected"] == 1001 and a["limit"]["over_by"] == 1
    assert cl.authorize(root, lid, task_id=TA, estimated_tokens=100, at=AT2)["allowed"] is True
    u = cl.record_usage(root, lid, task_id=TA, purpose="finish", tokens_in=60, tokens_out=40, amount_micro=5000, at=AT3)
    _validate("record", u)
    assert u["state"] == "limit_reached" and u["stop"]["which"] == "order.tokens" and u["stop"]["used"] == 1000
    assert u["stop"]["limit"] == 1000 and u["stop"]["over_by"] == 0 and len(u["stop"]["breaches"]) == 1
    assert u["totals"]["by_task"][TA]["tokens"] == 1000 and u["totals"]["by_task"][TA]["amount_micro"] == 25000
    # task B cap 300 < order 1000: task limit binds first, and hitting any limit halts the whole order
    root2, lid2, _ = _ledger(tmp_path, "mix2", order_tokens=1000, order_amount_micro=100000,
                             task_limits={TB: {"tokens": 300, "amount_micro": 50000}}, declared_tasks=[TA, TC], at=AT0)
    cl.record_usage(root2, lid2, task_id=TA, purpose="other", tokens_in=200, tokens_out=50, amount_micro=10000, at=AT1)
    u2 = cl.record_usage(root2, lid2, task_id=TB, purpose="draft", tokens_in=200, tokens_out=100, amount_micro=10000, at=AT2)
    _validate("record", u2)
    assert u2["state"] == "limit_reached" and [b["which"] for b in u2["stop"]["breaches"]] == ["task.%s.tokens" % TB]
    assert u2["stop"]["which"] == "task.%s.tokens" % TB and u2["stop"]["task_id"] == TB and u2["stop"]["used"] == 300 and u2["stop"]["limit"] == 300
    assert u2["totals"]["order"]["tokens"] == 550 and u2["remaining"]["order"]["tokens"] == 450
    assert u2["totals"]["by_task"][TA]["tokens"] == 250 and u2["totals"]["by_task"][TB]["tokens"] == 300
    a2 = cl.authorize(root2, lid2, task_id=TC, estimated_tokens=1, at=AT3)
    assert a2["allowed"] is False and a2["reason"] == "already_stopped"
    _raises("NF-CST-006", lambda: cl.record_usage(root2, lid2, task_id=TC, purpose="x", tokens_in=1, at=AT3))
    # task amount-only cap binds on amount even when tokens are small
    root3, lid3, _ = _ledger(tmp_path, "mix3", order_tokens=100000, order_amount_micro=1000000,
                             task_limits={TA: {"amount_micro": 5000}}, declared_tasks=[TC], at=AT0)
    u3 = cl.record_usage(root3, lid3, task_id=TA, purpose="priced", tokens_in=100, tokens_out=20, amount_micro=6000, at=AT1)
    _validate("record", u3)
    assert u3["state"] == "stopped" and u3["stop"]["which"] == "task.%s.amount_micro" % TA and u3["stop"]["kind"] == "amount_micro"
    assert u3["stop"]["limit"] == 5000 and u3["stop"]["used"] == 6000 and u3["stop"]["over_by"] == 1000
    assert u3["overage"]["by_task"][TA] == {"tokens": 0, "amount_micro": 1000}
    assert u3["overage"]["order"] == {"tokens": 0, "amount_micro": 0}
    # task without own cap: only order cap applies; task budgets do not cross-count
    root4, lid4, _ = _ledger(tmp_path, "mix4", order_tokens=1000, order_amount_micro=100000,
                             task_limits={TA: {"tokens": 300, "amount_micro": 50000}}, declared_tasks=[TB], at=AT0)
    u4 = cl.record_usage(root4, lid4, task_id=TB, purpose="free", tokens_in=200, tokens_out=100, amount_micro=20000, at=AT1)
    assert u4["state"] == "active" and u4["stop"] is None and u4["totals"]["by_task"][TB]["tokens"] == 300
    st4 = cl.status(root4, lid4)
    tbv = st4["by_task"][TB]
    assert tbv["limits"] == {"tokens": None, "amount_micro": None} and tbv["remaining"] == {"tokens": None, "amount_micro": None}
    assert tbv["overage"] == {"tokens": 0, "amount_micro": 0} and tbv["own_state"] == "active" and tbv["can_spend"] is True
    assert tbv["effective_remaining"] == {"tokens": 700, "amount_micro": 80000}
    assert st4["by_task"][TA]["tokens"] == 0 and st4["by_task"][TA]["effective_remaining"] == {"tokens": 300, "amount_micro": 50000}
    u5 = cl.record_usage(root4, lid4, task_id=TA, purpose="own", tokens_in=250, tokens_out=40, amount_micro=10000, at=AT2)
    assert u5["state"] == "active" and u5["totals"]["by_task"][TA]["tokens"] == 290 and u5["totals"]["by_task"][TB]["tokens"] == 300
    u6 = cl.record_usage(root4, lid4, task_id=TA, purpose="own2", tokens_in=8, tokens_out=2, amount_micro=1000, at=AT3)
    _validate("record", u6)
    assert u6["state"] == "limit_reached" and u6["stop"]["which"] == "task.%s.tokens" % TA and u6["stop"]["used"] == 300 and u6["stop"]["limit"] == 300
    assert u6["totals"]["by_task"][TB]["tokens"] == 300 and u6["totals"]["by_task"][TA]["tokens"] == 300
    assert u6["totals"]["order"]["tokens"] == 600 and u6["remaining"]["order"]["tokens"] == 400
    for r, l in ((root, lid), (root2, lid2), (root3, lid3), (root4, lid4)):
        rep = cl.verify(r, l)
        _validate("verify", rep)
        assert rep["state"] == "valid" and rep["issues"] == [], rep["issues"]


# --------------------------------------------------------------------------- T12
def test_t12_verify_tamper_invalid_bad_json_stale(tmp_path: Path) -> None:
    base = _doc(ROOT_FX)

    def run_case(name: str, fn, expected: str) -> None:
        d = copy.deepcopy(base)
        fn(d)
        r = tmp_path / name
        p = _doc_path(r)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(canonical_bytes(d))
        rep = cl.verify(r, LID)
        _validate("verify", rep)
        assert rep["state"] == "invalid" and rep["valid"] is False and rep["stale"] is False, (name, rep["state"], rep["issues"][:3])
        codes = {i["code"] for i in rep["issues"]}
        assert expected in codes, (name, expected, sorted(codes))
        assert rep["counts"]["errors"] >= 1 and rep["verify_digest"] == digest({k: v for k, v in rep.items() if k != "verify_digest"})
        e = _raises("NF-CST-003", lambda: cl.status(r, LID))
        assert e.result["state"] == "invalid"
        _raises("NF-CST-003", lambda: cl.bill(r, LID))
        _raises("NF-CST-003", lambda: cl.authorize(r, LID, task_id=TA, estimated_tokens=1, at=AT5))
        _raises("NF-CST-003", lambda: cl.record_usage(r, LID, task_id=TA, purpose="x", tokens_in=1, at=AT5))
        _raises("NF-CST-003", lambda: cl.raise_limits(r, LID, order_tokens=11000, confirm=True, by="alice", reason="x", at=AT5))
        env = _err(_cli(r, "verify", LID), "NF-CST-003")
        assert env["result"]["state"] == "invalid" and env["result"]["schema"] == "nf-cost-verify/1"
        env2 = _err(_cli(r, "status", LID), "NF-CST-003")
        assert env2["result"]["state"] == "invalid"

    run_case("t_digest", lambda d: d.__setitem__("ledger_digest", "0" * 64), "ledger_digest_mismatch")

    def c_usage_digest(d):
        d["usage"][0]["tokens_in"] += 1
    run_case("t_usage_digest", c_usage_digest, "usage_entry_digest_mismatch")

    def c_tokens(d):
        d["usage"][0]["tokens"] = 999
        _rehash_usage(d, 0)
        _seal(d)
    run_case("t_tokens", c_tokens, "usage_tokens_mismatch")

    def c_failed_error(d):
        d["usage"][1].pop("error")
        _rehash_usage(d, 1)
        _seal(d)
    run_case("t_failed_error", c_failed_error, "usage_error_missing")

    def c_succeeded_error(d):
        d["usage"][0]["error"] = "should not be here"
        _rehash_usage(d, 0)
        _seal(d)
    run_case("t_succeeded_error", c_succeeded_error, "usage_error_unexpected")

    def c_totals(d):
        d["totals"]["order"]["tokens"] += 1
        _seal(d)
    run_case("t_totals", c_totals, "totals_mismatch")

    def c_totals_bt(d):
        d["totals"]["by_task"][TA]["amount_micro"] -= 1
        _seal(d)
    run_case("t_totals_bt", c_totals_bt, "totals_mismatch")

    def c_limits(d):
        d["limits"]["order"]["tokens"] = 6000
        _seal(d)
    run_case("t_limits", c_limits, "history_limits_mismatch")

    def c_state(d):
        d["state"] = "active"
        d["stop"] = None
        _seal(d)
    run_case("t_state", c_state, "state_mismatch")

    def c_stop(d):
        d["stop"]["over_by"] = 999
        _seal(d)
    run_case("t_stop", c_stop, "stop_mismatch")

    def c_stop_msg(d):
        d["stop"]["message"] = "hacked"
        _seal(d)
    run_case("t_stop_msg", c_stop_msg, "stop_mismatch")

    def c_stop_at(d):
        d["stop"]["at"] = "2020-01-01T00:00:00Z"
        _seal(d)
    run_case("t_stop_at", c_stop_at, "stop_at_mismatch")

    def c_hist_changes(d):
        d["history"][1]["changes"][0]["to"] = 12000
        _rehash_hist(d, 1)
        _seal(d)
    run_case("t_hist_changes", c_hist_changes, "history_changes_mismatch")

    def c_hist_by(d):
        d["history"][1]["by"] = {"id": "ai", "kind": "system", "name": "ai"}
        _rehash_hist(d, 1)
        _seal(d)
    run_case("t_hist_by", c_hist_by, "history_by_not_human")

    def c_hist_reason(d):
        d["history"][1]["reason"] = ""
        _rehash_hist(d, 1)
        _seal(d)
    run_case("t_hist_reason", c_hist_reason, "history_reason_invalid")

    def c_hist_before(d):
        d["history"][1]["limits_before"]["order"]["tokens"] = 4000
        _rehash_hist(d, 1)
        _seal(d)
    run_case("t_hist_before", c_hist_before, "history_limits_chain_mismatch")

    def c_hist_state(d):
        d["history"][1]["state_after"] = "stopped"
        _rehash_hist(d, 1)
        _seal(d)
    run_case("t_hist_state", c_hist_state, "history_state_after_mismatch")

    def c_hist_digest(d):
        d["history"][0]["reason"] = "hacked"
    run_case("t_hist_digest", c_hist_digest, "history_entry_digest_mismatch")

    def c_id(d):
        d["id"] = "cst_" + "0" * 16
        _seal(d)
    run_case("t_id", c_id, "id_mismatch")

    def c_order(d):
        d["order_id"] = "po_other-0001"
        _seal(d)
    run_case("t_order", c_order, "id_mismatch")

    def c_empty_limits(d):
        d["limits"] = {"order": {}, "tasks": {}}
        _seal(d)
    run_case("t_empty_limits", c_empty_limits, "limits_empty")

    def c_dup_usage(d):
        d["usage"][0]["id"] = d["usage"][1]["id"]
        _rehash_usage(d, 0)
        _seal(d)
    run_case("t_dup_usage", c_dup_usage, "usage_id_duplicate")

    def c_first_action(d):
        d["history"][0]["action"] = "raise"
        _rehash_hist(d, 0)
        _seal(d)
    run_case("t_first_action", c_first_action, "history_action_mismatch")

    def c_hist_removed(d):
        d["history"] = d["history"][:1]
        _seal(d)
    run_case("t_hist_removed", c_hist_removed, "history_limits_mismatch")

    def c_usage_removed(d):
        d["usage"] = d["usage"][:3]
        d["totals"]["order"]["usage_count"] = 3
        _seal(d)
    run_case("t_usage_removed", c_usage_removed, "totals_mismatch")
    # bad JSON / non-object JSON -> 002 (syntax) or invalid (non-object)
    rj = tmp_path / "badjson"
    pj = _doc_path(rj)
    pj.parent.mkdir(parents=True, exist_ok=True)
    pj.write_bytes(b"{not json")
    _raises("NF-CST-002", lambda: cl.verify(rj, LID))
    _raises("NF-CST-002", lambda: cl.status(rj, LID))
    _raises("NF-CST-002", lambda: cl.record_usage(rj, LID, task_id=TA, purpose="x", tokens_in=1, at=AT5))
    pj.write_bytes(b"[1,2,3]")
    rep = cl.verify(rj, LID)
    assert rep["state"] == "invalid" and any(i["code"] == "schema_invalid" for i in rep["issues"])
    _raises("NF-CST-003", lambda: cl.status(rj, LID))
    # missing ledger / symlink / wrong ref
    _raises("NF-CST-002", lambda: cl.verify(tmp_path / "nowhere", LID))
    _raises("NF-CST-002", lambda: cl.verify(tmp_path / "nowhere", "cst_" + "0" * 16))
    # --expect-digest mismatch -> stale: only expected_digest_mismatch, exit codes 004 in CLI
    rep = cl.verify(ROOT_FX, LID, expect_digest="0" * 64)
    _validate("verify", rep)
    assert rep["state"] == "stale" and rep["valid"] is False and rep["stale"] is True
    assert [i["code"] for i in rep["issues"]] == ["expected_digest_mismatch"] and rep["checks"]["expected_digest"] is False
    _raises("NF-CST-004", lambda: cl.status(ROOT_FX, LID, expect_digest="0" * 64))
    _raises("NF-CST-004", lambda: cl.bill(ROOT_FX, LID, expect_digest="0" * 64))
    _raises("NF-CST-004", lambda: cl.authorize(ROOT_FX, LID, task_id=TA, estimated_tokens=1, at=AT5, expect_digest="0" * 64))
    _raises("NF-CST-004", lambda: cl.raise_limits(ROOT_FX, LID, order_tokens=11000, confirm=True, by="alice", reason="x", at=AT5, expect_digest="0" * 64))
    assert _tree(ROOT_FX)["cost-ledgers/" + LID + ".json"] == hashlib.sha256(canonical_bytes(base)).hexdigest()
    # tampered ledger is not repaired by verify/status/bill
    r = tmp_path / "t_digest"
    before = _tree(r)
    for fn in (lambda: cl.verify(r, LID), lambda: _raises("NF-CST-003", lambda: cl.status(r, LID))):
        fn()
    assert _tree(r) == before


# --------------------------------------------------------------------------- T13
def test_t13_cli_envelopes_human_root_positions_and_alias(tmp_path: Path) -> None:
    root = tmp_path / "cli"
    created = _ok(_cli(root, "create", "--order", "po_v760-cli-0001", "--currency", "USD", "--order-token-limit", "1000",
                       "--order-cost-limit", "100000", "--task", TA, "--task-token-limit", TA + "=600",
                       "--task-cost-limit", TA + "=50000", "--at", AT0, "--by", "alice"))
    _validate("create", created)
    lid = created["id"]
    assert created["written"] is True and created["path"] == "cost-ledgers/" + lid + ".json"
    assert created["doc"]["history"][0]["by"] == {"id": "alice", "kind": "human", "name": "alice"}
    # duplicate task limit flag -> NF-CST-001 zero write
    bad_root = tmp_path / "cli-bad"
    _err(_cli(bad_root, "create", "--order", "po_v760-cli-bad", "--currency", "USD", "--task-token-limit", TA + "=10",
              "--task-token-limit", TA + "=20", "--at", AT0), "NF-CST-001")
    _err(_cli(bad_root, "create", "--order", "po_v760-cli-bad", "--currency", "USD", "--task-token-limit", TA + "=abc", "--at", AT0), "NF-CST-001")
    _err(_cli(bad_root, "create", "--order", "po_v760-cli-bad", "--currency", "USD", "--order-token-limit", "-1", "--at", AT0), "NF-CST-001")
    _err(_cli(bad_root, "create", "--order", "po_v760-cli-bad", "--currency", "USD", "--at", AT0), "NF-CST-001")
    assert _tree(bad_root) == {}
    # CLI authorize allowed / denied
    a = _ok(_cli(root, "authorize", lid, "--task", TA, "--estimated-tokens", "500", "--estimated-cost-micro", "30000", "--at", AT1))
    _validate("authorize", a)
    assert a["allowed"] is True and a["remaining"]["task"] == {"tokens": 600, "amount_micro": 50000}
    env = _err(_cli(root, "authorize", lid, "--task", TA, "--estimated-tokens", "601", "--at", AT1), "NF-CST-006")
    _validate("authorize", env["result"])
    assert env["result"]["allowed"] is False and env["result"]["limit"]["which"] == "task.%s.tokens" % TA
    assert env["result"]["limit"]["projected"] == 601 and env["result"]["limit"]["over_by"] == 1
    assert "denied" in env["error"]["message"] and "over_by=1" in env["error"]["message"]
    # CLI record reaches task token limit -> limit_reached
    rec = _ok(_cli(root, "record", lid, "--task", TA, "--purpose", "outline", "--tokens-in", "500", "--tokens-out", "100",
                   "--amount-micro", "30000", "--provider", "provider-a", "--ref", "trial:tr-cli-a",
                   "--usage-id", "cus_cli_0001", "--at", AT2))
    _validate("record", rec)
    assert rec["written"] is True and rec["usage"]["id"] == "cus_cli_0001" and rec["usage"]["provider"] == "provider-a"
    assert rec["usage"]["ref"] == "trial:tr-cli-a" and rec["state"] == "limit_reached" and rec["stop_triggered"] is True
    assert rec["stop"]["which"] == "task.%s.tokens" % TA and rec["stop"]["used"] == 600 and rec["stop"]["limit"] == 600 and rec["stop"]["over_by"] == 0
    assert "STOP which=task.%s.tokens" % TA in rec["human"]
    # CLI record after stop -> NF-CST-006 exit1, result is denial doc, zero write
    snap = _tree(root)
    env = _err(_cli(root, "record", lid, "--task", TA, "--purpose", "more", "--tokens-in", "1", "--at", AT3), "NF-CST-006")
    _validate("authorize", env["result"])
    assert env["result"]["allowed"] is False and env["result"]["reason"] == "already_stopped"
    assert _tree(root) == snap
    # CLI record with --usage-id same content idempotent is denied too if ledger halted (no write)
    _err(_cli(root, "record", lid, "--task", TA, "--purpose", "outline", "--tokens-in", "500", "--tokens-out", "100",
              "--amount-micro", "30000", "--provider", "provider-a", "--ref", "trial:tr-cli-a",
              "--usage-id", "cus_cli_0001", "--at", AT2), "NF-CST-006")
    assert _tree(root) == snap
    # CLI bill/status JSON and human, root positions
    bill = _ok(_cli(root, "bill", lid))
    _validate("bill", bill)
    assert bill["state"] == "limit_reached" and bill["usage_count"] == 1 and bill["usage"][0]["id"] == "cus_cli_0001"
    assert bill["bill_digest"] == digest({k: v for k, v in bill.items() if k != "bill_digest"})
    st = _ok(_cli(root, "status", lid, root_last=True))
    _validate("status", st)
    assert st["state"] == "limit_reached" and st["stop"] == bill["stop"] and st["status_digest"] == digest({k: v for k, v in st.items() if k != "status_digest"})
    hres = _cli(root, "bill", lid, human=True)
    assert hres.returncode == 0 and "cost-ledger bill" in hres.stdout and "cus_cli_0001" in hres.stdout and "STOP which=task.%s.tokens" % TA in hres.stdout
    hres2 = _cli(root, "status", lid, human=True)
    assert hres2.returncode == 0 and "cost-ledger status" in hres2.stdout and "state=limit_reached" in hres2.stdout and "subtotal task" in hres2.stdout
    hres3 = _cli(root, "create", "--order", "po_v760-cli-human", "--currency", "USD", "--order-token-limit", "5", "--at", AT0, human=True)
    assert hres3.returncode == 0 and "cost-ledger created" in hres3.stdout
    snap = _tree(root)
    # CLI raise gate / alias / raise
    _err(_cli(root, "raise", lid, "--task-token-limit", TA + "=700", "--by", "alice", "--reason", "more", "--at", AT3), "NF-CST-005")
    _err(_cli(root, "raise", lid, "--task-token-limit", TA + "=700", "--confirm", "--by", "gpt-4", "--reason", "more", "--at", AT3), "NF-CST-005")
    _err(_cli(root, "raise", lid, "--task-token-limit", TA + "=700", "--confirm", "--by", "alice", "--reason", " ", "--at", AT3), "NF-CST-005")
    _err(_cli(root, "raise", lid, "--task-token-limit", TA + "=600", "--confirm", "--by", "alice", "--reason", "same", "--at", AT3), "NF-CST-005")
    assert _tree(root) == snap
    r1 = _ok(_cli(root, "raise-limit", lid, "--task-token-limit", TA + "=700", "--confirm", "--by", "alice",
                  "--reason", "提高任务 token 额度", "--at", AT3))
    _validate("raise", r1)
    assert r1["state"] == "active" and r1["resumed"] is True and r1["still_stopped"] is False and r1["stop"] is None
    assert r1["changes"] == [{"scope": "task", "task_id": TA, "kind": "tokens", "from": 600, "to": 700}]
    assert r1["history_entry"]["seq"] == 2 and r1["history_entry"]["by"]["id"] == "alice" and r1["history_count"] == 2
    r2 = _ok(_cli(root, "raise", lid, "--order-token-limit", "1500", "--confirm", "--by", "alice",
                  "--reason", "提高订单 token 额度", "--at", AT4))
    _validate("raise", r2)
    assert r2["state"] == "active" and r2["resumed"] is False and r2["changes"][0]["to"] == 1500
    # CLI verify valid / stale; human modes
    v = _ok(_cli(root, "verify", lid))
    _validate("verify", v)
    assert v["state"] == "valid" and v["issues"] == []
    hres4 = _cli(root, "verify", lid, human=True)
    assert hres4.returncode == 0 and "verify valid" in hres4.stdout and "issues=0" in hres4.stdout
    env = _err(_cli(root, "verify", lid, "--expect-digest", "0" * 64), "NF-CST-004")
    assert env["result"]["state"] == "stale" and env["result"]["stale"] is True
    _err(_cli(root, "status", lid, "--expect-digest", "0" * 64), "NF-CST-004")
    _err(_cli(root, "bill", lid, "--expect-digest", "0" * 64), "NF-CST-004")
    # --json after subcommand works
    env = _ok(_cli(root, "status", lid, root_last=True))
    assert env["state"] == "active"
    direct = _run_argv(["cost-limit", "status", lid, "--root", str(root), "--json"])
    assert direct.returncode == 0 and json.loads(direct.stdout)["ok"] is True
    # real subprocess: JSON envelope, human, error exit
    pres = run_cli("--json", "cost-limit", "--root", str(root), "bill", lid)
    pb = _ok(pres)
    _validate("bill", pb)
    assert pb["id"] == lid and pb["state"] == "active" and pb["usage_count"] == 1 and pb["history_count"] == 3
    pres2 = run_cli("cost-limit", "--root", str(root), "bill", lid)
    assert pres2.returncode == 0 and "cost-ledger bill" in pres2.stdout and "cus_cli_0001" in pres2.stdout
    pres3 = run_cli("--json", "cost-limit", "--root", str(root), "authorize", lid, "--task", TA, "--estimated-tokens", "101", "--at", AT5)
    envf = _err(pres3, "NF-CST-006")
    assert envf["result"]["limit"]["which"] == "task.%s.tokens" % TA and envf["result"]["limit"]["projected"] == 701
    assert envf["result"]["limit"]["over_by"] == 1 and envf["result"]["limit"]["remaining"] == 100
    pres4 = run_cli("--json", "cost-limit", "--root", str(root), "status", "cst_" + "0" * 16)
    _err(pres4, "NF-CST-002")
    # tamper via CLI verify -> NF-CST-003 exit3
    tampered = tmp_path / "cli-tamper"
    shutil.copytree(root, tampered)
    tp = _doc_path(tampered, lid)
    td = _read(tp)
    td["totals"]["order"]["tokens"] += 1
    tp.write_bytes(canonical_bytes(td))  # digest not resealed -> invalid
    envt = _err(_cli(tampered, "verify", lid), "NF-CST-003")
    assert envt["result"]["state"] == "invalid"
    hres5 = _cli(tampered, "verify", lid, human=True)
    assert hres5.returncode == 3 and "NF-CST-003" in hres5.stderr


# --------------------------------------------------------------------------- T14
def test_t14_perf_lf_hygiene_regression(tmp_path: Path) -> None:
    _perf_env = perf_gate.preflight()
    perf_results: list = []
    root = tmp_path / "perf"
    big = 10 ** 12
    r = cl.create(root, order_id="po_v760-perf", currency="USD", order_tokens=big, order_amount_micro=big, at=AT0)
    lid = r["id"]
    t0 = time.perf_counter()
    for i in range(120):
        cl.record_usage(root, lid, task_id=TA if i % 2 == 0 else TB, purpose="batch-%03d" % i,
                        tokens_in=1000, tokens_out=500, amount_micro=1000,
                        at="2026-12-19T07:%02d:%02dZ" % (i // 60, i % 60))
    t_rec = time.perf_counter() - t0
    t1 = time.perf_counter()
    bill = cl.bill(root, lid)
    t_bill = time.perf_counter() - t1
    _validate("bill", bill)
    assert bill["usage_count"] == 120 and len(bill["usage"]) == 120
    assert bill["totals"]["order"] == {"tokens": 180000, "amount_micro": 120000, "tokens_in": 120000, "tokens_out": 60000,
                                       "usage_count": 120, "failed_count": 0}
    assert bill["totals"]["by_task"][TA]["usage_count"] == 60 and bill["totals"]["by_task"][TB]["usage_count"] == 60
    assert bill["state"] == "active" and bill["stop"] is None
    assert bill["by_task"][TA]["tokens"] == 90000 and bill["by_task"][TB]["tokens"] == 90000
    assert bill["remaining"]["order"] == {"tokens": big - 180000, "amount_micro": big - 120000}
    t2 = time.perf_counter()
    rep = cl.verify(root, lid)
    t_verify = time.perf_counter() - t2
    _validate("verify", rep)
    assert rep["state"] == "valid" and rep["totals"]["order"]["usage_count"] == 120 and rep["issues"] == []
    perf_results.append(perf_gate.check_samples("v7_60_e2e.t_rec.max", budget_ms=25000.0, metric="max", samples_ms=[(t_rec) * 1000.0], environment=_perf_env))
    perf_results.append(perf_gate.check_samples("v7_60_e2e.t_bill.max", budget_ms=5000.0, metric="max", samples_ms=[(t_bill) * 1000.0], environment=_perf_env))
    perf_results.append(perf_gate.check_samples("v7_60_e2e.t_verify.max", budget_ms=5000.0, metric="max", samples_ms=[(t_verify) * 1000.0], environment=_perf_env))
    perf_results.append(perf_gate.check_samples("v7_60_e2e.t_rec_t_bill_t_verify.max", budget_ms=30000.0, metric="max", samples_ms=[(t_rec + t_bill + t_verify) * 1000.0], environment=_perf_env))
    # all new/modified text files are UTF-8 without BOM and LF
    files = [MODULE, CMD_MODULE, TEST_FILE, FX / "examples.json", _doc_path(ROOT_FX), CLI_DOC, PLAN_DOC,
             SCHEMA_DIR / "error_codes.json", CLI_DIR / "nf_app" / "cli.py"]
    files += sorted(SCHEMA_ROOT.glob("*.json"))
    for p in files:
        raw = p.read_bytes()
        assert not raw.startswith(BOM), p
        assert b"\r\n" not in raw, p
        raw.decode("utf-8")
    # fixture canonical bytes + examples sha256/bytes agree with final LF disk bytes
    doc_raw = _doc_path(ROOT_FX).read_bytes()
    doc = json.loads(doc_raw.decode("utf-8"))
    assert doc_raw == canonical_bytes(doc)
    ex_disk = json.loads((FX / "examples.json").read_bytes().decode("utf-8"))
    assert ex_disk["files"]["cost-ledgers/%s.json" % LID]["sha256"] == sha256_hex(doc_raw)
    assert ex_disk["files"]["cost-ledgers/%s.json" % LID]["bytes"] == len(doc_raw)
    for rel, meta in ex_disk["files"].items():
        raw = (ROOT_FX / rel).read_bytes()
        assert sha256_hex(raw) == meta["sha256"] and len(raw) == meta["bytes"], rel
    # no temporary artifacts leaked into the repo working tree by this test
    assert not (REPO / "cost-ledgers").exists()
    for bad in ("nf_v760_smoke.py", "nf_v760_smoke2.py", "nf_v760_gen_schema.py", "nf_v760_gen_fixture.py"):
        assert not (REPO / bad).exists() and not (REPO / "undefined" / bad).exists()
    # regression smoke on V7-59 and V7-58 fixtures (existing semantics untouched)
    pt_ex = json.loads((REPO / "app" / "fixtures" / "provider_trial" / "examples.json").read_text(encoding="utf-8"))
    pt_rep = pt.verify(REPO / "app" / "fixtures" / "provider_trial" / "root", pt_ex["record_id"])
    assert pt_rep["state"] == "valid" and pt_rep["issues"] == []
    cb_ex = json.loads((REPO / "app" / "fixtures" / "context_budget" / "examples.json").read_text(encoding="utf-8"))
    cb_pid = next(iter(cb_ex["plans"]))
    cb_rep = cb.verify(REPO / "app" / "fixtures" / "context_budget" / "root", cb_pid)
    assert cb_rep["state"] == "valid" and cb_rep["issues"] == []
    # exactly 14 tests
    tree = ast.parse(TEST_FILE.read_text(encoding="utf-8"))
    tests = [n.name for n in tree.body if isinstance(n, ast.FunctionDef) and n.name.startswith("test_")]
    assert len(tests) == 14, tests
    perf_gate.enforce(perf_results)
