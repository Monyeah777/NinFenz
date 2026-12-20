"""V7-78 适配器兼容矩阵（nf-adapter-matrix/1）纯 Python 引擎。

- 矩阵源 app/fixtures/adapter_matrix/matrix.json（canonical JSON + LF，可用 --matrix 指向副本）：
  {schema,id,version,generated_at,adapters[],counts,summary,matrix_digest} closed。
- 每个 adapter：{id,format,adapter_version SemVer,direction import|export|both,formats?,
  supported_fields[],lossy_fields[{field,loss,reason,impact,severity?}],
  tested_cases[{case_id,sample,sample_digest,status passed|failed|not_tested,tested_at?,feature?}]}。
- tested_status 由样例状态推导：任一样例 failed → fail；否则至少一个 passed → pass；
  无样例或仅 not_tested → not_tested（绝不无样例写 pass）。
- 样例路径为相对样例基准目录（缺省 matrix.json 所在目录）的安全相对路径；sha256 以磁盘原始字节计算。
  verify / show / list / query / loss-check / report 都先验证矩阵与全部样例：
  matrix 被改/重排/BOM/CRLF/摘要不符/closed schema/语义计数不自洽 → NF-AMX-003 invalid；
  样例缺失/不可读/字节变化 → NF-AMX-004 stale；--expect-digest 与 matrix_digest 不符 → 004。
- query --format [--direction import|export]：按主格式或 formats 别名匹配，direction=both 同时匹配 import/export。
- loss-check --format [--direction] --fields a,b,c：先告知会丢哪些字段（loss/reason/impact）、
  supported_fields、unknown_fields；多适配器未指定 direction 时按最坏情况聚合并在 adapters[] 给逐适配器明细。
- 纯 Python 标准库 + canonical/errors；未接 Rust op / capability-registry / MCP / Studio / TUI（如实未做）。
"""
from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path
from typing import Any

from . import adapter as adapter_engine
from .canonical import CanonicalError, canonical_bytes, digest, loads_strict, sha256_hex
from .errors import AppError

MATRIX_SCHEMA = "nf-adapter-matrix/1"
LIST_SCHEMA = "nf-adapter-matrix-list/1"
QUERY_SCHEMA = "nf-adapter-matrix-query/1"
LOSS_SCHEMA = "nf-adapter-matrix-loss-check/1"
REPORT_SCHEMA = "nf-adapter-matrix-report/1"
TEST_REPORT_SCHEMA = "nf-adapter-matrix-test-report/1"
VERIFY_SCHEMA = "nf-adapter-matrix-verify/1"

MAX_MATRIX_BYTES = 4 * 1024 * 1024
MAX_SAMPLE_BYTES = 2 * 1024 * 1024
MAX_ADAPTERS = 64
MAX_FIELDS = 128
MAX_LOSSY = 64
MAX_CASES = 128
NLB = bytes([10])
BOM = bytes([0xEF, 0xBB, 0xBF])
CRB = bytes([13])
CTRL = (chr(13), chr(10), chr(0))

HEX64_RE = re.compile(r"^[0-9a-f]{64}$")
SEMVER_RE = re.compile(r"^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)(?:-([0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?(?:\+([0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?$")
AT_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
MATRIX_ID_RE = re.compile(r"^admx_[a-z0-9][a-z0-9_-]{0,47}$")
ADAPTER_ID_RE = re.compile(r"^[a-z][a-z0-9]*(?:[._-][a-z0-9]+)*$")
CASE_ID_RE = re.compile(r"^[a-z][a-z0-9]*(?:[._-][a-z0-9]+)*$")
FORMAT_RE = re.compile(r"^[a-z0-9][a-z0-9._+-]{0,31}$")
FIELD_RE = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
TOKEN_RE = re.compile(r"^[a-z][a-z0-9_]{0,31}$")
SAMPLE_RE = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_./-]{0,255}$")

DIRECTIONS = ("import", "export", "both")
QUERY_DIRECTIONS = ("import", "export")
STATUSES = ("passed", "failed", "not_tested")
TESTED_STATUSES = ("pass", "fail", "not_tested")
SEVERITIES = ("low", "medium", "high")

TOP_KEYS = {"schema", "id", "version", "generated_at", "adapters", "counts", "summary", "matrix_digest"}
ADAPTER_REQUIRED = {"id", "format", "adapter_version", "direction", "supported_fields", "lossy_fields", "tested_cases"}
ADAPTER_OPTIONAL = {"formats"}
ADAPTER_KEYS = ADAPTER_REQUIRED | ADAPTER_OPTIONAL
LOSS_REQUIRED = {"field", "loss", "reason", "impact"}
LOSS_KEYS = LOSS_REQUIRED | {"severity"}
CASE_REQUIRED = {"case_id", "sample", "sample_digest", "status"}
CASE_KEYS = CASE_REQUIRED | {"tested_at", "feature"}
COUNTS_KEYS = {"adapters", "formats", "import", "export", "both", "lossy_fields", "cases"}
SUMMARY_KEYS = {"pass", "fail", "not_tested"}


# ---------------------------------------------------------------- 基础
def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _hex64(value: Any) -> bool:
    return isinstance(value, str) and bool(HEX64_RE.fullmatch(value))


def _issue(code: str, kind: str, message: str, path: str = "/") -> dict:
    return {"code": code, "kind": kind, "message": message, "path": path}


def _err(code: str, message: str, *, path: str | None = None, result: Any = None) -> None:
    raise AppError(code, message=message, result=result, path=path)


def _valid_at(value: Any) -> bool:
    if not isinstance(value, str) or not AT_RE.fullmatch(value):
        return False
    try:
        datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ")
    except ValueError:
        return False
    return True


