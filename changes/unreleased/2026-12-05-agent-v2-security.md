type: fix
surface: app/android
note: D1 v2 注入与路径防护——导入内容进 prompt 前统一 `<data>` 包裹并经 D6 指令扫描（命中用清理文本）；工具宿主对 draft_id 做名称字符白名单（挡 `..`/分隔符/绝对路径），非法在调 core 前即拒；新增 Agent 安全负例（路径穿越/内容注入/伪造 risk/审批 deny 压制）与 Python 注入用例（内容不改计划、Daily 不越权）
