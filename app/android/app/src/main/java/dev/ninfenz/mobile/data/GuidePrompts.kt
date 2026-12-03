package dev.ninfenz.mobile.data

import kotlinx.serialization.json.JsonObject

/** C10 引导卡：一个提问 + 一个示例 + 一句可直接插入的开头建议。 */
data class GuideCard(
    val id: String,
    val question: String,
    val example: String,
    val nextSentence: String
)

/**
 * C10 引导式写作（规则生成，不联网、不调模型）：
 * 只针对「空白」给问题卡——整篇没正文时问写给谁，某节没有正文时问这节要回答什么。
 * 用户已有正文时不打扰（默认返回「补细节」一张）。
 */
object GuidePrompts {
    fun cards(blocks: List<JsonObject>, max: Int = 4): List<GuideCard> {
        val out = mutableListOf<GuideCard>()
        val hasBody = blocks.any { it.type() != "heading" && it.text().isNotBlank() }
        if (!hasBody) {
            out += GuideCard(
                id = "opening",
                question = "这篇想写给谁看？想让他记住哪一句话？",
                example = "例：写给刚入行的编辑，让他们记住「先定结构，再写句子」。",
                nextSentence = "先写一句你最想让读者记住的话。"
            )
        }
        blocks.forEachIndexed { index, block ->
            if (block.type() != "heading") return@forEachIndexed
            val title = block.text().ifBlank { "未命名小节" }
            val hasText = blocks.drop(index + 1)
                .takeWhile { it.type() != "heading" }
                .any { it.text().isNotBlank() }
            if (!hasText) {
                out += GuideCard(
                    id = "section-" + index,
                    question = "「$title」这一节要回答什么问题？",
                    example = "例：先给结论，再补一个能验证它的例子。",
                    nextSentence = "先写一句结论，再补一个例子。"
                )
            }
        }
        if (out.isEmpty()) {
            out += GuideCard(
                id = "detail",
                question = "要不要给刚写的那段补一个具体细节？",
                example = "例：把「很快」换成「十分钟」。",
                nextSentence = "给上一段补一个数字或一个动作。"
            )
        }
        return out.take(max.coerceAtLeast(1))
    }
}
