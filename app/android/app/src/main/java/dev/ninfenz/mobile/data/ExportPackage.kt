package dev.ninfenz.mobile.data

import java.io.File
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put

/**
 * B10 交付包信息：命名 / 作者 / 描述 / 封面。
 *
 * 命名通过覆盖草稿 title 传给 core（core 用 title 生成文件名）；封面从素材库复制到包目录，
 * 元数据写成 `package.json` 边车文件（不改 core manifest 契约）。全部可选，空包不写任何东西。
 */
data class ExportPackage(
    val name: String = "",
    val author: String = "",
    val description: String = "",
    val coverAssetId: String? = null
) {
    val isEmpty: Boolean
        get() = name.isBlank() && author.isBlank() && description.isBlank() && coverAssetId == null
}

object ExportPackageWriter {
    const val SIDECAR = "package.json"
    const val SCHEMA = "nf-export-package/1"

    /** 用包名覆盖草稿 title（只影响本次导出的文件名，不落盘改草稿）。 */
    fun applyTitle(draft: JsonObject, pkg: ExportPackage): JsonObject {
        val name = pkg.name.trim()
        if (name.isEmpty()) return draft
        return JsonObject(draft.toMutableMap().apply { this["title"] = JsonPrimitive(name) })
    }

    /** 写边车与封面；返回写出的文件（空包返回 null）。封面素材缺失时只写元数据。 */
    fun write(filesDir: File, outDir: File, pkg: ExportPackage, preset: String): File? {
        if (pkg.isEmpty) return null
        var coverName: String? = null
        pkg.coverAssetId?.let { id ->
            val store = AssetStore(filesDir)
            val asset = store.get(id)
            val bytes = store.bytes(id)
            if (asset != null && bytes != null) {
                val ext = asset.name.substringAfterLast('.', "png").lowercase()
                    .takeIf { it in setOf("png", "jpg", "jpeg", "webp", "gif") } ?: "png"
                coverName = "cover.$ext"
                outDir.mkdirs()
                File(outDir, coverName!!).writeBytes(bytes)
            }
        }
        val sidecar = buildJsonObject {
            put("schema", SCHEMA)
            put("name", pkg.name.trim())
            put("author", pkg.author.trim())
            put("description", pkg.description.trim())
            put("preset", preset)
            coverName?.let { put("cover", it) }
        }
        outDir.mkdirs()
        val file = File(outDir, SIDECAR)
        AtomicFiles.writeText(file, sidecar.toString())
        return file
    }
}
