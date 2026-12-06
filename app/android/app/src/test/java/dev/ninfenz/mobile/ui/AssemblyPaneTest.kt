package dev.ninfenz.mobile.ui

import androidx.compose.runtime.getValue
import androidx.compose.runtime.setValue
import androidx.compose.ui.test.assertCountEquals
import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.assertIsNotEnabled
import androidx.compose.ui.test.hasClickAction
import androidx.compose.ui.test.hasText
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onAllNodesWithText
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performTextClearance
import androidx.compose.ui.test.performTextInput
import androidx.compose.ui.test.performClick
import dev.ninfenz.mobile.data.DiffSegment
import dev.ninfenz.mobile.data.SlotFill
import dev.ninfenz.mobile.data.SlotFillResult
import dev.ninfenz.mobile.data.SectionDiff
import dev.ninfenz.mobile.ui.screens.AssemblyPane
import dev.ninfenz.mobile.ui.theme.NfTheme
import kotlinx.serialization.json.put
import org.junit.Assert.assertEquals
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config

@RunWith(RobolectricTestRunner::class)
@Config(sdk = [34], qualifiers = "zh-rCN-w360dp-h640dp-xhdpi")
class AssemblyPaneTest {
    @get:Rule
    val compose = createComposeRule()

    @Test
    fun sectionDiffShowsChangesAndByteVerdict() {
        val md = "# 成品" + "\n\n" + "## 开场" + "\n\n" + "新开场正文。"
        compose.setContent {
            NfTheme {
                AssemblyPane(
                    markdown = md,
                    busy = false,
                    error = null,
                    notice = null,
                    onGenerate = {},
                    onExport = {},
                    sectionResult = md,
                    sectionDiff = listOf(
                        DiffSegment(SectionDiff.REMOVE, "旧开场正文。"),
                        DiffSegment(SectionDiff.SAME, "## 收束"),
                        DiffSegment(SectionDiff.ADD, "新开场正文。")
                    ),
                    sectionOutsideUnchanged = true
                )
            }
        }
        compose.onNodeWithText("目标节以外的字节保持不变").assertIsDisplayed()
        compose.onNodeWithText("− 旧开场正文。", substring = true).assertIsDisplayed()
        compose.onNodeWithText("+ 新开场正文。", substring = true).assertIsDisplayed()
    }

    @Test
    fun lockedSectionCanBeToggledAndSkipped() {
        var locked = setOf("s1")
        var recomputed: String? = null
        compose.setContent {
            NfTheme {
                AssemblyPane(
                    markdown = "# 成品",
                    busy = false,
                    error = null,
                    notice = null,
                    onGenerate = {},
                    onExport = {},
                    sections = listOf("s1" to "开场", "s2" to "收束"),
                    lockedSections = locked,
                    onToggleSectionLock = { id -> locked = if (id in locked) locked - id else locked + id },
                    sectionStaleHint = "其余 1 节沿用上次结果；改动下游建议复验",
                    onRecomputeSection = { recomputed = it }
                )
            }
        }
        compose.onNodeWithTag("section_lock_s1").assertIsDisplayed()
        compose.onNodeWithTag("section_recompute_s1").assertIsNotEnabled()
        compose.onNodeWithTag("section_recompute_s2").performClick()
        assertEquals("s2", recomputed)
        compose.onNodeWithText("其余 1 节沿用上次结果", substring = true).assertIsDisplayed()
        compose.onNodeWithText("已锁定 1 节", substring = true).assertIsDisplayed()
    }

    @Test
    fun reusedSectionShowsCacheNote() {
        compose.setContent {
            NfTheme {
                AssemblyPane(
                    markdown = "# 成品",
                    busy = false,
                    error = null,
                    notice = null,
                    onGenerate = {},
                    onExport = {},
                    sectionReused = true
                )
            }
        }
        compose.onNodeWithTag("section_reused").assertIsDisplayed()
        compose.onNodeWithText("内容未变，已复用上次结果（未重算）").assertIsDisplayed()
    }

