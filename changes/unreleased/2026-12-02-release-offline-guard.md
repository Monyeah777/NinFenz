type: test
note: 「离线」改成可被机器验的判据：release 合并清单不得含 INTERNET 权限（debug 才放开，供本机自动化桥），并断言 main 清单里确实写着 `tools:node="remove"` 把权限钉死——这条注释/声明一旦被删，用例会红而不是等用户发现。顺带记录一条已知限制：OCR 是 Play Core 动态模块（ML Kit 中文模型还要联网下载），侧载 APK 上装不上属预期，已写进真机清单
surface: app/tests
