"""模块 I/O 类型面（`machine_contract.io_types`，字段级新增 · 01 §7 V1）。

NF 的 `inputs`/`outputs` 一直是**裸字符串**：能查"谁连谁"，查不了"连的是什么类型"。
本模块给机读契约加一层**可选类型面**（机制借鉴 Pipelex 的 typed concepts），
并给出**可证**的类型检查——只判可证的不匹配，不给未收窄的字段编类型。

字段形状（干净 YAML，自带行解析器，不引第三方）：

```yaml
machine_contract:
  io_types:
    outputs:
      tick: number          # token → 类型
    inputs:
      M00: state            # 依赖模块 → 期望产物类型
```

词表：`string|integer|number|boolean|array|object|event|state|untyped`。
`untyped` 是**合法值**（显式标注「尚未收窄」），与 `protocol/event_registry.json`
的既有措辞一致；**不得**为省事编造具体类型。

retro-fit 取值规则（确定性、有据可依，非人工猜测）：
1. `outputs[token]` = `event_registry.json` 里同名事件字段的类型（**证据来源**）；
   未命中 → `untyped`。
2. `inputs[M00]` = `state`（数据槽基座）；其余依赖 → `untyped`。
3. 无机读契约（L0）的模块**无法承载**本字段——计入覆盖缺口，不假装已标。
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from core import atomic_write, json_doc

KINDS = ("string", "integer", "number", "boolean", "array", "object",
         "event", "state", "untyped")
EVENT_REGISTRY = "protocol/event_registry.json"
_IO_RE = re.compile(r"^(\s*)io_types:\s*$")
_SUB_RE = re.compile(r"^(\s*)(outputs|inputs):\s*(\{\})?\s*$")
#: 键**允许冒号**（跨包依赖键写作 `AI保险:M01`）——旧模式 `[^:\s]+` 会把这类键整条读不出来，
#: 于是「写出去的键读不回来」（YAML 读者认、本行式读者不认，两个 reader 不同源；2026-10-02）。
#: 非贪婪键 + 锚定行尾：`AI保险:M01: untyped` 会正确地切成 键=`AI保险:M01` / 值=`untyped`。
_PAIR_RE = re.compile(r"^(\s*)(\S+?):\s*(\S+)\s*$")


def event_field_table(root: str = ".") -> dict[str, dict[str, str]]:
    """事件 ID → {字段: 类型}（含显式 untyped；坏件/缺失 ⇒ {}）。"""
    p = Path(root) / EVENT_REGISTRY
    if not p.is_file():
        return {}
    try:
        data = json_doc.load(p, None, what=EVENT_REGISTRY)
    except ValueError:  # 事件注册表坏件 ⇒ 字段面留空（保守：不凭空造字段）
        return {}
    out: dict[str, dict[str, str]] = {}
    for ev, body in (data.get("events") or {}).items():
        fields: dict[str, str] = {}
        for field, spec in ((body or {}).get("fields") or {}).items():
            kind = spec.get("type") if isinstance(spec, dict) else None
            fields[str(field)] = kind if kind in KINDS else "untyped"
        out[str(ev)] = fields
    return out


def event_field_types(root: str = ".") -> dict[str, str]:
    """裸字段 → 类型（跨事件首个声明；仅作旧自动派生值的识别，不作新推导证据）。"""
    out: dict[str, str] = {}
    for fields in event_field_table(root).values():
        for field, kind in fields.items():
            if kind in KINDS:
                out.setdefault(field, kind)
    return out


def _resolve_output(token: str, publish: list[str],
                    event_fields: dict[str, dict[str, str]]) -> tuple[str, str, list[str], str]:
    """→ (value, status, evidence_events, reason)。

    status：derived（唯一已知类型）| untyped（无证据/显式 untyped）|
    ambiguous（已知与 untyped 并存）| conflict（多个已知类型 = 已证矛盾）。
    """
    known: dict[str, list[str]] = {}
    untyped_refs: list[str] = []
    for ev in publish:
        fields = event_fields.get(ev)
        if not fields or token not in fields:
            continue
        kind = fields[token]
        if kind == "untyped":
            untyped_refs.append(ev)
        elif kind in KINDS:
            known.setdefault(kind, []).append(ev)
    if len(known) > 1:
        evs = sorted({e for refs in known.values() for e in refs})
        return "untyped", "conflict", evs, "publish 事件间字段类型互相矛盾"
    if known and untyped_refs:
        evs = sorted({e for refs in known.values() for e in refs} | set(untyped_refs))
        return "untyped", "ambiguous", evs, "同一字段既有已知类型又有 untyped 声明"
    if known:
        kind, refs = next(iter(known.items()))
        return kind, "derived", sorted(refs), ""
    if untyped_refs:
        return "untyped", "untyped", sorted(untyped_refs), "publish 事件显式标注 untyped"
    if not publish:
        return "untyped", "untyped", [], "无 publish 事件（无证据）"
    return "untyped", "untyped", [], "publish 事件未声明该字段"


def derive_detail(outputs: list[str], inputs: list[str],
                  ev_types: dict[str, str] | None = None, *,
                  event_fields: dict[str, dict[str, str]] | None = None,
                  publish: list[str] | None = None,
                  ) -> tuple[dict[str, dict[str, str]], dict[str, Any]]:
    """确定性推导 + 逐字段证据/状态。

    - 给出 event_fields+publish：outputs 只按该模块 **publish 事件**的字段证据解析；
      唯一已知类型才推导；已知与 untyped 并存记 ambiguous；多个已知类型记 conflict。
    - 未给出（旧调用方/旧自动值识别）：沿用「裸字段跨事件首个声明」的旧规则。
    """
    ev = ev_types or {}
    pubs = [str(e) for e in (publish or [])]
    outs: dict[str, str] = {}
    ins: dict[str, str] = {}
    detail: dict[str, Any] = {"outputs": {}, "inputs": {}}
    for t in outputs:
        tok = str(t)
        if event_fields is None:
            kind = ev.get(tok, "untyped")
            kind = kind if kind in KINDS else "untyped"
            outs[tok] = kind
            detail["outputs"][tok] = {"value": kind,
                                      "status": "derived" if kind != "untyped" else "untyped",
                                      "evidence": [],
                                      "reason": "" if kind != "untyped" else "事件注册表无同名证据"}
            continue
        value, status, evidence, reason = _resolve_output(tok, pubs, event_fields)
        outs[tok] = value
        detail["outputs"][tok] = {"value": value, "status": status,
                                  "evidence": evidence, "reason": reason}
    for m in inputs:
        key = str(m)
        val = "state" if key in ("M00", "通用:M00") else "untyped"
        ins[key] = val
        detail["inputs"][key] = {"value": val,
                                 "status": "derived" if val == "state" else "untyped",
                                 "evidence": [],
                                 "reason": "" if val == "state" else "基座仅 M00/通用:M00 为 state"}
    return {"outputs": outs, "inputs": ins}, detail


def derive(outputs: list[str], inputs: list[str],
           ev_types: dict[str, str] | None = None, *,
           event_fields: dict[str, dict[str, str]] | None = None,
           publish: list[str] | None = None) -> dict[str, dict[str, str]]:
    """按上文规则确定性推导 io_types（未命中一律 `untyped`，不编造）。"""
    io, _detail = derive_detail(outputs, inputs, ev_types,
                                event_fields=event_fields, publish=publish)
    return io


def derive_for(outputs: list[str], inputs: list[str], publish: list[str],
               root: str = ".") -> dict[str, dict[str, str]]:
    """按模块 publish 事件作用域证据推导（模块契约测试/工具的共用入口）。"""
    return derive(outputs, inputs, None, event_fields=event_field_table(root),
                  publish=[str(x) for x in (publish or [])])


def publish_of(text: str) -> list[str]:
    """从模块文档 machine_contract 取 events.publish（证据作用域真源）。"""
    from core import conformance_scan as csc

    parsed = csc._fence_yaml(text, "machine_contract")
    mc = parsed.get("machine_contract") if isinstance(parsed, dict) else None
    if not isinstance(mc, dict):
        return []
    return [str(x) for x in ((mc.get("events") or {}).get("publish") or [])]


_MC_LINE_RE = re.compile(r"^machine_contract:\s*$")


def _mc_fence(lines: list[str]) -> tuple[int | None, int | None]:
    """唯一含顶层 machine_contract 的 ```yaml 围栏（open, close 行下标）；无则 (None, None)。"""
    open_idx = None
    for i, ln in enumerate(lines):
        s = ln.lstrip("\ufeff").strip()
        if open_idx is None:
            if s == "```yaml":
                open_idx = i
            continue
        if s.startswith("```"):
            if any(_MC_LINE_RE.match(b.lstrip("\ufeff")) for b in lines[open_idx + 1:i]):
                return open_idx, i
            open_idx = None
    return None, None


