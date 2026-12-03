package dev.ninfenz.mobile.data

import android.content.Context
import androidx.test.core.app.ApplicationProvider
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config

@RunWith(RobolectricTestRunner::class)
@Config(sdk = [34])
class SearchIndexStoreTest {
    @Test
    fun rebuildsAndSearchesWithFtsOrFallback() {
        val context = ApplicationProvider.getApplicationContext<Context>()
        val store = SearchIndexStore(context, "search-test-" + System.nanoTime() + ".db")
        store.rebuild(
            listOf(
                SearchHit(SearchKind.PROJECT, "Alpha", "demo", projectId = "p1", body = "needle target"),
                SearchHit(SearchKind.SECTION, "Beta", "demo", projectId = "p1", body = "other")
            )
        )
        val results = store.search("needle")
        assertTrue(results.any { it.title == "Alpha" })
        store.close()
    }

    @Test
    fun draftIdRoundTripsAndTenThousandHitsAnswerQuickly() {
        val context = ApplicationProvider.getApplicationContext<Context>()
        val store = SearchIndexStore(context, "search-d2-" + System.nanoTime() + ".db")
        val hits = (0 until 10_000).map { i ->
            SearchHit(
                kind = SearchKind.DRAFT,
                title = "稿$i",
                detail = "d_$i · 3 块",
                body = "第 $i 章 暴雨落在城里的屋檐上",
                draftId = "d_$i"
            )
        }
        store.rebuild(hits)
        val start = System.nanoTime()
        val results = store.search("暴雨")
        val elapsedMs = (System.nanoTime() - start) / 1_000_000
        assertTrue(results.isNotEmpty())
        assertTrue(results.all { it.draftId != null })
        assertTrue(results.first().draftId!!.startsWith("d_"))
        assertTrue("10k 命中查询耗时 ${elapsedMs}ms", elapsedMs < 3000)
        store.close()
    }
}
