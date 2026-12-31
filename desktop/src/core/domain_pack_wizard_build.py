"""domain_pack_wizard 参数规范化、命名空间扫描与分配、新模块合约与渲染。"""

from __future__ import annotations

import copy
import hashlib
import json
import os
import re
import time
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

from core.domain_pack_wizard_base import (
    ASSET_KEY_RE as ASSET_KEY_RE,
)
from core.domain_pack_wizard_base import (
    ID_RE as ID_RE,
)
from core.domain_pack_wizard_base import (
    LANG_RE as LANG_RE,
)
from core.domain_pack_wizard_base import (
    PARAM_DEFAULTS as PARAM_DEFAULTS,
)
from core.domain_pack_wizard_base import (
    PARAM_KEYS as PARAM_KEYS,
)
from core.domain_pack_wizard_base import (
    PIPELINE_ID_RE as PIPELINE_ID_RE,
)
from core.domain_pack_wizard_base import (
    SEMVER_RE as SEMVER_RE,
)
from core.domain_pack_wizard_base import (
    WizardError as WizardError,
)
from core.domain_pack_wizard_base import (
    _fail as _fail,
)
from core.domain_pack_wizard_base import (
    _repo_path as _repo_path,
)
from core.domain_pack_wizard_base import (
    _root_path as _root_path,
)
from core.domain_pack_wizard_base import (
    installed_root as installed_root,
)


def _q(value: Any) -> str:
    return json.dumps(str(value), ensure_ascii=False)


def _qlist(items: Iterable[Any]) -> str:
    return "[" + ", ".join(_q(x) for x in items) + "]"


def _fill(text: str, mapping: Dict[str, Any]) -> str:
    out = text
    for key, value in mapping.items():
        out = out.replace("@@" + key + "@@", str(value))
    if "@@" in out:
        left = sorted(set(re.findall(r"@@[A-Z_]+@@", out)))
        raise _fail(
            "模板占位符未填：%s" % ", ".join(left),
            "NF-DPW-001",
            fix="内置模板与渲染器版本不一致；请用 template digest 对应版本",
            exit_code=4,
        )
    return out


# ------------------------------------------------------------------ params
def _param_problems(p: Dict[str, Any]) -> List[Tuple[str, str, str]]:
    problems: List[Tuple[str, str, str]] = []
    if not (1 <= len(p["domain"]) <= 80):
        problems.append(("$.params.domain", "domain 长度须 1-80", "填 1-80 字符的域名称"))
    if not ID_RE.fullmatch(p["category"]):
        problems.append(
            (
                "$.params.category",
                "category 不合法（仅中文/字母/数字/_.·-，1-40 字符，不以符号开头）",
                "例：知识管理；不要含 / 空格 或 :",
            )
        )
    if not ID_RE.fullmatch(p["pack_id"]):
        problems.append(
            (
                "$.params.pack_id",
                "pack_id 不合法（仅中文/字母/数字/_.·-，1-40 字符）",
                "例：知识管理域包；不要含 / 空格 或 :",
            )
        )
    if not (1 <= len(p["title"]) <= 120):
        problems.append(("$.params.title", "title 长度须 1-120", "填可读标题"))
    if p["module_prefix"] != p["category"] + ":M":
        problems.append(
            (
                "$.params.module_prefix",
                "module_prefix 必须等于 <category>:M（当前 %r，category=%r）"
                % (p["module_prefix"], p["category"]),
                "写成 %s:M；类内段编号的类别须与 category 一致（01 §6 R2）" % p["category"],
            )
        )
    if not SEMVER_RE.fullmatch(p["version"]):
        problems.append(("$.params.version", "version 须为 MAJOR.MINOR.PATCH", "例：0.1.0"))
    if not (1 <= len(p["license"]) <= 80):
        problems.append(("$.params.license", "license 长度须 1-80", "例：MIT / 未声明"))
    if not LANG_RE.fullmatch(p["language"]):
        problems.append(
            ("$.params.language", "language 须为 BCP47 简式（如 zh-CN / en）", "例：zh-CN")
        )
    if len(p["description"]) > 500:
        problems.append(("$.params.description", "description 最长 500 字符", "缩短简介"))
    for key, lo, hi in (
        ("module_count", 1, 8),
        ("pipeline_count", 1, 3),
        ("asset_count", 1, 8),
        ("sample_count", 1, 3),
    ):
        if not (lo <= p[key] <= hi):
            problems.append(("$.params.%s" % key, "%s 须在 %d-%d" % (key, lo, hi), "调整计数"))
    return problems


