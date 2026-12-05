package dev.ninfenz.mobile.data

import java.nio.file.Files
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

/** 审批台账：30 分钟会话过期、once 用后即焚、deny 压制、撤销所有、always 落盘。 */
class AgentApprovalsTest {

    @Test
    fun sessionApprovalExpiresAfterThirtyMinutes() {
        var now = 1_000_000L
        val ledger = AgentApprovalLedger({ now })
        ledger.grant("export", AgentApprovalKind.SESSION)
        assertTrue(ledger.active().containsKey("export"))
        now += AgentApprovalLedger.SESSION_MS + 1
        assertFalse(ledger.active().containsKey("export"))
    }

    @Test
    fun onceIsConsumedAfterUse() {
        val ledger = AgentApprovalLedger({ 0L })
        ledger.grant("export", AgentApprovalKind.ONCE)
        assertTrue(ledger.consume("export"))
        assertFalse(ledger.consume("export"))
        assertFalse(ledger.active().containsKey("export"))
    }

    @Test
    fun denyAndAlwaysSurviveUntilRevoked() {
        var now = 0L
        val ledger = AgentApprovalLedger({ now })
        ledger.grant("delete_draft", AgentApprovalKind.DENY)
        ledger.grant("export", AgentApprovalKind.ALWAYS)
        now += 10 * AgentApprovalLedger.SESSION_MS
        assertEquals(AgentApprovalKind.DENY, ledger.active()["delete_draft"])
        assertEquals(AgentApprovalKind.ALWAYS, ledger.active()["export"])
        ledger.revokeAll()
        assertTrue(ledger.active().isEmpty())
    }

    @Test
    fun alwaysPersistsAcrossSessionsButSessionDoesNot() {
        val dir = Files.createTempDirectory("nf-agent-approvals").toFile()
        val store = AgentApprovalStore(dir)
        val first = AgentApprovalLedger({ 0L })
        first.grant("export", AgentApprovalKind.ALWAYS)
        first.grant("assemble", AgentApprovalKind.SESSION)
        store.persistFrom(first)
        assertEquals(listOf("export"), store.load())

        val second = AgentApprovalLedger({ 0L })
        store.restoreInto(second)
        assertEquals(AgentApprovalKind.ALWAYS, second.active()["export"])
        assertFalse(second.active().containsKey("assemble"))
    }

    @Test
    fun corruptStoreFailsClosed() {
        val dir = Files.createTempDirectory("nf-agent-approvals-bad").toFile()
        java.io.File(dir, "agent-approvals.json").writeText("{not json", Charsets.UTF_8)
        assertEquals(emptyList<String>(), AgentApprovalStore(dir).load())
    }

    @Test
    fun approvalActionsParseOnlyKnownText() {
        assertEquals(AgentApprovalKind.ONCE, AgentApprovalActions.parse("once"))
        assertEquals(AgentApprovalKind.SESSION, AgentApprovalActions.parse("session"))
        assertEquals(AgentApprovalKind.ALWAYS, AgentApprovalActions.parse("always"))
        assertEquals(AgentApprovalKind.DENY, AgentApprovalActions.parse("deny"))
        assertEquals(null, AgentApprovalActions.parse("forever"))
    }
}
