package dev.ninfenz.studio.production

import dev.ninfenz.studio.core.Core
import dev.ninfenz.studio.core.CoreBridge
import dev.ninfenz.studio.core.CoreResponse
import dev.ninfenz.studio.core.J
import java.io.File
import java.io.FileInputStream
import java.security.MessageDigest
import org.apache.pdfbox.pdmodel.PDDocument
import org.apache.pdfbox.text.PDFTextStripper
import org.apache.poi.xwpf.usermodel.XWPFDocument
import org.jsoup.Jsoup
import java.time.Instant
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put

@Serializable
data class IadeSource(
    val id: String,
    val name: String,
    val digest: String,
    val textDigest: String,
    val importedAt: String,
    val licenseStatus: String = "needs-review",
    val tier: String = "C",
    val license: String = "unknown",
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
    val level: Int = 0,
)

@Serializable
data class IadeAnnotation(
    val id: String,
    val blockId: String,
    val text: String,
    val createdAt: String,
    val documentId: String = "",
    val kind: String = "evidence",
)

/**
 * 本地 IADE 数据面 v1：SQLite 索引 + CAS + v0 迁移。
 *
 * 只做本地；不联网、不上传、不自动发布。
 */
class IadeService(
    private val home: File,
    private val bridge: CoreBridge = Core.bridge,
) {
    private val json = Json { prettyPrint = true; ignoreUnknownKeys = true }
    private val root = File(home, "iade")
    private val cas = IadeCas(File(root, "objects"))
    private val repo = IadeRepository(home)

    init { seedIfEmpty() }

    fun sources(): List<IadeSource> = repo.sources()

    fun source(id: String): IadeSource? = repo.source(id)

    suspend fun import(file: File): CoreResponse {
        if (!file.isFile) return CoreResponse.failure("NF-E-004", "文件不存在：" + file.absolutePath, "重新选择", 2)
        val bytes = file.readBytes()
        val digest = sha256(bytes)
        repo.source(digest)?.let { existing ->
            return CoreResponse.ok(buildJsonObject { put("id", existing.id); put("deduplicated", true) })
        }
        val localText = runCatching { extractLocal(file) }.getOrElse { e ->
            return CoreResponse.failure("NF-E-003", "本地格式抽取失败：" + (e.message ?: "unknown"), "换文件或先做 OCR", 2)
        }
        val text: String
        if (localText != null) {
            text = localText
        } else {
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
            text = J.optString(result, "text") ?: ""
        }
        if (text.isBlank()) return CoreResponse.failure("NF-E-003", "导入结果无正文", "换文件或先做 OCR", 2)
        val textDigest = cas.putText(text)
        val source = IadeSource(
            id = digest, name = file.name, digest = digest, textDigest = textDigest,
            importedAt = Instant.now().toString(),
        )
        val document = IadeDocument(id = digest, name = file.name, text = text)
        val meta = IadeDocumentMeta(digest, digest, file.name, textDigest, source.importedAt)
        repo.insertImported(source, document, meta, storedOrGenerated(document))
        return CoreResponse.ok(buildJsonObject { put("id", digest); put("text", text) })
    }

    suspend fun importFolder(dir: File, extensions: Set<String> = setOf("md", "txt", "pdf", "docx", "html", "csv", "json")): Pair<Int, List<String>> {
        if (!dir.isDirectory) return 0 to listOf("目录不存在")
        var ok = 0
        val errors = mutableListOf<String>()
        dir.walkTopDown().filter { it.isFile && it.extension.lowercase() in extensions }.take(200).forEach { file ->
            val response = import(file)
            if (response.ok) ok++ else errors += (file.name + ": " + (response.error?.message ?: "失败"))
        }
        return ok to errors
    }

    fun loadSample(): CoreResponse {
        val text = """
            # 示例：夜间噪声研究（演示数据，非真实研究）

            ## 方法

            这是一份用于演示 IADE 工作流的示例材料，不对应真实城市或真实测量。

            ## 观察

            示例中把“夜间噪声”拆成路段、时段和测量方式，方便检查证据链。

            ## 结论

            演示文档只展示块、标注、证据候选和导出流程，不构成研究结论。
        """.trimIndent()
        val id = sha256(text.toByteArray(Charsets.UTF_8))
        val response = importTextBundle(id, "示例：夜间噪声研究（演示）.md", text)
        if (!response.ok) return response
        val first = blocks(IadeDocument(id, "示例", text)).getOrNull(1)
        if (first != null && annotations(id).isEmpty()) addAnnotation(id, first.id, "示例标注：需补来源", "evidence")
        return CoreResponse.ok(buildJsonObject { put("id", id) })
    }

    fun importTextBundle(id: String, name: String, text: String): CoreResponse {
        if (!id.matches(Regex("^[0-9a-f]{64}$"))) {
            return CoreResponse.failure("NF-E-003", "同步包 id 非法", "检查导出", 2)
        }
        if (text.isBlank()) return CoreResponse.failure("NF-E-003", "同步包正文为空", "检查导出", 2)
        repo.documentMeta(id)?.let { return CoreResponse.ok(buildJsonObject { put("id", id); put("deduplicated", true) }) }
        val textDigest = cas.putText(text)
        val source = IadeSource(id = id, name = name, digest = id, textDigest = textDigest, importedAt = Instant.now().toString())
        val document = IadeDocument(id = id, name = name, text = text)
        val meta = IadeDocumentMeta(id, id, name, textDigest, source.importedAt)
        repo.insertImported(source, document, meta, storedOrGenerated(document))
        return CoreResponse.ok(buildJsonObject { put("id", id); put("text", text) })
    }

    fun document(id: String): IadeDocument? {
        val meta = repo.documentMeta(id) ?: return null
        val text = cas.readText(meta.textDigest) ?: return null
        return IadeDocument(id = meta.id, name = meta.name, text = text)
    }

    fun blocks(document: IadeDocument): List<IadeBlock> {
        if (repo.documentMeta(document.id) == null) return emptyList()
        return storedOrGenerated(document)
    }

    private fun storedOrGenerated(document: IadeDocument): List<IadeBlock> {
        val stored = repo.blocks(document.id)
        if (stored.isNotEmpty()) return stored
        val parts = document.text.replace("\r\n", "\n").split(Regex("\n{2,}"))
        return parts.mapNotNull { raw ->
            val text = raw.trim()
            if (text.isBlank()) return@mapNotNull null
            val index = parts.indexOf(raw)
            when {
                text.startsWith("```") -> IadeBlock(blockId(document, index), "code", text)
                text.startsWith("#") -> IadeBlock(
                    blockId(document, index), "heading", text.trimStart('#').trim(),
                    text.takeWhile { it == '#' }.length
                )
                text.length < 80 && !text.endsWith("。") && !text.endsWith(".") -> IadeBlock(blockId(document, index), "heading", text)
                else -> IadeBlock(blockId(document, index), "paragraph", text)
            }
        }.take(2000)
    }

    /** 启发式证据候选：只提示数字/年份/百分比/引号，不冒充 AI 抽取。 */
    fun evidenceCandidates(block: IadeBlock): List<String> =
        block.text.split(Regex("(?<=[。！？.!?])\\s+"))
            .map { it.trim() }
            .filter { it.isNotBlank() && (it.any(Char::isDigit) || it.contains('"') || it.contains('“')) }
            .take(8)

    fun annotations(documentId: String): List<IadeAnnotation> = repo.annotations(documentId)

    fun addAnnotation(documentId: String, blockId: String, text: String, kind: String = "evidence"): Boolean {
        if (text.isBlank()) return false
        repo.addAnnotation(IadeAnnotation(
            id = "a_" + System.currentTimeMillis().toString(36),
            blockId = blockId, text = text.trim(), createdAt = Instant.now().toString(),
            documentId = documentId, kind = kind,
        ))
        return true
    }

    fun exportAnnotations(document: IadeDocument, outDir: File): CoreResponse {
        val rows = annotations(document.id)
        outDir.mkdirs()
        val out = File(outDir, "iade-annotations-" + document.id.take(8) + ".csv")
        val header = "block_id,kind,text,created_at\n"
        val body = rows.joinToString("") { a ->
            listOf(a.blockId, a.kind, a.text, a.createdAt).joinToString(",") { cell ->
                "\"" + cell.replace("\"", "\"\"") + "\""
            } + "\n"
        }
        out.writeText(header + body, Charsets.UTF_8)
        return CoreResponse.ok(buildJsonObject { put("path", out.absolutePath); put("rows", rows.size) })
    }

    suspend fun exportBlocks(document: IadeDocument, blocks: List<IadeBlock>, outDir: File): CoreResponse {
        if (blocks.isEmpty()) return CoreResponse.failure("NF-E-003", "没有选中的块", "先选块", 2)
        return bridge.call("export", buildJsonObject {
            put("format", "md")
            put("out_dir", outDir.absolutePath)
            put("markdown", "# " + document.name + "\\n\\n" + blocks.joinToString("\\n\\n") { it.text })
            put("title", document.name)
        })
    }

    suspend fun exportBlock(document: IadeDocument, block: IadeBlock, outDir: File): CoreResponse =
        bridge.call("export", buildJsonObject {
            put("format", "md")
            put("out_dir", outDir.absolutePath)
            put("markdown", "# " + document.name + "\\n\\n" + block.text)
            put("title", document.name + " · " + block.id)
        })

    fun deleteAnnotation(id: String): Boolean = repo.deleteAnnotation(id)

    fun tombstones(): List<Pair<String, String>> = repo.tombstones()

    fun addTombstone(kind: String, id: String) = repo.addTombstone(kind, id)

    fun rebuildDocument(document: IadeDocument): CoreResponse {
        val current = blocks(document)
        if (current.isEmpty()) return CoreResponse.failure("NF-E-003", "没有块可重建", "先导入", 2)
        val markdown = current.joinToString("\n\n") { block ->
            when (block.kind) {
                "heading" -> if (block.text.startsWith("#")) block.text else "# " + block.text
                "code" -> if (block.text.startsWith("```")) block.text else "```\n" + block.text + "\n```"
                else -> block.text
            }
        }
        val digest = cas.putText(markdown)
        if (!repo.updateDocumentText(document.id, digest)) {
            return CoreResponse.failure("NF-E-002", "更新文档快照失败", "重试", 1)
        }
        return CoreResponse.ok(buildJsonObject { put("id", document.id); put("text_digest", digest) })
    }

    fun blockHistory(id: String): List<IadeBlockHistory> = repo.blockHistory(id)

    fun deleteDocument(document: IadeDocument): Boolean {
        val digest = source(document.id)?.textDigest
        val deleted = repo.deleteDocument(document.id)
        if (deleted && digest != null && repo.countDocumentsByTextDigest(digest) == 0) {
            cas.delete(digest)
        }
        return deleted
    }

    fun updateBlock(id: String, text: String): Boolean {
        if (text.isBlank()) return false
        return repo.updateBlock(id, text)
    }

    fun search(query: String): List<IadeBlock> = repo.search(query)

    fun outline(document: IadeDocument): List<IadeBlock> = blocks(document).filter { it.kind == "heading" }

    fun searchHits(query: String): List<IadeSearchHit> = repo.searchHits(query)

    fun setLicense(id: String, status: String, tier: String, license: String? = null) = repo.setLicense(id, status, tier, license)

    fun close() = repo.close()

    private fun seedIfEmpty() {
        if (repo.countSources() > 0) return
        val workspaceFile = File(root, "workspace.json")
        if (!workspaceFile.isFile) IadeWorkspaceMigrator(home).migrate()
        if (!workspaceFile.isFile) return
        val workspace = runCatching {
            json.decodeFromString(IadeWorkspaceV1.serializer(), workspaceFile.readText(Charsets.UTF_8))
        }.getOrNull() ?: return
        for (source in workspace.sources) {
            val oldDoc = File(File(root, "documents"), source.id + ".json")
            val text = if (oldDoc.isFile) {
                runCatching { (json.parseToJsonElement(oldDoc.readText(Charsets.UTF_8)) as JsonObject)["text"]?.jsonPrimitive?.content }.getOrNull()
            } else null
            if (text == null) continue
            val textDigest = cas.putText(text)
            val document = IadeDocument(source.id, source.name, text)
            val meta = IadeDocumentMeta(source.id, source.id, source.name, textDigest, source.importedAt)
            repo.insertImported(IadeSource(
                id = source.id, name = source.name, digest = source.digest, textDigest = textDigest,
                importedAt = source.importedAt, licenseStatus = source.licenseStatus, tier = source.tier,
            ), document, meta, blocks(document))
        }
        for (annotation in workspace.annotations) {
            repo.addAnnotation(IadeAnnotation(
                id = annotation.id, blockId = annotation.blockId, text = annotation.text,
                createdAt = annotation.createdAt, documentId = annotation.documentId, kind = annotation.kind,
            ))
        }
    }

    private fun extractLocal(file: File): String? = when (file.extension.lowercase()) {
        "pdf" -> PDDocument.load(file).use { doc -> PDFTextStripper().getText(doc) }
        "docx" -> FileInputStream(file).use { input ->
            XWPFDocument(input).use { doc ->
                buildString {
                    for (paragraph in doc.paragraphs) {
                        if (paragraph.text.isNotBlank()) append(paragraph.text).append("\\n\\n")
                    }
                    for (table in doc.tables) {
                        for (row in table.rows) {
                            val cells = row.tableCells.map { it.text.trim() }.filter { it.isNotBlank() }
                            if (cells.isNotEmpty()) append(cells.joinToString(" | ")).append("\\n\\n")
                        }
                    }
                }
            }
        }
        "html", "htm" -> Jsoup.parse(file, "UTF-8").body().wholeText()
        "csv" -> file.readText(Charsets.UTF_8).lines().filter { it.isNotBlank() }.joinToString("\\n\\n")
        else -> null
    }

    private fun blockId(document: IadeDocument, index: Int): String =
        "b_" + document.id.take(8) + "-" + (index + 1)

    private fun sha256(bytes: ByteArray): String =
        MessageDigest.getInstance("SHA-256").digest(bytes).joinToString("") { "%02x".format(it.toInt() and 0xff) }
}
