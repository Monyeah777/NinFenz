"""V7-42 形态可访问性检查（form accessibility check）：nf-form-a11y/1。

对真实的多形态内容（long/card/qa）用同一套 a11y 规则集（wcag-forms-struct v1）检查：
  - 图片缺 alt / alt 为空（可修：title -> caption -> alt_hints -> 文件名主干）
  - 标题层级：多个 h1 / 跳级（首个标题非 h1 或较前一级增加超过 1）
  - 阅读顺序：reading_order 缺失 / 非法（未知、重复、未覆盖全部条目）/ 顺序异常（标题所属内容排在其标题之前）
  - 卡片 front/back、问答 question/answer 为空

命令语义（纯 Python CLI，未接 Rust op / MCP / Studio）：
  - check：只读评估，返回 nf-a11y-result/1；overall=pass 当且仅当三形态均无 issue；--out 只写报告文件。
  - fix-preview：只读生成 nf-a11y-fix-preview/1（changes/diff/preview_digest，unrepairable 不假装）；--out 只写预览文件。
  - fix-apply：写命令；须 --confirm --by 具名人类 --reason；只改 changes 指向的 alt 字段，
    写回源文档（重算 doc_digest）、复检报告与 receipt（保留 old/digests）。
  - show / verify：只读；tamper->NF-FAA-003、源变/过期->NF-FAA-006（零写）。

所有摘要都是本地 canonical sha256 链（无签名/外部锚点）；所有写出文件为 UTF-8 无 BOM + LF。
"""
from __future__ import annotations

import copy
import json
import os
import re
import tempfile
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path, PurePosixPath
from typing import Any

from .canonical import CanonicalError, JsonParseError, canonical_bytes, digest, loads_strict, sha256_hex
from .errors import AppError
from .paths import schema_dir

DOC_SCHEMA = "nf-a11y-doc/1"
RULESET_SCHEMA = "nf-a11y-ruleset/1"
RESULT_SCHEMA = "nf-a11y-result/1"
PREVIEW_SCHEMA = "nf-a11y-fix-preview/1"
RECEIPT_SCHEMA = "nf-a11y-receipt/1"
APPLY_SCHEMA = "nf-a11y-fix-apply-result/1"
SHOW_SCHEMA = "nf-a11y-show/1"
VERIFY_SCHEMA = "nf-a11y-verify/1"

STORE_DIR = "form-a11y"
FORMS = ("long", "card", "qa")
FORM_INDEX = {f: i for i, f in enumerate(FORMS)}
MAX_TEXT = 500
MAX_ITEMS = 64

DOC_FILE = "nf-a11y-doc.schema.json"
RULESET_FILE = "nf-a11y-ruleset.schema.json"
RESULT_FILE = "nf-a11y-result.schema.json"
PREVIEW_FILE = "nf-a11y-fix-preview.schema.json"
RECEIPT_FILE = "nf-a11y-receipt.schema.json"
APPLY_FILE = "nf-a11y-fix-apply-result.schema.json"
SHOW_FILE = "nf-a11y-show.schema.json"
VERIFY_FILE = "nf-a11y-verify.schema.json"
SCHEMA_FILES = (DOC_FILE, RULESET_FILE, RESULT_FILE, PREVIEW_FILE, RECEIPT_FILE, APPLY_FILE, SHOW_FILE, VERIFY_FILE)
SCHEMA_FOR = {
    "doc": DOC_FILE, "ruleset": RULESET_FILE, "result": RESULT_FILE, "preview": PREVIEW_FILE,
    "receipt": RECEIPT_FILE, "apply": APPLY_FILE, "show": SHOW_FILE, "verify": VERIFY_FILE,
}

AT_RE = re.compile(
    r"^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,3})?(?:Z|[+-][0-9]{2}:[0-9]{2})$"
)
WIN_ABS_RE = re.compile(r"^[A-Za-z]:/")
ALT_POINTER_RE = re.compile(r"^/items/(0|[1-9][0-9]*)(/image)?/alt$")
ALT_SOURCES = ("title", "caption", "alt_hints", "filename")
RESERVED_BY = {"ai", "agent", "bot", "auto", "system", "assistant", "anonymous", "none", "null", "-"}

VERIFY_CHECKS = [
    "artifact_closed", "artifact_digest", "artifact_id", "ruleset_digest", "docs_fresh",
    "result_recompute", "preview_recompute", "receipt_old_values", "receipt_recheck",
]


# --------------------------------------------------------------------------- ruleset
_RULES = [
    {
        "rule_id": "image_alt_missing", "severity": "error", "fixable": True,
        "title": "图片缺少替代文本",
        "why": "WCAG 2.2 1.1.1 非文本内容：图片必须提供等价的文本替代；PDF/UA 同样要求为图片提供替代描述。",
        "fix": "由 title -> caption -> alt_hints -> 文件名主干 生成候选 alt；经 fix-preview 预览、fix-apply 确认后只写入该图片的 alt 字段。",
    },
    {
        "rule_id": "image_alt_empty", "severity": "error", "fixable": True,
        "title": "图片 alt 为空或仅空白",
        "why": "WCAG 2.2 1.1.1 非文本内容：空的替代文本无法传达图片信息；装饰性图片需显式标记，本规则集要求内容图片有非空 alt。",
        "fix": "由 title -> caption -> alt_hints -> 文件名主干 生成候选 alt；经 fix-preview 预览、fix-apply 确认后只替换该图片的 alt 字段。",
    },
    {
        "rule_id": "heading_multiple_h1", "severity": "error", "fixable": False,
        "title": "同一文档出现多个一级标题",
        "why": "WCAG 2.2 1.3.1 信息与关系 / 2.4.6 标题和标签：每篇文档应有单一顶层标题，多个 h1 会破坏大纲语义。",
        "fix": "人工修订：保留一个 h1，把其余 h1 按语义改为合适的下级标题；自动改级会改变文档语义，本工具不自动修复。",
    },
    {
        "rule_id": "heading_level_skip", "severity": "error", "fixable": False,
        "title": "标题层级跳级",
        "why": "WCAG 2.2 1.3.1 信息与关系 / 2.4.6 标题和标签：标题层级应按顺序递进，首个标题为 h1，后续标题较前一个有标题的层级最多加 1。",
        "fix": "人工修订：按内容语义补齐中间层级或调整标题级别；自动改级会改变文档语义，本工具不自动修复。",
    },
    {
        "rule_id": "reading_order_missing", "severity": "error", "fixable": False,
        "title": "阅读顺序缺失",
        "why": "WCAG 2.2 1.3.2 有意义的顺序 / PDF/UA 阅读顺序：长文、卡片、问答都需要明确的阅读顺序，且应覆盖全部条目。",
        "fix": "人工修订：在文档顶层补充覆盖全部条目 id 的 reading_order 数组；顺序代表语义，本工具不自动编排。",
    },
    {
        "rule_id": "reading_order_invalid", "severity": "error", "fixable": False,
        "title": "阅读顺序非法",
        "why": "WCAG 2.2 1.3.2 有意义的顺序：reading_order 必须恰好是全部条目 id 的一次排列（无未知 id、无重复、无遗漏）。",
        "fix": "人工修订：把 reading_order 改为 items 中全部 id 的一次排列；本工具不自动编排语义顺序。",
    },
    {
        "rule_id": "reading_order_anomaly", "severity": "error", "fixable": False,
        "title": "阅读顺序与标题归属异常",
        "why": "WCAG 2.2 1.3.2 有意义的顺序：标题必须先于其所属内容被读到；reading_order 把标题所属内容排在标题之前会破坏阅读顺序。",
        "fix": "人工修订：把该内容条目移回其所属标题之后（或调整标题结构）；顺序修正涉及语义，本工具不自动修复。",
    },
    {
        "rule_id": "card_fields_missing", "severity": "error", "fixable": False,
        "title": "卡片 front/back 为空",
        "why": "WCAG 2.2 4.1.2 名称、角色、值：每张卡片都必须有非空的正面提示 front 与背面解释 back，空字段会让卡片不可理解。",
        "fix": "人工补全该卡片的 front/back 文本；内容需作者撰写，本工具不自动生成。",
    },
    {
        "rule_id": "qa_fields_missing", "severity": "error", "fixable": False,
        "title": "问答 question/answer 为空",
        "why": "WCAG 2.2 4.1.2 名称、角色、值 / 1.3.1 信息与关系：每条问答都必须有非空的问题 question 与答案 answer。",
        "fix": "人工补全该问答的 question/answer 文本；内容需作者撰写，本工具不自动生成。",
    },
]
_RULESET_BODY = {
    "schema": RULESET_SCHEMA,
    "id": "wcag-forms-struct",
    "version": 1,
    "title": "跨形态结构化可访问性规则集（long/card/qa 同一套）",
    "rules": _RULES,
}
RULESET = dict(_RULESET_BODY, ruleset_digest=digest(_RULESET_BODY))
RULESET_REF = {"id": RULESET["id"], "version": RULESET["version"], "digest": RULESET["ruleset_digest"]}
RULE_BY_ID = {r["rule_id"]: r for r in RULESET["rules"]}


