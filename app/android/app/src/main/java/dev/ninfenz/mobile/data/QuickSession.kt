package dev.ninfenz.mobile.data

import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put

/** 起稿阶段（F1）：进度可感知，而不是只有一个转圈。 */
enum class QuickPhase { CAPTURE, OUTLINE, ASSEMBLE }

/** Quick 后端会话状态（无 UI）：素材 → 项目信封 → 草稿 → 大纲 → Markdown 预览。 */
sealed interface QuickState {
    data object Idle : QuickState
    data class Running(val phase: QuickPhase = QuickPhase.CAPTURE) : QuickState
    data class Done(
        val draft: JsonObject,
        val markdown: String,
        val outlineCount: Int,
        val previewFailed: Boolean,
        /** A1：命中同内容草稿时复用，不重复建稿。 */
        val reused: Boolean = false,
        /** v3 §0.3-1：草稿绑定的真实项目（未绑定为 null，不伪造）。 */
        val projectId: String? = null,
        /** 未绑定原因（示例 Pack 未安装/核心不可用），UI 照实显示。 */
        val envelopeNote: String? = null,
        /** A2 V2：增量重起稿统计（null = 本次不是增量重建）。 */
        val incremental: IncrementalDraft.Result? = null,
    ) : QuickState
    data class Failed(
        val message: String,
        /** 失败前已落盘的草稿（有则 UI 可直接打开，不丢已捕获内容）。 */
        val draftId: String? = null,
        /** 本次输入，供「重试」原样重跑。 */
        val input: String? = null
    ) : QuickState
}

/**
 * 一键起稿会话：Project 信封 → draft-create → outline-suggest → outline-apply → quick-assemble。
 * 大纲是规则型建议，不联网；装配预览失败不回滚草稿（只标记 previewFailed）。
 */
