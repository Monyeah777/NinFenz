"""domain_pack_wizard 草案校验：结构/残留检查与既有校验器实跑、edit。"""
from __future__ import annotations

import copy
import hashlib
import json
import re
import shutil
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from core.domain_pack_wizard_base import (
    KINDS as KINDS,
)
from core.domain_pack_wizard_base import (
    LIST_SCHEMA as LIST_SCHEMA,
)
from core.domain_pack_wizard_base import (
    PARAM_KEYS as PARAM_KEYS,
)
from core.domain_pack_wizard_base import (
    REQUIRED_KINDS as REQUIRED_KINDS,
)
from core.domain_pack_wizard_base import (
    VALIDATOR_LABEL as VALIDATOR_LABEL,
)
from core.domain_pack_wizard_base import (
    WizardError as WizardError,
)
from core.domain_pack_wizard_base import (
    _atomic_write_text as _atomic_write_text,
)
from core.domain_pack_wizard_base import (
    _fail as _fail,
)
from core.domain_pack_wizard_base import (
    _now as _now,
)
from core.domain_pack_wizard_base import (
    _repo_path as _repo_path,
)
from core.domain_pack_wizard_base import (
    _root_path as _root_path,
)
from core.domain_pack_wizard_base import (
    _sha256_text as _sha256_text,
)
from core.domain_pack_wizard_base import (
    canonical_digest as canonical_digest,
)
from core.domain_pack_wizard_base import (
    draft_path as draft_path,
)
from core.domain_pack_wizard_base import (
    drafts_dir as drafts_dir,
)
from core.domain_pack_wizard_base import (
    store_root as store_root,
)
from core.domain_pack_wizard_build import (
    allocate_new as allocate_new,
)
from core.domain_pack_wizard_build import (
    normalize_params as normalize_params,
)
from core.domain_pack_wizard_build import (
    scan_namespace as scan_namespace,
)
from core.domain_pack_wizard_render import (
    _load_draft as _load_draft,
)
from core.domain_pack_wizard_render import (
    _new_context as _new_context,
)
from core.domain_pack_wizard_render import (
    _new_files as _new_files,
)
from core.domain_pack_wizard_render import (
    _save_draft as _save_draft,
)
from core.domain_pack_wizard_render import (
    _schema_errors as _schema_errors,
)
from core.domain_pack_wizard_render import (
    compose_record as compose_record,
)
from core.domain_pack_wizard_render import (
    derive_state as derive_state,
)
from core.domain_pack_wizard_render import (
    draft_id_of as draft_id_of,
)
from core.domain_pack_wizard_templates import (
    builtin_template as builtin_template,
)
from core.domain_pack_wizard_templates import (
    template_manifest as template_manifest,
)
from core.domain_pack_wizard_templates import (
    template_ref as template_ref,
)


def list_templates() -> Dict[str, Any]:
    return template_manifest()


def new_draft(root: Optional[Any] = None, repo: Optional[Any] = None,
              params: Optional[Dict[str, Any]] = None, at: Optional[str] = None) -> Dict[str, Any]:
    """空白新建：参数 → 编号查重/分配 → 模板生成完整草案 → 持久化（同参同模板幂等）。"""
    p = normalize_params(params or {})
    rt, rp = _root_path(root), _repo_path(repo)
    tpl = builtin_template()
    tref = template_ref(tpl)
    ns = scan_namespace(rp, rt)
    alloc = allocate_new(p, ns)
    did = draft_id_of(tref, p, alloc, None)
    ctx = _new_context(p, alloc, tref, did)
    files = _new_files(ctx, tpl)
    rec = compose_record(tref, p, alloc, files, None, draft_id=did)
    path = draft_path(rt, did)
    if path.exists():
        existing = _load_draft(rt, did)
        if existing["draft_digest"] == rec["draft_digest"]:
            return existing
        raise _fail("草案 id 冲突：%s 已存在且内容不同" % did, 'NF-DPW-005',
                          fix="换参数，或显式删除旧草案文件后重试", path="$.id", exit_code=3)
    _save_draft(rt, rec)
    return rec


def show_draft(root: Optional[Any] = None, draft_id: str = "") -> Dict[str, Any]:
    return _load_draft(root, draft_id)


