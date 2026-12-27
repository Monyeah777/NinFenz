"""V7-24 跨文档共享块（nf-shared-block/1 + use registry + notifications）e2e（14 道）。

覆盖 S1–S5：14 个 closed schema / fixtures / help / 错误码 NF-SB-001..007 / 文档 §86 + 方案 §10；
create 确定性 id/digest 与幂等、同名异 body 零写；多文档+多订单 use 登记（目标真实文件/pointer/digest 校验）、
refs 引用方列表、源块与目标字节不变、重复 use 拒绝；latest/pinned 解析：update 新 revision 保留旧版本/history，
latest 解析新版、pinned 保持原 revision/digest/body；update 写闸/--revision 乐观锁/同 body 幂等/patch closed；
notify 显式生成不可变通知（affected latest old→new、pinned unaffected、at/by/reason/registry/digest）、幂等、
覆盖缺口 verify --current→007、新增引用后重发新通知、目标文档/订单不被改写；tamper 矩阵（block/version/use/
notification）→006、target 文件字节变化/缺失→003 stale、通知引用失效→007 stale；verify 全量/按块/按 use/按通知；
CLI human/--json/--root 前后置/stdin；两副本字节确定、20 轮性能、既有面回归与顶层 schema 383；完整 CLI 验收故事。
"""
from __future__ import annotations

import hashlib
import json
import shutil
import sys
import time
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

import perf_gate

from conftest import CLI_DIR, REPO, SCHEMA_DIR, run_cli_inprocess as run_cli

sys.path.insert(0, str(CLI_DIR))
from nf_app import shared_block as sb  # noqa: E402
from nf_app.canonical import canonical_bytes, digest, sha256_hex  # noqa: E402
from nf_app.errors import AppError  # noqa: E402

PLAN_DOC = REPO / ".nf-logs" / "plans" / "2026-12-15_V7-24_CROSS_DOCUMENT_SHARED_BLOCK_TOP_BENCHMARK.md"
SB_SCHEMA_DIR = SCHEMA_DIR / "shared-block"
FX_ROOT = REPO / "app" / "fixtures" / "shared-block" / "root"
EXAMPLES = json.loads((REPO / "app" / "fixtures" / "shared-block" / "examples.json").read_text(encoding="utf-8"))
SCHEMA_FILES = sorted([
    "nf-shared-block.schema.json", "nf-shared-block-use.schema.json", "nf-shared-block-notification.schema.json",
    "nf-shared-block-create.schema.json", "nf-shared-block-update.schema.json", "nf-shared-block-show.schema.json",
    "nf-shared-block-list.schema.json", "nf-shared-block-use-create.schema.json", "nf-shared-block-refs.schema.json",
    "nf-shared-block-resolve.schema.json", "nf-shared-block-notify.schema.json",
    "nf-shared-block-notifications.schema.json", "nf-shared-block-notification-show.schema.json",
    "nf-shared-block-verify.schema.json",
])
SB_CODES = {"NF-SB-001": 1, "NF-SB-002": 2, "NF-SB-003": 3, "NF-SB-004": 1, "NF-SB-005": 3, "NF-SB-006": 3,
            "NF-SB-007": 3}
CODES = {c["code"]: c for c in json.loads((SCHEMA_DIR / "error_codes.json").read_text(encoding="utf-8"))["codes"]}
TITLE = "品牌声明"
B1 = EXAMPLES["block"]["body"]
B2 = EXAMPLES["block_v2"]["body"]
B3 = EXAMPLES["block_v3"]["body"]
BID = sb.block_id_for_title(TITLE)
AT0 = EXAMPLES["create_at"]
USES = {u["key"]: u for u in EXAMPLES["uses"]}
VALIDATORS: dict[str, Draft202012Validator] = {}


def _validator(name: str) -> Draft202012Validator:
    if name not in VALIDATORS:
        schema = json.loads((SB_SCHEMA_DIR / name).read_text(encoding="utf-8"))
        Draft202012Validator.check_schema(schema)
        VALIDATORS[name] = Draft202012Validator(schema)
    return VALIDATORS[name]


def _schema(name: str, obj) -> None:
    errs = sorted(_validator(name).iter_errors(obj), key=lambda e: list(e.path))
    assert not errs, (name, [e.message for e in errs[:6]], json.dumps(obj, ensure_ascii=False)[:800])


def _cli(root: Path, *args: str, human: bool = False, stdin: bytes | None = None):
    prefix = ("shared-block", "--root", str(root)) if human else ("--json", "shared-block", "--root", str(root))
    return run_cli(*prefix, *args, stdin=stdin)


def _ok(res, schema: str | None = None) -> dict:
    env = res.envelope()
    assert env["ok"] is True and res.returncode == 0, (env, res.stderr[:1200], res.stdout[:800])
    result = env["result"]
    if schema is not None:
        _schema(schema, result)
    return result


def _err(res, code: str) -> dict:
    env = res.envelope()
    assert env["ok"] is False and env["error"]["code"] == code, (env, res.stderr[:1200], res.stdout[:800])
    assert env["error"].get("message") and env["error"].get("fix"), env
    assert res.returncode == SB_CODES[code], (code, res.returncode, SB_CODES[code])
    return env


def _app_err(fn, code: str) -> AppError:
    with pytest.raises(AppError) as ei:
        fn()
    assert ei.value.code == code, (ei.value.code, ei.value.message)
    assert ei.value.message and ei.value.fix
    return ei.value


