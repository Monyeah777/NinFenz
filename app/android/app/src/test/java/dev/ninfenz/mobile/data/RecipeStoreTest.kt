package dev.ninfenz.mobile.data

import java.nio.file.Files
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class RecipeStoreTest {
    private val digest = "0".repeat(64)

    private fun recipe(id: String, title: String) = buildJsonObject {
        put("schema", "nf-recipe/1")
        put("id", id)
        put("version", "1.0.0")
        put("title", title)
        put("form", "longform")
        put("refs", buildJsonObject {
            put("pack", buildJsonObject {
                put("id", "pk-demo"); put("version", "1.0.0"); put("tree", digest)
            })
            put("graph", buildJsonObject { put("id", "g"); put("version", "1.0.0"); put("digest", digest) })
            put("spec", buildJsonObject { put("id", "s"); put("version", "1.0.0"); put("digest", digest) })
        })
        put("output_presets", JsonArray(listOf(JsonPrimitive("md"))))
    }

    @Test
    fun saveListAndDelete() {
        val dir = Files.createTempDirectory("nf-recipes").toFile()
        val store = RecipeStore(dir)
        store.save(recipe("rcp-tutorial", "教程配方"))
        store.save(recipe("rcp-report", "报告配方"))
        assertEquals(listOf("rcp-report", "rcp-tutorial"), store.list().map { it.id })
        assertEquals("教程配方", store.get("rcp-tutorial")?.title)
        assertEquals("longform", store.get("rcp-tutorial")?.form)
        assertTrue(store.delete("rcp-report"))
        assertEquals(1, store.list().size)
        assertNull(store.get("rcp-report"))
        assertFalse(store.delete(".."))
        assertFalse(store.delete("../evil"))
        assertFalse(store.delete("rcp-report"))
    }

    @Test
    fun buildProducesSchemaValidRecipe() {
        val json = RecipeStore.build(
            id = "rcp-tutorial", title = "教程配方", form = "tutorial",
            packId = "demo-pack", packVersion = "1.0.0", packTree = digest,
            graphId = "graph-demo", graphVersion = "1.0.0", graphDigest = digest,
            specId = "spec-demo", specVersion = "1.0.0", specDigest = digest,
            presets = listOf("md", "docx"),
            styleId = "style-01"
        )
        assertEquals("nf-recipe/1", json["schema"]!!.jsonPrimitive.content)
        assertEquals("tutorial", json["form"]!!.jsonPrimitive.content)
        val refs = json["refs"]!!.jsonObject
        assertEquals("demo-pack", refs["pack"]!!.jsonObject["id"]!!.jsonPrimitive.content)
        assertEquals(digest, refs["pack"]!!.jsonObject["tree"]!!.jsonPrimitive.content)
        assertEquals("graph-demo", refs["graph"]!!.jsonObject["id"]!!.jsonPrimitive.content)
        assertEquals("style-01", json["style_id"]!!.jsonPrimitive.content)
        assertEquals(2, json["output_presets"]!!.jsonArray.size)
        assertTrue(RecipeStore.validate(json).isEmpty())
    }

    @Test
    fun saveRejectsNonSchemaRecipe() {
        val dir = Files.createTempDirectory("nf-recipes-3").toFile()
        val store = RecipeStore(dir)
        // 缺 rcp- 前缀
        assertTrue(runCatching { store.save(recipe("tutorial", "教程")) }.isFailure)
        // 标题为空
        assertTrue(runCatching { store.save(recipe("rcp-ok", " ")) }.isFailure)
        // 缺 refs
        val noRefs = buildJsonObject {
            put("schema", "nf-recipe/1"); put("id", "rcp-ok"); put("version", "1.0.0")
            put("title", "t"); put("form", "longform")
            put("output_presets", JsonArray(listOf(JsonPrimitive("md"))))
        }
        assertTrue(runCatching { store.save(noRefs) }.isFailure)
        // 缺 pack.tree
        val noTree = recipe("rcp-ok", "t").toMutableMap().let { fields ->
            val refs = (fields["refs"] as kotlinx.serialization.json.JsonObject).toMutableMap()
            refs["pack"] = buildJsonObject { put("id", "pk-demo"); put("version", "1.0.0") }
            fields["refs"] = kotlinx.serialization.json.JsonObject(refs)
            kotlinx.serialization.json.JsonObject(fields)
        }
        assertTrue(runCatching { store.save(noTree) }.isFailure)
        assertTrue(store.list().isEmpty())
    }

    @Test
    fun defaultIdUsesSlugOrTimestamp() {
        assertTrue(Regex("^rcp-[a-z0-9][a-z0-9-]{1,62}$").matches(RecipeStore.defaultId("My Report")))
        assertTrue(Regex("^rcp-[a-z0-9][a-z0-9-]{1,62}$").matches(RecipeStore.defaultId("中文标题")))
        assertEquals("rcp-my-report", RecipeStore.defaultId("My Report"))
        assertTrue(RecipeStore.defaultId("中文标题", now = 123456).startsWith("rcp-r"))
    }

    @Test
    fun brokenFileIsSkipped() {
        val dir = Files.createTempDirectory("nf-recipes-2").toFile()
        store(dir).save(recipe("rcp-ok", "好配方"))
        java.io.File(dir, "recipes/bad.json").writeText("{oops")
        assertEquals(1, store(dir).list().size)
    }

    private fun store(dir: java.io.File) = RecipeStore(dir)

    @Test
    fun rejectsInvalidOverrides() {
        val base = buildJsonObject {
            put("schema", "nf-recipe/1")
            put("id", "rcp-demo")
            put("title", "演示")
            put("version", "1.0.0")
            put("form", "longform")
            put("output_presets", kotlinx.serialization.json.JsonArray(
                listOf(kotlinx.serialization.json.JsonPrimitive("longform"))
            ))
            put("refs", buildJsonObject {
                put("pack", buildJsonObject {
                    put("id", "demo-pack"); put("version", "1.0.0"); put("tree", "0".repeat(64))
                })
                put("graph", buildJsonObject { put("id", "g"); put("digest", "0".repeat(64)) })
                put("spec", buildJsonObject { put("id", "s"); put("digest", "0".repeat(64)) })
            })
        }
        val bad = JsonObject(base.toMutableMap().apply {
            this["overrides"] = buildJsonObject {
                put("weights", buildJsonObject { put("pace", 200) })
                put("bogus", buildJsonObject { })
            }
        })
        val issues = RecipeStore.validate(bad)
        assertTrue(issues.any { it.path.contains("/overrides/weights/pace") })
        assertTrue(issues.any { it.path == "/overrides/bogus" })
    }
}
