"""V7-45 复现失败归因（repro-failure）：nf-repro-failure-report/1。

给预期快照 nf-repro-expectation/1（来自预期 Build Receipt 的 inputs/recipe lock/outputs + 预期环境指纹）
与一次真实重建记录 nf-repro-actual/1（actual inputs/recipe lock/environment/outputs，可选 repeat_builds），
逐维只读比较并给出有证据的分类：
  input_changed         实际 inputs 的 sha256/bytes 与预期不同
  recipe_lock_changed   inputs 相同（已观测）而做法锁 id/version/digest/sha256 不同
  environment_different inputs+做法锁相同（已观测）而环境 fingerprint/fields 不同
  nondeterministic      inputs+做法锁+环境全同（已观测）而 outputs 不同，或 repeat_builds 彼此不同
  unknown               证据不足（某高优先维度 unobserved / outputs unobserved），不猜判
优先级 input > recipe_lock > environment > nondeterministic；被越过的已观测差异列入 contributors。
每条 basis 引用 checks 内具体 diff path/expected/actual，evidence_refs 是指向报告内 JSON Pointer。
只读零写（无写子命令、无缓存/temp），tamper/stale fail-closed；摘要为本地 canonical sha256 链，非签名。
纯 Python CLI，未接 Rust op / capability-registry / MCP / Studio。
"""
from __future__ import annotations

import copy
import json
import os
from functools import lru_cache
from pathlib import Path
from typing import Any

from .canonical import CanonicalError, JsonParseError, digest, loads_strict
from .errors import AppError
from .paths import schema_dir

EXPECTATION_SCHEMA = "nf-repro-expectation/1"
ACTUAL_SCHEMA = "nf-repro-actual/1"
REPORT_SCHEMA = "nf-repro-failure-report/1"
VERIFY_SCHEMA = "nf-repro-failure-verify/1"
SHOW_SCHEMA = "nf-repro-failure-show/1"
LIST_SCHEMA = "nf-repro-failure-list/1"
STORE_DIR = "repro-failure"
EXPECTED_REL = "repro-failure/expected"
ACTUAL_REL = "repro-failure/actual"
REPORTS_REL = "repro-failure/reports"
EXPECTATION_FILE = "nf-repro-expectation.schema.json"
ACTUAL_FILE = "nf-repro-actual.schema.json"
REPORT_FILE = "nf-repro-failure-report.schema.json"
VERIFY_FILE = "nf-repro-failure-verify.schema.json"
SHOW_FILE = "nf-repro-failure-show.schema.json"
LIST_FILE = "nf-repro-failure-list.schema.json"
SCHEMA_FILES = (EXPECTATION_FILE, ACTUAL_FILE, REPORT_FILE, VERIFY_FILE, SHOW_FILE, LIST_FILE)
CLASSES = ("input_changed", "recipe_lock_changed", "environment_different", "nondeterministic", "unknown")
OBSERVED_ONLY = ("input_changed", "recipe_lock_changed", "environment_different", "nondeterministic")
DIMENSIONS = ("inputs", "recipe_lock", "environment", "outputs")
STATES = ("reproduced", "attributed", "unknown")
MAX_DOC_BYTES = 4 * 1024 * 1024


# --------------------------------------------------------------------------- errors / small helpers
def _err(code: str, message: str, *, path: str | None = None, result: Any = None):
    raise AppError(code, message=message, path=path, result=result)


def default_root() -> Path:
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


def _schema_path(file_name: str) -> Path:
    return schema_dir() / "repro_failure" / file_name


@lru_cache(maxsize=None)
def _validator(file_name: str):
    from jsonschema import Draft202012Validator

    schema = json.loads(_schema_path(file_name).read_text(encoding="utf-8"))
    Draft202012Validator.check_schema(schema)
    return Draft202012Validator(schema)


def _fmt_err_path(err) -> str:
    parts = [str(x) for x in err.absolute_path]
    if not parts:
        return "/"
    return "/" + "/".join(parts)


def _schema_errors(obj: Any, file_name: str) -> list[dict]:
    errs = sorted(_validator(file_name).iter_errors(obj), key=lambda e: (_fmt_err_path(e), str(e.message)))
    out: list[dict] = []
    for e in errs:
        p = _fmt_err_path(e)
        if e.validator == "additionalProperties" and isinstance(e.instance, dict):
            allowed = set((e.schema or {}).get("properties", {}).keys())
            extra = sorted(k for k in e.instance if k not in allowed)
            for k in extra:
                out.append({"path": p.rstrip("/") + "/" + k, "message": str(e.message)[:400]})
        else:
            out.append({"path": p, "message": str(e.message)[:400]})
    out.sort(key=lambda x: (x["path"], x["message"]))
    return out


def _issue(code: str, kind: str, message: str, path: str | None = None) -> dict:
    out: dict[str, Any] = {"code": code, "kind": kind, "message": message}
    if path is not None:
        out["path"] = path
    return out


def _read_bytes(path: Path) -> bytes:
    try:
        data = path.read_bytes()
    except OSError as exc:
        _err("NF-RFR-002", f"无法读取文件：{path}（{exc}）", path=str(path))
    if len(data) > MAX_DOC_BYTES:
        _err("NF-RFR-001", f"文档超过 {MAX_DOC_BYTES} 字节上限：{path}", path=str(path))
    return data


