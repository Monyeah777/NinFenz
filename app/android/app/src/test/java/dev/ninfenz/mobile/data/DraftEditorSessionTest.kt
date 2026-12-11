package dev.ninfenz.mobile.data

import dev.ninfenz.mobile.core.CoreBridge
import dev.ninfenz.mobile.core.CoreResponse
import java.nio.file.Files
import java.security.MessageDigest
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** 内存版 core：按 draft-block-op 的语义改块并重算 digest（只为本测试的确定性）。 */
private class EditorFakeBridge : CoreBridge {
    override val backendName = "fake"
    override fun abiVersion() = "nf-app-core/1"
    val calls = mutableListOf<String>()

    /** 测试可改装配稿，用于覆盖「锚点命中 → 就近插入」与「未命中 → 退回文末」两条路径。 */
    var assembleMarkdown: String = "# 测试正文"
    var assemblePlacements: kotlinx.serialization.json.JsonArray? = null
    var specSlotIds: List<String> = emptyList()

    /** 模拟 core「成功但一个文件都没产出」的响应。 */
    var emptyExportFiles = false

    override suspend fun call(op: String, payload: JsonObject): CoreResponse {
        calls += op
        return when (op) {
            "draft-create" -> CoreResponse.ok(seed())
            "draft-block-op" -> CoreResponse.ok(blockOp(payload))
            "quick-assemble" -> CoreResponse.ok(buildJsonObject {
                put("schema", "nf-quick-assemble/1")
                put("markdown", assembleMarkdown)
                assemblePlacements?.let { put("placements", it) }
            })
            "draft-to-spec" -> CoreResponse.ok(buildJsonObject {
                put("schema", "nf-md-spec/1")
                put("slots", kotlinx.serialization.json.JsonArray(
                    specSlotIds.map { buildJsonObject { put("id", it) } }
                ))
            })
            "export" -> {
                val dir = java.io.File(payload["out_dir"]!!.jsonPrimitive.content).apply { mkdirs() }
                val markdown = payload["markdown"]!!.jsonPrimitive.content
                if (emptyExportFiles) {
                    CoreResponse.ok(buildJsonObject {
                        put("schema", "nf-export-manifest/1")
                        put("format", "md")
                        put("files", JsonArray(emptyList()))
                    })
                } else {
                    java.io.File(dir, "result.md").writeText(markdown)
                    CoreResponse.ok(buildJsonObject {
                        put("schema", "nf-export-manifest/1")
                        put("format", "md")
                        put("files", JsonArray(listOf(buildJsonObject {
                            put("name", "result.md")
                            put("sha256", "0".repeat(64))
                            put("bytes", markdown.toByteArray(Charsets.UTF_8).size)
                        })))
                    })
                }
            }
            "canonical" -> {
                val value = payload["value"]!!.jsonObject
                val digest = MessageDigest.getInstance("SHA-256")
                    .digest(value.toString().toByteArray())
                    .joinToString("") { "%02x".format(it) }
                CoreResponse.ok(buildJsonObject { put("digest", digest); put("canonical", value.toString()) })
            }
            else -> CoreResponse.failure("NF-E-003", "unknown op $op", "fix")
        }
    }

    private fun seed(): JsonObject = buildJsonObject {
        put("schema", "nf-draft/1")
        put("id", "d_test")
        put("title", "测试草稿")
        put("lang", "zh")
        put("blocks", JsonArray(listOf(block("b_01", "paragraph", "第一段"), block("b_02", "heading", "第二章", level = 2))))
        put("digest", "0".repeat(64))
    }

    private fun block(id: String, type: String, text: String, level: Int? = null): JsonObject = buildJsonObject {
        put("id", id)
        put("type", type)
        put("text", text)
        if (level != null) put("level", level)
    }

