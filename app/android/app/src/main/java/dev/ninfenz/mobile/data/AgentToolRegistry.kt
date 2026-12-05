package dev.ninfenz.mobile.data

/**
 * D1 v2 Daily 工具面：与 `app/agent-tools.json` 的 `daily` 30 个工具一一对应。
 *
 * 名单 = v2 §3 工具目录（32 行）减去 `run_op` / `set_permission`（二者只留给 Pro 逃生口）。
 * 工具名是用户动词，不是 core op 名；effect/risk/scope 由注册表声明，计划里的步骤不能自报
 * （模型改不了风险等级）。
 */
data class AgentToolSpec(
    val id: String,
    val effect: String,
    val risk: String,
    val scopes: Set<String>,
    val reversible: Boolean = true,
    val needsOnline: Boolean = false
)

object AgentToolRegistry {

    /** Daily 30：读 7 / 草稿 5 / 素材 2 / 装配 5 / 导出 2 / 批量 3 / AI 4 / 系统 2。 */
    val TOOLS: List<AgentToolSpec> = listOf(
        // 读
        tool("list_drafts", "read", "R0", "draft"),
        tool("read_draft", "read", "R0", "draft"),
        tool("search", "read", "R0", "library"),
        tool("read_asset", "read", "R0", "library"),
        tool("inspect_pack", "read", "R0", "pack"),
        tool("validate", "read", "R0", "draft"),
        tool("diff", "read", "R0", "draft"),
        // 草稿写
        tool("create_draft", "write", "R1", "draft"),
        tool("apply_outline", "write", "R1", "draft"),
        tool("edit_block", "write", "R1", "draft"),
        tool("apply_suggestion", "write", "R1", "draft"),
        tool("set_meta", "write", "R1", "draft"),
        // 素材
        tool("import_asset", "write", "R1", "library"),
        tool("tag_asset", "write", "R1", "library"),
        // 装配
        tool("compile_recipe", "write", "R2", setOf("draft", "pack")),
        tool("recall_modules", "read", "R0", "pack"),
        tool("replace_step", "write", "R1", "draft"),
        tool("assemble", "write", "R2", setOf("draft", "export")),
        tool("resume_job", "write", "R2", "draft"),
        // 导出
        tool("export", "write", "R2", "export"),
        tool("export_all", "write", "R3", "export"),
        // 批量
        tool("plan_series", "write", "R2", "draft"),
        tool("run_series", "write", "R3", setOf("draft", "export")),
        tool("pause_job", "write", "R1", "draft"),
        // AI（联网）
        tool("suggest_outline", "network", "R4", setOf("draft", "network"), needsOnline = true),
        tool("suggest_text", "network", "R4", setOf("draft", "network"), needsOnline = true),
        tool("translate", "network", "R4", setOf("draft", "network"), needsOnline = true),
        tool("quality_check", "read", "R2", "draft"),
        // 系统（默认拒绝，需显式授权）
        tool("delete_draft", "write", "R3", "draft", reversible = false),
        tool("restore_version", "write", "R3", "draft")
    )

    fun find(id: String): AgentToolSpec? = TOOLS.firstOrNull { it.id == id }

    fun ids(): Set<String> = TOOLS.mapTo(mutableSetOf()) { it.id }

    private fun tool(
        id: String,
        effect: String,
        risk: String,
        vararg scopes: String,
        reversible: Boolean = true,
        needsOnline: Boolean = false
    ): AgentToolSpec = tool(id, effect, risk, scopes.toSet(), reversible, needsOnline)

    private fun tool(
        id: String,
        effect: String,
        risk: String,
        scopes: Set<String>,
        reversible: Boolean = true,
        needsOnline: Boolean = false
    ): AgentToolSpec = AgentToolSpec(id, effect, risk, scopes, reversible, needsOnline)
}
