type: feat
surface: app/assets
note: A6 图片精确落位——用 core quick-assemble 的 placements（UTF-16 偏移）+ 显式「块→槽位」映射（SlotBlockMapping，与 core 生成顺序同源）把图片插到对应槽位之后；placements 缺失/非法时保留锚点近似与文末回退，并继续计数
