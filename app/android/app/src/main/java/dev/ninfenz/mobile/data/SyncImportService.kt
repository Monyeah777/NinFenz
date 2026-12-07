package dev.ninfenz.mobile.data

import dev.ninfenz.mobile.core.Core
import dev.ninfenz.mobile.core.CoreBridge
import dev.ninfenz.mobile.core.CoreResponse
import java.io.File
import java.security.MessageDigest
import java.util.zip.ZipFile
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put

data class SyncConflictItem(
    val kind: String,
    val id: String,
    val blocks: List<dev.ninfenz.shared.sync.ConflictBlock> = emptyList(),
)

data class SyncImportResult(
    val imported: Int,
    val conflicts: Int,
    val bundleId: String?,
    val conflictItems: List<SyncConflictItem> = emptyList(),
)

/**
 * Android 同步包导入（v1 显式 zip）。
 *
 * 只做“无冲突导入”：bundle remote + 本地 local → core sync-merge；ok 才写回 projects/drafts/assets。
 * 有冲突时不覆盖，返回冲突数；冲突选择 UI 仍待接。
 */
class SyncImportService(
    private val filesDir: File,
    private val bridge: CoreBridge = Core.bridge,
) {
    suspend fun import(
        zip: File,
        resolution: String? = null,
        choices: Map<String, String> = emptyMap()
    ): Pair<SyncImportResult?, String?> {
        if (!zip.isFile) return null to "同步包不存在"
        val bundle: JsonObject
        val objects: List<JsonObject>
        val sources = mutableMapOf<String, ByteArray>()
        try {
            ZipFile(zip).use { zf ->
                val entry = zf.getEntry("sync.json") ?: return null to "同步包缺 sync.json"
                bundle = Json.parseToJsonElement(zf.getInputStream(entry).readBytes().toString(Charsets.UTF_8)).jsonObject
                objects = (bundle["objects"] as? JsonArray)?.mapNotNull { it as? JsonObject } ?: emptyList()
                for (obj in objects) {
                    val kind = obj["kind"]?.jsonPrimitive?.content ?: continue
                    val id = obj["id"]?.jsonPrimitive?.content ?: continue
                    val digest = obj["digest"]?.jsonPrimitive?.content ?: continue
                    val objEntry = zf.getEntry("objects/$digest") ?: return null to "同步包缺对象 $id"
                    val bytes = zf.getInputStream(objEntry).readBytes()
                    if (sha256(bytes) != digest) return null to "同步包对象摘要不符 $id"
                    sources["$kind:$id"] = bytes
                }
            }
        } catch (e: Exception) {
            return null to "同步包读取失败：" + (e.message ?: "unknown")
        }
        val projectId = bundle["project_id"]?.jsonPrimitive?.content ?: return null to "bundle 缺 project_id"
        val remote = mutableListOf<JsonObject>()
        for (obj in objects) {
            val kind = obj["kind"]?.jsonPrimitive?.content ?: continue
            val id = obj["id"]?.jsonPrimitive?.content ?: continue
            val digest = obj["digest"]?.jsonPrimitive?.content ?: continue
            val payload = if (kind == "asset") null else runCatching {
                Json.parseToJsonElement(sources["$kind:$id"]!!.toString(Charsets.UTF_8)).jsonObject
            }.getOrNull()
            remote += buildJsonObject {
                put("kind", kind)
                put("id", id)
                put("digest", digest)
                if (payload != null) put("payload", payload)
            }
        }
        val local = localObjects()
        val base = SyncBaseStore(filesDir).load()
        val response = bridge.call("sync-merge", buildJsonObject {
            put("project_id", projectId)
            put("base", JsonArray(base))
            put("local", JsonArray(local.first))
            put("remote", JsonArray(remote))
        })
        if (!response.ok) return null to (response.error?.message ?: "sync-merge 失败")
        var effective = response.resultObject() ?: return null to "sync-merge 无结果"
        val conflictArray = (effective["conflicts"] as? JsonArray) ?: JsonArray(emptyList())
        val conflictItems = conflictArray.mapNotNull { row ->
            val obj = row as? JsonObject ?: return@mapNotNull null
            val kind = obj["object_kind"]?.jsonPrimitive?.content ?: return@mapNotNull null
            val id = obj["object_id"]?.jsonPrimitive?.content ?: return@mapNotNull null
            val blocks = (obj["blocks"] as? JsonArray)?.mapNotNull { b ->
                val block = b as? JsonObject ?: return@mapNotNull null
                dev.ninfenz.shared.sync.ConflictBlock(
                    blockId = block["block_id"]?.jsonPrimitive?.content ?: "",
                    local = block["local"]?.jsonPrimitive?.content ?: "",
                    remote = block["remote"]?.jsonPrimitive?.content ?: "",
                    base = block["base"]?.jsonPrimitive?.content ?: "",
                )
            } ?: emptyList()
            SyncConflictItem(kind, id, blocks)
        }
        val bundleId = bundle["bundle_id"]?.jsonPrimitive?.content
        if (effective["ok"]?.jsonPrimitive?.content != "true" || conflictItems.isNotEmpty()) {
            val selected = conflictItems.map { item ->
                Triple(item.kind, item.id, choices["${item.kind}:${item.id}"] ?: resolution)
            }
            if (selected.any { it.third !in setOf("local", "remote") } || selected.isEmpty()) {
                return SyncImportResult(0, conflictItems.size, bundleId, conflictItems) to null
            }
            val resolutions = selected.map { (kind, id, choice) ->
                buildJsonObject {
                    put("object_kind", kind)
                    put("object_id", id)
                    put("resolution", if (choice == "local") "keep_local" else "keep_remote")
                }
            }
            val applied = bridge.call("sync-apply", buildJsonObject {
                put("project_id", projectId)
                put("base", JsonArray(emptyList()))
                put("local", JsonArray(local.first))
                put("remote", JsonArray(remote))
                put("resolutions", JsonArray(resolutions))
            })
            if (!applied.ok) return null to (applied.error?.message ?: "sync-apply 失败")
            effective = applied.resultObject() ?: return null to "sync-apply 无结果"
            if (effective["ok"]?.jsonPrimitive?.content != "true") {
                return SyncImportResult(0, conflictItems.size, bundleId, conflictItems) to null
            }
        }
        val mergedObjects = (effective["objects"] as? JsonArray)?.mapNotNull { it as? JsonObject } ?: emptyList()
        SyncBaseStore(filesDir).save(mergedObjects)
        var imported = 0
        for (row in mergedObjects) {
            val obj = row as? JsonObject ?: continue
            val kind = obj["kind"]?.jsonPrimitive?.content ?: continue
            val id = obj["id"]?.jsonPrimitive?.content ?: continue
            when (kind) {
                "project" -> {
                    val payload = obj["payload"] as? JsonObject ?: continue
                    File(filesDir, "projects").mkdirs()
                    File(filesDir, "projects/$id.nfproject.json").writeText(payload.toString(), Charsets.UTF_8)
                    imported++
                }
                "draft" -> {
                    val payload = obj["payload"] as? JsonObject ?: continue
                    File(filesDir, "drafts/$id").mkdirs()
                    File(filesDir, "drafts/$id/draft.json").writeText(payload.toString(), Charsets.UTF_8)
                    imported++
                }
                "asset" -> {
                    val bytes = sources["asset:$id"] ?: continue
                    File(filesDir, "assets").mkdirs()
                    File(filesDir, "assets/$id").writeBytes(bytes)
                    imported++
                }
            }
        }
        return SyncImportResult(imported, 0, bundleId) to null
    }

    /** 手工合并：改本地草稿指定块的 text，去掉 stale digest；随后用 local 选择写回。 */
    fun editLocalDraftBlock(draftId: String, blockId: String, text: String): Pair<Boolean, String?> {
        val candidates = listOf(
            File(filesDir, "drafts/$draftId/draft.json"),
            File(filesDir, "drafts/$draftId.json")
        )
        val file = candidates.firstOrNull { it.isFile } ?: return false to "本地草稿不存在：$draftId"
        val doc = runCatching {
            Json.parseToJsonElement(file.readText(Charsets.UTF_8)).jsonObject
        }.getOrNull() ?: return false to "草稿解析失败"
        val blocks = (doc["blocks"] as? JsonArray)?.toMutableList() ?: return false to "草稿缺 blocks"
        val index = blocks.indexOfFirst { b ->
            (b as? JsonObject)?.get("id")?.jsonPrimitive?.content == blockId
        }
        if (index < 0) return false to "草稿块不存在：$blockId"
        val block = blocks[index] as JsonObject
        blocks[index] = buildJsonObject {
            for ((k, v) in block) put(k, v)
            put("text", text)
        }
        val updated = buildJsonObject {
            for ((k, v) in doc) if (k != "digest") put(k, v)
            put("blocks", JsonArray(blocks))
        }
        return try {
            file.writeText(updated.toString(), Charsets.UTF_8)
            true to null
        } catch (e: Exception) {
            false to ("写草稿失败：" + (e.message ?: "unknown"))
        }
    }

    private suspend fun localObjects(): Pair<List<JsonObject>, Map<String, ByteArray>> {
        val objects = mutableListOf<JsonObject>()
        val sources = mutableMapOf<String, ByteArray>()
        val projects = File(filesDir, "projects")
        if (projects.isDirectory) {
            projects.listFiles { f -> f.isFile && f.name.endsWith(".nfproject.json") }?.forEach { file ->
                val doc = runCatching { Json.parseToJsonElement(file.readText(Charsets.UTF_8)).jsonObject }.getOrNull()
                    ?: return@forEach
                val id = doc["id"]?.jsonPrimitive?.content ?: return@forEach
                val canonical = canonical(doc) ?: return@forEach
                sources["project:$id"] = canonical.second
                objects += buildJsonObject {
                    put("kind", "project")
                    put("id", id)
                    put("digest", canonical.first)
                    put("payload", doc)
                }
            }
        }
        val drafts = File(filesDir, "drafts")
        if (drafts.isDirectory) {
            drafts.walkTopDown().filter { it.isFile && it.name == "draft.json" }.forEach { file ->
                val doc = runCatching { Json.parseToJsonElement(file.readText(Charsets.UTF_8)).jsonObject }.getOrNull()
                    ?: return@forEach
                val id = doc["id"]?.jsonPrimitive?.content ?: return@forEach
                val canonical = canonical(doc) ?: return@forEach
                sources["draft:$id"] = canonical.second
                objects += buildJsonObject {
                    put("kind", "draft")
                    put("id", id)
                    put("digest", canonical.first)
                    put("payload", doc)
                }
            }
        }
        val assets = File(filesDir, "assets")
        if (assets.isDirectory) {
            assets.walkTopDown().filter { it.isFile }.forEach { file ->
                val bytes = file.readBytes()
                val digest = sha256(bytes)
                sources["asset:a_$digest"] = bytes
                objects += buildJsonObject {
                    put("kind", "asset")
                    put("id", "a_$digest")
                    put("digest", digest)
                }
            }
        }
        return objects to sources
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