def _text(value: Any, max_len: int = 500) -> bool:
    if not isinstance(value, str) or not (1 <= len(value) <= max_len):
        return False
    return not any(ch in value for ch in CTRL)


def _semver_ok(value: Any) -> bool:
    if not isinstance(value, str) or len(value) > 64:
        return False
    m = SEMVER_RE.fullmatch(value)
    if m is None:
        return False
    pre = m.group(4)
    if pre is not None:
        for part in pre.split("."):
            if part.isdigit() and len(part) > 1 and part[0] == "0":
                return False
    return True


def _safe_sample(value: Any) -> bool:
    if not isinstance(value, str) or len(value) > 256 or "\\" in value:
        return False
    if value.startswith("/"):
        return False
    parts = value.split("/")
    if any(p in ("", ".", "..") for p in parts):
        return False
    return bool(SAMPLE_RE.fullmatch(value))


def _norm_expect(raw: Any) -> str | None:
    if raw is None:
        return None
    if not isinstance(raw, str) or not HEX64_RE.fullmatch(raw):
        _err("NF-AMX-001", "--expect-digest 必须是 64 位小写十六进制 sha256（实际 %r）" % (raw,), path="$.expect_digest")
    return raw


# ---------------------------------------------------------------- 路径
def default_matrix_path() -> Path:
    return Path(__file__).resolve().parents[2] / "fixtures" / "adapter_matrix" / "matrix.json"


def resolve_matrix(override: str | Path | None = None) -> Path:
    if override:
        return Path(override).expanduser().resolve()
    return default_matrix_path()


def resolve_samples(override: str | Path | None, matrix_path: Path) -> Path:
    if override:
        return Path(override).expanduser().resolve()
    return matrix_path.parent


def _paths(matrix: str | Path | None, samples: str | Path | None) -> tuple[Path, Path]:
    mp = resolve_matrix(matrix)
    return mp, resolve_samples(samples, mp)


# ---------------------------------------------------------------- 推导
def _case_counts(adapter: dict) -> dict:
    cases = adapter["tested_cases"]
    passed = sum(1 for c in cases if c["status"] == "passed")
    failed = sum(1 for c in cases if c["status"] == "failed")
    return {"passed": passed, "failed": failed, "not_tested": len(cases) - passed - failed, "total": len(cases)}


def _tested_status(adapter: dict) -> str:
    counts = _case_counts(adapter)
    if counts["failed"] > 0:
        return "fail"
    if counts["passed"] > 0:
        return "pass"
    return "not_tested"


def _expected_counts(adapters: list[dict]) -> dict:
    return {
        "adapters": len(adapters),
        "formats": len({a["format"] for a in adapters}),
        "import": sum(1 for a in adapters if a["direction"] == "import"),
        "export": sum(1 for a in adapters if a["direction"] == "export"),
        "both": sum(1 for a in adapters if a["direction"] == "both"),
        "lossy_fields": sum(len(a["lossy_fields"]) for a in adapters),
        "cases": sum(len(a["tested_cases"]) for a in adapters),
    }


def _expected_summary(adapters: list[dict]) -> dict:
    out = {"pass": 0, "fail": 0, "not_tested": 0}
    for a in adapters:
        out[_tested_status(a)] += 1
    return out


def _enrich_adapter(a: dict) -> dict:
    out = {k: a[k] for k in ("id", "format", "adapter_version", "direction")}
    if "formats" in a:
        out["formats"] = a["formats"]
    out["supported_fields"] = a["supported_fields"]
    out["lossy_fields"] = a["lossy_fields"]
    out["tested_cases"] = a["tested_cases"]
    out["tested_status"] = _tested_status(a)
    out["case_counts"] = _case_counts(a)
    return out


# ---------------------------------------------------------------- 校验
def _validate_list_fields(value: Any, path: str, issues: list[dict], *, min_items: int, max_items: int) -> list[str]:
    out: list[str] = []
    if not isinstance(value, list):
        issues.append(_issue("fields_not_array", "invalid", "字段列表必须是数组", path))
        return out
    if not (min_items <= len(value) <= max_items):
        issues.append(_issue("fields_length_invalid", "invalid", "字段列表长度须在 %d..%d" % (min_items, max_items), path))
    for j, v in enumerate(value):
        if not isinstance(v, str) or not FIELD_RE.fullmatch(v):
            issues.append(_issue("field_name_invalid", "invalid", "字段名非法：%r（须小写字母开头，仅小写字母/数字/下划线，<=64）" % (v,), "%s/%d" % (path, j)))
        else:
            out.append(v)
    if len(set(out)) != len(out):
        issues.append(_issue("fields_duplicate", "invalid", "字段列表存在重复项", path))
    if out != sorted(out):
        issues.append(_issue("fields_unsorted", "invalid", "字段列表必须按字典序升序排列且唯一", path))
    return out


