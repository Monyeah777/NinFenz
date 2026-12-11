package dev.ninfenz.mobile.data

import java.io.File
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive

/** Project 页看到的「同一份草稿」：只读摘要，不复制正文（v3 §4.6/§7.3）。 */
data class LinkedDraft(
    val draftId: String,
    val blockCount: Int,
    val digest: String
)

/**
 * 通过 `drafts/index.json` 反查项目关联草稿；索引丢失时用 `rebuild()` 兜底一次。
 * 只认 `project_id` 与项目一致的草稿，防止索引错配（错配返回 null，不猜）。
 */
object LinkedDraftResolver {
    fun resolve(filesDir: File, projectId: String): LinkedDraft? {
        val index = DraftIndex(filesDir)
        val entry = runCatching { index.load()[projectId] }.getOrNull()
            ?: runCatching { index.rebuild()[projectId] }.getOrNull()
            ?: return null
        val draft = readDraft(filesDir, entry.path) ?: return null
        val owner = draft["project_id"]?.jsonPrimitive?.contentOrNull
        if (owner != projectId) return null
        val id = draft["id"]?.jsonPrimitive?.contentOrNull ?: return null
        val digest = draft["digest"]?.jsonPrimitive?.contentOrNull.orEmpty()
        val blocks = draft["blocks"]?.jsonArray?.size ?: 0
        return LinkedDraft(id, blocks, digest)
    }

    private fun readDraft(filesDir: File, relPath: String) =
        runCatching {
            val file = File(filesDir, relPath)
            if (!file.isFile) return@runCatching null
            val obj = Json.parseToJsonElement(file.readText(Charsets.UTF_8)).jsonObject
            if (obj["schema"]?.jsonPrimitive?.contentOrNull != "nf-draft/1") null else obj
        }.getOrNull()
}
