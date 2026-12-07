package dev.ninfenz.studio.production

import dev.ninfenz.studio.core.Core
import dev.ninfenz.studio.core.CoreBridge
import dev.ninfenz.studio.core.CoreResponse
import dev.ninfenz.studio.core.J
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import java.io.File
import java.nio.file.Files
import java.nio.file.StandardCopyOption

/** 安装/复制 Pack 到用户 Pack 根目录：先 pack-verify，再复制；不覆盖已有 id。 */
class PackInstaller(private val bridge: CoreBridge = Core.bridge) {

    suspend fun install(source: File, root: File): CoreResponse {
        if (!source.isDirectory) {
            return CoreResponse.failure("NF-E-004", "Pack 源目录不存在：" + source.absolutePath, "选择 Pack 目录", 2)
        }
        val manifestFile = File(source, "nf-pack.json")
        if (!manifestFile.isFile) {
            return CoreResponse.failure("NF-E-004", "Pack 缺 nf-pack.json", "选择包含 nf-pack.json 的目录", 2)
        }
        val manifest = runCatching { J.parseObject(manifestFile.readText(Charsets.UTF_8), "nf-pack") }.getOrNull()
            ?: return CoreResponse.failure("NF-E-002", "nf-pack.json 解析失败", "按 schema 修正", 1)
        val id = J.optString(manifest, "id")
            ?: return CoreResponse.failure("NF-E-002", "Pack 缺 id", "按 schema 修正", 1)
        root.mkdirs()
        val target = File(root, id)
        if (target.exists()) {
            return CoreResponse.failure("NF-E-003", "Pack 已存在：" + target.absolutePath, "先卸载/换根目录", 2)
        }
        val verified = bridge.call("pack-verify", buildJsonObject { put("root", source.absolutePath) })
        if (!verified.ok) return verified
        val tmp = Files.createTempDirectory(root.toPath(), ".nf-pack-install-").toFile()
        try {
            source.copyRecursively(tmp, overwrite = true)
            try {
                Files.move(tmp.toPath(), target.toPath(), StandardCopyOption.ATOMIC_MOVE)
            } catch (e: Exception) {
                Files.move(tmp.toPath(), target.toPath())
            }
        } catch (e: Exception) {
            tmp.deleteRecursively()
            return CoreResponse.failure("NF-E-004", "复制 Pack 失败：" + (e.message ?: "unknown"), "检查权限/空间", 2)
        }
        return CoreResponse.ok(buildJsonObject {
            put("id", id)
            put("path", target.absolutePath)
        })
    }
}
