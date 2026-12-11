package dev.ninfenz.mobile.model

import dev.ninfenz.mobile.core.J
import kotlinx.serialization.json.jsonPrimitive
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

/** 块级编辑三步的请求体：字段名/关系一旦写错，核心只会回 NF-E-003，UI 看不出原因。 */
class EditPlanTest {

    private val digest = "a".repeat(64)

    @Test
    fun importRequestCarriesDeterministicCreatedAt() {
        val req = EditPlan.importRequest("# 标题\n", "a.md", "b".repeat(64), "2026-12-02T00:00:00Z")
        assertEquals("2026-12-02T00:00:00Z", req["created_at"]!!.jsonPrimitive.content)
        assertEquals("b".repeat(64), req["source"]!!.let { (it as kotlinx.serialization.json.JsonObject)["bytes_sha"]!!.jsonPrimitive.content })
        assertEquals("text/markdown", req["source"]!!.let { (it as kotlinx.serialization.json.JsonObject)["mime"]!!.jsonPrimitive.content })
    }

    @Test
    fun editEntryTargetDocEqualsBasis() {
        val e = EditPlan.editEntry(seq = 0, prev = "", docDigest = digest, blockId = "b0001", text = "新")
        val target = e["target"]!!.let { it as kotlinx.serialization.json.JsonObject }
        val basis = e["basis"]!!.let { it as kotlinx.serialization.json.JsonObject }
        // 核心会校验两者相等；这里先保证我们不再造出不一致的条目
        assertEquals(basis["digest"], target["doc"])
        assertEquals("edit-0001", e["op_id"]!!.jsonPrimitive.content)
        assertEquals("replace", (e["patch"] as kotlinx.serialization.json.JsonObject)["kind"]!!.jsonPrimitive.content)
    }

    @Test
    fun appendRequestSendsWholeLogAndSingleEntry() {
        val e1 = EditPlan.editEntry(0, "", digest, "b0001", "一")
        val e2 = EditPlan.editEntry(1, "c".repeat(64), digest, "b0001", "二")
        val req = EditPlan.appendRequest(listOf(e1, e2), e2)
        assertEquals(2, (req["log"] as kotlinx.serialization.json.JsonArray).size)
        assertEquals("edit-0002", (req["edit"] as kotlinx.serialization.json.JsonObject)["op_id"]!!.jsonPrimitive.content)
    }

    @Test
    fun helpersReadAppendResult() {
        val result = J.parseObject(
            """{"schema":"nf-edit-log/1","count":1,"op_digest":"${"d".repeat(64)}",
                "log":[{"schema":"nf-edit/1","op_id":"edit-0001"}]}""",
            "append"
        )
        assertEquals("d".repeat(64), EditPlan.opDigest(result))
        assertEquals(1, EditPlan.logFrom(result).size)
        assertEquals(0, EditPlan.logFrom(null).size)
        assertEquals("", EditPlan.opDigest(null))
    }

    @Test
    fun buildRunRequestPinsSingleMarkdownOutput() {
        val req = EditPlan.buildRunRequest(J.parseObject("""{"schema":"nf-sdir/1"}""", "sdir"), "/tmp/out")
        val outs = req["outputs"] as kotlinx.serialization.json.JsonArray
        assertEquals(1, outs.size)
        assertEquals("result.md", (outs[0] as kotlinx.serialization.json.JsonObject)["path"]!!.jsonPrimitive.content)
        assertTrue(req.toString().contains("/tmp/out"))
    }
}
