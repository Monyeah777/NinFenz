"""append-only WORM 式哈希链账本 + 签名 checkpoint + 外部锚点日志（nf-worm-*/1）。

条目 JSONL（canonical JSON，一行一条，行尾 LF）：
  {"format":"nf-worm-entry/1","ledger_id":..,"seq":1..N,"prev":<前一条 digest 或 64 个 0>,
   "at":<unix 秒>,"payload":<任意 canonical JSON>,"digest":<sha256(域+无 digest 的 canonical body)>}
签名 checkpoint（Ed25519，域 nf.worm.checkpoint/1）固定 ledger_id/count/head/at/key_id：
  - 防截断：账本条数必须 >= checkpoint.count；
  - 防旧树回滚/分叉：账本第 checkpoint.count 条的 digest 必须等于 checkpoint.head；
  - checkpoint 本身由可信公钥验签。
外部锚点日志（append-only 哈希链，每行一个带 index/prev/digest 的记录，内嵌签名 checkpoint）：
  - 逐条重验 checkpoint 签名，ledger_id 一致，checkpoint.count 严格递增（拒绝重放旧 checkpoint）；
  - 验证账本时以最新锚点 checkpoint 为准，检出截断/回滚/替换前缀；
  - 锚点日志本身也可能被整体回滚到旧副本：调用方可把 anchor_pin() 的 pin 存在他处，
    再用 verify_anchor_against_pin()/verify_ledger_with_anchor(..., pin=...) 检出锚点日志回滚。

诚实边界（不是分布式系统/不是真 WORM 存储）：
- 所有状态都是本地普通文件；拥有这些文件写权限的攻击者可整体删除账本+checkpoint+锚点，
  或回滚到一份旧的完整快照；只有你把最新锚点/pin 复制到其写权限之外（另一介质/主机/可信时间戳）
  并信任该副本，才能检出整树删除/回滚。持有私钥者可以重签伪造 checkpoint。
- 本模块不提供修改/删除条目的 API；append 只在锁内先完整校验既有链再追加，验证失败 fail-closed。
- 写入者可在未签名 checkpoint 的尾部继续追加条目（这是 append-only 允许的增长），
  新尾部只有在被签名 checkpoint 锚定后才获得防回滚保护。
"""
from __future__ import annotations

import json
import os
import re
import tempfile
import time
import uuid
from pathlib import Path
from typing import Any, Iterable

from .canonical import CanonicalError, canonical_bytes, loads_strict, sha256_hex
from .ed25519_sign import SignatureError, load_public_key, load_seed, public_key_from_seed, sign_bytes, verify_bytes
from .file_lock import FileLock

ENTRY_FORMAT = "nf-worm-entry/1"
CHECKPOINT_FORMAT = "nf-worm-checkpoint/1"
ANCHOR_FORMAT = "nf-worm-anchor/1"
ANCHOR_PIN_FORMAT = "nf-worm-anchor-pin/1"
GENESIS_DIGEST = "0" * 64
CHECKPOINT_DOMAIN = "nf.worm.checkpoint/1"
ANCHOR_DOMAIN = "nf.worm.anchor/1"
ENTRY_DOMAIN = "nf.worm.entry/1"
_HEX64 = re.compile(r"^[0-9a-f]{64}$")
_LEDGER_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")
_ENTRY_KEYS = frozenset({"format", "ledger_id", "seq", "prev", "at", "payload", "digest"})
_CHECKPOINT_KEYS = frozenset({"format", "alg", "ledger_id", "count", "head", "at", "key_id", "signature"})
_ANCHOR_KEYS = frozenset({"format", "index", "prev", "at", "checkpoint", "digest"})
_PIN_KEYS = frozenset({"format", "index", "digest", "ledger_id", "checkpoint_count", "checkpoint_head"})


class WormError(ValueError):
    """WORM 账本/checkpoint/锚点校验或写入失败（fail-closed）。"""


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _read_json(path: Any) -> Any:
    p = Path(path)
    try:
        return loads_strict(p.read_bytes())
    except FileNotFoundError as exc:
        raise WormError(f"文件不存在: {p}") from exc
    except Exception as exc:
        raise WormError(f"JSON 解析失败: {p}: {exc}") from exc


