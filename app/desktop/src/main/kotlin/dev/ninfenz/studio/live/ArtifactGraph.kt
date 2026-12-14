package dev.ninfenz.studio.live

import java.security.MessageDigest
import kotlinx.serialization.Serializable
import kotlinx.serialization.encodeToString
import kotlinx.serialization.json.Json

/** 图节点只存引用/摘要，不复制正文；正文真源在 IADE/CAS 或 demo 文件。 */
@Serializable
data class ArtifactNode(
    val id: String,
    val type: String,
    val label: String,
    val digest: String,
    val ref: String? = null,
)

@Serializable
data class ArtifactEdge(
    val from: String,
    val to: String,
    val kind: String,
)

@Serializable
data class ArtifactGraph(
    val schema: String = "nf-artifact-graph/1",
    val id: String,
    val revision: Int,
    val nodes: List<ArtifactNode>,
    val edges: List<ArtifactEdge>,
    val digest: String,
) {
    fun node(id: String): ArtifactNode? = nodes.firstOrNull { it.id == id }

    /** module 粒度只展开 contains；references 只读，不进入写入范围。 */
    fun containedBy(moduleId: String): List<ArtifactNode> {
        val ids = edges.filter { it.from == moduleId && it.kind == "contains" }.map { it.to }.toSet()
        return nodes.filter { it.id in ids }
    }

    fun referencedBy(moduleId: String): List<ArtifactNode> {
        val ids = edges.filter { it.from == moduleId && it.kind == "references" }.map { it.to }.toSet()
        return nodes.filter { it.id in ids }
    }
}

class LiveError(val code: String, override val message: String, val fix: String) : Exception(message)

private val digestJson = Json { encodeDefaults = true; explicitNulls = false }

fun sha256(text: String): String =
    MessageDigest.getInstance("SHA-256").digest(text.toByteArray(Charsets.UTF_8))
        .joinToString("") { "%02x".format(it) }

fun contentDigest(text: String): String = sha256(text)

/** 不含 digest 字段的图摘要；无时间/随机/绝对路径。 */
fun graphDigest(graph: ArtifactGraph): String =
    sha256(digestJson.encodeToString(graph.copy(digest = "")))
