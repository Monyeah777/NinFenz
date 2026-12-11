package dev.ninfenz.studio.production

import dev.ninfenz.studio.core.CoreResponse
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import kotlinx.serialization.json.putJsonArray

/**
 * 本地预检（CCOS 形式约束的本地前置版）：
 * 非空、许可、数字块是否有标注、块是否被选中。
 *
 * 不做事实真伪判断，也不调用模型/Z3。
 */
class IadeCheckService(private val iade: IadeService) {
    fun check(document: IadeDocument, selected: List<IadeBlock>): CoreResponse {
        val issues = mutableListOf<Pair<String, String>>()
        if (selected.isEmpty()) issues += "IADE-BLK-001" to "没有选中的块"
        val source = iade.source(document.id)
        if (source?.licenseStatus != "cleared") {
            issues += "IADE-LIC-001" to "来源许可未 cleared（当前 " + (source?.licenseStatus ?: "unknown") + "），不可发布"
        }
        val annotated = iade.annotations(document.id).map { it.blockId }.toSet()
        val numeric = selected.filter { block -> block.text.any(Char::isDigit) }
        val missing = numeric.filter { it.id !in annotated }
        if (missing.isNotEmpty()) {
            issues += "IADE-EVD-001" to ("含数字/年份但未标注的块：" + missing.take(4).joinToString(", ") { it.id })
        }
        return CoreResponse.ok(buildJsonObject {
            put("schema", "nf-iade-check/1")
            put("ready", issues.isEmpty())
            put("checked", selected.size)
            putJsonArray("issues") {
                for ((code, message) in issues) add(buildJsonObject {
                    put("code", code)
                    put("message", message)
                })
            }
        })
    }
}
