package dev.ninfenz.mobile.ui

import dev.ninfenz.mobile.core.CoreResponse
import dev.ninfenz.mobile.model.CapabilityPlan
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonArray
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/**
 * 能力闸（D3 App 接线）的判定面。
 *
 * 用注入的 call 替身测控制流：只读放行、写 op 先问核心、拒绝时不调用目标 op、
 * 注册表拿不到时 fail-closed。真正的注册表内容仍来自核心 `capability-list`。
 */
class CapabilityGateTest {

    private fun registry(vararg pairs: Pair<String, String>): JsonObject = buildJsonObject {
        put("schema", "nf-capabilities/1")
        put("version", "cap-v1")
        put("ops", buildJsonArray {
            pairs.forEach { (op, cap) ->
                add(buildJsonObject { put("op", op); put("capability", cap) })
            }
        })
    }

    private fun grant(vararg granted: String): JsonObject = buildJsonObject {
        put("schema", "nf-capability-grant/1")
        put("session", "t")
        put("actor", buildJsonObject { put("kind", "human"); put("id", "me") })
        put("granted", buildJsonArray { granted.forEach { add(kotlinx.serialization.json.JsonPrimitive(it)) } })
        put("denied", buildJsonArray { })
    }

    @After
    fun tearDown() {
        CapabilityGate.resetForTest()
    }

    @Test
    fun readOpGoesStraightThrough() {
        CapabilityGate.installForTest(registry("assemble" to "run"), grant("run"))
        val calls = mutableListOf<String>()
        val denial = runBlockingCheck("canonical") { op, _ ->
            calls.add(op); CoreResponse.ok(null)
        }
        assertNull("只读 op 不该被拦", denial)
        assertTrue("也不该去问 cap-check：$calls", calls.none { it == "cap-check" })
    }

    @Test
    fun writeOpWithCapabilityIsAllowed() {
        CapabilityGate.installForTest(registry("assemble" to "run"), grant("run"))
        val calls = mutableListOf<String>()
        val denial = runBlockingCheck("assemble") { op, _ -> calls.add(op); CoreResponse.ok(null) }
        assertNull(denial)
        assertEquals(listOf("capability-list", "cap-check").filter { it in calls }, calls)
    }

    @Test
    fun writeOpWithoutCapabilityIsDeniedAndTargetNotCalled() {
        CapabilityGate.installForTest(registry("assemble" to "run"), grant("export"))
        var targetCalled = false
        val denial = runBlockingCheck("assemble") { op, _ ->
            if (op == "assemble") targetCalled = true
            if (op == "cap-check") CoreResponse.failure("NF-AUTH-001", "未授权", "授予 run", 1)
            else CoreResponse.ok(null)
        }
        assertNotNull(denial)
        assertEquals("NF-AUTH-001", denial!!.error?.code)
        assertTrue("被拒时绝不能调用目标 op", !targetCalled)
    }

    @Test
    fun registryUnavailableFailsClosed() {
        CapabilityGate.installForTest(null, grant("*"))
        val denial = runBlockingCheck("assemble") { _, _ -> CoreResponse.failure("NF-E-005", "核心缺席", "装核心", 4) }
        assertNotNull(denial)
        assertEquals("NF-E-005", denial!!.error?.code)
    }

    @Test
    fun defaultGrantIsMinimalAndExcludesTrust() {
        val doc = CapabilityPlan.defaultGrant()
        val granted = (doc["granted"] as kotlinx.serialization.json.JsonArray)
            .map { it.toString().trim('"') }
        assertTrue("run/export 必须有：$granted", "run" in granted && "export" in granted)
        assertTrue("trust 不该默认给（App 没有这个入口）", "trust" !in granted)
    }

    /** 把挂起函数收敛成同步调用（测试里没有协程调度需求）。 */
    private fun runBlockingCheck(
        op: String,
        call: suspend (String, JsonObject) -> CoreResponse
    ): CoreResponse? = kotlinx.coroutines.runBlocking { CapabilityGate.check(op, call) }
}
