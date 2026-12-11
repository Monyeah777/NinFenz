package dev.ninfenz.mobile.data

import java.io.File
import kotlinx.serialization.json.JsonObject

/**
 * v2 §2.1 Verifier：执行后的后置条件检查（不做黑箱“跑完就算成功”）。
 *
 * 只查可判定的东西：产物文件存在、写步骤真的改了草稿、草稿仍满足 schema 基本字段。
 * 失败返回可读问题列表，由 runner 记 trace error 并把任务判失败。
 */
object AgentVerifier {

    fun verifyArtifacts(artifacts: List<String>, exists: (String) -> Boolean): List<String> {
        val issues = mutableListOf<String>()
        for (artifact in artifacts) {
            if (!artifact.startsWith("file:")) continue
            val path = artifact.removePrefix("file:")
            if (path.isBlank() || !exists(path)) issues += "产物不存在：$path"
        }
        return issues
    }

    fun verifyDrafts(before: Map<String, JsonObject>, after: Map<String, JsonObject>): List<String> {
        val issues = mutableListOf<String>()
        for ((id, old) in before) {
            val now = after[id]
            if (now == null) {
                issues += "草稿丢失：$id"
                continue
            }
            if (now["schema"]?.toString()?.trim('"') != "nf-draft/1") {
                issues += "草稿 schema 异常：$id"
            }
            if (now["digest"]?.toString()?.trim('"').isNullOrBlank()) {
                issues += "草稿 digest 缺失：$id"
            }
            if (now["blocks"].toString() == old["blocks"].toString() && now["title"] == old["title"]) {
                // 写步骤声称成功但内容没变：不一定是错（幂等），但必须让用户看见。
                issues += "写步骤后草稿未变化：$id"
            }
        }
        return issues
    }

    fun fileExists(path: String): Boolean = File(path).isFile
}