def _io_header(lines: list[str], start: int = 0,
               end: int | None = None) -> tuple[int | None, int]:
    end = len(lines) if end is None else end
    for i in range(start, end):
        m = _IO_RE.match(lines[i])
        if m:
            return i, len(m.group(1))
    return None, 0


def _io_rows(lines: list[str], start: int, base: int, end: int | None = None,
             dups: list[tuple[str, str]] | None = None) -> dict[str, dict[str, str]]:
    out: dict[str, dict[str, str]] = {"outputs": {}, "inputs": {}}
    sub = None
    limit = len(lines) if end is None else end
    for ln in lines[start + 1:limit]:
        if not ln.strip():
            continue
        indent = len(ln) - len(ln.lstrip())
        if indent <= base:
            break
        sm = _SUB_RE.match(ln)
        if sm:
            sub = sm.group(2)
            if sm.group(3):          # `outputs: {}` / `inputs: {}` —— 显式空段
                out[sub] = {}
            continue
        pm = _PAIR_RE.match(ln)
        if pm and sub in out:
            key = pm.group(2).strip().strip("'\"")
            if key in out[sub] and dups is not None:
                dups.append((sub, key))
            # 兼容旧渲染留下的加引号键（`'AI保险:M01': untyped`）——与 YAML 读者同口径。
            out[sub][key] = pm.group(3)
    return out


