package dev.ninfenz.mobile.data

import android.content.Context
import androidx.test.core.app.ApplicationProvider
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config

/** 配置存取：只在本机私有 prefs；空端点算未配置；温度夹到 0..20。 */
@RunWith(RobolectricTestRunner::class)
@Config(sdk = [34])
class AiConfigStoreTest {

    private fun store(): AiConfigStore {
        val ctx = ApplicationProvider.getApplicationContext<Context>()
        ctx.getSharedPreferences("nf_ai", Context.MODE_PRIVATE).edit().clear().commit()
        return AiConfigStore(ctx)
    }

    @Test
    fun roundTrip() {
        val s = store()
        s.save(AiConfig(endpoint = " https://h/v1 ", model = " m ", apiKey = " k ", temperature = 12))
        val loaded = s.load()
        assertEquals("https://h/v1", loaded.endpoint)
        assertEquals("m", loaded.model)
        assertEquals("k", loaded.apiKey)
        assertEquals(12, loaded.temperature)
        assertTrue(loaded.isConfigured)
    }

    @Test
    fun blankEndpointIsNotConfigured() {
        val s = store()
        s.save(AiConfig(endpoint = "  ", model = "m"))
        assertFalse(s.load().isConfigured)
    }

    @Test
    fun temperatureIsClamped() {
        val s = store()
        s.save(AiConfig(endpoint = "https://h", model = "m", temperature = 99))
        assertEquals(20, s.load().temperature)
        assertEquals(2.0, AiConfig(temperature = 99).temperatureValue(), 0.0001)
    }

    @Test
    fun clearRemovesConfig() {
        val s = store()
        s.save(AiConfig(endpoint = "https://h", model = "m", apiKey = "k"))
        s.clear()
        assertFalse(s.load().isConfigured)
    }
}
