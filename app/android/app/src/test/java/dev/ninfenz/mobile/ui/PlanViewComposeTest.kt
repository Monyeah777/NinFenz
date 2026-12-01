package dev.ninfenz.mobile.ui

import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import dev.ninfenz.mobile.model.AssemblyPlan
import dev.ninfenz.mobile.model.ModuleRecall
import dev.ninfenz.mobile.model.ModuleRecallModel
import dev.ninfenz.mobile.model.PlanModel
import dev.ninfenz.mobile.ui.screens.DeliveryPlanSection
import dev.ninfenz.mobile.ui.screens.DeliveryStepCardsSection
import dev.ninfenz.mobile.core.CoreResponse
import dev.ninfenz.mobile.model.ModuleCandidate
import dev.ninfenz.mobile.model.PendingReplace
import dev.ninfenz.mobile.ui.screens.ModuleCandidatePanel
import dev.ninfenz.mobile.ui.screens.ReplaceConflictDialog
import dev.ninfenz.mobile.ui.theme.NfTheme
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config

/** C3 计划视图：步骤卡与模块候选面板（Robolectric + Compose 语义，无需模拟器）。 */
@RunWith(RobolectricTestRunner::class)
@Config(sdk = [34], qualifiers = "zh-rCN-w360dp-h640dp-xhdpi")
class PlanViewComposeTest {

    @get:Rule
    val compose = createComposeRule()

    private val h = "a".repeat(64)

    private fun plan(granularity: String = """{"module":true,"paragraph":false,"slot":false}"""): AssemblyPlan =
        PlanModel.parse(
            """
            {
              "schema": "nf-assembly-plan/2",
              "pipeline": {"id": "demo", "version": "2.0.0", "digest": "$h"},
              "steps": [
                {"id": "S01", "node": "N01", "stage": "N01", "executor": "module",
                 "module": "mod-brief", "weight": 40, "inputs": ["text"], "outputs": ["outline"],
                 "inputs_digest": "${"1".repeat(64)}"},
                {"id": "S02", "node": "N02", "stage": "N01", "executor": "gate",
                 "weight": 10, "inputs": ["prompt"], "outputs": ["prompt"],
                 "inputs_digest": "${"2".repeat(64)}",
                 "gate": {"prompt": "确认提示词可用？", "block_on": "always"}}
              ],
              "modules": [{"id": "mod-brief", "version": "1.0.0"}],
              "assets": [], "slots": [],
              "output": {"form": "md", "path": "result.md"},
              "fallback": {"on_failure": "abort", "max_retries": 0},
              "settings": {"seed": 42},
              "granularity": $granularity,
              "provenance": {"graph_digest": "$h", "parent_digest": "", "revision": 0, "author": "ai"},
              "digest": "$h"
            }
            """.trimIndent()
        )

    private fun recall(): ModuleRecall = ModuleRecallModel.parse(
        """
        {
          "schema": "nf-module-recall/1",
          "pipeline": "content-assembly-pipeline",
          "ranker": {"version": "ranker-v0"},
          "limit": 20, "considered": 8, "eligible": 1,
          "signals_available": ["context"],
          "signals_missing": ["freq", "success", "recency"],
          "candidates": [
            {"id": "mod-brief", "title": "简报体", "kind": "section", "score": 450,
             "signals": ["context"], "reason": "命中 4 个词（简报、结论）"}
          ],
          "rejected": [{"id": "mod-x", "reason": "pipeline 不兼容"}]
        }
        """.trimIndent()
    )

    @Test
    fun stepCardsShowModuleGateAndDigest() {
        compose.setContent { NfTheme { DeliveryStepCardsSection(plan = plan()) } }
        compose.onNodeWithText("S01").assertIsDisplayed()
        compose.onNodeWithText("mod-brief").assertIsDisplayed()
        compose.onNodeWithText("11111111", substring = true).assertIsDisplayed()
        compose.onNodeWithText("确认提示词可用？", substring = true).assertIsDisplayed()
    }

