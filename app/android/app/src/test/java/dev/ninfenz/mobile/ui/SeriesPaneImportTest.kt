package dev.ninfenz.mobile.ui

import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performScrollTo
import androidx.compose.ui.test.performTextInput
import dev.ninfenz.mobile.ui.screens.SeriesPane
import dev.ninfenz.mobile.ui.theme.NfTheme
import org.junit.Assert.assertEquals
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config

/** B5 CSV/多文件输入：入口回调、导入标签填入输入框、创建用导入后的标签。 */
@RunWith(RobolectricTestRunner::class)
@Config(sdk = [34], qualifiers = "zh-rCN-w360dp-h640dp-xhdpi")
class SeriesPaneImportTest {

    @get:Rule
    val compose = createComposeRule()

    @Test
    fun importPickersAndApplyFillInputs() {
        var csv = 0
        var files = 0
        var consumed = false
        var created: List<String>? = null
        compose.setContent {
            NfTheme {
                SeriesPane(
                    series = emptyList(),
                    busy = false,
                    notice = null,
                    error = null,
                    onRun = {},
                    onCreate = { _, labels, _ -> created = labels },
                    importedLabels = listOf("第一章", "第二章"),
                    onImportConsumed = { consumed = true },
                    onPickCsv = { csv++ },
                    onPickFiles = { files++ }
                )
            }
        }
        compose.onNodeWithText("已导入 2 条标签").performScrollTo().assertIsDisplayed()
        compose.onNodeWithTag("series_pick_csv").performScrollTo().performClick()
        compose.onNodeWithTag("series_pick_files").performScrollTo().performClick()
        assertEquals(1, csv)
        assertEquals(1, files)

        compose.onNodeWithTag("series_create_title").performScrollTo().performTextInput("系列")
        compose.onNodeWithTag("series_apply_import").performScrollTo().performClick()
        compose.onNodeWithText("创建系列").performScrollTo().performClick()
        assertEquals(listOf("第一章", "第二章"), created)
        assertEquals(true, consumed)
    }
}
