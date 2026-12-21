"""可信完整性工具独立 CLI：python -m nf_app.integrity_cli <cmd> ...

不修改 nf_app.cli / error_codes / registry / PY_OPS；仅提供可手动执行的独立入口。
所有成功/失败结果输出单行 JSON（ensure_ascii=False）。私钥种子永不出现在输出中。

命令：
  keygen --private PATH --public PATH [--overwrite]
  sign --input FILE --key SEEDFILE [--domain DOMAIN] [--out SIGFILE]
  verify --input FILE --signature SIGFILE --public PUBFILE [--domain DOMAIN]
  ledger-init --ledger FILE [--overwrite]
  ledger-append --ledger FILE --payload JSON|@FILE [--at INT] [--ledger-id ID]
  ledger-verify --ledger FILE [--entries]
  checkpoint-create --ledger FILE --key SEEDFILE --out FILE [--at INT]
  checkpoint-verify --ledger FILE --checkpoint FILE --public PUBFILE [--public ...]
  anchor-append --anchor FILE --checkpoint FILE --public PUBFILE [--public ...] [--at INT]
  anchor-verify --anchor FILE --public PUBFILE [--public ...] [--ledger FILE] [--pin FILE]
  anchor-pin --anchor FILE --public PUBFILE [--public ...] --out PINFILE
  txn-apply --base DIR --journal-root DIR --spec FILE
  txn-recover --journal-root DIR
  txn-list --journal-root DIR
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from .canonical import loads_strict
from .errors import AppError
from .ed25519_sign import (
    SignatureError,
    generate_keypair,
    load_envelope,
    sign_file,
    verify_file_strict,
)
from .file_lock import LockError, LockTimeout
from .file_txn import FileTransaction, TxnError, list_transactions, recover_transactions
from . import integrity_integration as _ii
from .worm_ledger import (
    WormError,
    WormLedger,
    anchor_checkpoint,
    anchor_pin,
    create_checkpoint,
    verify_checkpoint,
    verify_ledger,
    verify_ledger_against_checkpoint,
    verify_ledger_with_anchor,
    write_checkpoint,
)

_ERRORS = (AppError, WormError, SignatureError, TxnError, LockTimeout, LockError, OSError, ValueError, json.JSONDecodeError)


def _emit(obj: Any, code: int = 0) -> int:
    sys.stdout.write(json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n")
    sys.stdout.flush()
    return code


def _read_json_arg(value: str) -> Any:
    if value.startswith("@"):
        return loads_strict(Path(value[1:]).read_bytes())
    return json.loads(value)


def _read_json_file(path: str) -> Any:
    return loads_strict(Path(path).read_bytes())


def _cmd_keygen(args: argparse.Namespace) -> int:
    info = generate_keypair(args.private, args.public, overwrite=args.overwrite)
    return _emit({"ok": True, **info})


def _cmd_sign(args: argparse.Namespace) -> int:
    env = sign_file(args.input, args.key, domain=args.domain, out_path=args.out)
    target = args.out if args.out is not None else str(Path(args.input).with_name(Path(args.input).name + ".sig"))
    return _emit({
        "ok": True,
        "signature_path": target,
        "domain": env["domain"],
        "key_id": env["key_id"],
        "payload_sha256": env["payload_sha256"],
    })


def _cmd_verify(args: argparse.Namespace) -> int:
    try:
        verify_file_strict(args.input, args.signature, args.public, expected_domain=args.domain)
    except SignatureError as exc:
        return _emit({"ok": False, "verified": False, "error": str(exc)}, 1)
    env = load_envelope(args.signature)
    return _emit({"ok": True, "verified": True, "domain": env.get("domain"), "key_id": env.get("key_id")})


def _cmd_ledger_init(args: argparse.Namespace) -> int:
    ledger = WormLedger.create(args.ledger, overwrite=args.overwrite)
    return _emit({"ok": True, "ledger": str(ledger.path)})


def _cmd_ledger_append(args: argparse.Namespace) -> int:
    payload = _read_json_arg(args.payload)
    entry = WormLedger(args.ledger).append(payload, ledger_id=args.ledger_id, at=args.at)
    return _emit({"ok": True, "entry": entry})


def _cmd_ledger_verify(args: argparse.Namespace) -> int:
    result = verify_ledger(args.ledger, include_entries=args.entries)
    return _emit({"ok": True, "ledger": result})


def _cmd_checkpoint_create(args: argparse.Namespace) -> int:
    cp = create_checkpoint(args.ledger, args.key, at=args.at)
    write_checkpoint(args.out, cp)
    return _emit({"ok": True, "checkpoint_path": args.out, "checkpoint": cp})


def _cmd_checkpoint_verify(args: argparse.Namespace) -> int:
    cp = _read_json_file(args.checkpoint)
    result = verify_ledger_against_checkpoint(args.ledger, cp, list(args.public))
    return _emit({"ok": True, "ledger": result})


def _cmd_anchor_append(args: argparse.Namespace) -> int:
    cp = _read_json_file(args.checkpoint)
    record = anchor_checkpoint(args.anchor, cp, list(args.public), at=args.at)
    return _emit({"ok": True, "record": record})


def _cmd_anchor_verify(args: argparse.Namespace) -> int:
    keys = list(args.public)
    pin = _read_json_file(args.pin) if args.pin else None
    if args.ledger:
        result = verify_ledger_with_anchor(args.ledger, args.anchor, keys, pin=pin)
    else:
        if pin is not None:
            from .worm_ledger import verify_anchor_against_pin
            result = verify_anchor_against_pin(args.anchor, pin, keys)
        else:
            from .worm_ledger import verify_anchor_log
            result = verify_anchor_log(args.anchor, keys)
    return _emit({"ok": True, "anchor": result})


def _cmd_anchor_pin(args: argparse.Namespace) -> int:
    pin = anchor_pin(args.anchor, list(args.public))
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_bytes(json.dumps(pin, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8"))
    return _emit({"ok": True, "pin_path": args.out, "pin": pin})


def _cmd_txn_apply(args: argparse.Namespace) -> int:
    spec = _read_json_file(args.spec)
    if not isinstance(spec, dict) or not isinstance(spec.get("writes", {}), dict) or not isinstance(spec.get("deletes", []), list):
        raise TxnError('spec 需为 {"txid"?: str, "writes"?: {rel: utf8_text}, "deletes"?: [rel], "expected"?: {rel: sha256|None}}')
    expected_map = spec.get("expected", {})
    if not isinstance(expected_map, dict):
        raise TxnError("spec.expected 必须是对象")
    tx = FileTransaction(args.base, journal_root=args.journal_root, txid=spec.get("txid"))
    for rel, text in spec.get("writes", {}).items():
        if not isinstance(text, str):
            raise TxnError("spec.writes 的值必须是 UTF-8 字符串")
        kwargs = {"expected_sha256": expected_map[rel]} if rel in expected_map else {}
        tx.stage(rel, text, **kwargs)
    for rel in spec.get("deletes", []):
        kwargs = {"expected_sha256": expected_map[rel]} if rel in expected_map else {}
        tx.stage(rel, None, **kwargs)
    receipt = tx.commit()
    return _emit({"ok": True, "receipt": receipt})


def _cmd_txn_recover(args: argparse.Namespace) -> int:
    receipts = recover_transactions(args.journal_root)
    return _emit({"ok": True, "recovered": receipts})


def _cmd_txn_list(args: argparse.Namespace) -> int:
    return _emit({"ok": True, "transactions": list_transactions(args.journal_root)})


def _cmd_xcs_anchor(args: argparse.Namespace) -> int:
    res = _ii.export_checksum_anchor(
        args.dir, ledger_path=args.ledger, anchor_path=args.anchor, private_key=args.key,
        trusted_public_keys=list(args.public), pin_out=args.pin_out, at=args.at,
    )
    return _emit(res)


def _cmd_xcs_anchor_verify(args: argparse.Namespace) -> int:
    pin = _read_json_file(args.pin) if args.pin else None
    res = _ii.export_checksum_anchor_verify(
        args.dir, ledger_path=args.ledger, anchor_path=args.anchor,
        trusted_public_keys=list(args.public), pin=pin,
    )
    return _emit(res)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m nf_app.integrity_cli", description="NF 真实签名/WORM账本/多文件事务独立工具")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("keygen", help="生成 Ed25519 密钥对（私钥种子不打印）")
    p.add_argument("--private", required=True, help="私钥种子输出路径（32 字节原始种子）")
    p.add_argument("--public", required=True, help="公钥 JSON 输出路径")
    p.add_argument("--overwrite", action="store_true", help="允许覆盖既有密钥（默认拒绝）")
    p.set_defaults(func=_cmd_keygen)

    p = sub.add_parser("sign", help="为任意文件生成旁路 .sig 签名")
    p.add_argument("--input", required=True)
    p.add_argument("--key", required=True, help="Ed25519 私钥种子文件")
    p.add_argument("--domain", default="nf.file/1")
    p.add_argument("--out", default=None)
    p.set_defaults(func=_cmd_sign)

    p = sub.add_parser("verify", help="验证文件的旁路签名")
    p.add_argument("--input", required=True)
    p.add_argument("--signature", required=True)
    p.add_argument("--public", required=True)
    p.add_argument("--domain", default=None, help="期望域（给定时做域分离匹配）")
    p.set_defaults(func=_cmd_verify)

    p = sub.add_parser("ledger-init", help="创建空 WORM 式哈希链账本")
    p.add_argument("--ledger", required=True)
    p.add_argument("--overwrite", action="store_true")
    p.set_defaults(func=_cmd_ledger_init)

    p = sub.add_parser("ledger-append", help="校验既有链后追加一条 JSON payload")
    p.add_argument("--ledger", required=True)
    p.add_argument("--payload", required=True, help="JSON 字面量或 @文件")
    p.add_argument("--ledger-id", default=None)
    p.add_argument("--at", type=int, default=None)
    p.set_defaults(func=_cmd_ledger_append)

    p = sub.add_parser("ledger-verify", help="完整重验哈希链")
    p.add_argument("--ledger", required=True)
    p.add_argument("--entries", action="store_true")
    p.set_defaults(func=_cmd_ledger_verify)

    p = sub.add_parser("checkpoint-create", help="签发已签名 checkpoint")
    p.add_argument("--ledger", required=True)
    p.add_argument("--key", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--at", type=int, default=None)
    p.set_defaults(func=_cmd_checkpoint_create)

    p = sub.add_parser("checkpoint-verify", help="用可信公钥验 checkpoint 并核对账本包含/延伸它")
    p.add_argument("--ledger", required=True)
    p.add_argument("--checkpoint", required=True)
    p.add_argument("--public", action="append", required=True)
    p.set_defaults(func=_cmd_checkpoint_verify)

    p = sub.add_parser("anchor-append", help="把已签 checkpoint 追加进外部锚点日志")
    p.add_argument("--anchor", required=True)
    p.add_argument("--checkpoint", required=True)
    p.add_argument("--public", action="append", required=True)
    p.add_argument("--at", type=int, default=None)
    p.set_defaults(func=_cmd_anchor_append)

    p = sub.add_parser("anchor-verify", help="验证锚点日志；给 --ledger 时同时核对账本，给 --pin 时防锚点日志回滚")
    p.add_argument("--anchor", required=True)
    p.add_argument("--public", action="append", required=True)
    p.add_argument("--ledger", default=None)
    p.add_argument("--pin", default=None)
    p.set_defaults(func=_cmd_anchor_verify)

    p = sub.add_parser("anchor-pin", help="导出应复制到外部介质的锚点 pin")
    p.add_argument("--anchor", required=True)
    p.add_argument("--public", action="append", required=True)
    p.add_argument("--out", required=True)
    p.set_defaults(func=_cmd_anchor_pin)

    p = sub.add_parser("xcs-anchor", help="把 export-checksum verify 结果锚定到 WORM 账本+签名 checkpoint+外部锚点日志并导出 pin")
    p.add_argument("--dir", required=True, help="导出目录（须已有 checksum 清单且 verify 通过）")
    p.add_argument("--ledger", required=True, help="WORM JSONL 账本路径")
    p.add_argument("--anchor", required=True, help="外部锚点日志 JSONL 路径")
    p.add_argument("--key", required=True, help="Ed25519 私钥种子文件（签 checkpoint）")
    p.add_argument("--public", action="append", required=True, help="可信公钥 JSON 文件（可重复；同时用于 verify .sig 与 checkpoint）")
    p.add_argument("--pin-out", default=None, help="可选：把 anchor pin 写到该路径（复制到外部介质）")
    p.add_argument("--at", type=int, default=None, help="可选：unix 秒（缺省当前时间）")
    p.set_defaults(func=_cmd_xcs_anchor)

    p = sub.add_parser("xcs-anchor-verify", help="用 WORM 账本+签名 checkpoint+外部锚点日志(可带 pin) 校验 export-checksum 当前结果未被回滚/篡改")
    p.add_argument("--dir", required=True)
    p.add_argument("--ledger", required=True)
    p.add_argument("--anchor", required=True)
    p.add_argument("--public", action="append", required=True)
    p.add_argument("--pin", default=None, help="可选：外部保存的 anchor pin JSON")
    p.set_defaults(func=_cmd_xcs_anchor_verify)

    p = sub.add_parser("txn-apply", help="按 JSON spec 执行多文件事务")
    p.add_argument("--base", required=True)
    p.add_argument("--journal-root", required=True)
    p.add_argument("--spec", required=True)
    p.set_defaults(func=_cmd_txn_apply)

    p = sub.add_parser("txn-recover", help="恢复 journal_root 下未定局事务")
    p.add_argument("--journal-root", required=True)
    p.set_defaults(func=_cmd_txn_recover)

    p = sub.add_parser("txn-list", help="列出 journal_root 下事务状态")
    p.add_argument("--journal-root", required=True)
    p.set_defaults(func=_cmd_txn_list)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except _ERRORS as exc:
        return _emit({"ok": False, "error": str(exc)}, 1)


if __name__ == "__main__":
    sys.exit(main())
