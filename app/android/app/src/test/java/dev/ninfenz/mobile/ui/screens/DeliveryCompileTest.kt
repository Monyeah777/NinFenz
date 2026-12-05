package dev.ninfenz.mobile.ui.screens

import androidx.compose.ui.platform.ClipboardManager
import androidx.compose.ui.text.AnnotatedString
import androidx.test.core.app.ApplicationProvider
import dev.ninfenz.mobile.FakeCoreBridge
import dev.ninfenz.mobile.core.Core
import dev.ninfenz.mobile.core.CoreResponse
import dev.ninfenz.mobile.data.AuthorArtifactsLoader
import dev.ninfenz.mobile.data.PackEntry
import dev.ninfenz.mobile.model.Project
import dev.ninfenz.mobile.model.ProjectRefs
import dev.ninfenz.mobile.model.ProjectReview
import dev.ninfenz.mobile.model.ProjectStatus
import java.io.File
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config
import org.robolectric.annotation.LooperMode

/**
 * `compilePlan` 的状态级判据（此前没有任何测试覆盖这条主路径）。
 *
 * 用 FakeCoreBridge 回放核心响应、用真随包文件构造 AuthorArtifacts：
 * 断言编译成功后 plan/inputs/draft 都落地，失败时 error 挂上、plan 不被半写。
 */
@RunWith(RobolectricTestRunner::class)
@Config(sdk = [34], qualifiers = "zh-rCN-w360dp-h640dp-xhdpi")
@LooperMode(LooperMode.Mode.PAUSED)
class DeliveryCompileTest {

    @get:Rule
    val tmp = TemporaryFolder()

    private val scope = CoroutineScope(Dispatchers.Unconfined)

    private fun packDir(): File {
        val candidates = listOf(
            File("src/main/assets/creator-pack"),
            File("app/src/main/assets/creator-pack"),
            File("app/android/app/src/main/assets/creator-pack")
        )
        return candidates.first { it.isDirectory }
    }

    private fun pack(): PackEntry = PackEntry(
        id = "creator-pack", version = "1.2.0", title = "内容交付产线包",
        description = "", itemCount = 16, tree = "0".repeat(64), dir = packDir()
    )

    private fun project(): Project = Project(
        id = "p-1", title = "产品简报", status = ProjectStatus.AUTHORING,
        refs = ProjectRefs(
            basePackId = "creator-pack", basePackVersion = "1.2.0", basePackTree = "0".repeat(64),
            protocolId = "creator-protocol", protocolDigest = "0".repeat(64),
            graphDigest = "0".repeat(64), specDigest = "0".repeat(64), assemblyDigest = null
        ),
        review = ProjectReview("pending", null, null, null),
        historyCount = 0
    )

    private fun state(bridge: FakeCoreBridge): DeliveryUiState {
        Core.installForTest(bridge)
        val ctx = ApplicationProvider.getApplicationContext<android.content.Context>()
        val clipboard = object : ClipboardManager {
            override fun getText(): AnnotatedString? = null
            override fun setText(annotatedString: AnnotatedString) {}
        }
        return DeliveryUiState(
            context = ctx,
            clipboard = clipboard,
            scope = scope,
            project = project(),
            pack = pack(),
            onBack = {}, onOpenPacks = {}, onPatch = {}, onStatusChanged = {},
            audit = false
        )
    }


    @Test
    fun simpleViewTogglesAndKeepsDeepObjects() {
        val s = state(FakeCoreBridge())
        s.activeStep = 0
        s.toggleSimpleView()
        assertTrue(s.simpleView)
        assertEquals(2, s.activeStep)
        s.toggleSimpleView()
        org.junit.Assert.assertFalse(s.simpleView)
        assertEquals(2, s.activeStep)
    }

    /** 闸第一次调用会先取注册表（空表 = 全是只读 op），所以队列第一条是它。 */
    private fun registry() = buildJsonObject {
        put("schema", "nf-capabilities/1")
        put("version", "cap-v1")
        put("ops", kotlinx.serialization.json.buildJsonArray { })
    }

    private fun planJson(): String = """
        {
          "schema": "nf-assembly-plan/2",
          "pipeline": {"id": "content-assembly-pipeline", "version": "2.0.0", "digest": "${"a".repeat(64)}"},
          "steps": [
            {"id": "S01", "node": "N02", "stage": "N01", "executor": "module", "module": "mod-slice",
             "weight": 10, "inputs": ["text"], "outputs": ["sections"]}
          ],
          "modules": [{"id": "mod-slice", "version": "1.0.0"}],
          "assets": [], "slots": ["SLT-01"],
          "output": {"form": "md", "path": "result.md"},
          "fallback": {"on_failure": "abort", "max_retries": 0},
          "settings": {"seed": 42, "ranker_version": "ranker-v0"},
          "granularity": {"module": true, "paragraph": false, "slot": false},
          "provenance": {"graph_digest": "${"b".repeat(64)}", "parent_digest": "", "revision": 0, "author": "ai"},
          "digest": "${"c".repeat(64)}"
        }
    """.trimIndent()

