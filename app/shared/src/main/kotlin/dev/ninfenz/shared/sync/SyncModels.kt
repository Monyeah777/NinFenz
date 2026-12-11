package dev.ninfenz.shared.sync

import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.Json

/**
 * 同步 v1 的共享数据模型（P1 起点）。
 *
 * 只定义数据契约，不执行 core op；文件读写/冲突 UI 由各端壳负责。
 * 字段与 `app/docs/SYNC.md` 对齐；未知字段 fail-closed。
 */
object SyncJson {
    val json: Json = Json {
        encodeDefaults = true
        explicitNulls = false
        ignoreUnknownKeys = false
        prettyPrint = false
    }
}

@Serializable
data class DeviceInfo(
    val schema: String = "nf-device/1",
    @SerialName("device_id") val deviceId: String,
    val platform: String,
    val name: String = "",
    @SerialName("created_at") val createdAt: String,
)

@Serializable
data class SyncObject(
    val kind: String,
    val id: String,
    val digest: String,
    @SerialName("prev_digest") val prevDigest: String? = null,
    val deleted: Boolean = false,
    @SerialName("version_vector") val versionVector: Map<String, Long> = emptyMap(),
)

@Serializable
data class Tombstone(
    val kind: String,
    val id: String,
    @SerialName("deleted_at") val deletedAt: String,
)

@Serializable
data class SyncBundle(
    val schema: String = "nf-sync-bundle/1",
    @SerialName("bundle_id") val bundleId: String,
    @SerialName("project_id") val projectId: String,
    @SerialName("base_digest") val baseDigest: String,
    @SerialName("created_at") val createdAt: String,
    @SerialName("device_id") val deviceId: String,
    val objects: List<SyncObject> = emptyList(),
    val tombstones: List<Tombstone> = emptyList(),
    @SerialName("manifest_sha256") val manifestSha256: String? = null,
)

@Serializable
data class SyncObjectState(
    val digest: String,
    @SerialName("version_vector") val versionVector: Map<String, Long> = emptyMap(),
)

@Serializable
data class SyncState(
    val schema: String = "nf-sync-state/1",
    @SerialName("device_id") val deviceId: String,
    @SerialName("project_id") val projectId: String,
    @SerialName("base_digest") val baseDigest: String,
    @SerialName("last_bundle_id") val lastBundleId: String,
    val objects: Map<String, SyncObjectState> = emptyMap(),
    val tombstones: Map<String, String> = emptyMap(),
)

@Serializable
data class ConflictBlock(
    @SerialName("block_id") val blockId: String,
    val local: String,
    val remote: String,
    val base: String = "",
)

@Serializable
data class SyncConflict(
    val schema: String = "nf-conflict/1",
    @SerialName("project_id") val projectId: String,
    @SerialName("object_kind") val objectKind: String,
    @SerialName("object_id") val objectId: String,
    @SerialName("base_digest") val baseDigest: String,
    @SerialName("local_digest") val localDigest: String,
    @SerialName("remote_digest") val remoteDigest: String,
    val blocks: List<ConflictBlock> = emptyList(),
    val resolution: String = "unresolved",
)
