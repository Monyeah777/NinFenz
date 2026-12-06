package dev.ninfenz.mobile.data

import dev.ninfenz.mobile.core.Core
import dev.ninfenz.mobile.core.CoreBridge
import java.io.File
import java.security.MessageDigest
import java.time.Instant
import java.time.temporal.ChronoUnit
import java.util.zip.ZipInputStream
import java.util.zip.ZipOutputStream
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put

data class PortableExport(
    val zipPath: String?,
    val manifestSha256: String,
    val zipSha256: String?,
    val projects: Int
)

data class PortablePreview(
    val projects: Int,
    val conflicts: List<String>
) {
    val hasConflicts get() = conflicts.isNotEmpty()
}

data class PortableImportResult(
    val imported: Int,
    val skipped: List<String>,
    val overwritten: List<String>,
    val packFilesRestored: Int = 0
)

/**
 * C9 便携迁移：断网可用，全程本地。
 * 导出 = 本地 projects 目录的 *.nfproject.json + nf-prefs.json → core `portable-export`（清单 + zip）；
 * 导入 = core `portable-import` 校验清单/摘要并报冲突 → 应用层按「覆盖/保留」解包落盘（先全量校验再写）。
 */
class PortableTransfer(
    private val filesDir: File,
    private val bridge: CoreBridge = Core.bridge,
    private val now: () -> Long = { System.currentTimeMillis() },
    private val bases: PortableBaseIndex = PortableBaseIndex(filesDir),
) {
    fun projectFiles(): List<File> = File(filesDir, "projects")
        .listFiles { f -> f.isFile && f.name.endsWith(".nfproject.json") }
        ?.sortedBy { it.name }
        .orEmpty()

    fun currentProjectIds(): List<String> =
        projectFiles().map { it.name.removeSuffix(".nfproject.json") }

    /** C9：portable 要带上已安装 Pack（library/packs/<id>/<version>/…），相对路径统一成 `packs/...`。 */
    fun installedPackFiles(): List<Pair<String, File>> {
        val root = File(filesDir, "library/packs")
        if (!root.isDirectory) return emptyList()
        return root.walkTopDown()
            .filter { it.isFile }
            .sortedBy { it.path }
            .map { file ->
                "packs/" + file.relativeTo(root).invariantSeparatorsPath to file
            }
            .toList()
    }

    suspend fun export(): Pair<PortableExport?, String?> {
        val files = projectFiles()
        val projectEntries = files.map { file ->
            "projects/" + file.name to file.readBytes()
        }
        val packEntries = installedPackFiles().map { (path, file) -> path to file.readBytes() }
        val entries = projectEntries + packEntries
        val prefs = runCatching {
            Json.parseToJsonElement(File(filesDir, "nf-prefs.json").readText(Charsets.UTF_8)).jsonObject
        }.getOrElse { JsonObject(emptyMap()) }
        val zip = File(File(filesDir, "exports/portable"), "portable-" + now() + ".zip")
        zip.parentFile?.mkdirs()
        val payload = buildJsonObject {
            put("created_at", Instant.ofEpochMilli(now()).truncatedTo(ChronoUnit.SECONDS).toString())
            put("projects", JsonArray(entries.map { (path, bytes) ->
                buildJsonObject {
                    put("path", path)
                    put("sha256", sha256(bytes))
                    put("bytes", bytes.size)
                }
            }))
            put("prefs", prefs)
            put("packs", JsonArray(packEntries.map { (path, bytes) ->
                buildJsonObject {
                    put("path", path)
                    put("sha256", sha256(bytes))
                    put("bytes", bytes.size)
                }
            }))
            put("out_path", zip.absolutePath)
            put("contents", JsonArray(entries.map { (path, bytes) ->
                buildJsonObject {
                    put("path", path)
                    put("data_hex", hex(bytes))
                }
            }))
        }
        return try {
            val result = call("portable-export", payload)
            val zipSha = result["zip_sha256"]?.jsonPrimitive?.contentOrNull
            Pair(
                PortableExport(
                    zipPath = if (zipSha != null) zip.absolutePath else null,
                    manifestSha256 = result["manifest_sha256"]?.jsonPrimitive?.contentOrNull.orEmpty(),
                    zipSha256 = zipSha,
                    projects = (result["portable"]?.jsonObject?.get("projects") as? JsonArray)?.size ?: 0
                ),
                null
            )
        } catch (t: Throwable) {
            Pair(null, t.message ?: t.javaClass.simpleName)
        }
    }

    suspend fun preview(zip: File): Pair<PortablePreview?, String?> = try {
        val result = call(
            "portable-import",
            buildJsonObject {
                put("zip_path", zip.absolutePath)
                put("existing_ids", JsonArray(currentProjectIds().map { JsonPrimitive(it) }))
            }
        )
        Pair(
            PortablePreview(
                projects = result["projects"]?.jsonPrimitive?.contentOrNull?.toIntOrNull() ?: 0,
                conflicts = (result["conflicts"] as? JsonArray).orEmpty()
                    .mapNotNull { it.jsonPrimitive.contentOrNull }
            ),
            null
        )
    } catch (t: Throwable) {
        Pair(null, t.message ?: t.javaClass.simpleName)
    }

    /** 解包导入：先读全 zip + 逐文件校验 sha256，全部通过才写；overwrite=false 时同名项目保留。 */
    suspend fun import(zip: File, overwrite: Boolean): Pair<PortableImportResult?, String?> {
        val (preview, failed) = preview(zip)
        if (preview == null) return Pair(null, failed ?: "导入预览失败")
        val entries = try {
            readZip(zip)
        } catch (t: Throwable) {
            return Pair(null, t.message ?: t.javaClass.simpleName)
        }
        val portable = entries["portable.json"]
            ?.let { runCatching { Json.parseToJsonElement(it.decodeToString()).jsonObject }.getOrNull() }
            ?: return Pair(null, "zip 缺 portable.json")
        val projects = (portable["projects"] as? JsonArray).orEmpty()
        val packs = (portable["packs"] as? JsonArray).orEmpty()
        if (projects.isEmpty() && packs.isEmpty()) return Pair(null, "便携包没有项目或 Pack")
        val planned = mutableListOf<Pair<String, ByteArray>>()
        for (element in projects) {
            val obj = element as? JsonObject ?: return Pair(null, "项目条目不是对象")
            val path = obj["path"]?.jsonPrimitive?.contentOrNull.orEmpty()
            val want = obj["sha256"]?.jsonPrimitive?.contentOrNull.orEmpty()
            if (!path.startsWith("projects/") || path.contains("..")) {
                return Pair(null, "项目路径不合法：$path")
            }
            val bytes = entries[path] ?: return Pair(null, "zip 缺项目文件：$path")
            if (sha256(bytes) != want) return Pair(null, "项目摘要不符：$path")
            planned += path to bytes
        }
        val existing = currentProjectIds().toSet()
        val skipped = mutableListOf<String>()
        val overwritten = mutableListOf<String>()
        var imported = 0
        for ((path, bytes) in planned) {
            val id = File(path).name.removeSuffix(".nfproject.json")
            val target = File(filesDir, path)
            val remote = sha256(bytes)
            val local = if (target.isFile) sha256(target.readBytes()) else null
            // C9 V2：三值合并（本地 / 同步基线 / 远端）。只有远端改过才自动应用；
            // 两边都改（或无基线）必须显式选择，不静默覆盖。
            when (PortableMerge.decide(local, bases.digestOf(id), remote)) {
                PortableMergeAction.NEW -> {
                    AtomicFiles.writeBytes(target, bytes)
                    imported++
                    bases.set(id, remote)
                }
                PortableMergeAction.APPLY_REMOTE -> {
                    AtomicFiles.writeBytes(target, bytes)
                    imported++
                    if (id in existing) overwritten += id
                    bases.set(id, remote)
                }
                PortableMergeAction.SAME -> {
                    if (!overwrite) {
                        skipped += id
                    } else {
                        AtomicFiles.writeBytes(target, bytes)
                        if (id in existing) overwritten += id
                        imported++
                    }
                    bases.set(id, remote)
                }
                PortableMergeAction.KEEP_LOCAL -> {
                    skipped += id
                }
                PortableMergeAction.CONFLICT -> {
                    if (!overwrite) {
                        skipped += id
                    } else {
                        AtomicFiles.writeBytes(target, bytes)
                        imported++
                        if (id in existing) overwritten += id
                        bases.set(id, remote)
                    }
                }
            }
        }
        var packFilesRestored = 0
        for (element in packs) {
            val obj = element as? JsonObject ?: return Pair(null, "Pack 条目不是对象")
            val path = obj["path"]?.jsonPrimitive?.contentOrNull.orEmpty()
            val want = obj["sha256"]?.jsonPrimitive?.contentOrNull.orEmpty()
            if (!path.startsWith("packs/") || path.contains("..")) {
                return Pair(null, "Pack 路径不合法：$path")
            }
            val bytes = entries[path] ?: return Pair(null, "zip 缺 Pack 文件：$path")
            if (sha256(bytes) != want) return Pair(null, "Pack 摘要不符：$path")
            val target = File(filesDir, path)
            if (target.exists()) continue
            AtomicFiles.writeBytes(target, bytes)
            packFilesRestored++
        }
        return Pair(PortableImportResult(imported, skipped, overwritten, packFilesRestored), null)
    }

    private fun readZip(zip: File): Map<String, ByteArray> {
        val out = linkedMapOf<String, ByteArray>()
        ZipInputStream(zip.inputStream().buffered()).use { stream ->
            var entry = stream.nextEntry
            while (entry != null) {
                if (!entry.isDirectory) out[entry.name] = stream.readBytes()
                stream.closeEntry()
                entry = stream.nextEntry
            }
        }
        return out
    }

    private suspend fun call(op: String, payload: JsonObject): JsonObject {
        val response = bridge.call(op, payload)
        val error = response.error
        if (!response.ok || error != null) {
            throw IllegalStateException("${error?.code ?: "NF-E-002"}: ${error?.message ?: "核心调用失败"}")
        }
        return response.resultObject() ?: error("核心响应缺 result object")
    }

    companion object {
        fun sha256(bytes: ByteArray): String =
            MessageDigest.getInstance("SHA-256").digest(bytes).joinToString("") { "%02x".format(it) }

        fun hex(bytes: ByteArray): String = bytes.joinToString("") { "%02x".format(it) }

        /** 测试/调试用：写一个含 portable.json + 项目文件的 zip。 */
        fun writeZip(target: File, files: Map<String, ByteArray>) {
            target.parentFile?.mkdirs()
            ZipOutputStream(target.outputStream().buffered()).use { zip ->
                files.forEach { (name, data) ->
                    zip.putNextEntry(java.util.zip.ZipEntry(name))
                    zip.write(data)
                    zip.closeEntry()
                }
            }
        }
    }
}
