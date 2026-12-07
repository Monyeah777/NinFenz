package dev.ninfenz.studio.production

import dev.ninfenz.studio.core.Core
import dev.ninfenz.studio.core.CoreBridge
import dev.ninfenz.studio.core.CoreResponse
import dev.ninfenz.studio.core.J
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import java.io.File
import java.nio.file.Files
import java.nio.file.StandardCopyOption
import java.security.MessageDigest
import java.time.Instant
import java.util.zip.ZipEntry
import java.util.zip.ZipInputStream
import java.util.zip.ZipOutputStream

/**
 * 桌面同步 v1：项目目录 → nf-sync-bundle 目录；以及只读校验。
 *
 * 收集 project、drafts 下的 JSON、assets 下的文件；不自动合并/写回（P4 下一批）。
 */
data class ConflictView(
    val kind: String,
    val id: String,
    val blocks: List<dev.ninfenz.shared.sync.ConflictBlock>,
)

class SyncService(private val bridge: CoreBridge = Core.bridge) {

    suspend fun export(projectDir: File, outDir: File, zip: Boolean = false): CoreResponse {
        if (!projectDir.isDirectory) {
            return CoreResponse.failure("NF-E-004", "项目目录不存在：" + projectDir.absolutePath, "选择项目目录", 2)
        }
        if (outDir.exists()) {
            return CoreResponse.failure("NF-E-003", "输出已存在：" + outDir.absolutePath, "换一个新路径", 2)
        }
        val projectFile = projectDir.listFiles { f -> f.isFile && f.name.endsWith(".nfproject.json") }?.firstOrNull()
            ?: return CoreResponse.failure("NF-E-004", "项目目录缺 *.nfproject.json", "选择含项目文件的目录", 2)
        val project = try {
            J.parseObject(projectFile.readText(Charsets.UTF_8), "nf-project")
        } catch (e: Exception) {
            return CoreResponse.failure("NF-E-002", "项目 JSON 解析失败：" + (e.message ?: "unknown"), "按 schema 修正", 1)
        }
        val projectId = J.optString(project, "id")
            ?: return CoreResponse.failure("NF-E-002", "项目缺 id", "按 schema 修正", 1)

        val sources = LinkedHashMap<String, ByteArray>()
        val objects = mutableListOf<JsonObject>()
        val projectCanonical = bridge.call("canonical", buildJsonObject { put("value", project) })
        if (!projectCanonical.ok) return projectCanonical
        val projectDigest = projectCanonical.resultObject()?.let { J.optString(it, "digest") }
            ?: return CoreResponse.failure("NF-E-002", "canonical 未返回 digest", "检查核心版本", 4)
        val projectCanonicalText = projectCanonical.resultObject()?.let { J.optString(it, "canonical") } ?: project.toString()
        sources["project:$projectId"] = projectCanonicalText.toByteArray(Charsets.UTF_8)
        objects += buildJsonObject {
            put("kind", "project")
            put("id", projectId)
            put("digest", projectDigest)
        }

        val draftsDir = File(projectDir, "drafts")
        if (draftsDir.isDirectory) {
            draftsDir.walkTopDown().filter { it.isFile && it.extension == "json" }.forEach { file ->
                val draft = runCatching { J.parseObject(file.readText(Charsets.UTF_8), "nf-draft") }.getOrNull() ?: return@forEach
                val id = J.optString(draft, "id") ?: file.nameWithoutExtension
                val canonical = bridge.call("canonical", buildJsonObject { put("value", draft) })
                if (!canonical.ok) return@forEach
                val digest = canonical.resultObject()?.let { J.optString(it, "digest") } ?: return@forEach
                val text = canonical.resultObject()?.let { J.optString(it, "canonical") } ?: draft.toString()
                sources["draft:$id"] = text.toByteArray(Charsets.UTF_8)
                objects += buildJsonObject {
                    put("kind", "draft")
                    put("id", id)
                    put("digest", digest)
                }
            }
        }

        val assetsDir = File(projectDir, "assets")
        if (assetsDir.isDirectory) {
            assetsDir.walkTopDown().filter { it.isFile }.forEach { file ->
                val bytes = file.readBytes()
                val digest = sha256(bytes)
                val id = "a_" + digest
                sources["asset:$id"] = bytes
                objects += buildJsonObject {
                    put("kind", "asset")
                    put("id", id)
                    put("digest", digest)
                }
            }
        }

        val state = loadState(projectDir)
        val baseObjects = loadBase(projectDir)
        val currentKeys = objects.map { (J.optString(it, "kind") ?: "") + ":" + (J.optString(it, "id") ?: "") }.toSet()
        val tombstones = baseObjects.mapNotNull { row ->
            val obj = row as? JsonObject ?: return@mapNotNull null
            val kind = J.optString(obj, "kind") ?: return@mapNotNull null
            val id = J.optString(obj, "id") ?: return@mapNotNull null
            if ("$kind:$id" in currentKeys) return@mapNotNull null
            buildJsonObject {
                put("kind", kind)
                put("id", id)
                put("deleted_at", Instant.now().toString())
            }
        }
        val request = buildJsonObject {
            put("project_id", projectId)
            put("device_id", deviceId())
            put("created_at", Instant.now().toString())
            if (state != null) put("state", state)
            put("objects", JsonArray(objects))
            put("tombstones", JsonArray(tombstones))
        }
        val exported = bridge.call("sync-export", request)
        if (!exported.ok) return exported
        val bundle = exported.resultObject()
            ?: return CoreResponse.failure("NF-E-002", "sync-export 未返回 bundle", "检查核心版本", 4)
        return try {
            if (zip) {
                val parent = Files.createTempDirectory(outDir.absoluteFile.parentFile.toPath(), ".nf-sync-zip-").toFile()
                val bundleRoot = File(parent, "bundle")
                try {
                    writeBundle(bundleRoot, bundle, sources)
                    writeZip(bundleRoot, outDir)
                } finally {
                    parent.deleteRecursively()
                }
            } else {
                writeBundle(outDir, bundle, sources)
            }
            writeState(projectDir, projectId, objects, projectDigest)
            writeBase(projectDir, objects, sources)
            CoreResponse.ok(buildJsonObject {
                put("bundle", bundle)
                put("path", outDir.absolutePath)
                put("objects", (bundle["objects"] as? JsonArray)?.size ?: 0)
                put("tombstones", (bundle["tombstones"] as? JsonArray)?.size ?: 0)
            })
        } catch (e: Exception) {
            CoreResponse.failure("NF-E-004", "写同步包失败：" + (e.message ?: "unknown"), "检查目录权限", 2)
        }
    }

