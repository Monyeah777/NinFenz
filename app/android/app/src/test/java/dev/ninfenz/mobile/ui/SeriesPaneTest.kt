package dev.ninfenz.mobile.ui

import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.assertIsEnabled
import androidx.compose.ui.test.assertIsNotEnabled
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithContentDescription
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performScrollTo
import androidx.compose.ui.test.performTextInput
import dev.ninfenz.mobile.data.JobStore
import dev.ninfenz.mobile.data.SeriesStore
import dev.ninfenz.mobile.ui.screens.SeriesPane
import dev.ninfenz.mobile.ui.theme.NfTheme
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import org.junit.Assert.assertEquals
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config

@RunWith(RobolectricTestRunner::class)
@Config(sdk = [34], qualifiers = "zh-rCN-w360dp-h640dp-xhdpi")
class SeriesPaneTest {
    @get:Rule
    val compose = createComposeRule()

    private fun series() = SeriesStore.Series(
        id = "s1",
        title = "系列一",
        jobs = 3,
        json = kotlinx.serialization.json.buildJsonObject { }
    )

    @Test
    fun busyShowsProgressAndPause() {
        var paused = 0
        compose.setContent {
            NfTheme {
                SeriesPane(
                    series = listOf(series()),
                    busy = true,
                    notice = null,
                    error = null,
                    onRun = {},
                    progressText = "进行中：1/3",
                    onPause = { paused++ }
                )
            }
        }
        compose.onNodeWithText("进行中：1/3").assertIsDisplayed()
        compose.onNodeWithText("暂停（跑完当前份）").performClick()
        assertEquals(1, paused)
    }

    @Test
    fun showsJobStatesAndErrors() {
        val jobs = listOf(
            JobStore.Job(
                "j_01", "done", 100, "series_item",
                buildJsonObject { put("id", "j_01"); put("state", "done"); put("progress", 100) }
            ),
            JobStore.Job(
                "j_02", "failed", 40, "series_item",
                buildJsonObject {
                    put("id", "j_02"); put("state", "failed"); put("progress", 40)
                    put("error", buildJsonObject { put("code", "NF-JOB-001"); put("message", "第三份失败") })
                }
            )
        )
        compose.setContent {
            NfTheme {
                SeriesPane(
                    series = emptyList(),
                    busy = false,
                    notice = null,
                    error = null,
                    onRun = {},
                    jobs = jobs
                )
            }
        }
        compose.onNodeWithTag("job_j_01").performScrollTo().assertIsDisplayed()
        compose.onNodeWithText("j_01 · 已完成 · 100%").performScrollTo().assertIsDisplayed()
        compose.onNodeWithTag("job_progress_j_01").performScrollTo().assertIsDisplayed()
        compose.onNodeWithContentDescription("任务进度 100%").performScrollTo().assertIsDisplayed()
        compose.onNodeWithText("错误：第三份失败").performScrollTo().assertIsDisplayed()
    }

    @Test
    fun tooManyJobsAreTruncatedWithCount() {
        val jobs = (1..55).map { i ->
            JobStore.Job(
                "j_%02d".format(i), "queued", 0, "series_item",
                buildJsonObject { put("id", "j_%02d".format(i)); put("state", "queued"); put("progress", 0) }
            )
        }
        compose.setContent {
            NfTheme {
                SeriesPane(
                    series = emptyList(),
                    busy = false,
                    notice = null,
                    error = null,
                    onRun = {},
                    jobs = jobs
                )
            }
        }
        compose.onNodeWithText("另有 5 条较早任务未显示").performScrollTo().assertIsDisplayed()
        compose.onNodeWithTag("job_j_01").assertDoesNotExist()
        compose.onNodeWithTag("job_j_55").assertExists()
        compose.onNodeWithTag("jobs_toggle_all").performScrollTo().performClick()
        compose.waitForIdle()
        compose.onNodeWithTag("job_j_01").assertExists()
        compose.onNodeWithText("已展开全部任务").performScrollTo().assertIsDisplayed()
        compose.onNodeWithTag("jobs_toggle_all").performScrollTo().performClick()
        compose.waitForIdle()
        compose.onNodeWithTag("job_j_01").assertDoesNotExist()
        compose.onNodeWithText("另有 5 条较早任务未显示").performScrollTo().assertIsDisplayed()
    }

