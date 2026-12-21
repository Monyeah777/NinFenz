"""完整性库与真实 V7 产物流的集成胶水：export-checksum verify → WORM ledger/checkpoint/外部锚点/pin。

流程（真实审计锚定，不只是孤立库）：
  verify(dir, trusted_public_keys) → 必为 valid（含可选 .sig 验签）
  → 把本次 verify_digest / manifest_digest / manifest_sha256 / 目录 / 签名 key_id 作为 payload
    追加到 WORM 哈希链账本（只追加）；
  → 用 Ed25519 私钥签 checkpoint（覆盖账本当前条数/头摘要）；
  → 追加到外部锚点哈希链 anchor log；
  → 导出 pin（应复制到外部介质；verify 时可传回，防 anchor 日志回滚/删尾）。
校验时：verify_ledger_with_anchor（+pin）→ 当前 xc.verify 结果必须 valid 且 verify_digest 等与
账本中最近的匹配锚定记录一致，且该记录位于已签名 checkpoint 覆盖范围内 → 才 verified=True。
"""
from __future__ import annotations

import os
import time
from pathlib import Path
from typing import Any

from . import export_checksum as xc
from . import worm_ledger as wl
from .canonical import canonical_bytes, loads_strict, sha256_hex

ANCHOR_PAYLOAD_KIND = "nf-export-checksum-anchor/1"


def _anchor_payload(res: dict, at: int) -> dict:
    dirp = Path(res["dir"])
    mraw = (dirp / xc.MANIFEST_NAME).read_bytes()
    doc = loads_strict(mraw)
    sig = res.get("signature_check")
    return {
        "kind": ANCHOR_PAYLOAD_KIND,
        "dir": res["dir"],
        "manifest_id": doc.get("id"),
        "manifest_digest": doc.get("manifest_digest"),
        "manifest_sha256": sha256_hex(mraw),
        "verify_digest": res["verify_digest"],
        "valid": True,
        "counts": dict(res["counts"]),
        "signed": bool(isinstance(sig, dict) and sig.get("valid") is True),
        "signature_key_id": sig.get("key_id") if isinstance(sig, dict) and sig.get("valid") else None,
        "at": at,
    }


def export_checksum_anchor(directory: Any, *, ledger_path: Any, anchor_path: Any, private_key: Any,
                           trusted_public_keys: Any, pin_out: Any = None, at: int | None = None) -> dict:
    """锚定一次通过的 export-checksum verify 结果到 WORM 账本+签名 checkpoint+外部锚点日志。"""
    if trusted_public_keys is None:
        raise wl.WormError("必须提供可信公钥（用于验签 checkpoint / manifest .sig）")
    keys = list(trusted_public_keys) if isinstance(trusted_public_keys, (list, tuple, set)) else [trusted_public_keys]
    if not keys:
        raise wl.WormError("可信公钥列表为空")
    res = xc.verify(directory, trusted_public_keys=keys)
    if not res.get("valid"):
        raise wl.WormError("export-checksum 校验未通过，拒绝锚定无效结果：" + xc.first_problem(res))
    now = int(time.time()) if at is None else int(at)
    payload = _anchor_payload(res, now)
    ledger_path = Path(ledger_path)
    anchor_path = Path(anchor_path)
    entry = wl.WormLedger(ledger_path).append(payload, at=now)
    checkpoint = wl.create_checkpoint(ledger_path, private_key, at=now)
    record = wl.anchor_checkpoint(anchor_path, checkpoint, keys, at=now)
    pin = wl.anchor_pin(anchor_path, keys)
    pin_path = None
    if pin_out is not None:
        p = Path(pin_out)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(canonical_bytes(pin))
        pin_path = p.as_posix()
    return {
        "ok": True,
        "anchored": True,
        "dir": res["dir"],
        "entry": {"seq": entry["seq"], "digest": entry["digest"]},
        "checkpoint": checkpoint,
        "anchor_record": {"index": record["index"], "digest": record["digest"]},
        "pin": pin,
        "pin_path": pin_path,
        "verify_digest": res["verify_digest"],
        "manifest_digest": payload["manifest_digest"],
        "manifest_sha256": payload["manifest_sha256"],
        "signature_checked": bool(res.get("signature_check") is not None),
        "signature_key_id": payload["signature_key_id"],
    }


