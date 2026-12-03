package dev.ninfenz.mobile.data

import java.util.Base64

/**
 * A6 图片素材 → 可渲染的 markdown（data URI）。
 * 引用式插入（image 块 + source_refs）不会显示图；需要显示时由用户显式选择「内嵌」，
 * 这里只做确定性编码 + 体积闸门，不隐式把大图塞进草稿。
 */
object AssetImageResolver {
    const val MAX_EMBED_BYTES = 512 * 1024

    fun dataUriMarkdown(name: String, mime: String, bytes: ByteArray): String {
        val safeMime = mime.trim().ifBlank { "image/png" }
        val alt = name.replace("[", "").replace("]", "").replace("\n", " ").trim()
        return "![$alt](data:$safeMime;base64,${Base64.getEncoder().encodeToString(bytes)})"
    }

    /** 返回 (markdown, null) 或 (null, 错误文案)；超过体积闸门不编码。 */
    fun embed(store: AssetStore, asset: Asset): Pair<String?, String?> {
        if (asset.kind != "image") return Pair(null, "不是图片素材")
        val bytes = store.bytes(asset.id) ?: return Pair(null, "图片数据缺失")
        if (bytes.isEmpty()) return Pair(null, "图片数据为空")
        if (bytes.size > MAX_EMBED_BYTES) {
            return Pair(null, "图片过大（${bytes.size / 1024}KB > 512KB），请压缩或改用引用插入")
        }
        return Pair(dataUriMarkdown(asset.name, asset.mime.orEmpty(), bytes), null)
    }
}
