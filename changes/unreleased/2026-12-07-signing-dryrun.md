type: test
note: Android 签名管线空跑：一次性测试证书经 sign_release.sh 签 APK/AAB，apksigner verify 通过、jarsigner verify 提示自签名；修正 APKSIGNER 查找；测试产物未进发布清单，不是正式签名。
surface: app
