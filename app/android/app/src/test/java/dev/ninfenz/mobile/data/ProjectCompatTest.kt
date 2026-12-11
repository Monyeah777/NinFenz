package dev.ninfenz.mobile.data

import java.io.File
import java.nio.file.Files
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** D4 旧项目夹具：全部夹具必须能打开（100% 打开证据）；坏输入不静默。 */
class ProjectCompatTest {

    private fun fixtureDir(): File {
        val dir = File("src/../../../fixtures/legacy/project")
        if (dir.isDirectory) return dir
        return File("../fixtures/legacy/project")
    }

    @Test
    fun allLegacyFixturesOpen() {
        val dir = fixtureDir()
        assertTrue("缺 fixture 目录: " + dir.absolutePath, dir.isDirectory)
        val files = dir.listFiles { f -> f.isFile && f.name.endsWith(".json") }.orEmpty()
        assertTrue(files.isNotEmpty())
        files.forEach { file ->
            val (opened, failed) = ProjectCompat.open(file.readText(Charsets.UTF_8))
            assertNull(file.name + " 打开失败: " + failed, failed)
            assertNotNull(file.name, opened)
            assertTrue(file.name + " 标题为空", opened!!.project.title.isNotBlank())
        }
        assertEquals(files.size, files.count { ProjectCompat.open(it.readText()).first != null })
    }

    @Test
    fun normalizesSchemaPackAliasAndHistory() {
        val (opened, failed) = ProjectCompat.open(
            """{"id":"p1","title":"旧","refs":{"pack":{"id":"pk","version":"1.0.0"},
               "graph":{"id":"g","version":"1.0.0","digest":"${"1".repeat(64)}"},
               "spec":{"id":"s","version":"1.0.0","digest":"${"2".repeat(64)}"}},
               "status":"draft","review":{"state":"pending"}}"""
        )
        assertNull(failed)
        assertEquals("pk", opened!!.project.refs.basePackId)
        assertTrue(opened.notes.contains("补 schema"))
        assertTrue(opened.notes.contains("refs.pack → refs.base_pack"))
        assertTrue(opened.notes.contains("补 history"))
    }

    @Test
    fun badInputFailsLoudly() {
        assertNull(ProjectCompat.open("").first)
        assertNull(ProjectCompat.open("{not json").first)
        assertNotNull(ProjectCompat.open("{not json").second)
    }

    @Test
    fun stripsBomBeforeParsing() {
        val json = "{\"schema\":\"nf-project/1\",\"id\":\"p1\",\"title\":\"BOM\"," +
            "\"refs\":{\"base_pack\":{\"id\":\"pk\",\"version\":\"1.0.0\"}," +
            "\"graph\":{\"id\":\"g\",\"version\":\"1.0.0\",\"digest\":\"${"1".repeat(64)}\"}," +
            "\"spec\":{\"id\":\"s\",\"version\":\"1.0.0\",\"digest\":\"${"2".repeat(64)}\"}}," +
            "\"status\":\"draft\",\"review\":{\"state\":\"pending\"},\"history\":[]}"
        val (opened, failed) = ProjectCompat.open("﻿" + json)
        org.junit.Assert.assertNull(failed)
        org.junit.Assert.assertEquals("BOM", opened!!.project.title)
    }
}
