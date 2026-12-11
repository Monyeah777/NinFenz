package dev.ninfenz.studio.production

import dev.ninfenz.studio.core.CoreBridge
import dev.ninfenz.studio.core.CoreResponse
import java.io.File
import kotlinx.serialization.json.JsonObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class IadeSampleTest {
    private class FakeBridge : CoreBridge {
        override val backendName: String = "fake"
        override fun abiVersion(): String? = "nf-app-core/1"
        override fun loadDiagnostic(): String? = null
        override suspend fun call(op: String, payload: JsonObject): CoreResponse =
            CoreResponse.failure("NF-E-003", "sample should not call core", "fix", 2)
    }

    @Test
    fun loadsSampleIdempotently() {
        val home = File.createTempFile("nf-sample-", "").apply { delete(); mkdirs() }
        val service = IadeService(home, FakeBridge())
        assertTrue(service.loadSample().ok)
        assertEquals(1, service.sources().size)
        val id = service.sources().single().id
        assertEquals(1, service.annotations(id).size)
        assertTrue(service.loadSample().ok)
        assertEquals(1, service.annotations(id).size)
    }
}
