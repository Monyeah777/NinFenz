package dev.ninfenz.mobile.data

import java.security.MessageDigest
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put

/**
 * A4 V2：块级 Merkle DAG（从命令快照派生，不新增存储）。
 *
 * 节点 = (块 id, 内容摘要)；边 = 同一块的上一个版本 → 新版本（只在该块内容变化时连）。
 * 头 = 每块最新节点；文档根 = 所有头摘要的 Merkle 根。与「按顺序哈希成一条根」不同，
 * 这里能回答「哪一块在哪些步之间变过」，也是协作预留的比较基础。
 */
object DraftMerkleDag {
    data class Node(val blockId: String, val digest: String, val step: Int)
    data class Edge(val from: String, val to: String, val blockId: String)
    data class Dag(val nodes: List<Node>, val edges: List<Edge>, val heads: Map<String, String>, val root: String) {
        val isEmpty: Boolean get() = nodes.isEmpty()
    }

    fun digestOf(block: JsonObject): String {
        val payload = listOf(
            block["id"]?.jsonPrimitive?.contentOrNull.orEmpty(),
            block["type"]?.jsonPrimitive?.contentOrNull.orEmpty(),
            block["level"]?.jsonPrimitive?.contentOrNull.orEmpty(),
            block["text"]?.jsonPrimitive?.contentOrNull.orEmpty(),
        ).joinToString("\u0000")
        return MessageDigest.getInstance("SHA-256")
            .digest(payload.toByteArray(Charsets.UTF_8))
            .joinToString("") { "%02x".format(it) }
    }

    fun build(snapshots: List<JsonArray>): Dag {
        val nodes = mutableListOf<Node>()
        val edges = mutableListOf<Edge>()
        val heads = linkedMapOf<String, String>()
        val lastIndex = mutableMapOf<String, Int>()
        snapshots.forEachIndexed { step, snapshot ->
            snapshot.mapNotNull { it as? JsonObject }.forEach { block ->
                val id = block["id"]?.jsonPrimitive?.contentOrNull ?: return@forEach
                val digest = digestOf(block)
                val nodeId = id + "@" + digest
                val previousIndex = lastIndex[id]
                if (previousIndex != null && nodes[previousIndex].digest == digest) return@forEach
                val already = nodes.indexOfFirst { it.blockId == id && it.digest == digest }
                if (already < 0) {
                    nodes += Node(id, digest, step)
                    lastIndex[id] = nodes.lastIndex
                } else {
                    lastIndex[id] = already
                }
                if (previousIndex != null) {
                    val from = nodes[previousIndex].blockId + "@" + nodes[previousIndex].digest
                    if (edges.none { it.from == from && it.to == nodeId }) {
                        edges += Edge(from, nodeId, id)
                    }
                }
                heads[id] = digest
            }
        }
        val root = heads.entries
            .sortedBy { it.key }
            .joinToString("|") { it.key + ":" + it.value }
            .let { payload ->
                MessageDigest.getInstance("SHA-256")
                    .digest(payload.toByteArray(Charsets.UTF_8))
                    .joinToString("") { "%02x".format(it) }
            }
        return Dag(nodes, edges, heads, root)
    }
}

/**
 * A4 V2：协作预留面——一份「块头摘要」清单 + 由 core `draft-merge` 承担的三路合并入口。
 * 只提供可比较的基线与合并入口，不做实时协同/CRDT。
 */
object CollaborationBase {
    const val SCHEMA = "nf-collab-base/1"

    data class Base(val draftId: String, val heads: Map<String, String>, val root: String) {
        fun toJson(): kotlinx.serialization.json.JsonObject = kotlinx.serialization.json.buildJsonObject {
            put("schema", SCHEMA)
            put("draft_id", draftId)
            put("root", root)
            put("heads", kotlinx.serialization.json.JsonObject(
                heads.toSortedMap().mapValues { (_, v) -> kotlinx.serialization.json.JsonPrimitive(v) }
            ))
        }
    }

    fun fromDraft(draft: JsonObject): Base {
        val draftId = draft["id"]?.jsonPrimitive?.contentOrNull.orEmpty()
        val blocks = draft["blocks"] as? JsonArray ?: JsonArray(emptyList())
        val dag = DraftMerkleDag.build(listOf(blocks))
        return Base(draftId, dag.heads, dag.root)
    }
}
