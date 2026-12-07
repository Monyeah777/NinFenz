package dev.ninfenz.studio.production

import dev.ninfenz.studio.core.Core
import dev.ninfenz.studio.core.CoreBridge
import dev.ninfenz.studio.core.CoreResponse
import dev.ninfenz.studio.core.J
import dev.ninfenz.studio.model.Project
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import java.io.File
import java.nio.file.Files
import java.nio.file.StandardCopyOption
import java.time.Instant

/** 项目写回：前像 digest → 追加 history → project-validate → 原子写。 */
class ProjectEditor(private val bridge: CoreBridge = Core.bridge) {

    suspend fun review(project: Project, approve: Boolean, reviewer: String, note: String): CoreResponse {
        if (reviewer.isBlank()) {
            return CoreResponse.failure("NF-E-003", "评审人不能为空", "填写 reviewer", 2)
        }
        if (note.isBlank()) {
            return CoreResponse.failure("NF-E-003", "评审意见不能为空", "填写 note", 2)
        }
        val file = project.sourcePath?.let { File(it) }
            ?: return CoreResponse.failure("NF-E-004", "项目缺源文件路径", "用“打开项目文件…”重新打开", 2)
        val raw = project.raw
            ?: return CoreResponse.failure("NF-E-004", "项目缺原始 JSON", "重新打开项目文件", 2)
        val canonical = bridge.call("canonical", buildJsonObject { put("value", raw) })
        if (!canonical.ok) return canonical
        val preDigest = canonical.resultObject()?.let { J.optString(it, "digest") }
            ?: return CoreResponse.failure("NF-E-002", "canonical 未返回 digest", "检查核心版本", 4)

        val review = buildJsonObject {
            put("state", if (approve) "approved" else "rejected")
            put("reviewer", reviewer)
            put("note", note)
            put("subject_digest", preDigest)
        }
        val updated = JsonObject(
            raw + mapOf(
                "status" to JsonPrimitive(if (approve) "reviewed" else project.status.wire),
                "review" to review
            )
        )
        return writeWithHistory(file, raw, updated, if (approve) "review:approve" else "review:reject", preDigest)
    }

    private suspend fun writeWithHistory(
        file: File,
        old: JsonObject,
        updated: JsonObject,
        op: String,
        preDigest: String
    ): CoreResponse {
        val history = (updated["history"] as? JsonArray)?.toMutableList()
            ?: (old["history"] as? JsonArray)?.toMutableList()
            ?: mutableListOf()
        history.add(buildJsonObject {
            put("op", op)
            put("at", Instant.now().toString())
            put("digest", preDigest)
        })
        val withHistory = JsonObject(updated + ("history" to JsonArray(history)))
        val validated = bridge.call("project-validate", buildJsonObject { put("project", withHistory) })
        if (!validated.ok) return validated
        return try {
            writeAtomic(file, withHistory)
            CoreResponse.ok(buildJsonObject {
                put("path", file.absolutePath)
                put("project", withHistory)
            })
        } catch (e: Exception) {
            CoreResponse.failure("NF-E-004", "写项目失败：" + (e.message ?: "unknown"), "检查目录权限/路径", 2)
        }
    }

    private fun writeAtomic(target: File, project: JsonObject) {
        val dir = target.absoluteFile.parentFile
        dir.mkdirs()
        val tmp = Files.createTempFile(dir.toPath(), ".nf-project-", ".json").toFile()
        tmp.writeText(project.toString() + System.lineSeparator(), Charsets.UTF_8)
        try {
            Files.move(tmp.toPath(), target.toPath(), StandardCopyOption.REPLACE_EXISTING, StandardCopyOption.ATOMIC_MOVE)
        } catch (e: Exception) {
            Files.move(tmp.toPath(), target.toPath(), StandardCopyOption.REPLACE_EXISTING)
        }
    }
}
