"""V6-63 协议版本与能力协商引擎（nf-compat-manifest/1 / nf-consumer-profile/1 / nf-compat-result/1）。

纯 Python 标准库实现，只读、确定性。支撑：
- SemVer 2.0.0 解析（MAJOR.MINOR.PATCH[-prerelease][+build]）与显式 range 子集
  （> >= < <= = 精确版本、*；空白/逗号=AND；|| = OR；不支持 ^ ~ 通配 x）。
- 逐条 requires：缺失 / 不支持（range 无交集）/ optional 仅 warning。
- 显式 adapter：只有清单声明、消费方 supports_adapters 允许、目标版本满足 supported_spec
  且目标 requires 全满足时才 verdict=adapt；否则 incompatible（绝不自动跨 major）。
- legacy：无 spec_version 的旧清单按 legacy/1.0.0 只读解析并带 warning；消费方
  legacy_read=false 或 supported_spec 不含 1.0.0 则拒绝（不静默兼容）。
- digest：manifest_digest / consumer_digest / result_digest 均为 canonical sha256。
"""
from __future__ import annotations

import copy
import re
from dataclasses import dataclass
from typing import Any

from .canonical import digest_excluding

KINDS = ("protocol", "domain_pack", "plugin")
MANIFEST_SCHEMA = "nf-compat-manifest/1"
PROFILE_SCHEMA = "nf-consumer-profile/1"
RESULT_SCHEMA = "nf-compat-result/1"
VERDICTS = ("compatible", "adapt", "incompatible")

MANIFEST_KEYS = {"schema", "kind", "id", "name", "spec_version", "requires", "adapters", "payload", "manifest_digest"}
REQ_KEYS = {"name", "range", "optional", "reason"}
ADAPTER_KEYS = {"id", "from_major", "to_major", "description", "to_spec_version", "add_requires", "add_payload"}
PROFILE_KEYS = {"schema", "id", "supported_spec", "capabilities", "supports_adapters", "legacy_read", "description"}

_SEMVER_RE = re.compile(
    r"^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)"
    r"(?:-([0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?"
    r"(?:\+([0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?$"
)


class CompatError(Exception):
    """带登记错误码/路径/修复建议的失败；CLI 层转 AppError。"""

    def __init__(self, code: str, message: str, path: str = "$", fix: str = ""):
        super().__init__(message)
        self.code = code
        self.message = message
        self.path = path
        self.fix = fix or "按 nf compat --help 与 app/schema/nf-compat-*.schema.json 修正输入"


@dataclass(frozen=True)
class SemVer:
    major: int
    minor: int
    patch: int
    prerelease: tuple[str, ...] = ()
    build: tuple[str, ...] = ()

    @property
    def core(self) -> tuple[int, int, int]:
        return (self.major, self.minor, self.patch)

    def __str__(self) -> str:
        s = "%d.%d.%d" % self.core
        if self.prerelease:
            s += "-" + ".".join(self.prerelease)
        if self.build:
            s += "+" + ".".join(self.build)
        return s


def parse_semver(text: Any, path: str = "$") -> SemVer:
    """严格 SemVer 2.0.0：前导零/空标识符/缺段一律拒绝。"""
    if not isinstance(text, str):
        raise CompatError("NF-CMPAT-003", "semver 必须是字符串，实际 %r" % (text,), path,
                          "写成 MAJOR.MINOR.PATCH[-prerelease][+build]（如 2.1.0）")
    m = _SEMVER_RE.match(text)
    if not m:
        raise CompatError("NF-CMPAT-003", "非法 semver：%r" % (text,), path,
                          "写成 MAJOR.MINOR.PATCH[-prerelease][+build]（如 2.1.0；不允许前导零/缺段）")
    pre = m.group(4)
    pre_ids: tuple[str, ...] = tuple(pre.split(".")) if pre else ()
    for ident in pre_ids:
        if ident.isdigit() and len(ident) > 1 and ident.startswith("0"):
            raise CompatError("NF-CMPAT-003", "非法 semver 预发布数字标识前导零：%r" % text, path,
                              "数字预发布标识不得有前导零（如 1.0.0-rc.1）")
    build = tuple(m.group(5).split(".")) if m.group(5) else ()
    return SemVer(int(m.group(1)), int(m.group(2)), int(m.group(3)), pre_ids, build)


