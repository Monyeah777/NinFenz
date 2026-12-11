package dev.ninfenz.mobile.ui.screens

import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.unit.dp
import dev.ninfenz.mobile.R
import dev.ninfenz.mobile.data.GuideCard
import dev.ninfenz.mobile.data.GuideScene
import dev.ninfenz.mobile.data.NextBestAction
import dev.ninfenz.mobile.ui.components.CardBox
import dev.ninfenz.mobile.ui.components.Notice
import dev.ninfenz.mobile.ui.components.Tone
import dev.ninfenz.mobile.ui.design.NfType
import dev.ninfenz.mobile.ui.theme.NfSpacing

/**
 * C10 引导式写作面板：问题卡 + 示例 + 一句可插入的开头。
 * 规则生成、不联网；用户随时可以切走，不阻塞正文编辑。
 */
@Composable
internal fun GuidePane(
    cards: List<GuideCard>,
    notice: String? = null,
    error: String? = null,
    onInsert: (String) -> Unit = {},
    opens: Int = 0,
    inserts: Int = 0,
    onDisable: (() -> Unit)? = null,
    nextBest: NextBestAction? = null,
    scene: GuideScene = GuideScene.GENERAL,
    onSceneChange: (GuideScene) -> Unit = {},
) {
    Column(
        modifier = Modifier
            .fillMaxWidth()
            .verticalScroll(rememberScrollState())
            .padding(horizontal = NfSpacing.page, vertical = NfSpacing.m)
            .testTag("guide_pane"),
        verticalArrangement = Arrangement.spacedBy(NfSpacing.s)
    ) {
        Text(stringResource(R.string.guide_hint), style = NfType.meta)
        androidx.compose.foundation.layout.Row(
            modifier = Modifier
                .fillMaxWidth()
                .horizontalScroll(rememberScrollState()),
            horizontalArrangement = Arrangement.spacedBy(NfSpacing.xs)
        ) {
            GuideScene.entries.forEach { candidate ->
                androidx.compose.material3.FilterChip(
                    selected = candidate == scene,
                    onClick = { onSceneChange(candidate) },
                    label = { Text(stringResource(candidate.labelRes)) },
                    modifier = Modifier.heightIn(min = 48.dp).testTag("guide_scene_" + candidate.key)
                )
            }
        }
        if (opens > 0 || inserts > 0) {
            Text(
                stringResource(R.string.guide_stats, opens, inserts),
                style = NfType.meta,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
                modifier = Modifier.testTag("guide_stats")
            )
        }
        if (onDisable != null) {
            TextButton(
                onClick = onDisable,
                modifier = Modifier.heightIn(min = 48.dp).testTag("guide_disable")
            ) { Text(stringResource(R.string.guide_disable)) }
        }
        error?.let { Notice(it, Tone.ERROR) }
        notice?.let { Notice(it, Tone.INFO) }
        if (nextBest != null) {
            CardBox(title = stringResource(R.string.guide_next_best_title)) {
                Text(nextBest.reason, style = NfType.meta, modifier = Modifier.testTag("guide_next_best"))
            }
        }
        cards.forEach { card ->
            CardBox(title = card.question) {
                Text(card.example, style = NfType.meta)
                Button(
                    onClick = { onInsert(card.nextSentence) },
                    modifier = Modifier.fillMaxWidth().padding(top = NfSpacing.xs)
                ) { Text(stringResource(R.string.guide_use)) }
            }
        }
    }
}
