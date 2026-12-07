# NF 同步协议 v1（草案，2026-12-07）

> 状态：P0 规范草案；实现落点 P1。决策见 `app/docs/adr/ADR-APP-017.md`。
> 原则：本地优先、无账号、无遥测、用户自有文件夹；v1 只做**显式同步包**，不做实时协作/云服务。

## 0. 范围

- 对象：`project`、`draft`、`asset`、`pack`、`style/term`、`settings`、`tombstone`。
- 端：Android / Windows Desktop / macOS Desktop。
- 传输：用户指定目录（OneDrive/Dropbox/iCloud/Syncthing）或手动导出 zip。
- 非目标：实时协作、CRDT、服务端账号、自动后台同步（v2）、跨用户共享。

## 1. 对象与身份

| 对象 | id | 说明 |
|---|---|---|
| project | `p_<id>` | 项目元数据/引用；不复制 Pack/Spec 正文 |
| draft | `d_<id>` | 草稿；块级合并 |
| asset | `a_<sha256>` | 内容寻址；不可变 |
| pack | `pack:<id>@<version>` | 版本化；安装/回滚 |
| style | `s_<id>` | 风格/术语；按字段合并 |
| settings | `settings` | 设备级偏好；不参与项目同步时可标 `local-only` |

**内容寻址**：对象 payload 的 canonical JSON/字节的 SHA-256 为 `digest`；文件名 `objects/<digest>`；禁止绝对路径/`..`。

## 2. 目录/包布局

```text
nf-sync-bundle/
  sync.json          # nf-sync-bundle/1
  manifest.json      # 文件清单：path/size/sha256
  objects/<digest>   # 内容寻址对象（JSON 或二进制）
```

`sync.json`（草案）：

```json
{
  "schema": "nf-sync-bundle/1",
  "bundle_id": "sb_<ulid>",
  "project_id": "p_demo",
  "base_digest": "<sha256>",
  "created_at": "2026-12-07T00:00:00Z",
  "device_id": "dev_<id>",
  "objects": [
    {
      "kind": "draft",
      "id": "d_demo",
      "digest": "<sha256>",
      "prev_digest": "<sha256|empty>",
      "deleted": false,
      "version_vector": {"dev_a": 3, "dev_b": 1}
    }
  ],
  "tombstones": [
    {"kind": "asset", "id": "a_<sha256>", "deleted_at": "..."}
  ],
  "manifest_sha256": "<sha256>"
}
```

## 3. 本地同步状态

`nf-sync-state/1`（每项目、每设备）：

```json
{
  "schema": "nf-sync-state/1",
  "device_id": "dev_<id>",
  "project_id": "p_demo",
  "base_digest": "<sha256>",
  "last_bundle_id": "sb_<ulid>",
  "objects": {
    "draft:d_demo": {"digest": "<sha256>", "version_vector": {"dev_a": 3}},
    "asset:a_<sha256>": {"digest": "<sha256>", "version_vector": {}}
  },
  "tombstones": {"asset:a_<sha256>": "2026-12-07T..."}
}
```

`nf-device/1`：

```json
{"schema":"nf-device/1","device_id":"dev_<id>","platform":"android|windows|macos","name":"...","created_at":"..."}
```

`nf-conflict/1`：

```json
{
  "schema":"nf-conflict/1",
  "project_id":"p_demo",
  "object_kind":"draft",
  "object_id":"d_demo",
  "base_digest":"...",
  "local_digest":"...",
  "remote_digest":"...",
  "blocks":[{"block_id":"b_03","local":"...","remote":"..."}],
  "resolution":"unresolved|keep_local|keep_remote|merge"
}
```

## 4. 合并算法（v1）

1. 读本地 `sync-state` 的 `base_digest`；读 bundle 的 `base_digest`；不一致 → 先拒绝（避免错误基线），提示全量导出/导入。
2. 逐对象比较 base/local/remote digest：
   - 只有一边变 → 取变的一边。
   - 两边相同 → 跳过。
   - 两边都变且 digest 不同 → 冲突。
3. 草稿冲突：按 `block_id` 三方合并；同一块两边都改 → 保留 local/remote 两个版本，写 `nf-conflict/1`；不同块 → 自动合并。
4. 删除/编辑冲突：墓碑不静默覆盖编辑；生成 `deleted vs edited` 冲突，UI 选择。
5. 素材不可变：同 digest 直接复用；不同 digest 保留两份，不删除旧引用。
6. Pack 按 `id@version`：版本相同但 digest 不同 → 冲突；版本不同 → 安装/保留两份，项目引用不改。
7. 设置：按字段合并；同字段冲突保留 local 并记录。
8. 原子写：先写临时目录/文件，校验 manifest，再替换；失败回滚旧状态；写 `sync-state` 最后一步。

## 5. 冲突矩阵

| 场景 | 结果 |
|---|---|
| A 改块 1，B 改块 2 | 自动合并 |
| A/B 改同一块 | 冲突，双方保留，UI 选择 |
| A 删除块，B 编辑该块 | `deleted vs edited` 冲突 |
| A 改标题，B 改正文 | 自动合并 |
| A 改项目名，B 改项目名 | 字段冲突，保留 local + 记录 |
| 大小写重命名（macOS/Windows） | 规范化后比较；仅大小写变化不产生新对象 |
| Unicode NFC/NFD | 规范化后比较；不因编码差异冲突 |
| 大素材（>10MB） | 内容寻址 + 分块；manifest 校验 |
| 包损坏/缺对象 | 拒绝整包，不部分应用；提示重新导出 |
| 版本不符/旧客户端 | 拒绝并提示升级；不降级写 |
| 时钟偏差 | 不用时间做唯一判据；用版本向量/digest |
| 离线很久后重连 | 先生成 bundle，三方合并；冲突可见 |

## 6. 安全与隐私

- 默认不联网；不使用账号；不上传明文。
- 可选口令加密 bundle（后续用 age/Ed25519）；密钥不上传。
- 包内禁止绝对路径/`..`/符号链接；导入前校验 manifest/大小/条目数。
- 不把密钥/凭据写进对象；导入时扫描密钥形状。
- 日志只记对象 id/digest/冲突数，不记正文。

## 7. 命令/接口（P1 实现）

```text
nf sync export --project <dir> --out <bundle>
nf sync import --project <dir> --bundle <bundle>
nf sync status --project <dir>
nf sync resolve --project <dir> --conflict <id> --choice local|remote|merge
```

Core op（纯 JSON，不写盘）：`sync-export`、`sync-merge`、`sync-apply`、`sync-status`。
Shell 负责文件选择/原子写/UI；核心负责对象比较/合并/冲突结构。

## 8. 测试（12 场景）

1. 独立编辑不同块自动合并。
2. 同块冲突保留双方。
3. 删除 vs 编辑冲突。
4. 项目名冲突。
5. 大小写重命名。
6. Unicode NFC/NFD。
7. 大素材内容寻址。
8. 缺对象/损坏包拒绝。
9. 旧版本客户端拒绝。
10. 时钟偏差不误判。
11. 离线导出→导入往返。
12. 冲突解决后再次同步收敛。

## 9. 版本与迁移

- bundle/schema 带 `schema` 与 `version`；未知版本 fail-closed。
- 旧 `portable-export/import` 保留为“全量迁移”，不冒充同步。
- v1→v2（自动监听）只增加传输层，不改对象/合并语义。
