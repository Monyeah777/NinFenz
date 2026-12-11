package dev.ninfenz.mobile.data

import android.content.Context
import androidx.test.core.app.ApplicationProvider
import org.junit.Assert.assertEquals
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config

/** B8 预算台账：当日累计、跨日归零、剩余不为负。 */
@RunWith(RobolectricTestRunner::class)
@Config(sdk = [34])
class AiBudgetLedgerTest {

    private fun prefs() = ApplicationProvider.getApplicationContext<Context>()
        .getSharedPreferences("nf_ai_ledger_" + System.nanoTime(), Context.MODE_PRIVATE)

    @Test
    fun startsAtZero() {
        val ledger = AiBudgetLedger(prefs())
        assertEquals(0, ledger.used())
        assertEquals(0, ledger.calls())
    }

    @Test
    fun addAccumulatesTokensAndCalls() {
        val ledger = AiBudgetLedger(prefs())
        ledger.add(120)
        ledger.add(80)
        assertEquals(200, ledger.used())
        assertEquals(2, ledger.calls())
    }

    @Test
    fun remainingNeverNegative() {
        val ledger = AiBudgetLedger(prefs())
        ledger.add(500)
        assertEquals(0, ledger.remaining(AiBudget(dailyTokens = 100, perCallTokens = 100)))
        assertEquals(100, ledger.remaining(AiBudget(dailyTokens = 600, perCallTokens = 100)))
    }

    @Test
    fun rollsOverOnNextLocalDay() {
        var now = 1_700_000_000_000L
        val prefs = prefs()
        val ledger = AiBudgetLedger(prefs, now = { now })
        ledger.add(300)
        assertEquals(300, ledger.used())

        now += 24L * 60 * 60 * 1000
        assertEquals(0, ledger.used())
        assertEquals(0, ledger.calls())
    }

    @Test
    fun negativeTokensAreIgnoredButCallStillCounts() {
        val ledger = AiBudgetLedger(prefs())
        ledger.add(-50)
        assertEquals(0, ledger.used())
        assertEquals(1, ledger.calls())
    }
}
