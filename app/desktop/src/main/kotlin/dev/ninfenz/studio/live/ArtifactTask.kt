package dev.ninfenz.studio.live

import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable

@Serializable
data class SelectedNode(
    @SerialName("node_id") val nodeId: String,
    val type: String,
    val range: List<Int>? = null,
)

@Serializable
data class AnnotationRef(
    val id: String,
    val text: String,
)

@Serializable
data class TaskStep(
    val id: String,
    val op: String,
    @SerialName("node_ids") val nodeIds: List<String>,
    val effect: String,
    val risk: String,
    val reversible: Boolean,
    val expected: String,
)

@Serializable
data class ArtifactTask(
    val schema: String = "nf-artifact-task/1",
    val id: String,
    @SerialName("graph_id") val graphId: String,
    val revision: Int,
    val goal: String,
    val mode: String = "co_pilot",
    val granularity: String,
    val selection: List<SelectedNode>,
    val annotations: List<AnnotationRef>,
    val constraints: List<String>,
    val plan: List<TaskStep>,
    val expected: String,
    val status: String = "planned",
)

@Serializable
data class PatchOp(
    val op: String,
    @SerialName("node_id") val nodeId: String,
    val text: String,
    @SerialName("before_digest") val beforeDigest: String,
)

@Serializable
data class ArtifactPatch(
    val schema: String = "nf-artifact-patch/1",
    val id: String,
    @SerialName("task_id") val taskId: String,
    @SerialName("base_revision") val baseRevision: Int,
    @SerialName("base_graph_digest") val baseGraphDigest: String,
    val ops: List<PatchOp>,
    val digest: String,
)

data class DiffEntry(
    val nodeId: String,
    val kind: String,
    val before: String,
    val after: String,
)

data class RunResult(
    val exit: Int,
    val stdout: String,
    val stderr: String,
    val timedOut: Boolean,
)

data class DemoRun(
    val task: ArtifactTask,
    val patch: ArtifactPatch,
    val diffs: List<DiffEntry>,
    val output: String,
)