def _validate_lossy(value: Any, path: str, issues: list[dict]) -> list[str]:
    out: list[str] = []
    if not isinstance(value, list):
        issues.append(_issue("lossy_fields_not_array", "invalid", "lossy_fields 必须是数组", path))
        return out
    if len(value) > MAX_LOSSY:
        issues.append(_issue("lossy_fields_too_many", "invalid", "lossy_fields 超过 %d" % MAX_LOSSY, path))
    for j, item in enumerate(value):
        p = "%s/%d" % (path, j)
        if not isinstance(item, dict):
            issues.append(_issue("lossy_item_shape_invalid", "invalid", "lossy_fields 项必须是对象", p))
            continue
        missing = sorted(LOSS_REQUIRED - set(item))
        extra = sorted(set(item) - LOSS_KEYS)
        if missing or extra:
            issues.append(_issue("lossy_item_keys_invalid", "invalid", "lossy_fields 项字段非法：缺 %s 多 %s" % (missing, extra), p))
        f = item.get("field")
        if not isinstance(f, str) or not FIELD_RE.fullmatch(f):
            issues.append(_issue("lossy_field_invalid", "invalid", "lossy field 名非法：%r" % (f,), p + "/field"))
        else:
            out.append(f)
        if not isinstance(item.get("loss"), str) or not TOKEN_RE.fullmatch(item.get("loss", "")):
            issues.append(_issue("loss_kind_invalid", "invalid", "loss 必须是小写 token（如 dropped/normalized/flattened）", p + "/loss"))
        if not _text(item.get("reason"), 500):
            issues.append(_issue("loss_reason_invalid", "invalid", "reason 必须是非空单行文本（<=500，禁 CR/LF/NUL）", p + "/reason"))
        if not isinstance(item.get("impact"), str) or not TOKEN_RE.fullmatch(item.get("impact", "")):
            issues.append(_issue("loss_impact_invalid", "invalid", "impact 必须是小写 token（如 review_comments_lost）", p + "/impact"))
        if "severity" in item and item.get("severity") not in SEVERITIES:
            issues.append(_issue("loss_severity_invalid", "invalid", "severity 只能是 low|medium|high", p + "/severity"))
    if len(set(out)) != len(out):
        issues.append(_issue("lossy_fields_duplicate", "invalid", "lossy_fields 存在重复 field", path))
    if out != sorted(out):
        issues.append(_issue("lossy_fields_unsorted", "invalid", "lossy_fields 必须按 field 字典序升序排列", path))
    return out


def _validate_cases(value: Any, path: str, issues: list[dict]) -> None:
    if not isinstance(value, list):
        issues.append(_issue("tested_cases_not_array", "invalid", "tested_cases 必须是数组", path))
        return
    if len(value) > MAX_CASES:
        issues.append(_issue("tested_cases_too_many", "invalid", "tested_cases 超过 %d" % MAX_CASES, path))
    ids: list[str] = []
    for j, item in enumerate(value):
        p = "%s/%d" % (path, j)
        if not isinstance(item, dict):
            issues.append(_issue("case_shape_invalid", "invalid", "tested_cases 项必须是对象", p))
            continue
        missing = sorted(CASE_REQUIRED - set(item))
        extra = sorted(set(item) - CASE_KEYS)
        if missing or extra:
            issues.append(_issue("case_keys_invalid", "invalid", "tested_cases 项字段非法：缺 %s 多 %s" % (missing, extra), p))
        cid = item.get("case_id")
        if not isinstance(cid, str) or not CASE_ID_RE.fullmatch(cid):
            issues.append(_issue("case_id_invalid", "invalid", "case_id 非法：%r" % (cid,), p + "/case_id"))
        else:
            ids.append(cid)
        sample = item.get("sample")
        if not _safe_sample(sample):
            issues.append(_issue("sample_path_invalid", "invalid", "sample 必须是样例基准目录内的安全相对路径（禁绝对路径/反斜杠/../空段）：%r" % (sample,), p + "/sample"))
        if not _hex64(item.get("sample_digest")):
            issues.append(_issue("sample_digest_invalid", "invalid", "sample_digest 必须是 64 位小写十六进制 sha256", p + "/sample_digest"))
        status = item.get("status")
        if status not in STATUSES:
            issues.append(_issue("case_status_invalid", "invalid", "status 只能是 passed|failed|not_tested", p + "/status"))
        if "tested_at" in item and not _valid_at(item.get("tested_at")):
            issues.append(_issue("case_tested_at_invalid", "invalid", "tested_at 必须是 UTC YYYY-MM-DDTHH:MM:SSZ", p + "/tested_at"))
        if status == "not_tested" and "tested_at" in item:
            issues.append(_issue("case_not_tested_has_tested_at", "invalid", "status=not_tested 的样例不能带 tested_at", p + "/tested_at"))
        if "feature" in item and not _text(item.get("feature"), 120):
            issues.append(_issue("case_feature_invalid", "invalid", "feature 必须是非空单行文本（<=120）", p + "/feature"))
    if len(set(ids)) != len(ids):
        issues.append(_issue("case_id_duplicate", "invalid", "同一适配器内 case_id 不得重复", path))


