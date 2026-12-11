package dev.ninfenz.mobile.ui

import android.view.View
import dev.ninfenz.mobile.data.LanguageMode
import dev.ninfenz.mobile.ui.shell.LayoutDirectionPolicy
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

/** D5 V1：真 RTL 跟随配置，PSEUDO 强制 RTL。 */
class LayoutDirectionPolicyTest {
    @Test
    fun followsConfiguredDirection() {
        assertTrue(
            LayoutDirectionPolicy.isRtl(LanguageMode.SYSTEM, View.LAYOUT_DIRECTION_RTL)
        )
        assertFalse(
            LayoutDirectionPolicy.isRtl(LanguageMode.SYSTEM, View.LAYOUT_DIRECTION_LTR)
        )
    }

    @Test
    fun pseudoForcesRtlForPreview() {
        assertTrue(
            LayoutDirectionPolicy.isRtl(LanguageMode.PSEUDO, View.LAYOUT_DIRECTION_LTR)
        )
    }
}
