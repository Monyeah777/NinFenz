"""V7-03 数据驱动批量生产单（nf-order-batch/1）纯 Python 引擎。

一张 CSV/JSON 表（一行数据 = 一行）声明 column→template slot mapping；plan 只读预检；run 逐行调用
V7-01 production_template.instantiate_template 生成独立 nf-production-order/1 draft，一行失败只记该行
error(cdoe/path) 且零订单，其余行继续；retry --row N 只重试指定失败行（新 attempt，其他行状态/订单不变）；
show/list/export 提供 row→order_id/order_path/order_digest 回链与 JSON/CSV 汇总导出；batch_digest 自校验，
template/source 摘要变化 fail-closed。纯 Python CLI，不改模板/源表/订单既有语义，不新增 Rust op/MCP。
"""
from __future__ import annotations

import copy
import csv
import datetime
import hashlib
import io
import json
import math
import os
import re
import secrets
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

from . import production_template as pt
from .canonical import CanonicalError, canonical_bytes, digest
from .errors import AppError
from .io_utils import ensure_dir, read_json, write_bytes_atomic, write_json_atomic
from .paths import schema_dir

SCHEMA = "nf-order-batch/1"
PLAN_SCHEMA = "nf-order-batch-plan/1"
LIST_SCHEMA = "nf-order-batch-list/1"
SHOW_SCHEMA = "nf-order-batch-show/1"
RUN_SCHEMA = "nf-order-batch-run/1"
RETRY_SCHEMA = "nf-order-batch-retry/1"
EXPORT_SCHEMA = "nf-order-batch-export/1"
EXPORT_RESULT_SCHEMA = "nf-order-batch-export-result/1"

BATCH_ID_RE = re.compile(r"^ob_[a-z0-9][a-z0-9-]{1,62}$")
ORDER_ID_RE = re.compile(r"^po_[a-z0-9][a-z0-9-]{1,62}$")
HEX64_RE = re.compile(r"^[0-9a-f]{64}$")
FIELD_TYPES = ("string", "integer", "number", "boolean")
ROW_STATUSES = ("queued", "succeeded", "failed")
INT_RE = re.compile(r"^[+-]?[0-9]+$")
NUM_RE = re.compile(r"^[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?$")
DIGEST_EXCLUDE = ("batch_digest",)


def now_iso() -> str:
    return datetime.datetime.now(datetime.timezone.utc).astimezone().isoformat(timespec="seconds")


def batch_schema_path() -> Path:
    return schema_dir() / "order-batch" / "nf-order-batch.schema.json"


def batches_root(root: Path) -> Path:
    return Path(root) / "order-batches"


