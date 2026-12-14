"""`nf evidence`：证据包打包 / 第三方复验（cc_verify 的 CLI 面）的派发。"""
from __future__ import annotations

import os
import sys



def run(args, root, machine_fail, rel_out, rel_display, rel_to_root, portable_out, cmd_revocations, timestamp_stamp, timestamp_verify):
    global ROOT, _machine_fail, _rel_out, _rel_display, _rel_to_root, _portable_out, _cmd_revocations, _timestamp_stamp, _timestamp_verify
    ROOT = root
    _machine_fail = machine_fail
    _rel_out = rel_out
    _rel_display = rel_display
    _rel_to_root = rel_to_root
    _portable_out = portable_out
    _cmd_revocations = cmd_revocations
    _timestamp_stamp = timestamp_stamp
    _timestamp_verify = timestamp_verify
    return _dispatch(args)
def _evidence_timestamp(args):
    """nf evidence timestamp：申请（stamp）/ 离线校验（verify）时间戳。"""
    import json as _json

    from core import timestamp as ts
    sub = str(getattr(args, "timestamp_cmd", "") or "")
    if sub == "stamp":
        return _timestamp_stamp(args, ts, _json)
    if sub == "verify":
        return _timestamp_verify(args, ts, _json)
    print("用法：nf evidence timestamp stamp <FILE> [--url TSA --ca-file CA] "
          "｜ verify <TOKEN> --query Q --ca-file CA", file=sys.stderr)
    return 2


def _evidence_batch(args):
    """nf evidence batch：目录逐件复验 → 汇总（任何一件非 ok 即整体失败）。"""
    import json as _json

    from core import attest, json_doc
    from core import evidence as ev

    target = str(getattr(args, "batch_target", "") or "")
    try:
        key = attest.read_key_file(_rel_out(args.key_file)) if args.key_file else None
        rev = (json_doc.load(_rel_out(args.revocations), dict, what=args.revocations)
               if args.revocations else None)
        anc = (json_doc.load(_rel_out(args.anchor), dict, what=args.anchor)
               if args.anchor else None)
        res = ev.verify_batch(_rel_out(target), key=key, revocations=rev,
                              at=args.at, root=_rel_out(args.root) if args.root else "",
                              anchor=anc)
    except (OSError, ValueError) as exc:
        return _machine_fail(args, str(exc), 2)
    if args.json:
        print(_json.dumps(res, ensure_ascii=False, indent=2, sort_keys=True))
    else:
        print(f"== nf evidence batch（{res['total']} 件）==")
        for row in res["rows"]:
            mark = "✓" if row["verdict"] == "ok" else "✗"
            print(f"  {mark} {row['path']} · {row['verdict']} · 级 {row['level'] or '-'}")
            for issue in row["issues"]:
                print(f"      [FAIL] {issue}")
        counts = " · ".join(f"{k} {v}" for k, v in res["counts"].items())
        print(f"  汇总：{counts}（失败 {res['failures']}）")
        print("  整体判定只看「是不是每一件都 ok」，不做平均")
    return 0 if res["ok"] else 1


def _dispatch(args):
    """nf evidence：证据包打包 / 第三方复验（cc_verify 的 CLI 面）的派发。"""
    sub = getattr(args, "evidence_cmd", "") or ""
    if not sub:
        print("用法：nf evidence pack <文件…> --out <包.zip>｜nf evidence verify <包.zip>"
              "（各自 --help 看逐条）", file=sys.stderr)
        return 2
    if sub == "timestamp":
        return _evidence_timestamp(args)
    if sub == "batch":
        return _evidence_batch(args)
    if sub == "verify":
        return _evidence_verify(args)
    if sub == "bench":
        return _evidence_bench(args)
    if sub == "replay":
        return _evidence_replay(args)
    if sub == "revocations":
        return _cmd_revocations(args)
    return _evidence_pack(args)


