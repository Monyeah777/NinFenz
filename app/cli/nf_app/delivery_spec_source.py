"""V7-37 delivery-spec source-create：从 nf-delivery-source/1 草稿创建交付源（复用 delivery_spec 的校验/原子写）。

写入 root/delivery-sources/<dsrc_id>.json；须 --confirm；草稿可省略 source_digest（由本命令按内容计算），
给出 source_digest 时必须复算一致；坏草稿→NF-DSP-001 零写；已存在→NF-DSP-007 零写（不覆盖）。
"""
from __future__ import annotations

import copy
import sys
from pathlib import Path
from typing import Any

from . import delivery_spec as dsp
from .canonical import loads_strict
from .errors import AppError

SOURCE_CREATE_SCHEMA = "nf-delivery-source-create-result/1"
SOURCE_CREATE_FILE = "nf-delivery-source-create-result.schema.json"


def _read_source_draft(file: Any) -> Any:
    if file == "-":
        raw = sys.stdin.buffer.read()
    else:
        try:
            raw = Path(str(file)).read_bytes()
        except OSError as exc:
            dsp._err("NF-DSP-001", "无法读取交付源草稿：" + str(file) + "（" + str(exc)[:120] + "）", path="$.file")
    try:
        return loads_strict(raw)
    except Exception as exc:  # noqa: BLE001
        dsp._err("NF-DSP-001", "交付源草稿不是合法 UTF-8 JSON（禁 BOM/重复键/浮点）：" + str(exc)[:140], path="$.file")


def create_source(root: Any, file: Any, *, confirm: bool = False) -> dict:
    """写（须 --confirm）：校验 nf-delivery-source/1 草稿并写 delivery-sources/<id>.json（不覆盖已有源）。"""
    if not confirm:
        dsp._err("NF-DSP-004", "source-create 会写 delivery-sources/<dsrc_id>.json，须显式 --confirm（缺省零写）", path="$.confirm")
    draft = _read_source_draft(file)
    if not isinstance(draft, dict):
        dsp._err("NF-DSP-001", "交付源草稿非法：顶层必须是 JSON 对象", path="$.file")
    extra = sorted(set(draft) - dsp.SOURCE_KEYS)
    if extra:
        dsp._err("NF-DSP-001", "交付源草稿非法：多出未允许字段 " + str(extra) + "（closed）", path="$.file")
    required = dsp.SOURCE_KEYS - {"source_digest"}
    missing = sorted(required - set(draft))
    if missing:
        dsp._err("NF-DSP-001", "交付源草稿非法：缺字段 " + str(missing), path="$.file")
    doc = copy.deepcopy(draft)
    if "source_digest" not in doc:
        doc["source_digest"] = dsp._dg({k: v for k, v in doc.items() if k != "source_digest"})
    try:
        dsp._validate_source_doc(doc, "draft", None)
    except AppError as exc:
        if exc.code == "NF-DSP-003":
            dsp._err("NF-DSP-001", "交付源草稿非法：" + (exc.message or "")[:600], path="$.file")
        raise
    rootp = Path(root)
    rel = dsp.SOURCES_DIR + "/" + doc["id"] + ".json"
    path = rootp / rel
    if path.is_symlink():
        dsp._tamper("目标交付源路径是符号链接：" + rel)
    if path.exists():
        dsp._err("NF-DSP-007", "交付源已存在，create 不覆盖：" + rel + "（请换一个 id，或修改后重算 source_digest 另存）", path=rel)
    dsp._atomic_write(path, dsp._canonical_file_bytes(doc))
    res: dict[str, Any] = {
        "schema": SOURCE_CREATE_SCHEMA,
        "action": "create",
        "source": doc,
        "id": doc["id"],
        "title": doc["title"],
        "fields_count": len(doc["fields"]),
        "source_digest": doc["source_digest"],
        "path": rel,
    }
    res["result_digest"] = dsp._dg(res)
    return res
