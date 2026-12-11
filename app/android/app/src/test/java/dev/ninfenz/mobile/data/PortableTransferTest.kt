package dev.ninfenz.mobile.data

import dev.ninfenz.mobile.core.CoreBridge
import dev.ninfenz.mobile.core.CoreResponse
import java.io.File
import java.nio.file.Files
import java.util.zip.ZipInputStream
import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

private val MANIFEST = "m".repeat(64)

/** 最小 core 模拟：export 回显清单；import 读 zip 的 portable.json 算冲突。 */
private class PortableFakeBridge : CoreBridge {
    override val backendName = "fake"
    override fun abiVersion() = "nf-app-core/1"
    var exportPayload: JsonObject? = null

    override suspend fun call(op: String, payload: JsonObject): CoreResponse = when (op) {
        "portable-export" -> {
            exportPayload = payload
            CoreResponse.ok(buildJsonObject {
                put("schema", "nf-portable-export/1")
                put("manifest_sha256", MANIFEST)
                put("zip_sha256", "z".repeat(64))
                put("portable", buildJsonObject {
                    put("schema", "nf-portable/1")
                    put("created_at", payload["created_at"] ?: kotlinx.serialization.json.JsonNull)
                    put("projects", payload["projects"] ?: JsonArray(emptyList()))
                    put("prefs", buildJsonObject { })
                    put("packs", JsonArray(emptyList()))
                    put("trust", kotlinx.serialization.json.JsonNull)
                    put("audit", kotlinx.serialization.json.JsonNull)
                    put("manifest_sha256", MANIFEST)
                })
            })
        }
        "portable-import" -> {
            val zip = File(payload["zip_path"]!!.jsonPrimitive.content)
            val portable = portableOf(zip)
            val ids = (portable["projects"] as? JsonArray).orEmpty().mapNotNull { element ->
                val path = (element as? JsonObject)?.get("path")?.jsonPrimitive?.content ?: return@mapNotNull null
                path.substringAfterLast('/').removeSuffix(".nfproject.json")
            }
            val existing = (payload["existing_ids"] as? JsonArray).orEmpty().mapNotNull { it.jsonPrimitive.content }
            val conflicts = ids.filter { it in existing }
            CoreResponse.ok(buildJsonObject {
                put("schema", "nf-portable-import/1")
                put("ok", true)
                put("projects", ids.size)
                put("conflicts", JsonArray(conflicts.map { kotlinx.serialization.json.JsonPrimitive(it) }))
                put("requires_choice", conflicts.isNotEmpty())
            })
        }
        else -> CoreResponse.failure("NF-E-003", "unexpected $op", "fix")
    }

    private fun portableOf(zip: File): JsonObject {
        ZipInputStream(zip.inputStream()).use { stream ->
            var entry = stream.nextEntry
            while (entry != null) {
                if (entry.name == "portable.json") {
                    return Json.parseToJsonElement(stream.readBytes().decodeToString()).jsonObject
                }
                entry = stream.nextEntry
            }
        }
        error("zip 缺 portable.json")
    }
}

private fun project(id: String, title: String) = """
    {"schema":"nf-project/1","id":"$id","title":"$title",
     "refs":{"base_pack":{"id":"pk-demo","version":"1.0.0","tree":"${"a".repeat(64)}"},
             "protocol":{"id":"protocol-demo","version":"1.0.0","digest":"${"a".repeat(64)}"},
             "graph":{"id":"graph-demo","version":"1.0.0","digest":"${"a".repeat(64)}"},
             "spec":{"id":"spec-demo","version":"1.0.0","digest":"${"a".repeat(64)}"}},
     "status":"draft","review":{"state":"pending"},"history":[]}
""".trimIndent()

class PortableTransferTest {
    private fun seedProject(root: File, id: String, body: String) {
        val dir = File(root, "projects").apply { mkdirs() }
        File(dir, "$id.nfproject.json").writeText(body, Charsets.UTF_8)
    }

