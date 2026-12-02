type: test
note: CSV 导入的病理输入烟测（阴性结论，留作闸）：20 万列单行 96ms、10 万行 203ms、未闭合引号 2ms、5MB 单字段 77ms——解析器是线性状态机（不是正则），没有 O(n²) 面。4 条用例保留，防以后有人把状态机换成正则重写。Android JVM 802 用例 failures=0
surface: app/android
