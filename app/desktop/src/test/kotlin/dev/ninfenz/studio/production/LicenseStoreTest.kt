package dev.ninfenz.studio.production

import java.io.File
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class LicenseStoreTest {
    @Test
    fun savesLoadsAndClears() {
        val home = File.createTempFile("nf-license-", "").apply { delete(); mkdirs() }
        val store = LicenseStore(home)
        assertNull(store.load())
        store.save("  NF-TEST  ")
        assertEquals("NF-TEST", store.load())
        store.clear()
        assertNull(store.load())
    }
}