def _write_atomic(path: Any, data: bytes) -> Path:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".nf-worm-tmp-", dir=str(target.parent))
    tmp = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        fd = -1
        os.replace(tmp, target)
    finally:
        if fd >= 0:  # pragma: no cover
            try:
                os.close(fd)
            except OSError:
                pass
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
    return target


def _append_line_fsync(path: Path, line: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    flags = os.O_WRONLY | os.O_APPEND | os.O_CREAT | getattr(os, "O_BINARY", 0)
    fd = os.open(str(path), flags, 0o644)
    try:
        view = memoryview(line)
        while view:
            n = os.write(fd, view)
            if n <= 0:  # pragma: no cover
                raise OSError("追加写入未推进")
            view = view[n:]
        os.fsync(fd)
    finally:
        os.close(fd)


def _entry_digest(body: dict) -> str:
    return sha256_hex(ENTRY_DOMAIN.encode("ascii") + b"\x00" + canonical_bytes(body))


def _parse_jsonl_lines(raw: bytes, label: str) -> list[Any]:
    if raw == b"":
        return []
    if not raw.endswith(b"\n"):
        raise WormError(f"{label} 末尾缺少换行（疑似撕裂/截断写入）")
    lines = raw[:-1].split(b"\n")
    values: list[Any] = []
    for idx, line in enumerate(lines, 1):
        if line == b"":
            raise WormError(f"{label} 第 {idx} 行为空行")
        try:
            values.append(loads_strict(line))
        except Exception as exc:
            raise WormError(f"{label} 第 {idx} 行 JSON 非法: {exc}") from exc
    return values


def _verify_ledger_bytes(raw: bytes) -> list[dict]:
    values = _parse_jsonl_lines(raw, "ledger")
    entries: list[dict] = []
    prev_digest = GENESIS_DIGEST
    ledger_id: str | None = None
    for idx, entry in enumerate(values, 1):
        if not isinstance(entry, dict) or set(entry.keys()) != _ENTRY_KEYS:
            raise WormError(f"ledger 第 {idx} 条字段不合法（可能被改/删/重排）")
        if entry["format"] != ENTRY_FORMAT:
            raise WormError(f"ledger 第 {idx} 条 format 不支持")
        if not _is_int(entry["seq"]) or entry["seq"] != idx:
            raise WormError(f"ledger 第 {idx} 条 seq={entry['seq']!r} 期望 {idx}（删/重排/重放拒绝）")
        if not isinstance(entry["ledger_id"], str) or not _LEDGER_ID_RE.fullmatch(entry["ledger_id"]):
            raise WormError(f"ledger 第 {idx} 条 ledger_id 非法")
        if ledger_id is None:
            ledger_id = entry["ledger_id"]
        elif entry["ledger_id"] != ledger_id:
            raise WormError(f"ledger 第 {idx} 条 ledger_id 不一致（拼接/替换拒绝）")
        if entry["prev"] != prev_digest:
            raise WormError(f"ledger 第 {idx} 条 prev 不匹配（删/重排/分叉/替换拒绝）")
        if not _is_int(entry["at"]) or entry["at"] < 0:
            raise WormError(f"ledger 第 {idx} 条 at 非法")
        try:
            canonical_bytes(entry["payload"])
        except CanonicalError as exc:
            raise WormError(f"ledger 第 {idx} 条 payload 非 canonical: {exc}") from exc
        digest = entry["digest"]
        if not isinstance(digest, str) or not _HEX64.fullmatch(digest):
            raise WormError(f"ledger 第 {idx} 条 digest 编码非法")
        body = {k: v for k, v in entry.items() if k != "digest"}
        if _entry_digest(body) != digest:
            raise WormError(f"ledger 第 {idx} 条 digest 不匹配（条目被改）")
        prev_digest = digest
        entries.append(entry)
    return entries


def _read_ledger_entries(path: Any) -> list[dict]:
    p = Path(path)
    try:
        raw = p.read_bytes()
    except FileNotFoundError as exc:
        raise WormError(f"ledger 不存在: {p}") from exc
    except OSError as exc:
        raise WormError(f"ledger 读取失败: {p}: {exc}") from exc
    return _verify_ledger_bytes(raw)


def _summary(entries: list[dict], *, include_entries: bool = False) -> dict:
    result = {
        "ok": True,
        "count": len(entries),
        "ledger_id": entries[0]["ledger_id"] if entries else None,
        "head": entries[-1]["digest"] if entries else GENESIS_DIGEST,
        "first_at": entries[0]["at"] if entries else None,
        "last_at": entries[-1]["at"] if entries else None,
    }
    if include_entries:
        result["entries"] = [dict(e) for e in entries]
    return result


def verify_ledger(path: Any, *, include_entries: bool = False, require_nonempty: bool = False) -> dict:
    """完整重验账本（空文件合法除非 require_nonempty）；任何异常抛 WormError。"""
    entries = _read_ledger_entries(path)
    if require_nonempty and not entries:
        raise WormError("ledger 为空")
    return _summary(entries, include_entries=include_entries)


class WormLedger:
    """append-only 账本句柄；只有 create/append/verify，没有改/删条目 API。"""

    def __init__(self, path: Any, *, lock_timeout: float = 10.0, lease: float = 30.0) -> None:
        self.path = Path(path)
        self.lock_path = Path(str(self.path) + ".lock")
        self.lock_timeout = float(lock_timeout)
        self.lease = float(lease)

    @classmethod
    def create(cls, path: Any, *, overwrite: bool = False, **kwargs: Any) -> "WormLedger":
        ledger = cls(path, **kwargs)
        ledger.path.parent.mkdir(parents=True, exist_ok=True)
        if ledger.path.exists() and not overwrite:
            raise WormError(f"ledger 已存在（拒绝覆盖）: {ledger.path}")
        if overwrite:
            _write_atomic(ledger.path, b"")
        else:
            try:
                flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0)
                fd = os.open(str(ledger.path), flags, 0o644)
            except FileExistsError as exc:
                raise WormError(f"ledger 已存在（拒绝覆盖）: {ledger.path}") from exc
            os.close(fd)
        return ledger

    def entries(self, *, include_entries: bool = True) -> dict:
        return verify_ledger(self.path, include_entries=include_entries)

    def append(self, payload: Any, *, ledger_id: str | None = None, at: int | None = None) -> dict:
        """校验既有链后追加一条（加锁 + O_APPEND + fsync）。返回完整条目。"""
        try:
            canonical_bytes(payload)
        except CanonicalError as exc:
            raise WormError(f"payload 不可 canonical: {exc}") from exc
        if ledger_id is not None and (not isinstance(ledger_id, str) or not _LEDGER_ID_RE.fullmatch(ledger_id)):
            raise WormError("ledger_id 非法")
        now = int(time.time()) if at is None else int(at)
        with FileLock(self.lock_path, timeout=self.lock_timeout, lease=self.lease):
            if self.path.exists():
                entries = _read_ledger_entries(self.path)
            else:
                entries = []
            if entries:
                existing_id = entries[0]["ledger_id"]
                if ledger_id is not None and ledger_id != existing_id:
                    raise WormError("ledger_id 与既有账本不一致")
                use_id = existing_id
                seq = len(entries) + 1
                prev = entries[-1]["digest"]
            else:
                use_id = ledger_id or uuid.uuid4().hex
                if not _LEDGER_ID_RE.fullmatch(use_id):
                    raise WormError("ledger_id 非法")
                seq = 1
                prev = GENESIS_DIGEST
            body = {
                "format": ENTRY_FORMAT,
                "ledger_id": use_id,
                "seq": seq,
                "prev": prev,
                "at": now,
                "payload": payload,
            }
            digest = _entry_digest(body)
            entry = dict(body)
            entry["digest"] = digest
            line = canonical_bytes(entry) + b"\n"
            _append_line_fsync(self.path, line)
            return entry


