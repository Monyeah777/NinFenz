#!/usr/bin/env python3
"""域包契约测试（由 {{template_name}}@{{template_version}} 生成）：仅标准库，可独立运行。

用法：python tests/test_contract.py
输出：单行 JSON {ok, package, checks, errors, contract_digest}；失败 exit 1。
检查：manifest schema/package_digest/files_manifest/schema/样例/template pin/name 与 id。
"""
import hashlib
import json
import sys
from pathlib import Path

PKG = Path(__file__).resolve().parent.parent
EXPECTED_NAME = "{{name}}"
EXPECTED_ID = "{{id}}"
EXPECTED_TEMPLATE = {"name": "{{template_name}}", "version": "{{template_version}}"}


def _canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")


def _digest(value):
    return hashlib.sha256(_canonical(value)).hexdigest()


def _load(rel):
    return json.loads((PKG / rel).read_text(encoding="utf-8"))


def _validate(schema, data, path="/"):
    errors = []
    expected = schema.get("type")
    checks = {
        "object": lambda v: isinstance(v, dict),
        "array": lambda v: isinstance(v, list),
        "string": lambda v: isinstance(v, str),
        "integer": lambda v: isinstance(v, int) and not isinstance(v, bool),
        "number": lambda v: isinstance(v, (int, float)) and not isinstance(v, bool),
        "boolean": lambda v: isinstance(v, bool),
        "null": lambda v: v is None,
    }
    if isinstance(expected, str) and not checks[expected](data):
        return [path + ": expected " + expected]
    if "enum" in schema and data not in schema["enum"]:
        errors.append(path + ": not in enum")
    if isinstance(data, str):
        if "minLength" in schema and len(data) < schema["minLength"]:
            errors.append(path + ": shorter than minLength")
        if "maxLength" in schema and len(data) > schema["maxLength"]:
            errors.append(path + ": longer than maxLength")
    if isinstance(data, (int, float)) and not isinstance(data, bool):
        if "minimum" in schema and data < schema["minimum"]:
            errors.append(path + ": below minimum")
        if "maximum" in schema and data > schema["maximum"]:
            errors.append(path + ": above maximum")
    if isinstance(data, list):
        if "maxItems" in schema and len(data) > schema["maxItems"]:
            errors.append(path + ": too many items")
        if isinstance(schema.get("items"), dict):
            for i, item in enumerate(data):
                errors.extend(_validate(schema["items"], item, path + str(i) + "/"))
    if isinstance(data, dict):
        props = schema.get("properties", {})
        for key in schema.get("required", []):
            if key not in data:
                errors.append(path + ": missing required " + key)
        for key, value in data.items():
            if key in props:
                errors.extend(_validate(props[key], value, path + key + "/"))
            elif schema.get("additionalProperties") is False:
                errors.append(path + ": unexpected " + key)
    return errors


def main():
    checks = []
    errors = []
    manifest = _load("manifest.json")
    schema = _load(manifest["schema_file"])
    examples = [(rel, _load(rel)) for rel in manifest["examples"]]
    if manifest.get("schema") != "nf-domain-package/1":
        errors.append("manifest.schema != nf-domain-package/1")
    else:
        checks.append("manifest_schema")
    if manifest.get("name") != EXPECTED_NAME or manifest.get("id") != EXPECTED_ID:
        errors.append("name/id mismatch")
    else:
        checks.append("name_id")
    pin = manifest.get("template_ref", {})
    if pin.get("name") != EXPECTED_TEMPLATE["name"] or pin.get("version") != EXPECTED_TEMPLATE["version"]:
        errors.append("template pin mismatch")
    else:
        checks.append("template_pin")
    recomputed = _digest({k: v for k, v in manifest.items() if k != "package_digest"})
    if recomputed != manifest.get("package_digest"):
        errors.append("package_digest mismatch")
    else:
        checks.append("package_digest")
    listed = {e["path"]: e for e in manifest.get("files_manifest", [])}
    ok_files = True
    for rel, expected_file in listed.items():
        path = PKG / rel
        if not path.is_file():
            ok_files = False
            errors.append("missing managed file " + rel)
            continue
        raw = path.read_bytes()
        if len(raw) != expected_file["bytes"] or hashlib.sha256(raw).hexdigest() != expected_file["sha256"]:
            ok_files = False
            errors.append("managed file digest mismatch " + rel)
    if ok_files:
        checks.append("files_manifest")
    if not examples:
        errors.append("no examples")
    for rel, sample in examples:
        more = _validate(schema, sample)
        if more:
            errors.extend(rel + " " + item for item in more)
        else:
            checks.append("example_valid:" + rel)
    if not isinstance(examples[0][1].get("owner"), str) or not examples[0][1]["owner"]:
        errors.append("owner contract missing")
    else:
        checks.append("owner_contract")

    if not isinstance(examples[0][1].get("labels"), list) or not all(isinstance(x, str) and x for x in examples[0][1]["labels"]):
        errors.append("labels contract missing")
    else:
        checks.append("labels_contract")

    result = {"ok": not errors, "package": EXPECTED_NAME, "checks": checks, "errors": errors,
              "contract_digest": _digest({"package": EXPECTED_NAME, "checks": checks, "errors": errors})}
    sys.stdout.write(json.dumps(result, ensure_ascii=False, sort_keys=True) + "\n")
    return 0 if not errors else 1


if __name__ == "__main__":
    raise SystemExit(main())
