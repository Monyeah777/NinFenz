"""MCP ops 的公共运行时助手：仓库/JSON 读取、能力注册表、核心二进制与 cap-check、参数准入。

从 desktop/src/core/mcp_ops.py 拆出的内聚子层；mcp_ops 重导出这些名字并保留其工具面装配，
行为、异常文案与错误码不变。
"""
from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path
from typing import Any, Dict, List

from core import trust_boundary
from core._mcp._uris import _sources_of, _texts_of, _trust_note
from core.mcp_ops_defs import OPS_TOOL_DEFS

FREE_TEXT_FIELDS = frozenset({("nf_assemble_plan", "requirement"),
                              ("nf_assemble_build", "requirement")})
MAX_FREE_TEXT = 500
#: 样张 markdown 文本（V6-06）：允许换行，长度上限单独放宽。
LARGE_TEXT_FIELDS = frozenset({("nf_order", "sample")})
#: V6-10 只读复现包校验的目录参数：可为绝对路径（只读 core walker；不写盘、不执行包内命令）。
#: 仅此一个字段豁免相对路径词法，其余参数仍由 trust_boundary 兜底。
READONLY_PATH_FIELDS = frozenset({("nf_repro_verify", "dir")})
MAX_SAMPLE_CHARS = 300000
#: `nf_op` 的 payload 是结构化对象（上游 core op 的请求），单独一档校验。
STRUCTURED_FIELDS = frozenset({("nf_op", "payload"), ("nf_order", "plan"), ("nf_order", "inventory"),
                                ("nf_order", "spec"), ("nf_order", "length"),
                                ("nf_order_from_proposal", "proposal"), ("nf_order_from_proposal", "spec"),
                                ("nf_recipe_card", "recipe"), ("nf_recipe_card", "spec"),
                                ("nf_recipe_card", "graph"), ("nf_recipe_card", "example"),
                                ("nf_recipe_card", "owner"), ("nf_param_table", "recipe")})
STRUCTURED_LIST_FIELDS = frozenset({("nf_recipe_card", "runs"), ("nf_recipe_card", "example_results"),
                                       ("nf_order", "candidates")})
MAX_OP_PAYLOAD = 262144


def _repo_root() -> Path:
    """仓库根 = 本文件（desktop/src/core/）向上三级。"""
    return Path(__file__).resolve().parents[3]


def _read_json(path: Path) -> Dict[str, Any]:
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):  # 清单/计划件缺件或坏件 ⇒ 按缺失计（调用方报错）
        return {}
    return doc if isinstance(doc, dict) else {}


def _cli_version(root: Path) -> str:
    try:
        head = (root / "scripts" / "nf.py").read_text(encoding="utf-8")
    except OSError:
        return ""
    for line in head.splitlines():
        if line.startswith("NF_CLI_VERSION"):
            return line.split("=", 1)[1].strip().strip('"').strip("'")
    return ""


def _git_state(root: Path) -> Dict[str, Any]:
    """HEAD + 工作区未提交文件数（读不到就如实报空，不编造绿）。"""
    out: Dict[str, Any] = {"head": "", "dirty_files": None}
    for key, argv in (("head", ["rev-parse", "--short", "HEAD"]),
                      ("dirty", ["status", "--porcelain", "-uno"])):
        try:
            proc = subprocess.run(["git", "-C", str(root)] + argv, capture_output=True,
                                  text=True, timeout=10, check=False)
        except (OSError, subprocess.SubprocessError):  # git 不可用/超时 ⇒ 该路径取不到（按空处理）
            continue
        if proc.returncode != 0:
            continue
        if key == "head":
            out["head"] = (proc.stdout or "").strip()
        else:
            out["dirty_files"] = len([ln for ln in (proc.stdout or "").splitlines() if ln])
    return out


def _manifest_ops(root: Path) -> Dict[str, str]:
    """`app/nf-tools.json` 的 op → side_effect（W1 生成物，单一真源）。"""
    doc = _read_json(root / "app" / "nf-tools.json")
    out: Dict[str, str] = {}
    for item in doc.get("ops") or []:
        if isinstance(item, dict) and isinstance(item.get("name"), str):
            out[item["name"]] = str(item.get("side_effect") or "unknown")
    return out


