package dev.ninfenz.mobile.ui.screens

import androidx.compose.ui.test.assertHeightIsAtLeast
import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onAllNodesWithText
import androidx.compose.ui.test.onFirst
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performScrollTo
import androidx.compose.ui.test.performTextInput
import androidx.compose.ui.unit.dp
import dev.ninfenz.mobile.core.CoreBridge
import dev.ninfenz.mobile.core.CoreResponse
import dev.ninfenz.mobile.data.ExportCenter
import dev.ninfenz.mobile.data.ExportHistoryStore
import dev.ninfenz.mobile.data.JobStore
import dev.ninfenz.mobile.ui.theme.NfTheme
import java.io.File
import java.nio.file.Files
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config

private class ExportUiBridge : CoreBridge {
    override val backendName = "fake"
    override fun abiVersion() = "nf-app-core/1"
    var calls = 0

    override suspend fun call(op: String, payload: JsonObject): CoreResponse {
        if (op != "export-preset") return CoreResponse.failure("NF-E-003", "unexpected $op", "fix")
        calls++
        val outDir = File(payload["out_dir"]!!.jsonPrimitive.content)
        outDir.mkdirs()
        File(outDir, "result.md").writeText("# 导出结果\n")
        return CoreResponse.ok(buildJsonObject {
            put("schema", "nf-export-preset/1")
            put("preset", payload["preset"]!!.jsonPrimitive.content)
            put("files", JsonArray(listOf(
                buildJsonObject {
                    put("format", "md")
                    put("status", "ok")
                    put("files", JsonArray(listOf(JsonPrimitive("result.md"))))
                },
                buildJsonObject {
                    put("format", "docx")
                    put("status", "failed")
                    put("message", "字体缺失")
                }
            )))
            put("platform", JsonArray(listOf(JsonPrimitive("pdf"))))
            put("manifest", File(outDir, "preset.manifest.json").absolutePath)
        })
    }
}

@RunWith(RobolectricTestRunner::class)
@Config(sdk = [34], qualifiers = "zh-rCN-w360dp-h640dp-xhdpi")
class ExportCenterScreenTest {
    @get:Rule
    val compose = createComposeRule()

    private fun fixture(): Pair<File, ExportUiBridge> {
        val dir = Files.createTempDirectory("nf-export-ui").toFile()
        val draftDir = File(dir, "drafts/d_mine")
        draftDir.mkdirs()
        File(draftDir, "draft.json").writeText(
            """{"schema":"nf-draft/1","id":"d_mine","title":"导出草稿","lang":"zh","blocks":[{"id":"b_01","type":"paragraph","text":"正文"}],"digest":"0"}""",
            Charsets.UTF_8
        )
        return dir to ExportUiBridge()
    }

    @Test
    fun pickDraftExportAndRerun() {
        val (dir, bridge) = fixture()
        val center = ExportCenter(dir, bridge, now = { 42L })
        val drafts = center.drafts()
        compose.setContent {
            NfTheme {
                ExportCenterScreen(
                    filesDir = dir,
                    onBack = {},
                    center = center,
                    draftsOverride = drafts
                )
            }
        }
        compose.onNodeWithText("选择草稿").performClick()
        compose.waitForIdle()
        compose.onNodeWithText("导出草稿 · 1").performClick()
        compose.onNodeWithText("导出").assertHeightIsAtLeast(48.dp).performClick()
        compose.waitUntil(20_000) {
            compose.onAllNodesWithText("成功 1 · 失败 1").fetchSemanticsNodes().isNotEmpty()
        }
        compose.onNodeWithText("md · ok · result.md").assertIsDisplayed()
        compose.onNodeWithText("docx · failed · 字体缺失").assertIsDisplayed()
        compose.onNodeWithText("端上导出器负责：pdf").assertIsDisplayed()
        compose.onNodeWithText("md · result.md").assertExists()
        compose.onAllNodesWithText("重导").onFirst().performScrollTo().performClick()
        compose.waitUntil(20_000) { bridge.calls == 2 }
        assertEquals(2, bridge.calls)
    }

