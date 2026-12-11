type: test
note: 给对外导出的分享入口补解析判据（`ShareReceiverActivity` 吃的是任意 App 的 Intent，此前 `SharePayloadParser` 零测试）：纯文本/文本+URI/SEND_MULTIPLE 多文件/空白文本不算条目/VIEW 只带 URI/PROCESS_TEXT 保留原文/**未知 action 不许猜**/摘要含类型与 MIME。8 条用例。Android JVM 777 用例 failures=0
surface: app/android
