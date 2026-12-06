package dev.ninfenz.mobile.ui.screens

import androidx.compose.ui.test.assertHeightIsAtLeast
import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onAllNodesWithText
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.onRoot
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performScrollTo
import androidx.compose.ui.test.performTextInput
import androidx.compose.ui.unit.dp
import dev.ninfenz.mobile.core.CoreBridge
import dev.ninfenz.mobile.core.CoreResponse
import dev.ninfenz.mobile.data.PackEntry
import dev.ninfenz.mobile.data.RecipeCompiler
import dev.ninfenz.mobile.data.RecipeFactory
import dev.ninfenz.mobile.data.RecipeStore
import dev.ninfenz.mobile.ui.theme.NfTheme
import java.nio.file.Files
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import org.junit.Assert.assertEquals
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config

private class RecipeUiBridge : CoreBridge {
    override val backendName = "fake"
    override fun abiVersion() = "nf-app-core/1"
    val ops = mutableListOf<String>()

    override suspend fun call(op: String, payload: JsonObject): CoreResponse {
        ops += op
        return when (op) {
            "recipe-validate" -> CoreResponse.ok(
                buildJsonObject {
                    put("schema", "nf-validate-report/1")
                    put("verdict", "pass")
                    put("issues", kotlinx.serialization.json.JsonArray(emptyList()))
                }
            )
            "recipe-compile" -> CoreResponse.ok(
                buildJsonObject {
                    put("schema", "nf-assembly-plan/1")
                    put("pipeline", buildJsonObject {
                        put("id", "graph-demo")
                        put("version", "1.0.0")
                        put("digest", "d".repeat(64))
                    })
                    put("steps", kotlinx.serialization.json.JsonArray(emptyList()))
                    put("slots", kotlinx.serialization.json.JsonArray(
                        listOf(kotlinx.serialization.json.JsonPrimitive("title"), kotlinx.serialization.json.JsonPrimitive("body"))
                    ))
                    put("output", buildJsonObject { put("form", "longform"); put("path", "out.md") })
                }
            )
            else -> CoreResponse.failure("NF-E-003", "unexpected $op", "fix")
        }
    }
}

@RunWith(RobolectricTestRunner::class)
@Config(sdk = [34], qualifiers = "zh-rCN-w360dp-h640dp-xhdpi")
class RecipeScreenTest {
    @get:Rule
    val compose = createComposeRule()

    private val digest = "0".repeat(64)

    private fun recipe(id: String, title: String) = RecipeStore.build(
        id = id, title = title, form = "longform",
        packId = "demo-pack", packVersion = "1.0.0", packTree = digest,
        graphId = "graph-demo", graphVersion = "1.0.0", graphDigest = digest,
        specId = "spec-demo", specVersion = "1.0.0", specDigest = digest,
        presets = listOf("longform")
    )

    private fun packDir(): java.io.File {
        val dir = Files.createTempDirectory("nf-recipe-ui-pack").toFile()
        java.io.File(dir, "pipeline").mkdirs()
        java.io.File(dir, "spec").mkdirs()
        java.io.File(dir, "pipeline/main.nfg.json").writeText("""{"schema":"nf-pipeline-graph/1","id":"graph-demo","version":"1.0.0","nodes":[],"edges":[]}""")
        java.io.File(dir, "spec/main.nfspec.json").writeText("""{"schema":"nf-spec/1","id":"spec-demo","version":"1.0.0"}""")
        return dir
    }

    private fun render(dir: java.io.File, packs: List<PackEntry>, bridge: CoreBridge = RecipeUiBridge()) {
        compose.setContent {
            NfTheme {
                RecipeScreen(
                    filesDir = dir,
                    onBack = {},
                    compiler = RecipeCompiler(bridge),
                    factory = RecipeFactory(bridge),
                    installedPacks = packs
                )
            }
        }
    }

    @Test
    fun emptyStateAndNewButtonMeetTarget() {
        val dir = Files.createTempDirectory("nf-recipe-ui-empty").toFile()
        render(dir, emptyList())
        compose.onNodeWithText("还没有配方：从已安装的 Pack 新建一个").assertIsDisplayed()
        compose.onNodeWithText("新建配方").assertIsDisplayed().assertHeightIsAtLeast(48.dp)
        compose.onNodeWithText("新建配方").performClick()
        compose.waitForIdle()
        compose.onNodeWithText("没有已安装的 Pack，先装一个再建配方").assertIsDisplayed()
    }

    @Test
    fun listShowsRefsAndValidateReachesCore() {
        val dir = Files.createTempDirectory("nf-recipe-ui-list").toFile()
        RecipeStore(dir).save(recipe("rcp-demo", "演示配方"))
        render(dir, emptyList())
        compose.onNodeWithText("演示配方").assertIsDisplayed()
        compose.onNodeWithText("Pack demo-pack@1.0.0 · Graph graph-demo").assertIsDisplayed()
        compose.onNodeWithText("校验").performClick()
        compose.waitUntil(5_000) {
            compose.onAllNodesWithText("校验通过", substring = true).fetchSemanticsNodes().isNotEmpty()
        }
    }

    @Test
    fun compileUsesInstalledPackAndShowsPlanSize() {
        val dir = Files.createTempDirectory("nf-recipe-ui-compile").toFile()
        RecipeStore(dir).save(recipe("rcp-demo", "演示配方"))
        val pack = PackEntry(
            id = "demo-pack", version = "1.0.0", title = "演示 Pack", description = "",
            itemCount = 0, tree = "a".repeat(64), dir = packDir()
        )
        val bridge = RecipeUiBridge()
        render(dir, listOf(pack), bridge)
        compose.onNodeWithText("试编译").performClick()
        compose.waitUntil(5_000) {
            compose.onAllNodesWithText("编译成功：0 步 / 2 槽位").fetchSemanticsNodes().isNotEmpty()
        }
        assert(bridge.ops.contains("recipe-compile"))
    }

    @Test
    fun editsAndSavesOverrides() {
        val dir = Files.createTempDirectory("nf-recipe-ui-overrides").toFile()
        RecipeStore(dir).save(recipe("rcp-demo", "演示配方"))
        render(dir, emptyList())
        compose.onNodeWithText("编辑配方").performClick()
        compose.waitForIdle()
        compose.onNodeWithTag("recipe_add_weight").performScrollTo().performClick()
        compose.onNodeWithTag("recipe_weight_key_0").performScrollTo().performTextInput("pace")
        compose.onNodeWithTag("recipe_weight_value_0").performTextInput("80")
        compose.onNodeWithText("保存").performScrollTo().performClick()
        compose.waitUntil(5_000) {
            RecipeStore(dir).get("rcp-demo")?.json?.containsKey("overrides") == true
        }
        val overrides = RecipeStore(dir).get("rcp-demo")!!.json["overrides"]!!.jsonObject
        val pace = (overrides["weights"]!!.jsonObject["pace"]!! as JsonPrimitive).content.toInt()
        assertEquals(80, pace)
    }
}
