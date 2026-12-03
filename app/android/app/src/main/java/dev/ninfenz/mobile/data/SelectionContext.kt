package dev.ninfenz.mobile.data

/**
 * A5 选区上下文：`end` 为**开区间**（与 substring 一致）。
 * 只做定位/切片/回填三件纯事，不做任何「猜测式」容错——非法区间一律返回 null。
 */
data class TextSelection(val start: Int, val end: Int) {
    val length: Int get() = (end - start).coerceAtLeast(0)

    fun isValidFor(text: String): Boolean =
        start >= 0 && end <= text.length && start < end

    fun sliceOf(text: String): String? = if (isValidFor(text)) text.substring(start, end) else null

    /** 用 replacement 替换选区，返回完整新文本；非法区间返回 null。 */
    fun replaceIn(text: String, replacement: String): String? =
        if (isValidFor(text)) text.substring(0, start) + replacement + text.substring(end) else null

    companion object {
        /** 在文本中定位片段（首次出现）；空白片段或找不到返回 null。 */
        fun locate(text: String, fragment: String): TextSelection? {
            if (fragment.isBlank()) return null
            val index = text.indexOf(fragment)
            if (index < 0) return null
            return TextSelection(index, index + fragment.length)
        }
    }
}
