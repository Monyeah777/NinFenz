package dev.ninfenz.mobile.data

import java.io.File

/** v3 §0.3-1 Project 信封的结果：绑定到真实项目，或说明为何没有（不伪造 project_id）。 */
sealed interface QuickEnvelope {
    data class Bound(val projectId: String) : QuickEnvelope
    data class Unbound(val code: String, val reason: String) : QuickEnvelope
}

/**
 * Quick 的隐形信封：新建草稿时自动创建一个真实的 `nf-project/1`。
 *
 * 只做「选包 → 建项目 → 返回 project_id」；项目文档由 [ProjectCreator] 走
 * canonical + project-validate 生成，Quick 不另造第二份引用。用户看不到“项目”，
 * Expert 打开时看到的是同一个项目。
 */
class QuickProjectEnvelope(
    private val filesDir: File,
    private val packs: () -> List<PackEntry>,
    private val preferredPackId: String = "creator-pack",
    private val creator: (File) -> ProjectCreator = { ProjectCreator(it) }
) {
    suspend fun bind(title: String): QuickEnvelope {
        val candidates = packs()
        val pack = candidates.firstOrNull { it.id == preferredPackId && usable(it) }
            ?: candidates.firstOrNull { usable(it) }
            ?: return QuickEnvelope.Unbound("NF-PCK-002", "内置示例 Pack 未安装")
        return when (val result = creator(filesDir).create(pack, title)) {
            is CreateProjectResult.Success -> QuickEnvelope.Bound(result.project.id)
            is CreateProjectResult.Failure -> QuickEnvelope.Unbound(result.code, result.message)
        }
    }

    private fun usable(pack: PackEntry): Boolean =
        File(pack.dir, PackSpecCatalog.MAIN).isFile &&
            File(pack.dir, "pipeline/main.nfg.json").isFile &&
            File(pack.dir, "protocol/nf-protocol-pack.json").isFile
}
