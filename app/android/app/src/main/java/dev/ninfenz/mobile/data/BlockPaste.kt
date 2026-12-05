package dev.ninfenz.mobile.data

/**
 * A4 粘贴拆分：把多段 Markdown 粘贴拆成块，而不是塞进一个段落。
 *
 * 支持：空行分段、ATX 标题（#…######）、引用（>）、无序/有序列表（每项一块）、围栏代码（整体一块）。
 * 不做完整 Markdown 解析；只做“块级切分”这一层，未知内容按段落保留。
 */
data class PastedBlock(
    val type: String,
    val text: String,
    val level: Int? = null
)

object BlockPaste {
    fun split(text: String): List<PastedBlock> {
        val normalized = text.replace("\r\n", "\n").replace('\r', '\n').trim()
        if (normalized.isEmpty()) return emptyList()

        // 围栏代码整体一块。
        Regex("""(?s)^```[^\n]*\n(.*?)\n?```$""").matchEntire(normalized)?.let { match ->
            return listOf(PastedBlock("code", match.groupValues[1]))
        }

        val chunks = normalized.split(Regex("""\n\s*\n+"""))
            .map { it.trim() }
            .filter { it.isNotEmpty() }
        val blocks = mutableListOf<PastedBlock>()
        for (chunk in chunks) {
            val heading = Regex("""^(#{1,6}) +(.+)$""").matchEntire(chunk)
            if (heading != null) {
                blocks += PastedBlock(
                    type = "heading",
                    text = heading.groupValues[2].trim(),
                    level = heading.groupValues[1].length
                )
                continue
            }
            val lines = chunk.lines().map { it.trim() }.filter { it.isNotEmpty() }
            if (lines.isNotEmpty() && lines.all { it.startsWith("> ") || it == ">" }) {
                blocks += PastedBlock("quote", lines.joinToString("\n") { it.removePrefix(">").trimStart() })
                continue
            }
            val list = lines.isNotEmpty() && lines.all {
                Regex("""^([-*]|\d+\.) +.+""").matches(it)
            }
            if (list) {
                lines.forEach { line ->
                    val item = line.replaceFirst(Regex("""^([-*]|\d+\.) +"""), "")
                    blocks += PastedBlock("list", item)
                }
                continue
            }
            blocks += PastedBlock("paragraph", chunk)
        }
        return blocks
    }
}
