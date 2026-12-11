package dev.ninfenz.mobile.data

import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive

/** A12 跨草稿替换的计划项：一篇草稿替换后的新块与替换次数（不碰磁盘）。 */
data class CrossDraftReplaceDoc(
    val id: String,
    val title: String,
    val blocks: List<JsonObject>,
    val count: Int
)

/** 跨草稿替换计划：只含真正有改动的草稿；[replaced] 是总替换处数。 */
data class CrossDraftReplacePlan(val docs: List<CrossDraftReplaceDoc>) {
    val replaced: Int get() = docs.sumOf { it.count }
    val draftCount: Int get() = docs.size
    val empty: Boolean get() = docs.isEmpty()
}

/**
 * A12 跨草稿替换（纯逻辑）：复用 [FindReplace.replaceAll]，所以 regex/wholeWord/大小写语义
 * 与单文档替换完全一致；replacement 按字面量处理，不解释 `$1`。
 */
object CrossDraftReplace {
    const val MAX_DOCS = 200

    fun plan(
        docs: List<CrossDraftDoc>,
        query: String,
        replacement: String,
        regex: Boolean = false,
        ignoreCase: Boolean = true,
        wholeWord: Boolean = false,
        limit: Int = MAX_DOCS
    ): CrossDraftReplacePlan {
        if (query.isEmpty() || docs.isEmpty()) return CrossDraftReplacePlan(emptyList())
        val changed = mutableListOf<CrossDraftReplaceDoc>()
        for (doc in docs.take(limit.coerceAtLeast(0))) {
            val (next, count) = FindReplace.replaceAll(
                doc.blocks, query, replacement, regex, ignoreCase, wholeWord
            )
            if (count > 0) {
                changed += CrossDraftReplaceDoc(doc.id, doc.title, next, count)
            }
        }
        return CrossDraftReplacePlan(changed)
    }
}

/** 跨草稿替换的落盘结果：成功项 + 逐篇失败（失败不中断其它草稿）。 */
data class CrossDraftReplaceRun(
    val docs: List<CrossDraftReplaceDoc>,
    val failures: List<Pair<String, String>>
) {
    val replaced: Int get() = docs.sumOf { it.count }
    val draftCount: Int get() = docs.size
}

/**
 * A12 跨草稿替换的落盘服务：逐篇「读取 → 算新块 → 重算 digest → 存版本快照 → 保存」。
 *
 * 顺序是刻意的：digest 失败时**不存快照、不落盘**，避免留下「快照有、正文没改」的噪音。
 * 当前正在编辑的草稿由调用方通过 [replaceAll] 的 `excludeDraftId` 排除——
 * 编辑器会话持有内存副本，外部改盘会被后续保存覆盖，所以当前稿必须走本文件的「全部替换」。
 */
class CrossDraftReplaceService(
    private val filesDir: java.io.File,
    private val store: DraftStore = DraftStore(filesDir),
    private val versions: DraftVersionStore = DraftVersionStore(filesDir),
    private val catalog: DraftCatalog = DraftCatalog(filesDir)
) {
    suspend fun replaceAll(
        query: String,
        replacement: String,
        regex: Boolean = false,
        ignoreCase: Boolean = true,
        wholeWord: Boolean = false,
        excludeDraftId: String? = null,
        maxDocs: Int = CrossDraftReplace.MAX_DOCS
    ): CrossDraftReplaceRun {
        if (query.isEmpty()) return CrossDraftReplaceRun(emptyList(), emptyList())
        val failures = mutableListOf<Pair<String, String>>()
        val done = mutableListOf<CrossDraftReplaceDoc>()

        for (summary in catalog.recent(maxDocs)) {
            if (summary.id == excludeDraftId) continue
            val draft = store.load(summary.id)
            if (draft == null) {
                failures += summary.id to "草稿读取失败"
                continue
            }
            val blocks = (draft["blocks"] as? JsonArray)
                ?.mapNotNull { it as? JsonObject }
                .orEmpty()
            val (nextBlocks, count) = FindReplace.replaceAll(
                blocks, query, replacement, regex, ignoreCase, wholeWord
            )
            if (count == 0) continue

            val nextDraft = JsonObject(
                draft.toMutableMap().apply { this["blocks"] = JsonArray(nextBlocks) }
            )
            val digest = store.recomputeDigest(nextDraft)
            if (digest == null) {
                failures += summary.id to "digest 重算失败"
                continue
            }
            // 快照存的是替换前的草稿（旧 digest），供 A9 面板恢复。
            versions.save(draft)
            store.save(
                JsonObject(
                    nextDraft.toMutableMap().apply { this["digest"] = JsonPrimitive(digest) }
                )
            )
            done += CrossDraftReplaceDoc(summary.id, summary.title, nextBlocks, count)
        }
        return CrossDraftReplaceRun(done, failures)
    }
}
