package dev.ninfenz.studio.production

import dev.ninfenz.studio.core.CoreResponse
import java.io.File
import java.util.zip.ZipEntry
import java.util.zip.ZipOutputStream
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put

/** 导出 IADE 本地库备份（SQLite + CAS 文本对象）；不含签名私钥。 */
class IadeBackupService(private val home: File) {
    private val json = Json { prettyPrint = true }

    fun export(target: File): CoreResponse {
        val root = File(home, "iade")
        if (!root.isDirectory) return CoreResponse.failure("NF-E-004", "IADE 库不存在", "先导入资料", 2)
        val db = File(root, "index.sqlite")
        if (!db.isFile) return CoreResponse.failure("NF-E-004", "index.sqlite 不存在", "先导入资料", 2)
        target.parentFile?.mkdirs()
        return runCatching {
            ZipOutputStream(target.outputStream().buffered()).use { zip ->
                zip.putNextEntry(ZipEntry("nf-iade-backup/1.json"))
                zip.write(json.encodeToString(kotlinx.serialization.json.JsonObject.serializer(), buildJsonObject {
                    put("schema", "nf-iade-backup/1")
                    put("created_at", java.time.Instant.now().toString())
                    put("note", "SQLite + CAS text objects; no private keys")
                }).toByteArray(Charsets.UTF_8))
                zip.closeEntry()
                zip.putNextEntry(ZipEntry("index.sqlite"))
                db.inputStream().use { it.copyTo(zip) }
                zip.closeEntry()
                val objects = File(root, "objects").listFiles()?.filter { it.isFile } ?: emptyList()
                for (obj in objects) {
                    zip.putNextEntry(ZipEntry("objects/" + obj.name))
                    obj.inputStream().use { it.copyTo(zip) }
                    zip.closeEntry()
                }
            }
            CoreResponse.ok(buildJsonObject { put("path", target.absolutePath) })
        }.getOrElse { e -> CoreResponse.failure("NF-E-004", "备份失败：" + (e.message ?: "unknown"), "检查路径/权限", 2) }
    }
}