def _capability_entry(name: str) -> Dict[str, Any] | None:
    reg = _read_json(_repo_root() / "app" / "capability-registry.json")
    for entry in reg.get("entries") or []:
        if isinstance(entry, dict) and entry.get("name") == name:
            return entry
    return None


def _capability_side_effects() -> Dict[str, str]:
    """registry 里生成 MCP 工具的写能力 → ingress 的副作用表（启动时并入 Ops 面）。"""
    reg = _read_json(_repo_root() / "app" / "capability-registry.json")
    out: Dict[str, str] = {}
    for e in reg.get("entries") or []:
        if not isinstance(e, dict) or not e.get("name"):
            continue
        surf = e.get("surfaces") or {}
        mcp = surf.get("mcp")
        if isinstance(mcp, dict) and mcp.get("tool") == e.get("name") and e.get("side_effect") != "none":
            out[str(e["name"])] = str(e.get("side_effect") or "fs_write")
    return out


def _validate_capability_args(name: str, args: Dict[str, Any]) -> None:
    """执行前按 registry input_schema 校验（与 CLI dev run 共用同一实现）。"""
    app_cli = str(_repo_root() / "app" / "cli")
    import sys as _sys
    if app_cli not in _sys.path:
        _sys.path.insert(0, app_cli)
    try:
        from nf_app.capability_contract import (  # noqa: PLC0415
            format_issues,
            load_registry,
            validate_request,
        )
    except ImportError as exc:
        raise ValueError("nf_app 控制面不可用：%s（修复指引：确认 app/cli 在场并可用）" % exc)
    issues = validate_request(load_registry(), name, args)
    if issues:
        raise ValueError((format_issues(name, issues, source="input_schema")) + _RAISE_GUIDE)


def _core_binary(root: Path) -> Path | None:
    """核心二进制：`NF_APP_CORE` 优先，其次 target/{release,debug}。"""
    import os

    declared = os.environ.get("NF_APP_CORE")
    names = ("nf-app-core.exe", "nf-app-core")
    if declared:
        cand = Path(declared)
        if cand.is_file():
            return cand
        return None
    for profile in ("release", "debug"):
        for name in names:
            cand = root / "app" / "core" / "target" / profile / name
            if cand.is_file():
                return cand
    return None


def _run_core(binary: Path, op: str, payload: Dict[str, Any]) -> Dict[str, Any]:
    raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    try:
        proc = subprocess.run([str(binary), op, "--in", "-"], input=raw,
                              capture_output=True, timeout=120, check=False)
    except subprocess.TimeoutExpired as exc:
        raise ValueError("core op %s 超时（120s）（修复指引：缩小 payload 或换只读子集）"
                         % op) from exc
    out = (proc.stdout or b"").decode("utf-8", errors="replace").strip()
    if not out:
        raise ValueError("core op %s 无输出（exit=%d；stderr=%s）（修复指引：确认核心二进制与 "
                         "op 版本匹配）" % (op, proc.returncode,
                                          (proc.stderr or b"")[:200].decode("utf-8", "replace")))
    try:
        env = json.loads(out)
    except ValueError as exc:
        raise ValueError("core op %s 输出不是单行 JSON（修复指引：检查核心实现）" % op) from exc
    if not isinstance(env, dict) or "ok" not in env:
        raise ValueError(("core op %s 输出不是 nf-app-core 信封" % op) + _RAISE_GUIDE)
    return env


def _tool_verify(args: Dict[str, Any]) -> Dict[str, Any]:
    from core import gate_engine as ge
    from core import repo_trust

    root = _repo_root()
    trusted, why = repo_trust.trust_status(str(root))
    if not trusted:
        raise ValueError("门禁拒绝执行：仓库不可信（%s）（修复指引：门禁只在本仓安装根内跑；"
                         "外来仓库需显式 --trust-repo）" % why)
    ge.build_registry()
    raw_only = str(args.get("only") or "").strip()
    pending = sorted(int(n) for n in ge.PENDING)
    nums: List[int] = []
    if raw_only:
        try:
            nums = sorted({int(x) for x in raw_only.split(",") if x.strip()})
        except ValueError as exc:
            raise ValueError("only 须为逗号分隔的 check 号（如 \"1,3,23\"）（修复指引：%s）"
                             % exc) from exc
        unknown = sorted(set(nums) - set(ge.REGISTRY))
        if unknown:
            raise ValueError("未知 check 号：%s（修复指引：nf_verify 不带 only 会列出全部已迁入"
                             " check；本仓 check1–check57）" % unknown)
    else:
        nums = sorted(ge.REGISTRY)
    verdicts = ge.run_checks(root, nums, use_cache=bool(args.get("use_cache", False)))
    rows = []
    for n, v in zip(nums, verdicts):
        rows.append({"check": n, "name": v.name, "status": v.status,
                     "seconds": round(float(getattr(v, "seconds", 0.0) or 0.0), 3),
                     "note": v.note})
    fails = [r["check"] for r in rows if r["status"] == "FAIL"]
    warns = [r["check"] for r in rows if r["status"] == "WARN"]
    return {"ok": not fails, "ran": len(rows), "fail": len(fails), "warn": len(warns),
            "failed_checks": fails, "warned_checks": warns, "pending": pending,
            "complete": not pending, "gate_of_record": "bash verify.sh", "checks": rows}


