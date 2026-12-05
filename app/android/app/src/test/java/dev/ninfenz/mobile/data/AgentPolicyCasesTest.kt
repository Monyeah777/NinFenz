package dev.ninfenz.mobile.data

import java.io.File
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import org.junit.Assert.assertEquals
import org.junit.Test

/**
 * 策略内核双侧对拍：同一份 `app/fixtures/agent/policy_cases.json` 也由
 * `app/tests/test_agent_policy_cases.py` 跑；任一侧规则漂移先在这里红。
 */
class AgentPolicyCasesTest {

    @Test
    fun decisionMatchesSharedFixture() {
        val root = Json.parseToJsonElement(fixture().readText(Charsets.UTF_8)).jsonObject
        val cases = root["cases"]!!.jsonArray
        assertEquals(40, cases.size)
        for (element in cases) {
            val case = element.jsonObject
            val name = case["name"]!!.jsonPrimitive.content
            val toolId = case["tool"]!!.jsonPrimitive.content
            val profile = case["profile"]!!.jsonPrimitive.content
            val scopes = case["scopes"]!!.jsonArray.map { it.jsonPrimitive.content }.toSet()
            val approval = case["approval"]?.jsonPrimitive?.contentOrNull
                ?.let { AgentApprovalActions.parse(it) }
            val expected = case["expected"]!!.jsonPrimitive.content
            val spec = AgentToolRegistry.find(toolId)
            assertEquals("$name: 未知工具 $toolId", true, spec != null)
            val approvals = if (approval == null) emptyMap() else mapOf(toolId to approval)
            val got = AgentCapabilities.decision(spec!!, scopes, profile, approvals)
            assertEquals("$name: expected=$expected got=$got", expected, got.name.lowercase())
        }
    }

    /** 从模块工作目录向上找仓库根；找不到就明确失败（不跳过）。 */
    private fun fixture(): File {
        var dir: File? = File(System.getProperty("user.dir") ?: ".").absoluteFile
        repeat(6) {
            val candidate = File(dir, "app/fixtures/agent/policy_cases.json")
            if (candidate.isFile) return candidate
            dir = dir?.parentFile
        }
        throw AssertionError("找不到 app/fixtures/agent/policy_cases.json（cwd=${System.getProperty("user.dir")}）")
    }
}
