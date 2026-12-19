"""V7-39 多形态一致性修复（form consistency repair）：nf-consistency-doc/1 + report / fix-preview / receipt。

存储（root 下，自有 store，不读写其它 V7/V6 store）：
- consistency-docs/{source,long,card,qa}.json   nf-consistency-doc/1（form + title + facts 键值 + doc_digest）
- consistency-receipts/<cfr_id>.json            nf-consistency-receipt/1（旧值/前后摘要/复核报告/receipt_digest）

命令语义：
- check / show：只读，按 facts 逐键比较四种形态；值不同→value_mismatch，某形态缺该键→missing；一致→consistent=true, issues=[]。
- fix-preview：只读零写；mode=authority（以某形态现有值为准重投影其它形态）或 mode=manual（同时改所有形态为同一新值）；给 changes/diff/digest。
- fix-apply：--confirm + human:<name> --by + 非空 --reason + 预览摘要；只写预览 changes 指向的 facts 字段，写 receipt，写后复检目标 issue 消除。
- verify：只读 fail-closed；全量校验文档/回执/一致性，或校验 --report/--preview 产物（tamper→003，过期→006）。
- receipts：只读列出历史；show <receipt_id> 看单条留痕。

纯 Python CLI/模块；不接 Rust/MCP/Studio。
"""
from __future__ import annotations

import copy
import json
import os
import re
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .canonical import canonical_bytes, digest, loads_strict
from .errors import AppError

DOC_SCHEMA = "nf-consistency-doc/1"
REPORT_SCHEMA = "nf-consistency-report/1"
PREVIEW_SCHEMA = "nf-consistency-fix-preview/1"
RECEIPT_SCHEMA = "nf-consistency-receipt/1"
RECEIPTS_SCHEMA = "nf-consistency-receipts/1"
APPLY_SCHEMA = "nf-consistency-apply-result/1"
VERIFY_SCHEMA = "nf-consistency-verify/1"

DOCS_DIR = "consistency-docs"
RECEIPTS_DIR = "consistency-receipts"
FORMS = ("source", "long", "card", "qa")
FORM_ORDER = {f: i for i, f in enumerate(FORMS)}
MODES = ("authority", "manual")
ISSUE_KINDS = ("value_mismatch", "missing")

FACT_KEY_RE = re.compile(r"^[a-z][a-z0-9_.-]{1,63}$")
DOC_ID_RE = re.compile(r"^fcd_[a-z0-9][a-z0-9_-]{0,40}$")
REPORT_ID_RE = re.compile(r"^crs_[0-9a-f]{16}$")
RECEIPT_ID_RE = re.compile(r"^cfr_[0-9a-f]{16}$")
HEX64_RE = re.compile(r"^[0-9a-f]{64}$")
HUMAN_RE = re.compile(r"^human:[^\s:]{1,60}$")
AT_RE = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,6})?(?:Z|[+-][0-9]{2}:[0-9]{2})$")

MAX_TITLE = 120
MAX_VALUE = 500
MAX_REASON = 300
MAX_FACTS = 200
MAX_CHANGES = 32

DOC_KEYS = {"schema", "id", "form", "title", "facts", "doc_digest"}
CHECKED_DOC_KEYS = {"form", "path", "id", "doc_digest"}
FACT_SUMMARY_KEYS = {"consistent", "values"}
ISSUE_KEYS = {"id", "fact", "kind", "forms", "distinct_values"}
ISSUE_FORM_KEYS = {"form", "path", "pointer", "value", "digest"}
REPORT_KEYS = {"schema", "id", "checked_docs", "facts", "issues", "consistent", "counts", "report_digest"}
REPORT_COUNT_KEYS = {"docs", "facts", "issues", "value_mismatch", "missing"}
BASE_KEYS = {"form", "path", "doc_digest"}
CHANGE_KEYS = {"form", "path", "pointer", "fact", "old", "new"}
AFFECTED_KEYS = {"form", "path", "pointer"}
PREVIEW_KEYS = {"schema", "report_id", "report_digest", "issue_id", "fact", "mode", "authority_form",
                "manual", "base", "changes", "affected", "diff", "preview_digest"}
RECHECK_KEYS = {"consistent", "report_id", "report_digest", "target_issue_eliminated", "remaining_issue_ids"}
RECEIPT_KEYS = {"schema", "id", "preview_digest", "report_id", "report_digest", "issue_id", "fact", "mode",
                "authority_form", "manual", "by", "reason", "applied_at", "changes", "diff", "before", "after",
                "recheck", "receipt_digest"}
RECEIPTS_KEYS = {"schema", "receipts", "counts", "receipts_digest"}
RECEIPTS_COUNT_KEYS = {"receipts"}
APPLY_KEYS = {"schema", "action", "applied", "idempotent", "preview_digest", "receipt", "receipt_path",
              "after_report", "consistent", "target_issue_eliminated", "remaining_issue_ids", "apply_digest"}
VERIFY_KEYS = {"schema", "verified", "scope", "consistent", "report_id", "report_digest", "artifact_digest",
               "counts", "checks", "items", "issue_ids", "verify_digest"}
VERIFY_SCOPE_KEYS = {"kind", "target"}
VERIFY_COUNT_KEYS = {"docs", "facts", "issues", "receipts"}
VERIFY_ITEM_KEYS = {"kind", "id", "digest"}


# --------------------------------------------------------------------------- errors / scalar helpers
def _tamper(msg: str):
    raise AppError("NF-FCO-003", message="一致性修复存档被篡改或损坏：" + msg)


def _err(code: str, message: str, *, path: str | None = None, result: Any = None):
    raise AppError(code, message=message, path=path, result=result)


def _hex64(v: Any) -> bool:
    return isinstance(v, str) and bool(HEX64_RE.fullmatch(v))


def _is_int(v: Any) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def _valid_value(v: Any) -> bool:
    return isinstance(v, str) and 1 <= len(v) <= MAX_VALUE and bool(v.strip()) and "\x00" not in v


def _valid_text(v: Any, max_len: int) -> bool:
    return isinstance(v, str) and 1 <= len(v) <= max_len and bool(v.strip()) and "\x00" not in v


def _doc_rel(form: str) -> str:
    return DOCS_DIR + "/" + form + ".json"


