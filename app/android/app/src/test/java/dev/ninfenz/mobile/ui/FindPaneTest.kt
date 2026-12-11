package dev.ninfenz.mobile.ui

import androidx.compose.runtime.mutableStateOf
import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.assertIsNotEnabled
import androidx.compose.ui.test.assertTextContains
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performScrollTo
import androidx.compose.ui.test.performTextInput
import dev.ninfenz.mobile.ui.screens.FindPane
import dev.ninfenz.mobile.ui.screens.FindPaneState
import dev.ninfenz.mobile.ui.theme.NfTheme
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config

@RunWith(RobolectricTestRunner::class)
@Config(sdk = [34], qualifiers = "zh-rCN-w360dp-h640dp-xhdpi")
class FindPaneTest {
    @get:Rule
    val compose = createComposeRule()

    private fun block(id: String, text: String) = JsonObject(
        mapOf("id" to JsonPrimitive(id), "type" to JsonPrimitive("paragraph"), "text" to JsonPrimitive(text))
    )

    @Test
    fun replaceOneButtonIsEnabledOnlyWithMatchesAndCallsBack() {
        var calls = 0
        compose.setContent {
            NfTheme {
                FindPane(
                    blocks = listOf(block("b_01", "cat cat")),
                    onReplaceAll = { _, _, _, _, _ -> 0 },
                    onSetHeadingLevel = { 0 },
                    onReplaceFirst = { _, _, _, _, _ -> calls++; true }
                )
            }
        }
        compose.onNodeWithTag("find_replace_one").assertIsNotEnabled()
        compose.onNodeWithTag("find_query").performTextInput("cat")
        compose.waitForIdle()
        compose.onNodeWithTag("find_replace_one").performClick()
        compose.waitForIdle()
        assertEquals(1, calls)
        compose.onNodeWithText("已替换 1 处").assertIsDisplayed()
    }

    @Test
    fun impactPreviewListsAffectedBlocksAndJumps() {
        var jumped: String? = null
        compose.setContent {
            NfTheme {
                FindPane(
                    blocks = listOf(block("b_01", "cat here"), block("b_02", "another cat")),
                    onReplaceAll = { _, _, _, _, _ -> 0 },
                    onSetHeadingLevel = { 0 },
                    onJumpBlock = { jumped = it }
                )
            }
        }
        compose.onNodeWithTag("find_query").performTextInput("cat")
        compose.waitForIdle()
        compose.onNodeWithTag("find_impact_count").assertTextContains("影响面：2 块", substring = true)
        compose.onNodeWithTag("find_impact_b_02", useUnmergedTree = true).performClick()
        assertEquals("b_02", jumped)
    }

    @Test
    fun structuralQueryListsHitsAndJumps() {
        val heading = JsonObject(
            mapOf(
                "id" to JsonPrimitive("b_h2"),
                "type" to JsonPrimitive("heading"),
                "level" to JsonPrimitive(2),
                "text" to JsonPrimitive("转折")
            )
        )
        var jumped: String? = null
        compose.setContent {
            NfTheme {
                FindPane(
                    blocks = listOf(block("b_01", "正文"), heading),
                    onReplaceAll = { _, _, _, _, _ -> 0 },
                    onSetHeadingLevel = { 0 },
                    onJumpBlock = { jumped = it }
                )
            }
        }
        compose.onNodeWithTag("find_structural").performClick()
        compose.onNodeWithTag("find_query").performTextInput("h2")
        compose.waitForIdle()
        compose.onNodeWithTag("find_structural_count").assertTextContains("结构命中 1 块", substring = true)
        compose.onNodeWithTag("find_struct_hit_b_h2", useUnmergedTree = true).performClick()
        assertEquals("b_h2", jumped)
    }

    @Test
    fun crossDraftScopeShowsSummaryAndHits() {
        val results = dev.ninfenz.mobile.data.CrossDraftResult(
            hits = listOf(
                dev.ninfenz.mobile.data.CrossDraftHit("d_01", "甲稿", "b_02", "…cat…", 1)
            ),
            draftCount = 1,
            totalHits = 1,
            truncated = false,
            source = dev.ninfenz.mobile.data.SearchSource.CORE
        )
        var opened: Pair<String, String>? = null
        var searched = 0
        compose.setContent {
            NfTheme {
                FindPane(
                    blocks = listOf(block("b_01", "cat")),
                    onReplaceAll = { _, _, _, _, _ -> 0 },
                    onSetHeadingLevel = { 0 },
                    crossResults = results,
                    onSearchAll = { _, _, _, _ -> searched++ },
                    onOpenHit = { draftId, blockId -> opened = draftId to blockId }
                )
            }
        }
        compose.onNodeWithTag("find_query").performTextInput("cat")
        compose.onNodeWithTag("find_scope_all").performClick()
        compose.waitForIdle()
        compose.onNodeWithText("全库命中 1 处 · 1 篇").performScrollTo().assertIsDisplayed()
        // 高亮是 AnnotatedString 的 SpanStyle，不改变文本内容：这里断言文本仍然完整（含 snippet）
        compose.onNodeWithText("甲稿 · …cat…", substring = true).performScrollTo().assertIsDisplayed()
        compose.onNodeWithTag("find_cross_hit_d_01_b_02").performScrollTo().performClick()
        compose.waitForIdle()
        assertEquals("d_01" to "b_02", opened)
        compose.onNodeWithTag("find_search_all").performClick()
        assertEquals(1, searched)
    }