def parse_io_types_report(text: str) -> tuple[dict[str, dict[str, str]] | None, list[str]]:
    """从 machine_contract 围栏读 io_types → (io 或 None, 结构问题列表)。"""
    lines = text.splitlines()
    fence_open, fence_close = _mc_fence(lines)
    if fence_open is None or fence_close is None:
        return None, []
    start, base = _io_header(lines, fence_open + 1, fence_close)
    if start is None:
        return None, []
    dups: list[tuple[str, str]] = []
    io = _io_rows(lines, start, base, fence_close, dups)
    issues = [f"io_types.{sec}.{key} 重复键" for sec, key in dups]
    return io, issues


def parse_io_types(text: str) -> dict[str, dict[str, str]] | None:
    """从 machine_contract 围栏里读 io_types（行式解析；无则 None）。"""
    return parse_io_types_report(text)[0]


def render_io_types(io: dict[str, dict[str, str]], indent: str = "  ") -> str:
    body = [f"{indent}io_types:"]
    for sec in ("outputs", "inputs"):
        pairs = io.get(sec, {})
        if not pairs:
            body.append(f"{indent}  {sec}: {{}}")   # 空段写 {} —— 避免解析成 None
            continue
        body.append(f"{indent}  {sec}:")
        for k, v in io.get(sec, {}).items():
            body.append(f"{indent}    {k}: {v}")
    return "\n".join(body)


