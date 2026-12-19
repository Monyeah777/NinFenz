# {{title}}

`{{name}}` 是由域包脚手架模板 `{{template_name}}@{{template_version}}` 生成的域包（id `{{id}}`，版本 `{{version}}`）。

> 模板 1.2.0：领域数据新增可选字段 `labels`（字符串标签，最多 8 个）；新增 `docs/fields.md` 字段说明；样例与契约测试同步校验。

## 骨架内容

| 文件 | 角色 | 说明 |
|---|---|---|
| `manifest.json` | 域包清单 | nf-domain-package/1：模板 pin、schema、样例、契约测试、受管文件摘要、package_digest |
| `schema/domain.schema.json` | 数据 schema | Draft 2020-12 子集；1.1.0 起 `owner` 必填；1.2.0 起 `labels` 可选 |
| `examples/sample.json` | 样例 | 合法领域数据（含 owner 与 labels），生成后即可通过校验 |
| `tests/test_contract.py` | 契约测试 | 仅标准库，可独立运行 `python tests/test_contract.py`，额外校验 owner/labels 契约 |
| `docs/fields.md` | 字段说明 | 1.2.0 新增的领域字段清单与约束 |

## 使用

```
nf domain-scaffold validate .
nf domain-scaffold test .
nf domain-scaffold upgrade . --to-template {{template_version}} --dry-run
```

## 约定

- 本域包由模板 pin `{{template_name}}@{{template_version}}` 生成；升级用 `upgrade --to-template X.Y.Z --dry-run` 预览，`--confirm` 只更新受管文件并重 pin。
- 你自己新增的文件（authored，不在 `manifest.json.files_manifest` 中）不会被升级覆盖。
- 不要手改受管文件；`validate` 会按 `files_manifest` 摘要与模板重渲染 fail-closed。
- `nf domain-scaffold dev-link . --root <本地目录>` 只在本地 `dev-links.json` 登记，不改 PATH/PYTHONPATH/site-packages。