def _safe_ref(ref: Any) -> str:
    if not isinstance(ref, str) or not ref.strip():
        _err("NF-RFR-001", "引用不能为空：需给文件路径或 root/repro-failure 下的 id")
    if len(ref) > 4096 or "\x00" in ref:
        _err("NF-RFR-001", "引用非法（过长或含 NUL）")
    return ref.strip()


def _infer_root(path: Path) -> Path | None:
    """<root>/repro-failure/<expected|actual|reports>/<id>.json → <root>."""
    p = path.resolve()
    if len(p.parts) >= 3 and p.parent.parent.name == STORE_DIR and p.parent.name in ("expected", "actual", "reports"):
        return p.parents[2]
    return None


def _locate(ref: str, kind: str, root_arg: Path | str | None) -> tuple[Path, Path | None]:
    """只读定位文件：ref 是文件路径或 root/repro-failure/{kind}/ 下的 id。返回 (path, inferred_root)。"""
    ref = _safe_ref(ref)
    root = Path(root_arg).expanduser().resolve() if root_arg else None
    p = Path(ref).expanduser()
    if p.is_file():
        rp = p.resolve()
        return rp, (root or _infer_root(rp))
    if p.exists():
        _err("NF-RFR-002", f"目标不是普通文件：{p}", path=str(p))
    name = ref if ref.endswith(".json") else ref + ".json"
    r = root or default_root()
    if root is not None and not Path(ref).is_absolute():
        under = (root / ref)
        if under.is_file():
            return under.resolve(), r
    cand = r / STORE_DIR / kind / name
    if cand.is_file():
        return cand.resolve(), r
    _err("NF-RFR-002", f"找不到 {kind} 文档：{ref}（既不是存在的文件，也不是 {r / STORE_DIR / kind} 下的 id）")


def _display_path(p: Path, root: Path | None) -> str:
    if root is not None:
        try:
            return p.resolve().relative_to(root.resolve()).as_posix()
        except ValueError:
            pass
    return p.resolve().as_posix()


# --------------------------------------------------------------------------- schema / integrity validation
def _structure_problems(doc: dict, kind: str) -> list[tuple[str, str]]:
    """重复路径 / 非法 unobserved 等 schema 表达不了的结构问题 → (pointer, message)。"""
    out: list[tuple[str, str]] = []
    unobs = doc.get("unobserved") or []
    if len(set(unobs)) != len(unobs):
        out.append(("/unobserved", "unobserved 有重复维度"))
    for field in ("inputs", "outputs"):
        seen: set[str] = set()
        for i, it in enumerate(doc.get(field, [])):
            p = it.get("path")
            if p in seen:
                out.append((f"/{field}/{i}/path", f"重复路径：{p}"))
            seen.add(p)
    if kind == "actual":
        for bi, rep in enumerate(doc.get("repeat_builds", [])):
            seen = set()
            for i, it in enumerate(rep.get("outputs", [])):
                p = it.get("path")
                if p in seen:
                    out.append((f"/repeat_builds/{bi}/outputs/{i}/path", f"重复路径：{p}"))
                seen.add(p)
    return out


def _check_doc(obj: Any, kind: str, *, file_sha: str | None = None) -> dict:
    """校验一份 expectation/actual 文档；不合法即抛 AppError（002 schema / 003 tamper）。"""
    if kind == "expected":
        file_name, schema, id_field, id_prefix, dig_field = (EXPECTATION_FILE, EXPECTATION_SCHEMA, "id", "rfe_", "expectation_digest")
    else:
        file_name, schema, id_field, id_prefix, dig_field = (ACTUAL_FILE, ACTUAL_SCHEMA, "id", "rfa_", "actual_digest")
    if not isinstance(obj, dict):
        _err("NF-RFR-002", "文档不是 JSON 对象", path="/")
    # 先查自摘要/id：任何「改了字段但未重签」的篡改（即使新值不合 schema）都先报 003 tamper；
    # 自洽但不符合 closed schema 的文档才是 002 schema。
    body = {k: v for k, v in obj.items() if k != dig_field}
    try:
        computed = digest(body)
    except CanonicalError as exc:
        _err("NF-RFR-002", f"文档不可 canonical：{exc}")
    if computed != obj.get(dig_field):
        _err("NF-RFR-003", f"{kind} 文档被篡改或摘要过期：{dig_field} 不复算（expected {obj.get(dig_field)}，computed {computed}）", path="/" + dig_field)
    id_body = {k: v for k, v in obj.items() if k not in ("id", dig_field)}
    want_id = id_prefix + digest(id_body)[:16]
    if obj.get("id") != want_id:
        _err("NF-RFR-003", f"{kind} 文档 id 不复算：expected {want_id}，actual {obj.get('id')}", path="/id")
    errs = _schema_errors(obj, file_name)
    if errs:
        _err("NF-RFR-002", f"{kind} 文档 closed schema 不符：" + "; ".join(f"{e['path']} {e['message']}" for e in errs[:4]), path=errs[0]["path"])
    if obj.get("schema") != schema:
        _err("NF-RFR-002", f"schema 必须为 {schema}", path="/schema")
    struct = _structure_problems(obj, kind)
    if struct:
        _err("NF-RFR-003", f"{kind} 文档结构非法：" + "; ".join(f"{p} {m}" for p, m in struct[:4]), path=struct[0][0])
    return obj


