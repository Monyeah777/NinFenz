package dev.ninfenz.mobile.data

import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonArray
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put

/** 规划器吃的工作上下文（v2 §2.7）：当前草稿/选区/项目；不塞整篇内容。 */
data class AgentContext(
    val draftId: String? = null,
    val assetId: String? = null,
    val selection: String? = null,
    val projectId: String? = null
)

sealed interface AgentPlannerOutcome {
    /** 生成好的 `nf-agent-plan/1` 与工具序列（UI 直接展示 Plan Card）。 */
    data class Plan(val plan: JsonObject, val tools: List<String>) : AgentPlannerOutcome

    /** 意图不够明确：只问一个问题（v2 §1.4：最多 1 问）。 */
    data class Clarify(val question: String, val tools: List<String> = emptyList()) : AgentPlannerOutcome
}

/**
 * 确定性规划器（v2 §3.1「先规则后模型」）：中文/英文关键词 → 固定工具序列。
 *
 * 离线可跑、同输入同计划；LLM 规划只作为可选增强（P5 接 B8），失败回退到这里。
 * 不生成 `delete_draft` 等破坏性步骤；计划只是提案，用户可在 Plan Card 里改。
 */
object AgentPlanner {

    fun plan(goal: String, context: AgentContext = AgentContext()): AgentPlannerOutcome {
        val clean = goal.trim()
        if (clean.isEmpty()) return AgentPlannerOutcome.Clarify("你想让我做什么？例如：把这份草稿导出成 docx。")
        val tools = toolsFor(clean, context)
            ?: return AgentPlannerOutcome.Clarify(
                "这个目标我还不能确定步骤。是要「整理成报告 / 改写 / 翻译 / 导出 / 查质量」中的哪一种？"
            )
        if (tools.isEmpty()) {
            return AgentPlannerOutcome.Clarify("先选一份草稿或素材，我才能起稿成报告。")
        }
        return AgentPlannerOutcome.Plan(buildPlan(clean, tools, context), tools)
    }

    fun toolsFor(goal: String, context: AgentContext = AgentContext()): List<String>? {
        val lower = goal.lowercase()
        fun has(vararg words: String): Boolean = words.any { lower.contains(it) }
        return when {
            has("质量", "quality") -> listOf("read_draft", "quality_check")
            has("批量", "系列", "series", "跑批") -> listOf("plan_series")
            has("导出", "交付", "export", "docx", "markdown", "word", "md") -> listOf("read_draft", "export")
            has("翻译", "translate") -> listOf("read_draft", "translate")
            has("对比", "diff", "版本差异") -> listOf("read_draft", "diff")
            has("大纲", "提纲", "outline") -> listOf("read_draft", "suggest_outline", "apply_outline")
            has("缩短", "扩写", "改写", "润色", "重写", "改短", "精简", "rewrite", "shorten", "expand") ->
                listOf("read_draft", "suggest_text")
            has("报告", "起稿", "整理", "report", "draft") -> when {
                context.assetId != null -> listOf(
                    "read_asset", "suggest_outline", "create_draft", "apply_outline", "assemble", "export"
                )
                context.draftId != null -> listOf(
                    "read_draft", "suggest_outline", "apply_outline", "assemble", "export"
                )
                else -> emptyList()
            }
            has("校验", "validate") -> listOf("read_draft", "validate")
            has("搜索", "查找", "search", "find") -> listOf("search")
            else -> null
        }
    }

    private fun buildPlan(goal: String, tools: List<String>, context: AgentContext): JsonObject {
        val specs = tools.mapNotNull { AgentToolRegistry.find(it) }
        val scopes = specs.flatMap { it.scopes }.toSortedSet()
        val id = "ap_" + goal.hashCode().toUInt().toString(16).padStart(8, '0')
        val stepIds = specs.mapIndexed { index, _ -> "s" + (index + 1) }
        fun idOf(tool: String): String? {
            val index = specs.indexOfFirst { it.id == tool }
            return if (index >= 0) stepIds[index] else null
        }
        val createStep = idOf("create_draft")
        val readAssetStep = idOf("read_asset")
        val outlineStep = idOf("suggest_outline")
        val anchorDraft = createStep
        return buildJsonObject {
            put("schema", "nf-agent-plan/1")
            put("id", id)
            put("goal", goal)
            put("mode", "co_pilot")
            put("context", buildJsonObject {
                context.draftId?.let { put("draft_id", it) }
                context.assetId?.let { put("asset_id", it) }
                context.selection?.let { put("selection", it) }
                context.projectId?.let { put("project_id", it) }
            })
            put("budget", buildJsonObject {
                put("max_steps", specs.size)
                put("max_tokens", 20_000)
                put("max_seconds", 180)
            })
            put("permissions", buildJsonObject {
                put("profile", "co_pilot")
                put("scopes", buildJsonArray { scopes.forEach { add(JsonPrimitive(it)) } })
            })
            put("steps", buildJsonArray {
                specs.forEachIndexed { index, spec ->
                    add(buildJsonObject {
                        put("id", stepIds[index])
                        put("tool", spec.id)
                        put("args", argsFor(spec.id, context, anchorDraft, readAssetStep, outlineStep))
                        put("effect", spec.effect)
                        put("risk", spec.risk)
                        put("reversible", spec.reversible)
                    })
                }
            })
            put("status", "planned")
        }
    }

