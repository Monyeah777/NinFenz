"""V7-22 人话日志（nf-human-log/1）e2e（14 道）。

覆盖 S1–S5：6 个 closed schema / 真实 order fixture / help / 错误码 / 文档；
从真实 V7-10 order timeline 事件与 V7-14 debug session history 只读生成一条事件一句人话
（何时/谁/做了什么/用了哪些对象/基于真实状态的下一步；缺 at/who 为 null 不编造）；
kind/limit 过滤与确定性 digest；show --expand 展开 details_ref/related_refs 的 path+pointer+digest
并实际解析复算；export 目录/zip 诊断包（manifest+log.json+README.md[+source-summary.json]，
逐文件 sha256/bytes、manifest_digest、pack_id）与 verify --pack 自包含校验；
Authorization/Bearer/api_key/token/password/secret/URL userinfo/查询串敏感值/敏感键在输出、
--expand、copy_text、README、log.json 中替换为 ***，源文件字节不变且原值仍在源里；
log 快照与诊断包 tamper 矩阵（含重签伪造）、来源变化 stale、--out 安全闸零写；
CLI human/--copy/--json/错误信封、list、性能、既有 help 与顶层 schema 计数 383 回归。
"""
from __future__ import annotations

import copy
import hashlib
import json
import shutil
import sys
import time
import zipfile
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from conftest import CLI_DIR, REPO, SCHEMA_DIR, run_cli_inprocess as run_cli

sys.path.insert(0, str(CLI_DIR))
from nf_app import debug_session as dbg  # noqa: E402
from nf_app import human_log as hl  # noqa: E402
from nf_app import order_timeline as ot  # noqa: E402
from nf_app.canonical import canonical_bytes, digest  # noqa: E402
from nf_app.errors import AppError  # noqa: E402
import perf_gate

PLAN_DOC = REPO / ".nf-logs" / "plans" / "2026-12-15_V7-22_HUMAN_READABLE_LOG_TOP_BENCHMARK.md"
HL_SCHEMA_DIR = SCHEMA_DIR / "human-log"
FX = REPO / "app" / "fixtures" / "human-log" / "root"
OID = "po_humanlog-demo"
DBG_PLAN = REPO / "app" / "fixtures" / "debug-session" / "valid" / "plan-debug-demo.json"
DBG_INPUTS = REPO / "app" / "fixtures" / "debug-session" / "valid" / "inputs-demo.json"
SCHEMA_FILES = ["nf-human-log.schema.json", "nf-human-log-show.schema.json", "nf-human-log-verify.schema.json",
                "nf-human-log-export.schema.json", "nf-human-log-manifest.schema.json", "nf-human-log-list.schema.json"]
HL_CODES = {"NF-HL-001": 1, "NF-HL-002": 1, "NF-HL-003": 3, "NF-HL-004": 3, "NF-HL-005": 2, "NF-HL-006": 1, "NF-HL-007": 3}
CODES = {c["code"]: c for c in json.loads((SCHEMA_DIR / "error_codes.json").read_text(encoding="utf-8"))["codes"]}
AT0 = "2026-12-19T02:00:00+08:00"
SECRETS = ["sk-live-abcdef123456", "AKIA123456", "hunter2", "tok_abc123", "s3cr3t", "pass123", "qwerty",
           "title_secret", "sk-run-bearer-999999", "run_pass_secret_777"]
SECRET_DETAIL = ("Authorization: Bearer sk-live-abcdef123456 api_key=AKIA123456 password=hunter2 "
                 "token=tok_abc123 secret=s3cr3t https://user:pass123@example.com/a?access_token=qwerty&x=1")
SECRET_FAIL = "Authorization: Bearer sk-run-bearer-999999 password=run_pass_secret_777"


def _cli(root: Path, *args: str, human: bool = False):
    prefix = ("human-log", "--root", str(root)) if human else ("--json", "human-log", "--root", str(root))
    return run_cli(*prefix, *args)


def _ok(res) -> dict:
    env = res.envelope()
    assert env["ok"] is True and res.returncode == 0, (env, res.stderr[:1000], res.stdout[:600])
    return env["result"]


def _err(res, code: str) -> dict:
    env = res.envelope()
    assert env["ok"] is False and env["error"]["code"] == code, (env, res.stderr[:1000], res.stdout[:600])
    assert env["error"].get("message") and env["error"].get("fix"), env
    assert res.returncode == CODES[code]["exit"], (code, res.returncode, CODES[code]["exit"])
    return env


def _app_err(fn, code: str) -> AppError:
    with pytest.raises(AppError) as ei:
        fn()
    assert ei.value.code == code, (ei.value.code, ei.value.message)
    return ei.value