def _digest_value(v: Any) -> str:
    return digest(v)


def _atomic_write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix="." + path.name + ".tmp-", dir=str(path.parent))
    tmp = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            tmp.unlink()
        except OSError:
            pass
        raise


def _canonical_file_bytes(obj: Any) -> bytes:
    return canonical_bytes(obj) + b"\n"


def _load_stored_json(path: Path, rel: str) -> Any:
    if path.is_symlink():
        _tamper(rel + " 不能是符号链接")
    try:
        raw = path.read_bytes()
    except OSError as exc:
        _tamper(rel + " 读取失败：" + str(exc)[:120])
    try:
        return loads_strict(raw)
    except Exception as exc:  # noqa: BLE001
        _tamper(rel + " 不是合法 JSON（重复键/浮点/坏语法）：" + str(exc)[:160])


# --------------------------------------------------------------------------- docs
def _doc_digest(doc: dict) -> str:
    return digest({k: v for k, v in doc.items() if k != "doc_digest"})


def _validate_doc(doc: Any, form: str, rel: str) -> None:
    def bad(msg: str):
        _tamper(rel + "：" + msg)

    if not isinstance(doc, dict):
        bad("顶层必须是 JSON 对象")
    missing = sorted(DOC_KEYS - set(doc))
    extra = sorted(set(doc) - DOC_KEYS)
    if missing:
        bad("缺字段 " + str(missing))
    if extra:
        bad("出现 closed 之外的字段 " + str(extra))
    if doc["schema"] != DOC_SCHEMA:
        bad("schema 必须是 " + DOC_SCHEMA)
    if doc["form"] != form:
        bad("form 必须是 " + form)
    if not isinstance(doc["id"], str) or doc["id"] != "fcd_" + form:
        bad("id 必须是由 form 派生的 fcd_" + form)
    if not _valid_text(doc["title"], MAX_TITLE):
        bad("title 必须是 1.." + str(MAX_TITLE) + " 字符非空文本")
    facts = doc["facts"]
    if not isinstance(facts, dict) or not (1 <= len(facts) <= MAX_FACTS):
        bad("facts 必须是 1.." + str(MAX_FACTS) + " 个键值对象")
    for key, value in facts.items():
        if not isinstance(key, str) or not FACT_KEY_RE.fullmatch(key):
            bad("facts 键非法（须小写字母开头的 fact 标识）：" + repr(key))
        if not _valid_value(value):
            bad("facts/" + key + " 的值必须是 1.." + str(MAX_VALUE) + " 字符非空字符串")
    if not _hex64(doc["doc_digest"]):
        bad("doc_digest 必须是 64 位小写十六进制")
    if _doc_digest(doc) != doc["doc_digest"]:
        bad("doc_digest 复算不符（文档被改且未重签）")


def _load_docs(rootp: Path) -> dict[str, dict]:
    base = rootp / DOCS_DIR
    if base.is_symlink():
        _tamper(DOCS_DIR + "/ 不能是符号链接")
    if not base.exists():
        _err("NF-FCO-002", "未找到一致性文档目录 " + DOCS_DIR + "/（应含 source/long/card/qa 四份 nf-consistency-doc/1）",
             path=DOCS_DIR)
    if not base.is_dir():
        _tamper(DOCS_DIR + "/ 不是目录")
    docs: dict[str, dict] = {}
    expected = {form + ".json" for form in FORMS}
    for form in FORMS:
        rel = _doc_rel(form)
        p = base / (form + ".json")
        if p.is_symlink():
            _tamper(rel + " 不能是符号链接")
        if not p.is_file():
            _err("NF-FCO-002", "缺少形态文档：" + rel, path=rel)
        doc = _load_stored_json(p, rel)
        _validate_doc(doc, form, rel)
        docs[form] = doc
    for p in sorted(base.glob("*.json")):
        if p.name not in expected:
            _tamper(DOCS_DIR + "/" + p.name + " 不是 source/long/card/qa 之一（closed store）")
    return docs


# --------------------------------------------------------------------------- report
def _build_report(docs: dict[str, dict]) -> dict:
    checked_docs = [{"form": f, "path": _doc_rel(f), "id": docs[f]["id"], "doc_digest": docs[f]["doc_digest"]}
                    for f in FORMS]
    keys = sorted({k for f in FORMS for k in docs[f]["facts"]})
    facts_summary: dict[str, dict] = {}
    issues: list[dict] = []
    for key in keys:
        values = {f: docs[f]["facts"].get(key) for f in FORMS}
        present = sorted({v for v in values.values() if v is not None})
        missing = [f for f in FORMS if key not in docs[f]["facts"]]
        consistent = not missing and len(present) == 1
        facts_summary[key] = {"consistent": consistent, "values": values}
        if consistent:
            continue
        kind = "value_mismatch" if len(present) > 1 else "missing"
        pointer = "/facts/" + key
        forms = [{"form": f, "path": _doc_rel(f), "pointer": pointer,
                  "value": values[f], "digest": _digest_value(values[f])} for f in FORMS]
        issues.append({"id": "csi_" + key, "fact": key, "kind": kind, "forms": forms,
                       "distinct_values": present})
    consistent_all = len(issues) == 0
    counts = {"docs": len(FORMS), "facts": len(keys), "issues": len(issues),
              "value_mismatch": sum(1 for i in issues if i["kind"] == "value_mismatch"),
              "missing": sum(1 for i in issues if i["kind"] == "missing")}
    rid = "crs_" + digest({"checked_docs": checked_docs, "issues": issues, "consistent": consistent_all})[:16]
    report: dict[str, Any] = {"schema": REPORT_SCHEMA, "id": rid, "checked_docs": checked_docs,
                             "facts": facts_summary, "issues": issues, "consistent": consistent_all,
                             "counts": counts}
    report["report_digest"] = digest(report)
    return report


def check(root: Any) -> dict:
    """只读：实时检查四种形态 facts，返回 nf-consistency-report/1。"""
    return _build_report(_load_docs(Path(root)))