def compare_semver(a: SemVer, b: SemVer) -> int:
    if a.core != b.core:
        return -1 if a.core < b.core else 1
    if not a.prerelease and not b.prerelease:
        return 0
    if not a.prerelease:
        return 1
    if not b.prerelease:
        return -1
    for x, y in zip(a.prerelease, b.prerelease):
        if x == y:
            continue
        xn, yn = x.isdigit(), y.isdigit()
        if xn and yn:
            return -1 if int(x) < int(y) else 1
        if xn != yn:
            return -1 if xn else 1
        return -1 if x < y else 1
    if len(a.prerelease) == len(b.prerelease):
        return 0
    return -1 if len(a.prerelease) < len(b.prerelease) else 1


# comparator = (op, SemVer); range = list of comparator-sets (OR of ANDs)
def _parse_range(text: Any, path: str) -> list[list[tuple[str, SemVer]]]:
    if not isinstance(text, str) or not text.strip():
        raise CompatError("NF-CMPAT-003", "range 必须是非空字符串", path,
                          "例如 \">=1.0.0 <2.0.0\" 或 \"*\"; 支持 > >= < <= = 精确版本/*，空白或逗号 AND，|| OR")
    sets: list[list[tuple[str, SemVer]]] = []
    for raw_set in text.split("||"):
        toks = [t for t in re.split(r"[\s,]+", raw_set.strip()) if t]
        if not toks:
            raise CompatError("NF-CMPAT-003", "range 含空分支：%r" % text, path, "删掉空的 || 分支")
        comps: list[tuple[str, SemVer]] = []
        for tok in toks:
            if tok == "*":
                continue
            if tok.startswith("^") or tok.startswith("~") or "x" in tok.lower() and not re.match(r"^(0|[1-9])", tok):
                raise CompatError("NF-CMPAT-003", "不支持的 range 运算符：%r" % tok, path,
                                  "仅支持 > >= < <= = 精确版本/* 的比较器集合（不支持 ^ ~ x）")
            op = "="
            ver = tok
            for cand in (">=", "<=", ">", "<", "==", "="):
                if tok.startswith(cand):
                    op = "=" if cand == "==" else cand
                    ver = tok[len(cand):]
                    break
            if not ver:
                raise CompatError("NF-CMPAT-003", "比较器缺版本：%r" % tok, path, "例：>=1.2.0")
            comps.append((op, parse_semver(ver, path)))
        sets.append(comps)
    return sets


def _test_set(v: SemVer, comps: list[tuple[str, SemVer]]) -> bool:
    for op, bound in comps:
        c = compare_semver(v, bound)
        if op == ">=" and c < 0 or op == "<=" and c > 0 or op == ">" and c <= 0 or op == "<" and c >= 0 or op == "=" and c != 0:
            return False
    return True


def _test_set_full(v: SemVer, comps: list[tuple[str, SemVer]]) -> bool:
    """比较器集合 + SemVer 预发布规则：预发布版本只有在该集合某比较器提到同一 core 的预发布时才可匹配。"""
    if not _test_set(v, comps):
        return False
    if v.prerelease and not any(b.prerelease and b.core == v.core for _op, b in comps):
        return False
    return True


def satisfies(version: str | SemVer, range_text: str) -> bool:
    v = parse_semver(version) if isinstance(version, str) else version
    return any(_test_set_full(v, comps) for comps in _parse_range(range_text, "$"))


def _candidates(sets: list[list[tuple[str, SemVer]]]) -> list[SemVer]:
    out: list[SemVer] = [SemVer(0, 0, 0), SemVer(0, 0, 0, ("0",))]
    seen = set()
    for comps in sets:
        for _op, v in comps:
            for cand in (v, SemVer(*v.core), SemVer(v.major, v.minor, v.patch + 1),
                         SemVer(v.major, v.minor + 1, 0), SemVer(v.major + 1, 0, 0),
                         SemVer(*v.core, ("0",)), SemVer(*v.core, ("alpha",))):
                if cand not in seen and (v.prerelease or len(cand.prerelease) == 0 or True):
                    seen.add(cand)
                    out.append(cand)
    return out


def ranges_overlap(a_text: str, b_text: str, path: str = "$") -> bool:
    a = _parse_range(a_text, path)
    b = _parse_range(b_text, path)
    for ca in a:
        for cb in b:
            for cand in _candidates([ca, cb]):
                if _test_set_full(cand, ca) and _test_set_full(cand, cb):
                    return True
    return False


