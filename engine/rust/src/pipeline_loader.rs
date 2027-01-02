//! 管线加载器 —— 与真源 `desktop/src/core/pipeline_loader.py` 的读面对账。
//!
//! 真源 `parse_pipeline_md` 有**两条路**：PyYAML 在场时走 `core.conformance_scan.load_yaml_cached`
//! （真 PyYAML），否则回落内置的固定缩进子集解析器（`_build_tree` / `_tree_to_dict` /
//! `_parse_scalar`）。**本机 PyYAML 在场**（实测 `csc.yaml is None → False`），故活路径是前者——
//! 本线用 [`crate::miniyaml`]（为 NF 语料写的 PyYAML 等价子集）复刻，**不移植那套兜底解析器**
//! （它只在无 PyYAML 的环境生效，移植了也没人能核）。
//!
//! ⚠️ **已知偏差（fail-closed）**：真源在围栏体 YAML **不可解析**时，PyYAML 抛 `YAMLError`
//! ⇒ 整条契约记 **ERROR**，消息里带 PyYAML 自己的英文诊断；本线 `miniyaml::parse` 失败即
//! 当作"解析不出管线"⇒ 走 `graph` 的 `ValueError` 分支（记「管线解析失败：…」）。
//! 两边**都是红的**，但消息文本不同——无法逐字复刻（那要复刻 PyYAML 的报错文本）。
//!
//! **移植面按消费者界定**：sweep 判决消费 id、structure_type 与层的 id、
//! default_modules、allowed_modules；不构造完整 GraphSpec。

use crate::miniyaml;
use crate::pyjson::Json;
use crate::pyval::{get, py_str};
use std::path::Path;

/// 真源 `YAML_FENCE_RE`（`re.S`）。
fn yaml_fence_re() -> &'static regex::Regex {
    static RE: std::sync::OnceLock<regex::Regex> = std::sync::OnceLock::new();
    RE.get_or_init(|| regex::Regex::new(r"(?s)```ya?ml\s*\n(.*?)\n```").expect("围栏正则固定合法"))
}

/// 真源 `PipelineLayer` 里**本链真正读到**的字段。
///
/// sweep 没有 overrides 参数，故只读默认挂载及允许集。
pub struct PipelineLayer {
    pub id: String,
    pub default_modules: Vec<String>,
    pub allowed_modules: Vec<String>,
}

/// structure_type 用于判断声明层序是否严格。
pub struct Pipeline {
    pub id: String,
    pub structure_type: String,
    pub layers: Vec<PipelineLayer>,
}

/// 真源 `_norm_module_ref`（`ref.strip()`；真源假定 str）。
fn norm_module_ref(j: &Json) -> String {
    crate::pyval::plain_str(j).trim().to_string()
}

/// 真源 `parse_pipeline_md`。失败返回 `None`。
pub fn parse_pipeline_md(text: &str) -> Option<Pipeline> {
    let body = yaml_fence_re().captures(text)?.get(1)?.as_str().to_string();
    // 真源活路径 = `_csc.load_yaml_cached(body) or {}`（真 PyYAML）；本线用 miniyaml。
    let data = match miniyaml::parse(&body) {
        Ok(d) => d,
        // `miniyaml` 解不动 ⇒ 当作"解析不出管线"（真源此处抛 YAMLError，见模块头）
        Err(_) => return None,
    };
    if !matches!(data, Json::Object(_)) {
        return None;
    }
    let pnode = match get(&data, "Pipeline") {
        Some(v) => v.clone(),
        None => data.clone(),
    };
    if !matches!(pnode, Json::Object(_)) {
        return None;
    }

    let raw_id = match get(&pnode, "id") {
        Some(v) => py_str(Some(v)),
        None => String::new(),
    };
    let pid = {
        let s = raw_id.trim().to_string();
        if s.is_empty() {
            "P00".to_string()
        } else {
            s
        }
    };
    let mut layers: Vec<PipelineLayer> = Vec::new();
    if let Some(Json::Array(lys)) = get(&pnode, "layers") {
        for ly in lys {
            if let Some(layer) = parse_pipeline_layer(&ly) {
                layers.push(layer);
            }
        }
    }
    let structure_type = get(&pnode, "structure")
        .and_then(|s| get(s, "type"))
        .map(|v| py_str(Some(v)))
        .unwrap_or_else(|| "linear".to_string());
    Some(Pipeline { id: pid, structure_type, layers })
}

/// 单层声明：id + default_modules（非对象 → None）。
fn parse_pipeline_layer(ly: &Json) -> Option<PipelineLayer> {
    if !matches!(ly, Json::Object(_)) {
        return None;
    }
    let lv = |k: &str| match get(ly, k) {
        Some(v) => py_str(Some(v)).trim().to_string(),
        None => String::new(),
    };
    let mods = |k: &str| -> Vec<String> {
        match get(ly, k) {
            Some(Json::Array(a)) if !a.is_empty() => a.iter().map(norm_module_ref).collect(),
            _ => Vec::new(),
        }
    };
    Some(PipelineLayer {
        id: lv("id"),
        default_modules: mods("default_modules"),
        allowed_modules: mods("allowed_modules"),
    })
}

/// 真源 `load_pipeline_file`。
pub fn load_pipeline_file(path: &Path) -> Option<Pipeline> {
    if !path.exists() {
        return None;
    }
    let text = std::fs::read_to_string(path).ok()?;
    parse_pipeline_md(&text)
}
