package dev.ninfenz.shared.sync

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class SyncModelsTest {
    private fun device() = DeviceInfo(deviceId = "dev_a", platform = "windows", createdAt = "2026-12-07T00:00:00Z")

    private fun bundle() = SyncBundle(
        bundleId = "sb_01",
        projectId = "p_demo",
        baseDigest = "a".repeat(64),
        createdAt = "2026-12-07T00:00:00Z",
        deviceId = "dev_a",
        objects = listOf(
            SyncObject(kind = "draft", id = "d_demo", digest = "b".repeat(64), versionVector = mapOf("dev_a" to 2))
        ),
        tombstones = listOf(Tombstone(kind = "asset", id = "a_" + "c".repeat(64), deletedAt = "2026-12-07T00:00:00Z")),
    )

    @Test
    fun roundTripBundleKeepsSchemaAndFields() {
        val text = SyncJson.json.encodeToString(SyncBundle.serializer(), bundle())
        assertTrue(text.contains("\"schema\":\"nf-sync-bundle/1\""))
        val decoded = SyncJson.json.decodeFromString(SyncBundle.serializer(), text)
        assertEquals(bundle(), decoded)
        assertEquals("d_demo", decoded.objects.single().id)
        assertEquals(2L, decoded.objects.single().versionVector["dev_a"])
    }

    @Test
    fun roundTripStateAndConflict() {
        val state = SyncState(
            deviceId = "dev_a",
            projectId = "p_demo",
            baseDigest = "a".repeat(64),
            lastBundleId = "sb_01",
            objects = mapOf("draft:d_demo" to SyncObjectState("b".repeat(64), mapOf("dev_a" to 2))),
        )
        val stateText = SyncJson.json.encodeToString(SyncState.serializer(), state)
        assertEquals(state, SyncJson.json.decodeFromString(SyncState.serializer(), stateText))

        val conflict = SyncConflict(
            projectId = "p_demo",
            objectKind = "draft",
            objectId = "d_demo",
            baseDigest = "a".repeat(64),
            localDigest = "b".repeat(64),
            remoteDigest = "c".repeat(64),
            blocks = listOf(ConflictBlock("b_03", "local", "remote")),
        )
        val conflictText = SyncJson.json.encodeToString(SyncConflict.serializer(), conflict)
        assertEquals(conflict, SyncJson.json.decodeFromString(SyncConflict.serializer(), conflictText))
    }

    @Test
    fun unknownFieldFailsClosed() {
        val text = """{"schema":"nf-device/1","device_id":"dev_a","platform":"windows","created_at":"x","unknown":1}"""
        val failed = runCatching { SyncJson.json.decodeFromString(DeviceInfo.serializer(), text) }
        assertTrue("未知字段必须失败", failed.isFailure)
    }

    @Test
    fun tombstoneAndDeletedDefaults() {
        val obj = SyncObject(kind = "asset", id = "a_x", digest = "d".repeat(64))
        assertFalse(obj.deleted)
        assertNull(obj.prevDigest)
        assertEquals("dev_a", device().deviceId)
    }
}
