"""v5 元能力内核：对象校验、编译、摘要与分派。

单一真源：
- 对象结构 = app/schema/*.schema.json；
- 语义约束 = 本包各 kind 模块；
- 摘要 = nf-canonical/1（app/cli/nf_app/canonical.py）。

这里不执行任意代码：compiled 只是数据；preview 只是模板替换。
"""

from __future__ import annotations

import datetime as _dt
import re
from pathlib import Path
from typing import Any, Callable

from ..canonical import digest
from ..errors import AppError
from ..schemas import validate as schema_validate

#: kind -> (schema stem, id prefix, 中文名)
KINDS: dict[str, tuple[str, str, str]] = {
    "block": ("nf-block-spec", "blk-", "自定义块"),
    "transform": ("nf-transform", "tr-", "文本变换"),
    "recipe": ("nf-recipe", "rcp-", "配方"),
    "tool": ("nf-tool-spec", "tool-", "Agent 工具"),
    "layout": ("nf-layout-spec", "lay-", "布局"),
    "policy": ("nf-policy", "pol-", "能力策略"),
    "eval": ("nf-eval", "eval-", "评估集"),
    "skill": ("nf-skill", "skl-", "Skill"),
    "outline": ("nf-outline-grammar", "ogm-", "大纲语法"),
}

KIND_ALIASES = {
    "blocks": "block",
    "block-spec": "block",
    "transforms": "transform",
    "transform-dsl": "transform",
    "recipes": "recipe",
    "tools": "tool",
    "tool-spec": "tool",
    "layouts": "layout",
    "layout-spec": "layout",
    "policies": "policy",
    "policy-kernel": "policy",
    "evals": "eval",
    "eval-harness": "eval",
    "skills": "skill",
    "outlines": "outline",
    "outline-grammar": "outline",
}

SEMVER = re.compile(r"^(0|[1-9][0-9]*)\.([0-9]+)\.([0-9]+)$")


def canonical_kind(kind: str) -> str:
    key = KIND_ALIASES.get(kind, kind)
    if key not in KINDS:
        raise AppError(
            "NF-E-002",
            message=f"未知元对象 kind: {kind}",
            fix="可用: " + ", ".join(sorted(KINDS)),
        )
    return key


def schema_stem(kind: str) -> str:
    return KINDS[canonical_kind(kind)][0]


def id_prefix(kind: str) -> str:
    return KINDS[canonical_kind(kind)][1]


def kind_title(kind: str) -> str:
    return KINDS[canonical_kind(kind)][2]


def now_utc() -> str:
    return _dt.datetime.now(_dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def compact_id(value: str) -> str:
    """对象 id 的短形式：用于文件名/展示，不允许路径分隔与 ..。"""
    if not isinstance(value, str) or not value:
        raise AppError("NF-E-002", message="对象 id 必须是非空字符串", fix="按 schema 给 id")
    if "/" in value or "\\" in value or ".." in value or value.startswith("."):
        raise AppError("NF-E-002", message=f"对象 id 含路径字符: {value}", fix="id 只能是小写字母/数字/连字符")
    return value


def validate_version(version: Any, *, path: str = "$.version") -> str:
    if not isinstance(version, str) or not SEMVER.match(version):
        raise AppError("NF-E-002", message=f"版本必须是 x.y.z：{version!r}", path=path, fix="例如 1.0.0")
    return version


def version_key(version: str) -> tuple[int, int, int]:
    match = SEMVER.match(str(version))
    if not match:
        return (0, 0, 0)
    return (int(match.group(1)), int(match.group(2)), int(match.group(3)))


def structural_issues(kind: str, spec: Any) -> list[dict[str, str]]:
    """jsonschema 结构面；返回 [{path,message}]，空列表 = 通过。"""
    if not isinstance(spec, dict):
        return [{"path": "$", "message": "对象顶层必须是 JSON object"}]
    return schema_validate(schema_stem(kind), spec)


def require_structural(kind: str, spec: Any) -> None:
    issues = structural_issues(kind, spec)
    if issues:
        first = issues[0]
        raise AppError(
            "NF-E-002",
            message=f"{kind_title(kind)}不满足 {schema_stem(kind)}/1: {first['message']}",
            path=first["path"],
            fix="按 app/schema 修正对象后再编译",
        )


def spec_digest(spec: dict[str, Any]) -> str:
    return digest(spec)


def compiled_envelope(kind: str, spec: dict[str, Any], compiled: dict[str, Any]) -> dict[str, Any]:
    """统一的 installed 对象（spec + 派生 compiled + 双摘要）。"""
    s_digest = spec_digest(spec)
    c_digest = digest(compiled)
    return {
        "schema": "nf-meta-compiled/1",
        "kind": canonical_kind(kind),
        "id": spec.get("id"),
        "version": spec.get("version"),
        "digest": s_digest,
        "compiled_digest": c_digest,
        "spec": spec,
        "compiled": compiled,
    }


def compile_meta(kind: str, spec: dict[str, Any], *, registry: Any = None) -> dict[str, Any]:
    """校验 + 语义检查 + 生成 compiled；返回 nf-meta-compiled/1 对象。"""
    kind = canonical_kind(kind)
    require_structural(kind, spec)
    module = _module(kind)
    compiled = module.compile(spec, registry=registry)
    if not isinstance(compiled, dict):
        raise AppError("NF-E-002", message=f"{kind} 编译器没有返回 object", fix="内部错误：检查 meta 模块")
    envelope = compiled_envelope(kind, spec, compiled)
    # 自检：compiled 必须能 canonical（禁浮点/非字符串键）
    digest(envelope)
    return envelope


def _module(kind: str) -> Any:
    if kind == "block":
        from . import block as mod
    elif kind == "transform":
        from . import transform as mod
    elif kind == "recipe":
        from . import recipe as mod
    elif kind == "tool":
        from . import tool as mod
    elif kind == "layout":
        from . import layout as mod
    elif kind == "policy":
        from . import policy as mod
    elif kind == "eval":
        from . import eval as mod
    elif kind == "skill":
        from . import skill as mod
    elif kind == "outline":
        from . import outline as mod
    else:  # pragma: no cover - canonical_kind 已拦住
        raise AppError("NF-E-002", message=f"未实现 kind: {kind}")
    return mod


def preview_meta(kind: str, envelope: dict[str, Any]) -> dict[str, Any]:
    return _module(canonical_kind(kind)).preview(envelope)


def callable_for(kind: str) -> Callable[..., dict[str, Any]]:
    return _module(canonical_kind(kind)).compile


def default_registry_root() -> Path:
    """用户级离线 registry；测试/CLI 用 --root 或 NF_META_ROOT 覆盖。"""
    import os

    env = os.environ.get("NF_META_ROOT")
    if env:
        return Path(env).expanduser().resolve()
    return (Path.home() / ".ninfenz" / "meta").resolve()
