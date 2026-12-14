"""门禁读面台账（W-03）：静态面 / 动态面 / 声明面 与三源对账。

为什么要它（§6 前置）：门禁失败的直接原因是它的读面变了，不是它 import 了谁。
三源：动态面 observed（read_memo 实读）/ 静态面 static（ast）/ 声明面 declared（manifest）。
对账三规则：声明不在观测=过期；观测不在(静态∪声明)=抽取漏洞；静态不在声明=未声明依赖。

纪律：只读；纯标准库；同输入同输出；不新增 check 序号（入口命名 audit，不占 scan 名额）。
"""
from __future__ import annotations

import ast
import fnmatch
import os
import sys
from pathlib import Path
from typing import Any, Callable, Iterable

from core import effect_rows as er
from core import json_doc

MANIFEST_REL = "protocol/gate_experts.json"
CODE_FACES = ("desktop/src/core", "scripts")
#: 声明面口径（§4）：顶层 schema 名与 skip_safety 三档（§5）。
MANIFEST_SCHEMA = "nf-gate-experts/1"
SKIP_SAFETY = ("SAFE", "CONDITIONAL", "UNSAFE")

# 效应标记表已迁到 core/effect_rows.py（P-A2：效应行成层，ast 可证 + 规则层同判定）。


def _posix(p: str) -> str:
    return str(p).replace("\\", "/")


def _cmp(p: str) -> str:
    """比较用归一：posix + 小写（避开 Windows 上 normcase 改分隔符造成的假分叉）。"""
    return _posix(p).lower()


def norm_key(key: str) -> str:
    """读面 memo 的键 → 绝对路径。键形如 b:<path> / t:<path>。"""
    s = str(key)
    if len(s) > 2 and s[1] == ":" and s[0] in ("b", "t"):
        s = s[2:]
    return os.path.abspath(s)


def rel_face(root: str, keys: Iterable[str]) -> list[str]:
    """把 memo 键归一成仓库相对 posix（只保留落在 root 内的）。"""
    base = os.path.normcase(os.path.abspath(str(root)))
    out = []
    for k in keys:
        n = os.path.normcase(norm_key(k))
        if n == base or n.startswith(base + os.sep):
            tail = n[len(base):].lstrip("\\/").replace("\\", "/")
            out.append(tail)
    return sorted(set(out))


#: audit hook 的活收集器（进程内只装一次 hook；每次调用注册/注销，防跨次泄漏）。
_COLLECTORS: list[set] = []

#: **目录列举事件**的活收集器（2026-10-16 新增，给 `core/subcheck_cache` 用）。
#: 为什么必须单列一格：判据里「目录里多出一个文件」会改变结果，但它**不产生 `open`
#: 事件**（只有 `listdir`/`scandir`）——只快照文件内容会漏掉这类输入，是 glob 类判据的
#: 假命中来源。表格是**追加**的，既有收集器语义不变。
_DIR_COLLECTORS: list[set] = []

#: 目录列举类 audit 事件名（跨版本取并集；取不到的事件自然不触发）。
_DIR_EVENTS = frozenset(("os.listdir", "os.scandir"))


def _ensure_hook() -> None:
    """确保进程内已装 open/listdir/scandir 事件 hook（只装一次；hook 装了不可撤）。"""
    if _COLLECTORS or _DIR_COLLECTORS:
        return

    def _hook(event: str, args: Any) -> None:
        if event == "open":
            regs, take = _COLLECTORS, True
        elif event in _DIR_EVENTS:
            regs, take = _DIR_COLLECTORS, False
        else:
            return
        try:
            p = args[0]
        except (IndexError, TypeError):   # audit 事件参数形状随版本而异：取不到即跳过该事件（不涉业务错误）
            return
        if take and isinstance(p, int):   # 文件描述符：无路径可记
            return
        try:
            path = os.fsdecode(p)
        except (TypeError, ValueError):
            return
        for seen in list(regs):
            seen.add(path)

    sys.addaudithook(_hook)


