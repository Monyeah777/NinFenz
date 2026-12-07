package dev.ninfenz.studio.core

import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.buildJsonObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Test

class CoreBridgeAllowlistTest {
    @Test
    fun rejectsOpOutsideAppAllowlistBeforeNativeLoad() = runBlocking {
        val response = CoreBridgeJna().call("__not_an_app_op__", buildJsonObject {})
        assertFalse(response.ok)
        assertEquals("NF-E-003", response.error?.code)
    }
}
