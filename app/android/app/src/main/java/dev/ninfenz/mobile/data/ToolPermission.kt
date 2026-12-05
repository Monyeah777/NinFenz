package dev.ninfenz.mobile.data

import java.io.File

/**
 * D6 工具权限策略：所有文件读取/写入/分享前先过这里（路径围栏 + 敏感文件名 + 解析上限）。
 *
 * 这是 App 自己的工具层，不依赖模型输出；越权一律 fail-closed，给出可展示原因。
 */
object ToolPermission {
    const val MAX_PARSE_BYTES = 2_000_000L

    private val sensitive = Regex(
        "(?i)(^|[._-])(env|credentials?|secret|token|api[_-]?key|private[_-]?key|id_rsa)([._-]|$)"
    )

    data class Verdict(val allowed: Boolean, val reason: String? = null)

    fun canRead(root: File, target: File, maxBytes: Long = MAX_PARSE_BYTES): Verdict {
        fence(root, target)?.let { return it }
        if (sensitive.containsMatchIn(target.name)) return Verdict(false, "敏感文件不允许读取")
        if (!target.isFile) return Verdict(false, "文件不存在")
        if (target.length() > maxBytes) return Verdict(false, "超过解析上限")
        return Verdict(true)
    }

    fun canWrite(root: File, target: File): Verdict {
        fence(root, target)?.let { return it }
        if (sensitive.containsMatchIn(target.name)) return Verdict(false, "敏感文件不允许写入")
        return Verdict(true)
    }

    fun canShare(target: File): Verdict {
        if (sensitive.containsMatchIn(target.name)) return Verdict(false, "敏感文件不允许分享")
        if (!target.isFile) return Verdict(false, "文件不存在")
        return Verdict(true)
    }

    private fun fence(root: File, target: File): Verdict? {
        val rootPath = runCatching { root.canonicalFile.path }.getOrNull() ?: return Verdict(false, "根目录不可用")
        val targetPath = runCatching { target.canonicalFile.path }.getOrNull() ?: return Verdict(false, "路径非法")
        if (targetPath != rootPath && !targetPath.startsWith(rootPath + File.separator)) {
            return Verdict(false, "超出沙箱目录")
        }
        return null
    }
}
