package dev.ninfenz.studio.production

import dev.ninfenz.studio.core.Core
import dev.ninfenz.studio.core.CoreBridge
import dev.ninfenz.studio.core.CoreResponse
import dev.ninfenz.studio.core.J
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import java.io.File
import java.nio.file.Files
import java.nio.file.StandardCopyOption
import java.security.MessageDigest

/**
 * 从已有 Pack + Graph + Spec 初始化 nf-project/1，并写回项目文件。
 *
 * 只做引用（id/version/digest/path/sha256），不复制 Pack 内容；写前 core project-validate。
 */
class ProjectCreator(private val bridge: CoreBridge = Core.bridge) {

    suspend fun create(
        projectFile: File,
        projectId: String,
        title: String,
        packRoot: File,
        graphFile: File,
        specFile: File
    ): CoreResponse {
        if (projectFile.exists()) {
            return CoreResponse.failure("NF-E-003", "项目文件已存在：" + projectFile.absolutePath, "换一个文件名", 2)
        }
        val manifestFile = File(packRoot, "nf-pack.json")
        if (!manifestFile.isFile) {
            return CoreResponse.failure("NF-E-004", "找不到 Pack 清单：" + manifestFile.absolutePath, "选择包含 nf-pack.json 的 Pack 根目录", 2)
        }
        val manifest = try {
            J.parseObject(manifestFile.readText(Charsets.UTF_8), "nf-pack")
        } catch (e: Exception) {
            return CoreResponse.failure("NF-E-002", "Pack 清单解析失败：" + (e.message ?: "unknown"), "按 nf-pack schema 修正", 1)
        }
        val packHash = bridge.call("pack-hash", buildJsonObject { put("root", packRoot.absolutePath) })
        if (!packHash.ok) return packHash
        val tree = packHash.resultObject()
            ?.let { J.optChild(it, "hashes") }
            ?.let { J.optString(it, "tree") }
            ?: return CoreResponse.failure("NF-E-002", "pack-hash 未返回 tree", "检查核心版本", 4)
        val packId = J.optString(manifest, "id")
            ?: return CoreResponse.failure("NF-E-002", "Pack 缺 id", "按 nf-pack schema 修正", 1)
        val packVersion = J.optString(manifest, "version")
            ?: return CoreResponse.failure("NF-E-002", "Pack 缺 version", "按 nf-pack schema 修正", 1)

        val graph = artifactRef(projectFile, graphFile, "graph")
        if (graph is CoreResponse) return graph
        val spec = artifactRef(projectFile, specFile, "spec")
        if (spec is CoreResponse) return spec
        @Suppress("UNCHECKED_CAST")
        val graphRef = graph as JsonObject
        @Suppress("UNCHECKED_CAST")
        val specRef = spec as JsonObject

        val project = buildJsonObject {
            put("schema", "nf-project/1")
            put("id", projectId)
            put("title", title.ifBlank { projectId })
            put("refs", buildJsonObject {
                put("base_pack", buildJsonObject {
                    put("id", packId)
                    put("version", packVersion)
                    put("tree", tree)
                })
                put("graph", graphRef)
                put("spec", specRef)
            })
            put("status", "draft")
            put("review", buildJsonObject { put("state", "none") })
            put("history", kotlinx.serialization.json.JsonArray(emptyList()))
        }
        val validated = bridge.call("project-validate", buildJsonObject { put("project", project) })
        if (!validated.ok) return validated
        try {
            writeAtomic(projectFile, project)
        } catch (e: Exception) {
            return CoreResponse.failure("NF-E-004", "写项目失败：" + (e.message ?: "unknown"), "检查目录权限/路径", 2)
        }
        return CoreResponse.ok(buildJsonObject {
            put("path", projectFile.absolutePath)
            put("project", project)
        })
    }

    /** 返回 artifactRef JsonObject；失败时返回 CoreResponse（调用方短路）。 */
    private suspend fun artifactRef(projectFile: File, file: File, kind: String): Any {
        if (!file.isFile) {
            return CoreResponse.failure("NF-E-004", "$kind 文件不存在：" + file.absolutePath, "选择 $kind 文件", 2)
        }
        val text = try {
            file.readText(Charsets.UTF_8)
        } catch (e: Exception) {
            return CoreResponse.failure("NF-E-004", "$kind 读取失败：" + (e.message ?: "unknown"), "检查文件权限", 2)
        }
        val obj = try {
            J.parseObject(text, kind)
        } catch (e: Exception) {
            return CoreResponse.failure("NF-E-002", "$kind JSON 解析失败：" + (e.message ?: "unknown"), "按 schema 修正", 1)
        }
        val rel = relativePath(projectFile.parentFile, file)
            ?: return CoreResponse.failure("NF-E-003", "$kind 必须在项目目录内（当前路径无法相对化）", "把 Pack/Graph/Spec 放进项目目录", 2)
        val canonical = bridge.call("canonical", buildJsonObject { put("value", obj) })
        if (!canonical.ok) return canonical
        val digest = canonical.resultObject()?.let { J.optString(it, "digest") }
            ?: return CoreResponse.failure("NF-E-002", "$kind 缺 canonical digest", "检查核心版本", 4)
        val id = J.optString(obj, "id")
            ?: return CoreResponse.failure("NF-E-002", "$kind 缺 id", "按 schema 修正", 1)
        val version = J.optString(obj, "version") ?: "1.0.0"
        return buildJsonObject {
            put("id", id)
            put("version", version)
            put("digest", digest)
            put("path", rel)
            put("sha256", sha256(file))
        }
    }

    private fun relativePath(base: File?, file: File): String? {
        if (base == null) return null
        val basePath = base.toPath().toAbsolutePath().normalize()
        val target = file.toPath().toAbsolutePath().normalize()
        if (!target.startsWith(basePath)) return null
        return basePath.relativize(target).toString().replace('\\', '/')
    }

    private fun sha256(file: File): String {
        val md = MessageDigest.getInstance("SHA-256")
        file.inputStream().use { input ->
            val buffer = ByteArray(8192)
            while (true) {
                val n = input.read(buffer)
                if (n <= 0) break
                md.update(buffer, 0, n)
            }
        }
        return md.digest().joinToString("") { "%02x".format(it.toInt() and 0xff) }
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
