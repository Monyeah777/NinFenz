package dev.ninfenz.studio.production

import java.io.File
import java.nio.file.Files
import java.nio.file.StandardCopyOption
import java.security.MessageDigest

/** 内容寻址存储：对象只写一次，写入走同目录临时文件 + 原子替换。 */
class IadeCas(private val root: File) {
    init { root.mkdirs() }

    fun put(bytes: ByteArray): String {
        val digest = sha256(bytes)
        val target = File(root, digest)
        if (target.isFile) return digest
        val tmp = File.createTempFile(".cas-", ".tmp", root)
        try {
            tmp.writeBytes(bytes)
            Files.move(tmp.toPath(), target.toPath(), StandardCopyOption.ATOMIC_MOVE, StandardCopyOption.REPLACE_EXISTING)
        } finally {
            if (tmp.exists()) tmp.delete()
        }
        return digest
    }

    fun putText(text: String): String = put(text.toByteArray(Charsets.UTF_8))

    fun read(digest: String): ByteArray? {
        val file = File(root, digest)
        if (!file.isFile) return null
        val bytes = file.readBytes()
        return if (sha256(bytes) == digest) bytes else null
    }

    fun readText(digest: String): String? = read(digest)?.toString(Charsets.UTF_8)

    fun exists(digest: String): Boolean = File(root, digest).isFile

    fun delete(digest: String): Boolean =
        digest.matches(Regex("^[0-9a-f]{64}$")) && runCatching { File(root, digest).delete() }.getOrDefault(false)

    private fun sha256(bytes: ByteArray): String =
        MessageDigest.getInstance("SHA-256").digest(bytes).joinToString("") { "%02x".format(it.toInt() and 0xff) }
}
