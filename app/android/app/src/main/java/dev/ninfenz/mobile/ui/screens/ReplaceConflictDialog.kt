package dev.ninfenz.mobile.ui.screens

import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.Modifier
import dev.ninfenz.mobile.R
import dev.ninfenz.mobile.model.PendingReplace

/**
 * 替换冲突裁决（C3）：两边的步都被改过时，问人「采用重编译结果」还是「保留人工改动」。
 *
 * 不做「自动选一个」——这正是 [NF-ASM-014] 要防的事。裁决按整组生效（一次替换里冲突的步
 * 通常是同一批下游），要逐步选等真实用户提需求再说。
 */
@Composable
internal fun ReplaceConflictDialog(
    pending: PendingReplace,
    onDecide: (Boolean) -> Unit,
    onDismiss: () -> Unit
) {
    AlertDialog(
        onDismissRequest = onDismiss,
        modifier = Modifier.testTag("replace-conflict-dialog"),
        title = { Text(stringResource(R.string.replace_conflict_title)) },
        text = {
            Text(
                stringResource(
                    R.string.replace_conflict_body,
                    pending.candidateTitle,
                    pending.conflicts.joinToString("、")
                )
            )
        },
        confirmButton = {
            TextButton(onClick = { onDecide(true) }, modifier = Modifier.testTag("replace-take-new")) {
                Text(stringResource(R.string.replace_conflict_take_new))
            }
        },
        dismissButton = {
            TextButton(onClick = { onDecide(false) }, modifier = Modifier.testTag("replace-keep-mine")) {
                Text(stringResource(R.string.replace_conflict_keep_mine))
            }
        }
    )
}