def _tool_assemble_plan(args: Dict[str, Any]) -> Dict[str, Any]:
    from core import assemble_plan as ap

    req = str(args.get("requirement") or "").strip()
    if not req:
        raise ValueError("requirement 不能为空（修复指引：写一句可编排的需求，如 "
                         "\"帮我组装一个旧样本生存世界的完整版\"）")
    return ap.plan(req)


def _tool_assemble_build(args: Dict[str, Any]) -> Dict[str, Any]:
    from core import assemble_build as ab
    from core import assemble_plan as ap
    from core import atomic_write

    req = str(args.get("requirement") or "").strip()
    if not req:
        raise ValueError("requirement 不能为空（修复指引：同 nf_assemble_plan）")
    dest = str(args.get("dest") or "").strip() or "out"
    if Path(dest).is_absolute() or ":" in dest[:2]:
        raise ValueError("dest 须为**仓库相对路径**（如 \"out\"）；本面不接收绝对路径"
                         "（修复指引：换相对目录，产物落在仓库内、且不得进入受护真源面）")
    root = _repo_root()
    guard = ab.check_dest(root, dest)
    if guard:
        raise ValueError(guard + "（修复指引：换一个输出目录，如 \"out\"；MCP 面不提供 "
                                 "--allow-protected-dest）")
    target_dir = root / dest
    if target_dir.exists() and not target_dir.is_dir():
        raise ValueError("dest 落点是文件：%s（修复指引：dest 给目录，产物名为 "
                         "`完整版_<包>.md`）" % dest)
    plan = ap.plan(req)
    text, stats = ab.build(root, req, plan)
    target_dir.mkdir(parents=True, exist_ok=True)
    out = target_dir / ("完整版_%s.md" % (plan.get("package") or "自定义世界"))
    atomic_write.write_text(out, text)
    issues, _ = ap.check(text, plan)
    return {"ok": not issues, "path": out.relative_to(root).as_posix(),
            "bytes": len(text.encode("utf-8")), "modules": stats.get("modules"),
            "segments": stats.get("segments"), "issues": list(issues)[:10]}


def _check_ops_arguments(name: str, args: Dict[str, Any]) -> None:
    """ops 面参数准入：路径类字段沿用 `trust_boundary` 词法面，自由文本另走一档。

    为什么分开：`requirement` 是一句自然语言（可能带 `+`、`/`、书名号），套用路径词法
    会把正常需求判成越权；而它不参与寻址，`assemble_plan` 只做关键词匹配。自由文本这一档
    只拦控制字符与超长，其余字段仍由 `trust_boundary` 兜底（fail-closed）。
    """
    for key, val in args.items():
        if (name, key) in READONLY_PATH_FIELDS:
            if not isinstance(val, str) or not val:
                raise ValueError("工具 %s 参数 %s 须为非空字符串路径" % (name, key))
            if any(ord(ch) < 0x20 for ch in val):
                raise ValueError("工具 %s 参数 %s 含控制字符（修复指引：去掉不可见字符）" % (name, key))
            continue
        if (name, key) in STRUCTURED_LIST_FIELDS:
            if not isinstance(val, list):
                raise ValueError("工具 %s 参数 %s 须为数组" % (name, key))
            continue
        if (name, key) in STRUCTURED_FIELDS:
            if not isinstance(val, dict):
                raise ValueError("工具 %s 参数 %s 须为对象" % (name, key))
            continue
        if (name, key) in LARGE_TEXT_FIELDS and isinstance(val, str):
            if len(val) > MAX_SAMPLE_CHARS:
                raise ValueError("工具 %s 参数 %s 超长（%d > %d）（修复指引：样张太大，截断或换文件路径面）"
                                 % (name, key, len(val), MAX_SAMPLE_CHARS))
            continue
        if (name, key) in FREE_TEXT_FIELDS and isinstance(val, str):
            if len(val) > MAX_FREE_TEXT:
                raise ValueError("工具 %s 参数 %s 超长（%d > %d）（修复指引：需求写一句话）"
                                 % (name, key, len(val), MAX_FREE_TEXT))
            if any(ord(ch) < 0x20 and ch not in "\t" for ch in val):
                raise ValueError("工具 %s 参数 %s 含控制字符（修复指引：去掉不可见字符）"
                                 % (name, key))
            continue
        trust_boundary.check_arguments(name, {key: val})