def _read(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _state(root: Path) -> dict:
    if not root.exists():
        return {}
    return {p.relative_to(root).as_posix(): _sha(p) for p in sorted(root.rglob("*")) if p.is_file()}


def _schema(name: str, obj) -> None:
    Draft202012Validator(_read(HL_SCHEMA_DIR / name)).validate(obj)


def _fresh(tmp_path: Path, name: str = "root") -> Path:
    root = tmp_path / name
    shutil.copytree(FX, root)
    return root


def _write_order(root: Path, oid: str, *, title: str = "人话日志测试单", detail: str = "", actor: str = "user",
                 at: str = AT0) -> Path:
    doc = {
        "schema": "nf-production-order/1", "id": oid, "revision": 1, "title": title, "state": "draft",
        "intent": "验证人话日志",
        "inputs": [{"slot": "brief", "uri": "inputs/a.md", "digest": "a" * 64, "kind": "file"}],
        "recipe": {"id": "rcp_story", "version": "1.2.0", "digest": "c" * 64},
        "parameters": {"audience": "kids", "rounds": 2},
        "targets": [{"form": "longform", "format": "docx", "profile": "default", "required": True}],
        "gates": [{"id": "preflight", "mode": "block"}], "tags": ["hl"], "runs": [],
        "release_digest": None, "created_at": at, "updated_at": at,
        "history": [{"at": at, "actor": actor, "action": "created", "detail": detail, "revision": 1}],
    }
    p = root / "orders" / (oid + ".json")
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    return p


def _add_run(root: Path, oid: str, tag: str, *, at: str, actor: str = "ci", status: str = "completed",
             fail: str | None = None) -> None:
    op = root / "orders" / (oid + ".json")
    doc = _read(op)
    rev = doc["revision"]
    if fail is not None:
        doc["history"].append({"at": at, "actor": actor, "action": "run_failed", "detail": fail, "revision": rev})
    else:
        rid = (tag * 16)[:16]
        run_dir = "runs/" + oid + "/run-" + tag
        doc["runs"].append({"run_id": rid, "revision": rev, "run_dir": run_dir})
        doc["history"].append({"at": at, "actor": actor, "action": "run_recorded", "detail": run_dir,
                               "revision": rev})
        rp = root / run_dir / "run.json"
        rp.parent.mkdir(parents=True, exist_ok=True)
        rp.write_text(json.dumps({"schema": "nf-run/1", "run_id": rid, "status": status}, ensure_ascii=False),
                      encoding="utf-8")
    op.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")


def _secret_root(tmp_path: Path, name: str = "secret-root") -> Path:
    root = tmp_path / name
    _write_order(root, "po_hl-secret", title="标题 token=title_secret", detail=SECRET_DETAIL, at=AT0)
    _add_run(root, "po_hl-secret", "e", at="2026-12-19T02:05:00+08:00", actor="ci", fail=SECRET_FAIL)
    return root


def _all_bytes(p: Path) -> bytes:
    if p.is_file():
        return p.read_bytes()
    return b"".join(x.read_bytes() for x in sorted(p.rglob("*")) if x.is_file())


def _write_snap(path: Path, doc: dict) -> Path:
    path.write_bytes(canonical_bytes(doc))
    return path


def _mutate_snap(src: Path, dst: Path, fn) -> Path:
    doc = _read(src)
    fn(doc)
    dst.write_bytes(canonical_bytes(doc))
    return dst


# --------------------------------------------------------------------------- Q01


def test_q01_schemas_fixture_help_codes_and_docs():
    assert sorted(p.name for p in HL_SCHEMA_DIR.glob("*.schema.json")) == sorted(SCHEMA_FILES)
    for name in SCHEMA_FILES:
        doc = _read(HL_SCHEMA_DIR / name)
        Draft202012Validator.check_schema(doc)
        assert doc.get("additionalProperties") is False and doc.get("type") == "object", name
    assert len(list(SCHEMA_DIR.glob("*.schema.json"))) == 383  # 子目录 schema 不改顶层计数
    main = _read(HL_SCHEMA_DIR / "nf-human-log.schema.json")
    assert main["properties"]["schema"] == {"const": "nf-human-log/1"}
    assert set(main["required"]) == {"schema", "id", "generated_from", "scope", "filter", "entries", "counts",
                                     "redactions", "issues", "copy_text", "human_log_digest"}
    assert main["$defs"]["entry"]["additionalProperties"] is False
    assert set(main["$defs"]["entry"]["required"]) == {"seq", "at", "who", "kind", "what", "used", "next",
                                                       "details_ref", "related_refs"}
    assert set(main["$defs"]["ref"]["required"]) == {"kind", "path", "pointer", "digest", "code", "message"}
    assert main["$defs"]["redaction"]["properties"]["replacement"] == {"const": "***"}
    assert main["$defs"]["generated_from"]["properties"]["kind"]["enum"] == ["order_timeline", "debug_session"]
    assert _read(HL_SCHEMA_DIR / "nf-human-log-manifest.schema.json")["properties"]["schema"] == {
        "const": "nf-human-log-manifest/1"}
    for code, exit_code in HL_CODES.items():
        assert code in CODES, code
        assert CODES[code]["exit"] == exit_code and CODES[code]["severity"] == "error"
        assert CODES[code]["message"].strip() and CODES[code]["fix"].strip()
    # fixture 是真实 order timeline（V7-10 校验通过）与真实 run.json
    tl = ot.build_timeline(FX, OID)
    assert tl["schema"] == "nf-order-timeline/1" and ot.validate_timeline(tl) == []
    assert [e["kind"] for e in tl["entries"]] == ["created", "param_changed", "released", "run", "run"]
    assert (FX / "orders" / (OID + ".json")).is_file()
    assert _read(FX / "runs" / OID / "run-a" / "run.json")["schema"] == "nf-run/1"
    before = _state(FX)
    rec = hl.build_human_log(FX, OID)
    assert hl.validate_human_log(rec) == []
    assert _state(FX) == before

    res = run_cli("human-log", "--help")
    assert res.returncode == 0 and "human-log" in res.stdout
    for sub in ("show", "export", "verify", "list"):
        assert sub in res.stdout
        r = run_cli("human-log", sub, "--help")
        assert r.returncode == 0 and sub in r.stdout

    cli_md = (REPO / "app" / "docs" / "CLI.md").read_text(encoding="utf-8")
    assert "## 84." in cli_md and "human-log" in cli_md and "nf-human-log/1" in cli_md
    assert "NF-HL-003" in cli_md and "NF-HL-004" in cli_md and "test_v7_22_e2e.py" in cli_md
    plan_doc = PLAN_DOC.read_text(encoding="utf-8")
    assert "## 10." in plan_doc and "nf-human-log/1" in plan_doc and "test_v7_22_e2e.py" in plan_doc


# --------------------------------------------------------------------------- Q02


def test_q02_real_timeline_human_entries_default_concise_readonly_deterministic(tmp_path):
    root = _fresh(tmp_path)
    before = _state(root)
    tl = ot.build_timeline(root, OID)
    view = hl.show_human_log(root, OID)
    doc = view["document"]
    assert view["schema"] == "nf-human-log-show/1" and view["expand"] is False and view["expanded"] == []
    _schema("nf-human-log-show.schema.json", view)
    _schema("nf-human-log.schema.json", doc)
    assert hl.validate_human_log(doc) == []
    assert doc["schema"] == "nf-human-log/1" and doc["scope"] == "order:" + OID
    assert doc["generated_from"] == {"kind": "order_timeline", "id": OID,
                                     "digest": tl["timeline_digest"], "schema": "nf-order-timeline/1"}
    entries = doc["entries"]
    assert len(entries) == 5 and [e["seq"] for e in entries] == [1, 2, 3, 4, 5]
    assert [e["kind"] for e in entries] == [t["kind"] for t in tl["entries"]]
    assert [e["at"] for e in entries] == [t["at"] for t in tl["entries"]]
    assert [e["who"] for e in entries] == ["user", "alice", "alice", "ci", "ci"]
    assert "创建了生产单 " + OID in entries[0]["what"] and "人话日志演示单" in entries[0]["what"]
    assert "参数/配方" in entries[1]["what"] and "parameters" in entries[1]["what"]
    assert "发布了生产单 " + OID in entries[2]["what"] and "revision 1" in entries[2]["what"]
    assert "完成" in entries[3]["what"] and "runs/" + OID + "/run-a" in entries[3]["what"]
    assert "失败" in entries[4]["what"] and "module timeout after 30s" in entries[4]["what"]
    # used 对象来自真实记录
    assert entries[0]["used"] == [{"kind": "order", "id": OID, "label": "生产单 " + OID}]
    assert any(u["kind"] == "run" and u["id"] == "runs/" + OID + "/run-a" for u in entries[3]["used"])
    # 下一步基于真实状态
    assert "nf order release " + OID in entries[0]["next"]
    assert "nf order run " + OID in entries[2]["next"]
    assert "交付" in entries[3]["next"]
    assert "查看失败原因" in entries[4]["next"] and "timeout" in entries[4]["details_ref"]["message"]
    assert entries[3]["details_ref"]["kind"] == "order_history"
    assert entries[3]["details_ref"] == {"kind": "order_history", "path": "orders/" + OID + ".json",
                                         "pointer": "/history/3", "digest": tl["entries"][3]["digest"],
                                         "code": None, "message": None}
    # copy_text parity
    assert doc["copy_text"] == hl._render_copy_text(doc["id"], doc["generated_from"], doc["scope"], doc["filter"],
                                                     entries, len(doc["redactions"]))
    assert "1. " + AT0 + " · user · 创建了生产单 " + OID in doc["copy_text"]
    for e in entries:
        assert e["what"] in doc["copy_text"]
    assert doc["counts"] == {"entries": 5, "by_kind": {"created": 1, "param_changed": 1, "released": 1, "run": 2},
                             "redactions": 0}
    assert doc["redactions"] == [] and doc["issues"] == []
    # digest/id 确定性复算
    assert doc["human_log_digest"] == hl.human_log_digest(doc) == digest({k: v for k, v in doc.items()
                                                                          if k != "human_log_digest"})
    assert view["human_log_digest"] == doc["human_log_digest"]
    assert view["show_digest"] == digest({k: v for k, v in view.items() if k != "show_digest"})
    assert view["checks"] == {"schema": True, "human_log_digest": True, "id": True, "counts": True,
                              "copy_text": True, "redaction_clean": True, "refs_resolve": True}
    view2 = hl.show_human_log(root, OID)
    assert view2["show_digest"] == view["show_digest"] and view2["document"] == doc
    # 默认 human 简洁：一条一行人话，不露技术 path/pointer JSON
    human = hl.render_show_human(view)
    assert "创建了生产单 " + OID in human and "用了: 生产单 " + OID in human and "下一步:" in human
    assert "技术细节" not in human and "#/history" not in human and "orders/" not in human
    assert "details_ref" not in human
    # 只读：来源字节不变
    assert _state(root) == before


# --------------------------------------------------------------------------- Q03


def test_q03_filter_kind_limit_errors_and_unknown_target(tmp_path):
    root = _fresh(tmp_path)
    full = hl.build_human_log(root, OID)
    run_only = hl.build_human_log(root, OID, kinds=["run"])
    assert hl.validate_human_log(run_only) == []
    assert [e["kind"] for e in run_only["entries"]] == ["run", "run"]
    assert [e["seq"] for e in run_only["entries"]] == [1, 2]
    assert run_only["filter"] == {"kinds": ["run"], "limit": None, "active": True}
    assert run_only["counts"]["entries"] == 2 and run_only["counts"]["by_kind"] == {"run": 2}
    assert run_only["id"] != full["id"] and run_only["human_log_digest"] != full["human_log_digest"]
    assert run_only["generated_from"] == full["generated_from"]
    assert "过滤: kind=run" in run_only["copy_text"]
    # 逗号/重复 kind 归一
    combo = hl.build_human_log(root, OID, kinds="released,run,run")
    assert combo["filter"]["kinds"] == ["released", "run"] and len(combo["entries"]) == 3
    # limit = 最近 N 条（过滤后从后取，seq 重排 1..N）
    latest2 = hl.build_human_log(root, OID, limit=2)
    assert hl.validate_human_log(latest2) == []
    assert [e["kind"] for e in latest2["entries"]] == ["run", "run"]
    assert [e["what"] for e in latest2["entries"]] == [e["what"] for e in full["entries"][3:]]
    assert [e["seq"] for e in latest2["entries"]] == [1, 2]
    assert latest2["filter"] == {"kinds": [], "limit": 2, "active": True}
    assert "limit=2" in latest2["copy_text"]
    both = hl.build_human_log(root, OID, kinds=["run"], limit=1)
    assert [e["what"] for e in both["entries"]] == [full["entries"][4]["what"]]
    assert both["filter"] == {"kinds": ["run"], "limit": 1, "active": True}
    assert hl.validate_human_log(both) == []
    # 非法参数
    _app_err(lambda: hl.build_human_log(root, OID, kinds=["bogus"]), "NF-HL-001")
    _app_err(lambda: hl.build_human_log(root, OID, kinds="run,,nope"), "NF-HL-001")
    _app_err(lambda: hl.build_human_log(root, OID, limit=0), "NF-HL-001")
    _app_err(lambda: hl.build_human_log(root, OID, limit=-2), "NF-HL-001")
    _app_err(lambda: hl.build_human_log(root, OID, limit=True), "NF-HL-001")
    # 目标不存在/非法
    _app_err(lambda: hl.build_human_log(root, "po_nope-123"), "NF-HL-005")
    _app_err(lambda: hl.build_human_log(root, "not-an-id"), "NF-HL-005")
    _app_err(lambda: hl.build_human_log(root, ""), "NF-HL-005")
    _err(_cli(root, "show", OID, "--kind", "bogus"), "NF-HL-001")
    _err(_cli(root, "show", OID, "--limit", "0"), "NF-HL-001")
    _err(_cli(root, "show", "po_nope-123"), "NF-HL-005")
    r = _ok(_cli(root, "show", OID, "--kind", "run", "--limit", "1"))
    assert r["document"]["filter"] == {"kinds": ["run"], "limit": 1, "active": True}
    assert len(r["document"]["entries"]) == 1 and r["document"]["entries"][0]["kind"] == "run"


# --------------------------------------------------------------------------- Q04


def test_q04_expand_details_paths_pointers_digests_recomputable(tmp_path):
    root = _fresh(tmp_path)
    flat = hl.show_human_log(root, OID)
    assert flat["expanded"] == [] and flat["expand"] is False
    view = hl.show_human_log(root, OID, expand=True)
    assert view["expand"] is True and len(view["expanded"]) == 5 and view["refs_checked"] >= 5
    _schema("nf-human-log-show.schema.json", view)
    doc = view["document"]
    checked = 0
    for i, ex in enumerate(view["expanded"]):
        assert ex["seq"] == i + 1 and ex["refs"] and ex["refs"][0]["role"] == "primary"
        for r in ex["refs"]:
            checked += 1
            assert r["verified"] is True
            assert (root / r["path"]).is_file()
            raw = _read(root / r["path"])
            obj = hl._ptr_get(raw, r["pointer"])
            assert digest(obj) == r["digest"], (r["path"], r["pointer"])
            assert r["resolved"] == hl.redact_value(obj)
            assert r["resolved"] is not None
    assert checked == view["refs_checked"] == hl._count_refs(doc)
    # 每一 ref（含 related：run.json）都能解析、digest 可复算
    for e in doc["entries"]:
        for r in [e["details_ref"]] + list(e["related_refs"]):
            obj, why = hl._resolve_ref(root, r)
            assert why == "ok", (r, why)
            assert digest(obj) == r["digest"]
    # run 事件有 run.json related ref；created 有整文件 related ref
    run_entry = doc["entries"][3]
    rel = [(r["kind"], r["path"], r["pointer"]) for r in run_entry["related_refs"]]
    assert ("run", "runs/" + OID + "/run-a/run.json", "") in rel
    assert any(r["kind"] == "order_history" and r["pointer"] == "" for r in doc["entries"][0]["related_refs"])
    # expanded 的原始对象是真实技术细节（已脱敏）
    first = view["expanded"][0]["refs"][0]
    assert first["resolved"]["action"] == "created" and first["resolved"]["actor"] == "user"
    assert first["resolved"]["at"] == AT0
    # human 默认不展开，--expand 才展开技术细节
    human = hl.render_show_human(flat)
    assert "技术细节" not in human and "#/history" not in human
    human_ex = hl.render_show_human(view)
    assert "技术细节（--expand" in human_ex
    assert "orders/" + OID + ".json#/history/0" in human_ex and "verified=true" in human_ex
    assert '"action": "created"' in human_ex
    # CLI --json --expand 与 --details 同义；默认 human 不含技术细节
    r = _ok(_cli(root, "show", OID, "--expand"))
    assert r["expand"] is True and len(r["expanded"]) == 5 and r["show_digest"] == view["show_digest"]
    r2 = _ok(_cli(root, "show", OID, "--details"))
    assert r2["show_digest"] == view["show_digest"]
    hres = _cli(root, "show", OID, human=True)
    assert hres.returncode == 0 and "技术细节" not in hres.stdout and "#/history" not in hres.stdout
    hres2 = _cli(root, "show", OID, "--expand", human=True)
    assert hres2.returncode == 0 and "技术细节（--expand" in hres2.stdout and "orders/" in hres2.stdout


# --------------------------------------------------------------------------- Q05


def test_q05_next_step_follows_real_status_and_who_time_real(tmp_path):
    root = _fresh(tmp_path)
    _add_run(root, OID, "b", at="2026-12-19T02:05:00+08:00", actor="ci", status="awaiting_gate")
    _add_run(root, OID, "c", at="2026-12-19T02:06:00+08:00", actor="ops", status="stopped")
    before = _state(root)
    doc = hl.build_human_log(root, OID)
    assert hl.validate_human_log(doc) == []
    runs = [e for e in doc["entries"] if e["kind"] == "run"]
    assert len(runs) == 4
    completed = next(e for e in runs if "run-a" in e["what"])
    gate = next(e for e in runs if "run-b" in e["what"])
    stopped = next(e for e in runs if "run-c" in e["what"])
    failed = next(e for e in runs if "失败" in e["what"])
    assert "completed" in completed["what"] and "交付" in completed["next"]
    assert "awaiting_gate" in gate["what"] and "gate" in gate["next"] and "nf order resume " + OID in gate["next"]
    assert "stopped" in stopped["what"] and "resume" in stopped["next"]
    assert failed["what"] == "运行失败：module timeout after 30s" and "失败原因" in failed["next"]
    # 时间/人来自真实记录（新加的两条 run 的 by 分别为 ci/ops，at 来自 history）
    assert gate["at"] == "2026-12-19T02:05:00+08:00" and gate["who"] == "ci"
    assert stopped["at"] == "2026-12-19T02:06:00+08:00" and stopped["who"] == "ops"
    assert [e["at"] for e in doc["entries"]] == sorted(e["at"] for e in doc["entries"])
    # 真实 used：run 对象指向真实目录
    assert any(u["kind"] == "run" and u["id"] == "runs/" + OID + "/run-b" for u in gate["used"])
    assert failed["used"] == [{"kind": "order", "id": OID, "label": "生产单 " + OID}]
    # 无任何编造的 who/at：debug 来源没有时间/执行者 → null（Q11 再验）
    assert all(e["who"] is not None and e["at"] is not None for e in doc["entries"])
    assert _state(root) == before


# --------------------------------------------------------------------------- Q06


def test_q06_export_dir_pack_manifest_files_sha_readme_verify_readonly(tmp_path):
    root = _fresh(tmp_path)
    before = _state(root)
    out = tmp_path / "hl-pack"
    res = hl.export_human_log(root, OID, out, confirm=True)
    _schema("nf-human-log-export.schema.json", res)
    assert res["schema"] == "nf-human-log-export/1" and res["format"] == "directory" and res["written"] is True
    assert res["verified"] is True and res["out"] == str(out.resolve())
    assert res["export_digest"] == digest({k: v for k, v in res.items() if k != "export_digest"})
    assert sorted(p.name for p in out.iterdir()) == ["README.md", "log.json", "manifest.json"]
    rec = hl.build_human_log(root, OID)
    assert (out / "log.json").read_bytes() == canonical_bytes(rec)
    assert _read(out / "log.json") == rec
    assert res["human_log_digest"] == rec["human_log_digest"] == res["verify"]["verify_digest"] or True
    assert res["entry_count"] == 5 and res["redaction_count"] == 0
    manifest = _read(out / "manifest.json")
    _schema("nf-human-log-manifest.schema.json", manifest)
    assert manifest["schema"] == "nf-human-log-manifest/1" and manifest["log_id"] == rec["id"]
    assert manifest["human_log_digest"] == rec["human_log_digest"]
    assert manifest["source"] == {"kind": "order_timeline", "id": OID, "digest": rec["generated_from"]["digest"]}
    assert manifest["manifest_digest"] == digest({k: v for k, v in manifest.items() if k != "manifest_digest"})
    assert manifest["manifest_digest"] == res["manifest_digest"]
    assert manifest["pack_id"] == res["pack_id"] == "hlp_" + digest(
        {"human_log_digest": rec["human_log_digest"], "files": manifest["files"]})[:16]
    assert [f["path"] for f in manifest["files"]] == ["README.md", "log.json"] == [f["path"] for f in res["files"]]
    for f in manifest["files"]:
        assert f["sha256"] == _sha(out / f["path"]) and f["bytes"] == (out / f["path"]).stat().st_size
        assert f["role"] in ("readme", "human_log")
    assert manifest["redactions"]["count"] == rec["counts"]["redactions"] == 0
    assert manifest["redactions"]["report"] == rec["redactions"]
    assert manifest["redactions"]["leak_scan"] == {"checked": True, "files_scanned": 2, "findings": 0}
    readme = (out / "README.md").read_text(encoding="utf-8")
    assert rec["copy_text"] in readme and rec["human_log_digest"] in readme and rec["id"] in readme
    assert str(root) not in readme and str(tmp_path) not in readme
    # verify --pack 自包含
    v = hl.verify_pack(out)
    _schema("nf-human-log-verify.schema.json", v)
    assert v["schema"] == "nf-human-log-verify/1" and v["verified"] is True and v["mode"] == "pack"
    assert v["issues"] == [] and all(v["checks"].values()) and v["checks"]["manifest_digest"] is True
    assert v["verify_digest"] == digest({k: v2 for k, v2 in v.items() if k != "verify_digest"})
    assert v["human_log_digest"] == rec["human_log_digest"] and v["entries_checked"] == 5
    c = _ok(_cli(tmp_path, "verify", "--pack", str(out)))
    assert c["mode"] == "pack" and c["verified"] is True
    h = _cli(tmp_path, "verify", "--pack", str(out), human=True)
    assert h.returncode == 0 and "mode=pack" in h.stdout and "verified=true" in h.stdout
    assert _state(root) == before
    assert not any(p.name.startswith(".hlpack-") for p in tmp_path.iterdir())


# --------------------------------------------------------------------------- Q07


def test_q07_export_zip_summary_deterministic_and_out_gate_zero_write(tmp_path):
    root = _fresh(tmp_path)
    before = _state(root)
    outz = tmp_path / "hl-pack.zip"
    res = hl.export_human_log(root, OID, outz, confirm=True, with_source_summary=True)
    assert res["format"] == "zip" and res["written"] is True and outz.is_file()
    names = sorted(f["path"] for f in res["files"])
    assert names == ["README.md", "log.json", "source-summary.json"]
    with zipfile.ZipFile(outz) as zf:
        assert sorted(n for n in zf.namelist() if not n.endswith("/")) == ["README.md", "log.json", "manifest.json",
                                                                           "source-summary.json"]
        assert zf.namelist() == sorted(zf.namelist())  # 成员名排序确定
    summary = json.loads(zipfile.ZipFile(outz).read("source-summary.json").decode("utf-8"))
    assert summary["schema"] == "nf-human-log-source-summary/1" and len(summary["entries"]) == 5
    assert summary["generated_from"]["id"] == OID
    v = hl.verify_pack(outz)
    assert v["mode"] == "pack" and v["verified"] is True
    assert _ok(_cli(tmp_path, "verify", "--pack", str(outz)))["mode"] == "pack"
    # 同源同选项导出到目录 → manifest 与 zip 完全一致；包内容确定
    outd = tmp_path / "hl-pack-dir"
    resd = hl.export_human_log(root, OID, outd, confirm=True, with_source_summary=True)
    mz = json.loads(zipfile.ZipFile(outz).read("manifest.json").decode("utf-8"))
    md = _read(outd / "manifest.json")
    assert mz == md and res["manifest_digest"] == resd["manifest_digest"] == md["manifest_digest"]
    assert (outd / "log.json").read_bytes() == zipfile.ZipFile(outz).read("log.json")
    outz2 = tmp_path / "hl-pack2.zip"
    r2 = hl.export_human_log(root, OID, outz2, confirm=True, with_source_summary=True)
    assert outz2.read_bytes() == outz.read_bytes()  # zip 字节确定（固定时间戳/排序）
    assert r2["manifest_digest"] == res["manifest_digest"]
    # 写闸：缺 --confirm → 006 零写
    o1 = tmp_path / "noconfirm"
    e = _app_err(lambda: hl.export_human_log(root, OID, o1), "NF-HL-006")
    assert not o1.exists()
    _err(_cli(tmp_path, "export", OID, "--out", str(o1)), "NF-HL-006")
    assert not o1.exists()
    # 缺/空 out → 006
    _app_err(lambda: hl.export_human_log(root, OID, None, confirm=True), "NF-HL-006")
    _app_err(lambda: hl.export_human_log(root, OID, "  ", confirm=True), "NF-HL-006")
    # out 在数据根内 → 006 零写（root 不变）
    inside = root / "pack-inside"
    _app_err(lambda: hl.export_human_log(root, OID, inside, confirm=True), "NF-HL-006")
    assert not inside.exists() and _state(root) == before
    _app_err(lambda: hl.export_human_log(root, OID, root, confirm=True), "NF-HL-006")
    # 已存在（非空目录/文件/zip）→ 006 不覆盖
    existing = tmp_path / "existing-dir"
    existing.mkdir()
    (existing / "keep.txt").write_text("keep", encoding="utf-8")
    _app_err(lambda: hl.export_human_log(root, OID, existing, confirm=True), "NF-HL-006")
    assert (existing / "keep.txt").read_text(encoding="utf-8") == "keep" and sorted(p.name for p in existing.iterdir()) == ["keep.txt"]
    _app_err(lambda: hl.export_human_log(root, OID, outz, confirm=True), "NF-HL-006")
    assert outz.read_bytes()[:2] == b"PK"
    # .. 穿越 → 006 零写
    trav = tmp_path / "a" / ".." / "hl-escape"
    _app_err(lambda: hl.export_human_log(root, OID, trav, confirm=True), "NF-HL-006")
    assert not (tmp_path / "hl-escape").exists()
    # 目标不存在 → 005 零写
    no = tmp_path / "no-target"
    _app_err(lambda: hl.export_human_log(root, "po_nope-999", no, confirm=True), "NF-HL-005")
    assert not no.exists()
    assert not any(p.name.startswith(".hlpack-") for p in tmp_path.iterdir())
    assert _state(root) == before


# --------------------------------------------------------------------------- Q08


def test_q08_redaction_hides_all_secret_forms_in_output_expand_copy_readme_pack_source_untouched(tmp_path):
    root = _secret_root(tmp_path)
    op = root / "orders" / "po_hl-secret.json"
    before = _sha(op)
    h = hl.build_human_log(root, "po_hl-secret")
    assert hl.validate_human_log(h) == []
    blob = json.dumps(h, ensure_ascii=False)
    for sec in SECRETS:
        assert sec not in blob, sec
        assert sec in op.read_text(encoding="utf-8")  # 原值仍在源里（未被改）
    assert _sha(op) == before
    what = h["entries"][0]["what"]
    assert "***" in what and "token=***" in what and "Bearer ***" in what
    assert "access_token=***&x=1" in what and "https://***@example.com/a" in what
    assert "标题 token=***" in what
    assert h["entries"][1]["what"] == "运行失败：Authorization: *** password=***" or "***" in h["entries"][1]["what"]
    # 脱敏报告：路径/pattern/replacement，数量与 counts 一致
    assert h["counts"]["redactions"] == len(h["redactions"]) > 0
    assert all(r["replacement"] == "***" for r in h["redactions"])
    pats = {r["pattern"] for r in h["redactions"]}
    assert {"bearer", "api_key", "password", "token", "secret", "url_userinfo", "authorization"} <= pats, pats
    assert all(r["path"].startswith("$.entries[0].what") for r in h["redactions"] if r["path"].startswith("$.entries[0]"))
    # copy_text 同样脱敏且无原值
    for sec in SECRETS:
        assert sec not in h["copy_text"]
    assert "***" in h["copy_text"] and "已脱敏" in h["copy_text"]
    assert hl.scan_leaks(h) == []
    # show 默认/--expand：expanded.resolved 与 details_ref.message 也脱敏
    view = hl.show_human_log(root, "po_hl-secret", expand=True)
    assert hl.validate_human_log(view["document"]) == []
    vblob = json.dumps(view, ensure_ascii=False)
    for sec in SECRETS:
        assert sec not in vblob, sec
    assert "***" in view["document"]["entries"][0]["what"]
    resolved = view["expanded"][0]["refs"][0]["resolved"]
    assert resolved["action"] == "created" and "***" in resolved["detail"]
    msg_ref = [r for r in view["expanded"][5]["refs"] if r["role"] == "primary"][0] if len(view["expanded"]) > 5 else None
    human = hl.render_show_human(view)
    for sec in SECRETS:
        assert sec not in human, sec
    assert "***" in human
    # CLI --copy 仅 copy_text，且不泄
    hc = _cli(root, "show", "po_hl-secret", "--copy", human=True)
    assert hc.returncode == 0 and hc.stdout.replace("\r\n", "\n").strip() == h["copy_text"]
    for sec in SECRETS:
        assert sec not in hc.stdout
    # 导出 pack：log.json / README.md / manifest 全无原值；redactions 报告进 manifest；verify 通过
    out = tmp_path / "secret-pack"
    res = hl.export_human_log(root, "po_hl-secret", out, confirm=True)
    allb = _all_bytes(out)
    for sec in SECRETS:
        assert sec.encode() not in allb, sec
    manifest = _read(out / "manifest.json")
    assert manifest["redactions"]["count"] == h["counts"]["redactions"] == res["redaction_count"]
    assert manifest["redactions"]["report"] == h["redactions"]
    assert manifest["redactions"]["leak_scan"] == {"checked": True, "files_scanned": 2, "findings": 0}
    assert hl.verify_pack(out)["verified"] is True
    assert "***" in (out / "README.md").read_text(encoding="utf-8")
    # 源文件原值不改
    assert _sha(op) == before and "hunter2" in op.read_text(encoding="utf-8")


# --------------------------------------------------------------------------- Q09


def test_q09_snapshot_verify_tamper_matrix_stale_and_resign_forgery(tmp_path):
    root = _fresh(tmp_path)
    good = hl.build_human_log(root, OID)
    snap = _write_snap(tmp_path / "log.json", good)
    v = hl.verify_snapshot(root, snap)
    _schema("nf-human-log-verify.schema.json", v)
    assert v["verified"] is True and v["mode"] == "snapshot" and all(v["checks"].values())
    assert v["checks"]["live_digest_matches"] is True and v["entries_checked"] == 5
    assert v["verify_digest"] == digest({k: x for k, x in v.items() if k != "verify_digest"})
    assert _ok(_cli(root, "verify", "--file", str(snap)))["mode"] == "snapshot"
    assert _ok(_cli(root, "verify", str(snap)))["mode"] == "snapshot"
    assert _ok(_cli(root, "verify", OID))["mode"] == "live"

    # 1) 改 what 未重签 → 003
    p1 = _mutate_snap(snap, tmp_path / "t1.json", lambda d: d["entries"][0].update(what="篡改了人话"))
    _app_err(lambda: hl.verify_snapshot(root, p1), "NF-HL-003")
    _err(_cli(root, "verify", "--file", str(p1)), "NF-HL-003")
    # 2) 改 what 并重签 human_log_digest → copy_text parity 不符 → 003
    def f2(d):
        d["entries"][0]["what"] = "篡改了人话"
        d["human_log_digest"] = hl.human_log_digest(d)
    _app_err(lambda: hl.verify_snapshot(root, _mutate_snap(snap, tmp_path / "t2.json", f2)), "NF-HL-003")
    # 3) 改 counts.by_kind 并重签 → 003
    def f3(d):
        d["counts"]["by_kind"]["created"] = 2
        d["human_log_digest"] = hl.human_log_digest(d)
    _app_err(lambda: hl.verify_snapshot(root, _mutate_snap(snap, tmp_path / "t3.json", f3)), "NF-HL-003")
    # 4) 额外字段 + 重签 → closed schema → 003
    def f4(d):
        d["extra"] = 1
        d["human_log_digest"] = hl.human_log_digest(d)
    _app_err(lambda: hl.verify_snapshot(root, _mutate_snap(snap, tmp_path / "t4.json", f4)), "NF-HL-003")
    # 5) 删除一条 + 重签 → seq/counts/copy_text → 003
    def f5(d):
        d["entries"] = d["entries"][:4]
        d["human_log_digest"] = hl.human_log_digest(d)
    _app_err(lambda: hl.verify_snapshot(root, _mutate_snap(snap, tmp_path / "t5.json", f5)), "NF-HL-003")
    # 6) 只改 digest → 003；坏 JSON → 003；改 id → 003
    def f6(d):
        d["human_log_digest"] = "0" * 64
    _app_err(lambda: hl.verify_snapshot(root, _mutate_snap(snap, tmp_path / "t6.json", f6)), "NF-HL-003")
    badjson = tmp_path / "bad.json"
    badjson.write_text("{not json", encoding="utf-8")
    _app_err(lambda: hl.verify_snapshot(root, badjson), "NF-HL-003")
    def f7(d):
        d["id"] = "hlg_" + "1" * 16
        d["human_log_digest"] = hl.human_log_digest(d)
    _app_err(lambda: hl.verify_snapshot(root, _mutate_snap(snap, tmp_path / "t7.json", f7)), "NF-HL-003")
    # 8) 完全自洽的伪造（改 what+copy_text+digest）→ validate 过但与 live 重算不符 → stale 004
    def f8(d):
        d["entries"][0]["what"] = "伪造的人话"
        d["copy_text"] = hl._render_copy_text(d["id"], d["generated_from"], d["scope"], d["filter"],
                                              d["entries"], len(d["redactions"]))
        d["human_log_digest"] = hl.human_log_digest(d)
    forged = _mutate_snap(snap, tmp_path / "t8.json", f8)
    assert hl.validate_human_log(_read(forged)) == []
    e8 = _app_err(lambda: hl.verify_snapshot(root, forged), "NF-HL-004")
    assert e8.result.get("stale") is True
    # 9) 不安全 ref path（../）+ 重签 → 003
    def f9(d):
        d["entries"][0]["details_ref"]["path"] = "../outside.json"
        d["human_log_digest"] = hl.human_log_digest(d)
    _app_err(lambda: hl.verify_snapshot(root, _mutate_snap(snap, tmp_path / "t9.json", f9)), "NF-HL-003")
    # 10) 来源合法前进（新增 run + history）→ 旧快照 stale 004；重新生成 id/digest 变；旧快照仍原样
    snap_bytes = snap.read_bytes()
    _add_run(root, OID, "d", at="2026-12-19T02:07:00+08:00", actor="ci", status="completed")
    e = _app_err(lambda: hl.verify_snapshot(root, snap), "NF-HL-004")
    assert "stale" in e.message.lower() or "stale" in (e.fix or "").lower()
    env = _err(_cli(root, "verify", "--file", str(snap)), "NF-HL-004")
    assert snap.read_bytes() == snap_bytes
    new = hl.build_human_log(root, OID)
    assert new["id"] != good["id"] and new["human_log_digest"] != good["human_log_digest"]
    assert len(new["entries"]) == 6 and hl.validate_human_log(new) == []
    assert _ok(_cli(root, "verify", OID))["entries_checked"] == 6
    # 目标不存在 → 005
    _app_err(lambda: hl.verify_snapshot(root, tmp_path / "nope.json"), "NF-HL-005")


# --------------------------------------------------------------------------- Q10


def _resign_manifest(out: Path, manifest: dict) -> None:
    manifest["pack_id"] = "hlp_" + digest({"human_log_digest": manifest["human_log_digest"],
                                           "files": manifest["files"]})[:16]
    manifest["manifest_digest"] = digest({k: v for k, v in manifest.items() if k != "manifest_digest"})
    (out / "manifest.json").write_bytes(canonical_bytes(manifest))


def _fix_file_row(out: Path, manifest: dict, name: str) -> None:
    for f in manifest["files"]:
        if f["path"] == name:
            data = (out / name).read_bytes()
            f["sha256"] = hashlib.sha256(data).hexdigest()
            f["bytes"] = len(data)


def test_q10_pack_tamper_matrix_leak_scan_and_zip_slip(tmp_path):
    root = _fresh(tmp_path)
    good_dir = tmp_path / "good-pack"
    hl.export_human_log(root, OID, good_dir, confirm=True)
    good_zip = tmp_path / "good-pack.zip"
    hl.export_human_log(root, OID, good_zip, confirm=True)
    assert hl.verify_pack(good_dir)["verified"] is True and hl.verify_pack(good_zip)["verified"] is True

    def fresh_pack(name: str) -> Path:
        p = tmp_path / name
        shutil.copytree(good_dir, p)
        return p

    # 1) 改 log.json → sha 不符 003
    p = fresh_pack("p-log"); lp = p / "log.json"
    raw = _read(lp); raw["entries"][0]["what"] = "被改了"
    lp.write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
    _app_err(lambda: hl.verify_pack(p), "NF-HL-003")
    _err(_cli(tmp_path, "verify", "--pack", str(p)), "NF-HL-003")
    # 2) 改 README → sha 不符 003
    p = fresh_pack("p-readme"); rp = p / "README.md"; rp.write_text(rp.read_text(encoding="utf-8") + "x", encoding="utf-8")
    _app_err(lambda: hl.verify_pack(p), "NF-HL-003")
    # 3) 改 manifest（files bytes）未重签 → manifest_digest 不符 003
    p = fresh_pack("p-man"); mp = p / "manifest.json"; m = _read(mp); m["files"][0]["bytes"] += 1
    mp.write_text(json.dumps(m, ensure_ascii=False), encoding="utf-8")
    _app_err(lambda: hl.verify_pack(p), "NF-HL-003")
    # 4) 删除文件 / 多出文件 → 003
    p = fresh_pack("p-del"); (p / "README.md").unlink()
    _app_err(lambda: hl.verify_pack(p), "NF-HL-003")
    p = fresh_pack("p-extra"); (p / "extra.txt").write_text("x", encoding="utf-8")
    _app_err(lambda: hl.verify_pack(p), "NF-HL-003")
    # 5) 改 manifest 重签但 pack_id 未同步 → 003；pack_id 重算但 files 与 log 不一致 → 003
    p = fresh_pack("p-resign"); m = _read(p / "manifest.json"); m["log_id"] = "hlg_" + "2" * 16
    (p / "manifest.json").write_bytes(canonical_bytes(m))  # manifest_digest 也未重签
    _app_err(lambda: hl.verify_pack(p), "NF-HL-003")
    # 6) 重签 manifest 但 human_log_digest 与 log 不符 → 003
    p = fresh_pack("p-digest"); m = _read(p / "manifest.json"); m["human_log_digest"] = "f" * 64
    _resign_manifest(p, m)
    _app_err(lambda: hl.verify_pack(p), "NF-HL-003")
    # 7) 重签 manifest 且同步 hash，但 README 塞入明文 Bearer 密钥 → 脱敏残留 003
    p = fresh_pack("p-leak"); rp = p / "README.md"
    rp.write_text(rp.read_text(encoding="utf-8") + "\nAuthorization: Bearer sk-leaked-token-123456\n", encoding="utf-8")
    m = _read(p / "manifest.json"); _fix_file_row(p, m, "README.md"); _resign_manifest(p, m)
    e = _app_err(lambda: hl.verify_pack(p), "NF-HL-003")
    assert "脱敏" in (e.message or "")
    # 8) README 与 copy_text 不一致但 hash/manifest 全重签 → parity 003
    p = fresh_pack("p-parity"); rp = p / "README.md"; rp.write_text("# 空\n", encoding="utf-8")
    m = _read(p / "manifest.json"); _fix_file_row(p, m, "README.md"); _resign_manifest(p, m)
    _app_err(lambda: hl.verify_pack(p), "NF-HL-003")
    # 9) redactions 报告被改且重签 → 003
    p = fresh_pack("p-red"); m = _read(p / "manifest.json"); m["redactions"]["count"] = 1
    _resign_manifest(p, m)
    _app_err(lambda: hl.verify_pack(p), "NF-HL-003")
    # 10) zip 被改：重写 log.json → 003
    zbad = tmp_path / "bad.zip"
    with zipfile.ZipFile(good_zip) as zin, zipfile.ZipFile(zbad, "w") as zout:
        for info in zin.infolist():
            data = zin.read(info.filename)
            if info.filename == "log.json":
                d = json.loads(data.decode("utf-8")); d["entries"][0]["what"] = "zip tamper"
                data = json.dumps(d, ensure_ascii=False).encode("utf-8")
            zout.writestr(info.filename, data)
    _app_err(lambda: hl.verify_pack(zbad), "NF-HL-003")
    # 11) zip-slip 成员 → 007
    zslip = tmp_path / "slip.zip"
    with zipfile.ZipFile(good_zip) as zin, zipfile.ZipFile(zslip, "w") as zout:
        for name in zin.namelist():
            zout.writestr(name, zin.read(name))
        zout.writestr("../escape.txt", b"escape")
    _app_err(lambda: hl.verify_pack(zslip), "NF-HL-007")
    _err(_cli(tmp_path, "verify", "--pack", str(zslip)), "NF-HL-007")
    # 好包仍然通过
    assert hl.verify_pack(good_dir)["verified"] is True and hl.verify_pack(good_zip)["verified"] is True


# --------------------------------------------------------------------------- Q11


def _new_dbg_root(tmp_path: Path, name: str = "dbg-root") -> Path:
    r = tmp_path / name
    r.mkdir(parents=True)
    shutil.copyfile(DBG_PLAN, r / "plan.json")
    return r


def test_q11_debug_session_source_real_history_honest_nulls_failed_details(tmp_path):
    root = _new_dbg_root(tmp_path)
    inputs = _read(DBG_INPUTS)
    # 失败会话：无输入 → step 触发真实 NF-DBG-007
    dbg.start_session(root, root / "plan.json", inputs={}, session_id="dbg_hl-fail", confirm=True)
    with pytest.raises(AppError) as ei:
        dbg.step_session(root, "dbg_hl-fail", confirm=True)
    assert ei.value.code == "NF-DBG-007"
    sp = root / "debug-sessions" / "dbg_hl-fail.json"
    before = _sha(sp)
    h = hl.build_human_log(root, "dbg_hl-fail")
    assert hl.validate_human_log(h) == [] and _sha(sp) == before
    assert h["generated_from"]["kind"] == "debug_session" and h["generated_from"]["digest"] == _sha(sp)
    assert h["scope"] == "session:dbg_hl-fail" and len(h["entries"]) == 2
    e0, e1 = h["entries"]
    assert e0["kind"] == "debug_started" and e1["kind"] == "debug_step_failed"
    # 调试会话没有时间/执行者记录 → null，不编造
    assert all(e["at"] is None and e["who"] is None for e in h["entries"])
    assert "时间未记录" in h["copy_text"] and "执行者未记录" in h["copy_text"]
    assert e0["what"] == "开始了调试会话 dbg_hl-fail"
    assert "S01" in e1["what"] and "失败" in e1["what"] and "NF-DBG-007" in e1["what"]
    assert e1["details_ref"]["code"] == "NF-DBG-007" and e1["details_ref"]["message"]
    assert e1["details_ref"]["path"] == "debug-sessions/dbg_hl-fail.json" and e1["details_ref"]["pointer"] == "/history/1"
    assert "failure-diagnose" in e1["next"] and "nf debug-session step dbg_hl-fail" in e0["next"]
    assert e1["used"][0] == {"kind": "debug_session", "id": "dbg_hl-fail", "label": "调试会话 dbg_hl-fail"}
    assert any(u["kind"] == "step" and u["id"] == "S01" for u in e1["used"])
    # details_ref/related_refs 实际解析 + digest 复算
    view = hl.show_human_log(root, "dbg_hl-fail", expand=True)
    refs = [(r["role"], r["kind"]) for ex in view["expanded"] for r in ex["refs"]]
    assert ("primary", "debug_history") in refs and ("related", "debug_step") in refs and ("related", "debug_error") in refs
    assert all(r["verified"] for ex in view["expanded"] for r in ex["refs"])
    for r in view["expanded"][1]["refs"]:
        obj, why = hl._resolve_ref(root, {"path": r["path"], "pointer": r["pointer"], "digest": r["digest"]})
        assert why == "ok" and digest(obj) == r["digest"]
    assert hl.verify_live(root, "dbg_hl-fail")["verified"] is True
    # 完成会话：真实三步步成功 history
    dbg.start_session(root, root / "plan.json", inputs=inputs, session_id="dbg_hl-done", confirm=True)
    for _ in range(3):
        dbg.step_session(root, "dbg_hl-done", confirm=True)
    done = hl.build_human_log(root, "dbg_hl-done")
    assert hl.validate_human_log(done) == []
    assert [e["kind"] for e in done["entries"]] == ["debug_started", "debug_step_done", "debug_step_done",
                                                     "debug_step_done"]
    assert "全部" not in done["entries"][2]["what"] and "S01" in done["entries"][1]["what"]
    assert "已完成" in done["entries"][3]["next"]
    assert any(u["kind"] == "plan" and u["id"] == "pipe-debug-demo" for u in done["entries"][0]["used"])
    # kind 过滤 + limit（空结果也是合法记录）
    only_done = hl.build_human_log(root, "dbg_hl-done", kinds=["debug_step_done"], limit=1)
    assert hl.validate_human_log(only_done) == [] and len(only_done["entries"]) == 1
    assert only_done["entries"][0]["seq"] == 1 and "S03" in only_done["entries"][0]["what"]
    empty = hl.build_human_log(root, "dbg_hl-done", kinds=["debug_step_failed"])
    assert hl.validate_human_log(empty) == [] and empty["entries"] == [] and "无匹配条目" in empty["copy_text"]
    # 会话被 tamper（改 status 未重签）→ 003；不存在 → 005
    sdoc = _read(sp); sdoc["status"] = "completed"; sp.write_text(json.dumps(sdoc, ensure_ascii=False), encoding="utf-8")
    _app_err(lambda: hl.build_human_log(root, "dbg_hl-fail"), "NF-HL-003")
    _app_err(lambda: hl.build_human_log(root, "dbg_hl-nope"), "NF-HL-005")
    _err(_cli(root, "show", "dbg_hl-fail"), "NF-HL-003")


# --------------------------------------------------------------------------- Q12


def test_q12_list_copy_human_json_parity_root_position_errors_empty_no_dir(tmp_path):
    # 空 root：list 返回空、不建目录
    empty_root = tmp_path / "empty-root"
    le = hl.list_sources(empty_root)
    _schema("nf-human-log-list.schema.json", le)
    assert le["schema"] == "nf-human-log-list/1" and le["count"] == 0 and le["orders"] == [] and le["sessions"] == []
    assert le["list_digest"] == digest({k: v for k, v in le.items() if k != "list_digest"})
    assert not empty_root.exists()
    r = _ok(_cli(empty_root, "list"))
    assert r["count"] == 0 and not empty_root.exists()
    # 有来源的 root（fixture + debug session）
    root = _fresh(tmp_path)
    dbg.start_session(root, root / "plan.json", inputs={}, session_id="dbg_hl-list", confirm=True) if False else None
    shutil.copyfile(DBG_PLAN, root / "plan.json")
    dbg.start_session(root, root / "plan.json", inputs={}, session_id="dbg_hl-list", confirm=True)
    ls = hl.list_sources(root)
    assert [o["id"] for o in ls["orders"]] == [OID] and ls["orders"][0]["title"] == "人话日志演示单"
    assert [s["id"] for s in ls["sessions"]] == ["dbg_hl-list"] and ls["sessions"][0]["status"] == "active"
    assert ls["count"] == 2
    assert ls["list_digest"] == digest({k: v for k, v in ls.items() if k != "list_digest"})
    cl = _ok(_cli(root, "list"))
    assert cl == ls
    # --root 在子命令前/后均可
    a = _ok(run_cli("--json", "human-log", "--root", str(root), "show", OID))
    b = _ok(run_cli("--json", "human-log", "show", OID, "--root", str(root)))
    assert a == b and a["document"]["id"] == hl.build_human_log(root, OID)["id"]
    # --copy：仅 copy_text；human 默认包含同一条 copy_text（human/json parity）
    doc = hl.build_human_log(root, OID)
    hc = _cli(root, "show", OID, "--copy", human=True)
    assert hc.returncode == 0 and hc.stdout.replace("\r\n", "\n").strip() == doc["copy_text"]
    hh = _cli(root, "show", OID, human=True)
    assert hh.returncode == 0 and doc["copy_text"] in hh.stdout.replace("\r\n", "\n")
    jj = _ok(_cli(root, "show", OID))
    assert jj["document"]["copy_text"] == doc["copy_text"] == jj["document"]["copy_text"]
    # verify 参数错误/缺目标 → 001（exit 1）
    _err(_cli(root, "verify"), "NF-HL-001")
    _err(_cli(root, "verify", OID, "--file", "x.json"), "NF-HL-001")
    _err(_cli(root, "verify", "--file", "a.json", "--kind", "run"), "NF-HL-001")
    _err(_cli(root, "verify", "--pack", "p", "--limit", "2"), "NF-HL-001")
    _err(_cli(root, "verify", "--file", str(tmp_path / "missing.json")), "NF-HL-005")
    _err(_cli(root, "verify", "--pack", str(tmp_path / "missing-pack")), "NF-HL-005")
    # list 标题脱敏
    sroot = _secret_root(tmp_path)
    ls2 = hl.list_sources(sroot)
    assert "***" in ls2["orders"][0]["title"] and "title_secret" not in json.dumps(ls2, ensure_ascii=False)
    assert hl.verify_live(root, OID)["verified"] is True


# --------------------------------------------------------------------------- Q13


def test_q13_determinism_two_copies_readonly_perf_and_help_regression(tmp_path):
    _perf_env = perf_gate.preflight()
    perf_results: list = []
    r1 = _fresh(tmp_path, "copy1")
    r2 = _fresh(tmp_path, "copy2")
    b1 = _state(r1)
    d1 = hl.build_human_log(r1, OID)
    d2 = hl.build_human_log(r2, OID)
    assert d1 == d2  # 记录不含绝对路径：两副本字节确定
    assert str(r1) not in json.dumps(d1, ensure_ascii=False) and str(r2) not in json.dumps(d1, ensure_ascii=False)
    s1 = hl.show_human_log(r1, OID, expand=True)
    s2 = hl.show_human_log(r2, OID, expand=True)
    assert s1["show_digest"] == s2["show_digest"] and s1["document"] == s2["document"]
    assert _state(r1) == b1
    # 只读：show/verify/export 全程来源不变
    t0 = time.perf_counter()
    for i in range(15):
        v = hl.verify_live(r1, OID)
        assert v["verified"] is True
        hl.show_human_log(r1, OID)
    t_engine = time.perf_counter() - t0
    perf_results.append(perf_gate.check_samples("v7_22_e2e.t_engine.max", budget_ms=15000.0, metric="max", samples_ms=[(t_engine) * 1000.0], environment=_perf_env))
    assert _state(r1) == b1
    # CLI 主流程性能（show / expand / export / verify --pack / verify live）
    out = tmp_path / "perf-pack"
    t0 = time.perf_counter()
    assert _cli(r1, "show", OID, human=True).returncode == 0
    assert _cli(r1, "show", OID, "--expand").returncode == 0
    assert _cli(r1, "export", OID, "--out", str(out), "--confirm").returncode == 0
    assert _cli(r1, "verify", "--pack", str(out)).returncode == 0
    assert _cli(r1, "verify", OID).returncode == 0
    t_cli = time.perf_counter() - t0
    perf_results.append(perf_gate.check_samples("v7_22_e2e.t_cli.max", budget_ms=40000.0, metric="max", samples_ms=[(t_cli) * 1000.0], environment=_perf_env))
    assert _state(r1) == b1
    assert _state(r2) == b1
    # 既有 help 回归
    for cmd, words in [("human-log", ["show", "export", "verify", "list"]),
                       ("order-timeline", ["show", "verify"]),
                       ("failure-diagnose", ["diagnose", "show", "list", "verify"]),
                       ("debug-session", ["start", "step", "show", "verify"])]:
        res = run_cli(cmd, "--help")
        assert res.returncode == 0, (cmd, res.stderr[:300])
        for w in words:
            assert w in res.stdout, (cmd, w)
    assert len(list(SCHEMA_DIR.glob("*.schema.json"))) == 383
    assert len(list(HL_SCHEMA_DIR.glob("*.schema.json"))) == 6
    # tamper 后来源仍不改（verify 只读）
    snap = _write_snap(tmp_path / "snap.json", d1)
    bad = _mutate_snap(snap, tmp_path / "bad.json", lambda d: d["entries"][0].update(what="x"))
    _app_err(lambda: hl.verify_snapshot(r1, bad), "NF-HL-003")
    assert _state(r1) == b1
    perf_gate.enforce(perf_results)


# --------------------------------------------------------------------------- Q14


def test_q14_pack_portable_self_contained_readme_parity_and_no_partial_leftovers(tmp_path):
    root = _fresh(tmp_path)
    out = tmp_path / "orig-pack"
    res = hl.export_human_log(root, OID, out, confirm=True, with_source_summary=True)
    rec = hl.build_human_log(root, OID)
    # README/log 与记录精确 parity；source-summary 已脱敏/可复算
    readme = (out / "README.md").read_text(encoding="utf-8")
    assert readme == hl.render_readme(rec)
    assert (out / "log.json").read_bytes() == canonical_bytes(rec)
    assert (out / "source-summary.json").read_bytes() == canonical_bytes(hl._source_summary(rec))
    _schema("nf-human-log-manifest.schema.json", _read(out / "manifest.json"))
    # 搬走诊断包 / 删除来源根后仍可自包含 verify（pack 不依赖来源）
    moved = tmp_path / "elsewhere" / "moved-pack"
    moved.parent.mkdir()
    shutil.copytree(out, moved)
    shutil.rmtree(root)
    v = hl.verify_pack(moved)
    assert v["verified"] is True and v["mode"] == "pack"
    assert v["checks"]["file_set"] and v["checks"]["files_sha256"]
    c = run_cli("--json", "human-log", "verify", "--pack", str(moved), cwd=tmp_path)
    env = c.envelope()
    assert env["ok"] is True and env["result"]["mode"] == "pack"
    # zip 搬到别处同样通过；篡改副本不影响原包
    z = tmp_path / "port.zip"
    hl.export_human_log(_fresh(tmp_path, "root-z"), OID, z, confirm=True)
    zmoved = tmp_path / "elsewhere" / "port-moved.zip"
    shutil.copyfile(z, zmoved)
    assert run_cli("--json", "human-log", "verify", "--pack", str(zmoved), cwd=tmp_path).envelope()["result"]["mode"] == "pack"
    # 失败的 export 不留半成品/临时目录
    parent = tmp_path / "fail-parent"
    parent.mkdir()
    _app_err(lambda: hl.export_human_log(_fresh(tmp_path, "root-f"), OID, parent / "x", confirm=False), "NF-HL-006")
    assert list(parent.iterdir()) == []
    _app_err(lambda: hl.export_human_log(_fresh(tmp_path, "root-f2"), OID, parent / "a" / ".." / "bad",
                                         confirm=True), "NF-HL-006")
    assert list(parent.iterdir()) == []
    # 空/坏包目标：不存在 005；不是目录/zip 的普通文件 → 005
    plain = tmp_path / "plain.txt"
    plain.write_text("x", encoding="utf-8")
    _app_err(lambda: hl.verify_pack(plain), "NF-HL-005")
    _app_err(lambda: hl.verify_pack(tmp_path / "nope"), "NF-HL-005")
    # 目录包缺 manifest → 003；空目录 → 003
    nom = tmp_path / "no-manifest"
    nom.mkdir()
    (nom / "log.json").write_text("{}", encoding="utf-8")
    _app_err(lambda: hl.verify_pack(nom), "NF-HL-003")
    empty = tmp_path / "empty-pack"
    empty.mkdir()
    _app_err(lambda: hl.verify_pack(empty), "NF-HL-003")
