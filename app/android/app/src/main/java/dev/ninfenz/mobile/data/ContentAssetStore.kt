package dev.ninfenz.mobile.data

import java.io.File
import java.security.MessageDigest
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.buildJsonArray
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.long
import kotlinx.serialization.json.put

/**
 * 内容资产库：产物交付后沉淀的片段/金句/结构（飞轮的第一格）。
 * 本机 JSON、离线、无账号；同文去重（id = sha256 前 12 位），幂等保存。
 */
class ContentAssetStore(private val filesDir: File) {

    data class ContentAsset(
        val id: String,
        val kind: String,
        val text: String,
        val tags: List<String>,
        val sourceProject: String,
        val createdAt: Long
    )

    data class Stats(val total: Int, val byKind: Map<String, Int>, val thisWeek: Int)

    private fun dir(): File = File(filesDir, "content-assets").apply { mkdirs() }

    private fun fileOf(id: String): File = File(dir(), id.replace(Regex("[^A-Za-z0-9._-]"), "_") + ".json")

    fun list(): List<ContentAsset> = dir().listFiles()
        ?.filter { it.isFile && it.name.endsWith(".json") }
        ?.sortedByDescending { it.lastModified() }
        ?.mapNotNull { f ->
            runCatching {
                val o = Json.parseToJsonElement(f.readText(Charsets.UTF_8)).jsonObject
                val text = o["text"]?.jsonPrimitive?.content ?: return@runCatching null
                ContentAsset(
                    id = o["id"]?.jsonPrimitive?.content ?: return@runCatching null,
                    kind = o["kind"]?.jsonPrimitive?.content ?: "snippet",
                    text = text,
                    tags = o["tags"]?.jsonArray?.mapNotNull { it.jsonPrimitive.contentOrNull }.orEmpty(),
                    sourceProject = o["source_project"]?.jsonPrimitive?.contentOrNull.orEmpty(),
                    createdAt = runCatching { o["created_at"]?.jsonPrimitive?.long }.getOrNull() ?: 0L
                )
            }.getOrNull()
        }
        .orEmpty()

    /** 幂等保存：同一文本只存一条；返回已存在的或新建的资产。 */
    fun save(kind: String, text: String, tags: List<String> = emptyList(), sourceProject: String = ""): ContentAsset {
        val clean = text.trim()
        require(clean.isNotEmpty()) { "资产文本不能为空" }
        val id = "asset-" + sha256(clean).take(12)
        val existing = list().firstOrNull { it.id == id }
        if (existing != null) return existing
        val created = System.currentTimeMillis()
        val o = buildJsonObject {
            put("schema", "nf-content-asset/1")
            put("id", id)
            put("kind", kind)
            put("text", clean)
            put("tags", buildJsonArray { tags.forEach { add(kotlinx.serialization.json.JsonPrimitive(it)) } })
            put("source_project", sourceProject)
            put("created_at", created)
        }
        AtomicFiles.writeText(fileOf(id), o.toString())
        return ContentAsset(id, kind, clean, tags, sourceProject, created)
    }

    fun delete(id: String) {
        fileOf(id).delete()
    }

    fun stats(nowMillis: Long = System.currentTimeMillis()): Stats {
        val all = list()
        val weekStart = nowMillis - 7L * 24 * 60 * 60 * 1000
        return Stats(
            total = all.size,
            byKind = all.groupingBy { it.kind }.eachCount(),
            thisWeek = all.count { it.createdAt >= weekStart }
        )
    }

    private fun sha256(text: String): String {
        val digest = MessageDigest.getInstance("SHA-256").digest(text.toByteArray(Charsets.UTF_8))
        return digest.joinToString("") { "%02x".format(it) }
    }
}