    @Test
    fun fiftyJobsIsTheLimitBoundary() {
        fun jobs(n: Int) = (1..n).map { i ->
            JobStore.Job(
                "j_%03d".format(i), "queued", 0, "series_item",
                buildJsonObject { put("id", "j_%03d".format(i)); put("state", "queued"); put("progress", 0) }
            )
        }
        compose.setContent {
            NfTheme {
                SeriesPane(
                    series = emptyList(),
                    busy = false,
                    notice = null,
                    error = null,
                    onRun = {},
                    jobs = jobs(51)
                )
            }
        }
        compose.onNodeWithText("另有 1 条较早任务未显示").performScrollTo().assertIsDisplayed()
        compose.onNodeWithTag("jobs_toggle_all").assertExists()
    }

    @Test
    fun emptyJobsShowHint() {
        val empty = SeriesStore.Series(
            id = "s0", title = "空系列", jobs = 0,
            json = kotlinx.serialization.json.buildJsonObject { }
        )
        compose.setContent {
            NfTheme {
                SeriesPane(
                    series = listOf(empty),
                    busy = false,
                    notice = null,
                    error = null,
                    onRun = {}
                )
            }
        }
        compose.onNodeWithText("还没有任务：先创建系列并跑一遍").performScrollTo().assertIsDisplayed()
    }

    @Test
    fun missingJobRecordsHintWhenSeriesHasJobs() {
        compose.setContent {
            NfTheme {
                SeriesPane(
                    series = listOf(series()),
                    busy = false,
                    notice = null,
                    error = null,
                    onRun = {}
                )
            }
        }
        compose.onNodeWithText("任务记录缺失：重跑一次系列会重新建任务").performScrollTo().assertIsDisplayed()
    }

    @Test
    fun jobsPresentSuppressesEmptyHints() {
        val job = JobStore.Job(
            "j_06", "queued", 0, "series_item",
            buildJsonObject { put("id", "j_06"); put("state", "queued"); put("progress", 0) }
        )
        compose.setContent {
            NfTheme {
                SeriesPane(
                    series = listOf(series()),
                    busy = false,
                    notice = null,
                    error = null,
                    onRun = {},
                    jobs = listOf(job)
                )
            }
        }
        compose.onNodeWithText("任务状态").performScrollTo().assertIsDisplayed()
        compose.onNodeWithText("任务记录缺失：重跑一次系列会重新建任务").assertDoesNotExist()
        compose.onNodeWithText("还没有任务：先创建系列并跑一遍").assertDoesNotExist()
        compose.onNodeWithTag("jobs_toggle_all").assertDoesNotExist()
        compose.onNodeWithText("另有 5 条较早任务未显示").assertDoesNotExist()
    }

    @Test
    fun unknownJobStateFallsBackToQueuedLabel() {
        val job = JobStore.Job(
            "j_05", "weird-new-state", 0, "series_item",
            buildJsonObject { put("id", "j_05"); put("state", "weird-new-state"); put("progress", 0) }
        )
        compose.setContent {
            NfTheme {
                SeriesPane(
                    series = emptyList(),
                    busy = false,
                    notice = null,
                    error = null,
                    onRun = {},
                    jobs = listOf(job)
                )
            }
        }
        compose.onNodeWithText("j_05 · 排队中 · 0%").performScrollTo().assertIsDisplayed()
    }

