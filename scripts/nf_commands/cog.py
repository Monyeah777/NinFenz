"""`nf cog`：认知控制台命令族。"""
from __future__ import annotations

import os
import sys


def run(args, root: str, machine_fail, rel_out, rel_display) -> int:
    """认知工作台命令实现。"""
    import json as _json

    from core import atomic_write
    from core.cognition_workspace import moves as cg_moves
    from core.cognition_workspace import operators as cg_ops
    from core.cognition_workspace import session as cg_session

    def _read(path):
        try:
            with open(rel_out(path), encoding="utf-8") as handle:
                return _json.load(handle)
        except (OSError, ValueError) as exc:
            raise ValueError("会话文件不可读：" + str(exc)
                             + "（修复指引：用 nf cog begin 生成）") from exc

    def _write(path, bundle):
        atomic_write.write_text(rel_out(path),
                                _json.dumps(bundle, ensure_ascii=False, indent=2,
                                            sort_keys=True) + chr(10))

    sub = getattr(args, "cog_cmd", None)
    if not sub:
        print("用法：nf cog begin|step|replay|diff|moves|status ...", file=sys.stderr)
        return 2
    if sub == "moves":
        items = ([cg_moves.describe(args.move_id)] if args.move_id
                 else [cg_moves.describe(m) for m in cg_moves.MOVE_IDS])
        if args.json:
            print(_json.dumps({"kind": "cog-moves", "items": items},
                              ensure_ascii=False, indent=2, sort_keys=True))
            return 0
        print("== nf cog moves（" + str(len(items)) + " 个元动作）==")
        for item in items:
            print("  " + item["id"] + "：" + item["name"])
            print("    何时：" + item["when"])
            print("    frame_delta：" + "、".join(item["delta_kinds"]))
            print("    失败模式：" + item["failure_mode"])
        return 0
    if sub == "job":
        try:
            from core import boot_check as cg_boot
            from core import job_ledger as cg_job
            from core import json_doc
            boot = cg_boot.check(root)
            blocked = cg_boot.safe_mode_write_gate(boot)
            if blocked and getattr(args, "job_cmd", "") in ("create", "transition", "receipt"):
                raise ValueError(blocked[0] + "（修复指引：修好关键件后重跑）")
            if not getattr(args, "job_cmd", ""):
                print("用法：nf cog job create|transition|receipt|show|verify …",
                      file=sys.stderr)
                return 2
            ledger_path = rel_out(args.ledger)
            ledger = (json_doc.load(ledger_path, dict, what=args.ledger)
                      if os.path.isfile(ledger_path) else cg_job.new_ledger())
            if args.job_cmd == "create":
                ledger = cg_job.create(ledger, args.job_id, args.kind,
                                       contract_digest=args.contract,
                                       inputs_digest=args.inputs)
            elif args.job_cmd == "transition":
                witness = {}
                if args.witness:
                    with open(rel_out(args.witness), encoding="utf-8") as handle:
                        witness = _json.load(handle)
                ledger = cg_job.transition(ledger, args.job_id, args.to, witness=witness)
            elif args.job_cmd == "receipt":
                with open(rel_out(args.receipt), encoding="utf-8") as handle:
                    receipt = _json.load(handle)
                ledger = cg_job.attach_receipt(ledger, args.job_id, receipt)
            elif args.job_cmd == "verify":
                res = cg_job.replay(ledger)
                if args.json:
                    print(_json.dumps({"kind": "cog-job-verify", "ok": res["ok"],
                                       "issues": res["issues"]},
                                      ensure_ascii=False, indent=2, sort_keys=True))
                else:
                    print("== nf cog job verify ==")
                    print("  判定：" + ("ok" if res["ok"] else "invalid"))
                    for issue in res["issues"]:
                        print("  [FAIL] " + issue, file=sys.stderr)
                return 0 if res["ok"] else 1
            elif args.job_cmd == "show":
                ids = [args.job_id] if args.job_id else sorted(ledger.get("jobs") or {})
                items = []
                for job_id in ids:
                    job = (ledger.get("jobs") or {})[job_id]
                    items.append({"id": job_id, "kind": job["kind"],
                                  "state": job["state"],
                                  "events": len(job["events"]),
                                  "receipts": len(job["receipts"]),
                                  "digest": cg_job.job_digest(ledger, job_id)})
                if args.json:
                    print(_json.dumps({"kind": "cog-job-show", "items": items},
                                      ensure_ascii=False, indent=2, sort_keys=True))
                else:
                    print("== nf cog job show（" + str(len(items)) + " 个）==")
                    for item in items:
                        print("  " + item["id"] + " [" + item["state"] + "] "
                              + item["kind"] + " · events " + str(item["events"])
                              + " / receipts " + str(item["receipts"]))
                        print("    digest：" + item["digest"][:16])
                return 0
            else:
                print("未知子命令：" + str(args.job_cmd), file=sys.stderr)
                return 2
            if args.out:
                atomic_write.write_text(rel_out(args.out),
                                        _json.dumps(ledger, ensure_ascii=False, indent=2,
                                                    sort_keys=True) + chr(10))
            if args.json:
                print(_json.dumps(ledger, ensure_ascii=False, indent=2, sort_keys=True))
            else:
                print("== nf cog job " + args.job_cmd + " ==")
                job = (ledger.get("jobs") or {}).get(args.job_id) or {}
                print("  作业：" + str(args.job_id) + " · 状态：" + str(job.get("state")))
                print("  启动自检：" + boot["mode"])
                if args.out:
                    print("  已写入：" + rel_display(rel_out(args.out)))
            return 0
        except (OSError, ValueError) as exc:
            return machine_fail(args, str(exc), 4)
    if sub.startswith("bridge-"):
        try:
            from core.cognition_workspace import bridge as cg_bridge
            bundle = _read(args.bundle) if getattr(args, "bundle", "") else None
            if sub == "bridge-commit":
                claim = _read(args.claim_file)
                cc = _read(args.cc_result)
                commitment = cg_bridge.commit(bundle, claim, cc)
                if args.out:
                    atomic_write.write_text(rel_out(args.out),
                                            _json.dumps(commitment, ensure_ascii=False,
                                                        indent=2, sort_keys=True) + chr(10))
                if args.json:
                    print(_json.dumps(commitment, ensure_ascii=False, indent=2,
                                      sort_keys=True))
                else:
                    print("== nf cog bridge-commit ==")
                    print("  判定：" + commitment["cc_verdict"]
                          + " · commitment " + commitment["digest"][:16])
                    if args.out:
                        print("  已写入：" + rel_display(rel_out(args.out)))
                return 0
            if sub == "bridge-obligation":
                commitment = _read(args.commitment)
                cc = _read(args.cc_result)
                ob = cg_bridge.obligation(
                    commitment, cc,
                    failed=[x for x in str(args.failed).split(",") if x],
                    unknown=[x for x in str(args.unknown).split(",") if x])
                if args.out:
                    atomic_write.write_text(rel_out(args.out),
                                            _json.dumps(ob, ensure_ascii=False,
                                                        indent=2, sort_keys=True) + chr(10))
                if args.json:
                    print(_json.dumps(ob, ensure_ascii=False, indent=2, sort_keys=True))
                else:
                    print("== nf cog bridge-obligation ==")
                    print("  判定：" + ob["cc_verdict"] + " · 失败项 " + str(ob["failed"]))
                    print("  下一步：" + "、".join(a["op"] for a in ob["next_actions"]))
                return 0
            if sub == "bridge-apply":
                ob = _read(args.obligation)
                new_bundle = cg_bridge.apply_obligation(bundle, ob)
                if args.commitment:
                    new_bundle = cg_bridge.append_commitment(
                        new_bundle, _read(args.commitment))
                if args.out:
                    _write(args.out, new_bundle)
                if args.json:
                    print(_json.dumps(new_bundle["control"], ensure_ascii=False,
                                      indent=2, sort_keys=True))
                else:
                    print("== nf cog bridge-apply ==")
                    print("  控制面记录：" + str(len(new_bundle["control"]["records"])))
                    print("  discourse 未改：" + str(new_bundle["state"]["digest"]
                                                  == bundle["state"]["digest"]))
                return 0
            if sub == "bridge-verify":
                commitment = _read(args.commitment)
                claim = _read(args.claim_file)
                cc = _read(args.cc_result)
                res = cg_bridge.verify_commitment(commitment, bundle, claim, cc)
                if args.json:
                    print(_json.dumps({"kind": "cog-bridge-verify", **res},
                                      ensure_ascii=False, indent=2, sort_keys=True))
                else:
                    print("== nf cog bridge-verify ==")
                    print("  一致：" + ("是" if res["ok"] else "否"))
                    for issue in res["issues"]:
                        print("  [FAIL] " + issue, file=sys.stderr)
                return 0 if res["ok"] else 1
        except (OSError, ValueError) as exc:
            return machine_fail(args, str(exc), 4)
    if sub == "criteria":
        try:
            from core.cognition_workspace import criteria as cg_criteria
            if args.criterion_id:
                items = [cg_criteria.get(root, args.criterion_id)]
            else:
                items = cg_criteria.list_criteria(root, args.layer)
        except ValueError as exc:
            return machine_fail(args, str(exc), 4)
        if args.json:
            print(_json.dumps({"kind": "cog-criteria", "items": items},
                              ensure_ascii=False, indent=2, sort_keys=True))
            return 0
        print("== nf cog criteria（" + str(len(items)) + " 条）==")
        for item in items:
            print("  [" + item["layer"] + "] " + item["id"] + "：" + item["name"])
            print("    how：" + item["how"])
            print("    witness：" + "、".join(item["witness"]))
        return 0
    if sub == "calibrate":
        try:
            from core import calibration as cg_cal
            doc = _read(args.pairs)
            pairs = doc.get("pairs") if isinstance(doc, dict) else doc
            conf = [float(x.get("confidence")) for x in pairs]
            ok = [float(1 if x.get("correct") else 0) for x in pairs]
            res = cg_cal.reliability(conf, ok, int(args.bins))
            if getattr(args, "threshold", None) is not None:
                res["trigger"] = cg_cal.trigger_policy(conf, float(args.threshold))
        except (AttributeError, KeyError, TypeError, ValueError) as exc:
            return machine_fail(args, "校准输入不合法：" + str(exc), 4)
        if args.json:
            print(_json.dumps(res, ensure_ascii=False, indent=2, sort_keys=True))
        else:
            print("== nf cog calibrate ==")
            print("  样本：" + str(res["n"]) + " · 分箱：" + str(res["n_bins"])
                  + " · ECE：" + str(res["ece"]))
            print("  " + res["note"])
            trig = res.get("trigger")
            if isinstance(trig, dict):
                print("  触发复核：" + str(trig["counts"]["trigger"]) + " / "
                      + str(trig["counts"]["trigger"] + trig["counts"]["skip"])
                      + "（阈值 " + str(trig["threshold"]) + "）· " + trig["note"])
        return 0
    if sub == "claim":
        try:
            from core.cognition_workspace import claims as cg_claims
            doc = cg_claims.compile_claim(root, args.claim, args.claim_kind,
                                          list(args.packs), list(args.criteria),
                                          role=args.role)
        except ValueError as exc:
            return machine_fail(args, str(exc), 4)
        if args.out:
            atomic_write.write_text(rel_out(args.out),
                                    _json.dumps(doc, ensure_ascii=False, indent=2,
                                                sort_keys=True) + chr(10))
        if args.sheet:
            sheet = cg_claims.claim_sheet(doc)
            atomic_write.write_text(rel_out(args.sheet),
                                    _json.dumps(sheet, ensure_ascii=False, indent=2,
                                                sort_keys=True) + chr(10))
        if args.json:
            print(_json.dumps(doc, ensure_ascii=False, indent=2, sort_keys=True))
        else:
            print("== nf cog claim ==")
            print("  主张：" + doc["claim"])
            print("  类型：" + doc["claim_kind"] + " · 包：" + "、".join(doc["packs"]))
            total = sum(len(std["required"]) for block in doc["obligations"]
                        for std in block["standards"])
            print("  义务项：" + str(total) + " 项")
            for block in doc["obligations"]:
                for std in block["standards"]:
                    for need in std["required"]:
                        print("    - " + need)
            print("  判据：" + "、".join(c["id"] for c in doc["criteria"]))
            if args.out:
                print("  已写入：" + rel_display(rel_out(args.out)))
        return 0
    if sub == "claim-check":
        try:
            from core.cognition_workspace import claims as cg_claims
            doc = _read(args.claim_file)
            if args.sheet:
                sheet = _read(args.sheet)
                evidence = cg_claims.evidence_from_sheet(sheet)
            elif args.evidence:
                with open(rel_out(args.evidence), encoding="utf-8") as handle:
                    evidence = _json.load(handle)
            else:
                return machine_fail(args, "缺证据：给 --evidence 或 --sheet（修复指引："
                                            "作业单用 nf cog claim --sheet 生成）", 4)
            res = cg_claims.check_claim(doc, evidence)
        except (OSError, ValueError) as exc:
            return machine_fail(args, str(exc), 4)
        if args.json:
            print(_json.dumps(res, ensure_ascii=False, indent=2, sort_keys=True))
        else:
            print("== nf cog claim-check ==")
            print("  就绪：" + ("是" if res["ready"] else "否")
                  + " · 共 " + str(res["total"]) + " 项")
            print("  已满足：" + str(len(res["satisfied"])))
            print("  缺项：" + str(res["missing"]))
            print("  未知：" + str(res["unknown"]) + "（unknown 不算 pass）")
        return 0 if res["ready"] else 1
    if sub == "ops":
        items = ([cg_ops.describe(args.op_id)] if args.op_id
                 else [cg_ops.describe(o) for o in cg_ops.OPERATOR_IDS])
        if args.json:
            print(_json.dumps({"kind": "cog-ops", "items": items},
                              ensure_ascii=False, indent=2, sort_keys=True))
            return 0
        print("== nf cog ops（" + str(len(items)) + " 个元算子）==")
        for item in items:
            print("  " + item["id"] + "：" + item["name"])
            print("    witness：" + "、".join(item["witness"]))
            print("    失败模式：" + item["failure_mode"])
        return 0
    if sub == "control":
        try:
            bundle = _read(args.bundle)
            if args.payload and args.payload_json:
                raise ValueError("--payload 与 --payload-json 只能给一个（修复指引：二选一）")
            if args.payload:
                with open(rel_out(args.payload), encoding="utf-8") as handle:
                    payload = _json.load(handle)
            elif args.payload_json:
                payload = _json.loads(args.payload_json)
            else:
                raise ValueError("缺 witness（修复指引：--payload 或 --payload-json）")
            bundle = cg_session.control(bundle, args.op_id, payload,
                                        trigger=args.trigger)
        except (OSError, ValueError) as exc:
            return machine_fail(args, str(exc), 4)
        if args.out:
            _write(args.out, bundle)
        if args.json:
            print(_json.dumps(bundle["control"], ensure_ascii=False, indent=2,
                              sort_keys=True))
        else:
            print("== nf cog control ==")
            print("  算子：" + args.op_id + " · 控制面状态：" + bundle["control"]["status"])
            print("  记录数：" + str(len(bundle["control"]["records"])))
            if args.out:
                print("  已写入：" + rel_display(rel_out(args.out)))
        return 0
    if sub == "triggers":
        try:
            items = cg_session.triggers(_read(args.bundle))
        except (OSError, ValueError) as exc:
            return machine_fail(args, str(exc), 4)
        if args.json:
            print(_json.dumps({"kind": "cog-triggers", "items": items},
                              ensure_ascii=False, indent=2, sort_keys=True))
        else:
            print("== nf cog triggers ==")
            if not items:
                print("  暂无触发（无进展/回环/冲突/预算/校准漂移都不成立）")
            for item in items:
                print("  " + item["trigger"] + " → " + item["op"] + "：" + item["why"])
        return 0
    if sub == "begin":
        try:
            bundle = cg_session.begin(args.problem, steps_max=args.steps_max)
        except ValueError as exc:
            return machine_fail(args, str(exc), 4)
        _write(args.out, bundle)
        if args.json:
            print(_json.dumps(bundle["state"], ensure_ascii=False, indent=2,
                              sort_keys=True))
        else:
            print("== nf cog begin ==")
            print("  会话：" + bundle["state"]["session_id"])
            print("  问题：" + args.problem)
            print("  已写入：" + rel_display(rel_out(args.out)))
        return 0
    if sub == "step":
        try:
            bundle = _read(args.bundle)
            if args.delta and args.delta_json:
                raise ValueError("--delta 与 --delta-json 只能给一个（修复指引：二选一）")
            if args.delta:
                with open(rel_out(args.delta), encoding="utf-8") as handle:
                    delta = _json.load(handle)
            elif args.delta_json:
                delta = _json.loads(args.delta_json)
            else:
                raise ValueError("缺 frame_delta（修复指引：--delta 或 --delta-json）")
            # 传 root：凭证人（counterexample witness）要核对文件真的在场
            bundle = cg_session.step(bundle, args.move, delta, root=str(root))
        except (OSError, ValueError) as exc:
            return machine_fail(args, str(exc), 4)
        if args.out:
            _write(args.out, bundle)
        if args.json:
            print(_json.dumps(bundle["state"], ensure_ascii=False, indent=2,
                              sort_keys=True))
        else:
            summary = cg_session.status(bundle)
            print("== nf cog step ==")
            print("  动作：" + args.move + " · 已用 " + str(summary["moves_used"])
                  + "/" + str(summary["steps_max"]) + " 步")
            print("  状态 digest：" + summary["digest"][:16])
            if args.out:
                print("  已写入：" + rel_display(rel_out(args.out)))
        return 0
    if sub == "replay":
        try:
            res = cg_session.replay(_read(args.bundle))
        except (OSError, ValueError) as exc:
            return machine_fail(args, str(exc), 4)
        if args.json:
            print(_json.dumps({"kind": "cog-replay", "ok": res["ok"],
                               "issues": res["issues"],
                               "digest": (res["state"] or {}).get("digest")},
                              ensure_ascii=False, indent=2, sort_keys=True))
        else:
            print("== nf cog replay ==")
            print("  判定：" + ("ok" if res["ok"] else "invalid"))
            for issue in res["issues"]:
                print("  [FAIL] " + issue, file=sys.stderr)
        return 0 if res["ok"] else 1
    if sub == "diff":
        try:
            res = cg_session.diff(_read(args.a), _read(args.b))
        except (OSError, ValueError) as exc:
            return machine_fail(args, str(exc), 4)
        if args.json:
            print(_json.dumps(res, ensure_ascii=False, indent=2, sort_keys=True))
        else:
            print("== nf cog diff ==")
            print("  动作序列相同：" + ("是" if res["same_sequence"] else "否"))
            print("  仅 A 有：" + str(res["only_in_a"]))
            print("  仅 B 有：" + str(res["only_in_b"]))
        return 0
    if sub == "status":
        try:
            summary = cg_session.status(_read(args.bundle))
        except (OSError, ValueError) as exc:
            return machine_fail(args, str(exc), 4)
        if args.json:
            print(_json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True))
        else:
            print("== nf cog status ==")
            for key in ("session_id", "status", "moves_used", "steps_max",
                        "assumptions", "tensions", "open_questions", "digest"):
                print("  " + key + "：" + str(summary[key]))
        return 0
    print("未知子命令：" + str(sub), file=sys.stderr)
    return 2
