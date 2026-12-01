type: fix
note: 内联图片白名单收紧：`data:image/svg+xml`（含大写与带参数写法）一律拒绝——SVG 可内嵌脚本，产物以 HTML 导出后在浏览器里打开就会执行，WebView 关 JS 只覆盖应用内预览。实现时踩了两个坑并都有用例钉住：①Kotlin 块注释可嵌套，注释里写 `data:image/*` 会开一个永不关闭的内层注释；②MIME 截断要同时处理 `;`（参数）与 `,`（数据），且大小写不敏感。Android JVM 787 用例 failures=0
surface: app/android
