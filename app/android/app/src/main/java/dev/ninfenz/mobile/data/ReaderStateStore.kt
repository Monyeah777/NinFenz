package dev.ninfenz.mobile.data

import java.io.File
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.intOrNull
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put

/** 阅读状态（本地）：位置/百分比/字号/主题；不进导出。 */
data class ReaderState(
    val draftId: String,
    val position: Int = 0,
    val percent: Int = 0,
    val fontScale: Int = 100,
    val theme: String = "system",
    /** 书签按「元素下标」存（App 阅读器只有 markdown 元素，没有块 id）。 */
    val bookmarks: List<Int> = emptyList()
)

class ReaderStateStore(private val filesDir: File) {
    fun file(draftId: String): File = File(File(filesDir, "reader"), "$draftId.json")

    fun load(draftId: String): ReaderState? {
        val f = file(draftId)
        if (!f.isFile) return null
        return runCatching {
            val o = Json.parseToJsonElement(f.readText(Charsets.UTF_8)).jsonObject
            if (o["schema"]?.jsonPrimitive?.contentOrNull != "nf-reader-state/1") return null
            ReaderState(
                draftId = draftId,
                position = o["position"]?.jsonPrimitive?.intOrNull ?: 0,
                percent = o["percent"]?.jsonPrimitive?.intOrNull ?: 0,
                fontScale = o["font_scale"]?.jsonPrimitive?.intOrNull ?: 100,
                theme = o["theme"]?.jsonPrimitive?.contentOrNull ?: "system",
                bookmarks = (o["bookmark_positions"] as? JsonArray)?.mapNotNull {
                    (it as? JsonPrimitive)?.intOrNull
                }.orEmpty()
            )
        }.getOrNull()
    }

    fun save(state: ReaderState) {
        val obj = buildJsonObject {
            put("schema", "nf-reader-state/1")
            put("position", state.position.coerceAtLeast(0))
            put("percent", state.percent.coerceIn(0, 100))
            put("font_scale", state.fontScale.coerceIn(80, 200))
            put("theme", state.theme)
            put("bookmark_positions", JsonArray(
                state.bookmarks.distinct().sorted().map { JsonPrimitive(it) }
            ))
        }
        AtomicFiles.writeText(file(state.draftId), obj.toString())
    }
}