    /** 手工合并：把本地草稿的指定块改成用户编辑后的文本，去掉 stale digest；随后走 local resolution。 */
    fun editLocalDraftBlock(targetDir: File, draftId: String, blockId: String, text: String): CoreResponse {
        val candidates = listOf(
            File(targetDir, "drafts/$draftId.json"),
            File(targetDir, "drafts/$draftId/draft.json")
        )
        val file = candidates.firstOrNull { it.isFile }
            ?: return CoreResponse.failure("NF-E-004", "本地草稿不存在：$draftId", "先导入同步包", 2)
        val doc = runCatching { J.parseObject(file.readText(Charsets.UTF_8), "nf-draft") }.getOrNull()
            ?: return CoreResponse.failure("NF-E-002", "草稿解析失败", "检查草稿 JSON", 1)
        val blocks = (doc["blocks"] as? kotlinx.serialization.json.JsonArray)?.toMutableList()
            ?: return CoreResponse.failure("NF-E-002", "草稿缺 blocks", "检查草稿 JSON", 1)
        val index = blocks.indexOfFirst { (it as? kotlinx.serialization.json.JsonObject)?.let { b -> J.optString(b, "id") } == blockId }
        if (index < 0) return CoreResponse.failure("NF-E-003", "草稿块不存在：$blockId", "刷新后重试", 2)
        val block = blocks[index] as kotlinx.serialization.json.JsonObject
        blocks[index] = kotlinx.serialization.json.JsonObject(block + mapOf("text" to kotlinx.serialization.json.JsonPrimitive(text)))
        val updated = kotlinx.serialization.json.JsonObject(doc.toMutableMap().apply {
            put("blocks", kotlinx.serialization.json.JsonArray(blocks))
            remove("digest")
        })
        return try {
            file.writeText(updated.toString(), Charsets.UTF_8)
            CoreResponse.ok(buildJsonObject { put("path", file.absolutePath) })
        } catch (e: Exception) {
            CoreResponse.failure("NF-E-004", "写草稿失败：" + (e.message ?: "unknown"), "检查权限", 2)
        }
    }

