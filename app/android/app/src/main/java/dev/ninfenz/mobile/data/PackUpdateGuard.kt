package dev.ninfenz.mobile.data

import dev.ninfenz.mobile.core.CoreBridge
import java.io.File
import java.security.MessageDigest
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put

/**
 * F8 Pack 更新自检（v3 §5.4「复验」）：更新完成后证明两件事——
 * 1. 装上去的 Pack 与更新单一致（pack-verify + tree 比对）；
 * 2. 用户草稿/作者覆盖没有在更新过程中被改（前后逐文件摘要）。
 *
 * 只读；不改任何文件。变更/失败一律如实返回，交给 UI 决定回滚。
 */
object PackUpdateGuard {
    data class InstallCheck(val ok: Boolean, val tree: String?, val treeMatches: Boolean, val detail: String)

    /** 用户数据快照：drafts/ 与 projects/<id>/overlay/ 下逐文件 sha256（相对路径排序）。 */
    fun snapshotUserData(filesDir: File): Map<String, String> {
        val root = runCatching { filesDir.canonicalFile }.getOrNull() ?: return emptyMap()
        val out = sortedMapOf<String, String>()
        fun add(file: File) {
            if (!file.isFile) return
            val rel = runCatching { file.canonicalFile.relativeTo(root).path.replace('\\', '/') }.getOrNull() ?: return
            if (rel.startsWith("..")) return
            out[rel] = sha256(file)
        }
        File(root, "drafts").walkTopDown().filter { it.isFile && it.name.endsWith(".json") }.forEach(::add)
        (File(root, "projects").listFiles() ?: emptyArray()).filter { it.isDirectory }.forEach { dir ->
            File(dir, "overlay").walkTopDown().filter { it.isFile }.forEach(::add)
        }
        return out
    }

    fun changed(before: Map<String, String>, after: Map<String, String>): List<String> =
        (before.keys + after.keys).filter { before[it] != after[it] }.sorted()

    suspend fun checkInstalled(bridge: CoreBridge, dir: File, expectedTree: String): InstallCheck {
        val verify = bridge.call("pack-verify", buildJsonObject { put("root", dir.absolutePath) })
        val verdict = verify.resultObject()?.get("verdict")?.jsonPrimitive?.content
        val hash = bridge.call("pack-hash", buildJsonObject { put("root", dir.absolutePath) })
        val tree = hash.resultObject()?.get("hashes")?.jsonObject?.get("tree")?.jsonPrimitive?.content
        val treeMatches = tree != null && expectedTree.isNotBlank() && tree == expectedTree
        val ok = verify.ok && verdict in setOf("pass", "warn") && treeMatches
        val detail = when {
            !verify.ok -> verify.error?.code.orEmpty() + " " + verify.error?.message.orEmpty()
            verdict !in setOf("pass", "warn") -> "pack-verify verdict=$verdict"
            !treeMatches -> "tree 不一致：expected=$expectedTree actual=" + (tree ?: "null")
            else -> "pass"
        }
        return InstallCheck(ok, tree, treeMatches, detail.trim())
    }

    private fun sha256(file: File): String {
        val digest = MessageDigest.getInstance("SHA-256")
        file.inputStream().use { input ->
            val buffer = ByteArray(8192)
            while (true) {
                val n = input.read(buffer)
                if (n < 0) break
                digest.update(buffer, 0, n)
            }
        }
        return digest.digest().joinToString("") { "%02x".format(it) }
    }
}
