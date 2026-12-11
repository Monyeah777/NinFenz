package dev.ninfenz.mobile.data

import java.io.File
import java.security.MessageDigest
import kotlinx.serialization.json.buildJsonArray
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put

/**
 * 批量导出的清单（`nf-batch-manifest/1`）。
 *
 * 为什么需要：核心 `export` 每次只写它自己那一个文件 + 一份 `manifest.json`；「导出全部」把多个格式
 * 导出到同一目录时，后一次会**覆盖**前一次的 manifest——结果目录里有 8 个文件，清单里只有最后 1 个。
 * 交付件的可复验性不能这么做，所以这里为整批产物单独出一份清单（文件名 + 字节数 + sha256）。
 */
object BatchManifest {
    const val SCHEMA = "nf-batch-manifest/1"

    fun toJson(files: List<File>): String = buildJsonObject {
        put("schema", SCHEMA)
        put("count", files.size)
        put("files", buildJsonArray {
            files.sortedBy { it.name }.forEach { f ->
                add(buildJsonObject {
                    put("name", f.name)
                    put("bytes", f.length())
                    put("sha256", sha256(f))
                })
            }
        })
    }.toString()

    fun write(dir: File, files: List<File>): File {
        val target = File(dir, "batch-manifest.json")
        target.writeText(toJson(files) + "\n", Charsets.UTF_8)
        return target
    }

    fun sha256(file: File): String {
        val digest = MessageDigest.getInstance("SHA-256")
        file.inputStream().use { input ->
            val buf = ByteArray(64 * 1024)
            while (true) {
                val n = input.read(buf)
                if (n < 0) break
                digest.update(buf, 0, n)
            }
        }
        return digest.digest().joinToString("") { "%02x".format(it) }
    }
}
