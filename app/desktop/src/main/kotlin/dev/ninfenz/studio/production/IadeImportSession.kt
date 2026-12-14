package dev.ninfenz.studio.production

/** IADE 导入会话：只做阶段转移，不持有数据；重置不删除已保存资料。 */
class IadeImportSession {
    enum class Stage { EMPTY, SOURCE, PREVIEW, MAPPING, DRAFT }

    var stage: Stage = Stage.EMPTY
        private set

    fun open(source: IadeSource) {
        require(source.id.isNotBlank()) { "source id 不能为空" }
        stage = Stage.SOURCE
    }

    fun preview() {
        require(stage == Stage.SOURCE) { "非法转移：$stage -> PREVIEW" }
        stage = Stage.PREVIEW
    }

    fun mapping() {
        require(stage == Stage.PREVIEW) { "非法转移：$stage -> MAPPING" }
        stage = Stage.MAPPING
    }

    fun draft() {
        require(stage == Stage.MAPPING) { "非法转移：$stage -> DRAFT" }
        stage = Stage.DRAFT
    }

    /** 只清会话阶段；调用方负责不删除 service 中已保存的 sources/blocks。 */
    fun reset() {
        stage = Stage.EMPTY
    }
}
