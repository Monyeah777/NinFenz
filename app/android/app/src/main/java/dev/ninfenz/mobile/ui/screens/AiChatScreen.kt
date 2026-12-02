package dev.ninfenz.mobile.ui.screens

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.input.PasswordVisualTransformation
import dev.ninfenz.mobile.R
import dev.ninfenz.mobile.data.AiClient
import dev.ninfenz.mobile.data.AiConfig
import dev.ninfenz.mobile.data.AiConfigStore
import dev.ninfenz.mobile.data.AiMessage
import dev.ninfenz.mobile.ui.theme.NfSpacing
import dev.ninfenz.mobile.ui.design.NfType
import kotlinx.coroutines.launch

/**
 * AI 对话（**只在 online 变体出现**）。
 *
 * 取舍：端点/模型/密钥由用户自己填，应用不内置任何厂商、不发遥测；密钥只存本机私有目录。
 */
@Composable
fun AiChatScreen(onClose: () -> Unit) {
    val context = LocalContext.current
    val store = remember { AiConfigStore(context) }
    var config by remember { mutableStateOf(store.load()) }
    var draft by remember { mutableStateOf("") }
    var busy by remember { mutableStateOf(false) }
    var error by remember { mutableStateOf<String?>(null) }
    var tested by remember { mutableStateOf(false) }
    var messages by remember { mutableStateOf(listOf<AiMessage>()) }
    val scope = rememberCoroutineScope()
    val listState = rememberLazyListState()

    Surface(color = MaterialTheme.colorScheme.background, modifier = Modifier.fillMaxSize()) {
        Column(
            modifier = Modifier.fillMaxSize().statusBarsPadding().navigationBarsPadding().imePadding()
        ) {
            Row(
                modifier = Modifier.fillMaxWidth().padding(horizontal = NfSpacing.page, vertical = NfSpacing.s),
                verticalAlignment = Alignment.CenterVertically
            ) {
                Text(stringResource(R.string.ai_title), style = NfType.screenTitle, modifier = Modifier.weight(1f))
                TextButton(onClick = onClose) { Text(stringResource(R.string.ai_close)) }
            }

            if (!config.isConfigured) {
                AiConfigForm(
                    config = config,
                    onConfig = { config = it },
                    onSave = { store.save(config) },
                    onTest = { cfg ->
                        busy = true
                        error = null
                        tested = false
                        scope.launch {
                            val result = AiClient().chat(cfg, listOf(AiMessage("user", "ping")))
                            busy = false
                            result
                                .onSuccess { reply -> tested = true; error = context.getString(R.string.ai_test_ok, reply.take(120)) }
                                .onFailure { error = it.message }
                        }
                    },
                    busy = busy,
                    hint = error,
                    hintOk = tested
                )
            } else {
                LazyColumn(
                    state = listState,
                    modifier = Modifier.weight(1f).fillMaxWidth().padding(horizontal = NfSpacing.page),
                    verticalArrangement = Arrangement.spacedBy(NfSpacing.s)
                ) {
                    items(messages) { message ->
                        val mine = message.role == "user"
                        Box(
                            modifier = Modifier.fillMaxWidth(),
                            contentAlignment = if (mine) Alignment.CenterEnd else Alignment.CenterStart
                        ) {
                            Text(
                                message.content,
                                style = NfType.body,
                                modifier = Modifier
                                    .background(
                                        if (mine) MaterialTheme.colorScheme.primaryContainer
                                        else MaterialTheme.colorScheme.surfaceVariant
                                    )
                                    .padding(NfSpacing.s)
                            )
                        }
                    }
                }
                error?.let {
                    Text(
                        it,
                        style = NfType.meta,
                        color = MaterialTheme.colorScheme.error,
                        modifier = Modifier.padding(horizontal = NfSpacing.page)
                    )
                }
                Row(
                    modifier = Modifier.fillMaxWidth().padding(NfSpacing.page),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(NfSpacing.s)
                ) {
                    OutlinedTextField(
                        value = draft,
                        onValueChange = { draft = it },
                        label = { Text(stringResource(R.string.ai_input_label)) },
                        modifier = Modifier.weight(1f),
                        maxLines = 4
                    )
                    if (busy) {
                        CircularProgressIndicator(modifier = Modifier.padding(NfSpacing.s))
                    } else {
                        OutlinedButton(
                            enabled = draft.isNotBlank(),
                            onClick = {
                                val text = draft.trim()
                                if (text.isEmpty()) return@OutlinedButton
                                draft = ""
                                error = null
                                busy = true
                                val next = messages + AiMessage("user", text)
                                messages = next
                                scope.launch {
                                    val result = AiClient().chat(config, next)
                                    busy = false
                                    result
                                        .onSuccess { reply -> messages = messages + AiMessage("assistant", reply) }
                                        .onFailure { error = it.message }
                                }
                            }
                        ) { Text(stringResource(R.string.ai_send)) }
                    }
                }
                TextButton(
                    onClick = { store.clear(); config = AiConfig() },
                    modifier = Modifier.padding(start = NfSpacing.page, bottom = NfSpacing.s)
                ) { Text(stringResource(R.string.ai_reset_config)) }
            }
        }
    }
}

@Composable
private fun AiConfigForm(
    config: AiConfig,
    onConfig: (AiConfig) -> Unit,
    onSave: () -> Unit,
    onTest: (AiConfig) -> Unit,
    busy: Boolean,
    hint: String?,
    hintOk: Boolean
) {
    Column(
        modifier = Modifier.fillMaxSize().padding(horizontal = NfSpacing.page),
        verticalArrangement = Arrangement.spacedBy(NfSpacing.s)
    ) {
        Text(stringResource(R.string.ai_config_hint), style = NfType.meta)
        OutlinedTextField(
            value = config.endpoint,
            onValueChange = { onConfig(config.copy(endpoint = it)) },
            label = { Text(stringResource(R.string.ai_endpoint)) },
            singleLine = true,
            modifier = Modifier.fillMaxWidth()
        )
        OutlinedTextField(
            value = config.model,
            onValueChange = { onConfig(config.copy(model = it)) },
            label = { Text(stringResource(R.string.ai_model)) },
            singleLine = true,
            modifier = Modifier.fillMaxWidth()
        )
        OutlinedTextField(
            value = config.apiKey,
            onValueChange = { onConfig(config.copy(apiKey = it)) },
            label = { Text(stringResource(R.string.ai_api_key)) },
            singleLine = true,
            visualTransformation = PasswordVisualTransformation(),
            modifier = Modifier.fillMaxWidth()
        )
        Text(stringResource(R.string.ai_key_note), style = NfType.meta)
        hint?.let {
            Text(
                it,
                style = NfType.meta,
                color = if (hintOk) MaterialTheme.colorScheme.primary else MaterialTheme.colorScheme.error
            )
        }
        Row(horizontalArrangement = Arrangement.spacedBy(NfSpacing.s), modifier = Modifier.fillMaxWidth()) {
            OutlinedButton(
                enabled = config.isConfigured && !busy,
                onClick = { onTest(config) },
                modifier = Modifier.weight(1f)
            ) { Text(stringResource(R.string.ai_test)) }
            OutlinedButton(
                enabled = config.isConfigured,
                onClick = onSave,
                modifier = Modifier.weight(1f)
            ) { Text(stringResource(R.string.ai_save)) }
        }
    }
}
