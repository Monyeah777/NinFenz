type: fix
note: 草稿自动保存的去重：状态一变就触发 + 500ms 防抖，连续编辑会把整份草稿（含 plan 与 `.bak` 副本）重复写多遍——写放大约 2×N。现在 `DeliveryDraftStore` 记住上次写入内容的摘要，同内容直接跳过（文件不在时仍写）；`clear` 同时清摘要。补 2 条用例（同内容不重写且 mtime 不变 / 内容变了必须重写）。Android JVM 813 用例 failures=0
surface: app/android
