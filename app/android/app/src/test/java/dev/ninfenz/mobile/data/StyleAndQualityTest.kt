package dev.ninfenz.mobile.data

import dev.ninfenz.mobile.core.CoreBridge
import dev.ninfenz.mobile.core.CoreResponse
import java.nio.file.Files
import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.put
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class StyleStoreTest {
    @Test
    fun saveListRoundTripKeepsGlossaryAndBanned() {
        val dir = Files.createTempDirectory("nf-style").toFile()
        val store = StyleStore(dir)
        val profile = StyleProfile(
            id = StyleProfile.styleId("克制说明文"),
            name = "克制说明文",
            maxSentence = 40,
            banned = listOf("赋能", "闭环"),
            glossary = listOf("草稿" to listOf("底稿", "初稿"))
        )
        store.save(profile)
        val loaded = store.list()
        assertEquals(1, loaded.size)
        assertEquals("克制说明文", loaded[0].name)
        assertEquals(40, loaded[0].maxSentence)
        assertEquals(listOf("赋能", "闭环"), loaded[0].banned)
        assertEquals(listOf("底稿", "初稿"), loaded[0].glossary[0].second)
        assertTrue(loaded[0].id.startsWith("st_"))
        // id 必须是 schema 允许的字符集
        assertTrue(loaded[0].id.matches(Regex("^st_[a-z0-9][a-z0-9-]{1,62}$")))
    }

    @Test
    fun parseRejectsBlankName() {
        assertEquals(null, StyleProfile.parse(buildJsonObject { put("id", "st_x") }))
    }

    @Test
    fun toJsonOmitsEmptyFields() {
        val json = StyleProfile("st_a", "极简").toJson()
        assertTrue(json["banned"] == null)
        assertTrue(json["glossary"] == null)
        assertEquals("极简", (json["name"] as kotlinx.serialization.json.JsonPrimitive).content)
    }
}

class QualityReportTest {
    @Test
    fun parsesIssuesAndCounts() {
        val report = buildJsonObject {
            put("schema", "nf-quality-lite/1")
            put(
                "issues",
                JsonArray(listOf(
                    buildJsonObject {
                        put("code", "QL-001"); put("severity", "warn"); put("kind", "readability")
                        put("block_id", "b_02"); put("message", "句子偏长")
                    }
                ))
            )
            put("counts", buildJsonObject { put("error", 0); put("warn", 1); put("info", 0) })
            put("blocking", false)
        }
        val issues = QualityReport.parse(report)
        assertEquals(1, issues.size)
        assertEquals("QL-001", issues[0].code)
        assertEquals("b_02", issues[0].blockId)
        assertEquals(Triple(0, 1, 0), QualityReport.counts(report))
    }

    @Test
    fun missingIssuesIsEmpty() {
        assertTrue(QualityReport.parse(buildJsonObject { }).isEmpty())
        assertEquals(Triple(0, 0, 0), QualityReport.counts(buildJsonObject { }))
    }
}

private class QualityFakeBridge : CoreBridge {
    override val backendName = "fake"
    override fun abiVersion() = "nf-app-core/1"
    val payloads = mutableListOf<JsonObject>()

    override suspend fun call(op: String, payload: JsonObject): CoreResponse {
        payloads += payload
        val report = buildJsonObject {
            put("schema", "nf-quality-lite/1")
            put("issues", JsonArray(listOf(
                buildJsonObject {
                    put("code", "QL-003"); put("severity", "warn"); put("kind", "style")
                    put("message", "出现禁词")
                }
            )))
            put("counts", buildJsonObject { put("error", 0); put("warn", 1); put("info", 0) })
            put("blocking", false)
        }
        return CoreResponse.ok(report)
    }
}

class DraftEditorQualityTest {
    @Test
    fun qualityCheckSendsStyleAndParsesIssues() = runBlocking {
        val dir = Files.createTempDirectory("nf-quality").toFile()
        val bridge = QualityFakeBridge()
        val store = DraftStore(dir, bridge)
        store.save(
            buildJsonObject {
                put("schema", "nf-draft/1"); put("id", "d_q"); put("title", "质量草稿"); put("lang", "zh")
                put("blocks", JsonArray(listOf(
                    buildJsonObject { put("id", "b_01"); put("type", "paragraph"); put("text", "要赋能") }
                )))
                put("digest", "0".repeat(64))
            }
        )
        val session = DraftEditorSession(
            store,
            EditorRecoveryStore(dir),
            kotlinx.coroutines.CoroutineScope(kotlinx.coroutines.Dispatchers.Unconfined),
            debounceMs = 0,
            journalDispatcher = kotlinx.coroutines.Dispatchers.Unconfined
        )
        assertTrue(session.open("d_q"))
        val (issues, error) = session.qualityCheck(
            StyleProfile("st_a", "克制", banned = listOf("赋能"))
        )
        assertEquals(1, issues.size)
        assertEquals(null, error)
        assertEquals("QL-003", issues[0].code)
        val sentStyle = bridge.payloads.last()["style"] as JsonObject
        assertEquals("克制", (sentStyle["name"] as kotlinx.serialization.json.JsonPrimitive).content)
    }
}
