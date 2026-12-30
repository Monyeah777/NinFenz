"""V6-65 能力索引自动生成（nf-capability-index/1）。

单一真源 = app/capability-registry.json（nf-capability-registry/1）。本模块只读 registry /
golden 写例 / verified-examples 捕获夹具，确定性生成：
  - app/capability-index.json     机器可读全 op 索引（name/kind/read_write/description/
                                  input_schema info/example/digest/llms 指针/groups）
  - llms.txt 的生成区（<!-- nf-capability-index:begin --> ... end）
  - docs/agent/AGENT_START.md 的生成区
不手抄 op 名单：ops 全量来自 registry 当前 entries，新增/删除 op 后 --check 报过期，
--write 自动纳入；无时间戳（确定性 digest）。

CLI（stdlib）：python scripts/nf_capability_index.py --write | --check | --show | --verify |
               --search <kw> [--json] [--repo <path>]；也由 `nf capability-index show|search|verify` 暴露（只读）。
"""
from __future__ import annotations

import argparse
import copy
import hashlib
import json
import os
import re
import sys
import tempfile
from pathlib import Path
from typing import Any

from .canonical import CanonicalError, canonical_bytes

INDEX_SCHEMA = "nf-capability-index/1"
EXAMPLES_SCHEMA = "nf-capability-index-examples/1"
REGISTRY_SCHEMA = "nf-capability-registry/1"
REGISTRY_REL = "app/capability-registry.json"
GOLDEN_REL = "app/fixtures/capability-golden/write-examples.json"
EXAMPLES_REL = "app/fixtures/capability-index/verified-examples.json"
INDEX_REL = "app/capability-index.json"
SCHEMA_REL = "app/schema/capability-index/nf-capability-index.schema.json"
LLMS_REL = "llms.txt"
AGENT_START_REL = "docs/agent/AGENT_START.md"
LLMS_BEGIN = "<!-- nf-capability-index:begin -->"
LLMS_END = "<!-- nf-capability-index:end -->"
OP_NAME_RE = re.compile(r"^[a-z][a-z0-9-]{1,63}$")
MAX_ENTRIES = 20000
MAX_FILE_BYTES = 64 * 1024 * 1024
DEFAULT_REPO = Path(__file__).resolve().parents[3]


