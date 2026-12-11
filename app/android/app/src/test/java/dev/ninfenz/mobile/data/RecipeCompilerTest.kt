package dev.ninfenz.mobile.data

import dev.ninfenz.mobile.core.CoreBridge
import dev.ninfenz.mobile.core.CoreResponse
import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

private class RecipeFakeBridge(private val fail: Boolean = false) : CoreBridge {
    override val backendName = "fake"
    override fun abiVersion() = "nf-app-core/1"
    val ops = mutableListOf<String>()
    var lastPayload: JsonObject? = null

    override suspend fun call(op: String, payload: JsonObject): CoreResponse {
        ops += op
        lastPayload = payload
        if (fail) return CoreResponse.failure("NF-E-002", "配方不合法", "fix")
        return when (op) {
            "recipe-validate" -> CoreResponse.ok(
                buildJsonObject { put("schema", "nf-validate-report/1"); put("verdict", "pass") }
            )
            "recipe-compile" -> CoreResponse.ok(
                buildJsonObject { put("schema", "nf-assembly-plan/1") }
            )
            else -> CoreResponse.failure("NF-E-003", "unexpected $op", "fix")
        }
    }
}

class RecipeCompilerTest {
    private fun recipe() = buildJsonObject {
        put("schema", "nf-recipe/1"); put("id", "tutorial"); put("version", "1.0.0")
        put("title", "教程"); put("form", "tutorial")
        put("refs", buildJsonObject {
            put("pack", buildJsonObject { put("id", "p"); put("version", "1.0.0") })
            put("graph", buildJsonObject { put("id", "g"); put("version", "1.0.0") })
            put("spec", buildJsonObject { put("id", "s"); put("version", "1.0.0") })
        })
        put("output_presets", kotlinx.serialization.json.JsonArray(listOf(kotlinx.serialization.json.JsonPrimitive("md"))))
    }

    @Test
    fun validateAndCompileReachCore() = runBlocking {
        val bridge = RecipeFakeBridge()
        val compiler = RecipeCompiler(bridge)
        val report = compiler.validate(recipe())
        assertEquals("pass", report["verdict"]!!.toString().trim('"'))
        val plan = compiler.compile(recipe(), buildJsonObject { })
        assertEquals("nf-assembly-plan/1", plan["schema"]!!.toString().trim('"'))
        assertEquals(listOf("recipe-validate", "recipe-compile"), bridge.ops)
    }

    @Test
    fun compileMergesParamsOverridesBeforeCore() = runBlocking {
        val bridge = RecipeFakeBridge()
        val graph = buildJsonObject {
            put("params", buildJsonObject { put("tone", "calm"); put("pace", 1) })
        }
        val recipe = JsonObject(
            recipe().toMutableMap().apply {
                put("overrides", buildJsonObject {
                    put("params", buildJsonObject { put("tone", "warm") })
                })
            }
        )
        RecipeCompiler(bridge).compile(recipe, graph)
        val params = bridge.lastPayload!!["graph"]!!.jsonObject["params"]!!.jsonObject
        assertEquals("warm", params["tone"]!!.jsonPrimitive.content)
        assertEquals("1", params["pace"]!!.jsonPrimitive.content)
    }

    @Test
    fun coreFailureSurfacesAsException() = runBlocking {
        val compiler = RecipeCompiler(RecipeFakeBridge(fail = true))
        val failed = runCatching { compiler.validate(buildJsonObject { }) }
        assertTrue(failed.isFailure)
    }
}
