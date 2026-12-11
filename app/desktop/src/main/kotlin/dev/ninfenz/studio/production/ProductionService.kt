package dev.ninfenz.studio.production

import dev.ninfenz.studio.core.Core
import dev.ninfenz.studio.core.CoreBridge
import dev.ninfenz.studio.core.CoreResponse
import dev.ninfenz.studio.core.J
import dev.ninfenz.studio.render.MarkdownRenderer
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import java.io.File
import java.util.zip.ZipEntry
import java.util.zip.ZipOutputStream

/**
 * Windows/macOS 生产链的最小服务：导入 → 草稿 → 快速装配 → 导出。
 *
 * 只做核心 op 编排与文件路径；不复制核心逻辑、不在 UI 里解析业务。
 * 后续 P2 会把项目写回/批量/模板接进来。
 */
class ProductionService(private val bridge: CoreBridge = Core.bridge) {

    suspend fun importFile(file: File): CoreResponse =
        bridge.call("import", buildJsonObject {
            put("file", file.absolutePath)
            put("source", buildJsonObject {
                put("kind", "file")
                put("name", file.name)
            })
        })

    suspend fun build(title: String, text: String): CoreResponse {
        if (text.isBlank()) {
            return CoreResponse.failure("NF-E-003", "正文为空", "先导入或输入正文", 2)
        }
        val draft = bridge.call("draft-create", buildJsonObject {
            put("title", title.ifBlank { "未命名" })
            put("text", text)
        })
        if (!draft.ok) return draft
        val draftObject = draft.resultObject()
            ?: return CoreResponse.failure("NF-E-002", "draft-create 未返回对象", "检查核心 ABI", 4)
        return bridge.call("quick-assemble", buildJsonObject { put("draft", draftObject) })
    }

    suspend fun export(
        title: String,
        markdown: String,
        outDir: File,
        format: String = "md"
    ): CoreResponse {
        if (format in setOf("html", "epub")) {
            return exportLocal(title, markdown, outDir, format)
        }
        if (format !in setOf("md", "docx", "zip", "json")) {
            return CoreResponse.failure("NF-E-003", "不支持的导出格式: $format", "用 md/docx/zip/json/html/epub", 2)
        }
        return bridge.call("export", buildJsonObject {
            put("format", format)
            put("out_dir", outDir.absolutePath)
            put("markdown", markdown)
            put("title", title.ifBlank { "NF Export" })
        })
    }

    private fun exportLocal(title: String, markdown: String, outDir: File, format: String): CoreResponse {
        return runCatching {
            outDir.mkdirs()
            if (!outDir.isDirectory) return CoreResponse.failure("NF-E-004", "输出目录不可用：" + outDir.absolutePath, "换目录", 2)
            val base = (title.ifBlank { "NF Export" }).replace(Regex("[^A-Za-z0-9._-]+"), "_").trim('_').ifBlank { "NF_Export" }
            val file = File(outDir, base + "." + format)
            when (format) {
                "html" -> file.writeText(MarkdownRenderer.toHtml(markdown), Charsets.UTF_8)
                "epub" -> writeEpub(file, title.ifBlank { "NF Export" }, markdown)
            }
            CoreResponse.ok(buildJsonObject {
                put("schema", "nf-local-export/1")
                put("format", format)
                put("path", file.absolutePath)
                put("bytes", file.length())
            })
        }.getOrElse { e -> CoreResponse.failure("NF-E-004", "本地导出失败：" + (e.message ?: "unknown"), "检查目录/权限", 2) }
    }

    private fun writeEpub(file: File, title: String, markdown: String) {
        val xhtml = MarkdownRenderer.toHtml(markdown)
            .replace("<!DOCTYPE html>", "<!DOCTYPE html PUBLIC \"-//W3C//DTD XHTML 1.1//EN\" \"http://www.w3.org/TR/xhtml11/DTD/xhtml11.dtd\">")
            .replace("<html>", "<html xmlns=\"http://www.w3.org/1999/xhtml\">")
        ZipOutputStream(file.outputStream().buffered()).use { zip ->
            val mime = "application/epub+zip".toByteArray(Charsets.US_ASCII)
            zip.putNextEntry(ZipEntry("mimetype").apply { method = ZipEntry.STORED; size = mime.size.toLong(); compressedSize = mime.size.toLong(); crc = java.util.zip.CRC32().apply { update(mime) }.value })
            zip.write(mime); zip.closeEntry()
            zip.putNextEntry(ZipEntry("META-INF/container.xml"))
            zip.write(("""<?xml version="1.0"?><container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container"><rootfiles><rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/></rootfiles></container>""").toByteArray(Charsets.UTF_8)); zip.closeEntry()
            zip.putNextEntry(ZipEntry("OEBPS/content.xhtml"))
            zip.write(xhtml.toByteArray(Charsets.UTF_8)); zip.closeEntry()
            zip.putNextEntry(ZipEntry("OEBPS/content.opf"))
            zip.write(("""<?xml version="1.0" encoding="UTF-8"?><package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="id"><metadata xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:identifier id="id">nf-studio</dc:identifier><dc:title>""" + MarkdownRenderer.escape(title) + """</dc:title><dc:language>zh</dc:language></metadata><manifest><item id="c" href="content.xhtml" media-type="application/xhtml+xml"/></manifest><spine><itemref idref="c"/></spine></package>""").toByteArray(Charsets.UTF_8)); zip.closeEntry()
        }
    }

    suspend fun seriesPlan(title: String, labels: List<String>, outputPreset: String): CoreResponse =
        bridge.call("series-plan", buildJsonObject {
            put("title", title)
            put("inputs", kotlinx.serialization.json.JsonArray(labels.map { label ->
                buildJsonObject { put("label", label) }
            }))
            put("output_preset", outputPreset)
        })

    fun markdownOf(response: CoreResponse): String {
        val result = response.resultObject() ?: return ""
        return J.optString(result, "markdown") ?: ""
    }

    fun specOf(response: CoreResponse): JsonObject? = response.resultObject()?.get("spec") as? JsonObject

    fun planOf(response: CoreResponse): JsonObject? = response.resultObject()?.get("plan") as? JsonObject

    fun errorText(response: CoreResponse): String {
        val error = response.error ?: return "核心返回失败（exit=${response.exit}）"
        return "${error.code}: ${error.message}"
    }
}