    @Test
    fun forceOfflineChipTogglesCallback() {
        var forced: Boolean? = null
        compose.setContent {
            NfTheme {
                FindPane(
                    blocks = listOf(block("b_01", "cat")),
                    onReplaceAll = { _, _, _, _, _ -> 0 },
                    onSetHeadingLevel = { 0 },
                    crossResults = null,
                    onSearchAll = { _, _, _, _ -> },
                    onOpenHit = { _, _ -> },
                    forceOffline = false,
                    onForceOfflineChange = { forced = it }
                )
            }
        }
        compose.onNodeWithTag("find_query").performTextInput("cat")
        compose.onNodeWithTag("find_scope_all").performClick()
        compose.waitForIdle()
        compose.onNodeWithTag("find_force_offline").assertIsDisplayed().performClick()
        compose.waitForIdle()
        assertEquals(true, forced)
    }

    @Test
    fun offlineSourceIsMarkedInSummary() {
        val results = dev.ninfenz.mobile.data.CrossDraftResult(
            hits = listOf(
                dev.ninfenz.mobile.data.CrossDraftHit("d_01", "甲稿", "b_02", "…cat…", 1)
            ),
            draftCount = 1,
            totalHits = 1,
            truncated = false,
            source = dev.ninfenz.mobile.data.SearchSource.OFFLINE
        )
        compose.setContent {
            NfTheme {
                FindPane(
                    blocks = listOf(block("b_01", "cat")),
                    onReplaceAll = { _, _, _, _, _ -> 0 },
                    onSetHeadingLevel = { 0 },
                    crossResults = results,
                    onSearchAll = { _, _, _, _ -> }
                )
            }
        }
        compose.onNodeWithTag("find_query").performTextInput("cat")
        compose.onNodeWithTag("find_scope_all").performClick()
        compose.waitForIdle()
        compose.onNodeWithText("全库命中 1 处 · 1 篇（离线查找）").assertIsDisplayed()
    }

    @Test
    fun typingShowsMatchesAndReplaceCallsBack() {
        var replaced: Triple<String, String, Boolean>? = null
        compose.setContent {
            NfTheme {
                FindPane(
                    blocks = listOf(block("b_01", "旧标题正文"), block("b_02", "无关")),
                    onReplaceAll = { query, replacement, regex, _, _ ->
                        replaced = Triple(query, replacement, regex)
                        1
                    },
                    onSetHeadingLevel = { 0 }
                )
            }
        }
        compose.onNodeWithTag("find_query").performTextInput("旧")
        compose.waitForIdle()
        compose.onNodeWithText("匹配 1 处").assertIsDisplayed()
        compose.onNodeWithTag("find_replacement").performTextInput("新")
        compose.onNodeWithText("全部替换").performClick()
        assertEquals(Triple("旧", "新", false), replaced)
    }

    @Test
    fun previewShowsReplacementSample() {
        compose.setContent {
            NfTheme {
                FindPane(
                    blocks = listOf(block("b_01", "开头 cat 结尾")),
                    onReplaceAll = { _, _, _, _, _ -> 1 },
                    onSetHeadingLevel = { 0 }
                )
            }
        }
        compose.onNodeWithTag("find_query").performTextInput("cat")
        compose.onNodeWithTag("find_replacement").performTextInput("dog")
        compose.waitForIdle()
        compose.onNodeWithTag("find_replace_sample").assertIsDisplayed()
        compose.onNodeWithText("示例：开头 cat 结尾 → 开头 dog 结尾").assertIsDisplayed()
    }

    @Test
    fun previewCountsReplaceableMatches() {
        compose.setContent {
            NfTheme {
                FindPane(
                    blocks = listOf(block("b_01", "cat cat"), block("b_02", "cat")),
                    onReplaceAll = { _, _, _, _, _ -> 0 },
                    onSetHeadingLevel = { 0 }
                )
            }
        }
        compose.onNodeWithTag("find_query").performTextInput("cat")
        compose.waitForIdle()
        compose.onNodeWithText("将替换 3 处").assertIsDisplayed()
    }

