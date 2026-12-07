package dev.ninfenz.studio.production

import dev.ninfenz.studio.core.Core
import dev.ninfenz.studio.core.CoreBridge
import dev.ninfenz.studio.core.CoreResponse
import dev.ninfenz.studio.core.J
import java.io.File
import java.security.MessageDigest
import java.time.Instant
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put

@Serializable
data class IadeSource(
    val id: String,
    val name: String,
    val digest: String,
    val textDigest: String,
    val importedAt: String,
)

@Serializable
data class IadeDocument(
    val id: String,
    val name: String,
    val text: String,
)

@Serializable
data class IadeBlock(
    val id: String,
    val kind: String,
    val text: String,
)

@Serializable
data class IadeAnnotation(
    val id: String,
    val blockId: String,
    val text: String,
    val createdAt: String,
)

@Serializable
private data class IadeIndex(val sources: List<IadeSource> = emptyList())

@Serializable
private data class IadeAnnotationFile(val annotations: List<IadeAnnotation> = emptyList())

/**
 * 本地 IADE 数据面 v0：只做通用文件接入、段落块、本地标注。
 *
 * 不做：云端上传、账号、Agent 调度、行业专用 schema。
 */
class IadeService(
    private val home: File,
    private val bridge: CoreBridge = Core.bridge,
) {
    private val json = Json { prettyPrint = true; ignoreUnknownKeys = true }
    private val root = File(home, "iade")
    private val documents = File(root, "documents")
    private val annotations = File(root, "annotations")
    private val indexFile = File(root, "index.json")

    fun sources(): List<IadeSource> = readIndex().sources

    suspend fun import(file: File): CoreResponse {
        if (!file.isFile) return CoreResponse.failure("NF-E-004", "文件不存在：" + file.absolutePath, "重新选择", 2)
        val bytes = file.readBytes()
        val digest = sha256(bytes)
        val response = bridge.call("import", buildJsonObject {
            put("file", file.absolutePath)
            put("source", buildJsonObject {
                put("kind", "file")
                put("name", file.name)
            })
        })
        if (!response.ok) return response
        val result = response.resultObject()
            ?: return CoreResponse.failure("NF-E-002", "import 无结果", "检查核心 ABI", 4)
        val text = J.optString(result, "text") ?: ""
        if (text.isBlank()) return CoreResponse.failure("NF-E-003", "导入结果无正文", "换文件或先做 OCR", 2)
        val doc = IadeDocument(id = digest, name = file.name, text = text)
        documents.mkdirs()
        File(documents, "$digest.json").writeText(json.encodeToString(IadeDocument.serializer(), doc), Charsets.UTF_8)
        val source = IadeSource(
            id = digest,
            name = file.name,
            digest = digest,
            textDigest = J.optString(result, "text_digest") ?: sha256(text.toByteArray(Charsets.UTF_8)),
            importedAt = Instant.now().toString(),
        )
        val current = readIndex()
        if (current.sources.none { it.id == source.id }) {
            writeIndex(IadeIndex(current.sources + source))
        }
        return CoreResponse.ok(buildJsonObject { put("id", digest); put("text", text) })
    }

    fun document(id: String): IadeDocument? {
        val file = File(documents, "$id.json")
        if (!file.isFile) return null
        return runCatching { json.decodeFromString(IadeDocument.serializer(), file.readText(Charsets.UTF_8)) }.getOrNull()
    }

    fun blocks(document: IadeDocument): List<IadeBlock> {
        val parts = document.text.replace("\r\n", "\n").split(Regex("\n{2,}"))
        return parts.mapNotNull { raw ->
            val text = raw.trim()
            if (text.isBlank()) return@mapNotNull null
            when {
                text.startsWith("```") -> IadeBlock("b${parts.indexOf(raw) + 1}", "code", text)
                text.startsWith("#") -> IadeBlock("b${parts.indexOf(raw) + 1}", "heading", text.trimStart('#'))
                text.length < 80 && !text.endsWith("。") && !text.endsWith(".") -> IadeBlock("b${parts.indexOf(raw) + 1}", "heading", text)
                else -> IadeBlock("b${parts.indexOf(raw) + 1}", "paragraph", text)
            }
        }.take(2000)
    }

    /** 启发式证据候选：只提示数字/年份/百分比/引号，不冒充 AI 抽取。 */
    fun evidenceCandidates(block: IadeBlock): List<String> =
        block.text.split(Regex("(?<=[。！？.!?])\\s+"))
            .map { it.trim() }
            .filter { it.isNotBlank() && (it.any(Char::isDigit) || it.contains('"') || it.contains('“')) }
            .take(8)

    fun annotations(documentId: String): List<IadeAnnotation> {
        val file = File(annotations, "$documentId.json")
        if (!file.isFile) return emptyList()
        return runCatching {
            json.decodeFromString(IadeAnnotationFile.serializer(), file.readText(Charsets.UTF_8)).annotations
        }.getOrDefault(emptyList())
    }

    fun addAnnotation(documentId: String, blockId: String, text: String): Boolean {
        if (text.isBlank()) return false
        annotations.mkdirs()
        val current = annotations(documentId)
        val next = current + IadeAnnotation(
            id = "a_" + System.currentTimeMillis().toString(36),
            blockId = blockId,
            text = text.trim(),
            createdAt = Instant.now().toString(),
        )
        File(annotations, "$documentId.json").writeText(
            json.encodeToString(IadeAnnotationFile.serializer(), IadeAnnotationFile(next)),
            Charsets.UTF_8,
        )
        return true
    }

    private fun readIndex(): IadeIndex {
        if (!indexFile.isFile) return IadeIndex()
        return runCatching { json.decodeFromString(IadeIndex.serializer(), indexFile.readText(Charsets.UTF_8)) }
            .getOrDefault(IadeIndex())
    }

    private fun writeIndex(index: IadeIndex) {
        root.mkdirs()
        indexFile.writeText(json.encodeToString(IadeIndex.serializer(), index), Charsets.UTF_8)
    }

    private fun sha256(bytes: ByteArray): String =
        MessageDigest.getInstance("SHA-256").digest(bytes).joinToString("") { "%02x".format(it.toInt() and 0xff) }
}
