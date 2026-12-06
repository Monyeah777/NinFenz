package dev.ninfenz.mobile.data

import dev.ninfenz.mobile.model.MarkdownBlocks
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put

/**
 * 6.1 Block SDK 的 Android 消费面：把草稿里的自定义块按已安装 spec 的 md 模板
 * 展开成内置块。只在插入/导出前展开，不把自定义类型写进 core（core schema 仍是
 * 内置类型白名单）；未知自定义类型保持原样，交给后续导出校验 fail-closed。
 */
object MetaBlockExpander {
    val BUILTIN_TYPES = setOf(
        "heading", "paragraph", "list", "quote", "code",
        "table", "image", "math", "diagram", "divider", "footnote"
    )

    private val placeholder = Regex("\\{\\{\\s*([a-z][a-z0-9_]*)\\s*\\}\\}")

    /** 编辑器插入路径：把一份 spec 实例展开成内置块（不依赖整份草稿）。 */
    fun blocksFor(spec: JsonObject, values: Map<String, String>): List<JsonObject> {
        val template = ((spec["exports"] as? JsonObject)?.get("md") as? JsonPrimitive)?.content
            ?: "{{text}}"
        val rendered = placeholder.replace(template) { match -> values[match.groupValues[1]] ?: "" }
        return MarkdownBlocks.parse(rendered).mapIndexed { index, part ->
            toBlock(part.kind, part.text, index + 1)
        }
    }

    /** 在指定位置插入一组内置块；保持原块不变，id 由展开器生成。 */
    fun insert(blocks: List<JsonObject>, spec: JsonObject, values: Map<String, String>, at: Int): List<JsonObject> {
        val out = blocks.toMutableList()
        out.addAll(at.coerceIn(0, out.size), blocksFor(spec, values))
        return out
    }

    fun expand(draft: JsonObject, registry: MetaRegistry): JsonObject {
        val specs = registry.objects("block")
        val byType = specs.mapNotNull { spec -> spec.spec.text("type")?.let { it to spec } }.toMap()
        val byId = specs.associateBy { it.id }
        val blocks = (draft["blocks"] as? JsonArray) ?: return draft
        var counter = 0
        val out = mutableListOf<JsonElement>()
        for (element in blocks) {
            val block = element as? JsonObject
            val spec = block?.let { byType[it.text("type")] ?: byId[it.text("spec_id") ?: ""] }
            if (block == null || spec == null || block.text("type") in BUILTIN_TYPES) {
                out.add(element)
                continue
            }
            val values = valuesOf(block, spec.spec)
            val template = ((spec.spec["exports"] as? JsonObject)?.get("md") as? JsonPrimitive)?.content
                ?: "{{text}}"
            val rendered = placeholder.replace(template) { match ->
                values[match.groupValues[1]] ?: ""
            }
            for (part in MarkdownBlocks.parse(rendered)) {
                counter += 1
                out.add(toBlock(part.kind, part.text, counter))
            }
        }
        return JsonObject(draft.toMutableMap().apply {
            put("blocks", JsonArray(out))
        })
    }

    private fun valuesOf(block: JsonObject, spec: JsonObject): Map<String, String> {
        val values = mutableMapOf<String, String>()
        values["text"] = block.text("text") ?: ""
        block.text("title")?.let { values["title"] = it }
        (block["data"] as? JsonObject)?.forEach { (key, value) ->
            if (value is JsonPrimitive && value.isString) values[key] = value.content
        }
        (spec["fields"] as? JsonArray)?.forEach { field ->
            val name = field.jsonObject.text("name") ?: return@forEach
            (block[name] as? JsonPrimitive)?.takeIf { it.isString }?.let { values[name] = it.content }
        }
        return values
    }

    private fun toBlock(kind: String, text: String, index: Int): JsonObject {
        val type = when (kind) {
            "heading" -> "heading"
            "table" -> "table"
            "code" -> "code"
            "list" -> "list"
            "quote" -> "quote"
            else -> "paragraph"
        }
        return buildJsonObject {
            put("id", "b_x%02d".format(index))
            put("type", type)
            put("text", text)
            if (type == "heading") {
                val level = text.takeWhile { it == '#' }.count().coerceIn(1, 6)
                put("level", level)
            }
        }
    }

    private fun JsonObject.text(key: String): String? =
        (this[key] as? JsonPrimitive)?.takeIf { it.isString }?.content
}