def _io_block_end(lines: list[str], io_start: int) -> int:
    m = _IO_RE.match(lines[io_start])
    base = len(m.group(1)) if m else 0
    end = io_start + 1
    while end < len(lines):
        ln = lines[end]
        if ln.strip() and (len(ln) - len(ln.lstrip())) <= base:
            break
        end += 1
    return end


def _mc_block_end(lines: list[str], fence_open: int, fence_close: int) -> int:
    mc_idx = next((i for i in range(fence_open + 1, fence_close)
                   if _MC_LINE_RE.match(lines[i].lstrip("\ufeff"))), None)
    if mc_idx is None:
        return fence_close
    end = mc_idx + 1
    while end < fence_close:
        ln = lines[end]
        if ln.strip() and (len(ln) - len(ln.lstrip())) == 0:
            break
        end += 1
    while end - 1 > mc_idx and not lines[end - 1].strip():
        end -= 1
    return end


def inject(text: str, io: dict[str, dict[str, str]]) -> str:
    """写进 machine_contract 围栏（幂等；保留 BOM/CRLF/尾换行与其它围栏/正文）。"""
    bom = "\ufeff" if text.startswith("\ufeff") else ""
    body = text[1:] if bom else text
    eol = "\r\n" if "\r\n" in body else "\n"
    trailing = body.endswith("\n") or body.endswith("\r")
    lines = body.splitlines()
    fence_open, fence_close = _mc_fence(lines)
    if fence_open is None or fence_close is None:
        return text
    io_start, _base = _io_header(lines, fence_open + 1, fence_close)
    rendered = render_io_types(io).splitlines()
    if io_start is not None:
        end = min(_io_block_end(lines, io_start), fence_close)
        lines[io_start:end] = rendered
    else:
        pos = _mc_block_end(lines, fence_open, fence_close)
        lines[pos:pos] = rendered
    out = eol.join(lines) + (eol if trailing else "")
    return bom + out


def _modules(root: str = ".") -> list[tuple[str, str, dict[str, Any], Any]]:
    from core import conformance_scan as csc

    rows = []
    for doc in csc._module_docs(root):
        text = Path(doc).read_text(encoding="utf-8")
        parsed = csc._fence_yaml(text, "machine_contract")
        mc = parsed.get("machine_contract") if isinstance(parsed, dict) else None
        rows.append((Path(doc).relative_to(root).as_posix(), text, mc or {}, doc))
    return rows


