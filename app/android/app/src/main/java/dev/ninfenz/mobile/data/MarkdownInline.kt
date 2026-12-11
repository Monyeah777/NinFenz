package dev.ninfenz.mobile.data

/**
 * A4 行内格式化：只做确定性的 Markdown 包裹/解包，不改块类型、不动其他块。
 *
 * 依据 CommonMark 0.31.2 §6.1（代码）、§6.2（强调）、§6.3（链接）与 GFM §6.5（删除线）。
 * 选区两端的空白不纳入包裹；已包裹则解包；空选区插入成对标记，光标放中间。
 */
data class InlineEdit(
    val text: String,
    val selectionStart: Int,
    val selectionEnd: Int
)

object MarkdownInline {
    const val BOLD = "**"
    const val ITALIC = "*"
    const val CODE = "`"
    const val STRIKE = "~~"

    private val markers = setOf(BOLD, ITALIC, CODE, STRIKE)

    fun toggle(text: String, selectionStart: Int, selectionEnd: Int, marker: String): InlineEdit? {
        if (marker !in markers) return null
        val start = selectionStart.coerceIn(0, text.length)
        val end = selectionEnd.coerceIn(0, text.length)
        val from = minOf(start, end)
        val to = maxOf(start, end)

        // 空选区：插入成对标记，光标夹在中间。
        if (from == to) {
            val next = text.substring(0, from) + marker + marker + text.substring(from)
            val caret = from + marker.length
            return InlineEdit(next, caret, caret)
        }

        // 已包裹（标记在选区外侧）→ 解包。
        if (from >= marker.length && to + marker.length <= text.length &&
            text.substring(from - marker.length, from) == marker &&
            text.substring(to, to + marker.length) == marker
        ) {
            val next = text.substring(0, from - marker.length) +
                text.substring(from, to) + text.substring(to + marker.length)
            return InlineEdit(next, from - marker.length, to - marker.length)
        }

        // 选区本身带标记 → 去掉内部标记。
        val selected = text.substring(from, to)
        if (selected.length > 2 * marker.length &&
            selected.startsWith(marker) && selected.endsWith(marker)
        ) {
            val inner = selected.removePrefix(marker).removeSuffix(marker)
            val next = text.substring(0, from) + inner + text.substring(to)
            return InlineEdit(next, from, from + inner.length)
        }

        // 普通包裹：两端空白留在标记外。
        var coreStart = from
        var coreEnd = to
        while (coreStart < coreEnd && text[coreStart].isWhitespace()) coreStart++
        while (coreEnd > coreStart && text[coreEnd - 1].isWhitespace()) coreEnd--
        if (coreStart == coreEnd) return null
        val next = text.substring(0, coreStart) + marker + text.substring(coreStart, coreEnd) +
            marker + text.substring(coreEnd)
        return InlineEdit(
            text = next,
            selectionStart = coreStart + marker.length,
            selectionEnd = coreEnd + marker.length
        )
    }

    fun link(text: String, selectionStart: Int, selectionEnd: Int, url: String): InlineEdit? {
        val start = selectionStart.coerceIn(0, text.length)
        val end = selectionEnd.coerceIn(0, text.length)
        val from = minOf(start, end)
        val to = maxOf(start, end)
        val cleanUrl = url.trim()
        if (cleanUrl.isEmpty()) return null
        if (from == to) {
            val next = text.substring(0, from) + "[](" + cleanUrl + ")" + text.substring(from)
            val caret = from + 1
            return InlineEdit(next, caret, caret)
        }
        val label = text.substring(from, to)
        val next = text.substring(0, from) + "[" + label + "](" + cleanUrl + ")" + text.substring(to)
        val caret = from + label.length + cleanUrl.length + 4
        return InlineEdit(next, caret, caret)
    }
}