def _is_hex_digest(s: Any) -> bool:
    return isinstance(s, str) and len(s) == 64 and all(c in "0123456789abcdef" for c in s)


def _require_keys(obj: Any, allowed: set[str], code: str, path: str, what: str) -> None:
    if not isinstance(obj, dict):
        raise CompatError(code, "%s 必须是 JSON 对象" % what, path, "按 app/schema 的闭合字段修正")
    extra = sorted(set(obj) - allowed)
    if extra:
        raise CompatError(code, "%s 含未知字段：%s" % (what, ", ".join(extra)), path + "." + extra[0],
                          "删除未知字段（闭合 schema，additionalProperties=false）")


def _check_requires(items: Any, path: str) -> list[dict]:
    if not isinstance(items, list):
        raise CompatError("NF-CMPAT-001", "requires 必须是数组", path, "写成 [{name,range,optional}]")
    out: list[dict] = []
    seen: set[str] = set()
    for i, req in enumerate(items):
        p = "%s[%d]" % (path, i)
        _require_keys(req, REQ_KEYS, "NF-CMPAT-001", p, "requires 项")
        name = req.get("name")
        if not isinstance(name, str) or not name.strip():
            raise CompatError("NF-CMPAT-001", "requires 项缺非空 name", p + ".name", "写能力名（如 slot-task）")
        if name in seen:
            raise CompatError("NF-CMPAT-001", "requires 重复能力：%s" % name, p + ".name", "每个能力只声明一次（合并 range）")
        seen.add(name)
        if "range" not in req:
            raise CompatError("NF-CMPAT-001", "requires 项缺 range", p + ".range", "写能力版本范围，如 >=1.0.0 <2.0.0")
        _parse_range(req["range"], p + ".range")
        optional = req.get("optional", False)
        if not isinstance(optional, bool):
            raise CompatError("NF-CMPAT-001", "requires.optional 必须是布尔", p + ".optional", "true/false")
        if "reason" in req and not isinstance(req["reason"], str):
            raise CompatError("NF-CMPAT-001", "requires.reason 必须是字符串", p + ".reason", "写可读原因")
        out.append({"name": name, "range": req["range"], "optional": optional,
                    **({"reason": req["reason"]} if "reason" in req else {})})
    return out


def _check_adapters(items: Any, path: str) -> list[dict]:
    if not isinstance(items, list):
        raise CompatError("NF-CMPAT-001", "adapters 必须是数组", path, "写成 [{id,from_major,to_major,description}]")
    out: list[dict] = []
    seen: set[str] = set()
    for i, ad in enumerate(items):
        p = "%s[%d]" % (path, i)
        _require_keys(ad, ADAPTER_KEYS, "NF-CMPAT-001", p, "adapters 项")
        aid = ad.get("id")
        if not isinstance(aid, str) or not re.match(r"^[a-z0-9][a-z0-9_.-]*$", aid):
            raise CompatError("NF-CMPAT-001", "adapter id 必须匹配 ^[a-z0-9][a-z0-9_.-]*$", p + ".id", "例：v1to2")
        if aid in seen:
            raise CompatError("NF-CMPAT-001", "adapter id 重复：%s" % aid, p + ".id", "每个 adapter id 唯一")
        seen.add(aid)
        for k in ("from_major", "to_major"):
            if not isinstance(ad.get(k), int) or isinstance(ad.get(k), bool) or ad[k] < 0:
                raise CompatError("NF-CMPAT-001", "adapter.%s 必须是非负整数" % k, p + "." + k, "写 major 号（如 1）")
        if ad["from_major"] >= ad["to_major"]:
            raise CompatError("NF-CMPAT-001", "adapter 必须 from_major < to_major（不允许降级/自适配）", p, "写显式升级 adapter，如 1→2")
        if not isinstance(ad.get("description"), str) or not ad["description"].strip():
            raise CompatError("NF-CMPAT-001", "adapter 缺可读 description", p + ".description", "说明迁移做了什么")
        if "to_spec_version" in ad:
            ts = parse_semver(ad["to_spec_version"], p + ".to_spec_version")
            if ts.major != ad["to_major"]:
                raise CompatError("NF-CMPAT-001", "to_spec_version 的 major 必须等于 to_major", p + ".to_spec_version", "major 对齐")
        if "add_requires" in ad:
            _check_requires(ad["add_requires"], p + ".add_requires")
        if "add_payload" in ad and not isinstance(ad["add_payload"], dict):
            raise CompatError("NF-CMPAT-001", "adapter.add_payload 必须是对象", p + ".add_payload", "写要并入 payload 的默认字段")
        out.append(ad)
    return out


