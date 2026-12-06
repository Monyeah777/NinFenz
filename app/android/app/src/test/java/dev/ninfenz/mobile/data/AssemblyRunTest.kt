package dev.ninfenz.mobile.data

import dev.ninfenz.mobile.core.CoreBridge
import dev.ninfenz.mobile.core.CoreResponse
import java.nio.file.Files
import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

/** B1 V2 / B3 V1：run-dir 装配与 stale 续跑（核心调用经假桥，不碰真执行器）。 */
class AssemblyRunTest {

    private class FakeBridge : CoreBridge {
        override val backendName = "fake"
        override fun abiVersion() = "nf-app-core/1"
        val ops = mutableListOf<String>()
        val payloads = mutableListOf<Pair<String, JsonObject>>()
        var staleOnResume = false

        override suspend fun call(op: String, payload: JsonObject): CoreResponse {
            ops += op
            payloads += op to payload
            return when (op) {
                "assemble-run" -> CoreResponse.ok(buildJsonObject { put("status", "completed") })
                "assemble-inspect" -> CoreResponse.ok(buildJsonObject {
                    put("steps_done", 3); put("steps_total", 3)
                })
                "assemble-resume" -> if (staleOnResume &&
                    payload["recompute"]?.toString() != "true"
                ) {
                    CoreResponse.failure(
                        "NF-ASM-011",
                        "计划已变更，以下 step 及下游过期（stale）：S02,S03；确认重算请传 recompute=true",
                        "确认后传 recompute=true",
                        1
                    )
                } else {
                    CoreResponse.ok(buildJsonObject { put("status", "completed") })
                }
                else -> CoreResponse.failure("NF-E-003", "unexpected $op", "fix")
            }
        }
    }

    private fun runner(bridge: FakeBridge) = AssemblyRun(
        Files.createTempDirectory("nf-assembly-run").toFile(),
        "r1",
        bridge
    )

    @Test
    fun runWritesRunDirAndReportsSteps() = runBlocking {
        val bridge = FakeBridge()
        val outcome = runner(bridge).run(buildJsonObject { put("schema", "nf-assembly-plan/2") })
        assertTrue(outcome.ok)
        assertEquals(3, outcome.done)
        assertEquals(3, outcome.total)
        val payload = bridge.payloads.first { it.first == "assemble-run" }.second
        assertEquals("all", payload["mode"]?.toString()?.trim('"'))
        assertTrue(payload["run_dir"]!!.toString().contains("assembly-runs"))
    }

    @Test
    fun staleListIsParsedAndRecomputeRequiresExplicitFlag() = runBlocking {
        val bridge = FakeBridge()
        bridge.staleOnResume = true
        val runner = runner(bridge)
        val plan = buildJsonObject { put("schema", "nf-assembly-plan/2") }
        val blocked = runner.resume(plan, recompute = false)
        assertFalse(blocked.ok)
        assertEquals(listOf("S02", "S03"), blocked.stale)
        val firstResume = bridge.payloads.last { it.first == "assemble-resume" }.second
        assertTrue("默认不得自动 recompute", firstResume["recompute"] == null)

        val recomputed = runner.resume(plan, recompute = true)
        assertTrue(recomputed.ok)
        val secondResume = bridge.payloads.last { it.first == "assemble-resume" }.second
        assertEquals("true", secondResume["recompute"]?.toString())
    }

    @Test
    fun parseStaleIgnoresUnrelatedMessages() {
        assertTrue(AssemblyRun(Files.createTempDirectory("nf-assembly-run-2").toFile(), "r")
            .parseStale("别的错误").isEmpty())
    }
}
