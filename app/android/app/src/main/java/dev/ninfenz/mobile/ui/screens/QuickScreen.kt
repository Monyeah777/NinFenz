package dev.ninfenz.mobile.ui.screens

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.Button
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import androidx.compose.ui.res.stringResource
import dev.ninfenz.mobile.R
import dev.ninfenz.mobile.data.QuickState
import dev.ninfenz.mobile.ui.components.MarkdownPreview
import dev.ninfenz.mobile.ui.components.NfScaffold
import dev.ninfenz.mobile.ui.design.NfType
import dev.ninfenz.mobile.ui.theme.NfSpacing

/** Quick：素材 → 草稿 → Markdown；无 AI、离线。路由接线下一波。 */
@Composable
fun QuickScreen(
    state: QuickState,
    onRun: (String) -> Unit,
    onReset: () -> Unit,
    onOpenReader: (kotlinx.serialization.json.JsonObject) -> Unit = {},
    onBack: () -> Unit
) {
    var text by rememberSaveable { mutableStateOf("") }
    NfScaffold(title = stringResource(R.string.quick_title), onBack = onBack) { padding ->
        Column(
            modifier = Modifier
                .fillMaxSize()
                .padding(padding)
                .padding(NfSpacing.page),
            verticalArrangement = Arrangement.spacedBy(NfSpacing.m)
        ) {
            when (state) {
                is QuickState.Idle, is QuickState.Running -> {
                    Text(stringResource(R.string.quick_hint), style = NfType.meta)
                    OutlinedTextField(
                        value = text,
                        onValueChange = { text = it },
                        modifier = Modifier.fillMaxWidth(),
                        label = { Text(stringResource(R.string.quick_input)) },
                        minLines = 6
                    )
                    Button(
                        onClick = { onRun(text) },
                        enabled = text.isNotBlank() && state !is QuickState.Running,
                        modifier = Modifier.fillMaxWidth().height(48.dp)
                    ) { Text(stringResource(if (state is QuickState.Running) R.string.quick_running else R.string.quick_run)) }
                    if (state is QuickState.Running) CircularProgressIndicator()
                }
                is QuickState.Done -> {
                    Text(stringResource(R.string.quick_done), style = NfType.meta)
                    MarkdownPreview(markdown = state.markdown, modifier = Modifier.fillMaxWidth())
                    Button(onClick = { onOpenReader(state.draft) }, modifier = Modifier.fillMaxWidth().height(48.dp)) {
                        Text(stringResource(R.string.reader_title))
                    }
                    Button(onClick = onReset, modifier = Modifier.fillMaxWidth().height(48.dp)) {
                        Text(stringResource(R.string.quick_again))
                    }
                }
                is QuickState.Failed -> {
                    Text(stringResource(R.string.quick_failed) + "：" + state.message, style = NfType.meta)
                    Button(onClick = onReset, modifier = Modifier.fillMaxWidth().height(48.dp)) {
                        Text(stringResource(R.string.quick_again))
                    }
                }
            }
        }
    }
}
