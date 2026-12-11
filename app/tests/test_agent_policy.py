"""Agent 工具面：Daily 30 / Pro 全量；风险分级 allow/ask/deny。"""

from __future__ import annotations

from nf_app.agent_policy import ALLOW, ASK, DAILY_TOOLS, DENY, evaluate, pro_tools


def test_daily_is_30_tools() -> None:
    assert len(DAILY_TOOLS) == 30
    assert "audit-append" not in DAILY_TOOLS
    assert "suggestion-apply" not in DAILY_TOOLS  # 工具名是 apply_suggestion
    assert "apply_suggestion" in DAILY_TOOLS


def test_pro_has_all_ops_plus_friendly_tools() -> None:
    tools = pro_tools()
    assert "audit-append" in tools
    assert "draft-create" in tools
    assert len(tools) >= 115


def test_edition_boundary() -> None:
    assert evaluate("audit-append", "daily", ("project", "pack", "export"), approved=True) == DENY
    assert evaluate("audit-append", "pro", ("project", "pack", "export"), approved=True) == ALLOW
    assert evaluate("unknown-tool", "pro", ("project", "pack", "export")) == DENY


def test_risk_levels() -> None:
    assert evaluate("read_draft", "daily", ("draft",)) == ALLOW
    assert evaluate("create_draft", "daily", ("draft",)) == ALLOW
    assert evaluate("quality_check", "daily", ("draft",)) == ALLOW
    assert evaluate("import_asset", "daily", ("library",)) == ASK
    assert evaluate("assemble", "daily", ("draft", "export")) == ASK
    assert evaluate("assemble", "daily", ("draft", "export"), approved=True) == ALLOW
    assert evaluate("export_all", "daily", ("export",), approved=False) == ASK
    assert evaluate("export_all", "daily", ("export",), approved=True) == ALLOW
    assert evaluate("delete_draft", "daily", ("draft",), approved=True) == DENY


def test_scope_boundary() -> None:
    assert evaluate("read_draft", "daily", ()) == DENY
    assert evaluate("assemble", "daily", ("draft",)) == ASK
    assert evaluate("suggest_outline", "daily", ("draft",)) == ASK
    assert evaluate("outline_suggest", "daily", ("draft", "network")) == ASK
