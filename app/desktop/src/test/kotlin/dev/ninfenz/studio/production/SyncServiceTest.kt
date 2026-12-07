package dev.ninfenz.studio.production

import dev.ninfenz.studio.core.CoreBridgeJna
import dev.ninfenz.studio.core.J
import kotlinx.coroutines.runBlocking
import org.junit.Assert.assertTrue
import org.junit.Assume.assumeTrue
import org.junit.Test
import java.io.File
import java.nio.file.Files

class SyncServiceTest {
    @Test
    fun exportInspectImportAndConflict() = runBlocking {
        assumeTrue("nf_app_core.dll 不在场，跳过", CoreBridgeJna.locateDll() != null)
        val root = Files.createTempDirectory("nf-sync-src-").toFile()
        root.resolve("p_demo.nfproject.json").writeText(
            """{"schema":"nf-project/1","id":"p_demo","title":"Demo"}""",
            Charsets.UTF_8
        )
        root.resolve("drafts").mkdirs()
        root.resolve("drafts/d1.json").writeText(
            """{"schema":"nf-draft/1","id":"d1","blocks":[{"id":"b1","type":"paragraph","text":"source"}]}""",
            Charsets.UTF_8
        )
        root.resolve("assets").mkdirs()
        root.resolve("assets/note.txt").writeText("hello", Charsets.UTF_8)

        val out = root.resolve("bundle")
        val service = SyncService(CoreBridgeJna())
        val exported = service.export(root, out)
        assertTrue(exported.error?.message ?: "export failed", exported.ok)
        assertTrue(File(out, "sync.json").isFile)
        assertTrue(File(out, "manifest.json").isFile)
        assertTrue(File(out, "objects").isDirectory)
        assertTrue(File(root, "sync-state.json").isFile)
        val stateDoc = J.parseObject(File(root, "sync-state.json").readText(Charsets.UTF_8), "nf-sync-state")
        assertTrue("base_digest 应是项目摘要", (J.optString(stateDoc, "base_digest") ?: "").length == 64)

        val out2 = root.resolve("bundle2")
        val second = service.export(root, out2)
        assertTrue(second.error?.message ?: "second export failed", second.ok)
        assertTrue("无变更时 bundle 对象应为 0", (second.resultObject()?.get("objects")?.toString() ?: "0") == "0")

        root.resolve("drafts/d1.json").writeText(
            """{"schema":"nf-draft/1","id":"d1","blocks":[{"id":"b1","type":"paragraph","text":"changed"}]}""",
            Charsets.UTF_8
        )
        val out3 = root.resolve("bundle3")
        val third = service.export(root, out3)
        assertTrue(third.error?.message ?: "third export failed", third.ok)
        assertTrue("仅变更 draft 应只有 1 个对象", (third.resultObject()?.get("objects")?.toString() ?: "0") == "1")

        val inspected = service.inspect(out)
        assertTrue(inspected.error?.message ?: "inspect failed", inspected.ok)

        val target = Files.createTempDirectory("nf-sync-target-").toFile()
        val imported = service.importBundle(out, target)
        assertTrue(imported.error?.message ?: "import failed", imported.ok)
        assertTrue(target.listFiles { f -> f.name.endsWith(".nfproject.json") }!!.isNotEmpty())
        assertTrue(File(target, "drafts/d1.json").isFile)
        assertTrue(File(target, "assets").listFiles()!!.isNotEmpty())

        File(root, "drafts/d1.json").writeText(
            """{"schema":"nf-draft/1","id":"d1","blocks":[{"id":"b1","type":"paragraph","text":"source change"}]}""",
            Charsets.UTF_8
        )
        val conflictBundle = root.resolve("bundle-conflict")
        assertTrue(service.export(root, conflictBundle).ok)
        File(target, "drafts/d1.json").writeText(
            """{"schema":"nf-draft/1","id":"d1","blocks":[{"id":"b1","type":"paragraph","text":"local change"}]}""",
            Charsets.UTF_8
        )
        val conflicted = service.importBundle(conflictBundle, target)
        assertTrue("同 id 两边不同应冲突", J.optBool(conflicted.resultObject()!!, "ok") == false)
        assertTrue(File(target, "drafts/d1.json").readText(Charsets.UTF_8).contains("local change"))
        val views = service.conflictViews(conflicted)
        assertTrue("冲突应可展示", views.isNotEmpty())
        assertTrue(views.any { view -> view.blocks.any { it.base.isNotBlank() && it.local.contains("local change") && it.remote.contains("source change") } })

        val remoteWins = service.importBundle(conflictBundle, target, "remote")
        assertTrue(remoteWins.error?.message ?: "remote resolution failed", remoteWins.ok)
        assertTrue(File(target, "drafts/d1.json").readText(Charsets.UTF_8).contains("source change"))

        File(target, "drafts/d1.json").writeText(
            """{"schema":"nf-draft/1","id":"d1","blocks":[{"id":"b1","type":"paragraph","text":"local only"}]}""",
            Charsets.UTF_8
        )
        val localWins = service.importBundle(conflictBundle, target, "local")
        assertTrue(localWins.error?.message ?: "local resolution failed", localWins.ok)
        assertTrue(File(target, "drafts/d1.json").readText(Charsets.UTF_8).contains("local only"))

        File(root, "drafts/d1.json").writeText(
            """{"schema":"nf-draft/1","id":"d1","blocks":[{"id":"b1","type":"paragraph","text":"source again"}]}""",
            Charsets.UTF_8
        )
        val conflictBundle2 = root.resolve("bundle-conflict-2")
        assertTrue(service.export(root, conflictBundle2).ok)
        File(target, "drafts/d1.json").writeText(
            """{"schema":"nf-draft/1","id":"d1","blocks":[{"id":"b1","type":"paragraph","text":"local again"}]}""",
            Charsets.UTF_8
        )
        val perObject = service.importBundle(conflictBundle2, target, choices = mapOf("draft:d1" to "remote"))
        assertTrue(perObject.error?.message ?: "per-object resolution failed", perObject.ok)
        assertTrue(File(target, "drafts/d1.json").readText(Charsets.UTF_8).contains("source again"))

        root.resolve("drafts/d1.json").delete()
        val deleteBundle = root.resolve("bundle-delete")
        val deletedExport = service.export(root, deleteBundle)
        assertTrue(deletedExport.error?.message ?: "delete export failed", deletedExport.ok)
        assertTrue("删除应产生 tombstone", (deletedExport.resultObject()?.get("tombstones")?.toString() ?: "0") == "1")
        val deletedImport = service.importBundle(deleteBundle, target)
        assertTrue(deletedImport.error?.message ?: "delete import failed", deletedImport.ok)
        assertTrue("目标 draft 应被删除", !File(target, "drafts/d1.json").exists())

        File(target, "drafts/d1.json").writeText(
            """{"schema":"nf-draft/1","id":"d1","blocks":[{"id":"b1","type":"paragraph","text":"edited after delete"}]}""",
            Charsets.UTF_8
        )
        val guarded = service.importBundle(deleteBundle, target)
        assertTrue("删除/编辑冲突应返回冲突结果", guarded.ok)
        assertTrue("删除/编辑冲突不得自动删除", J.optBool(guarded.resultObject()!!, "ok") == false)
        assertTrue("删除冲突应可展示", (guarded.resultObject()!!["delete_conflicts"] as? kotlinx.serialization.json.JsonArray)?.size == 1)
        assertTrue("本地编辑不能被墓碑删除", File(target, "drafts/d1.json").isFile)

        val keepOne = service.importBundle(deleteBundle, target, deleteChoices = mapOf("draft:d1" to "keep"))
        assertTrue(keepOne.error?.message ?: "keep one failed", keepOne.ok)
        assertTrue("逐对象保留本地后 draft 仍在", File(target, "drafts/d1.json").isFile)

        val confirmDelete = service.importBundle(deleteBundle, target, deleteChoices = mapOf("draft:d1" to "delete"))
        assertTrue(confirmDelete.error?.message ?: "confirm delete failed", confirmDelete.ok)
        assertTrue("逐对象确认删除后 draft 应消失", !File(target, "drafts/d1.json").exists())

        val objectFile = File(out, "objects").listFiles()!!.first()
        objectFile.writeText("tampered", Charsets.UTF_8)
        assertTrue(!service.inspect(out).ok)
    }
    @Test
    fun zipRoundtrip() = runBlocking {
        assumeTrue("nf_app_core.dll 不在场，跳过", CoreBridgeJna.locateDll() != null)
        val root = Files.createTempDirectory("nf-sync-zip-src-").toFile()
        root.resolve("p_demo.nfproject.json").writeText(
            """{"schema":"nf-project/1","id":"p_demo","title":"Demo"}""",
            Charsets.UTF_8
        )
        root.resolve("drafts").mkdirs()
        root.resolve("drafts/d1.json").writeText(
            """{"schema":"nf-draft/1","id":"d1","blocks":[]}""",
            Charsets.UTF_8
        )
        root.resolve("assets").mkdirs()
        root.resolve("assets/note.txt").writeText("hello", Charsets.UTF_8)
        val service = SyncService(CoreBridgeJna())
        val zipPath = root.resolve("bundle.zip")
        val zipExport = service.export(root, zipPath, zip = true)
        assertTrue(zipExport.error?.message ?: "zip export failed", zipExport.ok)
        assertTrue("zip 应生成", zipPath.isFile)
        assertTrue("zip 应可校验", service.inspect(zipPath).ok)
        val target = Files.createTempDirectory("nf-sync-zip-target-").toFile()
        val zipImport = service.importBundle(zipPath, target)
        assertTrue(zipImport.error?.message ?: "zip import failed", zipImport.ok)
        assertTrue(File(target, "drafts/d1.json").isFile)
    }

