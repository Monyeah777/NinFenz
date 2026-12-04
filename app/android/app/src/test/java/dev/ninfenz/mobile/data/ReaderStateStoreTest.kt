package dev.ninfenz.mobile.data

import java.nio.file.Files
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class ReaderStateStoreTest {
    @Test
    fun saveLoadAndClamp() {
        val dir = Files.createTempDirectory("nf-reader").toFile()
        val store = ReaderStateStore(dir)
        assertNull(store.load("d_01"))
        store.save(ReaderState("d_01", position = -3, percent = 140, fontScale = 400, theme = "dark"))
        val got = store.load("d_01")!!
        assertEquals(0, got.position)
        assertEquals(100, got.percent)
        assertEquals(200, got.fontScale)
        assertEquals("dark", got.theme)
    }

    @Test
    fun bookmarksRoundTrip() {
        val dir = Files.createTempDirectory("nf-reader-bm").toFile()
        val store = ReaderStateStore(dir)
        store.save(ReaderState("d_01", bookmarks = listOf(3, 1, 3)))
        assertEquals(listOf(1, 3), store.load("d_01")!!.bookmarks)
    }
}
