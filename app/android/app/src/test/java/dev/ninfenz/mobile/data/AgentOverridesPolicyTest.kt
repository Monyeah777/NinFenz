package dev.ninfenz.mobile.data

import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonArray
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

/** Custom 覆盖：用户显式 allow 默认拒绝工具后，不可逆仍强制 ASK；未知工具仍拒。 */
class AgentOverridesPolicyTest {
    private fun plan(tool: String) = buildJsonObject {
        put("schema", "nf-agent-plan/1")
        put("id", "ap_override")
        put("goal", "g")
        put("mode", "custom")
        put("budget", buildJsonObject { put("max_steps", 1); put("max_tokens", 10); put("max_seconds", 10) })
        put("permissions", buildJsonObject {
            put("profile", "custom")
            put("scopes", buildJsonArray { add(JsonPrimitive("draft")) })
        })
        put("steps", buildJsonArray {
            add(buildJsonObject {
                put("id", "s1")
                put("tool", tool)
                put("args", buildJsonObject { })
                put("effect", "write")
                put("risk", "R0")
                put("reversible", true)
            })
        })
        put("status", "planned")
    }

    @Test
    fun allowOverrideEnablesDeleteButForcesApproval() {
        val overrides = mapOf("delete_draft" to AgentDecision.ALLOW)
        assertTrue(AgentPolicy.validate(plan("delete_draft"), overrides = overrides).isEmpty())
        assertEquals(listOf("s1"), AgentPolicy.approvals(plan("delete_draft"), overrides = overrides))
    }

    @Test
    fun denyOverrideStillDeniesAskTool() {
        val overrides = mapOf("export" to AgentDecision.DENY)
        val p = plan("export")
        assertTrue(AgentPolicy.validate(p, overrides = overrides).any { it.code == "NF-AG-008" })
    }

    @Test
    fun unknownToolCannotBeOverridden() {
        val overrides = mapOf("run_op" to AgentDecision.ALLOW)
        assertTrue(AgentPolicy.validate(plan("run_op"), overrides = overrides).any { it.code == "NF-AG-007" })
    }
}
