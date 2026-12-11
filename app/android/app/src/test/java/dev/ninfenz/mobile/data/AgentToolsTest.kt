package dev.ninfenz.mobile.data

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** D1 v2 Daily 30：名单、默认决策、模式与审批。 */
class AgentToolsTest {

    @Test
    fun registryIsDailyThirtyAndUnique() {
        assertEquals(30, AgentToolRegistry.TOOLS.size)
        assertEquals(30, AgentToolRegistry.ids().size)
    }

    @Test
    fun registryHasNoRawOpsAndNoProOnlySystemTools() {
        assertTrue(AgentToolRegistry.TOOLS.none { it.id.startsWith("nf-") })
        assertNull(AgentToolRegistry.find("run_op"))
        assertNull(AgentToolRegistry.find("set_permission"))
        assertNull(AgentToolRegistry.find("audit-append"))
    }

    @Test
    fun defaultsFollowCatalog() {
        assertEquals(AgentDecision.ALLOW, AgentCapabilities.decision(tool("read_draft"), setOf("draft")))
        assertEquals(AgentDecision.ALLOW, AgentCapabilities.decision(tool("edit_block"), setOf("draft")))
        assertEquals(AgentDecision.ASK, AgentCapabilities.decision(tool("export"), setOf("export")))
        assertEquals(AgentDecision.ASK, AgentCapabilities.decision(tool("import_asset"), setOf("library")))
        assertEquals(AgentDecision.ALLOW, AgentCapabilities.decision(tool("quality_check"), setOf("draft")))
        assertEquals(AgentDecision.DENY, AgentCapabilities.decision(tool("delete_draft"), setOf("draft")))
        assertEquals(AgentDecision.ASK, AgentCapabilities.decision(tool("suggest_outline"), setOf("draft", "network")))
    }

    @Test
    fun suggestModeIsReadOnly() {
        assertEquals(AgentDecision.ALLOW, AgentCapabilities.decision(tool("read_draft"), setOf("draft"), "suggest"))
        assertEquals(AgentDecision.DENY, AgentCapabilities.decision(tool("edit_block"), setOf("draft"), "suggest"))
        assertEquals(AgentDecision.DENY, AgentCapabilities.decision(tool("export"), setOf("export"), "suggest"))
    }

    @Test
    fun autopilotAutoApprovesR2ButNotR3() {
        assertEquals(AgentDecision.ALLOW, AgentCapabilities.decision(tool("export"), setOf("export"), "autopilot"))
        assertEquals(AgentDecision.ASK, AgentCapabilities.decision(tool("export_all"), setOf("export"), "autopilot"))
    }

    @Test
    fun approvalRelaxesAskButNotDeny() {
        assertEquals(
            AgentDecision.ALLOW,
            AgentCapabilities.decision(tool("export"), setOf("export"), approvals = mapOf("export" to AgentApprovalKind.ONCE))
        )
        assertEquals(
            AgentDecision.DENY,
            AgentCapabilities.decision(tool("delete_draft"), setOf("draft"), approvals = mapOf("delete_draft" to AgentApprovalKind.ALWAYS))
        )
        assertEquals(
            AgentDecision.DENY,
            AgentCapabilities.decision(tool("export"), setOf("export"), approvals = mapOf("export" to AgentApprovalKind.DENY))
        )
    }

    @Test
    fun registryDescribesCoreOps() {
        assertEquals(emptyList<String>(), tool("read_draft").ops)
        assertEquals(listOf("export"), tool("export").ops)
        assertEquals(listOf("draft-block-op"), tool("edit_block").ops)
        assertTrue(AgentToolRegistry.TOOLS.any { it.ops.isEmpty() })
    }

    @Test
    fun outOfScopeIsDeniedEvenForRead() {
        assertEquals(AgentDecision.DENY, AgentCapabilities.decision(tool("read_asset"), setOf("draft")))
        assertEquals(AgentDecision.ASK, AgentCapabilities.decision(tool("edit_block"), setOf("pack")))
    }

    @Test
    fun explicitOverrideCanGrantNetwork() {
        val overrides = AgentCapabilities.withOverride(emptyMap(), "suggest_outline", AgentDecision.ASK)
        assertEquals(
            AgentDecision.ASK,
            AgentCapabilities.decision(tool("suggest_outline"), setOf("draft", "network"), overrides = overrides)
        )
    }

    private fun tool(id: String): AgentToolSpec = AgentToolRegistry.find(id)!!
}
