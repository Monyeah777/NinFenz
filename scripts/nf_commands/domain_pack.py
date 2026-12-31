"""nf domain-pack：V6-17 域包制作向导 CLI（templates/list/show/check/new/draft/copy/edit/validate/install/repo）。

薄桥接 desktop/src/core/domain_pack_wizard.py（与 MCP/Studio 同一 Python 核心、同一 draft_digest）；
写操作需显式 --confirm（install）；生成/校验/安装不触碰 community/* 源包。
"""
from __future__ import annotations

import json
import os
import sys


def _human_draft(rec: dict) -> str:
    p = rec.get("params") or {}
    alloc = rec.get("allocation") or {}
    lines = [
        "草案 %s · state=%s · pack=%s（%s）· draft_digest=%s" % (
            rec.get("id"), rec.get("state"), p.get("pack_id"), p.get("title"), rec.get("draft_digest")),
        "  模板 %s@%s（digest %s）%s" % (
            (rec.get("basis") or {}).get("template", {}).get("id"),
            (rec.get("basis") or {}).get("template", {}).get("version"),
            str((rec.get("basis") or {}).get("template", {}).get("digest"))[:16],
            (" · copied_from=%s tree=%s" % (rec["basis"]["copied_from"].get("pack"),
                                            str(rec["basis"]["copied_from"].get("tree_digest"))[:16]))
            if (rec.get("basis") or {}).get("copied_from") else ""),
        "  分配: %d 模块 / %d 管线 / %d 资产键 / %d 样例" % (
            len(alloc.get("module_ids") or []), len(alloc.get("pipeline_ids") or []),
            len(alloc.get("asset_keys") or []), len(alloc.get("sample_ids") or [])),
        "  文件 %d 个: %s" % (len(rec.get("files") or []),
                             ", ".join("%s(%s)" % (f.get("path"), f.get("kind")) for f in (rec.get("files") or [])[:8])),
    ]
    v = rec.get("validation")
    if isinstance(v, dict):
        lines.append("  校验: ok=%s · validated_digest=%s · issues=%d · checks=%s" % (
            v.get("ok"), (str(v.get("validated_digest"))[:16] if v.get("validated_digest") else None),
            len(v.get("issues") or []),
            ", ".join("%s=%s" % (c.get("name"), "ok" if c.get("ok") else "FAIL") for c in (v.get("checks") or []))))
        for i in (v.get("issues") or [])[:12]:
            lines.append("    [%s] %s @ %s: %s" % (i.get("source"), i.get("code"), i.get("path"), i.get("message")))
            lines.append("      修复指引：%s" % i.get("fix"))
    inst = rec.get("install")
    if isinstance(inst, dict):
        lines.append("  已安装: %s · tree=%s · local_repo=%s" % (
            inst.get("path"), str(inst.get("tree_digest"))[:16], inst.get("local_repo")))
    return "\n".join(lines)


def _err(args, exc) -> int:
    if getattr(args, "json", False):
        print(json.dumps(exc.to_envelope(), ensure_ascii=False, indent=2, sort_keys=True))
    else:
        print("  ✗ %s %s" % (exc.code, exc.message), file=sys.stderr)
        if exc.fix:
            print("    修复指引：%s" % exc.fix, file=sys.stderr)
        if exc.path:
            print("    path: %s" % exc.path, file=sys.stderr)
        for c in ((exc.details or {}).get("conflicts") or [])[:8] if isinstance(exc.details, dict) else []:
            print("    冲突 %s: %s（属 %s）—— %s" % (c.get("namespace"), c.get("value"), c.get("owner"), c.get("fix")),
                  file=sys.stderr)
        for s in ((exc.details or {}).get("suggestions") or {}).items() if isinstance(exc.details, dict) else []:
            if s[1]:
                print("    候选 %s: %s" % (s[0], ", ".join(map(str, s[1])) if isinstance(s[1], list) else s[1]),
                      file=sys.stderr)
    return int(exc.exit_code or 1)


