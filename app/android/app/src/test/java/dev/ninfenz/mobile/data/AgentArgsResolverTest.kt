package dev.ninfenz.mobile.data

import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonArray
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class AgentArgsResolverTest {
    private fun result(): Map<String, JsonObject> = mapOf(
        "s1" to buildJsonObject {
            put("id", "d1")
            put("outline", buildJsonArray {
                add(buildJsonObject { put("title", "一"); put("block_ids", buildJsonArray { add(JsonPrimitive("b1")) }) })
            })
        }
    )

    @Test
    fun resolvesScalarAndNestedRefs() {
        val args = buildJsonObject {
            put("draft_id", ref("s1", "id"))
            put("outline", ref("s1", "outline"))
            put("title", "x")
        }
        val resolved = AgentArgsResolver.resolve(args, result())
        assertTrue(resolved.missing.isEmpty())
        assertEquals("d1", resolved.args["draft_id"]!!.jsonPrimitive.content)
        val outline = resolved.args["outline"] as JsonArray
        assertEquals("一", (outline[0] as JsonObject)["title"]!!.jsonPrimitive.content)
    }

    @Test
    fun resolvesArrayIndexAndNestedObjects() {
        val args = buildJsonObject {
            put("first", ref("s1", "outline.0.title"))
            put("nested", buildJsonObject { put("draft", ref("s1", "id")) })
            put("list", buildJsonArray { add(ref("s1", "id")); add(JsonPrimitive("keep")) })
        }
        val resolved = AgentArgsResolver.resolve(args, result())
        assertTrue(resolved.missing.isEmpty())
        assertEquals("一", resolved.args["first"]!!.jsonPrimitive.content)
        assertEquals("d1", (resolved.args["nested"] as JsonObject)["draft"]!!.jsonPrimitive.content)
        val list = resolved.args["list"] as JsonArray
        assertEquals("d1", list[0].jsonPrimitive.content)
        assertEquals("keep", list[1].jsonPrimitive.content)
    }

    @Test
    fun missingStepAndPathAreReported() {
        val args = buildJsonObject {
            put("a", ref("s9", "id"))
            put("b", ref("s1", "nope"))
        }
        val resolved = AgentArgsResolver.resolve(args, result())
        assertEquals(2, resolved.missing.size)
        assertTrue(resolved.missing.any { it.contains("s9") })
        assertTrue(resolved.missing.any { it.contains("nope") })
    }

    @Test
    fun plainValuesPassThrough() {
        val resolved = AgentArgsResolver.resolve(buildJsonObject { put("n", 3) }, emptyMap())
        assertEquals(0, resolved.missing.size)
        assertEquals("3", resolved.args["n"]!!.jsonPrimitive.content)
    }
}
