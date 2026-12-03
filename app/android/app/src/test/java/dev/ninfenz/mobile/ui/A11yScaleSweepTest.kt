package dev.ninfenz.mobile.ui

import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithText
import dev.ninfenz.mobile.data.LibraryItem
import dev.ninfenz.mobile.data.LibraryKind
import dev.ninfenz.mobile.data.ReaderState
import dev.ninfenz.mobile.ui.screens.ExportCenterScreen
import dev.ninfenz.mobile.ui.screens.PortableScreen
import dev.ninfenz.mobile.ui.screens.RecipeScreen
import dev.ninfenz.mobile.ui.screens.UnifiedLibraryScreen
import dev.ninfenz.mobile.ui.theme.NfTheme
import java.nio.file.Files
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config

/** D5：字体 200% 下，新入口页的主要文案仍可见（不崩溃、不被布局挤没）。 */
@RunWith(RobolectricTestRunner::class)
@Config(sdk = [34], qualifiers = "zh-rCN-w360dp-h640dp-xhdpi", fontScale = 2.0f)
class A11yScaleSweepTest {
    @get:Rule
    val compose = createComposeRule()

    private val items = listOf(
        LibraryItem("draft:d_a", LibraryKind.DRAFT, "阿尔法草稿", "3 块", 3L, "editor", "d_a"),
        LibraryItem("project:proj", LibraryKind.PROJECT, "项目一", "draft", 2L, "project", "proj")
    )

    private fun dir() = Files.createTempDirectory("nf-a11y-scale").toFile()

    @Test
    fun unifiedLibraryAt200Percent() {
        val filesDir = dir()
        compose.setContent {
            NfTheme {
                UnifiedLibraryScreen(
                    filesDir = filesDir,
                    onBack = {},
                    itemsOverride = items
                )
            }
        }
        compose.onNodeWithText("我的库").assertIsDisplayed()
        compose.onNodeWithText("阿尔法草稿").assertIsDisplayed()
        compose.onNodeWithText("收藏").assertIsDisplayed()
    }

    @Test
    fun exportCenterAt200Percent() {
        val filesDir = dir()
        compose.setContent {
            NfTheme {
                ExportCenterScreen(
                    filesDir = filesDir,
                    onBack = {},
                    draftsOverride = emptyList()
                )
            }
        }
        compose.onNodeWithText("导出中心").assertIsDisplayed()
        compose.onNodeWithText("还没有草稿").assertIsDisplayed()
    }

    @Test
    fun portableAt200Percent() {
        val filesDir = dir()
        compose.setContent {
            NfTheme {
                PortableScreen(filesDir = filesDir, onBack = {})
            }
        }
        compose.onNodeWithText("便携迁移").assertIsDisplayed()
        compose.onNodeWithText("导出便携包").assertIsDisplayed()
    }

    @Test
    fun recipeScreenAt200Percent() {
        val filesDir = dir()
        compose.setContent {
            NfTheme {
                RecipeScreen(filesDir = filesDir, onBack = {})
            }
        }
        compose.onNodeWithText("配方").assertIsDisplayed()
        compose.onNodeWithText("新建配方").assertIsDisplayed()
    }

    @Test
    fun readerAt200Percent() {
        compose.setContent {
            NfTheme {
                dev.ninfenz.mobile.ui.screens.ReaderScreen(
                    markdown = "# 第一章\n\n正文段落。\n\n## 第二节\n\n更多正文。",
                    state = ReaderState("d_01"),
                    onFontScale = {},
                    onBack = {}
                )
            }
        }
        compose.onNodeWithText("目录").assertIsDisplayed()
        compose.onNodeWithText("专注").assertIsDisplayed()
    }
}