class QuickSession(
    private val store: DraftStore,
    private val inbox: CaptureInbox = CaptureInbox(store.root),
    private val envelope: QuickProjectEnvelope? = null
) {
    private val _state = MutableStateFlow<QuickState>(QuickState.Idle)
    val state: StateFlow<QuickState> = _state.asStateFlow()

    /**
     * A2 V1：多源合并起稿——每个来源一段（标题+正文）合成一份输入，再走同一流程。
     * 没有非空来源时明确失败，不建空稿。
     */
    suspend fun runMulti(
        title: String,
        sources: List<MultiSourceDraft.Source>,
        style: StyleProfile? = null,
    ): QuickState {
        val merged = MultiSourceDraft.merge(sources)
        if (merged.isBlank()) {
            val failed = QuickState.Failed("没有可合并的来源")
            _state.value = failed
            return failed
        }
        return run(title, merged, style)
    }

    /**
     * A2 V1：断点续跑——装配失败后只重跑装配，不重新捕获/大纲。
     * 只有当前状态是 Done（且草稿还在盘上）才续跑，否则明确失败。
     */
    suspend fun retryAssemble(): QuickState {
        val current = _state.value as? QuickState.Done
            ?: return QuickState.Failed("没有可续跑的草稿").also { _state.value = it }
        val draftId = current.draft.textOrNull("id").orEmpty()
        val draft = store.load(draftId)
            ?: return QuickState.Failed("续跑草稿不存在：$draftId", draftId = draftId).also { _state.value = it }
        _state.value = QuickState.Running(QuickPhase.ASSEMBLE)
        val markdown = runCatching { store.assemble(draft) }
            .map { it["markdown"]?.jsonPrimitive?.content.orEmpty() }
            .getOrDefault("")
        val done = QuickState.Done(
            draft = draft,
            markdown = markdown,
            outlineCount = OutlineOps.parse(draft).size,
            previewFailed = markdown.isBlank(),
            reused = true,
            projectId = draft["project_id"]?.jsonPrimitive?.contentOrNull,
            envelopeNote = current.envelopeNote,
        )
        _state.value = done
        return done
    }

    /** A2 V1：按章节分别起稿（每章一份草稿，互不拖累；失败章节记录原因，继续下一章）。 */
    data class Chaptered(val draftIds: List<String>, val failed: Int, val firstError: String?)

    suspend fun runChapters(
        title: String,
        chapters: List<MultiSourceDraft.Source>,
        style: StyleProfile? = null,
    ): Chaptered {
        val ids = mutableListOf<String>()
        var failed = 0
        var firstError: String? = null
        chapters.filter { it.text.isNotBlank() }.forEachIndexed { index, chapter ->
            val name = chapter.name.trim().ifBlank { (index + 1).toString() }
            val state = run(title + " · " + name, chapter.text, style)
            when (state) {
                is QuickState.Done -> ids += state.draft.textOrNull("id").orEmpty()
                is QuickState.Failed -> {
                    failed++
                    if (firstError == null) firstError = name + "：" + state.message
                }
                else -> {}
            }
        }
        return Chaptered(ids, failed, firstError)
    }

    /**
     * A2 V2：增量重起稿——按章节标题对齐新旧素材，只重建变化段并复用未变段。
     * 只用于已有草稿；草稿不存在明确失败。
     */
    suspend fun rebuildFromSource(draftId: String, newText: String): QuickState {
        val draft = store.load(draftId)
            ?: return QuickState.Failed("草稿不存在：$draftId", draftId = draftId).also { _state.value = it }
        val result = IncrementalDraft.rebuild(blockListOf(draft), newText)
        val updated = JsonObject(draft.toMutableMap().apply {
            this["blocks"] = JsonArray(result.blocks)
        })
        val digest = store.recomputeDigest(updated)
        val withDigest = JsonObject(updated.toMutableMap().apply {
            if (digest != null) this["digest"] = JsonPrimitive(digest)
        })
        store.save(withDigest)
        _state.value = QuickState.Running(QuickPhase.ASSEMBLE)
        val markdown = runCatching { store.assemble(withDigest) }
            .map { it["markdown"]?.jsonPrimitive?.content.orEmpty() }
            .getOrDefault("")
        val done = QuickState.Done(
            draft = withDigest,
            markdown = markdown,
            outlineCount = OutlineOps.parse(withDigest).size,
            previewFailed = markdown.isBlank(),
            reused = true,
            projectId = withDigest["project_id"]?.jsonPrimitive?.contentOrNull,
            incremental = result,
        )
        _state.value = done
        return done
    }

    suspend fun run(title: String, text: String, style: StyleProfile? = null): QuickState {
        val effectiveTitle = title.ifBlank { QuickBrief.parse(text).title ?: QuickTitles.suggest(text) }
        var capturedId: String? = null
        _state.value = QuickState.Running(QuickPhase.CAPTURE)
        return try {
            // A2 V2：素材原文存档，供段落级溯源（失败不影响起稿）。
        runCatching {
            SourceTextStore(store.root).save(effectiveTitle, text)
        }
        val binding = envelope?.bind(effectiveTitle)
            val projectId = (binding as? QuickEnvelope.Bound)?.projectId
            val note = (binding as? QuickEnvelope.Unbound)?.let { it.code + " " + it.reason }
            val captured = inbox.capture(store, effectiveTitle, text, projectId)
            capturedId = captured.draftId
            var created = store.load(captured.draftId) ?: error("捕获草稿落盘失败")
            // 复用旧草稿 / 信封晚到时补绑：只加 project_id 并按 core 重算 digest。
            if (projectId != null && created["project_id"]?.jsonPrimitive?.contentOrNull.isNullOrBlank()) {
                created = attachProject(created, projectId)
            }
            _state.value = QuickState.Running(QuickPhase.OUTLINE)
            var withOutline = applySuggestedOutline(created)
            // A2 V1：风格模板进起稿——套用规则（禁词/术语），有改动才重算 digest 并落盘。
            if (style != null) {
                val result = StyleApplier.apply(blockListOf(withOutline), style)
                if (result.changed) {
                    val updated = JsonObject(withOutline.toMutableMap().apply {
                        this["blocks"] = JsonArray(result.blocks)
                    })
                    val digest = store.recomputeDigest(updated)
                    val withDigest = JsonObject(updated.toMutableMap().apply {
                        if (digest != null) this["digest"] = JsonPrimitive(digest)
                    })
                    store.save(withDigest)
                    withOutline = withDigest
                }
            }
            _state.value = QuickState.Running(QuickPhase.ASSEMBLE)
            val markdown = runCatching { store.assemble(withOutline) }
                .map { it["markdown"]?.jsonPrimitive?.content.orEmpty() }
                .getOrDefault("")
            QuickState.Done(
                draft = withOutline,
                markdown = markdown,
                outlineCount = OutlineOps.parse(withOutline).size,
                previewFailed = markdown.isBlank(),
                reused = captured.reused,
                projectId = withOutline["project_id"]?.jsonPrimitive?.contentOrNull,
                envelopeNote = note
            ).also { _state.value = it }
        } catch (c: CancellationException) {
            // 用户取消：回到可再操作的 Idle，不把取消当成失败。
            _state.value = QuickState.Idle
            throw c
        } catch (t: Throwable) {
            QuickState.Failed(
                message = t.message ?: t.javaClass.simpleName,
                draftId = capturedId,
                input = text
            ).also { _state.value = it }
        }
    }

    /** 大纲失败不阻断首稿：返回原草稿。 */
    private suspend fun applySuggestedOutline(draft: JsonObject): JsonObject {
        val suggested = runCatching { store.suggestOutline(draft) }.getOrNull() ?: return draft
        val outline = suggested["outline"] as? JsonArray ?: return draft
        if (outline.isEmpty()) return draft
        return runCatching { store.applyOutline(draft, outline) }.getOrDefault(draft)
    }

    /** 只加 project_id，digest 由 core canonical 重算；算不出就保留原稿（不写假 digest）。 */
    private suspend fun attachProject(draft: JsonObject, projectId: String): JsonObject {
        val fields = draft.toMutableMap()
        fields["project_id"] = JsonPrimitive(projectId)
        val withoutDigest = JsonObject(fields)
        val digest = store.recomputeDigest(withoutDigest) ?: return draft
        fields["digest"] = JsonPrimitive(digest)
        val bound = JsonObject(fields)
        store.save(bound)
        return bound
    }

    /**
     * 恢复最近一次草稿（v3 F3 联动）：读盘后重算大纲数与装配预览，
     * 让从编辑器返回 Quick 时看到的是同一份最新内容，而不是空白 Idle。
     */
    suspend fun restore(draftId: String): QuickState? {
        val draft = store.load(draftId) ?: return null
        val markdown = runCatching { store.assemble(draft) }
            .map { it["markdown"]?.jsonPrimitive?.content.orEmpty() }
            .getOrDefault("")
        val done = QuickState.Done(
            draft = draft,
            markdown = markdown,
            outlineCount = OutlineOps.parse(draft).size,
            previewFailed = markdown.isBlank(),
            reused = true,
            projectId = draft["project_id"]?.jsonPrimitive?.contentOrNull,
            envelopeNote = null
        )
        _state.value = done
        return done
    }

    fun reset() {
        _state.value = QuickState.Idle
    }
}
