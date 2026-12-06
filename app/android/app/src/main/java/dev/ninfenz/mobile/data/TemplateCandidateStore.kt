package dev.ninfenz.mobile.data

import java.io.File
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive

/** 本地模板候选落盘；仅保存已通过核心 spec-validate 的候选。 */
class TemplateCandidateStore(private val filesDir: File) {
    fun list(): List<File> {
        val dir = File(filesDir, "templates")
        if (!dir.isDirectory) return emptyList()
        return dir.listFiles { f -> f.isFile && f.name.startsWith("candidate-") && f.name.endsWith(".json") }
            ?.sortedByDescending { it.lastModified() }
            ?: emptyList()
    }

    fun delete(file: File): Boolean = runCatching { file.delete() }.getOrDefault(false)

    fun titleOf(file: File): String {
        return runCatching {
            val root = kotlinx.serialization.json.Json.parseToJsonElement(file.readText(Charsets.UTF_8)).jsonObject
            root["title"]?.jsonPrimitive?.content?.takeIf { it.isNotBlank() } ?: file.name
        }.getOrDefault(file.name)
    }

    /**
     * C3 V1 版本：同一 id 内容变了就存成新修订（`candidate-<id>-r2.json`），旧修订保留；
     * 内容不变则原地返回，不产生空修订。
     */
    fun save(spec: JsonObject): File {
        val id = spec["id"]?.toString()?.trim('"')?.ifBlank { "candidate" } ?: "candidate"
        val safe = id.replace(Regex("[^A-Za-z0-9._-]"), "_").take(64)
        val dir = File(filesDir, "templates").apply { mkdirs() }
        val text = spec.toString()
        val base = File(dir, "candidate-" + safe + ".json")
        val versions = dir.listFiles { f -> f.isFile && matchesVersion(f.name, safe) }
            ?.sortedBy { revisionOf(it) }
            .orEmpty()
        if (versions.isEmpty()) {
            // 第一版沿用旧文件名（兼容既有候选），修订号按 1 记。
            AtomicFiles.writeText(base, text)
            return base
        }
        val latest = versions.last()
        if (runCatching { latest.readText(Charsets.UTF_8) }.getOrDefault("") == text) return latest
        // 内容变了：写新修订，旧文件原样保留（历史版本不丢）。
        val next = (revisionOf(latest)).coerceAtLeast(1) + 1
        val file = File(dir, "candidate-" + safe + "-r" + next + ".json")
        AtomicFiles.writeText(file, text)
        return file
    }

    private fun matchesVersion(name: String, safe: String): Boolean =
        name == "candidate-$safe.json" || name.matches(Regex("""candidate-\Q$safe\E-r\d+\.json"""))

    /** 文件名里的修订号：`-rN` 取 N，否则 1。 */
    fun revisionOf(file: File): Int {
        val match = Regex("""-r(\d+)\.json$""").find(file.name) ?: return 1
        return match.groupValues[1].toIntOrNull() ?: 1
    }

}
