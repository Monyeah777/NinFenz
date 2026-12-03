package dev.ninfenz.mobile.data

/**
 * 分享前脱敏（D6）：移除 HTML 注释与显式 source/来源 行，抹掉本机绝对路径与疑似密钥；
 * 不改正文语义、不做跨行贪婪替换。
 */
object ShareRedactor {
    const val PATH_MASK = "[路径已脱敏]"
    const val SECRET_MASK = "[密钥已脱敏]"

    private val comment = Regex("""<!--[\s\S]*?-->""")
    private val sourceLine = Regex("""(?im)^\s*(source|来源)\s*[:：]\s*\S+.*$""")
    private val fileUri = Regex("""(?i)file://\S+""")
    private val unixPath = Regex("""(?<!\S)/(?:data|sdcard|storage|home|Users|tmp|var|private|mnt|opt)/\S+""")
    private val windowsPath = Regex("""(?i)\b[A-Z]:\\[^\s"'<>]+""")
    private val secret = Regex(
        """(?i)\b(?:sk-[A-Za-z0-9]{16,}|ghp_[A-Za-z0-9]{20,}|Bearer\s+[A-Za-z0-9._-]{16,}|api[_-]?key\s*[=:]\s*\S{12,})"""
    )

    fun redact(markdown: String): String = markdown
        .replace(comment, "")
        .replace(sourceLine, "")
        .replace(fileUri, PATH_MASK)
        .replace(unixPath, PATH_MASK)
        .replace(windowsPath, PATH_MASK)
        .replace(secret, SECRET_MASK)
        .replace(Regex("\\n{3,}"), "\n\n")
        .trim()

    /** 分享前自检：命中的敏感类别（不含正文内容），用于提示「已脱敏 N 类」。 */
    fun sensitiveHits(markdown: String): List<String> {
        val hits = linkedSetOf<String>()
        if (comment.containsMatchIn(markdown)) hits += "comment"
        if (sourceLine.containsMatchIn(markdown)) hits += "source"
        if (fileUri.containsMatchIn(markdown) ||
            unixPath.containsMatchIn(markdown) ||
            windowsPath.containsMatchIn(markdown)
        ) {
            hits += "path"
        }
        if (secret.containsMatchIn(markdown)) hits += "secret"
        return hits.toList()
    }
}