# --------------------------------------------------------------------------- errors / small helpers
def _err(code: str, message: str, *, path: str | None = None, result: Any = None):
    raise AppError(code, message=message, path=path, result=result)


def _now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _norm_at(at: str | None) -> str:
    if at is None:
        return _now_iso()
    if not isinstance(at, str) or not AT_RE.fullmatch(at):
        _err("NF-FAA-001", f"--at 必须是 ISO8601（如 2026-12-19T12:00:00Z）：{at!r}")
    try:
        _at_dt(at)
    except ValueError:
        _err("NF-FAA-001", f"--at 不是真实存在的 ISO8601 时间：{at!r}")
    return at


def _at_dt(s: str) -> datetime:
    return datetime.fromisoformat(s[:-1] + "+00:00" if s.endswith("Z") else s)


def default_root() -> Path:
    env = (os.environ.get("NFSTUDIO_HOME") or "").strip()
    if env:
        return Path(env).expanduser().resolve()
    local = (os.environ.get("LOCALAPPDATA") or "").strip()
    if local:
        return (Path(local) / "NFStudio").resolve()
    xdg = (os.environ.get("XDG_DATA_HOME") or "").strip()
    if xdg:
        return (Path(xdg) / "nfstudio").resolve()
    return (Path.home() / ".local" / "share" / "nfstudio").resolve()


def _root(root: Path | str | None) -> Path:
    return Path(root).expanduser().resolve() if root else default_root()


@lru_cache(maxsize=None)
def _validator(file_name: str):
    from jsonschema import Draft202012Validator

    schema = json.loads((schema_dir() / "form_a11y" / file_name).read_text(encoding="utf-8"))
    Draft202012Validator.check_schema(schema)
    return Draft202012Validator(schema)


def _schema_errors(file_name: str, obj: Any) -> list[dict]:
    errs = sorted(_validator(file_name).iter_errors(obj), key=lambda e: [str(x) for x in e.absolute_path])
    out = []
    for e in errs:
        out.append({"path": "/".join(str(x) for x in e.absolute_path) or "$", "message": str(e.message)[:400]})
    return out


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


def _read_bytes(path: Path | str, what: str) -> bytes:
    p = Path(path)
    if not p.exists():
        _err("NF-FAA-002", f"{what}不存在：{p}")
    if not p.is_file():
        _err("NF-FAA-002", f"{what}不是普通文件：{p}")
    try:
        return p.read_bytes()
    except OSError as exc:
        _err("NF-FAA-002", f"{what}读取失败：{exc}")


def _display_path(p: Path, rootp: Path) -> str:
    try:
        return p.resolve().relative_to(rootp.resolve()).as_posix()
    except ValueError:
        return p.resolve().as_posix()


def _resolve_recorded(raw_path: Any, rootp: Path) -> tuple[Path | None, str | None]:
    if not isinstance(raw_path, str) or not raw_path:
        return None, f"记录路径非法：{raw_path!r}"
    if raw_path.startswith("/") or WIN_ABS_RE.match(raw_path):
        return Path(raw_path), None
    if "\\" in raw_path:
        return None, f"记录路径不允许反斜杠：{raw_path!r}"
    pp = PurePosixPath(raw_path)
    if pp.is_absolute() or ".." in pp.parts:
        return None, f"记录路径越界：{raw_path!r}"
    return rootp / Path(*pp.parts), None


def _write_artifact(out: Path | str, obj: Any) -> Path:
    p = Path(out).expanduser().resolve()
    if p.exists() and p.is_dir():
        _err("NF-FAA-002", f"--out 不是普通文件路径：{p}")
    _atomic_write(p, canonical_bytes(obj) + b"\n")
    return p


def _locate_artifact(ref: str, rootp: Path, subdirs: tuple[str, ...] = ("reports", "receipts", "previews")) -> Path:
    p = Path(ref).expanduser()
    if p.is_file():
        return p.resolve()
    if p.exists():
        _err("NF-FAA-002", f"产物不是普通文件：{p}")
    if not p.is_absolute():
        pp = PurePosixPath(ref.replace("\\", "/"))
        if ".." not in pp.parts:
            cand_rel = rootp / Path(*pp.parts)
            if cand_rel.is_file():
                return cand_rel.resolve()
    name = ref if ref.endswith(".json") else ref + ".json"
    for sub in subdirs:
        cand = rootp / STORE_DIR / sub / name
        if cand.is_file():
            return cand.resolve()
    _err("NF-FAA-002", f"找不到可访问性产物：{ref}（既不是文件，也不是 {rootp / STORE_DIR} 下的 id）")


# --------------------------------------------------------------------------- doc load / parse
def _parse_doc_lenient(raw: bytes) -> tuple[dict | None, tuple[str, str] | None]:
    """严格解析文档：返回 (doc, None) 或 (None, (kind, message))；kind in schema|digest。"""
    try:
        doc = loads_strict(raw)
    except (JsonParseError, CanonicalError, ValueError) as exc:
        return None, ("schema", f"JSON 不可解析：{exc}")
    errs = _schema_errors(DOC_FILE, doc)
    if errs:
        return None, ("schema", f"{errs[0]['path']} {errs[0]['message']}")
    ids = [it["id"] for it in doc["items"]]
    if len(set(ids)) != len(ids):
        return None, ("schema", "items 中 id 重复")
    if digest({k: v for k, v in doc.items() if k != "doc_digest"}) != doc["doc_digest"]:
        return None, ("digest", "doc_digest != digest(去 doc_digest)")
    return doc, None


def _load_docs(doc_paths, rootp: Path) -> list[dict]:
    paths = [Path(p).expanduser().resolve() for p in doc_paths]
    if len(paths) != len(FORMS):
        _err("NF-FAA-001", f"form-a11y 需要恰好 {len(FORMS)} 份形态文档（long/card/qa 各一份，同一套规则跨形态全查），实际 {len(paths)} 份")
    if len(set(paths)) != len(paths):
        _err("NF-FAA-001", "形态文档路径重复：long/card/qa 各需一份独立文档")
    entries: list[dict] = []
    for p in paths:
        raw = _read_bytes(p, "形态文档")
        doc, problem = _parse_doc_lenient(raw)
        if problem is not None:
            kind, msg = problem
            if kind == "digest":
                _err("NF-FAA-003", f"形态文档 {p} 的 doc_digest 与内容不符（被改动或损坏）：{msg}", path=str(p))
            _err("NF-FAA-001", f"形态文档不符合 {DOC_SCHEMA}：{p}：{msg}", path=str(p))
        entries.append({
            "form": doc["form"], "path": _display_path(p, rootp), "abs_path": p, "raw": raw, "doc": doc,
            "sha256": sha256_hex(raw), "doc_digest": doc["doc_digest"], "doc_id": doc["id"],
        })
    entries.sort(key=lambda e: FORM_INDEX[e["form"]])
    if [e["form"] for e in entries] != list(FORMS):
        _err("NF-FAA-001", f"形态文档须覆盖 long/card/qa 各且仅一份；实际 forms={[e['form'] for e in entries]}")
    return entries


# --------------------------------------------------------------------------- issue generation
def _issue_fix(rule: dict, fix: dict | None) -> dict:
    if rule["fixable"]:
        if fix and fix.get("suggested_alt"):
            return {"repairable": True, "suggested_alt": fix["suggested_alt"], "from": fix["from"]}
        return {"repairable": False, "reason": (fix or {}).get("reason") or "未找到可用替代文本来源（title/caption/alt_hints/文件名主干均为空）"}
    return {"repairable": False, "reason": rule["fix"]}