    private fun blockOp(payload: JsonObject): JsonObject {
        val op = payload["op"]!!.jsonPrimitive.content
        val draft = payload["draft"]!!.jsonObject
        val blocks = draft["blocks"]!!.jsonArray.map { it.jsonObject }.toMutableList()
        when (op) {
            "insert" -> {
                val incoming = payload["block"]!!.jsonObject
                val id = incoming["id"]?.jsonPrimitive?.content ?: "b_99"
                assertTrue("duplicate id", blocks.none { it["id"]?.jsonPrimitive?.content == id })
                val index = payload["index"]?.jsonPrimitive?.content?.toIntOrNull()?.coerceIn(0, blocks.size) ?: blocks.size
                blocks.add(index, incoming)
            }
            "update" -> {
                val id = payload["block_id"]!!.jsonPrimitive.content
                val pos = blocks.indexOfFirst { it["id"]?.jsonPrimitive?.content == id }
                assertTrue("missing block $id", pos >= 0)
                val incoming = payload["block"]!!.jsonObject.toMutableMap()
                incoming["id"] = JsonPrimitive(id)
                blocks[pos] = JsonObject(incoming)
            }
            "delete" -> {
                val id = payload["block_id"]!!.jsonPrimitive.content
                val pos = blocks.indexOfFirst { it["id"]?.jsonPrimitive?.content == id }
                assertTrue("missing block $id", pos >= 0)
                assertTrue("draft must keep one block", blocks.size > 1)
                blocks.removeAt(pos)
            }
            "move" -> {
                val id = payload["block_id"]!!.jsonPrimitive.content
                val pos = blocks.indexOfFirst { it["id"]?.jsonPrimitive?.content == id }
                assertTrue("missing block $id", pos >= 0)
                val item = blocks.removeAt(pos)
                val to = payload["index"]!!.jsonPrimitive.content.toInt().coerceIn(0, blocks.size)
                blocks.add(to, item)
            }
            else -> error("unknown op $op")
        }
        val next = JsonObject(
            draft.toMutableMap().apply {
                this["blocks"] = JsonArray(blocks)
                remove("digest")
            }
        )
        val digest = MessageDigest.getInstance("SHA-256")
            .digest(next.toString().toByteArray(Charsets.UTF_8))
            .joinToString("") { "%02x".format(it) }
        return JsonObject(next.toMutableMap().apply { this["digest"] = JsonPrimitive(digest) })
    }
}

class DraftEditorSessionTest {
    private fun fixture(): Triple<DraftStore, EditorRecoveryStore, EditorFakeBridge> {
        val dir = Files.createTempDirectory("nf-editor").toFile()
        val bridge = EditorFakeBridge()
        return Triple(DraftStore(dir, bridge), EditorRecoveryStore(dir), bridge)
    }

    private fun seedDraft(store: DraftStore) = buildJsonObject {
        put("schema", "nf-draft/1")
        put("id", "d_test")
        put("title", "测试草稿")
        put("lang", "zh")
        put("blocks", JsonArray(listOf(
            buildJsonObject { put("id", "b_01"); put("type", "paragraph"); put("text", "第一段") },
            buildJsonObject { put("id", "b_02"); put("type", "heading"); put("text", "第二章"); put("level", 2) }
        )))
        put("digest", "0".repeat(64))
    }.also { store.save(it) }

    private fun sessionOf(
        store: DraftStore,
        recovery: EditorRecoveryStore,
        debounce: Long = 0
    ): DraftEditorSession {
        val session = DraftEditorSession(
            store,
            recovery,
            CoroutineScope(Dispatchers.Unconfined),
            debounceMs = debounce,
            journalDispatcher = Dispatchers.Unconfined
        )
        assertTrue(session.open("d_test"))
        return session
    }

    @Test
    fun openLoadsDraft() {
        val (store, recovery, _) = fixture()
        seedDraft(store)
        val session = sessionOf(store, recovery)
        val state = session.state.value!!
        assertEquals("测试草稿", state.title)
        assertEquals(2, state.blocks.size)
        assertEquals(EditorSaveState.Clean, state.save)
        assertFalse(state.canUndo)
    }