    @Test
    fun importsRealAndroidExportFixture() = runBlocking {
        assumeTrue("nf_app_core.dll 不在场，跳过", CoreBridgeJna.locateDll() != null)
        val repo = java.nio.file.Path.of(System.getProperty("user.dir")).toAbsolutePath().normalize()
        val zip = repo.resolve("../fixtures/sync/android-export-2026-12-07.zip").normalize().toFile()
        assumeTrue("android sync fixture 不在场，跳过", zip.isFile)
        val service = SyncService(CoreBridgeJna())
        assertTrue("fixture 应可校验", service.inspect(zip).ok)
        val target = Files.createTempDirectory("nf-android-import-").toFile()
        val imported = service.importBundle(zip, target)
        assertTrue(imported.error?.message ?: "android zip import failed", imported.ok)
        assertTrue(File(target, "demo-project.nfproject.json").isFile)
    }

    @Test
    fun writesModifiedBundleForAndroidWhenRequested() = runBlocking {
        val outPath = System.getenv("NF_SYNC_EXPORT_PATH") ?: return@runBlocking
        assumeTrue("nf_app_core.dll 不在场，跳过", CoreBridgeJna.locateDll() != null)
        val repo = java.nio.file.Path.of(System.getProperty("user.dir")).toAbsolutePath().normalize()
        val fixture = repo.resolve("../fixtures/sync/android-export-2026-12-07.zip").normalize().toFile()
        assumeTrue("android fixture 不在场，跳过", fixture.isFile)
        val service = SyncService(CoreBridgeJna())
        val projectDir = Files.createTempDirectory("nf-desktop-roundtrip-").toFile()
        val imported = service.importBundle(fixture, projectDir)
        assertTrue(imported.error?.message ?: "fixture import failed", imported.ok)
        val draftFile = projectDir.resolve("drafts").walkTopDown().first { it.isFile && it.extension == "json" }
        val draft = kotlinx.serialization.json.Json.parseToJsonElement(draftFile.readText(Charsets.UTF_8)) as kotlinx.serialization.json.JsonObject
        val blocks = (draft["blocks"] as? kotlinx.serialization.json.JsonArray)?.map { block ->
            val obj = block as kotlinx.serialization.json.JsonObject
            kotlinx.serialization.json.JsonObject(obj + mapOf("text" to kotlinx.serialization.json.JsonPrimitive("desktop edit")))
        } ?: emptyList()
        draftFile.writeText(
            kotlinx.serialization.json.JsonObject(draft + mapOf("blocks" to kotlinx.serialization.json.JsonArray(blocks))).toString(),
            Charsets.UTF_8
        )
        File(projectDir, "sync-state.json").delete()
        File(projectDir, "sync-base.json").delete()
        val out = File(outPath)
        out.delete()
        val exported = service.export(projectDir, out, zip = true)
        assertTrue(exported.error?.message ?: "desktop export failed", exported.ok)
        assertTrue("desktop export zip 应生成", out.isFile)
    }

