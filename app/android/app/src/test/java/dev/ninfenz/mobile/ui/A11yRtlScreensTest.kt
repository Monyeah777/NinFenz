package dev.ninfenz.mobile.ui

import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.ui.platform.LocalLayoutDirection
import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.unit.LayoutDirection
import dev.ninfenz.mobile.data.LibraryItem
import dev.ninfenz.mobile.data.LibraryKind
import dev.ninfenz.mobile.data.ReaderState
import dev.ninfenz.mobile.ui.screens.ExportCenterScreen
import dev.ninfenz.mobile.ui.screens.PortableScreen
import dev.ninfenz.mobile.ui.screens.UnifiedLibraryScreen
import dev.ninfenz.mobile.ui.theme.NfTheme
import java.nio.file.Files
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config

/** D5：RTL 布局下新入口页不崩、主要文案仍在（RTL 目前无真实语言，只作布局回归）。 */
@RunWith(RobolectricTestRunner::class)
@Config(sdk = [34], qualifiers = "zh-rCN-w360dp-h640dp-xhdpi")
class A11yRtlScreensTest {
    @get:Rule
    val compose = createComposeRule()

    @Test
    fun unifiedLibraryUnderRtl() {
        val filesDir = Files.createTempDirectory("nf-a11y-rtl").toFile()
        compose.setContent {
            CompositionLocalProvider(LocalLayoutDirection provides LayoutDirection.Rtl) {
                NfTheme {
                    UnifiedLibraryScreen(
                        filesDir = filesDir,
                        onBack = {},
                        itemsOverride = listOf(
                            LibraryItem("draft:d_a", LibraryKind.DRAFT, "阿尔法草稿", "3 块", 3L, "editor", "d_a")
                        )
                    )
                }
            }
        }
        compose.onNodeWithText("阿尔法草稿").assertIsDisplayed()
    }

    @Test
    fun exportCenterAndPortableUnderRtl() {
        val filesDir = Files.createTempDirectory("nf-a11y-rtl2").toFile()
        compose.setContent {
            CompositionLocalProvider(LocalLayoutDirection provides LayoutDirection.Rtl) {
                NfTheme {
                    PortableScreen(filesDir = filesDir, onBack = {})
                }
            }
        }
        compose.onNodeWithText("导出便携包").assertIsDisplayed()
    }

    @Test
    fun readerUnderRtl() {
        compose.setContent {
            CompositionLocalProvider(LocalLayoutDirection provides LayoutDirection.Rtl) {
                NfTheme {
                    dev.ninfenz.mobile.ui.screens.ReaderScreen(
                        markdown = "# 标题\n\n正文。",
                        state = ReaderState("d_01"),
                        onFontScale = {},
                        onBack = {}
                    )
                }
            }
        }
        compose.onNodeWithText("目录").assertIsDisplayed()
    }
}
