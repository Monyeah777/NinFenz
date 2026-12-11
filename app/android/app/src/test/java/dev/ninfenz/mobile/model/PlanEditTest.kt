package dev.ninfenz.mobile.model

import dev.ninfenz.mobile.core.ModelException
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Assert.fail
import org.junit.Test

/** C3 接线的纯函数：请求体字段名、图节点替换、默认目标。 */
class PlanEditTest {

    private fun graph(): JsonObject = """
        {
          "schema": "nf-pipeline-graph/1",
          "id": "content-assembly-pipeline",
          "version": "1.0.0",
          "nodes": [
            {"id": "N01", "kind": "stage", "title": "素材"},
            {"id": "N02", "kind": "module", "title": "切片",
             "module_ref": {"id": "mod-slice", "version": "1.0.0"}},
            {"id": "N03", "kind": "gate", "title": "交付门"}
          ],
          "edges": []
        }
        """.trimIndent().let { dev.ninfenz.mobile.core.J.parseObject(it, "graph") }

    @Test
    fun replacesOnlyModuleRefAndKeepsOtherFields() {
        val swapped = PlanEdit.replaceModuleInGraph(graph(), "N02", "mod-brief", "1.2.0")
        val node = swapped["nodes"]!!.jsonArray.first { it.jsonObject["id"]!!.jsonPrimitive.content == "N02" }.jsonObject
        assertEquals("mod-brief", node["module_ref"]!!.jsonObject["id"]!!.jsonPrimitive.content)
        assertEquals("1.2.0", node["module_ref"]!!.jsonObject["version"]!!.jsonPrimitive.content)
        assertEquals("切片", node["title"]!!.jsonPrimitive.content)
        // 其它节点原样
        assertEquals(3, swapped["nodes"]!!.jsonArray.size)
        assertFalse(swapped.toString().contains("mod-slice"))
    }

    @Test
    fun inputGraphIsNotMutated() {
        val original = graph()
        PlanEdit.replaceModuleInGraph(original, "N02", "mod-brief", "1.0.0")
        assertTrue(original.toString().contains("mod-slice"))
    }

    @Test
    fun rejectsNonModuleNode() {
        try {
            PlanEdit.replaceModuleInGraph(graph(), "N03", "mod-brief", "1.0.0")
            fail("应当拒绝替换 gate 节点")
        } catch (e: ModelException) {
            assertEquals("NF-ASM-003", e.code)
        }
    }

    @Test
    fun rejectsUnknownNode() {
        try {
            PlanEdit.replaceModuleInGraph(graph(), "N99", "mod-brief", "1.0.0")
            fail("应当拒绝不存在的节点")
        } catch (e: ModelException) {
            assertEquals("NF-ASM-003", e.code)
        }
    }

    @Test
    fun recallRequestCarriesPackRootAndLimit() {
        val req = PlanEdit.recallRequest("写一份简报", "content-assembly-pipeline", "/data/pack", limit = 10)
        assertEquals("写一份简报", req["need"]!!.jsonPrimitive.content)
        assertEquals("content-assembly-pipeline", req["pipeline"]!!.jsonPrimitive.content)
        assertEquals("/data/pack", req["pack_root"]!!.jsonPrimitive.content)
        assertEquals("10", (req["limit"] as JsonPrimitive).content)
        assertNull("没有 assets 就别塞空数组（保持请求字节稳定）", req["assets"])
    }

    @Test
    fun recallRequestWorksWithoutPackRoot() {
        val req = PlanEdit.recallRequest("选题", "p", null)
        assertNull(req["pack_root"])
        assertEquals("10", (req["limit"] as JsonPrimitive).content)
    }

    @Test
    fun planReplaceRequestOmitsEmptyLists() {
        val old = buildJsonObject { put("schema", "nf-assembly-plan/2") }
        val new = buildJsonObject { put("schema", "nf-assembly-plan/2") }
        val bare = PlanEdit.planReplaceRequest(old, new)
        assertNull(bare["edited"])
        assertNull(bare["decisions"])

        val full = PlanEdit.planReplaceRequest(old, new, edited = listOf("S02"),
            decisions = mapOf("S02" to true))
        assertEquals("S02", full["edited"]!!.jsonArray.first().jsonPrimitive.content)
        assertEquals("true", full["decisions"]!!.jsonObject["S02"]!!.jsonPrimitive.content)
    }

    @Test
    fun firstModuleNodePicksFirstModuleStep() {
        val plan = PlanModel.parse(
            """
            {
              "schema": "nf-assembly-plan/2",
              "pipeline": {"id": "demo", "version": "2.0.0", "digest": "${"a".repeat(64)}"},
              "steps": [
                {"id": "S01", "node": "N10", "stage": "N01", "executor": "operation",
                 "weight": 10, "inputs": ["a"], "outputs": ["b"]},
                {"id": "S02", "node": "N11", "stage": "N01", "executor": "module",
                 "module": "mod-brief", "weight": 10, "inputs": ["b"], "outputs": ["c"]}
              ],
              "modules": [{"id": "mod-brief", "version": "1.0.0"}],
              "assets": [], "slots": [],
              "output": {"form": "md", "path": "result.md"},
              "fallback": {"on_failure": "abort", "max_retries": 0},
              "settings": {"seed": 1},
              "granularity": {"module": true, "paragraph": false, "slot": false},
              "provenance": {"graph_digest": "${"a".repeat(64)}", "parent_digest": "",
                             "revision": 0, "author": "ai"},
              "digest": "${"a".repeat(64)}"
            }
            """.trimIndent()
        )
        assertEquals("N11", PlanEdit.firstModuleNode(plan))
    }
}
