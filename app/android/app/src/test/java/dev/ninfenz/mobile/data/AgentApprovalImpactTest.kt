package dev.ninfenz.mobile.data

import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class AgentApprovalImpactTest {

    private fun args(vararg pairs: Pair<String, String>) = buildJsonObject {
        pairs.forEach { (k, v) -> put(k, v) }
    }

    @Test
    fun exportAndBatchAreObjectLevel() {
        assertEquals(
            AgentApprovalImpact.Kind.EXPORT,
            AgentApprovalImpact.describe("export", args("draft_id" to "d_01")).kind
        )
        val batch = AgentApprovalImpact.describe("run_series", args("draft_id" to "d_01"))
        assertEquals(AgentApprovalImpact.Kind.BATCH, batch.kind)
        assertEquals("d_01", batch.target)
    }

    @Test
    fun assetToolsPointAtAsset() {
        val impact = AgentApprovalImpact.describe("import_asset", args("name" to "report.pdf"))
        assertEquals(AgentApprovalImpact.Kind.ASSET, impact.kind)
        assertEquals("report.pdf", impact.target)
    }

    @Test
    fun draftToolsPointAtDraft() {
        val impact = AgentApprovalImpact.describe("edit_block", args("draft_id" to "d_02"))
        assertEquals(AgentApprovalImpact.Kind.DRAFT, impact.kind)
        assertEquals("d_02", impact.target)
    }

    @Test
    fun unknownToolFallsBackToTaskObject() {
        val impact = AgentApprovalImpact.describe("future_tool", buildJsonObject {})
        assertEquals(AgentApprovalImpact.Kind.TASK, impact.kind)
        assertNull(impact.target)
    }
}
