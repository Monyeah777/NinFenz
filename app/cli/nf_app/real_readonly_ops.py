"""受控真实只读执行器 allowlist：只调用 nf_app 内真实引擎（无文件写入、无网络、无子进程/任意代码）。

供 V7-55 action_chain 与 V7-86 plugin_debug 共用；写能力/未知能力/非白名单一律拒绝。
"""
from __future__ import annotations

from typing import Any

from . import adapter as _adapter
from . import schema_gen as _sg
from .canonical import CanonicalError, canonical_text, digest, sha256_hex

ALLOWLIST = ("adapter.transform", "adapter.validate-package", "json.canonicalize", "schema-gen.validate", "text.stats")
ENGINES = {
    "adapter.transform": "nf_app.adapter.apply_transform (V6-64 白名单安全原语)",
    "adapter.validate-package": "nf_app.adapter.validate_package (V6-64 契约引擎)",
    "json.canonicalize": "nf_app.canonical (canonical JSON)",
    "schema-gen.validate": "nf_app.schema_gen.compile_schema+validate_instance (V7-81)",
    "text.stats": "nf_app.plugin_debug text stats (纯函数)",
}
_WRITE_WORDS = {"write", "save", "delete", "remove", "create", "update", "apply", "import", "install",
                "upgrade", "rollback", "reset", "put", "patch", "post", "exec", "run", "emit", "send",
                "refresh", "add", "set", "publish", "upload", "move", "rename"}


class OpRejected(Exception):
    """能力不在 allowlist / 写能力被拒（调用方应零写拒绝）。"""


class OpInputError(Exception):
    """允许的只读能力入参非法/执行失败（真实错误，不伪造输出）。"""


def _is_write_like(op: str) -> bool:
    parts = [p for p in op.replace("_", "-").replace(".", "-").split("-") if p]
    return any(p.lower() in _WRITE_WORDS for p in parts)


def engine_for(op: Any) -> str | None:
    return ENGINES.get(op) if isinstance(op, str) else None


def run_readonly(op: Any, value: Any, *, root: Any = None) -> dict:
    if not isinstance(op, str) or not op:
        raise OpRejected("op 必须是非空字符串")
    if _is_write_like(op) or op not in ALLOWLIST:
        raise OpRejected("能力不在只读 allowlist（或为写/副作用能力），拒绝执行：" + repr(op) + "；允许：" + ",".join(ALLOWLIST))
    if not isinstance(value, dict):
        raise OpInputError(op + ": input 必须是 JSON 对象")
    if op == "text.stats":
        text = value.get("text")
        if not isinstance(text, str):
            raise OpInputError("text.stats: input.text must be a string")
        if len(text) > 100000:
            raise OpInputError("text.stats: input.text is too long (max 100000 chars)")
        return {"chars": len(text), "words": len(text.split()), "lines": len(text.splitlines()),
                "sha256": sha256_hex(text.encode("utf-8"))}
    if op == "json.canonicalize":
        if "value" not in value:
            raise OpInputError("json.canonicalize: input.value is required")
        try:
            return {"canonical": canonical_text(value["value"]), "digest": digest(value["value"])}
        except (CanonicalError, TypeError, ValueError) as exc:
            raise OpInputError("json.canonicalize: input.value is not canonical JSON: %s" % exc)
    if op == "schema-gen.validate":
        source = value.get("source")
        if not isinstance(source, dict):
            raise OpInputError("schema-gen.validate: input.source must be an nf-declarative-schema/1 object")
        if "value" not in value:
            raise OpInputError("schema-gen.validate: input.value is required")
        try:
            compile_fn = getattr(_sg, "compile_schema", None) or getattr(_sg, "_compile_legacy", None)
            if compile_fn is None:
                raise RuntimeError("schema_gen compile function unavailable")
            model = compile_fn(source)
            errs = _sg.validate_instance(model["source"], value["value"])
        except Exception as exc:  # noqa: BLE001 - 真实引擎错误原样报告为入参/校验错误
            raise OpInputError("schema-gen.validate: %s: %s" % (type(exc).__name__, str(exc)[:300]))
        return {"valid": len(errs) == 0, "error_count": len(errs), "errors": errs,
                "schema_id": model.get("id"), "source_digest": digest(source)}
    if op == "adapter.validate-package":
        pkg = value.get("package")
        if not isinstance(pkg, dict):
            raise OpInputError("adapter.validate-package: input.package must be an nf-adapter-package/1 object")
        try:
            norm = _adapter.validate_package(pkg)
        except _adapter.AdapterError as exc:
            raise OpInputError("adapter.validate-package: %s %s @ %s" % (exc.code, exc.message, exc.path))
        return {"valid": True, "id": norm["id"], "format": norm["format"], "direction": norm["direction"],
                "contract_version": norm["contract_version"], "adapter_digest": norm["adapter_digest"],
                "transform_ops": sorted(norm["transform"].keys()), "examples_count": len(norm["examples"]),
                "round_trip": norm.get("round_trip") is not None}
    if op == "adapter.transform":
        spec = value.get("transform")
        if not isinstance(spec, dict):
            raise OpInputError("adapter.transform: input.transform must be an adapter transform spec object")
        try:
            spec2 = _adapter._validate_op(spec, "$.input.transform")
            out = _adapter.apply_transform(spec2, value.get("value"), "$.input.value")
        except _adapter.AdapterError as exc:
            raise OpInputError("adapter.transform: %s %s @ %s" % (exc.code, exc.message, exc.path))
        except Exception as exc:  # noqa: BLE001
            raise OpInputError("adapter.transform: %s: %s" % (type(exc).__name__, str(exc)[:300]))
        try:
            return {"output": out, "output_digest": digest(out)}
        except CanonicalError as exc:
            raise OpInputError("adapter.transform: output not canonical: %s" % exc)
    raise OpRejected("未知只读 allowlist 能力：" + repr(op))