    @Test
    fun concurrentDifferentBlocksAutoMerge() = runBlocking {
        assumeTrue("nf_app_core.dll 不在场，跳过", CoreBridgeJna.locateDll() != null)
        val root = Files.createTempDirectory("nf-concurrent-src-").toFile()
        root.resolve("p_demo.nfproject.json").writeText(
            """{"schema":"nf-project/1","id":"p_demo","title":"Concurrent"}""",
            Charsets.UTF_8
        )
        root.resolve("drafts").mkdirs()
        root.resolve("drafts/d1.json").writeText(
            """{"schema":"nf-draft/1","id":"d1","blocks":[{"id":"b1","type":"paragraph","text":"A"},{"id":"b2","type":"paragraph","text":"B"}]}""",
            Charsets.UTF_8
        )
        val service = SyncService(CoreBridgeJna())
        val first = root.resolve("first.zip")
        assertTrue(service.export(root, first, zip = true).ok)
        val target = Files.createTempDirectory("nf-concurrent-target-").toFile()
        assertTrue(service.importBundle(first, target).ok)

        root.resolve("drafts/d1.json").writeText(
            """{"schema":"nf-draft/1","id":"d1","blocks":[{"id":"b1","type":"paragraph","text":"A2"},{"id":"b2","type":"paragraph","text":"B"}]}""",
            Charsets.UTF_8
        )
        target.resolve("drafts/d1.json").writeText(
            """{"schema":"nf-draft/1","id":"d1","blocks":[{"id":"b1","type":"paragraph","text":"A"},{"id":"b2","type":"paragraph","text":"B2"}]}""",
            Charsets.UTF_8
        )
        val second = root.resolve("second.zip")
        assertTrue(service.export(root, second, zip = true).ok)
        val merged = service.importBundle(second, target)
        assertTrue(merged.error?.message ?: "concurrent merge failed", merged.ok)
        val text = target.resolve("drafts/d1.json").readText(Charsets.UTF_8)
        assertTrue("应合并 b1=A2", text.contains("A2"))
        assertTrue("应合并 b2=B2", text.contains("B2"))
    }

