"""dev：Pro 开发者面（Op Explorer / run_op）。不是 Daily 用户路径。"""

from __future__ import annotations

import json
from pathlib import Path

from .. import core
from ..agent_policy import ALLOW, ASK, DENY, evaluate
from ..errors import AppError
from ..io_utils import read_json, read_text
from ..paths import app_dir
from .common import Outcome, format_human

SCOPES = ("draft", "project", "library", "export", "pack", "module", "network")


def _ops() -> dict:
    return json.loads((app_dir() / "nf-tools.json").read_text(encoding="utf-8"))


def cmd_ops(args) -> Outcome:
    payload = _ops()
    rows = payload.get("ops", [])
    if args.side_effect:
        rows = [o for o in rows if o.get("side_effect") == args.side_effect]
    if args.grep:
        rows = [o for o in rows if args.grep in o.get("name", "")]
    result = {
        "schema": "nf-dev-ops/1",
        "count": len(rows),
        "side_effects": payload.get("side_effects"),
        "ops": [
            {"name": o.get("name"), "side_effect": o.get("side_effect"), "documented": o.get("documented")}
            for o in rows
        ],
    }
    human = format_human("Op Explorer", [("count", len(rows)), ("filter", args.grep or args.side_effect or "-")])
    return Outcome(result=result, human=human)


def cmd_run(args) -> Outcome:
    decision = evaluate(args.op, "pro", SCOPES, approved=args.approve)
    if decision == DENY:
        raise AppError("NF-E-003", message=f"op 不允许：{args.op}", fix="检查 op 名/权限；Daily 请用生产工具")
    if decision == ASK and not args.approve:
        raise AppError("NF-E-003", message=f"op 需要审批：{args.op}（R3/R4）", fix="加 --approve 表示本次批准")
    raw = args.input
    if args.input_file:
        raw = read_text(Path(args.input_file))
    if not raw:
        raise AppError("NF-E-003", message="需要 --input JSON 或 --input-file", fix="给请求体")
    try:
        req = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise AppError("NF-E-003", message=f"--input 不是合法 JSON: {exc}", fix="给 JSON object") from exc
    if not isinstance(req, dict):
        raise AppError("NF-E-003", message="请求体必须是 JSON object", fix="按 op 的字段给 object")
    # V6-04：CLI 直调 op 也在执行前用 registry 的 input_schema 校验；与 MCP 同源。
    from ..capability_contract import format_issues, load_registry, validate_request

    issues = validate_request(load_registry(), args.op, req)
    if issues:
        raise AppError("NF-E-003", message=format_issues(args.op, issues),
                       fix="按 nf-app cap show %s --json 的 input_schema 传参" % args.op)
    result = core.call_ok(args.op, req)
    human = format_human("Op 执行完成", [("op", args.op), ("keys", ",".join(sorted(result)[:8]))])
    return Outcome(result=result, human=human)


def cmd_tool_validate(args) -> Outcome:
    from pathlib import Path

    from ..io_utils import read_json
    from ..tool_spec import validate_tool_spec

    spec = read_json(Path(args.spec))
    result = validate_tool_spec(spec)
    human = format_human("工具声明校验", [("ops", ",".join(result.get("ops") or []))])
    return Outcome(result=result, human=human)


def cmd_block_validate(args) -> Outcome:
    from pathlib import Path

    from ..block_spec import validate_block_spec
    from ..io_utils import read_json

    spec = read_json(Path(args.spec))
    result = validate_block_spec(spec)
    human = format_human("块声明校验", [("type", result.get("type"))])
    return Outcome(result=result, human=human)


def cmd_transform_validate(args) -> Outcome:
    from pathlib import Path

    from ..io_utils import read_json
    from ..transform_spec import validate_transform

    spec = read_json(Path(args.spec))
    result = validate_transform(spec)
    human = format_human("变换声明校验", [("kind", result.get("kind"))])
    return Outcome(result=result, human=human)


def cmd_policy_validate(args) -> Outcome:
    from pathlib import Path

    from ..io_utils import read_json
    from ..policy_spec import validate_policy

    spec = read_json(Path(args.spec))
    result = validate_policy(spec)
    human = format_human("策略声明校验", [("rules", result.get("rules"))])
    return Outcome(result=result, human=human)


def cmd_layout_validate(args) -> Outcome:
    from pathlib import Path

    from ..io_utils import read_json
    from ..layout_spec import validate_layout

    result = validate_layout(read_json(Path(args.spec)))
    return Outcome(result=result, human=format_human("布局声明校验", [("ok", result.get("ok"))]))


def cmd_eval_validate(args) -> Outcome:
    from pathlib import Path

    from ..eval_spec import validate_eval
    from ..io_utils import read_json

    result = validate_eval(read_json(Path(args.spec)))
    return Outcome(result=result, human=format_human("评估集校验", [("tasks", result.get("tasks"))]))


AUDIT_PREFIXES = ("audit-", "evidence-", "claim-", "trust-root-", "contract-", "ccos-")


def cmd_audit_ops(args) -> Outcome:
    rows = [o for o in _ops().get("ops", []) if any(o.get("name", "").startswith(p) for p in AUDIT_PREFIXES)]
    result = {"schema": "nf-dev-audit/1", "count": len(rows), "ops": [o.get("name") for o in rows]}
    return Outcome(result=result, human=format_human("Audit Console", [("count", len(rows))]))


def cmd_audit_run(args) -> Outcome:
    if not any(args.op.startswith(p) for p in AUDIT_PREFIXES):
        raise AppError("NF-E-003", message=f"不是审计 op：{args.op}", fix="用 dev audit list 查看")
    return cmd_run(args)


def cmd_schema_list(args) -> Outcome:
    from ..schemas import schema_names

    names = list(schema_names())
    return Outcome(result={"schema": "nf-dev-schemas/1", "count": len(names), "names": names},
                   human=format_human("Schema 列表", [("count", len(names))]))


def cmd_schema_show(args) -> Outcome:
    from ..schemas import load_schema

    doc = load_schema(args.name)
    return Outcome(result=doc, human=format_human("Schema", [("name", args.name)]))


def cmd_tool_run(args) -> Outcome:
    import json as _json
    from pathlib import Path

    from ..io_utils import read_json
    from ..tool_spec import validate_tool_spec

    spec = read_json(Path(args.spec))
    validate_tool_spec(spec)
    if spec.get("risk") not in ("R0", "R1") and not args.approve:
        raise AppError("NF-E-003", message=f"工具 {spec.get('id')} 风险 {spec.get('risk')}，需要 --approve", fix="确认后加 --approve")
    try:
        req = _json.loads(args.input or "{}")
    except _json.JSONDecodeError as exc:
        raise AppError("NF-E-003", message=f"--input 不是合法 JSON: {exc}", fix="给 JSON object") from exc
    if not isinstance(req, dict):
        raise AppError("NF-E-003", message="--input 必须是 JSON object", fix="按 op 字段给 object")
    rows = []
    for op in spec.get("ops") or []:
        rows.append({"op": op, "result": core.call_ok(op, req)})
    result = {"schema": "nf-tool-run/1", "tool": spec.get("id"), "ok": True, "steps": rows}
    human = format_human("工具执行完成", [("tool", spec.get("id")), ("ops", len(rows))])
    return Outcome(result=result, human=human)
