package dev.ninfenz.mobile.data

/** Markdown 链接目标白名单：拒绝脚本/本地文件协议。 */
object SafeLink {
    /**
     * 内联图片：只放 `data:image/<type>`，但**排除 svg**——SVG 可以内嵌脚本，
     * 产物一旦以 HTML 形式在浏览器里打开就会执行（WebView 里关了 JS 也救不了外部导出件）。
     */
    fun allowedImage(target: String): Boolean {
        val t = target.trim()
        if (t.startsWith("data:", ignoreCase = true)) {
            if (!t.startsWith("data:image/", ignoreCase = true)) return false
            // 大小写不敏感：`DATA:image/svg+xml,...` 与 `data:` 等价，必须一起判
            // `;`（参数）与 `,`（数据）都可能紧跟 MIME，两个都要截断
            val head = t.lowercase().substringAfter("data:", "").substringBefore(';').substringBefore(',')
            val mime = head.trim()
            return mime != "image/svg+xml" && mime != "image/svg"
        }
        return allowed(t)
    }

    fun allowed(target: String): Boolean {
        val t = target.trim()
        if (t.isBlank()) return false
        if (t.startsWith("#") || t.startsWith("/") || t.startsWith("./") || t.startsWith("../")) return true
        val scheme = t.substringBefore(':', "").lowercase()
        return scheme.isEmpty() || scheme == "http" || scheme == "https" || scheme == "mailto"
    }
}