def _make_issue(rule_id: str, entry: dict, pointer: str, message: str, *, alt_fix: dict | None = None) -> dict:
    rule = RULE_BY_ID[rule_id]
    doc = entry["doc"]
    iid = "aai_" + digest({"rule_id": rule_id, "form": doc["form"], "doc_id": doc["id"], "pointer": pointer})[:16]
    return {
        "id": iid, "rule_id": rule_id, "severity": rule["severity"], "form": doc["form"], "doc_id": doc["id"],
        "path": entry["path"], "pointer": pointer, "message": message, "why": rule["why"],
        "fix": _issue_fix(rule, alt_fix),
    }


def _suggest_alt(item: dict, image: dict, doc: dict) -> tuple[str | None, str | None]:
    for field in ("title", "caption"):
        v = image.get(field)
        if isinstance(v, str) and v.strip():
            return v.strip()[:200], field
    hints = doc.get("alt_hints") or {}
    hint = hints.get(item["id"])
    if isinstance(hint, str) and hint.strip():
        return hint.strip()[:200], "alt_hints"
    src = image.get("src")
    if isinstance(src, str) and src.strip():
        stem = PurePosixPath(src.replace("\\", "/")).stem
        norm = " ".join(stem.replace("_", " ").replace("-", " ").split())
        if norm:
            return norm[:200], "filename"
    return None, None


def _items_in_reading_order(doc: dict) -> list[dict]:
    items = doc["items"]
    ro = doc.get("reading_order")
    ids = [it["id"] for it in items]
    if isinstance(ro, list) and len(ro) == len(ids) and len(set(ro)) == len(ro) and set(ro) == set(ids):
        by_id = {it["id"]: it for it in items}
        return [by_id[rid] for rid in ro]
    return items


def _collect_issues(entry: dict) -> list[dict]:
    doc = entry["doc"]
    items = doc["items"]
    issues: list[dict] = []
    idx_by_id = {it["id"]: i for i, it in enumerate(items)}

    # 1) images: alt missing / empty (top-level image items + embedded card/qa image)
    for i, item in enumerate(items):
        if item["type"] == "image":
            image = item
            base = f"/items/{i}"
        elif item["type"] in ("card", "qa") and isinstance(item.get("image"), dict):
            image = item["image"]
            base = f"/items/{i}/image"
        else:
            continue
        suggested, source = _suggest_alt(item, image, doc)
        alt_fix = {"suggested_alt": suggested, "from": source} if suggested else None
        if "alt" not in image:
            issues.append(_make_issue(
                "image_alt_missing", entry, base + "/alt",
                f"图片 {item['id']} 缺少 alt 替代文本（src={image['src']}）", alt_fix=alt_fix,
            ))
        elif not image["alt"].strip():
            issues.append(_make_issue(
                "image_alt_empty", entry, base + "/alt",
                f"图片 {item['id']} 的 alt 为空或仅空白（src={image['src']}）", alt_fix=alt_fix,
            ))

    # 2) card / qa required text fields (empty or whitespace)
    for i, item in enumerate(items):
        if item["type"] == "card":
            for field in ("front", "back"):
                if not item[field].strip():
                    issues.append(_make_issue(
                        "card_fields_missing", entry, f"/items/{i}/{field}",
                        f"卡片 {item['id']} 的 {field} 为空",
                    ))
        elif item["type"] == "qa":
            for field in ("question", "answer"):
                if not item[field].strip():
                    issues.append(_make_issue(
                        "qa_fields_missing", entry, f"/items/{i}/{field}",
                        f"问答 {item['id']} 的 {field} 为空",
                    ))

    # 3) headings: multiple h1 / level skip (in reading order when valid, else DOM order)
    seen_h1 = 0
    prev_level: int | None = None
    prev_id: str | None = None
    for item in _items_in_reading_order(doc):
        if item["type"] != "heading":
            continue
        level = item["level"]
        i = idx_by_id[item["id"]]
        if prev_level is None:
            if level != 1:
                issues.append(_make_issue(
                    "heading_level_skip", entry, f"/items/{i}/level",
                    f"首个标题 {item['id']} 为 h{level}，标题层级应从 h1 开始",
                ))
        elif level > prev_level + 1:
            issues.append(_make_issue(
                "heading_level_skip", entry, f"/items/{i}/level",
                f"标题 {item['id']} 由 {prev_id} 的 h{prev_level} 跳到 h{level}（层级不得跳级）",
            ))
        if level == 1:
            seen_h1 += 1
            if seen_h1 > 1:
                issues.append(_make_issue(
                    "heading_multiple_h1", entry, f"/items/{i}/level",
                    f"标题 {item['id']} 是本文档第 {seen_h1} 个 h1（同一文档只允许一个一级标题）",
                ))
        prev_level = level
        prev_id = item["id"]

    # 4) reading order
    ro = doc.get("reading_order")
    ids = [it["id"] for it in items]
    id_set = set(ids)
    if not isinstance(ro, list) or len(ro) == 0:
        issues.append(_make_issue(
            "reading_order_missing", entry, "/reading_order",
            "缺少 reading_order：无法确定该形态的阅读顺序（应为覆盖全部条目 id 的序列）",
        ))
    else:
        seen: set[str] = set()
        valid = True
        for k, rid in enumerate(ro):
            if rid not in id_set:
                issues.append(_make_issue(
                    "reading_order_invalid", entry, f"/reading_order/{k}",
                    f"reading_order[{k}] 引用了不存在的条目 id {rid!r}",
                ))
                valid = False
            elif rid in seen:
                issues.append(_make_issue(
                    "reading_order_invalid", entry, f"/reading_order/{k}",
                    f"reading_order[{k}] 重复引用条目 id {rid!r}",
                ))
                valid = False
            seen.add(rid)
        missing = [rid for rid in ids if rid not in seen]
        if missing:
            issues.append(_make_issue(
                "reading_order_invalid", entry, "/reading_order",
                "reading_order 未覆盖全部条目：缺少 " + ", ".join(missing),
            ))
            valid = False
        if valid and len(ro) == len(ids):
            pos = {rid: k for k, rid in enumerate(ro)}
            owner: str | None = None
            for item in items:
                if item["type"] == "heading":
                    owner = item["id"]
                    continue
                if owner is None:
                    continue
                if pos[item["id"]] < pos[owner]:
                    issues.append(_make_issue(
                        "reading_order_anomaly", entry, f"/reading_order/{pos[item['id']]}",
                        f"reading_order 把条目 {item['id']}（属于标题 {owner} 的内容）排在标题之前（位置 {pos[item['id']]} < {pos[owner]}）",
                    ))
    return issues


def _ptr_sort(pointer: str) -> tuple:
    parts = pointer.split("/")[1:]
    return tuple((0, int(p)) if p.isdigit() else (1, p) for p in parts)


def _doc_ref(e: dict) -> dict:
    return {"form": e["form"], "path": e["path"], "sha256": e["sha256"], "doc_digest": e["doc_digest"], "doc_id": e["doc"]["id"]}


def _evaluate(entries: list[dict], at_s: str) -> dict:
    issues: list[dict] = []
    for entry in sorted(entries, key=lambda e: FORM_INDEX[e["form"]]):
        issues.extend(_collect_issues(entry))
    issues.sort(key=lambda x: (FORM_INDEX[x["form"]], _ptr_sort(x["pointer"]), x["rule_id"]))
    per_form: dict[str, dict] = {}
    for f in FORMS:
        fi = [i for i in issues if i["form"] == f]
        e = sum(1 for i in fi if i["severity"] == "error")
        w = sum(1 for i in fi if i["severity"] == "warn")
        per_form[f] = {"pass": e == 0 and w == 0, "errors": e, "warns": w}
    errors = sum(1 for i in issues if i["severity"] == "error")
    warns = sum(1 for i in issues if i["severity"] == "warn")
    counts = {
        "issues": len(issues), "errors": errors, "warns": warns,
        "forms_checked": len(FORMS), "forms_passed": sum(1 for f in FORMS if per_form[f]["pass"]),
    }
    overall = "pass" if errors == 0 and warns == 0 else "fail"
    report: dict[str, Any] = {
        "schema": RESULT_SCHEMA, "at": at_s, "ruleset": dict(RULESET_REF),
        "docs": [_doc_ref(e) for e in sorted(entries, key=lambda e: FORM_INDEX[e["form"]])],
        "issues": issues, "per_form": per_form, "counts": counts, "overall": overall,
    }
    report["id"] = "aar_" + digest({k: v for k, v in report.items() if k not in ("id", "result_digest")})[:16]
    report["result_digest"] = digest(report)
    return report


