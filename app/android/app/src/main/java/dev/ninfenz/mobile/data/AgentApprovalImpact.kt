package dev.ninfenz.mobile.data

import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.jsonPrimitive

/**
 * F10 审批影响面（v3 §2.4/§12.4）：在批准写操作前，用计划参数说明「将被改动的是什么」。
 *
 * 只读参数、不推断内容；参数缺失就落到 TASK（本次任务对象），不编造具体草稿/素材。
 */
object AgentApprovalImpact {
    enum class Kind { DRAFT, ASSET, EXPORT, BATCH, TASK }

    data class Impact(val kind: Kind, val target: String?)

    fun describe(tool: String, args: JsonObject): Impact {
        val draft = args["draft_id"]?.jsonPrimitive?.contentOrNull?.takeIf { it.isNotBlank() }
        val asset = (args["asset_id"]?.jsonPrimitive?.contentOrNull ?: args["name"]?.jsonPrimitive?.contentOrNull)
            ?.takeIf { it.isNotBlank() }
        return when {
            tool == "export" || tool == "export_all" -> Impact(Kind.EXPORT, draft)
            tool == "run_series" || tool == "plan_series" || tool == "resume_job" -> Impact(Kind.BATCH, draft)
            tool in setOf("import_asset", "read_asset", "tag_asset") -> Impact(Kind.ASSET, asset)
            tool in setOf(
                "create_draft", "edit_block", "apply_outline", "apply_suggestion",
                "delete_draft", "restore_version", "set_meta", "search"
            ) -> Impact(Kind.DRAFT, draft)
            tool in setOf("assemble", "compile_recipe", "replace_step", "quick_assemble", "validate") ->
                Impact(Kind.DRAFT, draft)
            else -> Impact(Kind.TASK, draft)
        }
    }
}
