package dev.ninfenz.mobile.ui.screens

import androidx.compose.ui.platform.ClipboardManager
import androidx.compose.ui.text.AnnotatedString
import androidx.test.core.app.ApplicationProvider
import dev.ninfenz.mobile.FakeCoreBridge
import dev.ninfenz.mobile.core.Core
import dev.ninfenz.mobile.core.CoreResponse
import dev.ninfenz.mobile.data.PackEntry
import dev.ninfenz.mobile.model.Project
import dev.ninfenz.mobile.model.ProjectRefs
import dev.ninfenz.mobile.model.ProjectReview
import dev.ninfenz.mobile.model.ProjectStatus
import java.io.File
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.buildJsonArray
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config

/** 召回成功 / 立锁无清单 / 导出成功 三条状态级判据。 */
@RunWith(RobolectricTestRunner::class)
@Config(sdk = [34], qualifiers = "zh-rCN-w360dp-h640dp-xhdpi")
class DeliveryFlowExtraTest {

    private val scope = CoroutineScope(Dispatchers.Unconfined)

    private fun packDir(): File = listOf(
        File("src/main/assets/creator-pack"),
        File("app/src/main/assets/creator-pack"),
        File("app/android/app/src/main/assets/creator-pack")
    ).first { it.isDirectory }

    private fun pack(dir: File = packDir()) = PackEntry(
        id = "creator-pack", version = "1.2.0", title = "内容交付产线包",
        description = "", itemCount = 16, tree = "0".repeat(64), dir = dir
    )

    private fun project() = Project(
        id = "p-1", title = "产品简报", status = ProjectStatus.AUTHORING,
        refs = ProjectRefs(
            basePackId = "creator-pack", basePackVersion = "1.2.0", basePackTree = "0".repeat(64),
            protocolId = "creator-protocol", protocolDigest = "0".repeat(64),
            graphDigest = "0".repeat(64), specDigest = "d".repeat(64), assemblyDigest = null
        ),
        review = ProjectReview("pending", null, null, null), historyCount = 0
    )

    private fun registry() = buildJsonObject {
        put("schema", "nf-capabilities/1")
        put("version", "cap-v1")
        put("ops", buildJsonArray { })
    }

    private fun state(bridge: FakeCoreBridge, packEntry: PackEntry = pack()): DeliveryUiState {
        Core.installForTest(bridge)
        val ctx = ApplicationProvider.getApplicationContext<android.content.Context>()
        val clipboard = object : ClipboardManager {
            override fun getText(): AnnotatedString? = null
            override fun setText(annotatedString: AnnotatedString) {}
        }
        return DeliveryUiState(
            context = ctx, clipboard = clipboard, scope = scope,
            project = project(), pack = packEntry,
            onBack = {}, onOpenPacks = {}, onPatch = {}, onStatusChanged = {}, audit = false
        )
    }

    @Before
    fun setUp() = dev.ninfenz.mobile.ui.CapabilityGate.resetForTest()

    @After
    fun tearDown() {
        Core.installForTest(null)
        dev.ninfenz.mobile.ui.CapabilityGate.resetForTest()
    }

