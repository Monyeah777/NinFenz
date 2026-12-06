//! C1/C2 召回与排序 v0：`module-recall`。
//!
//! 契约（`app/docs/CONTRACT.md` §5.14）：
//! - 输入：需求文本 + 管线 id + 资产键（可选模块来源：内联 `modules[]` 或 `pack_root` 的 `modules/*.json`）；
//! - 硬过滤：`accepts.pipelines`（含 `*`）与 `accepts.assets`（含 `*`），不合即进 `rejected[]` 并给理由；
//! - 排序：四项可解释信号的线性加权（上下文词命中 / 同管线频次 / 成功率 / 近期），权重来自
//!   `protocol/ranker_weights.json`（编译期内嵌，和必须为 1000），版本与摘要进结果；
//! - 确定性：不读网络、不读时钟、不引入 ML；同输入两次调用逐字节一致；并列按 id 升序。
//!
//! 诚实边界：频次/成功率/近期都来自调用方给的 `history[]`。没有历史就**报缺信号**，
//! 不用 0 冒充「跑过但没成功」——0 和「没有数据」在排序里必须能区分开。

use super::*;
use crate::canonical::digest_value;
use serde_json::{json, Value};
use std::collections::{BTreeMap, BTreeSet};
use std::sync::OnceLock;

const RANKER_JSON: &str = include_str!("../../../../protocol/ranker_weights.json");
const RECALL_SCHEMA: &str = "nf-module-recall/1";
const DEFAULT_LIMIT: usize = 20;
const MAX_LIMIT: usize = 20;

#[derive(Clone, Debug)]
struct Ranker {
    version: String,
    context: u64,
    freq: u64,
    success: u64,
    recency: u64,
    digest: String,
}

fn ranker() -> Result<&'static Ranker, CoreError> {
    static R: OnceLock<Result<Ranker, CoreError>> = OnceLock::new();
    R.get_or_init(|| {
        let v: Value = crate::canonical::parse_json_bytes(RANKER_JSON.as_bytes())
            .map_err(|e| CoreError::new("NF-E-002").with_message(format!("ranker_weights.json 不是合法 JSON：{}", e.message)).with_exit(3))?;
        let version = v.get("version").and_then(|x| x.as_str()).unwrap_or("").to_string();
        if version.is_empty() {
            return Err(CoreError::new("NF-E-002")
                .with_message("ranker_weights.json 缺 version（改权重必须升版本，否则旧计划不可复算）")
                .with_exit(3));
        }
        let w = v.get("weights").cloned().unwrap_or(json!({}));
        let get = |k: &str| -> u64 {
            w.get(k).and_then(|x| x.as_u64()).unwrap_or(0)
        };
        let (c, f, s, r) = (get("context"), get("freq"), get("success"), get("recency"));
        if c + f + s + r != 1000 {
            return Err(CoreError::new("NF-E-002")
                .with_message(format!(
                    "ranker_weights.json 权重和必须为 1000（context/freq/success/recency = {c}/{f}/{s}/{r}）"
                ))
                .with_exit(3));
        }
        Ok(Ranker {
            version,
            context: c,
            freq: f,
            success: s,
            recency: r,
            digest: digest_value(&v)?,
        })
    })
    .as_ref()
    .map_err(|e| e.clone())
}

fn is_cjk(c: char) -> bool {
    ('\u{4e00}'..='\u{9fff}').contains(&c)
}

/// 词元：ASCII 词（长度 ≥2，小写）+ 汉字二元组（单字成词），带首次出现位置。
///
/// 位置是为了把理由说人话：重叠二元组（`产品简报` → 产品/品简/简报）里 `品简` 是跨词碎片，
/// 直接展示会像乱码；展示时按位置贪心取不重叠的词，打分仍用全部命中（召回更重要）。
fn tokens(text: &str) -> Vec<(String, usize)> {
    let chars: Vec<char> = text.to_lowercase().chars().collect();
    let mut out: Vec<(String, usize)> = Vec::new();
    let mut seen: BTreeSet<String> = BTreeSet::new();
    let mut push = |tok: String, pos: usize, out: &mut Vec<(String, usize)>| {
        if seen.insert(tok.clone()) {
            out.push((tok, pos));
        }
    };
    let mut i = 0;
    while i < chars.len() {
        let c = chars[i];
        if is_cjk(c) {
            let mut j = i;
            while j < chars.len() && is_cjk(chars[j]) {
                j += 1;
            }
            let run = &chars[i..j];
            if run.len() == 1 {
                push(run[0].to_string(), i, &mut out);
            } else {
                for k in 0..run.len() - 1 {
                    push(run[k..k + 2].iter().collect(), i + k, &mut out);
                }
            }
            i = j;
        } else if c.is_ascii_alphanumeric() {
            let mut j = i;
            while j < chars.len() && chars[j].is_ascii_alphanumeric() {
                j += 1;
            }
            let word: String = chars[i..j].iter().collect();
            if word.chars().count() >= 2 {
                push(word, i, &mut out);
            }
            i = j;
        } else {
            i += 1;
        }
    }
    out
}

