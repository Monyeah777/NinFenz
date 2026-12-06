package dev.ninfenz.mobile.data

import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put

/**
 * B6 多稿合并：把两份独立草稿合成一份新草稿。
 *
 * 复用 core `draft-merge`（三路）：base 用一条空段落占位（两份草稿没有共同祖先，
 * 空 base 让同 id 不同文成显式冲突而不是静默覆盖），ours=当前稿，theirs=另一稿。
 * 产物是新草稿，两份原稿都不动。
 */
object DraftMerger {
    private const val BASE_ID = "d_merge_base"
    private const val BASE_BLOCK = "b_base"

    fun baseDraft(ours: JsonObject): JsonObject = buildJsonObject {
        put("schema", "nf-draft/1")
        put("id", BASE_ID)
        put("title", ours["title"]?.jsonPrimitive?.content?.takeIf { it.isNotBlank() } ?: "merge")
        put("lang", ours["lang"]?.jsonPrimitive?.content?.takeIf { it.isNotBlank() } ?: "zh")
        put(
            "blocks",
            JsonArray(
                listOf(
                    buildJsonObject {
                        put("id", BASE_BLOCK)
                        put("type", "paragraph")
                        put("text", "")
                    }
                )
            )
        )
        put("digest", "0".repeat(64))
    }

    /** 返回合并结果（已落盘的新草稿）；错误在 second。 */
    suspend fun merge(
        store: DraftStore,
        ours: JsonObject,
        theirs: JsonObject
    ): Pair<MergeResult?, String?> = try {
        val result = MergeResult.parse(store.merge(baseDraft(ours), ours, theirs))
        store.save(result.draft)
        Pair(result, null)
    } catch (t: Throwable) {
        Pair(null, t.message ?: t.javaClass.simpleName)
    }
}

/**
 * B6 重复段落提示：规范化（去首尾空白、压缩空白）后相同且长度达到阈值的正文块，
 * 后出现的块指回第一处。纯函数，供编辑器内联提示与定位。
 */
object DuplicateParagraphs {
    const val MIN_CHARS = 20

    fun duplicates(blocks: List<JsonObject>): Map<String, String> {
        val firstByText = mutableMapOf<String, String>()
        val result = mutableMapOf<String, String>()
        for (block in blocks) {
            val type = block.type()
            if (type !in setOf("paragraph", "quote", "list")) continue
            val text = normalize(block.textOrNull("text").orEmpty())
            if (text.length < MIN_CHARS) continue
            val first = firstByText[text]
            if (first == null) {
                firstByText[text] = block.blockId()
            } else {
                result[block.blockId()] = first
            }
        }
        return result
    }

    fun normalize(text: String): String = text.trim().replace(Regex("\\s+"), " ")
}


/**
 * B6 V2 语义去重：用本地 64 维向量（[LocalVectors]）找「字面相近」的正文块，
 * 补上规范化完全相等的盲区。只报告，不自动删——删正文必须由用户裁决。
 */
object SemanticDuplicates {
    const val DEFAULT_THRESHOLD = 0.85
    const val MIN_CHARS = 20
    const val MAX_BLOCKS = 2_000

    data class Pair(val first: String, val second: String, val similarity: Double)

    fun nearDuplicates(blocks: List<JsonObject>, threshold: Double = DEFAULT_THRESHOLD): List<Pair> {
        val candidates = blocks
            .filter { it.type() in setOf("paragraph", "quote", "list") }
            .map { it.blockId() to it.text().trim() }
            .filter { it.second.length >= MIN_CHARS }
            .take(MAX_BLOCKS)
        if (candidates.size < 2) return emptyList()
        val vectors = candidates.map { LocalVectors.embed(it.second) }
        val out = mutableListOf<Pair>()
        for (i in candidates.indices) {
            for (j in i + 1 until candidates.size) {
                val similarity = LocalVectors.cosine(vectors[i], vectors[j])
                if (similarity >= threshold) {
                    out += Pair(candidates[i].first, candidates[j].first, similarity)
                }
            }
        }
        return out.sortedWith(compareByDescending<Pair> { it.similarity }.thenBy { it.first })
    }
}

/**
 * B6 V2 冲突图：把 core 的冲突数组变成「块 → 双方版本」的节点/边，供 UI 画图或按图裁决。
 * 只读、确定性；同一冲突不会重复出边。
 */
object ConflictGraph {
    data class Node(val id: String, val kind: String, val label: String)
    data class Edge(val from: String, val to: String, val kind: String)
    data class Graph(val nodes: List<Node>, val edges: List<Edge>)

    fun build(conflicts: List<MergeConflict>): Graph {
        val nodes = mutableListOf<Node>()
        val edges = mutableListOf<Edge>()
        val seenNodes = mutableSetOf<String>()
        val seenEdges = mutableSetOf<String>()
        conflicts.forEach { conflict ->
            val blockNode = "blk:" + conflict.blockId
            if (seenNodes.add(blockNode)) {
                nodes += Node(blockNode, "block", conflict.blockId.ifBlank { conflict.kind })
            }
            if (conflict.ours != null) {
                val oursNode = "ours:" + conflict.blockId
                if (seenNodes.add(oursNode)) nodes += Node(oursNode, "ours", conflict.ours.take(40))
                val edge = blockNode + "->" + oursNode
                if (seenEdges.add(edge)) edges += Edge(blockNode, oursNode, "ours")
            }
            if (conflict.theirs != null) {
                val theirsNode = "theirs:" + conflict.blockId
                if (seenNodes.add(theirsNode)) nodes += Node(theirsNode, "theirs", conflict.theirs.take(40))
                val edge = blockNode + "->" + theirsNode
                if (seenEdges.add(edge)) edges += Edge(blockNode, theirsNode, "theirs")
            }
        }
        return Graph(nodes, edges)
    }
}
