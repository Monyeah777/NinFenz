"""domain_pack_wizard 草案渲染、文件清单、digest 与草稿读写。"""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from core.domain_pack_wizard_base import (
    DRAFT_SCHEMA as DRAFT_SCHEMA,
)
from core.domain_pack_wizard_base import (
    EVENT_RE as EVENT_RE,
)
from core.domain_pack_wizard_base import (
    LAYER_CORE_ALLOWED as LAYER_CORE_ALLOWED,
)
from core.domain_pack_wizard_base import (
    LAYER_NAMES as LAYER_NAMES,
)
from core.domain_pack_wizard_base import (
    LAYER_ORDER as LAYER_ORDER,
)
from core.domain_pack_wizard_base import (
    SAMPLE_SCHEMA as SAMPLE_SCHEMA,
)
from core.domain_pack_wizard_base import (
    TEMPLATE_DATE as TEMPLATE_DATE,
)
from core.domain_pack_wizard_base import (
    _atomic_write_text as _atomic_write_text,
)
from core.domain_pack_wizard_base import (
    _check_draft_id as _check_draft_id,
)
from core.domain_pack_wizard_base import (
    _fail as _fail,
)
from core.domain_pack_wizard_base import (
    _pretty as _pretty,
)
from core.domain_pack_wizard_base import (
    _sha256_text as _sha256_text,
)
from core.domain_pack_wizard_base import (
    canonical_digest as canonical_digest,
)
from core.domain_pack_wizard_base import (
    default_repo_root as default_repo_root,
)
from core.domain_pack_wizard_base import (
    draft_path as draft_path,
)
from core.domain_pack_wizard_build import (
    _fill as _fill,
)
from core.domain_pack_wizard_build import (
    _q as _q,
)
from core.domain_pack_wizard_build import (
    _qlist as _qlist,
)
from core.domain_pack_wizard_build import (
    _slug as _slug,
)


def _qinner(items: Iterable[Any]) -> str:
    return ", ".join(_q(x) for x in items)


def _list_text(items: Sequence[str], empty: str = "无") -> str:
    return "、".join(str(x) for x in items) if items else empty


def _build_new_modules(
    params: Dict[str, Any], allocation: Dict[str, Any], slug: str
) -> List[Dict[str, Any]]:
    ids = list(allocation["module_ids"])
    out: List[Dict[str, Any]] = []
    for i, mid in enumerate(ids):
        num = i + 1
        if num == 1:
            mod = {
                "id": mid,
                "name": "口径登记",
                "layer": "P40",
                "inputs": ["M00", "M50"],
                "outputs": ["domain_spec", "spec_conflict_list"],
                "publish": ["dp_%s_spec_ready" % slug, "dp_%s_spec_conflict" % slug],
                "subscribe": [],
                "interfaces": ["domain_spec_query"],
                "desc": "逐条登记本域口径（定义 / 可机验判据 / 失效模式）并校验边界",
                "duty": "读取本域口径资产，逐条登记口径条目；判据齐备且边界合法时发布就绪事件，缺项或越界发布冲突事件。",
            }
        elif num == 2:
            mod = {
                "id": mid,
                "name": "域报告汇总",
                "layer": "P60",
                "inputs": ["M00", "M50", ids[0]],
                "outputs": ["domain_report"],
                "publish": ["dp_%s_report_ready" % slug],
                "subscribe": ["dp_%s_spec_ready" % slug],
                "interfaces": ["domain_report_query"],
                "desc": "汇总口径登记结果并派生可复算的域报告",
                "duty": "订阅口径就绪事件，读取口径状态并汇总为域报告；报告字段与样例 outputs 对齐，发布报告就绪事件。",
            }
        else:
            mod = {
                "id": mid,
                "name": "扩展能力%d" % (num - 2),
                "layer": "P40",
                "inputs": ["M00", "M50", ids[0]],
                "outputs": ["m%d_result" % num],
                "publish": ["dp_%s_m%d_ready" % (slug, num)],
                "subscribe": ["dp_%s_spec_ready" % slug],
                "interfaces": [],
                "desc": "模板扩展模块占位（作者须按真实域知识改写契约与职责）",
                "duty": "读取口径登记结果，完成本扩展能力的判定与数据槽写入；全通过发布就绪事件。",
            }
        mod["io_outputs"] = {tok: "untyped" for tok in mod["outputs"]}
        out.append(mod)
    return out


