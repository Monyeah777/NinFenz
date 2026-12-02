package dev.ninfenz.mobile.ui

import androidx.compose.runtime.Composable
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.ui.res.stringResource
import dev.ninfenz.mobile.R
import dev.ninfenz.mobile.data.DraftStore
import dev.ninfenz.mobile.data.QuickSession
import dev.ninfenz.mobile.ui.screens.QuickScreen
import kotlinx.coroutines.launch

@Composable
internal fun NfQuickDetail(host: NfShellHost) {
    val session = remember { QuickSession(DraftStore(host.context.filesDir)) }
    val state by session.state.collectAsState()
    val scope = rememberCoroutineScope()
    val defaultTitle = stringResource(R.string.quick_default_title)
    QuickScreen(
        state = state,
        onRun = { text -> scope.launch { session.run(defaultTitle, text) } },
        onReset = { session.reset() },
        onOpenReader = { draft ->
            val id = draft["id"]?.toString()?.trim('"')
            if (!id.isNullOrBlank()) host.open(dev.ninfenz.mobile.ui.shell.Detail.Reader(id))
        },
        onBack = { host.back() }
    )
}
