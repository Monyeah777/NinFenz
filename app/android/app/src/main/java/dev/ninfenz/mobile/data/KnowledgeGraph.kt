package dev.ninfenz.mobile.data

import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.jsonPrimitive

/**
 * C5 V2：个人知识图谱（只读、本机、确定性）。
 *
 * 节点：草稿 / 素材 / 标签 / 项目；边：草稿→素材（块的 source_refs）、草稿→项目（project_id）、
 * 素材→标签。不做推断式实体识别——只连**已存在**的引用与标签，避免编造关系。
 */
object KnowledgeGraph {

    data class Node(val id: String, val kind: String, val label: String)
    data class Edge(val from: String, val to: String, val kind: String)
    data class Graph(val nodes: List<Node>, val edges: List<Edge>) {
        val isEmpty: Boolean get() = nodes.isEmpty()

        /** 度数最高的节点（按度数降序、id 升序，确定性）。 */
        fun top(limit: Int = 5): List<Pair<Node, Int>> {
            val degree = mutableMapOf<String, Int>()
            edges.forEach { edge ->
                degree[edge.from] = (degree[edge.from] ?: 0) + 1
                degree[edge.to] = (degree[edge.to] ?: 0) + 1
            }
            return nodes.map { it to (degree[it.id] ?: 0) }
                .filter { it.second > 0 }
                .sortedWith(compareByDescending<Pair<Node, Int>> { it.second }.thenBy { it.first.id })
                .take(limit.coerceAtLeast(0))
        }
    }

    fun build(drafts: List<JsonObject>, assets: List<Asset>): Graph {
        val nodes = LinkedHashMap<String, Node>()
        val edges = mutableListOf<Edge>()
        val seenEdges = mutableSetOf<String>()

        fun addNode(node: Node) {
            nodes.putIfAbsent(node.id, node)
        }

        fun addEdge(from: String, to: String, kind: String) {
            if (from == to) return
            if (from !in nodes || to !in nodes) return
            val key = "$from->$to:$kind"
            if (seenEdges.add(key)) edges += Edge(from, to, kind)
        }

        // 先建素材/标签节点，再连草稿引用——否则「先引用后建节点」会把边丢掉。
        assets.forEach { asset -> addNode(Node("asset:${asset.id}", "asset", asset.name)) }
        drafts.forEach { draft ->
            val id = draft["id"]?.jsonPrimitive?.contentOrNull ?: return@forEach
            val title = draft["title"]?.jsonPrimitive?.contentOrNull?.takeIf { it.isNotBlank() } ?: id
            addNode(Node("draft:$id", "draft", title))
            draft["project_id"]?.jsonPrimitive?.contentOrNull?.takeIf { it.isNotBlank() }?.let { projectId ->
                addNode(Node("project:$projectId", "project", projectId))
                addEdge("draft:$id", "project:$projectId", "belongs")
            }
            (draft["blocks"] as? JsonArray).orEmpty().forEach { element ->
                val block = element as? JsonObject ?: return@forEach
                (block["source_refs"] as? JsonArray).orEmpty().forEach { ref ->
                    val assetId = (ref as? JsonObject)?.get("asset_id")?.jsonPrimitive?.contentOrNull
                        ?.takeIf { it.isNotBlank() } ?: return@forEach
                    addEdge("draft:$id", "asset:$assetId", "cites")
                }
            }
        }
        assets.forEach { asset ->
            asset.tags.forEach { tag ->
                val clean = tag.trim()
                if (clean.isNotEmpty()) {
                    addNode(Node("tag:$clean", "tag", clean))
                    addEdge("asset:${asset.id}", "tag:$clean", "tagged")
                }
            }
        }
        return Graph(nodes.values.toList(), edges)
    }
}