# --------------------------------------------------------------------------- preview
def _validate_selection(issue: dict, mode: Any, authority_form: Any, manual: Any) -> dict[str, str]:
    if mode not in MODES:
        _err("NF-FCO-001", "mode 必须是 authority 或 manual，实际 " + repr(mode), path="$.mode")
    forms_present = {e["form"]: e["value"] for e in issue["forms"]}
    if mode == "authority":
        if manual is not None:
            _err("NF-FCO-001", "authority 模式不得同时给 manual（两种修复路径二选一）", path="$.manual")
        if not isinstance(authority_form, str) or authority_form not in FORMS:
            _err("NF-FCO-001", "authority 模式必须给 --authority-form ∈ source|long|card|qa，实际 "
                 + repr(authority_form), path="$.authority_form")
        if forms_present.get(authority_form) is None:
            _err("NF-FCO-001", "authority 形态 " + authority_form + " 在事实 " + issue["fact"]
                 + " 上缺值，不能以它为准重投影", path="$.authority_form")
        target = forms_present[authority_form]
        return {f: target for f in FORMS}
    if authority_form is not None:
        _err("NF-FCO-001", "manual 模式不得给 authority_form", path="$.authority_form")
    if not isinstance(manual, dict):
        _err("NF-FCO-001", "manual 模式必须给全部形态的新值（--manual form=value，覆盖 source/long/card/qa）",
             path="$.manual")
    keys = set(manual)
    missing = [f for f in FORMS if f not in keys]
    if missing:
        _err("NF-FCO-001", "manual 缺少目标形态：" + ",".join(missing), path="$.manual")
    extra = sorted(k for k in keys if k not in FORMS)
    if extra:
        _err("NF-FCO-001", "manual 含未知形态：" + ",".join(str(x) for x in extra), path="$.manual")
    for f in FORMS:
        if not _valid_value(manual[f]):
            _err("NF-FCO-001", "manual/" + f + " 的新值必须是 1.." + str(MAX_VALUE) + " 字符非空字符串",
                 path="$.manual." + f)
    distinct = sorted(set(manual[f] for f in FORMS))
    if len(distinct) != 1:
        _err("NF-FCO-001", "manual 给各形态的新值不一致（" + ",".join(repr(x) for x in distinct)
             + "），写入后仍不一致，拒绝预览", path="$.manual")
    return {f: manual[f] for f in FORMS}


def _render_diff(changes: list[dict]) -> str:
    lines: list[str] = []
    for ch in changes:
        lines.append("--- a/" + ch["path"])
        lines.append("+++ b/" + ch["path"])
        lines.append("@@ " + ch["pointer"] + " @@")
        if ch["old"] is not None:
            lines.append("-" + json.dumps(ch["old"], ensure_ascii=False))
        lines.append("+" + json.dumps(ch["new"], ensure_ascii=False))
    return "\n".join(lines) + "\n"


def _make_preview(report: dict, issue: dict, mode: str, authority_form: Any, manual: Any,
                  docs: dict[str, dict]) -> dict:
    targets = _validate_selection(issue, mode, authority_form, manual)
    fact = issue["fact"]
    pointer = "/facts/" + fact
    base = [{"form": f, "path": _doc_rel(f), "doc_digest": docs[f]["doc_digest"]} for f in FORMS]
    changes: list[dict] = []
    for f in FORMS:
        old = docs[f]["facts"].get(fact)
        new = targets[f]
        if old != new:
            changes.append({"form": f, "path": _doc_rel(f), "pointer": pointer, "fact": fact,
                            "old": old, "new": new})
    affected = [{"form": c["form"], "path": c["path"], "pointer": c["pointer"]} for c in changes]
    norm_manual = {f: targets[f] for f in FORMS} if mode == "manual" else None
    norm_auth = authority_form if mode == "authority" else None
    preview: dict[str, Any] = {
        "schema": PREVIEW_SCHEMA, "report_id": report["id"], "report_digest": report["report_digest"],
        "issue_id": issue["id"], "fact": fact, "mode": mode, "authority_form": norm_auth,
        "manual": norm_manual, "base": base, "changes": changes, "affected": affected,
        "diff": _render_diff(changes),
    }
    preview["preview_digest"] = digest(preview)
    return preview


def _find_issue(report: dict, issue_id: Any) -> dict | None:
    for issue in report["issues"]:
        if issue["id"] == issue_id:
            return issue
    return None


def fix_preview(root: Any, issue_id: Any, *, mode: Any, authority_form: Any = None,
                manual: Any = None) -> dict:
    """只读零写：为某个 issue 生成 authority / manual 两路之一的修复影响预览。"""
    if not isinstance(issue_id, str) or not issue_id:
        _err("NF-FCO-001", "fix-preview 需要 issue id（形如 csi_<fact>）", path="$.issue_id")
    rootp = Path(root)
    docs = _load_docs(rootp)
    report = _build_report(docs)
    issue = _find_issue(report, issue_id)
    if issue is None:
        _err("NF-FCO-002", "当前报告没有 issue " + repr(issue_id) + "（先 nf form-consistency check 查看在列 issue）",
             path="$.issue_id")
    return _make_preview(report, issue, mode, authority_form, manual, docs)


