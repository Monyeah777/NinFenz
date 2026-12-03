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

    /** C5 归档筛选：默认不含归档条目；includeArchived=true 时全部保留。 */
    fun byArchived(
        items: List<LibraryItem>,
        includeArchived: Boolean,
        archivedOf: (LibraryItem) -> Boolean
    ): List<LibraryItem> = if (includeArchived) items else items.filterNot(archivedOf)
}