    @Test
    fun textEditFlushesAndRecomputesDigest() = runBlocking {
        val (store, recovery, bridge) = fixture()
        seedDraft(store)
        val session = sessionOf(store, recovery)
        session.beginTextEdit("b_01")
        session.setText("b_01", "改过的第一段")
        assertEquals(EditorSaveState.Dirty, session.state.value!!.save)
        assertTrue(recovery.file("d_test").isFile)
        session.flush()
        val saved = store.load("d_test")!!
        assertEquals("改过的第一段", saved["blocks"]!!.jsonArray[0].jsonObject["text"]!!.jsonPrimitive.content)
        assertTrue(saved["digest"]!!.jsonPrimitive.content != "0".repeat(64))
        assertEquals(EditorSaveState.Saved, session.state.value!!.save)
        assertFalse(recovery.file("d_test").isFile)
        assertTrue(bridge.calls.contains("draft-block-op"))
    }

    @Test
    fun undoRedoRestoresText() = runBlocking {
        val (store, recovery, _) = fixture()
        seedDraft(store)
        val session = sessionOf(store, recovery)
        session.beginTextEdit("b_01")
        session.setText("b_01", "新文本")
        session.endTextEdit()
        session.flush()
        assertTrue(session.undo())
        assertEquals("第一段", session.block("b_01")!!.text())
        assertTrue(session.state.value!!.canRedo)
        assertTrue(session.redo())
        assertEquals("新文本", session.block("b_01")!!.text())
        assertEquals("新文本", store.load("d_test")!!["blocks"]!!.jsonArray[0].jsonObject["text"]!!.jsonPrimitive.content)
    }

    @Test
    fun applySelectionSuggestionTouchesOnlySelectionAndIsUndoable() = runBlocking {
        val (store, recovery, _) = fixture()
        seedDraft(store)
        val session = sessionOf(store, recovery)
        assertEquals("第一段", session.block("b_01")!!.text())
        val selection = TextSelection(0, 3)
        assertNull(session.applySelectionSuggestion("b_01", selection, "首段"))
        assertEquals("首段", session.block("b_01")!!.text())
        assertTrue("选区采纳必须可撤销", session.undo())
        assertEquals("第一段", session.block("b_01")!!.text())
    }

    @Test
    fun replaceFirstTouchesOnlyFirstMatchAndIsUndoable() = runBlocking {
        val (store, recovery, _) = fixture()
        seedDraft(store)
        val session = sessionOf(store, recovery)
        assertTrue(session.replaceFirst("第一段", "首段", regex = false))
        assertEquals("首段", session.block("b_01")!!.text())
        assertTrue(session.undo())
        assertEquals("第一段", session.block("b_01")!!.text())
        assertFalse(session.replaceFirst("不存在的词", "x", regex = false))
    }

    @Test
    fun qualityAutoFixIsUndoable() = runBlocking {
        val (store, recovery, _) = fixture()
        seedDraft(store)
        val session = sessionOf(store, recovery)
        val style = StyleProfile(
            id = "s1", name = "风格",
            glossary = listOf("首段" to listOf("第一段"))
        )
        assertEquals(1, session.applyQualityFix(style))
        assertEquals("首段", session.block("b_01")!!.text())
        assertTrue(session.undo())
        assertEquals("第一段", session.block("b_01")!!.text())
    }

