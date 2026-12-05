package dev.ninfenz.mobile.data

import dev.ninfenz.mobile.core.CoreBridge
import dev.ninfenz.mobile.core.CoreResponse
import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonArray
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class AgentDiffsTest {
    private class FakeBridge(val reply: JsonObject?) : CoreBridge {
        override val backendName: String = "fake"
        override fun abiVersion(): String? = "nf-app-core/1"
        override suspend fun call(op: String, payload: JsonObject): CoreResponse =
            if (reply == null) CoreResponse.failure("NF-E-002", "x", "x") else CoreResponse.ok(reply)
    }

    @Test
    fun countsBlockChanges() = runBlocking {
        val reply = buildJsonObject {
            put("schema", "nf-draft-diff/1")
            put("changes", buildJsonArray {
                add(buildJsonObject { put("op", "added") })
                add(buildJsonObject { put("op", "changed") })
                add(buildJsonObject { put("op", "changed") })
                add(buildJsonObject { put("op", "removed") })
                add(buildJsonObject { put("op", "moved") })
            })
        }
        val diff = AgentDiffs.summarize(FakeBridge(reply), "d1", buildJsonObject { }, buildJsonObject { })!!
        assertEquals(AgentDraftDiff("d1", 1, 1, 2, 1), diff)
        assertEquals(5, diff.total)
    }

    @Test
    fun failureReturnsNull() = runBlocking {
        assertNull(AgentDiffs.summarize(FakeBridge(null), "d1", buildJsonObject { }, buildJsonObject { }))
    }
}