def list_drafts(root: Optional[Any] = None) -> Dict[str, Any]:
    rt = _root_path(root)
    d = drafts_dir(rt)
    drafts: List[Dict[str, Any]] = []
    invalid: List[Dict[str, str]] = []
    if d.is_dir():
        for f in sorted(d.glob("dpd_*.json")):
            try:
                rec = _load_draft(rt, f.stem)
            except WizardError as exc:
                invalid.append({"file": f.name, "error": "%s %s" % (exc.code, exc.message)})
                continue
            except Exception as exc:  # noqa: BLE001
                invalid.append({"file": f.name, "error": str(exc)})
                continue
            v = rec.get("validation") if isinstance(rec.get("validation"), dict) else None
            drafts.append({"id": rec["id"], "state": rec["state"], "pack_id": rec["params"]["pack_id"],
                           "title": rec["params"]["title"], "version": rec["params"]["version"],
                           "draft_digest": rec["draft_digest"],
                           "validated_digest": (v.get("validated_digest") if v else None),
                           "validation_ok": (v.get("ok") if v else None),
                           "installed": rec["state"] == "installed"})
    doc = {"schema": LIST_SCHEMA, "root": str(rt), "count": len(drafts),
           "drafts": drafts, "invalid": invalid}
    errs = _schema_errors(doc, "nf-domain-pack-list")
    if errs:
        raise _fail("草案清单自检失败：%s" % errs[0][:300], 'NF-DPW-001',
                          fix="报告为内部一致性缺陷；请重跑 list", path="$")
    return doc


# ------------------------------------------------------------------ validation (existing validators)
_FIX_BY_SOURCE = {
    "protocol.self_check": "按 01 §6.1 protocol.yaml 字段表修正 protocol.yaml（schema_version / module_id_range / modules / mount_layers）后重验",
    "schema_lint": "按 protocol/schema/*.json 修正该文件的字段/枚举/必填（schema 违例）；修改后重新 validate",
    "pipelinerun": "按管线声明与模块机读契约修正：模块须在册、layer/inputs/publish/subscribe 须与管线层一致；修改后重新 validate",
    "conformance_scan": "声明级别须 <= 可证级别（草稿包 L1）；模块/包 conformance 不得虚标 L2/L3；修改后重新 validate",
    "v6_14_workbench": "按 gap.fix 修正模块契约/依赖/事件/资产后重验",
}
_KIND_PREFIX = {"protocol": ("protocol.yaml",), "module": ("modules/",), "pipeline": ("pipelines/",),
                "asset": ("assets/",), "sample": ("samples/",), "readme": ("README.md",)}


def _issue(code: str, source: str, path: str, message: str, fix: str = "") -> Dict[str, str]:
    return {"code": code, "source": source, "path": (str(path) or "$")[:300],
            "message": str(message)[:900], "fix": (fix or _FIX_BY_SOURCE.get(source)
                                                      or "按问题修正后重新 validate")[:400]}


def _safe_rel(rel: Any) -> bool:
    if not isinstance(rel, str) or not rel:
        return False
    if rel.startswith("/") or "\\" in rel or re.match(r"^[A-Za-z]:", rel):
        return False
    parts = rel.split("/")
    if any(p in ("", ".", "..") for p in parts):
        return False
    if any(ord(c) < 32 for c in rel):
        return False
    return True


def _contains_token(text: str, tok: str) -> bool:
    if not tok:
        return False
    if re.fullmatch(r"[A-Za-z0-9_]+", tok):
        return re.search(r"(?<![A-Za-z0-9_])" + re.escape(tok) + r"(?![A-Za-z0-9_])", text) is not None
    return tok in text


def _residual_old_tokens(rec: Dict[str, Any]) -> List[str]:
    cf = (rec.get("basis") or {}).get("copied_from")
    if not isinstance(cf, dict):
        return []
    toks: List[str] = []
    for key in ("pack", "id", "old_category"):
        v = cf.get(key)
        if isinstance(v, str) and v.strip():
            toks.append(v.strip())
    for key in ("old_module_ids", "old_pipeline_ids", "old_asset_keys"):
        for v in cf.get(key) or []:
            if isinstance(v, str) and v.strip():
                toks.append(v.strip())
    return sorted(set(toks), key=lambda s: (-len(s), s))


