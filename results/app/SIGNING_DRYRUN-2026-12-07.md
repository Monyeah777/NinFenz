# 签名管线空跑（TEST ONLY，2026-12-07）

> **不是发布签名。** 用一次性测试证书跑通脚本，验证工具链与参数；正式发布仍缺作者证书。

## 1. 测试材料

- `.nf-logs/test-keystore.jks`（PKCS12，`CN=NF Test Only`，有效期 1 天，密码 testpass）；
- 只在本机 `.nf-logs`，未提交、未分发。

## 2. 命令

```bash
NF_UPLOAD_STORE_FILE=.nf-logs/test-keystore.jks \
NF_UPLOAD_STORE_PASSWORD=testpass \
NF_UPLOAD_KEY_ALIAS=test \
NF_UPLOAD_KEY_PASSWORD=testpass \
APKSIGNER=$ANDROID_HOME/build-tools/36.0.0/apksigner.bat \
bash app/scripts/sign_release.sh
```

## 3. 结果

- APK：`apksigner sign` 成功；`apksigner verify --print-certs` 显示 `CN=NF Test Only`；
- AAB：`jarsigner` 签名成功；`jarsigner -verify -strict` 通过但提示自签名/无时间戳（符合测试证书预期）；
- 输出：`app-release-signed.apk` / `app-release-signed.aab`，仅本机构建目录，**未写入发布清单**。

## 4. 脚本修正

`sign_release.sh` 增加 `APKSIGNER` 解析：PATH 找不到时按 `ANDROID_HOME/build-tools/*/apksigner` 查找；Windows 下可用 `.bat`。

## 5. 边界

- 测试证书不能用于发布；正式签名需作者 keystore。
- Windows Authenticode、macOS 公证未空跑（无证书/无 Apple 环境）。
- 发布清单仍记录 `app-release-unsigned.apk` 与未签名 MSI/Dmg。