def _load_observation(ref: str, kind: str, root_arg: Path | str | None) -> tuple[dict, Path, Path | None]:
    path, root = _locate(ref, kind, root_arg)
    data = _read_bytes(path)
    try:
        obj = loads_strict(data)
    except JsonParseError as exc:
        _err("NF-RFR-002", f"{kind} 文档严格解析失败：{exc}", path=str(path))
    _check_doc(obj, kind)
    return obj, path, root


def load_expectation(ref: str, root: Path | str | None = None) -> dict:
    return _load_observation(ref, "expected", root)[0]


def load_actual(ref: str, root: Path | str | None = None) -> dict:
    return _load_observation(ref, "actual", root)[0]


# --------------------------------------------------------------------------- dimension comparison
def _cmp_items(prefix: str, exp_items: list[dict], act_items: list[dict]) -> list[dict]:
    diffs: list[dict] = []
    em = {x["path"]: x for x in exp_items}
    am = {x["path"]: x for x in act_items}
    for p in sorted(set(em) | set(am)):
        e = em.get(p)
        a = am.get(p)
        for key in ("sha256", "bytes"):
            ev = e.get(key) if e is not None else None
            av = a.get(key) if a is not None else None
            if ev != av:
                diffs.append({"path": f"/{prefix}/{p}/{key}", "expected": ev, "actual": av})
    return diffs


LOCK_KEYS = ("id", "version", "digest", "sha256", "bytes")


def _cmp_lock(exp: dict, act: dict) -> list[dict]:
    diffs: list[dict] = []
    for key in LOCK_KEYS:
        if key in ("id", "version", "digest") or key in exp or key in act:
            ev = exp.get(key)
            av = act.get(key)
            if ev != av:
                diffs.append({"path": f"/recipe_lock/{key}", "expected": ev, "actual": av})
    return diffs


def _cmp_environment(exp: dict, act: dict) -> list[dict]:
    diffs: list[dict] = []
    if exp.get("fingerprint") != act.get("fingerprint"):
        diffs.append({"path": "/environment/fingerprint", "expected": exp.get("fingerprint"), "actual": act.get("fingerprint")})
    ef = exp.get("fields") or {}
    af = act.get("fields") or {}
    for key in sorted(set(ef) | set(af)):
        if ef.get(key) != af.get(key):
            diffs.append({"path": f"/environment/fields/{key}", "expected": ef.get(key), "actual": af.get(key)})
    return diffs


def _unobserved(doc: dict) -> set[str]:
    return set(doc.get("unobserved") or [])


def _checks(expected: dict, actual: dict) -> dict:
    unobs = _unobserved(expected) | _unobserved(actual)
    dim_diffs = {
        "inputs": _cmp_items("inputs", expected["inputs"], actual["inputs"]),
        "recipe_lock": _cmp_lock(expected["recipe_lock"], actual["recipe_lock"]),
        "environment": _cmp_environment(expected["environment"], actual["environment"]),
        "outputs": _cmp_items("outputs", expected["outputs"], actual["outputs"]),
    }
    checks: dict[str, Any] = {}
    for dim in DIMENSIONS:
        observed = dim not in unobs
        diffs = dim_diffs[dim] if observed else []
        checks[dim] = {"observed": observed, "match": bool(observed and not diffs), "diffs": diffs}
    repeats = actual.get("repeat_builds") or []
    rb_diffs: list[dict] = []
    if checks["outputs"]["observed"]:
        for i, rep in enumerate(repeats):
            rb_diffs.extend(_cmp_items(f"repeat_builds/{i}/outputs", actual["outputs"], rep["outputs"]))
    checks["repeat_builds"] = {"declared": len(repeats), "match": not rb_diffs, "diffs": rb_diffs}
    return checks


# --------------------------------------------------------------------------- actions mapping
def _action(kind: str, title: str, description: str, command: str | None = None) -> dict:
    out: dict[str, str] = {"kind": kind, "title": title, "description": description}
    if command is not None:
        out["command"] = command
    return out


_CLASSIFY_CMD = "nf repro-failure classify <expected> <actual> --root <root>"


