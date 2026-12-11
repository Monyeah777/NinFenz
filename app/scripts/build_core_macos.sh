#!/usr/bin/env bash
# 构建 macOS arm64 共享核心（供 NF Studio Dmg 打包）。
# 纪律：非 macOS / 缺 rust target / 缺 cargo -> exit 4；不伪造 dylib。
set -eo pipefail

ROOT="$(cd "$(dirname "$BASH_SOURCE")/../.." && pwd)"
CORE="$ROOT/app/core"
TRIPLE="aarch64-apple-darwin"
OUT="$CORE/target/$TRIPLE/release/libnf_app_core.dylib"

fail_env() {
  echo "NF-E-005（环境缺失）：$1" >&2
  echo "修复指引：$2" >&2
  exit 4
}

[ "$(uname -s)" = "Darwin" ] || fail_env "非 macOS" "在 Apple Silicon Mac 上执行；Windows 不能产出 dylib/Dmg"
command -v cargo >/dev/null 2>&1 || fail_env "cargo 不在 PATH" "安装 Rust：https://rustup.rs"
command -v rustup >/dev/null 2>&1 || fail_env "rustup 不在 PATH" "安装 rustup"
rustup target list --installed | grep -qx "$TRIPLE" || fail_env "rust target 未安装：$TRIPLE" "rustup target add $TRIPLE"

(cd "$CORE" && cargo build --release --target "$TRIPLE")
[ -f "$OUT" ] || fail_env "构建产物缺失：$OUT" "检查 cargo 输出"

echo "[nf-core-macos] 已构建：$OUT"
echo "[nf-core-macos] 下一步：cd app/desktop && ./gradlew packageDmg"
echo "[nf-core-macos] 签名/公证：见 app/scripts/notarize_macos.sh（需 Developer ID 证书）"
