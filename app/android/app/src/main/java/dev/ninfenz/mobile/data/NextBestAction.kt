package dev.ninfenz.mobile.data

/** 本地“下一最佳动作”建议（C10 L5）：纯规则、可解释，不调模型。 */
data class NextBestAction(val id: String, val reason: String)

object NextBestActions {

    fun suggest(
        blocks: Int,
        hasOutline: Boolean,
        versions: Int,
        styleName: String?,
        qualityIssues: Int
    ): NextBestAction = when {
        blocks == 0 -> NextBestAction("write", "还没有正文：先写一段或导入素材")
        !hasOutline -> NextBestAction("outline", "正文已有但没大纲：先生成/保存大纲再写")
        versions == 0 -> NextBestAction("save_version", "还没有版本：先存一个命名版本再继续改")
        qualityIssues > 0 -> NextBestAction("quality_fix", "质量面板有 $qualityIssues 条建议：先处理阻断项")
        styleName.isNullOrBlank() -> NextBestAction("set_style", "还没有风格档案：定术语/禁词后建议会更一致")
        else -> NextBestAction("export", "正文/大纲/版本/风格都齐了：可以装配导出")
    }
}