def observed_face(runner: Callable[[], Any], root: str = ".",
                  use_hook: bool = False) -> list[str]:
    """跑一次 runner（该专家的只读入口）→ 真实读面（仓库相对 posix）。

    两条观测路径（M2 §23.17 实测二者不通用）：
      - use_hook=False（默认）：借 conformance_scan._READ_MEMO——**只覆盖走它读助手的扫描器**，
        作用域出口即清，故在 with 内取键；
      - use_hook=True：audit hook(open)——与实现无关，谁读都记。hook 装了不可撤，故
        进程内只装一次、按次注册收集器并在 finally 注销（防跨次泄漏）。
    """
    if use_hook:
        _ensure_hook()
        seen: set = set()
        _COLLECTORS.append(seen)
        try:
            runner()
        finally:
            for i, s in enumerate(_COLLECTORS):
                if s is seen:
                    del _COLLECTORS[i]
                    break
        return rel_face(root, seen)
    from core import conformance_scan as _cs
    with _cs.read_memo():
        runner()
        memo = getattr(_cs, "_READ_MEMO", None) or {}
        keys = list(memo.keys())
    return rel_face(root, keys)


def _imports_of(tree: ast.AST) -> set[str]:
    """源码树的 import 名集合（from-import 展开到具体名字）。"""
    imports: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                imports.add(a.name)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imports.add(node.module)
            for a in node.names:
                imports.add(node.module + "." + a.name)
    return imports


def _path_literals(tree: ast.AST) -> set[str]:
    """路径样字符串字面量（含 glob）集合。"""
    paths: set[str] = set()
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Constant) and isinstance(node.value, str)):
            continue
        s = node.value
        if ("/" in s and " " not in s and len(s) < 120
                and not s.startswith(("http", "//")) and "\\" not in s):
            paths.add(s)
    return paths


def static_face(path: str) -> dict[str, list[str]]:
    """单文件静态面：import 名 + 路径样字符串字面量（含 glob）。"""
    tree = ast.parse(Path(path).read_text(encoding="utf-8"))
    return {"imports": sorted(_imports_of(tree)), "paths": sorted(_path_literals(tree))}


def static_faces(root: str = ".") -> dict[str, list[str]]:
    """代码面（core + scripts）的静态读面：模块相对路径 → 路径样字面量表。"""
    out: dict[str, list[str]] = {}
    for face in CODE_FACES:
        for p in sorted((Path(root) / face).glob("*.py")):
            rel = _posix(p.relative_to(root))
            try:
                out[rel] = static_face(str(p))["paths"]
            except (OSError, SyntaxError):
                out[rel] = []
    return out


def compress_face(paths: Iterable[str]) -> list[str]:
    """具体路径集 → 尽量少的 glob（按 前两段 + 扩展名 归并；宁可过覆盖，不可漏）。

    M2 实测（§23.17）：静态声明面（手写路径）远小于真读面，会漏判；声明面**必须**由
    观测面生成，本函数即那步的压缩器。
    """
    groups: dict[Any, int] = {}
    for p in paths:
        parts = _posix(p).split("/")
        ext = os.path.splitext(parts[-1])[1]
        # len>=3 取前两段（如 desktop/src）；len==2 取首段（如 scripts）；根文件取自身
        prefix = "/".join(parts[:2]) if len(parts) >= 3 else parts[0]
        key = (prefix, ext)
        groups[key] = groups.get(key, 0) + 1
    out = []
    for (prefix, ext), _n in sorted(groups.items()):
        out.append("%s/**/*%s" % (prefix, ext) if ext else "%s/**/*" % prefix)
    return sorted(out)


def derive_reads(root: str, observed: Iterable[str]) -> list[str]:
    """观测读面 → 声明 reads（仓库相对 glob）。"""
    rels = [r for r in (_posix(x) for x in observed) if r and r != "."]
    return compress_face(rels)


def load_manifest_doc(root: str = ".") -> dict[str, Any]:
    """读声明面原文；缺件/坏件返回空表（由 audit 如实报 warn，不裸崩）。"""
    p = Path(root) / MANIFEST_REL
    if not p.is_file():
        return {}
    try:
        doc = json_doc.loads(p.read_text(encoding="utf-8"), dict, what="门禁专家声明面")
    except ValueError:
        return {}
    return doc if isinstance(doc, dict) else {}


