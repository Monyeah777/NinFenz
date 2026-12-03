package dev.ninfenz.mobile.data

import java.nio.file.Files
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class LibraryMetaStoreTest {
    @Test
    fun togglesFavorite() {
        val dir = Files.createTempDirectory("nf-lib-meta").toFile()
        val store = LibraryMetaStore(dir)
        assertTrue(store.toggle("p1"))
        assertTrue(store.isFavorite("p1"))
        assertFalse(store.toggle("p1"))
        assertFalse(store.isFavorite("p1"))
        assertEquals(emptySet<String>(), store.favorites())
    }

    @Test
    fun addsTagsAndKeepsFavorites() {
        val dir = Files.createTempDirectory("nf-lib-tags").toFile()
        val store = LibraryMetaStore(dir)
        store.toggle("p1")
        store.addTag("p1", "客户")
        store.addTag("p1", "重点")
        assertEquals(setOf("客户", "重点"), store.tags("p1"))
        assertEquals(setOf("客户", "重点"), store.allTags())
        assertTrue(store.isFavorite("p1"))
        store.removeTag("p1", "客户")
        assertEquals(setOf("重点"), store.tags("p1"))
    }

    @Test
    fun archivedFlagRoundTripsAndDefaultsFalse() {
        val dir = java.nio.file.Files.createTempDirectory("nf-meta-arch").toFile()
        val store = LibraryMetaStore(dir)
        assertEquals(false, store.isArchived("draft:a"))
        store.setArchived("draft:a", true)
        assertEquals(true, store.isArchived("draft:a"))
        assertEquals(setOf("draft:a"), store.archivedIds())
        // 其它字段不受影响、且能从新实例读回
        store.addTag("draft:a", "会议")
        assertEquals(true, LibraryMetaStore(dir).isArchived("draft:a"))
        assertEquals(setOf("会议"), LibraryMetaStore(dir).tags("draft:a"))
        store.setArchived("draft:a", false)
        assertEquals(false, LibraryMetaStore(dir).isArchived("draft:a"))
    }

    @Test
    fun brokenMetaFileDegradesToNotArchived() {
        val dir = java.nio.file.Files.createTempDirectory("nf-meta-bad").toFile()
        java.io.File(dir, "library-meta.json").writeText("{oops")
        val store = LibraryMetaStore(dir)
        assertEquals(false, store.isArchived("draft:a"))
        assertEquals(emptySet<String>(), store.archivedIds())
    }
}