class CapIndexError(Exception):
    """能力索引失败：code=CI-*（细码），message/fix/path 可读。"""

    def __init__(self, code: str, message: str, fix: str = "", path: str | None = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.fix = fix
        self.path = path


def _sha_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _sha(value: Any) -> str:
    return hashlib.sha256(canonical_bytes(value)).hexdigest()


def _issue(code: str, message: str, path: str = "$", fix: str = "") -> dict:
    return {"code": code, "severity": "error", "path": path, "message": message,
            "fix": fix or "运行 python scripts/nf_capability_index.py --write 重生成后复核"}


def _read_json(path: Path, rel: str, what: str) -> Any:
    if not path.is_file():
        raise CapIndexError("CI-REG-MISSING", "%s 不存在：%s" % (what, rel),
                            "确认仓库根正确（--repo）且该文件已提交", rel)
    try:
        raw = path.read_bytes()
    except OSError as exc:
        raise CapIndexError("CI-REG-IO", "%s 不可读：%s（%s）" % (what, rel, exc), "检查文件权限/路径", rel) from exc
    if len(raw) > MAX_FILE_BYTES:
        raise CapIndexError("CI-REG-TOOBIG", "%s 超过 %d 字节上限：%s" % (what, MAX_FILE_BYTES, rel), "核对是否放错文件", rel)
    try:
        return json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise CapIndexError("CI-REG-JSON", "%s 不是合法 UTF-8 JSON：%s（%s）" % (what, rel, exc),
                            "修复 registry JSON 语法后重跑", rel) from exc


def load_registry(repo: Path) -> tuple[dict, str]:
    """读 + 校验 registry；返回 (doc, recomputed registry_digest)。坏 registry fail-closed。"""
    doc = _read_json(Path(repo) / REGISTRY_REL, REGISTRY_REL, "能力注册表")
    if not isinstance(doc, dict) or doc.get("schema") != REGISTRY_SCHEMA:
        raise CapIndexError("CI-REG-SCHEMA", "能力注册表顶层 schema 必须是 %s" % REGISTRY_SCHEMA,
                            "修复 registry schema 字段后重跑", REGISTRY_REL)
    entries = doc.get("entries")
    if not isinstance(entries, list) or not entries:
        raise CapIndexError("CI-REG-SCHEMA", "能力注册表 entries 必须是非空数组", "修复 entries 后重跑", REGISTRY_REL)
    if len(entries) > MAX_ENTRIES:
        raise CapIndexError("CI-REG-TOOBIG", "能力注册表 entries=%d 超过上限 %d" % (len(entries), MAX_ENTRIES),
                            "索引只承载注册表全量；超限请拆分 registry", REGISTRY_REL)
    seen: set[str] = set()
    for i, entry in enumerate(entries):
        if not isinstance(entry, dict):
            raise CapIndexError("CI-REG-ENTRY", "entries[%d] 不是对象" % i, "修复 registry entry 形状", "%s#/entries/%d" % (REGISTRY_REL, i))
        name = entry.get("name")
        if not isinstance(name, str) or not OP_NAME_RE.match(name):
            raise CapIndexError("CI-REG-NAME", "entries[%d].name 非法：%r" % (i, name), "op 名必须匹配 ^[a-z][a-z0-9-]{1,63}$", "%s#/entries/%d" % (REGISTRY_REL, i))
        if name in seen:
            raise CapIndexError("CI-REG-NAME", "entries 中 op 名重复：%s" % name, "去重后再生成", "%s#/entries/%d" % (REGISTRY_REL, i))
        seen.add(name)
        if not isinstance(entry.get("summary"), str):
            raise CapIndexError("CI-REG-ENTRY", "%s.summary 必须是字符串" % name, "修复 entry.summary", "%s#/entries/%d/summary" % (REGISTRY_REL, i))
        schema = entry.get("input_schema")
        if not isinstance(schema, dict) or schema.get("type") != "object" or not isinstance(schema.get("properties"), dict):
            raise CapIndexError("CI-REG-ENTRY", "%s.input_schema 必须是 type=object 且含 properties" % name, "修复 input_schema", "%s#/entries/%d/input_schema" % (REGISTRY_REL, i))
        ann = entry.get("annotations")
        if not isinstance(ann, dict) or not isinstance(ann.get("readOnlyHint"), bool):
            raise CapIndexError("CI-REG-ENTRY", "%s.annotations.readOnlyHint 必须是 bool" % name, "修复 annotations", "%s#/entries/%d/annotations" % (REGISTRY_REL, i))
    body = {k: v for k, v in doc.items() if k != "registry_digest"}
    want = _sha(body)
    declared = doc.get("registry_digest")
    if declared != want:
        raise CapIndexError("CI-REG-DIGEST", "registry_digest 不符：声明 %r != 复算 %s" % (declared, want),
                            "registry 被改但 digest 未重算；修 registry 或重算 registry_digest 后重跑 --write", REGISTRY_REL)
    return doc, want


def load_examples(repo: Path) -> dict | None:
    """读 verified-examples 捕获夹具；缺失/坏 JSON/schema 不符 → None（调用方 fail-closed 报 issue）。"""
    repo = Path(repo)
    path = repo / EXAMPLES_REL
    if not path.is_file():
        return None
    try:
        raw = path.read_bytes()
    except OSError:
        return None
    if len(raw) > MAX_FILE_BYTES:
        return None
    try:
        doc = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None
    if not isinstance(doc, dict) or doc.get("schema") != EXAMPLES_SCHEMA:
        return None
    ex = doc.get("examples")
    return ex if isinstance(ex, dict) else None


def _raw_sha(repo: Path, rel: str) -> str | None:
    try:
        return hashlib.sha256((Path(repo) / rel).read_bytes()).hexdigest()
    except OSError:
        return None


def _domain(name: str) -> str:
    return name.split("-", 1)[0]


def _schema_info(entry: dict, idx: int) -> dict:
    schema = entry.get("input_schema") or {}
    props = schema.get("properties") if isinstance(schema.get("properties"), dict) else {}
    out_props: dict[str, dict] = {}
    for key in sorted(props):
        p = props.get(key)
        if not isinstance(p, dict):
            out_props[key] = {"type": None}
            continue
        info: dict[str, Any] = {"type": p.get("type")}
        for opt in ("enum", "default", "pattern", "minimum", "maximum"):
            if opt in p:
                info[opt] = p.get(opt)
        out_props[key] = info
    return {
        "ref": "app/capability-registry.json#/entries/%d/input_schema" % idx,
        "sha256": _sha(schema),
        "required": list(schema.get("required") or []),
        "property_count": len(out_props),
        "properties": out_props,
    }


def _region_line(prefix: str, body: str) -> str:
    return "- %s%s" % (prefix, body)


def render_llms_region(info: dict) -> str:
    c = info["counts"]
    domains = " · ".join("%s=%d" % (g["domain"], g["count"]) for g in info["groups"])
    lines = [
        LLMS_BEGIN,
        "## 能力索引（生成物 · 禁手改）",
        "",
        "> 本区由 `scripts/nf_capability_index.py --write` 从 `app/capability-registry.json` 自动生成；禁手改。",
        "- 源：`%s`（%s）· version=%s · entries=%d · registry_digest=%s" % (
            REGISTRY_REL, REGISTRY_SCHEMA, info["registry"]["version"], c["ops"], info["registry_digest"]),
        "- 索引：`%s`（%s）· index_id=%s · index_digest=%s" % (
            INDEX_REL, INDEX_SCHEMA, info["index_id"], info["index_digest"]),
        "- schema：`%s`" % SCHEMA_REL,
        "- 重建/校验：`python scripts/nf_capability_index.py --write` · `--check` · `--verify`；CLI 只读面：`nf capability-index show|search|verify`。",
        "- 取用：按 `ops[].name` 取 `input_schema.required/properties` 与 `example`；example.input 里 `$TMP` → 临时 root（`$REPO` → 仓库根），用 `nf_app.core.call(op, input)` 实跑；result 递归把临时 root 还原为 `$TMP` 后 canonical sha256 == `example.expected_digest`。无 example 的 op 为 `example: null`（未抽样，不声称可跑）。",
        "- 计数：ops=%d（read=%d / write=%d）· groups=%d · 可跑例子=%d 个 op（read=%d / write=%d）" % (
            c["ops"], c["read"], c["write"], c["groups"], c["examples"], c["read_examples"], c["write_examples"]),
        "- 域（自动分组）：%s" % domains,
        "- 搜索：`python scripts/nf_capability_index.py --search <关键词>` / `nf capability-index search <关键词>`；明细只在 `%s`，本区不手抄 op 清单。" % INDEX_REL,
        LLMS_END,
    ]
    return "\n".join(lines)


def render_agent_region(info: dict) -> str:
    c = info["counts"]
    return "\n".join([
        LLMS_BEGIN,
        "## 八、能力索引（生成物 · 禁手改）",
        "",
        "> 由 `scripts/nf_capability_index.py --write` 自动生成；本区不是手写清单。",
        "- 机器可读全量能力索引：`%s`（%s）· index_id=%s · index_digest=%s" % (INDEX_REL, INDEX_SCHEMA, info["index_id"], info["index_digest"]),
        "- 源：`%s` · entries=%d · registry_digest=%s" % (REGISTRY_REL, c["ops"], info["registry_digest"]),
        "- 检索/校验（只读）：`nf capability-index show [--op <name>]` · `nf capability-index search <关键词>` · `nf capability-index verify`",
        "- 一键重建：`python scripts/nf_capability_index.py --write`；过期检查：`--check`。",
        "- 可跑例子：%d 个 op（read=%d / write=%d），见 ops[].example；其余 op 的 example 为 null（未抽样）。" % (c["examples"], c["read_examples"], c["write_examples"]),
        LLMS_END,
    ])


def extract_region(text: str) -> str | None:
    i = text.find(LLMS_BEGIN)
    j = text.find(LLMS_END)
    if i < 0 or j < 0 or j < i:
        return None
    return text[i:j + len(LLMS_END)]


def _replace_region(text: str, region: str) -> str:
    i = text.find(LLMS_BEGIN)
    j = text.find(LLMS_END)
    if i >= 0 or j >= 0:
        if i < 0 or j < 0 or j < i:
            raise CapIndexError("CI-REGION-MARKERS", "生成区标记不成对（只有 begin 或只有 end）",
                                "修复/删除不成对的 nf-capability-index 标记后重跑 --write")
        return text[:i] + region + text[j + len(LLMS_END):]
    if text and not text.endswith("\n"):
        text += "\n"
    return text + ("\n" if text else "") + region + "\n"


def build(repo: Path) -> dict:
    """从当前 registry + 已验证例子夹具构建期望 index / llms 区 / AGENT_START 区。不写盘。"""
    repo = Path(repo)
    doc, reg_digest = load_registry(repo)
    entries = doc["entries"]
    fixture = load_examples(repo)
    issues: list[dict] = []
    if fixture is None:
        fixture = {}
        issues.append(_issue("CI-EXAMPLES-FIXTURE-MISSING", "已验证例子夹具缺失或非法：%s（schema 必须为 %s）" % (EXAMPLES_REL, EXAMPLES_SCHEMA),
                             EXAMPLES_REL, "恢复夹具，或运行 python scripts/nf_capability_index.py --capture-examples 重新捕获后 --write"))
    golden_path = repo / GOLDEN_REL
    golden_examples: dict = {}
    golden_raw_sha = _raw_sha(repo, GOLDEN_REL)
    if golden_path.is_file():
        try:
            gdoc = json.loads(golden_path.read_text(encoding="utf-8"))
            if isinstance(gdoc, dict) and isinstance(gdoc.get("examples"), dict):
                golden_examples = gdoc["examples"]
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            golden_examples = {}
    ops: list[dict] = []
    for idx, entry in enumerate(entries):
        name = entry["name"]
        ann = entry.get("annotations") or {}
        rw = "read" if ann.get("readOnlyHint") is True else "write"
        example = None
        status = "not_included"
        fx = fixture.get(name)
        if isinstance(fx, dict):
            source = fx.get("source")
            ex_name = fx.get("example_name")
            rows = None
            if source == "captured-golden":
                rows = golden_examples.get(name) if isinstance(golden_examples, dict) else None
            elif source == "registry":
                rows = entry.get("examples")
            found = None
            if isinstance(rows, list):
                for row in rows:
                    if isinstance(row, dict) and row.get("name") == ex_name and isinstance(row.get("input"), dict):
                        found = row
                        break
            if found is None:
                status = "missing"
                issues.append(_issue("CI-EXAMPLE-MISSING",
                                     "op %s 的已验证例子 %r（来源 %s）在当前 registry/golden 中找不到" % (name, ex_name, source),
                                     "ops[%s].example" % name,
                                     "恢复该例子，或从 %s 移除 %s 后重跑 --write" % (EXAMPLES_REL, name)))
            else:
                got_digest = _sha(found["input"])
                want_src = fx.get("source_input_digest")
                if want_src != got_digest:
                    issues.append(_issue("CI-EXAMPLE-SOURCE-CHANGED",
                                         "op %s 的源例子 input 已变（fixture source_input_digest=%s，当前=%s）" % (name, str(want_src)[:12], got_digest[:12]),
                                         "ops[%s].example" % name,
                                         "例子源变了：重新捕获（python scripts/nf_capability_index.py --capture-examples）并复核"))
                prepared = fx.get("input")
                expected = fx.get("expected_digest")
                if not isinstance(prepared, dict) or not isinstance(expected, str) or len(expected) != 64:
                    status = "missing"
                    issues.append(_issue("CI-EXAMPLE-MISSING", "op %s 的 verified-examples 缺 prepared input / 有效 expected_digest" % name,
                                         "ops[%s].example" % name, "重新捕获例子"))
                else:
                    input_digest = _sha(prepared)
                    if fx.get("input_digest") != input_digest:
                        issues.append(_issue("CI-EXAMPLE-SOURCE-CHANGED", "op %s 的 prepared input 与 fixture input_digest 不符" % name,
                                             "ops[%s].example" % name, "重新捕获例子"))
                    setup = fx.get("setup") if isinstance(fx.get("setup"), dict) else {}
                    if rw == "read":
                        runner = "nf_app.core.call(op, input)；cwd=仓库根（只读）；input 中 $TMP→临时目录、$REPO→仓库根；result 递归还原后 sha256(canonical_bytes) == expected_digest"
                    else:
                        runner = "nf_app.core.call(op, input)；cwd=临时沙箱目录（隔离，不写仓库）；若 example.setup.copy_fixture 存在：把仓库相对 from 复制到 $TMP/root；input 中 $TMP→临时目录；result 递归还原后 sha256(canonical_bytes) == expected_digest"
                    status = "verified"
                    example = {
                        "id": "%s::%s" % (name, ex_name),
                        "op": name,
                        "kind": rw,
                        "example_name": ex_name,
                        "source": source,
                        "input": copy.deepcopy(prepared),
                        "input_digest": input_digest,
                        "setup": copy.deepcopy(setup),
                        "expect_ok": True,
                        "expect_exit": 0,
                        "expected_digest": expected,
                        "normalize": ["$TMP", "$REPO"],
                        "runner": runner,
                    }
        ops.append({
            "name": name,
            "title": entry.get("title", name),
            "kind": rw,
            "read_write": rw,
            "domain": _domain(name),
            "description": entry.get("summary", ""),
            "summary": entry.get("summary", ""),
            "capability": entry.get("capability"),
            "side_effect": entry.get("side_effect"),
            "consent_required": bool(entry.get("consent_required", False)),
            "status": entry.get("status"),
            "deprecated": bool(entry.get("deprecated", False)),
            "annotations": ann,
            "input_schema": _schema_info(entry, idx),
            "example": example,
            "example_status": status,
            "digest": _sha(entry),
            "llms": {"path": LLMS_REL, "anchor": "capability-index", "marker": LLMS_BEGIN},
        })
    ops.sort(key=lambda o: o["name"])
    grouped: dict[str, list[dict]] = {}
    for o in ops:
        grouped.setdefault(o["domain"], []).append(o)
    groups = []
    for domain in sorted(grouped):
        rows = grouped[domain]
        groups.append({
            "domain": domain,
            "count": len(rows),
            "read": sum(1 for o in rows if o["kind"] == "read"),
            "write": sum(1 for o in rows if o["kind"] == "write"),
            "ops": [o["name"] for o in rows],
        })
    counts = {
        "ops": len(ops),
        "read": sum(1 for o in ops if o["kind"] == "read"),
        "write": sum(1 for o in ops if o["kind"] == "write"),
        "groups": len(groups),
        "examples": sum(1 for o in ops if o["example"] is not None),
        "read_examples": sum(1 for o in ops if o["example"] is not None and o["kind"] == "read"),
        "write_examples": sum(1 for o in ops if o["example"] is not None and o["kind"] == "write"),
        "examples_missing": sum(1 for o in ops if o["example_status"] == "missing"),
        "ops_without_example": sum(1 for o in ops if o["example"] is None),
    }
    fx_count = sum(1 for name, row in fixture.items() if isinstance(row, dict) and name in {e["name"] for e in entries})
    base = {
        "schema": INDEX_SCHEMA,
        "generator": {"path": "scripts/nf_capability_index.py", "module": "app/cli/nf_app/capability_index.py", "version": "1"},
        "generated_from": {
            "registry": {"path": REGISTRY_REL, "schema": REGISTRY_SCHEMA, "version": doc.get("version"),
                         "entries": len(entries), "digest": reg_digest},
            "golden": {"path": GOLDEN_REL, "sha256": golden_raw_sha},
            "examples": {"path": EXAMPLES_REL, "sha256": _raw_sha(repo, EXAMPLES_REL), "schema": EXAMPLES_SCHEMA, "count": fx_count},
            "schema": {"path": SCHEMA_REL, "sha256": _raw_sha(repo, SCHEMA_REL)},
        },
        "counts": counts,
        "llms": {"path": LLMS_REL, "marker": "nf-capability-index", "begin": LLMS_BEGIN, "end": LLMS_END},
        "agent_start": {"path": AGENT_START_REL, "marker": "nf-capability-index"},
        "groups": groups,
        "ops": ops,
    }
    digest = _sha(base)
    index_id = "ci_" + digest[:16]
    info = {"counts": counts, "groups": groups, "index_id": index_id, "index_digest": digest,
            "registry": base["generated_from"]["registry"], "registry_digest": reg_digest}
    llms_region = render_llms_region(info)
    agent_region = render_agent_region(info)
    region_sha = _sha_text(llms_region)
    final = {"schema": INDEX_SCHEMA, "index_id": index_id, "index_digest": digest}
    for k in ("generator", "generated_from", "counts"):
        final[k] = base[k]
    final["llms"] = dict(base["llms"], region_sha256=region_sha, region_lines=len(llms_region.splitlines()), region_bytes=len(llms_region.encode("utf-8")))
    final["agent_start"] = dict(base["agent_start"], region_sha256=_sha_text(agent_region))
    final["groups"] = groups
    final["ops"] = ops
    return {"index": final, "index_digest": digest, "index_id": index_id,
            "registry_digest": reg_digest, "llms_region": llms_region, "agent_region": agent_region,
            "counts": counts, "issues": issues, "expected_names": [o["name"] for o in ops]}


def index_digest_of(doc: dict) -> str:
    """index_digest = sha256(canonical(doc 去掉 index_digest 与 llms.region_sha256/region_lines/region_bytes, agent_start.region_sha256))。"""
    body = copy.deepcopy(doc)
    body.pop("index_digest", None)
    body.pop("index_id", None)
    llms = body.get("llms")
    if isinstance(llms, dict):
        for k in ("region_sha256", "region_lines", "region_bytes"):
            llms.pop(k, None)
    agent = body.get("agent_start")
    if isinstance(agent, dict):
        agent.pop("region_sha256", None)
    return _sha(body)


def _atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".cidx-", dir=str(path.parent))
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(text.encode("utf-8"))
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _dump_index(doc: dict) -> str:
    return json.dumps(doc, ensure_ascii=False, sort_keys=True, indent=1) + "\n"


