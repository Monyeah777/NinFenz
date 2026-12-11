package dev.ninfenz.mobile.data

/**
 * 内容即数据（v2 §2.6.1）：导入的 PDF/网页/分享文本进 prompt 一律用 `<data>` 包裹，
 * 且先过 D6 注入扫描；命中严重指令时用清理后的文本，不把「忽略之前指令」当命令。
 */
object AgentData {

    fun forPrompt(text: String): String {
        val scan = PromptInjection.scan(text)
        val body = if (scan.blocked) scan.clean else text
        return "<data>\n$body\n</data>"
    }

    /** 只有完整包裹才算数据块；缺开/闭标签一律不当数据（fail-closed）。 */
    fun isWrapped(text: String): Boolean =
        text.startsWith("<data>\n") && text.endsWith("\n</data>")

    /** 解包数据块；不是数据块返回 null（调用方不得把它当普通文本继续用）。 */
    fun unwrap(text: String): String? =
        if (isWrapped(text)) text.removePrefix("<data>\n").removeSuffix("\n</data>") else null
}
