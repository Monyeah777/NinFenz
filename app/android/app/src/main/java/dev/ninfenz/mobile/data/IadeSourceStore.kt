package dev.ninfenz.mobile.data

import dev.ninfenz.mobile.core.Core
import dev.ninfenz.mobile.core.CoreBridge
import dev.ninfenz.mobile.core.CoreResponse
import dev.ninfenz.mobile.core.J
import java.io.File
import java.security.MessageDigest
import java.time.Instant
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put

@Serializable
data class IadeLocalDocument(
    val id: String,
    val name: String,
    val textDigest: String,
    val text: String,
    val createdAt: String,
)

@Serializable
data class IadeLocalAnnotation(
    val id: String,
    val documentId: String,
    val blockId: String,
    val text: String,
    val kind: String = "evidence",
    val createdAt: String,
)

/** Android 本地 IADE 资料库：文件 → 核心 import → 文档/块/标注；JSON 落盘，不上传。 */
class IadeSourceStore(
    private val filesDir: File,
    private val bridge: CoreBridge = Core.bridge,
    private val pdfExtractor: ((File) -> String)? = null,
) {
    private val json = Json { prettyPrint = true; ignoreUnknownKeys = true }
    private val root = File(filesDir, "iade")
    private val docs = File(root, "documents")
    private val anns = File(root, "annotations")
    private val graphFile = File(root, "graph-edges.json")
    private val indexFile = File(root, "index.json")

    fun documents(): List<IadeLocalDocument> {
        if (!indexFile.isFile) return emptyList()
        return runCatching {
            val ids = json.parseToJsonElement(indexFile.readText(Charsets.UTF_8)).let {
                (it as? kotlinx.serialization.json.JsonArray)?.mapNotNull { row ->
                    (row as? kotlinx.serialization.json.JsonObject)?.get("id")?.let { id ->
                        id.toString().trim('"')
                    }
                }
            } ?: emptyList()
            ids.mapNotNull { id -> loadDocument(id) }
        }.getOrDefault(emptyList())
    }

    fun loadDocument(id: String): IadeLocalDocument? {
        val file = File(docs, "$id.json")
        if (!file.isFile) return null
        return runCatching { json.decodeFromString(IadeLocalDocument.serializer(), file.readText(Charsets.UTF_8)) }.getOrNull()
    }

    suspend fun import(file: File): Pair<IadeLocalDocument?, String?> {
        if (!file.isFile) return null to "文件不存在"
        val digest = sha256(file.readBytes())
        loadDocument(digest)?.let { return it to null }
        val localPdf = if (file.extension.equals("pdf", ignoreCase = true) && pdfExtractor != null) {
            runCatching { pdfExtractor?.invoke(file) }.getOrElse { return null to (it.message ?: "PDF 抽取失败") }
        } else null
        val response = if (localPdf != null) null else bridge.call("import", buildJsonObject {
            put("file", file.absolutePath)
            put("source", buildJsonObject { put("kind", "file"); put("name", file.name) })
        })
        val text = localPdf ?: run {
            if (response == null || !response.ok) return null to (response?.error?.message ?: "导入失败")
            val result = response.resultObject() ?: return null to "import 无结果"
            J.optString(result, "text") ?: return null to "导入结果无正文"
        }
        val doc = IadeLocalDocument(
            id = digest, name = file.name, textDigest = sha256(text.toByteArray()),
            text = text, createdAt = Instant.now().toString(),
        )
        docs.mkdirs()
        File(docs, "$digest.json").writeText(json.encodeToString(IadeLocalDocument.serializer(), doc), Charsets.UTF_8)
        val ids = documents().map { it.id } + digest
        root.mkdirs()
        indexFile.writeText(
            kotlinx.serialization.json.JsonArray(ids.distinct().map { id -> buildJsonObject { put("id", id) } }).toString(),
            Charsets.UTF_8
        )
        return doc to null
    }

    fun blocks(document: IadeLocalDocument): List<Pair<String, String>> {
        val parts = document.text.replace("\r\n", "\n").split(Regex("\n{2,}"))
        return parts.mapIndexedNotNull { i, raw ->
            val text = raw.trim()
            if (text.isBlank()) null else ("b_" + document.id.take(8) + "-" + (i + 1) to text)
        }
    }

    /** Android 本地 ADE 的块边：from->to，去重后落盘。 */
    fun graphEdges(): List<Pair<String, String>> {
        if (!graphFile.isFile) return emptyList()
        return runCatching {
            val arr = json.parseToJsonElement(graphFile.readText(Charsets.UTF_8)) as kotlinx.serialization.json.JsonArray
            arr.mapNotNull { row ->
                val obj = row as? kotlinx.serialization.json.JsonObject ?: return@mapNotNull null
                val from = obj["from"]?.toString()?.trim('"') ?: return@mapNotNull null
                val to = obj["to"]?.toString()?.trim('"') ?: return@mapNotNull null
                from to to
            }
        }.getOrDefault(emptyList())
    }

    fun addGraphEdge(from: String, to: String): Boolean {
        if (from.isBlank() || to.isBlank() || from == to) return false
        val current = graphEdges()
        if (current.contains(from to to)) return false
        val next = (current + (from to to)).distinct()
        graphFile.parentFile?.mkdirs()
        graphFile.writeText(
            kotlinx.serialization.json.JsonArray(next.map { (a, b) -> buildJsonObject { put("from", a); put("to", b) } }).toString(),
            Charsets.UTF_8
        )
        return true
    }

    fun removeLastGraphEdge(): Boolean {
        val current = graphEdges()
        if (current.isEmpty()) return false
        val next = current.dropLast(1)
        graphFile.parentFile?.mkdirs()
        graphFile.writeText(
            kotlinx.serialization.json.JsonArray(next.map { (a, b) -> buildJsonObject { put("from", a); put("to", b) } }).toString(),
            Charsets.UTF_8
        )
        return true
    }

    fun annotations(documentId: String): List<IadeLocalAnnotation> {
        val file = File(anns, "$documentId.json")
        if (!file.isFile) return emptyList()
        return runCatching {
            json.decodeFromString(kotlinx.serialization.builtins.ListSerializer(IadeLocalAnnotation.serializer()), file.readText(Charsets.UTF_8))
        }.getOrDefault(emptyList())
    }

    /** 导出为 nf-iade-ccos-result/1，桌面可走“导入 CCOS 结果”回填候选标注。 */
    fun reviewJson(documentId: String): String? {
        val doc = loadDocument(documentId) ?: return null
        val rows = annotations(documentId).map { annotation ->
            buildJsonObject {
                put("block_id", annotation.blockId)
                put("kind", annotation.kind)
                put("text", annotation.text)
                put("confidence", 100)
            }
        }
        return buildJsonObject {
            put("schema", "nf-iade-ccos-result/1")
            put("task_id", "ct_android-" + doc.id.take(8))
            put("document_id", doc.id)
            put("status", "succeeded")
            put("candidates", kotlinx.serialization.json.JsonArray(rows))
            put("human_review", false)
        }.toString()
    }

    /** 导入 nf-iade-sync/1 的文档；已有文档不覆盖。 */
    fun importBundle(id: String, name: String, text: String): Pair<IadeLocalDocument?, String?> {
        if (!id.matches(Regex("^[0-9a-f]{64}$"))) return null to "同步包 id 非法"
        if (text.isBlank()) return null to "同步包正文为空"
        loadDocument(id)?.let { return it to null }
        val digest = sha256(text.toByteArray(Charsets.UTF_8))
        val doc = IadeLocalDocument(id = id, name = name, textDigest = digest, text = text, createdAt = Instant.now().toString())
        docs.mkdirs()
        File(docs, "$id.json").writeText(json.encodeToString(IadeLocalDocument.serializer(), doc), Charsets.UTF_8)
        val ids = documents().map { it.id } + id
        root.mkdirs()
        indexFile.writeText(
            kotlinx.serialization.json.JsonArray(ids.distinct().map { it -> buildJsonObject { put("id", it) } }).toString(),
            Charsets.UTF_8
        )
        return doc to null
    }

    fun addAnnotation(documentId: String, blockId: String, text: String): Boolean {
        if (text.isBlank()) return false
        anns.mkdirs()
        val next = annotations(documentId) + IadeLocalAnnotation(
            id = "a_" + System.currentTimeMillis().toString(36),
            documentId = documentId, blockId = blockId, text = text.trim(), createdAt = Instant.now().toString(),
        )
        File(anns, "$documentId.json").writeText(
            json.encodeToString(kotlinx.serialization.builtins.ListSerializer(IadeLocalAnnotation.serializer()), next),
            Charsets.UTF_8
        )
        return true
    }

    /** 本地 ADE apply/rollback：替换文档正文，保留 id，重算 textDigest。 */
    fun replaceText(documentId: String, newText: String): IadeLocalDocument? {
        if (newText.isBlank()) return null
        val doc = loadDocument(documentId) ?: return null
        val next = doc.copy(text = newText, textDigest = sha256(newText.toByteArray(Charsets.UTF_8)))
        docs.mkdirs()
        File(docs, "$documentId.json").writeText(json.encodeToString(IadeLocalDocument.serializer(), next), Charsets.UTF_8)
        return next
    }

    private fun sha256(bytes: ByteArray): String =
        MessageDigest.getInstance("SHA-256").digest(bytes).joinToString("") { "%02x".format(it.toInt() and 0xff) }
}
