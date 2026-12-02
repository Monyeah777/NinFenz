package dev.ninfenz.mobile.data

import dev.ninfenz.mobile.core.Core
import dev.ninfenz.mobile.core.CoreBridge
import dev.ninfenz.mobile.core.CoreResponse
import java.io.File
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put

/** 草稿落盘 + core 调用（正文投影；结构仍由 spec 承载，ADR-APP-012）。 */
class DraftStore(
    private val filesDir: File,
    private val bridge: CoreBridge = Core.bridge
) {
    fun draftFile(draftId: String): File = File(File(filesDir, "drafts"), draftId).resolve("draft.json")

    fun load(draftId: String): JsonObject? {
        val f = draftFile(draftId)
        if (!f.isFile) return null
        return runCatching { Json.parseToJsonElement(f.readText(Charsets.UTF_8)).jsonObject }.getOrNull()
    }

    fun save(draft: JsonObject): File {
        val id = draft["id"]?.jsonPrimitive?.contentOrNull ?: error("草稿缺 id")
        val file = draftFile(id)
        AtomicFiles.writeText(file, draft.toString())
        val projectId = draft["project_id"]?.jsonPrimitive?.contentOrNull
        if (!projectId.isNullOrBlank()) {
            DraftIndex(filesDir).put(
                projectId,
                DraftIndex.Entry(
                    draftId = id,
                    digest = draft["digest"]?.jsonPrimitive?.contentOrNull.orEmpty(),
                    path = file.relativeTo(filesDir).path.replace('\\', '/')
                )
            )
        }
        return file
    }

    suspend fun create(title: String, text: String, projectId: String? = null): JsonObject {
        val payload = buildJsonObject {
            put("title", title)
            put("text", text)
            if (projectId != null) put("project_id", projectId)
        }
        val result = call("draft-create", payload)
        save(result)
        return result
    }

    suspend fun blockOp(
        draft: JsonObject,
        op: String,
        block: JsonObject? = null,
        blockId: String? = null,
        index: Int? = null
    ): JsonObject {
        val payload = buildJsonObject {
            put("draft", draft)
            put("op", op)
            if (block != null) put("block", block)
            if (blockId != null) put("block_id", blockId)
            if (index != null) put("index", index)
        }
        val result = call("draft-block-op", payload)
        save(result)
        return result
    }

    suspend fun assemble(draft: JsonObject): JsonObject =
        call("quick-assemble", buildJsonObject { put("draft", draft) })

    private fun call(op: String, payload: JsonObject): JsonObject {
        val response: CoreResponse = kotlinx.coroutines.runBlocking { bridge.call(op, payload) }
        val error = response.error
        if (!response.ok || error != null) {
            throw IllegalStateException("${error?.code ?: "NF-E-002"}: ${error?.message ?: "核心调用失败"}")
        }
        return response.resultObject() ?: error("核心响应缺 result object")
    }
}
