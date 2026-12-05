package dev.ninfenz.mobile.data

import kotlin.math.sqrt

/**
 * 本地确定性向量（D2/A6 L5）：字符 bigram + 词元哈希到 64 维，余弦相似度。
 * 不下载模型、不联网；用于关键词（FTS）之外的“字面相近”召回，结果可解释（命中 bigram 可抽查）。
 */
object LocalVectors {
    const val DIM = 64

    fun embed(text: String): DoubleArray {
        val vector = DoubleArray(DIM)
        val normalized = text.lowercase().trim()
        if (normalized.isEmpty()) return vector
        val tokens = mutableListOf<String>()
        for (i in 0 until normalized.length - 1) {
            val pair = normalized.substring(i, i + 2)
            if (pair[0].isWhitespace() && pair[1].isWhitespace()) continue
            tokens += pair
        }
        val words = normalized.split(Regex("[^\\p{L}\\p{N}]+")).filter { it.isNotBlank() }
        tokens += words
        for (token in tokens) {
            val bucket = (token.hashCode() and Int.MAX_VALUE) % DIM
            val sign = if ((token.hashCode() shr 7) and 1 == 0) 1.0 else -1.0
            vector[bucket] += sign
        }
        return vector
    }

    fun cosine(a: DoubleArray, b: DoubleArray): Double {
        var dot = 0.0
        var na = 0.0
        var nb = 0.0
        for (i in 0 until minOf(a.size, b.size)) {
            dot += a[i] * b[i]
            na += a[i] * a[i]
            nb += b[i] * b[i]
        }
        if (na == 0.0 || nb == 0.0) return 0.0
        return dot / (sqrt(na) * sqrt(nb))
    }

    /** 返回 (id, score)，按分数降序、同分按 id 升序（确定性）。 */
    fun rank(documents: List<Pair<String, String>>, query: String, limit: Int = 10): List<Pair<String, Double>> {
        val q = embed(query)
        return documents.map { (id, text) -> id to cosine(q, embed(text)) }
            .filter { it.second > 0.0 }
            .sortedWith(compareByDescending<Pair<String, Double>> { it.second }.thenBy { it.first })
            .take(limit)
    }

    /** RRF 融合（FTS 词面 + 向量字面）：两路都出现者优先级更高，分数对来源可解释。 */
    fun rrf(fts: List<String>, vector: List<String>, k: Int = 60, limit: Int = 10): List<String> {
        val scores = mutableMapOf<String, Double>()
        fts.forEachIndexed { index, id -> scores[id] = (scores[id] ?: 0.0) + 1.0 / (k + index + 1) }
        vector.forEachIndexed { index, id -> scores[id] = (scores[id] ?: 0.0) + 1.0 / (k + index + 1) }
        return scores.entries.sortedWith(compareByDescending<Map.Entry<String, Double>> { it.value }.thenBy { it.key })
            .take(limit)
            .map { it.key }
    }
}
