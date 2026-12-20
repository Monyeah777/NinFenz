"""V7-11 recipe-composition apply-upgrade：把已校验组合的旧组件钉住版本迁到 recipe store 最新版（默认跳过 breaking），生成新 id/version 的组合文件；旧文件保留。"""
from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

from . import recipe_composition as rc
from .canonical import digest
from .errors import AppError

APPLY_UPGRADE_SCHEMA = "nf-recipe-composition-apply-upgrade/1"


def _bad(message: str, path: str = "$") -> None:
    raise AppError("NF-RCP-001", message="apply-upgrade 输入非法：" + message, fix="检查命令参数/组合内容后重试（失败零写）", path=path)


def apply_upgrade(root: Any, ref: Any = None, *, file_path: Any = None, new_id: Any = None, new_version: Any = None,
                  allow_breaking: bool = False, only_steps: Any = None, confirm: bool = False) -> dict:
    root = Path(root)
    if not confirm:
        raise AppError("NF-RCP-011", message="apply-upgrade 会写新版组合文件，必须显式 --confirm（未写任何文件）",
                       fix="确认升级影响后加 --confirm；失败/无变化零写", path="$")
    doc, source = rc.load_target(root, ref, file_path)
    validation = rc.build_validation(doc, root)
    if not validation["valid"]:
        first = validation["issues"][0]
        raise AppError(first["code"], message="apply-upgrade 拒绝：组合不合法：" + first["reason"],
                       fix=first["fix"], path=first["path"], result={"validation": validation, "written": False})
    assert isinstance(doc, dict)
    upgrades = rc.build_upgrades(doc, root, validation=validation)
    if only_steps is not None:
        only = [str(s) for s in only_steps]
        known = {c["step_id"] for c in doc["components"]}
        unknown = [s for s in only if s not in known]
        if unknown:
            _bad("--step 含有不存在的组件：" + ",".join(unknown), "$.step")
    else:
        only = None
    old_version = int(doc["version"])
    if new_version is None:
        nv = old_version + 1
    else:
        try:
            nv = int(new_version)
        except (TypeError, ValueError):
            _bad("--version 必须是整数", "$.version")
        if nv < 1 or nv <= old_version:
            _bad("新 version 必须大于当前 version（" + str(old_version) + "）", "$.version")
    nid = new_id if new_id is not None else (str(doc["id"]) + "-v" + str(nv))
    if not isinstance(nid, str) or not rc.ID_RE.fullmatch(nid):
        _bad("新 id 非法（须 ^rcpcomp-[a-z0-9][a-z0-9-]{1,62}$）；请用 --new-id 指定", "$.new_id")
    by_step = {u["step_id"]: u for u in upgrades["components"]}
    new_doc = copy.deepcopy(doc)
    upgraded: list[dict] = []
    skipped_breaking: list[str] = []
    for comp in new_doc["components"]:
        sid = comp["step_id"]
        if only is not None and sid not in only:
            continue
        u = by_step.get(sid)
        if u is None or not u["upgrade_available"]:
            continue
        if u["interface"]["breaking"] and not allow_breaking:
            skipped_breaking.append(sid)
            continue
        latest = u["latest"]
        old_v = comp["recipe_version"]
        old_d = comp["recipe_digest"]
        comp["recipe_version"] = latest["version"]
        comp["recipe_digest"] = latest["digest"]
        upgraded.append({"step_id": sid, "recipe_id": comp["recipe_id"], "from_version": old_v,
                         "to_version": latest["version"], "from_digest": old_d, "to_digest": latest["digest"]})
    target_path = rc.compositions_dir(root) / (nid + ".json")
    if not upgraded:
        res: dict[str, Any] = {
            "schema": APPLY_UPGRADE_SCHEMA, "action": "noop", "source_id": doc["id"],
            "source_version": old_version, "source_digest": doc["composition_digest"],
            "new_id": nid, "new_version": nv, "new_digest": None, "upgraded": [],
            "skipped_breaking": sorted(skipped_breaking), "written": False, "idempotent": False,
            "target_path": str(target_path),
        }
        res["result_digest"] = digest(res)
        return res
    new_doc["id"] = nid
    new_doc["version"] = nv
    new_doc["composition_digest"] = rc.composition_digest(new_doc)
    new_validation = rc.build_validation(new_doc, root)
    if not new_validation["valid"]:
        first = new_validation["issues"][0]
        raise AppError(first["code"], message="apply-upgrade 后的新组合未通过校验（未写）：" + first["reason"],
                       fix=first["fix"], path=first["path"], result={"validation": new_validation, "written": False})
    status = "saved"
    if target_path.exists():
        try:
            existing = rc.read_json(target_path)
        except Exception:  # noqa: BLE001
            existing = None
        if existing == new_doc:
            status = "already"
        else:
            raise AppError("NF-RCP-012", message="目标新版组合 id 已存在且内容不同：" + str(target_path) + "；未覆盖任何文件",
                           fix="换 --new-id 或 --version；原组合保持不变", path="$.new_id")
    if status == "saved":
        rc.save_composition(root, new_doc, confirm=True)
    res = {
        "schema": APPLY_UPGRADE_SCHEMA, "action": "upgraded" if status == "saved" else "already",
        "source_id": doc["id"], "source_version": old_version, "source_digest": doc["composition_digest"],
        "new_id": nid, "new_version": nv, "new_digest": new_doc["composition_digest"],
        "upgraded": upgraded, "skipped_breaking": sorted(skipped_breaking),
        "written": status == "saved", "idempotent": status == "already",
        "target_path": str(target_path),
    }
    res["result_digest"] = digest(res)
    return res