def _evidence_verify(args):
    """nf evidence verify：第三方复验（纯读；--selfcheck 是机制体检）。

    判定词表（ok/revoked/expired/invalid）与退出码是稳定面，见 docs/ccos/abi-v0.md。
    不写盘、不改仓库：payload 只解到进程私有临时目录，出作用域即销毁。
    """
    import json as _json

    from core import attest, evidence, json_doc
    if getattr(args, "selfcheck", False):
        ok, issues, stats = evidence.selfcheck()
        if args.json:
            print(_json.dumps({"kind": "evidence-selfcheck", "ok": ok,
                               "issues": issues, "stats": stats},
                              ensure_ascii=False, indent=2, sort_keys=True))
        else:
            print("== nf evidence verify --selfcheck（复验机制体检）==")
            for i in issues:
                print(f"  [FAIL] {i}", file=sys.stderr)
            if ok:
                print("  ✓ PASS 必过 · 篡改必红 · 吊销必判 revoked · 过期必判 expired"
                      "（确定性打包：两次逐字节一致）")
        return 0 if ok else 1
    target = getattr(args, "evidence_bundle", "") or ""
    if not target:
        return _machine_fail(args, "缺证据包路径（修复指引：请给 <包.zip> 或解包目录；"
                                   "只想体检复验机制用 --selfcheck）", 2)
    try:
        key = attest.read_key_file(_rel_out(args.key_file)) if args.key_file else None
        rev = (json_doc.load(_rel_out(args.revocations), dict, what=args.revocations)
               if args.revocations else None)
        path = _rel_out(target) if not os.path.isabs(target) else target
        root = _rel_out(args.root) if args.root else ""
        anc = (json_doc.load(_rel_out(args.anchor), dict, what=args.anchor)
               if getattr(args, "anchor", "") else None)
        time_record = None
        if getattr(args, "time_record", ""):
            time_record = json_doc.load(_rel_out(args.time_record), dict,
                                        what=args.time_record)
            time_record["_dir"] = os.path.dirname(os.path.abspath(_rel_out(args.time_record)))
            if not getattr(args, "time_ca", ""):
                return _machine_fail(args, "给了 --time-record 就必须给 --time-ca（信任锚）"
                                           "（修复指引：TSA 根证书 PEM）", 4)
        res = evidence.verify_any(
            path,
            opts=evidence.BatchVerifyOptions(
                key=key,
                revocations=rev,
                at=args.at,
                root=root,
                kind=args.kind,
                anchor=anc,
                expected_policy_digest=getattr(args, 'policy_digest', ''),
                require_fresh_revocations=bool(args.require_fresh_revocations),
                time_record=time_record,
                time_ca=_rel_out(args.time_ca) if args.time_ca else '',
                time_untrusted=_rel_out(args.time_untrusted) if args.time_untrusted else '',
            ),
        )
    except (OSError, ValueError) as exc:
        return _machine_fail(args, str(exc), 4)
    if args.json:
        print(_json.dumps(res, ensure_ascii=False, indent=2, sort_keys=True))
    else:
        print(f"== nf evidence verify（{target}）==")
        print(f"  判定：{res['verdict']} · 证据强度：{res['level']} · "
              f"成员 {res['count']} 件 · 根 {res['root'][:16]}")
        print(f"  吊销新鲜度：{res.get('revocations_fresh') or 'unknown'}"
              f"（basis={res.get('revocations_basis') or 'none'}，"
              f"来源={res.get('revocations_source') or 'none'}）")
        for i in res["issues"]:
            print(f"  [FAIL] {i}", file=sys.stderr)
        for w in res.get("warnings") or []:
            print(f"  [WARN] {w}", file=sys.stderr)
        if res.get("anchor_verified"):
            print("  锚点：已核对（不是被截断的更早版本）")
        if res["verdict"] == "ok":
            print("  ✓ 证据成立（注意：成立 = 成员未改、证明到根、信封自洽；"
                  "不等于内容质量或内容真实）")
    return evidence.EXIT_CODES.get(str(res["verdict"]), 1)