def _new_context(
    params: Dict[str, Any],
    allocation: Dict[str, Any],
    tref: Dict[str, str],
    draft_id: str,
    copied_from: Optional[Dict[str, str]] = None,
) -> Dict[str, Any]:
    slug = _slug(params["pack_id"])
    return {
        "params": params,
        "allocation": allocation,
        "template": tref,
        "slug": slug,
        "stem": "Dp" + slug,
        "draft_id": draft_id,
        "params_digest": canonical_digest(params),
        "copied_from": copied_from,
        "modules": _build_new_modules(params, allocation, slug),
    }


def _render_protocol(ctx: Dict[str, Any], tpl: Dict[str, Any]) -> str:
    p, alloc = ctx["params"], ctx["allocation"]
    module_id_lines = "\n".join("    - %s" % _q(m) for m in alloc["module_ids"])
    desc_lines = "\n".join(
        "    - id: %s\n      desc: %s" % (_q(m["id"]), _q(m["desc"])) for m in ctx["modules"]
    )
    by_layer: Dict[str, List[str]] = {}
    for m in ctx["modules"]:
        by_layer.setdefault(m["layer"], []).append(m["id"])
    mount_lines = "\n".join(
        "    %s %s: {default: %s, available: []}"
        % (layer, LAYER_NAMES.get(layer, layer), _qlist(ids))
        for layer, ids in sorted(by_layer.items())
    )
    return _fill(
        tpl["texts"]["protocol"],
        {
            "TPL_ID": tpl["id"],
            "TPL_VERSION": tpl["version"],
            "TPL_DIGEST": tpl["digest"],
            "PACK_ID": p["pack_id"],
            "Q_PACK_ID": _q(p["pack_id"]),
            "Q_TITLE": _q(p["title"]),
            "Q_VERSION": _q(p["version"]),
            "PIPELINE_ID": alloc["pipeline_ids"][0],
            "MODULE_ID_LINES": module_id_lines,
            "Q_CATEGORY": _q(p["category"]),
            "MODULE_DESC_LINES": desc_lines,
            "ASSET_COUNT": len(alloc["asset_keys"]),
            "MOUNT_LINES": mount_lines,
        },
    )


def _render_module_doc(ctx: Dict[str, Any], m: Dict[str, Any], tpl: Dict[str, Any]) -> str:
    p, alloc = ctx["params"], ctx["allocation"]
    io_lines = "\n".join(
        "      %s: %s" % (tok, m["io_outputs"].get(tok, "untyped")) for tok in m["outputs"]
    )
    return _fill(
        tpl["texts"]["module"],
        {
            "MODULE_ID": m["id"],
            "MODULE_NAME": m["name"],
            "CATEGORY": p["category"],
            "PACK_ID": p["pack_id"],
            "LAYER": m["layer"],
            "LAYER_NAME": LAYER_NAMES.get(m["layer"], m["layer"]),
            "DEPS_TEXT": _list_text(m["inputs"]),
            "PUBLISH_TEXT": _list_text(m["publish"]),
            "MODULE_DESC": m["desc"],
            "Q_MODULE_ID": _q(m["id"]),
            "Q_MODULE_NAME": _q(m["name"]),
            "Q_CATEGORY": _q(p["category"]),
            "INPUTS": _qinner(m["inputs"]),
            "OUTPUTS_Q": _qinner(m["outputs"]),
            "PUBLISH_Q": _qinner(m["publish"]),
            "SUBSCRIBE_Q": _qinner(m["subscribe"]),
            "INTERFACES_Q": _qinner(m["interfaces"]),
            "IO_OUTPUT_LINES": io_lines,
            "MODULE_DUTY": m["duty"],
            "OUTPUTS_TEXT": _list_text(m["outputs"]),
            "SUBSCRIBE_TEXT": _list_text(m["subscribe"]),
            "ASSET_KEYS_Q": _qinner(alloc["asset_keys"]),
            "ASSET_KEYS_TEXT": _list_text(alloc["asset_keys"]),
            "SLUG": ctx["slug"],
            "TPL_ID": tpl["id"],
            "TPL_VERSION": tpl["version"],
            "TPL_DIGEST": tpl["digest"],
        },
    )