def write(repo: Path) -> dict:
    """一键重生成 app/capability-index.json + llms.txt 生成区 + AGENT_START 生成区。"""
    repo = Path(repo)
    out = build(repo)
    if out["issues"]:
        first = out["issues"][0]
        raise CapIndexError("CI-BUILD-ISSUES", "生成中止（%d 个问题）：[%s] %s" % (len(out["issues"]), first["code"], first["message"]),
                            first.get("fix", "按 issues 修复后重跑 --write"), first.get("path"))
    changed: list[str] = []
    index_path = repo / INDEX_REL
    index_text = _dump_index(out["index"])
    if not index_path.is_file() or index_path.read_text(encoding="utf-8") != index_text:
        _atomic_write_text(index_path, index_text)
        changed.append(INDEX_REL)
    for rel, region in ((LLMS_REL, out["llms_region"]), (AGENT_START_REL, out["agent_region"])):
        p = repo / rel
        old = p.read_text(encoding="utf-8") if p.is_file() else ""
        new = _replace_region(old, region)
        if new != old:
            _atomic_write_text(p, new)
            changed.append(rel)
    return {"ok": True, "written": [INDEX_REL, LLMS_REL, AGENT_START_REL], "changed": changed,
            "index_id": out["index_id"], "index_digest": out["index_digest"],
            "registry_digest": out["registry_digest"], "counts": out["counts"],
            "llms_region_sha256": out["index"]["llms"]["region_sha256"]}