def _residual_issues(rec: Dict[str, Any]) -> List[Dict[str, str]]:
    old_tokens = _residual_old_tokens(rec)
    if not old_tokens:
        return []
    alloc = rec.get("allocation") or {}
    new_tokens = [rec["params"]["pack_id"], rec["params"]["category"], rec["params"]["title"],
                  *alloc.get("module_ids", []), *alloc.get("pipeline_ids", []), *alloc.get("asset_keys", [])]
    out: List[Dict[str, str]] = []
    for f in rec.get("files") or []:
        text = str(f.get("content") or "")
        if str(f.get("path") or "").endswith(".json"):
            try:
                _obj = json.loads(text)

                def _strip_cf(x):
                    if isinstance(x, dict):
                        return {k: _strip_cf(v) for k, v in x.items() if k != "copied_from"}
                    if isinstance(x, list):
                        return [_strip_cf(v) for v in x]
                    return x

                text = json.dumps(_strip_cf(_obj), ensure_ascii=False, sort_keys=True)
            except ValueError:  # 静默跳过理由：可选面/缺失即按缺省处理（调用方按缺失如实呈现，不改变判定）
                pass
        if str(f.get("path") or "") == "README.md":
            text = "\n".join(ln for ln in text.splitlines() if not ln.strip().startswith(
                ("- 新包名：", "- 管线：", "- 资产数：", "- copied_from：", "- 旧 id 已重写")))
        masked = text
        for tok in sorted({str(t) for t in new_tokens if t}, key=len, reverse=True):
            if tok:
                masked = masked.replace(tok, "\x00")
        hits = [t for t in old_tokens if _contains_token(masked, t)]
        if hits:
            out.append(_issue("NF-DPW-011", "copy.residual", f["path"],
                              "旧 id/前缀残留：%s（复制必须完整重写旧 id；近似的 cp 不允许）" % ", ".join(hits[:5]),
                              "把残留的旧 id/前缀改为新 id/前缀，或重新 copy-from-pack；残留旧 id 不允许安装"))
    return out


def _file_content_issues(f: Dict[str, Any], rel: str, kind: str) -> List[Dict[str, str]]:
    issues: List[Dict[str, str]] = []
    if not str(f.get("content") or "").strip():
        issues.append(_issue("NF-DPW-020", "draft.structure", rel, "空文件（空壳不允许安装）：%s" % rel,
                             "写入实质内容后重新 validate"))
    if _sha256_text(str(f.get("content") or "")) != f.get("digest"):
        issues.append(_issue("NF-DPW-015", "draft.structure", rel, "文件 digest 与 content 不符（可能被手改）",
                             "用 show/edit 或重新生成；不得只手改 digest"))
    if not any(rel == p or rel.startswith(p) for p in _KIND_PREFIX[kind]):
        issues.append(_issue("NF-DPW-015", "draft.structure", rel, "文件路径与 kind=%s 约定不符" % kind,
                             "protocol→protocol.yaml；module→modules/；pipeline→pipelines/；asset→assets/；sample→samples/；readme→README.md"))
    return issues


def _required_kind_issues(by_kind: Dict[str, List[Dict[str, Any]]]) -> List[Dict[str, str]]:
    issues: List[Dict[str, str]] = []
    for kind in REQUIRED_KINDS:
        if not by_kind[kind]:
            issues.append(_issue("NF-DPW-020", "draft.structure", "$.files",
                                 "缺必需文件类别：%s（缺类/空壳不允许安装）" % kind,
                                 "补齐 %s 文件后重新 validate" % kind))
    return issues


def _allocation_count_issues(by_kind: Dict[str, List[Dict[str, Any]]],
                             alloc: Dict[str, Any]) -> List[Dict[str, str]]:
    issues: List[Dict[str, str]] = []
    for kind, key, label in (("module", "module_ids", "modules/"), ("pipeline", "pipeline_ids", "pipelines/"),
                             ("sample", "sample_ids", "samples/")):
        n_files = len(by_kind[kind])
        n_alloc = len(alloc.get(key) or [])
        if n_files != n_alloc:
            issues.append(_issue("NF-DPW-015", "draft.structure", label,
                                 "%s 文件数 %d != allocation.%s %d" % (kind, n_files, key, n_alloc),
                                 "补齐/删除%s文件，或重新生成草案" % {"module": "模块", "pipeline": "管线", "sample": "样例"}[kind]))
    return issues


