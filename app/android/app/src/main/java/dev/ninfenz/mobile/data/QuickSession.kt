package dev.ninfenz.mobile.data

import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.jsonPrimitive

/** Quick 后端会话状态（无 UI）：素材 → 草稿 → 大纲 → Markdown 预览。 */
sealed interface QuickState {
    data object Idle : QuickState
    data object Running : QuickState
    data class Done(
        val draft: JsonObject,
        val markdown: String,
        val outlineCount: Int,
        val previewFailed: Boolean,
        /** A1：命中同内容草稿时复用，不重复建稿。 */
        val reused: Boolean = false
    ) : QuickState
    data class Failed(val message: String) : QuickState
}

/**
 * 一键起稿会话：draft-create → outline-suggest → outline-apply → quick-assemble。
 * 大纲是规则型建议，不联网；装配预览失败不回滚草稿（只标记 previewFailed）。
 */
class QuickSession(
    private val store: DraftStore,
    private val inbox: CaptureInbox = CaptureInbox(store.root)
) {
    private val _state = MutableStateFlow<QuickState>(QuickState.Idle)
    val state: StateFlow<QuickState> = _state.asStateFlow()

    suspend fun run(title: String, text: String): QuickState {
        _state.value = QuickState.Running
        return try {
            val captured = inbox.capture(store, title, text)
            val created = store.load(captured.draftId) ?: error("捕获草稿落盘失败")
            val withOutline = applySuggestedOutline(created)
            val markdown = runCatching { store.assemble(withOutline) }
                .map { it["markdown"]?.jsonPrimitive?.content.orEmpty() }
                .getOrDefault("")
            QuickState.Done(
                draft = withOutline,
                markdown = markdown,
                outlineCount = OutlineOps.parse(withOutline).size,
                previewFailed = markdown.isBlank(),
                reused = captured.reused
            ).also { _state.value = it }
        } catch (t: Throwable) {
            QuickState.Failed(t.message ?: t.javaClass.simpleName).also { _state.value = it }
        }
    }

    /** 大纲失败不阻断首稿：返回原草稿。 */
    private suspend fun applySuggestedOutline(draft: JsonObject): JsonObject {
        val suggested = runCatching { store.suggestOutline(draft) }.getOrNull() ?: return draft
        val outline = suggested["outline"] as? JsonArray ?: return draft
        if (outline.isEmpty()) return draft
        return runCatching { store.applyOutline(draft, outline) }.getOrDefault(draft)
    }

    fun reset() {
        _state.value = QuickState.Idle
    }
}