    @Test
    fun noMatchPreviewDisablesReplace() {
        compose.setContent {
            NfTheme {
                FindPane(
                    blocks = listOf(block("b_01", "无关正文")),
                    onReplaceAll = { _, _, _, _, _ -> 0 },
                    onSetHeadingLevel = { 0 }
                )
            }
        }
        compose.onNodeWithTag("find_query").performTextInput("zzz")
        compose.waitForIdle()
        compose.onNodeWithTag("find_preview").assertTextContains("无匹配")
        compose.onNodeWithText("全部替换").assertIsNotEnabled()
    }

    @Test
    fun wholeWordToggleNarrowsMatches() {
        compose.setContent {
            NfTheme {
                FindPane(
                    blocks = listOf(block("b_01", "cat category")),
                    onReplaceAll = { _, _, _, _, _ -> 0 },
                    onSetHeadingLevel = { 0 }
                )
            }
        }
        compose.onNodeWithTag("find_query").performTextInput("cat")
        compose.waitForIdle()
        compose.onNodeWithText("匹配 2 处").assertIsDisplayed()
        compose.onNodeWithTag("find_whole_word").performClick()
        compose.waitForIdle()
        compose.onNodeWithText("匹配 1 处").assertIsDisplayed()
    }

    @Test
    fun queryAndOptionsSurvivePaneRemount() {
        val state = mutableStateOf(FindPaneState())
        val visible = mutableStateOf(true)
        compose.setContent {
            NfTheme {
                if (visible.value) {
                    FindPane(
                        blocks = listOf(block("b_01", "cat category")),
                        onReplaceAll = { _, _, _, _, _ -> 0 },
                        onSetHeadingLevel = { 0 },
                        initialState = state.value,
                        onStateChange = { state.value = it }
                    )
                }
            }
        }
        compose.onNodeWithTag("find_query").performTextInput("cat")
        compose.onNodeWithTag("find_whole_word").performClick()
        compose.waitForIdle()
        assertTrue("查询应回传给编辑器", state.value.query == "cat")
        assertTrue("全词勾选应回传", state.value.wholeWord)

        visible.value = false
        compose.waitForIdle()
        visible.value = true
        compose.waitForIdle()
        compose.onNodeWithTag("find_query").assertTextContains("cat")
        compose.onNodeWithText("匹配 1 处").assertIsDisplayed()
    }

    @Test
    fun replaceOneReportsRemainingWhenCountDropsByOne() {
        val blocksState = mutableStateOf(listOf(block("b_01", "cat cat")))
        compose.setContent {
            NfTheme {
                FindPane(
                    blocks = blocksState.value,
                    onReplaceAll = { _, _, _, _, _ -> 0 },
                    onSetHeadingLevel = { 0 },
                    onReplaceFirst = { _, _, _, _, _ ->
                        blocksState.value = listOf(block("b_01", "cat dog"))
                        true
                    }
                )
            }
        }
        compose.onNodeWithTag("find_query").performTextInput("cat")
        compose.waitForIdle()
        compose.onNodeWithTag("find_replace_one").performClick()
        compose.waitForIdle()
        compose.onNodeWithText("已替换 1 处（剩余 1 处）").assertIsDisplayed()
    }

    @Test
    fun replaceOneFallsBackToNeutralWhenCountIsInconsistent() {
        val blocksState = mutableStateOf(listOf(block("b_01", "cat cat")))
        compose.setContent {
            NfTheme {
                FindPane(
                    blocks = blocksState.value,
                    onReplaceAll = { _, _, _, _, _ -> 0 },
                    onSetHeadingLevel = { 0 },
                    onReplaceFirst = { _, _, _, _, _ ->
                        // 替换文本与查询相同：正文变了但匹配数没减少，不能声称「剩余」
                        blocksState.value = listOf(block("b_01", "cat cat "))
                        true
                    }
                )
            }
        }
        compose.onNodeWithTag("find_query").performTextInput("cat")
        compose.waitForIdle()
        compose.onNodeWithTag("find_replace_one").performClick()
        compose.waitForIdle()
        compose.onNodeWithText("当前匹配 2 处").assertIsDisplayed()
    }

    @Test
    fun manyMatchesRequireReplaceConfirmation() {
        var calls = 0
        val blocks = (0 until 30).map { block("b_%02d".format(it), "a") }
        compose.setContent {
            NfTheme {
                FindPane(
                    blocks = blocks,
                    onReplaceAll = { _, _, _, _, _ -> calls++; 30 },
                    onSetHeadingLevel = { 0 }
                )
            }
        }
        compose.onNodeWithTag("find_query").performTextInput("a")
        compose.waitForIdle()
        compose.onNodeWithTag("find_replace_all").performScrollTo().performClick()
        compose.waitForIdle()
        assertEquals(0, calls)
        compose.onNodeWithTag("find_replace_confirm").performScrollTo().performClick()
        compose.waitForIdle()
        assertEquals(1, calls)
    }
}