def _normalize_trusted_keys(trusted_keys: Any) -> dict[str, bytes]:
    if trusted_keys is None:
        raise WormError("必须提供可信公钥（trusted public key）")
    sources: list[Any]
    if isinstance(trusted_keys, (list, tuple, set, frozenset)):
        sources = list(trusted_keys)
    else:
        sources = [trusted_keys]
    if not sources:
        raise WormError("可信公钥列表为空")
    keys: dict[str, bytes] = {}
    for source in sources:
        try:
            pub = load_public_key(source)
        except SignatureError as exc:
            raise WormError(f"可信公钥加载失败: {exc}") from exc
        keys[sha256_hex(pub)] = pub
    return keys


def _checkpoint_body(cp: dict) -> dict:
    return {k: v for k, v in cp.items() if k != "signature"}


def _check_checkpoint_shape(cp: Any) -> dict:
    if not isinstance(cp, dict) or set(cp.keys()) != _CHECKPOINT_KEYS:
        raise WormError("checkpoint 字段不合法（不是 nf-worm-checkpoint/1）")
    if cp["format"] != CHECKPOINT_FORMAT or cp["alg"] != "Ed25519":
        raise WormError("checkpoint format/alg 不支持")
    if not isinstance(cp["ledger_id"], str) or not _LEDGER_ID_RE.fullmatch(cp["ledger_id"]):
        raise WormError("checkpoint ledger_id 非法")
    if not _is_int(cp["count"]) or cp["count"] < 1:
        raise WormError("checkpoint count 非法（必须 >= 1）")
    if not isinstance(cp["head"], str) or not _HEX64.fullmatch(cp["head"]):
        raise WormError("checkpoint head 非法")
    if not _is_int(cp["at"]) or cp["at"] < 0:
        raise WormError("checkpoint at 非法")
    if not isinstance(cp["key_id"], str) or not _HEX64.fullmatch(cp["key_id"]):
        raise WormError("checkpoint key_id 非法")
    if not isinstance(cp["signature"], str) or not re.fullmatch(r"[0-9a-f]{128}", cp["signature"]):
        raise WormError("checkpoint signature 编码非法")
    try:
        canonical_bytes(_checkpoint_body(cp))
    except CanonicalError as exc:
        raise WormError(f"checkpoint 不可 canonical: {exc}") from exc
    return cp


