package dev.ninfenz.mobile.data

/**
 * A2 顶尖化：从「一句话任务」里抽出可执行 brief（标题/体裁/目标字数/受众）。
 *
 * 纯规则、离线、确定性；只认显式写法（`标题：`、`800 字`、`给初中生`、体裁关键词），
 * 不猜隐含意图——抽不到就返回 null，交给 [QuickTitles] 与默认流程。
 */
data class QuickBrief(
    val title: String? = null,
    val genre: String? = null,
    val targetChars: Int? = null,
    val audience: String? = null
) {
    val empty: Boolean get() = title == null && genre == null && targetChars == null && audience == null

    /** 给 UI 的一行摘要；空 brief 返回空串。 */
    fun summary(): String = buildList {
        genre?.let { add("体裁：" + it) }
        targetChars?.let { add("目标：" + it + " 字") }
        audience?.let { add("受众：" + it) }
        title?.let { add("标题：" + it) }
    }.joinToString(" · ")

    companion object {
        private val titlePattern = Regex("""(?:标题|题目|叫|名为)\s*[:：]?\s*[《“"]?([^》”"\n，。；;]{1,30})""")
        private val lengthPattern = Regex("""(?<!\d)(\d{2,5})(?!\d)\s*(?:字|词|words?)""", RegexOption.IGNORE_CASE)
        private val audiencePattern = Regex("""(?:给|面向|读者是|for)\s*([^，。,\s]{1,20})""", RegexOption.IGNORE_CASE)
        private val genres = listOf(
            "报告" to "报告", "教程" to "教程", "小说" to "小说", "散文" to "散文",
            "方案" to "方案", "论文" to "论文", "文案" to "文案", "剧本" to "剧本",
            "综述" to "综述", "指南" to "指南",
            "report" to "报告", "tutorial" to "教程", "novel" to "小说", "essay" to "散文",
            "proposal" to "方案", "paper" to "论文", "script" to "剧本", "guide" to "指南",
        )

        fun parse(text: String): QuickBrief {
            val title = titlePattern.find(text)?.groupValues?.get(1)?.trim()?.trimEnd('》', '”', '"')
                ?.takeIf { it.isNotBlank() }
            val length = lengthPattern.find(text)?.groupValues?.get(1)?.toIntOrNull()
                ?.takeIf { it in 50..200_000 }
            val audience = audiencePattern.find(text)?.groupValues?.get(1)?.trim()
                ?.takeIf { it.isNotBlank() }
            val lower = text.lowercase()
            val genre = genres.firstOrNull { (word, _) ->
                if (word.all { it.code < 128 }) lower.contains(word) else text.contains(word)
            }?.second
            return QuickBrief(title, genre, length, audience)
        }
    }
}