def _load_capability_grant(cap: str) -> dict:
    """读会话能力授权文件；未设置/不可读/非 JSON 时给可执行错误（NF-AUTH-001）。"""
    grant_path = str(os.environ.get("NF_CAPABILITY_GRANT") or "").strip()
    if not grant_path:
        raise ValueError(
            "NF-AUTH-001 未授权能力 %s（修复指引：设置 NF_CAPABILITY_GRANT 指向 "
            "nf-capability-grant/1 JSON；写能力还需 params._meta.consent=true）" % cap)
    try:
        return json.loads(Path(grant_path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ValueError("NF-AUTH-001 授权文件不可读或非 JSON：%s（修复指引：按 "
                         "app/schema/nf-capability-grant.schema.json 写）" % exc) from exc


def _raise_cap_check_error(env: dict) -> None:
    """核心 cap-check 信封未通过 → 抛同一 NF-AUTH-001/核心错误码（通过则返回）。"""
    if env.get("ok"):
        return
    err = env.get("error") or {}
    raise ValueError("%s %s（%s）" % (
        err.get("code") or "NF-AUTH-001", err.get("message") or "cap-check 未通过",
        err.get("fix") or "按 capability grant 授权"))


def _call_arguments(params: dict) -> Dict[str, Any]:
    """tools/call 的 arguments 归一：缺省/对象/其余 → ValueError（INVALID_PARAMS）。"""
    raw_args = params.get("arguments")
    if raw_args is None:
        return {}
    if isinstance(raw_args, dict):
        return raw_args
    raise ValueError("arguments 须为对象（收到 %s；修复指引：按 inputSchema 用 "
                     "{name: value} 形式）" % type(raw_args).__name__)


def _check_registered_args(name: str, args: Dict[str, Any], schema_check: Any) -> None:
    """内置 ops 工具的参数校验：词法闸 + 可选 inputSchema 校验（schema_check 可注入）。"""
    _check_ops_arguments(name, args)
    schema = next((t["inputSchema"] for t in OPS_TOOL_DEFS if t["name"] == name), None)
    if isinstance(schema, dict) and schema_check is not None:
        unsup: List[str] = []
        errs = schema_check(args, schema, unsupported=unsup)
        if errs or unsup:
            raise ValueError(
                "工具 %s 参数不合 inputSchema：%s（修复指引：按 tools/list 的 inputSchema "
                "传参——键名/类型须一致，勿夹带多余键）" % (name, "；".join((errs + unsup)[:4])))


def _tool_payload(result: Any) -> dict:
    """工具返回值 → MCP content/structuredContent + 来源信任注记。"""
    structured = result if isinstance(result, dict) else {"items": result}
    payload: Dict[str, Any] = {
        "content": [{"type": "text",
                     "text": json.dumps(result, ensure_ascii=False, indent=2,
                                        sort_keys=True)}],
        "structuredContent": structured,
    }
    srcs: List[str] = []
    bodies: List[str] = []
    _sources_of(result, srcs)
    _texts_of(result, bodies)
    note = _trust_note(srcs, bodies)
    if note:
        payload.setdefault("_meta", {}).update(note)
    return payload

#: 统一修复指引后缀（2026-12-31 门禁收口：纯度为 R4 要求 raise 消息带可执行指引）
_RAISE_GUIDE = "（修复指引：按报错说明修正输入或环境后重试）"
