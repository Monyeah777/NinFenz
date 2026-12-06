package dev.ninfenz.mobile.data

import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

/** B6 V2：语义近重复 + 冲突图（纯逻辑）。 */
class MergeSemanticsTest {

    private fun block(id: String, text: String) = buildJsonObject {
        put("id", id); put("type", "paragraph"); put("text", text)
    }

    @Test
    fun findsNearDuplicatesButNotUnrelatedParagraphs() {
        val base = "夜里的灯灭了，她站在门口，听见风从楼道尽头涌上来，手里还攥着那把钥匙。"
        val near = "夜里的灯灭了，她站在门口，听见风从楼道尽头涌上来，手里攥着那把旧钥匙。"
        val unrelated = "第二天清晨，城里开始下雨，街角的早餐铺照常开门。"
        val pairs = SemanticDuplicates.nearDuplicates(
            listOf(block("b_01", base), block("b_02", near), block("b_03", unrelated))
        )
        assertTrue("应找到 b_01/b_02 近重复", pairs.any { it.first == "b_01" && it.second == "b_02" })
        assertTrue("不相关的段落不该成对", pairs.none { it.first == "b_03" || it.second == "b_03" })
        assertTrue(pairs.all { it.similarity >= SemanticDuplicates.DEFAULT_THRESHOLD })
    }

    @Test
    fun shortParagraphsAreIgnored() {
        val pairs = SemanticDuplicates.nearDuplicates(
            listOf(block("b_01", "灯灭了"), block("b_02", "灯灭"))
        )
        assertTrue("过短不判（避免把标题/短句误判重复）", pairs.isEmpty())
    }

    @Test
    fun conflictGraphBuildsBlockToSideNodesAndEdges() {
        val conflicts = listOf(
            MergeConflict("b_01", "changed", "我们的甲", "他们的甲", null),
            MergeConflict("b_02", "changed", "我们的乙", "他们的乙", null)
        )
        val graph = ConflictGraph.build(conflicts)
        assertEquals(6, graph.nodes.size)
        assertEquals(4, graph.edges.size)
        assertTrue(graph.nodes.any { it.id == "blk:b_01" && it.kind == "block" })
        assertTrue(graph.edges.any { it.from == "blk:b_01" && it.to == "ours:b_01" })
        assertTrue(graph.edges.any { it.from == "blk:b_01" && it.to == "theirs:b_01" })
        // 同输入同输出
        assertEquals(graph, ConflictGraph.build(conflicts))
        assertEquals(0, ConflictGraph.build(emptyList()).nodes.size)
    }
}
