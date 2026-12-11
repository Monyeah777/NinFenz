# NF 发布签名与公证（操作手册）

> 现状：Android APK/AAB、Windows MSI、macOS Dmg 都是**未签名构建**。本文件只给可复跑步骤；没有证书/密钥时一律 `OPEN`，不伪造已签名。

## 1. Android

必需 env：

- `NF_UPLOAD_STORE_FILE`（keystore 路径，不能提交）
- `NF_UPLOAD_STORE_PASSWORD`
- `NF_UPLOAD_KEY_ALIAS`
- `NF_UPLOAD_KEY_PASSWORD`

步骤：

```bash
cd app/android
./gradlew :app:assembleRelease :app:bundleRelease
# 任一 env 缺失时脚本会 exit，不产出“假签名”
# PATH 没有 apksigner 时：APKSIGNER=$ANDROID_HOME/build-tools/<ver>/apksigner
bash app/scripts/sign_release.sh
apksigner verify --print-certs app/android/app/build/outputs/apk/release/app-release-signed.apk
```

测试证书空跑记录见 `results/app/SIGNING_DRYRUN-2026-12-07.md`；那不是发布签名。

验证：

- `apksigner verify --print-certs` 显示非 debug 证书；
- `aapt2 dump badging` 版本/包名正确；
- 安装到至少一台真机，跑 QUICK→导出、启动、升级覆盖。

## 2. Windows

产物：`app/desktop/build/compose/binaries/main/msi/NFStudio-0.4.0.msi`。

需要 Authenticode 证书（OV/EV）与时间戳服务。示例：

```powershell
signtool sign /fd SHA256 /tr http://timestamp.digicert.com /td SHA256 `
  /f path\to\cert.pfx /p $env:NF_WIN_CERT_PASSWORD `
  app\desktop\build\compose\binaries\main\msi\NFStudio-0.4.0.msi
signtool verify /pa /v app\desktop\build\compose\binaries\main\msi\NFStudio-0.4.0.msi
```

Git Bash 下要 `MSYS_NO_PATHCONV=1`，否则 `/fd` 会被改写成 Windows 路径。
自签名证书空跑见 `results/app/SIGNING_DRYRUN-2026-12-07.md`；`UnknownError` 表示链不受信任，不是发布签名。

未签名时 `Get-AuthenticodeSignature` 必须是 `NotSigned`；不得写成“已签”。

## 3. macOS

需要 Apple Developer ID Application 证书 + notarytool 凭据。

```bash
cd app/desktop
./gradlew packageDmg
# 对 .app 内所有 Mach-O 与 dmg 签名
codesign --force --deep --options runtime --timestamp \
  --sign "Developer ID Application: ..." "NFStudio.app"
codesign --verify --deep --strict --verbose=2 "NFStudio.app"
xcrun notarytool submit NFStudio-0.4.0.dmg --keychain-profile nf-notary --wait
xcrun stapler staple NFStudio-0.4.0.dmg
spctl -a -vv NFStudio-0.4.0.dmg
```

CI：`app-desktop.yml` 只构建，不签名；签名步骤需另加 secret，且失败即失败，不降级为未签名发布。

## 4. 产物清单

签名后重跑：

```bash
python app/scripts/release_artifacts.py --apk ... --aab ... --msi ... --out results/app/RELEASE_ARTIFACTS-YYYY-MM-DD.json
python app/scripts/release_artifacts.py --out results/app/RELEASE_ARTIFACTS-YYYY-MM-DD.json --check
```

`release_artifacts.py` 记录 size/sha256；签名状态仍需平台工具验证，脚本不猜。