def export_checksum_anchor_verify(directory: Any, *, ledger_path: Any, anchor_path: Any,
                                  trusted_public_keys: Any, pin: Any = None) -> dict:
    """校验当前 export-checksum 结果是否与 WORM 账本中已签名锚定记录一致（可带外部 pin）。"""
    if trusted_public_keys is None:
        raise wl.WormError("必须提供可信公钥（用于验签 checkpoint / manifest .sig）")
    keys = list(trusted_public_keys) if isinstance(trusted_public_keys, (list, tuple, set)) else [trusted_public_keys]
    view = wl.verify_ledger_with_anchor(ledger_path, anchor_path, keys, pin=pin)
    res = xc.verify(directory, trusted_public_keys=keys)
    if not res.get("valid"):
        raise wl.WormError("当前 export-checksum 校验未通过，不能与锚定记录比对：" + xc.first_problem(res))
    ledger_view = wl.verify_ledger(ledger_path, include_entries=True)
    entries = ledger_view["entries"]
    matches = [
        e for e in entries
        if isinstance(e.get("payload"), dict)
        and e["payload"].get("kind") == ANCHOR_PAYLOAD_KIND
        and e["payload"].get("dir") == res["dir"]
    ]
    if not matches:
        raise wl.WormError("锚点账本中没有该导出目录的 export-checksum 锚定记录")
    entry = matches[-1]
    payload = entry["payload"]
    if entry["seq"] > view["checkpoint_count"]:
        raise wl.WormError("匹配的锚定记录位于已签名 checkpoint 覆盖范围之后（未锚定尾部拒绝）")
    dirp = Path(res["dir"])
    mraw = (dirp / xc.MANIFEST_NAME).read_bytes()
    doc = loads_strict(mraw)
    expected = {
        "manifest_digest": doc.get("manifest_digest"),
        "manifest_sha256": sha256_hex(mraw),
        "verify_digest": res["verify_digest"],
    }
    for field, actual in expected.items():
        if payload.get(field) != actual:
            raise wl.WormError("当前 export-checksum 结果与已锚定记录不一致（回滚/篡改/重签拒绝）：" + field)
    sig = res.get("signature_check")
    return {
        "ok": True,
        "verified": True,
        "dir": res["dir"],
        "entry_seq": entry["seq"],
        "entry_digest": entry["digest"],
        "ledger_id": view["ledger_id"],
        "ledger_count": view["ledger_count"],
        "ledger_head": view["ledger_head"],
        "checkpoint_count": view["checkpoint_count"],
        "checkpoint_head": view["checkpoint_head"],
        "anchor_count": view["anchor_count"],
        "anchor_head": view["anchor_head"],
        "pin_checked": bool(pin is not None),
        "verify_digest": res["verify_digest"],
        "manifest_digest": expected["manifest_digest"],
        "manifest_sha256": expected["manifest_sha256"],
        "signature_checked": bool(sig is not None),
        "signature_valid": bool(sig.get("valid")) if isinstance(sig, dict) else None,
        "signature_key_id": sig.get("key_id") if isinstance(sig, dict) and sig.get("valid") else None,
    }


# --------------------------------------------------------------------------- 通用旁路 .sig 验签 helper（V7-51/80/43 等 verify/show 复用）
def _sidecar_trusted_sources(trusted_public_keys: Any) -> list[Any]:
    if trusted_public_keys is not None:
        if isinstance(trusted_public_keys, (str, Path)):
            return [trusted_public_keys]
        return list(trusted_public_keys)
    raw = os.environ.get("NF_INTEGRITY_TRUSTED_KEYS", "")
    return [part for part in raw.split(os.pathsep) if part]


