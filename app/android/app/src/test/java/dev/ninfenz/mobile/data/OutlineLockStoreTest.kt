package dev.ninfenz.mobile.data

import java.nio.file.Files
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class OutlineLockStoreTest {
    @Test
    fun togglesAndPersistsPerDraft() {
        val dir = Files.createTempDirectory("nf-outline-locks").toFile()
        val store = OutlineLockStore(dir)
        assertEquals(setOf("o_01"), store.toggle("d1", "o_01"))
        assertEquals(setOf("o_01"), OutlineLockStore(dir).load("d1"))
        assertEquals(setOf("o_01", "o_02"), store.toggle("d1", "o_02"))
        assertEquals(setOf("o_02"), store.toggle("d1", "o_01"))
        assertTrue(store.load("d2").isEmpty())
    }

    @Test
    fun corruptFileFailsClosed() {
        val dir = Files.createTempDirectory("nf-outline-locks-bad").toFile()
        val store = OutlineLockStore(dir)
        store.file("d1").parentFile?.mkdirs()
        store.file("d1").writeText("{bad", Charsets.UTF_8)
        assertTrue(store.load("d1").isEmpty())
    }
}
