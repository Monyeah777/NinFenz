package dev.ninfenz.studio.core

import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Assume.assumeTrue
import org.junit.Test

class LicenseVerifyTest {
    @Test
    fun invalidCodeIsAValidQueryWithValidFalse() = runBlocking {
        assumeTrue("nf_app_core.dll 不在场，跳过", CoreBridgeJna.locateDll() != null)
        val response = CoreBridgeJna().call("license-verify", buildJsonObject { put("code", "not-a-license") })
        assertTrue(response.error?.message ?: "license-verify failed", response.ok)
        val result = response.resultObject()
        assertTrue(result != null)
        assertFalse(result!!["valid"]?.toString() == "true")
    }
}