# --------------------------------------------------------------------------- receipts / history
def _validate_receipt(doc: Any, rel: str, expected_id: str | None = None) -> None:
    def bad(msg: str):
        _tamper(rel + "：" + msg)

    if not isinstance(doc, dict):
        bad("顶层必须是 JSON 对象")
    missing = sorted(RECEIPT_KEYS - set(doc))
    extra = sorted(set(doc) - RECEIPT_KEYS)
    if missing:
        bad("缺字段 " + str(missing))
    if extra:
        bad("出现 closed 之外的字段 " + str(extra))
    if doc["schema"] != RECEIPT_SCHEMA:
        bad("schema 必须是 " + RECEIPT_SCHEMA)
    if not isinstance(doc["id"], str) or not RECEIPT_ID_RE.fullmatch(doc["id"]):
        bad("id 必须是 cfr_<16 hex>")
    if expected_id is not None and doc["id"] != expected_id:
        bad("文件名与 id 不符（期望 " + expected_id + "）")
    for key in ("preview_digest", "report_digest", "receipt_digest"):
        if not _hex64(doc[key]):
            bad(key + " 必须是 64 位小写十六进制")
    if not isinstance(doc["report_id"], str) or not REPORT_ID_RE.fullmatch(doc["report_id"]):
        bad("report_id 必须是 crs_<16 hex>")
    if not isinstance(doc["issue_id"], str) or not doc["issue_id"]:
        bad("issue_id 必须是非空字符串")
    if not isinstance(doc["fact"], str) or not FACT_KEY_RE.fullmatch(doc["fact"]):
        bad("fact 非法")
    if doc["mode"] not in MODES:
        bad("mode 必须是 authority|manual")
    if doc["mode"] == "authority":
        if doc["authority_form"] not in FORMS or doc["manual"] is not None:
            bad("authority 回执必须有 authority_form 且 manual=null")
    elif doc["authority_form"] is not None or not isinstance(doc["manual"], dict):
        bad("manual 回执必须有 manual 映射且 authority_form=null")
    else:
        if set(doc["manual"]) != set(FORMS):
            bad("manual 回执必须含全部四种形态的新值")
        for f in FORMS:
            if not _valid_value(doc["manual"][f]):
                bad("manual/" + f + " 新值非法")
        if len(set(doc["manual"][f] for f in FORMS)) != 1:
            bad("manual 回执各形态新值不一致")
    if not isinstance(doc["by"], str) or not HUMAN_RE.fullmatch(doc["by"]):
        bad("by 必须是具名 human:<name>")
    if not _valid_text(doc["reason"], MAX_REASON):
        bad("reason 必须是 1.." + str(MAX_REASON) + " 字符非空文本")
    if not isinstance(doc["applied_at"], str) or not AT_RE.fullmatch(doc["applied_at"]):
        bad("applied_at 必须是 ISO8601 UTC/带偏移时间")
    changes = doc["changes"]
    if not isinstance(changes, list) or not (1 <= len(changes) <= MAX_CHANGES):
        bad("changes 必须是 1.." + str(MAX_CHANGES) + " 条")
    seen_forms: list[str] = []
    for ch in changes:
        if not isinstance(ch, dict) or set(ch) != CHANGE_KEYS:
            bad("change 必须是 closed {form,path,pointer,fact,old,new}")
        f = ch["form"]
        if f not in FORMS:
            bad("change.form 非法：" + repr(f))
        if f in seen_forms:
            bad("changes 同一形态重复")
        seen_forms.append(f)
        if ch["path"] != _doc_rel(f):
            bad("change.path 必须是对应形态文档路径")
        if ch["fact"] != doc["fact"]:
            bad("change.fact 必须等于回执 fact")
        if ch["pointer"] != "/facts/" + ch["fact"]:
            bad("change.pointer 必须是 /facts/<fact>")
        if ch["old"] is not None and not _valid_value(ch["old"]):
            bad("change.old 必须是旧值字符串或 null（缺失）")
        if not _valid_value(ch["new"]):
            bad("change.new 必须是新值字符串")
        if ch["old"] == ch["new"]:
            bad("change.old 与 change.new 不能相同（不允许空改动）")
    if seen_forms != [f for f in FORMS if f in seen_forms]:
        bad("changes 必须按 source/long/card/qa 顺序")
    if not isinstance(doc["diff"], str) or not doc["diff"]:
        bad("diff 必须是非空字符串")
    for which in ("before", "after"):
        entries = doc[which]
        if not isinstance(entries, list) or not entries:
            bad(which + " 必须是非空文档摘要列表")
        forms_here: list[str] = []
        for e in entries:
            if not isinstance(e, dict) or set(e) != BASE_KEYS:
                bad(which + " 条目必须是 closed {form,path,doc_digest}")
            if e["form"] not in FORMS or e["path"] != _doc_rel(e["form"]):
                bad(which + " 条目的 form/path 非法")
            if not _hex64(e["doc_digest"]):
                bad(which + " 条目的 doc_digest 非法")
            forms_here.append(e["form"])
        if forms_here != [f for f in FORMS if f in forms_here] or len(set(forms_here)) != len(forms_here):
            bad(which + " 形态重复或顺序非法")
        if forms_here != [f for f in FORMS if f in seen_forms]:
            bad(which + " 必须恰好覆盖 changes 涉及的形态")
    if [e["doc_digest"] for e in doc["before"]] == [e["doc_digest"] for e in doc["after"]]:
        bad("before 与 after 摘要不能全部相同")
    rc = doc["recheck"]
    if not isinstance(rc, dict) or set(rc) != RECHECK_KEYS:
        bad("recheck 必须是 closed {consistent,report_id,report_digest,target_issue_eliminated,remaining_issue_ids}")
    if not isinstance(rc["consistent"], bool) or rc["target_issue_eliminated"] is not True:
        bad("recheck 必须记录 target_issue_eliminated=true 与 consistent 布尔")
    if not isinstance(rc["report_id"], str) or not REPORT_ID_RE.fullmatch(rc["report_id"]):
        bad("recheck.report_id 非法")
    if not _hex64(rc["report_digest"]):
        bad("recheck.report_digest 非法")
    rem = rc["remaining_issue_ids"]
    if not isinstance(rem, list) or any(not isinstance(x, str) for x in rem):
        bad("recheck.remaining_issue_ids 必须是字符串数组")
    if doc["issue_id"] in rem:
        bad("recheck.remaining_issue_ids 仍包含已修 issue（复检未消除）")
    body = {k: v for k, v in doc.items() if k not in ("id", "receipt_digest")}
    if doc["id"] != "cfr_" + digest(body)[:16]:
        bad("id 与回执内容派生不符")
    if digest({k: v for k, v in doc.items() if k != "receipt_digest"}) != doc["receipt_digest"]:
        bad("receipt_digest 复算不符（回执被改且未重签）")


def _load_receipts(rootp: Path) -> list[dict]:
    base = rootp / RECEIPTS_DIR
    if base.is_symlink():
        _tamper(RECEIPTS_DIR + "/ 不能是符号链接")
    if not base.exists():
        return []
    if not base.is_dir():
        _tamper(RECEIPTS_DIR + "/ 不是目录")
    out: list[dict] = []
    seen_previews: set[str] = set()
    for p in sorted(base.glob("*.json")):
        rel = RECEIPTS_DIR + "/" + p.name
        if p.is_symlink():
            _tamper(rel + " 不能是符号链接")
        stem = p.name[:-len(".json")]
        if not RECEIPT_ID_RE.fullmatch(stem):
            _tamper(rel + "：回执文件名必须是 cfr_<16 hex>.json")
        doc = _load_stored_json(p, rel)
        _validate_receipt(doc, rel, expected_id=stem)
        if doc["preview_digest"] in seen_previews:
            _tamper(rel + "：preview_digest 与已有回执重复")
        seen_previews.add(doc["preview_digest"])
        out.append(doc)
    return out


