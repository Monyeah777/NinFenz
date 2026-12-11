package dev.ninfenz.mobile.ui

import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onAllNodesWithTag
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performScrollTo
import androidx.compose.ui.test.performTextInput
import dev.ninfenz.mobile.data.DraftSummary
import dev.ninfenz.mobile.data.QuickCards
import dev.ninfenz.mobile.data.QuickModule
import dev.ninfenz.mobile.data.QuickStep
import dev.ninfenz.mobile.data.QuickPhase
import dev.ninfenz.mobile.data.QuickState
import dev.ninfenz.mobile.ui.screens.QuickScreen
import dev.ninfenz.mobile.ui.theme.NfTheme
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import org.junit.Assert.assertEquals
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config

@RunWith(RobolectricTestRunner::class)
@Config(sdk = [34], qualifiers = "zh-rCN-w360dp-h640dp-xhdpi")
class QuickRecentDraftTest {
    @get:Rule
    val compose = createComposeRule()

    @Test
    fun recentDraftOpensEditorTarget() {
        var opened: String? = null
        compose.setContent {
            NfTheme {
                QuickScreen(
                    state = QuickState.Idle,
                    onRun = {},
                    onReset = {},
                    recentDrafts = listOf(DraftSummary("d_01", "上次的草稿", 2, 0L)),
                    onOpenDraft = { opened = it },
                    onBack = {}
                )
            }
        }
        compose.onNodeWithText("最近草稿").performScrollTo().assertIsDisplayed()
        compose.onNodeWithText("上次的草稿").performScrollTo().assertIsDisplayed()
        compose.onNodeWithText("上次的草稿").performScrollTo().performClick()
        assertEquals("d_01", opened)
    }



    @Test
    fun recognizedBriefShowsTitleGenreLength() {
        compose.setContent {
            NfTheme {
                QuickScreen(state = QuickState.Idle, onRun = {}, onReset = {}, onBack = {})
            }
        }
        compose.onNodeWithTag("quick_input").performTextInput("标题：《灯灭之后》，写 800 字小说给初中生")
        compose.onNodeWithTag("quick_brief").performScrollTo().assertIsDisplayed()
        compose.onNodeWithText("体裁：小说", substring = true).assertIsDisplayed()
    }

    @Test
    fun manualModeHidesAgentEntry() {
        compose.setContent {
            NfTheme {
                QuickScreen(
                    state = QuickState.Idle,
                    onRun = {},
                    onReset = {},
                    manualMode = true,
                    onBack = null
                )
            }
        }
        assertEquals(0, compose.onAllNodesWithTag("quick_agent").fetchSemanticsNodes().size)
        compose.onNodeWithText("手动模式：AI/Agent 建议已关闭", substring = true).performScrollTo().assertIsDisplayed()
    }


    @Test
    fun runningShowsPhaseAndCancel() {
        var cancelled = 0
        compose.setContent {
            NfTheme {
                QuickScreen(
                    state = QuickState.Running(QuickPhase.OUTLINE),
                    onRun = {},
                    onReset = {},
                    onCancel = { cancelled++ },
                    onBack = null
                )
            }
        }
        compose.onNodeWithText("正在生成大纲…").assertIsDisplayed()
        compose.onNodeWithTag("quick_cancel").performScrollTo().performClick()
        assertEquals(1, cancelled)
    }

    @Test
    fun failedOffersRetryAndSavedDraft() {
        var retries = 0
        var opened: String? = null
        compose.setContent {
            NfTheme {
                QuickScreen(
                    state = QuickState.Failed("装配失败", draftId = "d_01", input = "素材"),
                    onRun = {},
                    onReset = {},
                    onRetry = { retries++ },
                    onOpenDraft = { opened = it },
                    onBack = null
                )
            }
        }
        compose.onNodeWithTag("quick_retry").performClick()
        assertEquals(1, retries)
        compose.onNodeWithText("打开已保存草稿").performScrollTo().performClick()
        assertEquals("d_01", opened)
    }


