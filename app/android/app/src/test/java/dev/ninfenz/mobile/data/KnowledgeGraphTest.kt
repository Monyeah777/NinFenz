package dev.ninfenz.mobile.data

import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

/** C5 V2：个人知识图谱（草稿→素材→标签、草稿→项目；只连已存在关系）。 */
class KnowledgeGraphTest {

    private fun draft(id: String, project: String?, assetIds: List<String>) = buildJsonObject {
        put("schema", "nf-draft/1"); put("id", id); put("title", "草稿 $id")
        if (project != null) put("project_id", project)
        put("blocks", JsonArray(assetIds.mapIndexed { index, assetId ->
            buildJsonObject {
                put("id", "b_$index"); put("type", "image"); put("text", "图")
                put("source_refs", JsonArray(listOf(buildJsonObject {
                    put("asset_id", assetId); put("digest", "0".repeat(64))
                })))
            }
        }))
    }

    private fun asset(id: String, tags: List<String>) =
        Asset(id = id, kind = "image", name = "素材 $id", digest = "a".repeat(64), size = 1, tags = tags)

    @Test
    fun linksDraftsToAssetsProjectsAndTags() {
        val graph = KnowledgeGraph.build(
            drafts = listOf(draft("d1", "p1", listOf("a1", "a2"))),
            assets = listOf(asset("a1", listOf("封面")), asset("a2", emptyList()))
        )
        val nodeIds = graph.nodes.map { it.id }.toSet()
        assertTrue("draft:d1" in nodeIds)
        assertTrue("asset:a1" in nodeIds)
        assertTrue("tag:封面" in nodeIds)
        assertTrue("project:p1" in nodeIds)
        assertTrue(graph.edges.any { it.from == "draft:d1" && it.to == "asset:a1" && it.kind == "cites" })
        assertTrue(graph.edges.any { it.from == "asset:a1" && it.to == "tag:封面" })
        assertTrue(graph.edges.any { it.from == "draft:d1" && it.to == "project:p1" })
        assertEquals("不认识的素材不连边（不编造关系）", 0,
            graph.edges.count { it.to == "asset:缺省" })
    }

    @Test
    fun topNodesAreByDegreeAndDeterministic() {
        val graph = KnowledgeGraph.build(
            drafts = listOf(draft("d1", null, listOf("a1")), draft("d2", null, listOf("a1"))),
            assets = listOf(asset("a1", listOf("常用")), asset("a9", emptyList()))
        )
        val top = graph.top(3)
        assertEquals("asset:a1", top.first().first.id)
        assertEquals(top, graph.top(3))
        assertEquals(0, KnowledgeGraph.build(emptyList(), emptyList()).top(3).size)
    }

    @Test
    fun emptyGraphIsSafe() {
        val graph = KnowledgeGraph.build(emptyList(), emptyList())
        assertTrue(graph.isEmpty)
        assertTrue(graph.edges.isEmpty())
    }
}
