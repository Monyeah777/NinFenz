package dev.ninfenz.mobile.ui.screens

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.testTag
import dev.ninfenz.mobile.data.MetaSummary
import dev.ninfenz.mobile.ui.design.NfType
import dev.ninfenz.mobile.ui.theme.NfSpacing

/**
 * Pro/Studio 元能力列表（只读）：Daily 不展示；对象标题来自已安装 spec。
 * 这是 v5 元对象的 Pro 消费面，不在这里编译或执行任何能力。
 */
@Composable
fun MetaPane(objects: List<MetaSummary>, modifier: Modifier = Modifier) {
    Column(
        modifier = modifier.fillMaxWidth().testTag("meta_pane"),
        verticalArrangement = Arrangement.spacedBy(NfSpacing.xs)
    ) {
        if (objects.isEmpty()) {
            Text("—", style = NfType.meta, modifier = Modifier.testTag("meta_empty"))
            return@Column
        }
        objects.forEach { item ->
            Text(
                "${item.kind} · ${item.title} · ${item.id}@${item.version}" + if (item.active) " · active" else "",
                style = NfType.body,
                modifier = Modifier.fillMaxWidth().testTag("meta_item_${item.kind}_${item.id}_${item.version}")
            )
        }
    }
}
