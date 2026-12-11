package dev.ninfenz.mobile.data

/**
 * B5 系列输入：CSV 与多文件名 → 标签列表。
 *
 * CSV 支持 RFC4180 子集：逗号分隔、双引号包裹、`""` 转义、引号内换行、CRLF。
 * 不猜表头：默认把每行第 [column] 列当标签，调用方可显式跳过首行；坏引号返回 null（不静默截断）。
 */
object CsvInput {
    const val MAX_LABELS = 500

    fun parse(text: String): List<List<String>>? {
        if (text.isEmpty()) return emptyList()
        val rows = mutableListOf<MutableList<String>>()
        var row = mutableListOf<String>()
        val cell = StringBuilder()
        var inQuotes = false
        var index = 0
        while (index < text.length) {
            val ch = text[index]
            if (inQuotes) {
                when {
                    ch == '"' && index + 1 < text.length && text[index + 1] == '"' -> {
                        cell.append('"')
                        index += 2
                    }

                    ch == '"' -> {
                        inQuotes = false
                        index++
                    }

                    else -> {
                        cell.append(ch)
                        index++
                    }
                }
            } else {
                when (ch) {
                    '"' -> {
                        if (cell.isNotEmpty()) return null
                        inQuotes = true
                        index++
                    }

                    ',' -> {
                        row.add(cell.toString())
                        cell.clear()
                        index++
                    }

                    '\r' -> {
                        index++
                        if (index < text.length && text[index] == '\n') index++
                        row.add(cell.toString())
                        cell.clear()
                        rows.add(row)
                        row = mutableListOf()
                    }

                    '\n' -> {
                        row.add(cell.toString())
                        cell.clear()
                        rows.add(row)
                        row = mutableListOf()
                        index++
                    }

                    else -> {
                        cell.append(ch)
                        index++
                    }
                }
            }
        }
        if (inQuotes) return null
        if (cell.isNotEmpty() || row.isNotEmpty()) {
            row.add(cell.toString())
            rows.add(row)
        }
        return rows.filterNot { it.isEmpty() || (it.size == 1 && it[0].isBlank()) }
    }

    fun labels(
        text: String,
        column: Int = 0,
        hasHeader: Boolean = false
    ): List<String>? {
        val rows = parse(text) ?: return null
        val body = if (hasHeader && rows.isNotEmpty()) rows.drop(1) else rows
        return body.asSequence()
            .mapNotNull { row -> row.getOrNull(column)?.trim()?.takeIf { it.isNotEmpty() } }
            .distinct()
            .take(MAX_LABELS)
            .toList()
    }

    /** 多文件：用文件名（去扩展名）当标签，去重保序。 */
    fun fileLabels(names: List<String>): List<String> = names.asSequence()
        .mapNotNull { name ->
            val base = name.substringAfterLast('/').substringAfterLast('\\')
                .substringBeforeLast('.', name)
                .trim()
                .takeIf { it.isNotEmpty() }
            base
        }
        .distinct()
        .take(MAX_LABELS)
        .toList()
}