def _diff_report(repo: Path, built: dict, mode: str, schema_check: bool = False) -> dict:
    repo = Path(repo)
    issues: list[dict] = list(built["issues"])
    expected = built["index"]
    report: dict[str, Any] = {
        "schema": "nf-capability-index-verify/1", "mode": mode, "ok": False, "stale": False,
        "index_path": INDEX_REL, "registry_path": REGISTRY_REL,
        "registry_digest": built["registry_digest"], "index_digest": None,
        "expected_index_digest": built["index_digest"], "expected_index_id": built["index_id"],
        "counts": {"expected_ops": built["counts"]["ops"], "stored_ops": None},
        "issues": issues,
    }
    index_path = repo / INDEX_REL
    stored = None
    if not index_path.is_file():
        issues.append(_issue("CI-INDEX-MISSING", "能力索引不存在：%s" % INDEX_REL, INDEX_REL))
    else:
        try:
            stored = json.loads(index_path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            issues.append(_issue("CI-INDEX-INVALID", "能力索引不是合法 UTF-8 JSON：%s" % exc, INDEX_REL))
            stored = None
    if isinstance(stored, dict):
        report["index_digest"] = stored.get("index_digest")
        sop = stored.get("ops")
        if isinstance(sop, list):
            report["counts"]["stored_ops"] = len(sop)
        if stored.get("schema") != INDEX_SCHEMA:
            issues.append(_issue("CI-INDEX-INVALID", "能力索引 schema 必须是 %s（实际 %r）" % (INDEX_SCHEMA, stored.get("schema")), INDEX_REL))
        if schema_check:
            try:
                import jsonschema  # noqa: PLC0415
                schema_path = repo / SCHEMA_REL
                schema = json.loads(schema_path.read_text(encoding="utf-8"))
                errs = sorted(jsonschema.Draft202012Validator(schema).iter_errors(stored), key=lambda e: list(e.absolute_path))
                for e in errs[:20]:
                    issues.append(_issue("CI-SCHEMA-INVALID", "schema 校验失败：%s" % e.message,
                                         "/".join(str(x) for x in e.absolute_path) or "$"))
            except ImportError:
                report["schema_checked"] = False
            except (OSError, ValueError) as exc:
                issues.append(_issue("CI-SCHEMA-INVALID", "无法读取索引 schema：%s" % exc, SCHEMA_REL))
        sreg = (stored.get("generated_from") or {}).get("registry") if isinstance(stored.get("generated_from"), dict) else None
        sdig = sreg.get("digest") if isinstance(sreg, dict) else None
        if sdig != built["registry_digest"]:
            issues.append(_issue("CI-STALE-REGISTRY", "索引的 registry_digest=%s 与当前 registry 复算=%s 不一致" % (str(sdig)[:16], built["registry_digest"][:16]),
                                 INDEX_REL, "registry 已变化：运行 --write 重生成"))
        if isinstance(sop, list):
            stored_by = {o.get("name"): o for o in sop if isinstance(o, dict) and isinstance(o.get("name"), str)}
            expected_by = {o["name"]: o for o in expected["ops"]}
            added = sorted(set(expected_by) - set(stored_by))
            removed = sorted(set(stored_by) - set(expected_by))
            changed = sorted(n for n in set(expected_by) & set(stored_by) if _sha(stored_by[n]) != _sha(expected_by[n]))
            if added:
                issues.append(_issue("CI-STALE-OPS-ADDED", "registry 新增 op 未进入索引：%s" % ", ".join(added[:20]), "ops", "运行 --write 重生成"))
            if removed:
                issues.append(_issue("CI-STALE-OPS-REMOVED", "registry 已无此 op 但索引仍有：%s" % ", ".join(removed[:20]), "ops", "运行 --write 重生成"))
            if changed:
                issues.append(_issue("CI-STALE-OPS-CHANGED", "op 条目与当前 registry 不一致：%s" % ", ".join(changed[:20]), "ops", "运行 --write 重生成"))
            report["ops"] = {"added": added[:50], "removed": removed[:50], "changed": changed[:50]}
        recomputed = index_digest_of(stored)
        if stored.get("index_digest") != recomputed:
            issues.append(_issue("CI-TAMPER-DIGEST", "index_digest 复算不符：声明 %s != 复算 %s" % (str(stored.get("index_digest"))[:16], recomputed[:16]),
                                 "index_digest", "索引被改或生成器变更：用 --write 重生成（不要手改生成物）"))
        try:
            same_doc = canonical_bytes(stored) == canonical_bytes(expected)
        except CanonicalError:
            same_doc = False
        if not same_doc:
            issues.append(_issue("CI-STALE-INDEX", "能力索引与当前 registry/生成器产物不一致（过期或被改）", INDEX_REL))
        llms = stored.get("llms") if isinstance(stored.get("llms"), dict) else {}
        agent = stored.get("agent_start") if isinstance(stored.get("agent_start"), dict) else {}
    else:
        llms = {}
        agent = {}
    text = ""
    lp = repo / LLMS_REL
    if lp.is_file():
        text = lp.read_text(encoding="utf-8")
    actual = extract_region(text)
    if actual is None:
        issues.append(_issue("CI-STALE-LLMS-MISSING", "llms.txt 缺生成区标记（%s ... %s）" % (LLMS_BEGIN, LLMS_END), LLMS_REL, "运行 --write 重生成"))
    else:
        if actual != built["llms_region"]:
            issues.append(_issue("CI-STALE-LLMS", "llms.txt 生成区与当前 registry 期望不一致（过期或被改）", LLMS_REL, "运行 --write 重生成；禁手改生成区"))
        if isinstance(stored, dict) and isinstance(llms, dict) and llms.get("region_sha256") != _sha_text(actual):
            issues.append(_issue("CI-TAMPER-LLMS-DIGEST", "索引记录的 llms.region_sha256 与 llms.txt 生成区实际摘要不符", LLMS_REL))
    ap = repo / AGENT_START_REL
    atext = ap.read_text(encoding="utf-8") if ap.is_file() else ""
    aactual = extract_region(atext)
    if aactual is None:
        issues.append(_issue("CI-STALE-AGENT-START-MISSING", "AGENT_START.md 缺生成区标记", AGENT_START_REL, "运行 --write 重生成"))
    elif aactual != built["agent_region"]:
        issues.append(_issue("CI-STALE-AGENT-START", "AGENT_START.md 生成区与当前 registry 期望不一致（过期或被改）", AGENT_START_REL, "运行 --write 重生成"))
    if isinstance(stored, dict) and isinstance(agent, dict) and agent.get("region_sha256") != _sha_text(aactual or ""):
        issues.append(_issue("CI-TAMPER-AGENT-DIGEST", "索引记录的 agent_start.region_sha256 与实际生成区不符", AGENT_START_REL))
    report["issues"] = issues
    report["ok"] = len(issues) == 0
    report["stale"] = not report["ok"]
    return report


def check(repo: Path = DEFAULT_REPO) -> dict:
    repo = Path(repo)
    if not repo.is_dir():
        return {"schema": "nf-capability-index-verify/1", "mode": "check", "ok": False, "stale": True,
                "issues": [_issue("CI-REPO-MISSING", "仓库根不存在：%s" % repo, str(repo), "给出存在的 --repo 路径")],
                "registry_digest": None, "index_digest": None, "expected_index_digest": None, "counts": {}}
    try:
        built = build(repo)
    except CapIndexError as exc:
        return {"schema": "nf-capability-index-verify/1", "mode": "check", "ok": False, "stale": True,
                "issues": [_issue(exc.code, exc.message, exc.path or "$", exc.fix or "修复 registry 后重跑 --write")],
                "registry_digest": None, "index_digest": None, "expected_index_digest": None, "counts": {}}
    return _diff_report(repo, built, "check", schema_check=False)


def verify(repo: Path = DEFAULT_REPO) -> dict:
    repo = Path(repo)
    if not repo.is_dir():
        return {"schema": "nf-capability-index-verify/1", "mode": "verify", "ok": False, "stale": True,
                "issues": [_issue("CI-REPO-MISSING", "仓库根不存在：%s" % repo, str(repo), "给出存在的 --repo 路径")],
                "registry_digest": None, "index_digest": None, "expected_index_digest": None, "counts": {}}
    try:
        built = build(repo)
    except CapIndexError as exc:
        return {"schema": "nf-capability-index-verify/1", "mode": "verify", "ok": False, "stale": True,
                "issues": [_issue(exc.code, exc.message, exc.path or "$", exc.fix or "修复 registry 后重跑 --write")],
                "registry_digest": None, "index_digest": None, "expected_index_digest": None, "counts": {}}
    report = _diff_report(repo, built, "verify", schema_check=True)
    report["schema_checked"] = True
    return report


def load_index(repo: Path = DEFAULT_REPO) -> dict:
    repo = Path(repo)
    path = repo / INDEX_REL
    if not path.is_file():
        raise CapIndexError("CI-INDEX-MISSING", "能力索引不存在：%s" % INDEX_REL, "运行 python scripts/nf_capability_index.py --write", INDEX_REL)
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise CapIndexError("CI-INDEX-INVALID", "能力索引不可读/不是合法 JSON：%s" % exc, "运行 --write 重生成", INDEX_REL) from exc
    if not isinstance(doc, dict) or doc.get("schema") != INDEX_SCHEMA or not isinstance(doc.get("ops"), list):
        raise CapIndexError("CI-INDEX-INVALID", "能力索引结构非法（schema/ops）", "运行 --write 重生成", INDEX_REL)
    return doc


def _summary(doc: dict) -> dict:
    return {"schema": doc.get("schema"), "index_id": doc.get("index_id"), "index_digest": doc.get("index_digest"),
            "registry": (doc.get("generated_from") or {}).get("registry"), "counts": doc.get("counts"),
            "llms": doc.get("llms"), "agent_start": doc.get("agent_start"), "generator": doc.get("generator"),
            "groups": doc.get("groups")}


def show(repo: Path = DEFAULT_REPO, op: str | None = None, domain: str | None = None, full: bool = True) -> dict:
    doc = load_index(repo)
    body = _summary(doc)
    ops = doc["ops"]
    if op is not None:
        if not isinstance(op, str) or not OP_NAME_RE.match(op):
            raise CapIndexError("CI-OP-INVALID", "op 名非法：%r（须匹配 ^[a-z][a-z0-9-]{1,63}$）" % (op,), "用 nf capability-index search <关键词> 查合法 op 名")
        matched = [o for o in ops if o.get("name") == op]
        if not matched:
            raise CapIndexError("CI-OP-NOT-FOUND", "索引中没有 op：%s" % op, "用 nf capability-index search <关键词> 查合法 op 名")
        body["ops"] = matched
    elif domain is not None:
        if not isinstance(domain, str) or not re.match(r"^[a-z][a-z0-9]*$", domain):
            raise CapIndexError("CI-OP-INVALID", "域非法：%r" % (domain,), "域是 op 名的首段（如 capability/agent/action）")
        body["ops"] = [o for o in ops if o.get("domain") == domain]
    else:
        body["ops"] = ops if full else []
    body["ops_total"] = len(ops)
    body["ops_shown"] = len(body["ops"])
    return body


def search(repo: Path = DEFAULT_REPO, query: str = "", limit: int = 20) -> dict:
    if not isinstance(query, str) or not query.strip():
        raise CapIndexError("CI-QUERY-EMPTY", "搜索关键词不能为空", "例：nf capability-index search canonical")
    if not isinstance(limit, int) or limit <= 0 or limit > 200:
        raise CapIndexError("CI-LIMIT", "limit 必须在 1..200：%r" % (limit,), "调整 --limit")
    doc = load_index(repo)
    terms = [t.lower() for t in query.split()]
    hits = []
    for o in doc["ops"]:
        hay = " ".join([str(o.get("name", "")), str(o.get("title", "")), str(o.get("description", "")),
                        str(o.get("capability") or ""), str(o.get("domain", "")), str(o.get("kind", ""))]).lower()
        if all(t in hay for t in terms):
            hits.append(o)
    hits.sort(key=lambda o: (0 if any(t in str(o.get("name", "")).lower() for t in terms) else 1, o.get("name", "")))
    picked = hits[:limit]
    return {"schema": "nf-capability-index-search/1", "query": query, "total": len(hits), "count": len(picked),
            "limit": limit, "index_id": doc.get("index_id"), "index_digest": doc.get("index_digest"),
            "ops": [{"name": o.get("name"), "title": o.get("title"), "kind": o.get("kind"), "read_write": o.get("read_write"),
                     "domain": o.get("domain"), "capability": o.get("capability"), "description": o.get("description"),
                     "has_example": o.get("example") is not None, "example_id": (o.get("example") or {}).get("id"),
                     "llms": o.get("llms")} for o in picked]}


# --------------------------------------------------------------------------- capture verified examples
def _subst(value: Any, tmp: str, repo: Path) -> Any:
    if isinstance(value, str):
        return value.replace("$TMP", tmp).replace("$REPO", str(repo))
    if isinstance(value, list):
        return [_subst(x, tmp, repo) for x in value]
    if isinstance(value, dict):
        return {k: _subst(x, tmp, repo) for k, x in value.items()}
    return value


def _normalize(value: Any, tmp: str, repo: Path) -> Any:
    variants = [tmp, tmp.replace("\\", "/"), tmp.replace("/", "\\"), str(repo), str(repo).replace("\\", "/")]
    if isinstance(value, str):
        out = value
        for i, v in enumerate(variants):
            if not v:
                continue
            out = out.replace(v, "$TMP" if i < 3 else "$REPO")
        return out
    if isinstance(value, list):
        return [_normalize(x, tmp, repo) for x in value]
    if isinstance(value, dict):
        return {k: _normalize(x, tmp, repo) for k, x in value.items()}
    return value


def _iter_strings(v):
    if isinstance(v, str):
        yield v
    elif isinstance(v, list):
        for x in v:
            yield from _iter_strings(x)
    elif isinstance(v, dict):
        for x in v.values():
            yield from _iter_strings(x)


_ABS_PATH_RE = re.compile(r"^[A-Za-z]:[\\/]|^/|^\\\\")


def _prepare_candidate(op: str, ex_input: dict, repo: Path, kind: str) -> tuple[dict | None, dict]:
    """把 golden/registry 例子变成可安全隔离实跑的 (prepared_input, setup)；不安全 → (None, {})。

    写例绝不钉在仓库 fixture 上：引用 `app/fixtures/<x>` 的根只允许顶层 root 字符串，改成 $TMP/root
    并通过 setup.copy_fixture 在临时沙箱复制同一 fixture；含 $REPO 或绝对路径的写例直接跳过（不收录）。
    """
    raw = json.dumps(ex_input, ensure_ascii=False)
    inp = copy.deepcopy(ex_input)
    setup: dict = {}
    if kind == "write":
        if "$REPO" in raw:
            return None, {}
        if "app/fixtures" in raw:
            root = inp.get("root")
            if not (isinstance(root, str) and root.startswith("app/fixtures/")):
                return None, {}
            src = (repo / root).resolve()
            fixtures_root = (repo / "app" / "fixtures").resolve()
            if not str(src).startswith(str(fixtures_root) + os.sep) or not src.is_dir():
                return None, {}
            setup = {"copy_fixture": {"from": root, "to": "$TMP/root"}}
            inp["root"] = "$TMP/root"
    for s in _iter_strings(inp):
        if _ABS_PATH_RE.match(s):
            return None, {}
    return inp, setup


def _run_once(op: str, inp: dict, repo: Path, kind: str = "read", setup: dict | None = None) -> str | None:
    """隔离实跑一次：读例 cwd=仓库根；写例 cwd=临时沙箱（copy_fixture→$TMP/root）。返回规范化 result 的 sha256。"""
    from . import core  # noqa: PLC0415
    import shutil  # noqa: PLC0415
    repo = Path(repo)
    old_cwd = os.getcwd()
    with tempfile.TemporaryDirectory(prefix="nf-cidx-") as td:
        tmp = td.replace("\\", "/")
        sandbox = Path(td)
        try:
            (sandbox / "root").mkdir(parents=True, exist_ok=True)
            if kind == "write" and setup and isinstance(setup.get("copy_fixture"), dict):
                cf = setup["copy_fixture"]
                src = (repo / str(cf.get("from", ""))).resolve()
                if not str(src).startswith(str((repo / "app" / "fixtures").resolve()) + os.sep) or not src.is_dir():
                    return None
                shutil.copytree(src, sandbox / "root", dirs_exist_ok=True)
            req = _subst(copy.deepcopy(inp), tmp, repo)
            try:
                if kind == "write":
                    os.chdir(td)
                env = core.call(op, req, timeout=30)
            except Exception:  # noqa: BLE001 - 捕获探针：失败样本不收录
                return None
            finally:
                os.chdir(old_cwd)
            if not env.get("ok"):
                return None
            try:
                return _sha(_normalize(env.get("result"), tmp, repo))
            except CanonicalError:
                return None
        except OSError:
            return None


_CAPTURE_EXCLUDE = {"stale-recompute", "environment-save"}  # 输出含当前时间/宿主环境指纹：跨次/跨机不稳定，不收录


def capture_examples(repo: Path = DEFAULT_REPO, verbose: bool = False) -> dict:
    """实跑发现：golden 写例（每 op 首例）+ 带 examples 的只读 op；连续两次同 digest 才收录。

    写例一律在临时沙箱 cwd 运行（不写仓库）；读例只读 cwd=仓库根。不安全的写例（含 $REPO/绝对路径/非 root
    fixture 引用）跳过不收录。
    """
    repo = Path(repo)
    doc, _ = load_registry(repo)
    entries = sorted(doc["entries"], key=lambda e: e["name"])
    by_name = {e["name"]: e for e in entries}
    golden: dict = {}
    gp = repo / GOLDEN_REL
    if gp.is_file():
        try:
            gdoc = json.loads(gp.read_text(encoding="utf-8"))
            if isinstance(gdoc, dict) and isinstance(gdoc.get("examples"), dict):
                golden = gdoc["examples"]
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            golden = {}
    candidates: list[tuple[str, str, dict]] = []
    for op in sorted(golden):
        rows = golden[op]
        if isinstance(rows, list) and rows and isinstance(rows[0], dict) and isinstance(rows[0].get("input"), dict):
            candidates.append((op, "captured-golden", rows[0]))
    for e in entries:
        if e["annotations"].get("readOnlyHint") is True and isinstance(e.get("examples"), list) and e["examples"]:
            ex = e["examples"][0]
            if isinstance(ex, dict) and isinstance(ex.get("input"), dict):
                candidates.append((e["name"], "registry", ex))
    picked: dict[str, dict] = {}
    tried = 0
    for op, source, ex in candidates:
        if op not in by_name:
            continue
        kind = "read" if by_name[op]["annotations"].get("readOnlyHint") is True else "write"
        if op in _CAPTURE_EXCLUDE:
            if verbose:
                print("capture %-28s %-16s skip-nondeterministic" % (op, source), file=sys.stderr)
            continue
        prepared, setup = _prepare_candidate(op, ex["input"], repo, kind)
        if prepared is None:
            if verbose:
                print("capture %-28s %-16s skip-unsafe", op, source, file=sys.stderr)
            continue
        tried += 1
        a = _run_once(op, prepared, repo, kind, setup)
        b = _run_once(op, prepared, repo, kind, setup) if a else None
        if verbose:
            print("capture %-28s %-16s %s" % (op, source, "STABLE" if a and a == b else "skip"), file=sys.stderr)
        if a and a == b:
            picked[op] = {"example_name": ex.get("name"), "source": source,
                          "source_input_digest": _sha(ex["input"]),
                          "input": prepared, "input_digest": _sha(prepared),
                          "setup": setup, "expected_digest": a, "expect_ok": True, "expect_exit": 0}
    out = {"schema": EXAMPLES_SCHEMA,
           "note": "V6-65 验证过的可跑例子捕获：只读例 cwd=仓库根、$TMP→临时目录；写例 cwd=临时沙箱（不写仓库），setup.copy_fixture.from 先复制到 $TMP/root；nf_app.core.call(op, input) 后 result 递归还原为 $TMP/$REPO 并取 canonical sha256 == expected_digest。连续两次实跑同 digest 才收录；抽样非全 op。由 python scripts/nf_capability_index.py --capture-examples 生成。",
           "runner": "nf_app.core.call", "count": len(picked), "examples": picked}
    text = json.dumps(out, ensure_ascii=False, sort_keys=True, indent=1) + "\n"
    path = repo / EXAMPLES_REL
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")
    return {"ok": True, "path": EXAMPLES_REL, "count": len(picked), "tried": tried,
            "read": sum(1 for v in picked.values() if v["source"] == "registry"),
            "write": sum(1 for v in picked.values() if v["source"] == "captured-golden"),
            "examples": sorted(picked)}


# --------------------------------------------------------------------------- human renderers
def human_summary(doc: dict) -> str:
    c = doc.get("counts") or {}
    reg = (doc.get("generated_from") or {}).get("registry") or {}
    return "\n".join([
        "capability-index %s · index_id=%s · index_digest=%s" % (doc.get("schema"), doc.get("index_id"), doc.get("index_digest")),
        "  source: %s entries=%s version=%s registry_digest=%s" % (reg.get("path"), reg.get("entries"), reg.get("version"), reg.get("digest")),
        "  counts: ops=%s read=%s write=%s groups=%s examples=%s (read=%s write=%s) without_example=%s" % (
            c.get("ops"), c.get("read"), c.get("write"), c.get("groups"), c.get("examples"), c.get("read_examples"), c.get("write_examples"), c.get("ops_without_example")),
        "  llms: %s (region_sha256=%s)" % ((doc.get("llms") or {}).get("path"), (doc.get("llms") or {}).get("region_sha256")),
        "  groups: " + ", ".join("%s=%s" % (g.get("domain"), g.get("count")) for g in doc.get("groups") or []),
    ])


def human_issues(report: dict) -> str:
    lines = ["%s %s · issues=%d · expected_index_digest=%s" % (
        "OK" if report.get("ok") else "STALE", report.get("mode", "check"), len(report.get("issues") or []), report.get("expected_index_digest"))]
    for it in report.get("issues") or []:
        lines.append("  [%s] %s @ %s" % (it.get("code"), it.get("message"), it.get("path")))
        if it.get("fix"):
            lines.append("       fix: %s" % it["fix"])
    return "\n".join(lines)


def human_show(body: dict) -> str:
    lines = [human_summary(body)]
    for o in body.get("ops") or []:
        ex = o.get("example")
        lines.append("  %-30s %-5s cap=%-8s schema_req=%s example=%s" % (
            o.get("name"), o.get("kind"), o.get("capability"), ",".join(o.get("input_schema", {}).get("required") or []),
            (ex.get("id") + " digest=" + ex["expected_digest"][:16]) if ex else "null"))
    return "\n".join(lines)


def human_search(body: dict) -> str:
    lines = ["search %r · total=%d count=%d (limit=%d)" % (body.get("query"), body.get("total"), body.get("count"), body.get("limit"))]
    for o in body.get("ops") or []:
        lines.append("  %-30s %-5s %-8s example=%s · %s" % (o.get("name"), o.get("kind"), o.get("capability"), o.get("has_example"), (o.get("description") or "")[:70]))
    return "\n".join(lines)


def _envelope(result: Any, exit_code: int = 0, error: dict | None = None) -> dict:
    return {"ok": exit_code == 0, "exit": exit_code, "result": result, "error": error}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="nf_capability_index", description="V6-65 能力索引自动生成（nf-capability-index/1）")
    parser.add_argument("--repo", default=None, help="仓库根（默认本脚本所在仓库）")
    parser.add_argument("--json", action="store_true", help="单行 JSON 输出（{ok,exit,result,error}）")
    parser.add_argument("--write", action="store_true", help="一键重生成 app/capability-index.json + llms.txt/AGENT_START 生成区")
    parser.add_argument("--check", action="store_true", help="只读：对照当前 registry 检查索引/生成区是否过期或被改；过期 exit 1")
    parser.add_argument("--verify", action="store_true", help="只读：--check + 索引 JSON Schema 校验；失败 exit 1")
    parser.add_argument("--show", action="store_true", help="只读：显示索引摘要/op")
    parser.add_argument("--search", metavar="QUERY", help="只读：按关键词搜索 op")
    parser.add_argument("--op", help="配合 --show：只显示该 op")
    parser.add_argument("--domain", help="配合 --show：只显示该域")
    parser.add_argument("--limit", type=int, default=20, help="配合 --search：最多返回条数（1..200）")
    parser.add_argument("--summary", action="store_true", help="配合 --show --json：只返回摘要不含全部 ops")
    parser.add_argument("--capture-examples", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--verbose", action="store_true", help=argparse.SUPPRESS)
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        return int(exc.code or 0)
    repo = Path(args.repo).expanduser().resolve() if args.repo else DEFAULT_REPO
    if not repo.is_dir():
        err = {"code": "NF-CIDX-002", "message": "仓库根不存在：%s" % repo, "fix": "给出存在的 --repo 路径"}
        if args.json:
            sys.stdout.write(json.dumps(_envelope(None, 2, err), ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n")
        else:
            sys.stderr.write("[CI-REPO-MISSING] %s\n修复: %s\n" % (err["message"], err["fix"]))
        return 2
    modes = [args.write, args.check, args.verify, args.show, args.search is not None, args.capture_examples]
    if sum(1 for m in modes if m) > 1:
        err = {"code": "NF-CIDX-003", "message": "--write/--check/--verify/--show/--search/--capture-examples 只能选一个", "fix": "选一个模式"}
        if args.json:
            sys.stdout.write(json.dumps(_envelope(None, 2, err), ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n")
        else:
            sys.stderr.write("[CI-ARGS] %s\n" % err["message"])
        return 2
    try:
        if args.capture_examples:
            result = capture_examples(repo, verbose=args.verbose)
            rc, human = 0, "captured %d examples -> %s" % (result["count"], result["path"])
        elif args.write:
            result = write(repo)
            rc, human = 0, "wrote %s\n%s" % (", ".join(result["changed"]) or "(no change)", human_summary(json.loads((repo / INDEX_REL).read_text(encoding="utf-8"))))
        elif args.check or args.verify:
            result = check(repo) if args.check else verify(repo)
            if result["ok"]:
                rc = 0
            elif any(str(i.get("code", "")).startswith(("CI-REG-", "CI-REPO-")) or i.get("code") in ("CI-INDEX-MISSING", "CI-INDEX-INVALID") for i in result.get("issues") or []):
                rc = 2
            else:
                rc = 1
            human = human_issues(result)
        elif args.search is not None:
            result = search(repo, args.search, args.limit)
            rc, human = 0, human_search(result)
        else:
            result = show(repo, op=args.op, domain=args.domain, full=not args.summary)
            rc, human = 0, human_show(result)
    except CapIndexError as exc:
        code = "NF-CIDX-003" if exc.code.startswith(("CI-OP", "CI-QUERY", "CI-LIMIT")) else "NF-CIDX-002"
        err = {"code": code, "message": "[%s] %s" % (exc.code, exc.message), "fix": exc.fix}
        if exc.path:
            err["path"] = exc.path
        if args.json:
            sys.stdout.write(json.dumps(_envelope(None, 2, err), ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n")
        else:
            sys.stderr.write("[%s] %s\n修复: %s\n" % (exc.code, exc.message, exc.fix))
        return 2
    if args.json:
        sys.stdout.write(json.dumps(_envelope(result, rc), ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n")
    else:
        sys.stdout.write(human + "\n")
    return rc


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
