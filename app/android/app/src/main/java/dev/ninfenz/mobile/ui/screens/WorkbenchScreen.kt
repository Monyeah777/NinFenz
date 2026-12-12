package dev.ninfenz.mobile.ui.screens

import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.material3.Tab
import androidx.compose.material3.TabRow
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.produceState
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.stringResource
import dev.ninfenz.mobile.R
import dev.ninfenz.mobile.data.JobStore
import dev.ninfenz.mobile.data.LibraryStore
import java.io.File
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext

/** Android 独立工作台：资料/证据、装配、Agent、ADE 图四个工作页签，共享同一 filesDir/library。 */
@Composable
fun WorkbenchScreen(
    filesDir: File,
    library: LibraryStore,
    manualMode: Boolean,
    onBack: () -> Unit
) {
    var tab by rememberSaveable { mutableIntStateOf(0) }
    val titles = listOf(
        stringResource(R.string.iade_source_title),
        stringResource(R.string.screen_assembly),
        stringResource(R.string.agent_title),
        stringResource(R.string.workbench_ade),
        stringResource(R.string.nav_deliver),
        stringResource(R.string.workbench_sync)
    )
    Column(modifier = Modifier.fillMaxSize()) {
        TabRow(selectedTabIndex = tab) {
            titles.forEachIndexed { index, title ->
                Tab(
                    selected = tab == index,
                    onClick = { tab = index },
                    text = { Text(title) }
                )
            }
        }
        when (tab) {
            0 -> IadeSourceScreen(filesDir, onBack = onBack)
            1 -> AssemblyScreen(onBack = onBack)
            2 -> AgentScreen(filesDir, onBack = onBack, manualMode = manualMode)
            3 -> GraphScreen(library, onBack = onBack)
            4 -> {
                val recent by produceState(initialValue = emptyList<JobStore.Job>()) {
                    value = withContext(Dispatchers.IO) { JobStore(filesDir).list() }
                }
                ExportCenterScreen(filesDir, onBack = onBack, recentExports = recent)
            }
            else -> PortableScreen(filesDir, onBack = onBack)
        }
    }
}
