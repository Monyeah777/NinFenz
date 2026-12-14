package dev.ninfenz.mobile.share

/** 收件箱里一条可直接写进「素材」框的文本（纯数据，便于 JVM 单测）。 */
data class InboxTextMaterial(val id: String, val at: Long, val text: String)

/**
 * 纯函数：从收件箱条目筛出最近 [limit] 条带文本的素材（新的在前）。
 *
 * 只有文件/图片、没有文本的条目不参与；processText 为空但条目自带文本（普通文本分享）也算。
 * 只读 InboxStore.load() 的结果，不做任何持久化改动。
 */
fun recentTextMaterials(entries: List<InboxStore.Entry>, limit: Int = 5): List<InboxTextMaterial> {
    if (limit <= 0) return emptyList()
    return entries
        .sortedByDescending { it.at }
        .mapNotNull { entry ->
            val text = entry.payload.processText?.takeIf { it.isNotBlank() }
                ?: entry.payload.items
                    .mapNotNull { it.text?.takeIf { t -> t.isNotBlank() } }
                    .joinToString("\n")
                    .takeIf { it.isNotBlank() }
            text?.let { InboxTextMaterial(entry.id, entry.at, it) }
        }
        .take(limit)
}
