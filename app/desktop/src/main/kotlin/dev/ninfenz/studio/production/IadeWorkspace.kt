package dev.ninfenz.studio.production

import java.io.File
import java.time.Instant
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.jsonPrimitive

@Serializable
data class IadeWorkspaceSource(
    val id: String,
    val name: String,
    val digest: String,
    val textDigest: String,
    val licenseStatus: String,
    val tier: String,
    val importedAt: String,
)

@Serializable
data class IadeWorkspaceDocument(
    val id: String,
    val sourceId: String,
    val name: String,
    val textDigest: String,
    val createdAt: String,
)

@Serializable
data class IadeWorkspaceAnnotation(
    val id: String,
    val documentId: String,
    val blockId: String,
    val kind: String,
    val text: String,
    val createdAt: String,
)

@Serializable
data class IadeWorkspaceV1(
    val schema: String = "nf-iade-workspace/1",
    val version: Int = 1,
    val createdAt: String,
    val updatedAt: String,
    val sources: List<IadeWorkspaceSource> = emptyList(),
    val documents: List<IadeWorkspaceDocument> = emptyList(),
    val annotations: List<IadeWorkspaceAnnotation> = emptyList(),
)

/**
 * P0 迁移：把 v0 的 index.json/documents/annotations 收束成 nf-iade-workspace/1。
 * 幂等；保留旧 index 的备份；不改旧文件。
 */
class IadeWorkspaceMigrator(private val home: File) {
    private val json = Json { prettyPrint = true; ignoreUnknownKeys = true }
    private val root = File(home, "iade")
    private val workspaceFile = File(root, "workspace.json")

    fun migrate(): Boolean {
        if (workspaceFile.isFile) return false
        val indexFile = File(root, "index.json")
        val index = if (indexFile.isFile) {
            runCatching { json.parseToJsonElement(indexFile.readText(Charsets.UTF_8)) as JsonObject }.getOrNull()
        } else null
        val rawSources = (index?.get("sources") as? JsonArray)?.mapNotNull { it as? JsonObject } ?: emptyList()
        val sources = rawSources.map { source ->
            val id = source["id"]?.jsonPrimitive?.content ?: ""
            IadeWorkspaceSource(
                id = id,
                name = source["name"]?.jsonPrimitive?.content ?: id,
                digest = source["digest"]?.jsonPrimitive?.content ?: id,
                textDigest = source["textDigest"]?.jsonPrimitive?.content ?: "",
                licenseStatus = source["licenseStatus"]?.jsonPrimitive?.content ?: "needs-review",
                tier = source["tier"]?.jsonPrimitive?.content ?: "C",
                importedAt = source["importedAt"]?.jsonPrimitive?.content ?: Instant.now().toString(),
            )
        }
        val docs = File(root, "documents").listFiles { f -> f.isFile && f.name.endsWith(".json") }
            ?.mapNotNull { file ->
                val doc = runCatching { json.parseToJsonElement(file.readText(Charsets.UTF_8)) as JsonObject }.getOrNull()
                    ?: return@mapNotNull null
                val id = doc["id"]?.jsonPrimitive?.content ?: file.nameWithoutExtension
                val source = sources.firstOrNull { it.id == id }
                IadeWorkspaceDocument(
                    id = id,
                    sourceId = id,
                    name = doc["name"]?.jsonPrimitive?.content ?: file.name,
                    textDigest = source?.textDigest ?: "",
                    createdAt = source?.importedAt ?: Instant.now().toString(),
                )
            } ?: emptyList()
        val annotations = File(root, "annotations").listFiles { f -> f.isFile && f.name.endsWith(".json") }
            ?.flatMap { file ->
                val doc = runCatching { json.parseToJsonElement(file.readText(Charsets.UTF_8)) as JsonObject }.getOrNull()
                    ?: return@flatMap emptyList()
                val docId = file.nameWithoutExtension
                (doc["annotations"] as? JsonArray)?.mapNotNull { row ->
                    val obj = row as? JsonObject ?: return@mapNotNull null
                    IadeWorkspaceAnnotation(
                        id = obj["id"]?.jsonPrimitive?.content ?: "a_" + System.currentTimeMillis().toString(36),
                        documentId = docId,
                        blockId = obj["blockId"]?.jsonPrimitive?.content ?: "",
                        kind = obj["kind"]?.jsonPrimitive?.content ?: "evidence",
                        text = obj["text"]?.jsonPrimitive?.content ?: "",
                        createdAt = obj["createdAt"]?.jsonPrimitive?.content ?: Instant.now().toString(),
                    )
                } ?: emptyList()
            } ?: emptyList()
        if (sources.isEmpty() && docs.isEmpty() && annotations.isEmpty()) return false
        root.mkdirs()
        if (indexFile.isFile) indexFile.copyTo(File(root, "index.v0.json"), overwrite = true)
        val now = Instant.now().toString()
        val workspace = IadeWorkspaceV1(
            createdAt = now,
            updatedAt = now,
            sources = sources,
            documents = docs,
            annotations = annotations,
        )
        workspaceFile.writeText(json.encodeToString(IadeWorkspaceV1.serializer(), workspace), Charsets.UTF_8)
        return true
    }
}