    @Test
    fun insertFillSummaryUsesEditedValues() = runBlocking {
        val (store, recovery, _) = fixture()
        seedDraft(store)
        val session = sessionOf(store, recovery)
        val fills = SlotFillResult(
            fills = listOf(
                SlotFill("SLT-01", "钩子", 90, "标题", "自动文本"),
                SlotFill("SLT-02", "转折", 80, "标题", "保留原值")
            ),
            coverage = 100,
            exceptions = 0
        )
        assertNull(session.insertFillSummary(fills, mapOf("SLT-01" to "手改后的钩子")))
        session.flush()
        val saved = store.load("d_test")!!
        val text = saved["blocks"]!!.jsonArray.last().jsonObject["text"]!!.jsonPrimitive.content
        assertTrue(text.contains("手改后的钩子"))
        assertTrue(text.contains("保留原值"))
        assertFalse(text.contains("自动文本"))
    }

    @Test
    fun acceptBilingualInsertsAfterSourceBlock() = runBlocking {
        val (store, recovery, _) = fixture()
        seedDraft(store)
        val session = sessionOf(store, recovery)
        assertNull(session.acceptBilingual("b_01", "English line"))
        val blocks = session.state.value!!.blocks
        assertEquals(3, blocks.size)
        assertEquals("b_01", blocks[0].blockId())
        assertEquals("English line", blocks[1].text())
        assertEquals("b_02", blocks[2].blockId())
        session.flush()
        assertEquals(
            "English line",
            store.load("d_test")!!["blocks"]!!.jsonArray[1].jsonObject["text"]!!.jsonPrimitive.content
        )
    }

    @Test
    fun resolveMergeRecomputesDigestAndSavesBlock() = runBlocking {
        val (store, recovery, _) = fixture()
        seedDraft(store)
        val session = sessionOf(store, recovery)
        val merged = store.load("d_test")!!
        val conflict = MergeConflict(
            blockId = "b_02", kind = "both-changed", ours = "第二章", theirs = "Second", base = null,
            oursBlock = buildJsonObject {
                put("id", "b_02"); put("type", "heading"); put("text", "第二章"); put("level", 2)
            },
            theirsBlock = buildJsonObject {
                put("id", "b_02"); put("type", "heading"); put("text", "Second"); put("level", 2)
            }
        )
        val (next, failed) = session.resolveMergeConflicts(merged, listOf(conflict), mapOf("b_02" to true))
        assertNull(failed)
        assertNotNull(next)
        val saved = store.load("d_test")!!
        assertEquals(64, saved["digest"]!!.jsonPrimitive.content.length)
        assertTrue(
            "digest 应被重算，而不是保留合并时的旧值",
            saved["digest"]!!.jsonPrimitive.content != "0".repeat(64)
        )
        val block = saved["blocks"]!!.jsonArray.map { it.jsonObject }
            .first { it["id"]!!.jsonPrimitive.content == "b_02" }
        assertEquals("Second", block["text"]!!.jsonPrimitive.content)
    }

    @Test
    fun structuralOpsRespectOrderAndMinimum() = runBlocking {
        val (store, recovery, _) = fixture()
        seedDraft(store)
        val session = sessionOf(store, recovery)
        session.insertBlock("code", 0)
        val inserted = session.state.value!!.blocks.first()
        assertEquals("code", inserted.type())
        assertEquals(3, session.state.value!!.blocks.size)
        session.moveBlock(inserted.blockId(), 2)
        assertEquals(inserted.blockId(), session.state.value!!.blocks.last().blockId())
        session.flush()
        assertEquals(3, store.load("d_test")!!["blocks"]!!.jsonArray.size)
        session.deleteBlock(inserted.blockId())
        session.deleteBlock("b_01")
        session.deleteBlock("b_02")
        assertEquals(1, session.state.value!!.blocks.size)
    }

    @Test
    fun changeTypeKeepsTextAndSlashClearsIt() = runBlocking {
        val (store, recovery, _) = fixture()
        seedDraft(store)
        val session = sessionOf(store, recovery)
        session.changeType("b_01", "quote")
        assertEquals("quote", session.block("b_01")!!.type())
        assertEquals("第一段", session.block("b_01")!!.text())
        session.slashCommand("b_01", "list")
        assertEquals("list", session.block("b_01")!!.type())
        assertEquals("", session.block("b_01")!!.text())
        session.flush()
        assertEquals("list", store.load("d_test")!!["blocks"]!!.jsonArray[0].jsonObject["type"]!!.jsonPrimitive.content)
    }

