package dev.ninfenz.mobile.ui

import android.content.Context
import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithText
import androidx.test.core.app.ApplicationProvider
import dev.ninfenz.mobile.data.LibraryStore
import dev.ninfenz.mobile.ui.screens.ImportScreen
import dev.ninfenz.mobile.ui.theme.NfTheme
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config

/** A1：拍照 OCR 入口在导入页可见（相机本身在 Robolectric 里不可用）。 */
@RunWith(RobolectricTestRunner::class)
@Config(sdk = [34], qualifiers = "zh-rCN-w360dp-h640dp-xhdpi")
class ImportCameraEntryTest {
    @get:Rule
    val compose = createComposeRule()

    @Test
    fun photoEntryIsVisible() {
        val context = ApplicationProvider.getApplicationContext<Context>()
        val store = LibraryStore(context.filesDir)
        compose.setContent { NfTheme { ImportScreen(prefill = null, store = store, onBack = {}) } }
        compose.onNodeWithText("拍照 OCR").assertIsDisplayed()
    }
}
