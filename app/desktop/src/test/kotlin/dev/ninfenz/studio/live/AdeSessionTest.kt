package dev.ninfenz.studio.live

import dev.ninfenz.studio.core.CoreBridge
import dev.ninfenz.studio.core.CoreResponse
import dev.ninfenz.studio.production.IadeService
import java.io.File
import kotlinx.serialization.json.JsonObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Assert.fail
import org.junit.Test

class AdeSessionTest {
    private class FakeBridge : CoreBridge {
        override val backendName: String = "fake"
        override fun abiVersion(): String? = "nf-app-core/1"
        override fun loadDiagnostic(): String? = null
        override suspend fun call(op: String, payload: JsonObject): CoreResponse =
            CoreResponse.failure("NF-E-003", "demo should not call core", "fix", 2)
    }

    private fun service(): AdeSession {
        val home = File.createTempFile("nf-live-", "").apply { delete(); mkdirs() }
        val service = AdeSession(home, FakeBridge())
        service.reset()
        return service
    }

    @Test
    fun reusesProvidedIadeAndDoesNotOwnIt() {
        val home = File.createTempFile("nf-live-shared-", "").apply { delete(); mkdirs() }
        val iade = IadeService(home, FakeBridge())
        val service = AdeSession(home, providedIade = iade)
        try {
            service.reset()
            assertTrue(iade.document(AdeSession.DOC_ID) != null)
            assertEquals(1, service.graph().nodes.count { it.type == "block" })
            service.close()
            // 外部 IadeService 仍可用；close 不应关掉它
            assertTrue(iade.sources().isNotEmpty())
        } finally {
            iade.close()
        }
    }

    @Test
    fun loadsThreeArtifactTypesAndModule() {
        val s = service()
        try {
            val g = s.graph()
            assertTrue(g.nodes.any { it.type == "dataset" })
            assertTrue(g.nodes.any { it.type == "code" })
            assertTrue(g.nodes.any { it.type == "artifact" })
            assertTrue(g.nodes.any { it.type == "block" })
            assertEquals(7, g.nodes.size)
            assertTrue(g.containedBy("n_module-q3").any { it.id == "n_code-revenue" })
            assertTrue(g.containedBy("n_module-q3").any { it.id == "n_artifact-report" })
        } finally {
            s.close()
        }
    }

    @Test
    fun dataEditChangesRevisionAndStalesTask() {
        val s = service()
        try {
            val original = s.graph()
            val selection = s.select(listOf("n_module-q3"), Granularity.MODULE)
            val task = s.plan(selection, "sync q3")
            val changed = s.updateData(s.dataText().replace("Q3,120,0.12", "Q3,150,0.15"))
            assertTrue(changed.revision > original.revision)
            try {
                s.execute(task)
                fail("stale task must be rejected")
            } catch (e: LiveError) {
                assertEquals("NF-ART-001", e.code)
            }
            val replanned = s.plan(s.select(listOf("n_module-q3"), Granularity.MODULE), "sync q3 again")
            val run = s.execute(replanned)
            assertTrue(run.output.contains("150.0"))
        } finally {
            s.close()
        }
    }

    @Test
    fun applyWritesCodeAndReportThenRollbackRestores() {
        val s = service()
        try {
            val task = s.plan(s.select(listOf("n_module-q3"), Granularity.MODULE), "sync q3")
            val run = s.execute(task)
            val beforeApply = s.graph()
            val applied = s.apply(run.patch)
            assertTrue(applied.revision > beforeApply.revision)
            assertTrue(s.codeText().contains("REVENUE = 120.0"))
            assertTrue(s.reportText().contains("Q3 revenue was 120.0"))
            s.rollback()
            assertTrue(s.codeText().contains("REVENUE = 100.0"))
            assertTrue(s.reportText().contains("pending"))
        } finally {
            s.close()
        }
    }

    @Test
    fun blockGranularityCannotPlanCodeWrite() {
        val s = service()
        try {
            val selection = s.select(listOf(AdeSession.BLOCK_NODE), Granularity.BLOCK)
            try {
                s.plan(selection, "sync q3")
                fail("block scope must not plan code patch")
            } catch (e: LiveError) {
                assertEquals("NF-ART-002", e.code)
            }
        } finally {
            s.close()
        }
    }
}
