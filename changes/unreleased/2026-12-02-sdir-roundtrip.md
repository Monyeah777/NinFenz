type: test
note: 钉住 SDIR 往返保真（markdown → sdir-import → build-run(md) → markdown）：标题/段落/列表/代码块/引用/行内标记逐字节一致；表格只规范化分隔行（`|---|---|` → `| --- | --- |`），单元格内容不变。这是 App 侧块级编辑的前置条件——SDIR 若不能无损回 Markdown，任何块级编辑都会顺手改样正文。6 条用例（5 个逐字节样例 + 1 个表格规范化口径）
surface: app
