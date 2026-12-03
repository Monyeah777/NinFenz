package dev.ninfenz.mobile.data

import dev.ninfenz.mobile.core.CoreBridge
import dev.ninfenz.mobile.core.CoreResponse
import java.nio.file.Files
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** 内存版 core：variant-build 与 draft-create(blocks)。 */
private class VariantFakeBridge(private val fail: Boolean = false) : CoreBridge {
    override val backendName = "fake"
    override fun abiVersion() = "nf-app-core/1"
    val calls = mutableListOf<String>()

    override suspend fun call(op: String, payload: JsonObject): CoreResponse {
        calls += op
        if (fail) return CoreResponse.failure("NF-E-003", "变体失败", "fix")
        return when (op) {
            "variant-build" -> CoreResponse.ok(set())
            "draft-create" -> CoreResponse.ok(
                buildJsonObject {
                    put("schema", "nf-draft/1")
                    put("id", "d_copy")
                    put("title", payload["title"]?.jsonPrimitive?.content ?: "变体")
                    put("lang", "zh")
                    put("blocks", payload["blocks"] ?: JsonArray(emptyList()))
                    put("digest", "3".repeat(64))
                }
            )
            else -> CoreResponse.failure("NF-E-003", "unknown op $op", "fix")
        }
    }

    private fun set() = buildJsonObject {
        put("schema", "nf-variant/1")
        put("id", "v_01")
        put("base_draft", "d_variant")
        put("base_digest", "0".repeat(64))
        put("variants", JsonArray(listOf(summary(), cards())))
        put("digest", "4".repeat(64))
    }

    private fun summary() = buildJsonObject {
        put("id", "var_01")
        put("kind", "summary")
        put("title", "摘要")
        put("chars", 12)
        put("digest", "5".repeat(64))
        put("blocks", JsonArray(listOf(
            block("b_vs01", "heading", "摘要"),
            block("b_vs02", "paragraph", "一段摘要。")
        )))
    }

    private fun cards() = buildJsonObject {
        put("id", "var_02")
        put("kind", "cards")
        put("title", "卡片")
        put("chars", 8)
        put("digest", "6".repeat(64))
        put("blocks", JsonArray(listOf(block("b_vc01", "paragraph", "一张卡片。"))))
    }

    private fun block(id: String, type: String, text: String) = buildJsonObject {
        put("id", id); put("type", type); put("text", text)
    }
}

class DraftEditorVariantTest {
    private fun seed(store: DraftStore) {
        store.save(
            buildJsonObject {
                put("schema", "nf-draft/1"); put("id", "d_variant"); put("title", "变体草稿")
                put("lang", "zh")
                put("blocks", JsonArray(listOf(
                    buildJsonObject { put("id", "b_01"); put("type", "paragraph"); put("text", "第一段") }
                )))
                put("digest", "0".repeat(64))
            }
        )
    }

    private fun sessionOf(store: DraftStore, recovery: EditorRecoveryStore): DraftEditorSession {
        val session = DraftEditorSession(
            store,
            recovery,
            CoroutineScope(Dispatchers.Unconfined),
            debounceMs = 0,
            journalDispatcher = Dispatchers.Unconfined
        )
        assertTrue(session.open("d_variant"))
        return session
    }

    private fun fixture(fail: Boolean = false): Triple<DraftStore, EditorRecoveryStore, VariantFakeBridge> {
        val dir = Files.createTempDirectory("nf-variant").toFile()
        val bridge = VariantFakeBridge(fail)
        val store = DraftStore(dir, bridge)
        seed(store)
        return Triple(store, EditorRecoveryStore(dir), bridge)
    }

    @Test
    fun buildVariantsParsesForms() = runBlocking {
        val (store, recovery, bridge) = fixture()
        val session = sessionOf(store, recovery)
        val (variants, error) = session.buildVariants(listOf("summary", "cards"))
        assertNull(error)
        assertEquals(listOf("summary", "cards"), variants.map { it.kind })
        assertEquals(12, variants[0].chars)
        assertEquals("一段摘要。", VariantOps.preview(variants[0]).last())
        assertTrue(bridge.calls.contains("variant-build"))
    }

    @Test
    fun buildVariantsFailureKeepsDraft() = runBlocking {
        val (store, recovery, _) = fixture(fail = true)
        val session = sessionOf(store, recovery)
        val (variants, error) = session.buildVariants(listOf("summary"))
        assertTrue(variants.isEmpty())
        assertNotNull(error)
        assertEquals(1, store.load("d_variant")!!["blocks"]!!.jsonArray.size)
    }

    @Test
    fun saveVariantAsDraftCreatesCopyWithoutTouchingCurrent() = runBlocking {
        val (store, recovery, _) = fixture()
        val session = sessionOf(store, recovery)
        val (variants, _) = session.buildVariants(listOf("summary"))
        val id = session.saveVariantAsDraft(variants[0])
        assertEquals("d_copy", id)
        val copy = store.load("d_copy")!!
        assertEquals(2, copy["blocks"]!!.jsonArray.size)
        assertEquals("摘要", copy["title"]!!.jsonPrimitive.content)
        // 原草稿不动
        assertEquals(1, store.load("d_variant")!!["blocks"]!!.jsonArray.size)
    }
}
