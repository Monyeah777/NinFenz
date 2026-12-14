package dev.ninfenz.studio.live

enum class Granularity(val wire: String) {
    BLOCK("block"),
    MODULE("module"),
    ARTIFACT("artifact");

    companion object {
        fun fromWire(value: String): Granularity =
            values().firstOrNull { it.wire == value } ?: throw LiveError(
                "NF-ART-004", "未知粒度：$value", "改用 block/module/artifact"
            )
    }
}

data class SelectionContext(
    val graphId: String,
    val revision: Int,
    val nodes: List<SelectedNode>,
    val annotations: List<AnnotationRef>,
    val constraints: List<String>,
    val granularity: Granularity,
)

/** 把人的选择展开成“可写节点 + 只读引用”；module 只展开 contains。 */
fun expandSelection(graph: ArtifactGraph, selected: List<SelectedNode>, granularity: Granularity): SelectionContext {
    val byId = graph.nodes.associateBy { it.id }
    val chosen = selected.distinctBy { it.nodeId }
    for (node in chosen) {
        if (byId[node.nodeId] == null) {
            throw LiveError("NF-ART-004", "节点不在图中：${node.nodeId}", "刷新图后重选")
        }
    }
    val expanded = linkedMapOf<String, SelectedNode>()
    for (node in chosen) {
        expanded[node.nodeId] = node
        if (granularity == Granularity.MODULE && byId[node.nodeId]?.type == "module") {
            for (child in graph.containedBy(node.nodeId)) {
                expanded.putIfAbsent(child.id, SelectedNode(child.id, child.type))
            }
        }
    }
    return SelectionContext(
        graphId = graph.id,
        revision = graph.revision,
        nodes = expanded.values.toList(),
        annotations = emptyList(),
        constraints = emptyList(),
        granularity = granularity,
    )
}
