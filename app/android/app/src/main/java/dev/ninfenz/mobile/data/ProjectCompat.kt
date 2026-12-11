package dev.ninfenz.mobile.data

import dev.ninfenz.mobile.model.Project
import dev.ninfenz.mobile.model.ProjectModel
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive

/**
 * D4 项目兼容读取：仓库没有历史 v0 导出件可考，这里只做**防御性**归一化再交给 ProjectModel：
 * - 去 BOM；
 * - schema 缺失或 `nf-project/0` → 视为当前格式；
 * - 旧 `refs.pack` 别名 → `refs.base_pack`；
 * - 缺 `history` → 补空数组。
 * 任何无法归一化的输入返回可展示错误，不静默改数据。
 */
object ProjectCompat {
    data class Opened(val project: Project, val notes: List<String>)

    fun open(text: String): Pair<Opened?, String?> {
        val cleaned = text.removePrefix("\uFEFF").trim()
        if (cleaned.isEmpty()) return Pair(null, "项目文件为空")
        val parsed = runCatching { Json.parseToJsonElement(cleaned).jsonObject }
            .getOrElse { return Pair(null, "项目不是合法 JSON：" + it.message) }
        val fields = parsed.toMutableMap()
        val notes = mutableListOf<String>()

        val schema = (fields["schema"] as? JsonPrimitive)?.contentOrNull
        if (schema.isNullOrBlank()) {
            fields["schema"] = JsonPrimitive("nf-project/1")
            notes += "补 schema"
        } else if (schema == "nf-project/0") {
            fields["schema"] = JsonPrimitive("nf-project/1")
            notes += "nf-project/0 → 1"
        }

        val refs = (fields["refs"] as? JsonObject)?.toMutableMap()
        if (refs != null) {
            if ("base_pack" !in refs && refs["pack"] is JsonObject) {
                refs["base_pack"] = refs["pack"]!!
                refs.remove("pack")
                notes += "refs.pack → refs.base_pack"
            }
            // v1 schema 里 protocol 是可选的，但 ProjectModel 读到空 child 会报错；旧件常缺，补空对象。
            if ("protocol" !in refs) {
                refs["protocol"] = JsonObject(emptyMap())
                notes += "补 refs.protocol"
            }
            fields["refs"] = JsonObject(refs)
        }
        if (fields["history"] !is JsonArray) {
            fields["history"] = JsonArray(emptyList())
            notes += "补 history"
        }
        return try {
            Pair(Opened(ProjectModel.parse(JsonObject(fields)), notes), null)
        } catch (t: Throwable) {
            Pair(null, "项目解析失败：" + (t.message ?: t.javaClass.simpleName))
        }
    }
}
