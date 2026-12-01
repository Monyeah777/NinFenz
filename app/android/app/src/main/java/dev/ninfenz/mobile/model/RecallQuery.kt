package dev.ninfenz.mobile.model

import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive

/**
 * 召回请求里的「需求文本」怎么拼（纯函数，可单测）。
 *
 * 为什么不是只用项目标题：`module-recall` 的上下文信号是词命中，只给标题时几乎每个模块
 * 都 0 命中、排序退化成按 id。把规范里的章节标题与槽位名带上，命中才有意义——但也不能
 * 无限拼：请求越大越难复现，这里硬性截断到 400 字（超出部分对排序没帮助，只会让理由变糊）。
 */
object RecallQuery {
    const val MAX_CHARS = 400

    fun needText(projectTitle: String, spec: JsonObject?): String {
        val parts = mutableListOf<String>()
        val title = projectTitle.trim()
        if (title.isNotEmpty()) parts.add(title)

        spec?.get("title")?.let { t ->
            (t as? JsonPrimitive)?.takeIf { it.isString }?.content?.trim()
                ?.takeIf { it.isNotEmpty() && it != title }?.let { parts.add(it) }
        }
        spec?.get("sections")?.let { s ->
            sectionTitles(s).take(8).forEach { parts.add(it) }
        }
        spec?.get("slots")?.let { s ->
            slotNames(s).take(12).forEach { parts.add(it) }
        }
        val joined = parts.joinToString(" ").replace(Regex("\\s+"), " ").trim()
        return if (joined.length <= MAX_CHARS) joined else joined.substring(0, MAX_CHARS).trimEnd()
    }

    private fun sectionTitles(raw: Any?): List<String> {
        val arr = raw as? JsonArray ?: return emptyList()
        return arr.mapNotNull { el ->
            val o = el as? JsonObject ?: return@mapNotNull null
            (o["title"] as? JsonPrimitive)?.takeIf { it.isString }?.content?.trim()
                ?.takeIf { it.isNotEmpty() }
        }
    }

    private fun slotNames(raw: Any?): List<String> {
        val arr = raw as? JsonArray ?: return emptyList()
        return arr.mapNotNull { el ->
            val o = el as? JsonObject ?: return@mapNotNull null
            (o["name"] as? JsonPrimitive)?.takeIf { it.isString }?.content?.trim()
                ?.takeIf { it.isNotEmpty() }
        }
    }
}