def _actions(classification: str | None) -> list[dict]:
    if classification is None:
        return []
    if classification == "input_changed":
        return [
            _action("restore_inputs_and_rebuild", "恢复预期输入后重建",
                    "证据：/inputs/* 的 sha256 或 bytes 与预期不同。若输入改动非本意，把列出的输入文件恢复为预期摘要（inputs.*.sha256），再重新构建并重跑 classify；输入相同后仍不一致再看做法锁与环境。", _CLASSIFY_CMD),
            _action("update_expected_inputs", "更新预期输入并重签期望",
                    "证据：/inputs/* 与预期不同。若输入改动是本意，同步预期快照 nf-repro-expectation/1 的 inputs（新 sha256/bytes）并重算 expectation_digest/id，再重建取得新的 actual 快照后重跑 classify。"),
        ]
    if classification == "recipe_lock_changed":
        return [
            _action("pin_recipe_lock", "固定回预期做法锁并重放",
                    "证据：inputs 一致而 /recipe_lock/id、/recipe_lock/version、/recipe_lock/digest 或 /recipe_lock/sha256 不同。按这些字段把做法锁固定回预期版本，重放步骤后再构建并 classify。", _CLASSIFY_CMD),
            _action("update_expected_lock", "更新预期做法锁",
                    "证据：/recipe_lock/* 与预期不同。若升级做法是本意，把预期 nf-repro-expectation/1 的 recipe_lock 更新到新 id/version/digest 并重签，再重跑 classify。"),
        ]
    if classification == "environment_different":
        return [
            _action("match_environment", "匹配预期环境指纹",
                    "证据：inputs 与 recipe_lock 一致，而 /environment/fingerprint 或 /environment/fields/* 不同。把重建环境切回预期（OS/runtime/locale/timezone 等字段）；这不是内容损坏，也不要判为非确定性。", _CLASSIFY_CMD),
            _action("rerun_in_matched_environment", "在匹配环境重跑重建",
                    "证据：/environment/* 与预期不同。环境字段与预期一致后重新构建取得新的 actual 快照，再跑 classify 验证是否恢复一致。"),
        ]
    if classification == "nondeterministic":
        return [
            _action("investigate_nondeterminism", "排查非确定性来源",
                    "证据：inputs、recipe_lock、environment 均已观测且一致，而 /outputs/* 不同（或 repeat_builds 彼此不同）。排查时间戳/随机数/并发顺序/未固定依赖等来源，先不要改动输入、做法锁或环境。", _CLASSIFY_CMD),
            _action("record_repeat_builds", "补重复构建证据",
                    "证据：输出在同输入同锁同环境下不同。在 actual 的 repeat_builds 记录多次重建的 build_id 与 outputs sha256/bytes，重跑 classify；重复输出各异会强化 nondeterministic 证据。"),
        ]
    if classification == "unknown":
        return [
            _action("collect_missing_evidence", "补充缺失证据",
                    "证据不足：basis 中标记 unobserved 的维度（或 outputs 未观测）无法与预期比较。补齐 expected/actual 的对应观测（inputs/recipe_lock/environment 字段摘要/outputs 摘要）后重签，不要凭猜测归因。", _CLASSIFY_CMD),
            _action("rerun_classify", "补证后重新分类",
                    "证据补齐并重新签名后重跑 nf repro-failure classify，让证据优先规则（input>lock>environment>nondeterministic）重新判定；证据仍不足则继续 unknown。", _CLASSIFY_CMD),
        ]
    raise ValueError(classification)


# --------------------------------------------------------------------------- report body
def _report_expected(e: dict) -> dict:
    out = {
        "receipt_id": e["receipt"]["id"],
        "digest": e["receipt"]["digest"],
        "observation_id": e["id"],
        "observation_digest": e["expectation_digest"],
        "inputs": copy.deepcopy(e["inputs"]),
        "recipe_lock": copy.deepcopy(e["recipe_lock"]),
        "environment": copy.deepcopy(e["environment"]),
        "outputs": copy.deepcopy(e["outputs"]),
    }
    if "unobserved" in e:
        out["unobserved"] = list(e["unobserved"])
    return out


def _report_actual(a: dict) -> dict:
    out = {
        "build_id": a["build_id"],
        "observation_id": a["id"],
        "observation_digest": a["actual_digest"],
        "inputs": copy.deepcopy(a["inputs"]),
        "recipe_lock": copy.deepcopy(a["recipe_lock"]),
        "environment": copy.deepcopy(a["environment"]),
        "outputs": copy.deepcopy(a["outputs"]),
    }
    if "repeat_builds" in a:
        out["repeat_builds"] = copy.deepcopy(a["repeat_builds"])
    if "unobserved" in a:
        out["unobserved"] = list(a["unobserved"])
    return out


def _fmt_value(v: Any) -> str:
    if v is None:
        return "null(缺)"
    if isinstance(v, bool):
        return "true" if v else "false"
    s = str(v)
    if len(s) > 96:
        s = s[:93] + "..."
    return s


def _dim_classes(checks: dict) -> list[str]:
    out: list[str] = []
    if checks["inputs"]["observed"] and not checks["inputs"]["match"]:
        out.append("input_changed")
    if checks["recipe_lock"]["observed"] and not checks["recipe_lock"]["match"]:
        out.append("recipe_lock_changed")
    if checks["environment"]["observed"] and not checks["environment"]["match"]:
        out.append("environment_different")
    # outputs 不同是"复现失败"这一待归因现象本身，不作为 contributors 的成因类；
    # nondeterministic 只有在前三维都一致时才是主类/结论，不列为次要贡献者。
    return out


def _basis_and_refs(checks: dict) -> tuple[list[str], list[str], str]:
    """返回 (basis, evidence_refs, unknown_reason)。basis 引用真实 diff path/old/new。"""
    basis: list[str] = []
    refs: list[str] = []
    unknown_reason = ""
    for dim in DIMENSIONS:
        c = checks[dim]
        if not c["observed"]:
            basis.append(f"/{dim}: unobserved（未观测，无法比较是否相同）")
            refs.append(f"/checks/{dim}")
            continue
        if c["diffs"]:
            for i, d in enumerate(c["diffs"]):
                basis.append(f"{d['path']}: expected={_fmt_value(d['expected'])} actual={_fmt_value(d['actual'])}")
                refs.append(f"/checks/{dim}/diffs/{i}")
        else:
            basis.append(f"/{dim}: match（已观测，无差异）")
            refs.append(f"/checks/{dim}")
    rb = checks["repeat_builds"]
    if rb["declared"] > 0:
        if rb["diffs"]:
            for i, d in enumerate(rb["diffs"]):
                basis.append(f"{d['path']}: expected={_fmt_value(d['expected'])} actual={_fmt_value(d['actual'])}")
                refs.append(f"/checks/repeat_builds/diffs/{i}")
        else:
            basis.append(f"/checks/repeat_builds: match（declared={rb['declared']}，重复构建输出一致）")
            refs.append("/checks/repeat_builds")
    if not checks["inputs"]["observed"]:
        unknown_reason = "inputs 未观测，无法排除 input_changed，不能越过它判 recipe_lock_changed/environment_different/nondeterministic"
    elif not checks["recipe_lock"]["observed"]:
        unknown_reason = "recipe_lock 未观测，无法排除 recipe_lock_changed，不能判 environment_different/nondeterministic"
    elif not checks["environment"]["observed"]:
        unknown_reason = "environment 未观测，无法确认环境相同，不能判 nondeterministic"
    elif not checks["outputs"]["observed"]:
        unknown_reason = "outputs 未观测，无法确认复现失败或成功"
    return basis, refs, unknown_reason


