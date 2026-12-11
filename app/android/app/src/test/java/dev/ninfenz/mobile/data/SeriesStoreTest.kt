package dev.ninfenz.mobile.data

import java.nio.file.Files
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class SeriesStoreTest {
    private fun series(id: String, jobs: Int) = buildJsonObject {
        put("schema", "nf-series/1")
        put("id", id)
        put("title", "系列 $id")
        put("digest", "0".repeat(64))
        put("inputs", JsonArray((1..jobs).map { buildJsonObject { put("id", "i_$it"); put("label", "第 $it 项") } }))
        put("jobs", JsonArray((1..jobs).map { buildJsonObject { put("id", "j_$it"); put("state", "queued") } }))
    }

    @Test
    fun saveListAndDelete() {
        val dir = Files.createTempDirectory("nf-series").toFile()
        val store = SeriesStore(dir)
        store.save(series("s_01", 3))
        store.save(series("s_02", 1))
        assertEquals(listOf("s_01", "s_02"), store.list().map { it.id })
        assertEquals(3, store.get("s_01")?.jobs)
        assertEquals("系列 s_01", store.get("s_01")?.title)
        assertTrue(store.delete("s_02"))
        assertNull(store.get("s_02"))
    }

    @Test
    fun brokenFileIsSkipped() {
        val dir = Files.createTempDirectory("nf-series-2").toFile()
        SeriesStore(dir).save(series("s_01", 1))
        java.io.File(dir, "series/bad.json").writeText("{oops")
        assertEquals(1, SeriesStore(dir).list().size)
    }
}
