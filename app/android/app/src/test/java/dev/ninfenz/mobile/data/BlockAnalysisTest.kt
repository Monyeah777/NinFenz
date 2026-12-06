package dev.ninfenz.mobile.data

import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

/** D3 V2：块级分片分析与整段分析结果一致，且确实按帧分片。 */
class BlockAnalysisTest {

    private fun block(id: String, type: String, text: String, level: Int? = null) = buildJsonObject {
        put("id", id); put("type", type); put("text", text)
        if (level != null) put("level", level)
    }

    private fun fixture(): Pair<List<OutlineItem>, List<JsonObject>> {
        val blocks = mutableListOf<JsonObject>()
        val items = mutableListOf<OutlineItem>()
        repeat(10) { s ->
            val ids = mutableListOf<String>()
            val headingId = "b_%03d".format(s * 50)
            ids += headingId
            blocks += block(headingId, "heading", "第 $s 节", 1)
            repeat(49) { i ->
                val id = "b_%03d".format(s * 50 + i + 1)
                ids += id
                // 第 3 节故意留空（只有标题），验证「未写」判定
                blocks += if (s == 3) block(id, "paragraph", "   ") else block(id, "paragraph", "第 $s 节正文 $i")
            }
            items += OutlineItem("o_$s", "第 $s 节", 1, ids)
        }
        return items to blocks
    }

    @Test
    fun chunkedAnalysisMatchesWholeScan() = runBlocking {
        val (items, blocks) = fixture()
        val frames = FrameBudget(blocksPerFrame = 100, yieldFrame = {})
        val analysis = BlockAnalysis.analyze(items, blocks, frames)
        val expected = OutlineCoverageCalculator.compute(items, blocks)

        assertEquals("分片与整段的覆盖率标记必须一致", expected.writtenFlags, analysis.coverage.writtenFlags)
        assertEquals("分片与整段的覆盖权重必须一致", expected.weights, analysis.coverage.weights)
        assertEquals("空节应判未写", false, analysis.coverage.writtenFlags[3])
        assertTrue("应按每帧 100 块分片（500 块 × 2 趟 = 10 帧）", analysis.frames >= 10)

        val sections = items.map { OutlineSection(it.title, it.blockIds) }
        val lengths = blocks.associate { it.blockId() to it.text().length }
        assertEquals("均衡度与整段算法一致", OutlineSolver.balance(sections, lengths), analysis.balance)
    }

    @Test
    fun emptyInputsAreCheapAndSafe() = runBlocking {
        val empty = BlockAnalysis.analyze(emptyList(), emptyList())
        assertEquals(0, empty.frames)
        assertEquals(0, empty.coverage.total)

        val (items, _) = fixture()
        val noBlocks = BlockAnalysis.analyze(items, emptyList())
        assertEquals(items.size, noBlocks.coverage.total)
        assertEquals(items.size, noBlocks.coverage.writtenFlags.count { !it })
    }

    @Test
    fun frameBudgetSplitsByBlockCount() = runBlocking {
        var chunks = 0
        val frames = FrameBudget(blocksPerFrame = 7, yieldFrame = {}).eachChunk(20) { chunks++ }
        assertEquals(3, frames)
        assertEquals(3, chunks)
        assertEquals(0, FrameBudget().eachChunk(0) { chunks++ })
    }
}
