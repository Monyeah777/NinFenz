package dev.ninfenz.mobile.data

import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.jsonPrimitive

/**
 * D3 V2：块级帧预算——把「按块扫描」的分析拆到多帧，避免大稿首次打开时一帧里算完所有块。
 *
 * [blocksPerFrame] 是每帧最多处理的块数；`yieldFrame` 由调用方注入
 * （App 里传 `withFrameNanos {}`，单测里传空实现/计数实现）。
 */
class FrameBudget(
    val blocksPerFrame: Int = DEFAULT_BLOCKS_PER_FRAME,
    private val yieldFrame: suspend () -> Unit = { kotlinx.coroutines.yield() },
) {
    companion object {
        /** 一帧 512 块：10k 块 ≈ 20 帧，单帧工作量有上界。 */
        const val DEFAULT_BLOCKS_PER_FRAME = 512
    }

    /** 逐块分片；返回实际用了几帧。空输入返回 0（不空转一帧）。 */
    suspend fun eachChunk(total: Int, onChunk: (IntRange) -> Unit): Int {
        if (total <= 0) return 0
        val size = blocksPerFrame.coerceAtLeast(1)
        var start = 0
        var frames = 0
        while (start < total) {
            val end = minOf(total, start + size)
            onChunk(start until end)
            frames++
            start = end
            if (start < total) yieldFrame()
        }
        return frames
    }
}

/** 大纲分析结果（覆盖率 + 长度均衡 + 用了多少帧）。 */
data class OutlineAnalysis(
    val coverage: OutlineCoverage,
    val balance: Int,
    val frames: Int,
)

/**
 * D3 V2：块级分片的大纲分析。语义与 [OutlineCoverageCalculator.compute] +
 * `OutlineSolver.balance` 对齐，只是把「按块扫描」拆帧执行；测试与两者逐值对拍。
 */
object BlockAnalysis {

    suspend fun analyze(
        items: List<OutlineItem>,
        blocks: List<JsonObject>,
        budget: FrameBudget = FrameBudget(),
    ): OutlineAnalysis {
        if (items.isEmpty()) return OutlineAnalysis(OutlineCoverage(emptyList()), 0, 0)
        if (blocks.isEmpty()) {
            return OutlineAnalysis(OutlineCoverage(List(items.size) { false }, List(items.size) { 1 }), 0, 0)
        }
        // 1) 分片建块索引：id → 下标
        val byId = HashMap<String, Int>(blocks.size)
        var frames = budget.eachChunk(blocks.size) { range ->
            for (i in range) byId[blocks[i].blockId()] = i
        }
        // 2) 归属：优先 outline.block_ids；没有就按标题到下一个同级/更高级标题
        val owner = IntArray(blocks.size) { -1 }
        var fallbackScanned = 0
        items.forEachIndexed { index, item ->
            val direct = item.blockIds.mapNotNull { byId[it] }
            if (direct.isNotEmpty()) {
                direct.forEach { i -> if (owner[i] < 0) owner[i] = index }
                return@forEachIndexed
            }
            if (item.blockIds.isNotEmpty()) return@forEachIndexed
            val start = blocks.indexOfFirst { it.type() == "heading" && it.text().trim() == item.title }
            if (start < 0) return@forEachIndexed
            for (i in start + 1 until blocks.size) {
                val block = blocks[i]
                fallbackScanned++
                if (block.type() == "heading" && block.level() <= item.level) break
                if (owner[i] < 0) owner[i] = index
            }
        }
        // 3) 分片累计每节正文字数与全部块字数（供覆盖率/均衡）
        val bodyChars = IntArray(items.size)
        val writtenChars = IntArray(items.size)
        frames += budget.eachChunk(blocks.size) { range ->
            for (i in range) {
                val section = owner[i]
                if (section < 0) continue
                val block = blocks[i]
                if (block.type() == "heading") continue
                val length = block.text().length
                bodyChars[section] += length
                if (block.text().isNotBlank()) writtenChars[section] += length
            }
        }
        val flags = writtenChars.map { it > 0 }
        val weights = bodyChars.map { it.coerceAtLeast(1) }
        val coverage = OutlineCoverage(flags, weights)
        val sections = items.mapIndexed { index, item ->
            OutlineSection(item.title, blocks.indices.filter { owner[it] == index }.map { blocks[it].blockId() })
        }
        val lengths = blocks.indices.associate { blocks[it].blockId() to blocks[it].text().length }
        val balance = OutlineSolver.balance(sections, lengths)
        return OutlineAnalysis(coverage, balance, frames)
    }
}
