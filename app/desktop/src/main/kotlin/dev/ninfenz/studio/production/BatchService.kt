package dev.ninfenz.studio.production

import dev.ninfenz.studio.core.CoreError
import dev.ninfenz.studio.core.J
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import java.io.File
import java.time.Instant

data class BatchItem(val file: File, val title: String = file.nameWithoutExtension)

data class BatchResult(
    val item: BatchItem,
    val ok: Boolean,
    val message: String,
    val outputDir: File? = null,
    val error: CoreError? = null,
)

/**
 * 批量生产：每个文件独立 导入 → 草稿 → quick-assemble → 导出。
 *
 * 单项失败不阻断后续；每项输出到独立子目录，避免 result.md/docx 互相覆盖。
 */
class BatchService(private val production: ProductionService = ProductionService()) {

    suspend fun run(
        items: List<BatchItem>,
        outRoot: File,
        format: String = "md",
        seriesTitle: String? = null
    ): List<BatchResult> {
        outRoot.mkdirs()
        val results = mutableListOf<BatchResult>()
        items.forEachIndexed { index, item ->
            val dir = File(outRoot, safeName(item.title) + "-" + (index + 1))
            dir.mkdirs()
            val imported = production.importFile(item.file)
            val text = when {
                imported.ok -> imported.resultObject()?.let { J.optString(it, "text") } ?: ""
                item.file.extension.lowercase() in setOf("md", "markdown", "txt") ->
                    runCatching { item.file.readText(Charsets.UTF_8) }.getOrDefault("")
                else -> ""
            }
            if (text.isBlank()) {
                results += BatchResult(
                    item = item,
                    ok = false,
                    message = "导入失败：" + production.errorText(imported),
                    outputDir = dir,
                    error = imported.error
                )
                return@forEachIndexed
            }
            val built = production.build(item.title, text)
            if (!built.ok) {
                results += BatchResult(
                    item = item,
                    ok = false,
                    message = "装配失败：" + production.errorText(built),
                    outputDir = dir,
                    error = built.error
                )
                return@forEachIndexed
            }
            val markdown = production.markdownOf(built)
            if (markdown.isBlank()) {
                results += BatchResult(item, false, "装配结果为空", dir, built.error)
                return@forEachIndexed
            }
            val exported = production.export(item.title, markdown, dir, format)
            results += BatchResult(
                item = item,
                ok = exported.ok,
                message = if (exported.ok) "完成：" + dir.absolutePath else "导出失败：" + production.errorText(exported),
                outputDir = dir,
                error = exported.error
            )
        }
        if (!seriesTitle.isNullOrBlank()) {
            val plan = production.seriesPlan(seriesTitle, results.map { it.item.title }, format)
            if (plan.ok) {
                plan.resultObject()?.let { File(outRoot, "series-plan.json").writeText(it.toString(), Charsets.UTF_8) }
            }
            writeSeriesManifest(outRoot, seriesTitle, results, plan.ok)
        }
        return results
    }

    private fun writeSeriesManifest(outRoot: File, title: String, results: List<BatchResult>, planOk: Boolean = false) {
        val manifest = buildJsonObject {
            put("schema", "nf-series-run/1")
            put("title", title)
            put("created_at", Instant.now().toString())
            put("format", "batch")
            put("plan_path", if (planOk) "series-plan.json" else "")
            put("items", JsonArray(results.map { result ->
                buildJsonObject {
                    put("title", result.item.title)
                    put("file", result.item.file.absolutePath)
                    put("ok", result.ok)
                    put("message", result.message)
                    put("output_dir", result.outputDir?.absolutePath ?: "")
                }
            }))
        }
        File(outRoot, "series.json").writeText(manifest.toString(), Charsets.UTF_8)
    }

    private fun safeName(raw: String): String {
        val cleaned = raw.lowercase().replace(Regex("[^a-z0-9\\-]+"), "-").trim('-')
        return if (cleaned.isBlank()) "item" else cleaned.take(48)
    }
}
