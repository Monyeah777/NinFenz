"""3.20 G1 共享契约核对：V6-01–V6-10 的 $defs / digest / order_ref / error / address 词表。

这是「可复查的检查器」，不是新框架：只读 `app/schema/*.json`、`error_codes.json` 与 V6
核心/Python 源文件；发现词表漂移即失败。约定如下：

- 本地 `$ref` 必须可解析（仓库校验器不支持跨文件 $ref，因此共享词表靠「同一语义检查」保证）；
- 任何 `digest` / `*_digest` / `sha256` 字段必须约束为 64 位小写 hex（可同时允许 null 或 ""）；
- `order_ref` 有三档：完整引用（can-build/dry-run: 3 键）、证据引用（provenance/source-card/
  repro-bundle: 再加 frozen_digest）、run 的极简回指（nf-run-state: {order_id, revision}）；
- V6 源文件里出现的每个 NF-* 错误码必须在 error_codes.json 登记，地址词表的 scheme/state 固定。
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from conftest import REPO

SCHEMA = REPO / "app" / "schema"
HEX = "^[0-9a-f]{64}$"
DRAFT = "https://json-schema.org/draft/2020-12/schema"

V6_SCHEMAS = [
    "nf-production-order", "nf-order-proposal", "nf-param-check", "nf-param-table",
    "nf-param-diff", "nf-can-build", "nf-can-build-inventory", "nf-dry-run",
    "nf-provenance", "nf-source-card", "nf-recipe-card", "nf-recipe",
    "nf-repro-bundle", "nf-repro-verify", "nf-repro-import", "nf-repro-rebuild",
    "nf-object-address", "nf-address-result", "nf-address-alias",
    "nf-capability-registry", "nf-run-state",
]

V6_SOURCES = [
    "app/core/src/production_order.rs", "app/core/src/order_proposal.rs",
    "app/core/src/can_build.rs", "app/core/src/dry_run.rs", "app/core/src/provenance.rs",
    "app/core/src/recipe_card.rs", "app/core/src/param.rs", "app/core/src/repro.rs",
    "app/core/src/repro/common.rs", "app/core/src/repro/verify.rs",
    "app/core/src/repro/export.rs", "app/core/src/repro/import.rs",
    "app/core/src/repro/rebuild.rs", "app/core/src/address.rs",
    "app/core/src/capability.rs", "app/cli/nf_app/commands/order_cmd.py",
    "app/cli/nf_app/commands/param_cmd.py", "app/cli/nf_app/commands/recipe_card_cmd.py",
    "app/cli/nf_app/commands/bundle_cmd.py", "app/cli/nf_app/commands/address_cmd.py",
]


def _load(name: str) -> dict:
    return json.loads((SCHEMA / f"{name}.schema.json").read_text(encoding="utf-8"))


def _walk(node, path="$"):
    if isinstance(node, dict):
        for k, v in node.items():
            yield from _walk(v, f"{path}.{k}")
        yield path, node
    elif isinstance(node, list):
        for i, v in enumerate(node):
            yield from _walk(v, f"{path}[{i}]")
        yield path, node


def _resolve(schema: dict, ref: str):
    assert ref.startswith("#/"), f"只允许本地 $ref：{ref}"
    cur = schema
    for part in ref[2:].split("/"):
        cur = cur[part.replace("~1", "/").replace("~0", "~")]
    return cur


def _kinds(schema: dict, node) -> set[str]:
    """一个 digest 字段接受哪些值：hex / null / empty / any-string / other。"""
    if not isinstance(node, dict):
        return {"other"}
    if "$ref" in node:
        return _kinds(schema, _resolve(schema, node["$ref"]))
    for key in ("oneOf", "anyOf"):
        if key in node:
            out: set[str] = set()
            for sub in node[key]:
                out |= _kinds(schema, sub)
            return out
    if "const" in node:
        return {"empty"} if node["const"] == "" else {"other"}
    types = node.get("type")
    if types == "null" or (isinstance(types, list) and types == ["null"]):
        return {"null"}
    if isinstance(types, list) and "null" in types and "string" in types:
        return {"hex", "null"} if node.get("pattern") == HEX else {"any-string", "null"}
    if node.get("pattern") == HEX:
        return {"hex"}
    if node.get("pattern"):
        return {"other"}
    if types == "string":
        return {"any-string"}
    return {"other"}


def _is_digest_name(name: str) -> bool:
    return name == "digest" or name.endswith("_digest") or name == "sha256"


def test_all_v6_schema_ids_unique_and_local_refs_resolve() -> None:
    seen: set[str] = set()
    for name in V6_SCHEMAS:
        s = _load(name)
        assert s.get("$schema") == DRAFT, name
        assert s.get("$id") == f"https://ninfenz.dev/app/schema/{name}.schema.json", name
        assert s["$id"] not in seen, f"重复 $id: {s['$id']}"
        seen.add(s["$id"])
        for path, node in _walk(s):
            if isinstance(node, dict) and isinstance(node.get("$ref"), str):
                _resolve(s, node["$ref"])  # 悬空即 KeyError/AssertionError


def test_every_digest_field_is_64_lower_hex_or_explicit_null_empty() -> None:
    checked: list[tuple[str, str, set[str]]] = []
    for name in V6_SCHEMAS:
        s = _load(name)
        for path, node in _walk(s):
            if not (isinstance(node, dict) and isinstance(node.get("properties"), dict)):
                continue
            for field, sub in node["properties"].items():
                if not _is_digest_name(field):
                    continue
                kinds = _kinds(s, sub)
                assert "hex" in kinds and kinds <= {"hex", "null", "empty"}, (
                    name, f"{path}.{field}", kinds,
                )
                checked.append((name, field, kinds))
    names = {f for _, f, _ in checked}
    assert {"proposal_digest", "can_build_digest", "dry_run_digest", "provenance_digest",
            "parameters_digest", "schema_digest", "source_digest", "card_digest",
            "repro_digest", "registry_digest", "plan_digest"} <= names
    # 允许空串的字段必须有真实来源：param-table 无 schema 时 ""；recipe-card refs 未锁时 ""。
    empty_ok = {(n, f) for n, f, k in checked if "empty" in k}
    assert empty_ok == {
        ("nf-param-table", "schema_digest"),
        ("nf-recipe-card", "digest"),
    }, f"unexpected digest fields allowing empty string: {sorted(empty_ok)}"


def _order_ref_shape(s: dict, node: dict) -> tuple[set[str], set[str]]:
    assert node.get("type") == "object" and node.get("additionalProperties") is False
    props = node["properties"]
    req = set(node["required"])
    assert props["order_id"]["pattern"] == "^po_[a-z0-9][a-z0-9-]{1,62}$"
    assert props["revision"]["type"] == "integer" and props["revision"]["minimum"] == 1
    if "canonical_digest" in props:
        assert _kinds(s, props["canonical_digest"]) == {"hex"}
    if "frozen_digest" in props:
        assert _kinds(s, props["frozen_digest"]) == {"hex"}
    return req, set(props)


def test_order_ref_vocabulary_three_tiers_are_explicit() -> None:
    load = {n: _load(n) for n in V6_SCHEMAS}
    defs_with = {n for n, s in load.items() if "order_ref" in (s.get("$defs") or {})}
    props_with = {n for n, s in load.items() if "order_ref" in (s.get("properties") or {})}
    assert defs_with == {"nf-can-build", "nf-dry-run", "nf-provenance", "nf-source-card", "nf-run-state"}
    assert props_with == defs_with | {"nf-repro-bundle"}
    for n in ("nf-can-build", "nf-dry-run"):
        s = load[n]
        assert s["properties"]["order_ref"] == {"$ref": "#/$defs/order_ref"}
        req, have = _order_ref_shape(s, s["$defs"]["order_ref"])
        assert req == have == {"order_id", "revision", "canonical_digest"}, n
    for n in ("nf-provenance", "nf-source-card"):
        s = load[n]
        assert s["properties"]["order_ref"] == {"$ref": "#/$defs/order_ref"}, n
        req, have = _order_ref_shape(s, s["$defs"]["order_ref"])
        assert req == have == {"order_id", "revision", "canonical_digest", "frozen_digest"}, n
    repro = load["nf-repro-bundle"]
    req, have = _order_ref_shape(repro, repro["properties"]["order_ref"])
    assert req == have == {"order_id", "revision", "canonical_digest", "frozen_digest"}
    run = load["nf-run-state"]
    req, have = _order_ref_shape(run, run["$defs"]["order_ref"])
    assert req == have == {"order_id", "revision"}, "run.json 的 order_ref 是极简回指（不复制 digest）"
    # 任何 order_ref 都不能用 title/path 这类可改字段替代身份。
    for n in props_with:
        node = load[n]["properties"]["order_ref"]
        if "$ref" in node:
            node = _resolve(load[n], node["$ref"])
        assert "order_id" in node["required"] and "revision" in node["required"], n
        assert "title" not in node.get("properties", {}) and "path" not in node.get("properties", {}), n


def test_every_nf_error_code_used_by_v6_is_registered() -> None:
    rows = json.loads((SCHEMA / "error_codes.json").read_text(encoding="utf-8"))["codes"]
    by_code = {r["code"]: r for r in rows}
    assert len(by_code) == len(rows), "error_codes.json 有重复 code"
    for code, row in by_code.items():
        assert row.get("severity") in ("error", "warn"), code
        assert isinstance(row.get("exit"), int), code
        assert row.get("message", "").strip() and row.get("fix", "").strip(), code
    used: dict[str, list[str]] = {}
    token = re.compile(r"NF-[A-Z]+-(?:[0-9]{3}|W[0-9]{2})")
    for rel in V6_SOURCES:
        p = REPO / rel
        assert p.is_file(), f"契约核对清单里有不存在文件：{rel}"
        for i, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1):
            for m in token.finditer(line):
                used.setdefault(m.group(0), []).append(f"{rel}:{i}")
    missing = sorted(k for k in used if k not in by_code)
    assert not missing, f"V6 源文件使用了未登记错误码：{[(k, used[k][:2]) for k in missing]}"
    prefixes = ("NF-GOAL-", "NF-CAN-", "NF-DRY-", "NF-EXPL-", "NF-ORD-", "NF-PARAM-",
                "NF-CARD-", "NF-REPRO-", "NF-ADDR-")
    for prefix in prefixes:
        known = {c for c in by_code if c.startswith(prefix)}
        seen = {c for c in used if c.startswith(prefix)}
        assert known, f"错误码表缺 {prefix} 族"
        assert seen, f"V6 源文件未引用 {prefix} 族（扫描清单过期？）"
        assert seen <= known, (prefix, sorted(seen - known))


def test_address_vocabulary_scheme_states_and_alias() -> None:
    addr = _load("nf-object-address")
    res = _load("nf-address-result")
    alias = _load("nf-address-alias")
    assert addr["properties"]["uri"]["pattern"] == "^nf://"
    assert set(addr["properties"]["kind"]["enum"]) == {
        "order", "document", "module", "asset", "block", "slot", "run",
    }
    assert set(res["properties"]["state"]["enum"]) == {
        "resolved", "moved", "missing", "retired", "forbidden", "invalid",
    }
    assert alias["properties"]["from"]["pattern"] == "^nf://"
    assert alias["properties"]["to"]["pattern"] == "^nf://"
    # 地址结果里 forbidden 不得泄露 object（schema 允许 object 非空，但 resolver 语义禁止；
    # 运行时由 address-resolve 的 unify 测试与 G3 反例覆盖）。
    assert "object" in res["required"] and "successor" in res["required"]


def test_recipe_card_source_digest_formula_matches_implementation_and_contract() -> None:
    """G1 文档/实现同式：source_digest 的键是 recipe/sources（不是 recipe_digest/source_versions）。"""
    src = (REPO / "app" / "core" / "src" / "recipe_card.rs").read_text(encoding="utf-8")
    assert 'json!({"recipe": recipe_digest, "sources": source_versions})' in src
    contract = (REPO / "app" / "docs" / "CONTRACT.md").read_text(encoding="utf-8")
    assert 'digest_value({"recipe": recipe_digest, "sources": source_versions})' in contract
    assert "digest_value({recipe_digest, source_versions})" not in contract


def test_v6_09_digest_allow_float_exception_is_explicit() -> None:
    """V6-09 的 *_digest 走 digest_allow_float；整数/字符串时可被 canonical.digest 复算，
    浮点参数是其明示例外（整体方案 §3.1 的 canonical 口径需知道这条偏差）。"""
    param = (REPO / "app" / "core" / "src" / "param.rs").read_text(encoding="utf-8")
    assert "digest_allow_float" in param
    assert "fn sha(v: &Value) -> String {" in param and "digest_allow_float(v)" in param
    # 例外被写进单项方案（V6-09 §10 已记）；G1 不悄悄把它说成 canonical digest。