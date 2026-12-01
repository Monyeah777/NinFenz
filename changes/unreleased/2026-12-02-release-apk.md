type: test
note: release 包（R8 后）核验：`assembleRelease` 成功，`app-release-unsigned.apk` 18.5MB / 277 条目 / 单 dex（debug 30.6MB），arm64+x86_64、graph/2 随包与 8 个模块、错误码目录均在，mapping.txt 68.9MB；aapt2 badging 实测 versionCode=12 / 0.4.0-preview.1 / minSdk26 / targetSdk36 / **仅 1 个权限（无 INTERNET）**。新增 3 条判据（版本与 build.gradle 一致 / 随包与 dex / R8 真跑过有 mapping），未构建时跳过。HARNESS 补 release 核验段并写明「R8 是否裁掉运行期必需类只有真机能验」
surface: app/tests