def receipts(root: Any) -> dict:
    """只读：列出历史回执（含旧值/新值/receipt_digest）。"""
    rs = _load_receipts(Path(root))
    ordered = sorted(rs, key=lambda r: (r["applied_at"], r["id"]))
    res: dict[str, Any] = {"schema": RECEIPTS_SCHEMA, "receipts": ordered,
                           "counts": {"receipts": len(ordered)}}
    res["receipts_digest"] = digest(res)
    return res


def show(root: Any, target: Any = None) -> dict:
    """只读：target 缺省→当前报告；给回执 id→核验并返回该 nf-consistency-receipt/1。"""
    if target is None or target == "":
        return check(root)
    if not isinstance(target, str) or not target:
        _err("NF-FCO-001", "show 的目标必须是回执 id 或省略", path="$.target")
    rs = _load_receipts(Path(root))
    for r in rs:
        if r["id"] == target:
            return r
    _err("NF-FCO-002", "回执不存在：" + target, path="$.target")


# --------------------------------------------------------------------------- apply
def _validate_at(at: Any) -> str:
    if at is None:
        return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    if not isinstance(at, str) or not AT_RE.fullmatch(at):
        _err("NF-FCO-001", "at 必须是 ISO8601 时间（如 2026-12-19T12:00:00Z）", path="$.at")
    return at


def _validate_identity(by: Any, reason: Any) -> None:
    if not isinstance(by, str) or not HUMAN_RE.fullmatch(by):
        _err("NF-FCO-001", "fix-apply 必须给具名 --by human:<name>（如 human:alice），实际 " + repr(by),
             path="$.by")
    if not _valid_text(reason, MAX_REASON):
        _err("NF-FCO-001", "fix-apply 必须给非空 --reason（1.." + str(MAX_REASON) + " 字符）", path="$.reason")


