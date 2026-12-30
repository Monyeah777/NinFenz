//! 手写 JSON Schema 语义校验器：只覆盖 app/schema/*.json 实际使用的关键字子集
//!（type/const/enum/pattern/minLength/minimum/maximum/minItems/items/properties/
//! required/additionalProperties/$ref/$defs/oneOf），不依赖 jsonschema crate。

use crate::canonical::obj_path;
use regex::Regex;
use serde_json::Value;
use std::collections::BTreeMap;
use std::sync::OnceLock;

pub const SCHEMA_NAMES: &[&str] = &[
    "nf-pack",
    "nf-module",
    "nf-import",
    "nf-doc",
    "nf-md-spec",
    "nf-pipeline-graph",
    "nf-protocol-pack",
    "nf-assembly-plan",
    "nf-validate-report",
    "nf-assemble-result",
    "nf-export-manifest",
    "nf-backup",
    "nf-template",
    "nf-pack-update",
    "nf-overlay",
    "nf-project",
    "nf-draft",
    "nf-recipe",
    "nf-recipe-card",
    "nf-recipe-reflow",
    "nf-recipe-reflow-check",
    "nf-recipe-induction",
    "nf-recipe-induction-check",
    "nf-recipe-recording",
    "nf-recipe-recording-replay",
    "nf-recipe-recording-check",
    "nf-param-check",
    "nf-param-table",
    "nf-param-diff",
    "nf-suggestion",
    "nf-agent-plan",
    "nf-agent-policy",
    "nf-iade-asset",
    "nf-iade-ccos-task",
    "nf-iade-ccos-result",
    "nf-iade-catalog",
    "nf-iade-annotation",
    "nf-iade-claim",
    "nf-iade-block",
    "nf-iade-document",
    "nf-iade-source",
    "nf-iade-workspace",
    "nf-artifact-graph",
    "nf-artifact-task",
    "nf-artifact-patch",
    "nf-agent-plan-check",
    "nf-tool-spec",
    "nf-block-spec",
    "nf-transform",
    "nf-policy",
    "nf-layout-spec",
    "nf-eval",
    "nf-device",
    "nf-sync-state",
    "nf-sync-bundle",
    "nf-conflict",
    "ccos-task",
    "ccos-result",
    "nf-sdir",
    "nf-build-graph",
    "nf-evidence",
    "nf-extension",
    "nf-claim-ledger",
    "nf-budget",
    "nf-migration",
    "nf-audit",
    "nf-trust-root",
    "nf-report",
    "nf-preset",
    "nf-portable",
    "nf-review",
    "nf-handoff",
    "nf-library",
    "nf-activity",
    "nf-contract-ir",
    "nf-contract-result",
    "nf-build",
    "nf-fragment",
    "nf-composition",
    "nf-source",
    "nf-source-chain",
    "nf-macro",
    "nf-ai-run",
    "nf-prompt-pack",
    "nf-pipeline-graph-v2",
    "nf-assembly-plan-v2",
    "nf-run-state",
    "nf-edit",
    "nf-pack-set-lock",
    "nf-capability-grant",
    "nf-block",
    "nf-asset",
    "nf-variant",
    "nf-series",
    "nf-job",
    "nf-production-order",
    "nf-dry-run",
    "nf-can-build",
    "nf-can-build-inventory",
    "nf-order-proposal",
    "nf-object-address",
    "nf-address-result",
    "nf-address-alias",
    "nf-capability-registry",
    "nf-provenance",
    "nf-source-card",
    "nf-style",
    "nf-reader",
    "nf-reader-state",
    "nf-quality-lite",
    "nf-search",
    "nf-agent-trace",
    "nf-agent-trace-v2",
    "nf-agent-trace-check",
    "nf-agent-execute",
    "nf-repro-bundle",
    "nf-repro-verify",
    "nf-repro-rebuild",
    "nf-repro-import",
    "nf-run-lock",
    "nf-run-lock-verify",
    "nf-run-lock-upgrades",
    "nf-run-lock-change",
    "nf-run-lock-catalog",
    "nf-recipe-diff",
    "nf-recipe-upgrades",
    "nf-recipe-migration",
    "nf-reference-impact",
    "nf-reference-impact-verify",
    "nf-reference-location",
    "nf-reference-impact-saved",
    "nf-package-manifest",
    "nf-package-source",
    "nf-package-install",
    "nf-package-detail",
    "nf-package-installed-list",
    "nf-package-verify",
    "nf-package-audit",
    "nf-package-audit-list",
    "nf-package-operation",
    "nf-object-type",
    "nf-object-instance",
    "nf-object-type-check",
    "nf-object-type-list",
    "nf-object-type-show",
    "nf-object-check",
    "nf-object-instance-list",
    "nf-object-instance-show",
    "nf-object-search",
    "nf-object-revalidate",
    "nf-object-export",
    "nf-object-operation",
    "nf-dataset-contract",
    "nf-dataset",
    "nf-dataset-slot",
    "nf-dataset-binding",
    "nf-dataset-contract-check",
    "nf-dataset-check",
    "nf-dataset-verify",
    "nf-dataset-binding-check",
    "nf-dataset-swap",
    "nf-dataset-reassemble",
    "nf-dataset-manifest",
    "nf-dataset-operation",
    "nf-computed-number",
    "nf-computed-number-check",
    "nf-computed-number-eval",
    "nf-computed-number-trace",
    "nf-computed-number-operation",
    "nf-computed-number-render",
    "nf-data-stale",
    "nf-data-stale-preflight",
    "nf-data-stale-operation",
    "nf-length-budget",
    "nf-length-check",
    "nf-length-verify",
    "nf-length-operation",
    "nf-quantity",
    "nf-point-unit",
    "nf-point-view",
    "nf-point-usage",
    "nf-input-mapping",
    "nf-input-mapping-operation",
    "nf-delivery-form",
    "nf-delivery-form-check",
    "nf-projection-graph",
    "nf-projection-spec",
    "nf-projection-impact",
    "nf-projection-operation",
    "nf-card-rule",
    "nf-card-deck",
    "nf-card-diff",
    "nf-card-operation",
    "nf-qa-rule",
    "nf-qa-set",
    "nf-qa-source-map",
    "nf-qa-operation",
    "nf-consistency-policy",
    "nf-consistency-report",
    "nf-form-template",
    "nf-form-sample",
    "nf-start-state",
    "nf-form-preview",
    "nf-form-preview-verify",
    "nf-form-preview-source",
    "nf-input-fingerprint-lock",
    "nf-input-fingerprint-diff",
    "nf-input-fingerprint-verify",
    "nf-rebuild-report",
    "nf-rebuild-verify",
    "nf-rebuild-save",
    "nf-rebuild-report-list",
    "nf-change-impact",
    "nf-impact-rebuild-result",
    "nf-impact-report-save",
    "nf-impact-report-verify",
    "nf-impact-report-list",
    "nf-environment-fingerprint",
    "nf-environment-diff",
    "nf-environment-list",
    "nf-environment-save",
    "nf-runtime-variables",
    "nf-runtime-variables-diff",
    "nf-variable-usage",
    "nf-variable-audit",
    "nf-runtime-variables-list",
    "nf-runtime-variables-operation",
    "nf-regression-suite",
    "nf-regression-report",
    "nf-regression-suite-validate",
    "nf-regression-suite-save",
    "nf-regression-suite-list",
    "nf-regression-report-save",
    "nf-regression-report-verify",
    "nf-regression-report-list",
    "nf-regression-deliverable",
    "nf-assembly-diff",
    "nf-assembly-diff-verify",
    "nf-assembly-diff-save",
    "nf-assembly-diff-list",
    "nf-assembly-diff-source",
    "nf-diff-accept",
    "nf-diff-acceptance-list",
    "nf-slot-task",
    "nf-slot-task-submission",
    "nf-slot-task-acceptance",
    "nf-slot-task-validate",
    "nf-slot-task-slots",
    "nf-slot-task-list",
    "nf-slot-task-verify",
    "nf-slot-task-chain",
    "nf-slot-task-operation",
    "nf-candidate-batch",
    "nf-candidate-item",
    "nf-candidate-acceptance",
    "nf-candidate-operation",
    "nf-candidate-show",
    "nf-candidate-list",
    "nf-candidate-diff",
    "nf-candidate-verify",
    "nf-ai-doc",
    "nf-ai-action",
    "nf-action-journal",
    "nf-action-kinds",
    "nf-action-session-list",
    "nf-action-replay",
    "nf-action-verify",
    "nf-action-operation",
    "nf-context-manifest",
    "nf-context-list",
    "nf-context-verify",
    "nf-constraint-pack",
    "nf-constraint-report",
    "nf-constraint-list",
    "nf-constraint-validate",
    "nf-constraint-attachment",
    "nf-provider-capability",
    "nf-routing-request",
    "nf-provider-list",
    "nf-provider-validate",
    "nf-route-plan",
    "nf-route-list",
    "nf-route-verify",
    "nf-provider-needs-attachment",
    "nf-local-provider",
    "nf-local-provider-list",
    "nf-local-check",
    "nf-local-run",
    "nf-local-run-list",
    "nf-local-run-verify",
    "nf-ai-provenance",
    "nf-ai-ledger",
    "nf-ai-ledger-append",
    "nf-ai-history",
    "nf-ai-trace",
    "nf-ai-ledger-verify",
    "nf-ai-ledger-export",
    "nf-ai-ledger-export-manifest",
    "nf-task-profile",
    "nf-offline-task-package",
    "nf-task-result",
    "nf-task-confirmation",
    "nf-task-confirm-receipt",
    "nf-task-result-import",
    "nf-task-result-verify",
    "nf-task-result-list",
    "nf-offline-task-package-inspect",
    "nf-offline-task-package-verify",
    "nf-offline-task-package-export",
    "nf-offline-task-package-list",
    "nf-task-center",
    "nf-task-center-operation",
    "nf-task-center-list",
    "nf-task-center-log",
    "nf-task-center-verify",
    "nf-my-action",
    "nf-my-action-operation",
    "nf-my-action-list",
    "nf-my-action-show",
    "nf-my-action-run",
    "nf-protection-lock",
    "nf-protection-lock-operation",
    "nf-protection-lock-list",
    "nf-protection-lock-show",
    "nf-protection-lock-digest",
    "nf-protection-guard",
    "nf-workspace-bundle",
    "nf-workspace-bundle-export",
    "nf-workspace-bundle-import",
    "nf-workspace-bundle-verify",
    "nf-workspace-bundle-show",
    "nf-workspace-bundle-list",
    "nf-assembly-view",
    "nf-assembly-view-selection",
    "nf-assembly-view-actions",
    "nf-assembly-view-operation",
    "nf-reading-set",
    "nf-reading-route-index",
    "nf-reading-set-verify",
    "nf-reading-set-gate",
    "nf-reading-set-cites",
    "nf-reading-set-list",
    "nf-reading-set-operation",
    "nf-reading-set-attachment",
    "nf-evidence-gap-report",
    "nf-evidence-gap-link",
    "nf-evidence-gap-list",
    "nf-evidence-gap-operation",
    "nf-human-confirmation",
    "nf-human-confirmation-batch",
    "nf-human-confirm-operation",
    "nf-human-confirmation-list",
    "nf-human-confirm-verify",
    "nf-human-gate",
    "nf-human-gate-action",
    "nf-asset-v2",
    "nf-port-contract",
    "nf-port-provider",
    "nf-port-route-plan",
    "nf-port-closure-plan",
    "nf-template-route-plan",
    "nf-order-route-plan",
    "nf-order-batch-route-plan",
    "nf-port-plan-stale-diff",
    "nf-asset-ledger-verify",
    "nf-port-exec-result",
    "nf-port-plan-exec",
];

macro_rules! embed_schemas {
    ($($name:literal => $path:literal),* $(,)?) => {{
        let mut m: BTreeMap<&'static str, Value> = BTreeMap::new();
        $(
            m.insert($name, serde_json::from_str(include_str!($path)).expect(concat!("schema ", $name, " 非法 JSON")));
        )*
        m
    }};
}