def _render_pipeline_doc(ctx: Dict[str, Any], tpl: Dict[str, Any], pid: str, pname: str) -> str:
    p = ctx["params"]
    blocks: List[str] = []
    for layer in LAYER_ORDER:
        default_ids = [m["id"] for m in ctx["modules"] if m["layer"] == layer]
        allowed: List[str] = list(LAYER_CORE_ALLOWED.get(layer, []))
        for mid in default_ids:
            if mid not in allowed:
                allowed.append(mid)
        desc = "%s：域包模板九层位（P00 骨架派生）" % LAYER_NAMES[layer]
        if default_ids:
            desc += "；本包挂载 %s" % _list_text(default_ids)
        blocks.append(
            "\n".join(
                [
                    "    - id: %s" % layer,
                    "      name: %s" % LAYER_NAMES[layer],
                    "      description: %s" % _q(desc),
                    "      optional: false",
                    "      default_modules: %s" % _qlist(default_ids),
                    "      allowed_modules: %s" % _qlist(allowed),
                ]
            )
        )
    return _fill(
        tpl["texts"]["pipeline"],
        {
            "PIPELINE_ID": pid,
            "PIPELINE_NAME": pname,
            "Q_PIPELINE_NAME": _q(pname),
            "PACK_ID": p["pack_id"],
            "TPL_ID": tpl["id"],
            "TPL_VERSION": tpl["version"],
            "LAYERS_BLOCK": "\n".join(blocks),
            "Q_DOMAIN": _q(p["domain"]),
        },
    )


def _asset_title(idx: int) -> str:
    return ("域口径表", "标准锚表", "概念图")[idx % 3]


def _render_asset_doc(ctx: Dict[str, Any], tpl: Dict[str, Any], idx: int, key: str) -> str:
    p = ctx["params"]
    mod = ctx["modules"][idx % len(ctx["modules"])]["id"]
    return _fill(
        tpl["texts"]["asset"],
        {
            "ASSET_KEY": key,
            "ASSET_TITLE": _asset_title(idx),
            "PACK_ID": p["pack_id"],
            "VERSION": p["version"],
            "ASSET_MODULE": mod,
            "TPL_ID": tpl["id"],
            "TPL_VERSION": tpl["version"],
            "TPL_DIGEST": tpl["digest"],
            "DOMAIN": p["domain"],
        },
    )


def _render_provenance(ctx: Dict[str, Any]) -> str:
    alloc = ctx["allocation"]
    assets = []
    for idx, key in enumerate(alloc["asset_keys"]):
        mod = ctx["modules"][idx % len(ctx["modules"])]["id"]
        assets.append(
            {
                "file": key + ".md",
                "key": key,
                "version": "1.0",
                "status": "active",
                "module": mod,
                "added": TEMPLATE_DATE,
                "source": "域包制作向导模板 %s@%s 生成（template digest %s）；示例占位，待作者以真实域知识补全"
                % (
                    ctx["template"]["id"],
                    ctx["template"]["version"],
                    ctx["template"]["digest"][:16],
                ),
            }
        )
    doc = {
        "schema_version": "1",
        "tier": "local",
        "generated_by": "nf-domain-pack-wizard",
        "template": ctx["template"],
        "assets": assets,
    }
    return json.dumps(doc, ensure_ascii=False, sort_keys=True, indent=2) + "\n"


def _render_sample_doc(ctx: Dict[str, Any], idx: int) -> str:
    p, alloc = ctx["params"], ctx["allocation"]
    sid = alloc["sample_ids"][idx]
    m = ctx["modules"][idx % len(ctx["modules"])]
    events = [e for e in m["publish"] if EVENT_RE.fullmatch(str(e))]
    doc = {
        "schema": SAMPLE_SCHEMA,
        "id": sid,
        "title": "%s · 样例 %02d" % (p["title"], idx + 1),
        "pack": p["pack_id"],
        "module": m["id"],
        "inputs": {
            "request": "按本域口径登记并复核一条示例条目",
            "params": {
                "topic": "%s 示例主题 %02d" % (p["domain"], idx + 1),
                "language": p["language"],
            },
        },
        "outputs": {
            "summary": "示例条目已登记；口径判据齐备（模板占位输出，非模型实测）",
            "items": [
                {
                    "id": "K01",
                    "name": "%s 主口径示例" % p["domain"],
                    "basis": "模板占位：请以真实域知识替换",
                }
            ],
        },
        "events": events,
        "provenance": {
            "template": ctx["template"],
            "params_digest": ctx["params_digest"],
            "copied_from": ctx["copied_from"],
        },
        "notes": "真实可解析 JSON 样例；outputs 为结构示例，不宣称模型能力。",
    }
    return json.dumps(doc, ensure_ascii=False, sort_keys=True, indent=2) + "\n"


