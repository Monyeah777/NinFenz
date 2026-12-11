package dev.ninfenz.mobile.data

import java.nio.file.Files
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** A2 V2：段落级溯源（最短包含来源、未匹配照实计数）。 */
class DraftProvenanceTest {

    private fun block(id: String, text: String) = buildJsonObject {
        put("id", id); put("type", "paragraph"); put("text", text)
    }

    private fun source(name: String, text: String) = SourceTextStore.Source(
        digest = "d".repeat(64).take(64).replaceRange(0, 1, name.take(1)),
        name = name,
        text = text,
        at = 1L,
    )

    @Test
    fun attributesBlocksToShortestContainingSource() {
        val long = source("访谈", "访谈全文：第一段内容。第二段内容。还有别的。")
        val short = source("摘录", "第二段内容。")
        val report = DraftProvenance.attribute(
            listOf(block("b_01", "第一段内容。"), block("b_02", "第二段内容。")),
            listOf(long, short)
        )
        assertEquals(2, report.attributed)
        assertEquals("访谈", report.sourceOf("b_01")?.name)
        assertEquals("更短的来源优先", "摘录", report.sourceOf("b_02")?.name)
    }

    @Test
    fun unmatchedBlocksAreCounted() {
        val report = DraftProvenance.attribute(
            listOf(block("b_01", "找不到的段落。"), block("b_02", "  ")),
            listOf(source("素材", "完全不同的内容。"))
        )
        assertEquals(0, report.attributed)
        assertEquals(2, report.unmatched)
        assertNull(report.sourceOf("b_01"))
    }

    @Test
    fun storeRoundTripsAndListsSources() {
        val dir = Files.createTempDirectory("nf-source-text").toFile()
        var tick = 1_000L
        val store = SourceTextStore(dir) { tick++ }
        val saved = store.save("甲", "素材甲正文")!!
        assertEquals(store.digestOf("素材甲正文"), saved.digest)
        val loaded = store.load(saved.digest)!!
        assertEquals("甲", loaded.name)
        assertEquals("素材甲正文", loaded.text)
        store.save("乙", "素材乙正文")
        assertEquals(2, store.all().size)
        assertTrue("最新在前", store.all().first().at >= store.all().last().at)
    }
}