pub fn schemas() -> &'static BTreeMap<&'static str, Value> {
    static S: OnceLock<BTreeMap<&'static str, Value>> = OnceLock::new();
    S.get_or_init(|| {
        embed_schemas!(
            "nf-pack" => "../../schema/nf-pack.schema.json",
            "nf-module" => "../../schema/nf-module.schema.json",
            "nf-import" => "../../schema/nf-import.schema.json",
            "nf-doc" => "../../schema/nf-doc.schema.json",
            "nf-md-spec" => "../../schema/nf-md-spec.schema.json",
            "nf-pipeline-graph" => "../../schema/nf-pipeline-graph.schema.json",
            "nf-protocol-pack" => "../../schema/nf-protocol-pack.schema.json",
            "nf-assembly-plan" => "../../schema/nf-assembly-plan.schema.json",
            "nf-validate-report" => "../../schema/nf-validate-report.schema.json",
            "nf-assemble-result" => "../../schema/nf-assemble-result.schema.json",
            "nf-export-manifest" => "../../schema/nf-export-manifest.schema.json",
            "nf-backup" => "../../schema/nf-backup.schema.json",
            "nf-template" => "../../schema/nf-template.schema.json",
            "nf-pack-update" => "../../schema/nf-pack-update.schema.json",
            "nf-overlay" => "../../schema/nf-overlay.schema.json",
            "nf-project" => "../../schema/nf-project.schema.json",
            "nf-draft" => "../../schema/nf-draft.schema.json",
            "nf-recipe" => "../../schema/nf-recipe.schema.json",
            "nf-recipe-card" => "../../schema/nf-recipe-card.schema.json",
            "nf-recipe-reflow" => "../../schema/nf-recipe-reflow.schema.json",
            "nf-recipe-reflow-check" => "../../schema/nf-recipe-reflow-check.schema.json",
            "nf-recipe-induction" => "../../schema/nf-recipe-induction.schema.json",
            "nf-recipe-induction-check" => "../../schema/nf-recipe-induction-check.schema.json",
            "nf-recipe-recording" => "../../schema/nf-recipe-recording.schema.json",
            "nf-recipe-recording-replay" => "../../schema/nf-recipe-recording-replay.schema.json",
            "nf-recipe-recording-check" => "../../schema/nf-recipe-recording-check.schema.json",
            "nf-param-check" => "../../schema/nf-param-check.schema.json",
            "nf-param-table" => "../../schema/nf-param-table.schema.json",
            "nf-param-diff" => "../../schema/nf-param-diff.schema.json",
            "nf-suggestion" => "../../schema/nf-suggestion.schema.json",
            "nf-agent-plan" => "../../schema/nf-agent-plan.schema.json",
            "nf-agent-policy" => "../../schema/nf-agent-policy.schema.json",
            "nf-iade-workspace" => "../../schema/nf-iade-workspace.schema.json",
            "nf-iade-source" => "../../schema/nf-iade-source.schema.json",
            "nf-iade-document" => "../../schema/nf-iade-document.schema.json",
            "nf-iade-block" => "../../schema/nf-iade-block.schema.json",
            "nf-iade-asset" => "../../schema/nf-iade-asset.schema.json",
            "nf-iade-ccos-task" => "../../schema/nf-iade-ccos-task.schema.json",
            "nf-iade-ccos-result" => "../../schema/nf-iade-ccos-result.schema.json",
            "nf-iade-catalog" => "../../schema/nf-iade-catalog.schema.json",
            "nf-iade-annotation" => "../../schema/nf-iade-annotation.schema.json",
            "nf-iade-claim" => "../../schema/nf-iade-claim.schema.json",
            "nf-artifact-graph" => "../../schema/nf-artifact-graph.schema.json",
            "nf-artifact-task" => "../../schema/nf-artifact-task.schema.json",
            "nf-artifact-patch" => "../../schema/nf-artifact-patch.schema.json",
            "nf-agent-plan-check" => "../../schema/nf-agent-plan-check.schema.json",
            "nf-tool-spec" => "../../schema/nf-tool-spec.schema.json",
            "nf-block-spec" => "../../schema/nf-block-spec.schema.json",
            "nf-transform" => "../../schema/nf-transform.schema.json",
            "nf-policy" => "../../schema/nf-policy.schema.json",
            "nf-layout-spec" => "../../schema/nf-layout-spec.schema.json",
            "nf-eval" => "../../schema/nf-eval.schema.json",
            "nf-device" => "../../schema/nf-device.schema.json",
            "nf-sync-state" => "../../schema/nf-sync-state.schema.json",
            "nf-sync-bundle" => "../../schema/nf-sync-bundle.schema.json",
            "nf-conflict" => "../../schema/nf-conflict.schema.json",
            "ccos-task" => "../../schema/ccos-task.schema.json",
            "ccos-result" => "../../schema/ccos-result.schema.json",
            "nf-sdir" => "../../schema/nf-sdir.schema.json",
            "nf-build-graph" => "../../schema/nf-build-graph.schema.json",
            "nf-evidence" => "../../schema/nf-evidence.schema.json",
            "nf-extension" => "../../schema/nf-extension.schema.json",
            "nf-claim-ledger" => "../../schema/nf-claim-ledger.schema.json",
            "nf-budget" => "../../schema/nf-budget.schema.json",
            "nf-migration" => "../../schema/nf-migration.schema.json",
            "nf-audit" => "../../schema/nf-audit.schema.json",
            "nf-trust-root" => "../../schema/nf-trust-root.schema.json",
            "nf-report" => "../../schema/nf-report.schema.json",
            "nf-preset" => "../../schema/nf-preset.schema.json",
            "nf-portable" => "../../schema/nf-portable.schema.json",
            "nf-review" => "../../schema/nf-review.schema.json",
            "nf-handoff" => "../../schema/nf-handoff.schema.json",
            "nf-library" => "../../schema/nf-library.schema.json",
            "nf-activity" => "../../schema/nf-activity.schema.json",
            "nf-contract-ir" => "../../schema/nf-contract-ir.schema.json",
            "nf-contract-result" => "../../schema/nf-contract-result.schema.json",
            "nf-build" => "../../schema/nf-build.schema.json",
            "nf-fragment" => "../../schema/nf-fragment.schema.json",
            "nf-composition" => "../../schema/nf-composition.schema.json",
            "nf-source" => "../../schema/nf-source.schema.json",
            "nf-source-chain" => "../../schema/nf-source-chain.schema.json",
            "nf-macro" => "../../schema/nf-macro.schema.json",
            "nf-ai-run" => "../../schema/nf-ai-run.schema.json",
            "nf-prompt-pack" => "../../schema/nf-prompt-pack.schema.json",
            "nf-pipeline-graph-v2" => "../../schema/nf-pipeline-graph-v2.schema.json",
            "nf-assembly-plan-v2" => "../../schema/nf-assembly-plan-v2.schema.json",
            "nf-run-state" => "../../schema/nf-run-state.schema.json",
            "nf-edit" => "../../schema/nf-edit.schema.json",
            "nf-pack-set-lock" => "../../schema/nf-pack-set-lock.schema.json",
            "nf-capability-grant" => "../../schema/nf-capability-grant.schema.json",
            "nf-block" => "../../schema/nf-block.schema.json",
            "nf-asset" => "../../schema/nf-asset.schema.json",
            "nf-variant" => "../../schema/nf-variant.schema.json",
            "nf-series" => "../../schema/nf-series.schema.json",
            "nf-job" => "../../schema/nf-job.schema.json",
            "nf-production-order" => "../../schema/nf-production-order.schema.json",
            "nf-dry-run" => "../../schema/nf-dry-run.schema.json",
            "nf-can-build" => "../../schema/nf-can-build.schema.json",
            "nf-can-build-inventory" => "../../schema/nf-can-build-inventory.schema.json",
            "nf-order-proposal" => "../../schema/nf-order-proposal.schema.json",
            "nf-object-address" => "../../schema/nf-object-address.schema.json",
            "nf-address-result" => "../../schema/nf-address-result.schema.json",
            "nf-address-alias" => "../../schema/nf-address-alias.schema.json",
            "nf-capability-registry" => "../../schema/nf-capability-registry.schema.json",
            "nf-provenance" => "../../schema/nf-provenance.schema.json",
            "nf-source-card" => "../../schema/nf-source-card.schema.json",
            "nf-style" => "../../schema/nf-style.schema.json",
            "nf-reader" => "../../schema/nf-reader.schema.json",
            "nf-reader-state" => "../../schema/nf-reader-state.schema.json",
            "nf-quality-lite" => "../../schema/nf-quality-lite.schema.json",
            "nf-search" => "../../schema/nf-search.schema.json",
            "nf-agent-trace" => "../../schema/nf-agent-trace.schema.json",
            "nf-agent-trace-v2" => "../../schema/nf-agent-trace-v2.schema.json",
            "nf-agent-trace-check" => "../../schema/nf-agent-trace-check.schema.json",
            "nf-agent-execute" => "../../schema/nf-agent-execute.schema.json",
            "nf-repro-bundle" => "../../schema/nf-repro-bundle.schema.json",
            "nf-repro-verify" => "../../schema/nf-repro-verify.schema.json",
            "nf-repro-rebuild" => "../../schema/nf-repro-rebuild.schema.json",
            "nf-repro-import" => "../../schema/nf-repro-import.schema.json",
            "nf-run-lock" => "../../schema/nf-run-lock.schema.json",
            "nf-run-lock-verify" => "../../schema/nf-run-lock-verify.schema.json",
            "nf-run-lock-upgrades" => "../../schema/nf-run-lock-upgrades.schema.json",
            "nf-run-lock-change" => "../../schema/nf-run-lock-change.schema.json",
            "nf-run-lock-catalog" => "../../schema/nf-run-lock-catalog.schema.json",
            "nf-recipe-diff" => "../../schema/nf-recipe-diff.schema.json",
            "nf-recipe-upgrades" => "../../schema/nf-recipe-upgrades.schema.json",
            "nf-recipe-migration" => "../../schema/nf-recipe-migration.schema.json",
            "nf-reference-impact" => "../../schema/nf-reference-impact.schema.json",
            "nf-reference-impact-verify" => "../../schema/nf-reference-impact-verify.schema.json",
            "nf-reference-location" => "../../schema/nf-reference-location.schema.json",
            "nf-reference-impact-saved" => "../../schema/nf-reference-impact-saved.schema.json",
            "nf-package-manifest" => "../../schema/nf-package-manifest.schema.json",
            "nf-package-source" => "../../schema/nf-package-source.schema.json",
            "nf-package-install" => "../../schema/nf-package-install.schema.json",
            "nf-package-detail" => "../../schema/nf-package-detail.schema.json",
            "nf-package-installed-list" => "../../schema/nf-package-installed-list.schema.json",
            "nf-package-verify" => "../../schema/nf-package-verify.schema.json",
            "nf-package-audit" => "../../schema/nf-package-audit.schema.json",
            "nf-package-audit-list" => "../../schema/nf-package-audit-list.schema.json",
            "nf-package-operation" => "../../schema/nf-package-operation.schema.json",
            "nf-object-type" => "../../schema/nf-object-type.schema.json",
            "nf-object-instance" => "../../schema/nf-object-instance.schema.json",
            "nf-object-type-check" => "../../schema/nf-object-type-check.schema.json",
            "nf-object-type-list" => "../../schema/nf-object-type-list.schema.json",
            "nf-object-type-show" => "../../schema/nf-object-type-show.schema.json",
            "nf-object-check" => "../../schema/nf-object-check.schema.json",
            "nf-object-instance-list" => "../../schema/nf-object-instance-list.schema.json",
            "nf-object-instance-show" => "../../schema/nf-object-instance-show.schema.json",
            "nf-object-search" => "../../schema/nf-object-search.schema.json",
            "nf-object-revalidate" => "../../schema/nf-object-revalidate.schema.json",
            "nf-object-export" => "../../schema/nf-object-export.schema.json",
            "nf-object-operation" => "../../schema/nf-object-operation.schema.json",
            "nf-dataset-contract" => "../../schema/nf-dataset-contract.schema.json",
            "nf-dataset" => "../../schema/nf-dataset.schema.json",
            "nf-dataset-slot" => "../../schema/nf-dataset-slot.schema.json",
            "nf-dataset-binding" => "../../schema/nf-dataset-binding.schema.json",
            "nf-dataset-contract-check" => "../../schema/nf-dataset-contract-check.schema.json",
            "nf-dataset-check" => "../../schema/nf-dataset-check.schema.json",
            "nf-dataset-verify" => "../../schema/nf-dataset-verify.schema.json",
            "nf-dataset-binding-check" => "../../schema/nf-dataset-binding-check.schema.json",
            "nf-dataset-swap" => "../../schema/nf-dataset-swap.schema.json",
            "nf-dataset-reassemble" => "../../schema/nf-dataset-reassemble.schema.json",
            "nf-dataset-manifest" => "../../schema/nf-dataset-manifest.schema.json",
            "nf-dataset-operation" => "../../schema/nf-dataset-operation.schema.json",
            "nf-computed-number" => "../../schema/nf-computed-number.schema.json",
            "nf-computed-number-check" => "../../schema/nf-computed-number-check.schema.json",
            "nf-computed-number-eval" => "../../schema/nf-computed-number-eval.schema.json",
            "nf-computed-number-trace" => "../../schema/nf-computed-number-trace.schema.json",
            "nf-computed-number-operation" => "../../schema/nf-computed-number-operation.schema.json",
            "nf-computed-number-render" => "../../schema/nf-computed-number-render.schema.json",
            "nf-data-stale" => "../../schema/nf-data-stale.schema.json",
            "nf-data-stale-preflight" => "../../schema/nf-data-stale-preflight.schema.json",
            "nf-data-stale-operation" => "../../schema/nf-data-stale-operation.schema.json",
            "nf-length-budget" => "../../schema/nf-length-budget.schema.json",
            "nf-length-check" => "../../schema/nf-length-check.schema.json",
            "nf-length-verify" => "../../schema/nf-length-verify.schema.json",
    "nf-length-operation" => "../../schema/nf-length-operation.schema.json",
    "nf-quantity" => "../../schema/nf-quantity.schema.json",
    "nf-input-mapping" => "../../schema/nf-input-mapping.schema.json",
    "nf-input-mapping-operation" => "../../schema/nf-input-mapping-operation.schema.json",
    "nf-point-unit" => "../../schema/nf-point-unit.schema.json",
    "nf-point-view" => "../../schema/nf-point-view.schema.json",
    "nf-point-usage" => "../../schema/nf-point-usage.schema.json",
    "nf-delivery-form" => "../../schema/nf-delivery-form.schema.json",
    "nf-delivery-form-check" => "../../schema/nf-delivery-form-check.schema.json",
    "nf-projection-graph" => "../../schema/nf-projection-graph.schema.json",
    "nf-projection-spec" => "../../schema/nf-projection-spec.schema.json",
    "nf-projection-impact" => "../../schema/nf-projection-impact.schema.json",
    "nf-projection-operation" => "../../schema/nf-projection-operation.schema.json",
    "nf-qa-rule" => "../../schema/nf-qa-rule.schema.json",
    "nf-qa-set" => "../../schema/nf-qa-set.schema.json",
    "nf-qa-source-map" => "../../schema/nf-qa-source-map.schema.json",
    "nf-qa-operation" => "../../schema/nf-qa-operation.schema.json",
    "nf-card-rule" => "../../schema/nf-card-rule.schema.json",
    "nf-card-deck" => "../../schema/nf-card-deck.schema.json",
    "nf-card-diff" => "../../schema/nf-card-diff.schema.json",
    "nf-card-operation" => "../../schema/nf-card-operation.schema.json",
    "nf-consistency-policy" => "../../schema/nf-consistency-policy.schema.json",
    "nf-consistency-report" => "../../schema/nf-consistency-report.schema.json",
    "nf-form-template" => "../../schema/nf-form-template.schema.json",
    "nf-form-sample" => "../../schema/nf-form-sample.schema.json",
    "nf-start-state" => "../../schema/nf-start-state.schema.json",
    "nf-form-preview" => "../../schema/nf-form-preview.schema.json",
    "nf-form-preview-verify" => "../../schema/nf-form-preview-verify.schema.json",
    "nf-form-preview-source" => "../../schema/nf-form-preview-source.schema.json",
    "nf-input-fingerprint-lock" => "../../schema/nf-input-fingerprint-lock.schema.json",
    "nf-input-fingerprint-diff" => "../../schema/nf-input-fingerprint-diff.schema.json",
    "nf-input-fingerprint-verify" => "../../schema/nf-input-fingerprint-verify.schema.json",
    "nf-rebuild-report" => "../../schema/nf-rebuild-report.schema.json",
    "nf-rebuild-verify" => "../../schema/nf-rebuild-verify.schema.json",
    "nf-rebuild-save" => "../../schema/nf-rebuild-save.schema.json",
    "nf-rebuild-report-list" => "../../schema/nf-rebuild-report-list.schema.json",
    "nf-change-impact" => "../../schema/nf-change-impact.schema.json",
    "nf-impact-rebuild-result" => "../../schema/nf-impact-rebuild-result.schema.json",
    "nf-impact-report-save" => "../../schema/nf-impact-report-save.schema.json",
    "nf-impact-report-verify" => "../../schema/nf-impact-report-verify.schema.json",
            "nf-impact-report-list" => "../../schema/nf-impact-report-list.schema.json",
            "nf-environment-fingerprint" => "../../schema/nf-environment-fingerprint.schema.json",
            "nf-environment-diff" => "../../schema/nf-environment-diff.schema.json",
            "nf-environment-list" => "../../schema/nf-environment-list.schema.json",
            "nf-environment-save" => "../../schema/nf-environment-save.schema.json",
            "nf-runtime-variables" => "../../schema/nf-runtime-variables.schema.json",
            "nf-runtime-variables-diff" => "../../schema/nf-runtime-variables-diff.schema.json",
            "nf-variable-usage" => "../../schema/nf-variable-usage.schema.json",
            "nf-variable-audit" => "../../schema/nf-variable-audit.schema.json",
            "nf-runtime-variables-list" => "../../schema/nf-runtime-variables-list.schema.json",
            "nf-runtime-variables-operation" => "../../schema/nf-runtime-variables-operation.schema.json",
            "nf-regression-suite" => "../../schema/nf-regression-suite.schema.json",
            "nf-regression-report" => "../../schema/nf-regression-report.schema.json",
            "nf-regression-suite-validate" => "../../schema/nf-regression-suite-validate.schema.json",
            "nf-regression-suite-save" => "../../schema/nf-regression-suite-save.schema.json",
            "nf-regression-suite-list" => "../../schema/nf-regression-suite-list.schema.json",
            "nf-regression-report-save" => "../../schema/nf-regression-report-save.schema.json",
            "nf-regression-report-verify" => "../../schema/nf-regression-report-verify.schema.json",
            "nf-regression-report-list" => "../../schema/nf-regression-report-list.schema.json",
            "nf-regression-deliverable" => "../../schema/nf-regression-deliverable.schema.json",
            "nf-assembly-diff" => "../../schema/nf-assembly-diff.schema.json",
            "nf-assembly-diff-verify" => "../../schema/nf-assembly-diff-verify.schema.json",
            "nf-assembly-diff-save" => "../../schema/nf-assembly-diff-save.schema.json",
            "nf-assembly-diff-list" => "../../schema/nf-assembly-diff-list.schema.json",
            "nf-assembly-diff-source" => "../../schema/nf-assembly-diff-source.schema.json",
            "nf-diff-accept" => "../../schema/nf-diff-accept.schema.json",
            "nf-diff-acceptance-list" => "../../schema/nf-diff-acceptance-list.schema.json",
            "nf-slot-task" => "../../schema/nf-slot-task.schema.json",
            "nf-slot-task-submission" => "../../schema/nf-slot-task-submission.schema.json",
            "nf-slot-task-acceptance" => "../../schema/nf-slot-task-acceptance.schema.json",
            "nf-slot-task-validate" => "../../schema/nf-slot-task-validate.schema.json",
            "nf-slot-task-slots" => "../../schema/nf-slot-task-slots.schema.json",
            "nf-slot-task-list" => "../../schema/nf-slot-task-list.schema.json",
            "nf-slot-task-verify" => "../../schema/nf-slot-task-verify.schema.json",
            "nf-slot-task-chain" => "../../schema/nf-slot-task-chain.schema.json",
            "nf-slot-task-operation" => "../../schema/nf-slot-task-operation.schema.json",
            "nf-candidate-batch" => "../../schema/nf-candidate-batch.schema.json",
            "nf-candidate-item" => "../../schema/nf-candidate-item.schema.json",
            "nf-candidate-acceptance" => "../../schema/nf-candidate-acceptance.schema.json",
            "nf-candidate-operation" => "../../schema/nf-candidate-operation.schema.json",
            "nf-candidate-show" => "../../schema/nf-candidate-show.schema.json",
            "nf-candidate-list" => "../../schema/nf-candidate-list.schema.json",
            "nf-candidate-diff" => "../../schema/nf-candidate-diff.schema.json",
            "nf-candidate-verify" => "../../schema/nf-candidate-verify.schema.json",
            "nf-ai-doc" => "../../schema/nf-ai-doc.schema.json",
            "nf-ai-action" => "../../schema/nf-ai-action.schema.json",
            "nf-action-journal" => "../../schema/nf-action-journal.schema.json",
            "nf-action-kinds" => "../../schema/nf-action-kinds.schema.json",
            "nf-action-session-list" => "../../schema/nf-action-session-list.schema.json",
            "nf-action-replay" => "../../schema/nf-action-replay.schema.json",
            "nf-action-verify" => "../../schema/nf-action-verify.schema.json",
            "nf-action-operation" => "../../schema/nf-action-operation.schema.json",
            "nf-context-manifest" => "../../schema/nf-context-manifest.schema.json",
            "nf-context-list" => "../../schema/nf-context-list.schema.json",
            "nf-context-verify" => "../../schema/nf-context-verify.schema.json",
            "nf-constraint-pack" => "../../schema/nf-constraint-pack.schema.json",
            "nf-constraint-report" => "../../schema/nf-constraint-report.schema.json",
            "nf-constraint-list" => "../../schema/nf-constraint-list.schema.json",
            "nf-constraint-validate" => "../../schema/nf-constraint-validate.schema.json",
            "nf-constraint-attachment" => "../../schema/nf-constraint-attachment.schema.json",
            "nf-provider-capability" => "../../schema/nf-provider-capability.schema.json",
            "nf-routing-request" => "../../schema/nf-routing-request.schema.json",
            "nf-provider-list" => "../../schema/nf-provider-list.schema.json",
            "nf-provider-validate" => "../../schema/nf-provider-validate.schema.json",
            "nf-route-plan" => "../../schema/nf-route-plan.schema.json",
            "nf-route-list" => "../../schema/nf-route-list.schema.json",
            "nf-route-verify" => "../../schema/nf-route-verify.schema.json",
            "nf-provider-needs-attachment" => "../../schema/nf-provider-needs-attachment.schema.json",
            "nf-local-provider" => "../../schema/nf-local-provider.schema.json",
            "nf-local-provider-list" => "../../schema/nf-local-provider-list.schema.json",
            "nf-local-check" => "../../schema/nf-local-check.schema.json",
            "nf-local-run" => "../../schema/nf-local-run.schema.json",
            "nf-local-run-list" => "../../schema/nf-local-run-list.schema.json",
            "nf-local-run-verify" => "../../schema/nf-local-run-verify.schema.json",
            "nf-ai-provenance" => "../../schema/nf-ai-provenance.schema.json",
            "nf-ai-ledger" => "../../schema/nf-ai-ledger.schema.json",
            "nf-ai-ledger-append" => "../../schema/nf-ai-ledger-append.schema.json",
            "nf-ai-history" => "../../schema/nf-ai-history.schema.json",
            "nf-ai-trace" => "../../schema/nf-ai-trace.schema.json",
            "nf-ai-ledger-verify" => "../../schema/nf-ai-ledger-verify.schema.json",
            "nf-ai-ledger-export" => "../../schema/nf-ai-ledger-export.schema.json",
            "nf-ai-ledger-export-manifest" => "../../schema/nf-ai-ledger-export-manifest.schema.json",
            "nf-task-profile" => "../../schema/nf-task-profile.schema.json",
            "nf-offline-task-package" => "../../schema/nf-offline-task-package.schema.json",
            "nf-task-result" => "../../schema/nf-task-result.schema.json",
            "nf-task-confirmation" => "../../schema/nf-task-confirmation.schema.json",
            "nf-task-confirm-receipt" => "../../schema/nf-task-confirm-receipt.schema.json",
            "nf-task-result-import" => "../../schema/nf-task-result-import.schema.json",
            "nf-task-result-verify" => "../../schema/nf-task-result-verify.schema.json",
            "nf-task-result-list" => "../../schema/nf-task-result-list.schema.json",
            "nf-offline-task-package-inspect" => "../../schema/nf-offline-task-package-inspect.schema.json",
            "nf-offline-task-package-verify" => "../../schema/nf-offline-task-package-verify.schema.json",
            "nf-offline-task-package-export" => "../../schema/nf-offline-task-package-export.schema.json",
            "nf-offline-task-package-list" => "../../schema/nf-offline-task-package-list.schema.json",
            "nf-task-center" => "../../schema/nf-task-center.schema.json",
            "nf-task-center-operation" => "../../schema/nf-task-center-operation.schema.json",
            "nf-task-center-list" => "../../schema/nf-task-center-list.schema.json",
            "nf-task-center-log" => "../../schema/nf-task-center-log.schema.json",
            "nf-task-center-verify" => "../../schema/nf-task-center-verify.schema.json",
            "nf-my-action" => "../../schema/nf-my-action.schema.json",
            "nf-my-action-operation" => "../../schema/nf-my-action-operation.schema.json",
            "nf-my-action-list" => "../../schema/nf-my-action-list.schema.json",
            "nf-my-action-show" => "../../schema/nf-my-action-show.schema.json",
            "nf-my-action-run" => "../../schema/nf-my-action-run.schema.json",
            "nf-protection-lock" => "../../schema/nf-protection-lock.schema.json",
            "nf-protection-lock-operation" => "../../schema/nf-protection-lock-operation.schema.json",
            "nf-protection-lock-list" => "../../schema/nf-protection-lock-list.schema.json",
            "nf-protection-lock-show" => "../../schema/nf-protection-lock-show.schema.json",
            "nf-protection-lock-digest" => "../../schema/nf-protection-lock-digest.schema.json",
            "nf-protection-guard" => "../../schema/nf-protection-guard.schema.json",
            "nf-workspace-bundle" => "../../schema/nf-workspace-bundle.schema.json",
            "nf-workspace-bundle-export" => "../../schema/nf-workspace-bundle-export.schema.json",
            "nf-workspace-bundle-import" => "../../schema/nf-workspace-bundle-import.schema.json",
            "nf-workspace-bundle-verify" => "../../schema/nf-workspace-bundle-verify.schema.json",
            "nf-workspace-bundle-show" => "../../schema/nf-workspace-bundle-show.schema.json",
            "nf-workspace-bundle-list" => "../../schema/nf-workspace-bundle-list.schema.json",
            "nf-assembly-view" => "../../schema/nf-assembly-view.schema.json",
            "nf-assembly-view-selection" => "../../schema/nf-assembly-view-selection.schema.json",
            "nf-assembly-view-actions" => "../../schema/nf-assembly-view-actions.schema.json",
            "nf-assembly-view-operation" => "../../schema/nf-assembly-view-operation.schema.json",
            "nf-reading-set" => "../../schema/nf-reading-set.schema.json",
            "nf-reading-route-index" => "../../schema/nf-reading-route-index.schema.json",
            "nf-reading-set-verify" => "../../schema/nf-reading-set-verify.schema.json",
            "nf-reading-set-gate" => "../../schema/nf-reading-set-gate.schema.json",
            "nf-reading-set-cites" => "../../schema/nf-reading-set-cites.schema.json",
            "nf-reading-set-list" => "../../schema/nf-reading-set-list.schema.json",
            "nf-reading-set-operation" => "../../schema/nf-reading-set-operation.schema.json",
            "nf-reading-set-attachment" => "../../schema/nf-reading-set-attachment.schema.json",
            "nf-evidence-gap-report" => "../../schema/nf-evidence-gap-report.schema.json",
            "nf-evidence-gap-link" => "../../schema/nf-evidence-gap-link.schema.json",
            "nf-evidence-gap-list" => "../../schema/nf-evidence-gap-list.schema.json",
            "nf-evidence-gap-operation" => "../../schema/nf-evidence-gap-operation.schema.json",
            "nf-human-confirmation" => "../../schema/nf-human-confirmation.schema.json",
            "nf-human-confirmation-batch" => "../../schema/nf-human-confirmation-batch.schema.json",
            "nf-human-confirm-operation" => "../../schema/nf-human-confirm-operation.schema.json",
            "nf-human-confirmation-list" => "../../schema/nf-human-confirmation-list.schema.json",
            "nf-human-confirm-verify" => "../../schema/nf-human-confirm-verify.schema.json",
            "nf-human-gate" => "../../schema/nf-human-gate.schema.json",
            "nf-human-gate-action" => "../../schema/nf-human-gate-action.schema.json",
            "nf-asset-v2" => "../../schema/asset/nf-asset-v2.schema.json",
            "nf-port-contract" => "../../schema/port/nf-port-contract.schema.json",
            "nf-port-provider" => "../../schema/port/nf-port-provider.schema.json",
            "nf-port-route-plan" => "../../schema/port/nf-port-route-plan.schema.json",
            "nf-port-closure-plan" => "../../schema/port/nf-port-closure-plan.schema.json",
            "nf-template-route-plan" => "../../schema/port/nf-template-route-plan.schema.json",
            "nf-order-route-plan" => "../../schema/port/nf-order-route-plan.schema.json",
            "nf-order-batch-route-plan" => "../../schema/port/nf-order-batch-route-plan.schema.json",
            "nf-port-plan-stale-diff" => "../../schema/port/nf-port-plan-stale-diff.schema.json",
            "nf-asset-ledger-verify" => "../../schema/asset/nf-asset-ledger-verify.schema.json",
            "nf-port-exec-result" => "../../schema/port/nf-port-exec-result.schema.json",
            "nf-port-plan-exec" => "../../schema/port/nf-port-plan-exec.schema.json",
        )
    })
}

