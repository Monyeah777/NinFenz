package dev.ninfenz.mobile.ui.shell

import dev.ninfenz.mobile.data.AppMode

/** C2 渐进披露：模式只决定「顶层能看见什么」，不改变已有能力。 */
object ModePolicy {
    private val quick = listOf(TopDestination.LIBRARY, TopDestination.ME)
    private val studio = listOf(
        TopDestination.LIBRARY,
        TopDestination.FLOW,
        TopDestination.ME
    )
    private val expert = listOf(
        TopDestination.LIBRARY,
        TopDestination.FLOW,
        TopDestination.CREATE,
        TopDestination.DELIVER,
        TopDestination.ME
    )

    fun destinations(mode: AppMode): List<TopDestination> = when (mode) {
        AppMode.QUICK -> quick
        AppMode.STUDIO -> studio
        AppMode.EXPERT -> expert
    }

    /** 切换模式后当前目的地不可见时，回落到 Library。 */
    fun fallback(mode: AppMode, current: TopDestination): TopDestination =
        if (current in destinations(mode)) current else TopDestination.LIBRARY
}
