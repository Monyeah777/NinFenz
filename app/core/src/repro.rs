//! V6-10 一键复现包（Repro Bundle）：BagIt 1.0 形状 + RO-Crate metadata + 确定性打包 + verify/import/rebuild。
//!
//! op：`repro-export` / `repro-verify` / `repro-import` / `repro-rebuild`；
//! 契约见 `app/docs/CONTRACT.md` §5.22，schema 见 `app/schema/nf-repro-*.schema.json`。

mod common;
mod export;
mod import;
mod rebuild;
mod verify;

pub use export::repro_export_op;
pub use import::repro_import_op;
pub use rebuild::repro_rebuild_op;
pub use verify::repro_verify_op;
