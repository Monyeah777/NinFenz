type: feat
surface: app/find
note: A12 跨草稿查找——新增 CrossDraftSearch（复用同一 pattern，regex/wholeWord/ignoreCase 与单文档一致，最多 50 条并标截断）；查找面板加「全库查找」开关与结果列表，父级在 IO 线程经 DraftCatalog+DraftStore 读草稿后搜索，命中可跳转到对应草稿