def _render_readme(
    ctx: Dict[str, Any], tpl: Dict[str, Any], entries: List[Tuple[str, str]], source_text: str
) -> str:
    p, alloc = ctx["params"], ctx["allocation"]
    file_block = "\n".join("- %s（%s）" % (path, kind) for path, kind in sorted(entries))
    pipeline_text = "、".join(alloc["pipeline_ids"])
    return _fill(
        tpl["texts"]["readme"],
        {
            "TITLE": p["title"],
            "PACK_ID": p["pack_id"],
            "VERSION": p["version"],
            "LICENSE": p["license"],
            "LANGUAGE": p["language"],
            "TPL_ID": tpl["id"],
            "TPL_VERSION": tpl["version"],
            "TPL_DIGEST": tpl["digest"],
            "DESCRIPTION": p["description"] or "（未填写）",
            "PIPELINE_IDS_TEXT": pipeline_text,
            "MODULE_COUNT": len(alloc["module_ids"]),
            "MODULE_IDS_TEXT": _list_text(alloc["module_ids"]),
            "ASSET_COUNT": len(alloc["asset_keys"]),
            "ASSET_KEYS_TEXT": _list_text(alloc["asset_keys"]),
            "SAMPLE_COUNT": len(alloc["sample_ids"]),
            "SAMPLE_IDS_TEXT": _list_text(alloc["sample_ids"]),
            "SOURCE_TEXT": source_text,
            "FILE_LIST_BLOCK": file_block,
            "DRAFT_ID": ctx["draft_id"],
        },
    )


def _new_files(ctx: Dict[str, Any], tpl: Dict[str, Any]) -> List[Dict[str, str]]:
    p, alloc = ctx["params"], ctx["allocation"]
    files: List[Dict[str, str]] = []
    files.append(
        {"kind": "protocol", "path": "protocol.yaml", "content": _render_protocol(ctx, tpl)}
    )
    for i, m in enumerate(ctx["modules"]):
        files.append(
            {
                "kind": "module",
                "path": "modules/%sM%02d_%s.md" % (ctx["stem"], i + 1, m["name"]),
                "content": _render_module_doc(ctx, m, tpl),
            }
        )
    for j, pid in enumerate(alloc["pipeline_ids"]):
        pname = "%s装配流" % p["domain"] if j == 0 else "%s辅助流%d" % (p["domain"], j + 1)
        safe = "装配流" if j == 0 else "辅助流%d" % (j + 1)
        files.append(
            {
                "kind": "pipeline",
                "path": "pipelines/%s_%s.md" % (pid, safe),
                "content": _render_pipeline_doc(ctx, tpl, pid, pname),
            }
        )
    for idx, key in enumerate(alloc["asset_keys"]):
        files.append(
            {
                "kind": "asset",
                "path": "assets/%s.md" % key,
                "content": _render_asset_doc(ctx, tpl, idx, key),
            }
        )
    files.append(
        {"kind": "asset", "path": "assets/provenance.json", "content": _render_provenance(ctx)}
    )
    for idx in range(len(alloc["sample_ids"])):
        files.append(
            {
                "kind": "sample",
                "path": "samples/sample_%02d.json" % (idx + 1),
                "content": _render_sample_doc(ctx, idx),
            }
        )
    entries = [(f["path"], f["kind"]) for f in files]
    files.append(
        {
            "kind": "readme",
            "path": "README.md",
            "content": _render_readme(
                ctx,
                tpl,
                entries,
                "新域（模板 %s@%s）；参数摘要 params_digest %s"
                % (tpl["id"], tpl["version"], ctx["params_digest"][:16]),
            ),
        }
    )
    for f in files:
        f["digest"] = _sha256_text(f["content"])
    files.sort(key=lambda x: x["path"])
    return files