    @Test
    fun sectionDiffWarnsWhenOutsideBytesChanged() {
        compose.setContent {
            NfTheme {
                AssemblyPane(
                    markdown = "# 成品",
                    busy = false,
                    error = null,
                    notice = null,
                    onGenerate = {},
                    onExport = {},
                    sectionResult = "# 成品",
                    sectionDiff = listOf(DiffSegment(SectionDiff.ADD, "新正文")),
                    sectionOutsideUnchanged = false
                )
            }
        }
        compose.onNodeWithText("目标节以外的字节发生变化（不应发生，请报告）").assertIsDisplayed()
    }

    @Test
    fun slotValuesAreEditable() {
        var edited: Pair<String, String>? = null
        compose.setContent {
            var values by androidx.compose.runtime.remember {
                androidx.compose.runtime.mutableStateOf(emptyMap<String, String>())
            }
            NfTheme {
                AssemblyPane(
                    markdown = "# 成品",
                    busy = false,
                    error = null,
                    notice = null,
                    onGenerate = {},
                    onExport = {},
                    fills = SlotFillResult(
                        fills = listOf(SlotFill("SLT-01", "钩子", 90, "t", "自动文本")),
                        coverage = 100,
                        exceptions = 0
                    ),
                    slotValues = values,
                    onSlotValueChange = { id, value ->
                        values = values + (id to value)
                        edited = id to value
                    }
                )
            }
        }
        compose.onNodeWithTag("slot_edit_SLT-01").assertIsDisplayed()
        compose.onNodeWithTag("slot_edit_SLT-01").performTextClearance()
        compose.onNodeWithTag("slot_edit_SLT-01").performTextInput("手改")
        compose.waitForIdle()
        assertEquals("SLT-01" to "手改", edited)
    }

    @Test
    fun showsSlotConflictsFromSpecBudget() {
        val spec = kotlinx.serialization.json.buildJsonObject {
            put("schema", "nf-md-spec/1")
            put("slots", kotlinx.serialization.json.JsonArray(listOf(
                kotlinx.serialization.json.buildJsonObject {
                    put("id", "SLT-01"); put("name", "钩子"); put("section", "SEC-01")
                    put("kind", "text"); put("required", true)
                    put("constraints", kotlinx.serialization.json.JsonArray(emptyList()))
                    put("examples", kotlinx.serialization.json.JsonArray(emptyList()))
                    put("acceptance", kotlinx.serialization.json.JsonArray(emptyList()))
                    put("budget", kotlinx.serialization.json.buildJsonObject { put("max_chars", 3) })
                }
            )))
        }
        compose.setContent {
            NfTheme {
                AssemblyPane(
                    markdown = "# 成品",
                    busy = false,
                    error = null,
                    notice = null,
                    onGenerate = {},
                    onExport = {},
                    fills = SlotFillResult(
                        fills = listOf(SlotFill("SLT-01", "钩子", 90, "t", "这是一段超过预算的填充文本")),
                        coverage = 100,
                        exceptions = 0
                    ),
                    slotSpec = spec
                )
            }
        }
        compose.onNodeWithTag("slot_conflict_summary").assertIsDisplayed()
        compose.onNodeWithTag("slot_conflict_SLT-01").assertIsDisplayed()
    }

    @Test
    fun fillsAreGroupedBySection() {
        val spec = kotlinx.serialization.json.buildJsonObject {
            put("schema", "nf-md-spec/1")
            put("sections", kotlinx.serialization.json.JsonArray(listOf(
                kotlinx.serialization.json.buildJsonObject {
                    put("title", "第一章")
                    put("slots", kotlinx.serialization.json.JsonArray(listOf(
                        kotlinx.serialization.json.JsonPrimitive("SLT-01")
                    )))
                },
                kotlinx.serialization.json.buildJsonObject {
                    put("title", "第二章")
                    put("slots", kotlinx.serialization.json.JsonArray(listOf(
                        kotlinx.serialization.json.JsonPrimitive("SLT-02")
                    )))
                }
            )))
        }
        compose.setContent {
            NfTheme {
                AssemblyPane(
                    markdown = "# 成品",
                    busy = false,
                    error = null,
                    notice = null,
                    onGenerate = {},
                    onExport = {},
                    fills = SlotFillResult(
                        fills = listOf(
                            SlotFill("SLT-01", "钩子", 90, "t", "一"),
                            SlotFill("SLT-02", "转折", 80, "t", "二")
                        ),
                        coverage = 100,
                        exceptions = 0
                    ),
                    slotSpec = spec
                )
            }
        }
        compose.onNodeWithTag("slot_group_0").assertExists()
        compose.onNodeWithTag("slot_group_1").assertExists()
        compose.onNodeWithTag("slot_group_coverage_0").assertExists()
        compose.onAllNodesWithText("已填 1/1（100%）").assertCountEquals(2)
        compose.onNodeWithText("第一章").assertExists()
        compose.onNodeWithText("第二章").assertExists()
        compose.onNodeWithTag("slot_edit_SLT-01").assertExists()
        compose.onNodeWithTag("slot_edit_SLT-02").assertExists()
    }