    @Test
    fun failedExportJobHasNoReset() {
        val job = JobStore.Job(
            "j_export_d_01_1700000000000", "failed", 0, "export",
            buildJsonObject {
                put("id", "j_export_d_01_1700000000000"); put("state", "failed")
                put("progress", 0); put("kind", "export")
            }
        )
        compose.setContent {
            NfTheme {
                SeriesPane(
                    series = emptyList(),
                    busy = false,
                    notice = null,
                    error = null,
                    onRun = {},
                    jobs = listOf(job)
                )
            }
        }
        compose.onNodeWithTag("job_j_export_d_01_1700000000000").performScrollTo().assertIsDisplayed()
        compose.onNodeWithTag("job_reset_j_export_d_01_1700000000000").assertDoesNotExist()
        // 同步导出没有中间进度，进度条对 export 任务没有信息量，不该渲染空条。
        compose.onNodeWithTag("job_progress_j_export_d_01_1700000000000").assertDoesNotExist()
    }

    @Test
    fun jobKindLabelsDistinguishExportAndSeries() {
        fun job(id: String, kind: String) = JobStore.Job(
            id, "queued", 0, kind,
            buildJsonObject { put("id", id); put("state", "queued"); put("progress", 0) }
        )
        compose.setContent {
            NfTheme {
                SeriesPane(
                    series = emptyList(),
                    busy = false,
                    notice = null,
                    error = null,
                    onRun = {},
                    jobs = listOf(job("j_export_1", "export"), job("j_02", "series_item"))
                )
            }
        }
        compose.onNodeWithText("导出").performScrollTo().assertIsDisplayed()
        compose.onNodeWithText("系列任务").performScrollTo().assertIsDisplayed()
    }

    @Test
    fun pausedJobCanBeReset() {
        val job = JobStore.Job(
            "j_07", "paused", 30, "series_item",
            buildJsonObject { put("id", "j_07"); put("state", "paused"); put("progress", 30) }
        )
        compose.setContent {
            NfTheme {
                SeriesPane(
                    series = emptyList(),
                    busy = false,
                    notice = null,
                    error = null,
                    onRun = {},
                    jobs = listOf(job)
                )
            }
        }
        compose.onNodeWithTag("job_reset_j_07").performScrollTo().assertIsEnabled()
    }

    @Test
    fun showsArtifactCountWhenJobHasArtifacts() {
        val job = JobStore.Job(
            "j_export_d_01_1", "done", 100, "export",
            buildJsonObject {
                put("id", "j_export_d_01_1"); put("state", "done"); put("progress", 100)
                put("artifacts", kotlinx.serialization.json.buildJsonArray {
                    add(buildJsonObject {
                        put("kind", "md")
                        put("path", "/tmp/exports/result.md")
                    })
                })
            }
        )
        compose.setContent {
            NfTheme {
                SeriesPane(
                    series = emptyList(),
                    busy = false,
                    notice = null,
                    error = null,
                    onRun = {},
                    jobs = listOf(job)
                )
            }
        }
        compose.onNodeWithTag("job_artifacts_j_export_d_01_1").performScrollTo().assertIsDisplayed()
        compose.onNodeWithText("产物 1 个（result.md）").assertExists()
    }

    @Test
    fun showsAttemptCountForRetriedJob() {
        val job = JobStore.Job(
            "j_04", "failed", 20, "series_item",
            buildJsonObject {
                put("id", "j_04"); put("state", "failed"); put("progress", 20); put("attempts", 2)
            }
        )
        compose.setContent {
            NfTheme {
                SeriesPane(
                    series = emptyList(),
                    busy = false,
                    notice = null,
                    error = null,
                    onRun = {},
                    jobs = listOf(job)
                )
            }
        }
        compose.onNodeWithText("已重试 2 次").performScrollTo().assertIsDisplayed()
    }

    @Test
    fun runningJobCanBeResetWhenIdleButNotWhileBusy() {
        val job = JobStore.Job(
            "j_03", "running", 10, "series_item",
            buildJsonObject { put("id", "j_03"); put("state", "running"); put("progress", 10) }
        )
        compose.setContent {
            NfTheme {
                SeriesPane(
                    series = emptyList(),
                    busy = true,
                    notice = null,
                    error = null,
                    onRun = {},
                    jobs = listOf(job),
                    onResetJob = {}
                )
            }
        }
        compose.onNodeWithTag("job_reset_j_03").performScrollTo().assertIsNotEnabled()
    }