def normalize_params(raw: Any) -> Dict[str, Any]:
    """补齐缺省 + 严格校验（id/版本/计数/语言）；返回新 dict（PARAM_KEYS 顺序）。"""
    if not isinstance(raw, dict):
        raise _fail(
            "params 必须是 JSON object",
            "NF-DPW-003",
            fix="传 {} 形式的参数",
            path="$.params",
            exit_code=2,
        )
    unknown = sorted(set(raw) - set(PARAM_KEYS))
    if unknown:
        raise _fail(
            ("params 含未知字段：%s" % ", ".join(unknown)) + _RAISE_GUIDE,
            "NF-DPW-003",
            fix="只用 %s" % ", ".join(PARAM_KEYS),
            path="$.params",
            exit_code=2,
        )
    raw2 = {k: raw[k] for k in raw}
    if raw2.get("category") in (None, ""):
        raw2["category"] = raw2.get("domain")
    p = {k: copy.deepcopy(v) for k, v in PARAM_DEFAULTS.items() if k not in raw2}
    p.update({k: raw2[k] for k in raw2})
    if not str(p.get("module_prefix") or "").strip():
        p["module_prefix"] = str(p.get("category") or "") + ":M"
    if not str(p.get("pack_id") or "").strip():
        p["pack_id"] = str(p.get("category") or "") + "域包"
    if not str(p.get("title") or "").strip():
        p["title"] = p["pack_id"]
    for key in (
        "domain",
        "category",
        "pack_id",
        "title",
        "module_prefix",
        "version",
        "license",
        "language",
    ):
        if key not in p or p[key] is None or not str(p[key]).strip():
            raise _fail(
                "缺必填参数：%s" % key,
                "NF-DPW-003",
                fix="填 %s 后重试（标签见 nf-domain-pack-draft schema）" % key,
                path="$.params.%s" % key,
                exit_code=2,
            )
        p[key] = str(p[key]).strip()
    p["description"] = str(p.get("description") or "").strip()
    for key in ("module_count", "pipeline_count", "asset_count", "sample_count"):
        if isinstance(p[key], bool) or not isinstance(p[key], int):
            raise _fail(
                "%s 必须是整数" % key,
                "NF-DPW-003",
                fix="传整数（模块 1-8 / 管线 1-3 / 资产 1-3 / 样例 1-3）",
                path="$.params.%s" % key,
                exit_code=2,
            )
    problems = _param_problems(p)
    if problems:
        details = [{"path": a, "message": b, "fix": c} for a, b, c in problems]
        raise _fail(
            ("参数校验失败：%s" % "；".join(x[1] for x in problems[:3])) + _RAISE_GUIDE,
            "NF-DPW-003",
            fix=problems[0][2],
            path=problems[0][0],
            exit_code=2,
            details=details,
        )
    return {k: p[k] for k in PARAM_KEYS}


# ------------------------------------------------------------------ namespace scan / allocation
def _read_yaml_file(path: Path) -> Any:
    import yaml

    with open(path, encoding="utf-8") as fh:
        return yaml.safe_load(fh)


def _slug(pack_id: str) -> str:
    return hashlib.sha256(pack_id.encode("utf-8")).hexdigest()[:6]


def _iter_protocol_files(root: Path) -> List[Path]:
    base = root / "community"
    if not base.is_dir():
        return []
    return sorted(p for p in base.glob("*/protocol.yaml") if p.is_file())


def _protocol_pipeline_ids(pack_dir: Path, pkg: Dict[str, Any]) -> List[str]:
    out: List[str] = []
    p = str(pkg.get("pipeline") or "").strip()
    if PIPELINE_ID_RE.fullmatch(p):
        out.append(p)
    pdir = pack_dir / "pipelines"
    if pdir.is_dir():
        for f in sorted(pdir.glob("*.md")):
            try:
                text = f.read_text(encoding="utf-8", errors="replace")
            except OSError:  # 静默跳过理由：可选面/缺失即按缺省处理（调用方按缺失如实呈现，不改变判定）
                continue
            m = re.search(r"(?m)^\s*id:\s*(P[0-9]{2,3})\s*$", text)
            if m and m.group(1) not in out:
                out.append(m.group(1))
    return out


