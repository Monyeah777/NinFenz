package dev.ninfenz.mobile.ui

import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.assertIsNotEnabled
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performScrollTo
import dev.ninfenz.mobile.data.JobStore
import dev.ninfenz.mobile.data.SeriesStore
import dev.ninfenz.mobile.ui.screens.SeriesPane
import dev.ninfenz.mobile.ui.theme.NfTheme
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config

/** B9 续跑与产物：完成数驱动「续跑/已全部完成」，产物多件逐条展示。 */
@RunWith(RobolectricTestRunner::class)
@Config(sdk = [34], qualifiers = "zh-rCN-w360dp-h640dp-xhdpi")
class SeriesPaneResumeTest {

    @get:Rule
    val compose = createComposeRule()

    private fun series() = SeriesStore.Series(
        id = "s_01",
        title = "系列",
        jobs = 2,
        json = buildJsonObject {
            put("id", "s_01")
            put("title", "系列")
            put("jobs", JsonArray(listOf(JsonPrimitive("j_1"), JsonPrimitive("j_2"))))
        }
    )

    private fun job(id: String, state: String) = JobStore.Job(
        id = id,
        state = state,
        progress = if (state == "done") 100 else 0,
        kind = "series_item",
        json = buildJsonObject {
            put("id", id)
            put("state", state)
            if (state == "done") {
                put(
                    "artifacts",
                    JsonArray(listOf(
                        buildJsonObject { put("kind", "md"); put("path", "/out/a.md") },
                        buildJsonObject { put("kind", "docx"); put("path", "/out/b.docx") }
                    ))
                )
            }
        }
    )

    private fun render(jobs: List<JobStore.Job>, series: List<SeriesStore.Series> = listOf(series())) {
        compose.setContent {
            NfTheme {
                SeriesPane(
                    series = series,
                    busy = false,
                    notice = null,
                    error = null,
                    onRun = {},
                    jobs = jobs
                )
            }
        }
    }

    @Test
    fun partialDoneShowsResumeWithCounts() {
        render(listOf(job("j_1", "done"), job("j_2", "queued")))
        compose.onNodeWithText("续跑（已完成 1/2）").performScrollTo().assertIsDisplayed()
        compose.onNodeWithTag("job_artifact_j_1_0").performScrollTo().assertIsDisplayed()
        compose.onNodeWithTag("job_artifact_j_1_1").performScrollTo().assertIsDisplayed()
    }

    @Test
    fun allDoneDisablesRun() {
        render(listOf(job("j_1", "done"), job("j_2", "done")))
        compose.onNodeWithText("已全部完成").performScrollTo().assertIsDisplayed()
        compose.onNodeWithTag("series_run_s_01").performScrollTo().assertIsNotEnabled()
    }

    @Test
    fun freshSeriesShowsRun() {
        render(listOf(job("j_1", "queued"), job("j_2", "queued")))
        compose.onNodeWithText("跑一遍").performScrollTo().assertIsDisplayed()
    }
}
