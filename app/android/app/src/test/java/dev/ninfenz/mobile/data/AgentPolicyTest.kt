package dev.ninfenz.mobile.data

import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonArray
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** D1 越权=0：风险由注册表声明，计划字段改小也无效；超范围/未知工具/默认拒绝各有一码。 */
class AgentPolicyTest {

    private fun plan(
        scopes: List<String>,
        steps: Int = 1,
        tool: String = "read_draft",
        declaredRisk: String? = null,
        mode: String = "co_pilot"
    ) = buildJsonObject {
        put("schema", "nf-agent-plan/1")
        put("id", "ap_demo")
        put("goal", "demo")
        put("mode", mode)
        put("budget", buildJsonObject {
            put("max_steps", 5)
            put("max_tokens", 1000)
            put("max_seconds", 60)
        })
        put("permissions", buildJsonObject {
            put("profile", mode)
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
    fun networkWithoutScopeAsksForApproval() {
        val p = plan(listOf("draft"), tool = "suggest_outline")
        assertTrue(AgentPolicy.validate(p).isEmpty())
        assertEquals(listOf("s1"), AgentPolicy.approvals(p))
        assertEquals(AgentDecision.ASK, AgentPolicy.decisions(p).first().decision)
    }

    @Test
    fun writeOutOfScopeAsksButReadOutOfScopeDenies() {
        val write = plan(listOf("pack"), tool = "edit_block")
        assertTrue(AgentPolicy.validate(write).isEmpty())
        assertEquals(AgentDecision.ASK, AgentPolicy.decisions(write).first().decision)
        val read = plan(listOf("pack"), tool = "read_draft")
        assertTrue(AgentPolicy.validate(read).any { it.code == "NF-AG-006" })
    }

    @Test
    fun defaultDenyToolIsRejectedEvenWhenApprovedOrForged() {
        val risky = AgentPolicy.validate(plan(listOf("draft"), tool = "delete_draft"))
        assertTrue(risky.any { it.code == "NF-AG-008" })
        val forged = plan(listOf("draft"), tool = "delete_draft", declaredRisk = "R0")
        assertTrue(AgentPolicy.validate(forged).any { it.code == "NF-AG-008" })
        assertTrue(
            AgentPolicy.validate(
                plan(listOf("draft"), tool = "delete_draft"),
                approvals = mapOf("delete_draft" to AgentApprovalKind.ALWAYS)
            ).any { it.code == "NF-AG-008" }
        )
    }

    @Test
    fun budgetEnforced() {
        val over = plan(listOf("draft"), steps = 9)
        assertTrue(AgentPolicy.validate(over).any { it.code == "NF-AG-003" })
    }

    @Test
    fun unknownToolIsRejected() {
        val issues = AgentPolicy.validate(plan(listOf("draft"), tool = "run_op"))
        assertTrue(issues.any { it.code == "NF-AG-007" })
    }

    @Test
    fun approvalsListOnlyAskSteps() {
        assertEquals(listOf("s1"), AgentPolicy.approvals(plan(listOf("library"), tool = "import_asset")))
        assertTrue(AgentPolicy.approvals(plan(listOf("draft"), tool = "edit_block")).isEmpty())
        assertTrue(AgentPolicy.approvals(plan(listOf("draft"), tool = "read_draft")).isEmpty())
    }

    @Test
    fun suggestModeRejectsWrites() {
        val p = plan(listOf("draft"), tool = "edit_block", mode = "suggest")
        assertTrue(AgentPolicy.validate(p).any { it.code == "NF-AG-008" })
    }

    @Test
    fun approvalAllowsAskStepButNotInSuggest() {
        val approved = plan(listOf("export"), tool = "export")
        assertTrue(
            AgentPolicy.validate(approved, approvals = mapOf("export" to AgentApprovalKind.SESSION)).isEmpty()
        )
        val suggest = plan(listOf("export"), tool = "export", mode = "suggest")
        assertTrue(AgentPolicy.validate(suggest, approvals = mapOf("export" to AgentApprovalKind.ALWAYS)).isNotEmpty())
    }

    @Test
    fun checkStepStillRejectsMissingTool() {
        val step = firstStep(plan(listOf("draft")))
        val noTool = kotlinx.serialization.json.buildJsonObject {
            put("id", "s1")
        }
        assertNull(AgentPolicy.checkStep(step, plan(listOf("draft"))))
        assertTrue(AgentPolicy.checkStep(noTool, plan(listOf("draft")))?.code == "NF-AG-004")
    }
}