def fix_apply(root: Any, issue_id: Any = None, *, mode: Any = None, authority_form: Any = None,
              manual: Any = None, preview_digest: Any = None, preview: Any = None,
              confirm: bool = False, by: Any = None, reason: Any = None, at: Any = None) -> dict:
    """写（须 --confirm + human by + 非空 reason + 匹配的预览摘要）：只应用预览 changes，写回执并复检。"""
    if not confirm:
        _err("NF-FCO-004", "fix-apply 会改写形态文档并写回执，须显式 --confirm（缺省零写）", path="$.confirm")
    _validate_identity(by, reason)
    at_s = _validate_at(at)
    rootp = Path(root)
    docs = _load_docs(rootp)
    receipts_before = _load_receipts(rootp)
    live_report = _build_report(docs)
    artifact: dict | None = None
    if preview is not None:
        artifact = copy.deepcopy(preview)
        _validate_preview_artifact(artifact, "$preview")
        p_issue = artifact["issue_id"]
        p_mode = artifact["mode"]
        p_auth = artifact["authority_form"]
        p_manual = artifact["manual"]
        p_digest = artifact["preview_digest"]
        if issue_id not in (None, p_issue):
            _err("NF-FCO-001", "显式 issue_id 与 --preview 文件不一致", path="$.issue_id")
        if mode not in (None, p_mode):
            _err("NF-FCO-001", "显式 mode 与 --preview 文件不一致", path="$.mode")
        if authority_form is not None and authority_form != p_auth:
            _err("NF-FCO-001", "显式 authority_form 与 --preview 文件不一致", path="$.authority_form")
        if manual is not None and manual != p_manual:
            _err("NF-FCO-001", "显式 manual 与 --preview 文件不一致", path="$.manual")
        if preview_digest is not None and preview_digest != p_digest:
            _err("NF-FCO-001", "显式 preview_digest 与 --preview 文件不一致", path="$.preview_digest")
        issue_id, mode, authority_form, manual, preview_digest = p_issue, p_mode, p_auth, p_manual, p_digest
    else:
        if not _hex64(preview_digest):
            _err("NF-FCO-001", "fix-apply 必须给 --preview-digest <64 hex>（先 fix-preview 取得）或 --preview <file>",
                 path="$.preview_digest")
    if not isinstance(issue_id, str) or not issue_id:
        _err("NF-FCO-001", "fix-apply 需要 issue id（形如 csi_<fact>）", path="$.issue_id")

    def any_receipt_applied() -> bool:
        return any(r["preview_digest"] == preview_digest for r in receipts_before)

    issue = _find_issue(live_report, issue_id)
    if issue is None:
        if any_receipt_applied() or any(r["issue_id"] == issue_id for r in receipts_before):
            _err("NF-FCO-006", "预览已过期（stale）：该 issue 已消除或已被 apply，零写；请重新 check/fix-preview",
                 path="$.preview_digest")
        _err("NF-FCO-002", "当前报告没有 issue " + repr(issue_id) + "，零写", path="$.issue_id")
    # validate selection parameters even when a preview artifact is supplied (shape may be tampered but self-signed)
    try:
        live_preview = _make_preview(live_report, issue, mode, authority_form, manual, docs)
    except AppError as exc:
        if artifact is not None:
            _tamper("preview 参数自洽但与当前报告无法重算：" + (exc.message or ""))
        raise
    if preview_digest != live_preview["preview_digest"]:
        if artifact is not None:
            base_now = {b["form"]: b["doc_digest"] for b in live_preview["base"]}
            base_then = {b["form"]: b["doc_digest"] for b in artifact["base"]}
            if base_then != base_now:
                _err("NF-FCO-006", "预览已过期（stale）：预览后形态文档已变化，零写；请重新 fix-preview",
                     path="$.preview_digest")
            _tamper("preview 摘要自洽但与当前文档重算不符（伪造/被改预览），零写")
        _err("NF-FCO-006", "预览已过期（stale）：预览摘要与当前文档/选择重算不符，零写；请重新 fix-preview",
             path="$.preview_digest")
    if any_receipt_applied():
        _err("NF-FCO-006", "预览已过期（stale）：相同 preview_digest 已被 apply，重复 apply 零写",
             path="$.preview_digest")

    fact = live_preview["fact"]
    changes = live_preview["changes"]
    changed_forms = [f for f in FORMS if any(c["form"] == f for c in changes)]
    new_docs: dict[str, dict] = {}
    before_entries: list[dict] = []
    after_entries: list[dict] = []
    for f in changed_forms:
        newdoc = copy.deepcopy(docs[f])
        for ch in changes:
            if ch["form"] != f:
                continue
            cur = newdoc["facts"].get(fact)
            if cur != ch["old"]:
                _err("NF-FCO-006", "预览已过期（stale）：文档当前值已不是预览 old，零写", path="$.preview_digest")
            newdoc["facts"][fact] = ch["new"]
        newdoc["doc_digest"] = _doc_digest(newdoc)
        _validate_doc(newdoc, f, _doc_rel(f) + "（应用后）")
        new_docs[f] = newdoc
        before_entries.append({"form": f, "path": _doc_rel(f), "doc_digest": docs[f]["doc_digest"]})
        after_entries.append({"form": f, "path": _doc_rel(f), "doc_digest": newdoc["doc_digest"]})
    after_docs = {f: (new_docs.get(f) or docs[f]) for f in FORMS}
    report_after = _build_report(after_docs)
    remaining = [i["id"] for i in report_after["issues"]]
    if issue_id in remaining or any(i["fact"] == fact for i in report_after["issues"]):
        _err("NF-FCO-005", "内部一致性复检失败：应用后目标 issue 仍在（零写）", path="$.issue_id")
    recheck = {"consistent": report_after["consistent"], "report_id": report_after["id"],
               "report_digest": report_after["report_digest"], "target_issue_eliminated": True,
               "remaining_issue_ids": remaining}
    receipt: dict[str, Any] = {
        "schema": RECEIPT_SCHEMA,
        "preview_digest": live_preview["preview_digest"],
        "report_id": live_report["id"], "report_digest": live_report["report_digest"],
        "issue_id": issue_id, "fact": fact, "mode": mode,
        "authority_form": live_preview["authority_form"], "manual": live_preview["manual"],
        "by": by, "reason": reason, "applied_at": at_s,
        "changes": copy.deepcopy(changes), "diff": live_preview["diff"],
        "before": before_entries, "after": after_entries, "recheck": recheck,
    }
    rid = "cfr_" + digest(receipt)[:16]
    receipt["id"] = rid
    receipt["receipt_digest"] = digest(receipt)
    receipt_rel = RECEIPTS_DIR + "/" + rid + ".json"
    _validate_receipt(receipt, receipt_rel + "（待写）")
    receipt_path = rootp / RECEIPTS_DIR / (rid + ".json")
    if receipt_path.exists():
        _err("NF-FCO-006", "回执 id 已存在（重复 apply），零写：" + receipt_rel, path=receipt_rel)
    # 先算完全部字节再落盘；每份文件 mkstemp+fsync+os.replace（无跨文件事务，文档逐个原子替换）
    writes: list[tuple[Path, bytes]] = []
    for f in changed_forms:
        writes.append((rootp / _doc_rel(f), _canonical_file_bytes(new_docs[f])))
    writes.append((receipt_path, _canonical_file_bytes(receipt)))
    # 写入前最后确认文档与回执目录仍是刚读到的状态（避免计算期间被改）
    for f in changed_forms:
        now_doc = _load_stored_json(rootp / _doc_rel(f), _doc_rel(f))
        _validate_doc(now_doc, f, _doc_rel(f))
        if now_doc["doc_digest"] != docs[f]["doc_digest"]:
            _err("NF-FCO-006", "预览已过期（stale）：写入前文档发生变化，零写", path="$.preview_digest")
    if any(r["preview_digest"] == preview_digest for r in _load_receipts(rootp)):
        _err("NF-FCO-006", "预览已过期（stale）：重复 apply，零写", path="$.preview_digest")
    # 再确认 receipt id 不冲突
    if receipt_path.exists():
        _err("NF-FCO-006", "回执 id 已存在（重复 apply），零写：" + receipt_rel, path=receipt_rel)
    for path, data in writes:
        _atomic_write(path, data)
    res: dict[str, Any] = {
        "schema": APPLY_SCHEMA, "action": "fix-apply", "applied": True, "idempotent": False,
        "preview_digest": live_preview["preview_digest"], "receipt": receipt,
        "receipt_path": receipt_rel, "after_report": report_after,
        "consistent": report_after["consistent"], "target_issue_eliminated": True,
        "remaining_issue_ids": remaining,
    }
    res["apply_digest"] = digest(res)
    return res