def _params_from_args(args, *, existing=None) -> dict:
    """从命令行 flags + 可选 --params-file 组装 params 补丁（只含显式给出的字段）。"""
    params = {}
    pf = getattr(args, "params_file", None)
    if pf:
        try:
            with open(pf, encoding="utf-8") as fh:
                loaded = json.load(fh)
        except (OSError, ValueError) as exc:
            raise ValueError("--params-file 不可读/非 JSON：%s（%s）" % (pf, exc))
        if not isinstance(loaded, dict):
            raise ValueError("--params-file 顶层必须是 JSON object")
        params.update(loaded)
    mapping = (("domain", "domain"), ("category", "category"), ("pack_id", "pack_id"), ("title", "title"),
               ("module_prefix", "module_prefix"), ("version", "version"), ("license", "license"),
               ("language", "language"), ("description", "description"),
               ("module_count", "module_count"), ("pipeline_count", "pipeline_count"),
               ("asset_count", "asset_count"), ("sample_count", "sample_count"))
    for attr, key in mapping:
        val = getattr(args, attr, None)
        if val is not None:
            params[key] = val
    return params


def _print_draft(args, rec, code: int = 0) -> int:
    if getattr(args, "json", False):
        print(json.dumps(rec, ensure_ascii=False, indent=2, sort_keys=True))
    else:
        print(_human_draft(rec))
    return code


