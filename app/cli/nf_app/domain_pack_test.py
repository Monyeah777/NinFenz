"""V6-68 域包契约测试套件：nf pack test <dir|zip> 的只读引擎。

输入是一个可移植域包包（目录或 zip）：
- pack.json：V6-17 向导的草案记录 nf-domain-pack-draft/1（pack 清单：params/allocation/basis/files[].content+digest）；
- contract.json（可选）：作者契约声明 nf-domain-pack-contract/1（assertions/reachability/compat）。

判据单一真源：V6-17 domain_pack_wizard（_run_validators/_structural_issues，与向导 validate 同函数）、
nf-domain-pack-draft / nf-domain-pack-sample schema、V6-63 compat.negotiate、app/capability-registry.json。
只读输入包：不写回任何包内文件；向导校验器需要临时目录时用系统临时目录并在结束时清理。
"""
from __future__ import annotations

import copy
import hashlib
import json
import re
import shutil
import sys
import tempfile
import zipfile
from pathlib import Path
from typing import Any

from . import compat as compat_mod
from . import schemas
from .canonical import CanonicalError, digest_excluding, sha256_hex

REPORT_SCHEMA = "nf-domain-pack-test-report/1"
CONTRACT_SCHEMA = "nf-domain-pack-contract/1"
DRAFT_SCHEMA = "nf-domain-pack-draft/1"
SAMPLE_SCHEMA = "nf-domain-pack-sample/1"

REPO = Path(__file__).resolve().parents[3]
SCHEMA_SUBDIR = REPO / "app" / "schema" / "domain-pack-test"
REGISTRY_PATH = REPO / "app" / "capability-registry.json"

MAX_PACK_BYTES = 16 * 1024 * 1024
MAX_CONTRACT_BYTES = 1024 * 1024
DEFAULT_PROFILE = {
    "schema": "nf-consumer-profile/1",
    "id": "nf-pack-test/1",
    "supported_spec": ">=1.0.0 <2.0.0",
    "capabilities": {
        "nf.domain-pack": ">=1.0.0 <2.0.0",
        "nf.capability-index": ">=1.0.0",
        "nf.compat-negotiate": ">=1.0.0",
    },
    "supports_adapters": [],
    "legacy_read": False,
    "description": "nf pack test 内置消费方 profile（spec 1.x；三项内置能力 1.x）；可用 --profile 覆盖",
}
ASSERTION_OPS = ("equals", "not_equals", "exists", "not_exists", "in", "not_in", "contains",
                 "min_length", "max_length", "matches", "gte", "lte")
_MISSING = object()


class DomainPackTestError(Exception):
    """测试运行器域错误（输入不可读/不安全/profile 非法）；check 级失败写进报告，不抛异常。"""

    def __init__(self, code: str, message: str, path: str = "$", fix: str = "", exit_code: int = 2):
        super().__init__(message)
        self.code = code
        self.message = message
        self.path = path
        self.fix = fix or "按 nf pack test --help 与 app/schema/domain-pack-test/ 修正"
        self.exit_code = int(exit_code)


# --------------------------------------------------------------------------- 基础工具
def _pointer(parts: Any) -> str:
    out = "$"
    for part in parts:
        if isinstance(part, int):
            out += "[%d]" % part
        else:
            out += "." + str(part)
    return out


