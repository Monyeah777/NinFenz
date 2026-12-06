package dev.ninfenz.mobile.data

import dev.ninfenz.mobile.FakeCoreBridge
import dev.ninfenz.mobile.core.CoreResponse
import java.io.File
import java.nio.file.Files
import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.put
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class RecipePreflightTest {

    private val hex = "a".repeat(64)

    private fun write(file: File, text: String) {
        file.parentFile.mkdirs()
        file.writeText(text, Charsets.UTF_8)
    }

    private fun pack(root: File): PackEntry {
        val dir = File(root, "pack")
        write(File(dir, "pipeline/main.nfg.json"), "{\"id\":\"g\"}")
        write(File(dir, "spec/main.nfspec.json"), "{\"id\":\"s\"}")
        write(File(dir, "modules/mod-x.json"), "{\"id\":\"mod-x\",\"title\":\"x\"}")
        return PackEntry("demo-pack", "1.0.0", "示例", "", 3, hex, dir)
    }

    private fun recipe(tree: String = hex, graph: String = hex, module: String = "mod-x"): kotlinx.serialization.json.JsonObject =
        Json.parseToJsonElement(
            "{\"schema\":\"nf-recipe/1\",\"id\":\"rcp-demo\",\"version\":\"1.0.0\",\"title\":\"演示\",\"form\":\"report\"," +
                "\"refs\":{\"pack\":{\"id\":\"demo-pack\",\"version\":\"1.0.0\",\"tree\":\"$tree\"}," +
                "\"graph\":{\"id\":\"g\",\"digest\":\"$graph\"},\"spec\":{\"id\":\"s\",\"digest\":\"$hex\"}," +
                "\"modules\":[{\"id\":\"$module\"}]},\"output_presets\":[\"md\"]}"
        ).jsonObject

    private fun bridge() = FakeCoreBridge()
        .enqueue(CoreResponse.ok(buildJsonObject { put("digest", hex) }))
        .enqueue(CoreResponse.ok(buildJsonObject { put("digest", hex) }))

    @Test
    fun allRefsResolve() = runBlocking {
        val root = Files.createTempDirectory("nf-recipe-ok").toFile()
        val rows = RecipePreflight.check(recipe(), listOf(pack(root)), bridge())
        assertTrue(rows.joinToString { it.id + "=" + it.ok }, rows.all { it.ok })
    }

    @Test
    fun missingPackStopsEarly() = runBlocking {
        val root = Files.createTempDirectory("nf-recipe-nopack").toFile()
        val rows = RecipePreflight.check(recipe(), emptyList(), bridge())
        val packRow = rows.first { it.id == "pack" }
        assertFalse(packRow.ok)
        assertTrue(packRow.fix.orEmpty().isNotBlank())
        assertFalse(rows.any { it.id == "graph" })
    }

    @Test
    fun treeAndDigestMismatchReported() = runBlocking {
        val root = Files.createTempDirectory("nf-recipe-mismatch").toFile()
        val rows = RecipePreflight.check(
            recipe(tree = "b".repeat(64), graph = "c".repeat(64)),
            listOf(pack(root)),
            bridge()
        )
        assertFalse(rows.first { it.id == "pack" }.ok)
        assertFalse(rows.first { it.id == "graph" }.ok)
    }

    @Test
    fun missingModuleHasFix() = runBlocking {
        val root = Files.createTempDirectory("nf-recipe-mod").toFile()
        val rows = RecipePreflight.check(recipe(module = "mod-missing"), listOf(pack(root)), bridge())
        val modules = rows.first { it.id == "modules" }
        assertFalse(modules.ok)
        assertTrue(modules.fix.orEmpty().contains("mod-missing"))
    }

    @Test
    fun noCoreFailsDigestRows() = runBlocking {
        val root = Files.createTempDirectory("nf-recipe-nocore").toFile()
        val rows = RecipePreflight.check(recipe(), listOf(pack(root)), null)
        assertFalse(rows.first { it.id == "graph" }.ok)
        assertFalse(rows.first { it.id == "spec" }.ok)
    }
}