fn module_haystack(module: &Value) -> String {
    let mut parts: Vec<String> = Vec::new();
    if let Some(t) = module.get("title").and_then(|v| v.as_str()) {
        parts.push(t.to_string());
    }
    if let Some(t) = module.get("kind").and_then(|v| v.as_str()) {
        parts.push(t.to_string());
    }
    if let Some(blocks) = module
        .get("emits")
        .and_then(|e| e.get("blocks"))
        .and_then(|b| b.as_array())
    {
        for b in blocks {
            if let Some(s) = b.as_str() {
                parts.push(s.to_string());
            }
        }
    }
    if let Some(cs) = module.get("constraints").and_then(|c| c.as_array()) {
        for c in cs {
            if let Some(s) = c.as_str() {
                parts.push(s.to_string());
            }
        }
    }
    parts.join(" ")
}

fn accepts_pipeline(module: &Value, pipeline: &str) -> bool {
    module
        .get("accepts")
        .and_then(|a| a.get("pipelines"))
        .and_then(|p| p.as_array())
        .map(|p| {
            p.iter().any(|v| match v.as_str() {
                Some("*") => true,
                Some(s) => s == pipeline,
                None => false,
            })
        })
        .unwrap_or(false)
}

fn accepts_assets(module: &Value, assets: &[String]) -> bool {
    let declared: Vec<String> = module
        .get("accepts")
        .and_then(|a| a.get("assets"))
        .and_then(|p| p.as_array())
        .map(|p| {
            p.iter()
                .filter_map(|v| v.as_str().map(|s| s.to_string()))
                .collect()
        })
        .unwrap_or_default();
    if declared.iter().any(|d| d == "*") {
        return true;
    }
    assets.iter().all(|a| declared.iter().any(|d| d == a))
}

#[derive(Clone, Debug, Default)]
struct Hist {
    uses: u64,
    wins: u64,
    recent_rank: Option<u64>,
}

fn load_history(req: &Value) -> Result<BTreeMap<String, Hist>, CoreError> {
    let mut out: BTreeMap<String, Hist> = BTreeMap::new();
    let Some(raw) = req.get("history") else {
        return Ok(out);
    };
    if raw.is_null() {
        return Ok(out);
    }
    let arr = raw.as_array().ok_or_else(|| usage("history 必须是数组"))?;
    for (i, row) in arr.iter().enumerate() {
        let get_u = |k: &str| -> Result<u64, CoreError> {
            match row.get(k) {
                None | Some(Value::Null) => Ok(0),
                Some(v) => v
                    .as_u64()
                    .ok_or_else(|| usage(format!("history[{i}].{k} 必须是非负整数"))),
            }
        };
        let id = row
            .get("module")
            .and_then(|v| v.as_str())
            .ok_or_else(|| usage(format!("history[{i}] 缺 module")))?;
        let uses = get_u("uses")?;
        let wins = get_u("wins")?;
        if wins > uses {
            return Err(usage(format!(
                "history[{i}] 的 wins({wins}) 不能大于 uses({uses})"
            )));
        }
        let recent_rank = match row.get("recent_rank") {
            None | Some(Value::Null) => None,
            Some(v) => Some(
                v.as_u64()
                    .ok_or_else(|| usage(format!("history[{i}].recent_rank 必须是非负整数")))?,
            ),
        };
        out.insert(
            id.to_string(),
            Hist {
                uses,
                wins,
                recent_rank,
            },
        );
    }
    Ok(out)
}