# --------------------------------------------------------------------------- preview
def _alt_state(doc: dict, pointer: Any) -> tuple[bool, Any, dict]:
    m = ALT_POINTER_RE.fullmatch(pointer) if isinstance(pointer, str) else None
    if not m:
        raise ValueError(f"不是可修复的 alt 指针：{pointer!r}")
    i = int(m.group(1))
    items = doc.get("items") or []
    if i >= len(items):
        raise ValueError(f"条目索引越界：{pointer}")
    item = items[i]
    if m.group(2):
        if item.get("type") not in ("card", "qa") or not isinstance(item.get("image"), dict):
            raise ValueError(f"嵌入图片不存在：{pointer}")
        container = item["image"]
    else:
        if item.get("type") != "image":
            raise ValueError(f"不是 image 条目：{pointer}")
        container = item
    return ("alt" in container), container.get("alt"), container


def _set_alt(doc: dict, pointer: str, value: str) -> None:
    _, _, container = _alt_state(doc, pointer)
    container["alt"] = value


def _delete_alt(doc: dict, pointer: str) -> None:
    _, _, container = _alt_state(doc, pointer)
    container.pop("alt", None)


def _diff_for(changes: list[dict]) -> str:
    lines: list[str] = []
    for c in changes:
        lines.append(f"--- a/{c['path']}#{c['pointer']}")
        lines.append(f"+++ b/{c['path']}#{c['pointer']}")
        lines.append("- alt: " + ("(missing)" if c["old"] is None else json.dumps(c["old"], ensure_ascii=False)))
        lines.append("+ alt: " + json.dumps(c["new"], ensure_ascii=False))
    return ("\n".join(lines) + "\n") if lines else ""


def _preview_from(entries: list[dict], result: dict, at_s: str, expires_at: str | None) -> dict:
    by_form = {e["form"]: e for e in entries}
    changes: list[dict] = []
    unrepairable: list[dict] = []
    for iss in result["issues"]:
        fx = iss.get("fix") or {}
        if fx.get("repairable"):
            entry = by_form[iss["form"]]
            present, value, _ = _alt_state(entry["doc"], iss["pointer"])
            changes.append({
                "issue_id": iss["id"], "rule_id": iss["rule_id"], "form": iss["form"], "path": iss["path"],
                "pointer": iss["pointer"], "old": value if present else None, "new": fx["suggested_alt"],
            })
        else:
            unrepairable.append({
                "issue_id": iss["id"], "rule_id": iss["rule_id"], "form": iss["form"], "path": iss["path"],
                "pointer": iss["pointer"], "reason": fx.get("reason") or "不可自动修复",
            })
    pv: dict[str, Any] = {
        "schema": PREVIEW_SCHEMA, "at": at_s, "ruleset": dict(RULESET_REF),
        "result": {"id": result["id"], "result_digest": result["result_digest"], "at": result["at"]},
        "docs": [_doc_ref(e) for e in sorted(entries, key=lambda e: FORM_INDEX[e["form"]])],
        "changes": changes, "unrepairable": unrepairable,
        "counts": {"changes": len(changes), "unrepairable": len(unrepairable)}, "diff": _diff_for(changes),
    }
    if expires_at is not None:
        pv["expires_at"] = expires_at
    pv["id"] = "aap_" + digest({k: v for k, v in pv.items() if k not in ("id", "preview_digest")})[:16]
    pv["preview_digest"] = digest(pv)
    return pv


# --------------------------------------------------------------------------- integrity / inspect
def _add(lst: list[dict], code: str, message: str, path: str | None = None) -> None:
    item: dict[str, Any] = {"code": code, "message": message[:MAX_TEXT]}
    if path is not None:
        item["path"] = path
    lst.append(item)


def _result_integrity(r: dict) -> list[dict]:
    out: list[dict] = []

    def add(code: str, message: str, path: str | None = None) -> None:
        _add(out, code, message, path)

    if r["ruleset"] != RULESET_REF:
        add("ruleset_mismatch", f"ruleset 不是当前 {RULESET['id']} v{RULESET['version']}（digest 不符）")
    body = {k: v for k, v in r.items() if k not in ("id", "result_digest")}
    if r["id"] != "aar_" + digest(body)[:16]:
        add("result_id_mismatch", f"报告 id={r['id']} 与内容派生 id 不符")
    body2 = {k: v for k, v in r.items() if k != "result_digest"}
    if r["result_digest"] != digest(body2):
        add("result_digest_mismatch", "result_digest 不复算（报告被改动或损坏）")
    if [d["form"] for d in r["docs"]] != list(FORMS):
        add("docs_forms_invalid", "docs 必须按 long/card/qa 顺序各一份")
    doc_by_form = {d["form"]: d for d in r["docs"]}
    seen_ids: set[str] = set()
    for i, iss in enumerate(r["issues"]):
        ptr = f"/issues/{i}"
        rule = RULE_BY_ID.get(iss["rule_id"])
        if rule is None:
            add("issue_rule_unknown", f"未知规则 {iss['rule_id']!r}", ptr)
            continue
        if iss["severity"] != rule["severity"]:
            add("issue_severity_mismatch", f"issue severity={iss['severity']!r} 与规则 {rule['severity']!r} 不符", ptr)
        exp_id = "aai_" + digest({"rule_id": iss["rule_id"], "form": iss["form"], "doc_id": iss["doc_id"], "pointer": iss["pointer"]})[:16]
        if iss["id"] != exp_id:
            add("issue_id_mismatch", f"issue id={iss['id']} 与 rule/form/doc/pointer 派生不符", ptr)
        if iss["id"] in seen_ids:
            add("issue_id_duplicate", f"issue id 重复：{iss['id']}", ptr)
        seen_ids.add(iss["id"])
        if iss["why"] != rule["why"]:
            add("issue_why_mismatch", f"issue {iss['rule_id']} 的 why 与规则集不一致", ptr)
        fx = iss["fix"]
        if bool(fx.get("repairable")) != bool(rule["fixable"]):
            add("issue_fix_repairable_mismatch", f"issue fix.repairable 与规则 fixable 不符", ptr)
        elif fx.get("repairable"):
            if not fx.get("suggested_alt") or fx.get("from") not in ALT_SOURCES:
                add("issue_fix_candidate_invalid", "可修 issue 必须带 suggested_alt 与合法 from", ptr)
        else:
            if not fx.get("reason"):
                add("issue_fix_reason_missing", "不可修 issue 必须带 reason", ptr)
        de = doc_by_form.get(iss["form"])
        if de is None or iss["path"] != de["path"] or iss["doc_id"] != de["doc_id"]:
            add("issue_locator_mismatch", "issue 的 form/path/doc_id 与报告 docs 不一致", ptr)
    pf: dict[str, dict] = {}
    for f in FORMS:
        fi = [i for i in r["issues"] if i["form"] == f]
        e = sum(1 for i in fi if i["severity"] == "error")
        w = sum(1 for i in fi if i["severity"] == "warn")
        pf[f] = {"pass": e == 0 and w == 0, "errors": e, "warns": w}
    if r["per_form"] != pf:
        add("per_form_mismatch", "per_form 与 issues 按形态重算不一致")
    cnt = {
        "issues": len(r["issues"]),
        "errors": sum(1 for i in r["issues"] if i["severity"] == "error"),
        "warns": sum(1 for i in r["issues"] if i["severity"] == "warn"),
        "forms_checked": len(FORMS),
        "forms_passed": sum(1 for f in FORMS if pf[f]["pass"]),
    }
    if r["counts"] != cnt:
        add("counts_mismatch", f"counts 应为 {cnt}，实际 {r['counts']}")
    exp_overall = "pass" if all(pf[f]["pass"] for f in FORMS) else "fail"
    if r["overall"] != exp_overall:
        add("overall_mismatch", f"overall 应为 {exp_overall}（与 per_form 一致性派生），实际 {r['overall']}")
    return out