def _expert_issues(i: int, e: Any) -> list[str]:
    """单专家声明 → 违例清单（空=合规）。"""
    if not isinstance(e, dict):
        return ["experts[%d] 须为对象" % i]
    out: list[str] = []
    if not str(e.get("id") or "").strip():
        out.append("experts[%d] 缺 id" % i)
    if not isinstance(e.get("reads"), list):
        out.append("experts[%d] reads 须为数组（读面声明）" % i)
    if e.get("skip_safety") not in SKIP_SAFETY:
        out.append("experts[%d] skip_safety 须在 %s，实为 %r"
                   % (i, list(SKIP_SAFETY), e.get("skip_safety")))
    return out


def validate_manifest(doc: Any) -> list[str]:
    """声明面形状校验 → 违例清单（空=合规）。fail-closed：缺字段/未知级别即违例。"""
    out: list[str] = []
    if not isinstance(doc, dict) or not doc:
        return ["声明面缺失或非对象"]
    if doc.get("schema") != MANIFEST_SCHEMA:
        out.append("schema 须为 %s，实为 %r" % (MANIFEST_SCHEMA, doc.get("schema")))
    experts = doc.get("experts")
    if not isinstance(experts, list):
        return out + ["experts 须为数组"]
    for i, e in enumerate(experts):
        out.extend(_expert_issues(i, e))
    return out


def classify_source(text: str) -> tuple[str, list[str]]:
    """源码面 → (skip_safety, 依据)。

    P-A2 起：输入换成 **effect_rows 的效应行**（ast 可证，带行号），判定表不变；
    需要规则层同判定时用 effect_rows.level_via_rules（差分自证见 test_effect_rows）。
    """
    rs = er.rows(text)
    return er.level(rs), ["%s:%s(L%s)" % (r["kind"], r["evidence"], r["line"]) for r in rs]


def _rank(level: str) -> int:
    return SKIP_SAFETY.index(level) if level in SKIP_SAFETY else 0


def _impl_texts(p: Path) -> list[str]:
    """门面件的实现分片：同包相对 import 到的子包逐件读入（C-005 拆分后的真身）。

    为什么不拼成一份源码：每个分片都带 `from __future__ import annotations`，拼在一起
    不是合法模块；这里**逐件分类、取最严一档**，既覆盖真身又不猜级别。
    """
    try:
        tree = ast.parse(p.read_text(encoding="utf-8"))
    except (OSError, SyntaxError):  # 门面件不可读/不可解析 ⇒ 无实现分片（级别另按「无源码」保守处置）
        return []
    names = set()
    for n in ast.walk(tree):
        if not isinstance(n, ast.ImportFrom) or not n.module:
            continue
        if (n.level or 0) == 1:
            names.add(n.module.split(".")[0])
        elif (n.level or 0) == 0 and n.module.startswith("core."):
            names.add(n.module.split(".")[1])
    names = {x for x in names if (p.parent / x).is_dir()}
    texts = []
    for name in sorted(names):
        d = p.parent / name
        if not d.is_dir():
            continue
        for q in sorted(d.rglob("*.py")):
            try:
                texts.append(q.read_text(encoding="utf-8"))
            except OSError:  # 分片不可读 ⇒ 跳过（级别推导另有「无源码」保守处置）
                continue
    return texts


def derive_skip_safety(root: str, expert: dict[str, Any]
                       ) -> tuple[str | None, list[str]]:
    """从专家源码推导 skip_safety；找不到源码返回 (None, 理由)——**不猜级别**。"""
    mod = str(expert.get("module") or "").strip()
    cands = [Path(root) / mod] if mod else []
    if not cands:
        eid = str(expert.get("id") or "")
        cands = [Path(root) / "desktop" / "src" / "core" / (eid + ".py"),
                 Path(root) / "scripts" / (eid + ".py")]
    for p in cands:
        if p.is_file():
            try:
                level, why = classify_source(p.read_text(encoding="utf-8"))
            except OSError:
                break
            for text in _impl_texts(p):
                lv, wy = classify_source(text)
                if _rank(lv) > _rank(level):
                    level, why = lv, wy
            return level, why
    return None, ["无源码可推（按保守处置：不得据此下调级别）"]


def load_manifest(root: str = ".") -> dict[str, dict[str, Any]]:
    """声明面 → {id: 专家}（只用形状合法的条目；整体校验由 audit 报违例）。"""
    doc = load_manifest_doc(root)
    out: dict[str, dict[str, Any]] = {}
    for e in (doc.get("experts") or []):
        if isinstance(e, dict) and e.get("id"):
            out[str(e["id"])] = e
    return out


