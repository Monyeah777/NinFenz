type: test
note: 大文档导出预算烟测（阴性结论，留作闸）：HTML 5000 段（约 500KB 级）耗时 **206ms**、EPUB 2000 段 **130ms**，都远低于 3s/5s 上限——上一轮怀疑"导出链也会 O(n²)"，实测不成立。两条用例保留，防止以后有人把 O(n) 的渲染改成逐段重扫（那才会真慢）。Android JVM 798 用例 failures=0
surface: app/android
