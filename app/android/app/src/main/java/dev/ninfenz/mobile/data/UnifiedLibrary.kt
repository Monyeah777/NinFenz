package dev.ninfenz.mobile.data

import java.io.File
import java.text.Normalizer

/** C5 统一库条目类型（草稿 / 成品 / 素材 / 项目）。 */
enum class LibraryKind(val wire: String) {
    DRAFT("draft"),
    PRODUCT("product"),
    ASSET("asset"),
    PROJECT("project")
}

/**
 * 统一库条目：id 带类型前缀（"draft:<id>"），收藏/标签复用 [LibraryMetaStore]，
 * openKind/openArg 供 UI 决定落到编辑器 / 项目详情 / 文件路径。
 */
data class LibraryItem(
    val id: String,
    val kind: LibraryKind,
    val title: String,
    val detail: String,
    val updatedAt: Long,
    val openKind: String,
    val openArg: String
)

/**
 * C5 统一库：把草稿、成品（导出历史）、素材、项目扫成一张 1000 条上限的清单；
 * 搜索是本地内存过滤（NFKC + 小写），收藏与标签沿用 library-meta.json。
 */
class UnifiedLibrary(
    private val filesDir: File,
    private val meta: LibraryMetaStore = LibraryMetaStore(filesDir)
) {
    companion object {
        const val MAX_ITEMS = 1000
    }

    fun items(limit: Int = MAX_ITEMS): List<LibraryItem> {
        val out = mutableListOf<LibraryItem>()
        // 草稿（块编辑器布局 drafts/<id>/draft.json）
        DraftCatalog(filesDir).recent(limit).forEach { draft ->
            out += LibraryItem(
                id = "draft:" + draft.id,
                kind = LibraryKind.DRAFT,
                title = draft.title,
                detail = draft.blockCount.toString() + " 块",
                updatedAt = draft.updatedAt,
                openKind = "editor",
                openArg = draft.id
            )
        }
        // 成品：导出历史里的文件记录
        ExportHistoryStore(filesDir).load().forEach { entry ->
            out += LibraryItem(
                id = "product:" + entry.path,
                kind = LibraryKind.PRODUCT,
                title = entry.name,
                detail = entry.format + (entry.message?.let { " · " + it } ?: ""),
                updatedAt = entry.at,
                openKind = "file",
                openArg = entry.path
            )
        }
        // 素材
        AssetStore(filesDir).list().forEach { asset ->
            out += LibraryItem(
                id = "asset:" + asset.id,
                kind = LibraryKind.ASSET,
                title = asset.name,
                detail = asset.kind + " · " + asset.size + " B",
                updatedAt = 0L,
                openKind = "asset",
                openArg = asset.id
            )
        }
        // 项目
        val snapshot = LibraryStore(filesDir).loadProjects()
        snapshot.projects.forEach { entry ->
            out += LibraryItem(
                id = "project:" + entry.project.id,
                kind = LibraryKind.PROJECT,
                title = entry.project.title,
                detail = entry.project.status.wire,
                updatedAt = entry.file.lastModified(),
                openKind = "project",
                openArg = entry.project.id
            )
        }
        return out.sortedByDescending { it.updatedAt }.take(limit.coerceIn(1, MAX_ITEMS))
    }

    /** 本地检索：空查询返回全部；标题/详情/标签命中；NFKC + 小写，不做模糊拼写。 */
    fun search(items: List<LibraryItem>, query: String): List<LibraryItem> {
        val q = normalize(query)
        if (q.isBlank()) return items
        val terms = q.split(Regex("\\s+")).filter { it.isNotBlank() }
        return items.filter { item ->
            val haystack = normalize(item.title + " " + item.detail + " " + tagsOf(item.id).joinToString(" "))
            terms.all { haystack.contains(it) }
        }
    }

    fun favorites(): Set<String> = meta.favorites()

    fun isFavorite(id: String): Boolean = meta.isFavorite(id)

    fun toggleFavorite(id: String): Boolean = meta.toggle(id)

    fun archivedIds(): Set<String> = meta.archivedIds()

    fun isArchived(id: String): Boolean = meta.isArchived(id)

    fun setArchived(id: String, archived: Boolean) = meta.setArchived(id, archived)

    fun covers(): Map<String, String> = meta.covers()

    fun coverId(id: String): String? = meta.cover(id)

    fun setCover(id: String, assetId: String?) = meta.setCover(id, assetId)

    fun tagsOf(id: String): List<String> = meta.tags(id).sorted()

    fun addTag(id: String, tag: String): List<String> = meta.addTag(id, tag).sorted()

    fun removeTag(id: String, tag: String): List<String> = meta.removeTag(id, tag).sorted()

    private fun normalize(s: String): String =
        Normalizer.normalize(s, Normalizer.Form.NFKC).trim().lowercase()
}
