package dev.ninfenz.mobile.ui.shell

import android.view.View
import dev.ninfenz.mobile.data.LanguageMode

/**
 * D5 V1：界面流向。真 RTL 跟随系统/语言配置（ar/he 或 debug.force_rtl），
 * PSEUDO 仍强制 RTL 用于预览；其余保持配置给出的方向，不再硬编码 LTR。
 */
object LayoutDirectionPolicy {
    fun isRtl(languageMode: LanguageMode, configLayoutDirection: Int): Boolean =
        languageMode == LanguageMode.PSEUDO || configLayoutDirection == View.LAYOUT_DIRECTION_RTL
}