    @Test
    fun flushIsNoOpWhenClean() = runBlocking {
        val (store, recovery, bridge) = fixture()
        seedDraft(store)
        val session = sessionOf(store, recovery)
        bridge.calls.clear()
        session.flush()
        assertTrue(bridge.calls.isEmpty())
    }

    @Test
    fun recoversUnflushedJournal() {
        val (store, recovery, _) = fixture()
        seedDraft(store)
        val pending = buildJsonObject {
            put("schema", "nf-draft/1")
            put("id", "d_test")
            put("title", "测试草稿")
            put("lang", "zh")
            put("blocks", JsonArray(listOf(
                buildJsonObject { put("id", "b_01"); put("type", "paragraph"); put("text", "被杀前的半句") },
                buildJsonObject { put("id", "b_02"); put("type", "heading"); put("text", "第二章"); put("level", 2) }
            )))
            put("digest", "0".repeat(64))
        }
        recovery.save(pending)
        val session = sessionOf(store, recovery)
        val state = session.state.value!!
        assertTrue(state.recovered)
        assertEquals(EditorSaveState.Dirty, state.save)
        assertEquals("被杀前的半句", state.blocks[0].text())
    }

    @Test
    fun recoveryIsDiscardedWhenJournalMatchesDisk() {
        val (store, recovery, _) = fixture()
        seedDraft(store)
        recovery.save(seedDraft(store))
        val session = sessionOf(store, recovery)
        assertFalse(session.state.value!!.recovered)
        assertFalse(recovery.file("d_test").isFile)
    }

    @Test
    fun autosaveFlushesAfterDebounce() = runBlocking {
        val (store, recovery, _) = fixture()
        seedDraft(store)
        val session = sessionOf(store, recovery, debounce = 50)
        session.beginTextEdit("b_01")
        session.setText("b_01", "自动保存")
        delay(400)
        assertEquals(EditorSaveState.Saved, session.state.value!!.save)
        assertEquals("自动保存", store.load("d_test")!!["blocks"]!!.jsonArray[0].jsonObject["text"]!!.jsonPrimitive.content)
    }

    @Test
    fun undoHistoryIsBounded() {
        val (store, recovery, _) = fixture()
        seedDraft(store)
        val session = DraftEditorSession(
            store,
            recovery,
            CoroutineScope(Dispatchers.Unconfined),
            debounceMs = 0,
            historyLimit = 2,
            journalDispatcher = Dispatchers.Unconfined
        )
        assertTrue(session.open("d_test"))
        session.insertBlock("paragraph", 0)
        session.insertBlock("paragraph", 0)
        session.insertBlock("paragraph", 0)
        var undos = 0
        while (session.state.value!!.canUndo) {
            runBlocking { session.undo() }
            undos++
        }
        assertEquals(2, undos)
        assertEquals(3, session.state.value!!.blocks.size)
    }

    @Test
    fun pasteReplacesBlockWithSplitBlocks() = runBlocking {
        val (store, recovery, _) = fixture()
        seedDraft(store)
        val session = sessionOf(store, recovery)
        val first = session.replaceBlockWithBlocks(
            "b_01",
            listOf(
                PastedBlock("heading", "新标题", 2),
                PastedBlock("paragraph", "新正文")
            )
        )
        assertNotNull(first)
        val blocks = session.state.value!!.blocks
        assertEquals(3, blocks.size)
        assertEquals("heading", blocks[0].type())
        assertEquals("新标题", blocks[0].text())
        assertEquals(2, (blocks[0]["level"] as JsonPrimitive).content.toInt())
        assertEquals("新正文", blocks[1].text())
        session.undo()
        assertEquals("paragraph", session.state.value!!.blocks[0].type())
    }

