package dev.ninfenz.mobile.data

/**
 * A4 表格块的专用数据模型：编辑 markdown 表格文本（草稿里 table 块仍只存 text）。
 *
 * 约定与 core `render_table` 一致：首行表头、第二行是 `---` 分隔、其余为数据行；
 * 单元格里的 `|` 用 `\|` 转义，保证 round-trip 不丢内容。
 */
data class TableGrid(
    val header: List<String>,
    val rows: List<List<String>>
) {
    val columns: Int get() = header.size
    val rowsCount: Int get() = rows.size

    fun withCell(row: Int, col: Int, value: String): TableGrid {
        if (row < 0 || col < 0 || col >= columns) return this
        return if (row == 0) {
            copy(header = header.toMutableList().apply { this[col] = value })
        } else {
            val index = row - 1
            if (index >= rows.size) return this
            copy(rows = rows.toMutableList().apply {
                this[index] = this[index].toMutableList().apply { this[col] = value }
            })
        }
    }

    fun addRow(): TableGrid = copy(rows = rows + listOf(List(columns) { "" }))

    fun removeRow(): TableGrid = if (rows.isEmpty()) this else copy(rows = rows.dropLast(1))

    fun addColumn(): TableGrid = copy(
        header = header + "",
        rows = rows.map { it + "" }
    )

    fun removeColumn(): TableGrid {
        if (columns <= 1) return this
        return copy(
            header = header.dropLast(1),
            rows = rows.map { it.dropLast(1) }
        )
    }

    fun rowValues(row: Int): List<String> =
        if (row == 0) header else rows.getOrNull(row - 1).orEmpty()
}

object MarkdownTable {
    const val MAX_ROWS = 40
    const val MAX_COLS = 10

    /** 解析 markdown 表格；没有表头/分隔行或形态不合法返回 null（调用方回退原始文本框）。 */
    fun parse(text: String): TableGrid? {
        val lines = text.lines().map { it.trim() }.filter { it.startsWith("|") }
        if (lines.size < 2) return null
        val header = cells(lines[0]) ?: return null
        if (header.isEmpty()) return null
        val separator = cells(lines[1]) ?: return null
        if (!separator.all { it.matches(Regex("^:?-{3,}:?$")) }) return null
        if (header.size != separator.size) return null
        val rows = lines.drop(2).mapNotNull { cells(it) }
            .filter { it.size == header.size }
            .take(MAX_ROWS)
        return TableGrid(header.take(MAX_COLS), rows.map { it.take(MAX_COLS) })
    }

    fun render(grid: TableGrid): String {
        val columns = grid.columns.coerceAtLeast(1)
        fun line(cells: List<String>): String =
            "| " + (0 until columns).joinToString(" | ") { index ->
                escape(cells.getOrNull(index).orEmpty())
            } + " |"
        val header = grid.header.take(columns).let { values ->
            if (values.size == columns) values else values + List(columns - values.size) { "" }
        }
        val output = mutableListOf(line(header), line(List(columns) { "---" }))
        grid.rows.take(MAX_ROWS).forEach { row ->
            val padded = row.take(columns).let { values ->
                if (values.size == columns) values else values + List(columns - values.size) { "" }
            }
            output += line(padded)
        }
        return output.joinToString("\n")
    }

    /** 2 列空表：新插入 table 块时用。 */
    fun empty(cols: Int = 2): TableGrid =
        TableGrid(List(cols.coerceIn(1, MAX_COLS)) { "" }, emptyList())

    private fun cells(line: String): List<String>? {
        if (!line.startsWith("|")) return null
        val body = line.removePrefix("|").let { if (it.endsWith("|")) it.dropLast(1) else it }
        val cells = mutableListOf(StringBuilder())
        var index = 0
        while (index < body.length) {
            val ch = body[index]
            if (ch == '\\' && index + 1 < body.length && body[index + 1] == '|') {
                cells.last().append('|')
                index += 2
            } else if (ch == '|') {
                cells.add(StringBuilder())
                index++
            } else {
                cells.last().append(ch)
                index++
            }
        }
        return cells.map { it.toString().trim() }
    }

    private fun escape(value: String): String = value.replace("|", "\\|")
}
