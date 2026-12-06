package dev.ninfenz.mobile.data

import kotlinx.serialization.json.JsonObject

/** C10 V1：写作场景（内容决策的基础维度；不按职业/平台做垂直模板）。 */
enum class GuideScene(val key: String, val labelRes: Int) {
    GENERAL("general", dev.ninfenz.mobile.R.string.guide_scene_general),
    REPORT("report", dev.ninfenz.mobile.R.string.guide_scene_report),
    ARTICLE("article", dev.ninfenz.mobile.R.string.guide_scene_article),
    NOVEL("novel", dev.ninfenz.mobile.R.string.guide_scene_novel),
    COURSE("course", dev.ninfenz.mobile.R.string.guide_scene_course);

    companion object {
        fun fromKey(key: String?): GuideScene = entries.firstOrNull { it.key == key } ?: GENERAL
    }
}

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
    /** 场景化的开场问题（只换「问什么/举例」，机制仍是空白才问）。 */
    private fun opening(scene: GuideScene): GuideCard = when (scene) {
        GuideScene.REPORT -> GuideCard(
            "opening-report",
            "这份报告要给谁做决定？结论是什么？",
            "例：给项目评审会，结论是「先做 A，B 延期」。",
            "先写一句结论，再列三条支撑事实。"
        )
        GuideScene.ARTICLE -> GuideCard(
            "opening-article",
            "这篇文章的读者是谁？读完要带走什么？",
            "例：写给同行的公众号读者，带走一个可复用的检查清单。",
            "先写一句读者能带走的话。"
        )
        GuideScene.NOVEL -> GuideCard(
            "opening-novel",
            "这个开场的视角人物是谁？他现在最想要什么？",
            "例：视角是守夜人，他只想熬到天亮。",
            "先写一句他在做什么，再写他怕什么。"
        )
        GuideScene.COURSE -> GuideCard(
            "opening-course",
            "这一课学完，学员应该会做什么？",
            "例：学完能独立配一次离线导出。",
            "先写一句可检验的学习目标。"
        )
        GuideScene.GENERAL -> GuideCard(
            "opening",
            "这篇想写给谁看？想让他记住哪一句话？",
            "例：写给刚入行的编辑，让他们记住「先定结构，再写句子」。",
            "先写一句你最想让读者记住的话。"
        )
    }

    fun cards(blocks: List<JsonObject>, max: Int = 4, scene: GuideScene = GuideScene.GENERAL): List<GuideCard> {
        val out = mutableListOf<GuideCard>()
        val hasBody = blocks.any { it.type() != "heading" && it.text().isNotBlank() }
        if (!hasBody) {
            out += opening(scene)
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