    fun inspect(bundleDir: File): CoreResponse {
        if (bundleDir.isFile && bundleDir.name.endsWith(".zip")) {
            val tmp = extractZip(bundleDir)
                ?: return CoreResponse.failure("NF-E-002", "同步包 zip 解压失败", "检查 zip 完整性", 2)
            return try {
                inspect(tmp)
            } finally {
                tmp.deleteRecursively()
            }
        }
        val sync = File(bundleDir, "sync.json")
        val manifestFile = File(bundleDir, "manifest.json")
        if (!sync.isFile || !manifestFile.isFile) {
            return CoreResponse.failure("NF-E-002", "同步包缺 sync.json/manifest.json", "重新导出", 2)
        }
        val bundle = runCatching { J.parseObject(sync.readText(Charsets.UTF_8), "nf-sync-bundle") }.getOrNull()
            ?: return CoreResponse.failure("NF-E-002", "sync.json 解析失败", "重新导出", 2)
        val manifest = runCatching { J.parseObject(manifestFile.readText(Charsets.UTF_8), "nf-sync-manifest") }.getOrNull()
            ?: return CoreResponse.failure("NF-E-002", "manifest.json 解析失败", "重新导出", 2)
        for (row in J.optArray(bundle, "objects")) {
            val obj = row as? JsonObject ?: continue
            val digest = J.optString(obj, "digest") ?: continue
            val target = File(bundleDir, "objects/$digest")
            if (!target.isFile || sha256(target.readBytes()) != digest) {
                return CoreResponse.failure("NF-E-002", "同步包对象摘要不符：$digest", "重新导出", 2)
            }
        }
        for (row in J.optArray(manifest, "files")) {
            val obj = row as? JsonObject ?: continue
            val rel = J.optString(obj, "path") ?: continue
            val target = File(bundleDir, rel)
            if (!target.isFile) return CoreResponse.failure("NF-E-002", "同步包缺文件：$rel", "重新导出", 2)
            val expected = J.optString(obj, "sha256")
            if (expected != null && sha256(target.readBytes()) != expected) {
                return CoreResponse.failure("NF-E-002", "同步包文件摘要不符：$rel", "重新导出", 2)
            }
        }
        return CoreResponse.ok(buildJsonObject {
            put("bundle", bundle)
            put("objects", (bundle["objects"] as? JsonArray)?.size ?: 0)
            put("tombstones", (bundle["tombstones"] as? JsonArray)?.size ?: 0)
        })
    }

