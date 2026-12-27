# SUBAGENT-BRANCH-80 REPORT — App.Core branch coverage to >=80%

- task: `branch-80`; tree: `tree-fab59704479f3feb`
- worktree: `D:\NinFenz`, HEAD `adcf6ec06e1794fe018cfe2e9315355735502fdd` (dirty with parallel agents' edits/tests)
- measured at: 2026-12-27T11:08:22Z (Round75); report generated 2026-12-27T11:09Z

## 结果 (实测)

| metric | Round74 | Round75 (this task) | delta |
|---|---:|---:|---:|
| line | 87.76% (23,279 / 26,525) | **91.98% (24,517 / 26,656)** | +4.22 pp / +1,238 covered lines |
| branch | 75.32% (11,018 / 14,628) | **82.03% (12,105 / 14,756)** | +6.71 pp / +1,087 covered branches |

- branch goal >=80 met (was 685 branches short in Round74; now 300 covered branches above the floor);
  line did not drop and both line/branch targets (60/70) remain met; goal_met=true.
- 434 files / 1,400 classes (Round74: 434 / 1,396).
- coverage XML SHA256: `DCF285723A8F1E329B45D2A1FB46A8586B6B2D32BA6DE0CABFE6214A60539C7B`.
- thresholds were NOT lowered: `min_line_rate_percent` stays 60, `min_branch_rate_percent` stays 70;
  effective ratchet floors are now the measured values `91.98` / `82.03`.
- evidence: `results/app/WINDOWS_IADE_APPCORE_COVERAGE_MEASURED-2026-12-27/`
  (`coverage.cobertura.xml`, `summary.json`, `README.md`); baseline:
  `results/app/WINDOWS_IADE_APPCORE_COVERAGE_BASELINE-2026-12-26.json`.

## 做了什么

1. Re-measured with the existing toolchain (dotnet-coverage 18.12.0 attached to the existing
   NFStudio.App.Core.Tests console exe; absolute `-if .../NFStudio.App.Core.dll`; Release build;
   TEMP/TMP redirected into `.nf-logs/branch80/covtmp`). Plain suite exit 0 PASS ~82 s; instrumented
   run exit 0 PASS 86 s.
2. Gap analysis of Round74 Cobertura: largest branch gaps included 22 thin Studio control-plane
   bridge services that each had only ~1 covered branch out of 30-68 (only constructor/probe was hit).
3. Added `CoreWrapperProbe` (managed invoker via the product's documented `CoreClient.CreateForTest`
   seam; every call still traverses the real `CoreClient.Call` JSON envelope and `CoreResponse.Parse`).
   Added 12 test files and wired them in `Program.cs`: 628 `check(...)` assertion sites.
   Each covered wrapper is exercised for success + error envelope propagation + boundaries: exact wire
   op ids, trimming and omission of optional args, confirm/reason write gates, optional JSON parsing,
   invalid-JSON throws before any core call, reusable/default values, null/blank handling.
4. Fixed the lead-approved real defect in `ProtectionLockService.Create`: when `digest` was blank it
   attached `target` to the pending request and then called `Digest(target)`, re-attaching the same
   JsonNode to a second parent -> `InvalidOperationException` before any core op. Create now clones
   `target` for the Digest probe and for the create request. Tests now cover the blank-digest success
   path (digest recomputed from core result), missing-digest result omission, digest-failure
   short-circuit, and reuse of the caller's target after Create.
5. Updated baseline/evidence/docs (only ratcheting upward): measured counters, per_file_summary,
   largest_branch_gaps, measured_worktree, timestamps/head, cobertura_sha256, local_workarounds; added
   `measured.round75_tests` with test files, 22 per-file before/after entries and attribution. Rewrote
   the evidence README and the App.Core section of `app/tests/windows_csharp_coverage/README.md`.

### Files changed

- src (lead-approved defect fix): `app/windows/src/NFStudio.App.Core/ProtectionLockService.cs`
- tests/helper (new): `CoreWrapperProbe.cs`, `AiControlPlaneContractsTests.cs`,
  `PlanningControlPlaneContractsTests.cs`, `RegressionContractsTests.cs`, `ObjectTypeContractsTests.cs`,
  `ContextContractsTests.cs`, `ProjectionContractsTests.cs`, `PackageProviderContractsTests.cs`,
  `IadeWorkspaceContractsTests.cs`, `ProtectionSlotContractsTests.cs`,
  `VariablesReadingContractsTests.cs`, `OfflineDiffContractsTests.cs`, `AssemblyViewContractsTests.cs`
  (all under `app/windows/tests/NFStudio.App.Core.Tests/`)
- tests wiring: `app/windows/tests/NFStudio.App.Core.Tests/Program.cs`
- baseline/evidence/docs: `results/app/WINDOWS_IADE_APPCORE_COVERAGE_BASELINE-2026-12-26.json`,
  `results/app/WINDOWS_IADE_APPCORE_COVERAGE_MEASURED-2026-12-27/{coverage.cobertura.xml,summary.json,README.md}`,
  `app/tests/windows_csharp_coverage/README.md`, this report.
- NOT touched: thresholds lowering, GATES, SELF_AUDIT, conftest.py, commits. No exclusions added.

### Per-wrapper counters (Round74 -> Round75; 22 files, +1,004 lines / +907 branches)

| file | line before | line after | branch before | branch after | branch % after |
|---|---:|---:|---:|---:|---:|
| AiActionsService.cs | 4/51 | 51/51 | 1/68 | 67/68 | 98.53 |
| CardService.cs | 4/43 | 43/43 | 1/60 | 56/60 | 93.33 |
| CandidatesService.cs | 4/72 | 72/72 | 1/54 | 53/54 | 98.15 |
| PointService.cs | 4/49 | 49/49 | 1/48 | 48/48 | 100.00 |
| MyActionsService.cs | 4/47 | 47/47 | 1/48 | 48/48 | 100.00 |
| TaskCenterService.cs | 4/60 | 60/60 | 1/48 | 46/48 | 95.83 |
| PackageSourceService.cs | 5/58 | 58/58 | 1/46 | 46/46 | 100.00 |
| AiLedgerService.cs | 5/49 | 49/49 | 1/48 | 45/48 | 93.75 |
| ProviderService.cs | 4/56 | 56/56 | 1/44 | 43/44 | 97.73 |
| IadeWorkspaceService.cs | 7/98 | 98/98 | 1/42 | 42/42 | 100.00 |
| ProtectionLockService.cs | 4/42 | 42/42 | 1/42 | 41/42 | 97.62 |
| ProjectionService.cs | 4/32 | 32/32 | 1/44 | 41/44 | 93.18 |
| SlotTasksService.cs | 4/50 | 50/50 | 1/40 | 38/40 | 95.00 |
| ReadingSetService.cs | 4/46 | 46/46 | 1/38 | 38/38 | 100.00 |
| DiffService.cs | 4/41 | 41/41 | 1/38 | 38/38 | 100.00 |
| AssemblyViewService.cs | 1/18 | 18/18 | 1/38 | 38/38 | 100.00 |
| VariablesService.cs | 4/46 | 46/46 | 1/38 | 37/38 | 97.37 |
| OfflineTaskPackageService.cs | 4/44 | 44/44 | 1/38 | 37/38 | 97.37 |
| MappingService.cs | 5/67 | 67/67 | 1/36 | 36/36 | 100.00 |
| RegressionService.cs | 4/39 | 39/39 | 1/32 | 32/32 | 100.00 |
| ObjectTypeService.cs | 4/56 | 56/56 | 1/30 | 30/30 | 100.00 |
| ContextService.cs | 4/31 | 31/31 | 1/30 | 29/30 | 96.67 |

All 22 wrapper files are at 100% line coverage now. The 21 still-uncovered branches in these files are
defensive/default optional combinations or parse-error paths; no exclusion or empty assertion was added.

### Verification evidence

- `dotnet build app/windows/tests/NFStudio.App.Core.Tests/NFStudio.App.Core.Tests.csproj -c Release`: success (0 errors).
- `dotnet run --project app/windows/tests/NFStudio.App.Core.Tests/NFStudio.App.Core.Tests.csproj -c Release --no-build`: exit 0, PASS, ~81.7 s.
- `dotnet-coverage collect ... -f cobertura -o .nf-logs/branch80/coverage.cobertura.xml -if <abs>/NFStudio.App.Core.dll`: exit 0, PASS, 86 s.
- `python scripts/windows_csharp_coverage.py --check --scope appcore --cobertura results/app/WINDOWS_IADE_APPCORE_COVERAGE_MEASURED-2026-12-27/coverage.cobertura.xml --summary-json .../summary.json`:
  `CSHARP COVERAGE: ok (scope appcore; line 91.98% >= 91.98%; branch 82.03% >= 82.03%)`.
- `python scripts/windows_csharp_coverage.py --self-test`: ok.
- `python -m pytest app/tests/test_windows_csharp_coverage.py -q`: 12 passed.
- `python -m pytest app/tests/test_windows_protectionlock_typed_view.py -q`: 7 passed (after src fix).
- `python -m pytest app/tests/test_windows_internal_quality_ratchet.py -q`: 2 passed (src quality ratchet unaffected).

## 遗留什么

### Largest remaining branch gaps (Round75, whole suite)

| file | branches covered/valid | gap | line % |
|---|---:|---:|---:|
| ProductionOrderService.cs | 480/672 | 192 | 90.48 |
| HomePaths.cs | 39/122 | 83 | 49.12 |
| DatasetText.cs | 184/256 | 72 | 92.35 |
| OrderDetailPanelsViewModel.cs | 172/228 | 56 | 99.04 |
| DeliveryService.Verification.cs | 84/138 | 54 | 93.98 |
| DomainPackWizardService.cs | 2/56 | 54 | 8.42 |
| OrdersGoalViewModel.cs | 161/206 | 45 | 96.41 |
| OrderPanelParser.cs | 334/378 | 44 | 99.31 |
| PointText.cs | 109/150 | 41 | 98.06 |
| ObjectTypeModelerService.cs | 16/56 | 40 | 9.43 |
| CapabilityCatalog.cs | 112/151 | 39 | 87.33 |
| NumberFormula.cs | 78/116 | 38 | 100.00 |

- Full pytest / check12 / release gates were not run here (per task scope); only the coverage gate,
  its evaluator tests, protectionlock static tests and internal quality ratchet were run.
- Attribution caveat: measurement is on a dirty worktree with parallel agents' source/test edits.
  The 22 wrapper files alone contribute +1,004 covered lines / +907 covered branches. The rest of the
  whole-suite movement (e.g. StartupDiag +70 branches, ProductionOrderService +69, WorkbenchCodeOps +21,
  WorkbenchSessionStore +13, AccessibilityZoomLayout +10; small drops Localization -4, ActionUndo -6)
  and denominator shifts (ProductionOrderService branches 554->672, etc.) come from peers. Round74
  26,525/14,628 valid vs Round75 26,656/14,756 valid; totals are NOT attributable to branch-80 alone.
- Observed but NOT fixed (same JsonNode-parent class, outside the approved fix): `MyActionsService`
  Save/Update attach caller-owned `action` and Show/Run attach caller-owned `parameters` without
  DeepClone, so reusing one JsonObject across calls throws 'node already has a parent'.
  `ProtectionLockService.Digest`/`CheckChange` also pass caller nodes directly (single-use only).
  branch-80 tests pass fresh nodes for these; follow-up fix can DeepClone inputs like sibling services.

## 设计偏差 (deviations / notes)

- Scope was widened only as explicitly authorized by lead: `ProtectionLockService.Create` src fix.
- The tests use the product's own managed invoker (`CoreClient.CreateForTest`) rather than native core
  state for these wrappers: the wrappers' real behavior is op-id + payload normalization + envelope
  propagation; native core semantics are covered by the existing service/depth suites and weren't
  claimed here. `CoreClient.Call`/`CoreResponse.Parse` are still executed for every assertion.
- No coverage exclusions, no lowered thresholds; baseline was ratcheted strictly upward by the
  measured values. Worktree was not committed.