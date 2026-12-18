"""V7-13 条件路由 CLI：nf conditional-route save|list|show|validate|evaluate|test|verify。

引擎全在 app/cli/nf_app/conditional_route.py（纯 Python；不新增 Rust op / MCP / Studio）。
save 必须 --confirm 且通过校验（失败按首个 code 拒绝并零写，零目录/零文件）；同 id 同内容幂等 already。
list/show/validate/evaluate/test/verify 只读零写；evaluate 无命中且无 default → NF-CR-008 明确失败（result 带 trace）；
test 任一试跑用例不符 → NF-CR-009 明确失败（result 带逐例报告）。路由只决定目标，不执行分支。
"""
from __future__ import annotations

import os
from pathlib import Path

from .. import conditional_route as cr
from ..canonical import JsonParseError, loads_strict
from ..errors import AppError
from ..io_utils import read_json
from .common import Outcome


def _root(args) -> Path:
    explicit = getattr(args, "root", None)
    if explicit:
        return Path(explicit).expanduser().resolve()
    env = (os.environ.get("NFSTUDIO_HOME") or "").strip()
    if env:
        return Path(env).expanduser().resolve()
    local = (os.environ.get("LOCALAPPDATA") or "").strip()
    if local:
        return (Path(local) / "NFStudio").resolve()
    xdg = (os.environ.get("XDG_DATA_HOME") or "").strip()
    if xdg:
        return (Path(xdg) / "nfstudio").resolve()
    return (Path.home() / ".local" / "share" / "nfstudio").resolve()


def _json_arg(raw, flag: str, code: str = "NF-CR-006"):
    """解析 --facts-json/--cases 等：内联 JSON、@文件 或文件路径；失败 code。"""
    if raw is None:
        raise AppError(code, message=f"缺 --{flag}；未写任何文件", fix=f"给 --{flag} <JSON 或 @file.json>", path="$")
    text = str(raw).strip()
    if not text:
        raise AppError(code, message=f"--{flag} 为空；未写任何文件",
                       fix=f"给 --{flag} <JSON 或 @file.json>", path="$")
    source = text
    if text.startswith("@"):
        p = Path(text[1:])
        if not p.is_file():
            raise AppError(code, message=f"--{flag} 的 @文件不存在: {p}；未写任何文件",
                           fix=f"检查 --{flag} @file.json 路径", path="$")
        try:
            data = p.read_bytes()
        except OSError as exc:
            raise AppError(code, message=f"--{flag} 的 @文件不可读: {p}: {exc}；未写任何文件", fix="检查文件权限", path="$") from exc
        source = str(p)
    elif text.startswith("{") or text.startswith("["):
        data = text.encode("utf-8")
    else:
        p = Path(text)
        try:
            is_file = len(text) <= 240 and p.is_file()
        except OSError:
            is_file = False
        if is_file:
            try:
                data = p.read_bytes()
            except OSError as exc:
                raise AppError(code, message=f"--{flag} 文件不可读: {p}: {exc}；未写任何文件", fix="检查文件权限", path="$") from exc
            source = str(p)
        else:
            data = text.encode("utf-8")
    try:
        return loads_strict(data)
    except JsonParseError as exc:
        raise AppError(code, message=f"--{flag} 不是合法 JSON（或含浮点/重复键）: {source}: {exc}；未写任何文件",
                       fix=f"传 JSON（如 --{flag} @file.json），确保无浮点/重复键", path="$") from exc


def _save_doc(args):
    ref = getattr(args, "ref", None)
    fp = getattr(args, "file", None)
    if bool(ref) == bool(fp):
        raise AppError("NF-CR-006", message="save 需要且只能给一个 route JSON 路径（位置参数或 --file）；未写任何文件",
                       fix="用 nf conditional-route save <route.json> --confirm", path="$")
    p = Path(str(fp or ref))
    if not p.is_file():
        raise AppError("NF-CR-005", message=f"route 文件不存在: {p}；未写任何文件",
                       fix="检查路径后重试；先 nf conditional-route validate --file <route.json> 预检", path="$")
    try:
        return read_json(p)
    except Exception as exc:  # noqa: BLE001
        raise AppError("NF-CR-001", message=f"route 文件不是合法 JSON: {p}: {exc}；未写任何文件",
                       fix="按 app/schema/conditional-route/nf-conditional-route.schema.json 修复 JSON 语法", path="$") from exc


def _issues_text(issues: list[dict]) -> list[str]:
    return [f"  [{i['code']}] {i['path']} · {i['reason']} · fix: {i['fix']}" for i in issues]


def _trace_text(trace: list[dict]) -> list[str]:
    lines: list[str] = []
    for t in trace:
        mark = "MATCH" if t["matched"] else "no"
        lines.append(f"  [{mark}] rule {t['rule_id']} (order={t['rule_order']}) · {t['reason']}")
        for c in t.get("condition_results") or []:
            cm = "✓" if c["matched"] else "✗"
            lines.append(f"      {cm} {c['path']} · {c['reason']}")
    return lines


def cmd_save(args) -> Outcome:
    root = _root(args)
    doc = _save_doc(args)
    res = cr.save_route(root, doc, confirm=bool(getattr(args, "confirm", False)))
    human = "\n".join([
        f"条件路由 {res['route_id']} v{res['version']} {res['status']} · rules={res['rules_count']} · digest={res['route_digest']}",
        f"path: {res['path']}",
        "只写 conditional-routes/<id>.json；未修改 recipe store、未执行任何分支",
    ])
    return Outcome(result=res, human=human)


