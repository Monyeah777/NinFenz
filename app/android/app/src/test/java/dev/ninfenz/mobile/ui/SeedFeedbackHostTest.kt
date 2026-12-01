package dev.ninfenz.mobile.ui

import android.content.Context
import androidx.test.core.app.ApplicationProvider
import dev.ninfenz.mobile.data.AppPrefs
import dev.ninfenz.mobile.data.SeedResult
import java.io.File
import kotlinx.coroutines.delay
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.yield
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertTrue
import org.junit.Assert.fail
import org.junit.Before
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config

/**
 * 库面 seed 反馈链路的宿主级回归：runSeed 完成后必须
 *   1) 把结果写进 host.seedState（Onboarding 仍读它）；
 *   2) 产生一条带单调 sequence 的 seedNotice（库页 Snackbar 消费）；
 *   3) 复位 seeding（否则 CTA 永久静默无响应）；
 *   4) refresh 后 host.packs 能看到刚装好的示例 Pack。
 */
@RunWith(RobolectricTestRunner::class)
@Config(sdk = [34])
class SeedFeedbackHostTest {

    private lateinit var context: Context
    private lateinit var prefs: AppPrefs

    @Before
    fun setUp() {
        context = ApplicationProvider.getApplicationContext()
        File(context.filesDir, "library").deleteRecursively()
        prefs = AppPrefs(context)
        prefs.sampleSeeded = false
    }

    /** runSeed/refresh 都通过 scope.launch 异步执行；轮询等待并给事件循环推进的机会。 */
    private suspend fun awaitTrue(what: String, timeoutMs: Long = 15_000, condition: () -> Boolean) {
        val deadline = System.currentTimeMillis() + timeoutMs
        while (!condition()) {
            if (System.currentTimeMillis() > deadline) fail("等待超时：" + what)
            yield()
            delay(10)
        }
    }

    @Test
    fun runSeedPublishesNoticeAndRefreshesLibrary() = runBlocking {
        val host = NfShellHost(context, this, prefs)

        host.runSeed()
        awaitTrue("seed 结束（seeding 复位）") { !host.seeding }
        awaitTrue("库面 refresh 出示例 Pack") { host.packs.packs.size == 1 }

        val result = host.seedState
        assertTrue("seed 应成功，实际：" + result, result is SeedResult.Installed)
        val notice = host.seedNotice
        assertNotNull("seed 完成后必须产生库面 Snackbar 事件", notice)
        assertEquals("事件里的结果必须与 seedState 一致", result, notice!!.result)
        assertFalse("seeding 必须在 seed 结束后复位（否则 CTA 无响应）", host.seeding)
        assertEquals("已安装产线包应为 creator-pack", "creator-pack", host.packs.packs.single().id)
    }

    @Test
    fun secondSeedIsAlreadyPresentAndProducesNewNotice() = runBlocking {
        val host = NfShellHost(context, this, prefs)
        host.runSeed()
        awaitTrue("首次 seed 结束") { !host.seeding }
        val first = host.seedNotice
        assertNotNull(first)

        host.runSeed()
        awaitTrue("二次 seed 结束") { !host.seeding }
        awaitTrue("二次 seed 事件产生") { host.seedNotice?.sequence != first!!.sequence }

        assertTrue("二次 seed 应返回 AlreadyPresent", host.seedState is SeedResult.AlreadyPresent)
        val second = host.seedNotice
        assertNotNull(second)
        assertTrue("重试必须产生新事件（否则 Snackbar 只出一次）", second!!.sequence > first!!.sequence)
    }
}
