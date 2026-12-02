package dev.ninfenz.mobile.data

import java.io.File
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put

/** Project ↔ Draft 的本地 sidecar（ADR-APP-012）；不是 nf-project 字段，可重建。 */
class DraftIndex(private val filesDir: File) {
    data class Entry(val draftId: String, val digest: String, val path: String)

    companion object {
        const val SCHEMA = "nf-draft-index/1"
    }

    fun indexFile(): File = File(filesDir, "drafts/index.json")

    fun load(): Map<String, Entry> {
        val f = indexFile()
        if (!f.isFile) return emptyMap()
        val root = Json.parseToJsonElement(f.readText(Charsets.UTF_8)).jsonObject
        require(root["schema"]?.jsonPrimitive?.contentOrNull == SCHEMA) { "未知 draft index schema" }
        val projects = root["projects"]?.jsonObject ?: return emptyMap()
        return projects.mapValues { (_, v) ->
            val o = v.jsonObject
            Entry(
                draftId = o["draft_id"]?.jsonPrimitive?.contentOrNull.orEmpty(),
                digest = o["digest"]?.jsonPrimitive?.contentOrNull.orEmpty(),
                path = o["path"]?.jsonPrimitive?.contentOrNull.orEmpty()
            )
        }
    }

    fun put(projectId: String, entry: Entry) {
        val next = load().toMutableMap()
        next[projectId] = entry
        write(next)
    }

    fun remove(projectId: String): Boolean {
        val next = load().toMutableMap()
        val existed = next.remove(projectId) != null
        if (existed) write(next)
        return existed
    }

    /** 扫描 drafts/<id>/draft.json 的 project_id/digest；索引丢失可重建。 */
    fun rebuild(): Map<String, Entry> {
        val drafts = File(filesDir, "drafts")
        val next = mutableMapOf<String, Entry>()
        drafts.listFiles { f -> f.isDirectory }?.sortedBy { it.name }?.forEach { dir ->
            val draft = File(dir, "draft.json")
            if (!draft.isFile) return@forEach
            val o = runCatching { Json.parseToJsonElement(draft.readText(Charsets.UTF_8)).jsonObject }.getOrNull() ?: return@forEach
            if (o["schema"]?.jsonPrimitive?.contentOrNull != "nf-draft/1") return@forEach
            val projectId = o["project_id"]?.jsonPrimitive?.contentOrNull ?: return@forEach
            val draftId = o["id"]?.jsonPrimitive?.contentOrNull ?: return@forEach
            next[projectId] = Entry(
                draftId = draftId,
                digest = o["digest"]?.jsonPrimitive?.contentOrNull.orEmpty(),
                path = draft.relativeTo(filesDir).path.replace('\\', '/')
            )
        }
        write(next)
        return next
    }

    private fun write(projects: Map<String, Entry>) {
        val obj = buildJsonObject {
            put("schema", SCHEMA)
            put("projects", buildJsonObject {
                projects.toSortedMap().forEach { (pid, e) ->
                    put(pid, buildJsonObject {
                        put("draft_id", e.draftId)
                        put("digest", e.digest)
                        put("path", e.path)
                    })
                }
            })
        }
        AtomicFiles.writeText(indexFile(), obj.toString())
    }
}
