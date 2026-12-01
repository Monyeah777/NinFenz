type: test
note: 英文包「漏中文」闸：`values-en/strings.xml` 里除语言名 `me_language_zh` 外不得出现 CJK（键齐 ≠ 翻译了——复制中文过去键照样齐）；同时断言 zh/en 键集合一致。实测当前 1525 条里只有语言名含中文，属应保留
surface: app/tests
