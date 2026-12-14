package dev.ninfenz.studio.live

import kotlinx.serialization.encodeToString
import kotlinx.serialization.json.Json

/** 确定性本地 ADE demo：不调用模型、不联网；只演示 selection→plan→run→patch→diff。 */
class DemoAgent(private val runner: JavaRunner = JavaRunner()) {
    private val json = Json { encodeDefaults = true; explicitNulls = false }

    fun plan(graph: ArtifactGraph, selection: SelectionContext, goal: String): ArtifactTask {
        if (selection.granularity != Granularity.MODULE) {
            throw LiveError("NF-ART-002", "demo 只在 module 粒度写入", "切到 module 粒度")
        }
        val module = selection.nodes.firstOrNull { it.type == "module" }
            ?: throw LiveError("NF-ART-004", "没有选中 module 节点", "在图中选中 q3 module")
        val writable = graph.containedBy(module.nodeId)
        val code = writable.firstOrNull { it.type == "code" }
            ?: throw LiveError("NF-ART-004", "module 未包含 code 节点", "恢复 demo fixture")
        val report = writable.firstOrNull { it.type == "artifact" }
            ?: throw LiveError("NF-ART-004", "module 未包含 artifact 节点", "恢复 demo fixture")
        val data = graph.referencedBy(module.nodeId).firstOrNull { it.type == "dataset" }
            ?: throw LiveError("NF-ART-004", "module 未 reference dataset", "恢复 demo fixture")
        val block = graph.referencedBy(module.nodeId).firstOrNull { it.type == "block" }

        val steps = buildList {
            add(TaskStep("s1", "read", listOfNotNull(data.id, block?.id), "read", "R0", true, "读取 metrics 与证据"))
            add(TaskStep("s2", "validate", listOf(data.id), "read", "R0", true, "Q3 行有效"))
            add(TaskStep("s3", "patch", listOf(code.id), "write", "R1", true, "更新 Java 常量"))
            add(TaskStep("s4", "patch", listOf(report.id), "write", "R1", true, "更新 report"))
            add(TaskStep("s5", "run", listOf(code.id), "read", "R2", true, "Java 输出与 Q3 一致"))
            add(TaskStep("s6", "diff", listOf(code.id, report.id), "read", "R0", true, "生成 typed diff"))
        }
        val id = "at_" + sha256("$goal|${selection.revision}|${selection.nodes.joinToString { it.nodeId }}").take(12)
        return ArtifactTask(
            id = id,
            graphId = graph.id,
            revision = graph.revision,
            goal = goal,
            granularity = selection.granularity.wire,
            selection = selection.nodes,
            annotations = selection.annotations,
            constraints = selection.constraints,
            plan = steps,
            expected = "report and code use Q3 metrics",
        )
    }

    fun execute(
        task: ArtifactTask,
        graph: ArtifactGraph,
        metric: Metric,
        codeText: String,
        reportText: String,
    ): DemoRun {
        if (task.revision != graph.revision) {
            throw LiveError("NF-ART-001", "任务基于 revision ${task.revision}，当前 ${graph.revision}", "重算计划")
        }
        if (task.granularity != Granularity.MODULE.wire) {
            throw LiveError("NF-ART-002", "当前 demo 只允许 module 粒度写入", "改粒度或只读")
        }
        val module = task.selection.firstOrNull { it.type == "module" }
            ?: throw LiveError("NF-ART-004", "selection 缺 module", "重选 q3 module")
        val writable = graph.containedBy(module.nodeId).map { it.id }.toSet()
        val codeNode = graph.containedBy(module.nodeId).firstOrNull { it.type == "code" }
            ?: throw LiveError("NF-ART-004", "module 缺 code", "恢复 demo")
        val reportNode = graph.containedBy(module.nodeId).firstOrNull { it.type == "artifact" }
            ?: throw LiveError("NF-ART-004", "module 缺 artifact", "恢复 demo")
        if (codeNode.id !in writable || reportNode.id !in writable) {
            throw LiveError("NF-ART-002", "写入节点不在 module scope", "不要越界")
        }

        val newCode = patchCode(codeText, metric)
        val newReport = reportFor(metric)
        val run = runner.run(newCode)
        val expected = expectedOutput(metric)
        if (run.timedOut || run.exit != 0) {
            throw LiveError("NF-ART-006", "Java 运行失败：exit=${run.exit} ${run.stderr}".trim(), "检查源码或运行时")
        }
        if (run.stdout.trim() != expected) {
            throw LiveError("NF-ART-006", "输出不符合预期：${run.stdout.trim()} != $expected", "检查 metrics/code 补丁")
        }

        val ops = listOf(
            PatchOp("replace-code", codeNode.id, newCode, codeNode.digest),
            PatchOp("replace-artifact", reportNode.id, newReport, reportNode.digest),
        )
        val patch = signPatch(task, graph, ops)
        val diffs = listOf(
            DiffEntry(codeNode.id, "code", codeText, newCode),
            DiffEntry(reportNode.id, "artifact", reportText, newReport),
        )
        return DemoRun(task, patch, diffs, run.stdout.trim())
    }

    private fun patchCode(code: String, metric: Metric): String {
        val revenue = String.format(java.util.Locale.ROOT, "%.1f", metric.revenue)
        val growth = String.format(java.util.Locale.ROOT, "%.2f", metric.growth)
        return code
            .replace(Regex("REVENUE\\s*=\\s*[0-9.]+"), "REVENUE = $revenue")
            .replace(Regex("GROWTH\\s*=\\s*[0-9.]+"), "GROWTH = $growth")
    }

    private fun reportFor(metric: Metric): String =
        "# Q3 report\n\nQ3 revenue was ${metric.revenueText()}, growth ${metric.growthPercent()}.\n"

    private fun expectedOutput(metric: Metric): String =
        "Q3 revenue=${metric.revenueText()} growth=${metric.growthPercent()}"

    private fun signPatch(task: ArtifactTask, graph: ArtifactGraph, ops: List<PatchOp>): ArtifactPatch {
        val base = ArtifactPatch(
            id = "pt_" + task.id.removePrefix("at_"),
            taskId = task.id,
            baseRevision = graph.revision,
            baseGraphDigest = graph.digest,
            ops = ops,
            digest = "",
        )
        return base.copy(digest = sha256(json.encodeToString(base)))
    }
}
