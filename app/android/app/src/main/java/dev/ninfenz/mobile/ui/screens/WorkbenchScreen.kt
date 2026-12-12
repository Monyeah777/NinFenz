package dev.ninfenz.mobile.ui.screens

import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.unit.dp
import dev.ninfenz.mobile.R
import dev.ninfenz.mobile.ui.components.CardBox
import dev.ninfenz.mobile.ui.components.NfScaffold
import dev.ninfenz.mobile.ui.design.NfType

/** Android 独立工作台入口：复用既有 IADE 资料、装配、Agent、ADE 图与交付面。 */
@Composable
fun WorkbenchScreen(
    onBack: () -> Unit,
    onSources: () -> Unit,
    onAssembly: () -> Unit,
    onAgent: () -> Unit,
    onGraph: () -> Unit,
    onDelivery: () -> Unit
) {
    NfScaffold(title = stringResource(R.string.workbench_title), onBack = onBack) {
        CardBox(title = stringResource(R.string.workbench_sources)) {
            Text(stringResource(R.string.workbench_sources_body), style = NfType.secondary)
            OutlinedButton(
                modifier = Modifier.fillMaxWidth().height(44.dp),
                onClick = onSources
            ) { Text(stringResource(R.string.iade_source_title)) }
        }
        CardBox(title = stringResource(R.string.workbench_assemble)) {
            Text(stringResource(R.string.workbench_assemble_body), style = NfType.secondary)
            OutlinedButton(
                modifier = Modifier.fillMaxWidth().height(44.dp),
                onClick = onAssembly
            ) { Text(stringResource(R.string.screen_assembly)) }
        }
        CardBox(title = stringResource(R.string.workbench_agent)) {
            Text(stringResource(R.string.workbench_agent_body), style = NfType.secondary)
            OutlinedButton(
                modifier = Modifier.fillMaxWidth().height(44.dp),
                onClick = onAgent
            ) { Text(stringResource(R.string.agent_title)) }
        }
        CardBox(title = stringResource(R.string.workbench_ade)) {
            Text(stringResource(R.string.workbench_ade_body), style = NfType.secondary)
            OutlinedButton(
                modifier = Modifier.fillMaxWidth().height(44.dp),
                onClick = onGraph
            ) { Text(stringResource(R.string.workbench_ade)) }
        }
        CardBox(title = stringResource(R.string.workbench_delivery)) {
            Text(stringResource(R.string.workbench_delivery_body), style = NfType.secondary)
            OutlinedButton(
                modifier = Modifier.fillMaxWidth().height(44.dp),
                onClick = onDelivery
            ) { Text(stringResource(R.string.nav_deliver)) }
        }
    }
}
