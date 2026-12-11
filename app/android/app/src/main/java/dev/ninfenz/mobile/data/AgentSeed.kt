package dev.ninfenz.mobile.data

/** 选中文本 → Agent 的一次性种子（详情页打开后取走，不常驻）。 */
object AgentSeed {
    private var draftId: String? = null
    private var selection: String? = null

    fun put(draftId: String, selection: String) {
        this.draftId = draftId
        this.selection = selection
    }

    fun take(): Pair<String?, String?> {
        val result = draftId to selection
        draftId = null
        selection = null
        return result
    }

    fun clear() {
        draftId = null
        selection = null
    }
}
