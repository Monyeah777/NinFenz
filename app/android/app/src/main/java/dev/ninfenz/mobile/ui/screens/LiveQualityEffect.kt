package dev.ninfenz.mobile.ui.screens

import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import kotlinx.coroutines.delay

/**
 * B7 编辑中防抖实时检查：面板打开时，正文或风格变化后等 [debounceMs] 再检查。
 * 变化会重启 effect（上一次等待被取消），因此连续输入只在停顿后检查一次。
 */
@Composable
internal fun LiveQualityEffect(
    enabled: Boolean,
    key: Any?,
    debounceMs: Long = LiveQuality.DEFAULT_DEBOUNCE_MS,
    check: suspend () -> Unit
) {
    LaunchedEffect(enabled, key) {
        if (!enabled) return@LaunchedEffect
        delay(debounceMs)
        check()
    }
}

/** 防抖参数集中一处，避免 UI 与测试各写一个魔数。 */
internal object LiveQuality {
    const val DEFAULT_DEBOUNCE_MS: Long = 800L
}