    /** 构造一个 manifest 正确的便携 zip（projects 里的 sha256 按实际字节算）。 */
    private fun zip(
        root: File,
        files: Map<String, String>,
        packs: Map<String, String> = emptyMap()
    ): File {
        val entries = files.mapValues { it.value.toByteArray(Charsets.UTF_8) } + 
            packs.mapValues { it.value.toByteArray(Charsets.UTF_8) }
        val portable = buildJsonObject {
            put("schema", "nf-portable/1")
            put("created_at", "2026-12-03T00:00:00Z")
            put("projects", JsonArray(files.map { (path, text) ->
                val bytes = text.toByteArray(Charsets.UTF_8)
                buildJsonObject {
                    put("path", path)
                    put("sha256", PortableTransfer.sha256(bytes))
                    put("bytes", bytes.size)
                }
            }))
            put("prefs", buildJsonObject { })
            put("packs", JsonArray(packs.map { (path, bytes) ->
                buildJsonObject {
                    put("path", path)
                    put("sha256", PortableTransfer.sha256(bytes.toByteArray(Charsets.UTF_8)))
                    put("bytes", bytes.toByteArray(Charsets.UTF_8).size)
                }
            }))
            put("trust", kotlinx.serialization.json.JsonNull)
            put("audit", kotlinx.serialization.json.JsonNull)
            put("manifest_sha256", MANIFEST)
        }
        val all = entries + ("portable.json" to portable.toString().toByteArray(Charsets.UTF_8))
        val target = File(root, "incoming.zip")
        PortableTransfer.writeZip(target, all)
        return target
    }

    @Test
    fun exportSendsManifestAndZipContents() = runBlocking {
        val root = Files.createTempDirectory("nf-portable").toFile()
        seedProject(root, "proj-a", project("proj-a", "甲"))
        seedProject(root, "proj-b", project("proj-b", "乙"))
        File(root, "nf-prefs.json").writeText("""{"schema":"nf-prefs/1","revision":1}""")
        val bridge = PortableFakeBridge()
        val transfer = PortableTransfer(root, bridge, now = { 1_700_000_000_000L })

        val (result, failed) = transfer.export()
        assertNull(failed)
        assertNotNull(result)
        assertEquals(MANIFEST, result!!.manifestSha256)
        assertEquals(2, result.projects)
        assertTrue(result.zipPath!!.endsWith(".zip"))

        val payload = bridge.exportPayload!!
        assertEquals("2023-11-14T22:13:20Z", payload["created_at"]!!.jsonPrimitive.content)
        val projects = payload["projects"]!!.jsonArray
        assertEquals(2, projects.size)
        val first = projects[0].jsonObject
        val bytes = File(root, "projects/proj-a.nfproject.json").readBytes()
        assertEquals(PortableTransfer.sha256(bytes), first["sha256"]!!.jsonPrimitive.content)
        val contents = payload["contents"]!!.jsonArray
        assertEquals(2, contents.size)
        val hex = contents[0].jsonObject["data_hex"]!!.jsonPrimitive.content
        assertEquals(PortableTransfer.hex(bytes), hex)
    }

    @Test
    fun importSkipsExistingByDefaultAndOverwritesOnChoice() = runBlocking {
        val root = Files.createTempDirectory("nf-portable-2").toFile()
        seedProject(root, "proj-existing", project("proj-existing", "旧标题"))
        val zip = zip(root, mapOf(
            "projects/proj-existing.nfproject.json" to project("proj-existing", "新标题"),
            "projects/proj-new.nfproject.json" to project("proj-new", "全新")
        ))
        val transfer = PortableTransfer(root, PortableFakeBridge())

        val (preview, failed) = transfer.preview(zip)
        assertNull(failed)
        assertEquals(2, preview!!.projects)
        assertEquals(listOf("proj-existing"), preview.conflicts)

        val (first, firstFailed) = transfer.import(zip, overwrite = false)
        assertNull(firstFailed)
        assertEquals(1, first!!.imported)
        assertEquals(listOf("proj-existing"), first.skipped)
        assertTrue(File(root, "projects/proj-existing.nfproject.json").readText().contains("旧标题"))
        assertTrue(File(root, "projects/proj-new.nfproject.json").isFile)

        val (second, secondFailed) = transfer.import(zip, overwrite = true)
        assertNull(secondFailed)
        assertEquals(2, second!!.imported)
        assertEquals(listOf("proj-existing", "proj-new"), second.overwritten)
        assertTrue(File(root, "projects/proj-existing.nfproject.json").readText().contains("新标题"))
    }

    @Test
    fun importAppliesRemoteOnlyChangeUsingSyncBase() = runBlocking {
        val root = Files.createTempDirectory("nf-portable-merge").toFile()
        seedProject(root, "proj-sync", project("proj-sync", "旧标题"))
        val local = File(root, "projects/proj-sync.nfproject.json").readBytes()
        PortableBaseIndex(root).set("proj-sync", PortableTransfer.sha256(local))
        val zip = zip(root, mapOf(
            "projects/proj-sync.nfproject.json" to project("proj-sync", "远端新标题")
        ))
        val (result, failed) = PortableTransfer(root, PortableFakeBridge()).import(zip, overwrite = false)
        assertNull(failed)
        assertEquals("本地没改、远端改了 → 应自动应用，不必强制覆盖", 1, result!!.imported)
        assertTrue(File(root, "projects/proj-sync.nfproject.json").readText().contains("远端新标题"))
    }

