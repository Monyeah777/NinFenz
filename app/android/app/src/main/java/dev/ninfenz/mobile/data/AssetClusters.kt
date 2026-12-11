package dev.ninfenz.mobile.data

/**
 * A1 V2：素材自动聚类（本地向量单链接，确定性）。
 *
 * 文本 = 名称 + 标签 + 可选正文摘要；两两余弦 ≥ threshold 连边，单链接聚成组。
 * 只返回 ≥2 个素材的组（单例不叫「聚类」）；组按最大相似度收敛，顺序稳定。
 */
object AssetClusters {
    const val MAX_ITEMS = 200
    const val DEFAULT_THRESHOLD = 0.55

    data class Group(val assetIds: List<String>, val names: List<String>, val cohesion: Double)

    fun cluster(
        assets: List<Asset>,
        textOf: (Asset) -> String = { asset -> asset.name + "\n" + asset.tags.joinToString(" ") },
        threshold: Double = DEFAULT_THRESHOLD,
    ): List<Group> {
        val items = assets.take(MAX_ITEMS)
        if (items.size < 2) return emptyList()
        val vectors = items.map { LocalVectors.embed(textOf(it)) }
        val parent = IntArray(items.size) { it }

        fun find(x: Int): Int {
            var root = x
            while (parent[root] != root) root = parent[root]
            var cur = x
            while (parent[cur] != cur) {
                val next = parent[cur]
                parent[cur] = root
                cur = next
            }
            return root
        }

        val edges = mutableListOf<Pair<Int, Int>>()
        for (i in items.indices) {
            for (j in i + 1 until items.size) {
                val score = LocalVectors.cosine(vectors[i], vectors[j])
                if (score >= threshold) {
                    edges += i to j
                    val a = find(i)
                    val b = find(j)
                    if (a != b) parent[b] = a
                }
            }
        }
        if (edges.isEmpty()) return emptyList()
        val byRoot = linkedMapOf<Int, MutableList<Int>>()
        items.indices.forEach { index ->
            byRoot.getOrPut(find(index)) { mutableListOf() } += index
        }
        return byRoot.values
            .filter { it.size >= 2 }
            .map { indices ->
                val score = edges.filter { (a, b) -> a in indices && b in indices }
                    .map { (a, b) -> LocalVectors.cosine(vectors[a], vectors[b]) }
                    .average()
                Group(
                    assetIds = indices.map { items[it].id },
                    names = indices.map { items[it].name },
                    cohesion = (score * 1000).toInt() / 1000.0,
                )
            }
            .sortedWith(compareByDescending<Group> { it.cohesion }.thenBy { it.assetIds.first() })
    }
}
