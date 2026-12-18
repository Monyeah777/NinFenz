# V7-18 空槽草稿（TBD）夹具

- `root/tbd-templates/welcome.json`：`nf-tbd-template/1` 模板（`name`/`topic` 必填，`signoff` 可选；body 中三个槽都以 `{{slot}}` 出现）。
- `create-partial.json`：`{template:{ref:"tbd-templates/welcome.json"}, values:{topic:"空槽草稿（TBD）"}}` —— 从 root 内模板 ref 创建，`name`（必填）与 `signoff`（可选）留空 → `state=tbd`、`[TBD:<slot>]` 明文、`draft=true`；`topic` 为 filled。
- `create-inline.json`：内联模板 `tpl_release_note` + 部分值（只有 `version` filled；`changes`/`owner` 必填缺、`impact` 可选缺）。

测试把 `root/` 复制到 `tmp_path` 后使用；`tbd-drafts/` 由 create 在 root 内生成。
