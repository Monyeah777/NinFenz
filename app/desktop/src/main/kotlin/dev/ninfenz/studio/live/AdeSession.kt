package dev.ninfenz.studio.live

import dev.ninfenz.studio.core.CoreBridge
import dev.ninfenz.studio.production.IadeService
import java.io.File
import java.nio.file.Files
import java.nio.file.StandardCopyOption
import kotlinx.serialization.encodeToString
import kotlinx.serialization.json.Json

/** LIVE-1 demo 的本地服务：IADE 管文档/标注，demo 文件管数据/代码/产物，图只存引用+摘要。 */
class AdeSession(
    private val home: File,
    private val bridge: CoreBridge? = null,
    private val providedIade: IadeService? = null,
    private val providedDocId: String? = null,
) {
    private val json = Json { prettyPrint = true; encodeDefaults = true; explicitNulls = false }
    private val lock = Any()
    private val demoHome = File(home, "live-demo")
    private var iade: IadeService? = null
    private var graphValue: ArtifactGraph? = null
    private var revision = 0
    private var blockId: String = ""
    private var snapshot: Snapshot? = null

    data class Snapshot(val code: String, val report: String, val blockText: String, val revision: Int, val digest: String)

    fun reset() {
        synchronized(lock) {
            if (providedIade == null) {
                iade?.close()
                demoHome.deleteRecursively()
                demoHome.mkdirs()
                iade = if (bridge != null) IadeService(demoHome, bridge) else IadeService(demoHome)
            } else {
                demoHome.mkdirs()
                iade = providedIade
            }
            demoHome.mkdirs()
            val service = iade!!
            val docId = providedDocId ?: DOC_ID
            val response = if (service.document(docId) == null) {
                service.importTextBundle(docId, "brief.md", resource("brief.md"))
            } else {
                dev.ninfenz.studio.core.CoreResponse.ok(null)
            }
            if (!response.ok) throw LiveError("NF-ART-004", "无法导入 demo brief: ${response.error?.message}", "检查资源")
            val doc = service.document(docId) ?: throw LiveError("NF-ART-004", "demo brief 未落库", "重试 reset")
            blockId = service.blocks(doc).firstOrNull { it.text.contains("Q3 revenue was") }?.id
                ?: service.blocks(doc).firstOrNull()?.id
                ?: throw LiveError("NF-ART-004", "demo brief 没有块", "检查 brief.md")
            write("metrics.csv", resource("metrics.csv"))
            write("Revenue.java", resource("Revenue.java"))
            write("report.md", resource("report.md"))
            revision = 1
            graphValue = buildGraph()
            persist()
        }
    }

    fun graph(): ArtifactGraph = synchronized(lock) {
        ensure()
        graphValue!!
    }

    fun dataText(): String = synchronized(lock) { ensure(); read("metrics.csv") }

    fun codeText(): String = synchronized(lock) { ensure(); read("Revenue.java") }

    fun reportText(): String = synchronized(lock) { ensure(); read("report.md") }

    fun evidenceText(): String = synchronized(lock) { ensure(); blockText() }

    fun nodeText(nodeId: String): String = synchronized(lock) {
        ensure()
        val node = graphValue!!.node(nodeId) ?: throw LiveError("NF-ART-004", "未知节点 $nodeId", "刷新")
        when (node.type) {
            "dataset" -> read("metrics.csv")
            "code" -> read("Revenue.java")
            "artifact" -> read("report.md")
            "block" -> blockText()
            else -> node.label + "\n" + node.digest
        }
    }

    fun annotations(): List<AnnotationRef> = synchronized(lock) {
        ensure()
        val id = providedDocId ?: DOC_ID
        iade!!.annotations(id).map { AnnotationRef(it.id, it.text) }
    }

    fun annotate(nodeId: String, text: String): ArtifactGraph = synchronized(lock) {
        ensure()
        if (nodeId != BLOCK_NODE) throw LiveError("NF-ART-002", "demo 只允许给证据块加标注", "选 n_block-q3")
        val id = providedDocId ?: DOC_ID
        if (!iade!!.addAnnotation(id, blockId, text, "evidence")) {
            throw LiveError("NF-ART-004", "标注写入失败", "检查 IADE 数据库")
        }
        bump()
    }

    fun select(nodeIds: List<String>, granularity: Granularity): SelectionContext = synchronized(lock) {
        ensure()
        val base = expandSelection(graphValue!!, nodeIds.map { id ->
            val node = graphValue!!.node(id) ?: throw LiveError("NF-ART-004", "未知节点 $id", "刷新图")
            SelectedNode(id, node.type)
        }, granularity)
        base.copy(
            annotations = annotations(),
            constraints = listOf("Q3 must match metrics.csv", "do not touch Q1/Q2"),
        )
    }

    fun plan(selection: SelectionContext, goal: String): ArtifactTask = synchronized(lock) {
        ensure()
        val task = DemoAgent().plan(graphValue!!, selection, goal)
        persistTask(task)
        task
    }

    fun execute(task: ArtifactTask): DemoRun = synchronized(lock) {
        ensure()
        val metric = Metric.parseQ3(read("metrics.csv"))
        val run = DemoAgent().execute(task, graphValue!!, metric, read("Revenue.java"), read("report.md"))
        persistPatch(run.patch)
        run
    }

    fun apply(patch: ArtifactPatch): ArtifactGraph = synchronized(lock) {
        ensure()
        if (patch.baseRevision != revision || patch.baseGraphDigest != graphValue!!.digest) {
            throw LiveError("NF-ART-003", "补丁基线已变化", "重新规划")
        }
        for (op in patch.ops) {
            val node = graphValue!!.node(op.nodeId) ?: throw LiveError("NF-ART-004", "补丁节点不存在", "重新规划")
            if (node.digest != op.beforeDigest) {
                throw LiveError("NF-ART-003", "节点 ${op.nodeId} 的 before_digest 不匹配", "重新规划")
            }
            if (op.op !in setOf("replace-code", "replace-artifact", "replace-block")) {
                throw LiveError("NF-ART-004", "未知补丁 op ${op.op}", "重新规划")
            }
        }
        val before = Snapshot(read("Revenue.java"), read("report.md"), blockText(), revision, graphValue!!.digest)
        snapshot = before
        try {
            for (op in patch.ops) {
                when (op.op) {
                    "replace-code" -> write("Revenue.java", op.text)
                    "replace-artifact" -> write("report.md", op.text)
                    "replace-block" -> if (!iade!!.updateBlock(blockId, op.text)) {
                        throw LiveError("NF-ART-004", "块写回失败", "检查 IADE")
                    }
                }
            }
            bump()
            persistPatch(patch)
            graphValue!!
        } catch (t: Throwable) {
            restore(before)
            throw if (t is LiveError) t else LiveError("NF-ART-006", "apply 失败：${t.message}", "已回滚")
        }
    }

    fun rollback(): ArtifactGraph = synchronized(lock) {
        ensure()
        val s = snapshot ?: throw LiveError("NF-ART-004", "没有可回滚的快照", "先 apply 一次")
        restore(s)
        snapshot = null
        bump()
        graphValue!!
    }

    fun updateData(csv: String): ArtifactGraph = synchronized(lock) {
        ensure()
        Metric.parseQ3(csv)
        write("metrics.csv", csv)
        bump()
    }

    fun updateCode(code: String): ArtifactGraph = synchronized(lock) {
        ensure()
        write("Revenue.java", code)
        bump()
    }

    fun updateReport(text: String): ArtifactGraph = synchronized(lock) {
        ensure()
        write("report.md", text)
        bump()
    }

    fun updateBlock(nodeId: String, text: String): ArtifactGraph = synchronized(lock) {
        ensure()
        if (nodeId != BLOCK_NODE) throw LiveError("NF-ART-002", "只能编辑证据块", "选 n_block-q3")
        if (!iade!!.updateBlock(blockId, text)) throw LiveError("NF-ART-004", "块更新失败", "检查 IADE")
        bump()
    }

    fun close() {
        synchronized(lock) {
            if (providedIade == null) iade?.close()
            iade = null
        }
    }

    private fun ensure() {
        if (graphValue == null || iade == null) reset()
    }

    private fun bump(): ArtifactGraph {
        revision++
        graphValue = buildGraph()
        persist()
        return graphValue!!
    }

    private fun buildGraph(): ArtifactGraph {
        val service = iade!!
        val doc = service.document(providedDocId ?: DOC_ID) ?: throw LiveError("NF-ART-004", "demo brief 丢失", "reset")
        val block = service.blocks(doc).firstOrNull { it.id == blockId }
            ?: throw LiveError("NF-ART-004", "demo block 丢失", "reset")
        val data = read("metrics.csv")
        val code = read("Revenue.java")
        val report = read("report.md")
        val ann = service.annotations(providedDocId ?: DOC_ID)
        val blockDigest = contentDigest(block.text)
        val dataDigest = contentDigest(data)
        val codeDigest = contentDigest(code)
        val reportDigest = contentDigest(report)
        val moduleDigest = sha256(listOf(codeDigest, reportDigest, dataDigest).joinToString(":"))
        val annotationDigest = sha256(ann.joinToString("|") { it.id + "\u0000" + it.text })
        val nodes = listOf(
            ArtifactNode("n_asset-brief", "asset", "brief.md", contentDigest(doc.text), "iade:" + DOC_ID),
            ArtifactNode(BLOCK_NODE, "block", "evidence q3", blockDigest, "iade:" + DOC_ID + "#" + blockId),
            ArtifactNode("n_dataset-metrics", "dataset", "metrics.csv", dataDigest, "live-demo/metrics.csv"),
            ArtifactNode("n_code-revenue", "code", "Revenue.java", codeDigest, "live-demo/Revenue.java"),
            ArtifactNode("n_module-q3", "module", "q3 module", moduleDigest),
            ArtifactNode("n_artifact-report", "artifact", "report.md", reportDigest, "live-demo/report.md"),
            ArtifactNode("n_annotation-q3", "annotation", "q3 annotation", annotationDigest),
        )
        val edges = listOf(
            ArtifactEdge("n_module-q3", "n_code-revenue", "contains"),
            ArtifactEdge("n_module-q3", "n_artifact-report", "contains"),
            ArtifactEdge("n_module-q3", "n_dataset-metrics", "references"),
            ArtifactEdge("n_module-q3", BLOCK_NODE, "references"),
            ArtifactEdge(BLOCK_NODE, "n_asset-brief", "derived_from"),
            ArtifactEdge("n_annotation-q3", "n_module-q3", "annotates"),
        )
        val without = ArtifactGraph(id = GRAPH_ID, revision = revision, nodes = nodes, edges = edges, digest = "")
        return without.copy(digest = graphDigest(without))
    }

    private fun blockText(): String = iade!!.document(providedDocId ?: DOC_ID)?.let { doc ->
        iade!!.blocks(doc).firstOrNull { it.id == blockId }?.text
    } ?: ""

    private fun restore(s: Snapshot) {
        write("Revenue.java", s.code)
        write("report.md", s.report)
        iade?.updateBlock(blockId, s.blockText)
    }

    private fun read(name: String): String = File(demoHome, name).readText(Charsets.UTF_8)

    private fun write(name: String, text: String) {
        val target = File(demoHome, name)
        target.parentFile?.mkdirs()
        val tmp = File(target.parentFile, target.name + ".tmp")
        tmp.writeText(text, Charsets.UTF_8)
        Files.move(tmp.toPath(), target.toPath(), StandardCopyOption.REPLACE_EXISTING)
    }

    private fun resource(name: String): String =
        javaClass.getResourceAsStream("/live-demo/$name")?.bufferedReader(Charsets.UTF_8)?.use { it.readText() }
            ?: throw LiveError("NF-ART-004", "缺少 demo 资源 $name", "检查 resources/live-demo")

    private fun persist() {
        demoHome.mkdirs()
        File(demoHome, "graph.json").writeText(json.encodeToString(graphValue!!), Charsets.UTF_8)
    }

    private fun persistTask(task: ArtifactTask) {
        File(demoHome, "tasks").mkdirs()
        File(File(demoHome, "tasks"), task.id + ".json").writeText(json.encodeToString(task), Charsets.UTF_8)
    }

    private fun persistPatch(patch: ArtifactPatch) {
        File(demoHome, "patches").mkdirs()
        File(File(demoHome, "patches"), patch.id + ".json").writeText(json.encodeToString(patch), Charsets.UTF_8)
    }

    companion object {
        const val GRAPH_ID = "ag_live-demo"
        const val DOC_ID = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
        const val BLOCK_NODE = "n_block-q3"
    }
}