def _doc_freshness(recorded: list[dict], rootp: Path, *, require_doc_id: bool) -> tuple[dict, list[dict], list[dict]]:
    entries: dict[str, dict] = {}
    stale: list[dict] = []
    tamper: list[dict] = []
    for d in recorded:
        rp, perr = _resolve_recorded(d.get("path"), rootp)
        if perr is not None or rp is None:
            _add(tamper, "doc_path_invalid", perr or "记录路径非法", str(d.get("path")))
            continue
        if not rp.is_file():
            _add(stale, "doc_missing", f"源文档不存在：{d.get('path')}", d.get("path"))
            continue
        try:
            raw = rp.read_bytes()
        except OSError as exc:
            _add(stale, "doc_unreadable", f"源文档不可读：{exc}", d.get("path"))
            continue
        actual_sha = sha256_hex(raw)
        if actual_sha != d.get("sha256"):
            _add(stale, "doc_changed", f"源文档字节已变：记录摘要 {d.get('sha256')} != 当前 {actual_sha}", d.get("path"))
            continue
        doc, problem = _parse_doc_lenient(raw)
        if problem is not None:
            _add(tamper, "doc_invalid", f"源文档摘要一致但不再自洽：{problem[1]}", d.get("path"))
            continue
        if doc["doc_digest"] != d.get("doc_digest") or doc["form"] != d.get("form"):
            _add(tamper, "doc_record_mismatch", "记录中的 doc_digest/form 与源文档不符", d.get("path"))
            continue
        if ("doc_id" in d) and (require_doc_id or "doc_id" in d) and d["doc_id"] != doc["id"]:
            _add(tamper, "doc_record_mismatch", "记录中的 doc_id 与源文档不符", d.get("path"))
            continue
        entries[doc["form"]] = {
            "form": doc["form"], "path": d["path"], "abs_path": rp, "raw": raw, "doc": doc,
            "sha256": actual_sha, "doc_digest": doc["doc_digest"], "doc_id": doc["id"],
        }
    return entries, stale, tamper


def _ordered_entries(entries: dict) -> list[dict] | None:
    if len(entries) != len(FORMS) or any(f not in entries for f in FORMS):
        return None
    return [entries[f] for f in FORMS]


def _inspect_report_path(rpath: Path, rootp: Path) -> dict:
    raw = _read_bytes(rpath, "可访问性报告")
    tamper: list[dict] = []
    stale: list[dict] = []
    try:
        obj = loads_strict(raw)
    except (JsonParseError, CanonicalError, ValueError) as exc:
        _add(tamper, "report_unreadable", f"报告 JSON 不可解析：{exc}")
        return {"report": None, "tamper": tamper, "stale": stale, "entries": {}}
    errs = _schema_errors(RESULT_FILE, obj)
    if errs:
        _add(tamper, "report_schema_invalid", f"报告不符合 {RESULT_SCHEMA}：{errs[0]['path']} {errs[0]['message']}")
        return {"report": obj if isinstance(obj, dict) else None, "tamper": tamper, "stale": stale, "entries": {}}
    tamper.extend(_result_integrity(obj))
    if tamper:
        return {"report": obj, "tamper": tamper, "stale": stale, "entries": {}}
    entries, stale2, tamper2 = _doc_freshness(obj["docs"], rootp, require_doc_id=True)
    stale.extend(stale2)
    tamper.extend(tamper2)
    ordered = _ordered_entries(entries) if not stale and not tamper else None
    if ordered is not None:
        expected = _evaluate(ordered, obj["at"])
        if expected != obj:
            _add(tamper, "report_result_mismatch", "报告 issues/per_form/overall/docs 与按当前文档重算的结果不一致")
    return {"report": obj, "tamper": tamper, "stale": stale, "entries": entries}


def _preview_integrity(pv: dict) -> list[dict]:
    out: list[dict] = []

    def add(code: str, message: str, path: str | None = None) -> None:
        _add(out, code, message, path)

    if pv["ruleset"] != RULESET_REF:
        add("ruleset_mismatch", "preview.ruleset 不是当前规则集（digest 不符）")
    body = {k: v for k, v in pv.items() if k not in ("id", "preview_digest")}
    if pv["id"] != "aap_" + digest(body)[:16]:
        add("preview_id_mismatch", f"preview id={pv['id']} 与内容派生 id 不符")
    body2 = {k: v for k, v in pv.items() if k != "preview_digest"}
    if pv["preview_digest"] != digest(body2):
        add("preview_digest_mismatch", "preview_digest 不复算（预览被改动或损坏）")
    if [d["form"] for d in pv["docs"]] != list(FORMS):
        add("preview_docs_forms_invalid", "preview.docs 必须按 long/card/qa 顺序各一份")
    if pv["counts"] != {"changes": len(pv["changes"]), "unrepairable": len(pv["unrepairable"])}:
        add("preview_counts_mismatch", "preview.counts 与 changes/unrepairable 长度不符")
    if pv.get("expires_at") is not None and _at_dt(pv["expires_at"]) <= _at_dt(pv["at"]):
        add("preview_expiry_invalid", "preview.expires_at 必须晚于 preview.at")
    doc_by_form = {d["form"]: d for d in pv["docs"]}
    seen: set[tuple] = set()
    for i, c in enumerate(pv["changes"]):
        ptr = f"/changes/{i}"
        rule = RULE_BY_ID.get(c["rule_id"])
        de = doc_by_form.get(c["form"])
        if rule is None or not rule["fixable"]:
            add("preview_change_rule_invalid", f"changes[{i}].rule_id 不是可自动修复规则", ptr)
        if not ALT_POINTER_RE.fullmatch(c["pointer"]):
            add("preview_change_pointer_invalid", f"changes[{i}].pointer 不是可修复的 alt 指针：{c['pointer']!r}", ptr)
        if not c["new"].strip():
            add("preview_change_new_empty", f"changes[{i}].new 为空", ptr)
        key = (c["form"], c["pointer"])
        if key in seen:
            add("preview_change_duplicate", f"changes[{i}] 重复指向 {c['form']} {c['pointer']}", ptr)
        seen.add(key)
        if de is None or c["path"] != de["path"]:
            add("preview_change_locator_mismatch", f"changes[{i}] 的 form/path 与 preview.docs 不一致", ptr)
            continue
        exp = "aai_" + digest({"rule_id": c["rule_id"], "form": c["form"], "doc_id": de["doc_id"], "pointer": c["pointer"]})[:16]
        if c["issue_id"] != exp:
            add("preview_change_issue_id_mismatch", f"changes[{i}].issue_id 与 rule/form/doc/pointer 派生不符", ptr)
    for i, u in enumerate(pv["unrepairable"]):
        ptr = f"/unrepairable/{i}"
        rule = RULE_BY_ID.get(u["rule_id"])
        de = doc_by_form.get(u["form"])
        if rule is None:
            add("preview_unrepairable_rule_unknown", f"unrepairable[{i}].rule_id 未知：{u['rule_id']!r}", ptr)
        if not u["reason"].strip():
            add("preview_unrepairable_reason_missing", f"unrepairable[{i}].reason 为空", ptr)
        if de is None or u["path"] != de["path"]:
            add("preview_unrepairable_locator_mismatch", f"unrepairable[{i}] 的 form/path 与 preview.docs 不一致", ptr)
            continue
        exp = "aai_" + digest({"rule_id": u["rule_id"], "form": u["form"], "doc_id": de["doc_id"], "pointer": u["pointer"]})[:16]
        if u["issue_id"] != exp:
            add("preview_unrepairable_issue_id_mismatch", f"unrepairable[{i}].issue_id 与 rule/form/doc/pointer 派生不符", ptr)
    if pv["diff"] != _diff_for(pv["changes"]):
        add("preview_diff_mismatch", "preview.diff 与 changes 重算的 diff 不一致")
    return out


