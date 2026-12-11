package dev.ninfenz.mobile.data

import dev.ninfenz.mobile.core.CoreBridge
import dev.ninfenz.mobile.core.CoreResponse
import java.nio.file.Files
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** 可计数的假 core：只实现 B3 节重算用到的 quick-assemble / assemble。 */
private class SectionBridge : CoreBridge {
    override val backendName = "fake"
    override fun abiVersion() = "nf-app-core/1"
    val calls = mutableListOf<String>()

    override suspend fun call(op: String, payload: JsonObject): CoreResponse {
        calls += op
        return when (op) {
            "quick-assemble" -> CoreResponse.ok(
                buildJsonObject {
                    put("markdown", "# 成品\n\n## 开场\n\n旧文")
                    put("plan", buildJsonObject { put("schema", "nf-assembly-plan/1") })
                    put("spec", buildJsonObject {
                        put("schema", "nf-md-spec/1")
                        put("heading_level", 2)
                        put("sections", JsonArray(listOf(buildJsonObject {
                            put("id", "SEC-01"); put("title", "开场"); put("level", 1)
                        })))
                        put("slots", JsonArray(listOf(buildJsonObject { put("id", "SLT-01") })))
                    })
                }
            )
            "assemble" -> CoreResponse.ok(buildJsonObject { put("markdown", "# 成品\n\n## 开场\n\n新文") })
            else -> CoreResponse.failure("NF-E-003", "unknown op $op", "fix")
        }
    }
}

class DraftEditorSectionCacheTest {

    private fun session(): Triple<DraftEditorSession, SectionBridge, SectionCacheStore> {
        val dir = Files.createTempDirectory("nf-section-session").toFile()
        val bridge = SectionBridge()
        val store = DraftStore(dir, bridge)
        store.save(
            buildJsonObject {
                put("schema", "nf-draft/1"); put("id", "d_cache"); put("title", "缓存草稿")
                put("lang", "zh")
                put("blocks", JsonArray(listOf(
                    buildJsonObject { put("id", "b_01"); put("type", "heading"); put("level", 1); put("text", "开场") },
                    buildJsonObject { put("id", "b_02"); put("type", "paragraph"); put("text", "旧文") }
                )))
                put("outline", JsonArray(listOf(buildJsonObject {
                    put("id", "o_01"); put("title", "开场"); put("level", 1)
                    put("block_ids", JsonArray(listOf(
                        kotlinx.serialization.json.JsonPrimitive("b_01"),
                        kotlinx.serialization.json.JsonPrimitive("b_02")
                    )))
                })))
                put("digest", "0".repeat(64))
            }
        )
        val cache = SectionCacheStore(dir)
        val session = DraftEditorSession(
            store = store,
            recovery = EditorRecoveryStore(dir),
            scope = CoroutineScope(Dispatchers.Unconfined),
            journalDispatcher = Dispatchers.Unconfined,
            sectionCache = cache,
        ).also { it.open("d_cache") }
        return Triple(session, bridge, cache)
    }

    @Test
    fun unchangedSectionReusesCachedBytesWithoutCallingCore() = runBlocking {
        val (session, bridge, _) = session()
        val (first, error) = session.assembleSection("SEC-01")
        assertNull(error)
        assertNotNull(first)
        assertEquals("# 成品\n\n## 开场\n\n新文", first!!.markdown)
        assertEquals(false, first.reused)
        val callsAfterFirst = bridge.calls.size
        assertTrue(callsAfterFirst >= 2)

        val (second, secondError) = session.assembleSection("SEC-01")
        assertNull(secondError)
        assertEquals("内容未变必须复用", true, second!!.reused)
        assertEquals("命中缓存不应再调 core", callsAfterFirst, bridge.calls.size)

        // 改一个源块 → 摘要失效 → 重新调 core 且 reused=false
        session.setText("b_02", "改了")
        session.endTextEdit()
        val (third, thirdError) = session.assembleSection("SEC-01")
        assertNull(thirdError)
        assertEquals(false, third!!.reused)
        assertTrue(bridge.calls.size > callsAfterFirst)
    }
}
