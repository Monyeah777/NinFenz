package dev.ninfenz.mobile.data

import dev.ninfenz.mobile.core.Core
import dev.ninfenz.mobile.core.CoreBridge
import dev.ninfenz.mobile.core.CoreResponse
import java.io.File
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonArray
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put

/** 草稿落盘 + core 调用（正文投影；结构仍由 spec 承载，ADR-APP-012）。 */
class DraftStore(
    val root: File,
    private val bridge: CoreBridge = Core.bridge
) {
    fun draftFile(draftId: String): File = File(File(root, "drafts"), draftId).resolve("draft.json")

    fun load(draftId: String): JsonObject? {
        val f = draftFile(draftId)
        if (!f.isFile) return null
        return runCatching { Json.parseToJsonElement(f.readText(Charsets.UTF_8)).jsonObject }.getOrNull()
    }

    /** 按 core 规则重算 digest（去掉 digest 字段后走 canonical）；失败返回 null。 */
    suspend fun recomputeDigest(draft: JsonObject): String? {
        val without = JsonObject(draft.toMutableMap().apply { remove("digest") })
        val response = bridge.call("canonical", buildJsonObject { put("value", without) })
        if (!response.ok) return null
        return response.resultObject()?.get("digest")?.jsonPrimitive?.contentOrNull
    }

    fun save(draft: JsonObject): File {
        val id = draft["id"]?.jsonPrimitive?.contentOrNull ?: error("草稿缺 id")
        val file = draftFile(id)
        AtomicFiles.writeText(file, draft.toString())
        val projectId = draft["project_id"]?.jsonPrimitive?.contentOrNull
        if (!projectId.isNullOrBlank()) {
            DraftIndex(root).put(
                projectId,
                DraftIndex.Entry(
                    draftId = id,
                    digest = draft["digest"]?.jsonPrimitive?.contentOrNull.orEmpty(),
                    path = file.relativeTo(root).path.replace('\\', '/')
                )
            )
        }
        return file
    }

    /** 直接按 draft-create 请求负载建稿（投影/迁移用）；落盘与索引同 [create]。 */
    suspend fun createFromPayload(payload: JsonObject): JsonObject {
        val result = call("draft-create", payload)
        save(result)
        return result
    }

    suspend fun create(title: String, text: String, projectId: String? = null): JsonObject {
        val payload = buildJsonObject {
            put("title", title)
            put("text", text)
            if (projectId != null) put("project_id", projectId)
        }
        val result = call("draft-create", payload)
        save(result)
        return result
    }

    /** 从显式块集新建草稿（变体另存 / 模板建草稿用）。 */
    suspend fun createFromBlocks(title: String, blocks: JsonArray, projectId: String? = null): JsonObject {
        val result = call(
            "draft-create",
            buildJsonObject {
                put("title", title)
                put("blocks", blocks)
                if (projectId != null) put("project_id", projectId)
            }
        )
        save(result)
        return result
    }

    suspend fun blockOp(
        draft: JsonObject,
        op: String,
        block: JsonObject? = null,
        blockId: String? = null,
        index: Int? = null
    ): JsonObject {
        val payload = buildJsonObject {
            put("draft", draft)
            put("op", op)
            if (block != null) put("block", block)
            if (blockId != null) put("block_id", blockId)
            if (index != null) put("index", index)
        }
        val result = call("draft-block-op", payload)
        save(result)
        return result
    }

    suspend fun assemble(draft: JsonObject, inputs: Map<String, String>? = null): JsonObject =
        call(
            "quick-assemble",
            buildJsonObject {
                put("draft", draft)
                if (!inputs.isNullOrEmpty()) {
                    put("inputs", buildJsonObject { inputs.forEach { (k, v) -> put(k, v) } })
                }
            }
        )

    /** 规则型大纲建议（不联网、不调模型）。 */
    suspend fun suggestOutline(draft: JsonObject, maxSections: Int = 8): JsonObject =
        call(
            "outline-suggest",
            buildJsonObject {
                put("draft", draft)
                put("max_sections", maxSections)
            }
        )

    /** 应用大纲：写入 outline 并按大纲重排块，返回新 digest 的草稿并落盘。 */
    suspend fun applyOutline(draft: JsonObject, outline: kotlinx.serialization.json.JsonArray, reorder: Boolean = true): JsonObject {
        val result = call(
            "outline-apply",
            buildJsonObject {
                put("draft", draft)
                put("outline", outline)
                put("reorder", reorder)
            }
        )
        save(result)
        return result
    }

    suspend fun qualityLite(draft: JsonObject, style: JsonObject? = null): JsonObject =
        call(
            "quality-lite",
            buildJsonObject {
                put("draft", draft)
                if (style != null) put("style", style)
            }
        )

    suspend fun variantBuild(draft: JsonObject, forms: List<String>): JsonObject =
        call(
            "variant-build",
            buildJsonObject {
                put("draft", draft)
                put("forms", buildJsonArray { forms.forEach { add(JsonPrimitive(it)) } })
            }
        )

    suspend fun readerModel(draft: JsonObject): JsonObject =
        call("reader-render", buildJsonObject { put("draft", draft) })

    /** 导出 Markdown 到指定目录（core export 负责命名与 manifest）。 */
    suspend fun exportMarkdown(markdown: String, title: String, outDir: File): JsonObject {
        outDir.mkdirs()
        return call(
            "export",
            buildJsonObject {
                put("markdown", markdown)
                put("title", title)
                put("format", "md")
                put("out_dir", outDir.absolutePath)
            }
        )
    }

    /** B5：用已编译的 plan/spec 装配（配方/图编译产物），不走草稿投影。 */
    suspend fun assembleWith(plan: JsonObject, spec: JsonObject, inputs: Map<String, String>): JsonObject =
        call(
            "assemble",
            buildJsonObject {
                put("plan", plan)
                put("spec", spec)
                put("inputs", buildJsonObject { inputs.forEach { (k, v) -> put(k, v) } })
            }
        )

    /** 交付预设：草稿 → 多格式包 + manifest（核心产 md/docx/json/zip）。 */
    suspend fun exportPreset(draft: JsonObject, preset: String, outDir: File): JsonObject {
        outDir.mkdirs()
        return call(
            "export-preset",
            buildJsonObject {
                put("draft", draft)
                put("preset", preset)
                put("out_dir", outDir.absolutePath)
            }
        )
    }

    /** 应用 nf-suggestion/1：唯一把建议写进草稿的路径（确定性 patch）。 */
    suspend fun applySuggestion(draft: JsonObject, suggestion: JsonObject): JsonObject {
        val result = call(
            "suggestion-apply",
            buildJsonObject {
                put("draft", draft)
                put("suggestion", suggestion)
            }
        )
        save(result)
        return result
    }

    suspend fun assembleBlock(
        plan: JsonObject,
        spec: JsonObject,
        inputs: Map<String, String>,
        baseMarkdown: String,
        blockId: String
    ): JsonObject = call(
        "assemble",
        buildJsonObject {
            put("plan", plan)
            put("spec", spec)
            put("inputs", buildJsonObject { inputs.forEach { (k, v) -> put(k, v) } })
            put("base_markdown", baseMarkdown)
            put("block", blockId)
        }
    )

    suspend fun draftToSpec(draft: JsonObject): JsonObject =
        call("draft-to-spec", buildJsonObject { put("draft", draft) })

    /** 块级 diff（core draft-diff；不落盘）。 */
    suspend fun diff(from: JsonObject, to: JsonObject): JsonObject =
        call("draft-diff", buildJsonObject { put("from", from); put("to", to) })

    /** 三路块级合并（core draft-merge；不落盘，冲突显式返回）。 */
    suspend fun merge(base: JsonObject, ours: JsonObject, theirs: JsonObject): JsonObject =
        call(
            "draft-merge",
            buildJsonObject {
                put("base", base)
                put("ours", ours)
                put("theirs", theirs)
            }
        )

    private suspend fun call(op: String, payload: JsonObject): JsonObject {
        val response: CoreResponse = bridge.call(op, payload)
        val error = response.error
        if (!response.ok || error != null) {
            throw IllegalStateException("${error?.code ?: "NF-E-002"}: ${error?.message ?: "核心调用失败"}")
        }
        return response.resultObject() ?: error("核心响应缺 result object")
    }
}