def _inspect_preview_path(ppath: Path, rootp: Path) -> dict:
    raw = _read_bytes(ppath, "修复预览")
    tamper: list[dict] = []
    stale: list[dict] = []
    try:
        obj = loads_strict(raw)
    except (JsonParseError, CanonicalError, ValueError) as exc:
        _add(tamper, "preview_unreadable", f"预览 JSON 不可解析：{exc}")
        return {"preview": None, "tamper": tamper, "stale": stale, "entries": {}}
    errs = _schema_errors(PREVIEW_FILE, obj)
    if errs:
        _add(tamper, "preview_schema_invalid", f"预览不符合 {PREVIEW_SCHEMA}：{errs[0]['path']} {errs[0]['message']}")
        return {"preview": obj if isinstance(obj, dict) else None, "tamper": tamper, "stale": stale, "entries": {}}
    tamper.extend(_preview_integrity(obj))
    if tamper:
        return {"preview": obj, "tamper": tamper, "stale": stale, "entries": {}}
    entries, stale2, tamper2 = _doc_freshness(obj["docs"], rootp, require_doc_id=True)
    stale.extend(stale2)
    tamper.extend(tamper2)
    ordered = _ordered_entries(entries) if not stale and not tamper else None
    if ordered is not None:
        expected_result = _evaluate(ordered, obj["result"]["at"])
        if (expected_result["id"] != obj["result"]["id"]
                or expected_result["result_digest"] != obj["result"]["result_digest"]):
            _add(tamper, "preview_result_mismatch", "preview.result 与按当前文档重算的结果 id/digest 不符")
        else:
            expected = _preview_from(ordered, expected_result, obj["at"], obj.get("expires_at"))
            if expected != obj:
                _add(tamper, "preview_mismatch", "preview 的 changes/diff/unrepairable 与按当前文档重算不一致")
    return {"preview": obj, "tamper": tamper, "stale": stale, "entries": entries}


def _receipt_integrity(r: dict) -> list[dict]:
    out: list[dict] = []

    def add(code: str, message: str, path: str | None = None) -> None:
        _add(out, code, message, path)

    if r["ruleset"] != RULESET_REF:
        add("ruleset_mismatch", "receipt.ruleset 不是当前规则集（digest 不符）")
    body = {k: v for k, v in r.items() if k not in ("id", "receipt_digest")}
    if r["id"] != "aac_" + digest(body)[:16]:
        add("receipt_id_mismatch", f"receipt id={r['id']} 与内容派生 id 不符")
    body2 = {k: v for k, v in r.items() if k != "receipt_digest"}
    if r["receipt_digest"] != digest(body2):
        add("receipt_digest_mismatch", "receipt_digest 不复算（回执被改动或损坏）")
    if not r["by"].strip() or r["by"].strip().lower() in RESERVED_BY:
        add("receipt_by_invalid", "receipt.by 必须是非占位的具名人类批准人")
    if not r["reason"].strip():
        add("receipt_reason_invalid", "receipt.reason 不能为空")
    if not r["changes"]:
        add("receipt_changes_empty", "receipt.changes 不能为空")
    if [x["form"] for x in r["docs_before"]] != list(FORMS) or [x["form"] for x in r["docs_after"]] != list(FORMS):
        add("receipt_docs_forms_invalid", "docs_before/docs_after 必须按 long/card/qa 顺序各一份")
    if r["recheck"].get("at") != r["at"]:
        add("receipt_recheck_at_mismatch", "receipt.recheck.at 必须等于 receipt.at")
    rerrs = _schema_errors(RESULT_FILE, r["recheck"])
    if rerrs:
        add("receipt_recheck_schema_invalid", f"receipt.recheck 不符合 {RESULT_SCHEMA}：{rerrs[0]['path']} {rerrs[0]['message']}")
    else:
        out.extend(_result_integrity(r["recheck"]))
    aft_by_form = {d["form"]: d for d in r["docs_after"]}
    seen: set[tuple] = set()
    for i, c in enumerate(r["changes"]):
        ptr = f"/changes/{i}"
        rule = RULE_BY_ID.get(c["rule_id"])
        if rule is None or not rule["fixable"]:
            add("receipt_change_rule_invalid", f"changes[{i}].rule_id 不是可自动修复规则", ptr)
        if not ALT_POINTER_RE.fullmatch(c["pointer"]):
            add("receipt_change_pointer_invalid", f"changes[{i}].pointer 不是可修复的 alt 指针", ptr)
        if not c["new"].strip():
            add("receipt_change_new_empty", f"changes[{i}].new 为空", ptr)
        key = (c["form"], c["pointer"])
        if key in seen:
            add("receipt_change_duplicate", f"changes[{i}] 重复指向 {c['form']} {c['pointer']}", ptr)
        seen.add(key)
        de = aft_by_form.get(c["form"])
        if de is None or c["path"] != de["path"]:
            add("receipt_change_locator_mismatch", f"changes[{i}] 的 form/path 与 docs_after 不一致", ptr)
    recheck_ids = {i["id"] for i in r["recheck"].get("issues", []) if isinstance(i, dict) and "id" in i}
    want_resolved = [c["issue_id"] for c in r["changes"] if c["issue_id"] not in recheck_ids]
    if r["resolved_issue_ids"] != want_resolved:
        add("receipt_resolved_mismatch", "resolved_issue_ids 与 changes/recheck 不一致")
    return out


def _inspect_receipt_path(rcpath: Path, rootp: Path) -> dict:
    raw = _read_bytes(rcpath, "可访问性修复回执")
    tamper: list[dict] = []
    stale: list[dict] = []
    try:
        obj = loads_strict(raw)
    except (JsonParseError, CanonicalError, ValueError) as exc:
        _add(tamper, "receipt_unreadable", f"回执 JSON 不可解析：{exc}")
        return {"receipt": None, "tamper": tamper, "stale": stale, "entries": {}}
    errs = _schema_errors(RECEIPT_FILE, obj)
    if errs:
        _add(tamper, "receipt_schema_invalid", f"回执不符合 {RECEIPT_SCHEMA}：{errs[0]['path']} {errs[0]['message']}")
        return {"receipt": obj if isinstance(obj, dict) else None, "tamper": tamper, "stale": stale, "entries": {}}
    tamper.extend(_receipt_integrity(obj))
    if tamper:
        return {"receipt": obj, "tamper": tamper, "stale": stale, "entries": {}}
    entries, stale2, tamper2 = _doc_freshness(obj["docs_after"], rootp, require_doc_id=False)
    stale.extend(stale2)
    tamper.extend(tamper2)
    if tamper or stale or len(entries) != len(FORMS):
        return {"receipt": obj, "tamper": tamper, "stale": stale, "entries": entries}
    after_entries = entries
    rec = obj["recheck"]
    exp_docs = [_doc_ref(after_entries[f]) for f in FORMS]
    if rec["docs"] != exp_docs:
        _add(tamper, "receipt_docs_mismatch", "receipt.recheck.docs 与 docs_after/当前文档不一致")
        return {"receipt": obj, "tamper": tamper, "stale": stale, "entries": entries}
    expected_recheck = _evaluate([after_entries[f] for f in FORMS], rec["at"])
    if expected_recheck != rec:
        _add(tamper, "receipt_recheck_mismatch", "receipt.recheck 与按当前文档重算的结果不一致")
        return {"receipt": obj, "tamper": tamper, "stale": stale, "entries": entries}
    before_docs = {f: copy.deepcopy(after_entries[f]["doc"]) for f in FORMS}
    try:
        for c in obj["changes"]:
            if c["old"] is None:
                _delete_alt(before_docs[c["form"]], c["pointer"])
            else:
                _set_alt(before_docs[c["form"]], c["pointer"], c["old"])
    except ValueError as exc:
        _add(tamper, "receipt_old_values_mismatch", f"无法按 receipt.changes 回退旧值：{exc}")
        return {"receipt": obj, "tamper": tamper, "stale": stale, "entries": entries}
    before_entries: dict[str, dict] = {}
    for f in FORMS:
        doc = before_docs[f]
        doc["doc_digest"] = digest({k: v for k, v in doc.items() if k != "doc_digest"})
        raw_b = canonical_bytes(doc) + b"\n"
        db = obj["docs_before"][FORM_INDEX[f]]
        be = {
            "form": f, "path": db["path"], "raw": raw_b, "doc": doc, "sha256": sha256_hex(raw_b),
            "doc_digest": doc["doc_digest"], "doc_id": doc["id"],
        }
        before_entries[f] = be
        # 回退后的文档按 canonical+LF 重序列化，字节不必等于原文件（原文件可能是任意等价 JSON 排版）；
        # 语义摘要 doc_digest 必须等于 docs_before.doc_digest，且下方重算的修复前结果必须等于 receipt.result。
        if db["path"] != after_entries[f]["path"] or be["doc_digest"] != db["doc_digest"]:
            _add(tamper, "receipt_old_values_mismatch",
                 f"{f}: 由当前文档回退 changes 旧值后的 doc_digest 与 docs_before 不符（旧值或 receipt 被改动）", db["path"])
    if tamper:
        return {"receipt": obj, "tamper": tamper, "stale": stale, "entries": entries}
    exp_before = _evaluate([before_entries[f] for f in FORMS], obj["result"]["at"])
    if exp_before["issues"] != obj["before_issues"]:
        _add(tamper, "receipt_before_mismatch", "由当前文档回退旧值重算的修复前 issues 与 receipt.before_issues 不符（旧值或 receipt 被改动）")
        return {"receipt": obj, "tamper": tamper, "stale": stale, "entries": entries}
    before_issue_by_id = {i["id"]: i for i in exp_before["issues"]}
    after_ids = {i["id"] for i in rec["issues"]}
    for c in obj["changes"]:
        bi = before_issue_by_id.get(c["issue_id"])
        if (bi is None or bi["rule_id"] != c["rule_id"] or bi["pointer"] != c["pointer"]
                or bi["form"] != c["form"]):
            _add(tamper, "receipt_changes_mismatch", f"change {c['issue_id']} 不对应修复前 issues 中的可修复违规")
            break
        if bi["fix"].get("suggested_alt") != c["new"]:
            _add(tamper, "receipt_changes_mismatch", f"change {c['issue_id']} 的 new 不是规则给出的候选 alt")
            break
        if c["issue_id"] in after_ids:
            _add(tamper, "receipt_changes_mismatch", f"change {c['issue_id']} 在复检中仍存在（receipt 不诚实）")
            break
    return {"receipt": obj, "tamper": tamper, "stale": stale, "entries": after_entries}