def _validate_adapter(a: Any, i: int, issues: list[dict]) -> None:
    p = "/adapters/%d" % i
    if not isinstance(a, dict):
        issues.append(_issue("adapter_shape_invalid", "invalid", "adapter 必须是对象", p))
        return
    missing = sorted(ADAPTER_REQUIRED - set(a))
    extra = sorted(set(a) - ADAPTER_KEYS)
    if missing or extra:
        issues.append(_issue("adapter_keys_invalid", "invalid", "adapter 字段非法：缺 %s 多 %s" % (missing, extra), p))
    aid = a.get("id")
    if not isinstance(aid, str) or len(aid) > 64 or not ADAPTER_ID_RE.fullmatch(aid):
        issues.append(_issue("adapter_id_invalid", "invalid", "adapter id 非法：%r（小写字母开头，仅小写字母/数字/._-，<=64）" % (aid,), p + "/id"))
    fmt = a.get("format")
    if not isinstance(fmt, str) or not FORMAT_RE.fullmatch(fmt):
        issues.append(_issue("format_invalid", "invalid", "format 非法：%r（小写字母/数字/._+-，<=32）" % (fmt,), p + "/format"))
    if "formats" in a:
        fmts = a.get("formats")
        if not isinstance(fmts, list) or not (1 <= len(fmts) <= 8):
            issues.append(_issue("formats_invalid", "invalid", "formats 必须是 1..8 项的数组", p + "/formats"))
        else:
            for j, f in enumerate(fmts):
                if not isinstance(f, str) or not FORMAT_RE.fullmatch(f):
                    issues.append(_issue("format_invalid", "invalid", "formats 项非法：%r" % (f,), "%s/formats/%d" % (p, j)))
            if len(set(x for x in fmts if isinstance(x, str))) != len(fmts):
                issues.append(_issue("formats_duplicate", "invalid", "formats 不得重复", p + "/formats"))
            if isinstance(fmt, str) and fmt not in fmts:
                issues.append(_issue("formats_missing_primary", "invalid", "formats 必须包含主 format", p + "/formats"))
    if not _semver_ok(a.get("adapter_version")):
        issues.append(_issue("adapter_version_invalid", "invalid", "adapter_version 必须是合法 SemVer：%r" % (a.get("adapter_version"),), p + "/adapter_version"))
    if a.get("direction") not in DIRECTIONS:
        issues.append(_issue("direction_invalid", "invalid", "direction 只能是 import|export|both", p + "/direction"))
    supported = _validate_list_fields(a.get("supported_fields"), p + "/supported_fields", issues, min_items=1, max_items=MAX_FIELDS)
    lossy = _validate_lossy(a.get("lossy_fields"), p + "/lossy_fields", issues)
    overlap = sorted(set(supported) & set(lossy))
    if overlap:
        issues.append(_issue("supported_lossy_overlap", "invalid", "同一字段不能既 supported 又 lossy：%s" % overlap, p))
    _validate_cases(a.get("tested_cases"), p + "/tested_cases", issues)


def _validate_matrix(m: Any) -> list[dict]:
    issues: list[dict] = []
    if not isinstance(m, dict):
        return [_issue("matrix_shape_invalid", "invalid", "矩阵顶层必须是 JSON 对象", "/")]
    missing = sorted(TOP_KEYS - set(m))
    extra = sorted(set(m) - TOP_KEYS)
    if missing or extra:
        issues.append(_issue("matrix_keys_invalid", "invalid", "矩阵字段非法：缺 %s 多 %s" % (missing, extra), "/"))
    if m.get("schema") != MATRIX_SCHEMA:
        issues.append(_issue("matrix_schema_invalid", "invalid", "schema 必须是 %s" % MATRIX_SCHEMA, "/schema"))
    mid = m.get("id")
    if not isinstance(mid, str) or not MATRIX_ID_RE.fullmatch(mid):
        issues.append(_issue("matrix_id_invalid", "invalid", "矩阵 id 非法：%r（admx_ 开头，小写字母/数字/_/-，<=53）" % (mid,), "/id"))
    if not _semver_ok(m.get("version")):
        issues.append(_issue("matrix_version_invalid", "invalid", "矩阵 version 必须是合法 SemVer：%r" % (m.get("version"),), "/version"))
    if not _valid_at(m.get("generated_at")):
        issues.append(_issue("generated_at_invalid", "invalid", "generated_at 必须是 UTC YYYY-MM-DDTHH:MM:SSZ", "/generated_at"))
    adapters = m.get("adapters")
    if not isinstance(adapters, list) or not (1 <= len(adapters) <= MAX_ADAPTERS):
        issues.append(_issue("adapters_invalid", "invalid", "adapters 必须是 1..%d 项的数组" % MAX_ADAPTERS, "/adapters"))
        adapters = []
    for i, a in enumerate(adapters):
        _validate_adapter(a, i, issues)
    if not issues:
        ids = [a["id"] for a in adapters]
        if len(set(ids)) != len(ids):
            issues.append(_issue("adapter_id_duplicate", "invalid", "adapter id 不得重复", "/adapters"))
        keys = [(a["format"], a["direction"], a["adapter_version"]) for a in adapters]
        if len(set(keys)) != len(keys):
            issues.append(_issue("adapter_version_duplicate", "invalid", "同一 format+direction+adapter_version 不得重复登记", "/adapters"))
        expected_counts = _expected_counts(adapters)
        if m.get("counts") != expected_counts:
            issues.append(_issue("counts_mismatch", "invalid", "counts 必须等于按 adapters 复算的值 %s（实际 %r）" % (expected_counts, m.get("counts")), "/counts"))
        expected_summary = _expected_summary(adapters)
        if m.get("summary") != expected_summary:
            issues.append(_issue("summary_mismatch", "invalid", "summary 必须等于按样例状态推导的值 %s（实际 %r）" % (expected_summary, m.get("summary")), "/summary"))
    try:
        expected_digest = digest({k: v for k, v in m.items() if k != "matrix_digest"})
    except (CanonicalError, TypeError, ValueError) as exc:
        issues.append(_issue("matrix_not_canonicalizable", "invalid", "矩阵不可 canonical 化：%s" % exc, "/"))
    else:
        if m.get("matrix_digest") != expected_digest:
            issues.append(_issue("matrix_digest_mismatch", "invalid", "matrix_digest 与去摘要矩阵的 canonical sha256 不符（被篡改）", "/matrix_digest"))
    return issues