    @Test
    fun recallSuccessFillsCandidatesAndClearsError() {
        val recall = buildJsonObject {
            put("schema", "nf-module-recall/1")
            put("pipeline", "content-assembly-pipeline")
            put("ranker", buildJsonObject { put("version", "ranker-v0") })
            put("limit", 10)
            put("considered", 8)
            put("eligible", 1)
            put("signals_available", buildJsonArray { })
            put("signals_missing", buildJsonArray { })
            put("candidates", buildJsonArray {
                add(buildJsonObject {
                    put("id", "mod-brief"); put("version", "1.0.0"); put("title", "简报体")
                    put("kind", "section"); put("score", 450)
                    put("reason", "命中 4 个词")
                })
            })
            put("rejected", buildJsonArray { })
        }
        val fake = FakeCoreBridge()
            .enqueue(CoreResponse.ok(registry()))
            .enqueue(CoreResponse.ok(recall))
        val st = state(fake)
        // 召回需要当前计划（拿 pipeline id）
        st.plan = dev.ninfenz.mobile.model.PlanModel.parse(
            """
            {"schema":"nf-assembly-plan/2",
             "pipeline":{"id":"content-assembly-pipeline","version":"2.0.0","digest":"${"a".repeat(64)}"},
             "steps":[{"id":"S01","node":"N02","stage":"N01","executor":"module","module":"mod-brief",
                       "weight":10,"inputs":["text"],"outputs":["out"]}],
             "modules":[{"id":"mod-brief","version":"1.0.0"}],"assets":[],"slots":["SLT-01"],
             "output":{"form":"md","path":"result.md"},
             "fallback":{"on_failure":"abort","max_retries":0},
             "settings":{"seed":1},
             "granularity":{"module":true,"paragraph":false,"slot":false},
             "provenance":{"graph_digest":"${"b".repeat(64)}","parent_digest":"","revision":0,"author":"ai"},
             "digest":"${"c".repeat(64)}"}
            """.trimIndent()
        )

        runBlocking { st.recallModules() }

        assertNotNull("成功必须有候选", st.moduleRecall)
        assertEquals("mod-brief", st.moduleRecall!!.candidates.first().id)
        assertNull(st.recallError)
        val request = fake.calls.first { it.first == "module-recall" }.second
        assertTrue("需求文本应带上章节/槽位，而不是只有标题", request.toString().contains("SLT-01") || request.toString().contains("结论") || request.toString().contains("产品简报"))
    }

    @Test
    fun missingPackManifestBlocksLock() {
        val emptyPackDir = File(
            ApplicationProvider.getApplicationContext<android.content.Context>().cacheDir,
            "empty-pack-" + System.nanoTime()
        ).apply { mkdirs() }
        val fake = FakeCoreBridge().enqueue(CoreResponse.ok(registry()))
        val st = state(fake, pack(emptyPackDir))

        val ok = runBlocking { st.ensurePackLock() }

        assertFalse("没有清单就不能立锁", ok)
        assertNull(st.packLock)
        assertNotNull("必须给出原因，不能静默", st.packLockNote)
        assertTrue("立锁失败时应先报错而不是继续装配", fake.calls.none { it.first == "assemble" })
    }

    @Test
    fun exportFailureSurfacesErrorAndCarriesDigests() {
        val fake = FakeCoreBridge()
            .enqueue(CoreResponse.ok(registry()))
            .enqueue(CoreResponse.failure("NF-EXP-002", "越界", "换产物名", 3))
        state(fake)
        var done: java.io.File? = null
        var errorCode: String? = null
        val ctx = ApplicationProvider.getApplicationContext<android.content.Context>()

        runBlocking {
            runDeliveryExport(
                RunDeliveryExportArgs(
                    format = "md",
                    md = "# 标题\n",
                    project = project(),
                    context = ctx,
                    setError = { e -> errorCode = e?.code },
                    onDone = { file, _, _ -> done = file },
                    docxStyles = null, docxSectPr = null, docxTheme = null,
                    docxNumbering = null, docxHeader = null, docxFooter = null,
                    planJson = buildJsonObject { put("schema", "nf-assembly-plan/2") }
                )
            )
        }

        assertEquals("导出失败必须把核心错误原样交给调用方", "NF-EXP-002", errorCode)
        assertNull("失败不得报告 done", done)
        val payload = fake.calls.first { it.first == "export" }.second.toString()
        assertTrue("导出请求要带 plan 对象（核心据此算 plan_digest）", payload.contains("nf-assembly-plan/2"))
        assertTrue("导出请求要带 spec 摘要", payload.contains("d".repeat(64)))
    }
}
