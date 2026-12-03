package dev.ninfenz.mobile.ui.screens

import androidx.compose.ui.test.assertHeightIsAtLeast
import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onAllNodesWithText
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.compose.ui.unit.dp
import dev.ninfenz.mobile.core.CoreBridge
import dev.ninfenz.mobile.core.CoreResponse
import dev.ninfenz.mobile.data.PortableTransfer
import dev.ninfenz.mobile.ui.theme.NfTheme
import java.io.File
import java.nio.file.Files
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config

private class PortableUiBridge : CoreBridge {
    override val backendName = "fake"
    override fun abiVersion() = "nf-app-core/1"

    override suspend fun call(op: String, payload: JsonObject): CoreResponse {
        if (op != "portable-export") return CoreResponse.failure("NF-E-003", "unexpected $op", "fix")
        return CoreResponse.ok(buildJsonObject {
            put("schema", "nf-portable-export/1")
            put("manifest_sha256", "m".repeat(64))
            put("zip_sha256", "z".repeat(64))
            put("portable", buildJsonObject {
                put("schema", "nf-portable/1")
                put("projects", payload["projects"] ?: kotlinx.serialization.json.JsonArray(emptyList()))
                put("manifest_sha256", "m".repeat(64))
            })
        })
    }
}

@RunWith(RobolectricTestRunner::class)
@Config(sdk = [34], qualifiers = "zh-rCN-w360dp-h640dp-xhdpi")
class PortableScreenTest {
    @get:Rule
    val compose = createComposeRule()

    @Test
    fun exportShowsBundlePathAndManifest() {
        val dir = Files.createTempDirectory("nf-portable-ui").toFile()
        val projects = File(dir, "projects").apply { mkdirs() }
        File(projects, "proj-a.nfproject.json").writeText("""{"schema":"nf-project/1","id":"proj-a"}""")
        val transfer = PortableTransfer(dir, PortableUiBridge(), now = { 42L })
        compose.setContent {
            NfTheme {
                PortableScreen(filesDir = dir, onBack = {}, transfer = transfer)
            }
        }
        compose.onNodeWithText("导出便携包").assertHeightIsAtLeast(48.dp).performClick()
        compose.waitUntil(5_000) {
            compose.onAllNodesWithText("已导出", substring = true).fetchSemanticsNodes().isNotEmpty()
        }
        compose.onNodeWithText("manifest：" + "m".repeat(64)).assertIsDisplayed()
        compose.onNodeWithText("项目 1 个").assertIsDisplayed()
    }
}
