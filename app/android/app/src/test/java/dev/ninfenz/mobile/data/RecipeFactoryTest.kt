package dev.ninfenz.mobile.data

import dev.ninfenz.mobile.core.CoreBridge
import dev.ninfenz.mobile.core.CoreResponse
import java.nio.file.Files
import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

private val CANONICAL_DIGEST = "c".repeat(64)

private class RecipeCanonicalBridge(private val fail: Boolean = false) : CoreBridge {
    override val backendName = "fake"
    override fun abiVersion() = "nf-app-core/1"
    val ops = mutableListOf<String>()

    override suspend fun call(op: String, payload: JsonObject): CoreResponse {
        ops += op
        if (fail) return CoreResponse.failure("NF-E-002", "canonical 失败", "fix")
        return when (op) {
            "canonical" -> CoreResponse.ok(buildJsonObject { put("digest", CANONICAL_DIGEST) })
            else -> CoreResponse.failure("NF-E-003", "unexpected $op", "fix")
        }
    }
}

class RecipeFactoryTest {
    private fun packDir(): java.io.File {
        val dir = Files.createTempDirectory("nf-recipe-pack").toFile()
        java.io.File(dir, "pipeline").mkdirs()
        java.io.File(dir, "spec").mkdirs()
        java.io.File(dir, "pipeline/main.nfg.json").writeText(
            """{"schema":"nf-pipeline-graph/1","id":"graph-demo","version":"1.0.0","nodes":[],"edges":[]}""",
            Charsets.UTF_8
        )
        java.io.File(dir, "spec/main.nfspec.json").writeText(
            """{"schema":"nf-spec/1","id":"spec-demo","version":"1.0.0","sections":[]}""",
            Charsets.UTF_8
        )
        return dir
    }

    private fun pack(dir: java.io.File) = PackEntry(
        id = "demo-pack", version = "1.0.0", title = "演示 Pack", description = "",
        itemCount = 0, tree = "a".repeat(64), dir = dir
    )

    @Test
    fun fromPackProducesSchemaValidRecipe() = runBlocking {
        val bridge = RecipeCanonicalBridge()
        val json = RecipeFactory(bridge).fromPack(
            pack = pack(packDir()),
            title = "演示配方",
            form = "report",
            presets = listOf("report"),
            styleId = "style-01"
        )
        assertEquals("nf-recipe/1", json["schema"]!!.jsonPrimitive.content)
        assertEquals("report", json["form"]!!.jsonPrimitive.content)
        assertTrue(json["id"]!!.jsonPrimitive.content.startsWith("rcp-"))
        val refs = json["refs"]!!.jsonObject
        assertEquals("demo-pack", refs["pack"]!!.jsonObject["id"]!!.jsonPrimitive.content)
        assertEquals("a".repeat(64), refs["pack"]!!.jsonObject["tree"]!!.jsonPrimitive.content)
        assertEquals("graph-demo", refs["graph"]!!.jsonObject["id"]!!.jsonPrimitive.content)
        assertEquals(CANONICAL_DIGEST, refs["graph"]!!.jsonObject["digest"]!!.jsonPrimitive.content)
        assertEquals("spec-demo", refs["spec"]!!.jsonObject["id"]!!.jsonPrimitive.content)
        assertEquals(CANONICAL_DIGEST, refs["spec"]!!.jsonObject["digest"]!!.jsonPrimitive.content)
        assertTrue(RecipeStore.validate(json).isEmpty())
        assertEquals(listOf("canonical", "canonical"), bridge.ops)
    }

    @Test
    fun canonicalFailureSurfaces() {
        val failed = runCatching {
            runBlocking {
                RecipeFactory(RecipeCanonicalBridge(fail = true)).fromPack(
                    pack = pack(packDir()),
                    title = "t", form = "longform", presets = listOf("longform")
                )
            }
        }
        assertTrue(failed.isFailure)
    }

    @Test
    fun missingPackArtifactsSurface() {
        val empty = Files.createTempDirectory("nf-recipe-empty").toFile()
        val failed = runCatching {
            runBlocking {
                RecipeFactory(RecipeCanonicalBridge()).fromPack(
                    pack = pack(empty),
                    title = "t", form = "longform", presets = listOf("longform")
                )
            }
        }
        assertTrue(failed.isFailure)
    }

    private fun project(graphDigest: String = CANONICAL_DIGEST, specDigest: String = CANONICAL_DIGEST) =
        dev.ninfenz.mobile.model.Project(
            id = "p1",
            title = "演示项目",
            refs = dev.ninfenz.mobile.model.ProjectRefs(
                basePackId = "demo-pack",
                basePackVersion = "1.0.0",
                basePackTree = "a".repeat(64),
                protocolId = "proto",
                protocolDigest = CANONICAL_DIGEST,
                graphDigest = graphDigest,
                specDigest = specDigest,
                assemblyDigest = null,
            ),
            status = dev.ninfenz.mobile.model.ProjectStatus.AUTHORING,
            review = dev.ninfenz.mobile.model.ProjectReview("pending", null, null, null),
            historyCount = 0,
        )

    @Test
    fun fromProjectSavesRecipeReferencingSamePackAndDigests() = runBlocking {
        val bridge = RecipeCanonicalBridge()
        val dir = packDir()
        val json = RecipeFactory(bridge).fromProject(
            project = project(),
            installedPacks = listOf(pack(dir)),
            title = "项目配方",
            form = "other",
            presets = listOf("longform")
        )
        assertEquals("nf-recipe/1", json["schema"]!!.jsonPrimitive.content)
        val refs = json["refs"]!!.jsonObject
        assertEquals("demo-pack", refs["pack"]!!.jsonObject["id"]!!.jsonPrimitive.content)
        assertEquals("graph-demo", refs["graph"]!!.jsonObject["id"]!!.jsonPrimitive.content)
        assertEquals(CANONICAL_DIGEST, refs["graph"]!!.jsonObject["digest"]!!.jsonPrimitive.content)
        assertEquals(CANONICAL_DIGEST, refs["spec"]!!.jsonObject["digest"]!!.jsonPrimitive.content)
    }

    @Test
    fun fromProjectRejectsDriftedPackDigests() = runBlocking {
        val bridge = RecipeCanonicalBridge()
        val dir = packDir()
        val failed = runCatching {
            RecipeFactory(bridge).fromProject(
                project = project(graphDigest = "d".repeat(64)),
                installedPacks = listOf(pack(dir)),
                title = "漂移配方",
                form = "other",
                presets = listOf("longform")
            )
        }.exceptionOrNull()
        assertTrue("Pack 更新过必须拒绝另存：${failed?.message}", failed != null)
        assertTrue(failed!!.message.orEmpty().contains("已变化"))
    }

}
