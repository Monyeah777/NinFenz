"""V7-36 multiform source-create / item-create：从 nf-multiform-source/1 / nf-multiform-item/1 草稿创建源与形态项。

复用 multiform 的形状校验与原子写；写 multiform-sources/<src>.json 或 multiform-items/<it>.json；须 --confirm；
item_digest 可省略由本命令按内容计算，给出则须复算一致；坏草稿→NF-MFM-001 零写；已有相同字节→idempotent；
已有不同内容→NF-MFM-001 零写不覆盖。
"""
from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

from . import multiform as mf
from .canonical import loads_strict, sha256_hex

SOURCE_CREATE_SCHEMA = "nf-multiform-source-create-result/1"
ITEM_CREATE_SCHEMA = "nf-multiform-item-create-result/1"


def _read_draft(file: Any, what: str) -> Any:
    if file == "-":
        raw = sys.stdin.buffer.read()
    else:
        try:
            raw = Path(str(file)).read_bytes()
        except OSError as exc:
            mf._err("NF-MFM-001", "无法读取" + what + "草稿：" + str(file) + "（" + str(exc)[:120] + "）", path="$.file")
    try:
        return loads_strict(raw)
    except Exception as exc:  # noqa: BLE001
        mf._err("NF-MFM-001", what + "草稿不是合法 UTF-8 JSON（禁 BOM/重复键/浮点）：" + str(exc)[:140], path="$.file")


def _write_new_exact(path: Path, rel: str, data: bytes) -> bool:
    """写入规范化字节；返回 idempotent（已存在且字节完全一致）。已有不同内容→001 零写。"""
    if path.is_symlink():
        mf._tamper("目标路径是符号链接：" + rel)
    if path.exists():
        try:
            same = path.is_file() and path.read_bytes() == data
        except OSError as exc:
            mf._err("NF-MFM-002", "目标已存在但不可读：" + rel + "（" + str(exc)[:120] + "）", path=rel)
        if not same:
            mf._err("NF-MFM-001", rel + " 已存在且内容不同；create 不覆盖既有文件（请换一个 id）", path=rel)
        return True
    mf._atomic_write(path, data)
    return False


def create_source(root: Any, file: Any, *, confirm: bool = False) -> dict:
    """写（须 --confirm）：校验 nf-multiform-source/1 草稿并写 multiform-sources/<id>.json。"""
    if not confirm:
        mf._err("NF-MFM-004", "source-create 会写 multiform-sources/<src_id>.json，须显式 --confirm（缺省零写）", path="$.confirm")
    draft = _read_draft(file, "多形源")
    if not isinstance(draft, dict):
        mf._err("NF-MFM-001", "多形源草稿非法：顶层必须是 JSON 对象", path="$.file")
    mf._validate_source_shape(draft, "draft")
    rootp = Path(root)
    rel = mf.SOURCES_DIR + "/" + draft["id"] + ".json"
    data = mf._canonical_file_bytes(draft)
    idem = _write_new_exact(rootp / rel, rel, data)
    res: dict[str, Any] = {
        "schema": SOURCE_CREATE_SCHEMA, "action": "source-create", "source_id": draft["id"],
        "idempotent": idem, "paragraphs": len(draft["paragraphs"]), "path": rel,
        "raw_digest": sha256_hex(data),
    }
    res["result_digest"] = mf._dg(res)
    return res


def create_item(root: Any, file: Any, *, confirm: bool = False) -> dict:
    """写（须 --confirm）：校验 nf-multiform-item/1 草稿并写 multiform-items/<id>.json（缺 item_digest 时计算）。"""
    if not confirm:
        mf._err("NF-MFM-004", "item-create 会写 multiform-items/<it_id>.json，须显式 --confirm（缺省零写）", path="$.confirm")
    draft = _read_draft(file, "形态项")
    if not isinstance(draft, dict):
        mf._err("NF-MFM-001", "形态项草稿非法：顶层必须是 JSON 对象", path="$.file")
    form = draft.get("form")
    if form not in mf.FORMS:
        mf._err("NF-MFM-001", "形态项草稿非法：form 必须是 long|card|qa，实际 " + repr(form), path="$.form")
    expected = mf.QA_KEYS if form == "qa" else mf.LONG_KEYS
    extra = sorted(set(draft) - expected)
    if extra:
        mf._err("NF-MFM-001", "形态项草稿非法：多出未允许字段 " + str(extra) + "（closed，form=" + form + "）", path="$.file")
    missing = sorted((expected - {"item_digest"}) - set(draft))
    if missing:
        mf._err("NF-MFM-001", "形态项草稿非法：缺字段 " + str(missing), path="$.file")
    doc = dict(draft)
    want = mf._dg(mf._item_core(doc))
    if "item_digest" in doc and doc["item_digest"] != want:
        mf._err("NF-MFM-001", "item_digest 与草稿内容复算不一致（期望 " + want + "）", path="$.item_digest")
    doc["item_digest"] = want
    mf._validate_item_shape(doc, "draft")
    rootp = Path(root)
    rel = mf.ITEMS_DIR + "/" + doc["id"] + ".json"
    data = mf._canonical_file_bytes(doc)
    idem = _write_new_exact(rootp / rel, rel, data)
    res: dict[str, Any] = {
        "schema": ITEM_CREATE_SCHEMA, "action": "item-create", "item_id": doc["id"], "form": form,
        "idempotent": idem, "item_digest": doc["item_digest"], "path": rel,
    }
    res["result_digest"] = mf._dg(res)
    return res
