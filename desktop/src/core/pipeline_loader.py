"""管线加载器：解析 03_管线库/*.md 的 YAML frontmatter → Pipeline 对象。

仓库管线文件结构：
  # 管线 P01 · 标准管线
  > 摘要
  ```yaml
  Pipeline:
    id: P01
    name: ...
    structure: { type, flow: [{from,to},...] }
    layers:
      - id: P00
        name: ...
        description: ...
        optional: false
        default_modules: [M00, M20]
        allowed_modules: [...]
    dependencies: [{from,to,reason}]
    tags: [...]
  ```
  ## 运行规则 ...

解析策略：优先 import yaml；无 PyYAML 环境时回退内置轻量子集解析器
（仅支持该固定缩进结构，行内 list [a, b] 与 scalar 键值）。
"""

from __future__ import annotations


import re
from pathlib import Path
from typing import Any, Dict, List, Optional

from .models import Pipeline, PipelineLayer

YAML_FENCE_RE = re.compile(r"```ya?ml\s*\n(.*?)\n```", re.S)
MAX_PIPELINE_BYTES = 8 * 1024 * 1024
MAX_TREE_DEPTH = 64


# ---------------------------------------------------------------- yaml 子集
def _parse_list(s: str) -> List[str]:
    inner = s[1:-1].strip()
    if not inner:
        return []
    items = []
    for it in inner.split(","):
        it = it.strip().strip("'\"").strip()
        items.append(it)
    return items


def _parse_number(s: str) -> Any:
    try:
        if re.fullmatch(r"-?\d+", s):
            return int(s)
        if re.fullmatch(r"-?\d+\.\d+", s):
            return float(s)
    except ValueError:  # 非数字串 ⇒ 不是数值，按 None 返回（调用方按缺省处理）
        pass
    return None


def _is_quoted(s: str) -> bool:
    return (s.startswith('"') and s.endswith('"')) or (s.startswith("'") and s.endswith("'"))


def _parse_scalar(s: str):
    s = s.strip()
    if not s:
        return ""
    if s.startswith("[") and s.endswith("]"):
        return _parse_list(s)
    low = s.lower()
    if low in ("true", "yes", "on"):
        return True
    if low in ("false", "no", "off"):
        return False
    if low == "null" or low == "~":
        return None
    if _is_quoted(s):
        return s[1:-1]
    # 数字
    num = _parse_number(s)
    return s if num is None else num


def _kv(line: str):
    """拆分 'key: value'（值可能含冒号，用 partition）"""
    k, _, v = line.partition(":")
    return k.strip(), v.strip()


class _Node:
    """简单缩进树节点"""

    def __init__(
        self, indent: int, key: str, value=None, is_list_item: bool = False, list_key: str = ""
    ):
        self.indent = indent
        self.key = key
        self.value = value  # scalar 值（行内 list 已解析）
        self.is_list_item = is_list_item
        self.list_key = list_key  # 若属于某个 "- " 列表，记录列表键
        self.children: List["_Node"] = []


def _line_node(indent: int, content: str, is_item: bool) -> Optional[_Node]:
    if is_item:
        content = content[2:].strip()
        # 列表项形如 "- id: P00"（键值）或 "- 纯文本"
        if ":" in content and not content.startswith(("http", "{")):
            key, val = _kv(content)
            return _Node(indent, key, _parse_scalar(val), True)
        return _Node(indent, "", _parse_scalar(content), True)
    if ":" not in content:
        return None
    key, val = _kv(content)
    return _Node(indent, key, _parse_scalar(val), False)


def _build_tree(lines: List[str]) -> List[_Node]:
    """按缩进建树（只处理本实现需要的子集：键值行与 `- ` 列表行，标题行跳过）。"""
    roots: List[_Node] = []
    stack: List[_Node] = []
    for raw in lines:
        if not raw.strip() or raw.lstrip().startswith("#"):
            continue
        indent = len(raw) - len(raw.lstrip(" "))
        content = raw.strip()
        node = _line_node(indent, content, content.startswith("- "))
        if node is None:
            continue

        # 找父节点：缩进严格小于当前节点的最近祖先
        while stack and stack[-1].indent >= indent:
            stack.pop()
        if stack:
            stack[-1].children.append(node)
        else:
            roots.append(node)
        stack.append(node)
    return roots


def _child_value(c: _Node, depth: int):
    if c.children:
        return _tree_to_dict(c, depth + 1)
    return c.value


def _children_dict(root: _Node, depth: int) -> dict:
    d: dict = {}
    if root.is_list_item and root.key:
        d[root.key] = root.value
    for c in root.children:
        if c.is_list_item:
            continue
        d[c.key] = _child_value(c, depth)
    return d


