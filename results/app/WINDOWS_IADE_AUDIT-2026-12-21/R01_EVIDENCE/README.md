# R-01 季度红队证据索引（2026-12-25）

对象：REDTEAM #1（zip slip / zip 上限）与 #2（数据根边界 / junction 逃逸）。全部为本地内部探针，无外部实测。

| 文件 | 含义 |
|---|---|
| 01-redteam-before-fix.log | 修复前 App.Core.Tests：exit 1，`FAIL: R-01 junction escape is not inside the data root`（真实失败） |
| 02-redteam-after-fix.log | 修复 DataRootPath 后 App.Core.Tests：exit 0，PASS |
| 03-zip-mutation-red.log | 隔离副本中禁用 SafeZip 边界校验后的 App.Core.Tests：exit 1，R-01 zip slip 探针报错 |
| 04-zip-mutation-restored-green.log | 原工作区（SafeZip 未改）App.Core.Tests：exit 0，PASS |
| 05-zip-mutation-summary.json | 变异测试摘要 + SafeZip sha256 前后一致 |
| 06-change-size.txt / .json | `scripts/change_size.py --count 10 --limit 400` 的原始输出 |
| 07-ratchet.log / 07-risk-ledger.log / 07-targeted-pytest.log | 质量棘轮、风险台账、相关 pytest 的原始输出 |
| 08-pytest-test_windows.log | 全量 `app/tests/test_windows_*.py`：248 passed in 138.32s |

复跑：

```powershell
dotnet run --project app/windows/tests/NFStudio.App.Core.Tests/NFStudio.App.Core.Tests.csproj -c Release --nologo
python -X utf8 results/app/WINDOWS_IADE_AUDIT-2026-12-21/scripts/r01_zip_guard_mutation.py
python -X utf8 results/app/WINDOWS_IADE_AUDIT-2026-12-21/scripts/change_size.py --count 10 --limit 400
```

说明：03 的日志记录的是隔离副本路径（`.ptc-tmp/r01-zip-mutation-*`，跑完已清理）；原工作区 SafeZip.cs 的 sha256 在 05 中前后一致。02/04 的命令与 01 相同，仅运行时机不同。
