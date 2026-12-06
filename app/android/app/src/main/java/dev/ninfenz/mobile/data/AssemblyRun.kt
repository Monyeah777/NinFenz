package dev.ninfenz.mobile.data

import dev.ninfenz.mobile.core.Core
import dev.ninfenz.mobile.core.CoreBridge
import dev.ninfenz.mobile.core.CoreResponse
import java.io.File
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put

/**
 * B1 V2 / B3 V1：把 core 的 run-dir 执行器（assemble-run / assemble-resume）接进 App。
 *
 * - 装配：`assemble-run` 写检查点目录（run.json/plan.json/Sxx/artifact.json），产物是输入的确定性函数；
 * - 增量：计划变更后 `assemble-resume` 返回 NF-ASM-011 与 stale 列表（首个变化 step 及其下游），
 *   只有显式 `recompute=true` 才重算——App 不自动替用户确认。
 * 检查点目录在 App 私有 filesDir 下，按对象 id 隔离。
 */
class AssemblyRun(
    private val filesDir: File,
    private val objectId: String,
    private val bridge: CoreBridge = Core.bridge,
) {
    data class Outcome(
        val ok: Boolean,
        val message: String?,
        val stale: List<String>,
        val done: Int,
        val total: Int,
    )

    fun runDir(): File {
        val safe = objectId.replace(Regex("[^A-Za-z0-9._-]"), "_").ifBlank { "run" }
        return File(File(filesDir, "assembly-runs"), safe)
    }

    suspend fun run(plan: JsonObject): Outcome {
        val response = bridge.call(
            "assemble-run",
            buildJsonObject {
                put("plan", plan)
                put("mode", "all")
                put("run_dir", runDir().absolutePath)
            }
        )
        if (!response.ok) return failure(response)
        val inspected = inspect()
        return Outcome(true, null, emptyList(), inspected.first, inspected.second)
    }

    /** 计划可能变化后的增量续跑；NF-ASM-011 时带 stale 列表（不自动重算）。 */
    suspend fun resume(plan: JsonObject, recompute: Boolean): Outcome {
        val response = bridge.call(
            "assemble-resume",
            buildJsonObject {
                put("run_dir", runDir().absolutePath)
                put("plan", plan)
                if (recompute) put("recompute", true)
            }
        )
        if (!response.ok) {
            val stale = if (response.error?.code == "NF-ASM-011") {
                parseStale(response.error?.message.orEmpty())
            } else {
                emptyList()
            }
            return Outcome(false, response.error?.message, stale, 0, 0)
        }
        val inspected = inspect()
        return Outcome(true, null, emptyList(), inspected.first, inspected.second)
    }

    suspend fun inspect(): Pair<Int, Int> {
        val response = bridge.call(
            "assemble-inspect",
            buildJsonObject { put("run_dir", runDir().absolutePath) }
        )
        val obj: JsonObject = response.resultObject() ?: return 0 to 0
        val done = (obj["steps_done"] as? kotlinx.serialization.json.JsonPrimitive)?.content?.toIntOrNull() ?: 0
        val total = (obj["steps_total"] as? kotlinx.serialization.json.JsonPrimitive)?.content?.toIntOrNull() ?: 0
        return done to total
    }

    private fun failure(response: CoreResponse): Outcome =
        Outcome(false, response.error?.message ?: "装配执行失败", emptyList(), 0, 0)

    /** 从核心错误文案里取 stale 列表；取不到就返回空（不猜）。 */
    fun parseStale(message: String): List<String> {
        val marker = "stale）："
        val index = message.indexOf(marker)
        if (index < 0) return emptyList()
        return message.substring(index + marker.length)
            .substringBefore("；")
            .substringBefore(";")
            .split(',')
            .map { it.trim() }
            .filter { it.isNotEmpty() }
    }
}
