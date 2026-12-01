package dev.ninfenz.mobile.model

import dev.ninfenz.mobile.core.J
import dev.ninfenz.mobile.core.ModelException
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Assert.fail
import org.junit.Test

/** 管线图双版本：v1 老图照旧能开，v2 图能开且能原样回写（gate/op 不丢）。 */
class PipelineGraphV2Test {

    private fun v2(): String = """
        {
          "schema": "nf-pipeline-graph/2",
          "id": "content-assembly-pipeline",
          "version": "2.0.0",
          "title": "内容装配管线",
          "mode": "pro",
          "nodes": [
            {"id": "N01", "kind": "stage", "title": "素材", "ports": {"in": [], "out": ["text"]}},
            {"id": "N02", "kind": "module", "title": "切片",
             "module_ref": {"id": "mod-slice", "version": "1.0.0"},
             "ports": {"in": ["text"], "out": ["sections"]}},
            {"id": "N03", "kind": "operation", "title": "编译提示词", "op": "prompt-compile",
             "ports": {"in": ["sections"], "out": ["prompt"]}},
            {"id": "N04", "kind": "gate", "title": "交付门",
             "gate": {"prompt": "确认可交付？", "block_on": "always"},
             "ports": {"in": ["prompt"], "out": ["deliverable"]}}
          ],
          "edges": [],
          "weights": {"N01": 20},
          "params": {},
          "settings": {"required_stages": ["N01"], "seed": 42}
        }
    """.trimIndent()

    @Test
    fun parsesV2WithGateAndOperation() {
        val g = GraphModel.parse(v2())
        assertEquals(GraphModel.SCHEMA_V2, g.schema)
        assertEquals("确认可交付？", g.nodes.first { it.id == "N04" }.gatePrompt)
        assertEquals("always", g.nodes.first { it.id == "N04" }.gateBlockOn)
        assertEquals("prompt-compile", g.nodes.first { it.id == "N03" }.op)
        assertNull(g.nodes.first { it.id == "N01" }.op)
    }

    @Test
    fun roundTripsV2WithoutLosingFields() {
        val g = GraphModel.parse(v2())
        val back = J.parseObject(GraphModel.toJson(g).toString(), "graph")
        assertEquals(GraphModel.SCHEMA_V2, back["schema"]!!.jsonPrimitive.content)
        val gate = back["nodes"]!!.let { nodes ->
            nodes.toString()
        }
        assertTrue("gate 块要写回去：$gate", gate.contains("block_on"))
        assertTrue("operation 的 op 要写回去：$gate", gate.contains("prompt-compile"))
    }

    @Test
    fun v1StillParsesAndRoundTripsAsV1() {
        val v1 = v2().replace("nf-pipeline-graph/2", "nf-pipeline-graph/1")
        val g = GraphModel.parse(v1)
        assertEquals(GraphModel.SCHEMA, g.schema)
        val back = J.parseObject(GraphModel.toJson(g).toString(), "graph")
        assertEquals(GraphModel.SCHEMA, back["schema"]!!.jsonPrimitive.content)
    }

    @Test
    fun unknownVersionFailsClosed() {
        try {
            GraphModel.parse(v2().replace("nf-pipeline-graph/2", "nf-pipeline-graph/3"))
            fail("应当拒绝未知版本")
        } catch (e: ModelException) {
            assertEquals("NF-E-001", e.code)
        }
    }

    @Test
    fun formIssuesRequireOpAndGatePrompt() {
        val g = GraphModel.parse(v2())
        assertTrue("完整 v2 图不该有本地表单问题", GraphModel.formIssues(g).none {
            it.code == "NF-ASM-007" || it.code == "NF-ASM-006"
        })

        val noOp = GraphModel.parse(v2().replace("\"op\": \"prompt-compile\",", ""))
        assertTrue(GraphModel.formIssues(noOp).any { it.code == "NF-ASM-007" })

        val noGate = GraphModel.parse(v2().replace("\"gate\": {\"prompt\": \"确认可交付？\", \"block_on\": \"always\"},", ""))
        assertTrue(GraphModel.formIssues(noGate).any { it.code == "NF-ASM-006" })
    }
}
