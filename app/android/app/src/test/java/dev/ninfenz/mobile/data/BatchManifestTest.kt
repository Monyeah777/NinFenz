package dev.ninfenz.mobile.data

import java.nio.file.Files
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.int
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

/** 批量清单：一批产物的摘要必须逐个登记（真机曾出现"8 个文件、清单只剩最后 1 个"）。 */
class BatchManifestTest {

    @Test
    fun listsEveryFileWithDigest() {
        val dir = Files.createTempDirectory("nf-batch").toFile()
        val a = dir.resolve("result.md").apply { writeText("# 标题\n") }
        val b = dir.resolve("result.docx").apply { writeText("docx-bytes") }
        val json = Json.parseToJsonElement(BatchManifest.toJson(listOf(a, b))).jsonObject
        assertEquals("nf-batch-manifest/1", json["schema"]!!.jsonPrimitive.content)
        assertEquals(2, json["count"]!!.jsonPrimitive.int)
        val names = json["files"]!!.jsonArray.map { it.jsonObject["name"]!!.jsonPrimitive.content }
        assertEquals(listOf("result.docx", "result.md"), names.sorted())
        val md = json["files"]!!.jsonArray.first { it.jsonObject["name"]!!.jsonPrimitive.content == "result.md" }.jsonObject
        assertEquals(64, md["sha256"]!!.jsonPrimitive.content.length)
        assertEquals(a.length(), md["bytes"]!!.jsonPrimitive.int.toLong())
    }

    @Test
    fun writePutsManifestNextToFiles() {
        val dir = Files.createTempDirectory("nf-batch2").toFile()
        val f = dir.resolve("result.md").apply { writeText("x") }
        val written = BatchManifest.write(dir, listOf(f))
        assertTrue(written.isFile)
        assertEquals("batch-manifest.json", written.name)
        assertTrue(written.readText().contains("result.md"))
    }
}
