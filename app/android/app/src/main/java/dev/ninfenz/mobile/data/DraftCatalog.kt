package dev.ninfenz.mobile.data

import java.io.File
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive

/** nf-draft/1 草稿列表项（只读；用于「最近草稿」入口，不复制正文）。 */
data class DraftSummary(
    val id: String,
    val title: String,
    val blockCount: Int,
    val updatedAt: Long
)

/**
 * 块编辑器草稿目录（drafts/<id>/draft.json）的只读扫描。
 * 与 [DraftLibrary]（导入草稿的平铺 JSON）分属两种落盘布局，不合并语义。
 */
class DraftCatalog(private val filesDir: File) {
    fun draftsDir(): File = File(filesDir, "drafts")

    fun recent(limit: Int = 10): List<DraftSummary> {
        val dir = draftsDir()
        if (!dir.isDirectory) return emptyList()
        return dir.listFiles { f -> f.isDirectory }
            ?.mapNotNull { load(it) }
            ?.sortedWith(compareByDescending<DraftSummary> { it.updatedAt }.thenBy { it.id })
            ?.take(limit)
            .orEmpty()
    }

    private fun load(folder: File): DraftSummary? {
        val file = File(folder, "draft.json")
        if (!file.isFile) return null
        val root = runCatching {
            Json.parseToJsonElement(file.readText(Charsets.UTF_8)).jsonObject
        }.getOrNull() ?: return null
        if (root["schema"]?.jsonPrimitive?.contentOrNull != "nf-draft/1") return null
        val id = root["id"]?.jsonPrimitive?.contentOrNull ?: return null
        val blocks = (root["blocks"] as? JsonArray)?.size ?: 0
        if (blocks == 0) return null
        val title = root["title"]?.jsonPrimitive?.contentOrNull?.takeIf { it.isNotBlank() } ?: id
        return DraftSummary(id, title, blocks, file.lastModified())
    }
}
