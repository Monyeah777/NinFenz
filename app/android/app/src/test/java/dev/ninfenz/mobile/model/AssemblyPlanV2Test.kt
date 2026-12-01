package dev.ninfenz.mobile.model

import dev.ninfenz.mobile.core.ModelException
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Assert.fail
import org.junit.Assume.assumeTrue
import org.junit.Test
import java.io.File

/**
 * plan/2（执行器契约）在 App 侧的解析判据。
 *
 * 为什么先做这个：执行器、召回、替换全在 v2，而 App 原先只认 v1——连执行器吃的计划都解析不了，
 * 计划视图再好看也接不上产物。
 */
class AssemblyPlanV2Test {

    private val h = "a".repeat(64)

    private fun step(
        id: String,
        node: String,
        executor: String,
        module: String? = null,
        extra: String = ""
    ): String {
        val moduleField = if (module == null) "" else """"module": "$module", """
        return """{"id": "$id", "node": "$node", "stage": "N01", "executor": "$executor",
             $moduleField"weight": 10, "inputs": ["text"], "outputs": ["out"],
             "inputs_digest": "${"b".repeat(64)}"$extra}"""
    }

    private fun planJson(
        steps: String,
        granularity: String = """{"module":true,"paragraph":false,"slot":false}""",
        settingsExtra: String = ""
    ): String = """
        {
          "schema": "nf-assembly-plan/2",
          "pipeline": {"id": "demo", "version": "2.0.0", "digest": "$h"},
          "steps": [$steps],
          "modules": [{"id": "mod-brief", "version": "1.0.0"}],
          "assets": [], "slots": ["SLT-01"],
          "output": {"form": "md", "path": "result.md"},
          "fallback": {"on_failure": "abort", "max_retries": 0},
          "settings": {"seed": 42$settingsExtra},
          "granularity": $granularity,
          "provenance": {"graph_digest": "$h", "parent_digest": "",
                         "revision": 0, "author": "ai"},
          "digest": "$h"
        }
        """.trimIndent()

    private fun threeSteps(): String = listOf(
        step("S01", "N01", "module", "mod-brief"),
        step("S02", "N02", "operation"),
        step("S03", "N03", "gate", extra = """, "gate": {"prompt": "确认提示词可用？", "block_on": "always"}""")
    ).joinToString(",")

    private fun assertModelError(expected: String, block: () -> Unit) {
        try {
            block()
            fail("应当抛 ModelException")
        } catch (e: ModelException) {
            assertEquals(expected, e.code)
        }
    }

    @Test
    fun parsesV2PlanWithAllExecutors() {
        val plan = PlanModel.parse(planJson(threeSteps(), settingsExtra = """, "ranker_version": "ranker-v0" """))
        assertTrue(plan.isV2)
        assertEquals(3, plan.steps.size)
        assertEquals("module", plan.steps[0].executor)
        assertEquals("mod-brief", plan.steps[0].module)
        assertEquals("operation", plan.steps[1].executor)
        assertEquals("v2 的非模块步没有 module", "", plan.steps[1].module)
        assertEquals("gate", plan.steps[2].executor)
        assertEquals("确认提示词可用？", plan.steps[2].gate?.prompt)
        assertEquals("always", plan.steps[2].gate?.blockOn)
        assertTrue(plan.steps.all { it.inputsDigest?.length == 64 })
        assertEquals("ranker-v0", plan.rankerVersion)
        assertEquals(true, plan.granularity?.module)
        assertEquals(false, plan.granularity?.paragraph)
        assertEquals("ai", plan.provenance?.author)
        assertTrue(PlanModel.formIssues(plan).isEmpty())
    }

    @Test
    fun rejectsUnknownSchemaVersion() {
        assertModelError("NF-E-001") {
            PlanModel.parse(planJson(threeSteps()).replace("nf-assembly-plan/2", "nf-assembly-plan/3"))
        }
    }

    @Test
    fun requiresRegisteredExecutor() {
        val bad = planJson(step("S01", "N01", "magic", "mod-brief"))
        assertModelError("NF-E-002") { PlanModel.parse(bad) }
    }

    @Test
    fun gateStepRequiresGateBlock() {
        val bad = planJson(step("S01", "N01", "gate"))
        assertModelError("NF-E-002") { PlanModel.parse(bad) }
    }

    @Test
    fun rejectsMalformedInputsDigest() {
        val bad = planJson(threeSteps()).replace("b".repeat(64), "not-a-digest")
        assertModelError("NF-E-002") { PlanModel.parse(bad) }
    }

    @Test
    fun rejectsMalformedRankerVersion() {
        assertModelError("NF-E-002") {
            PlanModel.parse(planJson(threeSteps(), settingsExtra = """, "ranker_version": "v0" """))
        }
    }

    @Test
    fun formIssuesFlagsUnimplementedGranularity() {
        val deep = PlanModel.parse(planJson(threeSteps(),
            granularity = """{"module":true,"paragraph":true,"slot":false}"""))
        assertTrue(PlanModel.formIssues(deep).any { it.code == "NF-ASM-013" })
    }

    @Test
    fun v1PlanStillParses() {
        val v1 = """
        {
          "schema": "nf-assembly-plan/1",
          "pipeline": {"id": "demo", "version": "1.0.0", "digest": "$h"},
          "steps": [
            {"id": "S01", "node": "N01", "stage": "N01", "module": "mod-brief",
             "weight": 50, "inputs": ["text"], "outputs": ["outline"]}
          ],
          "modules": [{"id": "mod-brief", "version": "1.0.0"}],
          "assets": [], "slots": ["SLT-01"],
          "output": {"form": "md", "path": "result.md"},
          "fallback": {"on_failure": "abort", "max_retries": 0},
          "settings": {"seed": 1},
          "digest": "$h"
        }
        """.trimIndent()
        val plan = PlanModel.parse(v1)
        assertFalse(plan.isV2)
        assertNull(plan.rankerVersion)
        assertEquals("mod-brief", plan.steps[0].module)
        assertTrue(PlanModel.formIssues(plan).isEmpty())
    }

    @Test
    fun parsesCoreFixtureWithRankerVersion() {
        val candidates = listOf(
            File("../../fixtures/schema/valid/nf-assembly-plan-v2"),
            File("../fixtures/schema/valid/nf-assembly-plan-v2"),
            File("app/fixtures/schema/valid/nf-assembly-plan-v2")
        )
        val dir = candidates.firstOrNull { it.isDirectory }
        assumeTrue("plan/2 夹具缺失，跳过", dir != null)
        val case3 = File(dir, "case-3.json")
        assumeTrue("case-3.json 缺失，跳过", case3.isFile)
        val plan = PlanModel.parse(case3.readText(Charsets.UTF_8))
        assertTrue(plan.isV2)
        assertEquals("ranker-v0", plan.rankerVersion)
        assertEquals(3, plan.steps.size)
        assertEquals("gate", plan.steps[2].executor)
    }
}