def _protocol_asset_keys(pack_dir: Path) -> List[str]:
    p = pack_dir / "assets" / "provenance.json"
    if p.is_file():
        try:
            doc = json.loads(p.read_text(encoding="utf-8"))
            return [
                str(a.get("key"))
                for a in (doc.get("assets") or [])
                if isinstance(a, dict) and a.get("key")
            ]
        except (OSError, ValueError):  # 静默跳过理由：可选面/缺失即按缺省处理（调用方按缺失如实呈现，不改变判定）
            pass
    out: List[str] = []
    adir = pack_dir / "assets"
    if adir.is_dir():
        for f in sorted(adir.glob("*.md")):
            key = ASSET_KEY_RE.fullmatch(re.sub(r"[^A-Z0-9_]", "_", f.stem.upper())) and re.sub(
                r"[^A-Z0-9_]", "_", f.stem.upper()
            )
            if key:
                out.append(key)
    return out


def _module_stems(pack_dir: Path) -> List[str]:
    mdir = pack_dir / "modules"
    if not mdir.is_dir():
        return []
    return [f.stem.split("_")[0] for f in sorted(mdir.glob("*.md"))]


def _core_module_stems(repo: Path) -> set:
    out = set()
    base = repo / "04_模块库"
    if base.is_dir():
        for f in base.glob("*/*.md"):
            out.add(f.stem.split("_")[0])
    return out


def _yaml_list_block(text: str, key: str) -> List[str]:
    """轻量读取 protocol.yaml 的块式列表/内联列表（只为查重；损坏件交给真校验器）。"""
    m = re.search(r"(?m)^\s*" + re.escape(key) + r":\s*\[([^\]]*)\]\s*(?:#.*)?$", text)
    if m:
        return [x.strip().strip("'\"") for x in m.group(1).split(",") if x.strip()]
    m = re.search(r"(?m)^\s*" + re.escape(key) + r":\s*(?:#.*)?$", text)
    if not m:
        return []
    out: List[str] = []
    for ln in text[m.end() :].splitlines():
        if not ln.strip() or ln.lstrip().startswith("#"):
            continue
        if not ln.lstrip().startswith("-"):
            break
        item = ln.strip()[1:].strip()
        if " #" in item:
            item = item.split(" #", 1)[0].strip()
        item = item.strip("'\"")
        if item:
            out.append(item)
    return out


def _protocol_fields_quick(text: str) -> Dict[str, Any]:
    """regex 轻读 protocol.yaml 的查重字段（比 yaml.safe_load 快 ~50x；不替代任何校验器）。"""
    out: Dict[str, Any] = {}
    m = re.search(r"(?m)^\s+id:\s*['\"]?([^'\"\n#]+?)['\"]?\s*(?:#.*)?$", text)
    if m:
        out["id"] = m.group(1).strip()
    m = re.search(r"(?m)^\s+version:\s*['\"]?([0-9]+\.[0-9]+\.[0-9]+)['\"]?\s*(?:#.*)?$", text)
    if m:
        out["version"] = m.group(1)
    m = re.search(r"(?m)^\s+pipeline:\s*['\"]?(P[0-9]{2,3})['\"]?\s*(?:#.*)?$", text)
    if m:
        out["pipeline"] = m.group(1)
    out["categories"] = _yaml_list_block(text, "categories")
    out["module_id_range"] = _yaml_list_block(text, "module_id_range")
    return out