    @org.junit.Before
    fun setUp() {
        // 闸有进程内注册表缓存：用例之间不清会把上一批队列读错位。
        dev.ninfenz.mobile.ui.CapabilityGate.resetForTest()
    }

    @After
    fun tearDown() {
        Core.installForTest(null)
        dev.ninfenz.mobile.ui.CapabilityGate.resetForTest()
    }

    @Test
    fun compileSuccessStoresPlanInputsAndDraft() {
        val fake = FakeCoreBridge()
            .enqueue(CoreResponse.ok(registry()))
            .enqueue(CoreResponse.ok(dev.ninfenz.mobile.core.J.parseObject(planJson(), "plan")))
            .enqueue(CoreResponse.ok(buildJsonObject { put("schema", "nf-module-recall/1") }))
        val st = state(fake)

        runBlocking { st.compilePlan(AuthorArtifactsLoader.load(pack())) }

        assertNotNull("编译成功必须有 plan", st.plan)
        assertEquals("nf-assembly-plan/2", st.plan!!.schema)
        assertTrue("必填槽位应出现在 inputs：${st.inputs}", st.inputs.containsKey("SLT-01"))
        assertNotNull("rawPlan 必须留存（后续替换/合并都要它）", st.rawPlan)
        assertNull(st.error)
        assertTrue("draft 应已落盘", st.draftStore.loadPlan("p-1") != null)
    }

    private fun recipeFor(pack: PackEntry, packId: String = pack.id): kotlinx.serialization.json.JsonObject {
        val graph = dev.ninfenz.mobile.core.J.parseObject(
            File(pack.dir, "pipeline/main.nfg.json").readText(), "graph"
        )
        val spec = dev.ninfenz.mobile.core.J.parseObject(
            File(pack.dir, "spec/main.nfspec.json").readText(), "spec"
        )
        return dev.ninfenz.mobile.data.RecipeStore.build(
            id = "rcp-test", title = "测试配方", form = "longform",
            packId = packId, packVersion = pack.version, packTree = pack.tree,
            graphId = graph.textOrGraph("id"), graphVersion = graph.textOrGraph("version"),
            graphDigest = "a".repeat(64),
            specId = spec.textOrGraph("id"), specVersion = spec.textOrGraph("version"),
            specDigest = "b".repeat(64),
            presets = listOf("longform")
        )
    }

    private fun kotlinx.serialization.json.JsonObject.textOrGraph(key: String): String =
        this[key]!!.let { (it as kotlinx.serialization.json.JsonPrimitive).content }

    @Test
    fun recipeCompileFindsInstalledPackAndAppliesPlan() {
        val ctx = ApplicationProvider.getApplicationContext<android.content.Context>()
        val pack = pack()
        val target = File(ctx.filesDir, "library/packs/" + pack.id + "/" + pack.version)
        pack.dir.copyRecursively(target, overwrite = true)
        val recipe = recipeFor(pack)
        val fake = FakeCoreBridge()
            .enqueue(CoreResponse.ok(dev.ninfenz.mobile.core.J.parseObject(planJson(), "plan")))
            .enqueue(CoreResponse.ok(registry()))
            .enqueue(CoreResponse.ok(buildJsonObject { put("schema", "nf-module-recall/1") }))
        val st = state(fake)

        runBlocking {
            st.compileWithRecipe(dev.ninfenz.mobile.data.RecipeStore.Recipe("rcp-test", "测试配方", "longform", recipe))
        }

        assertNotNull("按配方装配后应有 plan", st.plan)
        assertNull(st.error)
        assertNotNull("应有配方提示", st.recipeNote)
        assertEquals("recipe-compile", fake.calls.first().first)
        assertEquals("测试配方", st.recipeNote!!.substringAfter("："))
    }

    @Test
    fun recipeWithMissingPackFailsWithClearError() {
        val fake = FakeCoreBridge()
        val st = state(fake)
        val recipe = recipeFor(pack(), packId = "not-installed")
        runBlocking {
            st.compileWithRecipe(dev.ninfenz.mobile.data.RecipeStore.Recipe("rcp-test", "测试配方", "longform", recipe))
        }
        assertNull(st.plan)
        assertEquals("NF-E-005", st.error?.code)
        assertTrue(fake.calls.isEmpty())
    }

    @Test
    fun compileFailureKeepsErrorAndDoesNotWritePlan() {
        val fake = FakeCoreBridge()
            .enqueue(CoreResponse.ok(registry()))
            .enqueue(CoreResponse.failure("NF-GRF-005", "图不合法", "补 stage", 1))
        val st = state(fake)

        runBlocking { st.compilePlan(AuthorArtifactsLoader.load(pack())) }

        assertNull("失败时不该留半份 plan", st.plan)
        assertEquals("NF-GRF-005", st.error?.code)
    }

}