def _summary(classification: str | None, checks: dict, contributors: list[str], unknown_reason: str) -> str:
    if classification is None:
        return "复现成功：inputs、recipe_lock、environment、outputs 均已观测且一致，未发现任何差异。"
    outputs_match = checks["outputs"]["observed"] and checks["outputs"]["match"]
    tail = "" if outputs_match else ""
    if classification == "input_changed":
        s = "复现失败归因：input_changed（输入变了）——实际 inputs 的 sha256/bytes 与预期不同；优先按输入差异归因。"
        if outputs_match:
            s += " 注意：预期输出与实际输出仍一致。"
    elif classification == "recipe_lock_changed":
        s = "复现失败归因：recipe_lock_changed（做法锁变了）——inputs 已观测且一致，而做法锁 id/version/digest 与预期不同；按锁差异归因。"
        if outputs_match:
            s += " 注意：预期输出与实际输出仍一致。"
    elif classification == "environment_different":
        s = "复现失败归因：environment_different（环境不同）——inputs 与 recipe_lock 已观测且一致，而环境 fingerprint/fields 与预期不同；这是环境差异，不是内容损坏，也不是非确定性。"
        if outputs_match:
            s += " 注意：预期输出与实际输出仍一致。"
    elif classification == "nondeterministic":
        s = "复现失败归因：nondeterministic（非确定性）——inputs、recipe_lock、environment 均已观测且一致，而 outputs 不同（或 repeat_builds 彼此不同）；需重复构建取证并排查不确定性来源。"
    else:
        s = "证据不足：unknown——" + (unknown_reason or "现有证据相互矛盾或不足以支持任一类归因") + "；不猜判，请补充证据后重新分类。"
    if contributors:
        s += " 次要贡献者（contributors）：" + "、".join(contributors) + "。"
    if classification != "environment_different" and "environment_different" in contributors:
        s += " 同时观察到的环境差异仅为次要贡献者，不单独构成内容损坏结论。"
    return s + tail


def build_report(expected: dict, actual: dict) -> dict:
    """由两份已校验的 expectation/actual 文档构建确定性报告（不做 IO）。"""
    checks = _checks(expected, actual)
    basis, refs, unknown_reason = _basis_and_refs(checks)
    all_match = all(checks[d]["match"] for d in DIMENSIONS)
    repeat_varies = checks["repeat_builds"]["declared"] > 0 and not checks["repeat_builds"]["match"]
    if all_match and not repeat_varies:
        classification: str | None = None
        state = "reproduced"
        contributors: list[str] = []
    else:
        observed_classes = _dim_classes(checks)
        if checks["inputs"]["observed"] and not checks["inputs"]["match"]:
            classification = "input_changed"
        elif not checks["inputs"]["observed"]:
            classification = "unknown"
        elif checks["recipe_lock"]["observed"] and not checks["recipe_lock"]["match"]:
            classification = "recipe_lock_changed"
        elif not checks["recipe_lock"]["observed"]:
            classification = "unknown"
        elif checks["environment"]["observed"] and not checks["environment"]["match"]:
            classification = "environment_different"
        elif not checks["environment"]["observed"]:
            classification = "unknown"
        elif not checks["outputs"]["observed"]:
            classification = "unknown"
        elif not checks["outputs"]["match"] or repeat_varies:
            classification = "nondeterministic"
        else:
            classification = "unknown"
        state = "unknown" if classification == "unknown" else "attributed"
        contributors = [c for c in observed_classes if c != classification]
        if classification == "unknown":
            basis.append("insufficient_evidence: " + unknown_reason + "；observed=" + (",".join(observed_classes) if observed_classes else "none"))
            if not checks["inputs"]["observed"]:
                refs.append("/checks/inputs")
            elif not checks["recipe_lock"]["observed"]:
                refs.append("/checks/recipe_lock")
            elif not checks["environment"]["observed"]:
                refs.append("/checks/environment")
            elif not checks["outputs"]["observed"]:
                refs.append("/checks/outputs")
            else:
                refs.append("/classification")
    summary = _summary(classification, checks, contributors, unknown_reason)
    doc: dict[str, Any] = {
        "schema": REPORT_SCHEMA,
        "state": state,
        "expected": _report_expected(expected),
        "actual": _report_actual(actual),
        "checks": checks,
        "classification": classification,
        "primary": classification,
        "contributors": contributors,
        "basis": basis,
        "evidence_refs": refs,
        "actions": _actions(classification),
        "summary": summary,
    }
    doc["id"] = "rfr_" + digest(doc)[:16]
    doc["report_digest"] = digest(doc)
    return doc


