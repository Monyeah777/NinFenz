package dev.ninfenz.mobile.data

/** C6 分享卡片的内容模型（文字部分；渲染成 PNG 在 share 层）。 */
data class ShareCard(
    val title: String,
    val excerpt: String,
    val footer: String
)

/**
 * 分享卡片取文：去掉 Markdown 记号，压平空白，按字数截断（超长加省略号）。
 * 只做展示层裁剪，不改原文、不联网。
 */
object ShareCardModel {
    const val MAX_CHARS = 220

    fun from(markdown: String, title: String, footer: String = "NF · 本地写作"): ShareCard {
        val plain = plainText(markdown)
        val excerpt = if (plain.length <= MAX_CHARS) plain else plain.take(MAX_CHARS).trimEnd() + "…"
        return ShareCard(
            title = title.trim().ifBlank { "未命名" }.take(60),
            excerpt = excerpt.ifBlank { "（空白）" },
            footer = footer
        )
    }

    fun plainText(markdown: String): String {
        var text = markdown
        text = text.replace(Regex("""!\[[^\]]*\]\([^)]*\)"""), "")
        text = text.replace(Regex("""\[([^\]]*)\]\([^)]*\)"""), "$1")
        text = text.replace(Regex("""(?m)^\s{0,3}#{1,6}\s*"""), "")
        text = text.replace(Regex("""(?m)^\s*[-*+]\s+"""), "")
        text = text.replace(Regex("""(?m)^\s*>\s?"""), "")
        text = text.replace(Regex("""```[\s\S]*?```"""), "")
        text = text.replace(Regex("""[*_`~]"""), "")
        return text.replace(Regex("""\s+"""), " ").trim()
    }
}
