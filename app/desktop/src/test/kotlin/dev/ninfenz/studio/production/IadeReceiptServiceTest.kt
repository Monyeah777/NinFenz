package dev.ninfenz.studio.production

import java.io.File
import dev.ninfenz.studio.core.J
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class IadeReceiptServiceTest {
    @Test
    fun verifiesCrossLanguageFixture() {
        val home = File("../fixtures/iade/cross").absoluteFile
        val receipt = J.parseObject(File(home, "iade/receipts/r_cross-test.json").readText(), "nf-iade-receipt")
        assertTrue(IadeReceiptService(home).verify(receipt))
    }

    @Test
    fun createsAndVerifiesReceipt() {
        val home = File.createTempFile("nf-receipt-", "").apply { delete(); mkdirs() }
        val service = IadeReceiptService(home)
        val response = service.create("a".repeat(64), "iade.export", "tester")
        assertTrue(response.error?.message ?: "create failed", response.ok)
        val receipt = response.resultObject()!!
        assertTrue(service.verify(receipt))
        assertTrue(File(home, "iade/receipts/" + receipt["id"]!!.toString().trim('"') + ".json").isFile)
        val tampered = JsonObject(receipt + ("operation" to kotlinx.serialization.json.JsonPrimitive("tampered")))
        assertFalse(service.verify(tampered))
    }
}