fn load_modules(req: &Value) -> Result<Vec<Value>, CoreError> {
    if let Some(raw) = req.get("modules") {
        if !raw.is_null() {
            let arr = raw.as_array().ok_or_else(|| usage("modules 必须是数组"))?;
            return Ok(arr.clone());
        }
    }
    let Some(root) = opt_str(req, "pack_root")? else {
        return Err(usage("module-recall 需要 modules[] 或 pack_root"));
    };
    let dir = Path::new(root).join("modules");
    let entries = fs_read_dir_sorted(&dir)?;
    if entries.is_empty() {
        return Err(usage(format!(
            "pack_root 下没有 modules/*.json：{}",
            dir.display()
        )));
    }
    let mut out = Vec::new();
    for p in entries {
        let bytes = std::fs::read(&p).map_err(|e| {
            CoreError::new("NF-E-004")
                .with_message(format!("模块读不到：{}（{e}）", p.display()))
                .with_exit(2)
        })?;
        let v: Value = crate::canonical::parse_json_bytes(&bytes).map_err(|e| {
            CoreError::new("NF-E-002")
                .with_message(format!(
                    "模块不是合法 JSON：{}（{}）",
                    p.display(),
                    e.message
                ))
                .with_exit(3)
        })?;
        out.push(v);
    }
    Ok(out)
}

fn fs_read_dir_sorted(dir: &Path) -> Result<Vec<PathBuf>, CoreError> {
    let mut out = Vec::new();
    let rd = match std::fs::read_dir(dir) {
        Ok(rd) => rd,
        Err(_) => return Ok(out),
    };
    for e in rd.flatten() {
        let p = e.path();
        if p.extension().and_then(|x| x.to_str()) == Some("json") {
            out.push(p);
        }
    }
    out.sort();
    Ok(out)
}

/// 展示词：按在需求里出现的位置贪心取不重叠的至多 3 个。
fn display_terms(matched: &[(String, usize)], need: &str) -> Vec<String> {
    let len = need.chars().count();
    let mut covered = vec![false; len];
    let mut out: Vec<String> = Vec::new();
    let mut sorted = matched.to_vec();
    sorted.sort_by(|a, b| a.1.cmp(&b.1).then_with(|| a.0.cmp(&b.0)));
    for (tok, pos) in sorted {
        let n = tok.chars().count();
        if pos + n > len || covered[pos..pos + n].iter().any(|c| *c) {
            continue;
        }
        for c in covered.iter_mut().skip(pos).take(n) {
            *c = true;
        }
        out.push(tok);
        if out.len() == 3 {
            break;
        }
    }
    out
}

fn reason_line(hits: usize, terms: &[String], hist: Option<&Hist>) -> String {
    let mut parts: Vec<String> = Vec::new();
    if hits > 0 {
        let shown: Vec<&str> = terms.iter().take(3).map(|s| s.as_str()).collect();
        parts.push(format!("命中 {hits} 个词（{}）", shown.join("、")))
    } else {
        parts.push("需求里没有命中它的词".to_string());
    }
    if let Some(h) = hist {
        if h.uses > 0 {
            parts.push(format!("同管线用过 {} 次、成功 {} 次", h.uses, h.wins));
        }
        if let Some(r) = h.recent_rank {
            parts.push(format!("最近排序第 {r}"));
        }
    }
    parts.join("；")
}

