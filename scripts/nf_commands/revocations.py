"""`nf evidence revocations`：吊销分发件的签名 / 校验 / 合并。"""
from __future__ import annotations

import os
import sys



def run(args, machine_fail, rel_out, rel_display):
    global _machine_fail, _rel_out, _rel_display
    _machine_fail = machine_fail
    _rel_out = rel_out
    _rel_display = rel_display
    return _dispatch(args)
def _dispatch(args):
    """nf evidence revocations：吊销分发件的签名 / 校验 / 合并。"""
    sub = getattr(args, "revocations_cmd", "") or ""
    if sub == "sign":
        return _revocations_sign(args)
    if sub == "trust":
        return _revocations_trust(args)
    if sub == "pubkey":
        return _revocations_pubkey(args)
    if sub == "verify":
        return _revocations_verify(args)
    if sub == "merge":
        return _revocations_merge(args)
    print("用法：nf evidence revocations sign --table <表.json> --key-file <k> ｜ "
          "verify <feed.json> ｜ merge <feed…>（各自 --help 看逐条）", file=sys.stderr)
    return 2


def _revocations_load(args, path: str) -> dict:
    """读一个 JSON 对象（带指引的失败）。"""
    from core import json_doc
    raw = path if os.path.isabs(path) else _rel_out(path)
    return json_doc.load(raw, dict, what=path)