def _legacy_like(doc: dict) -> bool:
    if "spec_version" in doc or doc.get("schema") == MANIFEST_SCHEMA:
        return False
    if isinstance(doc.get("schema"), str) and doc["schema"].startswith("nf-compat-manifest/"):
        return False  # 未知版本 schema → 当现代声明拒绝，不猜旧版
    return any(k in doc for k in ("schema", "name", "id", "pack_id", "kind", "requires", "capabilities", "payload"))


def normalize_manifest(doc: Any, path: str = "$") -> tuple[dict, dict]:
    """校验并归一化清单；返回 (normalized_manifest, info)。info={legacy,warnings,digest,source}."""
    if not isinstance(doc, dict):
        raise CompatError("NF-CMPAT-001", "清单顶层必须是 JSON 对象", path, "按 app/schema/nf-compat-manifest.schema.json 修正")
    if "spec_version" not in doc and _legacy_like(doc):
        # legacy 只读：无 spec_version 的旧清单按 legacy/1.0.0 解析，保留原文 payload，不静默当现代兼容。
        lid = doc.get("id") or doc.get("pack_id") or doc.get("name") or doc.get("schema") or "legacy"
        if not isinstance(lid, str):
            lid = str(lid)
        schema_s = str(doc.get("schema") or "")
        kind = doc.get("kind") if doc.get("kind") in KINDS else (
            "domain_pack" if ("domain_pack" in schema_s or "pack" in schema_s.lower() or "domain_pack" in lid.lower()) else "protocol")
        reqs: list[dict] = []
        raw = doc.get("requires", doc.get("capabilities"))
        if isinstance(raw, dict):
            raw = [{"name": k, "range": v if isinstance(v, str) else ">=1.0.0"} for k, v in raw.items()]
        if isinstance(raw, list):
            for it in raw:
                if isinstance(it, str):
                    m = re.match(r"^([A-Za-z0-9_.:/-]+?)\s+([<>=].*)$", it.strip())
                    reqs.append({"name": m.group(1) if m else it.strip(), "range": m.group(2) if m else "*", "optional": False})
                elif isinstance(it, dict) and isinstance(it.get("name"), str):
                    reqs.append({"name": it["name"], "range": it.get("range", "*"), "optional": bool(it.get("optional", False))})
                else:
                    raise CompatError("NF-CMPAT-001", "旧清单 requires 项无法识别", path + ".requires[%d]" % len(reqs),
                                      "对象 {name,range?} 或字符串 name；无法识别拒绝，不猜")
        norm = {
            "schema": MANIFEST_SCHEMA, "kind": kind, "id": lid,
            "name": str(doc.get("name") or doc.get("title") or lid),
            "spec_version": "1.0.0", "requires": reqs, "adapters": [],
            "payload": copy.deepcopy(doc),
        }
        digest = digest_excluding(doc, [])
        warnings = [{
            "code": "LEGACY_MANIFEST",
            "message": "旧版清单无 spec_version/schema=%s：按 legacy/1.0.0 只读解析（原文保留在 payload）；不是原生兼容声明，不会静默视为兼容" % MANIFEST_SCHEMA,
            "fix": "为清单补 nf-compat-manifest/1 与 spec_version/requires/adapters；旧版仅支持只读",
        }]
        return norm, {"legacy": True, "warnings": warnings, "digest": digest, "source": doc}

    _require_keys(doc, MANIFEST_KEYS, "NF-CMPAT-001", path, "nf-compat-manifest/1")
    if doc.get("schema") != MANIFEST_SCHEMA:
        raise CompatError("NF-CMPAT-001", "schema 必须是 %s，实际 %r" % (MANIFEST_SCHEMA, doc.get("schema")), path + ".schema",
                          "声明 nf-compat-manifest/1；未知 schema 版本不猜")
    kind = doc.get("kind")
    if kind not in KINDS:
        raise CompatError("NF-CMPAT-001", "kind 必须是 %s 之一，实际 %r" % ("|".join(KINDS), kind), path + ".kind", "protocol|domain_pack|plugin")
    for k in ("id", "name"):
        if not isinstance(doc.get(k), str) or not doc[k].strip():
            raise CompatError("NF-CMPAT-001", "清单缺非空 %s" % k, path + "." + k, "写稳定 id / 可读 name")
    for k in ("id",):
        if not re.match(r"^[A-Za-z0-9][A-Za-z0-9_.:/-]*$", doc[k]):
            raise CompatError("NF-CMPAT-001", "id 含非法字符（只允许字母数字 _.:/-）", path + ".id", "例：slot-task-protocol")
    if "spec_version" not in doc:
        raise CompatError("NF-CMPAT-001", "清单缺 spec_version", path + ".spec_version", "写 semver（如 2.1.0）")
    parse_semver(doc["spec_version"], path + ".spec_version")
    reqs = _check_requires(doc.get("requires", []), path + ".requires")
    adapters = _check_adapters(doc.get("adapters", []), path + ".adapters")
    if "payload" in doc and not isinstance(doc["payload"], dict):
        raise CompatError("NF-CMPAT-001", "payload 必须是对象", path + ".payload", "把载荷放 JSON 对象里")
    digest = digest_excluding(doc, ["manifest_digest"])
    if "manifest_digest" in doc:
        if not _is_hex_digest(doc["manifest_digest"]) or doc["manifest_digest"] != digest:
            raise CompatError("NF-CMPAT-005", "manifest_digest 与规范化内容摘要不符（被篡改或过期）", path + ".manifest_digest",
                              "重算 manifest_digest=sha256(canonical(manifest 去掉 manifest_digest))：nf compat manifest --file <path>")
    norm = {
        "schema": MANIFEST_SCHEMA, "kind": kind, "id": doc["id"], "name": doc["name"],
        "spec_version": doc["spec_version"], "requires": reqs, "adapters": adapters,
        "payload": copy.deepcopy(doc.get("payload", {})),
    }
    return norm, {"legacy": False, "warnings": [], "digest": digest, "source": doc}


