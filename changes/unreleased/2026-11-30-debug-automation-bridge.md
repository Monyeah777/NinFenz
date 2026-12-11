type: feat
note: debug 变体临时开放 INTERNET：新增 NfAutomationService（127.0.0.1:8765，/health /projects /op /delivery），把 JNI 核心桥包成 HTTP 面供 adb forward 自动化；release 仍由 main 清单 tools:node="remove" 钉死无网络权限（aapt 实测 release 无 INTERNET、无该服务）
surface: app/android debug
