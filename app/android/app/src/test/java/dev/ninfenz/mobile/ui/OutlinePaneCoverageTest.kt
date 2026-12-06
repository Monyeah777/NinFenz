package dev.ninfenz.mobile.ui

import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performScrollTo
import androidx.compose.ui.test.onNodeWithText
import dev.ninfenz.mobile.data.OutlineCoverage
import dev.ninfenz.mobile.data.OutlineItem
import dev.ninfenz.mobile.ui.screens.OutlinePane
import dev.ninfenz.mobile.ui.theme.NfTheme
import org.junit.Assert.assertEquals
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config

@RunWith(RobolectricTestRunner::class)
@Config(sdk = [34], qualifiers = "zh-rCN-w360dp-h640dp-xhdpi")
class OutlinePaneCoverageTest {
    @get:Rule
    val compose = createComposeRule()

    @Test
    fun showsCoverageAndPerSectionMarkers() {
        compose.setContent {
            NfTheme {
                OutlinePane(
                    items = listOf(
                        OutlineItem("o_1", "一", 1, listOf("b_02")),
                        OutlineItem("o_2", "二", 1, emptyList())
                    ),
                    dirty = false,
                    busy = false,
                    notice = null,
                    error = null,
                    coverage = OutlineCoverage(listOf(true, false)),
                    onApplySuggestion = {},
                    onSave = {},
                    onMoveUp = {},
                    onMoveDown = {},
                    onRename = { _, _ -> },
                    onMerge = {},
                    onSplit = {},
                    onDelete = {}
                )
            }
        }
        compose.onNodeWithTag("outline_coverage").assertIsDisplayed()
        compose.onNodeWithText("覆盖率：已写 1/2 节（50%）").assertIsDisplayed()
        compose.onNodeWithText("✓ 一").assertIsDisplayed()
        compose.onNodeWithText("○ 二").assertIsDisplayed()
    }

    @Test
    fun lockedSectionShowsBadgeAndToggleCallsBack() {
        var toggled: String? = null
        compose.setContent {
            NfTheme {
                OutlinePane(
                    items = listOf(OutlineItem("o_1", "一", 1, listOf("b_02"))),
                    dirty = false, busy = false, notice = null, error = null,
                    onApplySuggestion = {}, onSave = {},
                    onMoveUp = {}, onMoveDown = {}, onRename = { _, _ -> },
                    onMerge = {}, onSplit = {}, onDelete = {},
                    lockedIds = setOf("o_1"), onToggleLock = { toggled = it }
                )
            }
        }
        compose.onNodeWithText("已锁定").assertIsDisplayed()
        compose.onNodeWithTag("outline_menu_0").performClick()
        compose.onNodeWithTag("outline_lock_0").performClick()
        assertEquals("o_1", toggled)
    }

    @Test
    fun chapterTemplateMenuSendsTitlesAndLevel() {
        var applied: Pair<List<String>, Int>? = null
        compose.setContent {
            NfTheme {
                OutlinePane(
                    items = emptyList(),
                    dirty = false,
                    busy = false,
                    notice = null,
                    error = null,
                    onApplySuggestion = {},
                    onSave = {},
                    onMoveUp = {},
                    onMoveDown = {},
                    onRename = { _, _ -> },
                    onMerge = {},
                    onSplit = {},
                    onDelete = {},
                    chapterTemplates = listOf(
                        dev.ninfenz.mobile.data.ChapterTemplates.byId("report")!! to
                            listOf("摘要", "背景", "发现", "建议")
                    ),
                    onApplyChapterTemplate = { titles, level -> applied = titles to level }
                )
            }
        }
        compose.onNodeWithTag("outline_templates").performScrollTo().assertIsDisplayed()
        compose.onNodeWithText("章节模板").performClick()
        compose.waitForIdle()
        compose.onNodeWithTag("outline_template_report").performScrollTo().performClick()
        compose.waitForIdle()
        assertEquals(4, applied!!.first.size)
        assertEquals(1, applied!!.second)
    }

    @Test
    fun showsLengthSpreadWhenProvided() {
        compose.setContent {
            NfTheme {
                OutlinePane(
                    items = listOf(OutlineItem("o_1", "一", 1, listOf("b_02"))),
                    dirty = false,
                    busy = false,
                    notice = null,
                    error = null,
                    balance = 7,
                    onApplySuggestion = {},
                    onSave = {},
                    onMoveUp = {},
                    onMoveDown = {},
                    onRename = { _, _ -> },
                    onMerge = {},
                    onSplit = {},
                    onDelete = {}
                )
            }
        }
        compose.onNodeWithTag("outline_balance").assertIsDisplayed()
        compose.onNodeWithText("长度偏差 7（越小越均衡）").assertIsDisplayed()
    }
}
