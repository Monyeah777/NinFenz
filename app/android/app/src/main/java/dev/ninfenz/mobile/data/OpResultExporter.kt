package dev.ninfenz.mobile.data

import java.io.File

/**
 * F11 Pro 审计/op 结果导出（v3 §12.3-2「可导出」）：把 Op Explorer 的执行结果原样落成 JSON，
 * 便于把审计/校验结论带出 App。
 *
 * 只写 `exports/audit/`；op 名做形状校验；内容必须是 JSON 对象或数组；文件名带时间戳，原子写。
 */
object OpResultExporter {
    private val OP_NAME = Regex("^[a-z][a-z0-9-]{1,63}$")

    fun export(filesDir: File, op: String, resultJson: String?, now: Long): File? {
        if (!OP_NAME.matches(op)) return null
        val text = resultJson?.takeIf { it.isNotBlank() } ?: return null
        val element = runCatching { kotlinx.serialization.json.Json.parseToJsonElement(text) }.getOrNull() ?: return null
        if (element !is kotlinx.serialization.json.JsonObject && element !is kotlinx.serialization.json.JsonArray) {
            return null
        }
        val dir = File(File(filesDir, "exports"), "audit").apply { mkdirs() }
        val target = File(dir, op + "-" + now + ".json")
        AtomicFiles.writeText(target, element.toString())
        return target
    }
}