def batch_path(root: Path, batch_id: str) -> Path:
    _check_batch_id(batch_id)
    return batches_root(root) / f"{batch_id}.json"


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _row_sha(raw: Any) -> str:
    payload = json.dumps(raw, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def batch_digest(doc: dict) -> str:
    """batch_digest = sha256(canonical(批记录去掉 batch_digest))；任一字段改动摘要即不符。"""
    return digest({k: v for k, v in doc.items() if k != "batch_digest"})


def _issue(code: str, path: str, message: str, fix: str = "") -> dict:
    return {"code": code, "path": path, "message": message,
            "fix": fix or "按 app/schema/order-batch/nf-order-batch.schema.json 与 nf order-batch --help 修复"}


def _is_int(v: Any) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def _check_batch_id(batch_id: Any) -> None:
    if not isinstance(batch_id, str) or not BATCH_ID_RE.fullmatch(batch_id):
        raise AppError("NF-OBD-005", message=f"批次 id 不合法: {batch_id!r}（须匹配 ^ob_[a-z0-9][a-z0-9-]{{1,62}}$）",
                       fix="用 nf order-batch list 查看已有批次；run 省略 --id 可自动生成 ob_<16hex>", path="$.id")


# --------------------------------------------------------------------------- schema / semantic validation

def validate_batch_schema(doc: Any) -> list[dict]:
    """用 app/schema/order-batch/nf-order-batch.schema.json 做闭合 schema 预检。"""
    if not isinstance(doc, dict):
        return [_issue("NF-OBD-001", "$", "批次记录顶层必须是 JSON object")]
    path = batch_schema_path()
    if not path.is_file():
        return [_issue("NF-OBD-001", "$", f"批次 schema 缺失: {path}")]
    try:
        schema = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return [_issue("NF-OBD-001", "$", f"批次 schema 不可读: {exc}")]
    try:
        from jsonschema import Draft202012Validator  # noqa: PLC0415
    except ImportError:  # pragma: no cover - 运行环境有 jsonschema
        return []
    errs = sorted(Draft202012Validator(schema).iter_errors(doc), key=lambda e: list(e.absolute_path))
    out = []
    for e in errs:
        p = "$" + "".join(f"[{x}]" if isinstance(x, int) else f".{x}" for x in e.absolute_path)
        out.append(_issue("NF-OBD-001", p, e.message))
    return out


def validate_batch(doc: Any) -> list[dict]:
    """schema + 语义不变量 + batch_digest。空列表 = 合法；摘要不符记 NF-OBD-007。"""
    issues = validate_batch_schema(doc)
    if issues:
        return issues
    assert isinstance(doc, dict)
    try:
        canonical_bytes(doc)
    except CanonicalError as exc:
        issues.append(_issue("NF-OBD-001", "$", f"批次记录不可 canonical（禁浮点/非字符串键）: {exc}"))
        return issues
    expected = batch_digest(doc)
    if doc.get("batch_digest") != expected:
        issues.append(_issue("NF-OBD-007", "$.batch_digest",
                             f"batch_digest 不符：声明={doc.get('batch_digest')} 复算={expected}（批次记录被改/损坏）",
                             "从可信备份恢复该批记录；不要手改 rows/summary/摘要"))
    rows = doc.get("rows") or []
    summary = doc.get("summary") or {}
    cols = doc.get("source", {}).get("columns") or []
    fields = doc.get("table_schema", {}).get("fields") or []
    mapping = doc.get("mapping") or []
    options = doc.get("options") or {}
    field_names = [f.get("name") for f in fields]
    if len(set(field_names)) != len(field_names):
        issues.append(_issue("NF-OBD-001", "$.table_schema.fields", "table_schema.fields 字段名重复"))
    if set(field_names) != set(cols) or len(field_names) != len(cols):
        issues.append(_issue("NF-OBD-001", "$.table_schema.fields", "table_schema.fields 必须与 source.columns 一一对应"))
    seen_cols: set[str] = set()
    seen_slots: set[str] = set()
    for i, m in enumerate(mapping):
        if m.get("column") not in cols:
            issues.append(_issue("NF-OBD-001", f"$.mapping[{i}].column", f"mapping 列不在 source.columns: {m.get('column')!r}"))
        if m.get("column") in seen_cols:
            issues.append(_issue("NF-OBD-001", f"$.mapping[{i}].column", f"mapping 列重复: {m.get('column')!r}"))
        if m.get("slot") in seen_slots:
            issues.append(_issue("NF-OBD-001", f"$.mapping[{i}].slot", f"mapping 槽位重复: {m.get('slot')!r}"))
        seen_cols.add(m.get("column"))
        seen_slots.add(m.get("slot"))
    counts = {"succeeded": 0, "failed": 0, "queued": 0}
    keys: set[str] = set()
    total_attempts = 0
    for i, r in enumerate(rows):
        if r.get("row") != i + 1:
            issues.append(_issue("NF-OBD-001", f"$.rows[{i}].row", f"rows[{i}].row 应为 {i + 1}（1-based 数据行序，连续）"))
        st = r.get("status")
        if st not in ROW_STATUSES:
            continue
        counts[st] += 1
        att = r.get("attempts", 0)
        total_attempts += att if _is_int(att) else 0
        key = r.get("key")
        if key in keys:
            issues.append(_issue("NF-OBD-001", f"$.rows[{i}].key", f"key 重复: {key!r}"))
        keys.add(key)
        has_order = r.get("order_id") is not None
        if st == "succeeded":
            if not (has_order and r.get("order_path") and r.get("order_digest")):
                issues.append(_issue("NF-OBD-001", f"$.rows[{i}]", "succeeded 行必须带 order_id/order_path/order_digest"))
            if r.get("error") is not None:
                issues.append(_issue("NF-OBD-001", f"$.rows[{i}].error", "succeeded 行 error 必须为 null"))
            if not _is_int(att) or att < 1:
                issues.append(_issue("NF-OBD-001", f"$.rows[{i}].attempts", "succeeded 行 attempts 必须 >=1"))
            if r.get("order_id") and not ORDER_ID_RE.fullmatch(r["order_id"]):
                issues.append(_issue("NF-OBD-001", f"$.rows[{i}].order_id", f"order_id 不合法: {r.get('order_id')!r}"))
            if r.get("order_digest") and not HEX64_RE.fullmatch(r["order_digest"]):
                issues.append(_issue("NF-OBD-001", f"$.rows[{i}].order_digest", "order_digest 必须为 64 hex"))
        elif st == "failed":
            if has_order or r.get("order_path") is not None or r.get("order_digest") is not None:
                issues.append(_issue("NF-OBD-001", f"$.rows[{i}]", "failed 行不得带 order_id/order_path/order_digest（失败行零订单）"))
            if not isinstance(r.get("error"), dict):
                issues.append(_issue("NF-OBD-001", f"$.rows[{i}].error", "failed 行必须带 error{code,path,message,fix}"))
            if not _is_int(att) or att < 1:
                issues.append(_issue("NF-OBD-001", f"$.rows[{i}].attempts", "failed 行 attempts 必须 >=1"))
        elif st == "queued":
            if has_order or r.get("error") is not None:
                issues.append(_issue("NF-OBD-001", f"$.rows[{i}]", "queued 行不得带 order 或 error"))
            if att != 0:
                issues.append(_issue("NF-OBD-001", f"$.rows[{i}].attempts", "queued 行 attempts 必须为 0"))
    if summary.get("total") != len(rows):
        issues.append(_issue("NF-OBD-001", "$.summary.total", f"summary.total={summary.get('total')} 与 rows 数 {len(rows)} 不符"))
    for k in ROW_STATUSES:
        if summary.get(k) != counts[k]:
            issues.append(_issue("NF-OBD-001", f"$.summary.{k}", f"summary.{k}={summary.get(k)} 与逐行统计 {counts[k]} 不符"))
    hist = doc.get("history") or []
    if len(hist) != total_attempts:
        issues.append(_issue("NF-OBD-001", "$.history", f"history 条数 {len(hist)} 应等于各行 attempts 之和 {total_attempts}"))
    for i, h in enumerate(hist):
        if h.get("row") is None or not _is_int(h.get("row")) or not (1 <= h["row"] <= len(rows)):
            issues.append(_issue("NF-OBD-001", f"$.history[{i}].row", "history[].row 必须指向已有行"))
        if h.get("action") not in ("run", "retry"):
            issues.append(_issue("NF-OBD-001", f"$.history[{i}].action", "history[].action 只允许 run|retry"))
        if h.get("status") not in ("succeeded", "failed"):
            issues.append(_issue("NF-OBD-001", f"$.history[{i}].status", "history[].status 只允许 succeeded|failed"))
        if not isinstance(h.get("source_digest"), str) or not HEX64_RE.fullmatch(h["source_digest"]):
            issues.append(_issue("NF-OBD-001", f"$.history[{i}].source_digest", "history[].source_digest 必须为 64 hex"))
    if options.get("key_column") is not None and options.get("key_column") not in cols:
        issues.append(_issue("NF-OBD-001", "$.options.key_column", "options.key_column 必须属于 source.columns 或为 null"))
    return issues


# --------------------------------------------------------------------------- template / params helpers

def _get_template(root: Path, template_id: str, version: int | None) -> dict:
    shown = pt.show_template(Path(root), template_id, version)
    tpl = shown["template"]
    return {"id": tpl["id"], "version": shown["version"], "digest": tpl["template_digest"],
            "slots": copy.deepcopy(tpl.get("slots") or []), "fixed_params": copy.deepcopy(tpl.get("fixed_params") or {}),
            "name": tpl["name"], "status": tpl.get("status"), "template": tpl}


def _validate_params(params: Any, tmpl: dict) -> dict:
    if params is None:
        return {}
    if not isinstance(params, dict):
        raise AppError("NF-OBD-014", message="--params 必须是 JSON object", fix="传 {key: value} 或省略", path="$.params")
    try:
        canonical_bytes(params)
    except CanonicalError as exc:
        raise AppError("NF-OBD-014", message=f"params 不可 canonical（禁浮点/非字符串键）: {exc}",
                       fix="只传整数/字符串/布尔/null/数组/对象，不用浮点", path="$.params") from exc
    fixed = tmpl.get("fixed_params") or {}
    conflicts = [k for k in params if k in fixed]
    if conflicts:
        k = conflicts[0]
        issues = [{"code": "NF-OBD-014", "path": f"$.params.{k}",
                   "message": f"参数 {k!r} 是模板固定参数（fixed_params），不允许用 --params 覆盖",
                   "fix": "删掉该 key；固定参数由模板继承，只能在 --params 里加固定参数之外的新参数"} for k in conflicts]
        raise AppError("NF-OBD-014", message=issues[0]["message"], fix=issues[0]["fix"], path=issues[0]["path"],
                       result={"issues": issues})
    return copy.deepcopy(params)


# --------------------------------------------------------------------------- schema / table parsing

def _normalize_schema(raw: Any) -> list[dict] | None:
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise AppError("NF-OBD-003", message="table_schema 必须是 JSON object {fields:[...]}",
                       fix="传 {\"fields\":[{\"name\":\"brief\",\"type\":\"string\",\"required\":true}]}；省略则全列按 string 非必填", path="$")
    issues: list[dict] = []
    for k in raw:
        if k != "fields":
            issues.append(_issue("NF-OBD-003", f"$.table_schema.{k}", f"table_schema 不允许字段: {k!r}（只允许 fields）"))
    fields = raw.get("fields")
    if not isinstance(fields, list) or not fields:
        issues.append(_issue("NF-OBD-003", "$.table_schema.fields", "table_schema.fields 必须是非空数组"))
    out: list[dict] = []
    seen: set[str] = set()
    if isinstance(fields, list):
        for i, f in enumerate(fields):
            base = f"$.table_schema.fields[{i}]"
            if not isinstance(f, dict):
                issues.append(_issue("NF-OBD-003", base, "field 必须是 object{name,type,required}"))
                continue
            for k in f:
                if k not in ("name", "type", "required"):
                    issues.append(_issue("NF-OBD-003", f"{base}.{k}", f"field 不允许字段: {k!r}（只允许 name/type/required）"))
            name = f.get("name")
            if not isinstance(name, str) or not name.strip():
                issues.append(_issue("NF-OBD-003", f"{base}.name", "field.name 必须是非空字符串"))
            elif name in seen:
                issues.append(_issue("NF-OBD-003", f"{base}.name", f"field.name 重复: {name!r}"))
            else:
                seen.add(name)
            ftype = f.get("type")
            if ftype not in FIELD_TYPES:
                issues.append(_issue("NF-OBD-003", f"{base}.type", f"未知字段类型: {ftype!r}（只允许 {'|'.join(FIELD_TYPES)}）"))
            req = f.get("required", False)
            if not isinstance(req, bool):
                issues.append(_issue("NF-OBD-003", f"{base}.required", "field.required 必须是 boolean（可省略= false）"))
            if isinstance(name, str) and name.strip() and ftype in FIELD_TYPES and isinstance(req, bool):
                out.append({"name": name, "type": ftype, "required": req})
    if issues:
        raise AppError("NF-OBD-003", message=f"table_schema 非法：{issues[0]['message']}（共 {len(issues)} 条）",
                       fix=issues[0]["fix"], path=issues[0]["path"], result={"issues": issues})
    return out


def _apply_schema_to_columns(fields: list[dict] | None, columns: list[str]) -> list[dict]:
    if fields is None:
        return [{"name": c, "type": "string", "required": False} for c in columns]
    issues: list[dict] = []
    fnames = [f["name"] for f in fields]
    for i, f in enumerate(fields):
        if f["name"] not in columns:
            issues.append(_issue("NF-OBD-003", f"$.table_schema.fields[{i}].name",
                                 f"table_schema 字段 {f['name']!r} 不在源表列中（源表列: {columns}）"))
    for c in columns:
        if c not in fnames:
            issues.append(_issue("NF-OBD-003", "$.table_schema.fields",
                                 f"源表列 {c!r} 未在 table_schema.fields 声明（须逐列声明 name/type/required）"))
    if issues:
        raise AppError("NF-OBD-003", message=f"table_schema 与源表列不符：{issues[0]['message']}（共 {len(issues)} 条）",
                       fix=issues[0]["fix"], path=issues[0]["path"], result={"issues": issues})
    return fields


def _reject_constant(token: str) -> Any:
    raise ValueError(f"不允许非有限数字常量: {token}")


def _parse_table(raw: bytes, fmt: str, schema_fields: list[dict] | None) -> dict:
    """解析 CSV/JSON 源表字节 → {columns, records[{values,row_digest,line,parse_error,raw}]}。"""
    if fmt == "csv":
        try:
            text = raw.decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            raise AppError("NF-OBD-002", message=f"CSV 源表不是合法 UTF-8: {exc}",
                           fix="转成 UTF-8 后重试", path="$.source") from exc
        reader = csv.reader(io.StringIO(text, newline=""), strict=True)
        records: list[dict] = []
        header: list[str] | None = None
        prev_line = 0
        row_no = 0
        try:
            for rec in reader:
                start_line = prev_line + 1
                end_line = reader.line_num
                prev_line = end_line
                if not rec:
                    continue
                if header is None:
                    header = [c.strip() for c in rec]
                    seen: set[str] = set()
                    for j, c in enumerate(header):
                        if not c:
                            raise AppError("NF-OBD-002", message=f"CSV 表头第 {j + 1} 列为空（源文件第 {start_line} 行）",
                                           fix="每列必须有唯一非空表头", path=f"$.columns[{j}]")
                        if c in seen:
                            raise AppError("NF-OBD-002", message=f"CSV 表头重复: {c!r}（源文件第 {start_line} 行第 {j + 1} 列）",
                                           fix="列名必须唯一；不要留空表头或自动编号列", path=f"$.columns[{j}]")
                        seen.add(c)
                    continue
                row_no += 1
                idx = row_no - 1
                if len(rec) != len(header):
                    records.append({"values": None, "raw": rec, "line": start_line, "is_json": False,
                                    "row_digest": _row_sha({"values": rec}),
                                    "parse_error": _issue("NF-OBD-002", f"$.rows[{idx}].columns",
                                                         f"CSV 第 {row_no} 行（源文件第 {start_line} 行）有 {len(rec)} 列，表头 {len(header)} 列",
                                                         "修正该行列数/引号转义后重试；该行不会被实例化")})
                else:
                    vals = dict(zip(header, rec))
                    records.append({"values": vals, "raw": {"values": rec}, "line": start_line, "is_json": False,
                                    "row_digest": _row_sha({"values": rec}), "parse_error": None})
        except csv.Error as exc:
            raise AppError("NF-OBD-002", message=f"CSV 解析失败（源文件第 {reader.line_num} 行）: {exc}",
                           fix="按 RFC 4180 修正引号/换行转义（引号成对；含逗号/换行的单元格加双引号）",
                           path=f"$.source.line[{reader.line_num}]") from exc
        if header is None:
            raise AppError("NF-OBD-002", message="CSV 源表为空（缺表头）", fix="首行必须是唯一非空表头", path="$.columns")
        if not records:
            raise AppError("NF-OBD-002", message="CSV 源表只有表头、没有数据行", fix="至少提供 1 行数据（一行数据 = 一单）", path="$.rows")
        return {"columns": header, "records": records}
    if fmt == "json":
        try:
            text = raw.decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            raise AppError("NF-OBD-002", message=f"JSON 源表不是合法 UTF-8: {exc}", fix="转成 UTF-8 后重试", path="$.source") from exc
        try:
            doc = json.loads(text, parse_constant=_reject_constant)
        except json.JSONDecodeError as exc:
            raise AppError("NF-OBD-002", message=f"JSON 解析失败: 第 {exc.lineno} 行第 {exc.colno} 列: {exc.msg}",
                           fix="修正 JSON 语法（见 app/schema/order-batch 夹具示例）",
                           path=f"$.source.line[{exc.lineno}].column[{exc.colno}]") from exc
        except ValueError as exc:
            raise AppError("NF-OBD-002", message=f"JSON 解析失败: {exc}", fix="只允许标准 JSON 数字/字符串/布尔/null", path="$.source") from exc
        declared: list[str] | None = None
        if isinstance(doc, list):
            raw_rows = doc
        elif isinstance(doc, dict):
            for k in doc:
                if k not in ("columns", "rows"):
                    raise AppError("NF-OBD-002", message=f"JSON 源表顶层 object 不允许字段: {k!r}（只允许 columns/rows）",
                                   fix="传对象数组 [...] 或 {\"columns\":[...],\"rows\":[...]}", path=f"$.source.{k}")
            if "rows" not in doc or not isinstance(doc["rows"], list):
                raise AppError("NF-OBD-002", message="JSON 源表 {rows:[...]} 缺 rows 数组", fix="提供 rows: [{列: 值}]", path="$.rows")
            raw_rows = doc["rows"]
            if "columns" in doc:
                dc = doc["columns"]
                if not isinstance(dc, list) or not dc:
                    raise AppError("NF-OBD-002", message="JSON source.columns 必须是非空字符串数组", fix="给 columns: [\"name\", ...]", path="$.columns")
                seen_c: set[str] = set()
                for j, c in enumerate(dc):
                    if not isinstance(c, str) or not c.strip():
                        raise AppError("NF-OBD-002", message=f"JSON source.columns[{j}] 必须是非空字符串", path=f"$.columns[{j}]",
                                       fix="列名必须为非空字符串")
                    if c in seen_c:
                        raise AppError("NF-OBD-002", message=f"JSON source.columns 重复: {c!r}", path=f"$.columns[{j}]",
                                       fix="列名必须唯一")
                    seen_c.add(c)
                declared = list(dc)
        else:
            raise AppError("NF-OBD-002", message="JSON 源表顶层必须是对象数组 [...] 或 {columns?,rows:[...]}",
                           fix="传 [{列: 值}, ...] 或 {\"columns\":[...],\"rows\":[...]}", path="$.source")
        if not raw_rows:
            raise AppError("NF-OBD-002", message="JSON 源表没有数据行", fix="至少提供 1 行数据（一行数据 = 一单）", path="$.rows")
        if declared is None:
            if schema_fields is not None:
                columns = [f["name"] for f in schema_fields]
            else:
                columns = []
                for r in raw_rows:
                    if isinstance(r, dict):
                        for k in r:
                            if k not in columns:
                                columns.append(k)
                if not columns:
                    raise AppError("NF-OBD-002", message="JSON 源表无法推导列（无对象行/无 keys/无 --schema）",
                                   fix="用 {columns,rows} 显式给 columns，或给 --schema fields", path="$.columns")
        else:
            columns = declared
        records = []
        for i, r in enumerate(raw_rows):
            if not isinstance(r, dict):
                records.append({"values": None, "raw": r, "line": None, "is_json": True,
                                "row_digest": _row_sha({"value": r}),
                                "parse_error": _issue("NF-OBD-002", f"$.rows[{i}]",
                                                     f"JSON 第 {i + 1} 行不是对象（实际 {type(r).__name__}）",
                                                     "每行必须是 object{列: 值}；该行不会被实例化")})
                continue
            extra = [k for k in r if k not in columns]
            if extra:
                records.append({"values": None, "raw": r, "line": None, "is_json": True,
                                "row_digest": _row_sha(r),
                                "parse_error": _issue("NF-OBD-002", f"$.rows[{i}].columns.{extra[0]}",
                                                     f"JSON 第 {i + 1} 行含未声明列 {extra[0]!r}（声明列: {columns}）",
                                                     "删掉未声明列，或在 columns/--schema 中声明该列；该行不会被实例化")})
                continue
            records.append({"values": r, "raw": r, "line": None, "is_json": True,
                            "row_digest": _row_sha(r), "parse_error": None})
        return {"columns": columns, "records": records}
    raise AppError("NF-OBD-016", message=f"未知源表格式: {fmt!r}（只允许 csv|json）", fix="用 --format csv|json 指定", path="$.source.format")


def _detect_format(source_path: Path, fmt: str | None) -> str:
    if fmt is not None:
        if fmt not in ("csv", "json"):
            raise AppError("NF-OBD-016", message=f"--format 只允许 csv|json，实际 {fmt!r}", fix="用 --format csv 或 --format json", path="$.source.format")
        return fmt
    suf = source_path.suffix.lower()
    if suf == ".csv":
        return "csv"
    if suf == ".json":
        return "json"
    raise AppError("NF-OBD-002", message=f"无法从扩展名判断源表格式: {source_path.name}",
                   fix="用 --format csv|json 显式指定", path="$.source.format")


# --------------------------------------------------------------------------- mapping / row validation

def _normalize_mapping(raw: Any, columns: list[str], fields: list[dict], tmpl: dict) -> list[dict]:
    if not isinstance(raw, list):
        raise AppError("NF-OBD-004", message="--mapping 必须是 JSON 数组 [{column, slot}, ...]",
                       fix="传 [{column:\"brief\", slot:\"brief\"}, ...]", path="$.mapping")
    issues: list[dict] = []
    if not raw:
        issues.append(_issue("NF-OBD-004", "$.mapping", "mapping 不能为空（至少一列映射到模板槽位）"))
    slots = {s["name"]: s for s in tmpl["slots"]}
    fnames = {f["name"] for f in fields}
    seen_cols: set[str] = set()
    seen_slots: set[str] = set()
    out: list[dict] = []
    for i, m in enumerate(raw):
        base = f"$.mapping[{i}]"
        if not isinstance(m, dict):
            issues.append(_issue("NF-OBD-004", base, "mapping 项必须是 object{column,slot}"))
            continue
        for k in m:
            if k not in ("column", "slot"):
                issues.append(_issue("NF-OBD-004", f"{base}.{k}", f"mapping 项不允许字段: {k!r}（只允许 column/slot）"))
        col = m.get("column")
        slot = m.get("slot")
        ok = True
        if not isinstance(col, str) or not col:
            issues.append(_issue("NF-OBD-004", f"{base}.column", "mapping.column 必须是非空字符串"))
            ok = False
        elif col not in columns or col not in fnames:
            issues.append(_issue("NF-OBD-004", f"{base}.column", f"mapping.column {col!r} 不在源表列/table_schema 中（列: {columns}）",
                                 f"改 column 为源表已有列之一 ({columns}) 或修正 --schema"))
            ok = False
        if not isinstance(slot, str) or not slot:
            issues.append(_issue("NF-OBD-004", f"{base}.slot", "mapping.slot 必须是非空字符串"))
            ok = False
        elif slot not in slots:
            issues.append(_issue("NF-OBD-004", f"{base}.slot", f"未知模板槽位: {slot!r}（模板 {tmpl['id']}@v{tmpl['version']} 声明: {sorted(slots)}）",
                                 f"slot 只允许模板 slots 声明的名字: {sorted(slots)}"))
            ok = False
        if isinstance(col, str) and col:
            if col in seen_cols:
                issues.append(_issue("NF-OBD-004", f"{base}.column", f"mapping.column 重复: {col!r}（一列至多映射一个槽位）"))
            seen_cols.add(col)
        if isinstance(slot, str) and slot:
            if slot in seen_slots:
                issues.append(_issue("NF-OBD-004", f"{base}.slot", f"mapping.slot 重复: {slot!r}（一个槽位至多来自一列）"))
            seen_slots.add(slot)
        if ok:
            out.append({"column": col, "slot": slot})
    for s in tmpl["slots"]:
        if s.get("required") and s.get("default") is None and s["name"] not in seen_slots:
            issues.append(_issue("NF-OBD-004", "$.mapping",
                                 f"模板必填槽位 {s['name']!r} 未被任何 mapping 覆盖（且模板无 default）",
                                 f"加一条 {{column: <源表列>, slot: \"{s['name']}\"}}；或更新模板为该槽位声明 default"))
    if issues:
        raise AppError("NF-OBD-004", message=f"mapping 非法：{issues[0]['message']}（共 {len(issues)} 条）",
                       fix=issues[0]["fix"], path=issues[0]["path"], result={"issues": issues})
    return out


def _actual_type(v: Any) -> str:
    if v is None:
        return "null"
    if isinstance(v, bool):
        return "boolean"
    if isinstance(v, int):
        return "integer"
    if isinstance(v, float):
        return "number"
    if isinstance(v, str):
        return "string"
    if isinstance(v, list):
        return "array"
    if isinstance(v, dict):
        return "object"
    return type(v).__name__


def _coerce_cell(value: Any, ftype: str, required: bool):
    """返回 (text|None, error_message|None)。空串/缺失/null 对非必填 = 未提供。"""
    missing = value is None or (isinstance(value, str) and not value.strip())
    if missing:
        if required:
            return None, "必填字段缺失/为空"
        return None, None
    if ftype == "string":
        if not isinstance(value, str):
            return None, f"类型应为 string，实际为 {_actual_type(value)}"
        return value, None
    if ftype == "integer":
        if isinstance(value, bool):
            return None, "类型应为 integer，实际为 boolean"
        if isinstance(value, int):
            return str(value), None
        if isinstance(value, str) and INT_RE.fullmatch(value.strip()):
            return value.strip(), None
        return None, f"类型应为 integer，实际为 {_actual_type(value)}"
    if ftype == "number":
        if isinstance(value, bool):
            return None, "类型应为 number，实际为 boolean"
        if isinstance(value, int):
            return str(value), None
        if isinstance(value, float):
            if not math.isfinite(value):
                return None, "number 必须是有限数"
            return json.dumps(value), None
        if isinstance(value, str) and NUM_RE.fullmatch(value.strip()):
            return value.strip(), None
        return None, f"类型应为 number，实际为 {_actual_type(value)}"
    if ftype == "boolean":
        if isinstance(value, bool):
            return ("true" if value else "false"), None
        if isinstance(value, str) and value.strip().lower() in ("true", "false"):
            return value.strip().lower(), None
        return None, f"类型应为 boolean（true/false），实际为 {_actual_type(value)}"
    return None, f"未知字段类型: {ftype!r}"


def _validate_row(idx: int, row_no: int, rec: dict, fields: list[dict], mapping: list[dict],
                  tmpl: dict, key_column: str | None):
    """返回 (key, inputs, issues)。"""
    if rec.get("parse_error") is not None:
        return f"#{row_no}", {}, [dict(rec["parse_error"])]
    values = rec.get("values") or {}
    issues: list[dict] = []
    clean: dict[str, str] = {}
    for f in fields:
        name = f["name"]
        val = values.get(name)
        text, err = _coerce_cell(val, f["type"], f["required"])
        if err:
            issues.append(_issue("NF-OBD-011", f"$.rows[{idx}].columns.{name}",
                                 f"第 {row_no} 行字段 {name!r}: {err}",
                                 f"把该行 {name!r} 修为 {f['type']} 类型{'非空' if f['required'] else '（可选）'}值后 batch-retry --row {row_no}；空值=未提供"))
        elif text is not None:
            clean[name] = text
    inputs: dict[str, str] = {}
    for m in mapping:
        if m["column"] in clean:
            inputs[m["slot"]] = clean[m["column"]]
    slots = {s["name"]: s for s in tmpl["slots"]}
    for slot in tmpl["slots"]:
        name = slot["name"]
        if slot.get("required") and slot.get("default") is None and name not in inputs:
            issues.append(_issue("NF-PTM-010", f"$.rows[{idx}].inputs.{name}",
                                 f"第 {row_no} 行缺少必填输入槽位: {name}（type={slot.get('type')}）",
                                 f"补齐该行对应列的非空值后 batch-retry --row {row_no}（或更新模板为该槽位声明 default）"))
    key = f"#{row_no}"
    if key_column is not None:
        rawkey = values.get(key_column)
        if rawkey is None or (isinstance(rawkey, str) and not rawkey.strip()) or isinstance(rawkey, (dict, list)):
            issues.append(_issue("NF-OBD-012", f"$.rows[{idx}].key",
                                 f"第 {row_no} 行 key 列 {key_column!r} 为空/缺失",
                                 f"补齐该行 {key_column!r} 非空唯一值后重试；key 用于回链与导出"))
        elif isinstance(rawkey, str):
            key = rawkey.strip()
        else:
            key = str(rawkey)
    return key, inputs, issues


def _prepare(root: Path, template_id: str, version: int | None, source: str, mapping_raw: Any,
             schema_raw: Any, fmt: str | None, key_column: str | None, params: Any) -> dict:
    root = Path(root)
    tmpl = _get_template(root, template_id, version)
    src_path = Path(source).expanduser()
    if not src_path.is_absolute():
        src_path = (Path.cwd() / src_path)
    src_path = src_path.resolve()
    try:
        raw = src_path.read_bytes()
    except FileNotFoundError as exc:
        raise AppError("NF-OBD-002", message=f"源表不存在: {src_path}", fix="检查 --source 路径", path="$.source.path") from exc
    except OSError as exc:
        raise AppError("NF-OBD-002", message=f"源表不可读: {src_path}: {exc}", fix="检查文件权限/是否目录", path="$.source.path") from exc
    fmt2 = _detect_format(src_path, fmt)
    src_digest = _sha(raw)
    fields_raw = _normalize_schema(schema_raw)
    table = _parse_table(raw, fmt2, fields_raw)
    columns = table["columns"]
    fields = _apply_schema_to_columns(fields_raw, columns)
    mapping = _normalize_mapping(mapping_raw, columns, fields, tmpl)
    params2 = _validate_params(params, tmpl)
    if key_column is not None:
        if not isinstance(key_column, str) or key_column not in columns:
            raise AppError("NF-OBD-012", message=f"--key-column {key_column!r} 不在源表列中（列: {columns}）",
                           fix="给源表已有列名，或省略（key 用 #<行号>）", path="$.options.key_column")
    rows: list[dict] = []
    key_owner: dict[str, int] = {}
    for i, rec in enumerate(table["records"]):
        row_no = i + 1
        key, inputs, issues = _validate_row(i, row_no, rec, fields, mapping, tmpl, key_column)
        rows.append({"row": row_no, "key": key, "row_digest": rec["row_digest"],
                     "input_digest": digest(inputs) if inputs != {} else digest({}),
                     "inputs": inputs, "issues": issues, "valid": not issues})
        if key_column is not None and rec.get("parse_error") is None:
            vals = rec.get("values") or {}
            rk = vals.get(key_column)
            k = rk.strip() if isinstance(rk, str) else (str(rk) if rk is not None and not isinstance(rk, (dict, list)) else "")
            if k:
                if k in key_owner:
                    first = key_owner[k]
                    raise AppError("NF-OBD-012",
                                   message=f"key 重复: {k!r} 出现在第 {first + 1} 行与第 {row_no} 行（--key-column {key_column!r}）",
                                   fix="每行 key 必须唯一；修正源表重复 key 或省略 --key-column", path=f"$.rows[{i}].key",
                                   result={"issues": [_issue("NF-OBD-012", f"$.rows[{first}].key", f"key 重复: {k!r}"),
                                                       _issue("NF-OBD-012", f"$.rows[{i}].key", f"key 重复: {k!r}")]})
                key_owner[k] = i
    return {"template_ref": {"id": tmpl["id"], "version": tmpl["version"], "digest": tmpl["digest"]},
            "template": tmpl,
            "source": {"path": str(src_path), "format": fmt2, "digest": src_digest, "columns": columns},
            "table_schema": {"fields": fields}, "mapping": mapping,
            "options": {"key_column": key_column, "params": params2},
            "rows": rows}


# --------------------------------------------------------------------------- locks

@contextmanager
def _batch_write_lock(root: Path, batch_id: str) -> Iterator[Path]:
    _check_batch_id(batch_id)
    base = batches_root(root)
    ensure_dir(base)
    lock = base / f".write-{batch_id}.lock"
    try:
        fd = os.open(str(lock), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError as exc:
        raise AppError("NF-OBD-008", message=f"批次 {batch_id} 正被另一个写入者锁住: {lock}",
                       fix="等另一个写入者完成；确认是残留锁后再删该 .lock", path=str(lock)) from exc
    except OSError as exc:
        raise AppError("NF-E-004", message=f"创建批次写锁失败: {lock}: {exc}", fix="检查数据根权限") from exc
    try:
        os.write(fd, json.dumps({"pid": os.getpid(), "at": now_iso()}).encode("utf-8"))
    finally:
        os.close(fd)
    try:
        yield lock
    finally:
        try:
            lock.unlink()
        except FileNotFoundError:
            pass


# --------------------------------------------------------------------------- plan

def plan_batch(root: Path, template_id: str, source: str, mapping: Any, *, version: int | None = None,
               schema: Any = None, fmt: str | None = None, key_column: str | None = None, params: Any = None) -> dict:
    prep = _prepare(Path(root), template_id, version, source, mapping, schema, fmt, key_column, params)
    rows_out = [{"row": r["row"], "key": r["key"], "row_digest": r["row_digest"], "input_digest": r["input_digest"],
                 "inputs": r["inputs"], "valid": r["valid"], "issues": r["issues"]} for r in prep["rows"]]
    invalid = sum(1 for r in rows_out if not r["valid"])
    report = {"schema": PLAN_SCHEMA, "valid": invalid == 0, "template": prep["template_ref"],
              "source": prep["source"], "table_schema": prep["table_schema"], "mapping": prep["mapping"],
              "options": prep["options"], "rows": rows_out,
              "summary": {"total": len(rows_out), "valid": len(rows_out) - invalid, "invalid": invalid}}
    report["plan_digest"] = digest(report)
    return report


# --------------------------------------------------------------------------- run

def _summary(rows: list[dict]) -> dict:
    out = {"total": len(rows), "succeeded": 0, "failed": 0, "queued": 0}
    for r in rows:
        if r["status"] in ("succeeded", "failed", "queued"):
            out[r["status"]] += 1
    return out


def _prefix_path(path: str | None, idx: int) -> str:
    base = f"$.rows[{idx}]"
    if not path or path == "$":
        return base
    if path.startswith("$."):
        return base + path[1:]
    if path.startswith("$["):
        return base + path[1:]
    return base + "." + path


def _attempt_row(root: Path, tmpl: dict, options: dict, prow: dict, idx: int, at: str, by: str) -> dict:
    if prow["issues"]:
        return {"ok": False, "error": dict(prow["issues"][0])}
    try:
        res = pt.instantiate_template(root, tmpl["id"], prow["inputs"], version=tmpl["version"],
                                      params=options["params"], title=None, order_id=None, by=by, at=at, confirm=True)
        return {"ok": True, "order_id": res["order_id"], "order_path": res["order_path"],
                "order_digest": res["canonical_digest"]}
    except AppError as exc:
        err = {"code": exc.code, "path": _prefix_path(exc.path, idx),
               "message": exc.message or "模板实例化失败", "fix": exc.fix or "按该行 error 修复后 batch-retry --row"}
        return {"ok": False, "error": err}


def run_batch(root: Path, template_id: str, source: str, mapping: Any, *, version: int | None = None,
              schema: Any = None, fmt: str | None = None, key_column: str | None = None, params: Any = None,
              batch_id: str | None = None, by: str = "user", at: str | None = None, confirm: bool = False) -> dict:
    if not confirm:
        raise AppError("NF-OBD-006", message="run 会新建批次记录与生产单，必须显式 --confirm",
                       fix="加 --confirm；未确认不写任何文件/订单", path="$.confirm")
    root = Path(root)
    bid = batch_id or ("ob_" + secrets.token_hex(8))
    _check_batch_id(bid)
    prep = _prepare(root, template_id, version, source, mapping, schema, fmt, key_column, params)
    ts = at or now_iso()
    actor = (by or "user").strip() or "user"
    rows = [{"row": r["row"], "key": r["key"], "row_digest": r["row_digest"], "input_digest": r["input_digest"],
             "status": "queued", "attempts": 0, "order_id": None, "order_path": None, "order_digest": None,
             "error": None, "updated_at": ts} for r in prep["rows"]]
    doc = {"schema": SCHEMA, "id": bid, "template": prep["template_ref"], "source": prep["source"],
           "table_schema": prep["table_schema"], "mapping": prep["mapping"], "options": prep["options"],
           "rows": rows, "summary": _summary(rows), "created_at": ts, "created_by": actor,
           "updated_at": ts, "history": [], "batch_digest": ""}
    doc["batch_digest"] = batch_digest(doc)
    base = batches_root(root)
    ensure_dir(base)
    with _batch_write_lock(root, bid):
        p = batch_path(root, bid)
        if p.exists():
            raise AppError("NF-OBD-008", message=f"批次 id 已存在: {bid}", fix="换 --id；要重试已有批次用 batch retry", path="$.id")
        write_json_atomic(p, doc, canonical=True)
        tmpl = {"id": prep["template_ref"]["id"], "version": prep["template_ref"]["version"], "digest": prep["template_ref"]["digest"]}
        options = prep["options"]
        for i, prow in enumerate(prep["rows"]):
            res = _attempt_row(root, tmpl, options, prow, i, ts, actor)
            row = doc["rows"][i]
            row["attempts"] = 1
            row["updated_at"] = ts
            if res["ok"]:
                row["status"] = "succeeded"
                row["order_id"] = res["order_id"]
                row["order_path"] = res["order_path"]
                row["order_digest"] = res["order_digest"]
                row["error"] = None
            else:
                row["status"] = "failed"
                row["error"] = res["error"]
            doc["history"].append({"at": ts, "by": actor, "action": "run", "row": i + 1,
                                   "status": row["status"], "error_code": (row["error"] or {}).get("code"),
                                   "order_id": row["order_id"], "source_digest": prep["source"]["digest"]})
            doc["summary"] = _summary(doc["rows"])
            doc["updated_at"] = ts
            doc["batch_digest"] = batch_digest(doc)
            write_json_atomic(p, doc, canonical=True)
    return {"schema": RUN_SCHEMA, "action": "ran", "batch": doc, "batch_id": bid, "batch_path": str(p),
            "summary": doc["summary"], "batch_digest": doc["batch_digest"],
            "exit_convention": {"0": "all rows succeeded", "1": "one or more rows failed (batch persisted; see rows[].error)"}}


# --------------------------------------------------------------------------- load / verify / show / list

def _load_batch(root: Path, batch_id: str) -> tuple[dict, Path]:
    p = batch_path(root, batch_id)
    if not p.is_file():
        raise AppError("NF-OBD-005", message=f"批次不存在: {batch_id}", fix="用 nf order-batch list 查看已有批次", path=str(p))
    try:
        doc = read_json(p)
    except AppError as exc:
        raise AppError("NF-OBD-007", message=f"批次记录不是合法 JSON（被改/损坏）: {exc.message}",
                       fix="从可信备份恢复该批记录；不要手改/截断文件", path=str(p)) from exc
    if not isinstance(doc, dict):
        raise AppError("NF-OBD-007", message="批次记录顶层不是 JSON object（被改）", fix="从可信备份恢复", path=str(p))
    issues = validate_batch(doc)
    if issues:
        code = "NF-OBD-007" if any(i.get("code") == "NF-OBD-007" for i in issues) else "NF-OBD-001"
        first = next((i for i in issues if i.get("code") == code), issues[0])
        raise AppError(code, message=f"批次 {batch_id} 校验失败: {first.get('message')}（共 {len(issues)} 条）",
                       fix=first.get("fix"), path=first.get("path"), result={"issues": issues})
    if doc.get("id") != batch_id:
        raise AppError("NF-OBD-007", message=f"批次文件路径 id={batch_id} 与内容 id={doc.get('id')} 不符（被改名/篡改）",
                       fix="从可信备份恢复；不要改名冒充批次", path=str(p))
    return doc, p


def _verify_template(root: Path, doc: dict) -> dict:
    ref = doc["template"]
    try:
        shown = pt.show_template(Path(root), ref["id"], ref["version"])
    except AppError as exc:
        raise AppError("NF-OBD-007", message=f"批次引用的模板校验失败（缺失/被改）: {exc.message}",
                       fix="从可信备份恢复模板；批次记录本身未改", path=exc.path or "$.template",
                       result={"cause": exc.to_error()}) from exc
    cur = shown["template_digest"]
    if cur != ref["digest"]:
        raise AppError("NF-OBD-007", message=f"模板摘要与批次记录不符：记录={ref['digest']} 当前={cur}（模板被改）",
                       fix="从可信备份恢复批次创建时的模板版本；不要手改模板", path="$.template.digest")
    return {"id": ref["id"], "version": ref["version"], "digest": ref["digest"], "current_digest": cur, "ok": True}


def _verify_source(root: Path, doc: dict) -> tuple[Path, bytes, str]:
    sp = Path(doc["source"]["path"])
    try:
        raw = sp.read_bytes()
    except OSError as exc:
        raise AppError("NF-OBD-007", message=f"源表不存在/不可读（被移动/删除）: {sp}: {exc}",
                       fix="把源表恢复到记录路径；或用 batch retry --source 指向修正后的表", path="$.source.path") from exc
    cur = _sha(raw)
    if cur != doc["source"]["digest"]:
        raise AppError("NF-OBD-007", message=f"源表摘要与批次记录不符：记录={doc['source']['digest']} 当前={cur}（源表被修改）",
                       fix="不要手改已入批的源表；修正失败行请用 batch retry --source <修正表>（只允许目标行变化）", path="$.source.digest")
    return sp, raw, cur


def show_batch(root: Path, batch_id: str) -> dict:
    root = Path(root)
    doc, p = _load_batch(root, batch_id)
    tcheck = _verify_template(root, doc)
    sp, _raw, sd = _verify_source(root, doc)
    orders = []
    for r in doc["rows"]:
        if not r.get("order_id"):
            continue
        op = Path(r["order_path"])
        exists = op.is_file()
        current = None
        matches = None
        if exists:
            try:
                current = digest(read_json(op))
                matches = current == r["order_digest"]
            except AppError:
                current = None
                matches = False
        orders.append({"row": r["row"], "key": r["key"], "order_id": r["order_id"], "order_path": r["order_path"],
                       "order_digest": r["order_digest"], "exists": exists, "current_digest": current,
                       "digest_matches": matches})
    return {"schema": SHOW_SCHEMA, "batch": doc, "batch_id": batch_id, "batch_path": str(p),
            "batch_digest": doc["batch_digest"], "recomputed_digest": batch_digest(doc),
            "template_check": tcheck,
            "source_check": {"path": str(sp), "digest": sd, "matches_record": sd == doc["source"]["digest"], "ok": True},
            "orders": orders, "summary": doc["summary"]}


def list_batches(root: Path) -> dict:
    root = Path(root)
    base = batches_root(root)
    rows: list[dict] = []
    invalid: list[dict] = []
    if base.is_dir():
        for p in sorted(base.glob("ob_*.json"), key=lambda q: q.name):
            bid = p.stem
            try:
                doc, _ = _load_batch(root, bid)
            except AppError as exc:
                invalid.append({"file": p.name, "path": str(p), "error": exc.to_error()})
                continue
            rows.append({"id": doc["id"], "template": doc["template"], "source": doc["source"],
                         "summary": doc["summary"], "created_at": doc["created_at"], "updated_at": doc["updated_at"],
                         "created_by": doc["created_by"], "batch_digest": doc["batch_digest"], "path": str(p)})
    rows.sort(key=lambda r: (r["created_at"], r["id"]))
    out = {"schema": LIST_SCHEMA, "total": len(rows), "valid_count": len(rows), "invalid_count": len(invalid),
           "batches": rows, "invalid": invalid}
    out["list_digest"] = digest({"batches": rows, "invalid": invalid})
    return out


# --------------------------------------------------------------------------- retry

def retry_batch(root: Path, batch_id: str, row: int, *, source: str | None = None,
                by: str = "user", at: str | None = None, confirm: bool = False) -> dict:
    if not confirm:
        raise AppError("NF-OBD-006", message="retry 会写入新 attempt 并可能新建订单，必须显式 --confirm",
                       fix="加 --confirm；未确认不写任何文件/订单", path="$.confirm")
    root = Path(root)
    _check_batch_id(batch_id)
    if not _is_int(row):
        raise AppError("NF-OBD-009", message=f"--row 必须是整数，实际 {row!r}", fix="--row <1-based 数据行号>（见 batch show rows[].row）", path="$.row")
    with _batch_write_lock(root, batch_id):
        doc, p = _load_batch(root, batch_id)
        _verify_template(root, doc)
        n = len(doc["rows"])
        if row < 1 or row > n:
            raise AppError("NF-OBD-009", message=f"--row {row} 越界：本批共 {n} 行（1..{n}）",
                           fix="用 batch show 查看 rows[].row 后给存在的失败行号", path="$.row")
        idx = row - 1
        target = doc["rows"][idx]
        if target["status"] != "failed":
            raise AppError("NF-OBD-010", message=f"第 {row} 行状态为 {target['status']}，只有 failed 行可重试（不重复建单）",
                           fix="只对 failed 行 --row；succeeded 行保留原单不可重试（要新单请新建批次/映射）", path=f"$.rows[{idx}]")
        src = Path(source).expanduser() if source else Path(doc["source"]["path"])
        if not src.is_absolute():
            src = Path.cwd() / src
        prep = _prepare(root, doc["template"]["id"], doc["template"]["version"], str(src),
                        doc["mapping"], doc["table_schema"], doc["source"]["format"],
                        doc["options"]["key_column"], doc["options"]["params"])
        if prep["template_ref"]["digest"] != doc["template"]["digest"]:
            raise AppError("NF-OBD-007", message="重试时模板摘要与批次记录不符（模板被改）", path="$.template.digest",
                           fix="从可信备份恢复模板")
        if prep["source"]["columns"] != doc["source"]["columns"]:
            raise AppError("NF-OBD-013", message=f"重试源表列/列序与批次记录不符：记录={doc['source']['columns']} 新={prep['source']['columns']}",
                           fix="只修正目标行的值；不得增删列/改列序/改列名", path="$.source.columns")
        if len(prep["rows"]) != n:
            raise AppError("NF-OBD-013", message=f"重试源表行数 {len(prep['rows'])} 与批次记录 {n} 不符",
                           fix="只修正目标行的值；不得增删行", path="$.rows")
        changed = [i for i, pr in enumerate(prep["rows"])
                   if i != idx and pr["row_digest"] != doc["rows"][i]["row_digest"]]
        if changed:
            i0 = changed[0]
            raise AppError("NF-OBD-013", message=f"重试源表除目标行 {row} 外还改动了其它行: 第 {i0 + 1} 行（及另 {len(changed) - 1} 行）；拒绝",
                           fix="每次 retry 只修正 --row 指定的一行；其他行必须与建批时一致", path=f"$.rows[{i0}]",
                           result={"changed_rows": [i + 1 for i in changed], "target_row": row})
        before = {"status": target["status"], "attempts": target["attempts"],
                  "order_id": target["order_id"], "error": copy.deepcopy(target["error"])}
        ts = at or now_iso()
        actor = (by or "user").strip() or "user"
        other_before = {i: copy.deepcopy(doc["rows"][i]) for i in range(n) if i != idx}
        res = _attempt_row(root, prep["template_ref"], prep["options"], prep["rows"][idx], idx, ts, actor)
        target = doc["rows"][idx]
        target["row_digest"] = prep["rows"][idx]["row_digest"]
        target["input_digest"] = prep["rows"][idx]["input_digest"]
        target["attempts"] = target["attempts"] + 1
        target["updated_at"] = ts
        if res["ok"]:
            target["status"] = "succeeded"
            target["order_id"] = res["order_id"]
            target["order_path"] = res["order_path"]
            target["order_digest"] = res["order_digest"]
            target["error"] = None
        else:
            target["status"] = "failed"
            target["order_id"] = None
            target["order_path"] = None
            target["order_digest"] = None
            target["error"] = res["error"]
        for i, snap in other_before.items():
            assert doc["rows"][i] == snap, "retry 不得改动其它行"
        doc["history"].append({"at": ts, "by": actor, "action": "retry", "row": row,
                               "status": target["status"], "error_code": (target["error"] or {}).get("code"),
                               "order_id": target["order_id"], "source_digest": prep["source"]["digest"]})
        doc["source"]["path"] = prep["source"]["path"]
        doc["source"]["digest"] = prep["source"]["digest"]
        doc["summary"] = _summary(doc["rows"])
        doc["updated_at"] = ts
        doc["batch_digest"] = batch_digest(doc)
        write_json_atomic(p, doc, canonical=True)
        after = {"status": target["status"], "attempts": target["attempts"],
                 "order_id": target["order_id"], "error": copy.deepcopy(target["error"])}
        return {"schema": RETRY_SCHEMA, "action": "retried", "batch_id": batch_id, "row": row,
                "before": before, "after": after, "batch": doc, "batch_path": str(p),
                "summary": doc["summary"], "batch_digest": doc["batch_digest"]}


# --------------------------------------------------------------------------- export

def _within(path: Path, parent: Path) -> bool:
    try:
        path.resolve().relative_to(parent.resolve())
        return True
    except ValueError:
        return False


CSV_COLUMNS = ("row", "key", "status", "attempts", "order_id", "order_path", "order_digest",
               "error_code", "error_path", "error_message", "row_digest", "input_digest", "updated_at")


def export_batch(root: Path, batch_id: str, fmt: str, out: str, *, status: str | None = None,
                 by: str = "user", at: str | None = None, confirm: bool = False) -> dict:
    if not confirm:
        raise AppError("NF-OBD-006", message="export 会写导出文件，必须显式 --confirm",
                       fix="加 --confirm；未确认不写任何导出文件", path="$.confirm")
    if fmt not in ("json", "csv"):
        raise AppError("NF-OBD-016", message=f"--format 只允许 json|csv，实际 {fmt!r}", fix="用 --format json 或 --format csv", path="$.format")
    if status in (None, "", "all"):
        status2 = None
    elif status in ROW_STATUSES:
        status2 = status
    else:
        raise AppError("NF-OBD-016", message=f"--status 只允许 all|succeeded|failed|queued，实际 {status!r}",
                       fix="省略或给 all/succeeded/failed/queued", path="$.status")
    if not isinstance(out, str) or not out.strip():
        raise AppError("NF-OBD-016", message="--out 必须给导出文件路径", fix="用 --out <文件路径>", path="$.out")
    root = Path(root)
    doc, p = _load_batch(root, batch_id)
    _verify_template(root, doc)
    _verify_source(root, doc)
    outp = Path(out).expanduser()
    if not outp.is_absolute():
        outp = (Path.cwd() / outp)
    outp = outp.resolve()
    protected = [p.resolve(), Path(doc["source"]["path"]).resolve()]
    if outp in protected or _within(outp, pt.template_dir(root, doc["template"]["id"])) or _within(outp, batches_root(root)) or _within(outp, root / "orders"):
        raise AppError("NF-OBD-008", message=f"导出目标与受保护文件冲突（批次/模板/源表/订单目录）: {outp}",
                       fix="--out 指向独立导出路径（不要覆盖源表/模板/批次/订单）", path="$.out")
    if outp.is_dir():
        raise AppError("NF-OBD-016", message=f"--out 是目录而非文件: {outp}", fix="给具体文件名（如 out/batch.json）", path="$.out")
    ts = at or now_iso()
    actor = (by or "user").strip() or "user"
    rows = [copy.deepcopy(r) for r in doc["rows"] if status2 is None or r["status"] == status2]
    filt = {"status": status2 or "all"}
    if fmt == "json":
        exp = {"schema": EXPORT_SCHEMA, "batch_id": doc["id"], "template": doc["template"], "source": doc["source"],
               "table_schema": doc["table_schema"], "mapping": doc["mapping"], "options": doc["options"],
               "filter": filt, "rows": rows, "summary": doc["summary"], "exported_count": len(rows),
               "batch_digest": doc["batch_digest"], "exported_at": ts, "exported_by": actor}
        exp["export_digest"] = digest(exp)
        payload = canonical_bytes(exp)
        exp_digest = exp["export_digest"]
    else:
        buf = io.StringIO(newline="")
        w = csv.writer(buf, lineterminator="\n")
        w.writerow(CSV_COLUMNS)
        for r in rows:
            err = r.get("error") or {}
            w.writerow([r["row"], r["key"], r["status"], r["attempts"], r.get("order_id") or "",
                        r.get("order_path") or "", r.get("order_digest") or "", err.get("code", ""),
                        err.get("path", ""), err.get("message", ""), r.get("row_digest", ""),
                        r.get("input_digest", ""), r.get("updated_at", "")])
        payload = buf.getvalue().encode("utf-8")
        exp_digest = _sha(payload)
    try:
        write_bytes_atomic(outp, payload)
    except AppError:
        raise
    file_digest = _sha(payload)
    return {"schema": EXPORT_RESULT_SCHEMA, "action": "exported", "batch_id": doc["id"], "format": fmt,
            "path": str(outp), "filter": filt, "exported_count": len(rows), "file_digest": file_digest,
            "export_digest": exp_digest, "batch_digest": doc["batch_digest"], "summary": doc["summary"]}