# --------------------------------------------------------------------------- artifact validation / verify
def _validate_report_artifact(doc: Any, rel: str = "$report") -> None:
    def bad(msg: str):
        _tamper(rel + "：" + msg)

    if not isinstance(doc, dict):
        bad("顶层必须是 JSON 对象")
    missing = sorted(REPORT_KEYS - set(doc))
    extra = sorted(set(doc) - REPORT_KEYS)
    if missing:
        bad("缺字段 " + str(missing))
    if extra:
        bad("出现 closed 之外的字段 " + str(extra))
    if doc["schema"] != REPORT_SCHEMA:
        bad("schema 必须是 " + REPORT_SCHEMA)
    if not isinstance(doc["id"], str) or not REPORT_ID_RE.fullmatch(doc["id"]):
        bad("id 必须是 crs_<16 hex>")
    if not isinstance(doc["consistent"], bool):
        bad("consistent 必须是布尔")
    cd = doc["checked_docs"]
    if not isinstance(cd, list) or [e.get("form") if isinstance(e, dict) else None for e in cd] != list(FORMS):
        bad("checked_docs 必须按 source/long/card/qa 列出四份文档")
    for e in cd:
        if set(e) != CHECKED_DOC_KEYS:
            bad("checked_docs 条目必须 closed {form,path,id,doc_digest}")
        f = e["form"]
        if e["path"] != _doc_rel(f) or e["id"] != "fcd_" + f or not _hex64(e["doc_digest"]):
            bad("checked_docs 条目 path/id/doc_digest 非法")
    facts = doc["facts"]
    if not isinstance(facts, dict):
        bad("facts 必须是对象")
    for key, fs in facts.items():
        if not FACT_KEY_RE.fullmatch(key) or not isinstance(fs, dict) or set(fs) != FACT_SUMMARY_KEYS:
            bad("facts 摘要条目非法")
        if not isinstance(fs["consistent"], bool) or not isinstance(fs["values"], dict) or set(fs["values"]) != set(FORMS):
            bad("facts 摘要必须含四形态 values 与 consistent")
        for v in fs["values"].values():
            if v is not None and not _valid_value(v):
                bad("facts 摘要值非法")
    issues = doc["issues"]
    if not isinstance(issues, list):
        bad("issues 必须是数组")
    for it in issues:
        if not isinstance(it, dict) or set(it) != ISSUE_KEYS:
            bad("issue 必须是 closed {id,fact,kind,forms,distinct_values}")
        if not isinstance(it["id"], str) or it["id"] != "csi_" + str(it["fact"]):
            bad("issue.id 必须是 csi_<fact>")
        if not isinstance(it["fact"], str) or not FACT_KEY_RE.fullmatch(it["fact"]):
            bad("issue.fact 非法")
        if it["kind"] not in ISSUE_KINDS:
            bad("issue.kind 必须是 value_mismatch|missing")
        forms_it = it["forms"]
        if not isinstance(forms_it, list) or [e.get("form") if isinstance(e, dict) else None for e in forms_it] != list(FORMS):
            bad("issue.forms 必须按 source/long/card/qa 列出四形态")
        for e in forms_it:
            if set(e) != ISSUE_FORM_KEYS:
                bad("issue.forms 条目必须 closed {form,path,pointer,value,digest}")
            f = e["form"]
            if e["path"] != _doc_rel(f) or e["pointer"] != "/facts/" + it["fact"] or not _hex64(e["digest"]):
                bad("issue.forms 条目 path/pointer/digest 非法")
            if e["value"] is not None and not _valid_value(e["value"]):
                bad("issue.forms 条目 value 必须是字符串或 null")
            if e["digest"] != _digest_value(e["value"]):
                bad("issue.forms 条目 digest 与 value 不符")
        dv = it["distinct_values"]
        if not isinstance(dv, list) or any(not isinstance(x, str) for x in dv) or dv != sorted(set(dv)):
            bad("issue.distinct_values 必须是升序去重字符串数组")
    if doc["consistent"] is not (len(issues) == 0):
        bad("consistent 必须等于 issues 为空")
    counts = doc["counts"]
    if not isinstance(counts, dict) or set(counts) != REPORT_COUNT_KEYS:
        bad("counts 必须 closed {docs,facts,issues,value_mismatch,missing}")
    for v in counts.values():
        if not _is_int(v) or v < 0:
            bad("counts 值必须是非负整数")
    if not _hex64(doc["report_digest"]):
        bad("report_digest 必须是 64 位小写十六进制")
    if digest({k: v for k, v in doc.items() if k != "report_digest"}) != doc["report_digest"]:
        bad("report_digest 复算不符（报告被改且未重签）")
    expect_id = "crs_" + digest({"checked_docs": cd, "issues": issues, "consistent": doc["consistent"]})[:16]
    if doc["id"] != expect_id:
        bad("报告 id 与 checked_docs/issues/consistent 派生不符")


def _validate_preview_artifact(doc: Any, rel: str = "$preview") -> None:
    def bad(msg: str):
        _tamper(rel + "：" + msg)

    if not isinstance(doc, dict):
        bad("顶层必须是 JSON 对象")
    missing = sorted(PREVIEW_KEYS - set(doc))
    extra = sorted(set(doc) - PREVIEW_KEYS)
    if missing:
        bad("缺字段 " + str(missing))
    if extra:
        bad("出现 closed 之外的字段 " + str(extra))
    if doc["schema"] != PREVIEW_SCHEMA:
        bad("schema 必须是 " + PREVIEW_SCHEMA)
    if not isinstance(doc["report_id"], str) or not REPORT_ID_RE.fullmatch(doc["report_id"]):
        bad("report_id 必须是 crs_<16 hex>")
    if not _hex64(doc["report_digest"]):
        bad("report_digest 必须是 64 位小写十六进制")
    if not isinstance(doc["issue_id"], str) or not doc["issue_id"].startswith("csi_"):
        bad("issue_id 必须是 csi_<fact>")
    if not isinstance(doc["fact"], str) or not FACT_KEY_RE.fullmatch(doc["fact"]):
        bad("fact 非法")
    if doc["issue_id"] != "csi_" + doc["fact"]:
        bad("issue_id 与 fact 不匹配")
    if doc["mode"] not in MODES:
        bad("mode 必须是 authority|manual")
    if doc["mode"] == "authority":
        if doc["authority_form"] not in FORMS or doc["manual"] is not None:
            bad("authority 预览必须有 authority_form 且 manual=null")
    elif doc["authority_form"] is not None or not isinstance(doc["manual"], dict):
        bad("manual 预览必须有 manual 映射且 authority_form=null")
    else:
        if set(doc["manual"]) != set(FORMS):
            bad("manual 预览必须含全部四种形态的新值")
        for f in FORMS:
            if not _valid_value(doc["manual"][f]):
                bad("manual/" + f + " 新值非法")
        if len(set(doc["manual"][f] for f in FORMS)) != 1:
            bad("manual 预览各形态新值不一致")
    base = doc["base"]
    if not isinstance(base, list) or [e.get("form") if isinstance(e, dict) else None for e in base] != list(FORMS):
        bad("base 必须按 source/long/card/qa 列出四形态")
    for e in base:
        if set(e) != BASE_KEYS or e["path"] != _doc_rel(e["form"]) or not _hex64(e["doc_digest"]):
            bad("base 条目必须 closed {form,path,doc_digest} 且 path/doc_digest 合法")
    changes = doc["changes"]
    if not isinstance(changes, list) or not (1 <= len(changes) <= MAX_CHANGES):
        bad("changes 必须是 1.." + str(MAX_CHANGES) + " 条")
    seen: list[str] = []
    for ch in changes:
        if not isinstance(ch, dict) or set(ch) != CHANGE_KEYS:
            bad("change 必须 closed {form,path,pointer,fact,old,new}")
        f = ch["form"]
        if f not in FORMS or f in seen:
            bad("change.form 非法或重复")
        seen.append(f)
        if ch["path"] != _doc_rel(f) or ch["fact"] != doc["fact"] or ch["pointer"] != "/facts/" + ch["fact"]:
            bad("change path/fact/pointer 不一致")
        if ch["old"] is not None and not _valid_value(ch["old"]):
            bad("change.old 非法")
        if not _valid_value(ch["new"]) or ch["old"] == ch["new"]:
            bad("change.new 非法或与 old 相同")
    if seen != [f for f in FORMS if f in seen]:
        bad("changes 必须按 source/long/card/qa 顺序")
    aff = doc["affected"]
    if not isinstance(aff, list) or any(not isinstance(a, dict) or set(a) != AFFECTED_KEYS for a in aff):
        bad("affected 必须是对齐 changes 的 {form,path,pointer} 数组")
    if [(a["form"], a["path"], a["pointer"]) for a in aff] != [(c["form"], c["path"], c["pointer"]) for c in changes]:
        bad("affected 必须与 changes 一一对应")
    if not isinstance(doc["diff"], str) or not doc["diff"]:
        bad("diff 必须是非空字符串")
    if not _hex64(doc["preview_digest"]):
        bad("preview_digest 必须是 64 位小写十六进制")
    if digest({k: v for k, v in doc.items() if k != "preview_digest"}) != doc["preview_digest"]:
        bad("preview_digest 复算不符（预览被改且未重签）")


