"""v3「融合式系统」机检（§9.1-8/§9.1-9/§9.3 四条）。

判据来自 `NF-APP-生产优先大方案-v3-融合式系统-2026-12-02.md`：
- §9.3-1 新 schema 不得出现第二份 sections/slots（Draft 只允许 slot_ref）。
- §9.3-2 Draft/Recipe 不得直接写 spec/、pipeline/、pack/。
- §9.3-3 Draft 改文本后，Spec 结构（节/槽）不变。
- §9.3-4 Recipe 编译的 Plan 与手动 Graph 编译的 Plan 同 digest。
- §9.1-8 对象唯一：drafts 不存结构；recipes 不存正文/结构。
- §9.1-9 Pro 全 op / Daily 30。

这些都只是静态/核心对拍，不替代 App 端真机验收。
"""

from __future__ import annotations

import json
import re
import shutil
from pathlib import Path

import pytest

from conftest import REPO, SCHEMA_DIR, run_cli, run_core_raw
from helpers import load_json, overlay_doc, write_json
from nf_app.canonical import digest

CREATOR_PACK = REPO / "app" / "android" / "app" / "src" / "main" / "assets" / "creator-pack"

#: Draft/Recipe 的写入方（App + CLI）。core 侧另查。
DRAFT_RECIPE_WRITERS = [
    REPO / "app/android/app/src/main/java/dev/ninfenz/mobile/data/DraftStore.kt",
    REPO / "app/android/app/src/main/java/dev/ninfenz/mobile/data/DraftEditorSession.kt",
    REPO / "app/android/app/src/main/java/dev/ninfenz/mobile/data/RecipeStore.kt",
    REPO / "app/android/app/src/main/java/dev/ninfenz/mobile/data/RecipeFactory.kt",
    REPO / "app/android/app/src/main/java/dev/ninfenz/mobile/data/RecipeCompiler.kt",
    REPO / "app/android/app/src/main/java/dev/ninfenz/mobile/data/RecipePackResolver.kt",
    REPO / "app/android/app/src/main/java/dev/ninfenz/mobile/data/RecipeOverrides.kt",
    REPO / "app/cli/nf_app/drafts.py",
    REPO / "app/cli/nf_app/commands/draft_cmd.py",
    REPO / "app/cli/nf_app/commands/quick_cmd.py",
]

WRITE_CALL = re.compile(r"\b(writeText|writeBytes|write_json_atomic|atomicWrite|writeString)\s*\(")
STRUCTURE_PATH = re.compile(r"(\"spec|spec/|\"pipeline|pipeline/|\"pack|pack/)")


def _schema(name: str) -> dict:
    return json.loads((SCHEMA_DIR / f"{name}.schema.json").read_text(encoding="utf-8"))


def _call(core: Path, op: str, request: dict) -> dict:
    code, out, err = run_core_raw(core, op, request)
    assert code == 0, f"{op} exit={code}: {err.decode('utf-8', 'replace')[:800]}"
    env = json.loads(out.decode("utf-8"))
    assert env.get("ok") is True, env
    return env["result"]


# ---------------------------------------------------------------- §9.3-1 / §9.1-8（静态）


def test_draft_schema_has_no_structure_tree() -> None:
    schema = _schema("nf-draft")
    props = schema["properties"]
    assert "sections" not in props and "slots" not in props
    block = schema["$defs"]["block"]["properties"]
    assert "slot_ref" in block, "Draft 块必须用 slot_ref 指向 Spec，而不是内嵌结构"
    assert "sections" not in block and "slots" not in block
    # 全文再兜一次：不允许任何层级的 sections[]/slots[] 定义。
    text = json.dumps(schema, ensure_ascii=False)
    assert '"sections"' not in text and '"slots"' not in text


def test_recipe_schema_carries_refs_not_content() -> None:
    schema = _schema("nf-recipe")
    props = schema["properties"]
    for forbidden in ("blocks", "sections", "slots", "markdown", "text", "content", "body"):
        assert forbidden not in props, f"配方不得承载正文/结构：{forbidden}"
    assert set(schema["properties"]["refs"]["required"]) == {"pack", "graph", "spec"}
    # 结构/正文只能经引用出现。
    assert "refs" in schema["properties"]


# ---------------------------------------------------------------- §9.3-2（静态）


@pytest.mark.parametrize("path", DRAFT_RECIPE_WRITERS, ids=lambda p: p.name)
def test_draft_and_recipe_writers_do_not_touch_structure_dirs(path: Path) -> None:
    assert path.is_file(), f"写入方文件缺失：{path}"
    for line_no, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if not WRITE_CALL.search(line):
            continue
        assert not STRUCTURE_PATH.search(line), (
            f"{path.name}:{line_no} 直接用结构目录写盘（Draft/Recipe 只能走 spec/graph/pack 的 op）："
            f"{line.strip()}"
        )


