type: test
note: APK 内容核验：离线构建 `:app:assembleDebug` 成功（30.6MB / 334 条目），并新增 3 条判据——APK 内随包图必须是 graph/2 且 gate 带 prompt、APK 内 nf-pack.json 的 tree 必须与源码 assets 完全一致（同源，防发旧包）、原生核心 .so（arm64-v8a/x86_64）与错误码目录必须都在。APK 未构建时用例跳过，不伪造"验证过"。HARNESS 补 APK 证据段
surface: app/tests
