package dev.ninfenz.mobile.ui.screens

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.remember
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.res.stringResource
import androidx.compose.foundation.clickable
import dev.ninfenz.mobile.R
import dev.ninfenz.mobile.model.AssemblyPlan
import dev.ninfenz.mobile.model.PlanStepCard
import dev.ninfenz.mobile.model.PlanStepCards
import dev.ninfenz.mobile.ui.components.NfCard
import dev.ninfenz.mobile.ui.components.NfSectionHeader
import dev.ninfenz.mobile.ui.design.NfType
import dev.ninfenz.mobile.ui.theme.NfSpacing

/**
 * 计划步骤卡（C3）：每步显示 id、模块/执行器、摘要前 8 位、gate 提示。
 *
 * 深度开关（paragraph/slot）先在这里说清楚——执行器会 fail-closed（NF-ASM-013），
 * 让用户点完编译才发现被拒是体验问题，也是契约问题。
 */
@Composable
internal fun DeliveryStepCardsSection(
    plan: AssemblyPlan,
    onSelectStep: (String) -> Unit = {},
    selectedStep: String? = null
) {
    val cards = remember(plan) { PlanStepCards.of(plan) }
    NfSectionHeader(stringResource(R.string.plan_steps_title))
    if (PlanStepCards.deepGranularityRequested(plan)) {
        Text(
            stringResource(R.string.plan_steps_deep_granularity),
            style = NfType.meta,
            color = MaterialTheme.colorScheme.error,
            modifier = Modifier.padding(horizontal = NfSpacing.page)
        )
    }
    if (cards.isEmpty()) {
        Text(
            stringResource(R.string.plan_steps_empty),
            style = NfType.meta,
            modifier = Modifier.padding(horizontal = NfSpacing.page)
        )
        return
    }
    Column(
        verticalArrangement = Arrangement.spacedBy(NfSpacing.xs),
        modifier = Modifier.padding(horizontal = NfSpacing.page)
    ) {
        cards.forEach { card ->
            StepCard(card, onSelectStep, selected = card.id == selectedStep)
        }
    }
}

@Composable
private fun StepCard(card: PlanStepCard, onSelect: (String) -> Unit, selected: Boolean = false) {
    NfCard(
        modifier = Modifier
            .testTag("plan-step-" + card.id)
            .clickable { onSelect(card.id) }
    ) {
        Row {
            Text(
                card.id,
                style = NfType.itemTitle,
                color = if (selected) MaterialTheme.colorScheme.primary else MaterialTheme.colorScheme.onSurface
            )
            Column(modifier = Modifier.padding(start = NfSpacing.s)) {
                Text(card.label, style = NfType.itemTitle)
                Text(
                    if (card.digestShort.isEmpty()) {
                        stringResource(R.string.plan_steps_digest_derived)
                    } else {
                        stringResource(R.string.plan_steps_digest, card.digestShort)
                    },
                    style = NfType.meta
                )
                card.gatePrompt?.let { prompt ->
                    Text(
                        stringResource(R.string.plan_steps_gate_hint, prompt),
                        style = NfType.meta,
                        color = MaterialTheme.colorScheme.primary
                    )
                }
            }
        }
    }
}
