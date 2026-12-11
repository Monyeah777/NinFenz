package dev.ninfenz.mobile.data

import java.io.File
import java.security.MessageDigest
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put

/** A6 素材标签约定：收藏用固定标签，跨面板/检索复用同一字面量。 */
object AssetTags {
    const val FAVORITE = "收藏"
}

/** A6 一条素材（nf-asset/1 的客户端视图）。 */
data class Asset(
    val id: String,
    val kind: String,
    val name: String,
    val digest: String,
    val size: Int,
    val mime: String? = null,
    val tags: List<String> = emptyList(),
    val source: String? = null,
    val license: String? = null
) {
    fun toJson(): JsonObject = buildJsonObject {
        put("schema", "nf-asset/1")
        put("id", id)
        put("kind", kind)
        put("name", name)
        put("digest", digest)
        put("size", size)
        if (mime != null) put("mime", mime)
        if (tags.isNotEmpty()) put("tags", JsonArray(tags.map { kotlinx.serialization.json.JsonPrimitive(it) }))
        if (source != null) put("source", buildJsonObject { put("kind", source) })
        if (license != null) put("license", license)
    }

    companion object {
        fun parse(obj: JsonObject): Asset? {
            val id = obj["id"]?.jsonPrimitive?.contentOrNull ?: return null
            val name = obj["name"]?.jsonPrimitive?.contentOrNull ?: return null
            val digest = obj["digest"]?.jsonPrimitive?.contentOrNull ?: return null
            return Asset(
                id = id,
                kind = obj["kind"]?.jsonPrimitive?.contentOrNull ?: "text",
                name = name,
                digest = digest,
                size = obj["size"]?.jsonPrimitive?.contentOrNull?.toIntOrNull() ?: 0,
                mime = obj["mime"]?.jsonPrimitive?.contentOrNull,
                tags = (obj["tags"] as? JsonArray)
                    ?.mapNotNull { (it as? kotlinx.serialization.json.JsonPrimitive)?.contentOrNull }
                    ?: emptyList(),
                source = (obj["source"] as? JsonObject)?.get("kind")?.jsonPrimitive?.contentOrNull,
                license = obj["license"]?.jsonPrimitive?.contentOrNull
            )
        }
    }
}

/**
 * A6 素材库：`files/assets/index.json` 一条索引 + `files/assets/blobs/<digest>` 存原文。
 * digest 是内容 SHA-256；同内容重复入库直接复用（引用仍带 digest）。
 */
class AssetStore(private val filesDir: File) {
    private fun root(): File = File(filesDir, "assets")
    private fun indexFile(): File = File(root(), "index.json")
    private fun blobFile(digest: String): File = File(File(root(), "blobs"), digest)

    fun list(): List<Asset> {
        val f = indexFile()
        if (!f.isFile) return emptyList()
        val arr = runCatching {
            Json.parseToJsonElement(f.readText(Charsets.UTF_8)) as? JsonArray
        }.getOrNull() ?: return emptyList()
        return arr.mapNotNull { (it as? JsonObject)?.let(Asset::parse) }
    }

    fun get(id: String): Asset? = list().firstOrNull { it.id == id }

    fun text(id: String): String? {
        val asset = get(id) ?: return null
        val f = blobFile(asset.digest)
        return if (f.isFile) f.readText(Charsets.UTF_8) else null
    }

    /** 文本素材入库：同名同内容复用；返回 (asset, reused)。 */
    fun putText(name: String, text: String, tags: List<String> = emptyList()): Pair<Asset, Boolean> {
        val bytes = text.toByteArray(Charsets.UTF_8)
        val digest = sha256(bytes)
        list().firstOrNull { it.digest == digest }?.let { return it to true }
        val asset = Asset(
            id = "a_${digest.take(12)}",
            kind = "text",
            name = name.trim().ifEmpty { "未命名素材" },
            digest = digest,
            size = bytes.size,
            mime = "text/plain",
            tags = tags.map { it.trim() }.filter { it.isNotEmpty() }.distinct(),
            source = "manual",
            license = "local"
        )
        root().mkdirs()
        File(root(), "blobs").mkdirs()
        AtomicFiles.writeText(blobFile(digest), text)
        AtomicFiles.writeText(indexFile(), JsonArray(list().map { it.toJson() } + asset.toJson()).toString())
        return asset to false
    }