def _tree_to_dict(root: _Node, _depth: int = 0):
    """把单棵节点树转 dict/list。

    - 列表容器（children 为 "- " 项）→ list[dict]
    - 列表项节点（自带 key/value + 子 scalar）→ dict（自身键值并入）
    - 普通容器 → dict
    """
    if _depth > MAX_TREE_DEPTH:
        raise ValueError("管线 YAML 嵌套深度超过 %d（修复指引：拆平结构）" % MAX_TREE_DEPTH)
    items = [c for c in root.children if c.is_list_item]
    if items:
        return [_tree_to_dict(c, _depth + 1) for c in items]
    return _children_dict(root, _depth)


def _parse_yaml_block(text: str) -> dict:
    """解析固定子集 YAML → dict（顶层根形如 {'Pipeline': {...}}）"""
    lines = [ln for ln in text.splitlines() if ln.strip()]
    if not lines:
        return {}
    roots = _build_tree(lines)
    result: dict = {}
    for r in roots:
        result[r.key] = _tree_to_dict(r) if r.children else r.value
    return result


# ---------------------------------------------------------------- 解析管线
def _norm_module_ref(ref: str) -> str:
    """模块引用归一：M00 / 通用:M10 → 保留原样；loader 侧不做类别补全。"""
    return ref.strip()


def _pipeline_base(pnode: Dict[str, Any]) -> Pipeline:
    pid = str(pnode.get("id", "")).strip() or "P00"
    p = Pipeline(
        id=pid,
        name=str(pnode.get("name", pid)).strip(),
        description=str(pnode.get("description", "")).strip(),
        structure_type="linear",
        tags=list(pnode.get("tags", []) or []),
    )
    # structure
    struct = pnode.get("structure") or {}
    if isinstance(struct, dict):
        p.structure_type = str(struct.get("type", "linear"))
    return p


def _pipeline_dependencies(pnode: Dict[str, Any]) -> List[Dict[str, str]]:
    deps: List[Dict[str, str]] = []
    # dependencies
    for dep in pnode.get("dependencies", []) or []:
        if isinstance(dep, dict):
            deps.append(
                {
                    "from": dep.get("from", ""),
                    "to": dep.get("to", ""),
                    "reason": dep.get("reason", ""),
                }
            )
    return deps


def _pipeline_layers(pnode: Dict[str, Any]) -> List[PipelineLayer]:
    layers: List[PipelineLayer] = []
    # layers
    for ly in pnode.get("layers", []) or []:
        if not isinstance(ly, dict):
            continue
        layers.append(
            PipelineLayer(
                id=str(ly.get("id", "")).strip(),
                name=str(ly.get("name", "")).strip(),
                description=str(ly.get("description", "")).strip(),
                optional=bool(ly.get("optional", False)),
                default_modules=[_norm_module_ref(x) for x in (ly.get("default_modules") or [])],
                allowed_modules=[_norm_module_ref(x) for x in (ly.get("allowed_modules") or [])],
            )
        )
    return layers


def parse_pipeline_md(text: str) -> Optional[Pipeline]:
    """从管线 md 全文解析 Pipeline。失败返回 None。"""
    if len(text) > MAX_PIPELINE_BYTES:
        raise ValueError(
            "管线文本过大（%d > %d 字符）（修复指引：拆分管线或去掉内嵌正文）"
            % (len(text), MAX_PIPELINE_BYTES)
        )
    m = YAML_FENCE_RE.search(text)
    if not m:
        return None
    from core import conformance_scan as _csc  # 统一加载器（libyaml 优先，见 _csc.SAFE_LOADER）

    if _csc.yaml is None:
        data = _parse_yaml_block(m.group(1))
    else:
        data = _csc.load_yaml_cached(m.group(1)) or {}
    if not isinstance(data, dict):
        return None
    pnode = data.get("Pipeline", data)
    if not isinstance(pnode, dict):
        return None

    p = _pipeline_base(pnode)
    p.dependencies.extend(_pipeline_dependencies(pnode))
    p.layers.extend(_pipeline_layers(pnode))
    return p


def load_pipeline_file(path: Path | str) -> Optional[Pipeline]:
    p = Path(path)
    if not p.exists():
        return None
    if p.stat().st_size > MAX_PIPELINE_BYTES:
        raise ValueError(
            ("管线文件过大（%d > %d 字节）：%s" % (p.stat().st_size, MAX_PIPELINE_BYTES, p))
            + _RAISE_GUIDE
        )
    return parse_pipeline_md(p.read_text(encoding="utf-8"))


def discover_pipelines(directory: Path | str) -> List[Pipeline]:
    """扫描目录下所有管线 md，返回可解析的 Pipeline 列表。"""
    out: List[Pipeline] = []
    d = Path(directory)
    if not d.exists():
        return out
    for f in sorted(d.glob("*.md")):
        try:
            pl = load_pipeline_file(f)
            if pl:
                out.append(pl)
        except (OSError, ValueError, TypeError, UnicodeError, KeyError):
            # 发现面只收可解析管线；损坏件由加载/门禁面单独报告。
            continue
    return out


#: 统一修复指引后缀（2026-12-31 门禁收口：纯度为 R4 要求 raise 消息带可执行指引）
_RAISE_GUIDE = "（修复指引：按报错说明修正输入或环境后重试）"
