package dev.ninfenz.mobile.data

import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

/** B1 配方参数覆盖：解析/写回、空值删除、权重夹取。 */
class RecipeOverridesTest {

    private fun base(): JsonObject = buildJsonObject {
        put("schema", "nf-recipe/1")
        put("id", "rcp-demo")
        put("title", "演示")
        put("version", "1.0.0")
        put("form", "longform")
        put("output_presets", kotlinx.serialization.json.JsonArray(listOf(kotlinx.serialization.json.JsonPrimitive("longform"))))
        put("refs", buildJsonObject {})
    }

    @Test
    fun parseReadsWeightsAndParams() {
        val json = JsonObject(
            base().toMutableMap().apply {
                this["overrides"] = buildJsonObject {
                    put("weights", buildJsonObject { put("pace", 80) })
                    put("params", buildJsonObject { put("tone", "calm") })
                }
            }
        )
        val parsed = RecipeOverridesCodec.parse(json)
        assertEquals(listOf("pace" to 80), parsed.weights)
        assertEquals(listOf("tone" to "calm"), parsed.params)
        assertFalse(parsed.isEmpty)
    }

    @Test
    fun applyWritesAndRemovesOverrides() {
        val applied = RecipeOverridesCodec.apply(
            base(),
            RecipeOverrides(weights = listOf("pace" to 70), params = listOf("tone" to "calm"))
        )
        val overrides = applied["overrides"]!!.jsonObject
        assertEquals(70, overrides["weights"]!!.jsonObject["pace"]!!.jsonPrimitive.content.toInt())
        assertEquals("calm", overrides["params"]!!.jsonObject["tone"]!!.jsonPrimitive.content)

        val cleared = RecipeOverridesCodec.apply(applied, RecipeOverrides())
        assertTrue(!cleared.containsKey("overrides"))
    }

    @Test
    fun weightsAreClamped() {
        val applied = RecipeOverridesCodec.apply(base(), RecipeOverrides(weights = listOf("pace" to 300)))
        val value = applied["overrides"]!!.jsonObject["weights"]!!.jsonObject["pace"]!!
        assertEquals(100, value.jsonPrimitive.content.toInt())
    }
}
