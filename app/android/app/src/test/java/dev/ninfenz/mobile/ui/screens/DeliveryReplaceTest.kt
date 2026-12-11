package dev.ninfenz.mobile.ui.screens

import androidx.compose.ui.platform.ClipboardManager
import androidx.compose.ui.text.AnnotatedString
import androidx.test.core.app.ApplicationProvider
import dev.ninfenz.mobile.FakeCoreBridge
import dev.ninfenz.mobile.core.Core
import dev.ninfenz.mobile.core.CoreResponse
import dev.ninfenz.mobile.core.J
import dev.ninfenz.mobile.data.AuthorArtifactsLoader
import dev.ninfenz.mobile.data.PackEntry
import dev.ninfenz.mobile.model.ModuleCandidate
import dev.ninfenz.mobile.model.PlanModel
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
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config

/**
 * 替换与立锁的状态级判据：这两条都是「出问题会静默」的路径。
 *
 * - 替换成功必须把合并后的计划写回、清掉待裁决；
 * - 冲突必须只挂 `pendingReplace`、**不动计划**（不能半途改一半）；
 * - 立锁失败必须**不调用 assemble**（不带锁装配等于把版本钉死作废）。
 */
@RunWith(RobolectricTestRunner::class)
@Config(sdk = [34], qualifiers = "zh-rCN-w360dp-h640dp-xhdpi")
class DeliveryReplaceTest {

    private val scope = CoroutineScope(Dispatchers.Unconfined)

    private fun packDir(): File = listOf(
        File("src/main/assets/creator-pack"),
        File("app/src/main/assets/creator-pack"),
        File("app/android/app/src/main/assets/creator-pack")
    ).first { it.isDirectory }

    private fun pack() = PackEntry(
        id = "creator-pack", version = "1.2.0", title = "内容交付产线包",
        description = "", itemCount = 16, tree = "0".repeat(64), dir = packDir()
    )

    private fun project() = Project(
        id = "p-1", title = "产品简报", status = ProjectStatus.AUTHORING,
        refs = ProjectRefs(
            basePackId = "creator-pack", basePackVersion = "1.2.0", basePackTree = "0".repeat(64),
            protocolId = "creator-protocol", protocolDigest = "0".repeat(64),
            graphDigest = "0".repeat(64), specDigest = "0".repeat(64), assemblyDigest = null
        ),
        review = ProjectReview("pending", null, null, null),
        historyCount = 0
    )

    private fun registry() = buildJsonObject {
        put("schema", "nf-capabilities/1")
        put("version", "cap-v1")
        put("ops", buildJsonArray { })
    }

    private fun planJson(digest: String, moduleId: String): String = """
        {
          "schema": "nf-assembly-plan/2",
          "pipeline": {"id": "content-assembly-pipeline", "version": "2.0.0", "digest": "${"a".repeat(64)}"},
          "steps": [
            {"id": "S01", "node": "N02", "stage": "N01", "executor": "module", "module": "$moduleId",
             "weight": 10, "inputs": ["text"], "outputs": ["sections"]}
          ],
          "modules": [{"id": "$moduleId", "version": "1.0.0"}],
          "assets": [], "slots": ["SLT-01"],
          "output": {"form": "md", "path": "result.md"},
          "fallback": {"on_failure": "abort", "max_retries": 0},
          "settings": {"seed": 42},
          "granularity": {"module": true, "paragraph": false, "slot": false},
          "provenance": {"graph_digest": "${"b".repeat(64)}", "parent_digest": "", "revision": 0, "author": "ai"},
          "digest": "$digest"
        }
    """.trimIndent()

    private fun state(bridge: FakeCoreBridge): DeliveryUiState {
        Core.installForTest(bridge)
        val ctx = ApplicationProvider.getApplicationContext<android.content.Context>()
        val clipboard = object : ClipboardManager {
            override fun getText(): AnnotatedString? = null
            override fun setText(annotatedString: AnnotatedString) {}
        }
        return DeliveryUiState(
            context = ctx, clipboard = clipboard, scope = scope,
            project = project(), pack = pack(),
            onBack = {}, onOpenPacks = {}, onPatch = {}, onStatusChanged = {}, audit = false
        )
    }

    private fun candidate() = ModuleCandidate(
        id = "mod-qa", version = "1.0.0", title = "问答体", kind = "section",
        score = 10, reason = "命中", hitTerms = listOf("问答"), signals = listOf("context")
    )

    private fun seeded(bridge: FakeCoreBridge): DeliveryUiState {
        val st = state(bridge)
        val doc = J.parseObject(planJson("c".repeat(64), "mod-brief"), "plan")
        st.rawPlan = doc
        st.plan = PlanModel.parse(doc)
        st.artifacts = AuthorArtifactsLoader.load(pack())
        return st
    }

    @Before
    fun setUp() {
        dev.ninfenz.mobile.ui.CapabilityGate.resetForTest()
    }

    @After
    fun tearDown() {
        Core.installForTest(null)
        dev.ninfenz.mobile.ui.CapabilityGate.resetForTest()
    }