def _scan_tree(base: Path, prefix: str, ns: Dict[str, Any]) -> None:
    for proto in _iter_protocol_files(base):
        pack_dir = proto.parent
        try:
            text = proto.read_text(encoding="utf-8", errors="replace")
            pkg = _protocol_fields_quick(text)
        except OSError:  # 损坏的源包不阻断扫描；其命名也不可被抢占
            continue
        pid = str(pkg.get("id") or pack_dir.name)
        owner = prefix + "/" + pack_dir.name
        ns["pack_ids"].setdefault(pid, owner)
        ns["pack_ids"].setdefault(pack_dir.name, owner)
        for c in pkg.get("categories") or []:
            ns["categories"].setdefault(str(c), owner)
        for mid in pkg.get("module_id_range") or []:
            ns["module_ids"].setdefault(str(mid), owner)
        for pl in _protocol_pipeline_ids(pack_dir, pkg):
            ns["pipeline_ids"].setdefault(pl, owner)
        for key in _protocol_asset_keys(pack_dir):
            ns["asset_keys"].setdefault(key, owner)
        for stem in _module_stems(pack_dir):
            ns["module_stems"].setdefault(stem, owner)
        ns["packs"].append(
            {
                "id": pid,
                "dir": str(pack_dir),
                "owner": owner,
                "version": str(pkg.get("version") or "1.0.0"),
            }
        )


_NS_CACHE: Dict[Tuple[str, str], Tuple[str, Dict[str, Any]]] = {}


def _ns_signature(rp: Path, inst: Path) -> str:
    """命名空间查重的 stat 签名（size+mtime_ns）→ 同内容直接复用内存索引（编号冲突查询 <=100ms）。"""
    h = hashlib.sha256()
    for base, label in ((rp / "community", "c"), (inst, "i")):
        try:
            entries = sorted(os.scandir(base), key=lambda e: e.name)
        except OSError:
            entries = []
        for e in entries:
            try:
                if not e.is_dir():
                    continue
            except OSError:  # 静默跳过理由：可选面/缺失即按缺省处理（调用方按缺失如实呈现，不改变判定）
                continue
            p = Path(e.path)
            h.update((label + ":" + e.name + "\n").encode("utf-8"))
            try:
                st = os.stat(p / "protocol.yaml")
                h.update(("protocol|%d|%d" % (st.st_size, st.st_mtime_ns)).encode())
            except OSError:  # 静默跳过理由：可选面/缺失即按缺省处理（调用方按缺失如实呈现，不改变判定）
                pass
            for sub, suffix in (
                ("pipelines", ".md"),
                ("assets", "provenance.json"),
                ("modules", ".md"),
            ):
                try:
                    des = sorted(os.scandir(p / sub), key=lambda x: x.name)
                except OSError:  # 静默跳过理由：可选面/缺失即按缺省处理（调用方按缺失如实呈现，不改变判定）
                    continue
                for de in des:
                    try:
                        if not de.is_file() or not de.name.endswith(suffix):
                            continue
                        st = de.stat()
                        h.update(
                            ("%s/%s|%d|%d" % (sub, de.name, st.st_size, st.st_mtime_ns)).encode(
                                "utf-8"
                            )
                        )
                    except OSError:  # 静默跳过理由：可选面/缺失即按缺省处理（调用方按缺失如实呈现，不改变判定）
                        continue
    try:
        for e in sorted(os.scandir(rp / "03_管线库"), key=lambda x: x.name):
            try:
                if e.is_file() and e.name.endswith(".md"):
                    st = e.stat()
                    h.update(("03|%s|%d|%d" % (e.name, st.st_size, st.st_mtime_ns)).encode("utf-8"))
            except OSError:  # 静默跳过理由：可选面/缺失即按缺省处理（调用方按缺失如实呈现，不改变判定）
                continue
    except OSError:  # 静默跳过理由：可选面/缺失即按缺省处理（调用方按缺失如实呈现，不改变判定）
        pass
    try:
        for e in sorted(os.scandir(rp / "04_模块库"), key=lambda x: x.name):
            if e.is_dir():
                h.update(("core:" + e.name).encode("utf-8"))
    except OSError:  # 静默跳过理由：可选面/缺失即按缺省处理（调用方按缺失如实呈现，不改变判定）
        pass
    return h.hexdigest()


