"""v5 元能力内核（对象/编译/注册表/运行时）。"""

from .core import (
    KINDS,
    canonical_kind,
    compile_meta,
    default_registry_root,
    preview_meta,
    require_structural,
)

__all__ = [
    "KINDS",
    "canonical_kind",
    "compile_meta",
    "default_registry_root",
    "preview_meta",
    "require_structural",
]
