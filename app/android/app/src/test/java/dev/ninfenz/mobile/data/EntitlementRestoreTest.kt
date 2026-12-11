package dev.ninfenz.mobile.data

import androidx.test.core.app.ApplicationProvider
import dev.ninfenz.mobile.FakeCoreBridge
import dev.ninfenz.mobile.core.Core
import dev.ninfenz.mobile.core.CoreResponse
import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config

/**
 * Pro 离线授权的**恢复路径**（安全敏感，之前只有纯策略被测）。
 *
 * 关键判据是 fail-closed：本地存的码被改过、核心验签失败、核心缺席——任何一种都必须回默认层级，
 * 不能因为"以前激活过"就继续放开 Pro 能力。
 */
@RunWith(RobolectricTestRunner::class)
@Config(sdk = [34])
class EntitlementRestoreTest {

    private lateinit var ctx: android.content.Context

    @Before
    fun setUp() {
        ctx = ApplicationProvider.getApplicationContext()
        FeatureGate.resetForTest()
        ctx.getSharedPreferences("nf_license", android.content.Context.MODE_PRIVATE).edit().clear().commit()
    }

    @After
    fun tearDown() {
        Core.installForTest(null)
        FeatureGate.resetForTest()
    }

    private fun storeCode(code: String) {
        ctx.getSharedPreferences("nf_license", android.content.Context.MODE_PRIVATE).edit()
            .putString("license_code", code).commit()
    }

    private fun licenseResponse(valid: Boolean, edition: String) = CoreResponse.ok(
        buildJsonObject {
            put("schema", "nf-license-verify/1")
            put("valid", valid)
            put("edition", edition)
            put("major", 0)
            put("order", "ord-1")
        }
    )

    @Test
    fun forgedStoredCodeFallsBackToDefaultTier() = runBlocking {
        storeCode("NF1.forged.payload")
        Core.installForTest(FakeCoreBridge().enqueue(licenseResponse(false, "")))

        EntitlementStore.restore(ctx)

        assertEquals(FeatureGate.defaultTier(), FeatureGate.tier())
        assertEquals("伪造码不得放开 Pro 能力", FeatureGate.Tier.FREE, FeatureGate.defaultTier())
    }

    @Test
    fun validStoredCodeRestoresPro() = runBlocking {
        storeCode("NF1.valid.payload")
        Core.installForTest(FakeCoreBridge().enqueue(licenseResponse(true, "pro")))

        EntitlementStore.restore(ctx)

        assertEquals(FeatureGate.Tier.PRO, FeatureGate.tier())
    }

    @Test
    fun coreAbsentFallsBackToDefaultTier() = runBlocking {
        storeCode("NF1.valid.payload")
        Core.installForTest(FakeCoreBridge().enqueue(CoreResponse.failure("NF-E-005", "核心缺席", "装核心", 4)))

        EntitlementStore.restore(ctx)

        assertEquals("核心缺席时必须回默认层级，不能沿用上次的 Pro", FeatureGate.defaultTier(), FeatureGate.tier())
    }

    @Test
    fun activateWithInvalidCodeDoesNotPersist() = runBlocking {
        Core.installForTest(FakeCoreBridge().enqueue(licenseResponse(false, "")))

        val state = EntitlementStore.activate(ctx, "NF1.bad.signature")

        assertFalse(state.valid)
        assertFalse("验签失败不得落盘", EntitlementStore.isActivated(ctx))
        assertEquals(FeatureGate.defaultTier(), FeatureGate.tier())
    }

    @Test
    fun activateWithValidCodePersistsAndSwitchesTier() = runBlocking {
        Core.installForTest(FakeCoreBridge().enqueue(licenseResponse(true, "pro")))

        val state = EntitlementStore.activate(ctx, "  NF1.good.code  ")

        assertTrue(state.valid)
        assertEquals("激活成功后应落盘（去空白）", "NF1.good.code", EntitlementStore.storedCode(ctx))
        assertEquals(FeatureGate.Tier.PRO, FeatureGate.tier())
    }

    @Test
    fun deactivateClearsTier() = runBlocking {
        Core.installForTest(FakeCoreBridge().enqueue(licenseResponse(true, "pro")))
        EntitlementStore.activate(ctx, "NF1.good.code")

        EntitlementStore.deactivate(ctx)

        assertEquals(FeatureGate.defaultTier(), FeatureGate.tier())
        assertFalse(EntitlementStore.isActivated(ctx))
    }
}