def validate_profile(doc: Any, path: str = "$") -> tuple[dict, str]:
    _require_keys(doc, PROFILE_KEYS, "NF-CMPAT-002", path, "nf-consumer-profile/1")
    if doc.get("schema") != PROFILE_SCHEMA:
        raise CompatError("NF-CMPAT-002", "schema 必须是 %s，实际 %r" % (PROFILE_SCHEMA, doc.get("schema")), path + ".schema",
                          "声明 nf-consumer-profile/1")
    if not isinstance(doc.get("id"), str) or not doc["id"].strip():
        raise CompatError("NF-CMPAT-002", "消费方 profile 缺非空 id", path + ".id", "写消费方 id（如 nf-core-3）")
    if "supported_spec" not in doc:
        raise CompatError("NF-CMPAT-002", "profile 缺 supported_spec", path + ".supported_spec", "写支持的 spec 版本范围，如 >=1.0.0 <3.0.0")
    _parse_range(doc["supported_spec"], path + ".supported_spec")
    caps = doc.get("capabilities", {})
    if not isinstance(caps, dict):
        raise CompatError("NF-CMPAT-002", "capabilities 必须是对象 map(name→range)", path + ".capabilities", "例 {\"slot-task\":\">=1.0.0 <2.0.0\"}")
    for name, rng in caps.items():
        if not isinstance(name, str) or not name.strip():
            raise CompatError("NF-CMPAT-002", "capabilities 能力名必须非空", path + ".capabilities", "写能力名")
        _parse_range(rng, path + ".capabilities." + name)
    if "legacy_read" not in doc or not isinstance(doc["legacy_read"], bool):
        raise CompatError("NF-CMPAT-002", "profile.legacy_read 必须是显式布尔", path + ".legacy_read", "明确写 true（接受旧版只读）或 false（拒绝旧版）")
    if "supports_adapters" in doc:
        sa = doc["supports_adapters"]
        if not isinstance(sa, list) or any(not isinstance(x, str) for x in sa):
            raise CompatError("NF-CMPAT-002", "supports_adapters 必须是字符串数组", path + ".supports_adapters", "写允许的 adapter id 列表（显式适配）")
    if "description" in doc and not isinstance(doc["description"], str):
        raise CompatError("NF-CMPAT-002", "description 必须是字符串", path + ".description", "写可读说明")
    norm = {
        "schema": PROFILE_SCHEMA, "id": doc["id"], "supported_spec": doc["supported_spec"],
        "capabilities": copy.deepcopy(caps), "supports_adapters": list(doc.get("supports_adapters", [])),
        "legacy_read": doc["legacy_read"],
    }
    if "description" in doc:
        norm["description"] = doc["description"]
    return norm, digest_excluding(doc, [])