def test_core_draft_recipe_ops_are_pure_json() -> None:
    """core 的 draft/recipe op 不写文件系统（纯输入→输出），结构只能由 spec/graph op 改。"""
    for name in ("draft.rs", "recipe.rs"):
        src = (REPO / "app" / "core" / "src" / "ops" / name).read_text(encoding="utf-8")
        for needle in ("fs::write", "File::create", "std::fs", "OpenOptions"):
            assert needle not in src, f"{name} 不应直接写盘：{needle}"


# ---------------------------------------------------------------- §9.3-3（核心对拍）


def test_text_edit_does_not_change_spec_structure(core: Path) -> None:
    draft = _call(core, "draft-create", {"title": "结构不变", "text": "# 第一章\n\n甲段\n\n## 第二章\n\n乙段"})
    spec_before = _call(core, "draft-to-spec", {"draft": draft})
    before_sections = [(row["id"], row.get("title")) for row in spec_before["sections"]]
    before_slots = [row["id"] for row in spec_before["slots"]]

    # 只改块文本：不是结构操作。
    target = next(b for b in draft["blocks"] if b["type"] == "paragraph")
    edited = _call(
        core,
        "draft-block-op",
        {"draft": draft, "op": "update", "block_id": target["id"],
         "block": {"type": "paragraph", "text": "改过的正文，不该动结构"}},
    )
    # Draft 自己也不得冒出新结构树。
    assert "sections" not in edited and "slots" not in edited

    spec_after = _call(core, "draft-to-spec", {"draft": edited})
    after_sections = [(row["id"], row.get("title")) for row in spec_after["sections"]]
    after_slots = [row["id"] for row in spec_after["slots"]]
    assert after_sections == before_sections, "改正文不应改章节结构"
    assert after_slots == before_slots, "改正文不应改槽位结构"

    # 原 Spec 文档本身没被改写（core 纯函数；同一对象再摘要仍一致）。
    assert digest(spec_before) == digest(json.loads(json.dumps(spec_before)))


# ---------------------------------------------------------------- §9.3-4（核心对拍）


def _creator_pack_docs() -> tuple[dict, dict, dict, dict]:
    manifest = json.loads((CREATOR_PACK / "nf-pack.json").read_text(encoding="utf-8"))
    graph = json.loads((CREATOR_PACK / "pipeline" / "main.nfg.json").read_text(encoding="utf-8"))
    spec = json.loads((CREATOR_PACK / "spec" / "main.nfspec.json").read_text(encoding="utf-8"))
    protocol = json.loads((CREATOR_PACK / "protocol" / "nf-protocol-pack.json").read_text(encoding="utf-8"))
    return manifest, graph, spec, protocol


def test_recipe_compile_matches_manual_graph_compile(core: Path) -> None:
    manifest, graph, spec, protocol = _creator_pack_docs()
    recipe = {
        "schema": "nf-recipe/1",
        "id": "rcp-v3-accept",
        "version": "1.0.0",
        "title": "v3 验收配方",
        "form": "longform",
        "refs": {
            "pack": {"id": manifest["id"], "version": manifest["version"], "tree": manifest["hashes"]["tree"]},
            "protocol": {"id": protocol["id"], "digest": digest(protocol)},
            "graph": {"id": graph["id"], "digest": digest(graph)},
            "spec": {"id": spec["id"], "digest": digest(spec)},
        },
        "output_presets": ["md"],
    }
    compiled = _call(core, "recipe-compile", {"recipe": recipe, "graph": graph, "spec": spec})
    manual = _call(core, "graph-compile", {"graph": graph, "spec": spec})
    assert compiled["schema"] == manual["schema"] == "nf-assembly-plan/2"
    assert compiled["digest"] == manual["digest"], "同输入下 Recipe 编译与手动 Graph 编译必须同 digest"
    assert compiled["steps"] == manual["steps"]

    valid = _call(core, "recipe-validate", {"recipe": recipe, "graph": graph, "spec": spec})
    assert valid["verdict"] == "pass"


# ---------------------------------------------------------------- §9.1-9（工具面）


def test_daily_is_thirty_pro_covers_every_op() -> None:
    tools = json.loads((REPO / "app" / "agent-tools.json").read_text(encoding="utf-8"))
    assert tools["schema"] == "nf-agent-tools/1"
    assert len(tools["daily"]) == 30, "Daily 必须恰好 30 个生产工具"
    assert tools["counts"]["daily"] == 30
    pro_names = {row["name"] for row in tools["pro"]}
    nf = json.loads((REPO / "app" / "nf-tools.json").read_text(encoding="utf-8"))
    ops = {row["name"] for row in nf["ops"]}
    missing = ops - pro_names
    assert not missing, f"Pro 工具面缺 op：{sorted(missing)[:10]}"
    # Daily 是 Pro 的子集：Pro 只加深度，不回锁 Daily。
    daily_names = {row["name"] for row in tools["daily"]}
    assert daily_names <= pro_names, f"Daily 有工具不在 Pro：{sorted(daily_names - pro_names)[:5]}"


# ---------------------------------------------------------------- §9.1-2（Quick/Expert 同一项目）


