package dev.ninfenz.studio.production

import dev.ninfenz.studio.core.Core
import dev.ninfenz.studio.core.CoreBridge
import dev.ninfenz.studio.core.CoreResponse
import dev.ninfenz.studio.core.J
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import java.io.File

/**
 * Windows/macOS 生产链的最小服务：导入 → 草稿 → 快速装配 → 导出。
 *
 * 只做核心 op 编排与文件路径；不复制核心逻辑、不在 UI 里解析业务。
 * 后续 P2 会把项目写回/批量/模板接进来。
 */
class ProductionService(private val bridge: CoreBridge = Core.bridge) {

    suspend fun importFile(file: File): CoreResponse =
        bridge.call("import", buildJsonObject {
            put("file", file.absolutePath)
            put("source", buildJsonObject {
                put("kind", "file")
                put("name", file.name)
            })
        })

    suspend fun build(title: String, text: String): CoreResponse {
        if (text.isBlank()) {
            return CoreResponse.failure("NF-E-003", "正文为空", "先导入或输入正文", 2)
        }
        val draft = bridge.call("draft-create", buildJsonObject {
            put("title", title.ifBlank { "未命名" })
            put("text", text)
        })
        if (!draft.ok) return draft
        val draftObject = draft.resultObject()
            ?: return CoreResponse.failure("NF-E-002", "draft-create 未返回对象", "检查核心 ABI", 4)
        return bridge.call("quick-assemble", buildJsonObject { put("draft", draftObject) })
    }

    suspend fun export(
        title: String,
        markdown: String,
        outDir: File,
        format: String = "md"
    ): CoreResponse {
        if (format !in setOf("md", "docx", "zip", "json")) {
            return CoreResponse.failure("NF-E-003", "不支持的导出格式: $format", "用 md/docx/zip/json", 2)
        }
        return bridge.call("export", buildJsonObject {
            put("format", format)
            put("out_dir", outDir.absolutePath)
            put("markdown", markdown)
            put("title", title.ifBlank { "NF Export" })
        })
    }

    suspend fun seriesPlan(title: String, labels: List<String>, outputPreset: String): CoreResponse =
        bridge.call("series-plan", buildJsonObject {
            put("title", title)
            put("inputs", kotlinx.serialization.json.JsonArray(labels.map { label ->
                buildJsonObject { put("label", label) }
            }))
            put("output_preset", outputPreset)
        })

    fun markdownOf(response: CoreResponse): String {
        val result = response.resultObject() ?: return ""
        return J.optString(result, "markdown") ?: ""
    }

    fun specOf(response: CoreResponse): JsonObject? = response.resultObject()?.get("spec") as? JsonObject

    fun planOf(response: CoreResponse): JsonObject? = response.resultObject()?.get("plan") as? JsonObject

    fun errorText(response: CoreResponse): String {
        val error = response.error ?: return "核心返回失败（exit=${response.exit}）"
        return "${error.code}: ${error.message}"
    }
}
