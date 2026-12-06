package dev.ninfenz.mobile.ui

import androidx.compose.ui.test.assertHeightIsAtLeast
import androidx.compose.ui.test.assertCountEquals
import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onAllNodesWithText
import androidx.compose.ui.test.onLast
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performScrollTo
import androidx.compose.ui.test.performTextClearance
import androidx.compose.ui.test.performTextInput
import androidx.compose.ui.unit.dp
import dev.ninfenz.mobile.data.DiffChange
import dev.ninfenz.mobile.data.DraftDiff
import dev.ninfenz.mobile.data.DraftVersion
import dev.ninfenz.mobile.data.MergeConflict
import dev.ninfenz.mobile.data.MergeResult
import dev.ninfenz.mobile.ui.screens.VersionPane
import dev.ninfenz.mobile.ui.theme.NfTheme
import kotlinx.serialization.json.JsonObject
import org.junit.Assert.assertEquals
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config

@RunWith(RobolectricTestRunner::class)
@Config(sdk = [34], qualifiers = "zh-rCN-w360dp-h640dp-xhdpi")
class VersionPaneTest {
    @get:Rule
    val compose = createComposeRule()

    private fun version(id: String, blocks: Int) = DraftVersion(id, "a".repeat(64), blocks, id)

    @Test
    fun timeTravelListsCommandsAndCallsBack() {
        var travelled: Int? = null
        compose.setContent {
            NfTheme {
                VersionPane(
                    versions = listOf(version("v_001", 1)),
                    diff = null,
                    diffTarget = null,
                    notice = null,
                    error = null,
                    onSave = {},
                    onDiff = {},
                    onRestore = {},
                    onMerge = { _, _, _ -> },
                    commands = listOf(
                        dev.ninfenz.mobile.data.DraftEditorSession.CommandPoint(0, 1, 0L, 3),
                        dev.ninfenz.mobile.data.DraftEditorSession.CommandPoint(1, 2, 0L, 3)
                    ),
                    onTravel = { travelled = it }
                )
            }
        }
        compose.onNodeWithTag("versions_time_travel_title", useUnmergedTree = true).assertExists()
        compose.onNodeWithTag("time_travel_1").performScrollTo().performClick()
        compose.waitForIdle()
        assertEquals(1, travelled)
    }

    @Test
    fun branchButtonCallsBackWithVersionId() {
        var branched: String? = null
        compose.setContent {
            NfTheme {
                VersionPane(
                    versions = listOf(version("v_001", 1), version("v_002", 2)),
                    diff = null,
                    diffTarget = null,
                    notice = null,
                    error = null,
                    onSave = {},
                    onDiff = {},
                    onRestore = {},
                    onMerge = { _, _, _ -> },
                    onBranch = { branched = it }
                )
            }
        }
        compose.onNodeWithTag("versions_branch_v_001").performScrollTo().performClick()
        compose.waitForIdle()
        assertEquals("v_001", branched)
    }

    @Test
    fun mergeFlowPicksBaseAndTheirs() {
        var picked: Pair<String, String>? = null
        var pickedOurs: String? = "unset"
        compose.setContent {
            NfTheme {
                VersionPane(
                    versions = listOf(version("v_001", 1), version("v_002", 2)),
                    diff = null,
                    diffTarget = null,
                    notice = null,
                    error = null,
                    onSave = {},
                    onDiff = {},
                    onRestore = {},
                    onMerge = { ours, base, theirs -> pickedOurs = ours; picked = base to theirs }
                )
            }
        }
        compose.onNodeWithText("保存当前版本").assertHeightIsAtLeast(48.dp)
        // 版本按倒序列出：v_002 在前，点它的「合并」→ 基线 v_002，候选 v_001
        compose.onAllNodesWithText("合并")[0].performClick()
        compose.waitForIdle()
        compose.onAllNodesWithText("v_001").onLast().performClick()
        compose.waitForIdle()
        assertEquals("v_002" to "v_001", picked)
        assertEquals(null, pickedOurs)
    }