# ---------------------------------------------------------------- 样例校验
def _verify_samples(m: dict, samples_root: Path) -> list[dict]:
    issues: list[dict] = []
    try:
        root_resolved = samples_root.resolve()
    except OSError:
        root_resolved = samples_root
    for i, a in enumerate(m["adapters"]):
        for j, c in enumerate(a["tested_cases"]):
            p = "/adapters/%d/tested_cases/%d/sample" % (i, j)
            target = samples_root / c["sample"]
            try:
                resolved = target.resolve()
                resolved.relative_to(root_resolved)
            except (OSError, ValueError):
                issues.append(_issue("sample_path_escape", "invalid", "样例路径越出样例基准目录：%s" % c["sample"], p))
                continue
            if not target.exists():
                issues.append(_issue("sample_missing", "stale", "测试样例不存在：%s（%s）" % (c["sample"], target), p))
                continue
            if not target.is_file():
                issues.append(_issue("sample_unreadable", "stale", "测试样例不是普通文件：%s" % c["sample"], p))
                continue
            try:
                if target.stat().st_size > MAX_SAMPLE_BYTES:
                    issues.append(_issue("sample_too_large", "stale", "测试样例超过 %d 字节：%s" % (MAX_SAMPLE_BYTES, c["sample"]), p))
                    continue
                data = target.read_bytes()
            except OSError as exc:
                issues.append(_issue("sample_unreadable", "stale", "测试样例不可读：%s（%s）" % (c["sample"], exc), p))
                continue
            actual = sha256_hex(data)
            if actual != c["sample_digest"]:
                issues.append(_issue("sample_digest_mismatch", "stale", "测试样例字节已变化：%s（matrix pin=%s，实际 sha256=%s）" % (c["sample"], c["sample_digest"], actual), p))
    return issues


def inspect_matrix_bytes(raw: bytes, samples_root: Path) -> tuple[dict | None, list[dict]]:
    """校验矩阵原始字节 + 样例；返回 (matrix|None, issues)。不读 --matrix 路径以外的东西。"""
    if len(raw) > MAX_MATRIX_BYTES:
        return None, [_issue("matrix_too_large", "invalid", "矩阵超过 %d 字节" % MAX_MATRIX_BYTES, "/")]
    if raw.startswith(BOM) or CRB in raw:
        return None, [_issue("matrix_encoding_invalid", "invalid", "矩阵必须 UTF-8 无 BOM 且 LF 换行", "/")]
    try:
        m = loads_strict(raw)
    except Exception as exc:
        return None, [_issue("matrix_parse_error", "invalid", "矩阵不是严格 JSON：%s" % exc, "/")]
    if not isinstance(m, dict):
        return None, [_issue("matrix_shape_invalid", "invalid", "矩阵顶层必须是 JSON 对象", "/")]
    issues = _validate_matrix(m)
    if not issues:
        try:
            canon = canonical_bytes(m) + NLB
        except (CanonicalError, TypeError, ValueError) as exc:
            issues.append(_issue("matrix_noncanonical", "invalid", "矩阵不可 canonical 化：%s" % exc, "/"))
        else:
            if raw != canon:
                issues.append(_issue("matrix_bytes_noncanonical", "invalid", "矩阵原始字节不是 canonical JSON + LF（被重排/改空白/BOM/CRLF 或非本工具写入）", "/"))
        if not issues:
            issues.extend(_verify_samples(m, samples_root))
    return m, issues


# ---------------------------------------------------------------- 报告 + 读取
def _build_report(m: Any, issues: list[dict]) -> dict:
    invalid = [i for i in issues if i.get("kind") == "invalid"]
    stale = [i for i in issues if i.get("kind") == "stale"]
    state = "invalid" if invalid else ("stale" if stale else "current")
    adapters = m.get("adapters") if isinstance(m, dict) and isinstance(m.get("adapters"), list) else []
    adapters = [a for a in adapters if isinstance(a, dict)]
    formats = {a.get("format") for a in adapters if isinstance(a.get("format"), str)}
    cases = [c for a in adapters if isinstance(a.get("tested_cases"), list) for c in a["tested_cases"] if isinstance(c, dict)]
    statuses = [c.get("status") for c in cases]
    lossy = sum(len(a.get("lossy_fields", [])) for a in adapters if isinstance(a.get("lossy_fields"), list))
    counts = {
        "adapters": len(adapters),
        "formats": len(formats),
        "cases": len(cases),
        "passed": statuses.count("passed"),
        "failed": statuses.count("failed"),
        "not_tested": statuses.count("not_tested"),
        "lossy_fields": lossy,
        "issues": len(issues),
        "invalid": len(invalid),
        "stale": len(stale),
    }
    body = {
        "schema": VERIFY_SCHEMA,
        "id": m.get("id") if isinstance(m, dict) and isinstance(m.get("id"), str) else None,
        "state": state,
        "verified": state == "current",
        "scope": "adapter-matrix",
        "counts": counts,
        "issues": issues,
        "matrix_digest": m.get("matrix_digest") if isinstance(m, dict) and _hex64(m.get("matrix_digest")) else None,
    }
    body["verify_digest"] = digest(body)
    return body


def _first_message(report: dict) -> str:
    issues = report.get("issues") or []
    if not issues:
        return "无 issue"
    return "%s：%s" % (issues[0].get("code"), issues[0].get("message"))


def _read_matrix_raw(matrix_path: Path) -> bytes:
    try:
        if not matrix_path.exists():
            _err("NF-AMX-002", "适配器矩阵不存在：%s（检查 --matrix 或 app/fixtures/adapter_matrix/matrix.json）" % matrix_path)
        if not matrix_path.is_file():
            _err("NF-AMX-003", "适配器矩阵路径不是普通文件：%s" % matrix_path)
        return matrix_path.read_bytes()
    except AppError:
        raise
    except OSError as exc:
        _err("NF-AMX-001", "读取适配器矩阵失败：%s（%s）" % (matrix_path, exc))
    raise AssertionError("unreachable")


