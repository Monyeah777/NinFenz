type: feat
surface: app/search
note: D2 接入——全库查找优先走 core fulltext-search（词级 AND + 相关性排序），core 失败或查询用 regex/整词时回退纯 Kotlin 检索，并用「（离线查找）」后缀向用户标明来源；core 命中用离线同语义补齐块 id 与上下文
