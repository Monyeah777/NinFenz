"""`nf attest`：内容 attestation 生成/校验（三级信任；缺锚一律拒绝）。"""
from __future__ import annotations

import json
import os
import sys

from core import attest


def run(args, root: str, machine_fail, rel_out, rel_to_root, rel_display) -> int:
    """nf attest：内容 attestation 生成/校验（三级信任；缺锚一律拒绝）。"""
    import json as json

    from core import attest
    if getattr(args, "selfcheck", False):
        # 机制体检（2026-10-17）：check42 是门禁侧入口，这一面是**用户侧**入口——
        # 让「验签方 ≠ 签名方」这条结论随时可复跑，而不必等全量门禁。
        from core import provenance_external as pex
        issues, stats = pex.scan(root)
        if args.json:
            print(json.dumps({"kind": "attest-selfcheck", "ok": not issues,
                               "issues": issues, "stats": stats},
                              ensure_ascii=False, indent=2, sort_keys=True))
        else:
            print("== nf attest --selfcheck（外部验签机制体检）==")
            for i in issues:
                print("  [FAIL] %s" % i, file=sys.stderr)
            if not issues:
                print("  ✓ 独立子进程验签通过 · 篡改必红 · 外锚=%s"
                      % ("在场" if stats.get("external_anchor") else "缺位（如实登记）"))
        return 1 if issues else 0
    try:
        if args.verify:
            # 形状闸门（2026-09-30）：`--verify <目录>` 此前落到 open(dir) 抛
            # `[Errno 13] Permission denied: '<机器绝对路径>'`，无指引 + 回吐机器路径。
            if not os.path.isfile(rel_out(args.verify)):
                return machine_fail(
                    args, "信封不是文件：%s（修复指引：`--verify` 收 `nf attest --out "
                          "<信封.json>` 写出的**信封 JSON**；先生成——`nf attest <文件> "
                          "--out <信封.json>`）" % args.verify)
            # 格式闸门（2026-10-01）：坏信封此前回吐裸解析错（与 `nf score --baseline` 同族）。
            try:
                # 用**绝对**落点打开：`rel_to_root` 给的是仓相对路径，直接 `open` 会按进程
                # cwd 解析（实测从非仓根 cwd 跑 → `[Errno 2] ..\..\AppData\…`）。
                with open(os.path.join(root, rel_to_root(args.verify)),
                          encoding="utf-8") as fh:
                    payload = json.load(fh)
            except ValueError as exc:
                return machine_fail(
                    args, "信封不是合法 JSON：%s（%s）（修复指引：收 `nf attest --out "
                          "<信封.json>` 写出的信封；坏件请重新生成）" % (args.verify, exc), 1)
            items = (payload.get("attestations")
                     if isinstance(payload, dict) and "attestations" in payload
                     else [payload])
            key = attest.read_key_file(rel_out(args.key_file)) if args.key_file else None
            results = []
            for att in items:
                ok, issues, level = attest.verify(att, root, key=key)
                results.append({"subject": (att.get("subject") or {}).get("path"),
                                "ok": ok, "level": level, "issues": issues})
            all_ok = bool(results) and all(r["ok"] for r in results)
            if args.json:
                print(json.dumps({"kind": "attest-verify", "ok": all_ok,
                                   "results": results},
                                  ensure_ascii=False, indent=2))
            else:
                print("== nf attest --verify（%d 件）==" % len(results))
                for r in results:
                    print("  %s %-34s 信任级：%s"
                          % ("✓" if r["ok"] else "✗", r["subject"], r["level"]))
                    for i in r["issues"]:
                        print("    [FAIL] %s" % i, file=sys.stderr)
            return 0 if all_ok else 1
        targets = [args.target] if args.target else list(attest.DEFAULT_SUBJECTS)
        key = attest.read_key_file(rel_out(args.key_file)) if args.key_file else None
        items = []
        for t in targets:
            # 形状闸门（2026-09-30）：`nf attest <目录>` 此前落到读盘抛
            # `[Errno 13] Permission denied: '<机器绝对路径>'`，无指引 + 回吐机器路径。
            if not os.path.isfile(t if os.path.isabs(t) else os.path.join(root, t)):
                return machine_fail(
                    args, "目标不是文件：%s（修复指引：`nf attest` 只收**文件**"
                          "（缺省 = 出厂件清单）；目录请先 `ls` 定位具体件，"
                          "校验已签发信封用 `nf attest --verify <信封.json>`）" % t)
            att = attest.build(rel_to_root(t), root, issuer=args.issuer)
            if key:
                att = attest.sign_hmac(att, key)
            items.append(att)
        payload = (items[0] if len(items) == 1
                   else {"schema": "nf-attest-set/1", "attestations": items})
        if args.out:
            out_path = (args.out if os.path.isabs(args.out)
                        else os.path.join(root, args.out))
            # 形状闸门（2026-09-30 二扫）：`--out <目录>` 此前落到 open 抛裸
            # `[Errno 13] Permission denied`（无指引）。
            if os.path.isdir(out_path):
                return machine_fail(
                    args, "--out 落点是目录：%s（修复指引：给**文件**路径，如 "
                          "attest.json）" % args.out, 1)
            os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
            from core import atomic_write  # 信封交付件：原子写
            atomic_write.write_text(out_path, json.dumps(
                payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n")
        if args.json:
            print(json.dumps({"kind": "attest", **payload},
                              ensure_ascii=False, indent=2, sort_keys=True))
        else:
            print("== nf attest（%d 件）==" % len(items))
            for att in items:
                sig = att.get("signature") or {}
                print("  %s  %-34s 级=%s  信封=%s"
                      % (att["subject"]["sha256"][:12], att["subject"]["path"],
                         sig.get("scheme") or "digest_only",
                         att["envelope_digest"][:12]))
            if args.out:
                print("  写入：%s" % rel_display(out_path))
            if not key:
                print("  提示：未加 --key-file → digest_only 级（只证一致，"
                      "不证诚实性）；对外可验证需 hmac 密钥或 sigstore 外挂锚。",
                      file=sys.stderr)
        return 0
    except UnicodeDecodeError as exc:
        # 非 UTF-8 目标（2026-10-01 探针）：此前只回裸 `'utf-8' codec can't decode …`
        # ——**零指引**的输入问题。收口成带修复指引的用户错误（与 `nf import` 同口径）。
        return machine_fail(
            args, "目标不是 UTF-8 文本：%s（修复指引：本命令只收 **UTF-8** 文本件"
                  "（md / json）；其它编码或二进制请先转成 UTF-8 再签）" % exc)
    except (OSError, ValueError) as exc:
        return machine_fail(args, str(exc))
