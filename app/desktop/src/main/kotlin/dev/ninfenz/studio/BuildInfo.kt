package dev.ninfenz.studio

import java.util.Properties

/** 版本来自 app/version.properties，构建时复制到 resources 根。 */
object BuildInfo {
    private val props: Properties by lazy {
        val loaded = Properties()
        BuildInfo::class.java.getResourceAsStream("/version.properties")?.use { loaded.load(it.reader(Charsets.UTF_8)) }
        loaded
    }

    val version: String get() = props.getProperty("product.version", "0.0.0")
    val preview: String get() = props.getProperty("product.preview", "")
    val display: String get() = if (preview.isBlank()) version else version + "-" + preview
}
