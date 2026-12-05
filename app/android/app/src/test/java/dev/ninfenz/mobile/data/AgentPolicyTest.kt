package dev.ninfenz.mobile.data

import kotlinx.serialization.json.buildJsonArray
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** D1 v1 越权=0：网络/写步骤必须在权限内，R3/R4 一律拒绝，预算按步数。 */
class AgentPolicyTest {
    private fun plan(scopes: List<String>, steps: Int = 1, effect: String = "read", risk: String = "R0") =
        buildJsonObject {
            put("schema", "nf-agent-plan/1")
            put("id", "ap_demo")
            put("goal", "demo")
            put("mode", "suggest")
            put("budget", buildJsonObject {
                put("max_steps", 5); put("max_tokens", 1000); put("max_seconds", 60)
            })
            put("permissions", buildJsonObject {
                put("profile", "suggest")
                put("scopes", buildJsonArray { scopes.forEach { add(kotlinx.serialization.json.JsonPrimitive(it)) } })
            })
            put("steps", buildJsonArray {
                repeat(steps) { i ->
                    add(buildJsonObject {
                        put("id", "s${i + 1}")
                        put("tool", "draft.read")
                        put("args", buildJsonObject { })
                        put("effect", effect)
                        put("risk", risk)
                        put("reversible", true)
                    })
                }
            })
            put("status", "planned")
        }

    @Test
    fun validReadOnlyPlanPasses() {
        assertTrue(AgentPolicy.validate(plan(listOf("draft"))).isEmpty())
    }

    @Test
    fun networkWithoutScopeIsDenied() {
        val issues = AgentPolicy.validate(plan(listOf("draft"), effect = "network"))
        assertTrue(issues.any { it.code == "NF-AG-006" })
    }

    @Test
    fun writeNeedsWriteScope() {
        assertNull(AgentPolicy.checkStep(
            (plan(listOf("draft"), effect = "write")["steps"] as kotlinx.serialization.json.JsonArray)[0]
                as kotlinx.serialization.json.JsonObject,
            plan(listOf("draft"), effect = "write")
        ))
        assertNotNull(AgentPolicy.checkStep(
            (plan(listOf("pack"), effect = "write")["steps"] as kotlinx.serialization.json.JsonArray)[0]
                as kotlinx.serialization.json.JsonObject,
            plan(listOf("pack"), effect = "write")
        ))
    }

    @Test
    fun highRiskDeniedAndBudgetEnforced() {
        assertTrue(AgentPolicy.validate(plan(listOf("draft"), risk = "R3")).any { it.code == "NF-AG-005" })
        val over = plan(listOf("draft"), steps = 9)
        assertTrue(AgentPolicy.validate(over).any { it.code == "NF-AG-003" })
    }
}
