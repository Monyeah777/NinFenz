type: fix
note: 修一个能冻住导入流程的性能坑：`HtmlImporter.toMarkdown` 用多遍正则转 Markdown，在「大量未闭合标签」的病理输入上退化成 O(n²)——实测 2 万个 `<b>` 4.1s、1 万个 `<script>` 4.1s（手机上只会更慢，且这是分享入口，输入来自任意来源）。改为超过 8000 个标签即走**单遍纯文本快路径**（删标签、跳过 script/style 内容、解码实体），宁可少保留格式也不卡死；正常页面仍走格式保留那条路（有用例钉住 `# 标题`/链接仍保留）。补 7 条病理输入用例（未闭合 a/b/注释/script、2 万段落、嵌套表格、正常页面）。修后：4.1s → 0.003s / 0.03s。Android JVM 796 用例 failures=0
surface: app/android
