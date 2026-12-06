package dev.ninfenz.mobile.data

import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

/** A4 V2：块级 Merkle DAG（只在该块变化时连边；头/根确定）。 */
class DraftMerkleDagTest {

    private fun block(id: String, text: String) = buildJsonObject {
        put("id", id); put("type", "paragraph"); put("text", text)
    }

    private fun snapshot(vararg blocks: kotlinx.serialization.json.JsonObject) = JsonArray(blocks.toList())

    @Test
    fun unchangedSnapshotsDoNotGrowOrRewire() {
        val a = block("b_01", "甲")
        val b = block("b_02", "乙")
        val dag = DraftMerkleDag.build(listOf(snapshot(a, b), snapshot(a, b)))
        assertEquals("未变的块不产生新节点", 2, dag.nodes.size)
        assertTrue("未变不连边", dag.edges.isEmpty())
        assertEquals(2, dag.heads.size)
    }

    @Test
    fun changedBlockGetsChainAndRootMoves() {
        val first = DraftMerkleDag.build(listOf(snapshot(block("b_01", "甲"), block("b_02", "乙"))))
        val dag = DraftMerkleDag.build(listOf(
            snapshot(block("b_01", "甲"), block("b_02", "乙")),
            snapshot(block("b_01", "甲"), block("b_02", "乙改")),
            snapshot(block("b_01", "甲改"), block("b_02", "乙改")),
        ))
        assertEquals("两次改动 → 4 个节点", 4, dag.nodes.size)
        assertEquals(2, dag.edges.size)
        assertTrue("边只连同一块", dag.edges.all { it.from.startsWith(it.blockId + "@") && it.to.startsWith(it.blockId + "@") })
        assertTrue("根应随内容变", dag.root != first.root)
        assertEquals("b_02", dag.edges[0].blockId)
        assertEquals(2, dag.heads.size)
    }

    @Test
    fun rootIsOrderIndependentButContentSensitive() {
        val x = DraftMerkleDag.build(listOf(snapshot(block("b_01", "甲"), block("b_02", "乙")))).root
        val y = DraftMerkleDag.build(listOf(snapshot(block("b_02", "乙"), block("b_01", "甲")))).root
        assertEquals("头按 id 排序后取根，不受块顺序影响", x, y)
        val z = DraftMerkleDag.build(listOf(snapshot(block("b_01", "甲"), block("b_02", "丙")))).root
        assertTrue("内容变则根变", x != z)
    }

    @Test
    fun collaborationBaseCarriesHeadsAndRoot() {
        val draft = buildJsonObject {
            put("schema", "nf-draft/1"); put("id", "d_01")
            put("blocks", JsonArray(listOf(block("b_01", "甲"))))
        }
        val base = CollaborationBase.fromDraft(draft)
        assertEquals("d_01", base.draftId)
        assertEquals(1, base.heads.size)
        assertEquals(64, base.root.length)
        assertEquals("nf-collab-base/1", base.toJson()["schema"]!!.toString().trim('"'))
    }
}