pub fn module_recall(req: &Value) -> OpOutcome {
    let need = req_str(req, "need")?;
    if need.trim().is_empty() {
        return Err(usage("need 不能为空"));
    }
    let pipeline = req_str(req, "pipeline")?;
    let assets: Vec<String> = match req.get("assets") {
        None | Some(Value::Null) => Vec::new(),
        Some(Value::Array(a)) => a
            .iter()
            .map(|v| {
                v.as_str()
                    .map(|s| s.to_string())
                    .ok_or_else(|| usage("assets 必须是字符串数组"))
            })
            .collect::<Result<Vec<_>, _>>()?,
        Some(_) => return Err(usage("assets 必须是字符串数组")),
    };
    let limit = match req.get("limit") {
        None | Some(Value::Null) => DEFAULT_LIMIT,
        Some(v) => {
            let n = v.as_u64().ok_or_else(|| usage("limit 必须是整数"))? as usize;
            if n == 0 || n > MAX_LIMIT {
                return Err(usage(format!("limit 必须在 1–{MAX_LIMIT}")));
            }
            n
        }
    };
    let ranker = ranker()?;
    let history = load_history(req)?;
    let modules = load_modules(req)?;

    let need_tokens = tokens(need);
    let mut eligible: Vec<Value> = Vec::new();
    let mut rejected: Vec<Value> = Vec::new();

    for m in &modules {
        let issues = crate::schema::validate("nf-module", m);
        if !issues.is_empty() {
            return Err(CoreError::new("NF-E-002")
                .with_message(format!(
                    "候选模块未通过 nf-module/1 自检: {}",
                    crate::schema::first_issue_text(&issues)
                ))
                .with_exit(3));
        }
        let id = m
            .get("id")
            .and_then(|v| v.as_str())
            .unwrap_or("")
            .to_string();
        if !accepts_pipeline(m, pipeline) {
            rejected.push(json!({"id": id, "reason": format!("accepts.pipelines 不含 {pipeline}（也未声明 *）")}));
            continue;
        }
        if !accepts_assets(m, &assets) {
            let declared: Vec<&str> = m
                .get("accepts")
                .and_then(|x| x.get("assets"))
                .and_then(|x| x.as_array())
                .map(|arr| arr.iter().filter_map(|v| v.as_str()).collect())
                .unwrap_or_default();
            let missing: Vec<&str> = assets
                .iter()
                .filter(|a| !declared.contains(&a.as_str()))
                .map(|s| s.as_str())
                .collect();
            rejected.push(json!({
                "id": id,
                "reason": format!(
                    "不接受资产 {}（模块声明 {}）",
                    missing.join(","),
                    declared.join(",")
                )
            }));
            continue;
        }
        let hay = module_haystack(m);
        let hay_tokens: BTreeSet<String> = tokens(&hay).into_iter().map(|(t, _)| t).collect();
        let matched: Vec<(String, usize)> = need_tokens
            .iter()
            .filter(|(t, _)| hay_tokens.contains(t))
            .cloned()
            .collect();
        let hits = matched.len();
        // 展示用：按位置贪心取互不重叠的词（去掉 `品简` 这类跨词碎片）。
        let hit_terms = display_terms(&matched, need);
        let ctx = ((hits as u64) * 250).min(1000);
        let hist = history.get(&id);
        let freq = hist.map(|h| (h.uses * 100).min(1000)).unwrap_or(0);
        let succ = match hist {
            Some(h) if h.uses > 0 => (h.wins * 1000) / h.uses,
            _ => 0,
        };
        let rec = hist
            .and_then(|h| h.recent_rank)
            .map(|r| 1000u64.saturating_sub(r * 100))
            .unwrap_or(0);
        let score = (ranker.context * ctx
            + ranker.freq * freq
            + ranker.success * succ
            + ranker.recency * rec)
            / 1000;
        let mut used: Vec<&str> = vec!["context"];
        if hist.is_some() {
            used.extend(["freq", "success", "recency"]);
        }
        eligible.push(json!({
            "id": id,
            "version": m.get("version").cloned().unwrap_or(Value::Null),
            "title": m.get("title").cloned().unwrap_or(Value::Null),
            "kind": m.get("kind").cloned().unwrap_or(Value::Null),
            "score": score,
            "signals": used,
            "context": ctx,
            "freq": freq,
            "success": succ,
            "recency": rec,
            "hits": hits,
            "hit_terms": hit_terms.clone(),
            "reason": reason_line(hits, &hit_terms, hist),
        }));
    }

    let considered = modules.len();
    let eligible_n = eligible.len();
    eligible.sort_by(|a, b| {
        let sa = a.get("score").and_then(|v| v.as_u64()).unwrap_or(0);
        let sb = b.get("score").and_then(|v| v.as_u64()).unwrap_or(0);
        sb.cmp(&sa).then_with(|| {
            let ia = a.get("id").and_then(|v| v.as_str()).unwrap_or("");
            let ib = b.get("id").and_then(|v| v.as_str()).unwrap_or("");
            ia.cmp(ib)
        })
    });
    let candidates: Vec<Value> = eligible.into_iter().take(limit).collect();

    let mut signals_available: Vec<&str> = vec!["context"];
    let mut signals_missing: Vec<&str> = Vec::new();
    if history.is_empty() {
        signals_missing.extend(["freq", "success", "recency"]);
    } else {
        signals_available.extend(["freq", "success", "recency"]);
    }

    Ok((
        0,
        json!({
            "schema": RECALL_SCHEMA,
            "need_digest": digest_value(&Value::String(need.to_string()))?,
            "pipeline": pipeline,
            "assets": assets,
            "ranker": {
                "version": ranker.version,
                "digest": ranker.digest,
                "weights": {
                    "context": ranker.context,
                    "freq": ranker.freq,
                    "success": ranker.success,
                    "recency": ranker.recency,
                },
            },
            "limit": limit,
            "considered": considered,
            "eligible": eligible_n,
            "signals_available": signals_available,
            "signals_missing": signals_missing,
            "candidates": candidates,
            "rejected": rejected,
        }),
    ))
}
