type: test
note: DOCX 导入的病理输入烟测（阴性结论 + 一条正面确认）：2 万段落 385ms、1 万超链接 91ms、未闭合/高重复 6–22ms（被 `ImportPreflight` 的压缩比闸先拦下，属预期）。说明 DOCX 虽有 13 处正则，但输入先经 zip 炸弹闸（条目数/总量/单条压缩比 ≤120）与 64MB document.xml 上限，没出现 HTML/Markdown 那种 O(n²)。4 条用例保留。Android JVM 811 用例 failures=0
surface: app/android