def _reason(code: str, message: str, fix: str, *, requirement: str | None = None,
            actual: str | None = None, blocking: bool = True) -> dict:
    r: dict[str, Any] = {"code": code, "message": message, "fix": fix, "blocking": blocking}
    if requirement is not None:
        r["requirement"] = requirement
    if actual is not None:
        r["actual"] = actual
    return r


def negotiate(manifest_doc: Any, profile_doc: Any, *, manifest_path: str = "manifest", profile_path: str = "profile") -> dict:
    """计算 nf-compat-result/1（含 result_digest；不含 gate）。"""
    manifest, minfo = normalize_manifest(manifest_doc, manifest_path)
    profile, pd_digest = validate_profile(profile_doc, profile_path)
    reasons: list[dict] = []
    warnings: list[dict] = list(minfo["warnings"])
    missing: list[str] = []
    optional_missing: list[str] = []
    unsupported: list[dict] = []
    checks: list[dict] = []
    adaptations: list[dict] = []
    legacy = bool(minfo["legacy"])
    spec = manifest["spec_version"]
    effective = manifest
    effective_spec = spec
    verdict = "compatible"

    def _add_check(cid: str, ok: bool, detail: str) -> None:
        checks.append({"id": cid, "ok": ok, "detail": detail})

    # 1) legacy 接受
    if legacy:
        if not profile["legacy_read"]:
            reasons.append(_reason("LEGACY_NOT_ACCEPTED",
                                   "清单是旧版（无 spec_version），消费方 %s 的 legacy_read=false，拒绝只读兼容" % profile["id"],
                                   "把清单升级为 nf-compat-manifest/1 + spec_version；或消费方显式设 legacy_read=true 并接受 legacy/1.0.0",
                                   requirement="legacy_read=true", actual="legacy 清单 / legacy_read=false"))
            _add_check("legacy_read", False, "profile.legacy_read=false")
        else:
            _add_check("legacy_read", True, "旧版清单按 legacy/1.0.0 只读解析，带 LEGACY_MANIFEST warning")

    # 2) spec 版本范围
    spec_ok = satisfies(effective_spec, profile["supported_spec"])
    _add_check("spec_range", spec_ok, "spec_version %s ∈ supported_spec %s = %s" % (effective_spec, profile["supported_spec"], spec_ok))
    if not spec_ok:
        sv = parse_semver(effective_spec)
        # 2a) 显式 adapter：清单声明 + 消费方允许 + 目标版本有效
        applied = None
        for ad in manifest["adapters"]:
            if ad["from_major"] != sv.major or ad["to_major"] <= sv.major:
                continue
            target_spec = ad.get("to_spec_version") or "%d.0.0" % ad["to_major"]
            if not satisfies(target_spec, profile["supported_spec"]):
                continue
            if ad["id"] not in profile["supports_adapters"]:
                reasons.append(_reason("ADAPTER_NOT_ALLOWED",
                                       "adapter %s 可将 %s 迁到 %s，但消费方 profile 未在 supports_adapters 显式允许" % (ad["id"], effective_spec, target_spec),
                                       "消费方显式把 %s 加入 supports_adapters，或升级消费方 supported_spec" % ad["id"],
                                       requirement="supports_adapters ∋ %s" % ad["id"], actual="不支持"))
                continue
            # 执行声明的确定性变换
            target = copy.deepcopy(manifest)
            target["spec_version"] = target_spec
            target["requires"] = list(target["requires"]) + copy.deepcopy(ad.get("add_requires", []))
            if ad.get("add_payload"):
                merged = dict(target["payload"])
                merged.update(copy.deepcopy(ad["add_payload"]))
                target["payload"] = merged
            try:
                target_norm, _ = normalize_manifest(
                    {"schema": MANIFEST_SCHEMA, "kind": target["kind"], "id": target["id"], "name": target["name"],
                     "spec_version": target["spec_version"], "requires": target["requires"],
                     "adapters": [], "payload": target["payload"]}, "adapter.result")
            except CompatError as exc:
                reasons.append(_reason("ADAPTER_TARGET_INVALID", "adapter %s 的目标清单无效：%s" % (ad["id"], exc.message),
                                       exc.fix, requirement=ad["id"], actual=exc.path))
                _add_check("adapter_target", False, "adapter %s target invalid: %s" % (ad["id"], exc.message))
                continue
            # 目标 requires 必须全部满足
            t_missing: list[str] = []
            t_unsup: list[dict] = []
            for req in target_norm["requires"]:
                caps = profile["capabilities"]
                if req["name"] not in caps:
                    if not req.get("optional"):
                        t_missing.append(req["name"])
                elif not ranges_overlap(req["range"], caps[req["name"]], "requires." + req["name"]):
                    if not req.get("optional"):
                        t_unsup.append({"name": req["name"], "required": req["range"], "supported": caps[req["name"]], "optional": False})
            if t_missing or t_unsup:
                reasons.append(_reason("ADAPTER_TARGET_INVALID",
                                       "adapter %s 目标 %s 的 requires 未全满足（missing=%s unsupported=%s）" % (ad["id"], target_spec, t_missing, t_unsup),
                                       "补齐消费方能力，或不要启用该 adapter", requirement=ad["id"], actual=jsonish(target_norm["requires"])))
                _add_check("adapter_target", False, "adapter %s target requires missing=%s unsupported=%s" % (ad["id"], t_missing, t_unsup))
                continue
            applied = (ad, target_norm, target_spec)
            break
        if applied is not None:
            ad, target_norm, target_spec = applied
            effective = target_norm
            effective_spec = target_spec
            verdict = "adapt"
            t_digest = digest_excluding({k: target_norm[k] for k in ("schema", "kind", "id", "name", "spec_version", "requires", "payload")}, [])
            adaptations.append({
                "adapter_id": ad["id"], "from_spec_version": spec, "to_spec_version": target_spec,
                "description": ad["description"], "added_requires": [r["name"] for r in ad.get("add_requires", [])],
                "payload_transformed": bool(ad.get("add_payload")), "target_manifest_digest": t_digest, "target_valid": True,
            })
            reasons.append(_reason("SPEC_ADAPTED",
                                   "spec %s 不在 supported_spec %s；经显式 adapter %s 迁移到 %s（payload 保留%s）" % (
                                       spec, profile["supported_spec"], ad["id"], target_spec, "并按声明并入默认字段" if ad.get("add_payload") else ""),
                                   "无需修复；消费方已显式允许 %s" % ad["id"],
                                   requirement="spec ∈ %s" % profile["supported_spec"], actual=spec, blocking=False))
            _add_check("adapter_target", True, "adapter %s target %s valid; requires satisfied" % (ad["id"], target_spec))
            # 适配后 requires 已在上面验证全满足；复用 effective
            spec_ok = True
        else:
            if not any(r["code"] in ("ADAPTER_NOT_ALLOWED", "ADAPTER_TARGET_INVALID") for r in reasons):
                reasons.append(_reason("SPEC_UNSUPPORTED",
                                       "spec_version %s 不在消费方 %s 的 supported_spec %s 内，且清单没有可用显式 adapter（未知/更高 major 不自动适配）" % (
                                           spec, profile["id"], profile["supported_spec"]),
                                       "升级消费方 supported_spec；或由清单提供显式 adapter（from_major=%d,to_major=%d）且消费方 supports_adapters 允许；或降级清单 spec" % (sv.major, sv.major + 1),
                                       requirement="spec ∈ %s" % profile["supported_spec"], actual=spec))
            _add_check("spec_range", False, "spec_version %s ∉ supported_spec %s, no allowed adapter" % (spec, profile["supported_spec"]))

    # 3) requires（适配后则验证的是目标 requires）
    if not (verdict == "adapt"):
        for req in effective["requires"]:
            name, rng, optional = req["name"], req["range"], bool(req.get("optional"))
            caps = profile["capabilities"]
            if name not in caps:
                if optional:
                    optional_missing.append(name)
                    warnings.append({"code": "OPTIONAL_CAPABILITY_MISSING",
                                     "message": "可选能力 %s 未提供（需要 %s）；不阻塞加载" % (name, rng),
                                     "fix": "如需该可选能力，由消费方提供 %s；否则可忽略" % name})
                    _add_check("requires:" + name, True, "optional missing → warning only")
                else:
                    missing.append(name)
                    reasons.append(_reason("CAPABILITY_MISSING",
                                           "必需能力 %s 缺失（需要版本 %s），消费方 %s 未声明该能力" % (name, rng, profile["id"]),
                                           "由消费方提供能力 %s（版本满足 %s），或把该 requires 显式标为 optional=true 并说明原因" % (name, rng),
                                           requirement="%s %s" % (name, rng), actual="missing"))
                    _add_check("requires:" + name, False, "required capability missing")
            elif not ranges_overlap(rng, caps[name], "requires." + name):
                unsupported.append({"name": name, "required": rng, "supported": caps[name], "optional": optional})
                if optional:
                    warnings.append({"code": "OPTIONAL_CAPABILITY_UNSUPPORTED",
                                     "message": "可选能力 %s 版本不满足：需要 %s，消费方支持 %s；不阻塞加载" % (name, rng, caps[name]),
                                     "fix": "升级消费方能力 %s 到 %s，或忽略可选能力" % (name, rng)})
                    _add_check("requires:" + name, True, "optional unsupported → warning only")
                else:
                    reasons.append(_reason("CAPABILITY_UNSUPPORTED",
                                           "必需能力 %s 版本不满足：需要 %s，消费方 %s 只支持 %s" % (name, rng, profile["id"], caps[name]),
                                           "升级消费方能力 %s 到与 %s 有交集的版本，或放宽清单 requires range" % (name, rng),
                                           requirement="%s %s" % (name, rng), actual="%s %s" % (name, caps[name])))
                    _add_check("requires:" + name, False, "required capability range no overlap")
            else:
                _add_check("requires:" + name, True, "satisfied: %s ∩ %s ≠ ∅" % (rng, caps[name]))

    blocking = any(r["blocking"] for r in reasons)
    if blocking:
        verdict = "incompatible"
    compatible = verdict in ("compatible", "adapt")
    if verdict == "compatible":
        reasons.insert(0, _reason("COMPATIBLE",
                                  "清单 %s@%s 与消费方 %s 兼容（supported_spec %s；%d 条 requires 均满足）" % (
                                      manifest["id"], spec, profile["id"], profile["supported_spec"], len(effective["requires"])),
                                  "无需修复", requirement="spec ∈ %s" % profile["supported_spec"], actual=spec, blocking=False))
    payload_digest = digest_excluding(effective["payload"], [])
    result = {
        "schema": RESULT_SCHEMA,
        "manifest_id": manifest["id"], "kind": manifest["kind"], "spec_version": spec,
        "effective_spec_version": effective_spec,
        "consumer_id": profile["id"], "manifest_digest": minfo["digest"], "consumer_digest": pd_digest,
        "verdict": verdict, "compatible": compatible, "load_allowed": compatible, "legacy": legacy,
        "payload_digest": payload_digest,
        "reasons": reasons, "missing": missing, "optional_missing": optional_missing,
        "unsupported": unsupported, "adaptations": adaptations, "warnings": warnings, "checks": checks,
    }
    result["result_digest"] = digest_excluding(result, ["result_digest", "gate"])
    return result


