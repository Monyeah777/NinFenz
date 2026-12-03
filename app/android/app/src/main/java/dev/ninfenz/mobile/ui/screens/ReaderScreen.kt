package dev.ninfenz.mobile.ui.screens

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.size
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.KeyboardArrowDown
import androidx.compose.material.icons.filled.KeyboardArrowUp
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.unit.dp
import dev.ninfenz.mobile.R
import dev.ninfenz.mobile.data.ReaderState
import dev.ninfenz.mobile.ui.components.MarkdownPreview
import dev.ninfenz.mobile.ui.components.NfScaffold
import dev.ninfenz.mobile.ui.design.NfType
import dev.ninfenz.mobile.ui.theme.NfSpacing

/** 阅读模式：Markdown 只读 + 字号；进度/主题由调用方持久化。 */
@Composable
fun ReaderScreen(
    markdown: String,
    state: ReaderState,
    onFontScale: (Int) -> Unit,
    onEdit: (() -> Unit)? = null,
    onBack: () -> Unit
) {
    NfScaffold(
        title = stringResource(R.string.reader_title),
        onBack = onBack,
        actions = {
            if (onEdit != null) {
                TextButton(onClick = onEdit, modifier = Modifier.heightIn(min = 48.dp)) {
                    Text(stringResource(R.string.editor_title))
                }
            }
            IconButton(onClick = { onFontScale((state.fontScale - 10).coerceAtLeast(80)) }, modifier = Modifier.size(48.dp)) {
                Icon(Icons.Filled.KeyboardArrowDown, contentDescription = stringResource(R.string.reader_font_smaller))
            }
            IconButton(onClick = { onFontScale((state.fontScale + 10).coerceAtMost(200)) }, modifier = Modifier.size(48.dp)) {
                Icon(Icons.Filled.KeyboardArrowUp, contentDescription = stringResource(R.string.reader_font_larger))
            }
        }
    ) { padding ->
        Column(
            modifier = Modifier.fillMaxSize().padding(padding).padding(NfSpacing.page),
            verticalArrangement = Arrangement.spacedBy(NfSpacing.m)
        ) {
            Text(
                stringResource(R.string.reader_progress, state.percent, state.fontScale),
                style = NfType.meta
            )
            MarkdownPreview(markdown = markdown, modifier = Modifier.fillMaxWidth())
        }
    }
}
