package dev.ninfenz.mobile.data

import java.io.File
import kotlinx.coroutines.CoroutineDispatcher
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.launch
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put

/** 编辑器保存状态（UI 只读；不落盘）。 */
sealed interface EditorSaveState {
    data object Clean : EditorSaveState
    data object Dirty : EditorSaveState
    data object Saving : EditorSaveState
    data object Saved : EditorSaveState
    data class Failed(val message: String) : EditorSaveState
}

/** 块编辑器渲染所需的纯数据快照（正文块来自 nf-draft/1，结构真源仍是 spec）。 */
data class EditorState(
    val draftId: String,
    val title: String,
    val blocks: List<JsonObject>,
    val save: EditorSaveState = EditorSaveState.Clean,
    val canUndo: Boolean = false,
    val canRedo: Boolean = false,
    val recovered: Boolean = false,
    val outline: List<OutlineItem> = emptyList(),
    val outlineDirty: Boolean = false
)

/**
 * 编辑恢复日志：每次本地修改立刻写 `drafts/<id>/edit-recovery.json`；
 * 保存成功即删除。进程被杀后下次打开可恢复到最后一笔本地修改，
 * 不依赖「草稿文件刚好写完」这一时序。
 */
class EditorRecoveryStore(private val filesDir: File) {
    companion object {
        const val SCHEMA = "nf-editor-recovery/1"
    }

    fun file(draftId: String): File = File(File(File(filesDir, "drafts"), draftId), "edit-recovery.json")

    fun save(draft: JsonObject) {
        val id = draft.textOrNull("id") ?: return
        val payload = buildJsonObject {
            put("schema", SCHEMA)
            put("draft", draft)
        }
        AtomicFiles.writeText(file(id), payload.toString())
    }

    fun load(draftId: String): JsonObject? {
        val f = file(draftId)
        if (!f.isFile) return null
        return runCatching {
            val root = Json.parseToJsonElement(f.readText(Charsets.UTF_8)).jsonObject
            if (root.textOrNull("schema") != SCHEMA) return null
            root["draft"] as? JsonObject
        }.getOrNull()
    }

    fun clear(draftId: String) {
        val f = file(draftId)
        if (f.isFile) f.delete()
        val backup = File(f.parentFile, f.name + ".bak")
        if (backup.isFile) backup.delete()
    }
}

/**
 * 块编辑器会话：所有编辑先改本地 JSON（正文块），再按需经 core 归一化。
 *
 * 为什么不逐键调 core：`draft-block-op` 会校验并重算 digest，逐键调用会把输入延迟
 * 绑到 FFI + 落盘上；这里改为「本地即时 + 防抖 reconcile」，撤销/重做也复用同一条路径。
 * 结构真源仍是 nf-md-spec：本类只动 draft.blocks，不复制章节/槽位。
 */