# --------------------------------------------------------------------------- check / preview / apply
def check(doc_paths, root: Path | str | None = None, *, at: str | None = None, out: Path | str | None = None) -> dict:
    rootp = _root(root)
    at_s = _norm_at(at)
    entries = _load_docs(doc_paths, rootp)
    report = _evaluate(entries, at_s)
    if out is not None:
        _write_artifact(out, report)
    return report


def fix_preview(doc_paths, root: Path | str | None = None, *, at: str | None = None,
                expires_at: str | None = None, report: Path | str | None = None,
                out: Path | str | None = None) -> dict:
    rootp = _root(root)
    at_s = _norm_at(at)
    entries = _load_docs(doc_paths, rootp)
    exp: str | None = None
    if expires_at is not None:
        exp = _norm_at(expires_at)
        if _at_dt(exp) <= _at_dt(at_s):
            _err("NF-FAA-001", f"--expires-at 必须晚于 --at（{exp} <= {at_s}）")
    if report is not None:
        rpath = _locate_artifact(str(report), rootp, subdirs=("reports",))
        insp = _inspect_report_path(rpath, rootp)
        if insp["tamper"]:
            _err("NF-FAA-003", "fix-preview 拒绝：报告被篡改/损坏：" + insp["tamper"][0]["message"])
        if insp["stale"]:
            _err("NF-FAA-006", "fix-preview 拒绝：报告 stale（源文档已变化），零写：" + insp["stale"][0]["message"])
        rep = insp["report"]
        cur_docs = [_doc_ref(e) for e in sorted(entries, key=lambda e: FORM_INDEX[e["form"]])]
        if rep["docs"] != cur_docs:
            _err("NF-FAA-006", "fix-preview 拒绝：--report 不是针对当前三份文档生成的（报告 stale），零写")
        result = rep
    else:
        result = _evaluate(entries, at_s)
    pv = _preview_from(entries, result, at_s, exp)
    if out is not None:
        _write_artifact(out, pv)
    return pv


def apply_fix(preview_ref: Path | str, root: Path | str | None = None, *, confirm: bool = False,
              by: str | None = None, reason: str | None = None, at: str | None = None) -> dict:
    if not confirm:
        _err("NF-FAA-004", "fix-apply 是写命令：必须显式 --confirm；零写")
    by_s = by.strip() if isinstance(by, str) else ""
    if not by_s:
        _err("NF-FAA-004", "fix-apply 须 --by 具名人类批准人（非空）；零写")
    if by_s.lower() in RESERVED_BY:
        _err("NF-FAA-004", f"fix-apply 的 --by 必须是具名人类，不接受占位名 {by_s!r}；零写")
    if len(by_s) > 80:
        _err("NF-FAA-004", "fix-apply 的 --by 过长（最多 80 字符）；零写")
    reason_s = reason.strip() if isinstance(reason, str) else ""
    if not reason_s:
        _err("NF-FAA-004", "fix-apply 须 --reason 说明修复理由（非空）；零写")
    if len(reason_s) > 500:
        _err("NF-FAA-004", "fix-apply 的 --reason 过长（最多 500 字符）；零写")
    at_s = _norm_at(at)
    rootp = _root(root)
    ppath = _locate_artifact(str(preview_ref), rootp, subdirs=("previews",))
    insp = _inspect_preview_path(ppath, rootp)
    if insp["tamper"]:
        _err("NF-FAA-003", "fix-apply 拒绝：preview 被篡改/损坏：" + insp["tamper"][0]["message"])
    if insp["stale"]:
        _err("NF-FAA-006", "fix-apply 拒绝：源文档已变化，preview stale（零写）：" + insp["stale"][0]["message"])
    pv = insp["preview"]
    if pv.get("expires_at") is not None and _at_dt(at_s) > _at_dt(pv["expires_at"]):
        _err("NF-FAA-006", "fix-apply 拒绝：preview 已过期（at 晚于 expires_at），零写")
    changes = pv["changes"]
    if not changes:
        _err("NF-FAA-005", "preview 没有可应用的修复候选（changes 为空；unrepairable 项不自动修改），零写")
    entries = insp["entries"]

    new_docs = {f: copy.deepcopy(entries[f]["doc"]) for f in FORMS}
    changed_forms: set[str] = set()
    pv_doc_by_form = {d["form"]: d for d in pv["docs"]}
    for c in changes:
        f = c["form"]
        de = pv_doc_by_form.get(f)
        if de is None or c["path"] != de["path"]:
            _err("NF-FAA-003", "preview change 的 form/path 不在 preview.docs 中")
        present, cur, _ = _alt_state(new_docs[f], c["pointer"])
        expected_old = cur if present else None
        if c["old"] != expected_old or (c["old"] is None and present):
            _err("NF-FAA-003", f"preview change 的 old 与当前文档 {f} {c['pointer']} 不符")
        if not isinstance(c["new"], str) or not c["new"].strip():
            _err("NF-FAA-003", f"preview change 的 new 为空：{f} {c['pointer']}")
        _set_alt(new_docs[f], c["pointer"], c["new"])
        changed_forms.add(f)

    # 防御性校验：应用后相对原文档只允许 changes 指向的 alt 字段与 doc_digest 变化
    for f in changed_forms:
        old_doc = copy.deepcopy(entries[f]["doc"])
        for c in [x for x in changes if x["form"] == f]:
            _set_alt(old_doc, c["pointer"], c["new"])
        old_doc["doc_digest"] = digest({k: v for k, v in old_doc.items() if k != "doc_digest"})
        new_docs[f]["doc_digest"] = digest({k: v for k, v in new_docs[f].items() if k != "doc_digest"})
        if old_doc != new_docs[f]:
            _err("NF-FAA-003", "内部校验失败：应用变更后出现目标字段之外的差异（零写）")

    new_entries: dict[str, dict] = {}
    for f in FORMS:
        e = entries[f]
        doc = new_docs[f]
        raw = canonical_bytes(doc) + b"\n"
        new_entries[f] = {
            "form": f, "path": e["path"], "abs_path": e["abs_path"], "raw": raw, "doc": doc,
            "sha256": sha256_hex(raw), "doc_digest": doc["doc_digest"], "doc_id": doc["id"],
        }
    recheck = _evaluate([new_entries[f] for f in FORMS], at_s)
    recheck_ids = {i["id"] for i in recheck["issues"]}
    resolved = [c["issue_id"] for c in changes if c["issue_id"] not in recheck_ids]
    before_result = _evaluate([entries[f] for f in FORMS], pv["result"]["at"])

    for f in FORMS:
        if f in changed_forms:
            _atomic_write(entries[f]["abs_path"], new_entries[f]["raw"])
    recheck_path = rootp / STORE_DIR / "reports" / (recheck["id"] + ".json")
    _atomic_write(recheck_path, canonical_bytes(recheck) + b"\n")

    docs_before = [{"form": f, "path": entries[f]["path"], "sha256": entries[f]["sha256"],
                    "doc_digest": entries[f]["doc_digest"]} for f in FORMS]
    docs_after = [{"form": f, "path": new_entries[f]["path"], "sha256": new_entries[f]["sha256"],
                   "doc_digest": new_entries[f]["doc_digest"]} for f in FORMS]
    receipt: dict[str, Any] = {
        "schema": RECEIPT_SCHEMA, "action": "fix_apply", "at": at_s, "by": by_s, "reason": reason_s,
        "ruleset": dict(RULESET_REF),
        "preview": {"id": pv["id"], "preview_digest": pv["preview_digest"]},
        "result": {"id": pv["result"]["id"], "result_digest": pv["result"]["result_digest"], "at": pv["result"]["at"]},
        "changes": copy.deepcopy(changes), "docs_before": docs_before, "docs_after": docs_after,
        "recheck": recheck, "before_issues": before_result["issues"], "resolved_issue_ids": resolved,
    }
    receipt["id"] = "aac_" + digest({k: v for k, v in receipt.items() if k not in ("id", "receipt_digest")})[:16]
    receipt["receipt_digest"] = digest(receipt)
    receipt_path = rootp / STORE_DIR / "receipts" / (receipt["id"] + ".json")
    _atomic_write(receipt_path, canonical_bytes(receipt) + b"\n")

    res: dict[str, Any] = {
        "schema": APPLY_SCHEMA, "action": "fix_apply", "changed": True, "at": at_s,
        "receipt_path": _display_path(receipt_path, rootp), "receipt": receipt, "recheck": recheck,
        "resolved_issue_ids": resolved, "remaining_issues": recheck["issues"],
        "all_applied_resolved": len(resolved) == len(changes), "overall": recheck["overall"],
    }
    res["apply_digest"] = digest(res)
    return res


