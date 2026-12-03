package dev.ninfenz.mobile.data

import java.nio.file.Files
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class RecipeStoreTest {
    private fun recipe(id: String, title: String) = buildJsonObject {
        put("schema", "nf-recipe/1")
        put("id", id)
        put("title", title)
        put("form", "longform")
    }

    @Test
    fun saveListAndDelete() {
        val dir = Files.createTempDirectory("nf-recipes").toFile()
        val store = RecipeStore(dir)
        store.save(recipe("tutorial", "教程配方"))
        store.save(recipe("report", "报告配方"))
        assertEquals(listOf("report", "tutorial"), store.list().map { it.id })
        assertEquals("教程配方", store.get("tutorial")?.title)
        assertEquals("longform", store.get("tutorial")?.form)
        assertTrue(store.delete("report"))
        assertEquals(1, store.list().size)
        assertNull(store.get("report"))
    }

    @Test
    fun brokenFileIsSkipped() {
        val dir = Files.createTempDirectory("nf-recipes-2").toFile()
        store(dir).save(recipe("ok", "好配方"))
        java.io.File(dir, "recipes/bad.json").writeText("{oops")
        assertEquals(1, store(dir).list().size)
    }

    private fun store(dir: java.io.File) = RecipeStore(dir)
}