macro_rules! lazy_schema {
    ($name:expr) => {
        match $name {
        "nf-pack" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-pack.schema.json")).expect(concat!("schema ", "nf-pack", " 非法 JSON"))))
        },
        "nf-module" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-module.schema.json")).expect(concat!("schema ", "nf-module", " 非法 JSON"))))
        },
        "nf-import" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-import.schema.json")).expect(concat!("schema ", "nf-import", " 非法 JSON"))))
        },
        "nf-doc" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-doc.schema.json")).expect(concat!("schema ", "nf-doc", " 非法 JSON"))))
        },
        "nf-md-spec" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-md-spec.schema.json")).expect(concat!("schema ", "nf-md-spec", " 非法 JSON"))))
        },
        "nf-pipeline-graph" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-pipeline-graph.schema.json")).expect(concat!("schema ", "nf-pipeline-graph", " 非法 JSON"))))
        },
        "nf-protocol-pack" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-protocol-pack.schema.json")).expect(concat!("schema ", "nf-protocol-pack", " 非法 JSON"))))
        },
        "nf-assembly-plan" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-assembly-plan.schema.json")).expect(concat!("schema ", "nf-assembly-plan", " 非法 JSON"))))
        },
        "nf-validate-report" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-validate-report.schema.json")).expect(concat!("schema ", "nf-validate-report", " 非法 JSON"))))
        },
        "nf-assemble-result" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-assemble-result.schema.json")).expect(concat!("schema ", "nf-assemble-result", " 非法 JSON"))))
        },
        "nf-export-manifest" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-export-manifest.schema.json")).expect(concat!("schema ", "nf-export-manifest", " 非法 JSON"))))
        },
        "nf-backup" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-backup.schema.json")).expect(concat!("schema ", "nf-backup", " 非法 JSON"))))
        },
        "nf-template" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-template.schema.json")).expect(concat!("schema ", "nf-template", " 非法 JSON"))))
        },
        "nf-pack-update" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-pack-update.schema.json")).expect(concat!("schema ", "nf-pack-update", " 非法 JSON"))))
        },
        "nf-overlay" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-overlay.schema.json")).expect(concat!("schema ", "nf-overlay", " 非法 JSON"))))
        },
        "nf-project" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-project.schema.json")).expect(concat!("schema ", "nf-project", " 非法 JSON"))))
        },
        "nf-draft" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-draft.schema.json")).expect(concat!("schema ", "nf-draft", " 非法 JSON"))))
        },
        "nf-recipe" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-recipe.schema.json")).expect(concat!("schema ", "nf-recipe", " 非法 JSON"))))
        },
        "nf-recipe-card" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-recipe-card.schema.json")).expect(concat!("schema ", "nf-recipe-card", " 非法 JSON"))))
        },
        "nf-recipe-reflow" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-recipe-reflow.schema.json")).expect(concat!("schema ", "nf-recipe-reflow", " 非法 JSON"))))
        },
        "nf-recipe-reflow-check" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-recipe-reflow-check.schema.json")).expect(concat!("schema ", "nf-recipe-reflow-check", " 非法 JSON"))))
        },
        "nf-recipe-induction" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-recipe-induction.schema.json")).expect(concat!("schema ", "nf-recipe-induction", " 非法 JSON"))))
        },
        "nf-recipe-induction-check" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-recipe-induction-check.schema.json")).expect(concat!("schema ", "nf-recipe-induction-check", " 非法 JSON"))))
        },
        "nf-recipe-recording" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-recipe-recording.schema.json")).expect(concat!("schema ", "nf-recipe-recording", " 非法 JSON"))))
        },
        "nf-recipe-recording-replay" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-recipe-recording-replay.schema.json")).expect(concat!("schema ", "nf-recipe-recording-replay", " 非法 JSON"))))
        },
        "nf-recipe-recording-check" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-recipe-recording-check.schema.json")).expect(concat!("schema ", "nf-recipe-recording-check", " 非法 JSON"))))
        },
        "nf-param-check" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-param-check.schema.json")).expect(concat!("schema ", "nf-param-check", " 非法 JSON"))))
        },
        "nf-param-table" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-param-table.schema.json")).expect(concat!("schema ", "nf-param-table", " 非法 JSON"))))
        },
        "nf-param-diff" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-param-diff.schema.json")).expect(concat!("schema ", "nf-param-diff", " 非法 JSON"))))
        },
        "nf-suggestion" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-suggestion.schema.json")).expect(concat!("schema ", "nf-suggestion", " 非法 JSON"))))
        },
        "nf-agent-plan" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-agent-plan.schema.json")).expect(concat!("schema ", "nf-agent-plan", " 非法 JSON"))))
        },
        "nf-agent-policy" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-agent-policy.schema.json")).expect(concat!("schema ", "nf-agent-policy", " 非法 JSON"))))
        },
        "nf-iade-workspace" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-iade-workspace.schema.json")).expect(concat!("schema ", "nf-iade-workspace", " 非法 JSON"))))
        },
        "nf-iade-source" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-iade-source.schema.json")).expect(concat!("schema ", "nf-iade-source", " 非法 JSON"))))
        },
        "nf-iade-document" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-iade-document.schema.json")).expect(concat!("schema ", "nf-iade-document", " 非法 JSON"))))
        },
        "nf-iade-block" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-iade-block.schema.json")).expect(concat!("schema ", "nf-iade-block", " 非法 JSON"))))
        },
        "nf-iade-asset" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-iade-asset.schema.json")).expect(concat!("schema ", "nf-iade-asset", " 非法 JSON"))))
        },
        "nf-iade-ccos-task" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-iade-ccos-task.schema.json")).expect(concat!("schema ", "nf-iade-ccos-task", " 非法 JSON"))))
        },
        "nf-iade-ccos-result" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-iade-ccos-result.schema.json")).expect(concat!("schema ", "nf-iade-ccos-result", " 非法 JSON"))))
        },
        "nf-iade-catalog" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-iade-catalog.schema.json")).expect(concat!("schema ", "nf-iade-catalog", " 非法 JSON"))))
        },
        "nf-iade-annotation" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-iade-annotation.schema.json")).expect(concat!("schema ", "nf-iade-annotation", " 非法 JSON"))))
        },
        "nf-iade-claim" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-iade-claim.schema.json")).expect(concat!("schema ", "nf-iade-claim", " 非法 JSON"))))
        },
        "nf-artifact-graph" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-artifact-graph.schema.json")).expect(concat!("schema ", "nf-artifact-graph", " 非法 JSON"))))
        },
        "nf-artifact-task" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-artifact-task.schema.json")).expect(concat!("schema ", "nf-artifact-task", " 非法 JSON"))))
        },
        "nf-artifact-patch" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-artifact-patch.schema.json")).expect(concat!("schema ", "nf-artifact-patch", " 非法 JSON"))))
        },
        "nf-agent-plan-check" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-agent-plan-check.schema.json")).expect(concat!("schema ", "nf-agent-plan-check", " 非法 JSON"))))
        },
        "nf-tool-spec" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-tool-spec.schema.json")).expect(concat!("schema ", "nf-tool-spec", " 非法 JSON"))))
        },
        "nf-block-spec" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-block-spec.schema.json")).expect(concat!("schema ", "nf-block-spec", " 非法 JSON"))))
        },
        "nf-transform" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-transform.schema.json")).expect(concat!("schema ", "nf-transform", " 非法 JSON"))))
        },
        "nf-policy" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-policy.schema.json")).expect(concat!("schema ", "nf-policy", " 非法 JSON"))))
        },
        "nf-layout-spec" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-layout-spec.schema.json")).expect(concat!("schema ", "nf-layout-spec", " 非法 JSON"))))
        },
        "nf-eval" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-eval.schema.json")).expect(concat!("schema ", "nf-eval", " 非法 JSON"))))
        },
        "nf-device" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-device.schema.json")).expect(concat!("schema ", "nf-device", " 非法 JSON"))))
        },
        "nf-sync-state" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-sync-state.schema.json")).expect(concat!("schema ", "nf-sync-state", " 非法 JSON"))))
        },
        "nf-sync-bundle" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-sync-bundle.schema.json")).expect(concat!("schema ", "nf-sync-bundle", " 非法 JSON"))))
        },
        "nf-conflict" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-conflict.schema.json")).expect(concat!("schema ", "nf-conflict", " 非法 JSON"))))
        },
        "ccos-task" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/ccos-task.schema.json")).expect(concat!("schema ", "ccos-task", " 非法 JSON"))))
        },
        "ccos-result" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/ccos-result.schema.json")).expect(concat!("schema ", "ccos-result", " 非法 JSON"))))
        },
        "nf-sdir" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-sdir.schema.json")).expect(concat!("schema ", "nf-sdir", " 非法 JSON"))))
        },
        "nf-build-graph" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-build-graph.schema.json")).expect(concat!("schema ", "nf-build-graph", " 非法 JSON"))))
        },
        "nf-evidence" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-evidence.schema.json")).expect(concat!("schema ", "nf-evidence", " 非法 JSON"))))
        },
        "nf-extension" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-extension.schema.json")).expect(concat!("schema ", "nf-extension", " 非法 JSON"))))
        },
        "nf-claim-ledger" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-claim-ledger.schema.json")).expect(concat!("schema ", "nf-claim-ledger", " 非法 JSON"))))
        },
        "nf-budget" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-budget.schema.json")).expect(concat!("schema ", "nf-budget", " 非法 JSON"))))
        },
        "nf-migration" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-migration.schema.json")).expect(concat!("schema ", "nf-migration", " 非法 JSON"))))
        },
        "nf-audit" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-audit.schema.json")).expect(concat!("schema ", "nf-audit", " 非法 JSON"))))
        },
        "nf-trust-root" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-trust-root.schema.json")).expect(concat!("schema ", "nf-trust-root", " 非法 JSON"))))
        },
        "nf-report" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-report.schema.json")).expect(concat!("schema ", "nf-report", " 非法 JSON"))))
        },
        "nf-preset" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-preset.schema.json")).expect(concat!("schema ", "nf-preset", " 非法 JSON"))))
        },
        "nf-portable" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-portable.schema.json")).expect(concat!("schema ", "nf-portable", " 非法 JSON"))))
        },
        "nf-review" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-review.schema.json")).expect(concat!("schema ", "nf-review", " 非法 JSON"))))
        },
        "nf-handoff" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-handoff.schema.json")).expect(concat!("schema ", "nf-handoff", " 非法 JSON"))))
        },
        "nf-library" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-library.schema.json")).expect(concat!("schema ", "nf-library", " 非法 JSON"))))
        },
        "nf-activity" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-activity.schema.json")).expect(concat!("schema ", "nf-activity", " 非法 JSON"))))
        },
        "nf-contract-ir" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-contract-ir.schema.json")).expect(concat!("schema ", "nf-contract-ir", " 非法 JSON"))))
        },
        "nf-contract-result" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-contract-result.schema.json")).expect(concat!("schema ", "nf-contract-result", " 非法 JSON"))))
        },
        "nf-build" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-build.schema.json")).expect(concat!("schema ", "nf-build", " 非法 JSON"))))
        },
        "nf-fragment" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-fragment.schema.json")).expect(concat!("schema ", "nf-fragment", " 非法 JSON"))))
        },
        "nf-composition" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-composition.schema.json")).expect(concat!("schema ", "nf-composition", " 非法 JSON"))))
        },
        "nf-source" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-source.schema.json")).expect(concat!("schema ", "nf-source", " 非法 JSON"))))
        },
        "nf-source-chain" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-source-chain.schema.json")).expect(concat!("schema ", "nf-source-chain", " 非法 JSON"))))
        },
        "nf-macro" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-macro.schema.json")).expect(concat!("schema ", "nf-macro", " 非法 JSON"))))
        },
        "nf-ai-run" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-ai-run.schema.json")).expect(concat!("schema ", "nf-ai-run", " 非法 JSON"))))
        },
        "nf-prompt-pack" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-prompt-pack.schema.json")).expect(concat!("schema ", "nf-prompt-pack", " 非法 JSON"))))
        },
        "nf-pipeline-graph-v2" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-pipeline-graph-v2.schema.json")).expect(concat!("schema ", "nf-pipeline-graph-v2", " 非法 JSON"))))
        },
        "nf-assembly-plan-v2" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-assembly-plan-v2.schema.json")).expect(concat!("schema ", "nf-assembly-plan-v2", " 非法 JSON"))))
        },
        "nf-run-state" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-run-state.schema.json")).expect(concat!("schema ", "nf-run-state", " 非法 JSON"))))
        },
        "nf-edit" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-edit.schema.json")).expect(concat!("schema ", "nf-edit", " 非法 JSON"))))
        },
        "nf-pack-set-lock" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-pack-set-lock.schema.json")).expect(concat!("schema ", "nf-pack-set-lock", " 非法 JSON"))))
        },
        "nf-capability-grant" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-capability-grant.schema.json")).expect(concat!("schema ", "nf-capability-grant", " 非法 JSON"))))
        },
        "nf-block" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-block.schema.json")).expect(concat!("schema ", "nf-block", " 非法 JSON"))))
        },
        "nf-asset" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-asset.schema.json")).expect(concat!("schema ", "nf-asset", " 非法 JSON"))))
        },
        "nf-variant" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-variant.schema.json")).expect(concat!("schema ", "nf-variant", " 非法 JSON"))))
        },
        "nf-series" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-series.schema.json")).expect(concat!("schema ", "nf-series", " 非法 JSON"))))
        },
        "nf-job" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-job.schema.json")).expect(concat!("schema ", "nf-job", " 非法 JSON"))))
        },
        "nf-production-order" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-production-order.schema.json")).expect(concat!("schema ", "nf-production-order", " 非法 JSON"))))
        },
        "nf-dry-run" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-dry-run.schema.json")).expect(concat!("schema ", "nf-dry-run", " 非法 JSON"))))
        },
        "nf-can-build" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-can-build.schema.json")).expect(concat!("schema ", "nf-can-build", " 非法 JSON"))))
        },
        "nf-can-build-inventory" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-can-build-inventory.schema.json")).expect(concat!("schema ", "nf-can-build-inventory", " 非法 JSON"))))
        },
        "nf-order-proposal" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-order-proposal.schema.json")).expect(concat!("schema ", "nf-order-proposal", " 非法 JSON"))))
        },
        "nf-object-address" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-object-address.schema.json")).expect(concat!("schema ", "nf-object-address", " 非法 JSON"))))
        },
        "nf-address-result" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-address-result.schema.json")).expect(concat!("schema ", "nf-address-result", " 非法 JSON"))))
        },
        "nf-address-alias" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-address-alias.schema.json")).expect(concat!("schema ", "nf-address-alias", " 非法 JSON"))))
        },
        "nf-capability-registry" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-capability-registry.schema.json")).expect(concat!("schema ", "nf-capability-registry", " 非法 JSON"))))
        },
        "nf-provenance" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-provenance.schema.json")).expect(concat!("schema ", "nf-provenance", " 非法 JSON"))))
        },
        "nf-source-card" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-source-card.schema.json")).expect(concat!("schema ", "nf-source-card", " 非法 JSON"))))
        },
        "nf-style" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-style.schema.json")).expect(concat!("schema ", "nf-style", " 非法 JSON"))))
        },
        "nf-reader" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-reader.schema.json")).expect(concat!("schema ", "nf-reader", " 非法 JSON"))))
        },
        "nf-reader-state" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-reader-state.schema.json")).expect(concat!("schema ", "nf-reader-state", " 非法 JSON"))))
        },
        "nf-quality-lite" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-quality-lite.schema.json")).expect(concat!("schema ", "nf-quality-lite", " 非法 JSON"))))
        },
        "nf-search" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-search.schema.json")).expect(concat!("schema ", "nf-search", " 非法 JSON"))))
        },
        "nf-agent-trace" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-agent-trace.schema.json")).expect(concat!("schema ", "nf-agent-trace", " 非法 JSON"))))
        },
        "nf-agent-trace-v2" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-agent-trace-v2.schema.json")).expect(concat!("schema ", "nf-agent-trace-v2", " 非法 JSON"))))
        },
        "nf-agent-trace-check" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-agent-trace-check.schema.json")).expect(concat!("schema ", "nf-agent-trace-check", " 非法 JSON"))))
        },
        "nf-agent-execute" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-agent-execute.schema.json")).expect(concat!("schema ", "nf-agent-execute", " 非法 JSON"))))
        },
        "nf-repro-bundle" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-repro-bundle.schema.json")).expect(concat!("schema ", "nf-repro-bundle", " 非法 JSON"))))
        },
        "nf-repro-verify" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-repro-verify.schema.json")).expect(concat!("schema ", "nf-repro-verify", " 非法 JSON"))))
        },
        "nf-repro-rebuild" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-repro-rebuild.schema.json")).expect(concat!("schema ", "nf-repro-rebuild", " 非法 JSON"))))
        },
        "nf-repro-import" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-repro-import.schema.json")).expect(concat!("schema ", "nf-repro-import", " 非法 JSON"))))
        },
        "nf-run-lock" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-run-lock.schema.json")).expect(concat!("schema ", "nf-run-lock", " 非法 JSON"))))
        },
        "nf-run-lock-verify" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-run-lock-verify.schema.json")).expect(concat!("schema ", "nf-run-lock-verify", " 非法 JSON"))))
        },
        "nf-run-lock-upgrades" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-run-lock-upgrades.schema.json")).expect(concat!("schema ", "nf-run-lock-upgrades", " 非法 JSON"))))
        },
        "nf-run-lock-change" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-run-lock-change.schema.json")).expect(concat!("schema ", "nf-run-lock-change", " 非法 JSON"))))
        },
        "nf-run-lock-catalog" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-run-lock-catalog.schema.json")).expect(concat!("schema ", "nf-run-lock-catalog", " 非法 JSON"))))
        },
        "nf-recipe-diff" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-recipe-diff.schema.json")).expect(concat!("schema ", "nf-recipe-diff", " 非法 JSON"))))
        },
        "nf-recipe-upgrades" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-recipe-upgrades.schema.json")).expect(concat!("schema ", "nf-recipe-upgrades", " 非法 JSON"))))
        },
        "nf-recipe-migration" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-recipe-migration.schema.json")).expect(concat!("schema ", "nf-recipe-migration", " 非法 JSON"))))
        },
        "nf-reference-impact" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-reference-impact.schema.json")).expect(concat!("schema ", "nf-reference-impact", " 非法 JSON"))))
        },
        "nf-reference-impact-verify" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-reference-impact-verify.schema.json")).expect(concat!("schema ", "nf-reference-impact-verify", " 非法 JSON"))))
        },
        "nf-reference-location" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-reference-location.schema.json")).expect(concat!("schema ", "nf-reference-location", " 非法 JSON"))))
        },
        "nf-reference-impact-saved" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-reference-impact-saved.schema.json")).expect(concat!("schema ", "nf-reference-impact-saved", " 非法 JSON"))))
        },
        "nf-package-manifest" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-package-manifest.schema.json")).expect(concat!("schema ", "nf-package-manifest", " 非法 JSON"))))
        },
        "nf-package-source" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-package-source.schema.json")).expect(concat!("schema ", "nf-package-source", " 非法 JSON"))))
        },
        "nf-package-install" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-package-install.schema.json")).expect(concat!("schema ", "nf-package-install", " 非法 JSON"))))
        },
        "nf-package-detail" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-package-detail.schema.json")).expect(concat!("schema ", "nf-package-detail", " 非法 JSON"))))
        },
        "nf-package-installed-list" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-package-installed-list.schema.json")).expect(concat!("schema ", "nf-package-installed-list", " 非法 JSON"))))
        },
        "nf-package-verify" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-package-verify.schema.json")).expect(concat!("schema ", "nf-package-verify", " 非法 JSON"))))
        },
        "nf-package-audit" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-package-audit.schema.json")).expect(concat!("schema ", "nf-package-audit", " 非法 JSON"))))
        },
        "nf-package-audit-list" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-package-audit-list.schema.json")).expect(concat!("schema ", "nf-package-audit-list", " 非法 JSON"))))
        },
        "nf-package-operation" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-package-operation.schema.json")).expect(concat!("schema ", "nf-package-operation", " 非法 JSON"))))
        },
        "nf-object-type" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-object-type.schema.json")).expect(concat!("schema ", "nf-object-type", " 非法 JSON"))))
        },
        "nf-object-instance" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-object-instance.schema.json")).expect(concat!("schema ", "nf-object-instance", " 非法 JSON"))))
        },
        "nf-object-type-check" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-object-type-check.schema.json")).expect(concat!("schema ", "nf-object-type-check", " 非法 JSON"))))
        },
        "nf-object-type-list" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-object-type-list.schema.json")).expect(concat!("schema ", "nf-object-type-list", " 非法 JSON"))))
        },
        "nf-object-type-show" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-object-type-show.schema.json")).expect(concat!("schema ", "nf-object-type-show", " 非法 JSON"))))
        },
        "nf-object-check" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-object-check.schema.json")).expect(concat!("schema ", "nf-object-check", " 非法 JSON"))))
        },
        "nf-object-instance-list" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-object-instance-list.schema.json")).expect(concat!("schema ", "nf-object-instance-list", " 非法 JSON"))))
        },
        "nf-object-instance-show" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-object-instance-show.schema.json")).expect(concat!("schema ", "nf-object-instance-show", " 非法 JSON"))))
        },
        "nf-object-search" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-object-search.schema.json")).expect(concat!("schema ", "nf-object-search", " 非法 JSON"))))
        },
        "nf-object-revalidate" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-object-revalidate.schema.json")).expect(concat!("schema ", "nf-object-revalidate", " 非法 JSON"))))
        },
        "nf-object-export" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-object-export.schema.json")).expect(concat!("schema ", "nf-object-export", " 非法 JSON"))))
        },
        "nf-object-operation" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-object-operation.schema.json")).expect(concat!("schema ", "nf-object-operation", " 非法 JSON"))))
        },
        "nf-dataset-contract" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-dataset-contract.schema.json")).expect(concat!("schema ", "nf-dataset-contract", " 非法 JSON"))))
        },
        "nf-dataset" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-dataset.schema.json")).expect(concat!("schema ", "nf-dataset", " 非法 JSON"))))
        },
        "nf-dataset-slot" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-dataset-slot.schema.json")).expect(concat!("schema ", "nf-dataset-slot", " 非法 JSON"))))
        },
        "nf-dataset-binding" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-dataset-binding.schema.json")).expect(concat!("schema ", "nf-dataset-binding", " 非法 JSON"))))
        },
        "nf-dataset-contract-check" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-dataset-contract-check.schema.json")).expect(concat!("schema ", "nf-dataset-contract-check", " 非法 JSON"))))
        },
        "nf-dataset-check" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-dataset-check.schema.json")).expect(concat!("schema ", "nf-dataset-check", " 非法 JSON"))))
        },
        "nf-dataset-verify" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-dataset-verify.schema.json")).expect(concat!("schema ", "nf-dataset-verify", " 非法 JSON"))))
        },
        "nf-dataset-binding-check" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-dataset-binding-check.schema.json")).expect(concat!("schema ", "nf-dataset-binding-check", " 非法 JSON"))))
        },
        "nf-dataset-swap" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-dataset-swap.schema.json")).expect(concat!("schema ", "nf-dataset-swap", " 非法 JSON"))))
        },
        "nf-dataset-reassemble" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-dataset-reassemble.schema.json")).expect(concat!("schema ", "nf-dataset-reassemble", " 非法 JSON"))))
        },
        "nf-dataset-manifest" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-dataset-manifest.schema.json")).expect(concat!("schema ", "nf-dataset-manifest", " 非法 JSON"))))
        },
        "nf-dataset-operation" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-dataset-operation.schema.json")).expect(concat!("schema ", "nf-dataset-operation", " 非法 JSON"))))
        },
        "nf-computed-number" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-computed-number.schema.json")).expect(concat!("schema ", "nf-computed-number", " 非法 JSON"))))
        },
        "nf-computed-number-check" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-computed-number-check.schema.json")).expect(concat!("schema ", "nf-computed-number-check", " 非法 JSON"))))
        },
        "nf-computed-number-eval" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-computed-number-eval.schema.json")).expect(concat!("schema ", "nf-computed-number-eval", " 非法 JSON"))))
        },
        "nf-computed-number-trace" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-computed-number-trace.schema.json")).expect(concat!("schema ", "nf-computed-number-trace", " 非法 JSON"))))
        },
        "nf-computed-number-operation" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-computed-number-operation.schema.json")).expect(concat!("schema ", "nf-computed-number-operation", " 非法 JSON"))))
        },
        "nf-computed-number-render" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-computed-number-render.schema.json")).expect(concat!("schema ", "nf-computed-number-render", " 非法 JSON"))))
        },
        "nf-data-stale" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-data-stale.schema.json")).expect(concat!("schema ", "nf-data-stale", " 非法 JSON"))))
        },
        "nf-data-stale-preflight" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-data-stale-preflight.schema.json")).expect(concat!("schema ", "nf-data-stale-preflight", " 非法 JSON"))))
        },
        "nf-data-stale-operation" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-data-stale-operation.schema.json")).expect(concat!("schema ", "nf-data-stale-operation", " 非法 JSON"))))
        },
        "nf-length-budget" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-length-budget.schema.json")).expect(concat!("schema ", "nf-length-budget", " 非法 JSON"))))
        },
        "nf-length-check" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-length-check.schema.json")).expect(concat!("schema ", "nf-length-check", " 非法 JSON"))))
        },
        "nf-length-verify" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-length-verify.schema.json")).expect(concat!("schema ", "nf-length-verify", " 非法 JSON"))))
        },
        "nf-length-operation" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-length-operation.schema.json")).expect(concat!("schema ", "nf-length-operation", " 非法 JSON"))))
        },
        "nf-quantity" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-quantity.schema.json")).expect(concat!("schema ", "nf-quantity", " 非法 JSON"))))
        },
        "nf-input-mapping" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-input-mapping.schema.json")).expect(concat!("schema ", "nf-input-mapping", " 非法 JSON"))))
        },
        "nf-input-mapping-operation" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-input-mapping-operation.schema.json")).expect(concat!("schema ", "nf-input-mapping-operation", " 非法 JSON"))))
        },
        "nf-point-unit" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-point-unit.schema.json")).expect(concat!("schema ", "nf-point-unit", " 非法 JSON"))))
        },
        "nf-point-view" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-point-view.schema.json")).expect(concat!("schema ", "nf-point-view", " 非法 JSON"))))
        },
        "nf-point-usage" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-point-usage.schema.json")).expect(concat!("schema ", "nf-point-usage", " 非法 JSON"))))
        },
        "nf-delivery-form" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-delivery-form.schema.json")).expect(concat!("schema ", "nf-delivery-form", " 非法 JSON"))))
        },
        "nf-delivery-form-check" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-delivery-form-check.schema.json")).expect(concat!("schema ", "nf-delivery-form-check", " 非法 JSON"))))
        },
        "nf-projection-graph" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-projection-graph.schema.json")).expect(concat!("schema ", "nf-projection-graph", " 非法 JSON"))))
        },
        "nf-projection-spec" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-projection-spec.schema.json")).expect(concat!("schema ", "nf-projection-spec", " 非法 JSON"))))
        },
        "nf-projection-impact" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-projection-impact.schema.json")).expect(concat!("schema ", "nf-projection-impact", " 非法 JSON"))))
        },
        "nf-projection-operation" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-projection-operation.schema.json")).expect(concat!("schema ", "nf-projection-operation", " 非法 JSON"))))
        },
        "nf-card-rule" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-card-rule.schema.json")).expect(concat!("schema ", "nf-card-rule", " 非法 JSON"))))
        },
        "nf-card-deck" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-card-deck.schema.json")).expect(concat!("schema ", "nf-card-deck", " 非法 JSON"))))
        },
        "nf-card-diff" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-card-diff.schema.json")).expect(concat!("schema ", "nf-card-diff", " 非法 JSON"))))
        },
        "nf-card-operation" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-card-operation.schema.json")).expect(concat!("schema ", "nf-card-operation", " 非法 JSON"))))
        },
        "nf-qa-rule" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-qa-rule.schema.json")).expect(concat!("schema ", "nf-qa-rule", " 非法 JSON"))))
        },
        "nf-qa-set" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-qa-set.schema.json")).expect(concat!("schema ", "nf-qa-set", " 非法 JSON"))))
        },
        "nf-qa-source-map" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-qa-source-map.schema.json")).expect(concat!("schema ", "nf-qa-source-map", " 非法 JSON"))))
        },
        "nf-qa-operation" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-qa-operation.schema.json")).expect(concat!("schema ", "nf-qa-operation", " 非法 JSON"))))
        },
        "nf-consistency-policy" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-consistency-policy.schema.json")).expect(concat!("schema ", "nf-consistency-policy", " 非法 JSON"))))
        },
        "nf-consistency-report" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-consistency-report.schema.json")).expect(concat!("schema ", "nf-consistency-report", " 非法 JSON"))))
        },
        "nf-form-template" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-form-template.schema.json")).expect(concat!("schema ", "nf-form-template", " 非法 JSON"))))
        },
        "nf-form-sample" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-form-sample.schema.json")).expect(concat!("schema ", "nf-form-sample", " 非法 JSON"))))
        },
        "nf-start-state" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-start-state.schema.json")).expect(concat!("schema ", "nf-start-state", " 非法 JSON"))))
        },
        "nf-form-preview" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-form-preview.schema.json")).expect(concat!("schema ", "nf-form-preview", " 非法 JSON"))))
        },
        "nf-form-preview-verify" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-form-preview-verify.schema.json")).expect(concat!("schema ", "nf-form-preview-verify", " 非法 JSON"))))
        },
        "nf-form-preview-source" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-form-preview-source.schema.json")).expect(concat!("schema ", "nf-form-preview-source", " 非法 JSON"))))
        },
        "nf-input-fingerprint-lock" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-input-fingerprint-lock.schema.json")).expect(concat!("schema ", "nf-input-fingerprint-lock", " 非法 JSON"))))
        },
        "nf-input-fingerprint-diff" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-input-fingerprint-diff.schema.json")).expect(concat!("schema ", "nf-input-fingerprint-diff", " 非法 JSON"))))
        },
        "nf-input-fingerprint-verify" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-input-fingerprint-verify.schema.json")).expect(concat!("schema ", "nf-input-fingerprint-verify", " 非法 JSON"))))
        },
        "nf-rebuild-report" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-rebuild-report.schema.json")).expect(concat!("schema ", "nf-rebuild-report", " 非法 JSON"))))
        },
        "nf-rebuild-verify" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-rebuild-verify.schema.json")).expect(concat!("schema ", "nf-rebuild-verify", " 非法 JSON"))))
        },
        "nf-rebuild-save" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-rebuild-save.schema.json")).expect(concat!("schema ", "nf-rebuild-save", " 非法 JSON"))))
        },
        "nf-rebuild-report-list" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-rebuild-report-list.schema.json")).expect(concat!("schema ", "nf-rebuild-report-list", " 非法 JSON"))))
        },
        "nf-change-impact" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-change-impact.schema.json")).expect(concat!("schema ", "nf-change-impact", " 非法 JSON"))))
        },
        "nf-impact-rebuild-result" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-impact-rebuild-result.schema.json")).expect(concat!("schema ", "nf-impact-rebuild-result", " 非法 JSON"))))
        },
        "nf-impact-report-save" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-impact-report-save.schema.json")).expect(concat!("schema ", "nf-impact-report-save", " 非法 JSON"))))
        },
        "nf-impact-report-verify" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-impact-report-verify.schema.json")).expect(concat!("schema ", "nf-impact-report-verify", " 非法 JSON"))))
        },
        "nf-impact-report-list" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-impact-report-list.schema.json")).expect(concat!("schema ", "nf-impact-report-list", " 非法 JSON"))))
        },
        "nf-environment-fingerprint" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-environment-fingerprint.schema.json")).expect(concat!("schema ", "nf-environment-fingerprint", " 非法 JSON"))))
        },
        "nf-environment-diff" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-environment-diff.schema.json")).expect(concat!("schema ", "nf-environment-diff", " 非法 JSON"))))
        },
        "nf-environment-list" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-environment-list.schema.json")).expect(concat!("schema ", "nf-environment-list", " 非法 JSON"))))
        },
        "nf-environment-save" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-environment-save.schema.json")).expect(concat!("schema ", "nf-environment-save", " 非法 JSON"))))
        },
        "nf-runtime-variables" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-runtime-variables.schema.json")).expect(concat!("schema ", "nf-runtime-variables", " 非法 JSON"))))
        },
        "nf-runtime-variables-diff" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-runtime-variables-diff.schema.json")).expect(concat!("schema ", "nf-runtime-variables-diff", " 非法 JSON"))))
        },
        "nf-variable-usage" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-variable-usage.schema.json")).expect(concat!("schema ", "nf-variable-usage", " 非法 JSON"))))
        },
        "nf-variable-audit" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-variable-audit.schema.json")).expect(concat!("schema ", "nf-variable-audit", " 非法 JSON"))))
        },
        "nf-runtime-variables-list" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-runtime-variables-list.schema.json")).expect(concat!("schema ", "nf-runtime-variables-list", " 非法 JSON"))))
        },
        "nf-runtime-variables-operation" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-runtime-variables-operation.schema.json")).expect(concat!("schema ", "nf-runtime-variables-operation", " 非法 JSON"))))
        },
        "nf-regression-suite" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-regression-suite.schema.json")).expect(concat!("schema ", "nf-regression-suite", " 非法 JSON"))))
        },
        "nf-regression-report" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-regression-report.schema.json")).expect(concat!("schema ", "nf-regression-report", " 非法 JSON"))))
        },
        "nf-regression-suite-validate" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-regression-suite-validate.schema.json")).expect(concat!("schema ", "nf-regression-suite-validate", " 非法 JSON"))))
        },
        "nf-regression-suite-save" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-regression-suite-save.schema.json")).expect(concat!("schema ", "nf-regression-suite-save", " 非法 JSON"))))
        },
        "nf-regression-suite-list" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-regression-suite-list.schema.json")).expect(concat!("schema ", "nf-regression-suite-list", " 非法 JSON"))))
        },
        "nf-regression-report-save" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-regression-report-save.schema.json")).expect(concat!("schema ", "nf-regression-report-save", " 非法 JSON"))))
        },
        "nf-regression-report-verify" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-regression-report-verify.schema.json")).expect(concat!("schema ", "nf-regression-report-verify", " 非法 JSON"))))
        },
        "nf-regression-report-list" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-regression-report-list.schema.json")).expect(concat!("schema ", "nf-regression-report-list", " 非法 JSON"))))
        },
        "nf-regression-deliverable" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-regression-deliverable.schema.json")).expect(concat!("schema ", "nf-regression-deliverable", " 非法 JSON"))))
        },
        "nf-assembly-diff" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-assembly-diff.schema.json")).expect(concat!("schema ", "nf-assembly-diff", " 非法 JSON"))))
        },
        "nf-assembly-diff-verify" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-assembly-diff-verify.schema.json")).expect(concat!("schema ", "nf-assembly-diff-verify", " 非法 JSON"))))
        },
        "nf-assembly-diff-save" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-assembly-diff-save.schema.json")).expect(concat!("schema ", "nf-assembly-diff-save", " 非法 JSON"))))
        },
        "nf-assembly-diff-list" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-assembly-diff-list.schema.json")).expect(concat!("schema ", "nf-assembly-diff-list", " 非法 JSON"))))
        },
        "nf-assembly-diff-source" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-assembly-diff-source.schema.json")).expect(concat!("schema ", "nf-assembly-diff-source", " 非法 JSON"))))
        },
        "nf-diff-accept" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-diff-accept.schema.json")).expect(concat!("schema ", "nf-diff-accept", " 非法 JSON"))))
        },
        "nf-diff-acceptance-list" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-diff-acceptance-list.schema.json")).expect(concat!("schema ", "nf-diff-acceptance-list", " 非法 JSON"))))
        },
        "nf-slot-task" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-slot-task.schema.json")).expect(concat!("schema ", "nf-slot-task", " 非法 JSON"))))
        },
        "nf-slot-task-submission" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-slot-task-submission.schema.json")).expect(concat!("schema ", "nf-slot-task-submission", " 非法 JSON"))))
        },
        "nf-slot-task-acceptance" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-slot-task-acceptance.schema.json")).expect(concat!("schema ", "nf-slot-task-acceptance", " 非法 JSON"))))
        },
        "nf-slot-task-validate" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-slot-task-validate.schema.json")).expect(concat!("schema ", "nf-slot-task-validate", " 非法 JSON"))))
        },
        "nf-slot-task-slots" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-slot-task-slots.schema.json")).expect(concat!("schema ", "nf-slot-task-slots", " 非法 JSON"))))
        },
        "nf-slot-task-list" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-slot-task-list.schema.json")).expect(concat!("schema ", "nf-slot-task-list", " 非法 JSON"))))
        },
        "nf-slot-task-verify" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-slot-task-verify.schema.json")).expect(concat!("schema ", "nf-slot-task-verify", " 非法 JSON"))))
        },
        "nf-slot-task-chain" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-slot-task-chain.schema.json")).expect(concat!("schema ", "nf-slot-task-chain", " 非法 JSON"))))
        },
        "nf-slot-task-operation" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-slot-task-operation.schema.json")).expect(concat!("schema ", "nf-slot-task-operation", " 非法 JSON"))))
        },
        "nf-candidate-batch" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-candidate-batch.schema.json")).expect(concat!("schema ", "nf-candidate-batch", " 非法 JSON"))))
        },
        "nf-candidate-item" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-candidate-item.schema.json")).expect(concat!("schema ", "nf-candidate-item", " 非法 JSON"))))
        },
        "nf-candidate-acceptance" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-candidate-acceptance.schema.json")).expect(concat!("schema ", "nf-candidate-acceptance", " 非法 JSON"))))
        },
        "nf-candidate-operation" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-candidate-operation.schema.json")).expect(concat!("schema ", "nf-candidate-operation", " 非法 JSON"))))
        },
        "nf-candidate-show" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-candidate-show.schema.json")).expect(concat!("schema ", "nf-candidate-show", " 非法 JSON"))))
        },
        "nf-candidate-list" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-candidate-list.schema.json")).expect(concat!("schema ", "nf-candidate-list", " 非法 JSON"))))
        },
        "nf-candidate-diff" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-candidate-diff.schema.json")).expect(concat!("schema ", "nf-candidate-diff", " 非法 JSON"))))
        },
        "nf-candidate-verify" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-candidate-verify.schema.json")).expect(concat!("schema ", "nf-candidate-verify", " 非法 JSON"))))
        },
        "nf-ai-doc" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-ai-doc.schema.json")).expect(concat!("schema ", "nf-ai-doc", " 非法 JSON"))))
        },
        "nf-ai-action" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-ai-action.schema.json")).expect(concat!("schema ", "nf-ai-action", " 非法 JSON"))))
        },
        "nf-action-journal" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-action-journal.schema.json")).expect(concat!("schema ", "nf-action-journal", " 非法 JSON"))))
        },
        "nf-action-kinds" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-action-kinds.schema.json")).expect(concat!("schema ", "nf-action-kinds", " 非法 JSON"))))
        },
        "nf-action-session-list" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-action-session-list.schema.json")).expect(concat!("schema ", "nf-action-session-list", " 非法 JSON"))))
        },
        "nf-action-replay" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-action-replay.schema.json")).expect(concat!("schema ", "nf-action-replay", " 非法 JSON"))))
        },
        "nf-action-verify" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-action-verify.schema.json")).expect(concat!("schema ", "nf-action-verify", " 非法 JSON"))))
        },
        "nf-action-operation" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-action-operation.schema.json")).expect(concat!("schema ", "nf-action-operation", " 非法 JSON"))))
        },
        "nf-context-manifest" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-context-manifest.schema.json")).expect(concat!("schema ", "nf-context-manifest", " 非法 JSON"))))
        },
        "nf-context-list" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-context-list.schema.json")).expect(concat!("schema ", "nf-context-list", " 非法 JSON"))))
        },
        "nf-context-verify" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-context-verify.schema.json")).expect(concat!("schema ", "nf-context-verify", " 非法 JSON"))))
        },
        "nf-constraint-pack" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-constraint-pack.schema.json")).expect(concat!("schema ", "nf-constraint-pack", " 非法 JSON"))))
        },
        "nf-constraint-report" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-constraint-report.schema.json")).expect(concat!("schema ", "nf-constraint-report", " 非法 JSON"))))
        },
        "nf-constraint-list" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-constraint-list.schema.json")).expect(concat!("schema ", "nf-constraint-list", " 非法 JSON"))))
        },
        "nf-constraint-validate" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-constraint-validate.schema.json")).expect(concat!("schema ", "nf-constraint-validate", " 非法 JSON"))))
        },
        "nf-constraint-attachment" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-constraint-attachment.schema.json")).expect(concat!("schema ", "nf-constraint-attachment", " 非法 JSON"))))
        },
        "nf-provider-capability" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-provider-capability.schema.json")).expect(concat!("schema ", "nf-provider-capability", " 非法 JSON"))))
        },
        "nf-routing-request" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-routing-request.schema.json")).expect(concat!("schema ", "nf-routing-request", " 非法 JSON"))))
        },
        "nf-provider-list" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-provider-list.schema.json")).expect(concat!("schema ", "nf-provider-list", " 非法 JSON"))))
        },
        "nf-provider-validate" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-provider-validate.schema.json")).expect(concat!("schema ", "nf-provider-validate", " 非法 JSON"))))
        },
        "nf-route-plan" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-route-plan.schema.json")).expect(concat!("schema ", "nf-route-plan", " 非法 JSON"))))
        },
        "nf-route-list" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-route-list.schema.json")).expect(concat!("schema ", "nf-route-list", " 非法 JSON"))))
        },
        "nf-route-verify" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-route-verify.schema.json")).expect(concat!("schema ", "nf-route-verify", " 非法 JSON"))))
        },
        "nf-provider-needs-attachment" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-provider-needs-attachment.schema.json")).expect(concat!("schema ", "nf-provider-needs-attachment", " 非法 JSON"))))
        },
        "nf-local-provider" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-local-provider.schema.json")).expect(concat!("schema ", "nf-local-provider", " 非法 JSON"))))
        },
        "nf-local-provider-list" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-local-provider-list.schema.json")).expect(concat!("schema ", "nf-local-provider-list", " 非法 JSON"))))
        },
        "nf-local-check" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-local-check.schema.json")).expect(concat!("schema ", "nf-local-check", " 非法 JSON"))))
        },
        "nf-local-run" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-local-run.schema.json")).expect(concat!("schema ", "nf-local-run", " 非法 JSON"))))
        },
        "nf-local-run-list" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-local-run-list.schema.json")).expect(concat!("schema ", "nf-local-run-list", " 非法 JSON"))))
        },
        "nf-local-run-verify" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-local-run-verify.schema.json")).expect(concat!("schema ", "nf-local-run-verify", " 非法 JSON"))))
        },
        "nf-ai-provenance" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-ai-provenance.schema.json")).expect(concat!("schema ", "nf-ai-provenance", " 非法 JSON"))))
        },
        "nf-ai-ledger" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-ai-ledger.schema.json")).expect(concat!("schema ", "nf-ai-ledger", " 非法 JSON"))))
        },
        "nf-ai-ledger-append" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-ai-ledger-append.schema.json")).expect(concat!("schema ", "nf-ai-ledger-append", " 非法 JSON"))))
        },
        "nf-ai-history" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-ai-history.schema.json")).expect(concat!("schema ", "nf-ai-history", " 非法 JSON"))))
        },
        "nf-ai-trace" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-ai-trace.schema.json")).expect(concat!("schema ", "nf-ai-trace", " 非法 JSON"))))
        },
        "nf-ai-ledger-verify" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-ai-ledger-verify.schema.json")).expect(concat!("schema ", "nf-ai-ledger-verify", " 非法 JSON"))))
        },
        "nf-ai-ledger-export" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-ai-ledger-export.schema.json")).expect(concat!("schema ", "nf-ai-ledger-export", " 非法 JSON"))))
        },
        "nf-ai-ledger-export-manifest" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-ai-ledger-export-manifest.schema.json")).expect(concat!("schema ", "nf-ai-ledger-export-manifest", " 非法 JSON"))))
        },
        "nf-task-profile" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-task-profile.schema.json")).expect(concat!("schema ", "nf-task-profile", " 非法 JSON"))))
        },
        "nf-offline-task-package" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-offline-task-package.schema.json")).expect(concat!("schema ", "nf-offline-task-package", " 非法 JSON"))))
        },
        "nf-task-result" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-task-result.schema.json")).expect(concat!("schema ", "nf-task-result", " 非法 JSON"))))
        },
        "nf-task-confirmation" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-task-confirmation.schema.json")).expect(concat!("schema ", "nf-task-confirmation", " 非法 JSON"))))
        },
        "nf-task-confirm-receipt" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-task-confirm-receipt.schema.json")).expect(concat!("schema ", "nf-task-confirm-receipt", " 非法 JSON"))))
        },
        "nf-task-result-import" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-task-result-import.schema.json")).expect(concat!("schema ", "nf-task-result-import", " 非法 JSON"))))
        },
        "nf-task-result-verify" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-task-result-verify.schema.json")).expect(concat!("schema ", "nf-task-result-verify", " 非法 JSON"))))
        },
        "nf-task-result-list" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-task-result-list.schema.json")).expect(concat!("schema ", "nf-task-result-list", " 非法 JSON"))))
        },
        "nf-offline-task-package-inspect" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-offline-task-package-inspect.schema.json")).expect(concat!("schema ", "nf-offline-task-package-inspect", " 非法 JSON"))))
        },
        "nf-offline-task-package-verify" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-offline-task-package-verify.schema.json")).expect(concat!("schema ", "nf-offline-task-package-verify", " 非法 JSON"))))
        },
        "nf-offline-task-package-export" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-offline-task-package-export.schema.json")).expect(concat!("schema ", "nf-offline-task-package-export", " 非法 JSON"))))
        },
        "nf-offline-task-package-list" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-offline-task-package-list.schema.json")).expect(concat!("schema ", "nf-offline-task-package-list", " 非法 JSON"))))
        },
        "nf-task-center" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-task-center.schema.json")).expect(concat!("schema ", "nf-task-center", " 非法 JSON"))))
        },
        "nf-task-center-operation" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-task-center-operation.schema.json")).expect(concat!("schema ", "nf-task-center-operation", " 非法 JSON"))))
        },
        "nf-task-center-list" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-task-center-list.schema.json")).expect(concat!("schema ", "nf-task-center-list", " 非法 JSON"))))
        },
        "nf-task-center-log" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-task-center-log.schema.json")).expect(concat!("schema ", "nf-task-center-log", " 非法 JSON"))))
        },
        "nf-workspace-bundle" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-workspace-bundle.schema.json")).expect(concat!("schema ", "nf-workspace-bundle", " 非法 JSON"))))
        },
        "nf-workspace-bundle-export" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-workspace-bundle-export.schema.json")).expect(concat!("schema ", "nf-workspace-bundle-export", " 非法 JSON"))))
        },
        "nf-workspace-bundle-import" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-workspace-bundle-import.schema.json")).expect(concat!("schema ", "nf-workspace-bundle-import", " 非法 JSON"))))
        },
        "nf-workspace-bundle-verify" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-workspace-bundle-verify.schema.json")).expect(concat!("schema ", "nf-workspace-bundle-verify", " 非法 JSON"))))
        },
        "nf-workspace-bundle-show" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-workspace-bundle-show.schema.json")).expect(concat!("schema ", "nf-workspace-bundle-show", " 非法 JSON"))))
        },
        "nf-workspace-bundle-list" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-workspace-bundle-list.schema.json")).expect(concat!("schema ", "nf-workspace-bundle-list", " 非法 JSON"))))
        },
        "nf-assembly-view" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-assembly-view.schema.json")).expect(concat!("schema ", "nf-assembly-view", " 非法 JSON"))))
        },
        "nf-assembly-view-selection" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-assembly-view-selection.schema.json")).expect(concat!("schema ", "nf-assembly-view-selection", " 非法 JSON"))))
        },
        "nf-assembly-view-actions" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-assembly-view-actions.schema.json")).expect(concat!("schema ", "nf-assembly-view-actions", " 非法 JSON"))))
        },
        "nf-assembly-view-operation" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-assembly-view-operation.schema.json")).expect(concat!("schema ", "nf-assembly-view-operation", " 非法 JSON"))))
        },
        "nf-task-center-verify" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-task-center-verify.schema.json")).expect(concat!("schema ", "nf-task-center-verify", " 非法 JSON"))))
        },
        "nf-my-action" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-my-action.schema.json")).expect(concat!("schema ", "nf-my-action", " 非法 JSON"))))
        },
        "nf-my-action-operation" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-my-action-operation.schema.json")).expect(concat!("schema ", "nf-my-action-operation", " 非法 JSON"))))
        },
        "nf-my-action-list" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-my-action-list.schema.json")).expect(concat!("schema ", "nf-my-action-list", " 非法 JSON"))))
        },
        "nf-my-action-show" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-my-action-show.schema.json")).expect(concat!("schema ", "nf-my-action-show", " 非法 JSON"))))
        },
        "nf-my-action-run" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-my-action-run.schema.json")).expect(concat!("schema ", "nf-my-action-run", " 非法 JSON"))))
        },
        "nf-protection-lock" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-protection-lock.schema.json")).expect(concat!("schema ", "nf-protection-lock", " 非法 JSON"))))
        },
        "nf-protection-lock-operation" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-protection-lock-operation.schema.json")).expect(concat!("schema ", "nf-protection-lock-operation", " 非法 JSON"))))
        },
        "nf-protection-lock-list" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-protection-lock-list.schema.json")).expect(concat!("schema ", "nf-protection-lock-list", " 非法 JSON"))))
        },
        "nf-protection-lock-show" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-protection-lock-show.schema.json")).expect(concat!("schema ", "nf-protection-lock-show", " 非法 JSON"))))
        },
        "nf-protection-lock-digest" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-protection-lock-digest.schema.json")).expect(concat!("schema ", "nf-protection-lock-digest", " 非法 JSON"))))
        },
        "nf-protection-guard" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-protection-guard.schema.json")).expect(concat!("schema ", "nf-protection-guard", " 非法 JSON"))))
        },
        "nf-reading-set" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-reading-set.schema.json")).expect(concat!("schema ", "nf-reading-set", " 非法 JSON"))))
        },
        "nf-reading-route-index" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-reading-route-index.schema.json")).expect(concat!("schema ", "nf-reading-route-index", " 非法 JSON"))))
        },
        "nf-reading-set-verify" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-reading-set-verify.schema.json")).expect(concat!("schema ", "nf-reading-set-verify", " 非法 JSON"))))
        },
        "nf-reading-set-gate" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-reading-set-gate.schema.json")).expect(concat!("schema ", "nf-reading-set-gate", " 非法 JSON"))))
        },
        "nf-reading-set-cites" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-reading-set-cites.schema.json")).expect(concat!("schema ", "nf-reading-set-cites", " 非法 JSON"))))
        },
        "nf-reading-set-list" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-reading-set-list.schema.json")).expect(concat!("schema ", "nf-reading-set-list", " 非法 JSON"))))
        },
        "nf-reading-set-operation" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-reading-set-operation.schema.json")).expect(concat!("schema ", "nf-reading-set-operation", " 非法 JSON"))))
        },
        "nf-reading-set-attachment" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-reading-set-attachment.schema.json")).expect(concat!("schema ", "nf-reading-set-attachment", " 非法 JSON"))))
        },
        "nf-evidence-gap-report" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-evidence-gap-report.schema.json")).expect(concat!("schema ", "nf-evidence-gap-report", " 非法 JSON"))))
        },
        "nf-evidence-gap-link" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-evidence-gap-link.schema.json")).expect(concat!("schema ", "nf-evidence-gap-link", " 非法 JSON"))))
        },
        "nf-evidence-gap-list" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-evidence-gap-list.schema.json")).expect(concat!("schema ", "nf-evidence-gap-list", " 非法 JSON"))))
        },
        "nf-evidence-gap-operation" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-evidence-gap-operation.schema.json")).expect(concat!("schema ", "nf-evidence-gap-operation", " 非法 JSON"))))
        },
        "nf-human-confirmation" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-human-confirmation.schema.json")).expect(concat!("schema ", "nf-human-confirmation", " 非法 JSON"))))
        },
        "nf-human-confirmation-batch" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-human-confirmation-batch.schema.json")).expect(concat!("schema ", "nf-human-confirmation-batch", " 非法 JSON"))))
        },
        "nf-human-confirm-operation" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-human-confirm-operation.schema.json")).expect(concat!("schema ", "nf-human-confirm-operation", " 非法 JSON"))))
        },
        "nf-human-confirmation-list" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-human-confirmation-list.schema.json")).expect(concat!("schema ", "nf-human-confirmation-list", " 非法 JSON"))))
        },
        "nf-human-confirm-verify" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-human-confirm-verify.schema.json")).expect(concat!("schema ", "nf-human-confirm-verify", " 非法 JSON"))))
        },
        "nf-human-gate" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-human-gate.schema.json")).expect(concat!("schema ", "nf-human-gate", " 非法 JSON"))))
        },
        "nf-human-gate-action" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/nf-human-gate-action.schema.json")).expect(concat!("schema ", "nf-human-gate-action", " 非法 JSON"))))
        },
        "nf-asset-v2" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/asset/nf-asset-v2.schema.json")).expect(concat!("schema ", "nf-asset-v2", " 非法 JSON"))))
        },
        "nf-port-contract" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/port/nf-port-contract.schema.json")).expect(concat!("schema ", "nf-port-contract", " 非法 JSON"))))
        },
        "nf-port-provider" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/port/nf-port-provider.schema.json")).expect(concat!("schema ", "nf-port-provider", " 非法 JSON"))))
        },
        "nf-port-route-plan" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/port/nf-port-route-plan.schema.json")).expect(concat!("schema ", "nf-port-route-plan", " 非法 JSON"))))
        },
        "nf-port-closure-plan" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/port/nf-port-closure-plan.schema.json")).expect(concat!("schema ", "nf-port-closure-plan", " 非法 JSON"))))
        },
        "nf-template-route-plan" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/port/nf-template-route-plan.schema.json")).expect(concat!("schema ", "nf-template-route-plan", " 非法 JSON"))))
        },
        "nf-order-route-plan" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/port/nf-order-route-plan.schema.json")).expect(concat!("schema ", "nf-order-route-plan", " 非法 JSON"))))
        },
        "nf-order-batch-route-plan" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/port/nf-order-batch-route-plan.schema.json")).expect(concat!("schema ", "nf-order-batch-route-plan", " 非法 JSON"))))
        },
        "nf-port-plan-stale-diff" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/port/nf-port-plan-stale-diff.schema.json")).expect(concat!("schema ", "nf-port-plan-stale-diff", " 非法 JSON"))))
        },
        "nf-asset-ledger-verify" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/asset/nf-asset-ledger-verify.schema.json")).expect(concat!("schema ", "nf-asset-ledger-verify", " 非法 JSON"))))
        },
        "nf-port-exec-result" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/port/nf-port-exec-result.schema.json")).expect(concat!("schema ", "nf-port-exec-result", " 非法 JSON"))))
        },
        "nf-port-plan-exec" => {
            static ONE: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
            Some(ONE.get_or_init(|| serde_json::from_str(include_str!("../../schema/port/nf-port-plan-exec.schema.json")).expect(concat!("schema ", "nf-port-plan-exec", " 非法 JSON"))))
        },
            _ => None,
        }
    };
}

/// V6-27 性能：按名惰性解析单个内嵌 schema（只 parse 需要的那个），避免首个 schema 校验就解析全部 schema；
/// 与 `schemas().get(name)` 返回值逐字节等价（schemas() 仍供全量枚举者使用）。
pub fn schema(name: &str) -> Option<&'static Value> {
    lazy_schema!(name)
}

mod validate;

pub use validate::*;
