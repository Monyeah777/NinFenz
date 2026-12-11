# ADR-APP-017：同步 v1 = 显式同步包 + 用户自有文件夹；不自建云/不做实时协作

| 项 | 值 |
|---|---|
| 编号 | ADR-APP-017 |
| 状态 | accepted |
| 日期 | 2026-12-07 |
| 范围 | Android / Windows / macOS 双端互通 |
| 上位 | `STRATEGY.md`（离线/无账号）、ADR-APP-001/003 |

## 背景

当前只有 `portable-export/import` 一次性搬运，不是同步；没有设备 ID、基线、墓碑、冲突。用户要求双端互通，但产品定位是本地优先、无账号、无遥测。

## 决策

1. v1 采用显式同步包：`nf-sync-bundle/1` + `nf-sync-state/1` + `nf-device/1` + `nf-conflict/1`；用户导出/导入，不自建服务器。
2. 传输由用户自有文件夹（OneDrive/Dropbox/iCloud/Syncthing）承担；应用只读写用户指定目录。
3. 合并为三方（base/local/remote）+ 内容寻址 + 墓碑；草稿块级合并，素材不可变，Pack 按版本，设置记日志；冲突保留双方并可见。
4. v2 才做自动监听/后台同步；v1 不做实时协作/CRDT/云账号。
5. 可选口令加密同步包；不上传明文；不在包内放密钥。

## 后果

- 正面：不建服务端、不离线定位、不引入账号；v1 可先验证数据模型。
- 代价：v1 需要用户手动导出/导入；冲突解决需要 UI；自动同步延后。
- 复审：v1 12 场景通过后再决定 v2 自动监听；若用户明确要实时协作，另立 ADR。

## 证据落点

`docs/SYNC.md`（待建）、`app/schema/nf-sync-bundle.schema.json`（待建）、`app/core/src/ops/sync.rs`（待建）。