def jsonish(v: Any) -> str:
    import json
    return json.dumps(v, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def load_gate(manifest_doc: Any, profile_doc: Any, **kw: Any) -> dict:
    """兼容门禁：纯判定；不执行 payload。返回 result + gate。
    blocked → load_allowed=false, gate.loaded=false（零加载零动作）；allow → 仅表示调用方可加载，本判定不加载不返回 payload。
    """
    res = negotiate(manifest_doc, profile_doc, **kw)
    allowed = bool(res["load_allowed"])
    if allowed:
        expl = ("允许加载：verdict=%s%s；payload 保留（digest=%s），本门禁不执行加载、不回传 payload" % (
            res["verdict"], "，经显式 adapter %s" % res["adaptations"][0]["adapter_id"] if res["adaptations"] else "", res["payload_digest"]))
    else:
        expl = ("已阻止加载（blocked，零加载零动作）：%s" % "；".join(
            "%s: %s" % (r["code"], r["message"]) for r in res["reasons"] if r["blocking"]))
    res["gate"] = {"decision": "allow" if allowed else "blocked", "load_allowed": allowed,
                   "loaded": False, "payload_returned": False, "explanation": expl}
    return res


def make_manifest_digest(doc: dict) -> str:
    """给现代清单补/重算 manifest_digest（不改输入）。"""
    return digest_excluding(doc, ["manifest_digest"])