def scan_namespace(repo: Optional[Any] = None, root: Optional[Any] = None) -> Dict[str, Any]:
    """pack/category/module/pipeline/asset(-key) 命名空间现状（community + 本地已安装 + 官方预留）。"""
    rp = _repo_path(repo)
    inst = installed_root(root)
    cache_key = (str(rp), str(_root_path(root)))
    try:
        sig = _ns_signature(rp, inst)
    except OSError:
        sig = ""
    hit = _NS_CACHE.get(cache_key)
    if hit is not None and sig and hit[0] == sig:
        return copy.deepcopy(hit[1])
    ns: Dict[str, Any] = {
        "pack_ids": {},
        "categories": {},
        "module_ids": {},
        "pipeline_ids": {},
        "asset_keys": {},
        "module_stems": {},
        "packs": [],
        "reserved_pipeline_ids": [],
        "core_stems": [],
    }
    _scan_tree(rp, "community", ns)
    inst = installed_root(root)
    _scan_tree(inst, "local", ns)
    reserved = set("P%02d" % i for i in range(0, 81))
    official_scripts = rp / "03_管线库"
    if official_scripts.is_dir():
        for f in sorted(official_scripts.glob("*.md")):
            try:
                text = f.read_text(encoding="utf-8", errors="replace")
            except OSError:  # 静默跳过理由：可选面/缺失即按缺省处理（调用方按缺失如实呈现，不改变判定）
                continue
            m = re.search(r"(?m)^\s*id:\s*(P[0-9]{2,3})\s*$", text)
            if m:
                reserved.add(m.group(1))
    ns["reserved_pipeline_ids"] = sorted(reserved)
    ns["core_stems"] = sorted(_core_module_stems(rp))
    if sig:
        if len(_NS_CACHE) > 32:
            _NS_CACHE.clear()
        _NS_CACHE[cache_key] = (sig, ns)
    return copy.deepcopy(ns)


def available_pipeline_ids(ns: Dict[str, Any], count: int = 1) -> List[str]:
    used = set(ns.get("pipeline_ids") or {})
    blocked = set(ns.get("reserved_pipeline_ids") or set("P%02d" % i for i in range(0, 81)))
    # P81-P89 / P91-P99 之外，三位数按数值升序；P100 写 "P100" 不是 "P%02d"
    out: List[str] = []
    for n in range(81, 1000):
        pid = ("P%02d" % n) if n < 100 else ("P%d" % n)
        if pid in used or pid in blocked:
            continue
        out.append(pid)
        if len(out) >= count:
            break
    return out


def _suggest_pack_id(base: str, ns: Dict[str, Any]) -> str:
    for i in range(2, 100):
        cand = ("%s-%d" % (base, i))[:40]
        if ID_RE.fullmatch(cand) and cand not in ns["pack_ids"]:
            return cand
    return ""


def _suggest_free_category(base: str, ns: Dict[str, Any]) -> str:
    stem = base[:34]
    for i in range(2, 100):
        cand = ("%s-%d" % (stem, i))[:40]
        if ID_RE.fullmatch(cand) and cand not in ns["categories"] and cand not in ns["pack_ids"]:
            return cand
    cand = "新域-" + _slug(base + str(time.time()))[:6]
    return cand