    @Test
    fun mergeCanPickOursFromVersions() {
        var picked: Pair<String, String>? = null
        var pickedOurs: String? = "unset"
        compose.setContent {
            NfTheme {
                VersionPane(
                    versions = listOf(version("v_001", 1), version("v_002", 2), version("v_003", 3)),
                    diff = null,
                    diffTarget = null,
                    notice = null,
                    error = null,
                    onSave = {},
                    onDiff = {},
                    onRestore = {},
                    onMerge = { ours, base, theirs -> pickedOurs = ours; picked = base to theirs }
                )
            }
        }
        // 版本倒序：v_003 在前；以 v_003 为基线。
        compose.onAllNodesWithText("合并")[0].performClick()
        compose.waitForIdle()
        compose.onNodeWithTag("versions_merge_ours").performClick()
        compose.waitForIdle()
        compose.onAllNodesWithText("v_001").onLast().performClick()
        compose.waitForIdle()
        compose.onAllNodesWithText("v_002").onLast().performClick()
        compose.waitForIdle()
        assertEquals("v_001", pickedOurs)
        assertEquals("v_003" to "v_002", picked)
    }

    @Test
    fun mergeResultShowsStatsAndOpensMergedDraft() {
        var opened: String? = null
        val result = MergeResult(
            draftId = "d_merged01",
            draft = JsonObject(emptyMap()),
            conflicts = listOf(MergeConflict("b_02", "both-changed", "我这边", "对方那边", null)),
            blocks = 3,
            adoptedFromTheirs = 1,
            keptFromOurs = 2
        )
        compose.setContent {
            NfTheme {
                VersionPane(
                    versions = listOf(version("v_001", 1), version("v_002", 2)),
                    diff = null,
                    diffTarget = null,
                    notice = null,
                    error = null,
                    onSave = {},
                    onDiff = {},
                    onRestore = {},
                    merge = result,
                    onOpenMerged = { opened = it }
                )
            }
        }
        compose.onNodeWithText("合并稿 d_merged01").assertIsDisplayed()
        compose.onNodeWithText("3 块 · 采纳对方 1 · 保留当前 2 · 冲突 1").assertIsDisplayed()
        compose.onNodeWithText("both-changed · b_02").assertIsDisplayed()
        compose.onNodeWithText("我：我这边").assertIsDisplayed()
        compose.onNodeWithText("他：对方那边").assertIsDisplayed()
        compose.onNodeWithText("打开合并稿").performClick()
        compose.waitForIdle()
        assertEquals("d_merged01", opened)
    }

    @Test
    fun pairCompareSendsBothVersionIds() {
        var pair: Pair<String, String>? = null
        compose.setContent {
            NfTheme {
                VersionPane(
                    versions = listOf(version("v_001", 1), version("v_002", 2)),
                    diff = null,
                    diffTarget = null,
                    notice = null,
                    error = null,
                    onSave = {},
                    onDiff = {},
                    onRestore = {},
                    onDiffPair = { a, b -> pair = a to b }
                )
            }
        }
        compose.onNodeWithTag("versions_pair_start_v_001").performScrollTo().performClick()
        compose.waitForIdle()
        compose.onNodeWithTag("versions_pair_compare_v_002").performScrollTo().performClick()
        compose.waitForIdle()
        assertEquals("v_001" to "v_002", pair)
    }

    @Test
    fun pairDiffSupportsSideBySideToggle() {
        compose.setContent {
            NfTheme {
                VersionPane(
                    versions = listOf(version("v_001", 3), version("v_002", 4)),
                    diff = null,
                    diffTarget = null,
                    notice = null,
                    error = null,
                    onSave = {},
                    onDiff = {},
                    onRestore = {},
                    pairDiff = dev.ninfenz.mobile.data.DraftDiff(
                        listOf(dev.ninfenz.mobile.data.DiffChange("changed", "b_01", "旧文", "新文"))
                    ),
                    pairTitle = "v_001 → v_002"
                )
            }
        }
        // 默认逐行列表：没有两列行 tag，旧文本也不出现
        compose.onNodeWithTag("pair_diff_row_b_01").assertDoesNotExist()
        compose.onAllNodesWithText("旧文").assertCountEquals(0)
        compose.onNodeWithTag("pair_diff_mode").performScrollTo().performClick()
        compose.waitForIdle()
        compose.onNodeWithTag("pair_diff_row_b_01").performScrollTo().assertIsDisplayed()
        compose.onAllNodesWithText("旧文").assertCountEquals(1)
        compose.onAllNodesWithText("新文").assertCountEquals(1)
    }