    /** A6 图片/文件素材：按字节落 blob（同 digest 去重），kind 由 mime 推断。 */
    fun putBytes(
        name: String,
        mime: String,
        bytes: ByteArray,
        tags: List<String> = emptyList()
    ): Pair<Asset, Boolean> {
        val digest = sha256(bytes)
        list().firstOrNull { it.digest == digest }?.let { return it to true }
        val kind = if (mime.startsWith("image/")) "image" else "file"
        val asset = Asset(
            id = "a_${digest.take(12)}",
            kind = kind,
            name = name.trim().ifEmpty { "未命名素材" },
            digest = digest,
            size = bytes.size,
            mime = mime.ifBlank { "application/octet-stream" },
            tags = tags.map { it.trim() }.filter { it.isNotEmpty() }.distinct(),
            source = "manual",
            license = "local"
        )
        root().mkdirs()
        File(root(), "blobs").mkdirs()
        blobFile(digest).writeBytes(bytes)
        AtomicFiles.writeText(indexFile(), JsonArray(list().map { it.toJson() } + asset.toJson()).toString())
        return asset to false
    }

    /** 读回素材字节（图片/文件素材）；缺失或读失败返回 null。 */
    fun bytes(id: String): ByteArray? {
        val asset = get(id) ?: return null
        val file = blobFile(asset.digest)
        return if (file.isFile) runCatching { file.readBytes() }.getOrNull() else null
    }

    /** 检索：名称/标签/kind 子串匹配（本地、大小写不敏感）。 */
    fun search(query: String): List<Asset> {
        val q = query.trim().lowercase()
        val all = list()
        if (q.isEmpty()) return all
        return all.filter { asset ->
            asset.name.lowercase().contains(q) ||
                asset.kind.contains(q) ||
                asset.tags.any { it.lowercase().contains(q) }
        }
    }

    /** 改标签（A6 标签编辑）：空列表即清空；不动 blob。 */
    fun updateTags(id: String, tags: List<String>): Boolean {
        val all = list()
        val asset = all.firstOrNull { it.id == id } ?: return false
        val next = all.map {
            if (it.id == id) it.copy(tags = tags.map { t -> t.trim() }.filter { t -> t.isNotEmpty() }.distinct()) else it
        }
        AtomicFiles.writeText(indexFile(), JsonArray(next.map { it.toJson() }).toString())
        return true
    }

    /** 是否被草稿引用（扫描 drafts/<id>/draft.json 的 source_refs.asset_id）。 */
    fun isReferenced(id: String): Boolean {
        val drafts = File(filesDir, "drafts").listFiles { f -> f.isDirectory } ?: return false
        return drafts.any { dir ->
            val f = File(dir, "draft.json")
            if (!f.isFile) return@any false
            runCatching {
                val draft = kotlinx.serialization.json.Json
                    .parseToJsonElement(f.readText(Charsets.UTF_8))
                    .jsonObject
                AssetReferences.refs(draft.textOrNull("id") ?: dir.name, draft)
                    .any { it.assetId == id }
            }.getOrDefault(false)
        }
    }

    fun delete(id: String): Boolean {
        val asset = get(id) ?: return false
        val next = list().filterNot { it.id == id }
        AtomicFiles.writeText(indexFile(), JsonArray(next.map { it.toJson() }).toString())
        if (next.none { it.digest == asset.digest }) blobFile(asset.digest).delete()
        return true
    }

    private fun sha256(bytes: ByteArray): String =
        MessageDigest.getInstance("SHA-256").digest(bytes).joinToString("") { "%02x".format(it) }
}