    private fun argsFor(
        toolId: String,
        context: AgentContext,
        anchorDraftStep: String?,
        readAssetStep: String?,
        outlineStep: String?
    ): JsonObject = buildJsonObject {
        val draftRef: JsonElement? = when {
            anchorDraftStep != null -> ref(anchorDraftStep, "id")
            context.draftId != null -> JsonPrimitive(context.draftId!!)
            else -> null
        }
        when (toolId) {
            "read_draft" -> context.draftId?.let { put("draft_id", it) }
            "read_asset" -> context.assetId?.let { put("asset_id", it) }
            "suggest_outline" -> {
                context.assetId?.let { put("asset_id", it) }
                if (context.assetId == null) context.draftId?.let { put("draft_id", it) }
            }
            "create_draft" -> {
                put("title", context.projectId ?: "Agent 草稿")
                if (readAssetStep != null) put("text", ref(readAssetStep, "text"))
            }
            "apply_outline" -> {
                draftRef?.let { put("draft_id", it) }
                outlineStep?.let { put("outline", ref(it, "outline")) }
            }
            "assemble", "export", "validate", "quality_check" -> draftRef?.let { put("draft_id", it) }
            "diff" -> draftRef?.let { put("draft_id", it) }
            "edit_block", "apply_suggestion", "set_meta" ->
                context.draftId?.let { put("draft_id", it) }
            "suggest_text" -> {
                context.draftId?.let { put("draft_id", it) }
                context.selection?.let { put("selection", it) }
            }
        }
    }

    private val DRAFT_TOOLS = setOf(
        "read_draft", "edit_block", "apply_suggestion", "apply_outline", "set_meta",
        "validate", "diff", "quality_check", "assemble", "export"
    )
}

/**
 * 计划编辑的纯函数（v2 §1.2）：禁用/启用步骤、调序、换工具、改参数、删步骤。
 * 换工具会重新派生 effect/risk/reversible（不给「改小风险」留口子）。
 */
object AgentPlanEditor {

    fun setStatus(plan: JsonObject, stepId: String, status: String): JsonObject? =
        transform(plan) { steps ->
            val index = steps.indexOfFirst { it.str("id") == stepId }
            if (index < 0 || status !in STEP_STATUS) return@transform false
            steps[index] = steps[index].withField("status", JsonPrimitive(status))
            true
        }

    fun move(plan: JsonObject, stepId: String, toIndex: Int): JsonObject? = transform(plan) { steps ->
        val from = steps.indexOfFirst { it.str("id") == stepId }
        if (from < 0 || toIndex !in 0 until steps.size) return@transform false
        val moved = steps.removeAt(from)
        steps.add(toIndex, moved)
        true
    }

    fun replaceTool(plan: JsonObject, stepId: String, toolId: String): JsonObject? = transform(plan) { steps ->
        val index = steps.indexOfFirst { it.str("id") == stepId }
        val spec = AgentToolRegistry.find(toolId)
        if (index < 0 || spec == null) return@transform false
        var step = steps[index]
        step = step.withField("tool", JsonPrimitive(spec.id))
        step = step.withField("effect", JsonPrimitive(spec.effect))
        step = step.withField("risk", JsonPrimitive(spec.risk))
        step = step.withField("reversible", JsonPrimitive(spec.reversible))
        steps[index] = step
        true
    }

    fun setArgs(plan: JsonObject, stepId: String, args: JsonObject): JsonObject? = transform(plan) { steps ->
        val index = steps.indexOfFirst { it.str("id") == stepId }
        if (index < 0) return@transform false
        steps[index] = steps[index].withField("args", args)
        true
    }

    fun setLocked(plan: JsonObject, stepId: String, locked: Boolean): JsonObject? = transform(plan) { steps ->
        val index = steps.indexOfFirst { it.str("id") == stepId }
        if (index < 0) return@transform false
        steps[index] = steps[index].withField("locked", JsonPrimitive(locked))
        true
    }

    fun setArg(plan: JsonObject, stepId: String, key: String, value: JsonElement): JsonObject? = transform(plan) { steps ->
        val index = steps.indexOfFirst { it.str("id") == stepId }
        if (index < 0) return@transform false
        val args = steps[index]["args"] as? JsonObject ?: buildJsonObject { }
        steps[index] = steps[index].withField("args", JsonObject(args + (key to value)))
        true
    }

    fun removeStep(plan: JsonObject, stepId: String): JsonObject? = transform(plan) { steps ->
        if (steps.size <= 1) return@transform false
        val index = steps.indexOfFirst { it.str("id") == stepId }
        if (index < 0) return@transform false
        steps.removeAt(index)
        true
    }

    private val STEP_STATUS = setOf("pending", "running", "done", "failed", "skipped")

    private inline fun transform(plan: JsonObject, block: (MutableList<JsonObject>) -> Boolean): JsonObject? {
        val steps = (plan["steps"] as? JsonArray)?.mapNotNull { it as? JsonObject }?.toMutableList() ?: return null
        val before = steps.map { it.toString() }
        if (!block(steps)) return null
        if (steps.map { it.toString() } == before) return null
        return JsonObject(plan + ("steps" to buildJsonArray { steps.forEach { add(it) } }))
    }

    private fun JsonObject.str(key: String): String? = (this[key] as? JsonPrimitive)?.content

    private fun JsonObject.withField(key: String, value: JsonElement): JsonObject = JsonObject(this + (key to value))
}
