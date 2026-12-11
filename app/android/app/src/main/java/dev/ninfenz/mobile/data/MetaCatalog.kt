package dev.ninfenz.mobile.data

/** Pro/Studio 元能力列表的纯数据投影；Daily 不展示。 */
data class MetaSummary(
    val kind: String,
    val id: String,
    val version: String,
    val title: String,
    val active: Boolean
)

object MetaCatalog {
    fun summaries(registry: MetaRegistry, kind: String? = null): List<MetaSummary> {
        val snapshot = registry.load()
        val active = snapshot.active
        return snapshot.objects
            .filter { kind == null || it.kind == kind }
            .map {
                MetaSummary(
                    kind = it.kind,
                    id = it.id,
                    version = it.version,
                    title = (it.spec["title"] as? kotlinx.serialization.json.JsonPrimitive)?.content ?: it.id,
                    active = active["${it.kind}/${it.id}"] == it.version
                )
            }
            .sortedWith(compareBy({ it.kind }, { it.id }, { it.version }))
    }

    fun counts(registry: MetaRegistry): Map<String, Int> =
        summaries(registry).groupingBy { it.kind }.eachCount().toSortedMap()

    fun dailyBlocks(registry: MetaRegistry): List<MetaSummary> = summaries(registry, "block").filter { it.active }

    fun proObjects(registry: MetaRegistry): List<MetaSummary> = summaries(registry)
}