# ------------------------------------------------------------------ records / digests
def params_digest_of(params: Dict[str, Any]) -> str:
    return canonical_digest(params)


def _file_digest_rows(files: Sequence[Dict[str, Any]]) -> List[Dict[str, str]]:
    return [
        {"kind": str(f["kind"]), "path": str(f["path"]), "digest": str(f["digest"])}
        for f in sorted(files, key=lambda x: str(x["path"]))
    ]


def draft_digest_of(
    template: Dict[str, str],
    params: Dict[str, Any],
    allocation: Dict[str, Any],
    files: Sequence[Dict[str, Any]],
    copied_from: Optional[Dict[str, str]],
) -> str:
    """draft_digest = sha256(canonical({schema, template, params, allocation, files[{kind,path,digest}], copied_from}))。
    不含时间、绝对路径、validation/install（校验/安装不改变 draft_digest；改任何输入必变）。"""
    return canonical_digest(
        {
            "schema": DRAFT_SCHEMA,
            "template": template,
            "params": params,
            "allocation": allocation,
            "files": _file_digest_rows(files),
            "copied_from": copied_from,
        }
    )


def draft_id_of(
    template: Dict[str, str],
    params: Dict[str, Any],
    allocation: Dict[str, Any],
    copied_from: Optional[Dict[str, str]],
) -> str:
    return (
        "dpd_"
        + canonical_digest(
            {
                "schema": "nf-domain-pack-draft-id/1",
                "template": template,
                "params": params,
                "allocation": allocation,
                "copied_from": copied_from,
            }
        )[:16]
    )


def derive_state(record: Dict[str, Any]) -> str:
    """由内容事实推导状态（不信任存储的 state 字段）：draft / validated / invalid / validated+installed / stale。"""
    v = record.get("validation")
    inst = record.get("install")
    fresh = bool(isinstance(v, dict) and v.get("evaluated_digest") == record.get("draft_digest"))
    ok = bool(
        fresh
        and v.get("ok") is True
        and v.get("validated_digest") == record.get("draft_digest")
        and not (v.get("issues") or [])
    )
    if isinstance(inst, dict) and inst.get("status") == "installed" and ok:
        return "installed"
    if not isinstance(v, dict):
        return "draft"
    if fresh:
        return "validated" if ok else "invalid"
    return "stale"


def _app_schema_path(name: str) -> Path:
    return default_repo_root() / "app" / "schema" / (name + ".schema.json")


def _load_app_schema(name: str) -> Dict[str, Any]:
    p = _app_schema_path(name)
    return json.loads(p.read_text(encoding="utf-8"))


def _schema_errors(doc: Any, name: str, path: str = "$") -> List[str]:
    from core import json_schema

    schema = _load_app_schema(name)
    return list(json_schema.json_schema_check(doc, schema, path, root_schema=schema))


def _assert_record_schema(record: Dict[str, Any]) -> None:
    errs = _schema_errors(record, "nf-domain-pack-draft")
    if errs:
        raise _fail(
            "草案记录不满足 nf-domain-pack-draft/1：%s" % errs[0][:400],
            "NF-DPW-001",
            fix="按 app/schema/nf-domain-pack-draft.schema.json 修正；或用向导重新生成草案",
            path=(errs[0].split(":", 1)[0] if ":" in errs[0] else "$"),
            exit_code=1,
        )


def compose_record(
    tref: Dict[str, str],
    params: Dict[str, Any],
    allocation: Dict[str, Any],
    files: List[Dict[str, Any]],
    copied_from: Optional[Dict[str, str]],
    validation: Optional[Dict[str, Any]] = None,
    install: Optional[Dict[str, Any]] = None,
    draft_id: Optional[str] = None,
) -> Dict[str, Any]:
    did = draft_id or draft_id_of(tref, params, allocation, copied_from)
    norm_files = []
    for f in sorted(files, key=lambda x: str(x["path"])):
        content = str(f["content"])
        norm_files.append(
            {
                "kind": str(f["kind"]),
                "path": str(f["path"]),
                "digest": _sha256_text(content),
                "content": content,
            }
        )
    record: Dict[str, Any] = {
        "schema": DRAFT_SCHEMA,
        "id": did,
        "state": "draft",
        "params": params,
        "basis": {"template": tref, "copied_from": copied_from},
        "allocation": allocation,
        "files": norm_files,
        "validation": validation,
        "install": install,
        "derived_from": {
            "template": tref,
            "params_digest": canonical_digest(params),
            "copied_from": copied_from,
        },
        "draft_digest": draft_digest_of(tref, params, allocation, norm_files, copied_from),
    }
    record["state"] = derive_state(record)
    _assert_record_schema(record)
    return record


