package dev.ninfenz.mobile.data

import dev.ninfenz.mobile.core.CoreBridge
import dev.ninfenz.mobile.core.CoreResponse
import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

private class SlotFakeBridge : CoreBridge {
    override val backendName = "fake"
    override fun abiVersion() = "nf-app-core/1"
    var sentSpec: JsonObject? = null

    override suspend fun call(op: String, payload: JsonObject): CoreResponse {
        if (op != "zero-slice") return CoreResponse.failure("NF-E-003", "unexpected $op", "fix")
        sentSpec = payload["spec"] as? JsonObject
        return CoreResponse.ok(buildJsonObject {
            put("coverage", 100)
            put("exceptions", JsonArray(emptyList()))
            put("mappings", JsonArray(listOf(
                buildJsonObject {
                    put("from_index", 1); put("from_title", "背景")
                    put("to_id", "SLT-01"); put("to_name", "背景")
                    put("confidence", 92); put("rationale", "标题匹配")
                },
                buildJsonObject {
                    put("from_index", 99); put("from_title", "缺失")
                    put("to_id", "SLT-02"); put("to_name", "目标")
                    put("confidence", 60); put("rationale", "越界")
                }
            )))
        })
    }
}

class SlotFillerTest {
    private fun blocks() = listOf(
        buildJsonObject { put("id", "b_01"); put("type", "heading"); put("text", "背景") },
        buildJsonObject { put("id", "b_02"); put("type", "paragraph"); put("text", "雨夜。") }
    )

    @Test
    fun mapsSlotsToLocalBlockText() = runBlocking {
        val bridge = SlotFakeBridge()
        val result = SlotFiller(bridge).fill(blocks())
        assertEquals(1, result.fills.size)
        assertEquals("SLT-01", result.fills[0].slotId)
        assertEquals(92, result.fills[0].confidence)
        assertEquals("雨夜。", result.fills[0].text)
        assertEquals(100, result.coverage)
        assertTrue(result.accepted)
        // 越界 from_index 取不到文本的映射被丢弃，不算自动填成功
        assertEquals(1, result.fills.size)
    }

    @Test
    fun coverageRecomputedFromDeclaredSlots() {
        // 两个槽位只填成一个 → 覆盖率 50，不满足 80% 线
        val bridge = SlotFakeBridge()
        val spec = buildJsonObject {
            put("id", "s1")
            put("slots", JsonArray(listOf(
                buildJsonObject { put("id", "SLT-01"); put("name", "背景") },
                buildJsonObject { put("id", "SLT-02"); put("name", "目标") }
            )))
        }
        val result = kotlinx.coroutines.runBlocking { SlotFiller(bridge).fill(blocks(), spec) }
        assertEquals(50, result.coverage)
        assertFalse(result.accepted)
    }

    @Test
    fun specIsForwarded() = runBlocking {
        val bridge = SlotFakeBridge()
        val spec = buildJsonObject { put("id", "s1") }
        SlotFiller(bridge).fill(blocks(), spec)
        assertEquals("s1", bridge.sentSpec!!["id"]!!.toString().trim('"'))
    }

    @Test
    fun lowCoverageIsNotAccepted() {
        assertFalse(SlotFillResult(emptyList(), coverage = 40, exceptions = 2).accepted)
    }
}
