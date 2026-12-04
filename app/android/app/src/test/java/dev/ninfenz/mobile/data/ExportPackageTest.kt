package dev.ninfenz.mobile.data

import java.nio.file.Files
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** B10 交付包信息：命名覆盖 title、封面复制、边车元数据；空包不写。 */
class ExportPackageTest {

    private fun draft(title: String) = buildJsonObject {
        put("schema", "nf-draft/1")
        put("id", "d_01")
        put("title", title)
        put("lang", "zh")
    }

    @Test
    fun applyTitleOnlyWhenNameGiven() {
        val pkg = ExportPackage(name = "  交付包  ")
        val titled = ExportPackageWriter.applyTitle(draft("原标题"), pkg)
        assertEquals("交付包", titled["title"]!!.jsonPrimitive.content)
        val untouched = ExportPackageWriter.applyTitle(draft("原标题"), ExportPackage(author = "A"))
        assertEquals("原标题", untouched["title"]!!.jsonPrimitive.content)
    }

    @Test
    fun writeCopiesCoverAndWritesSidecar() {
        val root = Files.createTempDirectory("nf-package").toFile()
        val store = AssetStore(root)
        val asset = store.putBytes("cover.png", "image/png", byteArrayOf(1, 2, 3)).first
        val outDir = java.io.File(root, "out")
        val file = ExportPackageWriter.write(
            root,
            outDir,
            ExportPackage(name = "包", author = "作者", description = "描述", coverAssetId = asset.id),
            "longform"
        )
        assertNotNull(file)
        assertTrue(java.io.File(outDir, "cover.png").isFile)
        val sidecar = kotlinx.serialization.json.Json.parseToJsonElement(file!!.readText()).jsonObject
        assertEquals("包", sidecar["name"]!!.jsonPrimitive.content)
        assertEquals("作者", sidecar["author"]!!.jsonPrimitive.content)
        assertEquals("描述", sidecar["description"]!!.jsonPrimitive.content)
        assertEquals("cover.png", sidecar["cover"]!!.jsonPrimitive.content)
    }

    @Test
    fun emptyPackageWritesNothing() {
        val root = Files.createTempDirectory("nf-package-empty").toFile()
        val outDir = java.io.File(root, "out")
        assertNull(ExportPackageWriter.write(root, outDir, ExportPackage(), "longform"))
        assertTrue(!java.io.File(outDir, "package.json").exists())
    }
}
