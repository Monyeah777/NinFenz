"""nf-verify/1 验证判定与报告（cc_verify 骨架；FR-V-01 / 计划 §7.3/§8.2）。

判定表（与向量集 level 族逐条一致，冻结在 results/trust/trust_vectors.json）：
- 事实四态：hash 只有 ok/invalid；signature/time_token/transparency_sth/public_anchor ∈
  ok/none/invalid；
- 任一 invalid → exit 1（验证失败）；achieved 从 T0 起按等级连续成立往上走；
- achieved < required → exit 2（不可判定，报告写清缺什么）；否则 exit 0；
- 策略非法（schema 不过 / required_level 非 T0-T4）→ exit 2，缺项码 POLICY-INVALID。

**接线边界（不夸大）**：hash 恒为真值；给了 head_signature（DSSE + issuer registry）才核
signature 事实；给了 nf-anchor/1（+ verifier）才核 time_token / transparency_sth 事实；
T4 公共锚仍未建（G4）。缺材料一律记 "none" 并如实报缺项，不把「没验/没材料」写成「验过」。
"""
from __future__ import annotations

from core.trust._defaults import DEFAULT_ROOT as _DEFAULT_ROOT  # noqa: E402

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from core import json_doc, json_schema
from core.trust import bundle as tb
from core.trust._verify_sections import (
    anchor_section,
    public_section,
    review_section,
    signature_section,
)
from core.trust.canonical import digest_of, is_digest

GUIDE = "修复指引："
SCHEMA = "nf-verify/1"
SCHEMA_REL = "protocol/trust/verify.schema.json"
POLICY_SCHEMA_REL = "protocol/trust/policy.schema.json"
LEVELS = ("T0", "T1", "T2", "T3", "T4")
FACT_OF_LEVEL = {"T1": "signature", "T2": "time_token",
                 "T3": "transparency_sth", "T4": "public_anchor"}
MISSING_CODES = {"T1": "SIGNATURE-MISSING", "T2": "ANCHOR-MISSING",
                 "T3": "WITNESS-MISSING", "T4": "PUBLIC-ANCHOR-MISSING"}
EXIT_OK = 0
EXIT_INVALID = 1
EXIT_UNDECIDABLE = 2
POLICY_INVALID_CODE = "POLICY-INVALID"
#: 各缺项码的 message/fix（NFR-AUDIT-01：缺什么/补什么/示例）。
MISSING_GUIDE = {
    "T1": ("缺可信签名（DSSE 或等价信封）",
           "对链头/bundle root 做 DSSE 签名并挂 issuer registry 后重验（G2）"),
    "T2": ("缺 RFC 3161 时间戳覆盖",
           "对 target_digest 跑 nf evidence timestamp stamp，把 token 挂进 nf-anchor/1（G2）"),
    "T3": ("缺透明日志 STH 与 witness 签名",
           "发布 STH 并收集达到 policy.anchors.witness_threshold 的 witness 签名（G4）"),
    "T4": ("缺公共锚（Sigstore/Rekor/公共 TSA）",
           "用公共日志/公共 TSA 对链头做 T4 锚（G4）"),
}


def load_schema(root: str = _DEFAULT_ROOT, rel: str = SCHEMA_REL) -> dict:
    """读冻结的 verify/policy schema（缺件/坏 JSON 直接抛，不静默降级）。"""
    path = Path(root) / rel
    if not path.is_file():
        raise ValueError(f"缺 schema：{rel}（{GUIDE}先落 protocol/trust 定义）")
    return json_doc.load(path, dict, what=rel)


