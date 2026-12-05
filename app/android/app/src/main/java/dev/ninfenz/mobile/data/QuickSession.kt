package dev.ninfenz.mobile.data

import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put

/** Quick 后端会话状态（无 UI）：素材 → 项目信封 → 草稿 → 大纲 → Markdown 预览。 */
sealed interface QuickState {
    data object Idle : QuickState
    data object Running : QuickState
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
        val envelopeNote: String? = null
    ) : QuickState
    data class Failed(val message: String) : QuickState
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

    suspend fun run(title: String, text: String): QuickState {
        _state.value = QuickState.Running
        return try {
            val binding = envelope?.bind(title)
            val projectId = (binding as? QuickEnvelope.Bound)?.projectId
            val note = (binding as? QuickEnvelope.Unbound)?.let { it.code + " " + it.reason }
            val captured = inbox.capture(store, title, text, projectId)
            var created = store.load(captured.draftId) ?: error("捕获草稿落盘失败")
            // 复用旧草稿 / 信封晚到时补绑：只加 project_id 并按 core 重算 digest。
            if (projectId != null && created["project_id"]?.jsonPrimitive?.contentOrNull.isNullOrBlank()) {
                created = attachProject(created, projectId)
            }
            val withOutline = applySuggestedOutline(created)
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

    fun reset() {
        _state.value = QuickState.Idle
    }
}
