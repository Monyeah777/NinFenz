package dev.ninfenz.mobile.model

import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonArray
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put

/**
 * 块级编辑的请求构造（`nf-edit/1` 的三步：import → append → replay）。
 *
 * 抽纯函数的原因与 `PlanEdit` 一样：字段名写错核只会回 `NF-E-003`，UI 上只看到"调用失败"，
 * 排查成本比写这层高得多。
 */
object EditPlan {

    /** `sdir-import`：把当前 Markdown 变成 SDIR（块级编辑的工作对象）。 */
    fun importRequest(
        markdown: String,
        sourceName: String,
        sha256: String,
        createdAt: String
    ): JsonObject = buildJsonObject {
        put("markdown", markdown)
        // created_at 必填且要求确定性：由调用方给固定值（App 用项目创建时间），这里不取当前时间。
        put("created_at", createdAt)
        put("source", buildJsonObject {
            put("kind", "file")
            put("name", sourceName)
            put("mime", "text/markdown")
            put("bytes_sha", sha256)
        })
    }

    /** 一条 `nf-edit/1`：target.doc 必须等于 basis.digest（核心会校验这条）。 */
    fun editEntry(
        seq: Int,
        prev: String,
        docDigest: String,
        blockId: String,
        text: String,
        actorKind: String = "human",
        actorId: String = "device-owner",
        session: String = "app-local"
    ): JsonObject = buildJsonObject {
        put("schema", "nf-edit/1")
        put("op_id", "edit-" + (seq + 1).toString().padStart(4, '0'))
        put("seq", seq)
        put("prev", prev)
        put("actor", buildJsonObject {
            put("kind", actorKind)
            put("id", actorId)
            put("session", session)
        })
        put("target", buildJsonObject {
            put("doc", docDigest)
            put("block", blockId)
            put("layer", "block")
        })
        put("basis", buildJsonObject {
            put("digest", docDigest)
            put("ops", buildJsonArray { })
        })
        put("patch", buildJsonObject {
            put("kind", "replace")
            put("value", buildJsonObject { put("text", text) })
        })
        put("approval", buildJsonObject {
            put("required", false)
            put("by", null)
            put("at", null)
        })
    }

    fun appendRequest(log: List<JsonObject>, entry: JsonObject): JsonObject = buildJsonObject {
        put("log", JsonArray(log))
        put("edit", entry)
    }

    fun replayRequest(doc: JsonObject, log: List<JsonObject>): JsonObject = buildJsonObject {
        put("doc", doc)
        put("log", JsonArray(log))
    }

    /** `build-run`：把重放后的 SDIR 渲染回 Markdown（输出路径固定，便于读回）。 */
    fun buildRunRequest(sdir: JsonObject, outDir: String): JsonObject = buildJsonObject {
        put("sdir", sdir)
        put("out_dir", outDir)
        put("outputs", buildJsonArray {
            add(buildJsonObject { put("path", "result.md"); put("format", "md") })
        })
    }

    /** 从 `edit-append` 的结果里取 op_digest（下一条的 prev 就用它）。 */
    fun opDigest(appendResult: JsonObject?): String {
        val d = appendResult?.get("op_digest") as? JsonPrimitive ?: return ""
        return if (d.isString) d.content else ""
    }

    /** 从 `edit-append` 的结果里取整条日志（调用方必须用新的这份，不能自己 push）。 */
    fun logFrom(appendResult: JsonObject?): List<JsonObject> {
        val arr = appendResult?.get("log") as? JsonArray ?: return emptyList()
        return arr.mapNotNull { it as? JsonObject }
    }
}