def _load_verified(matrix: str | Path | None, samples: str | Path | None, expect_digest: Any) -> tuple[dict, dict]:
    mp, sp = _paths(matrix, samples)
    expect = _norm_expect(expect_digest)
    raw = _read_matrix_raw(mp)
    m, issues = inspect_matrix_bytes(raw, sp)
    report = _build_report(m, issues)
    if expect is not None and report["state"] == "current" and report["matrix_digest"] != expect:
        report = _build_report(m, issues + [_issue("expected_digest_mismatch", "stale", "--expect-digest 与当前 matrix_digest 不符（旧摘要/已变化）", "/matrix_digest")])
    if report["state"] == "invalid":
        _err("NF-AMX-003", "适配器矩阵完整性无效（%s）；零写不修复，先 nf adapter-matrix verify" % _first_message(report), result=report)
    if report["state"] == "stale":
        _err("NF-AMX-004", "适配器矩阵已 stale（%s）；零写不修复，先 nf adapter-matrix verify" % _first_message(report), result=report)
    if m is None:
        _err("NF-AMX-003", "适配器矩阵无效", result=report)
    return m, report


# ---------------------------------------------------------------- 只读命令
def show(*, matrix: str | Path | None = None, samples: str | Path | None = None, expect_digest: Any = None) -> dict:
    """校验矩阵与全部样例后返回完整 nf-adapter-matrix/1 文档（show 结果就是矩阵本身）。"""
    m, _ = _load_verified(matrix, samples, expect_digest)
    return m


def list_adapters(*, matrix: str | Path | None = None, samples: str | Path | None = None, expect_digest: Any = None) -> dict:
    m, _ = _load_verified(matrix, samples, expect_digest)
    items = []
    for a in sorted(m["adapters"], key=lambda x: x["id"]):
        items.append({
            "id": a["id"],
            "format": a["format"],
            "formats": a.get("formats", [a["format"]]),
            "adapter_version": a["adapter_version"],
            "direction": a["direction"],
            "supported_count": len(a["supported_fields"]),
            "lossy_count": len(a["lossy_fields"]),
            "case_counts": _case_counts(a),
            "tested_status": _tested_status(a),
        })
    body = {
        "schema": LIST_SCHEMA,
        "id": m["id"],
        "version": m["version"],
        "generated_at": m["generated_at"],
        "count": len(items),
        "adapters": items,
        "summary": m["summary"],
        "counts": m["counts"],
        "matrix_digest": m["matrix_digest"],
    }
    body["list_digest"] = digest(body)
    return body


def _matching(m: dict, fmt: Any, direction: Any) -> list[dict]:
    if not isinstance(fmt, str) or not FORMAT_RE.fullmatch(fmt):
        _err("NF-AMX-001", "--format 非法：%r（小写字母/数字/._+-，<=32）" % (fmt,), path="$.format")
    if direction is not None and direction not in QUERY_DIRECTIONS:
        _err("NF-AMX-001", "--direction 只能是 import 或 export（实际 %r）" % (direction,), path="$.direction")
    out = []
    for a in m["adapters"]:
        names = set(a.get("formats", [])) | {a["format"]}
        if fmt not in names:
            continue
        if direction is not None and a["direction"] not in (direction, "both"):
            continue
        out.append(a)
    out.sort(key=lambda x: (x["format"], x["id"]))
    return out


def query(fmt: str, *, direction: str | None = None, matrix: str | Path | None = None,
          samples: str | Path | None = None, expect_digest: Any = None) -> dict:
    m, _ = _load_verified(matrix, samples, expect_digest)
    matched = _matching(m, fmt, direction)
    if not matched:
        known = ", ".join(sorted({f for a in m["adapters"] for f in (set(a.get("formats", [])) | {a["format"]})}))
        _err("NF-AMX-002", "未找到适配器（not_found）：format=%r direction=%r；已登记格式：%s" % (fmt, direction, known))
    adapters = [_enrich_adapter(a) for a in matched]
    body = {
        "schema": QUERY_SCHEMA,
        "query": {"format": fmt, "direction": direction},
        "count": len(adapters),
        "adapters": adapters,
        "matrix_digest": m["matrix_digest"],
    }
    body["query_digest"] = digest(body)
    return body


def _parse_fields(raw: Any) -> list[str]:
    if isinstance(raw, str):
        parts = raw.split(",")
    elif isinstance(raw, (list, tuple)):
        parts = list(raw)
    else:
        _err("NF-AMX-001", "--fields 必须是逗号分隔的字段名列表", path="$.fields")
    out: list[str] = []
    for item in parts:
        if not isinstance(item, str):
            _err("NF-AMX-001", "--fields 含非字符串项：%r" % (item,), path="$.fields")
        token = item.strip()
        if not token:
            _err("NF-AMX-001", "--fields 含空字段名（应形如 a,b,c）", path="$.fields")
        if not FIELD_RE.fullmatch(token):
            _err("NF-AMX-001", "--fields 字段名非法：%r（须小写字母开头，仅小写字母/数字/下划线，<=64）" % (token,), path="$.fields")
        if token not in out:
            out.append(token)
    if not out:
        _err("NF-AMX-001", "--fields 至少给出一个字段名", path="$.fields")
    if len(out) > 64:
        _err("NF-AMX-001", "--fields 超过 64 个字段", path="$.fields")
    return out


def _loss_entry(loss: dict, adapter_id: str) -> dict:
    entry = {"field": loss["field"], "loss": loss["loss"], "reason": loss["reason"], "impact": loss["impact"], "adapter": adapter_id}
    if "severity" in loss:
        entry["severity"] = loss["severity"]
    return entry


