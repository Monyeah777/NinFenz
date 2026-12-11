package dev.ninfenz.mobile.ui

import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onAllNodesWithText
import androidx.compose.ui.test.onFirst
import androidx.compose.ui.test.onNodeWithContentDescription
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performScrollTo
import androidx.test.core.app.ApplicationProvider
import dev.ninfenz.mobile.data.FeatureGate
import dev.ninfenz.mobile.model.Project
import dev.ninfenz.mobile.model.ProjectRefs
import dev.ninfenz.mobile.model.ProjectReview
import dev.ninfenz.mobile.model.ProjectStatus
import dev.ninfenz.mobile.ui.screens.ProjectDetailDeleteDialog
import dev.ninfenz.mobile.ui.screens.ProjectDetailScreen
import dev.ninfenz.mobile.ui.screens.ProjectDetailState
import dev.ninfenz.mobile.ui.theme.NfTheme
import org.junit.After
import org.junit.Rule
import org.junit.Assert.assertEquals
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config

@RunWith(RobolectricTestRunner::class)
@Config(sdk = [34], qualifiers = "zh-rCN-w360dp-h640dp-xhdpi")
class ProjectDetailMountTest {
    @get:Rule
    val compose = createComposeRule()

    @After
    fun resetTier() {
        FeatureGate.resetForTest()
    }

    @Test
    fun projectDetailMounts() {
        val project = Project(
            id = "p1",
            title = "演示项目",
            refs = ProjectRefs("pack", "1.0.0", "tree", "proto", "digest", "graph", "spec", null),
            status = ProjectStatus.EXPORTED,
            review = ProjectReview("pending", null, null, null),
            historyCount = 0
        )
        compose.setContent {
            NfTheme {
                ProjectDetailScreen(project = project, onBack = {}, onAuthor = {}, onAssembly = {})
            }
        }
        compose.onNodeWithText("演示项目").assertExists()
    }

    @Test
    fun projectDetailOffersOverflowActions() {
        val project = Project(
            id = "p1",
            title = "演示项目",
            refs = ProjectRefs("pack", "1.0.0", "tree", "proto", "digest", "graph", "spec", null),
            status = ProjectStatus.EXPORTED,
            review = ProjectReview("pending", null, null, null),
            historyCount = 0
        )
        compose.setContent {
            NfTheme {
                ProjectDetailScreen(project = project, onBack = {}, onAuthor = {}, onAssembly = {})
            }
        }
        compose.onNodeWithContentDescription("更多").performClick()
        compose.onNodeWithText("复制项目").assertExists()
        compose.onNodeWithText("项目工作流").assertExists()
    }


    @Test
    fun deleteDialogOffersLinkedDraftChoice() {
        val context = ApplicationProvider.getApplicationContext<android.content.Context>()
        val clipboard = object : androidx.compose.ui.platform.ClipboardManager {
            override fun getText(): androidx.compose.ui.text.AnnotatedString? = null
            override fun setText(annotatedString: androidx.compose.ui.text.AnnotatedString) {}
        }
        val state = ProjectDetailState(
            project = probeProject(), context = context, clipboard = clipboard,
            diffScope = kotlinx.coroutines.CoroutineScope(kotlinx.coroutines.Dispatchers.Unconfined),
            packs = emptyList(), compareCandidates = emptyList(), projects = emptyList(),
            onBack = {}, onAuthor = {}, onAssembly = {}, onDuplicate = {}, onChangePack = {},
            onArchive = {}, onRename = { _ -> }, onReview = { _, _, _ -> }, onReviewBlocks = {},
            onFavoriteChanged = {}, onShare = {}, onShareFull = {}, onSaveAsTemplate = {},
            onExportTemplatePackage = {}, onDelete = {}, onFlow = {},
            historyExpandedState = androidx.compose.runtime.mutableStateOf(false),
            reviewerState = androidx.compose.runtime.mutableStateOf(""),
            reviewNoteState = androidx.compose.runtime.mutableStateOf("")
        )
        var deleteDraft: Boolean? = null
        state.onDeleteProject = { deleteDraft = it }
        state.linkedDraft = dev.ninfenz.mobile.data.LinkedDraft("d_01", 1, "a".repeat(64))
        state.showDelete = true
        compose.setContent { NfTheme { ProjectDetailDeleteDialog(state) } }

        compose.onNodeWithText("同时删除关联草稿（1 块）").assertExists()
        compose.onNodeWithText("永久删除").performClick()
        assertEquals(true, deleteDraft)
    }

    @Test
    fun dailyHidesReviewSurfaces() {
        FeatureGate.setTierForDebug(FeatureGate.Tier.FREE)
        compose.setContent { NfTheme { ProjectDetailScreen(probeProject(), {}, {}, {}) } }
        compose.onNodeWithContentDescription("更多").performClick()
        compose.onNodeWithText("评审").assertDoesNotExist()
        compose.onNodeWithText("逐块评审").assertDoesNotExist()
    }

    @Test
    fun proShowsReviewSurfaces() {
        FeatureGate.setTierForDebug(FeatureGate.Tier.PRO)
        compose.setContent { NfTheme { ProjectDetailScreen(probeProject(), {}, {}, {}) } }
        compose.onNodeWithContentDescription("更多").performClick()
        compose.onAllNodesWithText("评审").onFirst().assertExists()
        compose.onNodeWithText("逐块评审").assertExists()
    }

    private fun probeProject() = Project(
        id = "p1",
        title = "演示项目",
        refs = ProjectRefs("pack", "1.0.0", "tree", "proto", "digest", "graph", "spec", null),
        status = ProjectStatus.EXPORTED,
        review = ProjectReview("approved", "a", "ok", "d"),
        historyCount = 3
    )
}