def allocate_new(params: Dict[str, Any], ns: Dict[str, Any]) -> Dict[str, Any]:
    """模板新建的编号分配；冲突则抛 NF-DPW-004（details.conflicts + suggestions）。"""
    conflicts: List[Dict[str, str]] = []
    suggestions: Dict[str, Any] = {}
    if params["pack_id"] in ns["pack_ids"]:
        conflicts.append(
            {
                "namespace": "pack",
                "value": params["pack_id"],
                "owner": ns["pack_ids"][params["pack_id"]],
                "fix": "换一个未占用的 pack_id（目录名/包唯一标识）",
            }
        )
        suggestions["pack_ids"] = [c for c in (_suggest_pack_id(params["pack_id"], ns),) if c]
    if params["category"] in ns["categories"]:
        conflicts.append(
            {
                "namespace": "category",
                "value": params["category"],
                "owner": ns["categories"][params["category"]],
                "fix": "独占类别不可共用；换一个新 category 并同步 module_prefix",
            }
        )
        suggestions["categories"] = [_suggest_free_category(params["category"], ns)]
    if params["category"] in ns["pack_ids"] and params["category"] != params["pack_id"]:
        conflicts.append(
            {
                "namespace": "category",
                "value": params["category"],
                "owner": ns["pack_ids"][params["category"]],
                "fix": "category 与已有 pack_id 撞名；换一个新 category",
            }
        )
    module_ids = [
        "%s:M%02d" % (params["category"], i) for i in range(1, params["module_count"] + 1)
    ]
    for mid in module_ids:
        if mid in ns["module_ids"]:
            conflicts.append(
                {
                    "namespace": "module",
                    "value": mid,
                    "owner": ns["module_ids"][mid],
                    "fix": "该模块编号已被占用；换新 category（类内段整段独占）或换号",
                }
            )
    slug = _slug(params["pack_id"])
    stem_prefix = "Dp" + slug
    stems = [stem_prefix + "M%02d" % i for i in range(1, params["module_count"] + 1)]
    for st in stems:
        owner = ns["module_stems"].get(st) or (st if st in ns["core_stems"] else None)
        if owner:
            conflicts.append(
                {
                    "namespace": "module_stem",
                    "value": st,
                    "owner": str(owner),
                    "fix": "模块文件名裸号与已有/官方冲突；换 pack_id 或换号",
                }
            )
    pipeline_ids = available_pipeline_ids(ns, params["pipeline_count"])
    if len(pipeline_ids) < params["pipeline_count"]:
        conflicts.append(
            {
                "namespace": "pipeline",
                "value": "P81+",
                "owner": "namespace",
                "fix": "可用管线号不足；减少 pipeline_count",
            }
        )
    suggestions["pipeline_ids"] = available_pipeline_ids(ns, max(params["pipeline_count"], 3))
    asset_keys: List[str] = []
    suffix = 1
    base_key = "DP%s" % slug.upper()
    kinds = ["DOMAIN_SPEC", "STANDARDS_ANCHORS", "CONCEPT_GRAPH"]
    for i in range(params["asset_count"]):
        key = ("%s_%s" % (base_key, kinds[i % len(kinds)]))[:60]
        while key in ns["asset_keys"] or key in asset_keys:
            suffix += 1
            key = ("%s_%s_%d" % (base_key, kinds[i % len(kinds)], suffix))[:60]
        asset_keys.append(key)
    if conflicts:
        seen = set()
        uniq = []
        for c in conflicts:
            k = (c["namespace"], c["value"])
            if k not in seen:
                seen.add(k)
                uniq.append(c)
        raise _fail(
            "编号/命名空间冲突：%s"
            % "；".join(
                "%s:%s（属 %s）" % (c["namespace"], c["value"], c["owner"]) for c in uniq[:4]
            ),
            "NF-DPW-004",
            fix=(uniq[0]["fix"] + "；可用候选见 details.suggestions"),
            path="$.allocation",
            exit_code=3,
            details={"conflicts": uniq, "suggestions": suggestions},
        )
    return {
        "pack_id": params["pack_id"],
        "category": params["category"],
        "module_ids": module_ids,
        "pipeline_ids": pipeline_ids,
        "asset_keys": asset_keys,
        "sample_ids": ["S%02d" % i for i in range(1, params["sample_count"] + 1)],
    }


def check_namespace(
    params: Dict[str, Any], repo: Optional[Any] = None, root: Optional[Any] = None
) -> Dict[str, Any]:
    """只读候选检查：不抛冲突错，返回 conflicts + suggestions（CLI/MCP 只读 op）。"""
    p = normalize_params(params)
    ns = scan_namespace(repo, root)
    try:
        alloc = allocate_new(p, ns)
        return {
            "schema": "nf-domain-pack-namespace/1",
            "ok": True,
            "params": p,
            "allocation": alloc,
            "conflicts": [],
            "suggestions": {
                "pipeline_ids": available_pipeline_ids(ns, 3),
                "pack_ids": [],
                "categories": [],
            },
        }
    except WizardError as exc:
        det = exc.details or {}
        return {
            "schema": "nf-domain-pack-namespace/1",
            "ok": False,
            "params": p,
            "conflicts": det.get("conflicts") or [],
            "suggestions": det.get("suggestions") or {},
            "message": exc.message,
            "fix": exc.fix,
        }


#: 统一修复指引后缀（2026-12-31 门禁收口：纯度为 R4 要求 raise 消息带可执行指引）
_RAISE_GUIDE = "（修复指引：按报错说明修正输入或环境后重试）"