def _loss_message(lost: list[dict], unknown: list[str], multi: bool) -> str:
    if lost:
        parts = []
        for e in lost:
            item = "%s（%s：%s）" % (e["field"], e["loss"], e["reason"])
            if multi:
                item = "[%s] %s" % (e["adapter"], item)
            parts.append(item)
        message = "丢字段先告知：将丢失 %d 项：%s。不会静默丢弃。" % (len(lost), "；".join(parts))
        if unknown:
            message += "另有未知字段（矩阵未声明，不保证保留）：%s。" % ", ".join(unknown)
        return message
    if unknown:
        return "未声明丢字段；但以下字段未被匹配适配器全部声明支持（未知，不保证保留）：%s。请先确认。" % ", ".join(unknown)
    return "无丢字段声明：请求字段均受匹配适配器支持，不会静默丢失。"


def loss_check(fmt: str, fields: Any, *, direction: str | None = None, matrix: str | Path | None = None,
               samples: str | Path | None = None, expect_digest: Any = None) -> dict:
    m, _ = _load_verified(matrix, samples, expect_digest)
    requested = _parse_fields(fields)
    matched = _matching(m, fmt, direction)
    if not matched:
        known = ", ".join(sorted({f for a in m["adapters"] for f in (set(a.get("formats", [])) | {a["format"]})}))
        _err("NF-AMX-002", "未找到适配器（not_found）：format=%r direction=%r；已登记格式：%s" % (fmt, direction, known))
    maps = []
    for a in matched:
        loss_map = {l["field"]: l for l in a["lossy_fields"]}
        support = set(a["supported_fields"])
        maps.append((a, support, loss_map))
    lost_fields: list[dict] = []
    supported_fields: list[str] = []
    unknown_fields: list[str] = []
    for field in requested:
        lost_here = []
        for a, support, loss_map in maps:
            if field in loss_map:
                lost_here.append(_loss_entry(loss_map[field], a["id"]))
        if lost_here:
            lost_fields.extend(lost_here)
        elif all(field in support for _, support, _ in maps):
            supported_fields.append(field)
        else:
            unknown_fields.append(field)
    adapters = []
    for a, support, loss_map in maps:
        a_lost = [_loss_entry(loss_map[f], a["id"]) for f in requested if f in loss_map]
        a_supported = [f for f in requested if f in support and f not in loss_map]
        a_unknown = [f for f in requested if f not in support and f not in loss_map]
        adapters.append({
            "id": a["id"], "adapter_version": a["adapter_version"], "direction": a["direction"],
            "tested_status": _tested_status(a), "supported_fields": a_supported,
            "lost_fields": a_lost, "unknown_fields": a_unknown,
        })
    multi = len(matched) > 1
    message = _loss_message(lost_fields, unknown_fields, multi)
    body = {
        "schema": LOSS_SCHEMA,
        "format": fmt,
        "direction": direction,
        "adapter_ids": [a["id"] for a, _, _ in maps],
        "requested_fields": requested,
        "supported_fields": supported_fields,
        "lost_fields": lost_fields,
        "unknown_fields": unknown_fields,
        "has_loss": bool(lost_fields),
        "warning": bool(lost_fields or unknown_fields),
        "safe": not lost_fields and not unknown_fields,
        "message": message,
        "adapters": adapters,
        "matrix_digest": m["matrix_digest"],
    }
    body["loss_check_digest"] = digest(body)
    return body


def report(*, matrix: str | Path | None = None, samples: str | Path | None = None, expect_digest: Any = None) -> dict:
    m, _ = _load_verified(matrix, samples, expect_digest)
    adapters = [_enrich_adapter(a) for a in sorted(m["adapters"], key=lambda x: x["id"])]
    totals = {"total": 0, "passed": 0, "failed": 0, "not_tested": 0}
    for a in adapters:
        for k in ("passed", "failed", "not_tested", "total"):
            totals[k] += a["case_counts"][k]
    body = {
        "schema": REPORT_SCHEMA,
        "id": m["id"],
        "version": m["version"],
        "generated_at": m["generated_at"],
        "count": len(adapters),
        "adapters": adapters,
        "summary": m["summary"],
        "counts": m["counts"],
        "cases": totals,
        "matrix_digest": m["matrix_digest"],
    }
    body["report_digest"] = digest(body)
    return body


def _adapter_roots_for(mp: Path, sp: Path) -> list[Path]:
    """只读发现 matrix/samples 邻近的 V6-64 adapter store（root/adapters/<id>/package.json）。"""
    cands: list[Path] = []
    for c in (mp.parent, sp.parent, sp, sp.parent.parent):
        try:
            cc = c.resolve()
        except OSError:
            cc = c
        if cc not in cands and (cc / "adapters").is_dir():
            cands.append(cc)
    return cands


def _load_store_packages(roots: list[Path]) -> list[dict]:
    out: list[dict] = []
    for root in roots:
        adir = root / "adapters"
        try:
            dirs = sorted(p for p in adir.iterdir() if p.is_dir() and (p / "package.json").is_file())
        except OSError:
            continue
        for d in dirs:
            try:
                _doc, norm, _path = adapter_engine.load_package(root, d.name)
            except Exception:  # noqa: BLE001 - 坏/不合法包不参与真实执行
                continue
            out.append({"root": root, "id": d.name, "format": norm["format"],
                        "direction": norm["direction"], "adapter_digest": norm["adapter_digest"],
                        "contract_version": norm["contract_version"]})
    out.sort(key=lambda p: (p["id"], p["format"], p["direction"], str(p["root"])))
    return out


def _match_package(packages: list[dict], matrix_adapter: dict) -> dict | None:
    fmts = {matrix_adapter["format"]} | set(matrix_adapter.get("formats") or [])
    direction = matrix_adapter["direction"]
    matched = []
    for p in packages:
        if p["format"] not in fmts:
            continue
        if direction == "both":
            if p["direction"] != "both":
                continue
        elif p["direction"] not in (direction, "both"):
            continue
        matched.append(p)
    if not matched:
        return None
    for p in matched:
        if p["id"] == matrix_adapter["id"]:
            return p
    return matched[0]


