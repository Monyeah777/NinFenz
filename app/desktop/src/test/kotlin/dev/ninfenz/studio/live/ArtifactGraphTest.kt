package dev.ninfenz.studio.live

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotEquals
import org.junit.Test

class ArtifactGraphTest {
    @Test
    fun digestChangesWithContentButNotWithCopy() {
        val a = contentDigest("alpha")
        val b = contentDigest("beta")
        assertNotEquals(a, b)
        assertEquals(a, contentDigest("alpha"))
    }

    @Test
    fun moduleExpansionOnlyContains() {
        val graph = ArtifactGraph(
            id = "ag_x", revision = 1,
            nodes = listOf(
                ArtifactNode("n_module", "module", "m", "a".repeat(64)),
                ArtifactNode("n_code", "code", "c", "b".repeat(64)),
                ArtifactNode("n_ref", "dataset", "d", "c".repeat(64)),
            ),
            edges = listOf(
                ArtifactEdge("n_module", "n_code", "contains"),
                ArtifactEdge("n_module", "n_ref", "references"),
            ), digest = "d".repeat(64),
        )
        assertEquals(listOf("n_code"), graph.containedBy("n_module").map { it.id })
        assertEquals(listOf("n_ref"), graph.referencedBy("n_module").map { it.id })
    }
}