def _revocations_write(args, doc: dict, out: str) -> str:
    """落盘（给了 --out 才写；走 atomic_write，别留半截件）。"""
    import json as _json

    from core import atomic_write
    text = _json.dumps(doc, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    if not out:
        return ""
    dest = _rel_out(out)
    parent = os.path.dirname(dest)
    if parent:
        os.makedirs(parent, exist_ok=True)
    atomic_write.write_text(dest, text)
    return _rel_display(dest)


def _revocations_trust(args):
    """nf evidence revocations trust：签发委派 / 看清单。"""
    import json as _json

    from core import json_doc, trust_anchor
    sub = str(getattr(args, "trust_cmd", "") or "")
    if sub == "grant":
        manifest_path = _rel_out(args.trust_manifest) if args.trust_manifest else ""
        manifest = {"schema": trust_anchor.SCHEMA, "roots": [], "delegations": []}
        if manifest_path and os.path.isfile(manifest_path):
            try:
                manifest = json_doc.load(manifest_path, dict, what=manifest_path)
            except (OSError, ValueError) as exc:
                return _machine_fail(args, f"信任清单不可读：{exc}", 4)
        try:
            with open(_rel_out(args.revocations_seed), "rb") as fh:
                seed = fh.read()
            item, err = trust_anchor.make_delegation(
                seed, bytes.fromhex(args.subject_pub), args.expires_at)
        except (OSError, ValueError) as exc:
            return _machine_fail(args, str(exc), 4)
        if err:
            return _machine_fail(args, err, 4)
        manifest.setdefault("delegations", []).append(item)
        if args.root:
            from core import ed25519
            pub = ed25519.public_key(seed).hex()
            roots = manifest.setdefault("roots", [])
            if not any(str(r.get("pub")) == pub for r in roots):
                roots.append({"id": f"root-{len(roots) + 1}", "pub": pub})
        out = _rel_out(args.out) if args.out else (manifest_path or "revocation-trust.json")
        from core import atomic_write
        atomic_write.write_text(out, _json.dumps(manifest, ensure_ascii=False, indent=2,
                                                 sort_keys=True) + chr(10))
        if args.json:
            print(_json.dumps({"kind": "revocations-trust-grant", "ok": True, "out": out,
                               "delegation": item, "roots": len(manifest.get("roots") or []),
                               "delegations": len(manifest.get("delegations") or [])},
                              ensure_ascii=False, indent=2, sort_keys=True))
        else:
            print(f"== nf evidence revocations trust grant（{out}）==")
            print(f"  委派：{item['issuer'][:16]}… → {item['subject'][:16]}…"
                  f" · scope={item['scope']} · 至 {item['expires_at']}")
            print(f"  清单现有：根 {len(manifest.get('roots') or [])} · "
                  f"委派 {len(manifest.get('delegations') or [])}")
        return 0
    if sub == "show":
        path = _rel_out(args.trust_manifest)
        try:
            manifest = json_doc.load(path, dict, what=path)
        except (OSError, ValueError) as exc:
            return _machine_fail(args, f"信任清单不可读：{exc}", 4)
        res = {"schema": str(manifest.get("schema") or ""),
               "roots": manifest.get("roots") or [],
               "delegations": len(manifest.get("delegations") or [])}
        if args.check_pub:
            try:
                got = trust_anchor.anchor(manifest, bytes.fromhex(args.check_pub), args.at)
            except ValueError as exc:
                return _machine_fail(args, f"公钥格式不对：{exc}", 4)
            res["anchor"] = got
        if args.json:
            print(_json.dumps(res, ensure_ascii=False, indent=2, sort_keys=True))
        else:
            print(f"== nf evidence revocations trust show（{path}）==")
            print(f"  schema：{res['schema'] or '缺失'} · 根 {len(res['roots'])} · "
                  f"委派 {res['delegations']}")
            for root in res["roots"]:
                print(f"  root：{root.get('id')} · {str(root.get('pub'))[:24]}…")
            if "anchor" in res:
                got = res["anchor"]
                print(f"  核对：{'锚定到 ' + got['root'] if got['ok'] else '未通过'}")
                for issue in got["issues"]:
                    print(f"  [FAIL] {issue}", file=sys.stderr)
        return 0
    if sub.startswith("kt-"):
        return _revocations_kt(args, sub)
    print("用法：nf evidence revocations trust grant|show|kt-build|kt-verify|kt-lookup|kt-split",
          file=sys.stderr)
    return 2


def _revocations_kt(args, sub):
    """密钥透明目录：build / verify / lookup / split。"""
    import json as _json

    from core import atomic_write, json_doc
    from core import key_transparency as kt
    if sub == "kt-build":
        try:
            keys = json_doc.load(_rel_out(args.kt_keys), dict, what=args.kt_keys)
            prev = (json_doc.load(_rel_out(args.prev), dict, what=args.prev)
                    if args.prev else None)
            doc = kt.build(keys, prev=prev)
        except (OSError, ValueError) as exc:
            return _machine_fail(args, str(exc), 4)
        if args.out:
            atomic_write.write_text(_rel_out(args.out),
                                    _json.dumps(doc, ensure_ascii=False, indent=2,
                                                sort_keys=True) + chr(10))
        if args.json:
            print(_json.dumps(doc, ensure_ascii=False, indent=2, sort_keys=True))
        else:
            print("== nf evidence revocations trust kt-build（v" + str(doc["version"]) + "）==")
            print("  根：" + doc["root"][:32] + " · 键 " + str(len(doc["keys"])) + " 个")
            if args.out:
                print("  已写入：" + _rel_display(_rel_out(args.out)))
        return 0
    if sub == "kt-verify":
        try:
            doc = json_doc.load(_rel_out(args.kt_doc), dict, what=args.kt_doc)
        except (OSError, ValueError) as exc:
            return _machine_fail(args, "目录不可读：" + str(exc), 4)
        res = kt.verify(doc)
        if args.json:
            print(_json.dumps(res, ensure_ascii=False, indent=2, sort_keys=True))
        else:
            print("== nf evidence revocations trust kt-verify ==")
            print("  判定：" + res["verdict"] + " · 版本 " + str(res["version"])
                  + " · 根 " + (res["root"][:32] or "—"))
            for issue in res["issues"]:
                print("  [FAIL] " + issue, file=sys.stderr)
            for warn in res["warnings"]:
                print("  [WARN] " + warn, file=sys.stderr)
        return 0 if res["ok"] else 1
    if sub == "kt-lookup":
        try:
            doc = json_doc.load(_rel_out(args.kt_doc), dict, what=args.kt_doc)
        except (OSError, ValueError) as exc:
            return _machine_fail(args, "目录不可读：" + str(exc), 4)
        res = kt.lookup(doc, args.kt_key_id)
        if res["ok"]:
            res["inclusion_ok"] = kt.verify_inclusion(res)
        if args.json:
            print(_json.dumps(res, ensure_ascii=False, indent=2, sort_keys=True))
        else:
            print("== nf evidence revocations trust kt-lookup（" + args.kt_key_id + "）==")
            if res["ok"]:
                print("  公钥：" + res["pub"])
                print("  包含证明：" + ("可离线验证" if res.get("inclusion_ok") else "验证失败"))
            for issue in res["issues"]:
                print("  [FAIL] " + issue, file=sys.stderr)
        return 0 if res["ok"] else 1
    if sub == "kt-split":
        try:
            a = json_doc.load(_rel_out(args.a), dict, what=args.a)
            b = json_doc.load(_rel_out(args.b), dict, what=args.b)
        except (OSError, ValueError) as exc:
            return _machine_fail(args, "目录不可读：" + str(exc), 4)
        res = kt.split_witness(a, b)
        if args.json:
            print(_json.dumps(res, ensure_ascii=False, indent=2, sort_keys=True))
        else:
            print("== nf evidence revocations trust kt-split ==")
            print("  分叉：" + ("是" if res["split"] else "否"))
            if res["split"]:
                print("  提示：" + res.get("note", ""))
        return 1 if res["split"] else 0
    return 2


def _revocations_pubkey(args):
    """从 32 字节 ed25519 种子导出公钥（种子不出发布方）。"""
    import json as _json

    from core import ed25519
    path = _rel_out(args.revocations_seed)
    try:
        with open(path, "rb") as fh:
            seed = fh.read()
    except OSError as exc:
        return _machine_fail(args, f"读不到种子文件：{exc}", 4)
    try:
        pub = ed25519.public_key(seed)
    except ValueError as exc:
        return _machine_fail(args, str(exc), 4)
    if args.json:
        print(_json.dumps({"kind": "revocations-pubkey", "pubkey": pub.hex(),
                           "scheme": "ed25519"}, ensure_ascii=False, indent=2,
                          sort_keys=True))
    else:
        print(f"== nf evidence revocations pubkey（{_rel_display(path)}）==")
        print(f"  公钥（hex，32 字节）：{pub.hex()}")
        print("  把这段公钥交给验证方；种子留在发布方，别随 feed 分发")
    return 0


def _revocations_sign(args):
    """签名：nf-revocation/1 表 → 签名 feed。"""
    import json as _json

    from core import attest
    from core import revocations as rv
    try:
        table = _revocations_load(args, args.table)
        prev = _revocations_load(args, args.prev) if args.prev else None
        scheme_arg = args.scheme or rv.ALG
        if scheme_arg == rv.ALG_ED25519:
            # 32 字节种子是**原始值**：不能 strip（任意字节都可能出现在种子末尾）
            with open(_rel_out(args.key_file), "rb") as fh:
                key = fh.read()
        else:
            key = attest.read_key_file(_rel_out(args.key_file))
        scheme = args.scheme or rv.ALG
        feed = rv.sign(
            table,
            key,
            opts=rv.SignOptions(
                issuer=args.issuer,
                seq=args.seq,
                prev=prev,
                expires_at=args.expires_at,
                ttl=args.ttl,
                status_uri=args.status_uri,
                scheme=scheme,
            ),
        )
    except (OSError, ValueError) as exc:
        return _machine_fail(args, str(exc), 4)
    shown = _revocations_write(args, feed, args.out)
    if args.json:
        print(_json.dumps({"kind": "revocations-sign", "out": shown,
                           "feed": {k: v for k, v in feed.items() if k != "table"},
                           "count": len((feed.get("table") or {}).get("revoked") or [])},
                          ensure_ascii=False, indent=2, sort_keys=True))
    else:
        print(f"== nf evidence revocations sign（seq={feed['seq']}）==")
        rows = len((feed.get("table") or {}).get("revoked") or [])
        issuer = feed["issuer"] or "（未填）"
        print(f"  issuer：{issuer} · 条目 {rows} · 摘要 {rv.digest(feed)[:16]}")
        if shown:
            print(f"  已写入：{shown}")
    return 0


def _revocations_verify(args):
    """校验 feed（签名 + 序号 + 前序链）。"""
    import json as _json

    from core import attest
    from core import json_doc
    from core import revocations as rv
    try:
        doc = _revocations_load(args, args.revocation_feed)
        prev = _revocations_load(args, args.prev) if args.prev else None
        key = None
        if args.key_file:
            sig = doc.get("signature") if isinstance(doc, dict) else None
            alg = str((sig or {}).get("alg") or "") if isinstance(sig, dict) else ""
            if alg == rv.ALG_ED25519:
                # ed25519 公钥是**32 字节原始值**：不能 strip（末尾字节可能是空白）
                with open(_rel_out(args.key_file), "rb") as fh:
                    key = fh.read()
            else:
                key = attest.read_key_file(_rel_out(args.key_file))
        trust = (json_doc.load(_rel_out(args.trust_manifest), dict,
                               what=args.trust_manifest)
                 if getattr(args, "trust_manifest", "") else None)
        res = rv.verify(doc, key=key, prev=prev, at=args.at, trust=trust,
                        require_trust=bool(getattr(args, "require_trust", False)))
    except (OSError, ValueError) as exc:
        return _machine_fail(args, str(exc), 4)
    if args.json:
        print(_json.dumps(res, ensure_ascii=False, indent=2, sort_keys=True))
    else:
        print(f"== nf evidence revocations verify（{args.revocation_feed}）==")
        print(f"  判定：{res['verdict']} · 序号 {res['seq']} · 条目 {res['count']} · "
              f"签名 {'有' if res['signed'] else '无'} · 摘要 {res['digest'][:16]}")
        fresh = res.get("freshness") or {}
        state = fresh.get("state") or "unknown"
        exp = fresh.get("expires_at") or "未给"
        print(f"  新鲜度：{state}（basis={fresh.get('basis') or 'none'}，到期 {exp}）")
        for i in res["issues"]:
            print(f"  [FAIL] {i}", file=sys.stderr)
        for w in res["warnings"]:
            print(f"  [WARN] {w}", file=sys.stderr)
    return 0 if res["verdict"] == "ok" else 1


def _revocations_merge(args):
    """多份 feed → 合并表（任何一份不过则整次失败）。"""
    import json as _json

    from core import attest
    from core import revocations as rv
    try:
        feeds = [_revocations_load(args, p) for p in args.feeds]
        key = attest.read_key_file(_rel_out(args.key_file)) if args.key_file else None
        res = rv.merge(feeds, key=key, at=args.at)
    except (OSError, ValueError) as exc:
        return _machine_fail(args, str(exc), 4)
    shown = _revocations_write(args, res["table"], args.out) if res["ok"] else ""
    if args.json:
        print(_json.dumps({"kind": "revocations-merge", "out": shown,
                           "ok": res["ok"], "verdict": res["verdict"],
                           "feeds": res["feeds"], "count": res["count"],
                           "issues": res["issues"], "warnings": res["warnings"],
                           "freshness": res["freshness"],
                           "table": res["table"] if res["ok"] else None},
                          ensure_ascii=False, indent=2, sort_keys=True))
    else:
        print(f"== nf evidence revocations merge（{res['feeds']} 份）==")
        print(f"  判定：{res['verdict']} · 合并后条目 {res['count']}")
        fresh = res.get("freshness") or {}
        print(f"  新鲜度：{fresh.get('state') or 'unknown'}"
              f"（{len(fresh.get('parts') or [])} 份取最严）")
        for i in res["issues"]:
            print(f"  [FAIL] {i}", file=sys.stderr)
        if shown:
            print(f"  已写入：{shown}")
    return 0 if res["ok"] else 1