def validate_report(report: Any) -> None:
    if not isinstance(report, dict):
        _err("NF-RFR-002", "报告不是 JSON 对象", path="/")
    errs = _schema_errors(report, REPORT_FILE)
    if errs:
        _err("NF-RFR-002", "报告 closed schema 不符：" + "; ".join(f"{e['path']} {e['message']}" for e in errs[:4]), path=errs[0]["path"])


def report_from_embedded(report: dict) -> tuple[dict, dict]:
    """从报告内嵌的 expected/actual 快照重建等价输入文档（用于篡改复算）。"""
    e = report["expected"]
    ed: dict[str, Any] = {
        "schema": EXPECTATION_SCHEMA,
        "id": e["observation_id"],
        "receipt": {"id": e["receipt_id"], "digest": e["digest"]},
        "inputs": e["inputs"],
        "recipe_lock": e["recipe_lock"],
        "environment": e["environment"],
        "outputs": e["outputs"],
        "expectation_digest": e["observation_digest"],
    }
    if "unobserved" in e:
        ed["unobserved"] = list(e["unobserved"])
    a = report["actual"]
    ad: dict[str, Any] = {
        "schema": ACTUAL_SCHEMA,
        "id": a["observation_id"],
        "build_id": a["build_id"],
        "inputs": a["inputs"],
        "recipe_lock": a["recipe_lock"],
        "environment": a["environment"],
        "outputs": a["outputs"],
        "actual_digest": a["observation_digest"],
    }
    if "repeat_builds" in a:
        ad["repeat_builds"] = a["repeat_builds"]
    if "unobserved" in a:
        ad["unobserved"] = list(a["unobserved"])
    return ed, ad


# --------------------------------------------------------------------------- classify / verify / show / list
def classify(expected_ref: str, actual_ref: str, root: Path | str | None = None) -> dict:
    """只读归因：加载 expected/actual 并返回 nf-repro-failure-report/1；零写。"""
    expected, _ep, r1 = _load_observation(expected_ref, "expected", root)
    actual, _ap, r2 = _load_observation(actual_ref, "actual", root)
    report = build_report(expected, actual)
    # 防御：自己产出的报告必须通过 closed schema
    validate_report(report)
    return report


def _code_kind(code: str) -> str:
    return {"NF-RFR-001": "usage", "NF-RFR-002": "schema", "NF-RFR-003": "integrity", "NF-RFR-004": "stale"}.get(code, "usage")


def _load_report(ref: str, root_arg: Path | str | None) -> tuple[Path, Path | None, bytes]:
    path, root = _locate(ref, "reports", root_arg)
    r = root or _infer_root(path)
    data = _read_bytes(path)
    return path, r, data


def verify_report(ref: str, root: Path | str | None = None, expected_ref: str | None = None,
                  actual_ref: str | None = None) -> dict:
    """只读校验报告：schema/digest/id/按内嵌快照复算分类/evidence_refs；可选 --expected/--actual 检查 stale。"""
    path, root, data = _load_report(ref, root_arg=root)
    report: dict | None = None
    issues: list[dict] = []
    computed_report_digest: str | None = None
    try:
        obj = loads_strict(data)
    except JsonParseError as exc:
        obj = None
        issues.append(_issue("report_unparseable", "schema", f"报告严格解析失败：{exc}", "/"))
    if isinstance(obj, dict):
        report = obj
        errs = _schema_errors(obj, REPORT_FILE)
        for e in errs[:8]:
            issues.append(_issue("report_schema_invalid", "schema", str(e["message"])[:300], e["path"]))
        # 自摘要/id 即使 schema 不符也先核对：改了字段未重签→integrity(003) 优先于 schema(002)
        body = {k: v for k, v in obj.items() if k != "report_digest"}
        computed_report_digest = digest(body) if _canonical_ok(body) else None
        if computed_report_digest != obj.get("report_digest"):
            issues.append(_issue("report_digest_mismatch", "integrity",
                                 f"report_digest 不复算（stored {obj.get('report_digest')}，computed {computed_report_digest}）", "/report_digest"))
        id_body = {k: v for k, v in obj.items() if k not in ("id", "report_digest")}
        if _canonical_ok(id_body):
            want_id = "rfr_" + digest(id_body)[:16]
            if want_id != obj.get("id"):
                issues.append(_issue("report_id_mismatch", "integrity", f"id 不复算（expected {want_id}，actual {obj.get('id')}）", "/id"))
        if not errs:
            # 复算 checks / classification / basis / evidence_refs / actions / contributors / summary / state
            try:
                ed, ad = report_from_embedded(obj)
                _check_doc(ed, "expected")
                _check_doc(ad, "actual")
                recomputed = build_report(ed, ad)
                for field in ("state", "checks", "classification", "primary", "contributors", "basis", "evidence_refs", "actions", "summary", "expected", "actual"):
                    if recomputed.get(field) != obj.get(field):
                        issues.append(_issue("report_recompute_mismatch", "integrity",
                                             f"按内嵌 expected/actual 复算的 {field} 与报告存储值不同", "/" + field))
                # evidence_refs 必须都指向报告内真实存在的位置
                for i, ptr in enumerate(obj.get("evidence_refs", [])):
                    if _resolve_pointer(obj, ptr) is _MISSING:
                        issues.append(_issue("evidence_ref_unresolved", "integrity", f"evidence_refs[{i}] 指向不存在的路径：{ptr}", f"/evidence_refs/{i}"))
            except AppError as exc:
                issues.append(_issue("report_recompute_mismatch", "integrity", f"内嵌快照不能复算：{exc.message}", "/checks"))
    elif obj is not None:
        issues.append(_issue("report_schema_invalid", "schema", "报告不是 JSON 对象", "/"))
    # stale：可选重读 expected/actual 证据文件，与报告记录的快照摘要比较
    if report is not None and not any(i["kind"] in ("schema", "integrity") for i in issues):
        for label, ref, field in (("expected", expected_ref, "expected"), ("actual", actual_ref, "actual")):
            if not ref:
                continue
            try:
                doc, _p, _r = _load_observation(ref, label, root)
            except AppError as exc:
                issues.append(_issue(f"{label}_evidence_invalid", _code_kind(exc.code), f"--{label} 证据不可用：{exc.message}", exc.path or "/"))
                continue
            rec_dig = doc.get("expectation_digest" if label == "expected" else "actual_digest")
            if rec_dig != report[field]["observation_digest"]:
                issues.append(_issue(f"{label}_evidence_stale", "stale",
                                     f"--{label} 文件内容已变化（报告记录 {report[field]['observation_digest'][:16]}…，当前 {str(rec_dig)[:16]}…）；报告已过期，请重新 classify", f"/{field}/observation_digest"))
    classification = report.get("classification") if isinstance(report, dict) else None
    checks = report.get("checks") if isinstance(report, dict) else None
    recomputed_cls = None
    if report is not None and not any(i["kind"] in ("schema", "integrity") for i in issues):
        try:
            ed, ad = report_from_embedded(report)
            recomputed_cls = build_report(ed, ad)["classification"]
        except (AppError, KeyError, TypeError):
            recomputed_cls = None
    doc: dict[str, Any] = {
        "schema": VERIFY_SCHEMA,
        "report_path": str(path),
        "id": (report.get("id") if isinstance(report, dict) and isinstance(report.get("id"), str) else None),
        "verified": not issues,
        "report_digest": (report.get("report_digest") if isinstance(report, dict) and isinstance(report.get("report_digest"), str) else None),
        "computed_report_digest": computed_report_digest,
        "classification": classification if isinstance(classification, str) else None,
        "recomputed_classification": recomputed_cls if isinstance(recomputed_cls, str) else None,
        "checks": checks if isinstance(checks, dict) else None,
        "issues": issues,
    }
    doc["verify_digest"] = digest(doc)
    return doc


