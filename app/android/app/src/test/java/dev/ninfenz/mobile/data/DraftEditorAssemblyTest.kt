package dev.ninfenz.mobile.data

import dev.ninfenz.mobile.core.CoreBridge
import dev.ninfenz.mobile.core.CoreResponse
import java.nio.file.Files
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** 内存版 core：quick-assemble 与 export。 */
private class AssemblyFakeBridge(private val failAssemble: Boolean = false) : CoreBridge {
    override val backendName = "fake"
    override fun abiVersion() = "nf-app-core/1"
    val calls = mutableListOf<String>()

    override suspend fun call(op: String, payload: JsonObject): CoreResponse {
        calls += op
        return when (op) {
            "quick-assemble" -> if (failAssemble) {
                CoreResponse.failure("NF-ASM-002", "装配失败", "fix")
            } else {
                CoreResponse.ok(buildJsonObject { put("markdown", "# 成品\n\n正文") })
            }
            "export-preset" -> CoreResponse.ok(
                buildJsonObject {
                    put("schema", "nf-export-preset/1")
                    put("preset", "longform")
                    put("manifest", "/tmp/preset.manifest.json")
                }
            )
            "export" -> CoreResponse.ok(
                buildJsonObject {
                    put("schema", "nf-export-manifest/1")
                    // files 非空才是「真的产出了文件」；空数组现在会被 session 判成导出失败。
                    put("files", JsonArray(listOf(buildJsonObject {
                        put("name", "result.md")
                        put("sha256", "0".repeat(64))
                        put("bytes", 1)
                    })))
                }
            )
            else -> CoreResponse.failure("NF-E-003", "unknown op $op", "fix")
        }
    }
}

class DraftEditorAssemblyTest {
    private fun fixture(fail: Boolean = false): Triple<DraftStore, EditorRecoveryStore, AssemblyFakeBridge> {
        val dir = Files.createTempDirectory("nf-assembly").toFile()
        val bridge = AssemblyFakeBridge(fail)
        val store = DraftStore(dir, bridge)
        store.save(
            buildJsonObject {
                put("schema", "nf-draft/1"); put("id", "d_asm"); put("title", "成品草稿")
                put("lang", "zh")
                put("blocks", JsonArray(listOf(
                    buildJsonObject { put("id", "b_01"); put("type", "paragraph"); put("text", "第一段") }
                )))
                put("digest", "0".repeat(64))
            }
        )
        return Triple(store, EditorRecoveryStore(dir), bridge)
    }

    private fun sessionOf(store: DraftStore, recovery: EditorRecoveryStore): DraftEditorSession {
        val session = DraftEditorSession(
            store,
            recovery,
            CoroutineScope(Dispatchers.Unconfined),
            debounceMs = 0,
            journalDispatcher = Dispatchers.Unconfined
        )
        assertTrue(session.open("d_asm"))
        return session
    }

    @Test
    fun assemblePreviewReturnsMarkdown() = runBlocking {
        val (store, recovery, bridge) = fixture()
        val session = sessionOf(store, recovery)
        val (markdown, error) = session.assemblePreview()
        assertNull(error)
        assertEquals("# 成品\n\n正文", markdown)
        assertTrue(bridge.calls.contains("quick-assemble"))
    }

    @Test
    fun assembleFailureKeepsDraft() = runBlocking {
        val (store, recovery, _) = fixture(fail = true)
        val session = sessionOf(store, recovery)
        val (markdown, error) = session.assemblePreview()
        assertNull(markdown)
        assertNotNull(error)
        assertEquals(1, store.load("d_asm")!!["blocks"]!!.let { (it as JsonArray).size })
    }

    @Test
    fun exportPresetReturnsManifest() = runBlocking {
        val (store, recovery, bridge) = fixture()
        val session = sessionOf(store, recovery)
        val out = Files.createTempDirectory("nf-preset").toFile()
        val (manifest, error) = session.exportPreset("longform", out)
        assertNull(error)
        assertEquals("/tmp/preset.manifest.json", manifest)
        assertTrue(bridge.calls.contains("export-preset"))
    }

    @Test
    fun exportWritesThroughCoreAndReturnsDir() = runBlocking {
        val (store, recovery, bridge) = fixture()
        val session = sessionOf(store, recovery)
        val out = Files.createTempDirectory("nf-export").toFile()
        val (dir, error) = session.exportMarkdown(out)
        assertNull(error)
        assertEquals(out.absolutePath, dir)
        assertTrue(bridge.calls.contains("export"))
        assertTrue(out.isDirectory)
    }
}