def sidecar_signature_check(sidecar_path: Any, raw: bytes, domain: str, trusted_public_keys: Any = None,
                            *, path_label: str | None = None) -> dict | None:
    """可复用的旁路 Ed25519 .sig 检测：文件不存在返回 None（调用方不添加字段/旧输出不变）。

    返回中性 signature_check 结构（issues 仅 {code,message}）；各调用模块再把 code/message 映射到
    自己的 issue 形状（preservation: kind=signature；review: kind=invalid；build receipt: kind=integrity）。
    """
    sp = Path(sidecar_path)
    if not (sp.exists() or sp.is_symlink()):
        return None
    from . import ed25519_sign as _es

    label = path_label or sp.name
    issues: list[dict] = []

    def _fail(code: str, message: str) -> dict:
        issues.append({"code": code, "message": message})
        return {"present": True, "valid": False, "status": "invalid", "path": label, "issues": issues}

    if not sp.is_file():
        return _fail("sig_not_regular", "旁路签名文件存在但不是普通文件（拒绝跟符号链接/目录）: " + label)
    try:
        sraw = sp.read_bytes()
    except OSError as exc:
        return _fail("sig_unreadable", f"旁路签名文件不可读：{exc}")
    try:
        from .canonical import loads_strict as _loads_strict
        env = _loads_strict(sraw)
    except Exception as exc:
        return _fail("sig_malformed", f"旁路签名信封不是合法 JSON：{exc}")
    if not isinstance(env, dict):
        return _fail("sig_malformed", "旁路签名信封必须是 JSON 对象")
    key_id = env.get("key_id") if isinstance(env.get("key_id"), str) else None
    env_domain = env.get("domain") if isinstance(env.get("domain"), str) else None
    sources = _sidecar_trusted_sources(trusted_public_keys)
    if not sources:
        out = _fail("sig_trust_missing", "存在旁路签名 .sig 但未配置可信公钥（用 trusted_public_keys 或环境变量 NF_INTEGRITY_TRUSTED_KEYS 提供公钥 JSON 文件）")
    else:
        keys: dict[str, bytes] = {}
        trust_errors: list[str] = []
        for source in sources:
            try:
                pub = _es.load_public_key(source)
            except Exception as exc:
                trust_errors.append(str(exc))
                continue
            keys[sha256_hex(pub)] = pub
        if not keys:
            out = _fail("sig_trust_invalid", "可信公钥全部加载失败：" + "; ".join(trust_errors[:3]))
        elif trust_errors:
            out = _fail("sig_trust_invalid", "存在无法加载的可信公钥：" + "; ".join(trust_errors[:3]))
        elif key_id not in keys:
            out = _fail("sig_untrusted_key", "签名 key_id=" + str(key_id) + " 不在可信公钥集合中（错 key / 未信任）")
        elif env_domain != domain:
            out = _fail("sig_domain_mismatch", "旁路签名 domain 必须为 " + domain + "（域分离拒绝）")
        elif env.get("payload_sha256") != sha256_hex(raw if isinstance(raw, bytes) else b""):
            out = _fail("sig_payload_mismatch", "旁路签名 payload_sha256 与产物原始字节不一致（产物被改）")
        elif not _es.verify_bytes(env, raw if isinstance(raw, bytes) else b"", keys[key_id], expected_domain=domain):
            out = _fail("sig_invalid", "旁路签名 Ed25519 验签失败（签名被改/错 key/内容不符）")
        else:
            out = {"present": True, "valid": True, "status": "valid", "path": label, "issues": []}
    if key_id:
        out["key_id"] = key_id
    if env_domain:
        out["domain"] = env_domain
    return out
