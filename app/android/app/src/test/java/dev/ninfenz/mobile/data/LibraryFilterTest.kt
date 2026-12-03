package dev.ninfenz.mobile.data

import org.junit.Assert.assertEquals
import org.junit.Test

class LibraryFilterTest {
    private fun item(id: String) = LibraryItem(id, LibraryKind.DRAFT, id, "", 0L, "editor", id)

    private val tags = mapOf(
        "draft:a" to listOf("会议", "客户"),
        "draft:b" to listOf("客户"),
        "draft:c" to emptyList()
    )

    private fun tagsOf(id: String): List<String> = tags[id].orEmpty()

    @Test
    fun emptySelectionReturnsAll() {
        val items = listOf(item("draft:a"), item("draft:b"))
        assertEquals(items, LibraryFilter.byTags(items, emptySet(), ::tagsOf))
    }

    @Test
    fun singleTagMatchesAnyTaggedItem() {
        val items = listOf(item("draft:a"), item("draft:b"), item("draft:c"))
        assertEquals(
            listOf("draft:a", "draft:b"),
            LibraryFilter.byTags(items, setOf("客户"), ::tagsOf).map { it.id }
        )
    }

    @Test
    fun multipleTagsActAsUnion() {
        val items = listOf(item("draft:a"), item("draft:b"), item("draft:c"))
        assertEquals(
            listOf("draft:a", "draft:b"),
            LibraryFilter.byTags(items, setOf("会议", "客户"), ::tagsOf).map { it.id }
        )
    }

    @Test
    fun blankSelectionEntriesAreIgnored() {
        val items = listOf(item("draft:a"), item("draft:c"))
        assertEquals(items, LibraryFilter.byTags(items, setOf("  "), ::tagsOf))
    }

    @Test
    fun allTagsAreTrimmedDistinctAndSorted() {
        val items = listOf(item("draft:a"), item("draft:b"), item("draft:c"), item("draft:d"))
        assertEquals(
            listOf("会议", "客户"),
            LibraryFilter.allTags(items) { id -> tags[id].orEmpty() + if (id == "draft:d") listOf(" 客户 ") else emptyList() }
        )
    }

    @Test
    fun facetsAreEmptyWhenNothingSelected() {
        assertEquals(emptyList<LibraryFilter.FilterFacet>(), LibraryFilter.facets(null, false, emptySet(), false, "  "))
    }

    @Test
    fun facetsFollowTypeThenFavoritesOrder() {
        assertEquals(
            listOf(
                LibraryFilter.FilterFacet(LibraryFilter.FACET_KIND, LibraryKind.DRAFT.name),
                LibraryFilter.FilterFacet(LibraryFilter.FACET_FAVORITES)
            ),
            LibraryFilter.facets(LibraryKind.DRAFT, true, emptySet(), false, "")
        )
    }

    @Test
    fun facetsDedupeTagsSortAndTrimQuery() {
        val facets = LibraryFilter.facets(
            null, false, listOf(" 会议 ", "客户", "会议", ""), true, "  客户  "
        )
        assertEquals(
            listOf(
                LibraryFilter.FilterFacet(LibraryFilter.FACET_TAG, "会议"),
                LibraryFilter.FilterFacet(LibraryFilter.FACET_TAG, "客户"),
                LibraryFilter.FilterFacet(LibraryFilter.FACET_ARCHIVED),
                LibraryFilter.FilterFacet(LibraryFilter.FACET_QUERY, "客户")
            ),
            facets
        )
    }

    @Test
    fun archivedExcludedByDefault() {
        val items = listOf(item("draft:a"), item("draft:b"))
        val archived = setOf("draft:b")
        assertEquals(listOf("draft:a"), LibraryFilter.byArchived(items, false) { it.id in archived }.map { it.id })
    }

    @Test
    fun includeArchivedKeepsEverything() {
        val items = listOf(item("draft:a"), item("draft:b"))
        val archived = setOf("draft:b")
        assertEquals(items, LibraryFilter.byArchived(items, true) { it.id in archived })
    }

    @Test
    fun emptyArchivedSetKeepsAll() {
        val items = listOf(item("draft:a"), item("draft:b"))
        assertEquals(items, LibraryFilter.byArchived(items, false) { false })
    }
}
