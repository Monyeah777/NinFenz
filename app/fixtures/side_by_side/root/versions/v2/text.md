# 发布说明 v2.0

## 新增
- 命名版本目录
- 版本清单校验
- 引用目标比较
- 并排对比视图

## 已知问题
- 结构对比已支持嵌套字段
- 大文件比较已支持窗口化

## 升级步骤
1. 备份 compare-versions
2. 运行 nf compare-version versions
3. 运行 nf side-by-side verify