def cmd_list(args) -> Outcome:
    res = cr.list_routes(_root(args))
    lines = [f"条件路由 {res['count']} 个 · list_digest={res['list_digest']}"]
    for e in res["routes"]:
        lines.append(f"  {e['id']} v{e.get('version')} · {e.get('name')} · rules={e['rules_count']} · valid={e['valid']} · issues={e['issue_count']} · digest={e.get('route_digest')}")
    return Outcome(result=res, human="\n".join(lines))


def cmd_show(args) -> Outcome:
    res = cr.show_route(_root(args), getattr(args, "ref", None), getattr(args, "file", None))
    r = res["route"]
    lines = [
        f"条件路由 {r['id']} v{r['version']} · {r['name']} · valid={res['valid']}",
        f"route_digest={r['route_digest']} · recomputed={res['recomputed_digest']} · source={res['source']['path']}",
    ]
    for i, rule in enumerate(r["rules"]):
        lines.append(f"  rule#{i} {rule['id']} order={rule['order']} · choose: {cr._choose_label(rule['choose'])}")
    d = r.get("default")
    lines.append(f"  default: {cr._choose_label(d) if d else 'null（无兜底）'}")
    lines.extend(_issues_text(res.get("issues") or []))
    return Outcome(result=res, human="\n".join(lines))


def cmd_validate(args) -> Outcome:
    root = _root(args)
    doc, source = cr.load_target(root, getattr(args, "ref", None), getattr(args, "file", None))
    res = cr.build_validation(doc, root)
    lines = [f"条件路由校验 {res.get('route_id')} · valid={res['valid']} · issues={len(res['issues'])} · source={source['path']}"]
    lines.extend(_issues_text(res["issues"]))
    if not res["valid"]:
        first = res["issues"][0]
        raise AppError(first["code"], message=f"条件路由校验失败：{first['reason']}（共 {len(res['issues'])} 条）",
                       fix=first["fix"], path=first["path"], result=res)
    return Outcome(result=res, human="\n".join(lines), exit=0)


def cmd_evaluate(args) -> Outcome:
    root = _root(args)
    facts_json = getattr(args, "facts_json", None)
    facts_file = getattr(args, "facts_file", None)
    if bool(facts_json) == bool(facts_file):
        raise AppError("NF-CR-006", message="evaluate 需要且只能给一个 --facts-json 或 --facts-file",
                       fix='用 --facts-json \'{"language":"en","length":800}\' 或 --facts-file facts.json', path="$")
    if facts_file:
        p = Path(str(facts_file))
        if not p.is_file():
            raise AppError("NF-CR-004", message=f"facts 文件不存在: {facts_file}", fix="检查 --facts-file 路径", path="$")
        try:
            facts = read_json(p)
        except Exception as exc:  # noqa: BLE001
            raise AppError("NF-CR-004", message=f"facts 文件不是合法 JSON: {facts_file}: {exc}",
                           fix="facts 用合法 JSON 对象（整数/字符串/布尔；无浮点）", path="$") from exc
    else:
        facts = _json_arg(facts_json, "facts-json", "NF-CR-006")
    res = cr.evaluate_route(root, ref=getattr(args, "ref", None), file_path=getattr(args, "file", None), facts=facts)
    chosen = res["chosen"]
    lines = [
        f"条件路由求值 {res['route_id']} · status={res['status']} · matched={res['matched']} · default_used={res['default_used']} · no_match={res['no_match']}",
        f"选中: {cr._choose_label(chosen) if chosen else 'null'} · matched_rule_id={res['matched_rule_id']}",
        f"reason: {res['reason']}",
        f"facts_digest={res['facts_digest']} · route_digest={res['route_digest']} · decision_digest={res['decision_digest']}",
        f"求值 {res['rules_evaluated']}/{res['rules_total']} 条规则 · 未求值: {', '.join(res['not_evaluated_rule_ids']) or '无'}",
    ]
    lines.extend(_trace_text(res["trace"]))
    lines.append("只读求值：只决定目标，不执行 recipe/分支")
    return Outcome(result=res, human="\n".join(lines))


def cmd_test(args) -> Outcome:
    root = _root(args)
    cases_raw = getattr(args, "cases", None)
    cases = _json_arg(cases_raw, "cases", "NF-CR-006")
    res = cr.test_route(root, cases, ref=getattr(args, "ref", None), file_path=getattr(args, "file", None))
    lines = [
        f"条件路由试跑 {res['route_id']} · total={res['total']} · passed={res['passed']} · failed={res['failed']} · all_passed={res['all_passed']}",
        f"report_digest={res['report_digest']}",
    ]
    for c in res["cases"]:
        mark = "PASS" if c["passed"] else "FAIL"
        lines.append(f"  [{mark}] {c['name']} · expected={c['expected_choice']!r} · actual={c['actual_choice']} · rule={c['actual_rule_id']} · default_used={c['default_used']} · status={c['status']}")
        lines.append(f"      {c['reason']}" + (f" · mismatch={c['mismatch_path']}" if c.get("mismatch_path") else ""))
    lines.append("只读试跑：不改 route、不执行分支")
    return Outcome(result=res, human="\n".join(lines))


def cmd_verify(args) -> Outcome:
    res = cr.verify_route(_root(args), getattr(args, "ref", None), getattr(args, "file", None))
    lines = [
        f"verify 条件路由：verified={res['verified']} · {res['route_id']} · digest={res['route_digest']}",
        "checks: " + ", ".join(f"{k}={v}" for k, v in res["checks"].items())
        + f" · rules_checked={res['rules_checked']} · recipes_checked={res['recipes_checked']}",
        f"verify_digest={res['verify_digest']}",
    ]
    return Outcome(result=res, human="\n".join(lines))