def load_artifact_file(path: Any, kind: str) -> dict:
    """读用户保存的 report/preview JSON 产物并做 closed/digest 校验；坏文件→003，不存在→002。"""
    if not isinstance(path, (str, Path)) or str(path) == "":
        _err("NF-FCO-001", kind + " 文件路径不能为空", path="$." + kind)
    p = Path(path)
    if not p.exists() or not p.is_file():
        _err("NF-FCO-002", kind + " 文件不存在：" + str(path), path=str(path))
    try:
        obj = loads_strict(p.read_bytes())
    except Exception as exc:  # noqa: BLE001
        _tamper(str(path) + "：不是合法 JSON（重复键/浮点/坏语法）：" + str(exc)[:160])
    if kind == "report":
        _validate_report_artifact(obj, "$report")
    elif kind == "preview":
        _validate_preview_artifact(obj, "$preview")
    else:
        _err("NF-FCO-001", "未知产物类型：" + kind)
    return obj


def _verify_result(scope_kind: str, target: str | None, report: dict, receipts_list: list[dict],
                   artifact_digest: str | None, checks: list[str], verified: bool = True) -> dict:
    items = [{"kind": "doc", "id": f, "digest": next(d["doc_digest"] for d in report["checked_docs"] if d["form"] == f)}
             for f in FORMS]
    for r in receipts_list:
        items.append({"kind": "receipt", "id": r["id"], "digest": r["receipt_digest"]})
    res: dict[str, Any] = {
        "schema": VERIFY_SCHEMA, "verified": verified,
        "scope": {"kind": scope_kind, "target": target},
        "consistent": report["consistent"], "report_id": report["id"], "report_digest": report["report_digest"],
        "artifact_digest": artifact_digest,
        "counts": {"docs": len(FORMS), "facts": len(report["facts"]), "issues": len(report["issues"]),
                   "receipts": len(receipts_list)},
        "checks": checks, "items": items, "issue_ids": [i["id"] for i in report["issues"]],
    }
    res["verify_digest"] = digest(res)
    return res


def verify(root: Any, *, report_path: Any = None, preview_path: Any = None) -> dict:
    """只读 fail-closed：全量校验，或核验保存下来的 report/preview 产物。"""
    if report_path is not None and preview_path is not None:
        _err("NF-FCO-001", "verify 的 --report 与 --preview 不能同时给", path="$.target")
    rootp = Path(root)
    docs = _load_docs(rootp)
    live = _build_report(docs)
    rs = _load_receipts(rootp)
    if report_path is not None:
        art = load_artifact_file(report_path, "report")
        target = str(report_path)
        if art["report_digest"] != live["report_digest"]:
            then = {d["form"]: d["doc_digest"] for d in art["checked_docs"]}
            now = {d["form"]: d["doc_digest"] for d in live["checked_docs"]}
            if then != now:
                _err("NF-FCO-006", "报告已过期（stale）：报告后被检查的形态文档已变化，请重新 check", path=target)
            _tamper("报告摘要自洽但与当前文档重算不符（伪造/被改报告）")
        res = _verify_result("report", target, live, rs, art["report_digest"],
                             ["report-closed", "report-digest", "report-id", "report-matches-current-docs",
                              "current-docs-consistent"], verified=True)
        return res
    if preview_path is not None:
        art = load_artifact_file(preview_path, "preview")
        target = str(preview_path)
        now = {d["form"]: d["doc_digest"] for d in live["checked_docs"]}
        then = {b["form"]: b["doc_digest"] for b in art["base"]}
        if then != now:
            _err("NF-FCO-006", "预览已过期（stale）：预览后形态文档已变化，请重新 fix-preview", path=target)
        issue = _find_issue(live, art["issue_id"])
        if issue is None:
            _err("NF-FCO-006", "预览已过期（stale）：issue 已消除，请重新 check", path=target)
        try:
            livep = _make_preview(live, issue, art["mode"], art["authority_form"], art["manual"], docs)
        except AppError as exc:
            _tamper("预览参数自洽但与当前报告无法重算：" + (exc.message or ""))
        if livep["preview_digest"] != art["preview_digest"]:
            _tamper("预览摘要自洽但与当前文档重算不符（伪造/被改预览）")
        res = _verify_result("preview", target, live, rs, art["preview_digest"],
                             ["preview-closed", "preview-digest", "preview-base-current", "preview-recomputes"],
                             verified=True)
        return res
    checks = ["docs-closed", "docs-digests", "consistency", "receipts-closed", "receipts-digests",
              "receipts-unique-previews"]
    verified = bool(live["consistent"])
    res = _verify_result("all", None, live, rs, None, checks, verified=verified)
    if not verified:
        first = live["issues"][0]
        _err("NF-FCO-005", "一致性校验失败：仍有 issues=" + str(len(live["issues"])) + "；首项 " + first["id"]
             + " kind=" + first["kind"], result=res)
    return res