def _evidence_replay(args):
    """nf evidence replay：把证据推导过程摊成确定性 trace（纯读、可 diff）。"""
    import json as _json

    from core import attest, evidence
    target = getattr(args, "evidence_bundle", "") or ""
    if not target:
        return _machine_fail(args, "缺证据源（修复指引：请给证据包 .zip / 解包目录 / "
                                   "回执或信封 JSON）", 2)
    try:
        key = attest.read_key_file(_rel_out(args.key_file)) if args.key_file else None
        res = evidence.replay(_rel_out(target), entry=args.entry, key=key,
                              root=_rel_out(args.root) if args.root else "",
                              kind=args.kind)
    except (OSError, ValueError) as exc:
        return _machine_fail(args, str(exc), 4)
    if args.json:
        print(_json.dumps(res, ensure_ascii=False, indent=2, sort_keys=True))
    else:
        print(f"== nf evidence replay（{res['kind']} · {len(res['entries'])} 段轨迹）==")
        for e in res["entries"]:
            print(f"  {e['path']}  →  叶 {e['leaf'][:16]}…")
            for s in e["steps"]:
                print(f"    {s['step']:>2}. {s['rule']:<18} {s['output'][:32]}")
        if res.get("root"):
            print(f"  根：记录 {res['root'][:16]}… / 实测 "
                  f"{res.get('recomputed_root', '')[:16]}…")
        for i in res["issues"]:
            print(f"  [FAIL] {i}", file=sys.stderr)
        print(f"  轨迹自洽：{'是' if res['ok'] else '否'}")
    return 0 if res["ok"] else 1


def _evidence_pack(args):
    """nf evidence pack：把目标文件打成自包含证据包（缺省 = 01/02/06/07 四件）。"""
    import json as _json

    from core import attest, evidence, json_doc
    targets = list(getattr(args, "targets", None) or attest.DEFAULT_SUBJECTS)
    try:
        rels = [_rel_to_root(t) for t in targets]
        key = attest.read_key_file(_rel_out(args.key_file)) if args.key_file else None
        rev = (json_doc.load(_rel_out(args.revocations), dict, what=args.revocations)
               if args.revocations else None)
        anc = (json_doc.load(_rel_out(args.anchor), dict, what=args.anchor)
               if getattr(args, "anchor", "") else None)
        dec = (json_doc.load(_rel_out(args.decision), dict, what=args.decision)
               if getattr(args, "decision", "") else None)
        out = _rel_out(args.out) if args.out else evidence.default_out()
        dest, info = evidence.write(
            ROOT,
            out,
            rels,
            opts=evidence.BuildOptions(
                issuer=args.issuer,
                key=key,
                expires_at=args.expires_at,
                revocations=rev,
                anchor=anc,
                decision=dec,
            ),
        )
    except (OSError, ValueError) as exc:
        return _machine_fail(args, str(exc))
    if args.json:
        print(_json.dumps({"kind": "evidence-pack", "out": _portable_out(dest),
                           "info": dict(info, out=_portable_out(dest))},
                          ensure_ascii=False, indent=2, sort_keys=True))
    else:
        shown = _rel_display(dest)
        print(f"== nf evidence pack（{info['count']} 件）==")
        print(f"  包：{shown} · 强度：{info['level']} · 根：{info['root'][:16]} · "
              f"链头：{info['head'][:16]}")
        print(f"  复验：nf evidence verify {shown}")
    return 0


def _evidence_bench(args):
    """nf evidence bench：攻击矩阵基准（38 条已知攻击，逐条比对期望判定）。"""
    import json as _json

    from core import evidence
    res = evidence.bench()
    if getattr(args, "out", ""):
        from core import atomic_write
        dest = _rel_out(args.out)
        parent = os.path.dirname(dest)
        if parent:
            os.makedirs(parent, exist_ok=True)
        atomic_write.write_text(dest, evidence.bench_markdown(res))
    if args.json:
        print(_json.dumps(res, ensure_ascii=False, indent=2, sort_keys=True))
        return 0 if res["ok"] else 1
    if not getattr(args, "quiet", False):
        print("== nf evidence bench（攻击矩阵 v0）==")
        for i, r in enumerate(res["cases"], 1):
            mark = "✓" if r["ok"] else "✗"
            print(f"  {mark} {i:>2}. {r['id']:<22} 期望={r['expected']:<8} "
                  f"实际={r['actual']:<8} {r['desc']}")
        if getattr(args, "out", ""):
            print(f"  报告：{args.out}")
    print(f"用例 {res['total']} · 通过 {res['passed']} · 失败 {res['failed']} · "
          f"结论 {'PASS' if res['ok'] else 'FAIL'}")
    return 0 if res["ok"] else 1
