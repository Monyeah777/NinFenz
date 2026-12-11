package dev.ninfenz.mobile.data

import kotlinx.serialization.json.JsonObject

/**
 * B7 V2：风格指纹（确定性统计，不调模型）。
 *
 * 取句长分布、标点密度、人称混合、连接词密度四类可核对信号；
 * 只描述「这份稿子的写法」，不替作者下「好/坏」结论。
 */
data class StyleFingerprint(
    val sentences: Int,
    val meanSentence: Double,
    val longSentenceRatio: Double,
    val commaPer100: Double,
    val firstPerson: Int,
    val secondPerson: Int,
    val thirdPerson: Int,
    val connectors: Int,
) {
    /** 人称是否混用（两种以上人称同时出现）。 */
    val mixedPerson: Boolean
        get() = listOf(firstPerson, secondPerson, thirdPerson).count { it > 0 } >= 2

    val dominantPerson: String?
        get() {
            val pairs = listOf(
                "第一人称" to firstPerson,
                "第二人称" to secondPerson,
                "第三人称" to thirdPerson,
            ).sortedByDescending { it.second }
            return pairs.firstOrNull()?.takeIf { it.second > 0 }?.first
        }
}

object StyleFingerprints {
    private val SENTENCE_END = Regex("[。！？!?\n]+")
    private val FIRST = listOf("我", "我们")
    private val SECOND = listOf("你", "你们")
    private val THIRD = listOf("他", "她", "它", "他们", "她们")
    private val CONNECTORS = listOf(
        "因此", "所以", "但是", "然而", "不过", "而且", "并且", "同时", "于是",
        "首先", "其次", "最后", "总之", "例如", "比如",
    )
    private const val LONG_SENTENCE = 40

    fun of(blocks: List<JsonObject>): StyleFingerprint {
        val text = blocks.joinToString("\n") { block ->
            if (block.type() == "heading") "" else block.text()
        }
        return ofText(text)
    }

    fun ofText(text: String): StyleFingerprint {
        val sentences = SENTENCE_END.split(text)
            .map { it.trim() }
            .filter { it.isNotEmpty() }
        val lengths = sentences.map { it.length }
        val mean = if (lengths.isEmpty()) 0.0 else lengths.average()
        val longRatio = if (lengths.isEmpty()) 0.0 else lengths.count { it >= LONG_SENTENCE }.toDouble() / lengths.size
        val comma = text.count { it == '，' || it == ',' || it == '、' }
        val commaPer100 = if (text.isEmpty()) 0.0 else comma * 100.0 / text.length
        fun count(words: List<String>) = countWords(text, words)
        return StyleFingerprint(
            sentences = sentences.size,
            meanSentence = "%.1f".format(mean).toDouble(),
            longSentenceRatio = "%.2f".format(longRatio).toDouble(),
            commaPer100 = "%.1f".format(commaPer100).toDouble(),
            firstPerson = count(FIRST),
            secondPerson = count(SECOND),
            thirdPerson = count(THIRD),
            connectors = countWords(text, CONNECTORS),
        )
    }

    /** 长词优先且不重叠计数：`我们` 不会再被 `我` 重复算一次。 */
    private fun countWords(text: String, words: List<String>): Int {
        if (words.isEmpty()) return 0
        val pattern = words.sortedByDescending { it.length }.joinToString("|") { Regex.escape(it) }
        return Regex(pattern).findAll(text).count()
    }
}