def decide(facts: dict, required_level: str, policy_ok: bool = True) -> dict:
    """等级判定：返回与向量族一致的 {"achieved","exit_code","missing"}。"""
    if required_level not in LEVELS:
        raise ValueError(f"required_level 非法：{required_level!r}（{GUIDE}取 T0-T4）")
    if not policy_ok:
        return {"achieved": "none", "exit_code": EXIT_UNDECIDABLE,
                "missing": [POLICY_INVALID_CODE]}
    if facts.get("hash") != "ok" or any(
            facts.get(key) == "invalid" for key in FACT_OF_LEVEL.values()):
        return {"achieved": "none", "exit_code": EXIT_INVALID, "missing": []}
    achieved = "T0"
    for level in LEVELS[1:]:
        if facts.get(FACT_OF_LEVEL[level]) != "ok":
            break
        achieved = level
    if LEVELS.index(achieved) >= LEVELS.index(required_level):
        return {"achieved": achieved, "exit_code": EXIT_OK, "missing": []}
    missing = [MISSING_CODES[level]
               for level in LEVELS[LEVELS.index(achieved) + 1:LEVELS.index(required_level) + 1]]
    return {"achieved": achieved, "exit_code": EXIT_UNDECIDABLE, "missing": missing}


def skeleton_facts(hash_ok: bool) -> dict:
    """骨架事实：hash 取真值，其余四项为 none（G2/G3 未接线，如实标缺）。"""
    return {"hash": "ok" if hash_ok else "invalid", "signature": "none",
            "time_token": "none", "transparency_sth": "none", "public_anchor": "none"}


@dataclass(frozen=True)
class TrustReportOptions:
    """参数对象（审计 C-007：把成组参数收成不可变对象）。"""
    checks: list
    issues: list
    trust_roots: dict
    root: str = _DEFAULT_ROOT


def build_report(
    subject_kind: str,
    subject_digest: str,
    decision: dict,
    opts: TrustReportOptions,
) -> dict:
    """组装 nf-verify/1 报告；结构不过 schema 即抛（不产出半截报告）。"""

    checks = opts.checks
    issues = opts.issues
    trust_roots = opts.trust_roots
    root = opts.root
    report = {
        "schema": SCHEMA,
        "subject": {"kind": subject_kind, "digest": subject_digest},
        "level": {"required": decision["required"], "achieved": decision["achieved"]},
        "checks": checks,
        "issues": issues,
        "trust_roots": trust_roots,
        "no_scoring": True,
    }
    problems = json_schema.json_schema_check(report, load_schema(root))
    if problems:
        raise ValueError(f"报告结构不合 nf-verify/1：{problems[:3]}（{GUIDE}按冻结 schema 修）")
    return report


def _missing_issues(codes: list) -> list:
    out = []
    for code in codes:
        message, fix = MISSING_GUIDE.get(code, (code, "补齐对应证据后重验"))
        if code == POLICY_INVALID_CODE:
            message = "策略非法或不可解析"
            fix = "按 nf-trust-policy/1 修策略：issuers/algorithms/required_level/anchors 必填"
        out.append({"code": code, "message": message, "fix": fix})
    return out


@dataclass(frozen=True)
class TrustVerifyOptions:
    """参数对象（审计 C-007：把成组参数收成不可变对象）。"""
    anchor: dict | None = None
    anchor_verifiers: dict | None = None
    head_signature: dict | None = None
    registry: dict | None = None
    material: dict | None = None
    now: str | None = None
    human_review: dict | None = None
    public_anchor: dict | None = None
    public_anchor_verifier: object = None
    public_log_id: str = ''


def _policy_info(policy: Any, root: str) -> tuple[str, bool]:
    policy_schema = load_schema(root, POLICY_SCHEMA_REL)
    policy_problems = json_schema.json_schema_check(policy, policy_schema)
    raw_required = str((policy or {}).get("required_level") or "")
    required = raw_required if raw_required in LEVELS else "T0"
    policy_ok = not policy_problems and raw_required in LEVELS
    return required, policy_ok


def _bundle_info(bundle: dict, root: str) -> tuple[dict, bool, str]:
    bundle_schema = tb.load_schema(root)
    run = tb.verify_bundle(bundle, bundle_schema)
    hash_ok = bool(run["ok"])
    subject_digest = digest_of(bundle)
    if not is_digest(subject_digest):
        raise ValueError(f"无法计算 subject digest（{GUIDE}检查 canonical 编码）")
    return run, hash_ok, subject_digest