def _protocol_structure_issues(by_kind: Dict[str, List[Dict[str, Any]]],
                               alloc: Dict[str, Any]) -> List[Dict[str, str]]:
    issues: List[Dict[str, str]] = []
    prot = next((f["content"] for f in by_kind["protocol"] if f["path"] == "protocol.yaml"), None)
    pkg: Dict[str, Any] = {}
    if prot is not None:
        try:
            import yaml
            doc = yaml.safe_load(prot) or {}
            pkg = doc.get("package") if isinstance(doc, dict) else {}
            if not isinstance(pkg, dict):
                pkg = {}
        except Exception as exc:  # noqa: BLE001 - 由 schema_lint/self_check 另行给结构化问题
            pkg = {}
            issues.append(_issue("NF-DPW-015", "draft.structure", "protocol.yaml",
                                 "protocol.yaml 不可解析：%s" % exc, "修复 YAML 语法后重新 validate"))
    if pkg:
        got_ids = [str(x) for x in (pkg.get("module_id_range") or [])]
        if got_ids != list(alloc.get("module_ids") or []):
            issues.append(_issue("NF-DPW-015", "draft.structure", "protocol.yaml",
                                 "module_id_range 与 allocation.module_ids 不一致（%r != %r）" % (got_ids, alloc.get("module_ids")),
                                 "同步 protocol.yaml module_id_range / modules 与 allocation，或重新生成草案"))
        if str(pkg.get("id") or "") != alloc.get("pack_id"):
            issues.append(_issue("NF-DPW-015", "draft.structure", "protocol.yaml",
                                 "package.id 与 allocation.pack_id 不一致", "同步 package.id 或用新参数重新生成"))
        if [str(x) for x in (pkg.get("categories") or [])] != [alloc.get("category")]:
            issues.append(_issue("NF-DPW-015", "draft.structure", "protocol.yaml",
                                 "package.categories 与 allocation.category 不一致", "独占类别须与 category 一致"))
        pls = list(alloc.get("pipeline_ids") or [])
        if pls and str(pkg.get("pipeline") or "") != pls[0]:
            issues.append(_issue("NF-DPW-015", "draft.structure", "protocol.yaml",
                                 "package.pipeline 与 allocation.pipeline_ids[0] 不一致", "同步 package.pipeline 或重新生成"))
        acount = (pkg.get("assets") or {}).get("count")
        if acount != len(alloc.get("asset_keys") or []):
            issues.append(_issue("NF-DPW-015", "draft.structure", "protocol.yaml",
                                 "package.assets.count %r != allocation.asset_keys %d" % (acount, len(alloc.get("asset_keys") or [])),
                                 "同步 assets.count 与资产文件数，或重新生成"))
    return issues


def _provenance_issues(by_kind: Dict[str, List[Dict[str, Any]]],
                       alloc: Dict[str, Any]) -> List[Dict[str, str]]:
    issues: List[Dict[str, str]] = []
    prov_file = next((f for f in by_kind["asset"] if f["path"] == "assets/provenance.json"), None)
    if prov_file is not None:
        try:
            pdoc = json.loads(prov_file["content"])
            keys = [str(a.get("key")) for a in (pdoc.get("assets") or []) if isinstance(a, dict)]
            if sorted(keys) != sorted(alloc.get("asset_keys") or []):
                issues.append(_issue("NF-DPW-015", "draft.structure", "assets/provenance.json",
                                     "provenance.json assets[].key 与 allocation.asset_keys 不一致", "同步 provenance 资产键或重新生成"))
        except ValueError:
            issues.append(_issue("NF-DPW-015", "draft.structure", "assets/provenance.json",
                                 "assets/provenance.json 不是合法 JSON", "修复 JSON 后重新 validate"))
    elif by_kind["asset"]:
        issues.append(_issue("NF-DPW-020", "draft.structure", "assets/provenance.json",
                             "缺 assets/provenance.json（资产须有 provenance 台账）", "补 provenance.json（key/file/module/added）后重验"))
    return issues


def _readme_structure_issues(rec: Dict[str, Any], by_kind: Dict[str, List[Dict[str, Any]]],
                             alloc: Dict[str, Any]) -> List[Dict[str, str]]:
    issues: List[Dict[str, str]] = []
    readme = next((f["content"] for f in by_kind["readme"] if f["path"] == "README.md"), None)
    if readme is None:
        return issues
    title = str(rec["params"].get("title") or "")
    pls = list(alloc.get("pipeline_ids") or [])
    if title and title not in readme:
        issues.append(_issue("NF-DPW-015", "draft.structure", "README.md",
                             "README 缺包名（title=%r；check14 ⑥ 双源一致）" % title, "在 README 标题/正文写入包名 title"))
    if pls and pls[0] not in readme:
        issues.append(_issue("NF-DPW-015", "draft.structure", "README.md",
                             "README 缺管线 id（%s；check14 ⑥ 双源一致）" % pls[0], "在 README 写入 pipeline id"))
    need_count = str(len(alloc.get("asset_keys") or []))
    if need_count not in readme:
        issues.append(_issue("NF-DPW-015", "draft.structure", "README.md",
                             "README 缺资产数 %s 字样（check14 ⑥ 双源一致）" % need_count, "在 README 写入 assets.count"))
    return issues