def _verify_checkpoint_with_keys(cp: Any, keys: dict[str, bytes]) -> dict:
    _check_checkpoint_shape(cp)
    pub = keys.get(cp["key_id"])
    if pub is None:
        raise WormError("checkpoint 签名密钥不在 trusted public keys 中")
    body = _checkpoint_body(cp)
    body_bytes = canonical_bytes(body)
    envelope = {
        "format": "nf-signature/1",
        "alg": "Ed25519",
        "domain": CHECKPOINT_DOMAIN,
        "key_id": cp["key_id"],
        "payload_sha256": sha256_hex(body_bytes),
        "signature": cp["signature"],
    }
    if not verify_bytes(envelope, body_bytes, pub, expected_domain=CHECKPOINT_DOMAIN):
        raise WormError("checkpoint Ed25519 签名无效（被改或非可信密钥所签）")
    return cp


def verify_checkpoint(checkpoint: Any, trusted_keys: Any) -> dict:
    """验证 checkpoint 结构 + Ed25519 签名 + trusted key 成员关系。返回同一对象。"""
    if isinstance(checkpoint, (str, Path)):
        cp = _read_json(checkpoint)
    else:
        cp = checkpoint
    keys = _normalize_trusted_keys(trusted_keys)
    return _verify_checkpoint_with_keys(cp, keys)


def create_checkpoint(ledger_path: Any, private_key: Any, *, at: int | None = None, lock_timeout: float = 10.0, lease: float = 30.0) -> dict:
    """在账本锁内读取已验链并签发 checkpoint（需要真实 Ed25519 私钥文件）。"""
    path = Path(ledger_path)
    lock_path = Path(str(path) + ".lock")
    with FileLock(lock_path, timeout=lock_timeout, lease=lease):
        entries = _read_ledger_entries(path)
    if not entries:
        raise WormError("空账本不能签 checkpoint")
    seed = load_seed(private_key)
    pub = public_key_from_seed(seed)
    body = {
        "format": CHECKPOINT_FORMAT,
        "alg": "Ed25519",
        "ledger_id": entries[0]["ledger_id"],
        "count": len(entries),
        "head": entries[-1]["digest"],
        "at": int(time.time()) if at is None else int(at),
        "key_id": sha256_hex(pub),
    }
    envelope = sign_bytes(seed, CHECKPOINT_DOMAIN, canonical_bytes(body))
    return {**body, "signature": envelope["signature"]}


def write_checkpoint(path: Any, checkpoint: dict) -> Path:
    return _write_atomic(path, canonical_bytes(checkpoint))


