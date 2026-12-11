package dev.ninfenz.mobile.ui

import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.assertIsEnabled
import androidx.compose.ui.test.assertIsNotEnabled
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performScrollTo
import androidx.compose.ui.test.performTextInput
import dev.ninfenz.mobile.data.QualityIssue
import dev.ninfenz.mobile.data.StyleProfile
import dev.ninfenz.mobile.data.key
import dev.ninfenz.mobile.ui.screens.QualityPane
import dev.ninfenz.mobile.ui.theme.NfTheme
import org.junit.Assert.assertEquals
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config

@RunWith(RobolectricTestRunner::class)
@Config(sdk = [34], qualifiers = "zh-rCN-w360dp-h640dp-xhdpi")
class QualityPaneTest {
    @get:Rule
    val compose = createComposeRule()

    @Test
    fun staleMarkerShowsAndRechecks() {
        var checks = 0
        compose.setContent {
            NfTheme {
                QualityPane(
                    styles = emptyList(),
                    selected = null,
                    issues = emptyList(),
                    busy = false,
                    error = null,
                    notice = null,
                    onSelect = {},
                    onCheck = { checks++ },
                    onSaveStyle = {},
                    stale = true
                )
            }
        }
        compose.onNodeWithTag("quality_stale").performScrollTo().assertIsDisplayed()
        compose.onNodeWithText("正文已变更，结果可能过期").assertIsDisplayed()
        compose.onNodeWithTag("quality_recheck").performScrollTo().performClick()
        assertEquals(1, checks)
    }

    @Test
    fun fingerprintAndAiReviewSurface() {
        var reviews = 0
        compose.setContent {
            NfTheme {
                QualityPane(
                    styles = emptyList(),
                    selected = null,
                    issues = emptyList(),
                    busy = false,
                    error = null,
                    notice = null,
                    onSelect = {},
                    onCheck = {},
                    onSaveStyle = {},
                    fingerprint = dev.ninfenz.mobile.data.StyleFingerprint(
                        sentences = 12, meanSentence = 18.5, longSentenceRatio = 0.25,
                        commaPer100 = 3.2, firstPerson = 4, secondPerson = 0, thirdPerson = 2, connectors = 3
                    ),
                    reviewNote = "1. 开头太长",
                    onReview = { reviews++ }
                )
            }
        }
        compose.onNodeWithTag("quality_fingerprint").performScrollTo().assertIsDisplayed()
        compose.onNodeWithText("指纹：", substring = true).assertIsDisplayed()
        compose.onNodeWithTag("quality_fingerprint_person").assertIsDisplayed()
        compose.onNodeWithTag("quality_ai_review").performScrollTo().performClick()
        assertEquals(1, reviews)
        compose.onNodeWithTag("quality_ai_review_note").assertIsDisplayed()
    }

    @Test
    fun freshResultShowsNoStaleMarker() {
        compose.setContent {
            NfTheme {
                QualityPane(
                    styles = emptyList(),
                    selected = null,
                    issues = emptyList(),
                    busy = false,
                    error = null,
                    notice = null,
                    onSelect = {},
                    onCheck = {},
                    onSaveStyle = {},
                    stale = false
                )
            }
        }
        compose.onNodeWithText("正文已变更，结果可能过期").assertDoesNotExist()
        compose.onNodeWithTag("quality_recheck").assertDoesNotExist()
    }

    @Test
    fun autoFixButtonCallsBack() {
        var fixed = 0
        compose.setContent {
            NfTheme {
                QualityPane(
                    styles = emptyList(),
                    selected = null,
                    issues = emptyList(),
                    busy = false,
                    error = null,
                    notice = "已修 2 处（可撤销）",
                    onSelect = {},
                    onCheck = {},
                    onSaveStyle = {},
                    onAutoFix = { fixed++ }
                )
            }
        }
        compose.onNodeWithText("已修 2 处（可撤销）").assertIsDisplayed()
        compose.onNodeWithTag("quality_auto_fix").performScrollTo().assertIsDisplayed().performClick()
        assertEquals(1, fixed)
    }

