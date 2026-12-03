package dev.ninfenz.mobile.data

/**
 * C5 统一库的标签筛选纯逻辑：选中为空 = 不过滤；多选之间取「并集」（任一命中即保留），
 * 与搜索/类型筛选叠加时由调用方组合。
 */
object LibraryFilter {
    fun byTags(
        items: List<LibraryItem>,
        selected: Set<String>,
        tagsOf: (String) -> List<String>
    ): List<LibraryItem> {
        val wanted = selected.map { it.trim() }.filter { it.isNotEmpty() }.toSet()
        if (wanted.isEmpty()) return items
        return items.filter { item -> tagsOf(item.id).any { it in wanted } }
    }

    /** 库内出现过的标签（去空、去重、排序），用于筛选芯片。 */
    fun allTags(items: List<LibraryItem>, tagsOf: (String) -> List<String>): List<String> =
        items.flatMap { tagsOf(it.id) }
            .map { it.trim() }
            .filter { it.isNotEmpty() }
            .distinct()
            .sorted()

    /** 当前生效的筛选条件（供 UI 显示「筛选：…」）；顺序固定：类型 → 收藏 → 标签 → 归档 → 搜索。 */
    data class FilterFacet(val type: String, val value: String = "")

    const val FACET_KIND = "kind"
    const val FACET_FAVORITES = "favorites"
    const val FACET_TAG = "tag"
    const val FACET_ARCHIVED = "archived"
    const val FACET_QUERY = "query"

    fun facets(
        kind: LibraryKind?,
        favoritesOnly: Boolean,
        tags: Collection<String>,
        includeArchived: Boolean,
        query: String
    ): List<FilterFacet> {
        val out = mutableListOf<FilterFacet>()
        if (kind != null) out += FilterFacet(FACET_KIND, kind.name)
        if (favoritesOnly) out += FilterFacet(FACET_FAVORITES)
        tags.map { it.trim() }.filter { it.isNotEmpty() }.distinct().sorted()
            .forEach { out += FilterFacet(FACET_TAG, it) }
        if (includeArchived) out += FilterFacet(FACET_ARCHIVED)
        val q = query.trim()
        if (q.isNotEmpty()) out += FilterFacet(FACET_QUERY, q)
        return out
    }

    /** C5 归档筛选：默认不含归档条目；includeArchived=true 时全部保留。 */
    fun byArchived(
        items: List<LibraryItem>,
        includeArchived: Boolean,
        archivedOf: (LibraryItem) -> Boolean
    ): List<LibraryItem> = if (includeArchived) items else items.filterNot(archivedOf)
}
