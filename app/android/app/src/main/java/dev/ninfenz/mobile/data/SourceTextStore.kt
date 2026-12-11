package dev.ninfenz.mobile.data

import java.io.File
import java.security.MessageDigest
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put

/**
 * A2 V2：素材原文存档（段落级溯源的原料）。
 *
 * 起稿/导入时把素材原文按 sha256 存一份 `source-texts/<digest>.json`，用于回答
 * 「这一段来自哪份素材」。上限 [MAX] 份，按写入时间淘汰最旧；不参与摘要/装配。
 */
class SourceTextStore(private val filesDir: File, private val now: () -> Long = System::currentTimeMillis) {
    data class Source(val digest: String, val name: String, val text: String, val at: Long)

    companion object {
        const val MAX = 100
        const val SCHEMA = "nf-source-text/1"
    }

    fun digestOf(text: String): String = MessageDigest.getInstance("SHA-256")
        .digest(text.toByteArray(Charsets.UTF_8))
        .joinToString("") { "%02x".format(it) }

    private fun dir(): File = File(filesDir, "source-texts").apply { mkdirs() }

    private fun fileOf(digest: String): File = File(dir(), digest + ".json")

    fun save(name: String, text: String): Source? {
        if (text.isBlank()) return null
        val digest = digestOf(text)
        val source = Source(digest, name.trim(), text, now())
        AtomicFiles.writeText(
            fileOf(digest),
            buildJsonObject {
                put("schema", SCHEMA)
                put("digest", source.digest)
                put("name", source.name)
                put("text", source.text)
                put("at", source.at)
            }.toString()
        )
        prune()
        return source
    }

    fun load(digest: String): Source? {
        val f = fileOf(digest)
        if (!f.isFile) return null
        return runCatching {
            val root = Json.parseToJsonElement(f.readText(Charsets.UTF_8)).jsonObject
            if (root["schema"]?.jsonPrimitive?.contentOrNull != SCHEMA) return null
            Source(
                digest = root["digest"]?.jsonPrimitive?.contentOrNull ?: return null,
                name = root["name"]?.jsonPrimitive?.contentOrNull.orEmpty(),
                text = root["text"]?.jsonPrimitive?.contentOrNull.orEmpty(),
                at = root["at"]?.jsonPrimitive?.contentOrNull?.toLongOrNull() ?: 0L,
            )
        }.getOrNull()
    }

    fun all(): List<Source> = dir().listFiles { f -> f.isFile && f.name.endsWith(".json") }
        ?.sortedBy { it.name }
        ?.mapNotNull { f -> load(f.nameWithoutExtension) }
        ?.sortedByDescending { it.at }
        .orEmpty()

    private fun prune() {
        val files = dir().listFiles { f -> f.isFile && f.name.endsWith(".json") }
            ?.sortedBy { it.lastModified() }
            ?: return
        if (files.size <= MAX) return
        files.take(files.size - MAX).forEach { it.delete() }
    }
}
