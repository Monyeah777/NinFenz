"""V6-10 一键复现包 CLI：bundle export / verify / import / rebuild（核心 op repro-* 的统一控制面）。"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from .. import core
from ..errors import AppError, envelope_from_core
from ..io_utils import read_json
from .common import Outcome


def _root(args) -> Path:
    from . import order_cmd

    return order_cmd._root(args)


def _first_divergence(report: Any) -> dict:
    if isinstance(report, dict):
        divs = report.get("divergences") or []
        if isinstance(divs, list) and divs and isinstance(divs[0], dict):
            return divs[0]
    return {}


def _raise_report(report: Any, default_code: str = "NF-REPRO-001") -> None:
    first = _first_divergence(report)
    code = first.get("code") if isinstance(first.get("code"), str) else default_code
    if not isinstance(code, str) or not code.startswith("NF-REPRO-"):
        code = default_code
    missing = (report.get("missing") or []) if isinstance(report, dict) else []
    msg = first.get("message") or "复现包校验/重建失败"
    if missing:
        slots = []
        for m in missing[:8]:
            slots.append(
                "%s:%s:%s"
                % (m.get("kind"), m.get("slot") if m.get("slot") is not None else "-", m.get("reason"))
            )
        if len(missing) > 8:
            slots.append("…+%d" % (len(missing) - 8))
        msg = "%s；missing %d 项（%s）" % (msg, len(missing), ", ".join(slots))
    fix = first.get("fix") or "按 divergences[]/missing[] 修复后重试；不要手改 manifest 或接受近似结果"
    raise AppError(code, message=str(msg), fix=str(fix), path=first.get("path"), result=report)


def _verify_raw(bundle_dir: str) -> dict:
    env = core.call("repro-verify", {"dir": bundle_dir})
    err = envelope_from_core(env)
    if err is not None:
        raise err
    report = env.get("result")
    if not isinstance(report, dict):
        raise AppError("NF-REPRO-011", message="核心 repro-verify 未返回对象结果", fix="升级/重建 nf-app-core")
    return report


def _verify_human(report: dict) -> str:
    lines = [
        "复现包校验 %s · ok=%s verdict=%s · state=%s"
        % (report.get("bundle_id"), report.get("ok"), report.get("verdict"), report.get("state")),
        "bag_valid=%s crate_valid=%s bundle_valid=%s · repro_digest=%s"
        % (report.get("bag_valid"), report.get("crate_valid"), report.get("bundle_valid"), report.get("repro_digest")),
    ]
    for o in report.get("outputs") or []:
        lines.append("  output %s [%s] rule=%s" % (o.get("path"), o.get("state"), o.get("compare_rule")))
    for m in report.get("missing") or []:
        lines.append(
            "  缺件 %s · slot=%s · %s · expected=%s · where=%s · fix=%s"
            % (m.get("kind"), m.get("slot"), m.get("reason"), m.get("expected_digest"), m.get("where"), m.get("fix"))
        )
    for dv in report.get("divergences") or []:
        lines.append("  分歧 %s · %s · %s · fix: %s" % (dv.get("code"), dv.get("path"), dv.get("message"), dv.get("fix")))
    return "\n".join(lines)


def _resolved(p: str | None) -> str | None:
    if not p:
        return None
    return str(Path(p).expanduser().resolve())


def cmd_export(args) -> Outcome:
    root = _root(args)
    req: dict[str, Any] = {
        "root": str(root),
        "order_id": args.order_id,
        "out_dir": _resolved(args.out),
        "run": getattr(args, "run", None) or "latest",
        "include_inputs": not bool(getattr(args, "digest_only", False)),
        "digest_only": bool(getattr(args, "digest_only", False)),
    }
    for arg_name, field in (
        ("recipe", "recipe_path"),
        ("spec", "spec_path"),
        ("graph", "graph_path"),
        ("inputs", "inputs_path"),
        ("inventory", "inventory_path"),
    ):
        val = _resolved(getattr(args, arg_name, None))
        if val:
            req[field] = val
    if getattr(args, "source_date_epoch", None) is not None:
        req["source_date_epoch"] = int(args.source_date_epoch)
    env = core.call("repro-export", req)
    err = envelope_from_core(env)
    if err is not None:
        raise err
    res = env.get("result")
    if not isinstance(res, dict):
        raise AppError("NF-REPRO-011", message="核心 repro-export 未返回对象结果", fix="升级/重建 nf-app-core")
    if not res.get("ok", False):
        missing = res.get("missing") or []
        _raise_report(
            {
                **res,
                "divergences": [
                    {
                        "code": "NF-REPRO-004",
                        "path": "$.missing",
                        "message": "复现包不完整（missing[] 非空），已 fail-closed",
                        "fix": "按 missing[].fix 逐条补齐后重新导出完整包",
                    }
                ],
            },
            "NF-REPRO-004",
        )
        _ = missing
    human = "\n".join(
        [
            "复现包已导出 %s · state=%s · bundle_id=%s" % (res.get("bundle_dir"), res.get("state"), res.get("bundle_id")),
            "repro_digest=%s · source_date_epoch=%s" % (res.get("repro_digest"), res.get("source_date_epoch")),
            "order=%s@%s · recipe=%s · outputs=%d"
            % (
                (res.get("order_ref") or {}).get("order_id"),
                (res.get("order_ref") or {}).get("revision"),
                (res.get("recipe_ref") or {}).get("id"),
                len(res.get("outputs") or []),
            ),
            "重建命令：%s" % ((res.get("rebuild") or {}).get("command")),
        ]
    )
    return Outcome(res, human)


def cmd_verify(args) -> Outcome:
    bundle = _resolved(args.dir)
    report = _verify_raw(bundle)
    if not report.get("ok"):
        _raise_report(report, "NF-REPRO-001")
    return Outcome(report, _verify_human(report))


def cmd_import(args) -> Outcome:
    bundle = _resolved(args.bundle_dir)
    root = _resolved(args.root)
    report = _verify_raw(bundle)
    if not report.get("ok"):
        _raise_report(report, "NF-REPRO-001")
    res = core.call_ok("repro-import", {"bundle_dir": bundle, "root": root})
    files = res.get("files") or []
    human = "\n".join(
        [
            "复现包已导入 %s · bundle_id=%s" % (res.get("root"), res.get("bundle_id")),
            "repro_digest=%s · order=%s@%s" % (res.get("repro_digest"), res.get("order_id"), res.get("revision")),
            "order → %s" % res.get("order_path"),
            "recipe → %s" % res.get("recipe_path"),
            "spec → %s" % res.get("spec_path"),
            "run 快照 → %s" % res.get("run_dir"),
            "整包存档 → %s（%d 个文件）" % (res.get("bundle_store"), len(files)),
            "下一步：nf bundle rebuild <bundle-dir> --out %s --json" % res.get("root"),
        ]
    )
    return Outcome(res, human)


def cmd_rebuild(args) -> Outcome:
    bundle = _resolved(args.bundle_dir)
    out = _resolved(args.out)
    report = _verify_raw(bundle)
    if not report.get("ok"):
        # 仅缺件（bag/crate/bundle 结构都有效）时交给核心 rebuild 产出结构化 nf-repro-rebuild/1 报告；
        # 核心在 missing[] 非空时先于任何写盘拒绝（不建 out、不产近似结果）。
        only_missing = bool(report.get("bag_valid") and report.get("crate_valid") and report.get("bundle_valid") and report.get("missing"))
        if not only_missing:
            _raise_report(report, "NF-REPRO-001")
    # 把记录的 SOURCE_DATE_EPOCH 显式传给核心子进程（核心本身不读系统时钟；这是 R38 的声明锚）。
    previous = os.environ.get("SOURCE_DATE_EPOCH")
    try:
        try:
            manifest = read_json(Path(bundle) / "data" / "nf-repro.json")
            if isinstance(manifest, dict) and isinstance(manifest.get("source_date_epoch"), int):
                os.environ["SOURCE_DATE_EPOCH"] = str(manifest["source_date_epoch"])
        except Exception:  # noqa: BLE001 - verify 已保证可读；这里只是声明锚
            pass
        env = core.call(
            "repro-rebuild",
            {"bundle_dir": bundle, "out": out, "confirm_gates": bool(getattr(args, "confirm_gates", False))},
        )
    finally:
        if previous is None:
            os.environ.pop("SOURCE_DATE_EPOCH", None)
        else:
            os.environ["SOURCE_DATE_EPOCH"] = previous
    err = envelope_from_core(env)
    if err is not None:
        raise err
    res = env.get("result")
    if not isinstance(res, dict):
        raise AppError("NF-REPRO-011", message="核心 repro-rebuild 未返回对象结果", fix="升级/重建 nf-app-core")
    if not res.get("ok", False):
        _raise_report(res, "NF-REPRO-002")
    sm = res.get("summary") or {}
    lines = [
        "复现包重建 %s → %s · ok=%s · bundle_id=%s" % (res.get("bundle_id"), res.get("out"), res.get("ok"), res.get("bundle_id")),
        "repro_digest=%s · state=%s · run_dir=%s" % (res.get("repro_digest"), res.get("state"), res.get("run_dir")),
        "outputs: matched=%s differs=%s missing=%s extra=%s"
        % (sm.get("matched"), sm.get("differs"), sm.get("missing"), sm.get("extra")),
    ]
    for o in res.get("outputs") or []:
        lines.append("  %s [%s] rule=%s" % (o.get("path"), o.get("state"), o.get("rule")))
    return Outcome(res, "\n".join(lines))
