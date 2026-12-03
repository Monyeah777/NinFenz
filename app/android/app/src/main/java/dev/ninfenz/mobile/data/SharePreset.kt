package dev.ninfenz.mobile.data

/** C6 分享文本预设：纯正文 / 带标题（卡片是另一种产物，不在此列）。 */
enum class ShareTextPreset(val id: String) {
    PLAIN("plain"),
    TITLED("titled");

    companion object {
        fun fromId(id: String): ShareTextPreset = entries.firstOrNull { it.id == id } ?: PLAIN
    }
}

object SharePreset {
    fun render(preset: ShareTextPreset, title: String, text: String): String {
        val body = text.trim()
        return when (preset) {
            ShareTextPreset.PLAIN -> body
            ShareTextPreset.TITLED -> if (title.isBlank()) body else "# ${title.trim()}\n\n$body"
        }
    }
}
