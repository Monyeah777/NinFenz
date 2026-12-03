package dev.ninfenz.mobile.data

import java.io.File
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put

/** A7 风格档案：语气/人称/句长/术语表/禁词。只影响建议与提示，不改写历史正文。 */
data class StyleProfile(
    val id: String,
    val name: String,
    val tone: String = "",
    val person: String = "",
    val maxSentence: Int? = null,
    val banned: List<String> = emptyList(),
    val glossary: List<Pair<String, List<String>>> = emptyList()
) {
    fun toJson(): JsonObject = buildJsonObject {
        put("schema", "nf-style/1")
        put("id", id)
        put("name", name)
        if (tone.isNotBlank()) put("tone", tone)
        if (person.isNotBlank()) put("person", person)
        if (maxSentence != null) {
            put("sentence_length", buildJsonObject { put("max", maxSentence) })
        }
        if (banned.isNotEmpty()) {
            put("banned", JsonArray(banned.map { JsonPrimitive(it) }))
        }
        if (glossary.isNotEmpty()) {
            put("glossary", JsonArray(glossary.map { (term, aliases) ->
                buildJsonObject {
                    put("term", term)
                    put("aliases", JsonArray(aliases.map { JsonPrimitive(it) }))
                }
            }))
        }
    }

    companion object {
        fun parse(obj: JsonObject): StyleProfile? {
            val name = obj["name"]?.jsonPrimitive?.contentOrNull?.trim().orEmpty()
            if (name.isEmpty()) return null
            val maxSentence = (obj["sentence_length"] as? JsonObject)
                ?.get("max")?.jsonPrimitive?.contentOrNull?.toIntOrNull()
            return StyleProfile(
                id = obj["id"]?.jsonPrimitive?.contentOrNull ?: styleId(name),
                name = name,
                tone = obj["tone"]?.jsonPrimitive?.contentOrNull.orEmpty(),
                person = obj["person"]?.jsonPrimitive?.contentOrNull.orEmpty(),
                maxSentence = maxSentence,
                banned = (obj["banned"] as? JsonArray)
                    ?.mapNotNull { (it as? JsonPrimitive)?.contentOrNull?.trim() }
                    ?.filter { it.isNotEmpty() } ?: emptyList(),
                glossary = (obj["glossary"] as? JsonArray)?.mapNotNull { entry ->
                    val e = entry as? JsonObject ?: return@mapNotNull null
                    val term = e["term"]?.jsonPrimitive?.contentOrNull?.trim().orEmpty()
                    if (term.isEmpty()) return@mapNotNull null
                    term to ((e["aliases"] as? JsonArray)
                        ?.mapNotNull { (it as? JsonPrimitive)?.contentOrNull?.trim() }
                        ?.filter { it.isNotEmpty() } ?: emptyList())
                } ?: emptyList()
            )
        }

        fun styleId(name: String): String {
            val slug = name.lowercase()
                .map { c -> if (c in 'a'..'z' || c in '0'..'9') c else '-' }
                .joinToString("")
                .trim('-')
                .replace(Regex("-+"), "-")
                .take(32)
            val body = slug.ifEmpty { "style" }
            val hash = Integer.toHexString(name.hashCode())
            return "st_$body-$hash"
        }
    }
}

/** 风格档案落盘：`files/styles/<id>.json`，原子写；只存本地。 */
class StyleStore(private val filesDir: File) {
    private fun dir(): File = File(filesDir, "styles")

    fun list(): List<StyleProfile> {
        val files = dir().listFiles { f -> f.isFile && f.name.endsWith(".json") } ?: return emptyList()
        return files.sortedBy { it.name }.mapNotNull { f ->
            runCatching {
                StyleProfile.parse(Json.parseToJsonElement(f.readText(Charsets.UTF_8)).jsonObject)
            }.getOrNull()
        }
    }

    fun save(profile: StyleProfile): StyleProfile {
        dir().mkdirs()
        AtomicFiles.writeText(File(dir(), "${profile.id}.json"), profile.toJson().toString())
        return profile
    }

    fun delete(id: String): Boolean = File(dir(), "$id.json").delete()
}