def _glob_variants(g: str) -> list[str]:
    """glob 变体：`**/` 允许**零层**目录（fnmatch 的 `*` 本就跨 `/`，故去掉即覆盖）。

    修的是实测缺陷：`scripts/**/*.py` 曾匹配不到 scripts 下**单层**的 .py 件（`**/` 被当成必需一层），
    方向一律**偏过覆盖**（宁可多跑，不可漏跑）。
    """
    out = [g]
    if "**/" in g:
        out.append(g.replace("**/", ""))
        out.append(g.replace("**/", "*/"))
    if "**" in g:
        out.append(g.replace("**", "*"))
    return out


def covered(path: str, patterns: Iterable[str]) -> bool:
    """path 是否被 patterns 覆盖：非 glob 按目录前缀；glob 按 fnmatch（含 globstar 变体）。"""
    p = _cmp(path)
    for pat in patterns:
        g = _cmp(pat)
        if not any(ch in g for ch in "*?["):
            if p == g or p.startswith(g.rstrip("/") + "/"):
                return True
        elif any(fnmatch.fnmatchcase(p, v) for v in _glob_variants(g)):
            return True
    return False


def _manifest_issues(doc) -> tuple[list[str], list[str]]:
    if not doc:
        return [], ["声明面缺件（%s 未落，见 W-03.3）：本次无专家可对账" % MANIFEST_REL]
    return validate_manifest(doc), []


def _static_issues(eid: str, reads: list[str], st: list[str]) -> list[str]:
    issues: list[str] = []
    for p in st:
        if not covered(p, reads):
            issues.append("静态面未声明：%s 的 %s（补 reads 或删该读取）" % (eid, p))
    return issues


def _observed_issues(eid: str, reads: list[str], ob: list[str]) -> list[str]:
    issues: list[str] = []
    for p in ob:
        if not covered(p, reads):
            issues.append("观测面未声明：%s 的 %s（声明⊄观测=过期）" % (eid, p))
    for p in reads:
        if not any(covered(o, [p]) for o in ob):
            issues.append("声明未观测到：%s 的 %s（观测⊄声明=抽取漏洞或读面已变）" % (eid, p))
    return issues


def _derived_issues(root: str, eid: str, e: dict[str, Any]) -> tuple[Any, list[str]]:
    derived, why = derive_skip_safety(root, e)
    if derived and e.get("skip_safety") and e["skip_safety"] != derived:
        return derived, ["声明级别与推导不符：%s 声明 %s，推导 %s（%s）"
                         % (eid, e["skip_safety"], derived, "; ".join(why[:3]))]
    return derived, []


def _audit_expert(root: str, eid: str, e: dict[str, Any], static: dict[str, list[str]],
                  observed: dict[str, list[str]] | None) -> tuple[dict[str, Any], list[str]]:
    reads = [str(x) for x in (e.get("reads") or [])]
    st = list((static or {}).get(eid) or [])
    ob = list(observed[eid]) if (observed and eid in observed) else None
    fact = {"declared": len(reads), "static": len(st),
            "observed": len(ob) if ob is not None else None}
    issues = _static_issues(eid, reads, st)
    derived, derived_issues = _derived_issues(root, eid, e)
    fact["derived_skip_safety"] = derived
    issues += derived_issues
    if ob is not None:
        issues += _observed_issues(eid, reads, ob)
    return fact, issues


def audit(root: str = ".", observed: dict[str, list[str]] | None = None,
          static: dict[str, list[str]] | None = None
          ) -> tuple[list[str], dict[str, Any]]:
    """三源对账 → (issues, stats)。observed/static 可注入（测试与后续接线共用）。"""
    doc = load_manifest_doc(root)
    declared = load_manifest(root)
    issues, warns = _manifest_issues(doc)
    stats: dict[str, Any] = {"experts": len(declared), "facts": {}, "warns": warns}
    for eid, e in sorted(declared.items()):
        fact, expert_issues = _audit_expert(root, eid, e, static or {}, observed)
        stats["facts"][eid] = fact
        issues += expert_issues
    return issues, stats