def apply(root: str = ".", write: bool = False) -> list[dict[str, Any]]:
    """给全部**有机读契约**的模块补 io_types（幂等）→ 变更与来源清单。

    迁移口径（无 provenance sidecar 的确定性判据）：
    - 已有值 == 新证据派生值 → 保持（derived/untyped）。
    - 已有值 == 旧「裸字段跨事件首个声明」派生值 → 旧自动值，迁移到新证据派生值。
    - 已有值 == untyped 且新证据可派生 → 填空（derived）。
    - 其余不同值 → 视为显式/人工类型，保留不覆盖（explicit，并给 warning）。
    """
    ev = event_field_types(root)
    table = event_field_table(root)
    out = []
    for rel, text, mc, doc in _modules(root):
        if not mc or not mc.get("id"):
            continue
        outputs = [str(x) for x in (mc.get("outputs") or [])]
        inputs = [str(x) for x in (mc.get("inputs") or [])]
        publish = [str(x) for x in ((mc.get("events") or {}).get("publish") or [])]
        new, detail = derive_detail(outputs, inputs, ev, event_fields=table, publish=publish)
        legacy = derive(outputs, inputs, ev)
        existing = parse_io_types(text)
        final: dict[str, dict[str, str]] = {"outputs": {}, "inputs": {}}
        warnings: list[str] = []
        conflicts: list[str] = []
        existing_inputs = (existing or {}).get("inputs") or {}
        token_bases = {k.split("#", 1)[0] for k in existing_inputs if "#" in k}
        for sec in ("outputs", "inputs"):
            for key in new[sec]:
                if sec == "inputs" and key in token_bases and key in inputs:
                    continue  # 该依赖已用显式 provider#token 绑定，不再生成普通派生项
                nv = new[sec][key]
                lv = legacy[sec].get(key, "untyped")
                old = (existing or {}).get(sec, {}).get(key)
                d = detail[sec][key]
                if existing is None or old is None or old == nv:
                    val, src = nv, ("derived" if nv != "untyped" else "untyped")
                elif old == lv:
                    val, src = nv, "migrated"
                elif old == "untyped":
                    val, src = nv, ("derived" if nv != "untyped" else "untyped")
                else:
                    val, src = old, "explicit"
                final[sec][key] = val
                d["source"] = src
                d["existing"] = old
                if src == "explicit" and val != nv:
                    warnings.append(
                        "{} io_types.{}.{} 保留显式类型 {}（证据派生建议 {}）".format(
                            str(mc.get("id")), sec, key, val, nv))
        for key, val in existing_inputs.items():
            if "#" not in key:
                continue
            base, token = key.split("#", 1)
            if base not in inputs or not token:
                continue
            final["inputs"][key] = val
            detail["inputs"][key] = {"value": val, "status": "explicit", "evidence": [],
                                     "reason": "显式 provider output token 绑定",
                                     "source": "explicit", "existing": val}
        for key, d in detail["outputs"].items():
            if d["status"] == "conflict":
                conflicts.append(
                    "{} outputs.{} 事件证据冲突（{}；证据 {}）".format(
                        str(mc.get("id")), key, d["reason"], ",".join(d["evidence"])))
            elif d["status"] == "ambiguous":
                warnings.append(
                    "{} outputs.{} 事件证据歧义（{}；证据 {}）→ 保持 untyped".format(
                        str(mc.get("id")), key, d["reason"], ",".join(d["evidence"])))
        new_text = inject(text, final)
        changed = new_text != text
        if changed and write:
            atomic_write.write_text(doc, new_text)      # 就地编辑源件：原子替换，防截断
        out.append({"path": rel, "id": str(mc.get("id")), "changed": changed,
                    "io_types": final, "provenance": detail,
                    "warnings": warnings, "conflicts": conflicts})
    return out


def _split_input_key(key: str) -> tuple[str, str]:
    """输入键 `provider` 或 `provider#token` → (provider, token)；无 token 返回空串。"""
    if "#" in key:
        base, token = key.split("#", 1)
        return base, token
    return key, ""


def _io_type_issues(mid: str, io: dict[str, dict[str, str]]) -> tuple[list[str], int, int]:
    issues: list[str] = []
    typed = untyped = 0
    for sec in ("outputs", "inputs"):
        for key, kind in (io.get(sec) or {}).items():
            if kind not in KINDS:
                issues.append("{} io_types.{}.{} 类型越词表：{}（{}）".format(
                    mid, sec, key, kind, "/".join(KINDS)))
            if kind == "untyped":
                untyped += 1
            else:
                typed += 1
    return issues, typed, untyped


def _io_key_issues(mid: str, mc: dict[str, Any],
                   io: dict[str, dict[str, str]]) -> list[str]:
    issues: list[str] = []
    declared = {str(x) for x in (mc.get("outputs") or [])}
    marked = set((io.get("outputs") or {}).keys())
    if declared != marked:
        issues.append(
            f"{mid} io_types.outputs 与 outputs 键集不一致"
            f"（缺 {sorted(declared - marked)} / 多 {sorted(marked - declared)}）")
    # `inputs` 侧**此前从不核对**（2026-10-02 补）：读者读不出含冒号的跨包依赖键，而这一侧
    # 没有任何对账 ⇒ 盲区不可见。口径与 outputs 侧一致（键集对齐，不判死、但可数）。
    declared_in = {str(x) for x in (mc.get("inputs") or [])}
    marked_in = set((io.get("inputs") or {}).keys())
    marked_bases = {_split_input_key(k)[0] for k in marked_in}
    if declared_in != marked_bases:
        issues.append(
            f"{mid} io_types.inputs 与 inputs 键集不一致"
            f"（缺 {sorted(declared_in - marked_bases)} / "
            f"多 {sorted(marked_bases - declared_in)}）")
    return issues


