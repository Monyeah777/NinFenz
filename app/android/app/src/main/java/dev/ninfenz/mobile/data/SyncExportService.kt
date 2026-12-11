package dev.ninfenz.mobile.data

import dev.ninfenz.mobile.core.Core
import dev.ninfenz.mobile.core.CoreBridge
import dev.ninfenz.mobile.core.CoreResponse
import java.io.File
import java.security.MessageDigest
import java.time.Instant
import java.util.zip.ZipEntry
import java.util.zip.ZipOutputStream
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put

data class SyncExportResult(
    val file: File,
    val bundleId: String,
    val objects: Int,
)

/**
 * Android 同步包导出（v1 显式包）。
 *
 * 收集当前项目 + drafts + assets，调用 core sync-export，写 zip：sync.json / objects/<digest> / manifest.json。
 * 导入/冲突写回仍由桌面/CLI 承担；本端先保证“能产出标准同步包”。
 */
class SyncExportService(
    private val filesDir: File,
    private val bridge: CoreBridge = Core.bridge,
) {
    suspend fun export(projectFile: File, outDir: File): Pair<SyncExportResult?, String?> {
        if (!projectFile.isFile) return null to "项目文件不存在"
        val project = runCatching { Json.parseToJsonElement(projectFile.readText(Charsets.UTF_8)).jsonObject }.getOrNull()
            ?: return null to "项目 JSON 解析失败"
        val projectId = project["id"]?.jsonPrimitive?.content ?: return null to "项目缺 id"
        val objects = mutableListOf<JsonObject>()
        val sources = LinkedHashMap<String, ByteArray>()

        val projectCanonical = canonical(project) ?: return null to "项目 canonical 失败"
        sources["project:$projectId"] = projectCanonical.second
        objects += buildJsonObject {
            put("kind", "project")
            put("id", projectId)
            put("digest", projectCanonical.first)
        }

        val draftsDir = File(filesDir, "drafts")
        if (draftsDir.isDirectory) {
            draftsDir.walkTopDown().filter { it.isFile && it.name == "draft.json" }.forEach { file ->
                val draft = runCatching { Json.parseToJsonElement(file.readText(Charsets.UTF_8)).jsonObject }.getOrNull()
                    ?: return@forEach
                val id = draft["id"]?.jsonPrimitive?.content ?: file.parentFile?.name ?: return@forEach
                val canonical = canonical(draft) ?: return@forEach
                sources["draft:$id"] = canonical.second
                objects += buildJsonObject {
                    put("kind", "draft")
                    put("id", id)
                    put("digest", canonical.first)
                }
            }
        }

        val assetsDir = File(filesDir, "assets")
        if (assetsDir.isDirectory) {
            assetsDir.walkTopDown().filter { it.isFile }.forEach { file ->
                val bytes = file.readBytes()
                val digest = sha256(bytes)
                val id = "a_$digest"
                sources["asset:$id"] = bytes
                objects += buildJsonObject {
                    put("kind", "asset")
                    put("id", id)
                    put("digest", digest)
                }
            }
        }

        val request = buildJsonObject {
            put("project_id", projectId)
            put("device_id", "dev_android")
            put("created_at", Instant.now().toString())
            put("objects", JsonArray(objects))
        }
        val response = bridge.call("sync-export", request)
        if (!response.ok) return null to (response.error?.message ?: "sync-export 失败")
        val bundle = response.resultObject() ?: return null to "sync-export 无结果"
        val bundleId = bundle["bundle_id"]?.jsonPrimitive?.content ?: return null to "bundle 缺 id"
        outDir.mkdirs()
        val target = File(outDir, "nf-sync-" + bundleId + ".zip")
        val entries = mutableListOf<Triple<String, ByteArray, String>>()
        for (row in (bundle["objects"] as? JsonArray) ?: emptyList()) {
            val obj = row as? JsonObject ?: continue
            val kind = obj["kind"]?.jsonPrimitive?.content ?: continue
            val id = obj["id"]?.jsonPrimitive?.content ?: continue
            val digest = obj["digest"]?.jsonPrimitive?.content ?: continue
            val bytes = sources["$kind:$id"] ?: continue
            entries += Triple("objects/$digest", bytes, sha256(bytes))
        }
        val syncBytes = bundle.toString().toByteArray(Charsets.UTF_8)
        entries += Triple("sync.json", syncBytes, sha256(syncBytes))
        val manifest = buildJsonObject {
            put("schema", "nf-sync-manifest/1")
            put("files", JsonArray(entries.map { (path, bytes, digest) ->
                buildJsonObject {
                    put("path", path)
                    put("size", bytes.size)
                    put("sha256", digest)
                }
            }))
        }
        entries += Triple("manifest.json", manifest.toString().toByteArray(Charsets.UTF_8), "")
        SyncBaseStore(filesDir).save(objects.map { obj ->
            val kind = obj["kind"]?.jsonPrimitive?.content ?: ""
            val id = obj["id"]?.jsonPrimitive?.content ?: ""
            val digest = obj["digest"]?.jsonPrimitive?.content ?: ""
            buildJsonObject {
                put("kind", kind)
                put("id", id)
                put("digest", digest)
                if (kind != "asset") {
                    val text = sources["$kind:$id"]?.toString(Charsets.UTF_8)
                    if (text != null) put("payload", Json.parseToJsonElement(text).jsonObject)
                }
            }
        })
        ZipOutputStream(target.outputStream()).use { out ->
            entries.forEach { (path, bytes, _) ->
                out.putNextEntry(ZipEntry(path).apply { time = 0L })
                out.write(bytes)
                out.closeEntry()
            }
        }
        return SyncExportResult(target, bundleId, objects.size) to null
    }

    private suspend fun canonical(doc: JsonObject): Pair<String, ByteArray>? {
        val response = bridge.call("canonical", buildJsonObject { put("value", doc) })
        if (!response.ok) return null
        val result = response.resultObject() ?: return null
        val digest = result["digest"]?.jsonPrimitive?.content ?: return null
        val canonical = result["canonical"]?.jsonPrimitive?.content ?: doc.toString()
        return digest to canonical.toByteArray(Charsets.UTF_8)
    }

    private fun sha256(bytes: ByteArray): String =
        MessageDigest.getInstance("SHA-256").digest(bytes).joinToString("") { "%02x".format(it.toInt() and 0xff) }
}
