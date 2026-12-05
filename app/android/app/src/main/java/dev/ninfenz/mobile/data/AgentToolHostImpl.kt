package dev.ninfenz.mobile.data

import dev.ninfenz.mobile.core.CoreBridge
import dev.ninfenz.mobile.core.CoreResponse
import java.io.File
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonArray
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put

/**
 * 生产工具宿主：把 Daily 工具落到既有 core op / 本地 store。
 *
 * 纪律（v2 §0.4-2 / §2.6）：
 * - Agent 不直接改文件，写操作一律走 `draft-*` / `suggestion-apply` / 装配导出 op；
 * - 导出目录由宿主决定（`exportDir`），计划里的 `out_dir` 一律忽略，不让模型拼路径；
 * - 还没接的工具返回 `NF-AG-011` 并给 fix，不假装成功。
 */
class AgentToolHostImpl(
    private val drafts: DraftStore,
    private val bridge: CoreBridge,
    private val exportDir: File
) : AgentToolHost {

    override suspend fun execute(tool: AgentToolSpec, args: JsonObject): AgentToolResult = when (tool.id) {
        "read_draft" -> readDraft(args)
        "list_drafts" -> listDrafts()
        "create_draft" -> createDraft(args)
        "edit_block" -> editBlock(args)
        "apply_suggestion" -> applySuggestion(args)
        "apply_outline" -> applyOutline(args)
        "validate" -> validateDraft(args)
        "diff" -> diffDrafts(args)
        "quality_check" -> quality(args)
        "assemble" -> assembleDraft(args)
        "export" -> exportDraft(args)
        "inspect_pack" -> passthrough("pack-verify", args)
        "recall_modules" -> passthrough("module-recall", args)
        "replace_step" -> passthrough("plan-replace", args)
        "compile_recipe" -> passthrough("recipe-compile", args)
        "resume_job" -> passthrough("assemble-resume", args)
        "plan_series" -> passthrough("series-plan", args)
        else -> AgentToolResult.fail(
            "NF-AG-011",
            "工具 ${tool.id} 还没接入宿主（P5 接本地 store/AI）",
            "先跳过该步，或等 P5 接入后再执行"
        )
    }

    private fun readDraft(args: JsonObject): AgentToolResult {
        val id = safeDraftId(args["draft_id"]?.jsonPrimitive?.contentOrNull)
            ?: return AgentToolResult.fail("NF-E-003", "read_draft 缺 draft_id 或 id 非法", "传名称字符组成的 draft_id")
        val draft = drafts.load(id)
            ?: return AgentToolResult.fail("NF-E-004", "草稿不存在：$id", "先 list_drafts 选一个有效 id")
        return AgentToolResult.ok(draft)
    }

    /** 草稿 id 只允许名称字符：挡住 `..`/分隔符/绝对路径（核心 op 会拒绝，但宿主先挡更便宜）。 */
    private fun safeDraftId(raw: String?): String? {
        val id = raw?.trim().orEmpty()
        if (id.isEmpty() || id.length > 96) return null
        if (!id.matches(Regex("[A-Za-z0-9._-]+"))) return null
        if (id == "." || id == "..") return null
        return id
    }

    private fun listDrafts(): AgentToolResult {
        val dir = File(drafts.root, "drafts")
        val ids = (dir.listFiles { f -> f.isDirectory } ?: emptyArray())
            .map { it.name }
            .sorted()
        return AgentToolResult.ok(buildJsonObject {
            put("schema", "nf-agent-drafts/1")
            put("drafts", buildJsonArray { ids.forEach { add(JsonPrimitive(it)) } })
        })
    }

    private suspend fun createDraft(args: JsonObject): AgentToolResult {
        val title = args["title"]?.jsonPrimitive?.contentOrNull ?: "Agent 草稿"
        val text = args["text"]?.jsonPrimitive?.contentOrNull
            ?: return AgentToolResult.fail("NF-E-003", "create_draft 缺 text", "传 title/text")
        val created = runCatching { drafts.create(title, text) }.getOrElse {
            return AgentToolResult.fail("NF-E-002", it.message ?: "创建草稿失败", "检查核心是否可用")
        }
        val id = created["id"]?.jsonPrimitive?.contentOrNull
        return AgentToolResult.ok(created, artifacts = listOfNotNull(id?.let { "draft:$it" }))
    }

    private suspend fun editBlock(args: JsonObject): AgentToolResult = withDraft(args) { draft ->
        val draftId = args["draft_id"]!!.jsonPrimitive.contentOrNull.orEmpty()
        val op = args["op"]?.jsonPrimitive?.contentOrNull
            ?: return@withDraft AgentToolResult.fail("NF-E-003", "edit_block 缺 op", "传 op=insert/update/delete/move")
        val updated = runCatching {
            drafts.blockOp(
                draft,
                op,
                args["block"] as? JsonObject,
                args["block_id"]?.jsonPrimitive?.contentOrNull,
                args["index"]?.jsonPrimitive?.contentOrNull?.toIntOrNull()
            )
        }.getOrElse { return@withDraft AgentToolResult.fail("NF-E-002", it.message ?: "改块失败", "检查 block/block_id/index") }
        drafts.save(updated)
        AgentToolResult.ok(updated, artifacts = listOf("draft:$draftId"))
    }

    private suspend fun applySuggestion(args: JsonObject): AgentToolResult = withDraft(args) { draft ->
        val draftId = args["draft_id"]!!.jsonPrimitive.contentOrNull.orEmpty()
        val suggestion = args["suggestion"] as? JsonObject
            ?: return@withDraft AgentToolResult.fail("NF-E-003", "apply_suggestion 缺 suggestion", "传 nf-suggestion/1")
        val updated = runCatching { drafts.applySuggestion(draft, suggestion) }
            .getOrElse { return@withDraft AgentToolResult.fail("NF-E-002", it.message ?: "应用建议失败", "检查建议与草稿是否一致") }
        drafts.save(updated)
        AgentToolResult.ok(updated, artifacts = listOf("draft:$draftId"))
    }

    private suspend fun applyOutline(args: JsonObject): AgentToolResult = withDraft(args) { draft ->
        val draftId = args["draft_id"]!!.jsonPrimitive.contentOrNull.orEmpty()
        val outline = args["outline"] as? JsonArray
            ?: return@withDraft AgentToolResult.fail("NF-E-003", "apply_outline 缺 outline", "传 outline[]")
        val reorder = args["reorder"]?.jsonPrimitive?.contentOrNull?.toBooleanStrictOrNull() ?: true
        val updated = runCatching { drafts.applyOutline(draft, outline, reorder) }
            .getOrElse { return@withDraft AgentToolResult.fail("NF-E-002", it.message ?: "应用大纲失败", "检查 outline") }
        drafts.save(updated)
        AgentToolResult.ok(updated, artifacts = listOf("draft:$draftId"))
    }

    private suspend fun diffDrafts(args: JsonObject): AgentToolResult {
        val fromId = args["from"]?.jsonPrimitive?.contentOrNull ?: args["from_draft_id"]?.jsonPrimitive?.contentOrNull
        val toId = args["to"]?.jsonPrimitive?.contentOrNull ?: args["to_draft_id"]?.jsonPrimitive?.contentOrNull
        if (fromId == null || toId == null) {
            return AgentToolResult.fail("NF-E-003", "diff 缺 from/to 草稿 id", "传 from/to")
        }
        val from = drafts.load(fromId) ?: return AgentToolResult.fail("NF-E-004", "草稿不存在：$fromId", "检查 from")
        val to = drafts.load(toId) ?: return AgentToolResult.fail("NF-E-004", "草稿不存在：$toId", "检查 to")
        return coreCall("draft-diff", buildJsonObject { put("from", from); put("to", to) })
    }

    private suspend fun validateDraft(args: JsonObject): AgentToolResult = withDraft(args) { draft ->
        val spec = coreCall("draft-to-spec", buildJsonObject { put("draft", draft) })
        if (!spec.ok) return@withDraft spec
        coreCall("spec-validate", buildJsonObject { put("spec", spec.result ?: JsonObject(emptyMap())) })
    }

    private suspend fun quality(args: JsonObject): AgentToolResult = withDraft(args) { draft ->
        coreCall("quality-lite", buildJsonObject { put("draft", draft) })
    }

    private suspend fun assembleDraft(args: JsonObject): AgentToolResult = withDraft(args) { draft ->
        val inputs = (args["inputs"] as? JsonObject)?.mapValues { it.value.jsonPrimitive.contentOrNull.orEmpty() }
        val result = runCatching { drafts.assemble(draft, inputs) }
            .getOrElse { return@withDraft AgentToolResult.fail("NF-E-002", it.message ?: "装配失败", "检查 spec/inputs") }
        AgentToolResult.ok(result, artifacts = listOf("assembly:${draft["id"]?.jsonPrimitive?.contentOrNull.orEmpty()}"))
    }

    private suspend fun exportDraft(args: JsonObject): AgentToolResult = withDraft(args) { draft ->
        val preset = args["preset"]?.jsonPrimitive?.contentOrNull ?: "longform"
        val result = runCatching { drafts.exportPreset(draft, preset, exportDir) }
            .getOrElse { return@withDraft AgentToolResult.fail("NF-E-002", it.message ?: "导出失败", "检查 preset/out_dir") }
        val files = (result["files"] as? JsonArray).orEmpty().mapNotNull { it.jsonPrimitive.contentOrNull }
        AgentToolResult.ok(result, artifacts = files.map { "file:$it" })
    }

    private suspend fun passthrough(op: String, args: JsonObject): AgentToolResult = coreCall(op, args)

    private suspend fun withDraft(
        args: JsonObject,
        block: suspend (JsonObject) -> AgentToolResult
    ): AgentToolResult {
        val id = safeDraftId(args["draft_id"]?.jsonPrimitive?.contentOrNull)
            ?: return AgentToolResult.fail("NF-E-003", "工具缺 draft_id 或 id 非法", "传名称字符组成的 draft_id")
        val draft = drafts.load(id)
            ?: return AgentToolResult.fail("NF-E-004", "草稿不存在：$id", "先 list_drafts 选一个有效 id")
        return block(draft)
    }

    private suspend fun coreCall(op: String, payload: JsonObject): AgentToolResult {
        val response: CoreResponse = bridge.call(op, payload)
        if (response.ok) {
            val result = response.resultObject()
            return AgentToolResult.ok(result)
        }
        val error = response.error
        return AgentToolResult.fail(
            error?.code ?: "NF-E-002",
            (error?.message ?: "核心调用失败") + (error?.fix?.let { "（fix: $it）" } ?: ""),
            error?.fix ?: "检查核心与参数",
            retryable = false
        )
    }
}
