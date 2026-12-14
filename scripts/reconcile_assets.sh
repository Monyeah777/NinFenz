#!/usr/bin/env bash
# 兼容壳：对账逻辑已迁 scripts/reconcile_assets.py（无题材硬编码）
set -u
exec python3 "$(dirname "$0")/reconcile_assets.py" "$@"
