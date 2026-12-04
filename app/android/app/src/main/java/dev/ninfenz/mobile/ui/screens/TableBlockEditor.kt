package dev.ninfenz.mobile.ui.screens

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import dev.ninfenz.mobile.R
import dev.ninfenz.mobile.data.MarkdownTable
import dev.ninfenz.mobile.data.TableGrid
import dev.ninfenz.mobile.ui.design.NfType
import dev.ninfenz.mobile.ui.theme.NfSpacing

/**
 * A4 表格块专用控件：按网格编辑单元格，改动经 [MarkdownTable.render] 写回块文本。
 *
 * 仍以 markdown 表格文本为唯一真源（不新增 schema 字段）；格式坏掉时由调用方回退原始文本框。
 */
@Composable
internal fun TableBlockEditor(
    grid: TableGrid,
    onChange: (TableGrid) -> Unit,
    modifier: Modifier = Modifier
) {
    val cellStyle = TextStyle(fontSize = 13.sp)
    Column(
        modifier = modifier.fillMaxWidth().testTag("table_editor"),
        verticalArrangement = Arrangement.spacedBy(NfSpacing.xs)
    ) {
        for (row in 0..grid.rowsCount) {
            Row(
                modifier = Modifier.fillMaxWidth().testTag("table_row_$row"),
                horizontalArrangement = Arrangement.spacedBy(NfSpacing.xs)
            ) {
                for (column in 0 until grid.columns) {
                    val value = grid.rowValues(row).getOrNull(column).orEmpty()
                    OutlinedTextField(
                        value = value,
                        onValueChange = { next -> onChange(grid.withCell(row, column, next)) },
                        modifier = Modifier
                            .weight(1f)
                            .testTag("table_cell_${row}_$column"),
                        textStyle = cellStyle,
                        singleLine = true,
                        placeholder = {
                            Text(
                                stringResource(
                                    if (row == 0) R.string.table_cell_header else R.string.table_cell_body
                                ),
                                style = NfType.meta
                            )
                        }
                    )
                }
            }
        }
        Row(horizontalArrangement = Arrangement.spacedBy(NfSpacing.xs)) {
            TextButton(
                onClick = { onChange(grid.addRow()) },
                enabled = grid.rowsCount < MarkdownTable.MAX_ROWS,
                modifier = Modifier.heightIn(min = 48.dp).testTag("table_add_row")
            ) { Text(stringResource(R.string.table_add_row)) }
            TextButton(
                onClick = { onChange(grid.removeRow()) },
                enabled = grid.rowsCount > 0,
                modifier = Modifier.heightIn(min = 48.dp).testTag("table_remove_row")
            ) { Text(stringResource(R.string.table_remove_row)) }
            TextButton(
                onClick = { onChange(grid.addColumn()) },
                enabled = grid.columns < MarkdownTable.MAX_COLS,
                modifier = Modifier.heightIn(min = 48.dp).testTag("table_add_column")
            ) { Text(stringResource(R.string.table_add_column)) }
            TextButton(
                onClick = { onChange(grid.removeColumn()) },
                enabled = grid.columns > 1,
                modifier = Modifier.heightIn(min = 48.dp).testTag("table_remove_column")
            ) { Text(stringResource(R.string.table_remove_column)) }
        }
        Text(
            stringResource(R.string.table_editor_hint),
            style = NfType.meta,
            color = MaterialTheme.colorScheme.onSurfaceVariant
        )
    }
}
