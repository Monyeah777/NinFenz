"""agent-tools.json 是生成物：与 agent_policy 一致，Daily 30。"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "app" / "agent-tools.json"


def test_agent_tools_regenerable() -> None:
    p = subprocess.run([sys.executable, str(ROOT / "scripts" / "agent_tools.py"), "--check"],
                       cwd=str(ROOT), stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False)
    assert p.returncode == 0, p.stderr.decode("utf-8", errors="replace")


DAILY_NAMES = {
    "list_drafts", "read_draft", "search", "read_asset", "inspect_pack", "validate", "diff",
    "create_draft", "apply_outline", "edit_block", "apply_suggestion", "set_meta",
    "import_asset", "tag_asset",
    "compile_recipe", "recall_modules", "replace_step", "assemble", "resume_job",
    "export", "export_all",
    "plan_series", "run_series", "pause_job",
    "suggest_outline", "suggest_text", "translate", "quality_check",
    "delete_draft", "restore_version",
}


def test_daily_and_pro_counts() -> None:
    d = json.loads(OUT.read_text(encoding="utf-8"))
    assert d["schema"] == "nf-agent-tools/1"
    assert d["counts"]["daily"] == 30
    assert d["counts"]["pro"] >= 115
    assert any(t["name"] == "audit-append" for t in d["pro"])
    assert not any(t["name"] == "audit-append" for t in d["daily"])


def test_daily_matches_v2_catalog() -> None:
    """v2 §3：Daily 30 = 32 行减 run_op/set_permission；名单逐字对齐。"""
    d = json.loads(OUT.read_text(encoding="utf-8"))
    assert {t["name"] for t in d["daily"]} == DAILY_NAMES
    assert not {"run_op", "set_permission"} & DAILY_NAMES
    for t in d["daily"]:
        assert t["default"] in {"allow", "ask", "deny"}
        assert t["effect"] in {"read", "write", "network"}
        assert t["risk"] in {"R0", "R1", "R2", "R3", "R4"}
        assert t["scopes"]


def test_android_registry_is_generated_from_same_source() -> None:
    """Kotlin 注册表是生成物；--check 已保证与单源一致，这里再确认文件没被手改丢字段。"""
    p = ROOT / "app" / "android" / "app" / "src" / "main" / "java" / "dev" / "ninfenz" / "mobile" / "data" / "AgentToolRegistry.kt"
    text = p.read_text(encoding="utf-8")
    assert "生成物" in text
    assert "val TOOLS: List<AgentToolSpec>" in text


def test_daily_ops_are_registered_core_ops() -> None:
    """工具→op 映射必须落在 nf-tools.json 的 op 清单内（防写错 op 名）。"""
    tools = json.loads(OUT.read_text(encoding="utf-8"))
    core_ops = {row["name"] for row in json.loads((ROOT / "app" / "nf-tools.json").read_text(encoding="utf-8"))["ops"]}
    for tool in tools["daily"]:
        for op in tool["ops"]:
            assert op in core_ops, (tool["name"], op)


def test_local_tools_have_empty_ops() -> None:
    tools = {t["name"]: t for t in json.loads(OUT.read_text(encoding="utf-8"))["daily"]}
    for name in ("list_drafts", "read_draft", "search", "set_meta", "pause_job", "delete_draft", "restore_version"):
        assert tools[name]["ops"] == []
    assert tools["export"]["ops"] == ["export"]
