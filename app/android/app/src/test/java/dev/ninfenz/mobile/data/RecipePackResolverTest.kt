package dev.ninfenz.mobile.data

import java.nio.file.Files
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.jsonObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class RecipePackResolverTest {
    private val digest = "a".repeat(64)

    private fun recipe(packId: String, version: String) = Json.parseToJsonElement(
        """{"schema":"nf-recipe/1","id":"rcp-x","version":"1.0.0","title":"t","form":"longform",
            "refs":{"pack":{"id":"$packId","version":"$version","tree":"$digest"},
                    "graph":{"id":"g","version":"1.0.0","digest":"$digest"},
                    "spec":{"id":"s","version":"1.0.0","digest":"$digest"}},
            "output_presets":["longform"]}"""
    ).jsonObject

    private fun pack(id: String, version: String) = PackEntry(
        id = id, version = version, title = "t", description = "",
        itemCount = 0, tree = digest, dir = Files.createTempDirectory("nf-pack").toFile()
    )

    @Test
    fun resolvesExactIdAndVersion() {
        val installed = listOf(pack("creator-pack", "1.2.0"), pack("creator-pack", "2.0.0"))
        assertEquals("1.2.0", RecipePackResolver.resolve(recipe("creator-pack", "1.2.0"), installed)?.version)
    }

    @Test
    fun missingVersionDoesNotFallBack() {
        assertNull(RecipePackResolver.resolve(recipe("creator-pack", "1.1.0"), listOf(pack("creator-pack", "1.2.0"))))
    }

    @Test
    fun missingPackIsNullAndBadRecipeIsNull() {
        assertNull(RecipePackResolver.resolve(recipe("other-pack", "1.0.0"), listOf(pack("creator-pack", "1.2.0"))))
        assertNull(RecipePackResolver.resolve(Json.parseToJsonElement("""{"id":"rcp-x"}""").jsonObject, emptyList()))
    }
}