    @Test
    fun applyStyleRequiresSelection() {
        compose.setContent {
            NfTheme {
                QualityPane(
                    styles = emptyList(),
                    selected = null,
                    issues = emptyList(),
                    busy = false,
                    error = null,
                    notice = null,
                    onSelect = {},
                    onCheck = {},
                    onSaveStyle = {}
                )
            }
        }
        compose.onNodeWithTag("quality_apply_style").performScrollTo().assertIsNotEnabled()
    }

    @Test
    fun applyStyleCallsBackWithSelectedProfile() {
        var applied = 0
        compose.setContent {
            NfTheme {
                QualityPane(
                    styles = emptyList(),
                    selected = StyleProfile("s1", "风格", banned = listOf("bad")),
                    issues = emptyList(),
                    busy = false,
                    error = null,
                    notice = null,
                    onSelect = {},
                    onCheck = {},
                    onSaveStyle = {},
                    onApplyStyle = { applied++ }
                )
            }
        }
        compose.onNodeWithTag("quality_apply_style").performScrollTo().assertIsEnabled().performClick()
        assertEquals(1, applied)
    }

    @Test
    fun editingStylePreservesTonePersonAndId() {
        val selected = StyleProfile(
            id = "st-keep",
            name = "我的风格",
            tone = "冷静",
            person = "第一人称",
            maxSentence = 30
        )
        var saved: StyleProfile? = null
        var deleted: StyleProfile? = null
        compose.setContent {
            NfTheme {
                QualityPane(
                    styles = listOf(selected),
                    selected = selected,
                    issues = emptyList(),
                    busy = false,
                    error = null,
                    notice = null,
                    onSelect = {},
                    onCheck = {},
                    onSaveStyle = { saved = it },
                    onDeleteStyle = { deleted = it }
                )
            }
        }
        compose.onNodeWithText("保存风格").performScrollTo().performClick()
        assertEquals("st-keep", saved!!.id)
        assertEquals("冷静", saved!!.tone)
        assertEquals("第一人称", saved!!.person)
        assertEquals(30, saved!!.maxSentence)

        compose.onNodeWithTag("quality_delete_style").performScrollTo().performClick()
        assertEquals(selected, deleted)
    }

    @Test
    fun issueCanBeIgnoredAndHidden() {
        val issue = QualityIssue("QL-001", "warn", "readability", "b_01", "句子偏长")
        var ignored: QualityIssue? = null
        compose.setContent {
            NfTheme {
                QualityPane(
                    styles = emptyList(),
                    selected = null,
                    issues = listOf(issue),
                    busy = false,
                    error = null,
                    notice = null,
                    onSelect = {},
                    onCheck = {},
                    onSaveStyle = {},
                    onIgnore = { ignored = it }
                )
            }
        }
        compose.onNodeWithTag("quality_ignore_" + issue.key())
            .performScrollTo().performClick()
        assertEquals(issue, ignored)
    }

    @Test
    fun bulkIgnoreSameCodeAndSeverityFilter() {
        val issues = listOf(
            QualityIssue("QL-001", "warn", "readability", "b_01", "长句"),
            QualityIssue("QL-001", "warn", "readability", "b_02", "长句")
        )
        var code: String? = null
        compose.setContent {
            NfTheme {
                QualityPane(
                    styles = emptyList(),
                    selected = null,
                    issues = issues,
                    busy = false,
                    error = null,
                    notice = null,
                    onSelect = {},
                    onCheck = {},
                    onSaveStyle = {},
                    onIgnoreCode = { code = it }
                )
            }
        }
        compose.onNodeWithTag("quality_ignore_code_" + issues[0].key()).performScrollTo().performClick()
        assertEquals("QL-001", code)
        compose.onNodeWithTag("quality_severity_error").performScrollTo().performClick()
    }
}
