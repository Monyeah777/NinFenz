package dev.ninfenz.studio.live

data class Metric(val revenue: Double, val growth: Double) {
    fun revenueText(): String = String.format(java.util.Locale.ROOT, "%.1f", revenue)
    fun growthText(): String = String.format(java.util.Locale.ROOT, "%.1f", growth)
    fun growthPercent(): String = "${Math.round(growth * 100)}%"

    companion object {
        fun parseQ3(csv: String): Metric {
            val rows = csv.lineSequence().map { it.trim() }.filter { it.isNotEmpty() }.toList()
            val header = rows.firstOrNull()?.split(',')?.map { it.trim() } ?: emptyList()
            val qIdx = header.indexOf("quarter")
            val rIdx = header.indexOf("revenue")
            val gIdx = header.indexOf("growth")
            if (qIdx < 0 || rIdx < 0 || gIdx < 0) {
                throw LiveError("NF-ART-004", "metrics.csv 缺 quarter/revenue/growth 列", "恢复 demo fixture")
            }
            for (row in rows.drop(1)) {
                val cols = row.split(',').map { it.trim() }
                if (cols.size <= maxOf(qIdx, rIdx, gIdx)) continue
                if (cols[qIdx] == "Q3") {
                    val revenue = cols[rIdx].toDoubleOrNull()
                    val growth = cols[gIdx].toDoubleOrNull()
                    if (revenue == null || growth == null) {
                        throw LiveError("NF-ART-004", "Q3 行数值不合法", "检查 metrics.csv")
                    }
                    return Metric(revenue, growth)
                }
            }
            throw LiveError("NF-ART-004", "metrics.csv 缺 Q3 行", "恢复 demo fixture")
        }
    }
}
