package dev.ninfenz.mobile.data

// 生成物：python scripts/agent_tools.py --write；不要手改。
// 单源 = app/cli/nf_app/agent_policy.py（Daily 30 = v2 §3 目录减 run_op/set_permission）。

/** 一个 Daily 工具：effect/risk/scope 由注册表声明，计划不得自报。 */
data class AgentToolSpec(
    val id: String,
    val effect: String,
    val risk: String,
    val scopes: Set<String>,
    val reversible: Boolean = true,
    val needsOnline: Boolean = false,
    val default: String = "allow"
)

object AgentToolRegistry {

    /** Daily 30：读 7 / 草稿 5 / 素材 2 / 装配 5 / 导出 2 / 批量 3 / AI 4 / 系统 2。 */
    val TOOLS: List<AgentToolSpec> = listOf(
        AgentToolSpec(
            "apply_outline",
            "write",
            "R1",
            setOf("draft"),
            reversible = true,
            needsOnline = false,
            default = "allow"
        ),
        AgentToolSpec(
            "apply_suggestion",
            "write",
            "R1",
            setOf("draft"),
            reversible = true,
            needsOnline = false,
            default = "allow"
        ),
        AgentToolSpec(
            "assemble",
            "write",
            "R2",
            setOf("draft", "export"),
            reversible = true,
            needsOnline = false,
            default = "ask"
        ),
        AgentToolSpec(
            "compile_recipe",
            "write",
            "R2",
            setOf("draft", "pack"),
            reversible = true,
            needsOnline = false,
            default = "ask"
        ),
        AgentToolSpec(
            "create_draft",
            "write",
            "R1",
            setOf("draft"),
            reversible = true,
            needsOnline = false,
            default = "allow"
        ),
        AgentToolSpec(
            "delete_draft",
            "write",
            "R3",
            setOf("draft"),
            reversible = false,
            needsOnline = false,
            default = "deny"
        ),
        AgentToolSpec(
            "diff",
            "read",
            "R0",
            setOf("draft"),
            reversible = true,
            needsOnline = false,
            default = "allow"
        ),
        AgentToolSpec(
            "edit_block",
            "write",
            "R1",
            setOf("draft"),
            reversible = true,
            needsOnline = false,
            default = "allow"
        ),
        AgentToolSpec(
            "export",
            "write",
            "R2",
            setOf("export"),
            reversible = true,
            needsOnline = false,
            default = "ask"
        ),
        AgentToolSpec(
            "export_all",
            "write",
            "R3",
            setOf("export"),
            reversible = true,
            needsOnline = false,
            default = "ask"
        ),
        AgentToolSpec(
            "import_asset",
            "write",
            "R1",
            setOf("library"),
            reversible = true,
            needsOnline = false,
            default = "ask"
        ),
        AgentToolSpec(
            "inspect_pack",
            "read",
            "R0",
            setOf("pack"),
            reversible = true,
            needsOnline = false,
            default = "allow"
        ),
        AgentToolSpec(
            "list_drafts",
            "read",
            "R0",
            setOf("draft"),
            reversible = true,
            needsOnline = false,
            default = "allow"
        ),
        AgentToolSpec(
            "pause_job",
            "write",
            "R1",
            setOf("draft"),
            reversible = true,
            needsOnline = false,
            default = "allow"
        ),
        AgentToolSpec(
            "plan_series",
            "write",
            "R2",
            setOf("draft"),
            reversible = true,
            needsOnline = false,
            default = "ask"
        ),
        AgentToolSpec(
            "quality_check",
            "read",
            "R2",
            setOf("draft"),
            reversible = true,
            needsOnline = false,
            default = "allow"
        ),
        AgentToolSpec(
            "read_asset",
            "read",
            "R0",
            setOf("library"),
            reversible = true,
            needsOnline = false,
            default = "allow"
        ),
        AgentToolSpec(
            "read_draft",
            "read",
            "R0",
            setOf("draft"),
            reversible = true,
            needsOnline = false,
            default = "allow"
        ),
        AgentToolSpec(
            "recall_modules",
            "read",
            "R0",
            setOf("pack"),
            reversible = true,
            needsOnline = false,
            default = "allow"
        ),
        AgentToolSpec(
            "replace_step",
            "write",
            "R1",
            setOf("draft"),
            reversible = true,
            needsOnline = false,
            default = "allow"
        ),
        AgentToolSpec(
            "restore_version",
            "write",
            "R3",
            setOf("draft"),
            reversible = true,
            needsOnline = false,
            default = "ask"
        ),
        AgentToolSpec(
            "resume_job",
            "write",
            "R2",
            setOf("draft"),
            reversible = true,
            needsOnline = false,
            default = "ask"
        ),
        AgentToolSpec(
            "run_series",
            "write",
            "R3",
            setOf("draft", "export"),
            reversible = true,
            needsOnline = false,
            default = "ask"
        ),
        AgentToolSpec(
            "search",
            "read",
            "R0",
            setOf("library"),
            reversible = true,
            needsOnline = false,
            default = "allow"
        ),
        AgentToolSpec(
            "set_meta",
            "write",
            "R1",
            setOf("draft"),
            reversible = true,
            needsOnline = false,
            default = "allow"
        ),
        AgentToolSpec(
            "suggest_outline",
            "network",
            "R4",
            setOf("draft", "network"),
            reversible = true,
            needsOnline = true,
            default = "ask"
        ),
        AgentToolSpec(
            "suggest_text",
            "network",
            "R4",
            setOf("draft", "network"),
            reversible = true,
            needsOnline = true,
            default = "ask"
        ),
        AgentToolSpec(
            "tag_asset",
            "write",
            "R1",
            setOf("library"),
            reversible = true,
            needsOnline = false,
            default = "allow"
        ),
        AgentToolSpec(
            "translate",
            "network",
            "R4",
            setOf("draft", "network"),
            reversible = true,
            needsOnline = true,
            default = "ask"
        ),
        AgentToolSpec(
            "validate",
            "read",
            "R0",
            setOf("draft"),
            reversible = true,
            needsOnline = false,
            default = "allow"
        ),
    )

    fun find(id: String): AgentToolSpec? = TOOLS.firstOrNull { it.id == id }

    fun ids(): Set<String> = TOOLS.mapTo(mutableSetOf()) { it.id }
}
