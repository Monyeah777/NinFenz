package dev.ninfenz.mobile.data

import java.io.File

/**
 * v3 §4.6：删除项目时处理关联草稿（需用户确认）。
 *
 * 只按 `drafts/index.json` 找到同一项目的那一份草稿；删目录前校验 id 形状，
 * 不跟随索引里的任意路径。索引条目总会清掉，避免留下悬空映射。
 */
object LinkedDraftDeleter {
    data class Result(val draftId: String?, val deleted: Boolean)

    private val DRAFT_ID = Regex("^d_[a-z0-9][a-z0-9-]{1,62}$")

    /** 只清索引、保留草稿（用户取消「同时删除草稿」时）。 */
    fun unlink(filesDir: File, projectId: String) {
        runCatching { DraftIndex(filesDir).remove(projectId) }
    }

    fun delete(filesDir: File, projectId: String): Result {
        val index = DraftIndex(filesDir)
        val draftId = runCatching { index.load()[projectId]?.draftId }.getOrNull()
        var deleted = false
        if (draftId != null && DRAFT_ID.matches(draftId)) {
            val dir = File(File(filesDir, "drafts"), draftId)
            if (dir.isDirectory) deleted = dir.deleteRecursively()
        }
        runCatching { index.remove(projectId) }
        return Result(draftId, deleted)
    }
}
