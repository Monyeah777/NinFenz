package dev.ninfenz.mobile.data

/**
 * C4 阅读结构：把 Markdown 块按「单块 / 表格组」切成可逐个滚动的元素，
 * 顺带提供标题目录（元素下标可直接给 LazyListState 跳转）。
 */
sealed interface MarkdownElement {
    data class Single(val block: PdfMarkdown.Block) : MarkdownElement
    data class Table(val rows: List<PdfMarkdown.Block>) : MarkdownElement

    /** 连续的多行围栏块（math/mermaid）要合成一个源文本再渲染。 */
    data class Fenced(val kind: Kind, val blocks: List<PdfMarkdown.Block>) : MarkdownElement {
        enum class Kind { MATH, DIAGRAM }

        val text: String get() = blocks.joinToString("\n") { it.text }
    }
}

object MarkdownOutline {
    /** 选区分享用：元素的可分享纯文本（表格按行、围栏按源文本）。 */
    fun text(element: MarkdownElement): String = when (element) {
        is MarkdownElement.Single -> element.block.text
        is MarkdownElement.Table -> element.rows.joinToString("\n") { it.text }
        is MarkdownElement.Fenced -> element.text
    }

    data class Heading(val level: Int, val title: String, val index: Int)

    fun elements(markdown: String): List<MarkdownElement> {
        val blocks = PdfMarkdown.blocks(markdown)
        val out = mutableListOf<MarkdownElement>()
        var i = 0
        while (i < blocks.size) {
            val block = blocks[i]
            if (block.math || block.diagram) {
                val kind = if (block.math) MarkdownElement.Fenced.Kind.MATH else MarkdownElement.Fenced.Kind.DIAGRAM
                val same = mutableListOf<PdfMarkdown.Block>()
                while (i < blocks.size && blocks[i].math == block.math && blocks[i].diagram == block.diagram) {
                    same += blocks[i]
                    i++
                }
                out += MarkdownElement.Fenced(kind, same)
            } else if (block.table) {
                val rows = mutableListOf<PdfMarkdown.Block>()
                while (i < blocks.size && blocks[i].table) {
                    rows += blocks[i]
                    i++
                }
                out += MarkdownElement.Table(rows)
            } else {
                out += MarkdownElement.Single(block)
                i++
            }
        }
        return out
    }

    fun headings(elements: List<MarkdownElement>): List<Heading> =
        elements.mapIndexedNotNull { index, element ->
            val block = (element as? MarkdownElement.Single)?.block ?: return@mapIndexedNotNull null
            if (block.level <= 0) return@mapIndexedNotNull null
            Heading(block.level, block.text.trim(), index)
        }

    fun headings(markdown: String): List<Heading> = headings(elements(markdown))
}
