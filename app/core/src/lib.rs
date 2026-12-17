//! nf-app-core：NF APP 共享核心（A0–A5 参考实现）。
//! 规范：app/docs/CONTRACT.md、app/docs/CLI.md；schema/limits/错误码均在编译期内嵌。

pub mod ai;
pub mod address;
pub mod audit;
pub mod backup;
pub mod budget;
pub mod build;
pub mod can_build;
pub mod canonical;
pub mod data_stale;
pub mod delivery_form;
pub mod projection_graph;
pub mod card_deck;
pub mod point_unit;
pub mod quantity;
pub mod dataset;
pub mod input_mapping;
pub mod capability;
pub mod claim;
pub mod cli;
pub mod compose;
pub mod composition;
pub mod computed_number;
pub mod contract;
pub mod docx;
pub mod dry_run;
pub mod edit;
pub mod error;
pub mod evidence;
pub mod ext;
pub mod extension;
pub mod ffi;
pub mod fixtures;
pub mod fsutil;
pub mod golden;
pub mod iade;
pub mod induction;
pub mod layout;
pub mod license_entitlement;
pub mod length_budget;
pub mod limits;
#[path = "macro.rs"]
pub mod macros;
pub mod markdown;
pub mod migration;
pub mod ops;
pub mod pack_release;
pub mod packlock;
pub mod package_source;
pub mod param;
pub mod pdf;
pub mod portable;
pub mod production_order;
pub mod order_proposal;
pub mod object_type;
pub mod preset;
pub mod provenance;
pub mod prompt;
pub mod repair;
pub mod recipe_upgrade;
pub mod recipe_card;
pub mod recording;
pub mod reference_impact;
pub mod reflow;
pub mod repro;
pub mod report;
pub mod report_ops;
pub mod reuse;
pub mod run_lock;
pub mod schema;
pub mod sdir;
pub mod sdir_io;
pub mod skillpack;
pub mod solve;
pub mod source;
pub mod template;
pub mod trust;
pub mod yaml;
pub mod zero_slice;
pub mod zipsec;

/// C ABI 版本（CLI.md §5）。
pub const ABI_VERSION: &str = "nf-app-core/1";

/// crate 版本。
pub const CORE_VERSION: &str = env!("CARGO_PKG_VERSION");