def _canonical_ok(value: Any) -> bool:
    try:
        digest(value)
        return True
    except CanonicalError:
        return False


_MISSING = object()


def _resolve_pointer(doc: Any, pointer: str) -> Any:
    if not isinstance(pointer, str) or not pointer.startswith("/"):
        return _MISSING
    cur = doc
    for raw in pointer.split("/")[1:]:
        token = raw.replace("~1", "/").replace("~0", "~")
        if isinstance(cur, dict):
            if token not in cur:
                return _MISSING
            cur = cur[token]
        elif isinstance(cur, list):
            if not token.isdigit() or int(token) >= len(cur):
                return _MISSING
            cur = cur[int(token)]
        else:
            return _MISSING
    return cur


def verify(ref: str, root: Path | str | None = None, expected_ref: str | None = None, actual_ref: str | None = None) -> dict:
    return verify_report(ref, root, expected_ref, actual_ref)


def show(ref: str, root: Path | str | None = None, expected_ref: str | None = None, actual_ref: str | None = None) -> dict:
    v = verify_report(ref, root, expected_ref, actual_ref)
    report: dict | None = None
    data = Path(v["report_path"]).read_bytes()
    try:
        obj = loads_strict(data)
        if isinstance(obj, dict):
            report = obj
    except JsonParseError:
        report = None
    human = render_verify(v) + "\n" + (render_report(report) if report is not None and v["verified"] else "")
    doc = {
        "schema": SHOW_SCHEMA,
        "report_path": v["report_path"],
        "verified": v["verified"],
        "id": v["id"],
        "report": report,
        "verify": v,
        "human": human.strip(),
    }
    doc["show_digest"] = digest(doc)
    return doc


def list_reports(root: Path | str | None = None) -> dict:
    rootp = Path(root).expanduser().resolve() if root else default_root()
    rdir = rootp / REPORTS_REL
    files = sorted(p for p in rdir.glob("*.json") if p.is_file()) if rdir.is_dir() else []
    rows: list[dict] = []
    for f in files:
        try:
            v = verify_report(str(f.resolve()), rootp)
        except AppError as exc:
            rows.append({"report_path": _display_path(f, rootp), "id": None, "valid": False, "state": None,
                         "classification": None, "receipt_id": None, "report_digest": None, "issue_codes": [exc.code]})
            continue
        state = None
        classification = v["classification"]
        receipt_id = None
        if v["verified"]:
            try:
                rep = loads_strict(f.read_bytes())
                state = rep.get("state")
                classification = rep.get("classification")
                receipt_id = rep.get("expected", {}).get("receipt_id")
            except (JsonParseError, AttributeError):
                pass
        rows.append({"report_path": _display_path(f, rootp), "id": v["id"], "valid": v["verified"], "state": state,
                     "classification": classification, "receipt_id": receipt_id, "report_digest": v["report_digest"],
                     "issue_codes": [i["code"] for i in v["issues"]]})
    counts = {"reports": len(rows), "valid": sum(1 for r in rows if r["valid"]), "invalid": sum(1 for r in rows if not r["valid"])}
    doc: dict[str, Any] = {"schema": LIST_SCHEMA, "root": str(rootp), "reports": rows, "counts": counts}
    doc["list_digest"] = digest(doc)
    return doc