    @Test
    fun undoGroupsTypingIntoBursts() = runBlocking {
        val (store, recovery, _) = fixture()
        seedDraft(store)
        var clock = 0L
        val session = DraftEditorSession(
            store,
            recovery,
            CoroutineScope(Dispatchers.Unconfined),
            debounceMs = 0,
            journalDispatcher = Dispatchers.Unconfined,
            now = { clock },
            burstMs = 1_200
        )
        assertTrue(session.open("d_test"))
        val original = session.state.value!!.blocks[0].text()
        session.beginTextEdit("b_01")
        session.setText("b_01", "a")
        clock = 100
        session.setText("b_01", "ab")
        clock = 5_000
        session.setText("b_01", "abc")
        session.undo()
        assertEquals("ab", session.state.value!!.blocks[0].text())
        session.undo()
        assertEquals(original, session.state.value!!.blocks[0].text())
    }

    @Test
    fun missingDraftOpenFails() {
        val (store, recovery, _) = fixture()
        val session = DraftEditorSession(
            store,
            recovery,
            CoroutineScope(Dispatchers.Unconfined),
            journalDispatcher = Dispatchers.Unconfined
        )
        assertFalse(session.open("d_missing"))
        assertNull(session.state.value)
    }
    @Test
    fun exportWithImagesAppendsDataUri() = runBlocking {
        val (store, recovery, _) = fixture()
        seedDraft(store)
        val session = sessionOf(store, recovery)
        val assets = AssetStore(store.root)
        val outDir = Files.createTempDirectory("nf-export-out").toFile()

        // 无图：与 exportMarkdown 的产物一致（只有装配 markdown）
        val (plainDir, plainFailed) = session.exportMarkdownWithImages(assets, outDir)
        assertNull(plainFailed)
        assertNotNull(plainDir)
        val plain = java.io.File(outDir, "result.md").readText(Charsets.UTF_8)
        assertEquals("# 测试正文", plain)
        assertEquals("没有引用图时 skipped 应为 0", 0, session.lastExportSkippedImages)
        assertTrue(session.lastExportSkippedNames.isEmpty())

        // 有图：追加引用图片的 data URI
        val (asset, _) = assets.putBytes("图.png", "image/png", byteArrayOf(1, 2, 3))
        assertNull(session.insertImageAssetBlock(asset, "图"))
        val (dir, failed) = session.exportMarkdownWithImages(assets, outDir)
        assertNull(failed)
        assertEquals(outDir.absolutePath, dir)
        val markdown = java.io.File(outDir, "result.md").readText(Charsets.UTF_8)
        assertTrue("导出应保留装配稿：$markdown", markdown.startsWith("# 测试正文"))
        assertTrue("导出应含图片 data URI：$markdown", markdown.contains("data:image/png;base64,"))
        assertEquals(0, session.lastExportSkippedImages)
        assertEquals(
            "锚点（上一块「第二章」）不在装配稿里 → 图片退回文末，数量要带回",
            1,
            session.lastExportImagesAtEnd
        )

        // 素材被删：引用图解析失败 → 导出仍成功，但 skipped 要如实报出来
        val (ghost, _) = assets.putBytes("缺图.png", "image/png", byteArrayOf(7, 7))
        assertNull(session.insertImageAssetBlock(ghost, "缺图"))
        assets.delete(ghost.id)
        val (skippedDir, skippedFailed) = session.exportMarkdownWithImages(assets, outDir)
        assertNull("有图被跳过不等于导出失败", skippedFailed)
        assertNotNull(skippedDir)
        assertEquals(1, session.lastExportSkippedImages)
        assertEquals(
            "缺图名字要带回（素材已删，用 asset_id 兜底）",
            listOf(ghost.id),
            session.lastExportSkippedNames
        )
        val skippedMd = java.io.File(outDir, "result.md").readText(Charsets.UTF_8)
        assertTrue("缺图不应写进导出", !skippedMd.contains("缺图.png"))
    }