def _module_io_issues(rows: list[Any], table: dict[str, dict[str, str]]
                      ) -> tuple[list[str], list[str], dict[str, Any], list[str],
                                 int, int, int, int]:
    issues: list[str] = []
    warns: list[str] = []
    provided: dict[str, dict[str, str]] = {}
    l0: list[str] = []
    typed = untyped = typed_ev = typed_noev = 0
    for rel, text, mc, _doc in rows:
        mid = str(mc.get("id") or "")
        if not mid:
            l0.append(rel)
            continue
        io, dup_issues = parse_io_types_report(text)
        if io is None:
            warns.append(f"{mid} 未标 io_types（修复指引：nf module types --write）")
            continue
        issues += dup_issues
        sec_issues, t, u = _io_type_issues(mid, io)
        issues += sec_issues
        typed += t
        untyped += u
        issues += _io_key_issues(mid, mc, io)
        outputs = [str(x) for x in (mc.get("outputs") or [])]
        inputs = [str(x) for x in (mc.get("inputs") or [])]
        publish = [str(x) for x in ((mc.get("events") or {}).get("publish") or [])]
        _new, detail = derive_detail(outputs, inputs, None,
                                     event_fields=table, publish=publish)
        for key, d in detail["outputs"].items():
            val = (io.get("outputs") or {}).get(key)
            if d["status"] == "conflict":
                issues.append(
                    "{} outputs.{} 事件证据冲突（{}；证据 {}）"
                    "（修复指引：对齐事件登记或改输出声明）".format(
                        mid, key, d["reason"], ",".join(d["evidence"])))
                continue
            if d["status"] == "ambiguous":
                warns.append("{} outputs.{} 事件证据歧义（{}）".format(mid, key, d["reason"]))
            if val and val != "untyped":
                if d["status"] == "derived" and val == d["value"]:
                    typed_ev += 1
                else:
                    typed_noev += 1
                    warns.append(
                        "{} outputs.{} 类型 {} 无唯一派生证据（证据状态 {}）".format(
                            mid, key, val, d["status"]))
        provided[mid] = io.get("outputs") or {}
    return issues, warns, provided, l0, typed, untyped, typed_ev, typed_noev


def _mismatch_issues(rows: list[Any], provided: dict[str, Any]) -> list[str]:
    issues: list[str] = []
    # 可证不匹配：消费方声明期望类型，提供方有类型声明但无一匹配
    for rel, text, mc, _doc in rows:
        mid = str(mc.get("id") or "")
        io = parse_io_types(text) if mid else None
        if not io:
            continue
        for dep, want in (io.get("inputs") or {}).items():
            if want in ("untyped", "state"):
                continue
            base, token = _split_input_key(dep)
            got = provided.get(base)
            if token:
                if not got or token not in got:
                    issues.append(
                        f"消费绑定指向不存在的输出 token：{mid} 期望 {base}#{token}={want}"
                        "（修复指引：对齐提供方 outputs/io_types 或改依赖）")
                elif got[token] not in ("untyped", None) and got[token] != want:
                    issues.append(
                        f"类型不匹配：{mid} 期望 {base}#{token}={want}，"
                        f"但提供方输出类型为 {got[token]}"
                        "（修复指引：对齐 io_types 或改依赖）")
                continue
            if got and want not in set(got.values()):
                issues.append(
                    f"类型不匹配：{mid} 期望 {dep} 提供 {want}，但 {dep} "
                    f"声明输出类型为 {sorted(set(got.values()))}"
                    "（修复指引：对齐 io_types 或改依赖）")
    return issues


