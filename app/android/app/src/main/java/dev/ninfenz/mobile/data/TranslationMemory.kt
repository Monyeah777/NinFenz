package dev.ninfenz.mobile.data

import java.io.File
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put

/**
 * A10 V1：本机翻译记忆（TM）。
 *
 * 只存「确认采纳过」的句对（source → target + 目标语言），按规范化文本精确命中；
 * 不联网、不做模糊匹配（避免把近似句子当确定翻译）。上限 [MAX] 条，超出淘汰最旧。
 */
class TranslationMemory(
    private val filesDir: File,
    private val now: () -> Long = System::currentTimeMillis,
) {
    data class Entry(val source: String, val target: String, val lang: String, val at: Long)

    companion object {
        const val MAX = 500
        const val SCHEMA = "nf-translation-memory/1"
        const val MIN_CHARS = 2
    }

    private fun file(): File = File(filesDir, "translation-memory.json")

    fun load(): List<Entry> {
        val f = file()
        if (!f.isFile) return emptyList()
        return runCatching {
            val root = Json.parseToJsonElement(f.readText(Charsets.UTF_8)).jsonObject
            if (root["schema"]?.jsonPrimitive?.contentOrNull != SCHEMA) return emptyList()
            (root["entries"] as? JsonArray).orEmpty().mapNotNull { element ->
                val obj = element as? JsonObject ?: return@mapNotNull null
                Entry(
                    source = obj["source"]?.jsonPrimitive?.contentOrNull ?: return@mapNotNull null,
                    target = obj["target"]?.jsonPrimitive?.contentOrNull ?: return@mapNotNull null,
                    lang = obj["lang"]?.jsonPrimitive?.contentOrNull.orEmpty(),
                    at = obj["at"]?.jsonPrimitive?.contentOrNull?.toLongOrNull() ?: 0L,
                )
            }
        }.getOrDefault(emptyList())
    }

    /** 精确命中（规范化后相同、同目标语言）；没有返回 null，不猜。 */
    fun lookup(source: String, lang: String): String? {
        val key = normalize(source)
        if (key.length < MIN_CHARS || lang.isBlank()) return null
        return load().firstOrNull { it.lang == lang && normalize(it.source) == key }?.target
    }

    /** 记一条；同 source+lang 已有则覆盖（时间更新），不做多义歧义合并。 */
    fun remember(source: String, target: String, lang: String): Entry? {
        val src = source.trim()
        val dst = target.trim()
        if (normalize(src).length < MIN_CHARS || dst.isEmpty() || lang.isBlank()) return null
        val entry = Entry(src.take(500), dst.take(2000), lang, now())
        val rest = load().filterNot { it.lang == lang && normalize(it.source) == normalize(src) }
        val next = (listOf(entry) + rest).take(MAX)
        save(next)
        return entry
    }

    fun clear() {
        val f = file()
        if (f.isFile) f.delete()
    }

    private fun save(entries: List<Entry>) {
        val root = buildJsonObject {
            put("schema", SCHEMA)
            put("entries", buildJsonArrayOf(entries))
        }
        AtomicFiles.writeText(file(), root.toString())
    }

    private fun buildJsonArrayOf(entries: List<Entry>): JsonArray =
        JsonArray(entries.map { entry ->
            buildJsonObject {
                put("source", entry.source)
                put("target", entry.target)
                put("lang", entry.lang)
                put("at", entry.at)
            }
        })

    private fun normalize(text: String): String = text.trim().replace(Regex("""\s+"""), " ")
}