    @Test
    fun successfulReplaceWritesMergedPlanAndClearsPending() {
        val merged = J.parseObject(planJson("d".repeat(64), "mod-qa"), "plan")
        val fake = FakeCoreBridge()
            .enqueue(CoreResponse.ok(registry()))
            .enqueue(CoreResponse.ok(J.parseObject(planJson("e".repeat(64), "mod-qa"), "plan"))) // graph-compile
            .enqueue(CoreResponse.ok(buildJsonObject { put("plan", merged) }))                  // plan-replace
            .enqueue(CoreResponse.ok(buildJsonObject { put("schema", "nf-module-recall/1") }))  // 收尾 recall
        val st = seeded(fake)

        runBlocking { st.applyCandidate(candidate()) }

        assertNull("成功不该留裁决项", st.pendingReplace)
        assertEquals("合并后的计划必须写回", "mod-qa", st.plan?.steps?.first()?.module)
        assertEquals(merged["digest"], st.rawPlan?.get("digest"))
        assertNull(st.error)
    }

    @Test
    fun conflictSetsPendingAndLeavesPlanUntouched() {
        val conflict = buildJsonObject {
            put("schema", "nf-plan-replace-conflict/1")
            put("conflicts", buildJsonArray { add(kotlinx.serialization.json.JsonPrimitive("S02")) })
        }
        val fake = FakeCoreBridge()
            .enqueue(CoreResponse.ok(registry()))
            .enqueue(CoreResponse.ok(J.parseObject(planJson("e".repeat(64), "mod-qa"), "plan")))
            .enqueue(CoreResponse(ok = false, exit = 1, result = conflict, error = null))
        val st = seeded(fake)
        val before = st.plan

        runBlocking { st.applyCandidate(candidate()) }

        assertNotNull("冲突必须挂起待裁决", st.pendingReplace)
        assertEquals(listOf("S02"), st.pendingReplace!!.conflicts)
        assertEquals("冲突时计划不能动", before, st.plan)
    }

    @Test
    fun failedLockBlocksAssemble() {
        val fake = FakeCoreBridge()
            .enqueue(CoreResponse.ok(registry()))
            .enqueue(CoreResponse.failure("NF-PCK-008", "锁对不上", "重装 Pack", 1)) // pack-resolve
        val st = seeded(fake)
        val arts = st.artifacts!!

        runBlocking { st.runAssemble(st.rawPlan!!, arts) }

        assertTrue("锁失败不得调用 assemble：${fake.calls.map { it.first }}", fake.calls.none { it.first == "assemble" })
        assertEquals("NF-PCK-008", st.error?.code)
    }

    @Test
    fun successfulAssembleGoesThroughLockAndStoresMarkdown() {
        val assembled = buildJsonObject {
            put("markdown", "## 结论\n\n正文\n")
            put("meta", buildJsonObject {
                put("schema", "nf-assemble-result/1")
                put("plan_digest", "c".repeat(64))
                put("spec_digest", "d".repeat(64))
                put("markdown_digest", "e".repeat(64))
                put("slots", buildJsonArray { })
                put("missing", buildJsonArray { })
            })
        }
        val report = buildJsonObject {
            put("schema", "nf-validate-report/1")
            put("level", "L1")
            put("verdict", "pass")
            put("target", buildJsonObject { put("kind", "markdown") })
            put("issues", buildJsonArray { })
            put("summary", buildJsonObject { put("error", 0); put("warn", 0); put("info", 0) })
        }
        val fake = FakeCoreBridge()
            .enqueue(CoreResponse.ok(registry()))
            .enqueue(CoreResponse.ok(buildJsonObject {          // pack-resolve
                put("schema", "nf-pack-set-lock/1")
                put("root", "creator-pack")
                put("packs", buildJsonArray { })
                put("set_digest", "f".repeat(64))
            }))
            .enqueue(CoreResponse.ok(assembled))                // assemble
            .enqueue(CoreResponse.ok(assembled))                // assemble（复算）
            .enqueue(CoreResponse.ok(report))                   // validate
            .enqueue(CoreResponse.ok(report))                   // validate（复算）
        val st = seeded(fake)
        val arts = st.artifacts!!

        runBlocking { st.runAssemble(st.rawPlan!!, arts) }

        assertEquals("markdown 必须写回状态", "## 结论\n\n正文\n", st.markdown)
        val ops = fake.calls.map { it.first }
        assertTrue("必须先立锁再装配：$ops", ops.indexOf("pack-resolve") < ops.indexOf("assemble"))
        assertTrue("装配应发生", ops.contains("assemble"))
    }

    @Test
    fun recallFailureSurfacesAsErrorNotEmptyList() {
        val fake = FakeCoreBridge()
            .enqueue(CoreResponse.ok(registry()))
            .enqueue(CoreResponse.failure("NF-E-005", "核心缺席", "装核心", 4))
        val st = seeded(fake)

        runBlocking { st.recallModules() }

        assertNull("失败时不该假装有候选", st.moduleRecall)
        assertEquals("NF-E-005", st.recallError?.code)
    }
}