# --------------------------------------------------------------------------- show / verify
def show(report_ref: str, root: Path | str | None = None) -> dict:
    rootp = _root(root)
    rpath = _locate_artifact(str(report_ref), rootp, subdirs=("reports",))
    insp = _inspect_report_path(rpath, rootp)
    if insp["tamper"]:
        _err("NF-FAA-003", "show 拒绝：报告被篡改/损坏：" + insp["tamper"][0]["message"])
    r = insp["report"]
    stale = insp["stale"]
    state = "stale" if stale else "current"
    doc: dict[str, Any] = {
        "schema": SHOW_SCHEMA, "report_path": _display_path(rpath, rootp), "state": state,
        "overall": r["overall"], "per_form": copy.deepcopy(r["per_form"]), "counts": copy.deepcopy(r["counts"]),
        "issues": copy.deepcopy(r["issues"]), "problems": list(stale), "report": r,
    }
    doc["show_digest"] = digest(doc)
    if stale:
        raise AppError("NF-FAA-006", message="show：报告 stale（源文档已变化或缺失，旧报告不可继续信任）：" + stale[0]["message"], result=doc)
    return doc


def _verify_artifact_path(p: Path, rootp: Path) -> dict:
    display = _display_path(p, rootp)
    tamper: list[dict] = []
    stale: list[dict] = []
    kind: str = "unknown"
    aid: str | None = None
    overall: str | None = None
    try:
        raw = p.read_bytes()
    except OSError as exc:
        item = {"artifact": "unknown", "path": display, "id": None, "valid": False, "stale": False,
                "issues": [{"code": "artifact_unreadable", "message": f"产物不可读：{exc}"}]}
        return item
    try:
        obj = loads_strict(raw)
    except (JsonParseError, CanonicalError, ValueError) as exc:
        obj = None
        _add(tamper, "artifact_unreadable", f"产物 JSON 不可解析：{exc}")
    if isinstance(obj, dict) and obj.get("schema") == RESULT_SCHEMA:
        kind = "report"
        insp = _inspect_report_path(p, rootp)
        tamper = insp["tamper"]
        stale = insp["stale"]
        r = insp["report"]
        if isinstance(r, dict):
            aid = r.get("id") if isinstance(r.get("id"), str) else None
            overall = r.get("overall") if r.get("overall") in ("pass", "fail") else None
    elif isinstance(obj, dict) and obj.get("schema") == PREVIEW_SCHEMA:
        kind = "preview"
        insp = _inspect_preview_path(p, rootp)
        tamper = insp["tamper"]
        stale = insp["stale"]
        pv = insp["preview"]
        if isinstance(pv, dict):
            aid = pv.get("id") if isinstance(pv.get("id"), str) else None
    elif isinstance(obj, dict) and obj.get("schema") == RECEIPT_SCHEMA:
        kind = "receipt"
        insp = _inspect_receipt_path(p, rootp)
        tamper = insp["tamper"]
        stale = insp["stale"]
        rc = insp["receipt"]
        if isinstance(rc, dict):
            aid = rc.get("id") if isinstance(rc.get("id"), str) else None
            rec = rc.get("recheck")
            if isinstance(rec, dict) and rec.get("overall") in ("pass", "fail"):
                overall = rec["overall"]
    elif obj is not None:
        _add(tamper, "artifact_schema_unknown", "不是 nf-a11y-result/1 / nf-a11y-fix-preview/1 / nf-a11y-receipt/1 产物")
    issues = tamper + stale
    item: dict[str, Any] = {
        "artifact": kind, "path": display, "id": aid, "valid": not tamper and not stale,
        "stale": bool(stale), "issues": [dict(x) for x in issues],
    }
    if overall is not None:
        item["overall"] = overall
    return item


def verify(artifact_ref: str | None = None, root: Path | str | None = None) -> dict:
    rootp = _root(root)
    items: list[dict] = []
    if artifact_ref is not None:
        p = _locate_artifact(str(artifact_ref), rootp)
        item = _verify_artifact_path(p, rootp)
        items.append(item)
        scope: dict[str, Any] = {"kind": "artifact", "artifact": item["artifact"], "target": item["path"]}
    else:
        seen: set[str] = set()
        for sub in ("reports", "receipts", "previews"):
            d = rootp / STORE_DIR / sub
            if d.is_dir():
                for f in sorted(d.glob("*.json")):
                    if f.is_file() and str(f.resolve()) not in seen:
                        seen.add(str(f.resolve()))
                        items.append(_verify_artifact_path(f, rootp))
        scope = {"kind": "root", "artifact": "root", "target": None}
    invalid_n = sum(1 for it in items if not it["valid"] and not it["stale"])
    stale_n = sum(1 for it in items if not it["valid"] and it["stale"])
    valid_n = sum(1 for it in items if it["valid"])
    counts = {"artifacts": len(items), "valid": valid_n, "invalid": invalid_n, "stale": stale_n}
    verified = invalid_n == 0 and stale_n == 0
    report: dict[str, Any] = {
        "schema": VERIFY_SCHEMA, "verified": verified, "scope": scope, "counts": counts,
        "checks": list(VERIFY_CHECKS), "items": items,
    }
    report["verify_digest"] = digest(report)
    if not verified:
        if invalid_n > 0:
            raise AppError("NF-FAA-003", message="verify 失败：产物被篡改/损坏（详见 result.items）", result=report)
        raise AppError("NF-FAA-006", message="verify 失败：有产物 stale（源文档已变化或缺失，详见 result.items）", result=report)
    return report