    @Test
    fun exportPlacesImageInlineWhenAnchorMatches() = runBlocking {
        val (store, recovery, bridge) = fixture()
        seedDraft(store)
        bridge.assembleMarkdown = "# 测试正文\n\n第二章\n\n正文段落"
        val session = sessionOf(store, recovery)
        val assets = AssetStore(store.root)
        val outDir = Files.createTempDirectory("nf-export-inline").toFile()
        val (asset, _) = assets.putBytes("内联.png", "image/png", byteArrayOf(1, 2, 3))
        assertNull(session.insertImageAssetBlock(asset, "内联"))
        val (dir, failed) = session.exportMarkdownWithImages(assets, outDir)
        assertNull(failed)
        assertNotNull(dir)
        assertEquals("锚点命中时不应退回文末", 0, session.lastExportImagesAtEnd)
        val markdown = java.io.File(outDir, "result.md").readText(Charsets.UTF_8)
        val anchorAt = markdown.indexOf("第二章")
        val imageAt = markdown.indexOf("data:image/png;base64,")
        assertTrue("图应插在锚点段之后：$markdown", anchorAt >= 0 && imageAt > anchorAt)
    }

    @Test
    fun exportUsesPlacementsForExactImagePosition() = runBlocking {
        val (store, recovery, bridge) = fixture()
        seedDraft(store)
        val session = sessionOf(store, recovery)
        val assets = AssetStore(store.root)
        val outDir = Files.createTempDirectory("nf-export-exact").toFile()
        val (asset, _) = assets.putBytes("精确.png", "image/png", byteArrayOf(4, 5, 6))
        assertNull(session.insertImageAssetBlock(asset, "精确"))
        val markdown = "# 测试正文\n\n正文段落\n\n第二段"
        val end = markdown.indexOf("正文段落") + "正文段落".length
        bridge.assembleMarkdown = markdown
        bridge.specSlotIds = listOf("SLT-01", "SLT-02")
        bridge.assemblePlacements = kotlinx.serialization.json.JsonArray(listOf(
            buildJsonObject {
                put("slot", "SLT-02"); put("section", "SEC-01")
                put("start", 0); put("end", end)
            }
        ))
        val (dir, failed) = session.exportMarkdownWithImages(assets, outDir)
        assertNull(failed)
        assertNotNull(dir)
        assertEquals("有 placements 时不应退回文末", 0, session.lastExportImagesAtEnd)
        val saved = java.io.File(outDir, "result.md").readText(Charsets.UTF_8)
        val imageAt = saved.indexOf("data:image/png;base64,")
        val nextAt = saved.indexOf("第二段")
        assertTrue("图应精确插在槽位结束处、下一段之前：$saved", imageAt > end && imageAt < nextAt)
    }

    @Test
    fun exportWithoutProducedFilesReportsError() = runBlocking {
        val (store, recovery, bridge) = fixture()
        seedDraft(store)
        val session = sessionOf(store, recovery)
        val assets = AssetStore(store.root)
        val outDir = Files.createTempDirectory("nf-export-empty").toFile()
        bridge.emptyExportFiles = true

        val (plainDir, plainFailed) = session.exportMarkdown(outDir)
        assertNull("core 没产出文件时不能报成功路径", plainDir)
        assertNotNull(plainFailed)
        assertTrue("错误应说明未产出文件：$plainFailed", plainFailed!!.contains("未产出文件"))

        val (imgDir, imgFailed) = session.exportMarkdownWithImages(assets, outDir)
        assertNull(imgDir)
        assertTrue("错误应说明未产出文件：$imgFailed", imgFailed!!.contains("未产出文件"))
    }
}
