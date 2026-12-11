package dev.ninfenz.studio.production

import dev.ninfenz.studio.core.CoreResponse
import java.io.File
import java.nio.file.Files
import java.sql.DriverManager
import java.nio.file.StandardCopyOption
import java.time.Instant
import java.util.zip.ZipEntry
import java.util.zip.ZipFile
import java.util.zip.ZipOutputStream
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put

/** 导出 IADE 本地库备份（SQLite + CAS 文本对象）；不含签名私钥。 */
class IadeBackupService(private val home: File) {
    private val json = Json { prettyPrint = true }

    fun restore(archive: File, targetRoot: File = File(home, "iade"), closeCurrent: (() -> Unit)? = null): CoreResponse {
        if (!archive.isFile) return CoreResponse.failure("NF-E-004", "备份不存在：" + archive.absolutePath, "重新选择", 2)
        val staging = File(home, ".iade-restore-" + System.currentTimeMillis())
        var previous: File? = null
        return runCatching {
            if (staging.exists()) staging.deleteRecursively()
            staging.mkdirs()
            ZipFile(archive).use { zip ->
                val manifest = zip.getEntry("nf-iade-backup/1.json")
                    ?: return CoreResponse.failure("NF-E-003", "备份缺 manifest", "选择 IADE 备份 zip", 2)
                val schema = zip.getInputStream(manifest).bufferedReader(Charsets.UTF_8).use { it.readText() }
                if (!schema.contains("nf-iade-backup/1")) {
                    return CoreResponse.failure("NF-E-003", "备份 schema 不对", "需要 nf-iade-backup/1", 2)
                }
                for (entry in zip.entries()) {
                    val name = entry.name.replace('\\', '/')
                    if (entry.isDirectory || name == "nf-iade-backup/1.json") continue
                    if (name == "index.sqlite" || name.startsWith("objects/")) {
                        val out = File(staging, name)
                        if (!out.canonicalPath.startsWith(staging.canonicalPath + File.separator)) {
                            return CoreResponse.failure("NF-E-003", "备份路径越界", "拒绝可疑备份", 2)
                        }
                        out.parentFile?.mkdirs()
                        zip.getInputStream(entry).use { input -> out.outputStream().use { input.copyTo(it) } }
                    } else {
                        return CoreResponse.failure("NF-E-003", "备份含未知文件：" + name, "只接受 index.sqlite/objects", 2)
                    }
                }
            }
            if (!File(staging, "index.sqlite").isFile) {
                return CoreResponse.failure("NF-E-003", "备份缺 index.sqlite", "选择 IADE 备份 zip", 2)
            }
            closeCurrent?.invoke()
            if (targetRoot.exists()) {
                previous = File(home, ".iade-before-restore-" + System.currentTimeMillis())
                Files.move(targetRoot.toPath(), previous!!.toPath(), StandardCopyOption.REPLACE_EXISTING)
            }
            Files.move(staging.toPath(), targetRoot.toPath(), StandardCopyOption.REPLACE_EXISTING)
            CoreResponse.ok(buildJsonObject {
                put("restored", targetRoot.absolutePath)
                put("previous", previous?.absolutePath ?: "")
            })
        }.getOrElse { e ->
            if (previous?.exists() == true && !targetRoot.exists()) {
                runCatching { Files.move(previous!!.toPath(), targetRoot.toPath(), StandardCopyOption.REPLACE_EXISTING) }
            }
            CoreResponse.failure("NF-E-004", "恢复失败：" + (e.message ?: "unknown"), "原库未动/已回滚", 2)
        }
    }

    fun export(target: File): CoreResponse {
        val root = File(home, "iade")
        if (!root.isDirectory) return CoreResponse.failure("NF-E-004", "IADE 库不存在", "先导入资料", 2)
        val db = File(root, "index.sqlite")
        if (!db.isFile) return CoreResponse.failure("NF-E-004", "index.sqlite 不存在", "先导入资料", 2)
        target.parentFile?.mkdirs()
        // WAL 模式下只复制 index.sqlite 会丢最近写入；先 checkpoint 再打包。
        runCatching {
            DriverManager.getConnection("jdbc:sqlite:" + db.absolutePath).use { con ->
                con.createStatement().use { it.execute("PRAGMA wal_checkpoint(FULL)") }
            }
        }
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
