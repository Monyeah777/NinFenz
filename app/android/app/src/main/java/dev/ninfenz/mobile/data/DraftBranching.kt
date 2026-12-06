package dev.ninfenz.mobile.data

import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.put

/**
 * A9 V1：从某个命名版本「开分支」。
 *
 * 分支 = 以该版本快照为起点新建一份草稿（独立演进，不覆盖原稿），并在新草稿的
 * `sources` 里记 `branch:<原草稿>@<版本>` 作血缘；不绑原项目（避免项目→草稿索引被分支覆盖）。
 */
object DraftBranching {
    fun lineageRef(draftId: String, versionId: String): String = "branch:" + draftId + "@" + versionId

    /** 在新建草稿对象上补 sources 血缘并重算 digest；digest 算不出就返回原对象（不写假摘要）。 */
    suspend fun attachLineage(
        store: DraftStore,
        created: JsonObject,
        parentDraftId: String,
        versionId: String,
        parentTitle: String,
    ): JsonObject {
        val source = buildJsonObject {
            put("kind", "text")
            put("ref", lineageRef(parentDraftId, versionId))
            put("name", "分支自 " + parentTitle)
        }
        val withSources = JsonObject(
            created.toMutableMap().apply { this["sources"] = JsonArray(listOf(source)) }
        )
        val digest = store.recomputeDigest(withSources) ?: return created
        val next = JsonObject(withSources.toMutableMap().apply {
            this["digest"] = JsonPrimitive(digest)
        })
        store.save(next)
        return next
    }
}
