package dev.ninfenz.mobile.data

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** D1 v2 Daily 30：名单、默认决策、显式覆盖。 */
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
    fun defaultsAreReadAllowWriteAskExportNetworkDeny() {
        val read = AgentToolRegistry.find("read_draft")!!
        assertEquals(AgentDecision.ALLOW, AgentCapabilities.decision(read, setOf("draft")))
        val write = AgentToolRegistry.find("edit_block")!!
        assertEquals(AgentDecision.ASK, AgentCapabilities.decision(write, setOf("draft")))
        val export = AgentToolRegistry.find("export")!!
        assertEquals(AgentDecision.DENY, AgentCapabilities.decision(export, setOf("export")))
        val net = AgentToolRegistry.find("suggest_outline")!!
        assertEquals(AgentDecision.DENY, AgentCapabilities.decision(net, setOf("draft", "network")))
    }

    @Test
    fun outOfScopeIsDeniedEvenForRead() {
        val read = AgentToolRegistry.find("read_asset")!!
        assertEquals(AgentDecision.DENY, AgentCapabilities.decision(read, setOf("draft")))
    }

    @Test
    fun explicitOverrideCanGrantNetwork() {
        val net = AgentToolRegistry.find("suggest_outline")!!
        val overrides = AgentCapabilities.withOverride(emptyMap(), "suggest_outline", AgentDecision.ASK)
        assertEquals(AgentDecision.ASK, AgentCapabilities.decision(net, setOf("draft", "network"), overrides))
    }
}
