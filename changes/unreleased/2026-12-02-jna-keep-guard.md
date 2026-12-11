type: test
note: release 混淆的静态判据（只在发布包才会出现的问题）：核心桥走 JNA，函数按名字从 .so 找——R8 若把 `CoreNativeLib` 或其方法改名，debug 全绿、release 一调核心就 NF-E-005。新增 2 条判据：mapping.txt 里 JNA 接口必须**同名**、`CoreBridgeNative` 必须存在（keep 规则被删/被改会红）。实测当前 mapping 里接口保持原名，安全。未生成 mapping 时跳过
surface: app/tests