    @Test
    fun collapsingAGroupHidesItsEditorsButKeepsCoverage() {
        val spec = kotlinx.serialization.json.buildJsonObject {
            put("schema", "nf-md-spec/1")
            put("sections", kotlinx.serialization.json.JsonArray(listOf(
                kotlinx.serialization.json.buildJsonObject {
                    put("title", "第一章")
                    put("slots", kotlinx.serialization.json.JsonArray(listOf(
                        kotlinx.serialization.json.JsonPrimitive("SLT-01")
                    )))
                },
                kotlinx.serialization.json.buildJsonObject {
                    put("title", "第二章")
                    put("slots", kotlinx.serialization.json.JsonArray(listOf(
                        kotlinx.serialization.json.JsonPrimitive("SLT-02")
                    )))
                }
            )))
        }
        compose.setContent {
            NfTheme {
                AssemblyPane(
                    markdown = "# 成品",
                    busy = false,
                    error = null,
                    notice = null,
                    onGenerate = {},
                    onExport = {},
                    fills = SlotFillResult(
                        fills = listOf(
                            SlotFill("SLT-01", "钩子", 90, "t", "一"),
                            SlotFill("SLT-02", "转折", 80, "t", "二")
                        ),
                        coverage = 100,
                        exceptions = 0
                    ),
                    slotSpec = spec
                )
            }
        }
        compose.onNodeWithTag("slot_group_toggle_0").performClick()
        compose.waitForIdle()
        // 折叠只隐藏该组编辑行；覆盖率与其它组不受影响。
        compose.onNodeWithTag("slot_edit_SLT-01").assertDoesNotExist()
        compose.onNodeWithTag("slot_group_coverage_0").assertExists()
        compose.onNodeWithTag("slot_edit_SLT-02").assertExists()
        compose.onNodeWithText("展开").performClick()
        compose.waitForIdle()
        compose.onNodeWithTag("slot_edit_SLT-01").assertExists()
    }

    @Test
    fun emptyStateGenerates() {
        var generated = 0
        compose.setContent {
            NfTheme {
                AssemblyPane(
                    markdown = null,
                    busy = false,
                    error = null,
                    notice = null,
                    onGenerate = { generated++ },
                    onExport = {}
                )
            }
        }
        compose.onNodeWithText("还没有成品").assertIsDisplayed()
        compose.onNode(hasText("生成成品") and hasClickAction()).performClick()
        assertEquals(1, generated)
    }

    @Test
    fun previewAndExport() {
        var exported = 0
        var preset: String? = null
        compose.setContent {
            NfTheme {
                AssemblyPane(
                    markdown = "# 成品\n\n正文",
                    busy = false,
                    error = null,
                    notice = "已导出到：/tmp/exports",
                    onGenerate = {},
                    onExport = { exported++ },
                    onExportPreset = { preset = it }
                )
            }
        }
        compose.onNodeWithText("成品已生成").assertIsDisplayed()
        compose.onNodeWithText("已导出到：/tmp/exports").assertIsDisplayed()
        compose.onNode(hasText("导出 Markdown") and hasClickAction()).performClick()
        assertEquals(1, exported)
        compose.onNode(hasText("长文包") and hasClickAction()).performClick()
        assertEquals("longform", preset)
    }
}