def _normalize_loaded(record: Any) -> Dict[str, Any]:
    """读盘规范化：文件 digest 以 content 重算；draft_digest 重算；state 由事实推导（不能手改状态）。"""
    if not isinstance(record, dict) or record.get("schema") != DRAFT_SCHEMA:
        raise _fail(
            "草案记录不是 nf-domain-pack-draft/1；请核对输入后重试",
            "NF-DPW-001",
            fix="用 nf domain-pack list 看有效草案；损坏文件不要手改",
            path="$.schema",
        )
    rec = copy.deepcopy(record)
    files = rec.get("files")
    if not isinstance(files, list):
        raise _fail(
            "草案 files 缺失/非数组", "NF-DPW-001", fix="按 schema 修正记录", path="$.files"
        )
    for f in files:
        if not isinstance(f, dict) or not isinstance(f.get("content"), str):
            raise _fail(
                "草案 files[] 缺 content/非字符串",
                "NF-DPW-001",
                fix="按 schema 修正记录",
                path="$.files",
            )
        f["digest"] = _sha256_text(f["content"])
    basis = rec.get("basis") if isinstance(rec.get("basis"), dict) else {}
    try:
        rec["draft_digest"] = draft_digest_of(
            basis.get("template") or {},
            rec.get("params") or {},
            rec.get("allocation") or {},
            files,
            basis.get("copied_from"),
        )
    except Exception as exc:  # noqa: BLE001
        raise _fail(
            "草案 draft_digest 复算失败：%s" % exc, "NF-DPW-001", fix="按 schema 修正记录", path="$"
        )
    if isinstance(rec.get("derived_from"), dict):
        rec["derived_from"]["params_digest"] = canonical_digest(rec.get("params") or {})
    rec["state"] = derive_state(rec)
    return rec


def _load_draft(root: Optional[Any], draft_id: str) -> Dict[str, Any]:
    did = _check_draft_id(draft_id)
    p = draft_path(root, did)
    if not p.is_file():
        raise _fail(
            "草案不存在：%s" % did,
            "NF-DPW-002",
            fix="用 nf domain-pack list 查看已有 dpd_ id，检查 --root / NFSTUDIO_HOME",
            path=str(p),
            exit_code=1,
        )
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise _fail(
            "草案文件不可读/非 JSON：%s（%s）" % (p, exc),
            "NF-DPW-001",
            fix="从备份恢复或用向导重新生成；不得手改损坏记录",
            path=str(p),
        )
    rec = _normalize_loaded(raw)
    if rec.get("id") != did:
        raise _fail(
            ("草案文件 id 与文件名不一致：%s != %s" % (rec.get("id"), did)) + _RAISE_GUIDE,
            "NF-DPW-001",
            fix="用 list 查有效 id；不要重命名草案文件",
            path="$.id",
        )
    errs = _schema_errors(rec, "nf-domain-pack-draft")
    if errs:
        raise _fail(
            "草案记录不满足 nf-domain-pack-draft/1：%s" % errs[0][:400],
            "NF-DPW-001",
            fix="按 app/schema/nf-domain-pack-draft.schema.json 修正记录",
            path=errs[0][:120],
        )
    return rec


def _save_draft(root: Optional[Any], record: Dict[str, Any]) -> None:
    _assert_record_schema(record)
    _atomic_write_text(draft_path(root, record["id"]), _pretty(record))


#: 统一修复指引后缀（2026-12-31 门禁收口：纯度为 R4 要求 raise 消息带可执行指引）
_RAISE_GUIDE = "（修复指引：按报错说明修正输入或环境后重试）"
