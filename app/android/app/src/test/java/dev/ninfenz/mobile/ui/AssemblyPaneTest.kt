package dev.ninfenz.mobile.ui

import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.hasClickAction
import androidx.compose.ui.test.hasText
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import dev.ninfenz.mobile.ui.screens.AssemblyPane
import dev.ninfenz.mobile.ui.theme.NfTheme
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
