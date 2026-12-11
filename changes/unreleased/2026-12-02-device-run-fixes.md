type: fix
note: 真机验收（PLF110 / Android 16）跑出的两个真问题：①**导出全部的清单被覆盖**——核心每次导出都写同名 manifest.json，多格式同目录时只剩最后一份（实测 8 个产物、清单只有 result.skill.zip）。改为每格式导出到子目录保留各自 manifest、产物 flatten 回批目录，并新增 `nf-batch-manifest/1` 整批清单（逐文件 sha256+bytes）；真机复验：batch-manifest 列出 8 件、per-format manifest 仍在子目录。②**打包的 .so 过期**——jniLibs 停在 11-30，而当晚新增 op 都在 12-01 之后，装机后能力闸 fail-closed 只报 NF-E-005；已重交叉编译 arm64/x86_64 并补判据：`test_native_lib_freshness.py` 断言 .so 不早于核心源码（jniLibs 缺失时跳过）。另记：升级安装（旧数据在）不会补装 creator-pack，首启（清数据）才装 1.2.0
surface: app/android
