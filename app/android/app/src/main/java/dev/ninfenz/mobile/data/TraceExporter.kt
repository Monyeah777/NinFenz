package dev.ninfenz.mobile.data

import java.io.File

/**
 * F11 Pro 轨迹导出（v3 §12.3-2/4）：把本地任务 trace 原样导出为 JSON，供外部排查/归档。
 *
 * 只写 `exports/agent-traces/`；planId 做形状校验，不跟随任意路径；内容必须能解析为 JSON 对象。
 */
object TraceExporter {
    private val PLAN_ID = Regex("^[A-Za-z0-9_-]{1,64}$")

    fun export(filesDir: File, planId: String, traceJson: String?): File? {
        if (!PLAN_ID.matches(planId)) return null
        val text = traceJson?.takeIf { it.isNotBlank() } ?: return null
        val obj = runCatching {
            kotlinx.serialization.json.Json.parseToJsonElement(text) as? kotlinx.serialization.json.JsonObject
        }.getOrNull() ?: return null
        val dir = File(File(filesDir, "exports"), "agent-traces").apply { mkdirs() }
        val target = File(dir, planId + ".json")
        AtomicFiles.writeText(target, obj.toString())
        return target
    }
}
