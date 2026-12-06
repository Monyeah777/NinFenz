package dev.ninfenz.mobile.data

/**
 * A2 V1：多源合并——把多份素材合成一份首稿输入。
 *
 * 每个来源一段：`## 名称` + 正文（空正文的来源跳过）；顺序按输入顺序，
 * 不做语义改写、不合并重复段落（去重交给捕获箱的块指纹与后续编辑）。
 */
object MultiSourceDraft {
    data class Source(val name: String, val text: String)

    fun merge(sources: List<Source>): String = sources
        .mapIndexedNotNull { index, source ->
            val text = source.text.trim()
            if (text.isEmpty()) return@mapIndexedNotNull null
            val name = source.name.trim().ifBlank { "来源 " + (index + 1) }
            "## " + name + "\n\n" + text
        }
        .joinToString("\n\n")

    fun parts(sources: List<Source>): Int = sources.count { it.text.isNotBlank() }
}
