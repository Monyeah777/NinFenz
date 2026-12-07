package dev.ninfenz.studio.production

import java.io.File

/** 本机保存已验证过的离线授权码；不加密、不上传。 */
class LicenseStore(private val home: File) {
    private val file = File(home, "license.code")

    fun load(): String? = if (file.isFile) file.readText(Charsets.UTF_8).trim().ifBlank { null } else null

    fun save(code: String) {
        home.mkdirs()
        file.writeText(code.trim(), Charsets.UTF_8)
    }

    fun clear() {
        if (file.isFile) file.delete()
    }
}