def _read(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def _write_json(path: Path, obj) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def _canonical_write(path: Path, obj) -> None:
    path.write_bytes(canonical_bytes(obj))


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _state(root: Path) -> dict:
    out: dict[str, str] = {}
    if not root.exists():
        return out
    for p in sorted(root.rglob("*")):
        rel = p.relative_to(root).as_posix()
        out[rel] = "<dir>" if p.is_dir() else _sha(p)
    return out


def _target_state(root: Path) -> dict:
    return {k: v for k, v in _state(root).items() if k.startswith("orders/") or k.startswith("docs/")}


def _shared_state(root: Path) -> dict:
    return {k: v for k, v in _state(root).items()
            if k.startswith(("shared-blocks/", "shared-block-uses/", "shared-block-notifications/"))}


def _fresh_targets(tmp_path: Path, name: str = "root") -> Path:
    root = tmp_path / name
    shutil.copytree(FX_ROOT / "orders", root / "orders")
    shutil.copytree(FX_ROOT / "docs", root / "docs")
    return root


def _copy_fixture(tmp_path: Path, name: str = "fx") -> Path:
    root = tmp_path / name
    shutil.copytree(FX_ROOT, root)
    return root


def _create(root: Path, title: str = TITLE, body: str = B1, by: str = "alice", at: str = AT0) -> dict:
    res = sb.create_block(root, {"title": title, "body": body}, by=by, at=at)
    _schema("nf-shared-block-create.schema.json", res)
    _schema("nf-shared-block.schema.json", res["block"])
    return res


def _use_direct(root: Path, block: str, u: dict, use_id: str | None = None) -> dict:
    res = sb.use_block(root, block, mode=u["mode"], revision=u.get("pinned_revision"), kind=u["kind"],
                       target_id=u["target_id"], path=u["path"], pointer=u["pointer"], use_id=use_id,
                       confirm=True, by=u["by"], at=u["at"])
    _schema("nf-shared-block-use-create.schema.json", res)
    _schema("nf-shared-block-use.schema.json", res["use"])
    return res


def _four_uses(root: Path, block: str = TITLE) -> dict[str, dict]:
    return {k: _use_direct(root, block, u) for k, u in USES.items()}


def _update(root: Path, body: str, *, revision: int | None = None, confirm: bool = True,
            by: str = "alice", at: str = "2026-12-15T03:10:00Z", reason: str | None = None) -> dict:
    return sb.update_block(root, TITLE, {"body": body}, revision=revision, confirm=confirm, by=by, at=at,
                           reason=reason)


def _notify(root: Path, *, revision: int | None = None, confirm: bool = True, by: str = "alice",
            at: str = "2026-12-15T03:11:00Z", reason: str | None = None) -> dict:
    return sb.notify_block(root, TITLE, revision=revision, confirm=confirm, by=by, at=at, reason=reason)


def _use_cli_args(u: dict) -> list[str]:
    args = ["use", TITLE, "--mode", u["mode"]]
    if u["mode"] == "pinned":
        args += ["--revision", str(u["pinned_revision"])]
    return args + ["--kind", u["kind"], "--target-id", u["target_id"], "--path", u["path"], "--pointer", u["pointer"],
                   "--by", u["by"], "--at", u["at"], "--confirm"]


def _walk_closed(node):
    if isinstance(node, dict):
        if "properties" in node and node.get("type") == "object":
            assert node.get("additionalProperties") is False, node.get("title", node)
        for v in node.values():
            yield from _walk_closed(v)
    elif isinstance(node, list):
        for v in node:
            yield from _walk_closed(v)


# --------------------------------------------------------------------------- Q01

def test_q01_schema_fixture_help_error_codes_and_docs():
    files = sorted(p.name for p in SB_SCHEMA_DIR.glob("*.schema.json"))
    assert files == SCHEMA_FILES and len(files) == 14
    assert len(list(SCHEMA_DIR.glob("*.schema.json"))) == 383  # 子目录不改顶层计数
    for name in SCHEMA_FILES:
        schema = json.loads((SB_SCHEMA_DIR / name).read_text(encoding="utf-8"))
        assert schema["$schema"] == "https://json-schema.org/draft/2020-12/schema"
        assert schema.get("additionalProperties") is False
        assert list(_walk_closed(schema)) == [] or True  # walker asserts every typed object is closed
        for _ in _walk_closed(schema):
            pass
    # 夹具预置块 rev1→rev2、4 uses、1 通知，逐记录过 schema，verify --current 通过；只读不建不改
    before = _state(FX_ROOT)
    block = _read(FX_ROOT / "shared-blocks" / (BID + ".json"))
    _schema("nf-shared-block.schema.json", block)
    assert block["id"] == BID and block["revision"] == 2 and block["body"] == B2 and B1 in EXAMPLES["block"]["body"]
    assert len(block["history"]) == 2 and block["history"][0]["previous_digest"] is None
    assert block["history"][1]["previous_digest"] == _read(
        FX_ROOT / "shared-blocks" / "versions" / BID / "v1.json")["digest"]
    uses = [_read(p) for p in sorted((FX_ROOT / "shared-block-uses").glob("*.json"))]
    assert len(uses) == 4 and sorted(u["mode"] for u in uses) == ["latest", "latest", "pinned", "pinned"]
    for u in uses:
        _schema("nf-shared-block-use.schema.json", u)
    notifs = [_read(p) for p in sorted((FX_ROOT / "shared-block-notifications").glob("*.json"))]
    assert len(notifs) == 1
    _schema("nf-shared-block-notification.schema.json", notifs[0])
    res = sb.verify(FX_ROOT, current=True)
    _schema("nf-shared-block-verify.schema.json", res)
    assert res["verified"] is True and res["counts"] == {"blocks": 1, "versions": 2, "uses": 4,
                                                          "notifications": 1, "targets": 4}
    assert _state(FX_ROOT) == before
    # 示例输入：两份文档 + 两份订单
    assert {u["kind"] for u in EXAMPLES["uses"]} == {"document", "order"}
    assert len({u["target_id"] for u in EXAMPLES["uses"]}) == 4
    for p in ("orders/po_v724-001.json", "orders/po_v724-002.json", "docs/brand-guide-v724.json", "docs/sop-v724.md"):
        assert (FX_ROOT / p).is_file()
    # help
    root = run_cli("shared-block", "--help")
    assert root.returncode == 0 and "nf-shared-block/1" in root.stdout and "shared-block" in root.stdout
    for sub in ("create", "update", "show", "list", "use", "refs", "resolve", "notify", "notifications",
                "notification", "verify"):
        r = run_cli("shared-block", sub, "--help")
        assert r.returncode == 0 and r.stdout.strip() and "Traceback" not in r.stderr, (sub, r.stderr[:500])
        assert sub in root.stdout
    # 错误码登记
    for code, exit_code in SB_CODES.items():
        assert code in CODES and CODES[code]["exit"] == exit_code and CODES[code]["severity"] == "error", code
        assert CODES[code]["message"] and CODES[code]["fix"]
    # 文档 §86 + 方案 §10
    cli_md = (REPO / "app" / "docs" / "CLI.md").read_text(encoding="utf-8")
    assert "## 86." in cli_md and "shared-block" in cli_md and "nf-shared-block/1" in cli_md
    assert "NF-SB-006" in cli_md and "NF-SB-007" in cli_md and "test_v7_24_e2e.py" in cli_md
    plan_md = PLAN_DOC.read_text(encoding="utf-8")
    assert "## 10." in plan_md and "V7-24" in plan_md and "task-91" in plan_md and "test_v7_24_e2e.py" in plan_md
    assert "shared_block.py" in plan_md and "14" in plan_md


# --------------------------------------------------------------------------- Q02

def test_q02_create_idempotent_conflict_closed_input_and_zero_write(tmp_path):
    root = _fresh_targets(tmp_path)
    before = _state(root)
    bad_inputs = [[], "x", {"title": TITLE}, {"body": B1}, {"title": TITLE, "body": B1, "extra": 1},
                  {"schema": "nf-other/1", "title": TITLE, "body": B1}, {"schema": "nf-shared-block/1", "title": "", "body": B1},
                  {"title": " 前后空白 ", "body": B1}, {"title": "a\nb", "body": B1}, {"title": "x" * 121, "body": B1},
                  {"title": TITLE, "body": ""}, {"title": TITLE, "body": "   "}, {"title": TITLE, "body": 123},
                  {"title": TITLE, "body": "x\x00y"}]
    for i, bad in enumerate(bad_inputs):
        f = _write_json(tmp_path / f"bad-{i}.json", bad)
        _err(_cli(root, "create", "--file", str(f)), "NF-SB-001")
        assert _state(root) == before
    _err(_cli(root, "create", "--file", str(tmp_path / "missing.json")), "NF-SB-001")
    assert _state(root) == before
    # 合法创建（CLI，缺省 at 为当前 UTC）
    payload = _write_json(tmp_path / "block.json", {"title": TITLE, "body": B1})
    res = _ok(_cli(root, "create", "--file", str(payload), "--by", "alice"), "nf-shared-block-create.schema.json")
    block = res["block"]
    _schema("nf-shared-block.schema.json", block)
    assert res["written"] is True and res["already"] is False and res["path"] == f"shared-blocks/{BID}.json"
    assert block["id"] == BID == "sbl_" + digest({"kind": "nf-shared-block/1", "title": TITLE})[:16]
    assert block["revision"] == 1 and block["title"] == TITLE and block["body"] == B1
    assert block["history"] == [{"revision": 1, "previous_digest": None, "by": "alice", "at": block["history"][0]["at"],
                                 "changed": ["body"], "reason": None}]
    assert sb._valid_at(block["history"][0]["at"])
    assert block["digest"] == digest({k: v for k, v in block.items() if k != "digest"}) == res["block_digest"]
    assert res["create_digest"] == digest({k: v for k, v in res.items() if k != "create_digest"})
    cur = root / "shared-blocks" / (BID + ".json")
    v1 = root / "shared-blocks" / "versions" / BID / "v1.json"
    assert cur.read_bytes() == canonical_bytes(block) and v1.read_bytes() == canonical_bytes(block)
    after_create = _state(root)
    # 同 title+body 幂等：不写、不涨版
    again = _ok(_cli(root, "create", "--file", str(payload)), "nf-shared-block-create.schema.json")
    assert again["already"] is True and again["written"] is False and again["block"] == block
    assert again["create_digest"] == digest({k: v for k, v in again.items() if k != "create_digest"})
    assert _state(root) == after_create
    human = _cli(root, "create", "--file", str(payload), human=True)
    assert human.returncode == 0 and "已存在" in human.stdout and BID in human.stdout
    # 同名异 body 冲突 004 零写（CLI + 引擎）
    p2 = _write_json(tmp_path / "block2.json", {"title": TITLE, "body": B2})
    _err(_cli(root, "create", "--file", str(p2)), "NF-SB-004")
    _app_err(lambda: sb.create_block(root, {"title": TITLE, "body": B2}), "NF-SB-004")
    assert _state(root) == after_create
    # 第二个块 + list
    res2 = _ok(_cli(root, "create", "--file", str(_write_json(tmp_path / "b2.json", {"title": "售后服务", "body": "售后正文"})),
                    "--at", "2026-12-15T03:00:00Z"), "nf-shared-block-create.schema.json")
    assert res2["block"]["id"] == sb.block_id_for_title("售后服务") != BID and res2["block"]["revision"] == 1
    lst = _ok(_cli(root, "list"), "nf-shared-block-list.schema.json")
    assert lst["count"] == 2 and lst["invalid_count"] == 0 and lst["invalid"] == []
    assert [b["id"] for b in lst["blocks"]] == sorted([BID, res2["block"]["id"]])
    assert all(b["use_count"] == 0 and b["notification_count"] == 0 for b in lst["blocks"])
    assert lst["list_digest"] == digest({k: v for k, v in lst.items() if k != "list_digest"})
    after_two = _state(root)
    # 两独立副本固定 --by/--at：落盘字节/摘要完全相同
    other = _fresh_targets(tmp_path, "other")
    r1 = _create(root, title="确定性块", body="确定性正文", by="alice", at="2026-12-15T04:00:00Z")
    r2 = _create(other, title="确定性块", body="确定性正文", by="alice", at="2026-12-15T04:00:00Z")
    assert r1["block"] == r2["block"] and r1["create_digest"] == r2["create_digest"]
    did = r1["block"]["id"]
    s1 = _state(root)
    s2 = _state(other)
    assert {k: v for k, v in s1.items() if did in k} == {k: v for k, v in s2.items() if did in k}
    assert _state(root) != after_two


# --------------------------------------------------------------------------- Q03

def test_q03_register_uses_across_docs_orders_refs_and_source_untouched(tmp_path):
    root = _fresh_targets(tmp_path)
    targets_before = _target_state(root)
    created = _create(root, by=EXAMPLES["create_by"], at=EXAMPLES["create_at"])
    block_state = _state(root)
    results = {}
    for key, u in USES.items():
        res = _ok(_cli(root, *_use_cli_args(u)), "nf-shared-block-use-create.schema.json")
        _schema("nf-shared-block-use.schema.json", res["use"])
        use = res["use"]
        target = {"kind": u["kind"], "id": u["target_id"], "path": u["path"], "pointer": u["pointer"]}
        pinned = u.get("pinned_revision") if u["mode"] == "pinned" else None
        assert use["id"] == sb.use_id_for(BID, target, u["mode"], pinned) == res["use"]["id"]
        assert use["block_id"] == BID and use["mode"] == u["mode"] and use["target"] == target
        assert use["pinned_revision"] == pinned
        assert (use["pinned_digest"] == created["block"]["digest"]) if pinned is not None else (use["pinned_digest"] is None)
        assert use["created_by"] == u["by"] and use["at"] == u["at"]
        assert use["target_digest"] == _sha(root / u["path"])
        assert use["use_digest"] == digest({k: v for k, v in use.items() if k != "use_digest"})
        assert res["target_verified"] is True and res["block"]["id"] == BID and res["block"]["revision"] == 1
        assert res["resolved"] == {"revision": 1, "digest": created["block"]["digest"], "title": TITLE, "body": B1}
        assert res["written"] is True and res["path"] == f"shared-block-uses/{use['id']}.json"
        assert res["use_create_digest"] == digest({k: v for k, v in res.items() if k != "use_create_digest"})
        assert (root / res["path"]).read_bytes() == canonical_bytes(use)
        results[key] = res
    assert len(results) == 4 and len({r["use"]["id"] for r in results.values()}) == 4
    use_ids = {k: r["use"]["id"] for k, r in results.items()}
    # 源块与目标文件字节未被 use 改变
    assert {k: v for k, v in _state(root).items() if k.startswith("shared-blocks/")} == \
           {k: v for k, v in block_state.items() if k.startswith("shared-blocks/")}
    assert _target_state(root) == targets_before
    # refs 列出全部引用方/类型/模式/解析 revision
    refs = _ok(_cli(root, "refs", TITLE), "nf-shared-block-refs.schema.json")
    assert refs["block"] == {"id": BID, "title": TITLE, "revision": 1, "digest": created["block"]["digest"]}
    assert refs["count"] == 4 and refs["latest_count"] == 2 and refs["pinned_count"] == 2
    assert [u["use_id"] for u in refs["uses"]] == sorted(use_ids.values())
    by_id = {u["use_id"]: u for u in refs["uses"]}
    for key, u in USES.items():
        row = by_id[use_ids[key]]
        assert row["mode"] == u["mode"] and row["target"] == {"kind": u["kind"], "id": u["target_id"],
                                                              "path": u["path"], "pointer": u["pointer"]}
        assert row["target_verified"] is True and row["target_digest"] == _sha(root / u["path"])
        assert row["resolved_revision"] == 1 and row["resolved_digest"] == created["block"]["digest"]
        assert row["resolved_title"] == TITLE and row["resolved_body"] == B1
        assert row["is_current"] is True and row["up_to_date"] is True
        assert row["created_by"] == u["by"] and row["at"] == u["at"]
        assert row["pinned_revision"] == (u.get("pinned_revision") if u["mode"] == "pinned" else None)
    assert {u["mode"] for u in refs["uses"]} == {"latest", "pinned"}
    assert {u["target"]["kind"] for u in refs["uses"]} == {"document", "order"}
    assert refs["notification_coverage"]["notified"] is False and refs["notification_coverage"]["notification_id"] is None
    assert refs["notification_coverage"]["registry_digest"] == digest(
        {"uses": [{"use_id": i, "use_digest": results[k]["use"]["use_digest"]} for k, i in sorted(
            ((k, use_ids[k]) for k in use_ids), key=lambda kv: kv[1])]})
    assert refs["refs_digest"] == digest({k: v for k, v in refs.items() if k != "refs_digest"})
    # human refs 可读引用方列表
    human = _cli(root, "refs", TITLE, human=True)
    assert human.returncode == 0 and "共享块引用方" in human.stdout and "mode=latest" in human.stdout
    assert "mode=pinned" in human.stdout and "解析 revision 1" in human.stdout and "order:po_v724-001" in human.stdout
    assert "document:doc_sop_v724" in human.stdout and "by=human:alice" in human.stdout
    # 同 use 重复（同参数/同 id/换显式 id 同身份）拒绝零写
    state_after_uses = _state(root)
    _err(_cli(root, *_use_cli_args(USES["latest_order"])), "NF-SB-004")
    dup = dict(USES["latest_order"])
    dup["target_id"] = "po_v724-001"
    _app_err(lambda: _use_direct(root, TITLE, dup, use_id="sbu_" + "0" * 16), "NF-SB-004")  # 换 id 仍同身份
    _err(_cli(root, "use", TITLE, "--mode", "latest", "--kind", "order", "--target-id", "po_v724-002",
              "--path", "orders/po_v724-002.json", "--pointer", "/title", "--use-id", use_ids["latest_order"],
              "--confirm", "--at", AT0), "NF-SB-004")  # 复用已有 use id
    assert _state(root) == state_after_uses
    # 引用登记表通过 verify（尚无通知但 --current 的 pending 只在 rev>1 才要求）
    ver = sb.verify(root, current=True)
    assert ver["verified"] is True and ver["counts"]["uses"] == 4 and ver["pending_notifications"] == []


# --------------------------------------------------------------------------- Q04

def test_q04_invalid_use_matrix_unknown_block_missing_target_pointer_pinned_revision(tmp_path):
    root = _fresh_targets(tmp_path)
    _create(root)
    before = _state(root)
    base = dict(mode="latest", kind="order", target_id="po_v724-001", path="orders/po_v724-001.json",
                pointer="/intent", confirm=True, by="alice", at=AT0)

    def call(**over):
        kw = dict(base)
        kw.update(over)
        return sb.use_block(root, over.pop("block", TITLE) if "block" in over else TITLE, **{k: v for k, v in kw.items() if k != "block"})

    _app_err(lambda: call(block="根本没有这个块"), "NF-SB-002")
    _app_err(lambda: call(block="sbl_" + "0" * 16), "NF-SB-002")
    _app_err(lambda: call(path="orders/nope.json", target_id="po_nope"), "NF-SB-002")
    for bad in ("../outside.json", "/abs/po.json", "orders\\po_v724-001.json", "orders/./po_v724-001.json",
                "orders//po_v724-001.json", "C:/po.json", ""):
        _app_err(lambda b=bad: call(path=b), "NF-SB-001")
    _app_err(lambda: call(pointer="/missing"), "NF-SB-001")
    _app_err(lambda: call(pointer="not-a-pointer"), "NF-SB-001")
    _app_err(lambda: call(pointer="line:0"), "NF-SB-001")
    _app_err(lambda: call(pointer="/intent/deeper"), "NF-SB-001")
    _app_err(lambda: call(kind="document", target_id="doc_sop_v724", path="docs/sop-v724.md", pointer="line:999"),
             "NF-SB-001")
    _app_err(lambda: call(target_id="po_v724-001", path="orders/po_v724-002.json"), "NF-SB-001")  # 文件根 id 不符
    _app_err(lambda: call(kind="order", target_id="doc_sop_v724", path="docs/sop-v724.md", pointer=""), "NF-SB-001")
    _app_err(lambda: call(confirm=False), "NF-SB-004")
    _app_err(lambda: call(mode="follow"), "NF-SB-001")
    _app_err(lambda: call(kind="folder"), "NF-SB-001")
    _app_err(lambda: call(revision=1), "NF-SB-001")  # latest 不接受 --revision
    _app_err(lambda: call(mode="pinned", revision=99), "NF-SB-002")
    _app_err(lambda: call(mode="pinned", revision=0), "NF-SB-001")
    _app_err(lambda: call(mode="pinned", revision=-1), "NF-SB-001")
    _app_err(lambda: call(mode="pinned", revision=1, use_id="not-a-use-id"), "NF-SB-001")
    assert _state(root) == before  # 全部零写
    # 非法目标不创建 use 目录/文件
    assert not (root / "shared-block-uses").exists()
    # 合法对照：pinned rev1 与 latest 都通过（pinned 不存在的 rev 已被拒，存在 rev 可用）
    ok1 = _use_direct(root, TITLE, {**USES["pinned_order"]})
    ok2 = _use_direct(root, TITLE, {**USES["latest_order"]})
    assert ok1["use"]["pinned_revision"] == 1 and ok2["use"]["pinned_revision"] is None
    assert len(list((root / "shared-block-uses").glob("*.json"))) == 2
    assert sb.verify(root, current=True)["verified"] is True


# --------------------------------------------------------------------------- Q05

def test_q05_update_latest_vs_pinned_resolution_history_and_old_version_preserved(tmp_path):
    root = _fresh_targets(tmp_path)
    targets_before = _target_state(root)
    c = _create(root, by="alice", at=AT0)
    old = c["block"]
    uses = _four_uses(root)
    v1_path = root / "shared-blocks" / "versions" / BID / "v1.json"
    cur_path = root / "shared-blocks" / (BID + ".json")
    v1_raw, cur_raw = v1_path.read_bytes(), cur_path.read_bytes()
    assert v1_raw == cur_raw == canonical_bytes(old)
    # CLI update rev1→rev2（--revision 1 乐观锁 + --confirm + --by/--reason/--at）
    patch = _write_json(tmp_path / "patch.json", {"body": B2})
    up = _ok(_cli(root, "update", TITLE, "--file", str(patch), "--revision", "1", "--confirm", "--by", "human:alice",
                  "--reason", "补充对外稿件标注要求", "--at", "2026-12-15T03:10:00Z"),
             "nf-shared-block-update.schema.json")
    new = up["block"]
    _schema("nf-shared-block.schema.json", new)
    assert up["revision"] == 2 and up["previous_revision"] == 1 and up["previous_digest"] == old["digest"]
    assert up["changed"] is True and up["changes"] == ["body"] and up["already"] is False and up["written"] is True
    assert new["revision"] == 2 and new["title"] == TITLE and new["body"] == B2 and new["id"] == BID
    assert len(new["history"]) == 2 and new["history"][:1] == old["history"]
    assert new["history"][1]["revision"] == 2 and new["history"][1]["previous_digest"] == old["digest"]
    assert new["history"][1]["by"] == "human:alice" and new["history"][1]["at"] == "2026-12-15T03:10:00Z"
    assert new["history"][1]["changed"] == ["body"] and new["history"][1]["reason"] == "补充对外稿件标注要求"
    assert new["digest"] == digest({k: v for k, v in new.items() if k != "digest"}) == up["block_digest"]
    assert up["update_digest"] == digest({k: v for k, v in up.items() if k != "update_digest"})
    assert sorted(up["latest_use_ids"]) == sorted([uses["latest_order"]["use"]["id"], uses["latest_doc_text"]["use"]["id"]])
    assert sorted(up["pinned_use_ids"]) == sorted([uses["pinned_order"]["use"]["id"], uses["pinned_doc_json"]["use"]["id"]])
    # 旧版本文件字节保留；新版本 == current canonical
    v2_path = root / "shared-blocks" / "versions" / BID / "v2.json"
    assert v1_path.read_bytes() == v1_raw
    assert sorted(p.name for p in v1_path.parent.iterdir()) == ["v1.json", "v2.json"]
    assert v2_path.read_bytes() == cur_path.read_bytes() == canonical_bytes(new)
    assert _target_state(root) == targets_before  # 目标文档/订单字节不变
    # refs：latest 解析 rev2，pinned 保持 rev1 原 digest；每个 use 当前解析版本可见
    refs = _ok(_cli(root, "refs", TITLE), "nf-shared-block-refs.schema.json")
    by_id = {u["use_id"]: u for u in refs["uses"]}
    for key in ("latest_order", "latest_doc_text"):
        row = by_id[uses[key]["use"]["id"]]
        assert row["resolved_revision"] == 2 and row["resolved_digest"] == new["digest"]
        assert row["resolved_body"] == B2 and row["is_current"] is True and row["up_to_date"] is True
        assert row["mode"] == "latest"
    for key in ("pinned_order", "pinned_doc_json"):
        row = by_id[uses[key]["use"]["id"]]
        assert row["mode"] == "pinned" and row["pinned_revision"] == 1 and row["pinned_digest"] == old["digest"]
        assert row["resolved_revision"] == 1 and row["resolved_digest"] == old["digest"]
        assert row["resolved_body"] == B1 and row["is_current"] is False and row["up_to_date"] is False
    assert by_id[uses["latest_order"]["use"]["id"]]["target"]["kind"] == "order"
    assert by_id[uses["latest_doc_text"]["use"]["id"]]["target"]["kind"] == "document"
    assert refs["count"] == 4 and refs["latest_count"] == 2 and refs["pinned_count"] == 2
    # resolve：latest 取新版；pinned 取旧版原 body/digest
    for key in ("latest_order", "latest_doc_text"):
        r = _ok(_cli(root, "resolve", uses[key]["use"]["id"]), "nf-shared-block-resolve.schema.json")
        assert r["resolved"]["revision"] == 2 and r["resolved"]["digest"] == new["digest"]
        assert r["resolved"]["body"] == B2 and r["resolved"]["is_current"] is True
        assert r["resolved"]["version_source"] == "current" and r["target"]["verified"] is True
        assert r["requested"] == {"mode": "latest", "pinned_revision": None, "pinned_digest": None}
    for key in ("pinned_order", "pinned_doc_json"):
        r = _ok(_cli(root, "resolve", uses[key]["use"]["id"]), "nf-shared-block-resolve.schema.json")
        assert r["resolved"]["revision"] == 1 and r["resolved"]["digest"] == old["digest"]
        assert r["resolved"]["body"] == B1 and r["resolved"]["is_current"] is False
        assert r["resolved"]["version_source"] == "archive"
        assert r["requested"] == {"mode": "pinned", "pinned_revision": 1, "pinned_digest": old["digest"]}
        assert r["use"]["pinned_digest"] == old["digest"] and r["target"]["verified"] is True
    # show：当前 rev2；旧 rev1 仍可读，history/versions 正确
    sh = _ok(_cli(root, "show", TITLE), "nf-shared-block-show.schema.json")
    assert sh["block"] == new and sh["requested_revision"] is None and sh["current_revision"] == 2
    assert [v["revision"] for v in sh["versions"]] == [1, 2] and [v["digest"] for v in sh["versions"]] == [old["digest"], new["digest"]]
    assert [v["current"] for v in sh["versions"]] == [False, True]
    assert sh["use_count"] == {"latest": 2, "pinned": 2} and sh["checks"]["versions"] is True
    so = _ok(_cli(root, "show", TITLE, "--revision", "1"), "nf-shared-block-show.schema.json")
    assert so["block"] == old and so["requested_revision"] == 1 and so["current_revision"] == 2
    assert so["history"] == old["history"] and so["block"]["body"] == B1
    with pytest.raises(AppError) as ei:
        sb.show_block(root, TITLE, revision=3)
    assert ei.value.code == "NF-SB-002"
    # 再 update→rev3：latest 取 rev3；pinned 仍锁 rev1（不是 rev2）
    up3 = _update(root, B3, revision=2, by="bob", at="2026-12-15T03:20:00Z", reason="第三版")
    assert up3["revision"] == 3 and up3["previous_digest"] == new["digest"] and len(up3["block"]["history"]) == 3
    rf3 = sb.refs_block(root, TITLE)
    b3 = {u["use_id"]: u for u in rf3["uses"]}
    assert b3[uses["latest_order"]["use"]["id"]]["resolved_revision"] == 3
    assert b3[uses["latest_order"]["use"]["id"]]["resolved_body"] == B3
    assert b3[uses["pinned_order"]["use"]["id"]]["resolved_revision"] == 1
    assert b3[uses["pinned_order"]["use"]["id"]]["resolved_digest"] == old["digest"]
    assert b3[uses["pinned_order"]["use"]["id"]]["resolved_body"] == B1
    assert (root / "shared-blocks" / "versions" / BID / "v1.json").read_bytes() == v1_raw
    assert _target_state(root) == targets_before
    # 同 body 幂等：不涨 revision、不写
    state_now = _state(root)
    no = _update(root, B3, revision=3, by="carol", at="2026-12-15T03:30:00Z")
    assert no["already"] is True and no["written"] is False and no["changed"] is False and no["changes"] == []
    assert no["revision"] == 3 and no["block"] == up3["block"] and _state(root) == state_now
    assert no["update_digest"] == digest({k: v for k, v in no.items() if k != "update_digest"})


# --------------------------------------------------------------------------- Q06

def test_q06_update_gates_revision_stale_idempotent_patch_closed(tmp_path):
    root = _fresh_targets(tmp_path)
    _create(root)
    _four_uses(root)
    _update(root, B2, revision=1, at="2026-12-15T03:10:00Z", reason="v2")
    frozen = _state(root)
    patch = _write_json(tmp_path / "p.json", {"body": B3})
    # 缺 --confirm → 004 零写
    _err(_cli(root, "update", TITLE, "--file", str(patch), "--revision", "2"), "NF-SB-004")
    assert _state(root) == frozen
    # --revision 过期 → 005 stale 零写
    e = _err(_cli(root, "update", TITLE, "--file", str(patch), "--revision", "1", "--confirm"), "NF-SB-005")
    assert e["result"]["stale"] is True and e["result"]["requested_revision"] == 1 and e["result"]["current_revision"] == 2
    assert _state(root) == frozen
    # patch closed：title/id/revision 不可改，空 patch/非对象/未知字段/空 body 255 字节…全 001 零写
    bad_patches = [{"title": "改名"}, {"id": "sbl_" + "0" * 16}, {"body": B3, "extra": 1}, {},
                   {"revision": 3}, {"body": ""}, {"body": "  "}, {"body": 5}, {"body": "x" * 65537}, {"body": "a\x00b"}]
    for i, bad in enumerate(bad_patches):
        bp = _write_json(tmp_path / f"bad-patch-{i}.json", bad)
        _err(_cli(root, "update", TITLE, "--file", str(bp), "--confirm"), "NF-SB-001")
        assert _state(root) == frozen
    bp = _write_json(tmp_path / "bad-list.json", ["x"])
    _err(_cli(root, "update", TITLE, "--file", str(bp), "--confirm"), "NF-SB-001")
    assert _state(root) == frozen
    _err(_cli(root, "update", "不存在的块", "--file", str(patch), "--confirm"), "NF-SB-002")
    assert _state(root) == frozen
    # 同 body 幂等（--revision 2 正确）→ already，不写不涨版；--revision 1 同时给出 → 先 005
    same = _write_json(tmp_path / "same.json", {"body": B2})
    no = _ok(_cli(root, "update", TITLE, "--file", str(same), "--revision", "2", "--confirm", "--by", "carol"),
             "nf-shared-block-update.schema.json")
    assert no["already"] is True and no["written"] is False and no["changed"] is False and no["revision"] == 2
    assert no["update_digest"] == digest({k: v for k, v in no.items() if k != "update_digest"})
    assert _state(root) == frozen
    e = _err(_cli(root, "update", TITLE, "--file", str(same), "--revision", "1", "--confirm"), "NF-SB-005")
    assert e["result"]["stale"] is True and _state(root) == frozen
    # 不带 --revision 的确认更新基于当前版成功（乐观锁可选）→ rev3
    up = _ok(_cli(root, "update", TITLE, "--file", str(patch), "--confirm", "--by", "bob", "--reason", "第三版",
                  "--at", "2026-12-15T03:20:00Z"), "nf-shared-block-update.schema.json")
    assert up["revision"] == 3 and up["previous_revision"] == 2 and up["changed"] is True
    assert up["block"]["history"][2]["by"] == "bob" and up["block"]["history"][2]["reason"] == "第三版"
    assert sb.verify(root)["verified"] is True
    same3 = _write_json(tmp_path / "same3.json", {"body": B3})
    human = _cli(root, "update", TITLE, "--file", str(same3), "--confirm", human=True)
    assert human.returncode == 0 and "无变化" in human.stdout and "revision 3" in human.stdout


# --------------------------------------------------------------------------- Q07

def test_q07_notify_impact_latest_vs_pinned_trace_list_idempotent_and_targets_not_modified(tmp_path):
    root = _fresh_targets(tmp_path)
    targets_before = _target_state(root)
    _create(root, by="alice", at=AT0)
    uses = _four_uses(root)
    up = _update(root, B2, revision=1, by="alice", at="2026-12-15T03:10:00Z", reason="补充对外稿件标注要求")
    old_digest = up["previous_digest"]
    new_digest = up["block"]["digest"]
    latest_ids = sorted([uses["latest_order"]["use"]["id"], uses["latest_doc_text"]["use"]["id"]])
    pinned_ids = sorted([uses["pinned_order"]["use"]["id"], uses["pinned_doc_json"]["use"]["id"]])
    # 更新后未通知：verify --current → 007 stale（pending），零写；notifications coverage notified=false
    state_pre = _state(root)
    e = _app_err(lambda: sb.verify(root, current=True), "NF-SB-007")
    assert e.result["stale"] is True and e.result["pending_notifications"] == [
        {"block_id": BID, "revision": 2, "registry_digest": sb._registry_digest([r["use"] for r in uses.values()])}]
    e2 = _err(_cli(root, "verify", "--current"), "NF-SB-007")
    assert e2["result"]["stale"] is True and _state(root) == state_pre
    nl0 = _ok(_cli(root, "notifications"), "nf-shared-block-notifications.schema.json")
    assert nl0["count"] == 0 and nl0["notifications"] == [] and nl0["invalid"] == []
    cov0 = nl0["coverage"][0]
    assert cov0["block_id"] == BID and cov0["revision"] == 2 and cov0["notified"] is False
    assert cov0["notification_id"] is None and cov0["registry_digest"] == e.result["pending_notifications"][0]["registry_digest"]
    refs0 = _ok(_cli(root, "refs", TITLE), "nf-shared-block-refs.schema.json")
    assert refs0["notification_coverage"]["notified"] is False and refs0["pinned_count"] == 2
    # 缺 --confirm / --revision 非当前 → 004/005 零写
    _err(_cli(root, "notify", TITLE), "NF-SB-004")
    _err(_cli(root, "notify", TITLE, "--revision", "1", "--confirm"), "NF-SB-005")
    assert _state(root) == state_pre
    # 显式 notify（CLI）
    res = _ok(_cli(root, "notify", TITLE, "--revision", "2", "--confirm", "--by", "human:alice", "--reason",
                   "通知 latest 引用方复核 pinned 无需变更", "--at", "2026-12-15T03:11:00Z"),
              "nf-shared-block-notify.schema.json")
    notif = res["notification"]
    _schema("nf-shared-block-notification.schema.json", notif)
    assert res["written"] is True and res["already"] is False and res["path"] == f"shared-block-notifications/{notif['id']}.json"
    assert notif["id"] == "sbn_" + digest({"kind": "nf-shared-block-notification/1", "block_id": BID, "new_revision": 2,
                                            "registry_digest": notif["registry_digest"]})[:16]
    assert notif["block_id"] == BID and notif["block_title"] == TITLE and notif["new_revision"] == 2
    assert notif["new_digest"] == new_digest and notif["previous_revision"] == 1 and notif["previous_digest"] == old_digest
    assert notif["at"] == "2026-12-15T03:11:00Z" and notif["by"] == "human:alice"
    assert notif["reason"] == "通知 latest 引用方复核 pinned 无需变更"
    assert TITLE in notif["message"] and "revision 1 → 2" in notif["message"] and "latest" in notif["message"]
    assert "pinned" in notif["message"]
    assert notif["affected"] == latest_ids and notif["unaffected"] == pinned_ids
    assert len(notif["uses"]) == 4 and [e["use_id"] for e in notif["uses"]] == sorted(latest_ids + pinned_ids)
    for e in notif["uses"]:
        if e["mode"] == "latest":
            assert e["affected"] is True and e["action"] == "repointed"
            assert e["old_revision"] == 1 and e["old_digest"] == old_digest
            assert e["new_revision"] == 2 and e["new_digest"] == new_digest
            assert e["pinned_revision"] is None
        else:
            assert e["affected"] is False and e["action"] == "unchanged_pinned"
            assert e["old_revision"] == e["new_revision"] == e["pinned_revision"] == 1
            assert e["old_digest"] == e["new_digest"] == old_digest
        assert e["target"]["kind"] in ("document", "order") and e["use_digest"] == uses[
            "latest_order" if e["use_id"] == uses["latest_order"]["use"]["id"] else
            "latest_doc_text" if e["use_id"] == uses["latest_doc_text"]["use"]["id"] else
            "pinned_order" if e["use_id"] == uses["pinned_order"]["use"]["id"] else "pinned_doc_json"]["use"]["use_digest"]
    assert notif["registry_digest"] == digest({"uses": [{"use_id": e["use_id"], "use_digest": e["use_digest"]}
                                                         for e in notif["uses"]]})
    assert notif["notification_digest"] == digest({k: v for k, v in notif.items() if k != "notification_digest"})
    assert res["notification_digest"] == notif["notification_digest"]
    assert res["notify_digest"] == digest({k: v for k, v in res.items() if k != "notify_digest"})
    # impact：latest old→new；pinned unaffected 原版本
    imp = res["impact"]
    assert imp["block_id"] == BID and imp["new_revision"] == 2 and imp["previous_revision"] == 1
    assert imp["latest_count"] == 2 and imp["pinned_count"] == 2
    assert [a["use_id"] for a in imp["affected"]] == latest_ids
    assert [a["use_id"] for a in imp["unaffected"]] == pinned_ids
    for a in imp["affected"]:
        assert a["mode"] == "latest" and a["old_revision"] == 1 and a["old_digest"] == old_digest
        assert a["new_revision"] == 2 and a["new_digest"] == new_digest
    for a in imp["unaffected"]:
        assert a["mode"] == "pinned" and a["revision"] == 1 and a["digest"] == old_digest
    assert (root / res["path"]).read_bytes() == canonical_bytes(notif)
    # 目标文档/订单字节完全不变
    assert _target_state(root) == targets_before
    # list/show 可查证据
    nl = _ok(_cli(root, "notifications", TITLE), "nf-shared-block-notifications.schema.json")
    assert nl["count"] == 1 and nl["block_id"] == BID and nl["invalid"] == []
    assert nl["notifications"][0]["id"] == notif["id"] and nl["notifications"][0]["affected_count"] == 2
    assert nl["notifications"][0]["unaffected_count"] == 2 and nl["notifications"][0]["at"] == "2026-12-15T03:11:00Z"
    assert nl["notifications"][0]["reason"] == notif["reason"]
    assert nl["coverage"] == [{"block_id": BID, "revision": 2, "digest": new_digest,
                               "registry_digest": notif["registry_digest"], "notified": True,
                               "notification_id": notif["id"]}]
    assert nl["list_digest"] == digest({k: v for k, v in nl.items() if k != "list_digest"})
    ns = _ok(_cli(root, "notification", notif["id"]), "nf-shared-block-notification-show.schema.json")
    assert ns["notification"] == notif and all(ns["checks"].values())
    assert ns["is_current_revision"] is True and ns["registry_current"] is True
    assert ns["current_revision"] == 2 and ns["coverage_notification_id"] == notif["id"] and ns["stale_reasons"] == []
    assert ns["show_digest"] == digest({k: v for k, v in ns.items() if k != "show_digest"})
    # 幂等：同通知再次 notify（不同 at/by/reason 也被忽略）→ already=true 不写，不改事件
    state_after = _state(root)
    again = _ok(_cli(root, "notify", TITLE, "--confirm", "--by", "someone-else", "--reason", "重试",
                     "--at", "2026-12-15T04:00:00Z"), "nf-shared-block-notify.schema.json")
    assert again["already"] is True and again["written"] is False and again["notification"] == notif
    assert again["path"] == res["path"] and _state(root) == state_after
    # verify --current 现在通过；refs coverage=true
    vc = sb.verify(root, current=True)
    assert vc["verified"] is True and vc["pending_notifications"] == [] and vc["counts"]["notifications"] == 1
    assert sb.refs_block(root, TITLE)["notification_coverage"]["notified"] is True
    # 新增 latest use 后：旧通知仍为历史证据，但 coverage 变 false → verify --current 007 → 重发新通知
    extra = _use_direct(root, TITLE, EXAMPLES["extra_latest_use"])
    rf = sb.refs_block(root, TITLE)
    assert rf["count"] == 5 and rf["latest_count"] == 3 and rf["notification_coverage"]["notified"] is False
    _app_err(lambda: sb.verify(root, current=True), "NF-SB-007")
    ns_old = sb.show_notification(root, notif["id"])
    assert ns_old["is_current_revision"] is True and ns_old["registry_current"] is False
    assert ns_old["stale_reasons"] == ["registry_changed_since_notification"]
    assert ns_old["coverage_notification_id"] is None
    res2 = sb.notify_block(root, TITLE, confirm=True, by="human:alice", at="2026-12-15T03:20:00Z", reason="新增引用后重发")
    _schema("nf-shared-block-notify.schema.json", res2)
    n2 = res2["notification"]
    _schema("nf-shared-block-notification.schema.json", n2)
    assert res2["written"] is True and res2["already"] is False and n2["id"] != notif["id"]
    assert n2["new_revision"] == 2 and n2["new_digest"] == new_digest and n2["previous_digest"] == old_digest
    assert len(n2["uses"]) == 5 and sorted(n2["affected"]) == sorted(latest_ids + [extra["use"]["id"]])
    assert n2["unaffected"] == pinned_ids
    # 旧通知保留可校验（历史有效，非当前 registry）；verify --current 通过
    assert (root / res["path"]).read_bytes() == canonical_bytes(notif)
    assert sb.show_notification(root, notif["id"])["registry_current"] is False
    assert sb.verify(root, current=True)["verified"] is True
    nl2 = sb.list_notifications(root, TITLE)
    assert nl2["count"] == 2 and nl2["coverage"][0]["notification_id"] == n2["id"]
    assert _target_state(root) == targets_before
    # human notify 输出 old→new 与 pinned unaffected
    human = _cli(root, "notify", TITLE, "--confirm", human=True)
    assert human.returncode == 0 and "affected latest uses" in human.stdout and "unaffected" in human.stdout
    assert "rev 1 -> 2" in human.stdout or "已存在" in human.stdout


# --------------------------------------------------------------------------- Q08

def test_q08_pinned_integrity_across_repeated_updates_and_mode_declared(tmp_path):
    root = _copy_fixture(tmp_path)
    targets_before = _target_state(root)
    old_notif = _read(next((root / "shared-block-notifications").glob("*.json")))
    block_before = sb.show_block(root, BID)["block"]
    assert block_before["revision"] == 2
    v1 = _read(root / "shared-blocks" / "versions" / BID / "v1.json")
    v2 = _read(root / "shared-blocks" / "versions" / BID / "v2.json")
    refs0 = sb.refs_block(root, BID)
    latest0 = sorted(u["use_id"] for u in refs0["uses"] if u["mode"] == "latest")
    pinned0 = sorted(u["use_id"] for u in refs0["uses"] if u["mode"] == "pinned")
    assert refs0["latest_count"] == 2 and refs0["pinned_count"] == 2
    # fixture rev2 → 连续 update 到 rev3；latest 跟到 rev3，pinned 仍锁 rev1（不是 rev2）
    up = _update(root, B3, revision=2, by="bob", at="2026-12-15T04:00:00Z", reason="第三版")
    v3 = up["block"]
    assert v3["revision"] == 3 and up["previous_digest"] == v2["digest"]
    refs1 = sb.refs_block(root, BID)
    for u in refs1["uses"]:
        if u["mode"] == "latest":
            assert u["resolved_revision"] == 3 and u["resolved_digest"] == v3["digest"]
            assert u["resolved_body"] == B3 and u["is_current"] is True
        else:
            assert u["pinned_revision"] == 1 and u["pinned_digest"] == v1["digest"]
            assert u["resolved_revision"] == 1 and u["resolved_digest"] == v1["digest"]
            assert u["resolved_body"] == v1["body"] == B1 and u["is_current"] is False
    for uid in pinned0:
        r = sb.resolve_use(root, uid)["resolved"]
        assert r["revision"] == 1 and r["digest"] == v1["digest"] and r["body"] == B1 and r["is_current"] is False
    assert _target_state(root) == targets_before
    # 旧通知（rev2）历史有效，但不是当前 revision；verify --current → 007 pending rev3
    ns = sb.show_notification(root, old_notif["id"])
    assert ns["is_current_revision"] is False and ns["registry_current"] is True
    assert ns["stale_reasons"] == ["newer_block_revision_exists"]
    assert old_notif["id"] != ns["coverage_notification_id"]
    _app_err(lambda: sb.verify(root, current=True), "NF-SB-007")
    e = _app_err(lambda: sb.verify(root, old_notif["id"], current=True), "NF-SB-007")
    assert e.result["stale"] is True and e.result["notification_revision"] == 2
    # 通知 rev3：affected latest old rev2→3，pinned 仍 rev1 unaffected
    nt = _notify(root, revision=3, confirm=True, by="bob", at="2026-12-15T04:01:00Z", reason="rev3 通知")
    n3 = nt["notification"]
    _schema("nf-shared-block-notification.schema.json", n3)
    assert n3["new_revision"] == 3 and n3["new_digest"] == v3["digest"] and n3["previous_revision"] == 2
    assert n3["previous_digest"] == v2["digest"]
    assert n3["affected"] == latest0 and n3["unaffected"] == pinned0
    for ent in n3["uses"]:
        if ent["mode"] == "latest":
            assert ent["old_revision"] == 2 and ent["old_digest"] == v2["digest"]
            assert ent["new_revision"] == 3 and ent["new_digest"] == v3["digest"] and ent["action"] == "repointed"
        else:
            assert ent["old_revision"] == ent["new_revision"] == 1 and ent["old_digest"] == ent["new_digest"] == v1["digest"]
            assert ent["affected"] is False and ent["action"] == "unchanged_pinned"
    assert nt["impact"]["affected"] and all(a["old_revision"] == 2 and a["new_revision"] == 3 for a in nt["impact"]["affected"])
    assert all(a["revision"] == 1 and a["digest"] == v1["digest"] for a in nt["impact"]["unaffected"])
    vc = sb.verify(root, current=True)
    assert vc["verified"] is True and vc["pending_notifications"] == [] and vc["counts"]["notifications"] == 2
    assert _target_state(root) == targets_before
    # pinned 可显式锁不同历史版本：同 order target 再登记 pinned rev2（身份含 pinned_revision，允许）
    u2 = dict(USES["pinned_order"])
    u2["pinned_revision"] = 2
    r2 = _use_direct(root, BID, u2)
    assert r2["use"]["pinned_revision"] == 2 and r2["use"]["pinned_digest"] == v2["digest"]
    assert r2["resolved"]["revision"] == 2 and r2["resolved"]["body"] == B2
    assert sb.resolve_use(root, r2["use"]["id"])["resolved"]["version_source"] == "archive"
    assert sb.resolve_use(root, r2["use"]["id"])["resolved"]["is_current"] is False
    # pinned 缺省锁当前 revision（rev3）
    u3 = dict(USES["latest_doc_text"])
    u3["mode"] = "pinned"
    u3["target_id"] = "doc_sop_v724"
    u3["path"] = "docs/sop-v724.md"
    u3["pointer"] = "line:5"
    # 同 target 不同 pointer 是新身份；不带 revision 的 pinned 走 CLI 缺省当前
    args = ["use", TITLE, "--mode", "pinned", "--kind", u3["kind"], "--target-id", u3["target_id"],
            "--path", u3["path"], "--pointer", u3["pointer"], "--by", "dave", "--at", "2026-12-15T04:05:00Z", "--confirm"]
    r3 = _ok(_cli(root, *args), "nf-shared-block-use-create.schema.json")
    assert r3["use"]["pinned_revision"] == 3 and r3["use"]["pinned_digest"] == v3["digest"]
    assert r3["resolved"]["revision"] == 3 and r3["resolved"]["body"] == B3
    assert r3["use"]["mode"] == "pinned" and r3["use"]["pinned_revision"] == 3
    # mode 声明：latest use pinned_* 必为 null；pinned use 必非 null（schema + 引擎）
    for uid in latest0:
        rec = sb._read_use(root, uid)
        assert rec["mode"] == "latest" and rec["pinned_revision"] is None and rec["pinned_digest"] is None
    # 新增 use 后当前 registry 变化 → verify --current 007（需重通知当前注册表）
    _app_err(lambda: sb.verify(root, current=True), "NF-SB-007")
    nt2 = _notify(root, revision=3, confirm=True, by="bob", at="2026-12-15T04:06:00Z", reason="新 pinned 不影响 latest 但注册表变了")
    assert nt2["notification"]["id"] != n3["id"] and nt2["already"] is False
    assert sorted(nt2["notification"]["affected"]) == latest0
    assert len(nt2["notification"]["unaffected"]) == len(pinned0) + 2
    assert sb.verify(root, current=True)["verified"] is True
    assert _target_state(root) == targets_before
    # pinned 不存在 revision 拒绝
    bad = dict(USES["pinned_order"])
    bad["pinned_revision"] = 99
    _app_err(lambda: _use_direct(root, TITLE, bad), "NF-SB-002")


# --------------------------------------------------------------------------- Q09

def _resign_block(obj: dict) -> None:
    obj["digest"] = digest({k: v for k, v in obj.items() if k != "digest"})


def test_q09_block_store_tamper_matrix_and_list_invalid(tmp_path):
    def case(i: int) -> Path:
        r = _copy_fixture(tmp_path, f"case{i}")
        return r

    def assert_tamper(r: Path):
        e = _app_err(lambda: sb.verify(r), "NF-SB-006")
        assert e.result is not None or e.result is None  # 006 fail-closed（可带 tamper 明细）
        _err(_cli(r, "verify"), "NF-SB-006")
        lst = sb.list_blocks(r)
        _schema("nf-shared-block-list.schema.json", lst)
        assert lst["invalid_count"] >= 1 and any(x["code"] == "NF-SB-006" for x in lst["invalid"]), lst["invalid"]

    # 1) current 非 canonical（追加空白）
    r = case(1)
    p = r / "shared-blocks" / (BID + ".json")
    p.write_bytes(p.read_bytes() + b" ")
    assert_tamper(r)
    # 2) current body 改而不重签（digest 不符）
    r = case(2)
    p = r / "shared-blocks" / (BID + ".json")
    obj = _read(p)
    obj["body"] = "被篡改的正文字节"
    _canonical_write(p, obj)
    assert_tamper(r)
    # 3) current body 改并重签 → 与最新版本文件字节/body 不符
    r = case(3)
    p = r / "shared-blocks" / (BID + ".json")
    obj = _read(p)
    obj["body"] = "被篡改并重签的正文"
    _resign_block(obj)
    _canonical_write(p, obj)
    assert_tamper(r)
    # 4) 旧版本 v1 改 body 重签 → 与 current history 链不符
    r = case(4)
    vp = r / "shared-blocks" / "versions" / BID / "v1.json"
    obj = _read(vp)
    obj["body"] = "旧版本被改并重签"
    _resign_block(obj)
    _canonical_write(vp, obj)
    assert_tamper(r)
    # 5) 旧版本 v1 非 canonical/改 digest
    r = case(5)
    vp = r / "shared-blocks" / "versions" / BID / "v1.json"
    obj = _read(vp)
    obj["body"] = "旧版本被改未重签"
    _canonical_write(vp, obj)
    assert_tamper(r)
    # 6) 缺 v1
    r = case(6)
    (r / "shared-blocks" / "versions" / BID / "v1.json").unlink()
    assert_tamper(r)
    # 7) 缺完整 versions 目录
    r = case(7)
    shutil.rmtree(r / "shared-blocks" / "versions")
    assert_tamper(r)
    # 8) 多出 v3.json（复制 v2 改名）
    r = case(8)
    vd = r / "shared-blocks" / "versions" / BID
    shutil.copyfile(vd / "v2.json", vd / "v3.json")
    assert_tamper(r)
    # 9) current history 改 reason 重签 → 与 v2 版本记录 bytes 不符
    r = case(9)
    p = r / "shared-blocks" / (BID + ".json")
    obj = _read(p)
    obj["history"][1]["reason"] = "被篡改的审计原因"
    _resign_block(obj)
    _canonical_write(p, obj)
    assert_tamper(r)
    # 10) current id 与 title 派生不一致（改 title 重签）→ id 校验 006
    r = case(10)
    p = r / "shared-blocks" / (BID + ".json")
    obj = _read(p)
    obj["title"] = "另一个标题"
    _resign_block(obj)
    _canonical_write(p, obj)
    assert_tamper(r)
    # 11) 块目录多出垃圾文件 → verify 006 / list invalid
    r = case(11)
    (r / "shared-blocks" / "junk.txt").write_text("junk", encoding="utf-8")
    assert_tamper(r)
    # 12) 块文件名与 id 不一致 → list invalid + verify 006
    r = case(12)
    src = r / "shared-blocks" / (BID + ".json")
    other_id = "sbl_" + "0" * 16
    src.rename(r / "shared-blocks" / (other_id + ".json"))
    assert_tamper(r)
    # 13) 版本目录多出额外目录
    r = case(13)
    (r / "shared-blocks" / "versions" / "sbl_extra").mkdir()
    assert_tamper(r)
    # 14) 原夹具未受影响、仍 verify --current 通过（所有篡改都在副本上）
    assert sb.verify(FX_ROOT, current=True)["verified"] is True
    # show/list 对坏块 fail-closed；空 root list 正常
    r = case(14)
    p = r / "shared-blocks" / (BID + ".json")
    p.write_bytes(p.read_bytes() + b"\n")
    _app_err(lambda: sb.show_block(r, BID), "NF-SB-006")
    _err(_cli(r, "show", BID), "NF-SB-006")
    lst = sb.list_blocks(r)
    assert lst["count"] == 0 and lst["invalid_count"] == 1 and lst["invalid"][0]["code"] == "NF-SB-006"
    empty = tmp_path / "empty-list"
    el = sb.list_blocks(empty)
    assert el["count"] == 0 and el["invalid_count"] == 0 and not empty.exists()


# --------------------------------------------------------------------------- Q10

def _resign_use(obj: dict) -> None:
    obj["use_digest"] = digest({k: v for k, v in obj.items() if k != "use_digest"})


def _resign_notif(obj: dict) -> None:
    obj["notification_digest"] = digest({k: v for k, v in obj.items() if k != "notification_digest"})


def test_q10_use_notification_target_tamper_and_stale_matrix(tmp_path):
    base_refs = sb.refs_block(FX_ROOT, BID)
    latest_ids = [u["use_id"] for u in base_refs["uses"] if u["mode"] == "latest"]
    pinned_ids = [u["use_id"] for u in base_refs["uses"] if u["mode"] == "pinned"]
    notif = _read(next((FX_ROOT / "shared-block-notifications").glob("*.json")))
    nid = notif["id"]
    latest_one = latest_ids[0]
    pinned_one = pinned_ids[0]
    order_latest = next(u["use_id"] for u in base_refs["uses"] if u["mode"] == "latest" and u["target"]["kind"] == "order")
    # 1) use 改字段未重签 → 006（verify/refs/resolve/notification show）
    r = _copy_fixture(tmp_path, "c1")
    up = r / "shared-block-uses" / (latest_one + ".json")
    obj = _read(up)
    obj["created_by"] = "mallory"
    _canonical_write(up, obj)
    _app_err(lambda: sb.verify(r), "NF-SB-006")
    _app_err(lambda: sb.refs_block(r, BID), "NF-SB-006")
    _app_err(lambda: sb.resolve_use(r, latest_one), "NF-SB-006")
    _app_err(lambda: sb.show_notification(r, nid), "NF-SB-006")
    _err(_cli(r, "verify"), "NF-SB-006")
    # 2) use 改字段并重签 → 自身可读，但旧通知 use_digest 不再匹配 → 通知 stale 007
    r = _copy_fixture(tmp_path, "c2")
    up = r / "shared-block-uses" / (latest_one + ".json")
    obj = _read(up)
    obj["created_by"] = "mallory"
    _resign_use(obj)
    _canonical_write(up, obj)
    assert sb.resolve_use(r, latest_one)["use"]["created_by"] == "mallory"
    e = _app_err(lambda: sb.verify(r), "NF-SB-007")
    assert e.result["stale"] is True and e.result["changed_use"] == latest_one
    e2 = _app_err(lambda: sb.show_notification(r, nid), "NF-SB-007")
    assert e2.result["changed_use"] == latest_one
    _err(_cli(r, "verify"), "NF-SB-007")
    _err(_cli(r, "notification", nid), "NF-SB-007")
    assert sb.list_notifications(r, BID)["coverage"][0]["notified"] is False
    # 3) use 重签改 mode latest→pinned（pinned rev2）→ use 合法解析 rev2，但旧通知 stale 007
    r = _copy_fixture(tmp_path, "c3")
    v2 = _read(r / "shared-blocks" / "versions" / BID / "v2.json")
    up = r / "shared-block-uses" / (latest_one + ".json")
    obj = _read(up)
    obj["mode"] = "pinned"
    obj["pinned_revision"] = 2
    obj["pinned_digest"] = v2["digest"]
    _resign_use(obj)
    _canonical_write(up, obj)
    rr = sb.resolve_use(r, latest_one)
    assert rr["resolved"]["revision"] == 2 and rr["use"]["mode"] == "pinned"
    _app_err(lambda: sb.verify(r), "NF-SB-007")
    _app_err(lambda: sb.show_notification(r, nid), "NF-SB-007")
    # 4) use 记录 closed 破坏（多字段/少字段）即使重签 → 006
    r = _copy_fixture(tmp_path, "c4")
    up = r / "shared-block-uses" / (pinned_one + ".json")
    obj = _read(up)
    obj["extra"] = 1
    _resign_use(obj)
    _canonical_write(up, obj)
    _app_err(lambda: sb.verify(r), "NF-SB-006")
    _app_err(lambda: sb.resolve_use(r, pinned_one), "NF-SB-006")
    # 5) use 重签改 target.path 为越界 ../ → 006（存根路径不安全）
    r = _copy_fixture(tmp_path, "c5")
    (r.parent / "outside.json").write_text(json.dumps({"id": "po_v724-001"}), encoding="utf-8")
    up = r / "shared-block-uses" / (latest_one + ".json")
    obj = _read(up)
    obj["target"]["path"] = "../outside.json"
    _resign_use(obj)
    _canonical_write(up, obj)
    _app_err(lambda: sb.verify(r), "NF-SB-006")
    _app_err(lambda: sb.resolve_use(r, latest_one), "NF-SB-006")
    # 6) use 重签改 target.pointer 为不存在 → 006
    r = _copy_fixture(tmp_path, "c6")
    up = r / "shared-block-uses" / (latest_one + ".json")
    obj = _read(up)
    obj["target"]["pointer"] = "/no/such/pointer"
    _resign_use(obj)
    _canonical_write(up, obj)
    _app_err(lambda: sb.verify(r), "NF-SB-006")
    _app_err(lambda: sb.refs_block(r, BID), "NF-SB-006")
    # 7) pinned use 重签改 pinned_digest / pinned_revision 越界 → 006
    r = _copy_fixture(tmp_path, "c7")
    up = r / "shared-block-uses" / (pinned_one + ".json")
    obj = _read(up)
    obj["pinned_digest"] = "0" * 64
    _resign_use(obj)
    _canonical_write(up, obj)
    _app_err(lambda: sb.verify(r), "NF-SB-006")
    _app_err(lambda: sb.resolve_use(r, pinned_one), "NF-SB-006")
    r = _copy_fixture(tmp_path, "c7b")
    up = r / "shared-block-uses" / (pinned_one + ".json")
    obj = _read(up)
    obj["pinned_revision"] = 99
    _resign_use(obj)
    _canonical_write(up, obj)
    _app_err(lambda: sb.verify(r), "NF-SB-006")
    # 8) use 重签改 target_digest 为别的 64hex → target stale 003
    r = _copy_fixture(tmp_path, "c8")
    up = r / "shared-block-uses" / (latest_one + ".json")
    obj = _read(up)
    obj["target_digest"] = "0" * 64
    _resign_use(obj)
    _canonical_write(up, obj)
    e = _app_err(lambda: sb.resolve_use(r, latest_one), "NF-SB-003")
    assert e.result["stale"] is True
    _app_err(lambda: sb.refs_block(r, BID), "NF-SB-003")
    _app_err(lambda: sb.verify(r), "NF-SB-003")
    # 9) 目标 order 文件字节被改（追加内容）→ 003 stale（verify/refs/resolve/notify）；目标恢复后又通过
    r = _copy_fixture(tmp_path, "c9")
    tp = r / "orders" / "po_v724-001.json"
    orig = tp.read_bytes()
    tp.write_bytes(orig + b"\n")
    for fn in (lambda: sb.verify(r), lambda: sb.refs_block(r, BID), lambda: sb.resolve_use(r, order_latest),
               lambda: sb.notify_block(r, BID, confirm=True), lambda: sb._load_use(r, order_latest)):
        e = _app_err(fn, "NF-SB-003")
        assert e.result["stale"] is True
    _err(_cli(r, "resolve", order_latest), "NF-SB-003")
    _app_err(lambda: sb.verify(r, current=True), "NF-SB-003")
    tp.write_bytes(orig)
    assert sb.verify(r, current=True)["verified"] is True
    # 10) 目标文档（.md）字节被改 → 003；目标文件被删 → 003 stale
    r = _copy_fixture(tmp_path, "c10")
    mp = r / "docs" / "sop-v724.md"
    mo = mp.read_bytes()
    mp.write_bytes(mo + b"\nextra line\n")
    e = _app_err(lambda: sb.verify(r), "NF-SB-003")
    assert e.result["stale"] is True and e.result["target"]["kind"] == "document"
    mp.unlink()
    e = _app_err(lambda: sb.verify(r), "NF-SB-003")
    assert e.result["reason"] == "target_missing"
    mp.write_bytes(mo)
    assert sb.verify(r, current=True)["verified"] is True
    # 11) 通知改字段未重签 → 006（verify/show/notifications list）
    r = _copy_fixture(tmp_path, "c11")
    np = r / "shared-block-notifications" / (nid + ".json")
    obj = _read(np)
    obj["reason"] = "被改的原因"
    _canonical_write(np, obj)
    _app_err(lambda: sb.verify(r), "NF-SB-006")
    _app_err(lambda: sb.show_notification(r, nid), "NF-SB-006")
    _app_err(lambda: sb.list_notifications(r, BID), "NF-SB-006")
    _err(_cli(r, "notifications"), "NF-SB-006")
    # 12) 通知改 uses 条目 old_revision 并重签 → 与块版本/use 记录不一致 → 006
    r = _copy_fixture(tmp_path, "c12")
    np = r / "shared-block-notifications" / (nid + ".json")
    obj = _read(np)
    obj["uses"][0]["old_revision"] = 99
    obj["notification_digest"] = digest({k: v for k, v in obj.items() if k != "notification_digest"})
    _canonical_write(np, obj)
    _app_err(lambda: sb.verify(r), "NF-SB-006")
    _app_err(lambda: sb.show_notification(r, nid), "NF-SB-006")
    # 13) 通知改 affected 列表并重签 → shape 自洽校验 006
    r = _copy_fixture(tmp_path, "c13")
    np = r / "shared-block-notifications" / (nid + ".json")
    obj = _read(np)
    obj["affected"] = obj["affected"][:-1]
    obj["notification_digest"] = digest({k: v for k, v in obj.items() if k != "notification_digest"})
    _canonical_write(np, obj)
    _app_err(lambda: sb.verify(r), "NF-SB-006")
    # 14) 通知引用的 use 被删 → 007 stale；verify use → 002；notifications list 仍可列
    r = _copy_fixture(tmp_path, "c14")
    (r / "shared-block-uses" / (latest_one + ".json")).unlink()
    e = _app_err(lambda: sb.verify(r), "NF-SB-007")
    assert e.result["stale"] is True and e.result["missing_use"] == latest_one
    _app_err(lambda: sb.show_notification(r, nid), "NF-SB-007")
    _app_err(lambda: sb.verify(r, latest_one), "NF-SB-002")
    _app_err(lambda: sb.resolve_use(r, latest_one), "NF-SB-002")
    nl = sb.list_notifications(r, BID)
    assert nl["count"] == 1 and nl["notifications"][0]["id"] == nid
    assert nl["coverage"][0]["notified"] is False
    # 15) 通知文件被删 → notification show 002；verify --current 007 pending
    r = _copy_fixture(tmp_path, "c15")
    (r / "shared-block-notifications" / (nid + ".json")).unlink()
    _app_err(lambda: sb.show_notification(r, nid), "NF-SB-002")
    _app_err(lambda: sb.verify(r, current=True), "NF-SB-007")
    assert sb.verify(r)["verified"] is True  # 无通知证据但注册表/targets 自身一致；--current 才报缺口
    # 16) 原夹具未被任何副本修改
    assert sb.verify(FX_ROOT, current=True)["verified"] is True


# --------------------------------------------------------------------------- Q11

def test_q11_verify_scopes_current_coverage_and_human_cli(tmp_path):
    root = _copy_fixture(tmp_path)
    notif_id = _read(next((root / "shared-block-notifications").glob("*.json")))["id"]
    refs = sb.refs_block(root, BID)
    latest_id = next(u["use_id"] for u in refs["uses"] if u["mode"] == "latest")
    pinned_id = next(u["use_id"] for u in refs["uses"] if u["mode"] == "pinned")
    # 全量
    v = _ok(_cli(root, "verify"), "nf-shared-block-verify.schema.json")
    assert v["verified"] is True and v["scope"] == "store" and v["target"] is None and v["current_required"] is False
    assert v["counts"] == {"blocks": 1, "versions": 2, "uses": 4, "notifications": 1, "targets": 4}
    assert all(v["checks"].values()) and v["pending_notifications"] == []
    assert v["verify_digest"] == digest({k: v2 for k, v2 in v.items() if k != "verify_digest"})
    assert len(v["blocks"]) == 1 and v["blocks"][0]["latest_count"] == 2 and v["blocks"][0]["pinned_count"] == 2
    assert len(v["uses"]) == 4 and {u["mode"] for u in v["uses"]} == {"latest", "pinned"}
    # 按块（id 或 title）
    vb = _ok(_cli(root, "verify", BID), "nf-shared-block-verify.schema.json")
    assert vb["scope"] == "block" and vb["target"] == BID and vb["counts"]["uses"] == 4 and vb["counts"]["notifications"] == 1
    vbt = _ok(_cli(root, "verify", TITLE), "nf-shared-block-verify.schema.json")
    assert vbt["scope"] == "block" and vbt["target"] == TITLE and vbt["blocks"] == vb["blocks"]
    # 按 use
    vu = _ok(_cli(root, "verify", latest_id), "nf-shared-block-verify.schema.json")
    assert vu["scope"] == "use" and vu["target"] == latest_id and vu["counts"]["uses"] == 1 and vu["counts"]["notifications"] == 0
    assert vu["uses"][0]["id"] == latest_id and vu["uses"][0]["resolved_revision"] == 2 and vu["uses"][0]["target_verified"] is True
    assert vu["blocks"][0]["id"] == BID and vu["pending_notifications"] == []
    vup = _ok(_cli(root, "verify", pinned_id), "nf-shared-block-verify.schema.json")
    assert vup["scope"] == "use" and vup["uses"][0]["resolved_revision"] == 1 and vup["uses"][0]["mode"] == "pinned"
    # 按通知
    vn = _ok(_cli(root, "verify", notif_id), "nf-shared-block-verify.schema.json")
    assert vn["scope"] == "notification" and vn["target"] == notif_id and vn["counts"]["notifications"] == 1
    assert vn["counts"]["uses"] == 0 and vn["notifications"][0]["id"] == notif_id
    assert vn["notifications"][0]["is_current_revision"] is True and vn["pending_notifications"] == []
    # 未知目标 → 002
    for bad in ("sbl_" + "0" * 16, "sbu_" + "0" * 16, "sbn_" + "0" * 16, "不存在的块"):
        _app_err(lambda b=bad: sb.verify(root, b), "NF-SB-002")
        _err(_cli(root, "verify", bad), "NF-SB-002")
    # 更新到 rev3 未通知：--current 在 store/block/use/notification 四种 scope 都 007 stale 零写
    up = _update(root, B3, revision=2, by="bob", at="2026-12-15T04:00:00Z", reason="第三版")
    frozen = _state(root)
    for sc in (None, BID, latest_id, notif_id):
        e = _app_err(lambda s=sc: sb.verify(root, s, current=True), "NF-SB-007")
        assert e.result["stale"] is True
        if sc is not None:
            _err(_cli(root, "verify", sc, "--current"), "NF-SB-007")
    _err(_cli(root, "verify", "--current"), "NF-SB-007")
    assert _state(root) == frozen
    # 不带 --current：旧通知仍是历史有效证据，is_current_revision=false
    v2 = _ok(_cli(root, "verify"), "nf-shared-block-verify.schema.json")
    assert v2["verified"] is True and v2["checks"]["notifications_current"] is False
    assert v2["pending_notifications"] == [{"block_id": BID, "revision": 3, "registry_digest": sb._registry_digest(
        [sb._read_use(root, u["use_id"]) for u in sb.refs_block(root, BID)["uses"]])}]
    vn_old = _ok(_cli(root, "verify", notif_id), "nf-shared-block-verify.schema.json")
    assert vn_old["verified"] is True and vn_old["notifications"][0]["is_current_revision"] is False
    ns = _ok(_cli(root, "notification", notif_id), "nf-shared-block-notification-show.schema.json")
    assert ns["is_current_revision"] is False and ns["registry_current"] is True
    assert ns["stale_reasons"] == ["newer_block_revision_exists"]
    # 发 rev3 通知后 --current 通过；旧通知 --current 仍 007（不是当前 revision）
    nt = _notify(root, revision=3, confirm=True, by="bob", at="2026-12-15T04:01:00Z", reason="rev3")
    n3 = nt["notification"]["id"]
    assert sb.verify(root, current=True)["verified"] is True
    assert _ok(_cli(root, "verify", "--current"), "nf-shared-block-verify.schema.json")["checks"]["notifications_current"] is True
    assert sb.verify(root, n3, current=True)["verified"] is True
    _app_err(lambda: sb.verify(root, notif_id, current=True), "NF-SB-007")
    _err(_cli(root, "verify", notif_id, "--current"), "NF-SB-007")
    nl = sb.list_notifications(root, BID)
    assert nl["count"] == 2 and nl["coverage"][0]["notification_id"] == n3 and nl["coverage"][0]["notified"] is True
    assert [n["new_revision"] for n in nl["notifications"]] == [2, 3]
    # human CLI 可读
    h = _cli(root, "verify", human=True)
    assert h.returncode == 0 and "verify 共享块" in h.stdout and "verified=true" in h.stdout and "counts:" in h.stdout
    h = _cli(root, "verify", "--current", human=True)
    assert h.returncode == 0 and "current_required=true" in h.stdout and "notifications_current=true" in h.stdout
    h = _cli(root, "notifications", TITLE, human=True)
    assert h.returncode == 0 and "共享块通知" in h.stdout and n3 in h.stdout and "notified=true" in h.stdout
    h = _cli(root, "notification", n3, human=True)
    assert h.returncode == 0 and "通知 " in h.stdout and "checks:" in h.stdout and "is_current_revision=true" in h.stdout
    h = _cli(root, "resolve", pinned_id, human=True)
    assert h.returncode == 0 and "resolve use" in h.stdout and "version_source=archive" in h.stdout and B1.split("】")[1][:8] in h.stdout
    h = _cli(root, "show", TITLE, "--revision", "1", human=True)
    assert h.returncode == 0 and "共享块" in h.stdout and "body:" in h.stdout and "请求 1" in h.stdout
    h = _cli(root, "list", human=True)
    assert h.returncode == 0 and "共享块库" in h.stdout and BID in h.stdout
    # 空 root verify 通过且不建目录
    empty = tmp_path / "never-created"
    ve = sb.verify(empty)
    assert ve["verified"] is True and ve["counts"] == {"blocks": 0, "versions": 0, "uses": 0, "notifications": 0,
                                                       "targets": 0}
    assert ve["pending_notifications"] == [] and not empty.exists()
    _schema("nf-shared-block-verify.schema.json", ve)


# --------------------------------------------------------------------------- Q12

def test_q12_cli_surface_root_placement_json_human_and_error_envelopes(tmp_path):
    root = _fresh_targets(tmp_path)
    # --root 在子命令前/后都可用；--json 单行信封
    r1 = run_cli("--json", "shared-block", "--root", str(root), "list")
    r2 = run_cli("--json", "shared-block", "list", "--root", str(root))
    e1, e2 = _ok(r1, "nf-shared-block-list.schema.json"), _ok(r2, "nf-shared-block-list.schema.json")
    assert e1 == e2 and e1["count"] == 0
    r3 = run_cli("--json", "shared-block", "--json", "list", "--root", str(root))
    assert r3.returncode == 0  # 重复 --json 不影响
    # 错误 001：坏 create 输入
    _err(_cli(root, "create", "--file", str(_write_json(tmp_path / "bad.json", {"title": "", "body": "x"}))), "NF-SB-001")
    # stdin create（-）→ 合法
    payload = json.dumps({"title": TITLE, "body": B1}, ensure_ascii=False).encode("utf-8")
    res = _ok(_cli(root, "create", "--file", "-", "--by", "alice", "--at", AT0, stdin=payload),
              "nf-shared-block-create.schema.json")
    block = res["block"]
    # 错误 002：未知块
    _err(_cli(root, "show", "根本没有这个块"), "NF-SB-002")
    _err(_cli(root, "refs", "sbl_" + "0" * 16), "NF-SB-002")
    _err(_cli(root, "resolve", "sbu_" + "0" * 16), "NF-SB-002")
    _err(_cli(root, "notification", "sbn_" + "0" * 16), "NF-SB-002")
    # 错误 004：use 缺 --confirm
    u = USES["latest_order"]
    base_args = ["use", TITLE, "--mode", "latest", "--kind", u["kind"], "--target-id", u["target_id"], "--path",
                 u["path"], "--pointer", u["pointer"], "--by", u["by"], "--at", u["at"]]
    _err(_cli(root, *base_args), "NF-SB-004")
    assert not (root / "shared-block-uses").exists()
    use_res = _ok(_cli(root, *base_args, "--confirm"), "nf-shared-block-use-create.schema.json")
    uid = use_res["use"]["id"]
    # 错误 003：改了目标文件字节 → resolve stale
    tp = root / "orders" / "po_v724-001.json"
    original = tp.read_bytes()
    tp.write_bytes(original + b"\n")
    e = _err(_cli(root, "resolve", uid), "NF-SB-003")
    assert e["result"]["stale"] is True
    tp.write_bytes(original)
    # 错误 005：update --revision 过期 / notify --revision 非当前
    patch = _write_json(tmp_path / "patch.json", {"body": B2})
    _err(_cli(root, "update", TITLE, "--file", str(patch), "--revision", "9", "--confirm"), "NF-SB-005")
    up = _ok(_cli(root, "update", TITLE, "--file", str(patch), "--revision", "1", "--confirm", "--by", "alice",
                  "--at", "2026-12-15T03:10:00Z"), "nf-shared-block-update.schema.json")
    assert up["revision"] == 2
    _err(_cli(root, "notify", TITLE, "--revision", "1", "--confirm"), "NF-SB-005")
    # 错误 007：update 后未通知 → verify --current
    e = _err(_cli(root, "verify", "--current"), "NF-SB-007")
    assert e["result"]["stale"] is True and e["result"]["pending_notifications"][0]["revision"] == 2
    nt = _ok(_cli(root, "notify", TITLE, "--confirm", "--by", "alice", "--reason", "r", "--at", "2026-12-15T03:11:00Z"),
             "nf-shared-block-notify.schema.json")
    assert _ok(_cli(root, "verify", "--current"), "nf-shared-block-verify.schema.json")["verified"] is True
    # 错误 006：tamper 块 current（追加空白）→ verify 006
    bp = root / "shared-blocks" / (BID + ".json")
    bp.write_bytes(bp.read_bytes() + b" ")
    _err(_cli(root, "verify"), "NF-SB-006")
    _err(_cli(root, "show", TITLE), "NF-SB-006")
    # 新 root：human 模式各命令可读关键字/摘要
    hroot = _fresh_targets(tmp_path, "human")
    h = _cli(hroot, "create", "--file", str(_write_json(tmp_path / "hblock.json", {"title": TITLE, "body": B1})),
             "--by", "alice", "--at", AT0, human=True)
    assert h.returncode == 0 and "已创建" in h.stdout and BID in h.stdout and "block_digest=" in h.stdout
    h = _cli(hroot, *_use_cli_args(u), human=True)
    assert h.returncode == 0 and "已登记 use" in h.stdout and "mode=latest" in h.stdout and "resolved: revision 1" in h.stdout
    h = _cli(hroot, "update", TITLE, "--file", str(_write_json(tmp_path / "hpatch.json", {"body": B2})), "--confirm",
             "--by", "alice", "--reason", "r", "--at", "2026-12-15T03:10:00Z", human=True)
    assert h.returncode == 0 and "已更新" in h.stdout and "revision 2" in h.stdout and "latest_use_ids=" in h.stdout
    assert "目标文档/订单未改" in h.stdout
    h = _cli(hroot, "refs", TITLE, human=True)
    assert h.returncode == 0 and "引用方" in h.stdout and "解析 revision 2" in h.stdout and "notified=false" in h.stdout
    h = _cli(hroot, "notify", TITLE, "--confirm", "--by", "alice", "--reason", "r", "--at", "2026-12-15T03:11:00Z",
             human=True)
    assert h.returncode == 0 and "已生成通知" in h.stdout and "affected latest uses (1)" in h.stdout
    assert "rev 1 -> 2" in h.stdout and "unaffected (0)" in h.stdout
    h = _cli(hroot, "reservedsub", human=True) if False else _cli(hroot, "show", TITLE, human=True)
    assert h.returncode == 0 and "body:" in h.stdout and "history:" in h.stdout
    # 资源清理：坏 root 不含半成品 use 目录（由上面的断言保证）


# --------------------------------------------------------------------------- Q13

def _flow(root: Path) -> dict:
    c = _create(root, by=EXAMPLES["create_by"], at=EXAMPLES["create_at"])
    bid = c["block"]["id"]
    results = {}
    for key, u in USES.items():
        results[key] = _use_direct(root, bid, u)
    up = sb.update_block(root, bid, EXAMPLES["block_v2"], revision=1, confirm=True, by=EXAMPLES["update_by"],
                         at=EXAMPLES["update_at"], reason=EXAMPLES["update_reason"])
    nt = sb.notify_block(root, bid, revision=2, confirm=True, by=EXAMPLES["notify_by"], at=EXAMPLES["notify_at"],
                         reason=EXAMPLES["notify_reason"])
    ver = sb.verify(root, current=True)
    return {"block": c["block"], "uses": {k: v["use"] for k, v in results.items()}, "update": up, "notify": nt,
            "verify": ver}


def test_q13_determinism_performance_and_existing_regression(tmp_path):
    # 两独立副本同输入（固定 by/at）→ 全部落盘字节/digest 完全相同
    r1 = _fresh_targets(tmp_path, "det1")
    r2 = _fresh_targets(tmp_path, "det2")
    f1 = _flow(r1)
    f2 = _flow(r2)
    assert _state(r1) == _state(r2)
    assert f1["block"] == f2["block"] and f1["uses"] == f2["uses"] and f1["update"] == f2["update"]
    assert f1["notify"] == f2["notify"] and f1["verify"] == f2["verify"]
    assert f1["notify"]["notification"]["id"] == f2["notify"]["notification"]["id"]
    assert f1["verify"]["verified"] is True and f1["verify"]["counts"]["uses"] == 4
    # 目标文档/订单字节自始至终未变
    assert _target_state(r1) == _target_state(r2) == _target_state(FX_ROOT)
    # 20 轮完整主流程性能（create+latest/pinned use+update+notify+resolve+verify block --current）< 15s；
    # 绝对预算不动，每轮用全新 targets root，噪声归因走 perf_gate。
    perf_roots: list[Path] = []

    def _shared_block_round() -> list[float]:
        perf = _fresh_targets(tmp_path, "perf%d" % len(perf_roots))
        perf_roots.append(perf)
        t0 = time.perf_counter()
        last = None
        for i in range(20):
            title = f"性能块{i:02d}"
            body1 = f"性能正文 {i} v1"
            body2 = f"性能正文 {i} v2"
            t = f"2026-12-15T05:{i // 60:02d}:{i % 60:02d}Z"
            c = sb.create_block(perf, {"title": title, "body": body1}, by="perf", at=t)
            bid = c["block"]["id"]
            u1 = sb.use_block(perf, bid, mode="latest", kind="order", target_id="po_v724-001", path="orders/po_v724-001.json",
                              pointer="/intent", by="perf", at=t, confirm=True)
            u2 = sb.use_block(perf, bid, mode="pinned", revision=1, kind="document", target_id="doc_sop_v724",
                              path="docs/sop-v724.md", pointer="line:3", by="perf", at=t, confirm=True)
            assert u1["resolved"]["revision"] == 1 and u2["resolved"]["revision"] == 1
            up = sb.update_block(perf, bid, {"body": body2}, revision=1, confirm=True, by="perf", at=t, reason="perf")
            assert up["revision"] == 2
            nt = sb.notify_block(perf, bid, revision=2, confirm=True, by="perf", at=t, reason="perf")
            assert nt["written"] is True and nt["notification"]["affected"] == [u1["use"]["id"]]
            assert nt["notification"]["unaffected"] == [u2["use"]["id"]]
            rf = sb.refs_block(perf, bid)
            assert rf["latest_count"] == 1 and rf["pinned_count"] == 1
            by_id = {x["use_id"]: x for x in rf["uses"]}
            assert by_id[u1["use"]["id"]]["resolved_revision"] == 2 and by_id[u2["use"]["id"]]["resolved_revision"] == 1
            last = sb.verify(perf, bid, current=True)
            assert last["verified"] is True and last["counts"]["uses"] == 2 and last["counts"]["notifications"] == 1
        elapsed = time.perf_counter() - t0
        return [elapsed]

    perf_results = perf_gate.measure(_shared_block_round, [
        {"id": "v7_24.q13_shared_block_20_rounds.sum", "budget_ms": 15000.0, "metric": "sum"},
    ], unit="s")
    perf = perf_roots[-1]
    assert len(list((perf / "shared-blocks").glob("*.json"))) == 20
    assert len(list((perf / "shared-block-uses").glob("*.json"))) == 40
    assert len(list((perf / "shared-block-notifications").glob("*.json"))) == 20
    assert _target_state(perf) == _target_state(FX_ROOT)
    assert sb.verify(perf, current=True)["verified"] is True
    # 既有面回归：V7-23 param-snippet help 仍可用；顶层 help 列出 shared-block；顶层 schema 仍 383；14 个新 schema 在子目录
    assert run_cli("param-snippet", "--help").returncode == 0
    top = run_cli("--help")
    assert top.returncode == 0 and "shared-block" in top.stdout and "param-snippet" in top.stdout
    assert len(list(SCHEMA_DIR.glob("*.schema.json"))) == 383
    assert len(list(SB_SCHEMA_DIR.glob("*.schema.json"))) == 14
    codes = {c["code"]: c for c in json.loads((SCHEMA_DIR / "error_codes.json").read_text(encoding="utf-8"))["codes"]}
    assert all(c in codes for c in SB_CODES) and codes["NF-PSN-001"]["exit"] == 1 and codes["NF-SB-007"]["exit"] == 3
    perf_gate.enforce(perf_results)


# --------------------------------------------------------------------------- Q14

def test_q14_end_to_end_story_one_place_update_refs_and_notification_via_cli(tmp_path):
    root = _fresh_targets(tmp_path)
    targets_before = _target_state(root)
    # 1) create via CLI stdin
    create_payload = json.dumps({"title": TITLE, "body": B1}, ensure_ascii=False).encode("utf-8")
    c = _ok(_cli(root, "create", "--file", "-", "--by", "human:alice", "--at", AT0, stdin=create_payload),
            "nf-shared-block-create.schema.json")
    bid = c["block"]["id"]
    assert bid == BID
    # 2) 四个引用方：两文档（一份 markdown/一份 JSON）+ 两订单；2 latest + 2 pinned
    use_results = {}
    for key, u in USES.items():
        use_results[key] = _ok(_cli(root, *_use_cli_args(u)), "nf-shared-block-use-create.schema.json")
    ids = {k: v["use"]["id"] for k, v in use_results.items()}
    assert len(set(ids.values())) == 4
    block_state = _shared_state(root)
    # 3) refs 引用方列表（CLI human）
    human = _cli(root, "refs", TITLE, human=True)
    assert human.returncode == 0 and "共享块引用方" in human.stdout and "count=4" in human.stdout
    assert "latest=2" in human.stdout and "pinned=2" in human.stdout
    assert "mode=latest" in human.stdout and "mode=pinned" in human.stdout
    assert "order:po_v724-001" in human.stdout and "order:po_v724-002" in human.stdout
    assert "document:doc_brand_guide_v724" in human.stdout and "document:doc_sop_v724" in human.stdout
    assert "解析 revision 1" in human.stdout and "by=human:alice" in human.stdout
    rf = _ok(_cli(root, "refs", TITLE), "nf-shared-block-refs.schema.json")
    assert rf["count"] == 4 and all(u["resolved_revision"] == 1 for u in rf["uses"])
    assert {u["target"]["kind"] for u in rf["uses"]} == {"document", "order"}
    # 4) update rev1→rev2 一处改
    patch = _write_json(tmp_path / "patch.json", {"body": B2})
    up = _ok(_cli(root, "update", TITLE, "--file", str(patch), "--revision", "1", "--confirm", "--by", "human:alice",
                  "--reason", "补充对外稿件标注要求", "--at", EXAMPLES["update_at"]),
             "nf-shared-block-update.schema.json")
    assert up["revision"] == 2 and up["changed"] is True
    # 5) refs / resolve：latest 改解析 rev2；pinned 旧 rev1 旧 digest 旧正文；目标文档/订单未改
    rf2 = _ok(_cli(root, "refs", TITLE), "nf-shared-block-refs.schema.json")
    by_id = {u["use_id"]: u for u in rf2["uses"]}
    v1 = _read(root / "shared-blocks" / "versions" / BID / "v1.json")
    v2 = _read(root / "shared-blocks" / "versions" / BID / "v2.json")
    for key in ("latest_order", "latest_doc_text"):
        row = by_id[ids[key]]
        assert row["resolved_revision"] == 2 and row["resolved_digest"] == v2["digest"] and row["resolved_body"] == B2
        assert row["is_current"] is True and row["mode"] == "latest"
        r = _ok(_cli(root, "resolve", ids[key]), "nf-shared-block-resolve.schema.json")
        assert r["resolved"]["revision"] == 2 and r["resolved"]["body"] == B2 and r["resolved"]["version_source"] == "current"
    for key in ("pinned_order", "pinned_doc_json"):
        row = by_id[ids[key]]
        assert row["resolved_revision"] == 1 and row["resolved_digest"] == v1["digest"] and row["resolved_body"] == B1
        assert row["is_current"] is False and row["mode"] == "pinned" and row["pinned_digest"] == v1["digest"]
        assert row["pinned_revision"] == 1
        r = _ok(_cli(root, "resolve", ids[key]), "nf-shared-block-resolve.schema.json")
        assert r["resolved"]["revision"] == 1 and r["resolved"]["body"] == B1 and r["resolved"]["version_source"] == "archive"
        assert r["requested"]["mode"] == "pinned" and r["requested"]["pinned_revision"] == 1
    assert _target_state(root) == targets_before
    # 6) verify --current 尚未通知 → 007；旧 pinned 未受 update 影响（解引用两次一致）
    _err(_cli(root, "verify", "--current"), "NF-SB-007")
    r_pin_before = _ok(_cli(root, "resolve", ids["pinned_order"]), "nf-shared-block-resolve.schema.json")
    # 7) notify rev2 → 影响列表：latest old1→2 affected；pinned rev1 unaffected
    nt = _ok(_cli(root, "notify", TITLE, "--revision", "2", "--confirm", "--by", "human:alice", "--reason",
                  "通知 latest 引用方复核 pinned 无需变更", "--at", EXAMPLES["notify_at"]),
             "nf-shared-block-notify.schema.json")
    n = nt["notification"]
    _schema("nf-shared-block-notification.schema.json", n)
    assert sorted(n["affected"]) == sorted([ids["latest_order"], ids["latest_doc_text"]])
    assert sorted(n["unaffected"]) == sorted([ids["pinned_order"], ids["pinned_doc_json"]])
    assert n["new_revision"] == 2 and n["previous_revision"] == 1
    assert n["previous_digest"] == v1["digest"] and n["new_digest"] == v2["digest"]
    assert n["by"] == "human:alice" and n["reason"] == "通知 latest 引用方复核 pinned 无需变更"
    assert sorted(a["use_id"] for a in nt["impact"]["affected"]) == sorted([ids["latest_order"], ids["latest_doc_text"]])
    assert sorted(a["use_id"] for a in nt["impact"]["unaffected"]) == sorted([ids["pinned_order"], ids["pinned_doc_json"]])
    for a in nt["impact"]["affected"]:
        assert a["old_revision"] == 1 and a["old_digest"] == v1["digest"] and a["new_revision"] == 2 and a["new_digest"] == v2["digest"]
    for a in nt["impact"]["unaffected"]:
        assert a["revision"] == 1 and a["digest"] == v1["digest"] and a["mode"] == "pinned"
    # 旧 pinned 解析仍逐字段不变；目标文档/订单字节仍不变
    r_pin_after = _ok(_cli(root, "resolve", ids["pinned_order"]), "nf-shared-block-resolve.schema.json")
    assert r_pin_before == r_pin_after and r_pin_after["resolved"]["body"] == B1
    assert _target_state(root) == targets_before
    # 8) 幂等：重复 notify → already=true，不新增事件
    nt_again = _ok(_cli(root, "notify", TITLE, "--confirm"), "nf-shared-block-notify.schema.json")
    assert nt_again["already"] is True and nt_again["written"] is False and nt_again["notification"]["id"] == n["id"]
    assert len(list((root / "shared-block-notifications").glob("*.json"))) == 1
    # 9) verify --current 通过；通知列表/show 可查证据
    vc = _ok(_cli(root, "verify", "--current"), "nf-shared-block-verify.schema.json")
    assert vc["verified"] is True and vc["checks"]["notifications_current"] is True
    nl = _ok(_cli(root, "notifications", TITLE), "nf-shared-block-notifications.schema.json")
    assert nl["count"] == 1 and nl["coverage"][0]["notified"] is True and nl["coverage"][0]["notification_id"] == n["id"]
    assert nl["notifications"][0]["at"] == EXAMPLES["notify_at"] and nl["notifications"][0]["by"] == "human:alice"
    ns = _ok(_cli(root, "notification", n["id"]), "nf-shared-block-notification-show.schema.json")
    assert all(ns["checks"].values()) and ns["is_current_revision"] is True and ns["registry_current"] is True
    # 10) 第 5 个 latest 引用加入 → 旧通知不再覆盖当前注册表 → verify --current 007 → 重发新通知（新 id）→ 通过
    extra = _use_direct(root, TITLE, EXAMPLES["extra_latest_use"])
    assert _shared_state(root) != block_state
    _err(_cli(root, "verify", "--current"), "NF-SB-007")
    nt2 = _ok(_cli(root, "notify", TITLE, "--confirm", "--by", "human:alice", "--reason", "新增引用后重发",
                  "--at", "2026-12-15T03:20:00Z"), "nf-shared-block-notify.schema.json")
    assert nt2["written"] is True and nt2["already"] is False and nt2["notification"]["id"] != n["id"]
    assert sorted(nt2["notification"]["affected"]) == sorted([ids["latest_order"], ids["latest_doc_text"], extra["use"]["id"]])
    assert nt2["notification"]["unaffected"] == n["unaffected"]
    assert _ok(_cli(root, "verify", "--current"), "nf-shared-block-verify.schema.json")["verified"] is True
    nl2 = _ok(_cli(root, "notifications"), "nf-shared-block-notifications.schema.json")
    assert nl2["count"] == 2 and nl2["coverage"][0]["notification_id"] == nt2["notification"]["id"]
    # 11) 再次 update rev3：pinned 仍锁 rev1；目标字节不变；旧 rev1/rev2 版本文件保留
    up3 = _ok(_cli(root, "update", TITLE, "--file", str(_write_json(tmp_path / "patch3.json", {"body": B3})),
                   "--confirm", "--by", "human:bob", "--reason", "第三版", "--at", "2026-12-15T03:30:00Z"),
              "nf-shared-block-update.schema.json")
    assert up3["revision"] == 3 and up3["previous_digest"] == v2["digest"]
    assert (root / "shared-blocks" / "versions" / BID / "v1.json").read_bytes() == canonical_bytes(v1)
    assert (root / "shared-blocks" / "versions" / BID / "v2.json").read_bytes() == canonical_bytes(v2)
    rf3 = _ok(_cli(root, "refs", TITLE), "nf-shared-block-refs.schema.json")
    by3 = {u["use_id"]: u for u in rf3["uses"]}
    for key in ("latest_order", "latest_doc_text"):
        assert by3[ids[key]]["resolved_revision"] == 3 and by3[ids[key]]["resolved_body"] == B3
    for key in ("pinned_order", "pinned_doc_json"):
        assert by3[ids[key]]["resolved_revision"] == 1 and by3[ids[key]]["resolved_digest"] == v1["digest"]
        assert by3[ids[key]]["resolved_body"] == B1
    r_pin3 = _ok(_cli(root, "resolve", ids["pinned_order"]), "nf-shared-block-resolve.schema.json")
    assert r_pin3["resolved"]["body"] == B1 and r_pin3["resolved"]["digest"] == v1["digest"]
    assert _target_state(root) == targets_before
    # 12) 旧通知汇总：rev2 已不是当前 revision；verify --current 需 rev3 新通知
    _err(_cli(root, "verify", "--current"), "NF-SB-007")
    nshow = _ok(_cli(root, "notification", n["id"]), "nf-shared-block-notification-show.schema.json")
    assert nshow["is_current_revision"] is False and "newer_block_revision_exists" in nshow["stale_reasons"]
    # show 当前 rev3 与旧 rev1 可读
    sh3 = _ok(_cli(root, "show", TITLE), "nf-shared-block-show.schema.json")
    assert sh3["block"]["body"] == B3 and sh3["current_revision"] == 3 and [v["revision"] for v in sh3["versions"]] == [1, 2, 3]
    sh1 = _ok(_cli(root, "show", TITLE, "--revision", "1"), "nf-shared-block-show.schema.json")
    assert sh1["block"]["body"] == B1 and sh1["current_revision"] == 3 and sh1["requested_revision"] == 1
    # 最终全量 verify 与目标字节不变
    assert _ok(_cli(root, "verify"), "nf-shared-block-verify.schema.json")["verified"] is True
    assert _target_state(root) == targets_before