    /**
     * 导入/合并：bundle 作为 remote，目标目录作为 local；无冲突才写回。
     * 冲突时返回核心 sync-merge 结果（ok=false），不落盘。
     */
    suspend fun importBundle(
        bundleDir: File,
        targetDir: File,
        resolution: String? = null,
        choices: Map<String, String> = emptyMap(),
        deletePolicy: String? = null,
        deleteChoices: Map<String, String> = emptyMap()
    ): CoreResponse {
        if (bundleDir.isFile && bundleDir.name.endsWith(".zip")) {
            val tmp = extractZip(bundleDir)
                ?: return CoreResponse.failure("NF-E-002", "同步包 zip 解压失败", "检查 zip 完整性", 2)
            return try {
                importBundle(tmp, targetDir, resolution, choices, deletePolicy, deleteChoices)
            } finally {
                tmp.deleteRecursively()
            }
        }
        val sync = File(bundleDir, "sync.json")
        if (!sync.isFile) return CoreResponse.failure("NF-E-002", "同步包缺 sync.json", "重新导出", 2)
        val bundle = runCatching { J.parseObject(sync.readText(Charsets.UTF_8), "nf-sync-bundle") }.getOrNull()
            ?: return CoreResponse.failure("NF-E-002", "sync.json 解析失败", "重新导出", 2)
        val projectId = J.optString(bundle, "project_id")
            ?: return CoreResponse.failure("NF-E-002", "bundle 缺 project_id", "重新导出", 2)
        val remoteSources = mutableMapOf<String, ByteArray>()
        val remoteObjects = mutableListOf<JsonObject>()
        for (row in J.optArray(bundle, "objects")) {
            val obj = row as? JsonObject ?: continue
            val kind = J.optString(obj, "kind") ?: continue
            val id = J.optString(obj, "id") ?: continue
            val digest = J.optString(obj, "digest") ?: continue
            val bytes = File(bundleDir, "objects/$digest").takeIf { it.isFile }?.readBytes()
                ?: return CoreResponse.failure("NF-E-002", "同步包缺对象：$id", "重新导出", 2)
            if (sha256(bytes) != digest) return CoreResponse.failure("NF-E-002", "同步包对象摘要不符：$id", "重新导出", 2)
            remoteSources["$kind:$id"] = bytes
            val payload = if (kind == "asset") null else runCatching {
                J.parseObject(bytes.toString(Charsets.UTF_8), kind)
            }.getOrNull()
            remoteObjects += buildJsonObject {
                put("kind", kind)
                put("id", id)
                put("digest", digest)
                if (payload != null) put("payload", payload)
            }
        }
        var tombstones = J.optArray(bundle, "tombstones").mapNotNull { row ->
            val obj = row as? JsonObject ?: return@mapNotNull null
            val kind = J.optString(obj, "kind") ?: return@mapNotNull null
            val id = J.optString(obj, "id") ?: return@mapNotNull null
            kind to id
        }.toSet()
        val local = localObjects(targetDir)
        val base = loadBase(targetDir)
        // 删除 vs 编辑：本地对象相对 base 有变更时，不自动执行墓碑删除。
        val localMap = local.first.associateBy { (J.optString(it, "kind") ?: "") + ":" + (J.optString(it, "id") ?: "") }
        val baseMap = base.associateBy { (J.optString(it as JsonObject, "kind") ?: "") + ":" + (J.optString(it as JsonObject, "id") ?: "") }
        val unsafeDeletes = tombstones.filter { (kind, id) ->
            val key = "$kind:$id"
            val localObj = localMap[key]
            if (localObj == null) return@filter false
            val baseObj = baseMap[key]
            val localDigest = J.optString(localObj, "digest")
            val baseDigest = baseObj?.let { J.optString(it as JsonObject, "digest") }
            localDigest != baseDigest
        }
        if (unsafeDeletes.isNotEmpty()) {
            val decisions = unsafeDeletes.associateWith { (kind, id) ->
                deleteChoices["$kind:$id"] ?: deletePolicy
            }
            if (decisions.values.any { it == null }) {
                return CoreResponse.ok(buildJsonObject {
                    put("schema", "nf-sync-delete-conflicts/1")
                    put("ok", false)
                    put("project_id", projectId)
                    put("delete_conflicts", JsonArray(unsafeDeletes.map { (kind, id) ->
                        buildJsonObject {
                            put("kind", kind)
                            put("id", id)
                        }
                    }))
                })
            }
            val keep = decisions.filterValues { it == "keep" }.keys
            tombstones = tombstones - keep
        }
        // 增量 bundle 只含变更对象；远端缺失的对象按 base 原样补齐，避免被当成“删除”。
        val remoteMap = remoteObjects.associateBy { (J.optString(it, "kind") ?: "") + ":" + (J.optString(it, "id") ?: "") }
        val remoteComplete = remoteObjects + base.filter { row ->
            val key = (J.optString(row as JsonObject, "kind") ?: "") + ":" + (J.optString(row as JsonObject, "id") ?: "")
            key !in remoteMap
        }
        val merged = bridge.call("sync-merge", buildJsonObject {
            put("project_id", projectId)
            put("base", JsonArray(base))
            put("local", JsonArray(local.first))
            put("remote", JsonArray(remoteComplete))
        })
        if (!merged.ok) return merged
        val result = merged.resultObject()
            ?: return CoreResponse.failure("NF-E-002", "sync-merge 未返回对象", "检查核心版本", 4)
        var effective = result
        if (J.optBool(result, "ok") != true) {
            val conflicts = J.optArray(result, "conflicts").mapNotNull { row ->
                val conflict = row as? JsonObject ?: return@mapNotNull null
                val kind = J.optString(conflict, "object_kind") ?: return@mapNotNull null
                val id = J.optString(conflict, "object_id") ?: return@mapNotNull null
                Triple(kind, id, conflict)
            }
            val selected = conflicts.map { (kind, id, _) ->
                kind to id to (choices["$kind:$id"] ?: resolution)
            }
            if (selected.any { it.second == null }) return merged
            val resolutions = selected.map { (key, choice) ->
                buildJsonObject {
                    put("object_kind", key.first)
                    put("object_id", key.second)
                    put("resolution", when (choice) {
                        "local" -> "keep_local"
                        "remote" -> "keep_remote"
                        else -> "merge"
                    })
                }
            }
            val applied = bridge.call("sync-apply", buildJsonObject {
                put("project_id", projectId)
                put("base", JsonArray(base))
                put("local", JsonArray(local.first))
                put("remote", JsonArray(remoteComplete))
                put("resolutions", JsonArray(resolutions))
            })
            if (!applied.ok) return applied
            effective = applied.resultObject()
                ?: return CoreResponse.failure("NF-E-002", "sync-apply 未返回对象", "检查核心版本", 4)
            if (J.optBool(effective, "ok") != true) return applied
        }
        val objects = J.optArray(effective, "objects").filterNot { row ->
            val obj = row as? JsonObject ?: return@filterNot false
            (J.optString(obj, "kind") ?: "") to (J.optString(obj, "id") ?: "") in tombstones
        }
        val sources = remoteSources + local.second
        return try {
            applyMerged(targetDir, objects, sources, tombstones)
            writeState(targetDir, projectId, objects, J.optArray(effective, "objects").firstOrNull { row -> (row as? JsonObject)?.let { J.optString(it, "kind") } == "project" }?.let { row -> J.optString(row as JsonObject, "digest") } ?: "")
            writeBase(targetDir, objects, sources)
            CoreResponse.ok(buildJsonObject {
                put("path", targetDir.absolutePath)
                put("objects", objects.size)
                put("merge", effective)
            })
        } catch (e: Exception) {
            CoreResponse.failure("NF-E-004", "写回失败：" + (e.message ?: "unknown"), "检查目录权限", 2)
        }
    }