def _structural_issues(rec: Dict[str, Any]) -> List[Dict[str, str]]:
    issues: List[Dict[str, str]] = []
    files = rec.get("files") or []
    alloc = rec.get("allocation") or {}
    by_kind: Dict[str, List[Dict[str, Any]]] = {k: [] for k in KINDS}
    seen: set = set()
    for f in files:
        rel = str(f.get("path") or "")
        if not _safe_rel(rel):
            issues.append(_issue("NF-DPW-015", "draft.structure", rel or "$.files",
                                 "文件路径不安全/不合法：%r（必须相对 POSIX 路径；无 .. / 反斜杠 / 盘符）" % rel,
                                 "改用相对路径且不含 .. 与反斜杠；越界路径拒绝"))
        if rel in seen:
            issues.append(_issue("NF-DPW-015", "draft.structure", rel, "文件路径重复：%s" % rel,
                                 "每个 path 只能出现一次"))
        seen.add(rel)
        kind = str(f.get("kind") or "")
        if kind not in KINDS:
            issues.append(_issue("NF-DPW-015", "draft.structure", rel, "未知文件类别：%r" % kind,
                                 "kind 只能是 %s" % "/".join(KINDS)))
            continue
        by_kind[kind].append(f)
        issues += _file_content_issues(f, rel, kind)
    issues += _required_kind_issues(by_kind)
    issues += _allocation_count_issues(by_kind, alloc)
    issues += _protocol_structure_issues(by_kind, alloc)
    issues += _provenance_issues(by_kind, alloc)
    issues += _readme_structure_issues(rec, by_kind, alloc)
    issues += _residual_issues(rec)
    return issues



def _copy_file(src: Path, dst: Path) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(src, dst)