    @Test
    fun templateEntryOpensGallery() {
        var templates = 0
        compose.setContent {
            NfTheme {
                QuickScreen(
                    state = QuickState.Idle,
                    onRun = {},
                    onReset = {},
                    onStartFromTemplate = { templates++ },
                    onBack = null
                )
            }
        }
        compose.onNodeWithTag("quick_action_template").performScrollTo().performClick()
        assertEquals(1, templates)
    }

    @Test
    fun doneOffersExport() {
        var publish = 0
        val done = QuickState.Done(
            buildJsonObject { put("id", "d_01") },
            "# 首稿",
            outlineCount = 1,
            previewFailed = false,
            projectId = "p_01"
        )
        compose.setContent {
            NfTheme {
                QuickScreen(
                    state = done,
                    onRun = {},
                    onReset = {},
                    onPublish = { publish++ },
                    onBack = null
                )
            }
        }
        compose.onNodeWithText("导出").performScrollTo().performClick()
        assertEquals(1, publish)
    }


    @Test
    fun cardsShowSectionTitlesAndModuleConstraints() {
        val done = QuickState.Done(
            buildJsonObject { put("id", "d_01") },
            "# 首稿",
            outlineCount = 2,
            previewFailed = false,
            projectId = "p_01"
        )
        compose.setContent {
            NfTheme {
                QuickScreen(
                    state = done,
                    onRun = {},
                    onReset = {},
                    cards = QuickCards(
                        projectId = "p_01",
                        projectTitle = "演示项目",
                        packId = "creator-pack",
                        packVersion = "1.0.0",
                        specTitle = "长文规格",
                        sections = 2,
                        steps = 2,
                        modules = 1,
                        assets = 0,
                        stepTitles = listOf("素材", "切片"),
                        stepDetails = listOf(QuickStep("素材", "stage"), QuickStep("切片", "module")),
                        moduleDetails = listOf(QuickModule("mod-slice", "切片模块", "paragraph", "每段不超过 800 字")),
                        sectionTitles = listOf("开篇", "方法")
                    ),
                    onBack = null
                )
            }
        }
        compose.onNodeWithText("开篇 · 方法").performScrollTo().assertIsDisplayed()
        compose.onNodeWithText("切片模块").performScrollTo().assertIsDisplayed()
        compose.onNodeWithText("paragraph · 每段不超过 800 字").performScrollTo().assertIsDisplayed()
    }

    @Test
    fun quickCardsOpenTheSameProject() {
        var project: String? = null
        var assets = 0
        val done = QuickState.Done(
            buildJsonObject { put("id", "d_01") },
            "# 首稿",
            outlineCount = 2,
            previewFailed = false,
            projectId = "p_01"
        )
        compose.setContent {
            NfTheme {
                QuickScreen(
                    state = done,
                    onRun = {},
                    onReset = {},
                    cards = QuickCards(
                        projectId = "p_01",
                        projectTitle = "演示项目",
                        packId = "creator-pack",
                        packVersion = "1.0.0",
                        specTitle = "长文规格",
                        sections = 2,
                        steps = 3,
                        modules = 2,
                        assets = 1
                    ),
                    onOpenProject = { project = it },
                    onOpenAssets = { assets++ },
                    onBack = null
                )
            }
        }
        compose.onNodeWithText("同一套对象").performScrollTo().assertIsDisplayed()
        compose.onNodeWithText("演示项目").performScrollTo().performClick()
        assertEquals("p_01", project)
        compose.onNodeWithText("素材来源").performScrollTo().performClick()
        assertEquals(1, assets)
    }

    @Test
    fun quickTopLevelHasThreePrimaryActions() {
        var read = 0
        var publish = 0
        compose.setContent {
            NfTheme {
                QuickScreen(
                    state = QuickState.Idle,
                    onRun = {},
                    onReset = {},
                    onRead = { read++ },
                    onPublish = { publish++ },
                    onBack = null
                )
            }
        }
        compose.onNodeWithTag("quick_action_read").performClick()
        compose.onNodeWithTag("quick_action_publish").performClick()
        assertEquals(1, read)
        assertEquals(1, publish)
        compose.onNodeWithText("从素材开始").performScrollTo().assertIsDisplayed()
        compose.onNodeWithText("继续上次").performScrollTo().assertIsDisplayed()
    }
}
