# 星桥文档助手 v1.2.0 更新说明

- 状态：定稿（final）
- 版本：v1.2.0
- 变更集：chs_110c1e1f1fd127aa（set_digest=fe1aeacb8a829487a3436d2929f5757afe50499dc6f1160940e6c0a639e44e87）
- 生成：2026-12-19T07:00:00Z · nf-release-note
- 定稿：2026-12-19T07:10:00Z · human:alice · 理由：已核对 accepted 变更与证据引用，同意发布

## 新增内容（feat）

- 新增语义搜索：可在长文档中按语义检索段落，不改变既有写作流程。
  - 证据：`chg_a5ee3c29684b1aa4` · `/features/search` · added · 新增 /features/search：{"enabled":true,"mode":"semantic"} · digest=a6ddce5969206675f2fa65f91282e96dcc7c75474493d15f3fe4c75911c5c962
- 修改 /limits/max_items：100 → 200。单文档条目上限提升到 200，支持更长的文档 影响：超大文档内存占用上升；超过 200 仍会被拒绝
  - 证据：`chg_5097b92c82bc4a5b` · `/limits/max_items` · changed · 修改 /limits/max_items：100 → 200 · digest=f9b99981307bdaa4a577a6ce2258dd4ca4b56515a2edf197a697e243d4d9015f

## Fixed（fix）

- 修改 /features/export/format："md" → "docx"。修复导出默认格式与帮助文档说明不一致的问题 影响：导出默认格式由 md 改为 docx；依赖 md 导出的脚本需显式指定格式
  - 证据：`chg_356b25b370f1745b` · `/features/export/format` · changed · 修改 /features/export/format："md" → "docx" · digest=ee1ac97ebf147c7e110cc563958740c83db54cdf9e3a90afc86275210904f647

## Docs（docs）

- 新增 /docs/changelog："新版变更说明"。新增变更说明入口，用户可直接查看版本文档差异 影响：文档导航多一项，不影响既有页面与链接
  - 证据：`chg_1b97ce63b5e9d182` · `/docs/changelog` · added · 新增 /docs/changelog："新版变更说明" · digest=4b0431c63d85201155c23bd0edf4a1575acda2092008c607592b98d1cf5d6598
<!-- nf-release-note-export: digest=4f67c91ccdb0cbe00743823acdb7d935d76a723f71ee4b637ecf95f781084fcc note=rnd_cfc142060bbe6003 note_digest=6ef4ae94478666c46261799d6ed7ad0c5da54208f717c06bc96099c661df6ced -->
