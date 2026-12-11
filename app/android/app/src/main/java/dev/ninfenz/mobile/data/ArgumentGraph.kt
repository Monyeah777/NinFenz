package dev.ninfenz.mobile.data

import kotlinx.serialization.json.JsonObject

/**
 * A3 V2：论证图（结构读法，不做语义推断）。
 *
 * 主张 = heading 块；论据 = 该标题之后、下一条同级/更高级标题之前的 quote/list/paragraph 块。
 * 没有论据的主张、以及第一个标题之前的内容都按「悬空」计数，照实报告。
 */
object ArgumentGraph {
    data class Claim(val blockId: String, val title: String, val level: Int, val evidence: List<String>)
    data class Graph(val claims: List<Claim>, val orphans: Int) {
        val evidenceCount: Int get() = claims.sumOf { it.evidence.size }
        val isEmpty: Boolean get() = claims.isEmpty()
    }

    private val evidenceTypes = setOf("quote", "list", "paragraph")

    fun build(blocks: List<JsonObject>): Graph {
        val claims = mutableListOf<Claim>()
        var current: Claim? = null
        var orphans = 0
        var pending = mutableListOf<String>()
        var currentLevel = 0

        fun flush() {
            current?.let { claim ->
                claims += claim.copy(evidence = claim.evidence.toList())
            }
        }

        blocks.forEach { block ->
            val type = block.type()
            val text = block.text().trim()
            val id = block.blockId()
            when {
                type == "heading" -> {
                    flush()
                    val level = (block["level"] as? kotlinx.serialization.json.JsonPrimitive)
                        ?.content?.toIntOrNull() ?: 1
                    current = Claim(id, text.ifBlank { id }, level, emptyList())
                    currentLevel = level
                    pending = mutableListOf()
                }
                type in evidenceTypes && text.isNotEmpty() -> {
                    if (current != null) {
                        current = current!!.copy(evidence = current!!.evidence + id)
                    } else {
                        orphans++
                    }
                }
                type == "heading" && currentLevel == 0 -> orphans++
            }
        }
        flush()
        return Graph(claims.map { it.copy(evidence = it.evidence.toList()) }, orphans)
    }
}

/**
 * A3 V2：节奏分析（句长分布，确定性）。
 *
 * 按标题分节统计句长均值/标准差；节奏分 = 100 - min(60, 变异系数×60)，
 * 变异越大（长短忽大忽小）分越低；只有一句的节不参与节奏分（样本不足）。
 */
object RhythmAnalysis {
    data class Section(val title: String, val sentences: Int, val mean: Double, val stddev: Double, val score: Int?)
    data class Report(val sections: List<Section>, val score: Int?) {
        val isEmpty: Boolean get() = sections.isEmpty()
    }

    private val sentenceEnd = Regex("[。！？!?]")

    fun analyze(blocks: List<JsonObject>): Report {
        val buckets = mutableListOf<Pair<String, MutableList<Double>>>()
        var title: String? = null
        var lengths = mutableListOf<Double>()
        fun flush() {
            if (title != null) buckets += title!! to lengths.toMutableList()
        }
        blocks.forEach { block ->
            val type = block.type()
            if (type == "heading") {
                flush()
                title = block.text().trim().ifBlank { block.blockId() }
                lengths = mutableListOf()
            } else if (type in setOf("paragraph", "quote", "list")) {
                val text = block.text()
                if (text.isNotBlank()) {
                    sentenceEnd.split(text).map { it.trim() }.filter { it.isNotEmpty() }
                        .forEach { lengths += it.length.toDouble() }
                }
            }
        }
        flush()
        val sections = buckets.map { (sectionTitle, values) ->
            val mean = if (values.isEmpty()) 0.0 else values.average()
            val variance = if (values.isEmpty()) 0.0 else values.sumOf { (it - mean) * (it - mean) } / values.size
            val stddev = kotlin.math.sqrt(variance)
            val score = if (values.size < 2 || mean <= 0.0) {
                null
            } else {
                (100 - (stddev / mean * 60.0).coerceAtMost(60.0)).toInt()
            }
            Section(sectionTitle, values.size, mean, stddev, score)
        }
        val scored = sections.mapNotNull { it.score }
        return Report(sections, if (scored.isEmpty()) null else scored.average().toInt())
    }
}

/**
 * A3 V2：可解释评分。基础 100，按「质量错误/警告 → 节奏 → 大纲覆盖」顺序扣分，
 * 每一项都带理由；不调模型、不藏权重。
 */
object QualityScore {
    data class Component(val label: String, val delta: Int, val reason: String)
    data class Result(val score: Int, val components: List<Component>) {
        val deductions: Int get() = components.sumOf { it.delta }
    }

    fun compute(
        issues: List<QualityIssue>,
        blocks: List<JsonObject>,
        coverageMissing: Int? = null,
    ): Result {
        val components = mutableListOf<Component>()
        val errors = issues.count { it.severity == "error" }
        val warnings = issues.count { it.severity != "error" }
        if (errors > 0) {
            val delta = -(errors * 10).coerceAtMost(60)
            components += Component("错误", delta, "每个错误 -10，最多 -60（实际 $errors 个）")
        }
        if (warnings > 0) {
            val delta = -(warnings * 3).coerceAtMost(30)
            components += Component("警告", delta, "每个警告 -3，最多 -30（实际 $warnings 个）")
        }
        val rhythm = RhythmAnalysis.analyze(blocks).score
        if (rhythm != null && rhythm < 80) {
            val delta = -((80 - rhythm) / 2).coerceAtMost(20)
            if (delta < 0) components += Component("节奏", delta, "节奏分 $rhythm（<80 时按差值减半，最多 -20）")
        }
        if (coverageMissing != null && coverageMissing > 0) {
            val delta = -(coverageMissing * 5).coerceAtMost(20)
            components += Component("覆盖", delta, "未覆盖标题 $coverageMissing 个，每个 -5，最多 -20")
        }
        val total = (100 + components.sumOf { it.delta }).coerceIn(0, 100)
        return Result(total, components)
    }
}