class DraftEditorSession(
    private val store: DraftStore,
    private val recovery: EditorRecoveryStore,
    private val scope: CoroutineScope,
    private val debounceMs: Long = 600,
    private val historyLimit: Int = 100,
    /** 恢复日志写盘用 IO；测试可换 Unconfined 以获得确定性。 */
    private val journalDispatcher: CoroutineDispatcher = Dispatchers.IO,
    /** 撤销分簇时钟；测试注入假时钟。 */
    private val now: () -> Long = { System.currentTimeMillis() },
    /** 连续输入超过该间隔才另起一个撤销单元。 */
    private val burstMs: Long = 1_200,
    /** A4 命令日志：每次块变更追加一条（默认关闭，NfEditor 注入）。 */
    private val commandLog: DraftCommandLog? = null,
    /** B3 V1 节锁定：锁住的节不参与「只重算这节」。 */
    private val locks: SectionLockStore? = null,
    /** B3 V2 内容寻址缓存：键没变就复用上次成品（不调 core）。 */
    private val sectionCache: SectionCacheStore? = null,
    /** v5 元能力：已安装 block-spec 的本地 registry；Daily 只消费。 */
    private val metaRegistry: MetaRegistry? = null
) {
    private val _state = MutableStateFlow<EditorState?>(null)
    val state: StateFlow<EditorState?> = _state.asStateFlow()

    private var draftId: String = ""
    private var base: JsonObject = JsonObject(emptyMap())
    private var draft: JsonObject = JsonObject(emptyMap())
    private val undo = ArrayDeque<JsonObject>()
    private val redo = ArrayDeque<JsonObject>()
    private var revision = 0
    private var editBlock: String? = null
    private var burstOpen = false
    private var lastUndoAt = 0L
    private var saveJob: Job? = null
    private var journalJob: Job? = null
    private var recovered = false
    private var saveState: EditorSaveState = EditorSaveState.Clean
    private var outlineItems: List<OutlineItem> = emptyList()
    private var outlineDirty = false
    private val mutex = Mutex()

    /** 载入草稿；恢复日志优先于落盘文件（只差 digest 时视为已保存）。 */
    fun open(draftId: String): Boolean {
        val disk = store.load(draftId) ?: return false
        this.draftId = draftId
        base = disk
        val pending = recovery.load(draftId)
        if (pending != null && !sameContent(disk, pending)) {
            draft = pending
            recovered = true
            revision = 1
            saveState = EditorSaveState.Dirty
        } else {
            draft = disk
            recovered = false
            saveState = EditorSaveState.Clean
            if (pending != null) recovery.clear(draftId)
        }
        undo.clear()
        redo.clear()
        outlineItems = OutlineOps.parse(draft)
        outlineDirty = false
        emit()
        return true
    }

    fun block(id: String): JsonObject? = blockListOf(draft).firstOrNull { it.blockId() == id }

    fun headingLevel(id: String): Int = block(id)?.let {
        (it["level"] as? JsonPrimitive)?.contentOrNull?.toIntOrNull() ?: 2
    } ?: 2

    /** A4：改标题层级（1–6），进撤销栈。 */
    fun setHeadingLevel(id: String, level: Int) {
        val blocks = blockListOf(draft).toMutableList()
        val pos = blocks.indexOfFirst { it.blockId() == id }
        if (pos < 0 || blocks[pos].type() != "heading") return
        val next = level.coerceIn(1, 6)
        if (headingLevel(id) == next) return
        pushUndo(draft)
        blocks[pos] = JsonObject(blocks[pos].toMutableMap().apply { this["level"] = JsonPrimitive(next) })
        replaceBlocks(blocks)
    }

    // ---- A3 大纲板：本地编辑，显式保存（outline-apply 重排块 + 重算 digest）----

    fun outline(): List<OutlineItem> = outlineItems

    fun moveOutline(index: Int, delta: Int) {
        val next = if (delta < 0) {
            OutlineOps.moveUp(outlineItems, index)
        } else {
            OutlineOps.moveDown(outlineItems, index)
        }
        setOutline(next)
    }

    fun renameOutline(index: Int, title: String) = setOutline(OutlineOps.rename(outlineItems, index, title))

    fun mergeOutline(index: Int) = setOutline(OutlineOps.mergeWithNext(outlineItems, index))

    fun splitOutline(index: Int) = setOutline(OutlineOps.split(outlineItems, index))

    /** 删一章：块与大纲项一起删；至少保留 1 块，否则不动并返回 false。 */
    fun deleteOutline(index: Int): Boolean {
        val item = outlineItems.getOrNull(index) ?: return false
        val blocks = blockListOf(draft)
        if (blocks.size - item.blockIds.size < 1) return false
        val nextBlocks = blocks.filterNot { it.blockId() in item.blockIds }
        val nextOutline = OutlineOps.remove(outlineItems, index)
        draft = JsonObject(draft.toMutableMap().apply { this["blocks"] = JsonArray(nextBlocks) })
        outlineItems = nextOutline
        outlineDirty = true
        revision++
        saveState = EditorSaveState.Dirty
        val blocksSnapshot = draft["blocks"] as? JsonArray ?: JsonArray(emptyList())
        commandLog?.let { log ->
            val id = draftId
            val seq = revision
            scope.launch(journalDispatcher) { runCatching { log.append(id, seq, blocksSnapshot) } }
        }
        journal()
        emit()
        return true
    }

    /**
     * A3 V1：套用章节模板——把标题序列追加为 heading 块（正文仍留空，作者来写）。
     * 进撤销栈；空标题列表返回 0，不改稿。
     */
    fun appendChapterSections(titles: List<String>, level: Int = 1): Int {
        val clean = titles.map { it.trim() }.filter { it.isNotEmpty() }
        if (clean.isEmpty()) return 0
        val blocks = blockListOf(draft).toMutableList()
        clean.forEach { title ->
            blocks += buildJsonObject {
                put("id", nextBlockId(blocks))
                put("type", "heading")
                put("level", level.coerceIn(1, 6))
                put("text", title)
                put("origin", buildJsonObject { put("kind", "human") })
            }
        }
        pushUndo(draft)
        replaceBlocks(blocks)
        outlineItems = OutlineOps.parse(draft)
        outlineDirty = false
        emit()
        return clean.size
    }

    /** 下一条稳定块 id：b_ 后取当前最大数字 +1，避免与已有块撞号。 */
    private fun nextBlockId(blocks: List<JsonObject>): String {
        val max = blocks.mapNotNull { block ->
            Regex("""^b_(\d+)$""").find(block.blockId())?.groupValues?.get(1)?.toIntOrNull()
        }.maxOrNull() ?: 0
        return "b_" + (max + 1).toString().padStart(2, '0')
    }

    /** 规则型大纲建议；只进本地，保存后才落盘。返回错误文案（null=成功）。 */
    suspend fun suggestOutline(): String? = try {
        val suggested = store.suggestOutline(draft)
        val items = OutlineOps.parse(suggested)
        if (items.isEmpty()) {
            "大纲建议为空"
        } else {
            outlineItems = items
            outlineDirty = true
            emit()
            null
        }
    } catch (t: Throwable) {
        t.message ?: t.javaClass.simpleName
    }

    /** 保存大纲：outline-apply 重排块 + 重算 digest + 落盘；正文改动一并收敛。 */
    suspend fun saveOutline(): String? = mutex.withLock {
        if (outlineItems.isEmpty()) return@withLock "大纲为空"
        saveState = EditorSaveState.Saving
        emit()
        try {
            val updated = store.applyOutline(draft, OutlineOps.toJson(outlineItems), reorder = true)
            draft = updated
            base = updated
            outlineItems = OutlineOps.parse(updated)
            outlineDirty = false
            revision++
            undo.clear()
            redo.clear()
            markSaved()
            null
        } catch (t: Throwable) {
            saveState = EditorSaveState.Failed(t.message ?: t.javaClass.simpleName)
            emit()
            t.message ?: t.javaClass.simpleName
        }
    }

    // ---- B4 变体：一份底稿 → 多种结构形态（core 确定性变换，不重复生成）----

    /** 生成变体；返回 (变体, 错误文案)。失败不改变当前草稿。 */
    suspend fun buildVariants(forms: List<String>): Pair<List<DraftVariant>, String?> = try {
        val set = store.variantBuild(draft, forms)
        val variants = VariantOps.parse(set)
        if (variants.isEmpty()) Pair(emptyList(), "变体为空") else Pair(variants, null)
    } catch (t: Throwable) {
        Pair(emptyList(), t.message ?: t.javaClass.simpleName)
    }

    /** B4 分别导出：每个变体单独一个子目录，走 core export 写 result.md；返回路径或错误文案。 */
    suspend fun exportVariant(variant: DraftVariant, root: File): Pair<String?, String?> {
        return try {
            val md = VariantOps.plainText(variant)
            if (md.isBlank()) return Pair(null, "变体为空")
            val dir = File(root, variant.kind)
            val manifest = store.exportMarkdown(md, variant.title, dir)
            val name = ((manifest["files"] as? JsonArray)?.firstOrNull() as? JsonObject)
                ?.get("name")?.jsonPrimitive?.contentOrNull ?: "result.md"
            Pair(File(dir, name).absolutePath, null)
        } catch (t: Throwable) {
            Pair(null, t.message ?: t.javaClass.simpleName)
        }
    }

    /** 变体另存为新草稿（不覆盖当前草稿）；返回新 draft id。 */
    suspend fun saveVariantAsDraft(variant: DraftVariant): String? = try {
        val title = variant.title.ifBlank { draft.textOrNull("title") ?: "变体" }
        val created = store.createFromBlocks(title, JsonArray(variant.blocks))
        created["id"]?.jsonPrimitive?.contentOrNull
    } catch (t: Throwable) {
        null
    }

    // ---- B1 成品：装配预览 + 导出（失败不丢草稿）----

    /** 装配当前草稿为 Markdown；返回 (markdown, 错误文案)。 */
    suspend fun assemblePreview(slotValues: Map<String, String>? = null): Pair<String?, String?> = try {
        val (effective, slotIssue) = resolveSlotInputs(slotValues)
        if (slotIssue != null) {
            Pair(null, slotIssue)
        } else {
            val result = store.assemble(draft, effective)
            val markdown = result["markdown"]?.jsonPrimitive?.contentOrNull
            if (markdown.isNullOrBlank()) Pair(null, "成品为空") else Pair(markdown, null)
        }
    } catch (t: Throwable) {
        Pair(null, t.message ?: t.javaClass.simpleName)
    }

    /** 装配并导出 Markdown 到目录；返回 (目录, 错误文案)。 */
    suspend fun exportMarkdown(outDir: java.io.File): Pair<String?, String?> = try {
        val (markdown, failed) = assemblePreview()
        if (markdown == null) {
            Pair(null, failed)
        } else {
            val title = draft.textOrNull("title") ?: "草稿"
            exportDirOrError(store.exportMarkdown(markdown, title, outDir), outDir)
        }
    } catch (t: Throwable) {
        Pair(null, t.message ?: t.javaClass.simpleName)
    }

    /**
     * A6：带引用图片的导出——装配 markdown 后，把 image 块的 data-URI 追加到文末。
     * 没有可展开的图片时行为与 exportMarkdown 完全一致（不产生额外内容）。
     */
    suspend fun exportMarkdownWithImages(
        assetStore: AssetStore,
        outDir: java.io.File
    ): Pair<String?, String?> = try {
        lastExportSkippedImages = 0
        lastExportSkippedNames = emptyList()
        lastExportImagesAtEnd = 0
        val assembled = store.assemble(draft)
        val markdown = assembled["markdown"]?.jsonPrimitive?.contentOrNull
        if (markdown.isNullOrBlank()) {
            Pair(null, "成品为空")
        } else {
            val placements = DraftExport.parsePlacements(assembled)
            val slotByBlock = if (placements.isEmpty()) {
                emptyMap()
            } else {
                // 槽位顺序与 core quick_assemble 的直填顺序一致：只查一次 spec，导出路径才付这个成本。
                val slots = (store.draftToSpec(draft)["slots"] as? JsonArray)
                    ?.mapNotNull { (it as? JsonObject)?.get("id")?.let { id -> (id as? JsonPrimitive)?.content } }
                    ?: emptyList()
                SlotBlockMapping.assign(blockListOf(draft), slots)
            }
            val placed = DraftExport.expandWithPlacement(
                markdown, blockListOf(draft), assetStore, slotByBlock, placements
            )
            lastExportSkippedImages = placed.skipped
            lastExportSkippedNames = placed.skippedNames
            lastExportImagesAtEnd = placed.appendedAtEnd
            val title = draft.textOrNull("title") ?: "草稿"
            exportDirOrError(store.exportMarkdown(placed.markdown, title, outDir), outDir)
        }
    } catch (t: Throwable) {
        Pair(null, t.message ?: t.javaClass.simpleName)
    }

    /**
     * 最近一次带图导出里「引用图解析失败」的图片数（素材缺失/超限/空字节）。
     * 只在导出成功后清零并有意义：0 = 全部包含，>0 = 有图被跳过，UI 据此提示。
     */
    var lastExportSkippedImages: Int = 0
        private set

    /** 最近一次带图导出里被跳过的图片名（素材缺失/超限/空字节），去重保序。 */
    var lastExportSkippedNames: List<String> = emptyList()
        private set

    /** 最近一次带图导出里，因找不到锚点而退回文末追加的图片数。 */
    var lastExportImagesAtEnd: Int = 0
        private set

    /** core export 只有在 manifest.files 非空时才算真的产出了文件。 */
    private fun exportDirOrError(
        manifest: JsonObject,
        outDir: java.io.File
    ): Pair<String?, String?> {
        val files = manifest["files"] as? JsonArray
        return if (files.isNullOrEmpty()) {
            Pair(null, "导出未产出文件")
        } else {
            Pair(outDir.absolutePath, null)
        }
    }

    /** 导出交付预设；返回 (manifest 路径, 错误文案)。 */
    suspend fun exportPreset(preset: String, outDir: java.io.File): Pair<String?, String?> = try {
        val result = store.exportPreset(draft, preset, outDir)
        val manifest = result["manifest"]?.jsonPrimitive?.contentOrNull
        if (manifest.isNullOrBlank()) Pair(null, "导出未返回 manifest") else Pair(manifest, null)
    } catch (t: Throwable) {
        Pair(null, t.message ?: t.javaClass.simpleName)
    }

    // ---- A12 查找/替换（本地即时，走撤销栈与自动保存）----

    fun findMatches(query: String, regex: Boolean, wholeWord: Boolean = false): List<FindMatch> =
        FindReplace.find(blockListOf(draft), query, regex, wholeWord = wholeWord)

    fun replaceAll(
        query: String,
        replacement: String,
        regex: Boolean,
        ignoreCase: Boolean = true,
        wholeWord: Boolean = false
    ): Int {
        if (query.isEmpty()) return 0
        val (next, count) = FindReplace.replaceAll(
            blockListOf(draft), query, replacement, regex, ignoreCase, wholeWord
        )
        if (count > 0) {
            pushUndo(draft)
            replaceBlocks(next)
        }
        return count
    }

    /** A12 逐处替换：只替换第一处匹配，进撤销栈；返回是否真的替换了。 */
    fun replaceFirst(
        query: String,
        replacement: String,
        regex: Boolean,
        ignoreCase: Boolean = true,
        wholeWord: Boolean = false
    ): Boolean {
        if (query.isEmpty()) return false
        val (next, replaced) = FindReplace.replaceFirstIn(
            blockListOf(draft), query, replacement, regex, ignoreCase, wholeWord
        )
        if (replaced) {
            pushUndo(draft)
            replaceBlocks(next)
        }
        return replaced
    }

    fun setAllHeadingLevels(level: Int): Int {
        val (next, changed) = FindReplace.setHeadingLevels(blockListOf(draft), level)
        if (changed > 0) {
            pushUndo(draft)
            replaceBlocks(next)
        }
        return changed
    }

    // ---- B7 质量建议（只提示，不阻断导出）----

    /** 规则型质量检查；风格可选。返回 (问题列表, 错误文案)。 */
    suspend fun qualityCheck(style: StyleProfile?): Pair<List<QualityIssue>, String?> = try {
        val report = store.qualityLite(draft, style?.toJson())
        Pair(QualityReport.parse(report), null)
    } catch (t: Throwable) {
        Pair(emptyList(), t.message ?: t.javaClass.simpleName)
    }

    /** A10 双语：接受一行目标文，作为新段落插在源块之后（可撤销）。 */
    suspend fun acceptBilingual(blockId: String, target: String): String? = try {
        val text = target.trim()
        if (text.isEmpty()) error("目标文为空")
        val index = blockListOf(draft).indexOfFirst { it.blockId() == blockId }
        if (index < 0) error("找不到块 $blockId")
        pushUndo(draft)
        val block = buildJsonObject {
            put("type", "paragraph")
            put("text", text)
            put("origin", buildJsonObject { put("kind", "human") })
        }
        draft = store.blockOp(draft, "insert", block = block, index = index + 1)
        base = draft
        outlineItems = OutlineOps.parse(draft)
        outlineDirty = false
        revision++
        markSaved()
        null
    } catch (t: Throwable) {
        t.message ?: t.javaClass.simpleName
    }

    /** B7 一键修：术语统一 + 去重复块；返回改动处数（0 = 没有可自动修的）。 */
    fun applyQualityFix(style: StyleProfile?): Int {
        val result = QualityAutoFix.apply(blockListOf(draft), style)
        if (result.changed == 0) return 0
        pushUndo(draft)
        replaceBlocks(result.blocks)
        return result.changed
    }

    // ---- A5 行内建议：建议只读预览，采纳才经 suggestion-apply 落盘 ----

    fun suggest(
        blockId: String,
        action: SuggestAction,
        provider: SuggestionProvider = RuleSuggestionProvider,
        style: StyleProfile? = null,
        selection: TextSelection? = null
    ): SuggestOutcome {
        val block = block(blockId)
            ?: return SuggestOutcome.Unavailable("NF-E-003", "找不到块 $blockId")
        return provider.suggest(draft, block, action, style, selection)
    }

    /** 采纳：core 确定性应用 patch 并重算 digest；返回错误文案。 */
    suspend fun applySuggestion(suggestion: JsonObject): String? = try {
        val updated = store.applySuggestion(draft, suggestion)
        draft = updated
        base = updated
        outlineItems = OutlineOps.parse(updated)
        outlineDirty = false
        revision++
        undo.clear()
        redo.clear()
        markSaved()
        null
    } catch (t: Throwable) {
        t.message ?: t.javaClass.simpleName
    }

    /**
     * A5 选区部分采纳：只把 fragment 写回原选区，其余字节原样保留。
     * 与整块采纳不同，这里进撤销栈（整块采纳走 core suggestion-apply，会清空 undo）。
     */
    suspend fun applySelectionSuggestion(
        blockId: String,
        selection: TextSelection,
        fragment: String
    ): String? = try {
        val current = block(blockId) ?: error("找不到块 $blockId")
        val full = current.textOrNull("text").orEmpty()
        val next = selection.replaceIn(full, fragment)
            ?: error("选区已失效（正文已变化），请重新生成")
        if (next == full) error("选区改动无实际变化")
        pushUndo(draft)
        val updated = store.blockOp(
            draft,
            "update",
            blockId = blockId,
            block = JsonObject(current.toMutableMap().apply { this["text"] = JsonPrimitive(next) })
        )
        draft = updated
        base = updated
        outlineItems = OutlineOps.parse(updated)
        outlineDirty = false
        revision++
        markSaved()
        null
    } catch (t: Throwable) {
        t.message ?: t.javaClass.simpleName
    }

    // ---- A9 版本：快照 / diff / 恢复（恢复前先存当前版，不丢改动）----

    private val versionStore by lazy { DraftVersionStore(store.root) }

    fun versions(): List<DraftVersion> = versionStore.list(draftId)

    fun saveVersion(): DraftVersion = versionStore.save(draft)

    /**
     * B6 V2 合并可重放：用同样的三个输入再合并一次，与已落盘合并稿比对（同 id 下 canonical 摘要）。
     * 返回 (是否一致, 错误/说明)。
     */
    suspend fun replayMerge(
        oursId: String?,
        baseId: String,
        theirsId: String,
        mergedDraftId: String,
    ): Pair<Boolean, String?> = try {
        val baseDraft = versionStore.load(draftId, baseId) ?: error("版本不存在：$baseId")
        val theirsDraft = versionStore.load(draftId, theirsId) ?: error("版本不存在：$theirsId")
        val oursDraft = if (oursId == null) draft else versionStore.load(draftId, oursId)
            ?: error("版本不存在：$oursId")
        val replayed = MergeResult.parse(store.merge(baseDraft, oursDraft, theirsDraft)).draft
        val stored = store.load(mergedDraftId) ?: error("合并稿不存在：$mergedDraftId")
        // 合并稿 id 每次可能不同：以「同 id + 去掉 digest」后的 canonical 摘要比对内容。
        val mergedId = stored["id"] ?: error("合并稿缺 id")
        val replayDigest = store.recomputeDigest(
            JsonObject(replayed.toMutableMap().apply {
                this["id"] = mergedId
                remove("digest")
            })
        ) ?: error("回放摘要计算失败")
        // 不信任落盘 digest 字段：直接对「当前实际内容」重算摘要，才能发现内容被改。
        val storedDigest = store.recomputeDigest(
            JsonObject(stored.toMutableMap().apply { remove("digest") })
        ) ?: error("合并稿摘要计算失败")
        Pair(replayDigest == storedDigest, if (replayDigest == storedDigest) "回放一致" else "回放不一致")
    } catch (t: Throwable) {
        Pair(false, t.message ?: t.javaClass.simpleName)
    }

    /** A4 V2：命令时间轴（从命令日志派生，最多 limit 条）。 */
    data class CommandPoint(val index: Int, val seq: Int, val at: Long, val blocks: Int)

    /** A4：时间旅行前的差异预览（相对当前草稿；只统计，不落盘）。 */
    data class CommandPreview(val index: Int, val added: Int, val removed: Int, val changed: Int) {
        val total: Int get() = added + removed + changed
    }

    fun commandPreview(index: Int): CommandPreview? {
        val snapshot = commandLog?.blocksAt(draftId, index) ?: return null
        val snap = snapshot.mapNotNull { it as? JsonObject }
        val now = blockListOf(draft)
        fun idOf(b: JsonObject) = (b["id"] as? JsonPrimitive)?.content
        fun textOf(b: JsonObject) = (b["text"] as? JsonPrimitive)?.content.orEmpty()
        fun typeOf(b: JsonObject) = (b["type"] as? JsonPrimitive)?.content.orEmpty()
        val snapById = snap.mapNotNull { b -> idOf(b)?.let { it to b } }.toMap()
        val nowById = now.mapNotNull { b -> idOf(b)?.let { it to b } }.toMap()
        val added = snapById.keys.count { it !in nowById }
        val removed = nowById.keys.count { it !in snapById }
        val changed = snapById.count { (id, b) ->
            nowById[id]?.let { cur -> textOf(cur) != textOf(b) || typeOf(cur) != typeOf(b) } == true
        }
        return CommandPreview(index, added, removed, changed)
    }

    fun commandTimeline(): List<CommandPoint> =
        commandLog?.list(draftId)?.mapIndexed { index, obj ->
            CommandPoint(
                index = index,
                seq = (obj["seq"] as? JsonPrimitive)?.content?.toIntOrNull() ?: index,
                at = (obj["at"] as? JsonPrimitive)?.content?.toLongOrNull() ?: 0L,
                blocks = (obj["blocks"] as? JsonArray)?.size ?: 0,
            )
        }.orEmpty()

    /** A4 V2：回到第 index 条命令的快照（进撤销栈，可再撤销回来）；失败返回可读原因。 */
    suspend fun travelToCommand(index: Int): String? {
        val snapshot = commandLog?.blocksAt(draftId, index) ?: return "命令不存在：$index"
        val blocks = snapshot.mapNotNull { it as? JsonObject }
        if (blocks.isEmpty()) return "该命令没有可恢复的块"
        pushUndo(draft)
        replaceBlocks(blocks)
        return null
    }

    /** A4 V2：协作基线（块头摘要 + 根），送给对端用 `draft-merge` 做三路合并。 */
    fun collaborationBase(): CollaborationBase.Base = CollaborationBase.fromDraft(draft)

    /** A9 V1：从命名版本开分支——新建草稿（旧稿不动），sources 记血缘。 */
    suspend fun branchVersion(versionId: String, title: String? = null): Pair<String?, String?> = try {
        val snapshot = versionStore.load(draftId, versionId) ?: error("版本不存在：$versionId")
        val parentTitle = draft.textOrNull("title") ?: "草稿"
        val name = title?.takeIf { it.isNotBlank() } ?: (parentTitle + " · 分支 " + versionId)
        val created = store.createFromBlocks(name, JsonArray(blockListOf(snapshot)))
        val branched = DraftBranching.attachLineage(store, created, draftId, versionId, parentTitle)
        Pair(branched.textOrNull("id"), null)
    } catch (t: Throwable) {
        Pair(null, t.message ?: t.javaClass.simpleName)
    }

    /** A9 命名版本：空标签恢复默认名；版本不存在返回错误文案。 */
    fun renameVersion(versionId: String, label: String): String? {
        if (versionStore.load(draftId, versionId) == null) return "版本不存在：$versionId"
        versionStore.rename(draftId, versionId, label)
        return null
    }

    suspend fun diffWith(versionId: String): Pair<DraftDiff?, String?> = try {
        val snapshot = versionStore.load(draftId, versionId)
        if (snapshot == null) {
            Pair(null, "版本不存在：$versionId")
        } else {
            Pair(DraftDiffParser.parse(store.diff(snapshot, draft)), null)
        }
    } catch (t: Throwable) {
        Pair(null, t.message ?: t.javaClass.simpleName)
    }

    /** A9 任选两版对比（不再只能「版本 vs 当前」）。 */
    suspend fun diffBetween(
        fromVersionId: String,
        toVersionId: String
    ): Pair<DraftDiff?, String?> = try {
        if (fromVersionId == toVersionId) error("请选择两个不同的版本")
        val from = versionStore.load(draftId, fromVersionId) ?: error("版本不存在：$fromVersionId")
        val to = versionStore.load(draftId, toVersionId) ?: error("版本不存在：$toVersionId")
        Pair(DraftDiffParser.parse(store.diff(from, to)), null)
    } catch (t: Throwable) {
        Pair(null, t.message ?: t.javaClass.simpleName)
    }

    /**
     * A9 三路合并（ours = 当前草稿）：base = 选定旧版，theirs = 另一版。
     * 结果落成**新草稿**（当前不动），返回冲突清单；错误文案在 second。
     */
    suspend fun mergeVersions(baseId: String, theirsId: String): Pair<MergeResult?, String?> =
        mergeVersionsFrom(null, baseId, theirsId)

    /**
     * A9 三路合并（可指定 ours）：`oursId = null` 表示当前草稿，否则取指定版本。
     * 三个输入（ours/base/theirs）必须是不同版本；产物始终是新草稿，当前草稿不被覆盖。
     */
    suspend fun mergeVersionsFrom(
        oursId: String?,
        baseId: String,
        theirsId: String
    ): Pair<MergeResult?, String?> = try {
        if (baseId == theirsId) error("基线与对方版本不能相同")
        if (oursId != null && (oursId == baseId || oursId == theirsId)) {
            error("三个版本必须不同")
        }
        val baseDraft = versionStore.load(draftId, baseId)
            ?: error("版本不存在：$baseId")
        val theirsDraft = versionStore.load(draftId, theirsId)
            ?: error("版本不存在：$theirsId")
        val oursDraft = if (oursId == null) {
            draft
        } else {
            versionStore.load(draftId, oursId) ?: error("版本不存在：$oursId")
        }
        val result = MergeResult.parse(store.merge(baseDraft, oursDraft, theirsDraft))
        store.save(result.draft)
        Pair(result, null)
    } catch (t: Throwable) {
        Pair(null, t.message ?: t.javaClass.simpleName)
    }

    /** A9 冲突逐条改选：把改选结果落到合并稿（同一 draft id），返回新稿与错误。 */
    suspend fun resolveMergeConflicts(
        merged: JsonObject,
        conflicts: List<MergeConflict>,
        choices: Map<String, Boolean>
    ): Pair<JsonObject?, String?> = try {
        val outcome = MergeResolver.resolve(merged, conflicts, choices)
        if (outcome.applied == 0) error("没有可应用的改选")
        val digest = store.recomputeDigest(outcome.draft)
        val next = if (digest == null) {
            outcome.draft
        } else {
            JsonObject(outcome.draft.toMutableMap().apply { this["digest"] = JsonPrimitive(digest) })
        }
        store.save(next)
        Pair(next, null)
    } catch (t: Throwable) {
        Pair(null, t.message ?: t.javaClass.simpleName)
    }

    /** 恢复：先把当前存成新版本，再回滚；返回错误文案。 */
    fun restoreVersion(versionId: String): String? {
        val snapshot = versionStore.load(draftId, versionId) ?: return "版本不存在：$versionId"
        versionStore.save(draft)
        pushUndo(draft)
        draft = snapshot
        base = snapshot
        outlineItems = OutlineOps.parse(snapshot)
        outlineDirty = false
        revision++
        store.save(snapshot)
        markSaved()
        return null
    }

    // ---- A6 素材引用：插入块并带 source_refs（引用带 digest）----

    suspend fun insertAssetBlock(asset: Asset, text: String): String? = try {
        val block = buildJsonObject {
            put("type", "paragraph")
            put("text", text)
            put(
                "source_refs",
                JsonArray(listOf(buildJsonObject {
                    put("asset_id", asset.id)
                    put("digest", asset.digest)
                    put("span", JsonArray(listOf(JsonPrimitive(0), JsonPrimitive(text.length))))
                }))
            )
            put("origin", buildJsonObject { put("kind", "human") })
        }
        insertHumanBlock(block)
    } catch (t: Throwable) {
        t.message ?: t.javaClass.simpleName
    }

    /** A6 图片素材：插入一个 image 块（text=alt，source_refs 指回素材），不内嵌字节。 */
    suspend fun insertImageAssetBlock(asset: Asset, alt: String): String? = try {
        val block = buildJsonObject {
            put("type", "image")
            put("text", alt.ifBlank { asset.name })
            put(
                "source_refs",
                JsonArray(listOf(buildJsonObject {
                    put("asset_id", asset.id)
                    put("digest", asset.digest)
                }))
            )
            put("origin", buildJsonObject { put("kind", "human") })
        }
        insertHumanBlock(block)
    } catch (t: Throwable) {
        t.message ?: t.javaClass.simpleName
    }

    /**
     * A4 图片块专用控件：把已有 image 块的图片来源换成选定素材（text=alt，source_refs 指回新素材）。
     * 走撤销栈与自动保存；块不存在/不是 image 块都明确报错，不静默改别的块。
     */
    suspend fun replaceImageAssetBlock(blockId: String, asset: Asset, alt: String): String? = try {
        val blocks = blockListOf(draft)
        val pos = blocks.indexOfFirst { it.blockId() == blockId }
        if (pos < 0) error("块不存在：$blockId")
        if (blocks[pos].type() != "image") error("目标块不是图片块：$blockId")
        val updated = JsonObject(
            blocks[pos].toMutableMap().apply {
                this["text"] = JsonPrimitive(alt.ifBlank { asset.name })
                this["source_refs"] = JsonArray(listOf(buildJsonObject {
                    put("asset_id", asset.id)
                    put("digest", asset.digest)
                }))
            }
        )
        pushUndo(draft)
        val next = blocks.toMutableList().apply { this[pos] = updated }
        replaceBlocks(next)
        null
    } catch (t: Throwable) {
        t.message ?: t.javaClass.simpleName
    }

    /** C10 引导：把问题卡给出的开头作为一段正文追加到末尾。 */
    suspend fun insertGuidedText(text: String): String? = try {
        insertHumanBlock(buildJsonObject {
            put("type", "paragraph")
            put("text", text)
            put("origin", buildJsonObject { put("kind", "human") })
        })
    } catch (t: Throwable) {
        t.message ?: t.javaClass.simpleName
    }

    /** 追加一个人写块：走 core block-op insert 并重算 digest；返回错误文案。 */
    private suspend fun insertHumanBlock(block: JsonObject): String? {
        pushUndo(draft)
        val updated = store.blockOp(
            draft, "insert", block = block, index = blockListOf(draft).size
        )
        draft = updated
        base = updated
        outlineItems = OutlineOps.parse(updated)
        outlineDirty = false
        revision++
        markSaved()
        return null
    }

    /** B5：用系列输入生成一份变体（克隆草稿 + 输入标题/正文），导出到 outDir。 */
    /** B5 V1：单份系列的产出（错误文案 + 实际写出的文件，供任务产物/manifest 记账）。 */
    data class SeriesExportOutcome(val error: String?, val files: List<java.io.File>)

    suspend fun exportWithInput(
        label: String,
        values: Map<String, String>,
        outDir: java.io.File
    ): String? = exportSeriesInput(label, values, outDir).error

    /** B5：配方系列单份——用编译好的 plan/spec 装配（recipe_id 真正参与执行）。 */
    suspend fun exportSeriesInputWith(
        label: String,
        values: Map<String, String>,
        outDir: java.io.File,
        plan: JsonObject,
        spec: JsonObject,
    ): SeriesExportOutcome {
        val result = store.assembleWith(plan, spec, values)
        val markdown = result["markdown"]?.jsonPrimitive?.contentOrNull
            ?: return SeriesExportOutcome("配方装配失败", emptyList())
        val title = draft.textOrNull("title") ?: "草稿"
        val manifest = store.exportMarkdown(markdown, "$title·$label", outDir)
        val files = (manifest["files"] as? JsonArray)
            ?.mapNotNull { file ->
                val name = (file as? JsonObject)?.get("name")?.jsonPrimitive?.contentOrNull ?: return@mapNotNull null
                java.io.File(outDir, name).takeIf { it.isFile }
            }
            .orEmpty()
        return SeriesExportOutcome(null, files)
    }

    suspend fun exportSeriesInput(
        label: String,
        values: Map<String, String>,
        outDir: java.io.File
    ): SeriesExportOutcome {
        val extra = buildList {
            add(buildJsonObject {
                put("id", "b_input_heading")
                put("type", "heading")
                put("level", 2)
                put("text", label)
            })
            val body = values.values.firstOrNull { it.isNotBlank() }
            if (body != null) {
                add(buildJsonObject {
                    put("id", "b_input_body")
                    put("type", "paragraph")
                    put("text", body)
                })
            }
        }
        val cloned = JsonObject(
            draft.toMutableMap().apply {
                this["blocks"] = JsonArray(blockListOf(draft) + extra)
            }
        )
        val result = store.assemble(cloned)
        val markdown = result["markdown"]?.jsonPrimitive?.contentOrNull
            ?: return SeriesExportOutcome("变体装配失败", emptyList())
        val title = draft.textOrNull("title") ?: "草稿"
        val manifest = store.exportMarkdown(markdown, "$title·$label", outDir)
        val files = (manifest["files"] as? JsonArray)
            ?.mapNotNull { file ->
                val name = (file as? JsonObject)?.get("name")?.jsonPrimitive?.contentOrNull ?: return@mapNotNull null
                java.io.File(outDir, name).takeIf { it.isFile }
            }
            .orEmpty()
        return SeriesExportOutcome(null, files)
    }

    /** B2：草稿投影成 spec 后跑 zero-slice，得到自动填槽结果。 */
    /** 最近一次填槽用的 spec（B2 槽位冲突提示要用 spec 的 required/budget）。 */
    var lastSlotSpec: JsonObject? = null
        internal set

    suspend fun autoFillSlots(): Pair<SlotFillResult?, String?> = try {
        val spec = store.draftToSpec(draft)
        lastSlotSpec = spec
        Pair(SlotFiller().fill(blockListOf(draft), spec), null)
    } catch (t: Throwable) {
        Pair(null, t.message ?: t.javaClass.simpleName)
    }

    /** B2：把自动填槽结果落成一个列表块（用户可继续改），返回错误文案。 */
    suspend fun insertFillSummary(
        result: SlotFillResult,
        overrides: Map<String, String> = emptyMap()
    ): String? = try {
        val lines = result.fills.joinToString("\n") { fill ->
            "- ${fill.slotName.ifBlank { fill.slotId }}: ${overrides[fill.slotId] ?: fill.text}"
        }
        if (lines.isBlank()) error("没有可插入的填槽结果")
        val block = buildJsonObject {
            put("type", "list")
            put("text", lines)
            put("origin", buildJsonObject { put("kind", "human") })
        }
        pushUndo(draft)
        val updated = store.blockOp(draft, "insert", block = block, index = blockListOf(draft).size)
        draft = updated
        base = updated
        outlineItems = OutlineOps.parse(updated)
        outlineDirty = false
        revision++
        markSaved()
        null
    } catch (t: Throwable) {
        t.message ?: t.javaClass.simpleName
    }

    /**
     * B2 V2：把输入过一遍 slot 约束（required/max_chars）。只校验调用方明确给了输入的槽位；
     * 返回 (生效输入, 错误文案)。没有 spec 时原样返回，不凭空加约束。
     */
    private fun resolveSlotInputs(slotValues: Map<String, String>?): Pair<Map<String, String>?, String?> {
        if (slotValues == null) return null to null
        val spec = lastSlotSpec ?: return slotValues to null
        val slots = spec["slots"] as? JsonArray ?: return slotValues to null
        val ids = mutableListOf<String>()
        val constraints = mutableListOf<SlotConstraint>()
        for (element in slots) {
            val obj = element as? JsonObject ?: continue
            val id = obj["id"]?.jsonPrimitive?.contentOrNull ?: continue
            ids += id
            val required = obj["required"]?.jsonPrimitive?.contentOrNull?.toBooleanStrictOrNull() ?: false
            val max = (obj["budget"] as? JsonObject)
                ?.get("max_chars")?.jsonPrimitive?.contentOrNull?.toIntOrNull()
            constraints += SlotConstraint(id, required, max, null)
        }
        if (ids.isEmpty()) return slotValues to null
        val solved = SlotSolver.solve(ids, constraints, slotValues)
        // NF-SLOT-002 是「超长」：求解器已截断，可以带着截断值继续；必填/模式不满足则挡下。
        val blocking = solved.violations.filter { it.code != "NF-SLOT-002" }
        if (blocking.isNotEmpty()) {
            return null to blocking.joinToString("；") { it.message }
        }
        return solved.fills.associate { it.id to it.value } to null
    }

    /** B3 V1：当前草稿被锁定的节（UI 逐行显示锁状态）。 */
    fun lockedSections(): Set<String> = locks?.load(draftId) ?: emptySet()

    /** B3 V1：开/关一节；返回新集合。 */
    fun toggleSectionLock(sectionId: String): Set<String> =
        locks?.toggle(draftId, sectionId) ?: emptySet()

    /**
     * B3：只重算一节（core 保证其余字节不变）；base 用本次装配的 markdown。
     * 返回新 markdown + 目标节新旧文本 + 行级 diff + 「节外字节未变」复核。
     */
    suspend fun assembleSection(
        sectionId: String,
        slotValues: Map<String, String>? = null
    ): Pair<SectionRecompute?, String?> =
        // 锁定的节既不算也不改：直接返回可读原因，不产生半截结果。
        if (locks?.load(draftId)?.contains(sectionId) == true) {
            Pair(null, "本节已锁定：先解锁再重算（锁定用于保护手改过的成品）")
        } else try {
        // B3 V2：先按「节源块 + 槽位输入」算内容摘要；同摘要直接复用上次结果（不调 core）。
        // 没有大纲（源块未知）时不启用缓存，宁可重算也不猜。
        val ordinal = sectionId.substringAfterLast('-').toIntOrNull()?.minus(1)
        val outlineItem = ordinal?.let { outlineItems.getOrNull(it) }
        val sourceBlocks = outlineItem?.let { item ->
            val byId = blockListOf(draft).associateBy { it.blockId() }
            item.blockIds.mapNotNull { byId[it] }
        }.orEmpty()
        val (effectiveSlots, slotIssue) = resolveSlotInputs(slotValues)
        if (slotIssue != null) error(slotIssue)
        val cacheKey = if (sourceBlocks.isNotEmpty()) {
            SectionCacheStore.digestOf(sectionId, sourceBlocks, effectiveSlots ?: emptyMap())
        } else {
            null
        }
        if (cacheKey != null) {
            sectionCache?.get(draftId, sectionId, cacheKey)?.let { hit ->
                return Pair(
                    SectionRecompute(
                        markdown = hit.markdown,
                        before = hit.before,
                        after = hit.after,
                        diff = if (hit.before != null && hit.after != null) {
                            SectionDiff.lineDiff(hit.before, hit.after)
                        } else {
                            emptyList()
                        },
                        outsideUnchanged = hit.outsideUnchanged,
                        reused = true
                    ),
                    null
                )
            }
        }
        val assembled = store.assemble(draft, slotValues)
        val plan = assembled["plan"] as? JsonObject ?: error("装配缺 plan")
        val spec = assembled["spec"] as? JsonObject ?: error("装配缺 spec")
        val base = assembled["markdown"]?.jsonPrimitive?.contentOrNull ?: error("装配缺 markdown")
        val section = (spec["sections"] as? JsonArray)
            ?.mapNotNull { it as? JsonObject }
            ?.firstOrNull { it["id"]?.jsonPrimitive?.contentOrNull == sectionId }
            ?: error("spec 缺目标节：$sectionId")
        val title = section["title"]?.jsonPrimitive?.contentOrNull ?: error("目标节缺 title")
        val level = (spec["heading_level"] as? JsonPrimitive)?.content?.toIntOrNull() ?: 2
        val heading = "#".repeat(level) + " " + title
        val slotIds = (spec["slots"] as? JsonArray)
            ?.mapNotNull { (it as? JsonObject)?.get("id")?.jsonPrimitive?.contentOrNull }
            ?: emptyList()
        val texts = blockListOf(draft)
            .filter { it.type() != "heading" }
            .map { it.text() }
        val inputs = slotIds.mapIndexed { index, id -> id to (texts.getOrNull(index) ?: "") }
            .toMap()
            .plus(effectiveSlots ?: emptyMap())
        val result = store.assembleBlock(plan, spec, inputs, base, sectionId)
        val markdown = result["markdown"]?.jsonPrimitive?.contentOrNull ?: error("装配缺 markdown")
        val beforeText = MarkdownSection.slice(base, heading, level)
        val afterText = MarkdownSection.slice(markdown, heading, level)
        val outside = MarkdownSection.outsideEqual(base, markdown, heading, level)
        // 只在「节外字节确实没变」时写缓存：缓存复用的前提是其余字节可信。
        if (outside && cacheKey != null) {
            sectionCache?.put(
                draftId, sectionId,
                SectionCacheStore.Entry(cacheKey, markdown, beforeText, afterText, true)
            )
        }
        Pair(
            SectionRecompute(
                markdown = markdown,
                before = beforeText,
                after = afterText,
                diff = SectionDiff.lineDiff(beforeText.orEmpty(), afterText.orEmpty()),
                outsideUnchanged = outside
            ),
            null
        )
    } catch (t: Throwable) {
        Pair(null, t.message ?: t.javaClass.simpleName)
    }

    /** B3：当前草稿投影出的章节（id/title），供「只重算这节」选择。 */
    suspend fun sectionOptions(): List<Pair<String, String>> = try {
        val spec = store.draftToSpec(draft)
        (spec["sections"] as? JsonArray)?.mapNotNull { el ->
            val o = el as? JsonObject ?: return@mapNotNull null
            val id = o["id"]?.jsonPrimitive?.contentOrNull ?: return@mapNotNull null
            id to (o["title"]?.jsonPrimitive?.contentOrNull ?: id)
        } ?: emptyList()
    } catch (t: Throwable) {
        emptyList()
    }

    private fun setOutline(next: List<OutlineItem>) {
        if (next == outlineItems) return
        outlineItems = next
        outlineDirty = true
        emit()
    }

    /** 聚焦时重置分簇；真正落撤销栈仍等第一笔文字改动（避免空撤销）。 */
    fun beginTextEdit(id: String) {
        if (editBlock == id) return
        editBlock = id
        burstOpen = false
        lastUndoAt = 0L
    }

    fun endTextEdit() {
        editBlock = null
        burstOpen = false
        lastUndoAt = 0L
    }

    fun setText(id: String, text: String) {
        val blocks = blockListOf(draft).toMutableList()
        val pos = blocks.indexOfFirst { it.blockId() == id }
        if (pos < 0) return
        val current = blocks[pos]
        if (current.text() == text) return
        // A4 撤销分簇：一次停顿（>burstMs）一个撤销单元，连续输入不碎。
        if (editBlock == id) {
            val at = now()
            if (!burstOpen || at - lastUndoAt >= burstMs) {
                pushUndo(draft)
                lastUndoAt = at
                burstOpen = true
            }
        }
        blocks[pos] = JsonObject(current.toMutableMap().apply { this["text"] = JsonPrimitive(text) })
        replaceBlocks(blocks)
    }

    /**
     * A7 V1：只对指定块（通常是一节）套用风格规则；返回改动块数。
     * 不碰未选中块，有改动才进撤销栈。
     */
    fun applyStyleToBlocks(blockIds: Set<String>, profile: StyleProfile?): Int {
        if (profile == null || blockIds.isEmpty()) return 0
        var changed = 0
        val next = blockListOf(draft).map { block ->
            if (block.blockId() !in blockIds) return@map block
            val result = StyleApplier.apply(listOf(block), profile)
            if (result.changedBlocks > 0) changed += result.changedBlocks
            result.blocks.firstOrNull() ?: block
        }
        if (changed > 0) {
            pushUndo(draft)
            replaceBlocks(next)
        }
        return changed
    }

    /** A7 套用整篇：按风格档案删禁词/统一术语；有改动才进撤销栈并触发保存。 */
    fun applyStyleToDraft(profile: StyleProfile): StyleApplyResult {
        val result = StyleApplier.apply(blockListOf(draft), profile)
        if (result.changed) {
            pushUndo(draft)
            replaceBlocks(result.blocks)
        }
        return result
    }

    /** B6 续写：在当前稿末尾追加一个空段落，返回新块 id（宿主可滚动/聚焦到它）。 */
    fun appendParagraph(): String {
        val blocks = blockListOf(draft).toMutableList()
        val block = newBlock("paragraph", blocks)
        pushUndo(draft)
        blocks.add(block)
        replaceBlocks(blocks)
        return block.blockId()
    }

    /** B6 多稿合并：与另一份草稿合并成新草稿（base 为空占位，冲突显式），当前稿不动。 */
    suspend fun mergeWithOtherDraft(otherId: String): Pair<MergeResult?, String?> {
        val theirs = store.load(otherId) ?: return Pair(null, "草稿不存在：$otherId")
        return DraftMerger.merge(store, draft, theirs)
    }

    /** A4 粘贴拆分：用多块替换当前块（粘贴多段 Markdown 时不再塞进一个段落）。 */
    fun replaceBlockWithBlocks(id: String, pasted: List<PastedBlock>): String? {
        if (pasted.isEmpty()) return null
        val blocks = blockListOf(draft).toMutableList()
        val pos = blocks.indexOfFirst { it.blockId() == id }
        if (pos < 0) return null
        pushUndo(draft)
        blocks.removeAt(pos)
        val created = pasted.map { item ->
            val base = newBlock(item.type, blocks)
            val fields = base.toMutableMap().apply {
                this["text"] = JsonPrimitive(item.text)
                item.level?.let { this["level"] = JsonPrimitive(it) }
            }
            JsonObject(fields)
        }
        blocks.addAll(pos, created)
        replaceBlocks(blocks)
        return created.firstOrNull()?.blockId()
    }

    fun insertBlock(type: String, index: Int) {
        val blocks = blockListOf(draft).toMutableList()
        val at = index.coerceIn(0, blocks.size)
        pushUndo(draft)
        blocks.add(at, newBlock(type, blocks))
        replaceBlocks(blocks)
    }

    /**
     * v5 6.1：按已安装 block-spec 插入自定义块。展开成内置块后再进草稿，
     * core 的 nf-draft 类型白名单保持不变；未知 spec 不插入。
     */
    fun insertMetaBlock(specId: String, index: Int): Int {
        val spec = metaRegistry?.activeObject("block", specId)?.spec ?: return 0
        val blocks = blockListOf(draft).toMutableList()
        val at = index.coerceIn(0, blocks.size)
        val title = spec.textOrNull("title") ?: "自定义块"
        val created = MetaBlockExpander.blocksFor(spec, mapOf("title" to title, "text" to "正文"))
        if (created.isEmpty()) return 0
        pushUndo(draft)
        created.forEachIndexed { offset, block ->
            val base = newBlock(block["type"]?.let { (it as? JsonPrimitive)?.content } ?: "paragraph", blocks).toMutableMap()
            block["text"]?.let { base["text"] = it }
            block["level"]?.let { base["level"] = it }
            blocks.add((at + offset).coerceAtMost(blocks.size), JsonObject(base))
        }
        replaceBlocks(blocks)
        return created.size
    }

    fun deleteBlock(id: String) {
        val blocks = blockListOf(draft).toMutableList()
        if (blocks.size <= 1) return
        val pos = blocks.indexOfFirst { it.blockId() == id }
        if (pos < 0) return
        pushUndo(draft)
        blocks.removeAt(pos)
        replaceBlocks(blocks)
    }

    /** A4 V1：多选批量删除；进撤销栈（一次 undo 全部回来），返回删除块数。 */
    fun deleteBlocks(ids: Set<String>): Int {
        if (ids.isEmpty()) return 0
        val blocks = blockListOf(draft)
        val next = blocks.filterNot { it.blockId() in ids }
        val removed = blocks.size - next.size
        if (removed <= 0 || next.isEmpty()) return 0
        pushUndo(draft)
        replaceBlocks(next)
        return removed
    }

    fun moveBlock(id: String, to: Int) {
        val blocks = blockListOf(draft).toMutableList()
        val pos = blocks.indexOfFirst { it.blockId() == id }
        if (pos < 0) return
        val target = to.coerceIn(0, blocks.size - 1)
        if (target == pos) return
        pushUndo(draft)
        blocks.add(target, blocks.removeAt(pos))
        replaceBlocks(blocks)
    }

    /** 改类型保留文字（块头菜单用）。 */
    fun changeType(id: String, type: String) {
        val blocks = blockListOf(draft).toMutableList()
        val pos = blocks.indexOfFirst { it.blockId() == id }
        if (pos < 0 || blocks[pos].type() == type) return
        pushUndo(draft)
        blocks[pos] = typed(blocks[pos], type)
        replaceBlocks(blocks)
    }

    /** 斜杠命令：一次撤销点内同时改类型并清空触发文本。 */
    fun slashCommand(id: String, type: String) {
        val blocks = blockListOf(draft).toMutableList()
        val pos = blocks.indexOfFirst { it.blockId() == id }
        if (pos < 0) return
        pushUndo(draft)
        val cleared = typed(blocks[pos], type).toMutableMap()
        cleared["text"] = JsonPrimitive("")
        blocks[pos] = JsonObject(cleared)
        replaceBlocks(blocks)
    }

    suspend fun undo(): Boolean {
        if (undo.isEmpty()) return false
        redo.addLast(draft)
        draft = undo.removeLast()
        outlineItems = OutlineOps.parse(draft)
        outlineDirty = false
        revision++
        saveState = EditorSaveState.Dirty
        val blocksSnapshot = draft["blocks"] as? JsonArray ?: JsonArray(emptyList())
        commandLog?.let { log ->
            val id = draftId
            val seq = revision
            scope.launch(journalDispatcher) { runCatching { log.append(id, seq, blocksSnapshot) } }
        }
        journal()
        emit()
        flush()
        return true
    }

    suspend fun redo(): Boolean {
        if (redo.isEmpty()) return false
        undo.addLast(draft)
        while (undo.size > historyLimit) undo.removeFirst()
        draft = redo.removeLast()
        outlineItems = OutlineOps.parse(draft)
        outlineDirty = false
        revision++
        saveState = EditorSaveState.Dirty
        val blocksSnapshot = draft["blocks"] as? JsonArray ?: JsonArray(emptyList())
        commandLog?.let { log ->
            val id = draftId
            val seq = revision
            scope.launch(journalDispatcher) { runCatching { log.append(id, seq, blocksSnapshot) } }
        }
        journal()
        emit()
        flush()
        return true
    }

    /** 把本地 draft 收敛到已落盘状态：删除 → 插入/更新 → 排序；无差异时不调 core。 */
    suspend fun flush() {
        // 大纲有未保存改动时，正文保存会让 base 与本地 outline 分叉；
        // 统一等 saveOutline() 一次收敛（恢复日志仍保底）。
        if (outlineDirty) return
        mutex.withLock {
            val target = draft
            if (sameContent(base, target)) {
                markSaved()
                return
            }
            saveState = EditorSaveState.Saving
            emit()
            val startRevision = revision
            try {
                var working = base
                val targetBlocks = blockListOf(target)
                val targetIds = targetBlocks.map { it.blockId() }
                blockListOf(working).map { it.blockId() }.forEach { id ->
                    if (id !in targetIds) working = store.blockOp(working, "delete", blockId = id)
                }
                targetBlocks.forEachIndexed { index, block ->
                    val id = block.blockId()
                    val pos = blockListOf(working).indexOfFirst { it.blockId() == id }
                    working = if (pos < 0) {
                        store.blockOp(working, "insert", block = block, index = index)
                    } else if (blockListOf(working)[pos] != block) {
                        store.blockOp(working, "update", block = block, blockId = id)
                    } else {
                        working
                    }
                }
                targetIds.forEachIndexed { index, id ->
                    val current = blockListOf(working).map { it.blockId() }
                    if (current.getOrNull(index) != id) {
                        working = store.blockOp(working, "move", blockId = id, index = index)
                    }
                }
                base = working
                if (revision == startRevision) {
                    draft = working
                    markSaved()
                } else {
                    // 保存期间又编辑过：保留本地，下一轮 reconcile 收敛。
                    saveState = EditorSaveState.Dirty
                    emit()
                }
            } catch (t: Throwable) {
                saveState = EditorSaveState.Failed(t.message ?: t.javaClass.simpleName)
                emit()
            }
        }
    }

    fun close() {
        saveJob?.cancel()
        journalJob?.cancel()
        editBlock = null
        burstOpen = false
        lastUndoAt = 0L
    }

    private fun replaceBlocks(blocks: List<JsonObject>) {
        draft = JsonObject(draft.toMutableMap().apply { this["blocks"] = JsonArray(blocks) })
        revision++
        saveState = EditorSaveState.Dirty
        val blocksSnapshot = draft["blocks"] as? JsonArray ?: JsonArray(emptyList())
        commandLog?.let { log ->
            val id = draftId
            val seq = revision
            scope.launch(journalDispatcher) { runCatching { log.append(id, seq, blocksSnapshot) } }
        }
        journal()
        scheduleSave()
        emit()
    }

    private fun pushUndo(snapshot: JsonObject) {
        undo.addLast(snapshot)
        while (undo.size > historyLimit) undo.removeFirst()
        redo.clear()
    }

    private fun journal() {
        val snapshot = draft
        journalJob?.cancel()
        journalJob = scope.launch(journalDispatcher) { runCatching { recovery.save(snapshot) } }
    }

    private fun scheduleSave() {
        saveJob?.cancel()
        if (debounceMs <= 0) return
        saveJob = scope.launch {
            delay(debounceMs)
            flush()
        }
    }

    private fun markSaved() {
        saveState = EditorSaveState.Saved
        recovered = false
        recovery.clear(draftId)
        emit()
    }

    private fun emit() {
        _state.value = EditorState(
            draftId = draftId,
            title = draft.textOrNull("title").orEmpty(),
            blocks = blockListOf(draft),
            save = saveState,
            canUndo = undo.isNotEmpty(),
            canRedo = redo.isNotEmpty(),
            recovered = recovered,
            outline = outlineItems.toList(),
            outlineDirty = outlineDirty
        )
    }

    private fun newBlock(type: String, existing: List<JsonObject>): JsonObject {
        val used = existing.map { it.blockId() }.toSet()
        var n = existing.size + 1
        var id = "b_" + n.toString().padStart(2, '0')
        while (id in used) {
            n++
            id = "b_" + n.toString().padStart(2, '0')
        }
        val map = mutableMapOf<String, JsonElement>(
            "id" to JsonPrimitive(id),
            "type" to JsonPrimitive(type),
            "text" to JsonPrimitive("")
        )
        if (type == "heading") map["level"] = JsonPrimitive(2)
        return JsonObject(map)
    }

    private fun typed(block: JsonObject, type: String): JsonObject {
        val map = block.toMutableMap()
        map["type"] = JsonPrimitive(type)
        if (type == "heading") {
            if (map["level"] == null) map["level"] = JsonPrimitive(2)
        } else {
            map.remove("level")
        }
        return JsonObject(map)
    }
}

private fun sameContent(a: JsonObject, b: JsonObject): Boolean =
    a.textOrNull("title") == b.textOrNull("title") &&
        a["blocks"] == b["blocks"] &&
        a.textOrNull("lang") == b.textOrNull("lang") &&
        a.textOrNull("project_id") == b.textOrNull("project_id")

internal fun blockListOf(draft: JsonObject): List<JsonObject> =
    (draft["blocks"] as? JsonArray)?.mapNotNull { it as? JsonObject } ?: emptyList()

internal fun JsonObject.blockId(): String = textOrNull("id").orEmpty()

internal fun JsonObject.type(): String = textOrNull("type") ?: "paragraph"

internal fun JsonObject.text(): String = textOrNull("text").orEmpty()

internal fun JsonObject.level(): Int =
    (this["level"] as? JsonPrimitive)?.contentOrNull?.toIntOrNull() ?: 2

internal fun JsonObject.textOrNull(key: String): String? =
    (this[key] as? JsonPrimitive)?.contentOrNull
