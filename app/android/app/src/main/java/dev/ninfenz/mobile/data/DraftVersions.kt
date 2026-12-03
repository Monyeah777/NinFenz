package dev.ninfenz.mobile.data

import java.io.File
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.contentOrNull

/** A9 一个草稿版本快照（文件即真源；最多保留 20 个）。 */
data class DraftVersion(
    val id: String,
    val digest: String,
    val blocks: Int,
    val label: String
)

/** 版本目录：`files/drafts/<draft>/versions/v_001.json`，原子写，滚动保留 20 个。 */
class DraftVersionStore(private val filesDir: File) {
    companion object {
        const val LIMIT = 20
    }

    fun dir(draftId: String): File = File(File(File(filesDir, "drafts"), draftId), "versions")

    fun list(draftId: String): List<DraftVersion> {
        val files = dir(draftId).listFiles { f -> f.isFile && f.name.endsWith(".json") }
            ?: return emptyList()
        return files.sortedBy { it.name }.mapNotNull { f ->
            runCatching {
                val draft = Json.parseToJsonElement(f.readText(Charsets.UTF_8)).jsonObject
                DraftVersion(
                    id = f.nameWithoutExtension,
                    digest = draft.textOrNull("digest").orEmpty(),
                    blocks = (draft["blocks"] as? JsonArray)?.size ?: 0,
                    label = f.nameWithoutExtension
                )
            }.getOrNull()
        }
    }

    fun load(draftId: String, versionId: String): JsonObject? {
        val f = File(dir(draftId), "$versionId.json")
        if (!f.isFile) return null
        return runCatching {
            Json.parseToJsonElement(f.readText(Charsets.UTF_8)).jsonObject
        }.getOrNull()
    }

    /** 保存当前草稿快照；编号连续递增，超过 20 个删最旧。 */
    fun save(draft: JsonObject): DraftVersion {
        val draftId = draft.textOrNull("id") ?: error("草稿缺 id")
        val d = dir(draftId)
        d.mkdirs()
        val next = ((list(draftId).lastOrNull()?.id?.removePrefix("v_")?.toIntOrNull() ?: 0) + 1)
        val id = "v_%03d".format(next)
        AtomicFiles.writeText(File(d, "$id.json"), draft.toString())
        val all = list(draftId)
        if (all.size > LIMIT) {
            all.take(all.size - LIMIT).forEach { old ->
                File(d, "${old.id}.json").delete()
            }
        }
        return DraftVersion(
            id = id,
            digest = draft.textOrNull("digest").orEmpty(),
            blocks = (draft["blocks"] as? JsonArray)?.size ?: 0,
            label = id
        )
    }
}

/** 两版块级差异（消费 core draft-diff）。 */
data class DraftDiff(
    val changes: List<DiffChange>
) {
    val added get() = changes.count { it.op == "added" }
    val removed get() = changes.count { it.op == "removed" }
    val changed get() = changes.count { it.op == "changed" }
    val moved get() = changes.count { it.op == "moved" }
    val empty get() = changes.isEmpty()
}

data class DiffChange(val op: String, val blockId: String, val before: String?, val after: String?)

object DraftDiffParser {
    fun parse(diff: JsonObject): DraftDiff {
        val arr = diff["changes"] as? JsonArray ?: return DraftDiff(emptyList())
        val changes = arr.mapNotNull { element ->
            val obj = element as? JsonObject ?: return@mapNotNull null
            val op = obj["op"]?.jsonPrimitive?.contentOrNull ?: return@mapNotNull null
            DiffChange(
                op = op,
                blockId = obj["block_id"]?.jsonPrimitive?.contentOrNull.orEmpty(),
                before = (obj["before"] as? JsonObject)?.textOrNull("text"),
                after = (obj["after"] as? JsonObject)?.textOrNull("text")
            )
        }
        return DraftDiff(changes)
    }
}