def _case_error(code: str, message: str, path: str = "$") -> dict:
    return {"code": str(code)[:120], "message": str(message)[:600], "path": str(path)[:400]}


def _run_matrix_case(pkg: dict | None, direction: str, data: bytes) -> dict:
    """真实调用 V6-64 adapter.run_adapter；返回 executed/verdict/output_digest/error。"""
    if pkg is None:
        return {"executed": False, "verdict": "not_tested", "output_digest": None, "error": None}
    try:
        try:
            value = loads_strict(data)
        except (CanonicalError, ValueError):
            value = data.decode("utf-8")
    except UnicodeDecodeError as exc:
        return {"executed": True, "verdict": "failed", "output_digest": None,
                "error": _case_error("sample_decode_error", str(exc), "$.sample")}
    try:
        if direction == "both":
            r1 = adapter_engine.run_adapter(pkg["root"], pkg["id"], "import", value)
            r2 = adapter_engine.run_adapter(pkg["root"], pkg["id"], "export", r1["output"])
            r3 = adapter_engine.run_adapter(pkg["root"], pkg["id"], "import", r2["output"])
            if r3["output"] != r1["output"]:
                return {"executed": True, "verdict": "failed", "output_digest": None,
                        "error": _case_error("roundtrip_mismatch", "import→export→import 末态与首态不相等", "$.round_trip")}
            out = r3["output"]
        else:
            res = adapter_engine.run_adapter(pkg["root"], pkg["id"], direction, value)
            out = res["output"]
        return {"executed": True, "verdict": "passed", "output_digest": digest(out), "error": None}
    except adapter_engine.AdapterError as exc:
        return {"executed": True, "verdict": "failed", "output_digest": None,
                "error": _case_error(exc.code, exc.message, exc.path)}
    except Exception as exc:  # noqa: BLE001 - 真实执行异常如实入报告，不伪造
        return {"executed": True, "verdict": "failed", "output_digest": None,
                "error": _case_error("adapter_exception", type(exc).__name__ + ": " + str(exc), "$")}


def test_report(*, matrix: str | Path | None = None, samples: str | Path | None = None, expect_digest: Any = None) -> dict:
    """只读测试报告回执（真实执行）：发现邻近 V6-64 adapter store，逐 case 真实跑 import/export/roundtrip；
    无匹配 adapter 的 case 诚实 not_tested；verdict 完全来自真实执行结果。"""
    m, _ = _load_verified(matrix, samples, expect_digest)
    mp, sp = _paths(matrix, samples)
    packages = _load_store_packages(_adapter_roots_for(mp, sp))
    rows = []
    totals = {"total": 0, "passed": 0, "failed": 0, "not_tested": 0}
    real = {"total": 0, "executed": 0, "passed": 0, "failed": 0, "not_tested": 0}
    for a in sorted(m["adapters"], key=lambda x: x["id"]):
        cases = []
        cc = _case_counts(a)
        pkg = _match_package(packages, a)
        for c in a["tested_cases"]:
            data = (sp / c["sample"]).read_bytes()
            actual = sha256_hex(data)
            declared = c["status"]
            run = _run_matrix_case(pkg, a["direction"], data)
            cases.append({
                "case_id": c["case_id"], "sample": c["sample"], "sample_sha256": actual,
                "sample_bytes": len(data), "declared_status": declared,
                "adapter_package_id": pkg["id"] if pkg is not None else None,
                "executed": run["executed"], "verdict": run["verdict"],
                "output_digest": run["output_digest"], "error": run["error"],
            })
            real["total"] += 1
            if run["executed"]:
                real["executed"] += 1
            real[run["verdict"]] += 1
        rows.append({
            "id": a["id"], "format": a["format"], "direction": a["direction"],
            "adapter_version": a["adapter_version"], "tested_status": _tested_status(a),
            "adapter_package_id": pkg["id"] if pkg is not None else None,
            "counts": cc, "cases": cases,
        })
        for k in ("total", "passed", "failed", "not_tested"):
            totals[k] += cc[k]
    if real["failed"] > 0:
        verdict = "failed"
    elif real["passed"] > 0:
        verdict = "passed"
    else:
        verdict = "not_tested"
    body: dict[str, Any] = {
        "schema": TEST_REPORT_SCHEMA,
        "id": m["id"], "version": m["version"], "generated_at": m["generated_at"],
        "matrix_digest": m["matrix_digest"],
        "execution": "real_adapter",
        "checks": ["matrix-integrity", "sample-digests", "adapter-execution"],
        "adapters": rows,
        "cases": totals,
        "real": real,
        "summary": dict(m["summary"]),
        "verdict": verdict,
    }
    body["test_report_digest"] = digest(body)
    return body

def verify(*, matrix: str | Path | None = None, samples: str | Path | None = None, expect_digest: Any = None) -> dict:
    mp, sp = _paths(matrix, samples)
    expect = _norm_expect(expect_digest)
    raw = _read_matrix_raw(mp)
    m, issues = inspect_matrix_bytes(raw, sp)
    result = _build_report(m, issues)
    if expect is not None and result["state"] == "current" and result["matrix_digest"] != expect:
        result = _build_report(m, issues + [_issue("expected_digest_mismatch", "stale", "--expect-digest 与当前 matrix_digest 不符（旧摘要/已变化）", "/matrix_digest")])
    if result["state"] == "invalid":
        _err("NF-AMX-003", "adapter-matrix verify 失败：完整性无效（%s）；零写不修复" % _first_message(result), result=result)
    if result["state"] == "stale":
        _err("NF-AMX-004", "adapter-matrix verify 失败：已 stale（%s）；零写不修复" % _first_message(result), result=result)
    return result
