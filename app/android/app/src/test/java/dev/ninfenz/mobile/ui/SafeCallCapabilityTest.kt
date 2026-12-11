package dev.ninfenz.mobile.ui

import dev.ninfenz.mobile.FakeCoreBridge
import dev.ninfenz.mobile.core.Core
import dev.ninfenz.mobile.core.CoreResponse
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonArray
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

/**
 * `safeCall` 与能力闸的**接线**判据（不只是闸本身的单测）。
 *
 * 这里验证的是真实调用路径：safeCall → CapabilityGate → 核心桥。
 * 一旦有人把闸从 safeCall 里摘掉，或者闸的缓存算错，这些用例会红。
 */
class SafeCallCapabilityTest {

    private fun registry(): JsonObject = buildJsonObject {
        put("schema", "nf-capabilities/1")
        put("version", "cap-v1")
        put("ops", buildJsonArray {
            add(buildJsonObject { put("op", "assemble"); put("capability", "run") })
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
        Core.installForTest(null)
        CapabilityGate.resetForTest()
    }

    @Test
    fun writeOpIsDeniedBeforeItEverReachesTheBridge() {
        // 注册表已由 installForTest 注入 → 闸只会问 cap-check，不会再去 capability-list
        val fake = FakeCoreBridge()
            .enqueue(CoreResponse.failure("NF-AUTH-001", "未授权", "授予 run", 1))
        Core.installForTest(fake)
        CapabilityGate.installForTest(registry(), grant("export"))

        val resp = kotlinx.coroutines.runBlocking { safeCall("assemble", JsonObject(emptyMap())) }

        assertEquals("NF-AUTH-001", resp.error?.code)
        assertTrue("目标 op 不该到达桥：${fake.calls}", fake.calls.none { it.first == "assemble" })
    }

    @Test
    fun writeOpGoesThroughWhenGranted() {
        val fake = FakeCoreBridge()
            .enqueue(CoreResponse.ok(buildJsonObject { put("allowed", true) }))
            .enqueue(CoreResponse.ok(buildJsonObject { put("markdown", "正文") }))
        Core.installForTest(fake)
        CapabilityGate.installForTest(registry(), grant("run"))

        val resp = kotlinx.coroutines.runBlocking { safeCall("assemble", JsonObject(emptyMap())) }

        assertTrue("应放行：${resp.error}", resp.ok)
        assertEquals("正文", (resp.result as JsonObject)["markdown"]?.let {
            (it as kotlinx.serialization.json.JsonPrimitive).content
        })
        assertEq(listOf("cap-check", "assemble"), fake.calls.map { it.first })
    }

    @Test
    fun readOpSkipsTheGateEntirely() {
        val fake = FakeCoreBridge().enqueue(CoreResponse.ok(buildJsonObject { put("ok", true) }))
        Core.installForTest(fake)
        CapabilityGate.installForTest(registry(), grant())

        val resp = kotlinx.coroutines.runBlocking { safeCall("canonical", JsonObject(emptyMap())) }

        assertTrue(resp.ok)
        assertEquals(listOf("canonical"), fake.calls.map { it.first })
        assertFalse("只读不该问授权", fake.calls.any { it.first == "cap-check" })
    }

    private fun assertEq(expected: List<String>, actual: List<String>) {
        assertEquals(expected, actual)
    }
}
