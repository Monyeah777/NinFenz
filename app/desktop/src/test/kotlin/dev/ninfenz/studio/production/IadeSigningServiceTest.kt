package dev.ninfenz.studio.production

import java.io.File
import org.junit.Assert.assertTrue
import org.junit.Test

class IadeSigningServiceTest {
    @Test
    fun signsVerifiesAndPersistsKey() {
        val home = File.createTempFile("nf-sign-", "").apply { delete(); mkdirs() }
        val first = IadeSigningService(home)
        val payload = "asset-payload".toByteArray(Charsets.UTF_8)
        val signature = first.sign(payload)
        assertTrue(first.verify(payload, signature, first.publicKeyBase64()))
        assertTrue(!first.verify("tampered".toByteArray(Charsets.UTF_8), signature, first.publicKeyBase64()))
        val second = IadeSigningService(home)
        assertTrue(second.verify(payload, signature, second.publicKeyBase64()))
        assertTrue(first.fingerprint() == second.fingerprint())
        assertTrue(first.fingerprint().length == 64)
    }
}
