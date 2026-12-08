type: fix
note: 修复 /catalog/ 签名验证的 async 回调语法错误（await 在非 async then 内）；浏览器实测目录签名通过；site-check 42 项全过。
surface: site
