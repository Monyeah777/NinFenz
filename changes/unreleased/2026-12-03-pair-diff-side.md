type: feat
surface: app/version
note: A9 两版对比卡支持「并排对比 / 逐行列表」切换——把两列渲染抽成共用 DiffRows(changes, sideBySide, tagPrefix)，单 diff 与两版 diff 复用同一实现，行 tag 分别用 diff_pair_/pair_diff_row_ 避免歧义
