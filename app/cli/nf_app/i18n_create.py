"""V7-38 i18n asset-create：从草稿创建多语言源 / 术语表 / 翻译记忆（复用 i18n 既有校验与原子写）。"""
from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

from . import i18n as i18n
from .errors import AppError

ASSET_CREATE_SCHEMA = "nf-i18n-asset-create-result/1"
ASSET_CREATE_FILE = "nf-i18n-asset-create-result.schema.json"


def _draft(file: Any) -> Any:
    if file is None:
        i18n._err("NF-I18N-001", "create 需要 JSON 草稿文件路径（或 - 读 stdin）", path="$.file")
    d = i18n._read_input_json(file)
    if not isinstance(d, dict):
        i18n._err("NF-I18N-001", "草稿非法：顶层必须是 JSON 对象", path="$.file")
    return d


def _validate_as_input(fn, doc: dict, what: str, **kw) -> None:
    try:
        fn(doc, "<create>", **kw)
    except AppError as exc:
        if exc.code == "NF-I18N-003":
            i18n._err("NF-I18N-001", what + "草稿非法：" + (exc.message or "")[:700], path="$.file")
        raise


def _write_asset(root: Any, rel: str, doc: dict, canonical_digest_field: str) -> tuple[Path, bool, bytes]:
    rootp = Path(root)
    path = rootp / rel
    data = i18n._canonical_file_bytes(doc)
    if path.is_symlink():
        i18n._tamper(rel + " 不能是符号链接")
    if path.exists():
        try:
            same = path.is_file() and path.read_bytes() == data
        except OSError as exc:
            i18n._err("NF-I18N-002", "目标已存在但不可读：" + rel + "（" + str(exc)[:120] + "）", path=rel)
        if not same:
            i18n._err("NF-I18N-007", "文件已存在且内容不同，create 不覆盖：" + rel + "（请人工核对或换一个 id/locale）", path=rel)
        return path, True, data
    i18n._atomic_write(path, data)
    return path, False, data


def _result(action: str, kind: str, doc: dict, rel: str, idem: bool, items: int, digest: str, ident: Any, locale: Any) -> dict:
    res: dict[str, Any] = {"schema": ASSET_CREATE_SCHEMA, "action": action, "kind": kind,
                           "id": ident, "locale": locale, "path": rel, "written": not idem,
                           "idempotent": idem, "items": items, "digest": digest}
    res["result_digest"] = i18n._dg(res)
    return res


def create_source(root: Any, file: Any, *, confirm: bool = False) -> dict:
    if not confirm:
        i18n._err("NF-I18N-004", "source-create 会写 i18n-sources/<isrc_id>.json，须显式 --confirm（缺省零写）", path="$.confirm")
    draft = _draft(file)
    extra = sorted(set(draft) - i18n.SOURCE_KEYS)
    if extra:
        i18n._err("NF-I18N-001", "多语言源草稿多出未允许字段 " + str(extra) + "（closed）", path="$.file")
    missing = sorted((i18n.SOURCE_KEYS - {"source_digest"}) - set(draft))
    if missing:
        i18n._err("NF-I18N-001", "多语言源草稿缺字段 " + str(missing), path="$.file")
    doc = copy.deepcopy(draft)
    if "source_digest" in doc:
        want = i18n._source_digest(doc)
        if doc["source_digest"] != want:
            i18n._err("NF-I18N-001", "source_digest 与草稿内容复算不一致（期望 " + want + "）", path="$.source_digest")
    else:
        doc["source_digest"] = i18n._source_digest(doc)
    _validate_as_input(i18n._validate_source_doc, doc, "多语言源")
    rel = i18n.SOURCES_DIR + "/" + doc["id"] + ".json"
    _p, idem, _data = _write_asset(root, rel, doc, "source_digest")
    return _result("source-create", "source", doc, rel, idem, len(doc["segments"]), doc["source_digest"], doc["id"], doc["source_locale"])


def create_termbase(root: Any, file: Any, *, confirm: bool = False) -> dict:
    if not confirm:
        i18n._err("NF-I18N-004", "termbase-create 会写 i18n-terms/<locale>.json，须显式 --confirm（缺省零写）", path="$.confirm")
    draft = _draft(file)
    extra = sorted(set(draft) - i18n.TERMBASE_KEYS)
    if extra:
        i18n._err("NF-I18N-001", "术语表草稿多出未允许字段 " + str(extra) + "（closed）", path="$.file")
    missing = sorted((i18n.TERMBASE_KEYS - {"termbase_digest"}) - set(draft))
    if missing:
        i18n._err("NF-I18N-001", "术语表草稿缺字段 " + str(missing), path="$.file")
    doc = copy.deepcopy(draft)
    if "termbase_digest" in doc:
        want = i18n._termbase_digest(doc)
        if doc["termbase_digest"] != want:
            i18n._err("NF-I18N-001", "termbase_digest 与草稿内容复算不一致（期望 " + want + "）", path="$.termbase_digest")
    else:
        doc["termbase_digest"] = i18n._termbase_digest(doc)
    _validate_as_input(i18n._validate_termbase_doc, doc, "术语表")
    rel = i18n.TERMS_DIR + "/" + doc["locale"] + ".json"
    _p, idem, _data = _write_asset(root, rel, doc, "termbase_digest")
    return _result("termbase-create", "termbase", doc, rel, idem, len(doc["terms"]), doc["termbase_digest"], None, doc["locale"])


def create_tm(root: Any, file: Any, *, confirm: bool = False) -> dict:
    if not confirm:
        i18n._err("NF-I18N-004", "tm-create 会写 i18n-tm/<locale>.json，须显式 --confirm（缺省零写）", path="$.confirm")
    draft = _draft(file)
    extra = sorted(set(draft) - i18n.TM_KEYS)
    if extra:
        i18n._err("NF-I18N-001", "翻译记忆草稿多出未允许字段 " + str(extra) + "（closed）", path="$.file")
    missing = sorted((i18n.TM_KEYS - {"tm_digest"}) - set(draft))
    if missing:
        i18n._err("NF-I18N-001", "翻译记忆草稿缺字段 " + str(missing), path="$.file")
    doc = copy.deepcopy(draft)
    if "tm_digest" in doc:
        want = i18n._tm_digest(doc)
        if doc["tm_digest"] != want:
            i18n._err("NF-I18N-001", "tm_digest 与草稿内容复算不一致（期望 " + want + "）", path="$.tm_digest")
    else:
        doc["tm_digest"] = i18n._tm_digest(doc)
    _validate_as_input(i18n._validate_tm_doc, doc, "翻译记忆")
    rel = i18n.TM_DIR + "/" + doc["locale"] + ".json"
    _p, idem, _data = _write_asset(root, rel, doc, "tm_digest")
    return _result("tm-create", "tm", doc, rel, idem, len(doc["entries"]), doc["tm_digest"], None, doc["locale"])
