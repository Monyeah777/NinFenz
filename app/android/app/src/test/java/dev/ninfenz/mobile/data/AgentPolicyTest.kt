package dev.ninfenz.mobile.data

import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonArray
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** D1 越权=0：风险由注册表声明，计划字段改小也无效；超范围/未知工具/高风险各有一码。 */
class AgentPolicyTest {

    private fun plan(
        scopes: List<String>,
        steps: Int = 1,
        tool: String = "read_draft",
        declaredRisk: String? = null
    ) = buildJsonObject {
        put("schema", "nf-agent-plan/1")
        put("id", "ap_demo")
        put("goal", "demo")
        put("mode", "suggest")
        put("budget", buildJsonObject {
            put("max_steps", 5)
            put("max_tokens", 1000)
            put("max_seconds", 60)
        })
        put("permissions", buildJsonObject {
            put("profile", "suggest")
            put("scopes", buildJsonArray { scopes.forEach { add(JsonPrimitive(it)) } })
        })
        put("steps", buildJsonArray {
            repeat(steps) { i ->
                add(buildJsonObject {
                    put("id", "s${i + 1}")
                    put("tool", tool)
                    put("args", buildJsonObject { })
                    put("effect", "read")
                    put("risk", declaredRisk ?: "R0")
                    put("reversible", true)
                })
            }
        })
        put("status", "planned")
    }

    private fun firstStep(plan: kotlinx.serialization.json.JsonObject) =
        (plan["steps"] as kotlinx.serialization.json.JsonArray)[0] as kotlinx.serialization.json.JsonObject

    @Test
    fun validReadOnlyPlanPasses() {
        assertTrue(AgentPolicy.validate(plan(listOf("draft"))).isEmpty())
    }

    @Test
    fun networkWithoutScopeIsDenied() {
        val issues = AgentPolicy.validate(plan(listOf("draft"), tool = "suggest_outline"))
        assertTrue(issues.joinToString { it.code }, issues.any { it.code == "NF-AG-006" })
    }

    @Test
    fun writeNeedsWriteScope() {
        assertNull(AgentPolicy.checkStep(firstStep(plan(listOf("draft"), tool = "edit_block")), plan(listOf("draft"), tool = "edit_block")))
        assertNotNull(AgentPolicy.checkStep(firstStep(plan(listOf("pack"), tool = "edit_block")), plan(listOf("pack"), tool = "edit_block")))
    }

    @Test
    fun highRiskDeniedAndBudgetEnforced() {
        val risky = AgentPolicy.validate(plan(listOf("draft"), tool = "delete_draft"))
        assertTrue(risky.any { it.code == "NF-AG-005" })
        val over = plan(listOf("draft"), steps = 9)
        assertTrue(AgentPolicy.validate(over).any { it.code == "NF-AG-003" })
    }

    @Test
    fun planCannotDowngradeRegistryRisk() {
        // 计划里写 risk=R0，但 delete_draft 在注册表是 R3 —— 仍必须拒绝。
        val forged = plan(listOf("draft"), tool = "delete_draft", declaredRisk = "R0")
        assertTrue(AgentPolicy.validate(forged).any { it.code == "NF-AG-005" })
    }

    @Test
    fun unknownToolIsRejected() {
        val issues = AgentPolicy.validate(plan(listOf("draft"), tool = "run_op"))
        assertTrue(issues.any { it.code == "NF-AG-007" })
    }

    @Test
    fun writeStepsAreListedAsApprovals() {
        val plan = plan(listOf("draft"), tool = "edit_block")
        assertEquals(listOf("s1"), AgentPolicy.approvals(plan))
        assertTrue(AgentPolicy.approvals(plan(listOf("draft"), tool = "read_draft")).isEmpty())
    }
}