def verify_ledger_against_checkpoint(ledger_path: Any, checkpoint: Any, trusted_keys: Any) -> dict:
    """验证账本链且必须包含/延伸已签名 checkpoint（截断/替换前缀/旧树回滚 → WormError）。"""
    cp = verify_checkpoint(checkpoint, trusted_keys)
    entries = _read_ledger_entries(ledger_path)
    if not entries:
        raise WormError("ledger 为空，但 checkpoint 锚定了非空账本（删除/截断拒绝）")
    if entries[0]["ledger_id"] != cp["ledger_id"]:
        raise WormError("checkpoint ledger_id 与账本不一致（替换/错配拒绝）")
    if len(entries) < cp["count"]:
        raise WormError(f"账本被截断/回滚：当前 {len(entries)} 条 < checkpoint 锚定 {cp['count']} 条")
    if entries[cp["count"] - 1]["digest"] != cp["head"]:
        raise WormError("账本前缀被替换/分叉/回滚：checkpoint head 不在账本第 count 条")
    return {
        "ok": True,
        "ledger_id": cp["ledger_id"],
        "ledger_count": len(entries),
        "ledger_head": entries[-1]["digest"],
        "checkpoint_count": cp["count"],
        "checkpoint_head": cp["head"],
        "checkpoint_at": cp["at"],
        "checkpoint_key_id": cp["key_id"],
        "extends_checkpoint": len(entries) > cp["count"],
    }


def _anchor_record_digest(body: dict) -> str:
    return sha256_hex(ANCHOR_DOMAIN.encode("ascii") + b"\x00" + canonical_bytes(body))


def _verify_anchor_records(raw: bytes, trusted_keys: Any) -> list[dict]:
    keys = _normalize_trusted_keys(trusted_keys)
    values = _parse_jsonl_lines(raw, "anchor")
    records: list[dict] = []
    prev = GENESIS_DIGEST
    ledger_id: str | None = None
    prev_count = 0
    for idx, record in enumerate(values, 1):
        if not isinstance(record, dict) or set(record.keys()) != _ANCHOR_KEYS:
            raise WormError(f"anchor 第 {idx} 条字段不合法")
        if record["format"] != ANCHOR_FORMAT:
            raise WormError(f"anchor 第 {idx} 条 format 不支持")
        if not _is_int(record["index"]) or record["index"] != idx:
            raise WormError(f"anchor 第 {idx} 条 index 非法（删/重排/重放拒绝）")
        if record["prev"] != prev:
            raise WormError(f"anchor 第 {idx} 条 prev 不匹配（删/重排/替换拒绝）")
        if not _is_int(record["at"]) or record["at"] < 0:
            raise WormError(f"anchor 第 {idx} 条 at 非法")
        digest = record["digest"]
        if not isinstance(digest, str) or not _HEX64.fullmatch(digest):
            raise WormError(f"anchor 第 {idx} 条 digest 非法")
        body = {k: v for k, v in record.items() if k != "digest"}
        if _anchor_record_digest(body) != digest:
            raise WormError(f"anchor 第 {idx} 条 digest 不匹配（记录被改）")
        try:
            cp = _verify_checkpoint_with_keys(record["checkpoint"], keys)
        except WormError as exc:
            raise WormError(f"anchor 第 {idx} 条 checkpoint 无效: {exc}") from exc
        if ledger_id is None:
            ledger_id = cp["ledger_id"]
        elif cp["ledger_id"] != ledger_id:
            raise WormError(f"anchor 第 {idx} 条 checkpoint ledger_id 与之前不一致")
        if cp["count"] <= prev_count:
            raise WormError(f"anchor 第 {idx} 条 checkpoint.count 未递增（重放旧 checkpoint/回滚拒绝）")
        prev_count = cp["count"]
        prev = digest
        records.append(record)
    return records


def anchor_checkpoint(anchor_path: Any, checkpoint: Any, trusted_keys: Any, *, at: int | None = None, lock_timeout: float = 10.0, lease: float = 30.0) -> dict:
    """把已签 checkpoint 追加进外部锚点日志（锁内校验旧日志 + count 严格递增）。"""
    path = Path(anchor_path)
    lock_path = Path(str(path) + ".lock")
    cp = verify_checkpoint(checkpoint, trusted_keys)
    now = int(time.time()) if at is None else int(at)
    with FileLock(lock_path, timeout=lock_timeout, lease=lease):
        if path.exists():
            raw = path.read_bytes()
            existing = _verify_anchor_records(raw, trusted_keys)
        else:
            existing = []
        if existing:
            last_cp = existing[-1]["checkpoint"]
            if cp["ledger_id"] != last_cp["ledger_id"]:
                raise WormError("checkpoint ledger_id 与既有锚点日志不一致")
            if cp["count"] <= last_cp["count"]:
                raise WormError("拒绝重放/回滚旧 checkpoint：count 必须严格大于最新锚点")
            index = len(existing) + 1
            prev = existing[-1]["digest"]
        else:
            index = 1
            prev = GENESIS_DIGEST
        body = {
            "format": ANCHOR_FORMAT,
            "index": index,
            "prev": prev,
            "at": now,
            "checkpoint": cp,
        }
        digest = _anchor_record_digest(body)
        record = dict(body)
        record["digest"] = digest
        _append_line_fsync(path, canonical_bytes(record) + b"\n")
        return record


