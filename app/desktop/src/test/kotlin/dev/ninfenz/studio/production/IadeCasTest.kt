package dev.ninfenz.studio.production

import java.io.File
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class IadeCasTest {
    @Test
    fun writesOnceAndRejectsCorruption() {
        val root = File.createTempFile("nf-cas-", "").apply { delete(); mkdirs() }
        val cas = IadeCas(root)
        val digest = cas.putText("hello")
        assertEquals(digest, cas.putText("hello"))
        assertEquals("hello", cas.readText(digest))
        File(root, digest).writeText("tampered")
        assertNull(cas.readText(digest))
        assertTrue(cas.exists(digest))
    }
}
