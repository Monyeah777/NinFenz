package dev.ninfenz.mobile.data

import dev.ninfenz.mobile.core.CoreBridge
import dev.ninfenz.mobile.core.CoreResponse
import java.io.File
import java.nio.file.Files
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put
import kotlinx.coroutines.runBlocking
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

/** A12 跨草稿替换落盘：digest 重算、替换前快照、失败逐篇隔离、当前稿排除。 */
class CrossDraftReplaceServiceTest {

    private class DigestBridge(private val failFor: Set<String> = emptySet()) : CoreBridge {
        val calls = mutableListOf<String>()

        override val backendName = "fake"
        override fun abiVersion() = "nf-core/1"

        override suspend fun call(op: String, payload: JsonObject): CoreResponse {
            calls += op
            if (op != "canonical") {
                return CoreResponse.failure("NF-E-003", "unexpected $op", "test")
            }
            val value = payload["value"] as? JsonObject
                ?: return CoreResponse.failure("NF-E-002", "缺 value", "test")
            val id = value["id"]?.jsonPrimitive?.contentOrNull.orEmpty()
            if (id in failFor) {
                return CoreResponse.failure("NF-E-004", "digest 失败", "test")
            }
            return CoreResponse.ok(buildJsonObject { put("digest", "d_$id") })
        }
    }

    private fun fixture(): File = Files.createTempDirectory("nf-cross-replace").toFile()

    private fun writeDraft(root: File, id: String, vararg texts: String) {
        val folder = File(root, "drafts/$id")
        folder.mkdirs()
        val blocks = texts.mapIndexed { index, text ->
            buildJsonObject {
                put("id", "b_${index + 1}")
                put("type", "paragraph")
                put("text", text)
            }
        }
        File(folder, "draft.json").writeText(
            buildJsonObject {
                put("schema", "nf-draft/1")
                put("id", id)
                put("title", "title-$id")
                put("lang", "zh")
                put("blocks", JsonArray(blocks))
                put("digest", "old_$id")
            }.toString(),
            Charsets.UTF_8
        )
    }

    private fun storedText(root: File, id: String, index: Int = 0): String? {
        val draft = DraftStore(root).load(id) ?: return null
        val block = (draft["blocks"] as? JsonArray)?.getOrNull(index) as? JsonObject ?: return null
        return block["text"]?.jsonPrimitive?.contentOrNull
    }

    @Test
    fun replacesAcrossDraftsAndKeepsPreChangeSnapshot() = runBlocking {
        val root = fixture()
        writeDraft(root, "d1", "alpha alpha")
        writeDraft(root, "d2", "beta")
        val bridge = DigestBridge()
        val service = CrossDraftReplaceService(root, DraftStore(root, bridge))

        val run = service.replaceAll("alpha", "gamma")

        assertEquals(2, run.replaced)
        assertEquals(1, run.draftCount)
        assertTrue(run.failures.isEmpty())
        assertEquals("gamma gamma", storedText(root, "d1"))
        assertEquals("beta", storedText(root, "d2"))
        assertEquals("d_d1", DraftStore(root).load("d1")?.get("digest")?.jsonPrimitive?.content)
        assertEquals(listOf("canonical"), bridge.calls)

        val versions = DraftVersionStore(root).list("d1")
        assertEquals(1, versions.size)
        val snapshot = JsonObject(
            kotlinx.serialization.json.Json.parseToJsonElement(
                File(File(File(root, "drafts/d1"), "versions"), versions[0].id + ".json")
                    .readText(Charsets.UTF_8)
            ).jsonObject
        )
        val snapshotBlock = (snapshot["blocks"] as? JsonArray)?.getOrNull(0) as? JsonObject
        assertEquals("alpha alpha", snapshotBlock?.get("text")?.jsonPrimitive?.contentOrNull)
    }

    @Test
    fun currentDraftIsExcluded() = runBlocking {
        val root = fixture()
        writeDraft(root, "d1", "alpha")
        writeDraft(root, "d2", "alpha")
        val service = CrossDraftReplaceService(root, DraftStore(root, DigestBridge()))

        val run = service.replaceAll("alpha", "beta", excludeDraftId = "d1")

        assertEquals(1, run.draftCount)
        assertEquals("alpha", storedText(root, "d1"))
        assertEquals("beta", storedText(root, "d2"))
        assertTrue(DraftVersionStore(root).list("d1").isEmpty())
    }

    @Test
    fun digestFailureLeavesDraftUntouchedAndSkipsSnapshot() = runBlocking {
        val root = fixture()
        writeDraft(root, "d1", "alpha")
        writeDraft(root, "d2", "alpha")
        val service = CrossDraftReplaceService(root, DraftStore(root, DigestBridge(failFor = setOf("d1"))))

        val run = service.replaceAll("alpha", "beta")

        assertEquals(1, run.draftCount)
        assertEquals(1, run.failures.size)
        assertEquals("d1", run.failures[0].first)
        assertEquals("alpha", storedText(root, "d1"))
        assertEquals("beta", storedText(root, "d2"))
        assertTrue(DraftVersionStore(root).list("d1").isEmpty())
        assertFalse(DraftVersionStore(root).list("d2").isEmpty())
    }

    @Test
    fun noMatchWritesNothing() = runBlocking {
        val root = fixture()
        writeDraft(root, "d1", "alpha")
        val bridge = DigestBridge()
        val service = CrossDraftReplaceService(root, DraftStore(root, bridge))

        val run = service.replaceAll("zzz", "beta")

        assertTrue(run.docs.isEmpty())
        assertEquals(0, run.replaced)
        assertTrue(bridge.calls.isEmpty())
        assertTrue(DraftVersionStore(root).list("d1").isEmpty())
    }

    @Test
    fun emptyQueryShortCircuits() = runBlocking {
        val root = fixture()
        writeDraft(root, "d1", "alpha")
        val service = CrossDraftReplaceService(root, DraftStore(root, DigestBridge()))
        val run = service.replaceAll("", "beta")
        assertTrue(run.docs.isEmpty())
        assertEquals("alpha", storedText(root, "d1"))
    }
}