    @Test
    fun conflictOffersTakeOursOrTheirs() {
        var picked: Pair<String, Boolean>? = null
        val merge = MergeResult(
            draftId = "d_m",
            draft = JsonObject(mapOf("id" to kotlinx.serialization.json.JsonPrimitive("d_m"))),
            conflicts = listOf(MergeConflict("b_01", "both-changed", "我方", "对方", "原来")),
            blocks = 2,
            adoptedFromTheirs = 0,
            keptFromOurs = 2
        )
        compose.setContent {
            NfTheme {
                VersionPane(
                    versions = listOf(version("v_001", 2)),
                    diff = null,
                    diffTarget = null,
                    notice = null,
                    error = null,
                    onSave = {},
                    onDiff = {},
                    onRestore = {},
                    merge = merge,
                    onResolveConflict = { id, theirs -> picked = id to theirs }
                )
            }
        }
        compose.onNodeWithTag("conflict_theirs_b_01").performClick()
        compose.waitForIdle()
        assertEquals("b_01" to true, picked)
    }

    @Test
    fun sideBySideShowsOldAndNewColumns() {
        compose.setContent {
            NfTheme {
                VersionPane(
                    versions = listOf(version("v_001", 3)),
                    diff = dev.ninfenz.mobile.data.DraftDiff(
                        listOf(dev.ninfenz.mobile.data.DiffChange("changed", "b_01", "旧文", "新文"))
                    ),
                    diffTarget = "v_001",
                    notice = null,
                    error = null,
                    onSave = {},
                    onDiff = {},
                    onRestore = {}
                )
            }
        }
        compose.onNodeWithText("并排对比").performClick()
        compose.waitForIdle()
        compose.onNodeWithTag("diff_pair_b_01").assertIsDisplayed()
        compose.onNodeWithText("旧文").assertIsDisplayed()
        compose.onNodeWithText("新文").assertIsDisplayed()
    }

    @Test
    fun renameSendsLabelForVersion() {
        var renamed: Pair<String, String>? = null
        compose.setContent {
            NfTheme {
                VersionPane(
                    versions = listOf(version("v_001", 1)),
                    diff = null,
                    diffTarget = null,
                    notice = null,
                    error = null,
                    onSave = {},
                    onDiff = {},
                    onRestore = {},
                    onRename = { id, label -> renamed = id to label }
                )
            }
        }
        compose.onNodeWithText("命名").performClick()
        compose.waitForIdle()
        compose.onNodeWithTag("version_label_input").performTextClearance()
        compose.onNodeWithTag("version_label_input").performTextInput("初稿")
        compose.onNodeWithText("保存名称").performClick()
        compose.waitForIdle()
        assertEquals("v_001" to "初稿", renamed)
    }

    @Test
    fun singleVersionHidesMergeEntry() {
        compose.setContent {
            NfTheme {
                VersionPane(
                    versions = listOf(version("v_001", 1)),
                    diff = null,
                    diffTarget = null,
                    notice = null,
                    error = null,
                    onSave = {},
                    onDiff = {},
                    onRestore = {}
                )
            }
        }
        compose.onNodeWithText("至少两个版本才能合并").assertIsDisplayed()
        assertEquals(0, compose.onAllNodesWithText("合并").fetchSemanticsNodes().size)
    }

    @Test
    fun diffFilterHidesOtherOperations() {
        val diff = DraftDiff(
            listOf(
                DiffChange("added", "b_1", null, "新增正文"),
                DiffChange("removed", "b_2", "被删正文", null)
            )
        )
        compose.setContent {
            NfTheme {
                VersionPane(
                    versions = listOf(version("v_001", 1)),
                    diff = diff,
                    diffTarget = "v_001",
                    notice = null,
                    error = null,
                    onSave = {},
                    onDiff = {},
                    onRestore = {}
                )
            }
        }
        compose.onNodeWithTag("versions_diff_mode").performScrollTo().performClick()
        compose.waitForIdle()
        compose.onNodeWithTag("diff_pair_b_2").performScrollTo().assertIsDisplayed()
        compose.onNodeWithTag("version_filter_added").performScrollTo().performClick()
        compose.waitForIdle()
        compose.onNodeWithTag("diff_pair_b_2").assertDoesNotExist()
    }

    @Test
    fun diffRowJumpsToBlockEditor() {
        var jumped: String? = null
        val diff = DraftDiff(listOf(DiffChange("changed", "b_7", "旧", "新")))
        compose.setContent {
            NfTheme {
                VersionPane(
                    versions = listOf(version("v_001", 1)),
                    diff = diff,
                    diffTarget = "v_001",
                    notice = null,
                    error = null,
                    onSave = {},
                    onDiff = {},
                    onRestore = {},
                    onEditBlock = { jumped = it }
                )
            }
        }
        compose.onNodeWithTag("versions_diff_mode").performScrollTo().performClick()
        compose.waitForIdle()
        compose.onNodeWithTag("diff_pair_b_7").performScrollTo().performClick()
        assertEquals("b_7", jumped)
    }
}
