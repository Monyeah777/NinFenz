package dev.ninfenz.mobile.data

import kotlin.math.ceil

/**
 * A7 V1：从样本归纳文风档案（确定性统计，不调模型）。
 *
 * 只归纳能机检的两项：句长上限（样本平均句长 × 1.3，钳 10–200）与人称；
 * tone 不猜（留空），禁词/术语仍由作者填——归纳不是替作者做审美判断。
 */
object StyleInduction {
    const val MIN_SENTENCES = 3

    fun induce(
        sample: String,
        id: String,
        name: String,
    ): StyleProfile? {
        val fingerprint = StyleFingerprints.ofText(sample)
        if (fingerprint.sentences < MIN_SENTENCES) return null
        val maxSentence = ceil(fingerprint.meanSentence * 1.3).toInt().coerceIn(10, 200)
        val person = when (fingerprint.dominantPerson) {
            "第一人称" -> "first"
            "第二人称" -> "second"
            "第三人称" -> "third"
            else -> ""
        }
        return StyleProfile(
            id = id,
            name = name.trim().ifBlank { id },
            tone = "",
            person = person,
            maxSentence = maxSentence,
            banned = emptyList(),
            glossary = emptyList(),
        )
    }
}
