//! 管线图：graph-validate（L0+L1）/ graph-compile（→ nf-assembly-plan/1）。

use crate::canonical::digest_with_excludes;
use crate::error::{CoreError, OpOutcome};
use crate::ops::{float_issue, ref_id, req_value};
use crate::report::Report;
use serde_json::{json, Value};
use std::collections::{BTreeMap, BTreeSet, VecDeque};
use std::sync::OnceLock;

mod validate;
mod compile;

pub use validate::*;
pub use compile::*;


/// 工具清单（`app/nf-tools.json`，W1 生成物）：v2 的 operation 白名单与副作用单一真源。
///
/// 为什么嵌进核心而不是运行时读盘：核心要能在 Android/WASM 无文件系统面跑；清单是
/// 生成物（`scripts/nf_tools.py --check` 保证与 dispatch 同源），编译期嵌入即「同源」。
fn tools_doc() -> Option<&'static Value> {
    static DOC: OnceLock<Option<Value>> = OnceLock::new();
    DOC.get_or_init(|| serde_json::from_str(include_str!("../../../nf-tools.json")).ok())
        .as_ref()
}

pub(crate) fn op_info(op: &str) -> Option<&'static Value> {
    tools_doc()?
        .get("ops")?
        .as_array()?
        .iter()
        .find(|o| o.get("name").and_then(|v| v.as_str()) == Some(op))
}

/// op 的副作用等级（`none` / `fs_write`）；未登记返回 None（调用方按 fail-closed 处理）。
pub(crate) fn op_side_effect(op: &str) -> Option<&'static str> {
    op_info(op)?.get("side_effect")?.as_str()
}
