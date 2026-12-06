package dev.ninfenz.mobile.ui

import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performScrollTo
import androidx.compose.ui.test.performTextInput
import dev.ninfenz.mobile.model.Project
import dev.ninfenz.mobile.model.ProjectEntry
import dev.ninfenz.mobile.model.ProjectRefs
import dev.ninfenz.mobile.model.ProjectReview
import dev.ninfenz.mobile.model.ProjectStatus
import dev.ninfenz.mobile.ui.screens.LibraryHomeScreen
import dev.ninfenz.mobile.ui.theme.NfTheme
import java.io.File
import org.junit.Assert.assertEquals
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config

/** C1 目标式首页：三个大按钮（写/素材/继续）+ 模板入口。 */
@RunWith(RobolectricTestRunner::class)
@Config(sdk = [34], qualifiers = "zh-rCN-w360dp-h640dp-xhdpi")
class LibraryHomeStartTest {
    @get:Rule
    val compose = createComposeRule()

    private fun project() = Project(
        id = "p1",
        title = "演示项目",
        refs = ProjectRefs("pack", "1.0.0", "tree", "proto", "digest", "graph", "spec", null),
        status = ProjectStatus.AUTHORING,
        review = ProjectReview("pending", null, null, null),
        historyCount = 0
    )

    @Test
    fun threePrimaryActionsAndTemplateEntry() {
        var write = 0
        var source = 0
        var recent = 0
        var templates = 0
        compose.setContent {
            NfTheme {
                LibraryHomeScreen(
                    packs = emptyList(),
                    projects = listOf(ProjectEntry(project(), File("p1.nfproject.json"))),
                    errors = emptyList(),
                    seedState = null,
                    seeding = false,
                    onSeed = {},
                    onImport = { source++ },
                    onQuickDraft = { write++ },
                    onOpenRecent = { recent++ },
                    onTemplates = { templates++ },
                    onOpenPack = {},
                    onOpenProject = {},
                    onSearch = {},
                    onPackCenter = {},
                    onSettings = {}
                )
            }
        }
        compose.onNodeWithTag("home_start_write").performScrollTo().performClick()
        compose.onNodeWithTag("home_start_source").performScrollTo().performClick()
        compose.onNodeWithTag("home_start_continue").performScrollTo().performClick()
        compose.onNodeWithTag("home_start_templates").performScrollTo().performClick()
        // C1 V1：离线提示常驻（无网络权限，本地处理）。
        compose.onNodeWithTag("home_offline_note").assertExists()
        // 无最近项目时「继续上次」回落到写（Quick），因此 write 计 2。
        assertEquals(2, write)
        assertEquals(1, source)
        assertEquals(0, recent)
        assertEquals(1, templates)
    }

    @Test
    fun oneLineIntentRoutesToCallback() {
        var got = ""
        compose.setContent {
            NfTheme {
                LibraryHomeScreen(
                    packs = emptyList(),
                    projects = listOf(ProjectEntry(project(), File("p1.nfproject.json"))),
                    errors = emptyList(),
                    seedState = null,
                    seeding = false,
                    onSeed = {},
                    onImport = {},
                    onQuickDraft = {},
                    onOpenPack = {},
                    onOpenProject = {},
                    onSearch = {},
                    onPackCenter = {},
                    onSettings = {},
                    onIntent = { got = it }
                )
            }
        }
        compose.onNodeWithTag("home_intent_input").performScrollTo().performTextInput("搜索灯")
        compose.onNodeWithTag("home_intent_run").performScrollTo().performClick()
        assertEquals("搜索灯", got)
    }
}