def scan(root: str = ".") -> tuple[list[str], list[str], dict[str, Any]]:
    """→ (issues, warns, stats)：可证不匹配/越词表/证据冲突/重复键 = FAIL；未收窄/L0 = WARN。"""
    rows = _modules(root)
    table = event_field_table(root)
    (issues, warns, provided, l0, typed, untyped,
     typed_ev, typed_noev) = _module_io_issues(rows, table)
    mismatch_issues = _mismatch_issues(rows, provided)
    issues += mismatch_issues
    stats = {"modules_with_contract": len(rows) - len(l0), "l0_modules": len(l0),
             "typed_fields": typed, "untyped_fields": untyped,
             "typed_outputs_with_evidence": typed_ev,
             "typed_outputs_without_evidence": typed_noev,
             "provable_mismatches": len(mismatch_issues)}
    if l0:
        warns.append("无机读契约（L0，无法承载 io_types）共 %d 件：%s"
                     % (len(l0), "、".join(l0[:3])))
    return issues, warns, stats


def provenance(root: str = ".") -> dict[str, Any]:
    """逐字段来源汇总：explicit / derived / migrated / untyped（按当前文档现场重算）。"""
    counts = {"derived": 0, "migrated": 0, "explicit": 0, "untyped": 0}
    fields: list[dict[str, Any]] = []
    for row in apply(root, write=False):
        detail = row.get("provenance") or {}
        for sec in ("outputs", "inputs"):
            for key, d in (detail.get(sec) or {}).items():
                src = str(d.get("source") or "untyped")
                counts[src] = counts.get(src, 0) + 1
                fields.append({"module": row.get("id"), "section": sec, "field": key,
                               "value": d.get("value"), "source": src,
                               "evidence": d.get("evidence") or [],
                               "reason": d.get("reason") or ""})
    return {"schema": "nf-io-types-provenance/1", "counts": counts, "fields": fields}


def _unmarked_fields(root: str) -> int:
    """没有 io_types 的模块，其声明 outputs+inputs 也计入分母（防删标提分）。"""
    n = 0
    for _rel, text, mc, _doc in _modules(root):
        if not str(mc.get("id") or ""):
            continue
        if parse_io_types(text) is None:
            n += len(mc.get("outputs") or []) + len(mc.get("inputs") or [])
    return n


def _invalid_type_fields(root: str) -> int:
    n = 0
    for _rel, text, mc, _doc in _modules(root):
        if not str(mc.get("id") or ""):
            continue
        io = parse_io_types(text)
        if io is None:
            continue
        for sec in ("outputs", "inputs"):
            for kind in (io.get(sec) or {}).values():
                if kind not in KINDS:
                    n += 1
    return n


def coverage(root: str = ".") -> dict[str, Any]:
    """类型面覆盖率 + 重新测量的分母/来源口径（供报告/门禁展示，不用来判死）。"""
    _i, _w, stats = scan(root)
    prov = provenance(root)
    unmarked = _unmarked_fields(root)
    invalid = _invalid_type_fields(root)
    total = stats["typed_fields"] + stats["untyped_fields"] + unmarked
    typed_out = stats["typed_outputs_with_evidence"] + stats["typed_outputs_without_evidence"]
    stats.update({
        "declared_fields": total,
        "unmarked_fields": unmarked,
        "invalid_type_fields": invalid,
        "explicit_fields": prov["counts"].get("explicit", 0),
        "derived_fields": prov["counts"].get("derived", 0),
        "migrated_fields": prov["counts"].get("migrated", 0),
        "coverage": round(100.0 * stats["typed_fields"] / total, 1) if total else 0.0,
        "evidence_coverage": round(100.0 * stats["typed_outputs_with_evidence"] / typed_out, 1)
        if typed_out else 0.0,
    })
    return stats
