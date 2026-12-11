package dev.ninfenz.mobile.data

import java.io.File
import java.security.MessageDigest
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonArray
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put

/**
 * A1 V1 剪贴板历史：记住最近粘过的几段文本，随时可以再取。
 *
 * 只存本机、只存去重后的最近 [MAX] 条；超过 [MAX_CHARS] 的长文不记（避免把整本书塞进历史）。
 * 坏文件当空历史（fail-closed，不影响主流程）；写入走 [AtomicFiles]。
 */
class ClipboardHistoryStore(
    private val filesDir: File,
    private val now: () -> Long = System::currentTimeMillis,
) {
    data class Entry(val text: String, val digest: String, val at: Long)

    companion object {
        const val MAX = 10
        const val MAX_CHARS = 20_000
        /** A1 隐私：剪贴板历史只保留最近 30 天。 */
        const val TTL_MS = 30L * 24 * 60 * 60 * 1000
        private val SECRET_PATTERNS = listOf(
            Regex("""(?i)(api[_-]?key|secret|password|passwd|authorization)\s*[:=]"""),
            Regex("""\bsk-[A-Za-z0-9]{16,}"""),
            Regex("""\bghp_[A-Za-z0-9]{20,}"""),
            Regex("""\bAKIA[0-9A-Z]{16}\b"""),
            Regex("""-----BEGIN (RSA |EC |OPENSSH )?PRIVATE KEY-----"""),
        )

        /** 明显像密钥/口令的内容不进历史；宁可少记一条，也不把凭据留在剪贴板历史里。 */
        fun isSensitive(text: String): Boolean = SECRET_PATTERNS.any { it.containsMatchIn(text) }
    }

    private fun file(): File = File(filesDir, "clipboard-history.json")

    fun load(): List<Entry> {
        val f = file()
        if (!f.isFile) return emptyList()
        return runCatching {
            val root = Json.parseToJsonElement(f.readText(Charsets.UTF_8)).jsonObject
            (root["entries"] as? JsonArray).orEmpty().mapNotNull { element ->
                val obj = element as? JsonObject ?: return@mapNotNull null
                val text = obj["text"]?.jsonPrimitive?.contentOrNull ?: return@mapNotNull null
                if (text.isBlank()) return@mapNotNull null
                Entry(
                    text = text,
                    digest = obj["digest"]?.jsonPrimitive?.contentOrNull ?: digestOf(text),
                    at = obj["at"]?.jsonPrimitive?.contentOrNull?.toLongOrNull() ?: 0L,
                )
            }
        }.getOrDefault(emptyList())
            .filter { now() - it.at <= TTL_MS }
            .sortedByDescending { it.at }
            .take(MAX)
    }

    /** 记一条；空白/超长不记。同一内容再粘一次只更新时间并提到最前。 */
    fun record(raw: String): List<Entry> {
        val text = raw.trim()
        if (text.isEmpty() || text.length > MAX_CHARS || isSensitive(text)) return load()
        val digest = digestOf(text)
        val rest = load().filterNot { it.digest == digest }
        val next = (listOf(Entry(text, digest, now())) + rest).take(MAX)
        save(next)
        return next
    }

    fun clear(): List<Entry> {
        val f = file()
        if (f.isFile) f.delete()
        return emptyList()
    }

    private fun save(entries: List<Entry>) {
        val root = buildJsonObject {
            put("schema", "nf-clipboard-history/1")
            put("entries", buildJsonArray {
                entries.forEach { e ->
                    add(buildJsonObject {
                        put("text", e.text)
                        put("digest", e.digest)
                        put("at", e.at)
                    })
                }
            })
        }
        AtomicFiles.writeText(file(), Json.encodeToString(JsonObject.serializer(), root))
    }

    private fun digestOf(text: String): String {
        val normalized = text.trim().replace("\r\n", "\n")
        return MessageDigest.getInstance("SHA-256")
            .digest(normalized.toByteArray(Charsets.UTF_8))
            .joinToString("") { "%02x".format(it) }
    }
}