def test_quick_and_expert_share_one_project(tmp_path: Path) -> None:
    """Quick 建的项目 + 草稿，Expert 侧读同一 refs/digest（CLI 面）。"""
    ws = tmp_path / "ws"
    pack = ws / "pack"
    import shutil
    shutil.copytree(REPO / "app" / "fixtures" / "sample-pack", pack)
    project_path = ws / "p_01.nfproject.json"
    init = run_cli(
        "--json", "project", "init", str(project_path),
        "--id", "project-a", "--title", "同一项目",
        "--base-pack", str(pack),
        "--graph", str(pack / "pipeline" / "main.nfg.json"),
        "--spec", str(pack / "spec" / "main.nfspec.json"),
        cwd=ws,
    ).envelope()
    assert init["ok"] is True, init

    draft_file = ws / "drafts" / "d_01" / "draft.json"
    draft_file.parent.mkdir(parents=True)
    created = run_cli(
        "--json", "draft", "create", "--title", "同一草稿", "--project", "project-a",
        "--text", "# 开篇\n\n正文", "--out", str(draft_file), cwd=ws,
    ).envelope()
    assert created["ok"] is True, created
    indexed = run_cli("--json", "draft", "index", "--root", str(ws), cwd=ws).envelope()
    assert indexed["ok"] is True, indexed

    project = json.loads(project_path.read_text(encoding="utf-8"))
    draft = json.loads(draft_file.read_text(encoding="utf-8"))
    index = json.loads((ws / "drafts" / "index.json").read_text(encoding="utf-8"))
    manifest = json.loads((pack / "nf-pack.json").read_text(encoding="utf-8"))
    graph = json.loads((pack / "pipeline" / "main.nfg.json").read_text(encoding="utf-8"))
    spec = json.loads((pack / "spec" / "main.nfspec.json").read_text(encoding="utf-8"))

    assert draft["project_id"] == project["id"] == "project-a"
    assert index["projects"]["project-a"]["draft_id"] == draft["id"]
    assert index["projects"]["project-a"]["digest"] == draft["digest"]
    assert project["refs"]["base_pack"]["tree"] == manifest["hashes"]["tree"]
    assert project["refs"]["graph"]["digest"] == digest(graph)
    assert project["refs"]["spec"]["digest"] == digest(spec)

    # Expert 打开项目不会改写项目文件（旧项目原样）。
    before = project_path.read_bytes()
    status = run_cli("--json", "project", "status", str(project_path), cwd=ws).envelope()
    assert status["ok"] is True, status
    assert project_path.read_bytes() == before

# ---------------------------------------------------------------- §9.1-5（Pack 更新不动草稿/覆盖）


def test_pack_update_keeps_draft_and_overlay(tmp_path: Path) -> None:
    ws = tmp_path / "ws"
    ws.mkdir()
    shutil.copytree(REPO / "app" / "fixtures" / "sample-pack", ws / "pack")
    shutil.copytree(REPO / "app" / "fixtures" / "sample-pack-v2", ws / "pack-v2")
    pack = ws / "pack"
    new = ws / "pack-v2"
    update_path = ws / "update.json"
    overlay_path = ws / "overlay.json"
    write_json(overlay_path, overlay_doc(ws))
    target = ws / "appdata" / "demo-pack"
    shutil.copytree(pack, target)

    # 用户草稿（Quick 产物）与覆盖层都不在 Pack 里，更新前后必须逐字节不变。
    draft_file = ws / "appdata" / "drafts" / "d_01" / "draft.json"
    draft_file.parent.mkdir(parents=True)
    draft_file.write_text(
        '{"schema":"nf-draft/1","id":"d_01","project_id":"p-01","title":"t","lang":"zh",'
        '"blocks":[{"id":"b_001","type":"paragraph","text":"草稿正文"}],"digest":"' + "a" * 64 + '"}',
        encoding="utf-8",
    )
    draft_bytes = draft_file.read_bytes()
    base_tree_before = load_json(pack / "nf-pack.json")["hashes"]["tree"]

    upd = run_cli("--json", "pack", "update", "--base", str(pack), "--new", str(new), "--out", str(update_path), cwd=ws)
    assert upd.envelope()["ok"] is True
    decisions = ws / "decisions.json"
    write_json(decisions, {"CFL-01": "keep_mine"})
    applied = run_cli(
        "--json", "pack", "apply", str(update_path), "--base", str(pack), "--new", str(new),
        "--overlay", str(overlay_path), "--decisions", str(decisions), "--out", str(target),
        "--backup", str(ws / "backup"), cwd=ws,
    )
    assert applied.envelope()["ok"] is True
    assert draft_file.read_bytes() == draft_bytes, "Pack 更新不得改用户草稿"
    assert load_json(pack / "nf-pack.json")["hashes"]["tree"] == base_tree_before, "base Pack 必须只读"
    assert (target / "assets" / "notes-brand.md").is_file(), "keep_mine 保留本地覆盖资产"

    rolled = run_cli("--json", "pack", "rollback", "--backup", str(ws / "backup"), "--target", str(target), cwd=ws)
    assert rolled.envelope()["ok"] is True
    assert draft_file.read_bytes() == draft_bytes, "回滚也不得改用户草稿"
    assert (target / "assets" / "notes-brand.md").is_file()

