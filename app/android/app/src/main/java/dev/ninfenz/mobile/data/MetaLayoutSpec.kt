package dev.ninfenz.mobile.data

import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive

/**
 * 6.5 Layout 的 Android 消费面：把 nf-layout-spec/1 映射到既有 PrintLayout
 * （屏幕/打印共用几何）。PDF 仍由平台分页器生成，但几何来自同一 spec。
 */
object MetaLayoutSpec {
    private const val DP_PER_MM = 3.7795275591
    private const val BASE_PT = 11.0

    fun toPrintLayout(spec: JsonObject): PrintLayout {
        val page = (spec["page"] as? JsonObject) ?: JsonObject(emptyMap())
        val margins = (spec["margins"] as? JsonObject) ?: JsonObject(emptyMap())
        val font = (spec["font"] as? JsonObject) ?: JsonObject(emptyMap())
        val size = page.text("size") ?: "A4"
        val widthMm = page.int("width_mm") ?: when (size) {
            "Letter" -> 216
            "Legal" -> 356
            else -> 210
        }
        val left = margins.int("left") ?: 18
        val right = margins.int("right") ?: 18
        val sizePt = font.int("size_pt") ?: 11
        val lineHeight = spec.int("line_height") ?: 160
        val marginDp = Math.round(((left + right) / 2.0) * DP_PER_MM).toInt().coerceAtLeast(0)
        val pageDp = Math.round(widthMm * DP_PER_MM).toInt().coerceAtLeast(1)
        return PrintLayout(
            id = spec.text("id") ?: "meta-layout",
            pageWidthDp = pageDp,
            marginDp = marginDp,
            fontScale = (sizePt / BASE_PT).toFloat().coerceIn(0.5f, 2.0f),
            lineHeight = (lineHeight / 100.0).toFloat().coerceIn(1.0f, 3.0f)
        )
    }

    fun outputs(spec: JsonObject): List<String> =
        (spec["outputs"] as? kotlinx.serialization.json.JsonArray)
            ?.mapNotNull { (it as? JsonPrimitive)?.takeIf { p -> p.isString }?.content }
            ?: listOf("screen", "pdf", "html")

    private fun JsonObject.text(key: String): String? =
        (this[key] as? JsonPrimitive)?.takeIf { it.isString }?.content

    private fun JsonObject.int(key: String): Int? =
        (this[key] as? JsonPrimitive)?.content?.toIntOrNull()
}
