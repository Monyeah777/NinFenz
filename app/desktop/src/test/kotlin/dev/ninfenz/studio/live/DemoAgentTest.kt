package dev.ninfenz.studio.live

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class DemoAgentTest {
    @Test
    fun planReferencesSelectedNodes() {
        val graph = ArtifactGraph(
            id = "ag_x", revision = 3,
            nodes = listOf(
                ArtifactNode("n_module-q3", "module", "m", "a".repeat(64)),
                ArtifactNode("n_code-revenue", "code", "c", "b".repeat(64)),
                ArtifactNode("n_artifact-report", "artifact", "r", "c".repeat(64)),
                ArtifactNode("n_dataset-metrics", "dataset", "d", "d".repeat(64)),
                ArtifactNode("n_block-q3", "block", "b", "e".repeat(64)),
            ),
            edges = listOf(
                ArtifactEdge("n_module-q3", "n_code-revenue", "contains"),
                ArtifactEdge("n_module-q3", "n_artifact-report", "contains"),
                ArtifactEdge("n_module-q3", "n_dataset-metrics", "references"),
                ArtifactEdge("n_module-q3", "n_block-q3", "references"),
            ),
            digest = "f".repeat(64),
        )
        val selection = expandSelection(graph, listOf(SelectedNode("n_module-q3", "module")), Granularity.MODULE)
        val task = DemoAgent().plan(graph, selection, "sync")
        assertEquals(3, task.revision)
        assertTrue(task.plan.any { it.nodeIds.contains("n_code-revenue") })
        assertTrue(task.plan.any { it.nodeIds.contains("n_artifact-report") })
        assertTrue(task.selection.any { it.nodeId == "n_code-revenue" })
    }

    @Test
    fun blockScopeRejectedAtPlan() {
        val graph = ArtifactGraph(
            id = "ag_x", revision = 1,
            nodes = listOf(
                ArtifactNode("n_block-q3", "block", "b", "a".repeat(64)),
            ),
            edges = emptyList(), digest = "b".repeat(64),
        )
        val selection = expandSelection(graph, listOf(SelectedNode("n_block-q3", "block")), Granularity.BLOCK)
        try {
            DemoAgent().plan(graph, selection, "sync")
            throw AssertionError("should reject")
        } catch (e: LiveError) {
            assertEquals("NF-ART-002", e.code)
        }
    }
}
