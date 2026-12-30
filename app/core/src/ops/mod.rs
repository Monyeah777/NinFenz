//! Op 分派与请求/响应公共工具。

pub mod agent_exec;
pub mod agent_plan;
pub mod agent_trace;
pub mod assemble;
pub mod ccos;
pub mod draft;
pub mod export;
pub mod graph;
pub mod import_ops;
pub mod license;
pub mod order;
pub mod pack;
pub mod plan_replace;
pub mod production;
pub mod project;
pub mod protocol;
pub mod quick;
pub mod recall;
pub mod recipe;
pub mod run;
pub mod search;
pub mod spec;
pub mod sync;
pub mod update;

use crate::canonical::{canonical_string, digest_value, find_float_path, parse_json_bytes};
use crate::error::{CoreError, Envelope, OpOutcome};
use crate::report::Report;
use crate::schema::validate;
use serde_json::Value;
use std::path::{Path, PathBuf};

pub fn usage(msg: impl Into<String>) -> CoreError {
    CoreError::new("NF-E-003").with_message(msg)
}

pub fn req_object<'a>(
    req: &'a Value,
    key: &str,
) -> Result<&'a serde_json::Map<String, Value>, CoreError> {
    match req.get(key) {
        Some(Value::Object(m)) => Ok(m),
        Some(_) => Err(usage(format!("请求字段 {key} 必须是 object"))),
        None => Err(usage(format!("请求缺字段 {key}"))),
    }
}

pub fn req_str<'a>(req: &'a Value, key: &str) -> Result<&'a str, CoreError> {
    match req.get(key) {
        Some(Value::String(s)) => Ok(s),
        Some(_) => Err(usage(format!("请求字段 {key} 必须是 string"))),
        None => Err(usage(format!("请求缺字段 {key}"))),
    }
}

pub fn opt_str<'a>(req: &'a Value, key: &str) -> Result<Option<&'a str>, CoreError> {
    match req.get(key) {
        None | Some(Value::Null) => Ok(None),
        Some(Value::String(s)) => Ok(Some(s)),
        Some(_) => Err(usage(format!("请求字段 {key} 必须是 string"))),
    }
}

pub fn req_value<'a>(req: &'a Value, key: &str) -> Result<&'a Value, CoreError> {
    req.get(key)
        .ok_or_else(|| usage(format!("请求缺字段 {key}")))
}

pub fn opt_bool(req: &Value, key: &str) -> Result<bool, CoreError> {
    match req.get(key) {
        None | Some(Value::Null) => Ok(false),
        Some(Value::Bool(b)) => Ok(*b),
        Some(_) => Err(usage(format!("请求字段 {key} 必须是 bool"))),
    }
}

pub fn resolve_path(p: &str) -> PathBuf {
    PathBuf::from(p.replace('\\', "/"))
}

pub fn ensure_out_dir(p: &str) -> Result<PathBuf, CoreError> {
    let path = resolve_path(p);
    crate::fsutil::ensure_dir(&path)?;
    Ok(path)
}

/// 内嵌 schema 校验 → 有 issue 时构造报告。
pub fn schema_report(
    schema_name: &str,
    value: &Value,
    code: &str,
    level: &str,
    kind: &str,
    ref_str: &str,
) -> Option<Value> {
    let issues = validate(schema_name, value);
    if issues.is_empty() {
        return None;
    }
    let mut report = Report::new(level, value, kind, ref_str);
    report.extend_schema_issues(code, &issues);
    Some(report.to_value())
}

/// canonical 禁浮点（artifact 级）。
pub fn float_issue(report: &mut Report, value: &Value, code: &str) -> bool {
    match find_float_path(value, "$") {
        Some(path) => {
            report.error(
                code,
                &path,
                "canonical 禁浮点：产物中的数值必须是整数（需要小数用整数定点或字符串）",
            );
            true
        }
        None => false,
    }
}

pub fn ref_id(value: &Value, key: &str) -> String {
    value
        .get(key)
        .and_then(|v| v.as_str())
        .unwrap_or("$")
        .to_string()
}

pub fn report_level(value: &str) -> String {
    match value {
        "L0" | "L1" | "L2" => value.to_string(),
        _ => "L0".to_string(),
    }
}

/// 报告信封（exit 1）：ok=false，result=report，error 取首条 error issue。
pub fn report_envelope(report: Value) -> Envelope {
    let mut code = "NF-VAL-001".to_string();
    let mut path = "$".to_string();
    let mut message = "校验失败".to_string();
    if let Some(issues) = report.get("issues").and_then(|v| v.as_array()) {
        for i in issues {
            if i.get("severity").and_then(|v| v.as_str()) == Some("error") {
                code = i
                    .get("code")
                    .and_then(|v| v.as_str())
                    .unwrap_or("NF-VAL-001")
                    .to_string();
                path = i
                    .get("path")
                    .and_then(|v| v.as_str())
                    .unwrap_or("$")
                    .to_string();
                message = i
                    .get("message")
                    .and_then(|v| v.as_str())
                    .unwrap_or("校验失败")
                    .to_string();
                break;
            }
        }
    }
    let err = CoreError::new(&code)
        .with_message(format!("{path}: {message}"))
        .at(path)
        .with_exit(1);
    Envelope::failure(&err, Some(report))
}

fn maybe_fail(outcome: OpOutcome) -> OpOutcome {
    match outcome {
        Ok((0, result)) => {
            let verdict = result
                .get("verdict")
                .and_then(|v| v.as_str())
                .unwrap_or("pass");
            if verdict == "fail" {
                Ok((1, result))
            } else {
                Ok((0, result))
            }
        }
        other => other,
    }
}