def _safe_digest(value: Any, exclude: tuple[str, ...] = ()) -> str:
    try:
        return digest_excluding(value, list(exclude))
    except (CanonicalError, TypeError, ValueError):
        body = value
        if isinstance(value, dict):
            body = {k: v for k, v in value.items() if k not in set(exclude) and k != "x-digest-exclude"}
        text = json.dumps(body, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
        return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _schema_path(pointer: str) -> str:
    """把 nf_app.schemas.validate 的 RFC6901 路径（/files/0/path）统一成 $.files[0].path。"""
    if not pointer or pointer == "/":
        return "$"
    if pointer.startswith("$"):
        return pointer
    out = "$"
    for raw in pointer.lstrip("/").split("/"):
        part = raw.replace("~1", "/").replace("~0", "~")
        out += ("[%s]" % part) if part.isdigit() else ("." + part)
    return out


def report_digest(report: dict) -> str:
    """report_digest = sha256(canonical(报告去掉 report_digest))；可复算。"""
    return _safe_digest(report, ("report_digest",))


def _json_text(value: Any, limit: int = 400) -> str:
    try:
        text = json.dumps(value, ensure_ascii=False, sort_keys=True)
    except (TypeError, ValueError):
        text = str(value)
    return text if len(text) <= limit else text[: limit - 3] + "..."


def _sub_schema(name: str) -> dict:
    return json.loads((SCHEMA_SUBDIR / (name + ".schema.json")).read_text(encoding="utf-8"))


def _sub_schema_errors(name: str, doc: Any) -> list[dict]:
    from jsonschema import Draft202012Validator

    schema = _sub_schema(name)
    out = []
    for err in Draft202012Validator(schema).iter_errors(doc):
        out.append({"path": _pointer(list(err.absolute_path)), "message": err.message})
    out.sort(key=lambda e: (e["path"], e["message"]))
    return out


def verify_report(doc: Any) -> dict:
    """校验一份已保存的测试报告：schema + report_digest 复算 + summary/ok/id 一致性。"""
    issues: list[dict] = []
    if not isinstance(doc, dict):
        issues.append({"code": "REPORT_NOT_OBJECT", "path": "$", "message": "报告顶层必须是 JSON 对象",
                       "fix": "提交 nf-domain-pack-test-report/1 对象"})
        return {"ok": False, "issues": issues, "report_digest": None, "computed": None, "checks": 0}
    for e in _sub_schema_errors("nf-domain-pack-test-report", doc):
        issues.append({"code": "REPORT_SCHEMA", "path": e["path"], "message": e["message"],
                       "fix": "按 app/schema/domain-pack-test/nf-domain-pack-test-report.schema.json 修正报告"})
    declared = doc.get("report_digest")
    computed = report_digest(doc)
    if declared != computed:
        issues.append({"code": "REPORT_DIGEST_MISMATCH", "path": "$.report_digest",
                       "message": "report_digest 与报告内容复算不符（被改或过期）：declared=%r computed=%r" % (declared, computed),
                       "fix": "不要手改报告；用 nf pack test 重新生成，或只把 report_digest 换成复算值后再核对 summary/checks"})
    checks = doc.get("checks")
    if isinstance(checks, list):
        ids = [c.get("id") for c in checks if isinstance(c, dict)]
        if len(ids) != len(set(ids)):
            issues.append({"code": "REPORT_DUPLICATE_CHECK_ID", "path": "$.checks",
                           "message": "checks[].id 有重复", "fix": "每个 check id 必须唯一"})
        counts = {
            "total": len(checks),
            "passed": sum(1 for c in checks if isinstance(c, dict) and c.get("status") == "pass"),
            "failed": sum(1 for c in checks if isinstance(c, dict) and c.get("status") == "fail"),
            "skipped": sum(1 for c in checks if isinstance(c, dict) and c.get("status") == "skip"),
        }
        if doc.get("summary") != counts:
            issues.append({"code": "REPORT_SUMMARY_MISMATCH", "path": "$.summary",
                           "message": "summary 与 checks 计数不一致：declared=%s computed=%s" % (_json_text(doc.get("summary")), _json_text(counts)),
                           "fix": "按 checks 重算 summary；不要手改计数"})
        expect_ok = counts["failed"] == 0 and counts["total"] > 0
        if doc.get("ok") is not expect_ok:
            issues.append({"code": "REPORT_OK_MISMATCH", "path": "$.ok",
                           "message": "ok 必须等价于 failed==0 且 total>0（期望 %s）" % expect_ok,
                           "fix": "由 checks/summary 重算 ok"})
        for i, c in enumerate(checks):
            if isinstance(c, dict) and c.get("status") == "fail" and not str(c.get("fix") or "").strip():
                issues.append({"code": "REPORT_FAIL_WITHOUT_FIX", "path": "$.checks[%d].fix" % i,
                               "message": "失败 check 缺 fix：%s" % c.get("id"), "fix": "每个失败都要给出可执行的修复建议"})
    return {"schema": "nf-domain-pack-test-verify/1", "ok": not issues, "issues": issues,
            "report_digest": declared, "computed": computed, "checks": len(checks) if isinstance(checks, list) else 0}


# --------------------------------------------------------------------------- 只读输入
def _unsafe_name(name: str) -> bool:
    if not name or "\x00" in name or "\\" in name:
        return True
    if name.startswith("/") or re.match(r"^[A-Za-z]:", name):
        return True
    parts = name.split("/")
    if any(p in ("", ".", "..") for p in parts):
        return True
    return False


def _read_dir_file(path: Path, rel: str, limit: int) -> bytes | None:
    if not path.exists() and not path.is_symlink():
        return None
    if path.is_symlink():
        raise DomainPackTestError("NF-DPT-003", "输入包内的 %s 是符号链接，拒绝按链接读取（只读输入边界）" % rel, rel,
                                  "把真实普通文件放进包目录，不要用符号链接；本命令不跟随链接", exit_code=3)
    if not path.is_file():
        return None
    try:
        size = path.stat().st_size
    except OSError as exc:
        raise DomainPackTestError("NF-DPT-002", "无法读取 %s 的大小：%s" % (rel, exc), rel, "检查路径与读权限") from exc
    if size > limit:
        raise DomainPackTestError("NF-DPT-003", "%s 过大（%d 字节 > 上限 %d）" % (rel, size, limit), rel,
                                  "pack.json 只放清单/草案；不要把二进制或大文件塞进清单", exit_code=3)
    try:
        return path.read_bytes()
    except OSError as exc:
        raise DomainPackTestError("NF-DPT-002", "无法读取 %s：%s" % (rel, exc), rel, "检查路径与读权限") from exc


def _read_bundle(target: Path) -> dict:
    if not target.exists():
        raise DomainPackTestError("NF-DPT-002", "测试目标不存在：%s" % target, str(target),
                                  "给一个域包目录或 .zip；例：nf pack test app/fixtures/domain-pack-test/sample-bundle")
    if target.is_dir():
        pack = _read_dir_file(target / "pack.json", "pack.json", MAX_PACK_BYTES)
        contract = _read_dir_file(target / "contract.json", "contract.json", MAX_CONTRACT_BYTES)
        return {"kind": "dir", "pack": pack, "contract": contract}
    if target.is_file() and target.suffix.lower() == ".zip":
        return _read_zip_bundle(target)
    raise DomainPackTestError("NF-DPT-002", "测试目标既不是目录也不是 .zip：%s" % target, str(target),
                              "给域包目录或 .zip（不联网、不执行安装）")


def _read_zip_bundle(target: Path) -> dict:
    try:
        zf = zipfile.ZipFile(target)
    except (zipfile.BadZipFile, OSError) as exc:
        raise DomainPackTestError("NF-DPT-002", "zip 不可读/不是合法 zip：%s（%s）" % (target, exc), str(target),
                                  "重新打包为标准 zip（相对 POSIX 路径）后重试") from exc
    try:
        with zf:
            names: set[str] = set()
            for info in zf.infolist():
                raw = info.filename
                is_dir = raw.endswith("/")
                name = raw[:-1] if is_dir else raw
                if _unsafe_name(name):
                    raise DomainPackTestError("NF-DPT-003", "zip 条目路径不安全（绝对/盘符/反斜杠/../空段）：%r" % raw, name or "$",
                                              "只打包相对 POSIX 路径条目；拒绝 zip-slip，不解压", exit_code=3)
                if is_dir:
                    continue
                if name in names:
                    raise DomainPackTestError("NF-DPT-003", "zip 条目路径重复：%s" % name, name,
                                              "去掉重复条目后重新打包", exit_code=3)
                if info.flag_bits & 0x1:
                    raise DomainPackTestError("NF-DPT-003", "zip 条目加密：%s（本命令不碰密码）" % name, name,
                                              "提供未加密的包目录或 zip", exit_code=3)
                limit = MAX_PACK_BYTES if name.endswith("pack.json") else (MAX_CONTRACT_BYTES if name.endswith("contract.json") else None)
                if limit is not None and info.file_size > limit:
                    raise DomainPackTestError("NF-DPT-003", "zip 条目过大：%s（%d 字节 > 上限 %d）" % (name, info.file_size, limit), name,
                                              "pack.json/contract.json 只放清单与契约声明", exit_code=3)
                names.add(name)
            prefix = ""
            if "pack.json" not in names:
                cands = [n for n in names if n.endswith("/pack.json") and n.count("/") == 1]
                if len(cands) == 1:
                    pfx = cands[0][: -len("pack.json")]
                    if pfx and all(n.startswith(pfx) for n in names):
                        prefix = pfx
            pname = prefix + "pack.json"
            cname = prefix + "contract.json"
            pack = None
            contract = None
            try:
                if pname in names:
                    pack = zf.read(pname)
                if cname in names:
                    contract = zf.read(cname)
            except (OSError, zipfile.BadZipFile, RuntimeError) as exc:
                raise DomainPackTestError("NF-DPT-002", "zip 条目读取失败：%s" % exc, str(target),
                                          "重新打包 zip 后重试") from exc
            return {"kind": "zip", "pack": pack, "contract": contract, "prefix": prefix}
    except DomainPackTestError:
        raise
    except (OSError, zipfile.BadZipFile) as exc:
        raise DomainPackTestError("NF-DPT-002", "zip 读取失败：%s" % exc, str(target), "重新打包 zip 后重试") from exc


def _no_dup_pairs(pairs: list) -> dict:
    seen: set[str] = set()
    for key, _ in pairs:
        if key in seen:
            raise ValueError("JSON 重复键: %s" % key)
        seen.add(key)
    return dict(pairs)


def _parse_json(data: bytes) -> tuple[Any, str | None]:
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as exc:
        return None, "不是合法 UTF-8：%s" % exc
    if text.startswith("\ufeff"):
        return None, "禁止 UTF-8 BOM（含 BOM 时先去掉）"
    try:
        return json.loads(text, object_pairs_hook=_no_dup_pairs), None
    except (ValueError, RecursionError) as exc:
        return None, "JSON 语法错误：%s" % exc


# --------------------------------------------------------------------------- 报告构建
class _Builder:
    def __init__(self) -> None:
        self.checks: list[dict] = []
        self._ids: set[str] = set()

    def add(self, cid: str, kind: str, status: str, file: str, path: str, message: str, fix: str = "", *,
            code: str | None = None, expected: Any = _MISSING, actual: Any = _MISSING,
            detail: dict | None = None, line: int | None = None) -> None:
        cid = str(cid)
        if cid in self._ids:
            n = 2
            while "%s#%d" % (cid, n) in self._ids:
                n += 1
            cid = "%s#%d" % (cid, n)
        self._ids.add(cid)
        loc: dict[str, Any] = {"file": str(file), "path": str(path)}
        if line is not None:
            loc["line"] = int(line)
        check: dict[str, Any] = {"id": cid, "kind": kind, "status": status, "location": loc,
                                 "message": str(message), "fix": str(fix or "")}
        if code is not None:
            check["code"] = code
        if expected is not _MISSING:
            check["expected"] = expected
        if actual is not _MISSING:
            check["actual"] = actual
        if detail is not None:
            check["detail"] = detail
        self.checks.append(check)

    def finalize(self, pack: dict, source: dict) -> dict:
        passed = sum(1 for c in self.checks if c["status"] == "pass")
        failed = sum(1 for c in self.checks if c["status"] == "fail")
        skipped = sum(1 for c in self.checks if c["status"] == "skip")
        report: dict[str, Any] = {
            "schema": REPORT_SCHEMA,
            "pack": pack,
            "source": source,
            "checks": self.checks,
            "summary": {"total": len(self.checks), "passed": passed, "failed": failed, "skipped": skipped},
            "ok": failed == 0 and len(self.checks) > 0,
            "report_digest": "",
        }
        report["report_digest"] = report_digest(report)
        return report


# --------------------------------------------------------------------------- 向导判据（V6-17 同函数）
def _load_wizard() -> tuple[Any, str | None]:
    src = str(REPO / "desktop" / "src")
    if src not in sys.path:
        sys.path.insert(0, src)
    try:
        from core import domain_pack_wizard as w  # noqa: PLC0415
        return w, None
    except Exception as exc:  # noqa: BLE001
        return None, "%s: %s" % (type(exc).__name__, exc)


def _kind_for_source(source: str) -> str:
    if source == "pipelinerun":
        return "reachability"
    if source in ("v6_14_workbench", "copy.residual"):
        return "reference"
    return "schema"


def _issue_location(issue: dict, rec: dict) -> tuple[str, str]:
    p = str(issue.get("path") or "$")
    files = {str(f.get("path")) for f in rec.get("files") or [] if isinstance(f, dict)}
    if p in files:
        return p, "$"
    if p.startswith("$"):
        return "pack.json", p
    if p == "allocation":
        return "pack.json", "$.allocation"
    if p.endswith("/"):
        return "pack.json", "$.files"
    if p and " " not in p and ("/" in p or "." in p):
        return p, "$"
    return "pack.json", "$"


def _add_wizard_checks(b: _Builder, w: Any, rec: dict, digest: str) -> None:
    tmp_root = tempfile.mkdtemp(prefix="nf-dpt-")
    validation = None
    try:
        try:
            validation = w._run_validators(rec, REPO, tmp_root, digest, None)
        except Exception as exc:  # noqa: BLE001 - 校验器异常必须失败不吞
            b.add("wizard:error", "schema", "fail", "pack.json", "$",
                  "V6-17 向导校验器执行异常：%s: %s（校验器失败不放行）" % (type(exc).__name__, exc),
                  "确认 desktop/src/core 的 schema_lint/pipelinerun/conformance_scan/combo_workbench 与 03_管线库/04_模块库 在场后重试",
                  code="NF-DPW-013", detail={"checker": "v6-17:domain_pack_wizard", "error": "%s: %s" % (type(exc).__name__, exc)})
    finally:
        shutil.rmtree(tmp_root, ignore_errors=True)
    if validation is None:
        return
    issues = [i for i in validation.get("issues") or [] if isinstance(i, dict)]
    counts: dict[str, int] = {}
    for issue in issues:
        src = str(issue.get("source") or "unknown")
        code = issue.get("code")
        file, pathn = _issue_location(issue, rec)
        detail = {"checker": "v6-17:domain_pack_wizard", "wizard_check": src,
                  "wizard_path": issue.get("path"), "wizard_code": code}
        b.add("wizard:%s:%d" % (src, counts.get(src, 0) + 1), _kind_for_source(src), "fail", file, pathn,
              str(issue.get("message") or "向导校验失败"),
              str(issue.get("fix") or "按 V6-17 向导 validation.issues 的 path/fix 修复后重跑 validate"),
              code=code, detail=detail)
        counts[src] = counts.get(src, 0) + 1
    for ck in validation.get("checks") or []:
        if not isinstance(ck, dict):
            continue
        name = str(ck.get("name") or "validator")
        if ck.get("ok") is True:
            b.add("wizard:" + name, _kind_for_source(name), "pass", "pack.json", "$",
                  str(ck.get("detail") or "ok"), "",
                  detail={"checker": "v6-17:domain_pack_wizard", "wizard_check": name, "issues": 0})
        elif not any(str(i.get("source")) == name for i in issues):
            b.add("wizard:" + name, _kind_for_source(name), "fail", "pack.json", "$",
                  "V6-17 向导校验器未通过但无 issue：%s" % (ck.get("detail") or name),
                  "重跑 V6-17 向导 validate；修复校验器后重试（校验器失败不放行）",
                  detail={"checker": "v6-17:domain_pack_wizard", "wizard_check": name, "issues": ck.get("issues")})
    if validation.get("ok") is not True and not issues:
        b.add("wizard:verdict", "schema", "fail", "pack.json", "$",
              "V6-17 向导校验整体未通过（ok=false 且无 issues）", "重跑 V6-17 向导 validate 定位具体失败",
              detail={"checker": "v6-17:domain_pack_wizard", "checks": validation.get("checks")})


# --------------------------------------------------------------------------- 样例 / 引用检查
def _yaml_blocks(text: str) -> list[str]:
    return re.findall(r"~~~yaml\s*\r?\n(.*?)~~~", text.replace("\x60\x60\x60", "~~~"), re.S)


def _module_publish(rec: dict, module_id: str) -> list[str] | None:
    try:
        import yaml  # noqa: PLC0415
    except Exception:  # noqa: BLE001
        return None
    for f in rec.get("files") or []:
        if not isinstance(f, dict) or f.get("kind") != "module":
            continue
        for block in _yaml_blocks(str(f.get("content") or "")):
            try:
                doc = yaml.safe_load(block)
            except Exception:  # noqa: BLE001
                continue
            if isinstance(doc, dict) and isinstance(doc.get("machine_contract"), dict):
                mc = doc["machine_contract"]
                if str(mc.get("id")) == module_id:
                    events = mc.get("events")
                    pub = events.get("publish") if isinstance(events, dict) else None
                    return [str(x) for x in (pub or [])]
    return None


def _add_sample_checks(b: _Builder, rec: dict) -> None:
    params = rec.get("params") or {}
    alloc = rec.get("allocation") or {}
    files = [f for f in rec.get("files") or [] if isinstance(f, dict)]
    by_path = {str(f.get("path")): f for f in files}
    pack_id = str(params.get("pack_id") or "")
    mod_ids = [str(x) for x in alloc.get("module_ids") or []]
    exp_template = (rec.get("basis") or {}).get("template")
    exp_pd = (rec.get("derived_from") or {}).get("params_digest")
    exp_cf = (rec.get("basis") or {}).get("copied_from")
    samples = [f for f in files if f.get("kind") == "sample"]
    for f in samples:
        path = str(f.get("path"))
        try:
            doc = json.loads(str(f.get("content") or ""))
        except ValueError as exc:
            b.add("sample:%s:json" % path, "sample", "fail", path, "$", "样例不是合法 JSON：%s" % exc,
                  "修正该样例的 JSON 语法（samples/*.json 必须是可解析 JSON）", expected="可解析 JSON", actual="invalid json")
            continue
        if not isinstance(doc, dict):
            b.add("sample:%s:json" % path, "sample", "fail", path, "$", "样例顶层必须是 JSON 对象", "按 nf-domain-pack-sample/1 修正样例", expected="object", actual=type(doc).__name__)
            continue
        errs = schemas.validate("nf-domain-pack-sample", doc)
        for e in errs:
            epath = _schema_path(e["path"])
            b.add("sample:%s:schema:%s" % (path, epath), "sample", "fail", path, epath,
                  "样例不满足 nf-domain-pack-sample/1：%s" % e["message"],
                  "按 app/schema/nf-domain-pack-sample.schema.json 修正样例字段/枚举/必填（inputs/outputs/events/provenance）")
        if not errs:
            b.add("sample:%s:schema" % path, "sample", "pass", path, "$", "样例满足 nf-domain-pack-sample/1")
        # pack 引用
        got = doc.get("pack")
        ok = got == pack_id and pack_id != ""
        b.add("sample:%s:pack-ref" % path, "sample", "pass" if ok else "fail", path, "$.pack",
              "样例 pack 引用与清单一致：%s" % pack_id if ok else "样例 pack 引用不指向本包：期望 %r 实际 %r" % (pack_id, got),
              "" if ok else "把 samples/*.json 的 pack 改为 pack.json params.pack_id（%s）" % pack_id,
              expected=pack_id, actual=got)
        # module 引用
        mid = doc.get("module")
        ok = mid in mod_ids
        b.add("sample:%s:module-ref" % path, "sample", "pass" if ok else "fail", path, "$.module",
              "样例 module 引用可达：%s" % mid if ok else "样例 module 引用不可达：%r 不在 allocation.module_ids" % (mid,),
              "" if ok else "把样本的 module 改为本包声明的模块 id（%s），或补齐该模块与 allocation" % ", ".join(mod_ids),
              expected=mod_ids, actual=mid)
        # events 与模块 machine_contract 对齐
        if ok:
            declared = _module_publish(rec, str(mid))
            if declared is None:
                b.add("sample:%s:events" % path, "sample", "skip", path, "$.events",
                      "无法从模块 %s 的 machine_contract 解析 events.publish；events 对齐检查跳过（由 schema_lint/pipelinerun 继续兜底）" % mid,
                      "确认模块文档含 yaml 代码块 machine_contract.events.publish", detail={"module": mid})
            else:
                got_ev = doc.get("events")
                got_list = got_ev if isinstance(got_ev, list) else []
                bad = sorted(str(x) for x in got_list if str(x) not in set(declared))
                ok_ev = not bad and isinstance(got_ev, list)
                b.add("sample:%s:events" % path, "sample", "pass" if ok_ev else "fail", path, "$.events",
                      "样例 events 全部来自模块 %s 的 publish 声明" % mid if ok_ev else
                      "样例 events 含模块 %s 未发布的事件：%s" % (mid, ", ".join(bad) or "events 非数组"),
                      "" if ok_ev else "把样例 events 改为模块 machine_contract.events.publish 的子集，或在模块契约里声明该事件",
                      expected=declared, actual=got_ev)
        # provenance 引用（reference 类）
        prov = doc.get("provenance") if isinstance(doc.get("provenance"), dict) else {}
        got_t = prov.get("template")
        ok_t = got_t == exp_template
        b.add("reference:%s:template" % path, "reference", "pass" if ok_t else "fail", path, "$.provenance.template",
              "样例 provenance.template 与清单 basis.template 一致" if ok_t else "样例 provenance.template 与清单 basis.template 不一致",
              "" if ok_t else "让样例 provenance.template 等于 pack.json basis.template（同一模板 id/version/digest）；或重新用向导生成样例",
              expected=exp_template, actual=got_t)
        got_pd = prov.get("params_digest")
        ok_pd = got_pd == exp_pd
        b.add("reference:%s:params-digest" % path, "reference", "pass" if ok_pd else "fail", path, "$.provenance.params_digest",
              "样例 provenance.params_digest 与清单 derived_from.params_digest 一致" if ok_pd else "样例 provenance.params_digest 与清单参数摘要不一致",
              "" if ok_pd else "让样例 provenance.params_digest 等于 pack.json derived_from.params_digest，或重新生成样例",
              expected=exp_pd, actual=got_pd)
        got_cf = prov.get("copied_from")
        ok_cf = got_cf == exp_cf
        b.add("reference:%s:copied-from" % path, "reference", "pass" if ok_cf else "fail", path, "$.provenance.copied_from",
              "样例 provenance.copied_from 与清单 basis.copied_from 一致" if ok_cf else "样例 provenance.copied_from 与清单 basis.copied_from 不一致",
              "" if ok_cf else "让样例 provenance.copied_from 等于 pack.json basis.copied_from（无复制来源应同为 null）",
              expected=exp_cf, actual=got_cf)
    # 资产台账引用
    prov_file = by_path.get("assets/provenance.json")
    if prov_file is not None:
        try:
            pdoc = json.loads(str(prov_file.get("content") or ""))
        except ValueError as exc:
            b.add("reference:assets:json", "reference", "fail", "assets/provenance.json", "$",
                  "assets/provenance.json 不是合法 JSON：%s" % exc, "修正 provenance.json 语法", expected="可解析 JSON", actual="invalid json")
            pdoc = None
        if isinstance(pdoc, dict):
            assets = pdoc.get("assets") if isinstance(pdoc.get("assets"), list) else []
            missing = 0
            for i, a in enumerate(assets):
                if not isinstance(a, dict):
                    continue
                fn = "assets/" + str(a.get("file") or "")
                if fn in by_path:
                    continue
                missing += 1
                b.add("reference:assets:%d" % i, "reference", "fail", "assets/provenance.json", "$.assets[%d].file" % i,
                      "资产台账引用的文件不存在：%s" % fn,
                      "在 assets/ 补齐该文件，或修正 provenance.json 的 file（key/file/module 必须指向包内真实资产）",
                      expected=fn, actual="missing")
            if missing == 0:
                b.add("reference:assets", "reference", "pass", "assets/provenance.json", "$",
                      "资产台账引用文件全部存在（%d 项）" % len(assets))


# --------------------------------------------------------------------------- 断言
def _pointer_tokens(pointer: str) -> list[Any]:
    if not isinstance(pointer, str) or not pointer.startswith("$"):
        raise ValueError("JSON 路径必须以 $ 开头：%r" % (pointer,))
    rest = pointer[1:]
    tokens: list[Any] = []
    pos = 0
    while pos < len(rest):
        m = re.match(r"\.([A-Za-z0-9_\-]+)|\[([0-9]+)\]", rest[pos:])
        if not m:
            raise ValueError("无法解析 JSON 路径：%r（支持 $.a.b 与 [0]）" % pointer)
        if m.group(1) is not None:
            tokens.append(m.group(1))
        else:
            tokens.append(int(m.group(2)))
        pos += m.end()
    return tokens


def _resolve(doc: Any, tokens: list[Any]) -> tuple[bool, Any]:
    cur = doc
    for t in tokens:
        if isinstance(t, int):
            if not isinstance(cur, list) or t < 0 or t >= len(cur):
                return False, None
            cur = cur[t]
        else:
            if not isinstance(cur, dict) or t not in cur:
                return False, None
            cur = cur[t]
    return True, cur


def _eval_assertion_op(op: str, actual: Any, value: Any, has_value: bool, found: bool) -> tuple[bool, str]:
    if op == "exists":
        return found, ""
    if op == "not_exists":
        return (not found), ""
    if not found:
        return False, "路径不存在"
    if op in ("equals", "not_equals"):
        if not has_value:
            return False, "缺少 value"
        return (actual == value if op == "equals" else actual != value), ""
    if not has_value:
        return False, "缺少 value"
    if op == "in":
        if not isinstance(value, list):
            return False, "value 必须是数组（in）"
        return actual in value, ""
    if op == "not_in":
        if not isinstance(value, list):
            return False, "value 必须是数组（not_in）"
        return actual not in value, ""
    if op == "contains":
        if isinstance(actual, str):
            return (isinstance(value, str) and value in actual), ""
        if isinstance(actual, list):
            return (value in actual), ""
        if isinstance(actual, dict):
            return (isinstance(value, str) and value in actual), ""
        return False, "actual 不是字符串/数组/对象"
    if op in ("min_length", "max_length"):
        if not isinstance(value, int) or isinstance(value, bool):
            return False, "value 必须是整数"
        if not isinstance(actual, (str, list, dict)):
            return False, "actual 没有长度"
        return (len(actual) >= value if op == "min_length" else len(actual) <= value), ""
    if op == "matches":
        if not isinstance(actual, str) or not isinstance(value, str):
            return False, "matches 需要字符串 actual 与 value"
        try:
            return re.search(value, actual) is not None, ""
        except re.error as exc:
            return False, "正则非法：%s" % exc
    if op in ("gte", "lte"):
        if isinstance(actual, bool) or not isinstance(actual, (int, float)) or isinstance(value, bool) or not isinstance(value, (int, float)):
            return False, "gte/lte 需要数值 actual 与 value"
        return (actual >= value if op == "gte" else actual <= value), ""
    return False, "未知断言 op：%s" % op


def _add_assertions(b: _Builder, contract: dict, rec: dict) -> None:
    files = {str(f.get("path")): f for f in rec.get("files") or [] if isinstance(f, dict)}
    seen: set[str] = set()
    for i, a in enumerate(contract.get("assertions") or []):
        if not isinstance(a, dict):
            continue
        aid = str(a.get("id"))
        file = str(a.get("file"))
        pointer = str(a.get("path"))
        op = str(a.get("op"))
        cid = "assertion:" + aid
        if aid in seen:
            b.add(cid + ":duplicate", "assertion", "fail", "contract.json", "$.assertions[%d].id" % i,
                  "断言 id 重复：%s" % aid, "每条断言的 id 必须唯一", expected="unique id", actual=aid)
            continue
        seen.add(aid)
        if op not in ASSERTION_OPS:
            b.add(cid, "assertion", "fail", "contract.json", "$.assertions[%d].op" % i,
                  "未知断言 op：%s" % op, "op 只能取 %s" % "/".join(ASSERTION_OPS), expected=list(ASSERTION_OPS), actual=op)
            continue
        if file not in files:
            b.add(cid, "assertion", "fail", file, "$",
                  "断言 %s 引用的文件不在包内：%s" % (aid, file),
                  "把 file 指向 pack.json files[] 中的真实路径（如 samples/sample_01.json）",
                  expected=sorted(files), actual=file)
            continue
        try:
            doc = json.loads(str(files[file].get("content") or ""))
        except ValueError as exc:
            b.add(cid, "assertion", "fail", file, pointer, "断言目标不是合法 JSON：%s" % exc,
                  "修正该文件的 JSON 语法", expected="可解析 JSON", actual="invalid json")
            continue
        try:
            tokens = _pointer_tokens(pointer)
        except ValueError as exc:
            b.add(cid, "assertion", "fail", file, pointer, str(exc), "用 $.a.b[0] 形式的 JSON 路径",
                  expected="JSON 路径", actual=pointer)
            continue
        found, actual = _resolve(doc, tokens)
        has_value = "value" in a
        value = a.get("value")
        ok, why = _eval_assertion_op(op, actual, value, has_value, found)
        expected = value if has_value else op
        if ok:
            msg = "断言 %s 通过（op=%s）" % (aid, op)
            fix = ""
        else:
            base = str(a.get("message") or "").strip()
            auto = "断言 %s 失败：op=%s 期望=%s 实际=%s%s" % (
                aid, op, _json_text(value) if has_value else "-", _json_text(actual),
                ("；" + why) if why else "")
            msg = (base + "：" + auto) if base else auto
            fix = str(a.get("fix") or "").strip() or "对照 expected/actual 修正断言目标文件或断言声明；不要通过放宽契约掩盖真实差异"
        b.add(cid, "assertion", "pass" if ok else "fail", file, pointer, msg, fix,
              expected=expected, actual=actual)


# --------------------------------------------------------------------------- 可达性 / 兼容
def _registry_sets() -> tuple[set[str] | None, set[str] | None, str | None]:
    try:
        d = json.loads(REGISTRY_PATH.read_text(encoding="utf-8"))
        entries = [e for e in d.get("entries") or [] if isinstance(e, dict)]
        ops = {str(e.get("name")) for e in entries if e.get("name")}
        caps = {str(e.get("capability")) for e in entries if e.get("capability")}
        return ops, caps, None
    except Exception as exc:  # noqa: BLE001
        return None, None, "%s: %s" % (type(exc).__name__, exc)


def _add_reachability(b: _Builder, contract: dict) -> None:
    reach = contract.get("reachability")
    ops = list(reach.get("ops") or []) if isinstance(reach, dict) else []
    caps = list(reach.get("capabilities") or []) if isinstance(reach, dict) else []
    if not ops and not caps:
        b.add("reachability:declared", "reachability", "skip", "contract.json", "$.reachability",
              "contract.reachability 未声明所需 op/capability；可达性只做包内引用检查",
              "在 contract.json 写 reachability.ops[] / reachability.capabilities[] 以校验所需 op/capability 是否在本仓可达",
              expected="ops[]/capabilities[]", actual=None)
        return
    reg_ops, reg_caps, err = _registry_sets()
    if err is not None or reg_ops is None or reg_caps is None:
        b.add("reachability:registry", "reachability", "fail", "app/capability-registry.json", "$",
              "无法读取能力注册表，可达性判定失败（fail-closed）：%s" % err,
              "确认 app/capability-registry.json 在场且为合法 JSON（不静默把未知当可达）")
        return
    for i, name in enumerate(ops):
        ok = name in reg_ops
        b.add("reachability:op:%s" % name, "reachability", "pass" if ok else "fail", "contract.json", "$.reachability.ops[%d]" % i,
              "op 可达：%s 已注册于 app/capability-registry.json" % name if ok else
              "op 不可达：%s 未在 app/capability-registry.json 注册" % name,
              "" if ok else "把 contract.reachability.ops 改为已注册 op，或移除该需求；本命令不改注册表",
              expected="registered op", actual=name)
    for i, name in enumerate(caps):
        ok = name in reg_caps
        b.add("reachability:capability:%s" % name, "reachability", "pass" if ok else "fail", "contract.json", "$.reachability.capabilities[%d]" % i,
              "capability 可达：%s 已有 op 声明" % name if ok else
              "capability 不可达：%s 没有任何已注册 op 声明它" % name,
              "" if ok else "把 contract.reachability.capabilities 改为已注册 capability（%s），或移除该需求" % ", ".join(sorted(reg_caps)),
              expected="registered capability", actual=name)


def _load_profile(profile_path: str | None) -> tuple[dict, str]:
    if not profile_path:
        return copy.deepcopy(DEFAULT_PROFILE), "builtin:nf-pack-test/1"
    p = Path(profile_path)
    try:
        raw = p.read_text(encoding="utf-8")
        doc = json.loads(raw)
    except OSError as exc:
        raise DomainPackTestError("NF-DPT-004", "消费方 profile 不可读：%s（%s）" % (profile_path, exc), str(profile_path),
                                  "给存在的 nf-consumer-profile/1 JSON 文件") from exc
    except ValueError as exc:
        raise DomainPackTestError("NF-DPT-004", "消费方 profile 不是合法 JSON：%s（%s）" % (profile_path, exc), str(profile_path),
                                  "按 app/schema/nf-consumer-profile.schema.json 写 profile（见 nf compat negotiate --profile）") from exc
    try:
        compat_mod.validate_profile(doc)
    except compat_mod.CompatError as exc:
        raise DomainPackTestError("NF-DPT-004", "消费方 profile 无效（%s %s）：%s" % (exc.code, exc.path, exc.message),
                                  exc.path, exc.fix) from exc
    return doc, str(profile_path)


def _add_compat(b: _Builder, contract: dict, rec: dict, profile_doc: dict, profile_source: str) -> None:
    c = contract.get("compat")
    if not isinstance(c, dict) or not any(k in c for k in ("spec_version", "requires", "adapters")):
        b.add("compat:declared", "compat", "skip", "contract.json", "$.compat",
              "contract.compat 未声明 spec_version/requires/adapters；版本兼容检查跳过",
              "在 contract.json 写 compat {spec_version, requires[], adapters[]}，用 --profile 指定消费方 profile（缺省 nf-pack-test/1）",
              expected="compat 声明", actual=None)
        return
    spec = str(c.get("spec_version") or "1.0.0")
    params = rec.get("params") or {}
    manifest = {
        "schema": "nf-compat-manifest/1", "kind": "domain_pack",
        "id": "domain-pack-" + str(rec.get("id") or "unknown"),
        "name": str(params.get("title") or params.get("pack_id") or rec.get("id") or "domain pack"),
        "spec_version": spec, "requires": list(c.get("requires") or []),
        "adapters": list(c.get("adapters") or []), "payload": {},
    }
    try:
        res = compat_mod.negotiate(manifest, profile_doc, manifest_path="contract.json#/compat", profile_path=profile_source)
    except compat_mod.CompatError as exc:
        b.add("compat:declared", "compat", "fail", "contract.json", "$.compat",
              "兼容声明无效（%s）：%s" % (exc.code, exc.message), exc.fix,
              expected="合法 nf-compat-manifest 兼容声明", actual=str(exc.path))
        return
    reqs = [r for r in c.get("requires") or [] if isinstance(r, dict)]
    idx_by_name: dict[str, int] = {}
    for i, r in enumerate(reqs):
        idx_by_name.setdefault(str(r.get("name")), i)
    reasons = [r for r in res.get("reasons") or [] if isinstance(r, dict)]
    for ck in res.get("checks") or []:
        cid = str(ck.get("id"))
        ok = bool(ck.get("ok"))
        reason = None
        expected: Any = None
        actual: Any = None
        if cid == "spec_range":
            pathn = "$.compat.spec_version"
            expected = "spec_version ∈ supported_spec %s" % (profile_doc.get("supported_spec"),)
            actual = spec
            codes = ("SPEC_UNSUPPORTED", "ADAPTER_NOT_ALLOWED", "ADAPTER_TARGET_INVALID", "SPEC_ADAPTED")
        elif cid.startswith("requires:"):
            name = cid.split(":", 1)[1]
            idx = idx_by_name.get(name)
            pathn = "$.compat.requires[%d].range" % idx if idx is not None else "$.compat.requires"
            expected = (reqs[idx].get("range") if idx is not None else "capability %s" % name)
            actual = (profile_doc.get("capabilities") or {}).get(name, "missing")
            codes = ("CAPABILITY_MISSING", "CAPABILITY_UNSUPPORTED", "OPTIONAL_CAPABILITY_MISSING", "OPTIONAL_CAPABILITY_UNSUPPORTED")
        elif cid in ("legacy_read", "adapter_target"):
            pathn = "$.compat"
            expected = "legacy_read 兼容" if cid == "legacy_read" else "adapter 目标有效"
            actual = res.get("verdict")
            codes = ("LEGACY_NOT_ACCEPTED", "ADAPTER_NOT_ALLOWED", "ADAPTER_TARGET_INVALID", "SPEC_ADAPTED")
        else:
            pathn = "$.compat"
            expected = "check 通过"
            actual = ck.get("detail")
            codes = ()
        for r in reasons:
            if r.get("code") in codes and (r.get("blocking") or not ok):
                reason = r
                break
        if ok:
            msg = "compat %s 通过：%s" % (cid, ck.get("detail") or "")
            fix = ""
        else:
            msg = "compat %s 不兼容：%s" % (cid, (reason or {}).get("message") or ck.get("detail") or "未通过")
            fix = (reason or {}).get("fix") or "按 compat 结果修正 contract.compat.spec_version/requires，或升级 --profile 的 supported_spec/capabilities"
        detail = {
            "checker": "v6-63:compat.negotiate", "verdict": res.get("verdict"), "compatible": res.get("compatible"),
            "consumer_id": res.get("consumer_id"), "spec_version": spec,
            "effective_spec_version": res.get("effective_spec_version"),
            "reasons": [{"code": r.get("code"), "blocking": r.get("blocking")} for r in reasons],
            "result_digest": res.get("result_digest"),
        }
        b.add("compat:" + cid, "compat", "pass" if ok else "fail", "contract.json", pathn, msg, fix,
              expected=expected, actual=actual, detail=detail)


# --------------------------------------------------------------------------- 主入口
def test_pack(target: str | Path, *, profile_path: str | None = None) -> dict:
    """读目录/zip → 逐项检查 → 返回 nf-domain-pack-test-report/1（不写输入包）。"""
    target_s = str(target)
    t = Path(target)
    bundle = _read_bundle(t)
    source = {"path": target_s, "kind": bundle["kind"]}
    pack = {"id": "", "version": "", "digest": ""}
    b = _Builder()
    profile_doc, profile_source = _load_profile(profile_path)

    if bundle.get("pack") is None:
        b.add("input:pack.json", "schema", "fail", "pack.json", "$",
              "缺少 pack.json（域包清单 = V6-17 向导草案记录 nf-domain-pack-draft/1）",
              "在包根放 pack.json（可用 nf domain-pack new 生成后用 domain-pack show 导出草案记录）；或先跑 nf domain-pack new/validate",
              expected="pack.json", actual="missing")
        return b.finalize(pack, source)

    doc, perr = _parse_json(bundle["pack"])
    if perr is not None:
        b.add("input:pack.json:json", "schema", "fail", "pack.json", "$", "pack.json 不可解析：%s" % perr,
              "修正 pack.json 的 UTF-8/JSON 语法（不要 BOM、重复键）", expected="可解析 JSON", actual="invalid json")
        return b.finalize(pack, source)
    if not isinstance(doc, dict):
        b.add("input:pack.json:object", "schema", "fail", "pack.json", "$", "pack.json 顶层必须是 JSON 对象",
              "按 nf-domain-pack-draft/1 写对象", expected="object", actual=type(doc).__name__)
        return b.finalize(pack, source)

    perrs = schemas.validate("nf-domain-pack-draft", doc)
    for i, e in enumerate(perrs):
        epath = _schema_path(e["path"])
        b.add("schema:pack.json:%s" % epath, "schema", "fail", "pack.json", epath,
              "pack.json 不满足 nf-domain-pack-draft/1：%s" % e["message"],
              "按 app/schema/nf-domain-pack-draft.schema.json 修复 pack.json 该字段；或用 nf domain-pack new/validate 重新生成草案")
    if perrs:
        b.add("wizard:validators", "schema", "skip", "pack.json", "$",
              "pack.json 结构非法（%d 项）；V6-17 向导判据/样例/断言/可达性/兼容检查跳过，先修 schema" % len(perrs),
              "先按 schema 失败的 path 修正 pack.json，再重跑 nf pack test")
        return b.finalize(pack, source)

    params = doc.get("params") if isinstance(doc.get("params"), dict) else {}
    pack["id"] = str(params.get("pack_id") or "")
    pack["version"] = str(params.get("version") or "")
    w, werr = _load_wizard()
    digest = ""
    if w is None:
        b.add("wizard:available", "schema", "fail", "pack.json", "$",
              "V6-17 向导判据模块不可加载：%s（不能证明与向导同判据，fail-closed）" % werr,
              "确认 desktop/src/core/domain_pack_wizard.py 及其依赖在场后重跑", code="NF-DPW-013")
    else:
        try:
            basis = doc.get("basis") if isinstance(doc.get("basis"), dict) else {}
            recomputed = w.draft_digest_of(basis.get("template") or {}, params, doc.get("allocation") or {},
                                           doc.get("files") or [], basis.get("copied_from"))
            digest = recomputed
            pack["digest"] = recomputed
            declared = doc.get("draft_digest")
            ok = declared == recomputed
            b.add("reference:draft-digest", "reference", "pass" if ok else "fail", "pack.json", "$.draft_digest",
                  "draft_digest 与内容复算一致" if ok else "draft_digest 与内容复算不一致（清单被改或不是向导产物）",
                  "" if ok else "用 V6-17 向导重新 validate/生成 pack.json；draft_digest=sha256(canonical({schema,template,params,allocation,files[digest],copied_from}))",
                  expected=recomputed, actual=declared)
            expected_id = w.draft_id_of(basis.get("template") or {}, params, doc.get("allocation") or {}, basis.get("copied_from"))
            ok_id = doc.get("id") == expected_id
            b.add("reference:draft-id", "reference", "pass" if ok_id else "fail", "pack.json", "$.id",
                  "草案 id 与内容复算一致" if ok_id else "草案 id 与内容复算不一致（id 不能手改）",
                  "" if ok_id else "用 V6-17 向导重新生成草案；或把 id 改回复算值（同时确认文件名一致）",
                  expected=expected_id, actual=doc.get("id"))
            exp_pd = w.params_digest_of(params)
            derived = doc.get("derived_from") if isinstance(doc.get("derived_from"), dict) else {}
            got_pd = derived.get("params_digest")
            ok_pd = got_pd == exp_pd
            b.add("reference:params-digest", "reference", "pass" if ok_pd else "fail", "pack.json", "$.derived_from.params_digest",
                  "derived_from.params_digest 与 params 摘要一致" if ok_pd else "derived_from.params_digest 与 params 摘要不符",
                  "" if ok_pd else "重算 params_digest=sha256(canonical(params)) 并同步 derived_from/sample provenance",
                  expected=exp_pd, actual=got_pd)
            tref_eq = (derived.get("template") == basis.get("template")) and (derived.get("copied_from") == basis.get("copied_from"))
            b.add("reference:derived-from", "reference", "pass" if tref_eq else "fail", "pack.json", "$.derived_from",
                  "derived_from 的 template/copied_from 与 basis 一致" if tref_eq else "derived_from.template/copied_from 与 basis 不一致",
                  "" if tref_eq else "同步 derived_from 与 basis.template/copied_from（同一模板/复制来源）",
                  expected={"template": basis.get("template"), "copied_from": basis.get("copied_from")},
                  actual={"template": derived.get("template"), "copied_from": derived.get("copied_from")})
        except Exception as exc:  # noqa: BLE001
            digest = str(doc.get("draft_digest") or "")
            pack["digest"] = digest if re.fullmatch(r"[0-9a-f]{64}", digest) else ""
            b.add("reference:draft-digest", "reference", "fail", "pack.json", "$.draft_digest",
                  "draft_digest/id 复算失败：%s: %s" % (type(exc).__name__, exc),
                  "用 V6-17 向导重新生成 pack.json（schema 合法但语义字段不完整时无法复算）")
        _add_wizard_checks(b, w, doc, digest)
        _add_sample_checks(b, doc)

    # contract.json（可选）：schema + 断言 + 可达性 + 兼容
    contract: dict | None = None
    if bundle.get("contract") is None:
        b.add("schema:contract.json", "schema", "skip", "contract.json", "$",
              "未提供 contract.json（可选）：只跑包自身/向导判据；断言/可达性/兼容检查未声明",
              "在包根添加 contract.json（nf-domain-pack-contract/1）声明 assertions/reachability/compat；模板见 app/fixtures/domain-pack-test/sample-bundle/contract.json")
    else:
        cdoc, cerr = _parse_json(bundle["contract"])
        if cerr is not None:
            b.add("input:contract.json:json", "schema", "fail", "contract.json", "$",
                  "contract.json 不可解析：%s" % cerr, "修正 contract.json 的 UTF-8/JSON 语法", expected="可解析 JSON", actual="invalid json")
        elif not isinstance(cdoc, dict):
            b.add("input:contract.json:object", "schema", "fail", "contract.json", "$",
                  "contract.json 顶层必须是 JSON 对象", "按 nf-domain-pack-contract/1 写对象", expected="object", actual=type(cdoc).__name__)
        else:
            cerrs = _sub_schema_errors("nf-domain-pack-contract", cdoc)
            for e in cerrs:
                b.add("schema:contract.json:%s" % e["path"], "schema", "fail", "contract.json", e["path"],
                      "contract.json 不满足 nf-domain-pack-contract/1：%s" % e["message"],
                      "按 app/schema/domain-pack-test/nf-domain-pack-contract.schema.json 修复 contract.json 该字段")
            if not cerrs:
                b.add("schema:contract.json", "schema", "pass", "contract.json", "$", "contract.json 满足 nf-domain-pack-contract/1")
                contract = cdoc

    if contract is not None:
        _add_assertions(b, contract, doc)
        _add_reachability(b, contract)
        _add_compat(b, contract, doc, profile_doc, profile_source)

    return b.finalize(pack, source)
