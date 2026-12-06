package dev.ninfenz.mobile.data

import java.io.File
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put

/**
 * C9 V2：本地优先合并（CRDT 预留）的「同步基线」。
 *
 * 记录每个项目**上次与外部包同步时**的内容摘要。导入时用三值比较
 * （本地 / 基线 / 远端）判断「谁改过」，从而做到：
 * 只远端改 → 自动应用；只本地改 → 保留本地；两边都改 → 显式冲突，不静默覆盖。
 *
 * 不做向量时钟/字段级 CRDT：基线 + 冲突决议是这一版的边界（字段级合并留待格式升级）。
 */
class PortableBaseIndex(private val filesDir: File) {

    companion object {
        const val SCHEMA = "nf-portable-base/1"
    }

    private fun file(): File = File(filesDir, "portable-base.json")

    fun load(): Map<String, String> {
        val f = file()
        if (!f.isFile) return emptyMap()
        return runCatching {
            val root = Json.parseToJsonElement(f.readText(Charsets.UTF_8)).jsonObject
            if (root["schema"]?.jsonPrimitive?.contentOrNull != SCHEMA) return emptyMap()
            (root["bases"] as? JsonObject)?.mapNotNull { (key, value) ->
                val digest = (value as? kotlinx.serialization.json.JsonPrimitive)?.contentOrNull
                if (digest.isNullOrBlank()) null else key to digest
            }?.toMap() ?: emptyMap()
        }.getOrDefault(emptyMap())
    }

    fun digestOf(projectId: String): String? = load()[projectId]

    fun set(projectId: String, digest: String) {
        if (projectId.isBlank() || digest.isBlank()) return
        save(load() + (projectId to digest))
    }

    fun remove(projectId: String) {
        val current = load()
        if (projectId !in current) return
        save(current - projectId)
    }

    fun clear() {
        val f = file()
        if (f.isFile) f.delete()
    }

    private fun save(bases: Map<String, String>) {
        val root = buildJsonObject {
            put("schema", SCHEMA)
            put("bases", JsonObject(bases.toSortedMap().mapValues { (_, v) ->
                kotlinx.serialization.json.JsonPrimitive(v)
            }))
        }
        AtomicFiles.writeText(file(), root.toString())
    }
}

/** 一个项目在导入时的合并动作。 */
enum class PortableMergeAction {
    /** 内容已一致，无事可做。 */
    SAME,

    /** 只有远端改过（本地 == 基线）→ 应用远端。 */
    APPLY_REMOTE,

    /** 只有本地改过（远端 == 基线）→ 保留本地。 */
    KEEP_LOCAL,

    /** 本地文件不存在 → 直接导入。 */
    NEW,

    /** 两边都改过（或没有基线）→ 必须显式选择。 */
    CONFLICT,
}

/**
 * 三值合并判定（纯函数、确定性）：
 * - 本地缺失 → NEW；
 * - 本地 == 远端 → SAME；
 * - 有基线：本地 == 基线 → APPLY_REMOTE；远端 == 基线 → KEEP_LOCAL；否则 CONFLICT；
 * - 无基线：两边不同 → CONFLICT（不猜谁更新）。
 */
object PortableMerge {
    fun decide(local: String?, base: String?, remote: String): PortableMergeAction = when {
        local == null -> PortableMergeAction.NEW
        local == remote -> PortableMergeAction.SAME
        base != null && local == base -> PortableMergeAction.APPLY_REMOTE
        base != null && remote == base -> PortableMergeAction.KEEP_LOCAL
        else -> PortableMergeAction.CONFLICT
    }
}