def verify_anchor_log(anchor_path: Any, trusted_keys: Any) -> dict:
    path = Path(anchor_path)
    try:
        raw = path.read_bytes()
    except FileNotFoundError as exc:
        raise WormError(f"anchor 日志不存在: {path}") from exc
    records = _verify_anchor_records(raw, trusted_keys)
    if not records:
        raise WormError("anchor 日志为空")
    last = records[-1]
    return {
        "ok": True,
        "count": len(records),
        "anchor_head": last["digest"],
        "anchor_index": last["index"],
        "ledger_id": last["checkpoint"]["ledger_id"],
        "checkpoint": last["checkpoint"],
        "checkpoint_count": last["checkpoint"]["count"],
        "checkpoint_head": last["checkpoint"]["head"],
        "records": [dict(r) for r in records],
    }


def anchor_pin(anchor_path: Any, trusted_keys: Any) -> dict:
    """返回可复制到外部介质的锚点 pin（日志头摘要 + 最新 checkpoint 摘要）。"""
    view = verify_anchor_log(anchor_path, trusted_keys)
    return {
        "format": ANCHOR_PIN_FORMAT,
        "index": view["anchor_index"],
        "digest": view["anchor_head"],
        "ledger_id": view["ledger_id"],
        "checkpoint_count": view["checkpoint_count"],
        "checkpoint_head": view["checkpoint_head"],
    }


def verify_anchor_against_pin(anchor_path: Any, pin: Any, trusted_keys: Any) -> dict:
    """验证锚点日志相对外部保存的 pin 未被回滚/删尾/替换（append-only 延伸）。"""
    if not isinstance(pin, dict) or set(pin.keys()) != _PIN_KEYS:
        raise WormError("pin 字段不合法")
    if pin.get("format") != ANCHOR_PIN_FORMAT:
        raise WormError("pin format 不支持")
    if not _is_int(pin.get("index")) or pin["index"] < 1:
        raise WormError("pin index 非法")
    if not isinstance(pin.get("digest"), str) or not _HEX64.fullmatch(pin["digest"]):
        raise WormError("pin digest 非法")
    try:
        canonical_bytes(pin)
    except CanonicalError as exc:
        raise WormError(f"pin 不可 canonical: {exc}") from exc
    view = verify_anchor_log(anchor_path, trusted_keys)
    if view["count"] < pin["index"]:
        raise WormError("anchor 日志被截断/回滚：当前记录数小于外部 pin")
    pinned_record = view["records"][pin["index"] - 1]
    if pinned_record["digest"] != pin["digest"]:
        raise WormError("anchor 日志在 pin 位置被替换/分叉（旧树回滚拒绝）")
    pinned_cp = pinned_record["checkpoint"]
    if (pinned_cp["ledger_id"] != pin["ledger_id"] or pinned_cp["count"] != pin["checkpoint_count"]
            or pinned_cp["head"] != pin["checkpoint_head"]):
        raise WormError("pin 的 ledger/checkpoint 摘要与锚点日志不一致")
    result = dict(view)
    result["pin_ok"] = True
    return result


def verify_ledger_with_anchor(ledger_path: Any, anchor_path: Any, trusted_keys: Any, *, pin: Any = None) -> dict:
    """以最新锚点 checkpoint（可选外部 pin 防锚点日志回滚）校验账本。"""
    if pin is not None:
        view = verify_anchor_against_pin(anchor_path, pin, trusted_keys)
    else:
        view = verify_anchor_log(anchor_path, trusted_keys)
    result = verify_ledger_against_checkpoint(ledger_path, view["checkpoint"], trusted_keys)
    result.update({
        "anchor_count": view["count"],
        "anchor_head": view["anchor_head"],
        "anchor_index": view["anchor_index"],
        "pin_checked": pin is not None,
    })
    return result