    @Test
    fun manualMergedLocalBlockWins() = runBlocking {
        assumeTrue("nf_app_core.dll 不在场，跳过", CoreBridgeJna.locateDll() != null)
        val root = Files.createTempDirectory("nf-merge-src-").toFile()
        root.resolve("p_demo.nfproject.json").writeText(
            """{"schema":"nf-project/1","id":"p_demo","title":"Merge"}""", Charsets.UTF_8
        )
        root.resolve("drafts").mkdirs()
        root.resolve("drafts/d1.json").writeText(
            """{"schema":"nf-draft/1","id":"d1","blocks":[{"id":"b1","type":"paragraph","text":"B"}]}""", Charsets.UTF_8
        )
        val service = SyncService(CoreBridgeJna())
        val first = root.resolve("first.zip")
        assertTrue(service.export(root, first, zip = true).ok)
        val target = Files.createTempDirectory("nf-merge-target-").toFile()
        assertTrue(service.importBundle(first, target).ok)
        root.resolve("drafts/d1.json").writeText(
            """{"schema":"nf-draft/1","id":"d1","blocks":[{"id":"b1","type":"paragraph","text":"R"}]}""", Charsets.UTF_8
        )
        target.resolve("drafts/d1.json").writeText(
            """{"schema":"nf-draft/1","id":"d1","blocks":[{"id":"b1","type":"paragraph","text":"L"}]}""", Charsets.UTF_8
        )
        val conflictZip = root.resolve("conflict.zip")
        assertTrue(service.export(root, conflictZip, zip = true).ok)
        assertTrue(service.editLocalDraftBlock(target, "d1", "b1", "MERGED").ok)
        val merged = service.importBundle(conflictZip, target, resolution = "local")
        assertTrue(merged.error?.message ?: "manual merge failed", merged.ok)
        assertTrue(target.resolve("drafts/d1.json").readText(Charsets.UTF_8).contains("MERGED"))
    }

}