def failure_code(doc: dict) -> str | None:
    """verify/show 文档 → None（verified）或 NF-RFR-002/003/004（按 issues[].kind 优先级 usage>schema>integrity>stale）。"""
    v = doc.get("verify") if isinstance(doc, dict) and doc.get("schema") == SHOW_SCHEMA else doc
    if not isinstance(v, dict):
        return None
    issues = v.get("issues") or []
    if not issues and v.get("verified") is True:
        return None
    if not issues:
        return None
    kinds = {i.get("kind") for i in issues}
    if "usage" in kinds:
        return "NF-RFR-001"
    if "integrity" in kinds:
        return "NF-RFR-003"
    if "schema" in kinds:
        return "NF-RFR-002"
    return "NF-RFR-004"


def first_problem(doc: dict) -> str:
    v = doc.get("verify") if isinstance(doc, dict) and doc.get("schema") == SHOW_SCHEMA else doc
    for iss in (v or {}).get("issues", []):
        return f"{iss['code']} · {iss.get('path', '-')} · {iss['message']}"
    return "report verified" if (v or {}).get("verified") else "report invalid"


# --------------------------------------------------------------------------- human rendering
def _mark(c: dict) -> str:
    if not c["observed"]:
        return "unobserved"
    return "match" if c["match"] else f"diff({len(c['diffs'])})"


def render_report(report: dict) -> str:
    cls = report["classification"]
    e = report["expected"]
    a = report["actual"]
    c = report["checks"]
    lines = [
        "复现失败归因 · " + report["id"] + " · state=" + report["state"] + " · classification=" + (cls if cls else "none（reproduced 复现成功）"),
        "  summary: " + report["summary"],
        "  expected: receipt=" + e["receipt_id"] + " · digest=" + e["digest"] + " · observation=" + e["observation_id"],
        "  actual:   build=" + a["build_id"] + " · observation=" + a["observation_id"],
        "  checks: inputs=" + _mark(c["inputs"]) + " · recipe_lock=" + _mark(c["recipe_lock"])
        + " · environment=" + _mark(c["environment"]) + " · outputs=" + _mark(c["outputs"])
        + " · repeat_builds=" + ("declared=" + str(c["repeat_builds"]["declared"]) + " " + ("match" if c["repeat_builds"]["match"] else "diff")) ,
    ]
    for dim in DIMENSIONS:
        for d in c[dim]["diffs"]:
            lines.append("  diff[" + dim + "] " + d["path"] + " · expected=" + _fmt_value(d.get("expected")) + " · actual=" + _fmt_value(d.get("actual")))
    for d in c["repeat_builds"]["diffs"]:
        lines.append("  diff[repeat_builds] " + d["path"] + " · expected=" + _fmt_value(d.get("expected")) + " · actual=" + _fmt_value(d.get("actual")))
    lines.append("  贡献者 contributors: " + (", ".join(report["contributors"]) if report["contributors"] else "-"))
    lines.append("  依据 basis:")
    for i, b in enumerate(report["basis"]):
        lines.append("    " + str(i) + ". " + b + "  [evidence " + (report["evidence_refs"][i] if i < len(report["evidence_refs"]) else "-") + "]")
    lines.append("  动作 actions:")
    if not report["actions"]:
        lines.append("    (无：复现成功，无需动作)")
    for i, act in enumerate(report["actions"]):
        lines.append("    " + str(i + 1) + ". [" + act["kind"] + "] " + act["title"] + " — " + act["description"]
                     + ((" · command: " + act["command"]) if act.get("command") else ""))
    lines.append("report_digest=" + report["report_digest"])
    return "\n".join(lines)


def render_verify(v: dict) -> str:
    mark = "✓ verified" if v["verified"] else "✗ invalid"
    lines = [
        "repro-failure verify " + mark + " · id=" + str(v.get("id")) + " · classification=" + str(v.get("classification"))
        + " · report_digest=" + str(v.get("report_digest")),
        "  report=" + v["report_path"],
    ]
    for iss in v["issues"]:
        lines.append("  ! [" + iss["kind"] + "] " + iss["code"] + " · " + str(iss.get("path", "-")) + " · " + iss["message"])
    lines.append("verify_digest=" + v["verify_digest"])
    return "\n".join(lines)


def render_show(doc: dict) -> str:
    lines = ["repro-failure show · report=" + doc["report_path"] + " · verified=" + ("true" if doc["verified"] else "false")]
    lines.append(render_verify(doc["verify"]))
    if doc.get("human"):
        lines.append(doc["human"])
    lines.append("show_digest=" + doc["show_digest"])
    return "\n".join(lines)


def render_list(doc: dict) -> str:
    c = doc["counts"]
    lines = ["repro-failure list · reports=" + str(c["reports"]) + " · valid=" + str(c["valid"]) + " · invalid=" + str(c["invalid"])]
    for row in doc["reports"]:
        lines.append("  " + ("valid" if row["valid"] else "INVALID") + " · " + str(row["id"]) + " · state=" + str(row["state"])
                     + " · classification=" + str(row["classification"]) + " · " + row["report_path"]
                     + ((" · issues=" + ",".join(row["issue_codes"])) if row["issue_codes"] else ""))
    lines.append("list_digest=" + doc["list_digest"])
    return "\n".join(lines)
