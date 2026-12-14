package dev.ninfenz.mobile.share

import org.junit.Assert.assertEquals
import org.junit.Test

class InboxTextMaterialTest {
    private fun entry(id: String, at: Long, processText: String?, vararg texts: String): InboxStore.Entry =
        InboxStore.Entry(
            id = id,
            at = at,
            payload = SharePayload(
                kind = SharePayloadParser.KIND_SEND,
                mime = "text/plain",
                items = texts.map { SharedItem(uri = null, text = it, mime = "text/plain", name = null) },
                processText = processText
            )
        )

    private fun fileEntry(id: String, at: Long, mime: String): InboxStore.Entry =
        InboxStore.Entry(
            id = id,
            at = at,
            payload = SharePayload(
                kind = SharePayloadParser.KIND_SEND,
                mime = mime,
                items = listOf(SharedItem(uri = "file:///share/" + id, text = null, mime = mime, name = id)),
                processText = null
            )
        )

    /** Given 收件箱混合条目 / When 取素材 / Then 只返回有文本的最近 N 条。 */
    @Test
    fun mixedInboxYieldsOnlyRecentTextMaterials() {
        val entries = listOf(
            entry("text-send", 1_000L, null, "普通文本分享"),
            fileEntry("pdf", 2_000L, "application/pdf"),
            entry("process", 3_000L, "划词选中的文本"),
            fileEntry("image", 4_000L, "image/png"),
            entry("blank", 5_000L, "   ", "  ")
        )

        val picked = recentTextMaterials(entries, limit = 5)

        assertEquals(listOf("process", "text-send"), picked.map { it.id })
        assertEquals("划词选中的文本", picked[0].text)
        assertEquals("普通文本分享", picked[1].text)
    }

    @Test
    fun keepsOnlyNewestNTextMaterials() {
        val entries = (1..8).map { entry("t$it", it * 1_000L, "文本 $it") }

        val picked = recentTextMaterials(entries, limit = 5)

        assertEquals(5, picked.size)
        assertEquals(listOf("t8", "t7", "t6", "t5", "t4"), picked.map { it.id })
    }
}
