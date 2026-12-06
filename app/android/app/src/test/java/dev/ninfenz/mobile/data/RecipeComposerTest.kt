package dev.ninfenz.mobile.data

import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

/** A8 V2：配方正交组合（同引用前提下合并预设/权重/参数，不跨内容底稿）。 */
class RecipeComposerTest {

    private fun recipe(
        id: String,
        presets: List<String>,
        weights: Map<String, Int> = emptyMap(),
        params: Map<String, String> = emptyMap(),
        style: String? = null,
        graphDigest: String = "g".repeat(64),
    ) = buildJsonObject {
        put("schema", "nf-recipe/1"); put("id", id); put("version", "1.0.0"); put("title", id)
        put("form", "other")
        put("refs", buildJsonObject {
            put("pack", buildJsonObject {
                put("id", "p"); put("version", "1"); put("tree", "t".repeat(64))
            })
            put("graph", buildJsonObject {
                put("id", "g"); put("version", "1"); put("digest", graphDigest)
            })
            put("spec", buildJsonObject {
                put("id", "s"); put("version", "1"); put("digest", "s".repeat(64))
            })
        })
        put("output_presets", JsonArray(presets.map { kotlinx.serialization.json.JsonPrimitive(it) }))
        if (style != null) put("style_id", style)
        put("overrides", buildJsonObject {
            put("weights", buildJsonObject { weights.forEach { (k, v) -> put(k, v) } })
            put("params", buildJsonObject { params.forEach { (k, v) -> put(k, v) } })
        })
    }

    @Test
    fun mergesPresetsWeightsParamsAndStyle() {
        val base = recipe("a", listOf("longform", "pdf"), weights = mapOf("mod" to 40), style = "s1")
        val overlay = recipe("b", listOf("pdf", "html"), weights = mapOf("mod" to 70, "mod2" to 10),
            params = mapOf("lang" to "zh"), style = "s2")
        val merged = RecipeComposer.compose(base, overlay, "ab", "组合", "1.1.0")
        assertEquals("组合", merged["title"]!!.jsonPrimitive.content)
        assertEquals("1.1.0", merged["version"]!!.jsonPrimitive.content)
        assertEquals(
            listOf("longform", "pdf", "html"),
            merged["output_presets"]!!.jsonArray.map { it.jsonPrimitive.content }
        )
        val overrides = merged["overrides"]!!.jsonObject
        assertEquals(70, overrides["weights"]!!.jsonObject["mod"]!!.jsonPrimitive.content.toInt())
        assertEquals(10, overrides["weights"]!!.jsonObject["mod2"]!!.jsonPrimitive.content.toInt())
        assertEquals("zh", overrides["params"]!!.jsonObject["lang"]!!.jsonPrimitive.content)
        assertEquals("覆盖方优先", "s2", merged["style_id"]!!.jsonPrimitive.content)
    }

    @Test
    fun differentReferencesAreRejected() {
        val base = recipe("a", listOf("longform"))
        val overlay = recipe("b", listOf("html"), graphDigest = "h".repeat(64))
        val error = runCatching { RecipeComposer.compose(base, overlay, "ab", "组合") }.exceptionOrNull()
        assertTrue(error != null && error.message.orEmpty().contains("不能正交组合"))
    }
}
