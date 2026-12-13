# IADE P2 UI 点验（2026-12-13 09:59）

## 结论

**本次 3 项均拿到有效结果。** 资产导出走“默认目录”路径（不依赖文件夹选择器），文件夹选择器本身仍未自动化通过；搜索和修复均 PASS。

复跑：

```text
pwsh -File scripts/verify_p2_iade.ps1
```

底层命令：

```text
dotnet run --project app/windows/tests/NFStudio.WorkbenchSmoke -- p2
```

## 1. 资产导出：PASS（默认目录）

```text
asset=资产已导出：D:\NinFenz\.nf-logs\workbench-smoke-home\assets\20261213-095902\as_d4276f0dfcc1ad10\manifest.json
```

已落盘并核对：

```text
content.md   39 bytes
manifest.json 739 bytes
schema=nf-iade-asset/1
id=as_d4276f0dfcc1ad10
title=iade-paging-sample.md
digest=d4276f0dfcc1ad109a7d5f29c28f3e70752d606a911d123361affb2e50769101
license_status=needs-review
```

说明：这条验证的是“导出资产到默认目录”，不是文件夹选择器。文件夹选择器的 DirectUI 文件名输入仍无法自动化。

## 2. 修复工作区：PASS（rebuilt_blocks 返回且状态可见）

```text
deleted=...\iadelocks\iade-0bc24b97fd67.json
repair=修复：重建 1 个块缓存，缺失对象 0，孤儿标注 0
```

- 测试先删除 `iade/blocks/iade-0bc24b97fd67.json`，再点“修复”；
- `rebuilt_blocks=1`，`missing_objects=0`，`orphan_annotations=0`；
- 状态在 UI 可见。

## 3. 搜索“下一页”：PASS

```text
search1=显示 1-20/60 个命中（可下一页）
search2=显示 21-40/60 个命中（可下一页）
search3=显示 41-60/60 个命中（已到末页）
```

- 使用工作台“分页样本”导入 60 段 NEEDLE；
- 三页实际翻页；
- 末页文案正确。

## 复合结果

```text
PASS p2 search + repair + asset
P2 asset manifest OK: ...s_d4276f0dfcc1ad10\manifest.json (d4276f0dfcc1ad109a7d5f29c28f3e70752d606a911d123361affb2e50769101)
```

## 发布回归

- `publish.ps1` → `.nf-logs/workbench-publish3`：75 文件 / 52.5 MB；
- 发布目录 minimal UIA → `IADE · Studio` PASS。

## 证据

- `.nf-logs/iade-smoke/p2-2026-12-13-1001.log`
- `.nf-logs/workbench-smoke-home/assets/20261213-095902/as_d4276f0dfcc1ad10/manifest.json`
- `.nf-logs/workbench-smoke-home/assets/20261213-095902/as_d4276f0dfcc1ad10/content.md`

## 代价与遗留

- 修复了 `OnRepair` 把 `missing_objects`/`orphan_annotations` 数组当 int 读取导致的 0xC000027B 崩溃。
- 修复了 `OnExportAssetDefault` 把 `manifest` 对象当 string 读取导致的崩溃，改用 `path`。
- 文件夹选择器自动化仍不可用；本次资产导出验证的是默认目录路径。
- 未 commit、未 push；push 仍需作者另行批准。
