package dev.ninfenz.mobile.model

/** A8 章节/槽位/约束的可视化编辑操作：纯函数，全部返回新 MdSpec，不改入参。 */
object SpecEdit {
    fun setSectionTitle(spec: MdSpec, sectionId: String, title: String): MdSpec =
        spec.copy(sections = spec.sections.map { if (it.id == sectionId) it.copy(title = title) else it })

    fun setSectionRequired(spec: MdSpec, sectionId: String, required: Boolean): MdSpec =
        spec.copy(sections = spec.sections.map { if (it.id == sectionId) it.copy(required = required) else it })

    fun addSection(spec: MdSpec): MdSpec {
        val id = nextId("SEC-", spec.sections.map { it.id }, width = 2)
        return spec.copy(
            sections = spec.sections + SpecSection(
                id = id,
                title = "新章节",
                order = spec.sections.size + 1,
                required = true,
                slots = emptyList()
            )
        )
    }

    /** 只允许删空章节：有槽位时返回 null（避免槽位悬空，UI 提示先移走/删槽位）。 */
    fun removeSection(spec: MdSpec, sectionId: String): MdSpec? {
        val section = spec.sections.firstOrNull { it.id == sectionId } ?: return null
        if (section.slots.isNotEmpty()) return null
        return spec.copy(
            sections = reindex(spec.sections.filterNot { it.id == sectionId }.sortedBy { it.order })
        )
    }

    fun moveSection(spec: MdSpec, sectionId: String, delta: Int): MdSpec {
        val ordered = spec.sections.sortedBy { it.order }.toMutableList()
        val index = ordered.indexOfFirst { it.id == sectionId }
        if (index < 0) return spec
        val target = (index + delta).coerceIn(0, ordered.lastIndex)
        if (target == index) return spec
        val item = ordered.removeAt(index)
        ordered.add(target, item)
        return spec.copy(sections = reindex(ordered))
    }

    fun addSlot(spec: MdSpec, sectionId: String, kind: String = "text"): MdSpec? {
        val section = spec.sections.firstOrNull { it.id == sectionId } ?: return null
        val id = nextId("SLT-", spec.slots.map { it.id }, width = 2)
        val slot = SpecSlot(
            id = id,
            name = "新槽位",
            section = section.id,
            kind = kind,
            required = false,
            maxChars = 200
        )
        return spec.copy(
            slots = spec.slots + slot,
            sections = spec.sections.map {
                if (it.id == section.id) it.copy(slots = it.slots + id) else it
            }
        )
    }

    fun removeSlot(spec: MdSpec, slotId: String): MdSpec = spec.copy(
        slots = spec.slots.filterNot { it.id == slotId },
        sections = spec.sections.map { it.copy(slots = it.slots.filterNot { id -> id == slotId }) }
    )

    /** 把槽位移动到另一章节：两侧（slot.section 与 section.slots）一起对齐。 */
    fun assignSlot(spec: MdSpec, slotId: String, sectionId: String): MdSpec? {
        if (spec.sections.none { it.id == sectionId }) return null
        if (spec.slots.none { it.id == slotId }) return null
        return spec.copy(
            slots = spec.slots.map { if (it.id == slotId) it.copy(section = sectionId) else it },
            sections = spec.sections.map { section ->
                val without = section.slots.filterNot { it == slotId }
                if (section.id == sectionId) section.copy(slots = without + slotId) else section.copy(slots = without)
            }
        )
    }

    fun setSlotName(spec: MdSpec, slotId: String, name: String): MdSpec =
        spec.copy(slots = spec.slots.map { if (it.id == slotId) it.copy(name = name) else it })

    fun setSlotKind(spec: MdSpec, slotId: String, kind: String): MdSpec =
        spec.copy(slots = spec.slots.map { if (it.id == slotId) it.copy(kind = kind) else it })

    fun setSlotRequired(spec: MdSpec, slotId: String, required: Boolean): MdSpec =
        spec.copy(slots = spec.slots.map { if (it.id == slotId) it.copy(required = required) else it })

    fun setSlotBounds(spec: MdSpec, slotId: String, minChars: Int?, maxChars: Int?): MdSpec =
        spec.copy(slots = spec.slots.map {
            if (it.id != slotId) {
                it
            } else {
                it.copy(
                    minChars = minChars?.coerceAtLeast(0),
                    maxChars = maxChars?.coerceAtLeast(1)
                )
            }
        })

    fun setSlotPattern(spec: MdSpec, slotId: String, pattern: String?): MdSpec =
        spec.copy(slots = spec.slots.map {
            if (it.id == slotId) it.copy(pattern = pattern?.takeIf { value -> value.isNotBlank() }) else it
        })

    /** 按传入列表顺序重排 order（1..n）；调用方负责先把列表排成目标顺序。 */
    private fun reindex(sections: List<SpecSection>): List<SpecSection> =
        sections.mapIndexed { index, section -> section.copy(order = index + 1) }

    private fun nextId(prefix: String, existing: List<String>, width: Int): String {
        val used = existing.mapNotNull { it.removePrefix(prefix).toIntOrNull() }.toSet()
        var n = 1
        while (n in used) n++
        return prefix + n.toString().padStart(width, '0')
    }
}