pub fn dispatch(op: &str, req: &Value) -> Envelope {
    let outcome: OpOutcome = match op {
        "canonical" => op_canonical(req),
        "pack-hash" => pack::pack_hash(req),
        "pack-verify" => maybe_fail(pack::pack_verify(req)),
        "import-sniff" => import_ops::import_sniff(req),
        "import" => import_ops::import(req),
        "map-suggest" => import_ops::map_suggest(req),
        "zero-slice" => import_ops::zero_slice(req),
        "protocol-validate" => maybe_fail(protocol::protocol_validate(req)),
        "protocol-render" => protocol::protocol_render(req),
        "graph-validate" => maybe_fail(graph::graph_validate(req)),
        "graph-compile" => graph::graph_compile(req),
        "recipe-compile" => recipe::recipe_compile(req),
        "recipe-card" => crate::recipe_card::recipe_card(req),
        "reflow-start" => crate::reflow::reflow_start(req),
        "reflow-select" => crate::reflow::reflow_select(req),
        "reflow-decide" => crate::reflow::reflow_decide(req),
        "reflow-check" => crate::reflow::reflow_check_op(req),
        "reflow-apply" => crate::reflow::reflow_apply_op(req),
        "reflow-show" => crate::reflow::reflow_show(req),
        "induction-start" => crate::induction::induction_start(req),
        "induction-decide" => crate::induction::induction_decide(req),
        "induction-check" => crate::induction::induction_check_op(req),
        "induction-apply" => crate::induction::induction_apply_op(req),
        "induction-show" => crate::induction::induction_show(req),
        "recording-start" => crate::recording::recording_start(req),
        "recording-step" => crate::recording::recording_step(req),
        "recording-stop" => crate::recording::recording_stop(req),
        "recording-cancel" => crate::recording::recording_cancel(req),
        "recording-decide" => crate::recording::recording_decide(req),
        "recording-recompile" => crate::recording::recording_recompile(req),
        "recording-check" => crate::recording::recording_check_op(req),
        "recording-replay" => crate::recording::recording_replay(req),
        "recording-show" => crate::recording::recording_show(req),
        "recording-save" => crate::recording::recording_save(req),
        "param-validate" => crate::param::param_validate(req),
        "param-table" => crate::param::param_table(req),
        "param-diff" => crate::param::param_diff(req),
        "recipe-validate" => maybe_fail(recipe::recipe_validate(req)),
        "graph-typecheck" => maybe_fail(graph::graph_typecheck(req)),
        "spec-validate" => maybe_fail(spec::spec_validate(req)),
        "license-verify" => license::license_verify(req),
        "assemble" => assemble::assemble(req),
        "quick-assemble" => quick::quick_assemble(req),
        "workbench-assemble-v2" => quick::workbench_assemble_v2(req),
        "agent-report-v2" => quick::agent_report_v2(req),
        "validate" => maybe_fail(assemble::validate(req)),
        "export" => export::export(req),
        "pack-diff" => update::pack_diff(req),
        "pack-update" => crate::pack_release::update_op(req),
        "pack-release-create" => crate::pack_release::create_op(req),
        "pack-release-verify" => maybe_fail(crate::pack_release::verify_op(req)),
        "pack-release-freeze" => crate::pack_release::freeze_op(req),
        "pack-merge" => update::pack_merge(req),
        "overlay-apply" => update::overlay_apply(req),
        "ccos-build-task" => ccos::ccos_build_task(req),
        "ccos-import-result" => ccos::ccos_import_result(req),
        "project-validate" => maybe_fail(project::project_validate(req)),
        "order-new" => order::order_new(req),
        "order-edit" => order::order_edit(req),
        "order-release" => order::order_release(req),
        "order-revise" => order::order_revise(req),
        "order-close" => order::order_close(req),
        "order-archive" => order::order_archive(req),
        "order-record-run" => order::order_record_run(req),
        "order-check" => order::order_check(req),
        "order-list" => order::order_list(req),
        "iade-import-text" => crate::iade::iade_import_text(req),
        "iade-import-file" => crate::iade::iade_import_file(req),
        "iade-import-folder" => crate::iade::iade_import_folder(req),
        "iade-list" => crate::iade::iade_list(req),
        "iade-workbench-graph" | "workbench-graph" => crate::iade::iade_workbench_graph(req),
        "iade-claim-create" => crate::iade::iade_claim_create(req),
        "iade-claim-list" => crate::iade::iade_claim_list(req),
        "iade-claim-update" => crate::iade::iade_claim_update(req),
        "iade-open" => crate::iade::iade_open(req),
        "iade-annotations" => crate::iade::iade_annotations(req),
        "iade-annotate" => crate::iade::iade_annotate(req),
        "iade-update-annotation" => crate::iade::iade_update_annotation(req),
        "iade-delete-annotation" => crate::iade::iade_delete_annotation(req),
        "iade-update-block" => crate::iade::iade_update_block(req),
        "iade-delete-document" => crate::iade::iade_delete_document(req),
        "iade-rename-document" => crate::iade::iade_rename_document(req),
        "iade-repair" => crate::iade::iade_repair(req),
        "iade-stats" => crate::iade::iade_stats(req),
        "iade-search" => crate::iade::iade_search(req),
        "iade-backup" => crate::iade::iade_backup(req),
        "iade-restore" => crate::iade::iade_restore(req),
        "iade-sync-export" => crate::iade::iade_sync_export(req),
        "iade-sync-import" => crate::iade::iade_sync_import(req),
        "iade-receipt-create" => crate::iade::iade_receipt_create(req),
        "iade-receipt-verify" => crate::iade::iade_receipt_verify(req),
        "iade-export-annotations" => crate::iade::iade_export_annotations(req),
        "iade-asset-create" => crate::iade::iade_asset_create(req),
        "iade-asset-verify" => crate::iade::iade_asset_verify(req),
        "iade-ccos-task" => crate::iade::iade_ccos_task(req),
        "iade-ccos-import-result" => crate::iade::iade_ccos_import_result(req),
        "iade-review-annotation" => crate::iade::iade_review_annotation(req),
        "iade-catalog-export" => crate::iade::iade_catalog_export(req),
        "iade-catalog-verify" => crate::iade::iade_catalog_verify(req),
        "draft-create" => draft::draft_create(req),
        "draft-block-op" => draft::draft_block_op(req),
        "suggestion-apply" => draft::suggestion_apply(req),
        "draft-diff" => draft::draft_diff(req),
        "draft-to-spec" => draft::draft_to_spec(req),
        "outline-suggest" => production::outline_suggest(req),
        "outline-apply" => production::outline_apply(req),
        "variant-build" => production::variant_build(req),
        "draft-merge" => production::draft_merge(req),
        "quality-lite" => production::quality_lite(req),
        "fulltext-search" => search::fulltext_search(req),
        "agent-plan-check" => agent_plan::agent_plan_check(req),
        "agent-plan-execute" => agent_exec::agent_plan_execute(req),
        "agent-trace-check" => agent_trace::agent_trace_check(req),
        "reader-render" => production::reader_render(req),
        "series-plan" => production::series_plan(req),
        "export-preset" => production::export_preset(req),
        "sdir-import" => crate::sdir::import_op(req),
        "layout-import" => crate::layout::layout_import_op(req),
        "sdir-validate" => maybe_fail(crate::sdir::validate_op(req)),
        "sdir-diff" => crate::sdir::diff_op(req),
        "sdir-merge" => maybe_fail(crate::sdir::merge_op(req)),
        "sdir-fuse" => maybe_fail(crate::sdir::fuse_op(req)),
        "sdir-repair" => crate::repair::repair_op(req),
        "claim-add" => crate::claim::claim_add_op(req),
        "claim-verify" => crate::claim::claim_verify_op(req),
        "budget-check" => crate::budget::budget_check_op(req),
        "migrate-plan" => crate::migration::migrate_plan_op(req),
        "migrate-apply" => crate::migration::migrate_apply_op(req),
        "audit-append" => crate::audit::audit_append_op(req),
        "audit-verify" => crate::audit::audit_verify_op(req),
        "trust-root-add" => crate::trust::trust_root_add_op(req),
        "trust-root-rotate" => crate::trust::trust_root_rotate_op(req),
        "trust-root-verify" => crate::trust::trust_root_verify_op(req),
        "trust-root-revoke" => crate::trust::trust_root_revoke_op(req),
        "report-fidelity" => crate::report_ops::fidelity_report_op(req),
        "report-a11y" => crate::report_ops::a11y_report_op(req),
        "extension-list" => crate::extension::extension_list_op(req),
        "extension-verify" => crate::extension::extension_verify_op(req),
        "extension-apply" => crate::extension::extension_apply_op(req),
        "preset-list" => crate::preset::preset_list_op(req),
        "preset-apply" => crate::preset::preset_apply_op(req),
        "portable-export" => crate::portable::portable_export_op(req),
        "portable-import" => crate::portable::portable_import_op(req),
        "portable-exit" => crate::portable::portable_exit_op(req),
        "contract-compile" => crate::contract::compile_op(req),
        "contract-solve" => crate::contract::solve_op(req),
        "contract-explain" => crate::contract::explain_op(req),
        "build-journal" => crate::build::journal_op(req),
        "build-why" => crate::build::why_op(req),
        "build-plan" => crate::build::build_plan_op(req),
        "build-run" => crate::build::build_run_op(req),
        "build-incremental" => crate::build::build_incremental_op(req),
        "block-plan" => crate::build::block_plan_op(req),
        "block-incremental" => crate::build::block_incremental_op(req),
        "fragment-validate" => crate::composition::fragment_validate_op(req),
        "compose-validate" => crate::composition::composition_validate_op(req),
        "compose-render" => crate::composition::compose_render_op(req),
        "ai-plan" => crate::ai::plan_op(req),
        "ai-run-verify" => crate::ai::verify_op(req),
        "prompt-compile" => crate::prompt::compile_op(req),
        "assemble-run" => run::assemble_run(req),
        "assemble-resume" => run::assemble_resume(req),
        "assemble-rollback" => run::assemble_rollback(req),
        "assemble-inspect" => run::assemble_inspect(req),
        "assemble-dry-run" => crate::dry_run::assemble_dry_run(req),
        "dry-run-compare" => crate::dry_run::dry_run_compare(req),
        "order-can-build" => crate::can_build::order_can_build(req),
        "order-from-goal" => crate::order_proposal::order_from_goal(req),
        "order-proposal-edit" => crate::order_proposal::order_proposal_edit(req),
        "order-proposal-check" => crate::order_proposal::order_proposal_check(req),
        "order-from-proposal" => crate::order_proposal::order_from_proposal(req),
        "address-parse" => crate::address::address_parse(req),
        "address-resolve" => crate::address::address_resolve(req),
        "address-alias-add" => crate::address::address_alias_add(req),
        "address-index" => crate::address::address_index(req),
        "repro-verify" => crate::repro::repro_verify_op(req),
        "repro-export" => crate::repro::repro_export_op(req),
        "repro-import" => crate::repro::repro_import_op(req),
        "repro-rebuild" => crate::repro::repro_rebuild_op(req),
        "run-lock-build" => crate::run_lock::run_lock_build_op(req),
        "run-lock-verify" => crate::run_lock::run_lock_verify_op(req),
        "run-lock-upgrades" => crate::run_lock::run_lock_upgrades_op(req),
        "run-lock-apply-upgrades" => crate::run_lock::run_lock_apply_upgrades_op(req),
        "run-lock-change" => crate::run_lock::run_lock_change_op(req),
        "input-lock-build" => crate::input_lock::input_lock_build_op(req),
        "input-lock-show" => crate::input_lock::input_lock_show_op(req),
        "input-lock-verify" => crate::input_lock::input_lock_verify_op(req),
        "input-lock-diff" => crate::input_lock::input_lock_diff_op(req),
        "input-lock-save" => crate::input_lock::input_lock_save_op(req),
        "rebuild-verify" => crate::rebuild::rebuild_verify_op(req),
        "rebuild-report-show" => crate::rebuild::rebuild_report_show_op(req),
        "rebuild-report-verify" => crate::rebuild::rebuild_report_verify_op(req),
        "rebuild-report-list" => crate::rebuild::rebuild_report_list_op(req),
        "rebuild-report-save" => crate::rebuild::rebuild_report_save_op(req),
        "impact-analyze" => crate::change_impact::impact_analyze_op(req),
        "impact-report-show" => crate::change_impact::impact_report_show_op(req),
        "impact-report-verify" => crate::change_impact::impact_report_verify_op(req),
        "impact-report-list" => crate::change_impact::impact_report_list_op(req),
        "impact-report-save" => crate::change_impact::impact_report_save_op(req),
        "impact-apply" => crate::change_impact::impact_apply_op(req),
        "environment-capture" => crate::environment::environment_capture_op(req),
        "environment-diff" => crate::environment::environment_diff_op(req),
        "environment-show" => crate::environment::environment_show_op(req),
        "environment-list" => crate::environment::environment_list_op(req),
        "environment-save" => crate::environment::environment_save_op(req),
        "environment-rebuild" => crate::environment::environment_rebuild_op(req),
        "var-resolve" => crate::runtime_variables::var_resolve_op(req),
        "var-show" => crate::runtime_variables::var_show_op(req),
        "var-list" => crate::runtime_variables::var_list_op(req),
        "var-usage" => crate::runtime_variables::var_usage_op(req),
        "var-audit" => crate::runtime_variables::var_audit_op(req),
        "var-diff" => crate::runtime_variables::var_diff_op(req),
        "var-freeze" => crate::runtime_variables::var_freeze_op(req),
        "var-refresh" => crate::runtime_variables::var_refresh_op(req),
        "regression-suite-validate" => crate::regression::regression_suite_validate_op(req),
        "regression-suite-show" => crate::regression::regression_suite_show_op(req),
        "regression-suite-list" => crate::regression::regression_suite_list_op(req),
        "regression-suite-save" => crate::regression::regression_suite_save_op(req),
        "regression-run" => crate::regression::regression_run_op(req),
        "regression-report-show" => crate::regression::regression_report_show_op(req),
        "regression-report-verify" => crate::regression::regression_report_verify_op(req),
        "regression-report-list" => crate::regression::regression_report_list_op(req),
        "regression-report-save" => crate::regression::regression_report_save_op(req),
        "regression-deliverable" => crate::regression::regression_deliverable_op(req),
        "diff-build" => crate::assembly_diff::diff_build_op(req),
        "diff-show" => crate::assembly_diff::diff_show_op(req),
        "diff-verify" => crate::assembly_diff::diff_verify_op(req),
        "diff-list" => crate::assembly_diff::diff_list_op(req),
        "diff-save" => crate::assembly_diff::diff_save_op(req),
        "diff-accept" => crate::assembly_diff::diff_accept_op(req),
        "diff-acceptance-list" => crate::assembly_diff::diff_acceptance_list_op(req),
        "diff-acceptance-show" => crate::assembly_diff::diff_acceptance_show_op(req),
        "diff-source" => crate::assembly_diff::diff_source_op(req),
        "slot-task-slots" => crate::slot_task::slot_task_slots_op(req),
        "slot-task-validate" => crate::slot_task::slot_task_validate_op(req),
        "slot-task-show" => crate::slot_task::slot_task_show_op(req),
        "slot-task-create" => crate::slot_task::slot_task_create_op(req),
        "slot-task-list" => crate::slot_task::slot_task_list_op(req),
        "slot-task-submit" => crate::slot_task::slot_task_submit_op(req),
        "slot-task-accept" => crate::slot_task::slot_task_accept_op(req),
        "slot-task-verify" => crate::slot_task::slot_task_verify_op(req),
        "slot-task-chain" => crate::slot_task::slot_task_chain_op(req),
        "candidate-submit" => crate::candidate::candidate_submit_op(req),
        "candidate-accept" => crate::candidate::candidate_accept_op(req),
        "candidate-reject" => crate::candidate::candidate_reject_op(req),
        "candidate-revise" => crate::candidate::candidate_revise_op(req),
        "candidate-discard" => crate::candidate::candidate_discard_op(req),
        "candidate-show" => crate::candidate::candidate_show_op(req),
        "candidate-list" => crate::candidate::candidate_list_op(req),
        "candidate-diff" => crate::candidate::candidate_diff_op(req),
        "candidate-verify" => crate::candidate::candidate_verify_op(req),
        "action-kinds" => crate::ai_action::ai_action_kinds_op(req),
        "action-preview" => crate::ai_action::ai_action_preview_op(req),
        "action-show" => crate::ai_action::ai_action_show_op(req),
        "action-journal" => crate::ai_action::ai_action_journal_op(req),
        "action-sessions" => crate::ai_action::ai_action_sessions_op(req),
        "action-replay" => crate::ai_action::ai_action_replay_op(req),
        "action-verify" => crate::ai_action::ai_action_verify_op(req),
        "action-apply" => crate::ai_action::ai_action_apply_op(req),
        "action-undo" => crate::ai_action::ai_action_undo_op(req),
        "action-redo" => crate::ai_action::ai_action_redo_op(req),
        "action-reject" => crate::ai_action::ai_action_reject_op(req),
        "action-session-undo" => crate::ai_action::ai_action_session_undo_op(req),
        "constraint-pack-save" => crate::constraint_pack::constraint_pack_save_op(req),
        "constraint-pack-show" => crate::constraint_pack::constraint_pack_show_op(req),
        "constraint-pack-list" => crate::constraint_pack::constraint_pack_list_op(req),
        "constraint-pack-validate" => crate::constraint_pack::constraint_pack_validate_op(req),
        "constraint-eval" => crate::constraint_pack::constraint_eval_op(req),
        "constraint-attach" => crate::constraint_pack::constraint_attach_op(req),
        "provider-card-save" => crate::provider_capability::provider_card_save_op(req),
        "provider-card-show" => crate::provider_capability::provider_card_show_op(req),
        "provider-card-list" => crate::provider_capability::provider_card_list_op(req),
        "provider-card-validate" => crate::provider_capability::provider_card_validate_op(req),
        "route-plan" => crate::provider_capability::route_plan_op(req),
        "port-route" => crate::port_ops::port_route(req),
        "port-plan" => crate::port_ops::port_plan(req),
        "template-port-requirements" => crate::port_ops::template_port_requirements(req),
        "template-port-plan" => crate::port_ops::template_port_plan(req),
        "order-port-plan" => crate::port_ops::order_port_plan(req),
        "order-batch-port-plan" => crate::port_ops::order_batch_port_plan(req),
        "port-plan-stale" => crate::port_ops::port_plan_stale(req),
        "port-call" => crate::port_ops::port_call(req),
        "port-plan-call" => crate::port_ops::port_plan_call(req),
        "port-invoke" => crate::port_ops::port_invoke(req),
        "port-run" => crate::port_ops::port_run(req),
        "port-export" => crate::port_ops::port_export(req),
        "port-audit" => crate::port_ops::port_audit(req),
        "port-pack" => crate::port_ops::port_pack(req),
        "port-import" => crate::port_ops::port_import(req),
        "port-evidence" => crate::port_ops::port_evidence(req),
        "port-ccos" => crate::port_ops::port_ccos(req),
        "port-trust" => crate::port_ops::port_trust(req),
        "port-graph-check" => crate::port_ops::port_graph_check(req),
        "port-stale-diff" => crate::port_ops::port_stale_diff(req),
        "asset-ledger-list" => crate::port_ops::asset_ledger_list(req),
        "asset-ledger-verify" => crate::port_ops::asset_ledger_verify(req),
        "asset-ledger-propose" => crate::port_ops::asset_ledger_propose(req),
        "asset-ledger-import" => crate::port_ops::asset_ledger_import(req),
        "asset-ledger-reenter" => crate::port_ops::asset_ledger_reenter(req),
        "asset-ledger-review" => crate::port_ops::asset_ledger_review(req),
        "asset-ledger-promote" => crate::port_ops::asset_ledger_promote(req),
        "asset-ledger-deprecate" => crate::port_ops::asset_ledger_deprecate(req),
        "asset-ledger-mark-stale" => crate::port_ops::asset_ledger_mark_stale(req),
        "asset-ledger-refresh" => crate::port_ops::asset_ledger_refresh(req),
        "route-save" => crate::provider_capability::route_save_op(req),
        "route-show" => crate::provider_capability::route_show_op(req),
        "route-list" => crate::provider_capability::route_list_op(req),
        "route-verify" => crate::provider_capability::route_verify_op(req),
        "provider-needs-attach" => crate::provider_capability::provider_needs_attach_op(req),
        "local-provider-save" => crate::local_model::local_provider_save_op(req),
        "local-provider-show" => crate::local_model::local_provider_show_op(req),
        "local-provider-list" => crate::local_model::local_provider_list_op(req),
        "local-model-check" => crate::local_model::local_model_check_op(req),
        "local-model-run" => crate::local_model::local_model_run_op(req),
        "local-model-show" => crate::local_model::local_model_show_op(req),
        "local-model-list" => crate::local_model::local_model_list_op(req),
        "local-model-verify" => crate::local_model::local_model_verify_op(req),
        "ai-ledger-append" => crate::ai_provenance::ai_ledger_append_op(req),
        "ai-ledger-history" => crate::ai_provenance::ai_ledger_history_op(req),
        "ai-ledger-trace" => crate::ai_provenance::ai_ledger_trace_op(req),
        "ai-ledger-verify" => crate::ai_provenance::ai_ledger_verify_op(req),
        "ai-ledger-export" => crate::ai_provenance::ai_ledger_export_op(req),
        "task-package-export" => crate::offline_task_package::task_package_export_op(req),
        "task-package-inspect" => crate::offline_task_package::task_package_inspect_op(req),
        "task-package-verify" => crate::offline_task_package::task_package_verify_op(req),
        "task-package-list" => crate::offline_task_package::task_package_list_op(req),
        "task-package-run-result" => crate::offline_task_package::task_package_run_result_op(req),
        "task-package-import-result" => crate::offline_task_package::task_package_import_result_op(req),
        "task-package-confirm" => crate::offline_task_package::task_package_confirm_op(req),
        "task-package-result-show" => crate::offline_task_package::task_package_result_show_op(req),
        "task-package-result-verify" => crate::offline_task_package::task_package_result_verify_op(req),
        "task-package-result-list" => crate::offline_task_package::task_package_result_list_op(req),
        "task-center-submit" => crate::task_center::task_center_submit_op(req),
        "task-center-run" => crate::task_center::task_center_run_op(req),
        "task-center-show" => crate::task_center::task_center_show_op(req),
        "task-center-list" => crate::task_center::task_center_list_op(req),
        "task-center-logs" => crate::task_center::task_center_logs_op(req),
        "task-center-cancel" => crate::task_center::task_center_cancel_op(req),
        "task-center-retry" => crate::task_center::task_center_retry_op(req),
        "task-center-verify" => crate::task_center::task_center_verify_op(req),
        "my-action-save" => crate::my_action::my_action_save_op(req),
        "my-action-update" => crate::my_action::my_action_update_op(req),
        "my-action-list" => crate::my_action::my_action_list_op(req),
        "my-action-show" => crate::my_action::my_action_show_op(req),
        "my-action-run" => crate::my_action::my_action_run_op(req),
        "protection-lock-create" => crate::protection_lock::protection_lock_create_op(req),
        "protection-lock-release" => crate::protection_lock::protection_lock_release_op(req),
        "protection-lock-list" => crate::protection_lock::protection_lock_list_op(req),
        "protection-lock-show" => crate::protection_lock::protection_lock_show_op(req),
        "protection-lock-digest" => crate::protection_lock::protection_lock_digest_op(req),
        "protection-lock-check-change" => crate::protection_lock::protection_lock_check_change_op(req),
        "workspace-bundle-export" => crate::workspace_bundle::workspace_bundle_export_op(req),
        "workspace-bundle-import" => crate::workspace_bundle::workspace_bundle_import_op(req),
        "workspace-bundle-show" => crate::workspace_bundle::workspace_bundle_show_op(req),
        "workspace-bundle-verify" => crate::workspace_bundle::workspace_bundle_verify_op(req),
        "workspace-bundle-list" => crate::workspace_bundle::workspace_bundle_list_op(req),
        "assembly-view-show" => crate::assembly_view::assembly_view_show_op(req),
        "assembly-view-select" => crate::assembly_view::assembly_view_select_op(req),
        "assembly-view-actions" => crate::assembly_view::assembly_view_actions_op(req),
        "assembly-view-submit-task" => crate::assembly_view::assembly_view_submit_task_op(req),
        "assembly-view-execute" => crate::assembly_view::assembly_view_execute_op(req),
        "reading-set-build" => crate::reading_set::reading_set_build_op(req),
        "reading-set-show" => crate::reading_set::reading_set_show_op(req),
        "reading-set-verify" => crate::reading_set::reading_set_verify_op(req),
        "reading-set-list" => crate::reading_set::reading_set_list_op(req),
        "reading-set-gate" => crate::reading_set::reading_set_gate_op(req),
        "reading-set-cites" => crate::reading_set::reading_set_cites_op(req),
        "reading-set-save" => crate::reading_set::reading_set_save_op(req),
        "reading-set-attach" => crate::reading_set::reading_set_attach_op(req),
        "evidence-gap-audit" => crate::evidence_gap::evidence_gap_audit_op(req),
        "evidence-gap-show" => crate::evidence_gap::evidence_gap_show_op(req),
        "evidence-gap-list" => crate::evidence_gap::evidence_gap_list_op(req),
        "evidence-gap-link" => crate::evidence_gap::evidence_gap_link_op(req),
        "human-confirm" => crate::human_confirmation::human_confirm_op(req),
        "human-confirm-batch" => crate::human_confirmation::human_confirm_batch_op(req),
        "human-confirm-show" => crate::human_confirmation::human_confirm_show_op(req),
        "human-confirm-list" => crate::human_confirmation::human_confirm_list_op(req),
        "human-confirm-verify" => crate::human_confirmation::human_confirm_verify_op(req),
        "human-gate" => crate::human_confirmation::human_gate_op(req),
        "human-gate-apply" => crate::human_confirmation::human_gate_apply_op(req),
        "context-assemble" => crate::context_manifest::context_assemble_op(req),
        "context-show" => crate::context_manifest::context_show_op(req),
        "context-list" => crate::context_manifest::context_list_op(req),
        "context-verify" => crate::context_manifest::context_verify_op(req),
        "recipe-diff" => crate::recipe_upgrade::recipe_diff_op(req),
        "reference-impact" => crate::reference_impact::reference_impact_op(req),
        "reference-impact-verify" => crate::reference_impact::reference_impact_verify_op(req),
        "reference-impact-locate" => crate::reference_impact::reference_impact_locate_op(req),
        "reference-impact-save" => crate::reference_impact::reference_impact_save_op(req),
        "package-source-list" => crate::package_source::package_source_list_op(req),
        "package-source-show" => crate::package_source::package_source_show_op(req),
        "package-installed-list" => crate::package_source::package_installed_list_op(req),
        "package-installed-show" => crate::package_source::package_installed_show_op(req),
        "package-verify" => crate::package_source::package_verify_op(req),
        "package-install" => crate::package_source::package_install_op(req),
        "package-upgrade" => crate::package_source::package_upgrade_op(req),
        "package-uninstall" => crate::package_source::package_uninstall_op(req),
        "package-audit-list" => crate::package_source::package_audit_list_op(req),
        "dataset-contract-validate" => crate::dataset::dataset_contract_validate_op(req),
        "dataset-contract-register" => crate::dataset::dataset_contract_register_op(req),
        "dataset-contract-list" => crate::dataset::dataset_contract_list_op(req),
        "dataset-contract-show" => crate::dataset::dataset_contract_show_op(req),
        "dataset-validate" => crate::dataset::dataset_validate_op(req),
        "dataset-import" => crate::dataset::dataset_import_op(req),
        "dataset-show" => crate::dataset::dataset_show_op(req),
        "dataset-list" => crate::dataset::dataset_list_op(req),
        "dataset-verify" => crate::dataset::dataset_verify_op(req),
        "dataset-slot-save" => crate::dataset::dataset_slot_save_op(req),
        "dataset-slot-list" => crate::dataset::dataset_slot_list_op(req),
        "dataset-slot-show" => crate::dataset::dataset_slot_show_op(req),
        "dataset-binding-validate" => crate::dataset::dataset_binding_validate_op(req),
        "dataset-binding-save" => crate::dataset::dataset_binding_save_op(req),
        "dataset-binding-list" => crate::dataset::dataset_binding_list_op(req),
        "dataset-binding-show" => crate::dataset::dataset_binding_show_op(req),
        "dataset-swap-preview" => crate::dataset::dataset_swap_preview_op(req),
        "dataset-swap" => crate::dataset::dataset_swap_op(req),
        "dataset-reassemble" => crate::dataset::dataset_reassemble_op(req),
        "dataset-output-save" => crate::dataset::dataset_output_save_op(req),
        "dataset-output-show" => crate::dataset::dataset_output_show_op(req),
        "dataset-manifest" => crate::dataset::dataset_manifest_op(req),
        "dataset-order-view" => crate::dataset::dataset_order_view_op(req),
        "mapping-validate" => crate::input_mapping::mapping_validate_op(req),
        "mapping-save" => crate::input_mapping::mapping_save_op(req),
        "mapping-list" => crate::input_mapping::mapping_list_op(req),
        "mapping-show" => crate::input_mapping::mapping_show_op(req),
        "mapping-preview" => crate::input_mapping::mapping_preview_op(req),
        "mapping-apply" => crate::input_mapping::mapping_apply_op(req),
        "mapping-archive" => crate::input_mapping::mapping_archive_op(req),
        "mapping-order-view" => crate::input_mapping::mapping_order_view_op(req),
        "form-list" => crate::delivery_form::form_list_op(req),
        "form-show" => crate::delivery_form::form_show_op(req),
        "form-validate" => crate::delivery_form::form_validate_op(req),
    "form-check" => crate::delivery_form::form_check_op(req),
    "form-template-list" => crate::form_templates::form_template_list_op(req),
    "form-template-show" => crate::form_templates::form_template_show_op(req),
    "form-template-validate" => crate::form_templates::form_template_validate_op(req),
    "form-template-start" => crate::form_templates::form_template_start_op(req),
    "form-sample-list" => crate::form_templates::form_sample_list_op(req),
    "form-sample-show" => crate::form_templates::form_sample_show_op(req),
    "form-sample-validate" => crate::form_templates::form_sample_validate_op(req),
    "form-sample-verify" => crate::form_templates::form_sample_verify_op(req),
    "form-sample-export" => crate::form_templates::form_sample_export_op(req),
    "form-sample-open" => crate::form_templates::form_sample_open_op(req),
    "start-options" => crate::start_state::start_options_op(req),
    "start-new" => crate::start_state::start_new_op(req),
    "start-show" => crate::start_state::start_show_op(req),
    "start-choose" => crate::start_state::start_choose_op(req),
    "start-start" => crate::start_state::start_start_op(req),
    "start-back" => crate::start_state::start_back_op(req),
    "preview-build" => crate::preview::preview_build_op(req),
    "preview-show" => crate::preview::preview_show_op(req),
    "preview-verify" => crate::preview::preview_verify_op(req),
    "preview-source" => crate::preview::preview_source_op(req),
        "projection-validate" => crate::projection_graph::projection_validate_op(req),
        "projection-create" => crate::projection_graph::projection_create_op(req),
        "projection-show" => crate::projection_graph::projection_show_op(req),
        "projection-list" => crate::projection_graph::projection_list_op(req),
        "projection-history" => crate::projection_graph::projection_history_op(req),
        "projection-impact" => crate::projection_graph::projection_impact_op(req),
        "projection-reproject" => crate::projection_graph::projection_reproject_op(req),
        "projection-tweak" => crate::projection_graph::projection_tweak_op(req),
        "projection-reset" => crate::projection_graph::projection_reset_op(req),
        "projection-spec-validate" => crate::projection_spec::projection_spec_validate_op(req),
        "projection-spec-show" => crate::projection_spec::projection_spec_show_op(req),
        "projection-spec-list" => crate::projection_spec::projection_spec_list_op(req),
        "projection-spec-preview" => crate::projection_spec::projection_spec_preview_op(req),
        "projection-spec-apply" => crate::projection_spec::projection_spec_apply_op(req),
        "card-rule-list" => crate::card_deck::card_rule_list_op(req),
        "card-rule-show" => crate::card_deck::card_rule_show_op(req),
        "card-rule-validate" => crate::card_deck::card_rule_validate_op(req),
        "card-rule-save" => crate::card_deck::card_rule_save_op(req),
        "card-validate" => crate::card_deck::card_validate_op(req),
        "card-project" => crate::card_deck::card_project_op(req),
        "card-show" => crate::card_deck::card_show_op(req),
        "card-list" => crate::card_deck::card_list_op(req),
        "card-history" => crate::card_deck::card_history_op(req),
        "card-diff" => crate::card_deck::card_diff_op(req),
        "card-reproject" => crate::card_deck::card_reproject_op(req),
        "card-tweak" => crate::card_deck::card_tweak_op(req),
        "card-reset" => crate::card_deck::card_reset_op(req),
        "qa-rule-list" => crate::qa_set::qa_rule_list_op(req),
        "qa-rule-show" => crate::qa_set::qa_rule_show_op(req),
        "qa-rule-validate" => crate::qa_set::qa_rule_validate_op(req),
        "qa-rule-save" => crate::qa_set::qa_rule_save_op(req),
        "qa-validate" => crate::qa_set::qa_validate_op(req),
        "qa-generate" => crate::qa_set::qa_generate_op(req),
        "qa-show" => crate::qa_set::qa_show_op(req),
        "qa-list" => crate::qa_set::qa_list_op(req),
        "qa-history" => crate::qa_set::qa_history_op(req),
        "qa-source-map" => crate::qa_set::qa_source_map_op(req),
        "qa-confirm" => crate::qa_set::qa_confirm_op(req),
        "qa-edit" => crate::qa_set::qa_edit_op(req),
        "qa-delete" => crate::qa_set::qa_delete_op(req),
        "qa-reproject" => crate::qa_set::qa_reproject_op(req),
        "consistency-policy-list" => crate::consistency::consistency_policy_list_op(req),
        "consistency-policy-show" => crate::consistency::consistency_policy_show_op(req),
        "consistency-policy-validate" => crate::consistency::consistency_policy_validate_op(req),
        "consistency-policy-save" => crate::consistency::consistency_policy_save_op(req),
        "consistency-check" => crate::consistency::consistency_check_op(req),
        "consistency-report-list" => crate::consistency::consistency_report_list_op(req),
        "consistency-report-show" => crate::consistency::consistency_report_show_op(req),
        "consistency-report-verify" => crate::consistency::consistency_report_verify_op(req),
        "consistency-report-save" => crate::consistency::consistency_report_save_op(req),
        "number-validate" => crate::computed_number::number_validate_op(req),
        "number-eval" => crate::computed_number::number_eval_op(req),
        "number-show" => crate::computed_number::number_show_op(req),
        "number-list" => crate::computed_number::number_list_op(req),
        "number-trace" => crate::computed_number::number_trace_op(req),
        "number-save" => crate::computed_number::number_save_op(req),
        "number-render" => crate::computed_number::number_render_op(req),
        "quantity-validate" => crate::quantity::quantity_validate_op(req),
        "quantity-parse" => crate::quantity::quantity_parse_op(req),
        "quantity-render" => crate::quantity::quantity_render_op(req),
        "quantity-units" => crate::quantity::quantity_units_op(req),
        "quantity-locales" => crate::quantity::quantity_locales_op(req),
        "quantity-date" => crate::quantity::quantity_date_op(req),
        "stale-check" => crate::data_stale::stale_check_op(req),
        "stale-preflight" => crate::data_stale::stale_preflight_op(req),
        "stale-show" => crate::data_stale::stale_show_op(req),
        "stale-recompute" => crate::data_stale::stale_recompute_op(req),
        "stale-ignore" => crate::data_stale::stale_ignore_op(req),
        "point-create" => crate::point_unit::point_create_op(req),
        "point-edit" => crate::point_unit::point_edit_op(req),
        "point-list" => crate::point_unit::point_list_op(req),
        "point-show" => crate::point_unit::point_show_op(req),
        "point-usage" => crate::point_unit::point_usage_op(req),
        "point-view-show" => crate::point_unit::point_view_show_op(req),
        "point-view-create" => crate::point_unit::point_view_create_op(req),
        "point-render" => crate::point_unit::point_render_op(req),
        "length-budget-build" => crate::length_budget::length_budget_build_op(req),
        "length-check" => crate::length_budget::length_check_op(req),
        "length-verify" => crate::length_budget::length_verify_op(req),
        "length-budget-save" => crate::length_budget::length_budget_save_op(req),
        "length-spec-budget-set" => crate::length_budget::length_spec_budget_set_op(req),
        "object-type-list" => crate::object_type::object_type_list_op(req),
        "object-type-show" => crate::object_type::object_type_show_op(req),
        "object-type-validate" => crate::object_type::object_type_validate_op(req),
        "object-type-register" => crate::object_type::object_type_register_op(req),
        "object-instance-list" => crate::object_type::object_instance_list_op(req),
        "object-instance-show" => crate::object_type::object_instance_show_op(req),
        "object-instance-validate" => crate::object_type::object_instance_validate_op(req),
        "object-instance-save" => crate::object_type::object_instance_save_op(req),
        "object-instance-export" => crate::object_type::object_instance_export_op(req),
        "object-instance-delete" => crate::object_type::object_instance_delete_op(req),
        "object-instance-search" => crate::object_type::object_instance_search_op(req),
        "object-instance-revalidate" => crate::object_type::object_instance_revalidate_op(req),
        "object-export-verify" => crate::object_type::object_export_verify_op(req),
        "recipe-upgrades" => crate::recipe_upgrade::recipe_upgrades_op(req),
        "recipe-migration-preview" => crate::recipe_upgrade::recipe_migration_preview_op(req),
        "recipe-migration-migrate" => crate::recipe_upgrade::recipe_migration_migrate_op(req),
        "recipe-migration-stay" => crate::recipe_upgrade::recipe_migration_stay_op(req),
        "recipe-migration-rollback" => crate::recipe_upgrade::recipe_migration_rollback_op(req),
        "recipe-migration-show" => crate::recipe_upgrade::recipe_migration_show_op(req),
        "recipe-migration-list" => crate::recipe_upgrade::recipe_migration_list_op(req),
        "recipe-migration-verify" => crate::recipe_upgrade::recipe_migration_verify_op(req),
        "assemble-explain" => crate::provenance::assemble_explain(req),
        "assemble-explain-check" => crate::provenance::assemble_explain_check(req),
        "assemble-explain-state" => crate::provenance::assemble_explain_state(req),
        "module-recall" => recall::module_recall(req),
        "plan-replace" => plan_replace::plan_replace(req),
        "edit-append" => crate::edit::edit_append(req),
        "edit-replay" => crate::edit::edit_replay(req),
        "pack-resolve" => crate::packlock::pack_resolve(req),
        "pack-lock-verify" => crate::packlock::pack_lock_verify(req),
        "capability-list" => crate::capability::capability_list(req),
        "capability-registry" => crate::capability::capability_registry_op(req),
        "capability-get" => crate::capability::capability_get_op(req),
        "cap-check" => crate::capability::cap_check(req),
        "agent-policy-resolve" => crate::capability::agent_policy_resolve(req),
        "sync-status" => sync::sync_status(req),
        "sync-export" => sync::sync_export(req),
        "sync-merge" => sync::sync_merge(req),
        "sync-apply" => sync::sync_apply(req),
        "macro-validate" => crate::macros::validate_op(req),
        "macro-plan" => crate::macros::plan_op(req),
        "source-add" => crate::source::add_op(req),
        "source-verify" => crate::source::verify_op(req),
        "source-chain-build" => crate::source::chain_build_op(req),
        "source-chain-verify" => crate::source::chain_verify_op(req),
        "compose-run" => crate::compose::compose_op(req),
        "export-profile" => crate::build::export_profile_op(req),
        "export-accessible" => crate::build::export_accessible_op(req),
        "sdir-export" => crate::sdir_io::sdir_export_op(req),
        "sdir-load" => crate::sdir_io::sdir_load_op(req),
        "evidence-create" => crate::evidence::evidence_create_op(req),
        "evidence-verify" => maybe_fail(crate::evidence::evidence_verify_op(req)),
        "evidence-pack" => crate::evidence::evidence_pack_op(req),
        "evidence-verify-package" => maybe_fail(crate::evidence::evidence_verify_package_op(req)),
        "evidence-freeze" => crate::evidence::evidence_freeze_op(req),
        "evidence-keygen" => crate::evidence::evidence_keygen_op(req),
        "reuse-index" => crate::reuse::reuse_index_op(req),
        "reuse-impact" => crate::reuse::reuse_impact_op(req),
        "template-induce" => crate::template::induce_op(req),
        "schema-induce" => crate::template::induce_spec_op(req),
        "template-migrate" => crate::template::migrate_op(req),
        "plan-solve" => crate::solve::plan_solve_op(req),
        "plan-explain" => crate::solve::plan_explain_op(req),
        other => Err(usage(format!("未知 op {other}（见 app/docs/CLI.md §3）"))),
    };
    match outcome {
        Ok((1, report)) => report_envelope(report),
        Ok((exit, result)) => {
            if exit == 0 {
                Envelope::success(result)
            } else {
                Envelope {
                    ok: false,
                    exit,
                    result: Some(result),
                    error: None,
                }
            }
        }
        Err(err) => {
            if err.exit == 1 {
                let report = crate::report::failure_report(
                    "L0",
                    &Value::Null,
                    "unknown",
                    "$",
                    &err.code,
                    err.path.as_deref().unwrap_or("$"),
                    &err.message,
                );
                report_envelope(report)
            } else {
                Envelope::failure(&err, None)
            }
        }
    }
}

fn op_canonical(req: &Value) -> OpOutcome {
    let value = req_value(req, "value")?;
    let canonical = canonical_string(value)?;
    let digest = digest_value(value)?;
    Ok((
        0,
        serde_json::json!({"canonical": canonical, "digest": digest}),
    ))
}

/// 请求体解析（CLI/FFI 共用）：单次 JSON，UTF-8 无 BOM，大小/深度上限。
pub fn parse_request(bytes: &[u8]) -> Result<Value, CoreError> {
    let v = parse_json_bytes(bytes)?;
    if !v.is_object() {
        return Err(usage("请求体必须是 JSON object"));
    }
    Ok(v)
}

pub fn load_artifact_path(req: &Value, key: &str) -> Result<Value, CoreError> {
    let p = req_str(req, key)?;
    crate::fsutil::load_json_file(Path::new(&resolve_path(p)))
}