    private suspend fun localObjects(root: File): Pair<List<JsonObject>, Map<String, ByteArray>> {
        val projectFile = root.listFiles { f -> f.isFile && f.name.endsWith(".nfproject.json") }?.firstOrNull()
            ?: return emptyList<JsonObject>() to emptyMap()
        val objects = mutableListOf<JsonObject>()
        val sources = mutableMapOf<String, ByteArray>()
        val project = runCatching { J.parseObject(projectFile.readText(Charsets.UTF_8), "nf-project") }.getOrNull()
            ?: return emptyList<JsonObject>() to emptyMap()
        val projectId = J.optString(project, "id") ?: return emptyList<JsonObject>() to emptyMap()
        val projectCanonical = bridge.call("canonical", buildJsonObject { put("value", project) })
        if (projectCanonical.ok) {
            val digest = projectCanonical.resultObject()?.let { J.optString(it, "digest") } ?: ""
            val text = projectCanonical.resultObject()?.let { J.optString(it, "canonical") } ?: project.toString()
            sources["project:$projectId"] = text.toByteArray(Charsets.UTF_8)
            objects += buildJsonObject {
                put("kind", "project")
                put("id", projectId)
                put("digest", digest)
                put("payload", project)
            }
        }
        val draftsDir = File(root, "drafts")
        if (draftsDir.isDirectory) {
            draftsDir.walkTopDown().filter { it.isFile && it.extension == "json" }.forEach { file ->
                val draft = runCatching { J.parseObject(file.readText(Charsets.UTF_8), "nf-draft") }.getOrNull() ?: return@forEach
                val id = J.optString(draft, "id") ?: file.nameWithoutExtension
                val canonical = bridge.call("canonical", buildJsonObject { put("value", draft) })
                if (!canonical.ok) return@forEach
                val digest = canonical.resultObject()?.let { J.optString(it, "digest") } ?: return@forEach
                val text = canonical.resultObject()?.let { J.optString(it, "canonical") } ?: draft.toString()
                sources["draft:$id"] = text.toByteArray(Charsets.UTF_8)
                objects += buildJsonObject {
                    put("kind", "draft")
                    put("id", id)
                    put("digest", digest)
                    put("payload", draft)
                }
            }
        }
        val assetsDir = File(root, "assets")
        if (assetsDir.isDirectory) {
            assetsDir.walkTopDown().filter { it.isFile }.forEach { file ->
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

    private fun applyMerged(
        root: File,
        objects: List<kotlinx.serialization.json.JsonElement>,
        sources: Map<String, ByteArray>,
        tombstones: Set<Pair<String, String>> = emptySet()
    ) {
        root.mkdirs()
        for ((kind, id) in tombstones) {
            when (kind) {
                "draft" -> File(root, "drafts/$id.json").delete()
                "asset" -> File(root, "assets/$id").delete()
                "project" -> Unit // 不删除整个项目；项目删除需显式操作
            }
        }
        for (row in objects) {
            val obj = row as? JsonObject ?: continue
            val kind = J.optString(obj, "kind") ?: continue
            val id = J.optString(obj, "id") ?: continue
            when (kind) {
                "project" -> {
                    val payload = obj["payload"] as? JsonObject ?: continue
                    val existing = root.listFiles { f -> f.isFile && f.name.endsWith(".nfproject.json") }?.firstOrNull()
                    val target = existing ?: File(root, "$id.nfproject.json")
                    target.writeText(payload.toString(), Charsets.UTF_8)
                }
                "draft" -> {
                    val payload = obj["payload"] as? JsonObject ?: continue
                    File(root, "drafts").mkdirs()
                    File(root, "drafts/$id.json").writeText(payload.toString(), Charsets.UTF_8)
                }
                "asset" -> {
                    val bytes = sources["asset:$id"] ?: continue
                    File(root, "assets").mkdirs()
                    File(root, "assets/$id").writeBytes(bytes)
                }
            }
        }
    }

    fun conflictViews(response: CoreResponse): List<ConflictView> {
        val result = response.resultObject() ?: return emptyList()
        val merge = (result["merge"] as? JsonObject) ?: result
        return (merge["conflicts"] as? JsonArray)?.mapNotNull { row ->
            val conflict = row as? JsonObject ?: return@mapNotNull null
            val kind = J.optString(conflict, "object_kind") ?: return@mapNotNull null
            val id = J.optString(conflict, "object_id") ?: return@mapNotNull null
            val blocks = J.optArray(conflict, "blocks").mapNotNull { block ->
                val b = block as? JsonObject ?: return@mapNotNull null
                val base = J.optString(b, "base") ?: ""
                val local = J.optString(b, "local") ?: ""
                val remote = J.optString(b, "remote") ?: ""
                dev.ninfenz.shared.sync.ConflictBlock(
                    blockId = J.optString(b, "block_id") ?: "",
                    local = local,
                    remote = remote,
                    base = base,
                )
            }
            ConflictView(kind, id, blocks)
        } ?: emptyList()
    }

    private fun writeBase(root: File, objects: List<kotlinx.serialization.json.JsonElement>, sources: Map<String, ByteArray>) {
        val rows = objects.mapNotNull { row ->
            val obj = row as? JsonObject ?: return@mapNotNull null
            val kind = J.optString(obj, "kind") ?: return@mapNotNull null
            val id = J.optString(obj, "id") ?: return@mapNotNull null
            val digest = J.optString(obj, "digest") ?: return@mapNotNull null
            buildJsonObject {
                put("kind", kind)
                put("id", id)
                put("digest", digest)
                if (kind != "asset") {
                    val text = sources["$kind:$id"]?.toString(Charsets.UTF_8) ?: return@buildJsonObject
                    runCatching { J.parseObject(text, kind) }.getOrNull()?.let { put("payload", it) }
                }
            }
        }
        File(root, "sync-base.json").writeText(JsonArray(rows).toString(), Charsets.UTF_8)
    }

    private fun loadBase(root: File): List<kotlinx.serialization.json.JsonElement> {
        val file = File(root, "sync-base.json")
        if (!file.isFile) return emptyList()
        val parsed = runCatching { J.parseObject("""{"base":${file.readText(Charsets.UTF_8)}}""", "nf-sync-base") }.getOrNull()
            ?: return emptyList()
        return parsed["base"] as? JsonArray ?: emptyList()
    }

    private fun loadState(root: File): JsonObject? {
        val file = File(root, "sync-state.json")
        if (!file.isFile) return null
        return runCatching { J.parseObject(file.readText(Charsets.UTF_8), "nf-sync-state") }.getOrNull()
    }

    private fun writeState(root: File, projectId: String, objects: List<kotlinx.serialization.json.JsonElement>, baseDigest: String) {
        val map = buildJsonObject {
            for (row in objects) {
                val obj = row as? JsonObject ?: continue
                val kind = J.optString(obj, "kind") ?: continue
                val id = J.optString(obj, "id") ?: continue
                val digest = J.optString(obj, "digest") ?: continue
                put("$kind:$id", buildJsonObject {
                    put("digest", digest)
                    put("version_vector", buildJsonObject { put(deviceId(), 1) })
                })
            }
        }
        val state = buildJsonObject {
            put("schema", "nf-sync-state/1")
            put("device_id", deviceId())
            put("project_id", projectId)
            put("base_digest", baseDigest)
            put("last_bundle_id", "sb_local")
            put("objects", map)
            put("tombstones", buildJsonObject {})
        }
        File(root, "sync-state.json").writeText(state.toString(), Charsets.UTF_8)
    }

    private fun writeZip(root: File, target: File) {
        if (target.exists()) throw IllegalStateException("输出已存在: " + target.absolutePath)
        target.absoluteFile.parentFile.mkdirs()
        ZipOutputStream(target.outputStream()).use { zipOut ->
            for (path in root.walkTopDown().filter { it.isFile }.sortedBy { it.path }) {
                val name = path.relativeTo(root).invariantSeparatorsPath
                zipOut.putNextEntry(ZipEntry(name).apply { time = 0L })
                path.inputStream().use { it.copyTo(zipOut) }
                zipOut.closeEntry()
            }
        }
    }

    private fun extractZip(zip: File): File? {
        val tmp = runCatching { Files.createTempDirectory("nf-sync-unzip-").toFile() }.getOrNull() ?: return null
        return try {
            ZipInputStream(zip.inputStream()).use { input ->
                while (true) {
                    val entry = input.nextEntry ?: break
                    if (entry.isDirectory) continue
                    val target = File(tmp, entry.name)
                    if (!target.canonicalPath.startsWith(tmp.canonicalPath + File.separator)) {
                        throw IllegalStateException("zip 路径越界: " + entry.name)
                    }
                    target.parentFile?.mkdirs()
                    target.outputStream().use { input.copyTo(it) }
                }
            }
            tmp
        } catch (e: Exception) {
            tmp.deleteRecursively()
            null
        }
    }

    private fun writeBundle(outDir: File, bundle: JsonObject, sources: Map<String, ByteArray>) {
        val tmp = Files.createTempDirectory(outDir.absoluteFile.parentFile.toPath(), ".nf-sync-").toFile()
        try {
            val objectsDir = File(tmp, "objects")
            objectsDir.mkdirs()
            val files = mutableListOf<JsonObject>()
            for (row in (bundle["objects"] as? JsonArray) ?: emptyList()) {
                val obj = row as? JsonObject ?: continue
                val key = (J.optString(obj, "kind") ?: "") + ":" + (J.optString(obj, "id") ?: "")
                val bytes = sources[key] ?: continue
                val digest = J.optString(obj, "digest") ?: continue
                val target = File(objectsDir, digest)
                target.writeBytes(bytes)
                files += buildJsonObject {
                    put("path", "objects/$digest")
                    put("size", bytes.size)
                    put("sha256", sha256(bytes))
                }
            }
            val syncBytes = bundle.toString().toByteArray(Charsets.UTF_8)
            File(tmp, "sync.json").writeBytes(syncBytes)
            files += buildJsonObject {
                put("path", "sync.json")
                put("size", syncBytes.size)
                put("sha256", sha256(syncBytes))
            }
            val manifest = buildJsonObject {
                put("schema", "nf-sync-manifest/1")
                put("files", JsonArray(files.sortedBy { J.optString(it, "path") ?: "" }))
            }
            File(tmp, "manifest.json").writeText(manifest.toString(), Charsets.UTF_8)
            outDir.absoluteFile.parentFile.mkdirs()
            try {
                Files.move(tmp.toPath(), outDir.toPath(), StandardCopyOption.ATOMIC_MOVE)
            } catch (e: Exception) {
                Files.move(tmp.toPath(), outDir.toPath())
            }
        } finally {
            if (tmp.exists()) tmp.deleteRecursively()
        }
    }

    private fun deviceId(): String {
        val host = runCatching { java.net.InetAddress.getLocalHost().hostName }.getOrDefault("desktop")
        return "dev_" + sha256(host.toByteArray()).take(12)
    }

    private fun sha256(bytes: ByteArray): String {
        val md = MessageDigest.getInstance("SHA-256")
        return md.digest(bytes).joinToString("") { "%02x".format(it.toInt() and 0xff) }
    }
}