    @Test
    fun deepGranularityShowsWarningBeforeCompile() {
        compose.setContent {
            NfTheme {
                DeliveryStepCardsSection(plan = plan("""{"module":true,"paragraph":true,"slot":false}"""))
            }
        }
        compose.onNodeWithText("NF-ASM-013", substring = true).assertIsDisplayed()
    }

    @Test
    fun tappingStepInvokesCallback() {
        var picked = ""
        compose.setContent {
            NfTheme { DeliveryStepCardsSection(plan = plan(), onSelectStep = { picked = it }) }
        }
        compose.onNodeWithTag("plan-step-S02").performClick()
        assertEquals("S02", picked)
    }

    @Test
    fun candidatePanelShowsReasonAndMissingSignals() {
        var pickedId = ""
        compose.setContent {
            NfTheme { ModuleCandidatePanel(recall = recall(), onPick = { pickedId = it.id }) }
        }
        compose.onNodeWithText("简报体").assertIsDisplayed()
        compose.onNodeWithText("命中 4 个词", substring = true).assertIsDisplayed()
        compose.onNodeWithText("freq,success,recency", substring = true).assertIsDisplayed()
        compose.onNodeWithTag("module-candidate-mod-brief").performClick()
        assertTrue(pickedId == "mod-brief")
    }

    @Test
    fun deliveryPlanSectionShowsCandidatesWhenRecallArrives() {
        var picked = ""
        compose.setContent {
            NfTheme {
                DeliveryPlanSection(
                    plan = plan(),
                    busy = false,
                    constraintConflicts = emptyList(),
                    onBrowsePlan = {},
                    onCompile = {},
                    recall = recall(),
                    onPickCandidate = { picked = it.id }
                )
            }
        }
        compose.onNodeWithText("简报体").assertIsDisplayed()
        compose.onNodeWithTag("module-candidate-mod-brief").performClick()
        assertEquals("mod-brief", picked)
    }

    @Test
    fun conflictDialogOffersBothSidesAndReportsChoice() {
        var decided: Boolean? = null
        val candidate = ModuleCandidate(
            id = "mod-qa", version = "1.0.0", title = "问答体", kind = "section",
            score = 450, reason = "命中 2 个词", hitTerms = listOf("问答"), signals = listOf("context")
        )
        val pending = PendingReplace(candidate = candidate, conflicts = listOf("S02", "S03"))
        compose.setContent {
            NfTheme { ReplaceConflictDialog(pending = pending, onDecide = { decided = it }, onDismiss = {}) }
        }
        compose.onNodeWithText("问答体", substring = true).assertIsDisplayed()
        compose.onNodeWithText("S02", substring = true).assertIsDisplayed()
        compose.onNodeWithTag("replace-keep-mine").performClick()
        assertEquals(false, decided)
    }

    @Test
    fun pendingReplaceParsesOnlyStructuredConflicts() {
        val candidate = ModuleCandidate(
            id = "mod-qa", version = "1.0.0", title = "问答体", kind = "section",
            score = 0, reason = "", hitTerms = emptyList(), signals = emptyList()
        )
        val parsed = PendingReplace.parse(
            candidate,
            dev.ninfenz.mobile.core.J.parseObject(
                """{"schema":"nf-plan-replace-conflict/1","conflicts":["S02"]}""", "conflict"
            )
        )
        assertEquals(listOf("S02"), parsed?.conflicts)
        assertNull("没有 conflicts 字段就别当冲突", PendingReplace.parse(candidate, null))
    }

    @Test
    fun recallFailureAndLockAreVisibleNotSilent() {
        val pendingFree = plan()
        compose.setContent {
            NfTheme {
                DeliveryPlanSection(
                    plan = pendingFree,
                    busy = false,
                    constraintConflicts = emptyList(),
                    onBrowsePlan = {},
                    onCompile = {},
                    recall = null,
                    recallError = CoreResponse.failure(
                        "NF-E-005", "核心不可用", "检查安装", 4
                    ).error,
                    lockDigest = "deadbeef"
                )
            }
        }
        compose.onNodeWithText("核心不可用", substring = true).assertIsDisplayed()
        compose.onNodeWithText("deadbeef", substring = true).assertIsDisplayed()
        compose.onNodeWithText("不是「没有可用模块」", substring = true).assertIsDisplayed()
    }
}