def run(args, repo_default: str, portable_path=None) -> int:
    from core import domain_pack_wizard as w
    from core.domain_pack_wizard import WizardError
    portable = portable_path or (lambda p: str(p or ""))
    verb = getattr(args, "domain_pack_cmd", "") or ""
    root = getattr(args, "root", None) or None
    repo = getattr(args, "repo", None) or repo_default
    try:
        if verb == "templates":
            man = w.list_templates()
            if getattr(args, "json", False):
                print(json.dumps(man, ensure_ascii=False, indent=2, sort_keys=True))
            else:
                print("模板 %s@%s · digest %s · %d 类文件" % (man["id"], man["version"], man["digest"], len(man["files"])))
                for f in man["files"]:
                    print("  %-8s %-40s %s" % (f["kind"], f["path_pattern"], f["description"]))
            return 0
        if verb == "list":
            doc = w.list_drafts(root)
            # 机器面不回吐本机绝对路径（portable：NF home → <NF_HOME>；见 _portable_path）
            doc["root"] = portable(doc.get("root"))
            if getattr(args, "json", False):
                print(json.dumps(doc, ensure_ascii=False, indent=2, sort_keys=True))
            else:
                print("草案 %d 个（root=%s）" % (doc["count"], doc["root"]))
                for d in doc["drafts"]:
                    print("  %s · %-9s · %s · %s · digest=%s · installed=%s" % (
                        d["id"], d["state"], d["pack_id"], d["version"], d["draft_digest"][:16], d["installed"]))
                for bad in doc["invalid"]:
                    print("  坏文件 %s：%s" % (bad["file"], bad["error"]))
            return 0
        if verb == "show":
            return _print_draft(args, w.show_draft(root, args.draft_id))
        if verb == "check":
            try:
                params = _params_from_args(args)
            except ValueError as exc:
                raise WizardError("NF-DPW-003", str(exc), fix="传合法 JSON params 文件", exit_code=2)
            res = w.check_namespace(params, repo, root)
            if getattr(args, "json", False):
                print(json.dumps(res, ensure_ascii=False, indent=2, sort_keys=True))
            else:
                if res["ok"]:
                    a = res["allocation"]
                    print("可用：pack=%s category=%s modules=%s pipelines=%s assets=%s" % (
                        a["pack_id"], a["category"], a["module_ids"], a["pipeline_ids"], a["asset_keys"]))
                else:
                    print("不可用：%s（%s）" % (res.get("message"), res.get("fix")))
                    for c in res.get("conflicts") or []:
                        print("  冲突 %s:%s（属 %s）—— %s" % (c.get("namespace"), c.get("value"), c.get("owner"), c.get("fix")))
                    for k, vs in (res.get("suggestions") or {}).items():
                        if vs:
                            print("  候选 %s: %s" % (k, ", ".join(map(str, vs)) if isinstance(vs, list) else vs))
            return 0 if res["ok"] else 1
        if verb in ("new", "draft"):
            try:
                params = _params_from_args(args)
            except ValueError as exc:
                raise WizardError("NF-DPW-003", str(exc), fix="传合法 JSON params 文件", exit_code=2)
            if verb == "draft" and getattr(args, "params_file", None) is None:
                raise WizardError("NF-DPW-003", "draft 需要 --params-file（JSON 参数文件）",
                                  fix="用 domain-pack new --domain ... 直接传参，或写 params.json 后 draft --params-file", exit_code=2)
            return _print_draft(args, w.new_draft(root, repo, params, at=getattr(args, "at", None)))
        if verb == "copy":
            rec = w.copy_pack(root, repo, args.source_pack, pack_id=getattr(args, "pack_id", None),
                              title=getattr(args, "title", None), category=getattr(args, "category", None),
                              version=getattr(args, "version", None), license=getattr(args, "license", None),
                              language=getattr(args, "language", None),
                              description=getattr(args, "description", None), at=getattr(args, "at", None))
            return _print_draft(args, rec)
        if verb == "edit":
            try:
                patch = _params_from_args(args)
            except ValueError as exc:
                raise WizardError("NF-DPW-003", str(exc), fix="传合法 JSON params 文件", exit_code=2)
            fp = getattr(args, "file", None)
            content = getattr(args, "content", None)
            from_file = getattr(args, "from_file", None)
            if from_file:
                try:
                    with open(from_file, encoding="utf-8") as fh:
                        content = fh.read()
                except OSError as exc:
                    raise WizardError("NF-DPW-012", "--from-file 不可读：%s（%s）" % (from_file, exc),
                                      fix="给可读文件路径", exit_code=2)
            if fp is None and not patch:
                raise WizardError("NF-DPW-012", "edit 需要参数补丁（--title 等）或 --file <path>（--content/--from-file）",
                                  fix="例：domain-pack edit <id> --title 新标题 或 --file protocol.yaml --from-file p.yaml", exit_code=2)
            return _print_draft(args, w.edit_draft(root, repo, args.draft_id, params=(patch or None),
                                                    file_path=fp, content=content, at=getattr(args, "at", None)))
        if verb == "validate":
            rec = w.validate_draft(root, repo, args.draft_id, at=getattr(args, "at", None))
            return _print_draft(args, rec, 0 if (rec.get("validation") or {}).get("ok") else 1)
        if verb == "install":
            rec = w.install_draft(root, repo, args.draft_id, confirm=bool(getattr(args, "confirm", False)),
                                  at=getattr(args, "at", None))
            return _print_draft(args, rec)
        if verb == "repo":
            view = w.ensure_local_repo(root, repo)
            packs = sorted(p.name for p in (view / "community").iterdir()) if (view / "community").is_dir() else []
            view_txt = portable(str(view))
            doc = {"kind": "domain-pack-repo", "root": portable(root or str(w.default_data_root())),
                   "path": view_txt, "packs": len(packs),
                   "workbench_hint": "nf combine workbench catalog --repo %s" % view_txt}
            if getattr(args, "json", False):
                print(json.dumps(doc, ensure_ascii=False, indent=2, sort_keys=True))
            else:
                print("本地仓库视图：%s（%d 包）" % (view_txt, len(packs)))
                print("  %s" % doc["workbench_hint"])
            return 0
        raise WizardError("NF-DPW-017", "未知 domain-pack 子命令：%r" % (verb,),
                          fix="可用：templates/list/show/check/new/draft/copy/edit/validate/install/repo", exit_code=2)
    except WizardError as exc:
        return _err(args, exc)
    except ValueError as exc:
        return _err(args, WizardError("NF-DPW-003", str(exc), fix="检查参数后重试", exit_code=2))