    @Test
    fun failedJobOffersReset() {
        var reset: String? = null
        val job = JobStore.Job(
            "j_02", "failed", 40, "series_item",
            buildJsonObject {
                put("id", "j_02"); put("state", "failed"); put("progress", 40)
            }
        )
        compose.setContent {
            NfTheme {
                SeriesPane(
                    series = emptyList(),
                    busy = false,
                    notice = null,
                    error = null,
                    onRun = {},
                    jobs = listOf(job),
                    onResetJob = { reset = it }
                )
            }
        }
        compose.onNodeWithTag("job_reset_j_02").performScrollTo().performClick()
        assertEquals("j_02", reset)
    }

    @Test
    fun timelineShowsEventsAndReplay() {
        val job = JobStore.Job(
            "j_05", "failed", 40, "series_item",
            buildJsonObject { put("id", "j_05"); put("state", "failed"); put("progress", 40) }
        )
        val events = listOf(
            dev.ninfenz.mobile.data.JobEventLog.Event(1_000L, "running", "running", 0, null),
            dev.ninfenz.mobile.data.JobEventLog.Event(2_000L, "failed", "failed", 40, "第三份失败")
        )
        compose.setContent {
            NfTheme {
                SeriesPane(
                    series = emptyList(),
                    busy = false,
                    notice = null,
                    error = null,
                    onRun = {},
                    jobs = listOf(job),
                    onLoadTimeline = { events }
                )
            }
        }
        compose.onNodeWithTag("job_timeline_j_05").performScrollTo().performClick()
        compose.waitForIdle()
        compose.onNodeWithTag("job_timeline_title").assertIsDisplayed()
        compose.onNodeWithTag("job_replay").assertIsDisplayed()
        compose.onNodeWithText("回放：failed @ 40%").assertIsDisplayed()
        compose.onNodeWithTag("job_timeline_event_1", useUnmergedTree = true).assertExists()
    }

    @Test
    fun createSendsTitleAndLines() {
        var created: Pair<String, List<String>>? = null
        compose.setContent {
            NfTheme {
                SeriesPane(
                    series = emptyList(),
                    busy = false,
                    notice = null,
                    error = null,
                    onRun = {},
                    onCreate = { title, labels, _ -> created = title to labels }
                )
            }
        }
        compose.onNodeWithTag("series_create_title").performTextInput("系列A")
        compose.onNodeWithTag("series_create_inputs").performTextInput("一\n二")
        compose.onNodeWithText("创建系列").performClick()
        compose.waitForIdle()
        assertEquals("系列A" to listOf("一", "二"), created)
    }

    @Test
    fun recipeChipIsPassedToCreate() {
        var recipeId: String? = null
        compose.setContent {
            NfTheme {
                SeriesPane(
                    series = emptyList(),
                    busy = false,
                    notice = null,
                    error = null,
                    onRun = {},
                    recipes = listOf("r_1" to "长文配方", "r_2" to "报告配方"),
                    onCreate = { _, _, id -> recipeId = id }
                )
            }
        }
        compose.onNodeWithTag("series_create_title").performScrollTo().performTextInput("系列B")
        compose.onNodeWithTag("series_create_inputs").performScrollTo().performTextInput("一")
        compose.onNodeWithTag("series_recipe_r_2").performScrollTo().performClick()
        compose.onNodeWithText("创建系列").performScrollTo().performClick()
        compose.waitForIdle()
        assertEquals("r_2", recipeId)
    }

    @Test
    fun idleHidesPauseAndEnablesRun() {
        var ran = 0
        compose.setContent {
            NfTheme {
                SeriesPane(
                    series = listOf(series()),
                    busy = false,
                    notice = null,
                    error = null,
                    onRun = { ran++ },
                    progressText = null
                )
            }
        }
        compose.onNodeWithText("暂停（跑完当前份）").assertDoesNotExist()
        compose.onNodeWithText("跑一遍").assertIsDisplayed().performClick()
        assertEquals(1, ran)
    }
}
