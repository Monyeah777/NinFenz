package dev.ninfenz.mobile.ui.screens

import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.material3.NavigationRail
import androidx.compose.material3.NavigationRailItem
import androidx.compose.material3.Tab
import androidx.compose.material3.TabRow
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.produceState
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.unit.dp
import dev.ninfenz.mobile.R
import dev.ninfenz.mobile.data.JobStore
import dev.ninfenz.mobile.data.LibraryStore
import java.io.File
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext

/** Android 独立工作台：窄屏页签，宽屏左侧导航 + 内容；共享 filesDir/library。 */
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

    @Composable
    fun Page() {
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

    BoxWithConstraints(modifier = Modifier.fillMaxSize()) {
        if (maxWidth >= 840.dp) {
            Row(modifier = Modifier.fillMaxSize()) {
                NavigationRail(modifier = Modifier.fillMaxHeight()) {
                    titles.forEachIndexed { index, title ->
                        NavigationRailItem(
                            selected = tab == index,
                            onClick = { tab = index },
                            icon = { Text("·") },
                            label = { Text(title) }
                        )
                    }
                }
                Box(modifier = Modifier.weight(1f)) { Page() }
            }
        } else {
            Column(modifier = Modifier.fillMaxSize()) {
                TabRow(selectedTabIndex = tab) {
                    titles.forEachIndexed { index, title ->
                        Tab(selected = tab == index, onClick = { tab = index }, text = { Text(title) })
                    }
                }
                Page()
            }
        }
    }
}