def _build_validation_root(rec: Dict[str, Any], rp: Path, vroot: Path) -> None:
    """把草案写成 mini repo（community/<pack> + 只读核心镜像），让既有校验器按原代码路径实跑。"""
    pack = str(rec["allocation"]["pack_id"])
    for f in rec.get("files") or []:
        rel = str(f["path"])
        if not _safe_rel(rel):
            continue
        dest = vroot / "community" / pack / Path(*rel.split("/"))
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(str(f["content"]), encoding="utf-8", newline="\n")
    # 04_模块库 / 03_管线库：仅复制 md（schema_lint / pipelinerun / conformance_scan 的读面）
    for sub, pattern in (("04_模块库", "*/*.md"), ("03_管线库", "*.md")):
        src_dir = rp / sub
        if src_dir.is_dir():
            for s in sorted(src_dir.glob(pattern)):
                _copy_file(s, vroot / sub / s.relative_to(src_dir))
    # protocol/schema 全量 + export_conformance + 其 evidence 文件 + verify.sh（conformance_scan 的导出面判据）
    sdir = rp / "protocol" / "schema"
    if sdir.is_dir():
        for s in sorted(sdir.glob("*.json")):
            _copy_file(s, vroot / "protocol" / "schema" / s.name)
    man = rp / "protocol" / "export_conformance.json"
    if man.is_file():
        _copy_file(man, vroot / "protocol" / "export_conformance.json")
        try:
            mdoc = json.loads(man.read_text(encoding="utf-8"))
            for item in mdoc.get("items") or []:
                for ev in (item.get("evidence") or []) if isinstance(item, dict) else []:
                    src = rp / str(ev)
                    if src.is_file():
                        _copy_file(src, vroot / Path(*str(ev).replace("\\", "/").split("/")))
        except (OSError, ValueError):  # 静默跳过理由：可选面/缺失即按缺省处理（调用方按缺失如实呈现，不改变判定）
            pass
    if (rp / "verify.sh").is_file():
        _copy_file(rp / "verify.sh", vroot / "verify.sh")
    # registry：仅官方核心 modules（protocols=[]）——草稿包尚未在册，故声明 L1
    reg_src = rp / "desktop" / "src" / "core" / "registry.json"
    if reg_src.is_file():
        try:
            real = json.loads(reg_src.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            real = {}
        minimal = {"registry_schema_version": real.get("registry_schema_version", "2"),
                   "schema_name": real.get("schema_name", "nf-registry/1"),
                   "modules": real.get("modules") or [],
                   "protocols": [],
                   "mount_points": real.get("mount_points") or {},
                   "subscriptions": real.get("subscriptions") or {}}
        _atomic_write_text(vroot / "desktop" / "src" / "core" / "registry.json",
                           json.dumps(minimal, ensure_ascii=False, sort_keys=True, indent=2) + "\n")
    _atomic_write_text(vroot / "05_资产库" / "provenance.json",
                       json.dumps({"schema_version": "1", "assets": []}, ensure_ascii=False) + "\n")


def _attribute_issue(raw: Any, pack: str) -> Tuple[str, str]:
    """把现有校验器消息里的 community/<pack>/... 前缀还原为草案相对 path + 消息正文。"""
    s = str(raw)
    prefix = "community/" + pack + "/"
    if s.startswith(prefix):
        rest = s[len(prefix):]
        m = re.match(r"^([^ :]+)(?: [^:]*)?:\s?(.*)$", rest, re.S)
        if m:
            return m.group(1), m.group(2)
        return rest.split(":", 1)[0].strip() or "$", rest
    return "$validation-root", s


def _workbench_projection_check(issues: List[Dict[str, str]], vroot: Path, pack: str) -> Dict[str, Any]:
    try:
        from core import combo_workbench as cw
        proj = cw.project(str(vroot), {"packs": [pack], "modules": [], "assets": []})
        result = proj.get("result") or {}
        gaps = list(result.get("gaps") or [])
        n0 = len(issues)
        if not result.get("legal"):
            if gaps:
                for g in gaps:
                    issues.append(_issue("NF-DPW-021", "v6_14_workbench", "allocation",
                                         "组合投影 gap %s:%s — %s" % (g.get("kind"), g.get("target"), g.get("detail")),
                                         str(g.get("fix") or _FIX_BY_SOURCE["v6_14_workbench"])))
            else:
                issues.append(_issue("NF-DPW-021", "v6_14_workbench", "allocation",
                                     "组合投影非法（legal=false）但无 gaps", _FIX_BY_SOURCE["v6_14_workbench"]))
        return {"name": "v6_14_workbench", "ok": result.get("legal") is True,
                "issues": len(issues) - n0,
                "detail": "combo_workbench.project(pack_combo.combine): legal=%s gaps=%d selection_digest=%s"
                          % (result.get("legal"), len(gaps), proj.get("selection_digest"))}
    except Exception as exc:  # noqa: BLE001
        issues.append(_issue("NF-DPW-013", "v6_14_workbench", "allocation",
                             "校验器不可用：%s: %s" % (type(exc).__name__, exc),
                             "确认 V6-14 combo_workbench/pack_combo 可用后重试；校验器失败不放行"))
        return {"name": "v6_14_workbench", "ok": False, "issues": 1, "detail": "校验器异常"}


def _run_validators(rec: Dict[str, Any], rp: Path, root: Optional[Any], digest: str,
                    at: Optional[str] = None) -> Dict[str, Any]:
    import tempfile
    pack = str(rec["allocation"]["pack_id"])
    issues: List[Dict[str, str]] = []
    checks: List[Dict[str, Any]] = []

    sissues = _structural_issues(rec)
    issues += sissues
    checks.append({"name": "draft.structure", "ok": not sissues, "issues": len(sissues),
                   "detail": "六个必需 kind / 路径安全 / digest / allocation 一致 / README 双源 / 复制残留"})

    tmpbase = store_root(root) / "tmp"
    tmpbase.mkdir(parents=True, exist_ok=True)
    vroot = Path(tempfile.mkdtemp(prefix="validate-", dir=str(tmpbase)))
    try:
        _build_validation_root(rec, rp, vroot)
        prot_text = next((str(f["content"]) for f in rec["files"] if f["path"] == "protocol.yaml"), "")
        pipeline_paths: Dict[str, str] = {}
        for f in rec["files"]:
            if f["kind"] == "pipeline":
                m = re.search(r"(?m)^\s*id:\s*(P[0-9]{2,3})\s*$", str(f["content"]))
                if m:
                    pipeline_paths[m.group(1)] = str(f["path"])

        # 1) protocol_wizard.self_check（既有协议 schema 粗校验）
        try:
            from core import protocol_wizard
            warns = list(protocol_wizard.self_check(prot_text) or [])
            for w in warns:
                issues.append(_issue("NF-DPW-015", "protocol.self_check", "protocol.yaml", w,
                                     _FIX_BY_SOURCE["protocol.self_check"]))
            checks.append({"name": "protocol.self_check", "ok": not warns, "issues": len(warns),
                           "detail": "core.protocol_wizard.self_check（01 §6.1 粗校验）"})
        except Exception as exc:  # noqa: BLE001 - 校验器缺件/异常必须 fail-closed，不吞
            issues.append(_issue("NF-DPW-013", "protocol.self_check", "protocol.yaml",
                                 "校验器不可用：%s: %s" % (type(exc).__name__, exc),
                                 "确认 core.protocol_wizard 可导入且仓库完整后重试；校验器失败不放行"))
            checks.append({"name": "protocol.self_check", "ok": False, "issues": 1, "detail": "校验器异常"})

        # 2) schema_lint.scan（check28：protocol/module machine_contract/Pipeline 过 IDL schema）
        try:
            from core import schema_lint
            sl_issues, sl_stats = schema_lint.scan(str(vroot))
            n0 = len(issues)
            for raw in sl_issues:
                path, msg = _attribute_issue(raw, pack)
                issues.append(_issue("NF-DPW-015", "schema_lint", path, msg, _FIX_BY_SOURCE["schema_lint"]))
            checks.append({"name": "schema_lint", "ok": len(issues) == n0, "issues": len(issues) - n0,
                           "detail": "core.schema_lint.scan(check28) stats=%s" % json.dumps(sl_stats, sort_keys=True)})
        except Exception as exc:  # noqa: BLE001
            issues.append(_issue("NF-DPW-013", "schema_lint", "protocol.yaml",
                                 "校验器不可用：%s: %s" % (type(exc).__name__, exc),
                                 "确认 core.schema_lint 与 protocol/schema/*.json 在场后重试；校验器失败不放行"))
            checks.append({"name": "schema_lint", "ok": False, "issues": 1, "detail": "校验器异常"})

        # 3) pipelinerun.sweep（既有 pipeline dry-run：nfa 抽象执行）
        try:
            from core import pipelinerun
            pr_issues, pr_stats = pipelinerun.sweep(str(vroot))
            n0 = len(issues)
            for raw in pr_issues:
                s = str(raw)
                m = re.match(r"^(P[0-9]{2,3})[：:]\s*(.*)$", s, re.S)
                if m and m.group(1) in pipeline_paths:
                    issues.append(_issue("NF-DPW-015", "pipelinerun", pipeline_paths[m.group(1)], m.group(2),
                                         _FIX_BY_SOURCE["pipelinerun"]))
                else:
                    issues.append(_issue("NF-DPW-015", "pipelinerun", "$validation-root", s,
                                         _FIX_BY_SOURCE["pipelinerun"]))
            checks.append({"name": "pipelinerun", "ok": len(issues) == n0, "issues": len(issues) - n0,
                           "detail": "core.pipelinerun.sweep: pipelines=%s hard=%d" % (pr_stats.get("pipelines"), len(pr_issues))})
        except Exception as exc:  # noqa: BLE001
            issues.append(_issue("NF-DPW-013", "pipelinerun", "pipelines/",
                                 "校验器不可用：%s: %s" % (type(exc).__name__, exc),
                                 "确认 core.pipelinerun 与 03_管线库/04_模块库 在场后重试；校验器失败不放行"))
            checks.append({"name": "pipelinerun", "ok": False, "issues": 1, "detail": "校验器异常"})

        # 4) conformance_scan.scan（check29：conformance 声明 <= 可证级别）
        try:
            from core import conformance_scan
            cf_issues, cf_stats = conformance_scan.scan(str(vroot))
            n0 = len(issues)
            for raw in cf_issues:
                path, msg = _attribute_issue(raw, pack)
                issues.append(_issue("NF-DPW-015", "conformance_scan", path, msg, _FIX_BY_SOURCE["conformance_scan"]))
            checks.append({"name": "conformance_scan", "ok": len(issues) == n0, "issues": len(issues) - n0,
                           "detail": "core.conformance_scan.scan(check29) stats=%s" % json.dumps(cf_stats, sort_keys=True)})
        except Exception as exc:  # noqa: BLE001
            issues.append(_issue("NF-DPW-013", "conformance_scan", "protocol.yaml",
                                 "校验器不可用：%s: %s" % (type(exc).__name__, exc),
                                 "确认 core.conformance_scan 与 protocol/export_conformance.json 在场后重试；校验器失败不放行"))
            checks.append({"name": "conformance_scan", "ok": False, "issues": 1, "detail": "校验器异常"})

        checks.append(_workbench_projection_check(issues, vroot, pack))
    finally:
        shutil.rmtree(vroot, ignore_errors=True)

    ok = (len(issues) == 0) and all(bool(c.get("ok")) for c in checks)
    return {"ok": ok, "evaluated_digest": digest,
            "validated_digest": digest if ok else None,
            "validated_at": _now(at), "validator": VALIDATOR_LABEL,
            "issues": issues, "checks": checks}


def validate_draft(root: Optional[Any] = None, repo: Optional[Any] = None,
                   draft_id: str = "", at: Optional[str] = None) -> Dict[str, Any]:
    """实跑既有校验器：issues 每条有 code/source/path/message/fix；ok 才写 validated_digest=draft_digest。"""
    rt, rp = _root_path(root), _repo_path(repo)
    rec = _load_draft(rt, draft_id)
    validation = _run_validators(rec, rp, rt, rec["draft_digest"], at)
    rec["validation"] = validation
    rec["state"] = derive_state(rec)
    _save_draft(rt, rec)
    return rec


# ------------------------------------------------------------------ edit
def edit_draft(root: Optional[Any] = None, repo: Optional[Any] = None, draft_id: str = "",
               *, params: Optional[Dict[str, Any]] = None, file_path: Optional[str] = None,
               content: Optional[str] = None, at: Optional[str] = None) -> Dict[str, Any]:
    """改参数（模板草案重新渲染）或改某个生成文件内容；改后旧 validation 自动失效（state=stale），必须重验。"""
    rt, rp = _root_path(root), _repo_path(repo)
    rec = _load_draft(rt, draft_id)
    if rec["state"] == "installed" or (rec.get("install") or {}).get("status") == "installed":
        raise _fail("已安装草案不可再改（%s）；安装包保留只读快照" % rec["id"], 'NF-DPW-023',
                          fix="新建草案或直接编辑本地安装包（本向导不提供已安装草案回写）", exit_code=3)
    if params is not None and file_path is not None:
        raise _fail("edit 一次只能改参数或改一个文件；请核对输入后重试", "NF-DPW-012", fix="分两次 edit 调用", exit_code=2)
    if params is not None:
        if rec["basis"].get("copied_from"):
            raise _fail("复制来源草案不支持参数重生成（可改文件内容，或重新 copy 新草案）", "NF-DPW-012",
                              fix="用 edit --file <path> --content/--from-file 改文件；或 domain-pack copy 重新复制",
                              exit_code=3)
        if not isinstance(params, dict):
            raise _fail("params 补丁必须是 object", "NF-DPW-003", fix="传 {title: ...} 形式", exit_code=2)
        merged = {k: rec["params"].get(k) for k in PARAM_KEYS}
        for k, v in params.items():
            if k not in PARAM_KEYS:
                raise _fail("未知参数：%s（修复指引：只用 %s）" % (k, ", ".join(PARAM_KEYS)), 'NF-DPW-003', fix="只用 %s" % ", ".join(PARAM_KEYS),
                                  path="$.params.%s" % k, exit_code=2)
            merged[k] = v
        p = normalize_params(merged)
        tpl = builtin_template()
        tref = template_ref(tpl)
        ns = scan_namespace(rp, rt)
        alloc = allocate_new(p, ns)
        ctx = _new_context(p, alloc, tref, rec["id"])
        files = _new_files(ctx, tpl)
        new_rec = compose_record(tref, p, alloc, files, None, validation=rec.get("validation"),
                                 install=None, draft_id=rec["id"])
        _save_draft(rt, new_rec)
        return new_rec
    if file_path is not None:
        if content is None:
            raise _fail("edit --file 需要新内容（content / --from-file）", "NF-DPW-012", fix="补 --content 或 --from-file", exit_code=2)
        files = copy.deepcopy(rec["files"])
        hit = next((f for f in files if f["path"] == file_path), None)
        if hit is None:
            raise _fail("草案无此文件：%s" % file_path, 'NF-DPW-012',
                              fix="只能改既有生成文件；path 见 nf domain-pack show 的 files[]",
                              path="$.files", exit_code=2)
        if str(hit["content"]) == str(content):
            return rec
        hit["content"] = str(content)
        new_rec = compose_record(rec["basis"]["template"], rec["params"], rec["allocation"],
                                 files, rec["basis"].get("copied_from"),
                                 validation=rec.get("validation"), install=None, draft_id=rec["id"])
        _save_draft(rt, new_rec)
        return new_rec
    raise _fail("edit 需要 params 或 file_path", "NF-DPW-012", fix="传 --title ... 或 --file <path> --content ...", exit_code=2)


# ------------------------------------------------------------------ copy from existing pack
def _tree_digest_of(root: Path) -> str:
    rows: List[List[str]] = []
    for p in root.rglob("*"):
        if p.is_file():
            rows.append([p.relative_to(root).as_posix(), hashlib.sha256(p.read_bytes()).hexdigest()])
    rows.sort(key=lambda r: r[0])
    return canonical_digest(rows)


def _rewrite_text(text: str, pairs: Sequence[Tuple[str, str]]) -> str:
    out = str(text)
    for old, new in pairs:
        if not old or old == new:
            continue
        if re.fullmatch(r"[A-Za-z0-9_]+", old):
            out = re.sub(r"(?<![A-Za-z0-9_])" + re.escape(old) + r"(?![A-Za-z0-9_])", lambda _m, n=new: n, out)
        else:
            out = out.replace(old, new)
    return out


def _force_conformance_l1(text: str) -> str:
    return re.sub(r"(?m)^(\s*conformance:\s*)\"?'?L[0-9]\"?'?\s*$", lambda m: m.group(1) + '"L1"', text)


def _unique_asset_key(base: str, used: set) -> str:
    key = re.sub(r"[^A-Z0-9_]", "_", base.upper()).strip("_") or "ASSET"
    cand = key[:60]
    i = 2
    while cand in used:
        cand = ("%s_%d" % (key[:55], i))[:60]
        i += 1
    used.add(cand)
    return cand