    @Test
    fun packageFieldsWriteSidecarOnExport() {
        val (dir, bridge) = fixture()
        val center = ExportCenter(dir, bridge, now = { 42L })
        val drafts = center.drafts()
        compose.setContent {
            NfTheme {
                ExportCenterScreen(
                    filesDir = dir,
                    onBack = {},
                    center = center,
                    draftsOverride = drafts
                )
            }
        }
        compose.onNodeWithTag("export_package_toggle").performScrollTo().performClick()
        compose.onNodeWithTag("export_package_name").performScrollTo()
            .performTextInput("交付包名")
        compose.onNodeWithText("选择草稿").performClick()
        compose.waitForIdle()
        compose.onNodeWithText("导出草稿 · 1").performClick()
        compose.onNodeWithText("导出").performScrollTo().performClick()
        compose.waitUntil(20_000) {
            java.io.File(dir, "exports").walk().any { it.isFile && it.name == "package.json" }
        }
        val sidecar = java.io.File(dir, "exports").walk()
            .first { it.isFile && it.name == "package.json" }
        assertTrue(sidecar.readText().contains("交付包名"))
    }

    @Test
    fun recentScopeHintHiddenWithoutJobRecords() {
        val (dir, bridge) = fixture()
        val center = ExportCenter(dir, bridge, now = { 42L })
        compose.setContent {
            NfTheme {
                ExportCenterScreen(
                    filesDir = dir,
                    onBack = {},
                    center = center,
                    draftsOverride = emptyList(),
                    recentExports = emptyList()
                )
            }
        }
        compose.onNodeWithTag("export_recent_scope_hint").assertDoesNotExist()
    }

    @Test
    fun showsRecentExportsWithStateAndError() {
        val (dir, bridge) = fixture()
        val center = ExportCenter(dir, bridge, now = { 42L })
        val jobs = listOf(
            JobStore.Job(
                "j_export_d_1700000002000", "failed", 0, "export",
                buildJsonObject {
                    put("id", "j_export_d_1700000002000")
                    put("state", "failed")
                    put("error", buildJsonObject {
                        put("code", "NF-JOB-001")
                        put("message", "导出未产出文件")
                    })
                }
            ),
            JobStore.Job(
                "j_export_d_1700000001000", "done", 100, "export",
                buildJsonObject { put("id", "j_export_d_1700000001000"); put("state", "done") }
            ),
            JobStore.Job(
                "j_series_1700000003000", "done", 100, "series_item",
                buildJsonObject { put("id", "j_series_1700000003000"); put("state", "done") }
            )
        )
        compose.setContent {
            NfTheme {
                ExportCenterScreen(
                    filesDir = dir,
                    onBack = {},
                    center = center,
                    draftsOverride = emptyList(),
                    recentExports = jobs
                )
            }
        }
        compose.onNodeWithText("导出记录").performScrollTo().assertIsDisplayed()
        compose.onNodeWithText("最近导出成功 1 / 共 2（50%）").performScrollTo().assertIsDisplayed()
        compose.onNodeWithTag("export_recent_scope_hint").performScrollTo().assertIsDisplayed()
        compose.onNodeWithText("失败").performScrollTo().assertIsDisplayed()
        compose.onNodeWithText("导出未产出文件").performScrollTo().assertIsDisplayed()
        compose.onNodeWithText("已完成").performScrollTo().assertIsDisplayed()
        compose.onNodeWithTag("recent_export_j_export_d_1700000002000").performScrollTo().assertIsDisplayed()
        compose.onNodeWithTag("recent_export_j_series_1700000003000").assertDoesNotExist()
    }

    @Test
    fun legacyFileRecordIsLabelledAsFileRecord() {
        val (dir, bridge) = fixture()
        val center = ExportCenter(dir, bridge, now = { 42L })
        val out = File(dir, "exports/legacy.md")
        out.parentFile?.mkdirs()
        out.writeText("# old", Charsets.UTF_8)
        ExportHistoryStore(dir).record(format = "md", file = out, sha256 = "x", ok = true)

        compose.setContent {
            NfTheme {
                ExportCenterScreen(
                    filesDir = dir,
                    onBack = {},
                    center = center,
                    draftsOverride = emptyList()
                )
            }
        }
        compose.onNodeWithText("导出记录").performScrollTo().assertIsDisplayed()
        compose.onNodeWithText("文件记录").performScrollTo().assertIsDisplayed()
        compose.onNodeWithText("md · legacy.md").performScrollTo().assertIsDisplayed()
    }
}