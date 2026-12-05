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

    /** 命名版本：drafts/<draft>/version-labels.json，{versionId: label}；文件即真源。 */
    private fun labelsFile(draftId: String): File =
        File(File(File(filesDir, "drafts"), draftId), "version-labels.json")

    fun labels(draftId: String): Map<String, String> {
        val f = labelsFile(draftId)
        if (!f.isFile) return emptyMap()
        return runCatching {
            Json.parseToJsonElement(f.readText(Charsets.UTF_8)).jsonObject.mapValues { it.value.jsonPrimitive.content }
        }.getOrElse { emptyMap() }
    }

    /** 命名/改名；空标签等于恢复成默认 id 名。 */
    fun rename(draftId: String, versionId: String, label: String): Map<String, String> {
        val current = labels(draftId).toMutableMap()
        val clean = label.trim()
        if (clean.isEmpty()) current.remove(versionId) else current[versionId] = clean.take(40)
        AtomicFiles.writeText(
            labelsFile(draftId),
            JsonObject(current.entries.sortedBy { it.key }.associate { it.key to kotlinx.serialization.json.JsonPrimitive(it.value) }).toString()
        )
        return current.toMap()
    }

    fun list(draftId: String): List<DraftVersion> {
        val files = dir(draftId).listFiles { f -> f.isFile && f.name.endsWith(".json") }
            ?: return emptyList()
        val named = labels(draftId)
        return files.sortedBy { it.name }.mapNotNull { f ->
            runCatching {
                val draft = Json.parseToJsonElement(f.readText(Charsets.UTF_8)).jsonObject
                DraftVersion(
                    id = f.nameWithoutExtension,
                    digest = draft.textOrNull("digest").orEmpty(),
                    blocks = (draft["blocks"] as? JsonArray)?.size ?: 0,
                    label = named[f.nameWithoutExtension] ?: f.nameWithoutExtension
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
    /** A9：按变更类型过滤（null=全部）；未知 op 返回空，不猜。 */
    fun filtered(op: String?): List<DiffChange> =
        if (op == null) changes else changes.filter { it.op == op }

    val added get() = changes.count { it.op == "added" }
    val removed get() = changes.count { it.op == "removed" }
    val changed get() = changes.count { it.op == "changed" }
    val moved get() = changes.count { it.op == "moved" }
    val empty get() = changes.isEmpty()
}

data class DiffChange(val op: String, val blockId: String, val before: String?, val after: String?)

/** 三路合并的一处冲突（core draft-merge 的 conflicts[]）。 */
data class MergeConflict(
    val blockId: String,
    val kind: String,
    val ours: String?,
    val theirs: String?,
    val base: String?,
    /** 逐条改选需要的原始块（UI 展示用 text，落稿用整块）。 */
    val oursBlock: JsonObject? = null,
    val theirsBlock: JsonObject? = null
)

/** 合并结果（core nf-draft-merge/1）：合并稿是**新草稿**，不覆盖当前。 */
data class MergeResult(
    val draftId: String,
    val draft: JsonObject,
    val conflicts: List<MergeConflict>,
    val blocks: Int,
    val adoptedFromTheirs: Int,
    val keptFromOurs: Int
) {
    companion object {
        private fun blockText(element: kotlinx.serialization.json.JsonElement?): String? =
            (element as? JsonObject)?.textOrNull("text")

        fun parse(result: JsonObject): MergeResult {
            val draft = result["draft"] as? JsonObject ?: error("合并结果缺 draft")
            val stats = result["stats"] as? JsonObject
            val conflicts = (result["conflicts"] as? JsonArray).orEmpty().mapNotNull { element ->
                val obj = element as? JsonObject ?: return@mapNotNull null
                MergeConflict(
                    blockId = obj.textOrNull("block_id").orEmpty(),
                    kind = obj.textOrNull("kind").orEmpty(),
                    ours = blockText(obj["ours"]),
                    theirs = blockText(obj["theirs"]),
                    base = blockText(obj["base"]),
                    oursBlock = obj["ours"] as? JsonObject,
                    theirsBlock = obj["theirs"] as? JsonObject
                )
            }
            fun stat(key: String): Int =
                (stats?.get(key) as? kotlinx.serialization.json.JsonPrimitive)?.content?.toIntOrNull() ?: 0
            return MergeResult(
                draftId = draft.textOrNull("id").orEmpty(),
                draft = draft,
                conflicts = conflicts,
                blocks = stat("blocks"),
                adoptedFromTheirs = stat("adopted_from_theirs"),
                keptFromOurs = stat("kept_from_ours")
            )
        }
    }
}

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