    @Test
    fun importKeepsLocalOnlyChangeUsingSyncBase() = runBlocking {
        val root = Files.createTempDirectory("nf-portable-keep").toFile()
        seedProject(root, "proj-keep", project("proj-keep", "本地改过"))
        val remoteBaseline = project("proj-keep", "同步时的旧内容")
        PortableBaseIndex(root).set("proj-keep", PortableTransfer.sha256(remoteBaseline.toByteArray()))
        val zip = zip(root, mapOf(
            "projects/proj-keep.nfproject.json" to remoteBaseline
        ))
        val (result, failed) = PortableTransfer(root, PortableFakeBridge()).import(zip, overwrite = true)
        assertNull(failed)
        assertEquals(0, result!!.imported)
        assertEquals(listOf("proj-keep"), result.skipped)
        assertTrue("远端没变，本地改动不能被覆盖", File(root, "projects/proj-keep.nfproject.json").readText().contains("本地改过"))
    }

    @Test
    fun tamperedZipFailsBeforeWriting() = runBlocking {
        val root = Files.createTempDirectory("nf-portable-3").toFile()
        seedProject(root, "proj-a", project("proj-a", "甲"))
        val good = zip(root, mapOf("projects/proj-a.nfproject.json" to project("proj-a", "乙")))
        // 篡改项目字节（manifest 里的 sha 不再匹配）
        val tampered = mutableMapOf<String, ByteArray>()
        ZipInputStream(good.inputStream()).use { stream ->
            var entry = stream.nextEntry
            while (entry != null) {
                tampered[entry.name] = stream.readBytes()
                entry = stream.nextEntry
            }
        }
        tampered["projects/proj-a.nfproject.json"] = project("proj-a", "被篡改").toByteArray()
        val bad = File(root, "bad.zip")
        PortableTransfer.writeZip(bad, tampered)

        val (result, failed) = PortableTransfer(root, PortableFakeBridge()).import(bad, overwrite = true)
        assertNull(result)
        assertTrue(failed!!.contains("摘要不符"))
        assertTrue(File(root, "projects/proj-a.nfproject.json").readText().contains("甲"))
    }

    @Test
    fun exportIncludesInstalledPacks() = runBlocking {
        val root = Files.createTempDirectory("nf-portable-packs").toFile()
        seedProject(root, "proj-a", project("proj-a", "甲"))
        val packDir = File(root, "library/packs/pk-demo/1.0.0").apply { mkdirs() }
        File(packDir, "nf-pack.json").writeText("""{"schema":"nf-pack/1","id":"pk-demo","version":"1.0.0"}""")

        val bridge = PortableFakeBridge()
        PortableTransfer(root, bridge, now = { 1_700_000_000_000L }).export()

        val payload = bridge.exportPayload!!
        val packs = payload["packs"]!!.jsonArray
        assertEquals(1, packs.size)
        val path = packs[0].jsonObject["path"]!!.jsonPrimitive.content
        assertEquals("packs/pk-demo/1.0.0/nf-pack.json", path)
        val contents = payload["contents"]!!.jsonArray.map { it.jsonObject["path"]!!.jsonPrimitive.content }
        assertTrue(path in contents)
    }

    @Test
    fun importRestoresPackFilesWithoutOverwrite() = runBlocking {
        val root = Files.createTempDirectory("nf-portable-packs-import").toFile()
        val packPath = "packs/pk-demo/1.0.0/nf-pack.json"
        val existing = File(root, packPath).apply { parentFile!!.mkdirs() }
        existing.writeText("old")
        val zip = zip(
            root,
            mapOf("projects/proj-a.nfproject.json" to project("proj-a", "甲")),
            packs = mapOf(packPath to """{"schema":"nf-pack/1","id":"pk-demo","version":"1.0.0"}""")
        )
        val (result, failed) = PortableTransfer(root, PortableFakeBridge()).import(zip, overwrite = true)
        assertNull(failed)
        assertEquals(1, result!!.imported)
        assertEquals(0, result.packFilesRestored)
        assertEquals("old", existing.readText())

        val freshRoot = Files.createTempDirectory("nf-portable-packs-fresh").toFile()
        val zip2 = zip(freshRoot, mapOf("projects/proj-a.nfproject.json" to project("proj-a", "甲")),
            packs = mapOf(packPath to """{"schema":"nf-pack/1","id":"pk-demo","version":"1.0.0"}"""))
        val (result2, failed2) = PortableTransfer(freshRoot, PortableFakeBridge()).import(zip2, overwrite = true)
        assertNull(failed2)
        assertEquals(1, result2!!.packFilesRestored)
        assertTrue(File(freshRoot, packPath).isFile)
    }
}
