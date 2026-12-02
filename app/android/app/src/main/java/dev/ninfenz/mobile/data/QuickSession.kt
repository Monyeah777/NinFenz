package dev.ninfenz.mobile.data

import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.serialization.json.JsonObject

/** Quick 后端会话状态（无 UI）：素材 → 草稿 → Markdown。 */
sealed interface QuickState {
    data object Idle : QuickState
    data object Running : QuickState
    data class Done(val draft: JsonObject, val markdown: String) : QuickState
    data class Failed(val message: String) : QuickState
}

class QuickSession(private val store: DraftStore) {
    private val _state = MutableStateFlow<QuickState>(QuickState.Idle)
    val state: StateFlow<QuickState> = _state.asStateFlow()

    suspend fun run(title: String, text: String): QuickState {
        _state.value = QuickState.Running
        return try {
            val draft = store.create(title, text)
            val result = store.assemble(draft)
            val md = result["markdown"]?.let { (it as? kotlinx.serialization.json.JsonPrimitive)?.content }.orEmpty()
            QuickState.Done(draft, md).also { _state.value = it }
        } catch (t: Throwable) {
            QuickState.Failed(t.message ?: t.javaClass.simpleName).also { _state.value = it }
        }
    }

    fun reset() {
        _state.value = QuickState.Idle
    }
}