def _initial_checks(hash_ok: bool, run: dict) -> list:
    return [
        {"id": "A1-bundle-integrity", "ok": hash_ok,
         "detail": "bundle 结构/Merkle 根/逐叶 proof 全过" if hash_ok
                   else "bundle 校验失败：" + "；".join(run["issues"][:2])},
    ]


def _trust_roots(policy: Any) -> dict:
    return {
        "issuers": [str(item.get("id")) for item in (policy or {}).get("issuers") or []
                    if isinstance(item, dict)],
        "tsa": [str(item.get("id")) for item in (policy or {}).get("tsa_roots") or []
                if isinstance(item, dict)],
    }


def verify(
    bundle: dict,
    policy: dict,
    root: str = _DEFAULT_ROOT,
    opts: TrustVerifyOptions | None = None,
) -> dict:
    """验证 claim bundle：返回 {"report","decision","exit_code"}（不打印、不退出）。

    head_signature 给了就核链头签名（nf-chain-head/1 + DSSE + registry）→ signature 事实；
    anchor 给了就核 nf-anchor/1 → time_token/transparency_sth 事实，target = subject_digest
    （bundle 的规范摘要；锚必须绑这个对象）。缺 registry/material/verifier 记 none，不假装验过。
    """

    opts = opts if opts is not None else TrustVerifyOptions()
    anchor = opts.anchor
    anchor_verifiers = opts.anchor_verifiers  # noqa: F841
    head_signature = opts.head_signature  # noqa: F841
    registry = opts.registry  # noqa: F841
    material = opts.material  # noqa: F841
    now = opts.now  # noqa: F841
    human_review = opts.human_review  # noqa: F841
    public_anchor = opts.public_anchor  # noqa: F841
    public_anchor_verifier = opts.public_anchor_verifier  # noqa: F841
    public_log_id = opts.public_log_id  # noqa: F841
    required, policy_ok = _policy_info(policy, root)
    run, hash_ok, subject_digest = _bundle_info(bundle, root)
    facts = skeleton_facts(hash_ok)
    checks = _initial_checks(hash_ok, run)
    anchor = anchor_section(opts.anchor, subject_digest, policy,
                            opts.anchor_verifiers, root)
    if anchor["facts"] is not None:
        facts.update(anchor["facts"])
    checks.extend(anchor["checks"])
    signature = signature_section(opts.head_signature, subject_digest, opts.registry,
                                  opts.material, opts.now, root)
    if signature["facts"] is not None:
        facts.update(signature["facts"])
    checks.extend(signature["checks"])
    public = public_section(opts.public_anchor, opts.public_anchor_verifier,
                            opts.public_log_id, subject_digest, root)
    if public["facts"] is not None:
        facts.update(public["facts"])
    checks.extend(public["checks"])
    review = review_section(opts.human_review, subject_digest,
                            opts.registry, opts.material, opts.now, root)
    checks.extend(review["checks"])
    decision = decide(facts, required, policy_ok=policy_ok)
    decision["required"] = required
    issues = _missing_issues(decision["missing"])
    issues.extend(anchor["issues"])
    issues.extend(signature["issues"])
    issues.extend(review["issues"])
    issues.extend(public["issues"])
    if not hash_ok:
        issues.insert(0, {"code": "BUNDLE-INVALID",
                          "message": "bundle 自洽性校验失败（" +
                                     "；".join(run["issues"][:2]) + "）",
                          "fix": "重算 bundle，或修复被证数据后重新打包"})
    trust_roots = _trust_roots(policy)
    report = build_report(
        'bundle',
        subject_digest,
        decision,
        opts=TrustReportOptions(checks=checks, issues=issues, trust_roots=trust_roots, root=root),
    )
    return {"report": report, "decision": decision, "exit_code": decision["exit_code"]}
