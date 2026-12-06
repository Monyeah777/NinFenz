package dev.ninfenz.mobile.data

import dev.ninfenz.mobile.core.CoreBridge
import dev.ninfenz.mobile.core.CoreResponse
import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

private class SeriesFakeBridge(private val fail: Boolean = false) : CoreBridge {
    override val backendName = "fake"
    override fun abiVersion() = "nf-app-core/1"
    var seen: JsonObject? = null

    override suspend fun call(op: String, payload: JsonObject): CoreResponse {
        if (op != "series-plan") return CoreResponse.failure("NF-E-003", "unexpected $op", "fix")
        seen = payload
        if (fail) return CoreResponse.failure("NF-E-002", "series 失败", "fix")
        return CoreResponse.ok(buildJsonObject {
            put("schema", "nf-series/1")
            put("id", "s_demo")
            put("title", payload["title"]!!.jsonPrimitive.content)
            put("inputs", payload["inputs"] ?: JsonArray(emptyList()))
            put("jobs", JsonArray(emptyList()))
            put("digest", "a".repeat(64))
        })
    }
}

class SeriesCreatorTest {
    @Test
    fun sendsTrimmedLabelsAndPreset() = runBlocking {
        val bridge = SeriesFakeBridge()
        val (json, failed) = SeriesCreator(bridge).create(
            title = " 系列A ",
            labels = listOf(" 一 ", "", "二"),
            preset = "report"
        )
        assertNull(failed)
        assertEquals("s_demo", json!!["id"]!!.jsonPrimitive.content)
        assertEquals("系列A", bridge.seen!!["title"]!!.jsonPrimitive.content)
        assertEquals("report", bridge.seen!!["output_preset"]!!.jsonPrimitive.content)
        assertEquals(
            listOf("一", "二"),
            bridge.seen!!["inputs"]!!.jsonArray.map { it.jsonPrimitive.content }
        )
    }

    @Test
    fun sendsRecipeIdWhenProvided() = runBlocking {
        val bridge = SeriesFakeBridge()
        SeriesCreator(bridge).create("系列R", listOf("一"), recipeId = " r_1 ")
        assertEquals("r_1", bridge.seen!!["recipe_id"]!!.jsonPrimitive.content)

        val noRecipe = SeriesFakeBridge()
        SeriesCreator(noRecipe).create("系列N", listOf("一"))
        assertTrue("没给配方就不要写 recipe_id", noRecipe.seen!!["recipe_id"] == null)
    }

    @Test
    fun blankTitleOrNoInputsFailsBeforeCore() = runBlocking {
        val bridge = SeriesFakeBridge()
        val (a, failedA) = SeriesCreator(bridge).create(" ", listOf("一"))
        assertNull(a)
        assertTrue(failedA!!.contains("标题"))
        val (b, failedB) = SeriesCreator(bridge).create("系列", listOf(" ", ""))
        assertNull(b)
        assertTrue(failedB!!.contains("输入"))
        assertNull(bridge.seen)
    }

    @Test
    fun coreFailureSurfaces() = runBlocking {
        val (json, failed) = SeriesCreator(SeriesFakeBridge(fail = true)).create("系列", listOf("一"))
        assertNull(json)
        assertTrue(failed!!.contains("series 失败"))
    }
}
