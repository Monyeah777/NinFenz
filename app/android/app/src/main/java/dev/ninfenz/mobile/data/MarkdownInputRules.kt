package dev.ninfenz.mobile.data

/**
 * A4 Markdown 输入规则：行首标记 + 空格触发块类型转换（CommonMark §4.2/§4.5/§5.1/§5.2）。
 *
 * 只在“刚敲完标记”这一瞬命中：光标必须在标记末尾、标记前没有其他字符、标记后没有内容；
 * 由调用方保证输入法组合态（composition）为空，避免中文候选期误转换。
 */
data class InputRuleResult(
    val type: String,
    val text: String,
    val cursor: Int,
    val headingLevel: Int? = null
)

object MarkdownInputRules {
    fun apply(text: String, cursor: Int): InputRuleResult? {
        if (cursor <= 0 || cursor > text.length) return null
        if (cursor != text.length) return null
        val head = text.substring(0, cursor)
        if (head.length < 2) return null

        val heading = Regex("""^(#{1,6}) $""").find(head)
        if (heading != null) {
            val level = heading.groupValues[1].length
            return InputRuleResult("heading", "", 0, level)
        }
        return when {
            head == "- " || head == "* " -> InputRuleResult("list", "", 0)
            head.matches(Regex("""^\d+\. $""")) -> InputRuleResult("list", "", 0)
            head == "> " -> InputRuleResult("quote", "", 0)
            head == "```" -> InputRuleResult("code", "", 0)
            else -> null
        }
    }
}
