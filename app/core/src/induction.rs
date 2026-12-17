//! V6-12 样例→做法反推向导：nf-recipe-induction/1 归一 AST / 候选生成 / 可改可弃 / shape_check / 入库。
//!
//! 纪律：样张先归一为 Pandoc-like 块 AST，再按「跨样例证据」提 structure/slot/constraint/term 候选；
//! 候选只是 proposed，只有用户 accept/edit 的才进 final；样例文字只进 examples/evidence；
//! shape_digest 只覆盖结构（抹掉文字），空/占位输入渲染模板后重算同形才可 apply；
//! 与 V6-11 回槽不同：样例没有 order→run→artifact lineage，不承诺回放原 artifact digest。

use crate::canonical::{canonical_bytes, digest_value, sha256_hex};
use crate::error::{CoreError, OpOutcome};
use crate::schema::validate;
use serde_json::{json, Map, Value};
use std::collections::{BTreeMap, BTreeSet};
use std::fs;
use std::path::{Path, PathBuf};

const INDUCTION_SCHEMA: &str = "nf-recipe-induction";
const CHECK_SCHEMA: &str = "nf-recipe-induction-check";
const SHAPE_RULE: &str = "nf-shape/1";

fn s<'a>(v: &'a Value, k: &str) -> &'a str {
    v.get(k).and_then(Value::as_str).unwrap_or("")
}

fn u(v: &Value, k: &str) -> u64 {
    v.get(k).and_then(Value::as_u64).unwrap_or(0)
}

fn arr<'a>(v: &'a Value, k: &str) -> &'a [Value] {
    v.get(k).and_then(Value::as_array).map(|a| a.as_slice()).unwrap_or(&[])
}

fn fix_of(code: &str) -> String {
    crate::error::registry().get(code).map(|m| m.fix.clone()).unwrap_or_default()
}

fn issue(code: &str, path: &str, message: impl Into<String>, fix: impl Into<String>) -> Value {
    json!({"code": code, "path": path, "message": message.into(), "fix": fix.into()})
}

fn err(code: &str, msg: impl Into<String>, path: &str) -> CoreError {
    CoreError::new(code).with_message(msg).at(path)
}

fn is_hex64(x: &str) -> bool {
    x.len() == 64 && x.bytes().all(|b| b.is_ascii_hexdigit() && !b.is_ascii_uppercase())
}

fn is_slot_id(x: &str) -> bool {
    if let Some(rest) = x.strip_prefix("SLT-") {
        (2..=5).contains(&rest.len()) && rest.bytes().all(|b| b.is_ascii_digit())
    } else {
        false
    }
}

fn compute_induction_digest(doc: &Value) -> Result<String, CoreError> {
    let mut m = doc.as_object().cloned().unwrap_or_default();
    m.remove("induction_digest");
    m.remove("state");
    digest_value(&Value::Object(m))
}

fn need<'a>(req: &'a Value, key: &str) -> Result<&'a Value, CoreError> {
    req.get(key).ok_or_else(|| err("NF-IND-001", format!("请求缺字段 {key}"), &format!("$.{key}")))
}

// ============================================================ AST 归一（Pandoc-like 块 AST）

fn push_sdir_children(v: &Value, out: &mut Vec<Value>) {
    if let Some(cs) = v.get("children").and_then(Value::as_array) {
        for c in cs {
            normalize_sdir(c, out);
        }
    }
}

fn normalize_sdir(v: &Value, out: &mut Vec<Value>) {
    let ty = s(v, "type");
    match ty {
        "document" => push_sdir_children(v, out),
        "heading" => {
            let level = v
                .pointer("/attrs/level")
                .and_then(Value::as_u64)
                .unwrap_or(2)
                .clamp(1, 6);
            out.push(json!({"t": "Header", "level": level, "text": s(v, "text")}));
            // sdir 的标题节点带 children（下属小节与正文块）：归一后必须继续展开，不能丢
            push_sdir_children(v, out);
        }
        "paragraph" => {
            out.push(json!({"t": "Para", "text": s(v, "text")}));
            push_sdir_children(v, out);
        }
        "list" => {
            let ordered = v
                .pointer("/attrs/ordered")
                .and_then(Value::as_bool)
                .unwrap_or(false);
            let mut items: Vec<Value> = Vec::new();
            let mut extra: Vec<Value> = Vec::new();
            if let Some(cs) = v.get("children").and_then(Value::as_array) {
                for c in cs {
                    if s(c, "type") == "list_item" {
                        let mut nested: Vec<Value> = Vec::new();
                        if let Some(gcs) = c.get("children").and_then(Value::as_array) {
                            for gc in gcs {
                                if s(gc, "type") == "list_item" {
                                    continue;
                                }
                                normalize_sdir(gc, &mut nested);
                            }
                        }
                        let mut item = Map::new();
                        item.insert("text".into(), json!(s(c, "text")));
                        if !nested.is_empty() {
                            item.insert("blocks".into(), Value::Array(nested));
                        }
                        items.push(Value::Object(item));
                    } else {
                        normalize_sdir(c, &mut extra);
                    }
                }
            }
            let t = if ordered { "OrderedList" } else { "BulletList" };
            out.push(json!({"t": t, "items": items}));
            out.extend(extra);
        }
        "table" => {
            let mut rows: Vec<Value> = Vec::new();
            if let Some(trs) = v.get("children").and_then(Value::as_array) {
                for tr in trs {
                    if s(tr, "type") != "table_row" {
                        continue;
                    }
                    let mut row: Vec<Value> = Vec::new();
                    if let Some(tcs) = tr.get("children").and_then(Value::as_array) {
                        for tc in tcs {
                            if s(tc, "type") == "table_cell" {
                                row.push(json!(s(tc, "text")));
                            }
                        }
                    }
                    rows.push(Value::Array(row));
                }
            }
            out.push(json!({"t": "Table", "rows": rows}));
        }
        "code" => out.push(json!({
            "t": "CodeBlock",
            "lang": v.pointer("/attrs/lang").and_then(Value::as_str).unwrap_or(""),
            "text": s(v, "text")
        })),
        "quote" => out.push(json!({"t": "BlockQuote", "text": s(v, "text")})),
        "figure" => out.push(json!({
            "t": "Image",
            "alt": s(v, "text"),
            "src": v.pointer("/attrs/src").and_then(Value::as_str).unwrap_or("")
        })),
        "footnote" => out.push(json!({"t": "Note", "text": s(v, "text")})),
        "" => {}
        other => {
            out.push(json!({"t": "Div", "class": other, "text": s(v, "text")}));
            push_sdir_children(v, out);
        }
    }
}

fn ast_from_sdir(sdir: &Value) -> Vec<Value> {
    let mut out: Vec<Value> = Vec::new();
    if let Some(bs) = sdir.get("blocks").and_then(Value::as_array) {
        for b in bs {
            normalize_sdir(b, &mut out);
        }
    }
    out
}

fn block_t(v: &Value) -> &str {
    s(v, "t")
}

/// 结构签名：抹掉文字（Header.text / Para.text / 列表项文字 / 表格单元格 / 代码正文），
/// 保留节点类型、标题 level、列表类型与项数/嵌套块、表格行列数；same_shape 只由它决定。
fn shape_block(n: &Value) -> Value {
    match block_t(n) {
        "Header" => json!({"t": "Header", "level": u(n, "level")}),
        "Para" => json!({"t": "Para"}),
        "BulletList" | "OrderedList" => {
            let items: Vec<Value> = n
                .get("items")
                .and_then(Value::as_array)
                .map(|a| {
                    a.iter()
                        .map(|it| {
                            let blocks: Vec<Value> = it
                                .get("blocks")
                                .and_then(Value::as_array)
                                .map(|bs| bs.iter().map(shape_block).collect())
                                .unwrap_or_default();
                            json!({"blocks": blocks})
                        })
                        .collect()
                })
                .unwrap_or_default();
            json!({"t": block_t(n), "items": items})
        }
        "Table" => {
            let rows = n.get("rows").and_then(Value::as_array).cloned().unwrap_or_default();
            let cols: Vec<u64> = rows
                .iter()
                .map(|r| r.as_array().map(|a| a.len() as u64).unwrap_or(0))
                .collect();
            json!({"t": "Table", "rows": rows.len() as u64, "cols": cols})
        }
        "CodeBlock" => json!({"t": "CodeBlock"}),
        "BlockQuote" => json!({"t": "BlockQuote"}),
        "Image" => json!({"t": "Image"}),
        "Note" => json!({"t": "Note"}),
        "Div" => json!({"t": "Div", "class": s(n, "class")}),
        other => json!({"t": other}),
    }
}

fn shape_of_ast(ast: &[Value]) -> Result<String, CoreError> {
    let shapes: Vec<Value> = ast.iter().map(shape_block).collect();
    digest_value(&json!({"schema": SHAPE_RULE, "blocks": shapes}))
}

fn ast_of_sample(sm: &Value) -> Vec<Value> {
    arr(sm, "ast").to_vec()
}

fn consensus_heading_text(asts: &[Vec<Value>], at: usize) -> String {
    let mut counts: BTreeMap<String, usize> = BTreeMap::new();
    for a in asts {
        if let Some(b) = a.get(at) {
            *counts.entry(s(b, "text").to_string()).or_insert(0) += 1;
        }
    }
    let first = asts
        .first()
        .and_then(|a| a.get(at))
        .map(|b| s(b, "text").to_string())
        .unwrap_or_default();
    let maxc = counts.values().copied().max().unwrap_or(0);
    let mut best = first.clone();
    let mut bestc = counts.get(&first).copied().unwrap_or(0);
    for (k, c) in &counts {
        if *c > bestc || (*c == maxc && bestc < maxc) {
            best = k.clone();
            bestc = *c;
        }
    }
    best
}

fn fence_for(text: &str) -> String {
    let mut run = 0usize;
    let mut maxrun = 0usize;
    for ch in text.chars() {
        if ch == '\u{60}' {
            run += 1;
            maxrun = maxrun.max(run);
        } else {
            run = 0;
        }
    }
    "\u{60}".repeat(maxrun.max(2) + 1)
}

/// 把 AST 块（来自某份样例）还原为可渲染进模板的 Markdown 片段（只用于 examples/evidence，不是事实）。
fn example_text(block: &Value) -> String {
    match block_t(block) {
        "Header" => s(block, "text").to_string(),
        "Para" | "BlockQuote" | "Note" | "Div" => s(block, "text").to_string(),
        "BulletList" | "OrderedList" => {
            let ordered = block_t(block) == "OrderedList";
            let items = block.get("items").and_then(Value::as_array).cloned().unwrap_or_default();
            let mut lines: Vec<String> = Vec::new();
            for (i, it) in items.iter().enumerate() {
                let t = s(it, "text").replace('\n', " ");
                if ordered {
                    lines.push(format!("{}. {}", i + 1, t));
                } else {
                    lines.push(format!("- {}", t));
                }
            }
            lines.join("\n")
        }
        "Table" => {
            let rows = block.get("rows").and_then(Value::as_array).cloned().unwrap_or_default();
            let cell = |c: &Value| c.as_str().unwrap_or("").replace('|', "\\|");
            if rows.is_empty() {
                return String::new();
            }
            let cols = rows.iter().map(|r| r.as_array().map(|a| a.len()).unwrap_or(0)).max().unwrap_or(0);
            let mut lines: Vec<String> = Vec::new();
            for (ri, r) in rows.iter().enumerate() {
                let cells = r.as_array().cloned().unwrap_or_default();
                let mut row: Vec<String> = Vec::new();
                for ci in 0..cols {
                    row.push(cells.get(ci).map(cell).unwrap_or_default());
                }
                lines.push(format!("| {} |", row.join(" | ")));
                if ri == 0 {
                    let sep: Vec<String> = (0..cols).map(|_| "---".to_string()).collect();
                    lines.push(format!("| {} |", sep.join(" | ")));
                }
            }
            lines.join("\n")
        }
        "CodeBlock" => {
            let fence = fence_for(s(block, "text"));
            format!("{}{}\n{}\n{}", fence, s(block, "lang"), s(block, "text"), fence)
        }
        "Image" => format!("![{}]({})", s(block, "alt"), s(block, "src")),
        _ => s(block, "text").to_string(),
    }
}

fn markdown_ast_loose(name: &str, text: &str) -> Option<Vec<Value>> {
    let req = json!({
        "markdown": text,
        "created_at": "1970-01-01T00:00:00Z",
        "source": {"name": name, "mime": "text/markdown"}
    });
    match crate::sdir::import_markdown(&req) {
        Ok((0, sdir)) => {
            let ast = ast_from_sdir(&sdir);
            if ast.is_empty() { None } else { Some(ast) }
        }
        _ => None,
    }
}

fn markdown_to_ast(name: &str, text: &str) -> Result<Vec<Value>, CoreError> {
    let req = json!({
        "markdown": text,
        "created_at": "1970-01-01T00:00:00Z",
        "source": {"name": name, "mime": "text/markdown"}
    });
    match crate::sdir::import_markdown(&req) {
        Ok((0, sdir)) => {
            let ast = ast_from_sdir(&sdir);
            if ast.is_empty() {
                Err(err("NF-IND-002", format!("样例 {name} 归一后没有任何块（空文档）"), "$.samples"))
            } else {
                Ok(ast)
            }
        }
        Ok((_, report)) => {
            let msg = report
                .pointer("/issues/0/message")
                .and_then(Value::as_str)
                .unwrap_or("sdir 校验失败")
                .to_string();
            Err(err("NF-IND-003", format!("Markdown 归一失败：{msg}"), "$.samples"))
        }
        Err(e) => Err(err("NF-IND-003", format!("Markdown 归一失败：{}", e.message), "$.samples")),
    }
}

// ============================================================ 术语候选（发生次数 + 样本证据；不是定义）

#[derive(Default)]
struct TermAgg {
    label: String,
    variants: Vec<String>,
    count: u64,
    samples: BTreeSet<usize>,
    evidence: Vec<Value>,
}

fn collect_term_snippets(block: &Value, path: &str, out: &mut Vec<(String, String)>) {
    match block_t(block) {
        "CodeBlock" => {}
        "BulletList" | "OrderedList" => {
            if let Some(items) = block.get("items").and_then(Value::as_array) {
                for it in items {
                    let t = s(it, "text");
                    if !t.is_empty() {
                        out.push((path.to_string(), t.to_string()));
                    }
                    if let Some(bs) = it.get("blocks").and_then(Value::as_array) {
                        for b in bs {
                            collect_term_snippets(b, path, out);
                        }
                    }
                }
            }
        }
        "Table" => {
            if let Some(rows) = block.get("rows").and_then(Value::as_array) {
                for r in rows {
                    if let Some(cells) = r.as_array() {
                        for c in cells {
                            let t = c.as_str().unwrap_or("");
                            if !t.is_empty() {
                                out.push((path.to_string(), t.to_string()));
                            }
                        }
                    }
                }
            }
        }
        "Image" => out.push((path.to_string(), s(block, "alt").to_string())),
        _ => out.push((path.to_string(), s(block, "text").to_string())),
    }
}

fn is_word_char(c: char) -> bool {
    c.is_alphanumeric() || c == '_' || c == '-'
}

fn quote_excerpt(text: &str, needle: &str) -> String {
    let pos = text.find(needle).unwrap_or(0);
    let chars: Vec<char> = text.chars().collect();
    let before = text[..pos].chars().count();
    let start = before.saturating_sub(8);
    let take = 48usize;
    chars.iter().skip(start).take(take).collect()
}

fn token_occurrences(text: &str, needle: &str) -> u64 {
    if needle.is_empty() { return 0; }
    text.matches(needle).count() as u64
}

/// 从样例文本提术语候选：a) 别名对「中文标签（ASCII缩写）」；b) 全大写 ASCII 缩写（出现>=2 次）。
/// 没有出现证据就不生成；只作为候选词表，不是定义。
fn extract_terms(asts: &[Vec<Value>], n: usize) -> Vec<TermAgg> {
    let mut snippets: Vec<Vec<(String, String)>> = Vec::new();
    for ast in asts {
        let mut v: Vec<(String, String)> = Vec::new();
        for (i, b) in ast.iter().enumerate() {
            collect_term_snippets(b, &format!("blocks/{i}"), &mut v);
        }
        snippets.push(v);
    }
    let mut aliases: BTreeMap<String, Vec<String>> = BTreeMap::new();
    for sps in &snippets {
        for (_p, text) in sps {
            let chars: Vec<char> = text.chars().collect();
            let mut i = 0usize;
            while i < chars.len() {
                if chars[i] == '(' || chars[i] == '\u{ff08}' {
                    let mut j = i + 1;
                    while j < chars.len() && j <= i + 26 && chars[j] != ')' && chars[j] != '\u{ff09}' {
                        j += 1;
                    }
                    if j < chars.len() && j > i + 1 {
                        let inside: String = chars[i + 1..j].iter().collect();
                        let good = inside.len() >= 2 && inside.len() <= 24
                            && inside.chars().next().map(|c| c.is_ascii_alphabetic()).unwrap_or(false)
                            && inside.chars().all(|c| c.is_ascii_alphanumeric() || c == '_' || c == '-');
                        if good {
                            let mut k = i;
                            while k > 0 && i - k < 20 && is_word_char(chars[k - 1]) {
                                k -= 1;
                            }
                            // 标签必须被空白/标点/行首干净地界定；中文长串里截半截不是术语 → 不生成别名候选
                            let bounded = k == 0 || !is_word_char(chars[k - 1]);
                            let label: String = chars[k..i].iter().collect();
                            let lc = label.chars().count();
                            if bounded && lc >= 2 && lc <= 12 && !label.chars().all(|c| c.is_ascii()) {
                                let e = aliases.entry(label).or_default();
                                if !e.iter().any(|x| x == &inside) {
                                    e.push(inside);
                                }
                            }
                        }
                    }
                }
                i += 1;
            }
        }
    }
    let variant_set: BTreeSet<String> = aliases.values().flatten().cloned().collect();
    let mut aggs: BTreeMap<String, TermAgg> = BTreeMap::new();
    for (label, variants) in &aliases {
        let mut agg = TermAgg { label: label.clone(), variants: variants.clone(), ..Default::default() };
        for (j, sps) in snippets.iter().enumerate() {
            let mut found = false;
            for (p, text) in sps {
                let mut c = token_occurrences(text, label);
                for v in variants {
                    c += token_occurrences(text, v);
                }
                if c > 0 {
                    agg.count += c;
                    if !agg.samples.insert(j) || !found {
                        // 仅记每份样例的第一处证据（避免证据爆炸）
                    }
                    if !found {
                        let needle = if text.contains(label.as_str()) { label.as_str() } else { variants[0].as_str() };
                        agg.evidence.push(json!({"sid": format!("S{}", j + 1), "path": p, "quote": quote_excerpt(text, needle)}));
                        found = true;
                    }
                }
            }
        }
        if agg.samples.len() >= 1 && agg.count >= 1 {
            aggs.insert(label.clone(), agg);
        }
    }
    // 独立缩写词（不是任何别名变体）
    let mut acr: BTreeMap<String, TermAgg> = BTreeMap::new();
    for (j, sps) in snippets.iter().enumerate() {
        for (p, text) in sps {
            let mut tok = String::new();
            let mut flush = |tok: &mut String, acr: &mut BTreeMap<String, TermAgg>| {
                if tok.len() >= 2
                    && tok.chars().all(|c| c.is_ascii_alphanumeric() || c == '_' || c == '-')
                    && tok.chars().filter(|c| c.is_ascii_uppercase()).count() >= 2
                    && !tok.chars().any(|c| c.is_ascii_lowercase())
                    && !variant_set.contains(tok)
                {
                    let e = acr.entry(tok.clone()).or_insert_with(|| TermAgg { label: tok.clone(), ..Default::default() });
                    e.count += 1;
                    e.samples.insert(j);
                    if e.evidence.len() < 3 && !e.evidence.iter().any(|x| s(x, "sid") == format!("S{}", j + 1)) {
                        e.evidence.push(json!({"sid": format!("S{}", j + 1), "path": p, "quote": quote_excerpt(text, tok)}));
                    }
                }
                tok.clear();
            };
            for ch in text.chars() {
                if ch.is_ascii_alphanumeric() || ch == '_' || ch == '-' {
                    tok.push(ch);
                } else {
                    flush(&mut tok, &mut acr);
                }
            }
            flush(&mut tok, &mut acr);
        }
    }
    for (k, v) in acr {
        if v.count >= 2 && v.samples.len() >= 1 {
            aggs.entry(k).or_insert(v);
        }
    }
    let _ = n;
    let mut out: Vec<TermAgg> = aggs.into_values().collect();
    out.sort_by(|a, b| b.count.cmp(&a.count).then(a.label.cmp(&b.label)));
    out
}

// ============================================================ 样例归一

fn normalize_samples(samples_in: &[Value]) -> Result<Vec<Value>, CoreError> {
    let mut out: Vec<Value> = Vec::new();
    let mut seen: BTreeSet<String> = BTreeSet::new();
    for (i, raw) in samples_in.iter().enumerate() {
        let cp = format!("$.samples[{i}]");
        if !raw.is_object() {
            return Err(err("NF-IND-001", format!("samples[{i}] 必须是对象（name/format/text/source_digest）"), &cp));
        }
        let name = match raw.get("name") {
            None | Some(Value::Null) => format!("sample-{}", i + 1),
            Some(Value::String(x)) if !x.trim().is_empty() && x.chars().count() <= 300 => x.clone(),
            _ => return Err(err("NF-IND-001", format!("samples[{i}].name 必须是非空字符串（≤300 字符）"), &format!("{cp}.name"))),
        };
        let sid = format!("S{}", i + 1);
        let fmt_raw = match raw.get("format") {
            None | Some(Value::Null) => "auto".to_string(),
            Some(Value::String(x)) => x.to_ascii_lowercase(),
            _ => return Err(err("NF-IND-001", format!("samples[{i}].format 必须是字符串"), &format!("{cp}.format"))),
        };
        let text_opt = raw.get("text").and_then(Value::as_str).map(|x| x.to_string());
        let sdir_opt = raw.get("sdir").filter(|x| x.is_object()).cloned();
        if text_opt.is_none() && sdir_opt.is_none() {
            return Err(err("NF-IND-002", format!("样例 {sid}（{name}）缺 text/sdir：没有可读取的内容"), &cp));
        }
        let given_digest = match raw.get("source_digest") {
            None | Some(Value::Null) => None,
            Some(Value::String(x)) if is_hex64(x) => Some(x.clone()),
            _ => return Err(err("NF-IND-001", format!("样例 {sid}（{name}）的 source_digest 必须是 64 位小写 hex"), &format!("{cp}.source_digest"))),
        };
        let format = match fmt_raw.as_str() {
            "markdown" | "md" => "markdown",
            "sdir" => "sdir",
            "auto" | "" => {
                if sdir_opt.is_some() {
                    "sdir"
                } else {
                    let t = text_opt.as_deref().unwrap_or("");
                    let t = t.trim_start_matches('\u{feff}').trim_start();
                    if name.to_ascii_lowercase().ends_with(".json") || t.starts_with('{') {
                        "sdir"
                    } else {
                        "markdown"
                    }
                }
            }
            other => return Err(err("NF-IND-002", format!("样例 {sid}（{name}）的格式不支持：{other:?}（v1 只收 markdown / sdir）"), &format!("{cp}.format"))),
        };
        let (ast, source_digest) = if format == "markdown" {
            let text = text_opt.clone().unwrap_or_default();
            if text.trim().is_empty() {
                return Err(err("NF-IND-002", format!("样例 {sid}（{name}）为空（空文档不能反推）"), &cp));
            }
            let d = sha256_hex(text.as_bytes());
            if let Some(g) = &given_digest {
                if g != &d {
                    return Err(err("NF-IND-003", format!("样例 {sid}（{name}）的 source_digest 与实际内容不符（给 {g}，实际 {d}）：疑似被改/传错"), &format!("{cp}.source_digest")));
                }
            }
            let ast = markdown_to_ast(&name, &text)?;
            (ast, d)
        } else {
            let (sdir_val, d) = match &sdir_opt {
                Some(obj) => {
                    let d = match &text_opt {
                        Some(t) => sha256_hex(t.as_bytes()),
                        None => digest_value(obj)?,
                    };
                    (obj.clone(), d)
                }
                None => {
                    let text = text_opt.clone().unwrap_or_default();
                    if text.trim().is_empty() {
                        return Err(err("NF-IND-002", format!("样例 {sid}（{name}）为空（空文档不能反推）"), &cp));
                    }
                    let d = sha256_hex(text.as_bytes());
                    let v: Value = serde_json::from_str(&text).map_err(|e| err("NF-IND-003", format!("样例 {sid}（{name}）不是合法 JSON：{e}"), &cp))?;
                    if !v.is_object() {
                        return Err(err("NF-IND-003", format!("样例 {sid}（{name}）顶层不是 JSON object（sdir 需要 nf-sdir/1）"), &cp));
                    }
                    (v, d)
                }
            };
            if s(&sdir_val, "schema") != "nf-sdir/1" {
                return Err(err("NF-IND-003", format!("样例 {sid}（{name}）不是 nf-sdir/1（schema={:?}）", s(&sdir_val, "schema")), &cp));
            }
            let report = crate::sdir::validate_sdir_value(&sdir_val);
            if report.has_error() {
                let msg = first_issue_message(&report.to_value());
                return Err(err("NF-IND-003", format!("样例 {sid}（{name}）未通过 nf-sdir/1 校验：{msg}"), &cp));
            }
            if let Some(g) = &given_digest {
                if g != &d {
                    return Err(err("NF-IND-003", format!("样例 {sid}（{name}）的 source_digest 与实际内容不符（给 {g}，实际 {d}）"), &format!("{cp}.source_digest")));
                }
            }
            let ast = ast_from_sdir(&sdir_val);
            if ast.is_empty() {
                return Err(err("NF-IND-002", format!("样例 {sid}（{name}）归一后没有任何块（空文档）"), &cp));
            }
            (ast, d)
        };
        if !seen.insert(source_digest.clone()) {
            return Err(err("NF-IND-004", format!("样例集重复：{sid}（{name}）的 source_digest 与前面的样例相同（{source_digest}）；同一份样张不能重复计入支持度"), &cp));
        }
        let ast_digest = digest_value(&Value::Array(ast.clone()))?;
        let block_count = ast.len() as u64;
        let mut obj = Map::new();
        obj.insert("sid".into(), json!(sid));
        obj.insert("name".into(), json!(name));
        obj.insert("format".into(), json!(format));
        obj.insert("source_digest".into(), json!(source_digest));
        obj.insert("ast_digest".into(), json!(ast_digest));
        obj.insert("block_count".into(), json!(block_count));
        obj.insert("ast".into(), Value::Array(ast));
        if let Some(Value::String(p)) = raw.get("path") {
            if !p.is_empty() {
                obj.insert("path".into(), json!(p));
            }
        }
        out.push(Value::Object(obj));
    }
    Ok(out)
}

// ============================================================ 候选生成

fn shape_from_proposal(p: &Value) -> Value {
    match s(p, "node") {
        "Header" => json!({"t": "Header", "level": u(p, "level")}),
        "BulletList" | "OrderedList" => {
            let k = u(p, "item_count").max(1) as usize;
            let items: Vec<Value> = (0..k).map(|_| json!({"blocks": []})).collect();
            json!({"t": s(p, "node"), "items": items})
        }
        "Table" => {
            let r = u(p, "rows").max(1);
            let c = u(p, "cols").max(1);
            json!({"t": "Table", "rows": r, "cols": vec![c; r as usize]})
        }
        "CodeBlock" => json!({"t": "CodeBlock"}),
        "BlockQuote" => json!({"t": "BlockQuote"}),
        "Image" => json!({"t": "Image"}),
        "Note" => json!({"t": "Note"}),
        "Div" => json!({"t": "Div", "class": ""}),
        other => json!({"t": other}),
    }
}

fn generate_candidates(samples: &[Value]) -> Result<Vec<Value>, CoreError> {
    let n = samples.len();
    let asts: Vec<Vec<Value>> = samples.iter().map(ast_of_sample).collect();
    let l = asts.first().map(|a| a.len()).unwrap_or(0);
    let mut out: Vec<Value> = Vec::new();
    let ev = |i: usize| -> Vec<Value> {
        (0..n)
            .map(|j| json!({"sid": s(&samples[j], "sid"), "path": format!("blocks/{i}")}))
            .collect()
    };
    let cov = |support: usize| -> String { format!("{support}/{n}") };

    // ---- structure（每个块位置一条；结构来自 AST 而不是页/坐标/文件名）
    for i in 0..l {
        let b0 = &asts[0][i];
        let t = block_t(b0).to_string();
        let mut prop = Map::new();
        prop.insert("node".into(), json!(t));
        prop.insert("at".into(), json!(i));
        match t.as_str() {
            "Header" => {
                prop.insert("level".into(), json!(u(b0, "level").clamp(1, 6)));
                prop.insert("label".into(), json!(consensus_heading_text(&asts, i)));
            }
            "BulletList" | "OrderedList" => {
                let k = b0.get("items").and_then(Value::as_array).map(|a| a.len()).unwrap_or(0).max(1);
                prop.insert("item_count".into(), json!(k));
            }
            "Table" => {
                let rows = b0.get("rows").and_then(Value::as_array).map(|a| a.len()).unwrap_or(0).max(1);
                let cols = b0
                    .get("rows")
                    .and_then(Value::as_array)
                    .and_then(|a| a.first())
                    .and_then(Value::as_array)
                    .map(|a| a.len())
                    .unwrap_or(0)
                    .max(1);
                prop.insert("rows".into(), json!(rows));
                prop.insert("cols".into(), json!(cols));
            }
            _ => {}
        }
        let support = (0..n).filter(|j| shape_block(&asts[*j][i]) == shape_block(b0)).count();
        out.push(json!({
            "cid": format!("c-struct-{:02}", i + 1),
            "kind": "structure",
            "status": "proposed",
            "support": support,
            "coverage": cov(support),
            "evidence": ev(i),
            "proposal": Value::Object(prop)
        }));
    }

    // ---- slot（正文块 → 可变槽位；examples 来自样张片段）
    struct SlotDef {
        slot_id: String,
        kind: String,
        at: usize,
        examples: Vec<String>,
        evidence: Vec<Value>,
    }
    let mut slot_defs: Vec<SlotDef> = Vec::new();
    let mut slot_counter = 0usize;
    let mut cur_label = String::new();
    let mut name_seen: BTreeMap<String, usize> = BTreeMap::new();
    for i in 0..l {
        let b0 = &asts[0][i];
        let t = block_t(b0);
        if t == "Header" {
            cur_label = consensus_heading_text(&asts, i);
            continue;
        }
        slot_counter += 1;
        let slot_id = format!("SLT-{:02}", slot_counter);
        let suffix = match t {
            "BulletList" | "OrderedList" => "列表",
            "Table" => "表格",
            "CodeBlock" => "代码",
            "BlockQuote" => "引用",
            "Image" => "图片",
            "Note" => "备注",
            "Div" => "区块",
            _ => "正文",
        };
        let base = if cur_label.trim().is_empty() { "正文".to_string() } else { cur_label.trim().to_string() };
        let mut name = format!("{base}{suffix}");
        let c = name_seen.entry(name.clone()).or_insert(0);
        *c += 1;
        if *c > 1 {
            name = format!("{name} {}", *c);
        }
        let kind = match t {
            "BulletList" | "OrderedList" => "list",
            "Table" => "table",
            "CodeBlock" => "code",
            _ => "text",
        };
        let examples: Vec<String> = (0..n).map(|j| example_text(&asts[j][i])).collect();
        let support = n;
        out.push(json!({
            "cid": format!("c-slot-{:02}", slot_counter),
            "kind": "slot",
            "status": "proposed",
            "support": support,
            "coverage": cov(support),
            "evidence": ev(i),
            "proposal": {
                "slot_id": slot_id,
                "name": name,
                "kind": kind,
                "required": true,
                "examples": examples,
                "at": i
            }
        }));
        slot_defs.push(SlotDef { slot_id, kind: kind.to_string(), at: i, examples, evidence: ev(i) });
    }

    // ---- constraint（观察到的长度/枚举只是候选；带 why/support/evidence）
    let mut const_counter = 0usize;
    for sd in &slot_defs {
        let _ = sd.at;
        let nonempty = sd.examples.iter().filter(|e| !e.trim().is_empty()).count();
        if nonempty > 0 {
            const_counter += 1;
            out.push(json!({
                "cid": format!("c-const-{:02}", const_counter),
                "kind": "constraint",
                "status": "proposed",
                "support": nonempty,
                "coverage": cov(nonempty),
                "evidence": sd.evidence.clone(),
                "proposal": {"on": sd.slot_id, "op": "non_empty", "why": format!("样例 {nonempty}/{n} 份正文非空（安全下界，仍需确认）")}
            }));
        }
        let maxc = sd.examples.iter().map(|e| e.chars().count()).max().unwrap_or(0);
        if maxc > 0 {
            let support = sd.examples.iter().filter(|e| e.chars().count() <= maxc).count();
            const_counter += 1;
            out.push(json!({
                "cid": format!("c-const-{:02}", const_counter),
                "kind": "constraint",
                "status": "proposed",
                "support": support,
                "coverage": cov(support),
                "evidence": sd.evidence.clone(),
                "proposal": {"on": sd.slot_id, "op": "max_chars", "value": maxc, "why": format!("样例最长 {maxc} 字符（支持 {support}/{n}；只是观察值，不是硬规则）")}
            }));
        }
        if sd.kind == "text" && sd.examples.len() == n && !sd.examples.is_empty() {
            let mut vals: Vec<String> = Vec::new();
            let mut ok = true;
            for e in &sd.examples {
                let v = e.trim();
                if v.is_empty() || v.contains('\n') || v.chars().count() > 24 {
                    ok = false;
                    break;
                }
                if !vals.iter().any(|x| x == v) {
                    vals.push(v.to_string());
                }
            }
            if ok && !vals.is_empty() && vals.len() <= 3 {
                let pat = format!("^({})$", vals.iter().map(|v| regex::escape(v)).collect::<Vec<_>>().join("|"));
                let support = sd.examples.iter().filter(|e| vals.iter().any(|v| v == e.trim())).count();
                const_counter += 1;
                out.push(json!({
                    "cid": format!("c-const-{:02}", const_counter),
                    "kind": "constraint",
                    "status": "proposed",
                    "support": support,
                    "coverage": cov(support),
                    "evidence": sd.evidence.clone(),
                    "proposal": {"on": sd.slot_id, "op": "pattern", "value": pat, "why": format!("样例取值仅 {}（观察枚举/子串，非定义；接受才成约束）", vals.join("、"))}
                }));
            }
        }
    }

    // ---- term
    let terms = extract_terms(&asts, n);
    for (ti, t) in terms.iter().enumerate() {
        let support = t.samples.len();
        out.push(json!({
            "cid": format!("c-term-{:02}", ti + 1),
            "kind": "term",
            "status": "proposed",
            "support": support,
            "coverage": cov(support),
            "evidence": t.evidence,
            "proposal": {
                "label": t.label,
                "variants": t.variants,
                "count": t.count,
                "why": format!("样例中出现 {} 次（{support}/{n} 份）；术语/同义词候选，不是定义", t.count)
            }
        }));
    }
    Ok(out)
}

// ============================================================ 提案校验 / diff

fn validate_structure_proposal(p: &Value) -> Result<(), String> {
    if !p.is_object() {
        return Err("structure proposal 必须是对象".into());
    }
    let node = s(p, "node");
    let allowed = ["Header", "Para", "BulletList", "OrderedList", "Table", "CodeBlock", "BlockQuote", "Image", "Note", "Div"];
    if !allowed.contains(&node) {
        return Err(format!("structure.node 非法：{node:?}"));
    }
    if p.get("at").and_then(Value::as_u64).is_none() {
        return Err("structure.at 必须是非负整数".into());
    }
    match node {
        "Header" => {
            if !(1..=6).contains(&u(p, "level")) {
                return Err("Header 需要 level 1..6".into());
            }
            if s(p, "label").trim().is_empty() {
                return Err("Header 需要非空 label".into());
            }
        }
        "BulletList" | "OrderedList" => {
            if p.get("item_count").and_then(Value::as_u64).unwrap_or(0) < 1 {
                return Err("列表结构需要 item_count >= 1".into());
            }
        }
        "Table" => {
            if p.get("rows").and_then(Value::as_u64).unwrap_or(0) < 1 || p.get("cols").and_then(Value::as_u64).unwrap_or(0) < 1 {
                return Err("表格结构需要 rows/cols >= 1".into());
            }
        }
        _ => {}
    }
    Ok(())
}

fn validate_slot_proposal(p: &Value) -> Result<(), String> {
    if !p.is_object() {
        return Err("slot proposal 必须是对象".into());
    }
    if !is_slot_id(s(p, "slot_id")) {
        return Err(format!("slot_id 不合法：{:?}（SLT-xx）", s(p, "slot_id")));
    }
    if s(p, "name").trim().is_empty() {
        return Err("slot.name 不能为空".into());
    }
    if !["text", "list", "table", "code", "json"].contains(&s(p, "kind")) {
        return Err(format!("slot.kind 非法：{:?}", s(p, "kind")));
    }
    if p.get("required").and_then(Value::as_bool).is_none() {
        return Err("slot.required 必须是 bool".into());
    }
    match p.get("examples") {
        Some(Value::Array(a)) if a.iter().all(Value::is_string) => {}
        _ => return Err("slot.examples 必须是字符串数组".into()),
    }
    if p.get("at").and_then(Value::as_u64).is_none() {
        return Err("slot.at 必须是非负整数".into());
    }
    Ok(())
}

fn validate_constraint_proposal(p: &Value) -> Result<(), String> {
    if !p.is_object() {
        return Err("constraint proposal 必须是对象".into());
    }
    if !is_slot_id(s(p, "on")) {
        return Err(format!("constraint.on 不合法：{:?}（SLT-xx）", s(p, "on")));
    }
    let op = s(p, "op");
    match op {
        "non_empty" => {}
        "min_chars" | "max_chars" | "max_tokens" => {
            if p.get("value").and_then(Value::as_u64).map(|v| v >= 1).unwrap_or(false) == false {
                return Err(format!("{op} 需要正整数 value"));
            }
        }
        "pattern" | "starts_with" | "ends_with" => {
            if p.get("value").and_then(Value::as_str).is_none() {
                return Err(format!("{op} 需要字符串 value"));
            }
        }
        other => return Err(format!("未知 constraint op：{other:?}")),
    }
    if s(p, "why").trim().is_empty() {
        return Err("constraint 需要非空 why（观察理由）".into());
    }
    Ok(())
}

fn validate_term_proposal(p: &Value) -> Result<(), String> {
    if !p.is_object() {
        return Err("term proposal 必须是对象".into());
    }
    if s(p, "label").trim().is_empty() {
        return Err("term.label 不能为空".into());
    }
    match p.get("variants") {
        Some(Value::Array(a)) if a.iter().all(|x| x.as_str().map(|s| !s.is_empty()).unwrap_or(false)) => {}
        _ => return Err("term.variants 必须是非空字符串数组（可为空数组）".into()),
    }
    if p.get("count").and_then(Value::as_u64).unwrap_or(0) < 1 {
        return Err("term.count 必须是正整数".into());
    }
    if s(p, "why").trim().is_empty() {
        return Err("term 需要非空 why".into());
    }
    Ok(())
}

fn validate_proposal(kind: &str, p: &Value) -> Result<(), String> {
    match kind {
        "structure" => validate_structure_proposal(p),
        "slot" => validate_slot_proposal(p),
        "constraint" => validate_constraint_proposal(p),
        "term" => validate_term_proposal(p),
        other => Err(format!("未知候选 kind：{other:?}")),
    }
}

fn diff_values(a: &Value, b: &Value, prefix: &str, out: &mut Vec<Value>) {
    match (a, b) {
        (Value::Object(am), Value::Object(bm)) => {
            let mut keys: BTreeSet<&String> = am.keys().collect();
            keys.extend(bm.keys());
            for k in keys {
                let path = if prefix.is_empty() { k.clone() } else { format!("{prefix}/{k}") };
                let av = am.get(k).unwrap_or(&Value::Null);
                let bv = bm.get(k).unwrap_or(&Value::Null);
                if av != bv {
                    diff_values(av, bv, &path, out);
                }
            }
        }
        (Value::Array(aa), Value::Array(bb)) => {
            let maxl = aa.len().max(bb.len());
            for i in 0..maxl {
                let path = format!("{prefix}/{i}");
                let av = aa.get(i).unwrap_or(&Value::Null);
                let bv = bb.get(i).unwrap_or(&Value::Null);
                if av != bv {
                    diff_values(av, bv, &path, out);
                }
            }
        }
        _ => {
            if a != b {
                out.push(json!({"path": if prefix.is_empty() { "$" } else { prefix }, "from": a, "to": b}));
            }
        }
    }
}

// ============================================================ 模板/占位/预览

fn placeholder_for(sp: &Value, slot_id: &str) -> String {
    let ph = format!("〔待填 {slot_id}〕");
    match s(sp, "node") {
        "BulletList" => {
            let k = u(sp, "item_count").max(1) as usize;
            (0..k).map(|_| format!("- {ph}")).collect::<Vec<_>>().join("\n")
        }
        "OrderedList" => {
            let k = u(sp, "item_count").max(1) as usize;
            (0..k).map(|i| format!("{}. {ph}", i + 1)).collect::<Vec<_>>().join("\n")
        }
        "Table" => {
            let rows = u(sp, "rows").max(1) as usize;
            let cols = u(sp, "cols").max(1) as usize;
            let mut lines: Vec<String> = Vec::new();
            for r in 0..rows {
                lines.push(format!("| {} |", (0..cols).map(|_| ph.clone()).collect::<Vec<_>>().join(" | ")));
                if r == 0 {
                    lines.push(format!("| {} |", (0..cols).map(|_| "---".to_string()).collect::<Vec<_>>().join(" | ")));
                }
            }
            lines.join("\n")
        }
        "CodeBlock" => {
            let f = "\u{60}\u{60}\u{60}";
            format!("{f}\n{ph}\n{f}")
        }
        "BlockQuote" => format!("> {ph}"),
        "Image" => format!("![{ph}](placeholder)"),
        "Note" => format!("[^ind]: {ph}"),
        _ => ph,
    }
}

fn render_template(
    structs: &BTreeMap<usize, (usize, Value)>,
    slot_at: &BTreeMap<usize, Value>,
    positions: usize,
) -> (String, Map<String, Value>) {
    let mut parts: Vec<String> = Vec::new();
    let mut inputs = Map::new();
    for i in 0..positions {
        if let Some((_, sp)) = structs.get(&i) {
            if s(sp, "node") == "Header" {
                let level = u(sp, "level").clamp(1, 6) as usize;
                parts.push(format!("{} {}", "#".repeat(level), s(sp, "label")));
            } else if let Some(slp) = slot_at.get(&i) {
                let sid = s(slp, "slot_id").to_string();
                parts.push(format!("{{{{{}}}}}", sid));
                inputs.insert(sid.clone(), json!(placeholder_for(sp, &sid)));
            }
        }
    }
    (format!("{}\n", parts.join("\n\n")), inputs)
}

fn render_with_inputs(template: &str, inputs: &Map<String, Value>) -> String {
    let mut out = String::new();
    let mut rest = template;
    while let Some(i) = rest.find("{{") {
        out.push_str(&rest[..i]);
        let after = &rest[i + 2..];
        if let Some(j) = after.find("}}") {
            let key = &after[..j];
            if is_slot_id(key) {
                if let Some(v) = inputs.get(key).and_then(Value::as_str) {
                    out.push_str(v);
                    rest = &after[j + 2..];
                    continue;
                }
            }
        }
        out.push_str("{{");
        rest = after;
    }
    out.push_str(rest);
    out
}

// ============================================================ 选择种子 / derived_from / 产物

fn selection_seed(draft: &Value) -> Result<(String, Value), CoreError> {
    let mut sel: Vec<Value> = Vec::new();
    for c in arr(draft, "candidates") {
        let st = s(c, "status");
        if st == "accepted" || st == "edited" {
            sel.push(json!({
                "cid": s(c, "cid"), "kind": s(c, "kind"), "status": st,
                "proposal": c.get("proposal").cloned().unwrap_or(Value::Null),
                "evidence": c.get("evidence").cloned().unwrap_or(json!([])),
                "support": c.get("support").cloned().unwrap_or(json!(0)),
                "coverage": s(c, "coverage")
            }));
        }
    }
    let samples_sig: Vec<Value> = arr(draft, "samples")
        .iter()
        .map(|x| json!({"sid": s(x, "sid"), "source_digest": s(x, "source_digest"), "ast_digest": s(x, "ast_digest")}))
        .collect();
    let seed = digest_value(&json!({"schema": "nf-recipe-induction-plan/1", "samples": samples_sig, "selection": sel}))?;
    let s12 = &seed[..12];
    let target = json!({
        "spec_id": format!("ind-spec-{s12}"),
        "template_id": format!("tpl-ind-{s12}"),
        "recipe_id": format!("rcp-ind-{s12}"),
        "graph_id": format!("ind-graph-{s12}")
    });
    Ok((seed, target))
}

fn build_derived(draft: &Value, seed: &str) -> Value {
    let samples: Vec<Value> = arr(draft, "samples")
        .iter()
        .map(|x| json!({"sid": s(x, "sid"), "name": s(x, "name"), "format": s(x, "format"), "source_digest": s(x, "source_digest"), "ast_digest": s(x, "ast_digest")}))
        .collect();
    let cands: Vec<Value> = arr(draft, "candidates")
        .iter()
        .filter(|c| {
            let st = s(c, "status");
            st == "accepted" || st == "edited"
        })
        .map(|c| json!({"cid": s(c, "cid"), "kind": s(c, "kind"), "status": s(c, "status"), "evidence": c.get("evidence").cloned().unwrap_or(json!([]))}))
        .collect();
    json!({
        "kind": "sample-induction",
        "induction_id": s(draft, "id"),
        "selection_digest": seed,
        "samples": samples,
        "candidates": cands
    })
}

struct Artifacts {
    spec: Value,
    graph: Value,
    template_doc: Value,
    recipe: Value,
    template_files: BTreeMap<String, Vec<u8>>,
    template_sha256: String,
    tree: String,
    target: Value,
}

fn build_artifacts(
    draft: &Value,
    structs: &BTreeMap<usize, (usize, Value)>,
    slots: &[(usize, usize, Value)],
    constraints: &[(usize, Value)],
    terms: &[(usize, Value)],
    shape_check: &Value,
    template_md: &str,
) -> Result<Artifacts, CoreError> {
    let (seed, target) = selection_seed(draft)?;
    let derived = build_derived(draft, &seed);
    let title = s(draft, "title").to_string();
    let ast = ast_of_sample(&arr(draft, "samples")[0]);
    let l = ast.len();

    struct SecTmp {
        id: String,
        title: String,
        level: u64,
        slots: Vec<String>,
    }
    let mut secs: Vec<SecTmp> = Vec::new();
    let mut cur: Option<usize> = None;
    let mut slot_sec: BTreeMap<String, usize> = BTreeMap::new();
    for i in 0..l {
        if block_t(&ast[i]) == "Header" {
            let sp = structs.get(&i).map(|x| x.1.clone()).unwrap_or(Value::Null);
            secs.push(SecTmp {
                id: format!("SEC-{:02}", secs.len() + 1),
                title: s(&sp, "label").to_string(),
                level: u(&sp, "level").clamp(1, 6),
                slots: Vec::new(),
            });
            cur = Some(secs.len() - 1);
        } else if let Some(sl) = slots.iter().find(|(_, at, _)| *at == i) {
            let idx = match cur {
                Some(x) => x,
                None => {
                    secs.push(SecTmp { id: format!("SEC-{:02}", secs.len() + 1), title: "正文".to_string(), level: 2, slots: Vec::new() });
                    cur = Some(secs.len() - 1);
                    secs.len() - 1
                }
            };
            let sid = s(&sl.2, "slot_id").to_string();
            if !secs[idx].slots.iter().any(|x| x == &sid) {
                secs[idx].slots.push(sid.clone());
            }
            slot_sec.insert(sid, idx);
        }
    }
    if secs.is_empty() {
        secs.push(SecTmp { id: "SEC-01".to_string(), title: "正文".to_string(), level: 2, slots: Vec::new() });
    }
    let sections: Vec<Value> = secs
        .iter()
        .enumerate()
        .map(|(i, sec)| {
            json!({
                "id": sec.id, "title": sec.title, "order": i + 1, "required": true,
                "level": sec.level, "slots": sec.slots.clone()
            })
        })
        .collect();

    let mut sorted_slots: Vec<&(usize, usize, Value)> = slots.iter().collect();
    sorted_slots.sort_by_key(|x| x.1);
    let mut spec_slots: Vec<Value> = Vec::new();
    let mut slot_ids: Vec<Value> = Vec::new();
    for sl in &sorted_slots {
        let sp = &sl.2;
        let sid = s(sp, "slot_id").to_string();
        let mut cons: Vec<Value> = Vec::new();
        let mut accepted_max: Option<u64> = None;
        for (_ci, cp) in constraints {
            if s(cp, "on") != sid {
                continue;
            }
            let op = s(cp, "op");
            let mut one = Map::new();
            one.insert("op".into(), json!(op));
            if let Some(v) = cp.get("value") {
                one.insert("value".into(), v.clone());
            }
            if op == "max_chars" {
                accepted_max = cp.get("value").and_then(Value::as_u64);
            }
            cons.push(Value::Object(one));
        }
        let examples: Vec<Value> = sp.get("examples").and_then(Value::as_array).cloned().unwrap_or_default();
        let longest = examples.iter().map(|x| x.as_str().unwrap_or("").chars().count()).max().unwrap_or(0);
        let budget_max = accepted_max.unwrap_or_else(|| std::cmp::max(256, (longest * 4) as u64));
        let sec_idx = slot_sec.get(&sid).copied().unwrap_or(0);
        let section_id = secs.get(sec_idx).map(|x| x.id.clone()).unwrap_or_else(|| "SEC-01".to_string());
        slot_ids.push(json!(sid));
        spec_slots.push(json!({
            "id": sid,
            "name": s(sp, "name"),
            "section": section_id,
            "kind": s(sp, "kind"),
            "required": sp.get("required").and_then(Value::as_bool).unwrap_or(true),
            "constraints": cons,
            "examples": examples,
            "acceptance": [],
            "budget": {"max_chars": budget_max}
        }));
    }

    let mut vocab: Vec<Value> = Vec::new();
    for (ci, tp) in terms {
        vocab.push(json!({
            "label": s(tp, "label"),
            "variants": tp.get("variants").cloned().unwrap_or(json!([])),
            "count": u(tp, "count"),
            "term_cid": s(&arr(draft, "candidates")[*ci], "cid")
        }));
    }

    let mut spec = json!({
        "schema": "nf-md-spec/1",
        "id": s(&target, "spec_id"),
        "title": format!("{title} · 反推规范"),
        "domain": "induction",
        "version": "0.1.0",
        "heading_level": 2,
        "sections": sections,
        "slots": spec_slots,
        "constraints": [],
        "acceptance": [],
        "references": [],
        "derived_from": derived.clone()
    });
    if !vocab.is_empty() {
        spec["vocabulary"] = json!(vocab);
    }
    let srep = crate::ops::spec::validate_spec(&spec);
    if srep.has_error() {
        return Err(err("NF-IND-010", format!("新 spec 未过 spec-validate：{}", first_issue_message(&srep.to_value())), "$.draft"));
    }

    let mut graph_in: Vec<Value> = slot_ids.clone();
    if graph_in.is_empty() {
        graph_in.push(json!("inputs"));
    }
    let graph = json!({
        "schema": "nf-pipeline-graph/2",
        "id": s(&target, "graph_id"),
        "version": "0.1.0",
        "title": format!("{title} · 反推骨架图"),
        "mode": "simple",
        "nodes": [{
            "id": "N01", "kind": "stage", "title": "样例反推骨架（template + slots）",
            "ports": {"in": graph_in, "out": ["markdown"]}
        }],
        "edges": [],
        "weights": {"N01": 100},
        "params": {},
        "settings": {"required_stages": ["N01"]}
    });
    if let Some(first) = validate("nf-pipeline-graph-v2", &graph).first() {
        return Err(err("NF-IND-010", format!("新 graph 未过 nf-pipeline-graph/2：{} @ {}", first.message, first.path), "$.draft"));
    }

    let mut files: BTreeMap<String, Vec<u8>> = BTreeMap::new();
    files.insert("template.md".into(), template_md.as_bytes().to_vec());
    let spec_bytes = canonical_bytes(&spec)?;
    let graph_bytes = canonical_bytes(&graph)?;
    files.insert("spec.json".into(), spec_bytes.clone());
    files.insert("pipeline.json".into(), graph_bytes.clone());
    let protocol = json!({
        "schema": "nf-induction-protocol/1",
        "induction_id": s(draft, "id"),
        "selection_digest": seed,
        "template": "template.md",
        "slots": slot_ids,
        "shape": {
            "shape_rule": SHAPE_RULE,
            "expected_shape": shape_check.get("expected_shape").cloned().unwrap_or(Value::Null),
            "same_shape": true,
            "same_text": false,
            "note": "同形≠同文：空/占位输入只保证 AST 结构签名一致；不承诺回放原 artifact digest"
        }
    });
    files.insert("protocol.json".into(), canonical_bytes(&protocol)?);
    let prov = json!({
        "schema": "nf-induction-provenance/1",
        "induction_id": s(draft, "id"),
        "selection_digest": seed,
        "derived_from": derived.clone()
    });
    files.insert("provenance.json".into(), canonical_bytes(&prov)?);
    files.insert("shape-check.json".into(), canonical_bytes(shape_check)?);

    let mut tree_input: Vec<Value> = Vec::new();
    for (p, b) in &files {
        tree_input.push(json!({"path": p, "sha256": sha256_hex(b), "size": b.len() as u64}));
    }
    let tree = sha256_hex(&canonical_bytes(&Value::Array(tree_input))?);
    let template_sha = sha256_hex(template_md.as_bytes());
    let template_doc = json!({
        "schema": "nf-template/1",
        "manifest": {
            "id": s(&target, "template_id"),
            "version": "0.1.0",
            "title": format!("{title} · 反推模板"),
            "description": "V6-12 样例反推生成的可复用模板：空/占位输入生成与样例同形（shape_digest 一致）的骨架；same_shape=true、same_text=false。"
        },
        "template_md": {"path": "template.md", "sha256": template_sha},
        "spec": {"path": "spec.json", "sha256": sha256_hex(&spec_bytes)},
        "protocol": {"path": "protocol.json", "sha256": sha256_hex(&files["protocol.json"])},
        "pipeline": {"path": "pipeline.json", "sha256": sha256_hex(&graph_bytes)},
        "assets": [],
        "hashes": {"tree": tree, "count": files.len()},
        "compat": {"min_app_version": "0.1.0", "schema_version": 1},
        "derived_from": derived.clone()
    });
    if let Some(first) = validate("nf-template", &template_doc).first() {
        return Err(err("NF-IND-010", format!("新 template 未过 nf-template/1：{} @ {}", first.message, first.path), "$.draft"));
    }

    let rid = s(&target, "recipe_id").to_string();
    let s12 = rid.strip_prefix("rcp-ind-").unwrap_or("000000000000").to_string();
    let recipe = json!({
        "schema": "nf-recipe/1",
        "id": rid,
        "version": "0.1.0",
        "title": format!("{title} · 反推做法"),
        "form": "other",
        "refs": {
            "pack": {"id": format!("ind-pack-{s12}"), "version": "0.1.0", "tree": tree},
            "graph": {"id": s(&target, "graph_id"), "version": "0.1.0", "digest": digest_value(&graph)?},
            "spec": {"id": s(&target, "spec_id"), "version": "0.1.0", "digest": digest_value(&spec)?}
        },
        "output_presets": ["md-induction"],
        "derived_from": derived.clone()
    });
    if let Some(first) = validate("nf-recipe", &recipe).first() {
        return Err(err("NF-IND-010", format!("新 recipe 未过 nf-recipe/1：{} @ {}", first.message, first.path), "$.draft"));
    }

    Ok(Artifacts {
        spec,
        graph,
        template_doc,
        recipe,
        template_files: files,
        template_sha256: template_sha,
        tree,
        target,
    })
}

fn first_issue_message(report: &Value) -> String {
    report
        .pointer("/issues/0/message")
        .and_then(Value::as_str)
        .map(|x| x.to_string())
        .unwrap_or_else(|| "校验失败".to_string())
}

// ============================================================ check（草案复算 / 候选语义 / 同形预览）

struct CheckOutcome {
    report: Value,
    draft: Value,
    artifacts: Option<Artifacts>,
}

fn reset_shape_check(draft: &Value) -> Value {
    let sc = &draft["shape_check"];
    let expected = sc.get("expected_shape").cloned().unwrap_or(Value::Null);
    let sample_shapes = sc.get("sample_shapes").cloned().unwrap_or(json!([]));
    json!({
        "checked": false,
        "shape_rule": SHAPE_RULE,
        "expected_shape": expected,
        "sample_shapes": sample_shapes,
        "generated_shape": Value::Null,
        "same_shape": false,
        "same_text": false,
        "skeleton_markdown": Value::Null,
        "skeleton_ast": [],
        "placeholder_inputs": {},
        "instance_checks": []
    })
}

fn empty_draft_state() -> Value {
    json!({
        "computed": false,
        "spec_digest": Value::Null,
        "template_digest": Value::Null,
        "recipe_digest": Value::Null,
        "graph_digest": Value::Null,
        "template_sha256": Value::Null,
        "target": Value::Null
    })
}

fn check_internal(
    draft_in: &Value,
    current: Option<&Vec<Value>>,
    template_override: Option<&str>,
) -> Result<CheckOutcome, CoreError> {
    if let Some(first) = validate(INDUCTION_SCHEMA, draft_in).first() {
        return Err(err(
            "NF-IND-012",
            format!("induction 草案未过 nf-recipe-induction/1：{} @ {}", first.message, first.path),
            "$",
        ));
    }
    let mut issues: Vec<Value> = Vec::new();
    let mut stale = false;
    let mut digest_mismatch = false;
    let stored_digest = s(draft_in, "induction_digest").to_string();
    let computed = compute_induction_digest(draft_in)?;
    if computed != stored_digest {
        digest_mismatch = true;
        stale = true;
        issues.push(issue(
            "NF-IND-008",
            "$.induction_digest",
            format!("induction_digest 复算不符（存 {stored_digest}，算 {computed}）：草案被手改或未按流程保存；不能编辑/apply"),
            fix_of("NF-IND-008"),
        ));
    }
    if s(draft_in, "state") == "stale" && !digest_mismatch {
        stale = true;
        issues.push(issue(
            "NF-IND-008",
            "$.state",
            "草案 state=stale（源样张校验时已变化或此前校验失败）；请重新 start 生成新草案",
            fix_of("NF-IND-008"),
        ));
    }
    let samples = arr(draft_in, "samples").to_vec();
    let n = samples.len() as u64;
    let mut sids: BTreeSet<String> = BTreeSet::new();
    let mut asts: Vec<Vec<Value>> = Vec::new();
    let mut shapes: Vec<String> = Vec::new();
    for (j, sm) in samples.iter().enumerate() {
        let sid = s(sm, "sid").to_string();
        if !sids.insert(sid.clone()) {
            stale = true;
            issues.push(issue("NF-IND-008", &format!("$.samples[{j}].sid"), format!("样例 sid 重复：{sid}"), fix_of("NF-IND-008")));
        }
        let ast: Vec<Value> = arr(sm, "ast").to_vec();
        let ad = digest_value(&Value::Array(ast.clone()))?;
        if ad != s(sm, "ast_digest") {
            stale = true;
            issues.push(issue(
                "NF-IND-008",
                &format!("$.samples[{j}].ast_digest"),
                format!("样例 {sid} 的 ast_digest 复算不符（存 {}，算 {ad}）：样例 AST 被改", s(sm, "ast_digest")),
                fix_of("NF-IND-008"),
            ));
        }
        if ast.len() as u64 != u(sm, "block_count") {
            stale = true;
            issues.push(issue(
                "NF-IND-008",
                &format!("$.samples[{j}].block_count"),
                format!("样例 {sid} 的 block_count={} 与 AST 顶层块数 {} 不符", u(sm, "block_count"), ast.len()),
                fix_of("NF-IND-008"),
            ));
        }
        match shape_of_ast(&ast) {
            Ok(sh) => shapes.push(sh),
            Err(e) => {
                stale = true;
                issues.push(issue("NF-IND-008", &format!("$.samples[{j}].ast"), format!("样例 {sid} 的 AST 无法求 shape：{}", e.message), fix_of("NF-IND-008")));
            }
        }
        asts.push(ast);
    }
    if shapes.len() == samples.len() && shapes.windows(2).any(|w| w[0] != w[1]) {
        stale = true;
        issues.push(issue("NF-IND-008", "$.samples", "样例间 shape_digest 不一致（草案样例被改）；请重新 start 生成同形草案", fix_of("NF-IND-008")));
    }
    if let Some(cur) = current {
        let mut curmap: BTreeMap<String, String> = BTreeMap::new();
        for c in cur {
            let sid = c.get("sid").and_then(Value::as_str).unwrap_or("").to_string();
            let dg = c
                .get("source_digest")
                .or_else(|| c.get("digest"))
                .and_then(Value::as_str)
                .unwrap_or("")
                .to_string();
            curmap.insert(sid, dg);
        }
        for sm in &samples {
            let sid = s(sm, "sid").to_string();
            let got = curmap.get(&sid).cloned().unwrap_or_default();
            if got != s(sm, "source_digest") {
                stale = true;
                let shown = if got.is_empty() { "<缺失或不可读>".to_string() } else { got };
                issues.push(issue(
                    "NF-IND-008",
                    "$.samples",
                    format!(
                        "当前源样张 {sid}（{}）已变/缺失：快照 source_digest={} 当前={shown}；请重新 start 生成新草案",
                        s(sm, "name"),
                        s(sm, "source_digest")
                    ),
                    fix_of("NF-IND-008"),
                ));
            }
        }
    }

    let candidates = arr(draft_in, "candidates").to_vec();
    let l = asts.first().map(|a| a.len()).unwrap_or(0);
    let mut structs: BTreeMap<usize, (usize, Value)> = BTreeMap::new();
    let mut slots_acc: Vec<(usize, usize, Value)> = Vec::new();
    let mut cons_acc: Vec<(usize, Value)> = Vec::new();
    let mut terms_acc: Vec<(usize, Value)> = Vec::new();
    let mut cids: BTreeSet<String> = BTreeSet::new();
    let mut st_counts = [0usize; 4];
    let mut kind_acc = [0usize; 4];
    for (ci, c) in candidates.iter().enumerate() {
        let cp = format!("$.candidates[{ci}]");
        let cid = s(c, "cid").to_string();
        if cid.is_empty() || !cids.insert(cid.clone()) {
            issues.push(issue("NF-IND-005", &format!("{cp}.cid"), format!("候选 cid 为空或重复：{cid:?}"), fix_of("NF-IND-005")));
        }
        let kind = s(c, "kind").to_string();
        let status = s(c, "status").to_string();
        match status.as_str() {
            "proposed" => st_counts[0] += 1,
            "accepted" => st_counts[1] += 1,
            "edited" => st_counts[2] += 1,
            "rejected" => st_counts[3] += 1,
            _ => {}
        }
        let evs = arr(c, "evidence");
        if evs.is_empty() {
            issues.push(issue("NF-IND-005", &format!("{cp}.evidence"), format!("候选 {cid} 没有证据（无证据不生成候选）"), fix_of("NF-IND-005")));
        }
        for (ei, e) in evs.iter().enumerate() {
            let esid = s(e, "sid");
            if !sids.contains(esid) {
                issues.push(issue("NF-IND-005", &format!("{cp}.evidence[{ei}].sid"), format!("候选 {cid} 的 evidence.sid={esid:?} 不是本草案样例"), fix_of("NF-IND-005")));
            }
            let path = s(e, "path");
            let okpath = path
                .strip_prefix("blocks/")
                .and_then(|x| x.parse::<usize>().ok())
                .map(|ix| ix < l)
                .unwrap_or(false);
            if !okpath {
                issues.push(issue("NF-IND-005", &format!("{cp}.evidence[{ei}].path"), format!("候选 {cid} 的 evidence.path={path:?} 不是 blocks/<0..{l}>"), fix_of("NF-IND-005")));
            }
        }
        let support = c.get("support").and_then(Value::as_u64).unwrap_or(u64::MAX);
        if support > n {
            issues.push(issue("NF-IND-005", &format!("{cp}.support"), format!("候选 {cid} 的 support={support} 超过样例数 {n}"), fix_of("NF-IND-005")));
        }
        let want_cov = format!("{support}/{n}");
        if s(c, "coverage") != want_cov {
            issues.push(issue(
                "NF-IND-005",
                &format!("{cp}.coverage"),
                format!("候选 {cid} 的 coverage 必须等于 support/sample_count = {want_cov}，实际 {}", s(c, "coverage")),
                fix_of("NF-IND-005"),
            ));
        }
        let prop = c.get("proposal").cloned().unwrap_or(Value::Null);
        if let Err(m) = validate_proposal(&kind, &prop) {
            issues.push(issue("NF-IND-005", &format!("{cp}.proposal"), format!("候选 {cid} 的 proposal 不合法：{m}"), fix_of("NF-IND-005")));
            continue;
        }
        if status != "accepted" && status != "edited" {
            continue;
        }
        let ki = match kind.as_str() {
            "structure" => 0,
            "slot" => 1,
            "constraint" => 2,
            "term" => 3,
            _ => continue,
        };
        kind_acc[ki] += 1;
        match kind.as_str() {
            "structure" => {
                let at = u(&prop, "at") as usize;
                if at >= l {
                    issues.push(issue("NF-IND-005", &format!("{cp}.proposal.at"), format!("结构候选 {cid} 的 at={at} 越界（样例只有 {l} 个顶层块）"), fix_of("NF-IND-005")));
                    continue;
                }
                if structs.contains_key(&at) {
                    issues.push(issue("NF-IND-005", &format!("{cp}.proposal.at"), format!("blocks/{at} 有多个已接受的 structure 候选（结构候选 {cid} 冲突）；同一块位置只能保留一个"), fix_of("NF-IND-005")));
                    continue;
                }
                let actual = shape_block(&asts[0][at]);
                let wanted = shape_from_proposal(&prop);
                if actual != wanted {
                    issues.push(issue(
                        "NF-IND-007",
                        &format!("{cp}.proposal"),
                        format!("结构候选 {cid} 与样例 blocks/{at} 的结构签名不一致：proposal={wanted} 样例={actual}（编辑回正确结构或 reject 后重新 start）"),
                        fix_of("NF-IND-007"),
                    ));
                }
                structs.insert(at, (ci, prop.clone()));
            }
            "slot" => {
                let at = u(&prop, "at") as usize;
                if at >= l {
                    issues.push(issue("NF-IND-005", &format!("{cp}.proposal.at"), format!("槽位候选 {cid} 的 at={at} 越界"), fix_of("NF-IND-005")));
                    continue;
                }
                if block_t(&asts[0][at]) == "Header" {
                    issues.push(issue("NF-IND-005", &format!("{cp}.proposal.at"), format!("槽位候选 {cid} 的 at={at} 指向 Header（标题由 structure 候选负责）"), fix_of("NF-IND-005")));
                    continue;
                }
                slots_acc.push((ci, at, prop.clone()));
            }
            "constraint" => cons_acc.push((ci, prop.clone())),
            "term" => terms_acc.push((ci, prop.clone())),
            _ => {}
        }
    }
    let mut seen_ids: BTreeSet<String> = BTreeSet::new();
    let mut seen_names: BTreeSet<String> = BTreeSet::new();
    for (ci, _at, p) in &slots_acc {
        let sid = s(p, "slot_id").to_string();
        if !seen_ids.insert(sid.clone()) {
            issues.push(issue("NF-IND-005", &format!("$.candidates[{ci}].proposal.slot_id"), format!("已接受槽位的 slot_id 重复：{sid}"), fix_of("NF-IND-005")));
        }
        let nm = s(p, "name").trim().to_string();
        if !seen_names.insert(nm.clone()) {
            issues.push(issue("NF-IND-005", &format!("$.candidates[{ci}].proposal.name"), format!("已接受槽位重名：{nm:?}（slot 名必须唯一）"), fix_of("NF-IND-005")));
        }
    }
    let accepted_slot_ids: BTreeSet<String> = slots_acc.iter().map(|(_, _, p)| s(p, "slot_id").to_string()).collect();
    let mut seen_cons: BTreeSet<String> = BTreeSet::new();
    for (ci, p) in &cons_acc {
        let on = s(p, "on");
        if !accepted_slot_ids.contains(on) {
            issues.push(issue(
                "NF-IND-005",
                &format!("$.candidates[{ci}].proposal.on"),
                format!("约束候选 {} 指向的槽位 {on} 未 accepted/edited 或不存在；约束不生效", s(&candidates[*ci], "cid")),
                fix_of("NF-IND-005"),
            ));
        }
        let k = format!("{}\u{0}{}", on, s(p, "op"));
        if !seen_cons.insert(k) {
            issues.push(issue("NF-IND-005", &format!("$.candidates[{ci}].proposal"), format!("槽位 {on} 的 {} 约束重复（已接受）", s(p, "op")), fix_of("NF-IND-005")));
        }
    }

    let mut coverage_ok = l > 0;
    for i in 0..l {
        if !structs.contains_key(&i) {
            coverage_ok = false;
            issues.push(issue(
                "NF-IND-007",
                "$.candidates",
                format!("blocks/{i}（{}）缺少已接受的 structure 候选：骨架无法与样例同形（接受 c-struct-{:02} 或编辑其结构）", block_t(&asts[0][i]), i + 1),
                fix_of("NF-IND-007"),
            ));
        }
    }
    let slot_at: BTreeMap<usize, Value> = slots_acc.iter().map(|(_, at, p)| (*at, p.clone())).collect();
    for i in 0..l {
        if block_t(&asts[0][i]) == "Header" {
            continue;
        }
        if !slot_at.contains_key(&i) {
            coverage_ok = false;
            issues.push(issue(
                "NF-IND-007",
                "$.candidates",
                format!("blocks/{i}（{}）缺少已接受的 slot 候选：正文无法由空输入生成同形占位", block_t(&asts[0][i])),
                fix_of("NF-IND-007"),
            ));
        }
    }

    let expected_shape = shapes.first().cloned().unwrap_or_default();
    let sample_shapes: Vec<Value> = samples
        .iter()
        .enumerate()
        .filter_map(|(j, sm)| shapes.get(j).map(|sh| json!({"sid": s(sm, "sid"), "shape_digest": sh})))
        .collect();
    let mut shape_check = reset_shape_check(draft_in);
    shape_check["expected_shape"] = json!(expected_shape);
    shape_check["sample_shapes"] = json!(sample_shapes);
    let mut artifacts_opt: Option<Artifacts> = None;
    let mut same_shape = false;
    if coverage_ok && !digest_mismatch {
        let (template_md, ph_map) = render_template(&structs, &slot_at, l);
        let used_tpl = template_override.unwrap_or(&template_md).to_string();
        let rendered = render_with_inputs(&used_tpl, &ph_map);
        let generated_ast = markdown_ast_loose("skeleton.md", &rendered);
        let gen_shape = generated_ast.as_ref().and_then(|a| shape_of_ast(a).ok()).unwrap_or_default();
        same_shape = !gen_shape.is_empty() && gen_shape == expected_shape;
        if !same_shape {
            let gs = if gen_shape.is_empty() { "<无法解析/空>".to_string() } else { gen_shape.clone() };
            issues.push(issue(
                "NF-IND-007",
                "$.shape_check",
                format!("空/占位输入生成骨架的 shape_digest={gs} 与样例 shape={expected_shape} 不一致（同形失败）；看缺/被改的结构或槽位候选"),
                fix_of("NF-IND-007"),
            ));
        }
        let mut inst: Vec<Value> = Vec::new();
        for (j, sm) in samples.iter().enumerate() {
            let mut ins = Map::new();
            for (_ci, _at, p) in &slots_acc {
                let sid = s(p, "slot_id").to_string();
                let ex = p
                    .get("examples")
                    .and_then(Value::as_array)
                    .and_then(|a| a.get(j).or_else(|| a.last()))
                    .and_then(Value::as_str)
                    .unwrap_or("");
                ins.insert(sid, json!(ex));
            }
            let r = render_with_inputs(&used_tpl, &ins);
            let sh = markdown_ast_loose("instance.md", &r).and_then(|a| shape_of_ast(&a).ok());
            let okj = sh.as_deref() == Some(expected_shape.as_str());
            inst.push(json!({"sid": s(sm, "sid"), "shape_digest": sh, "same_shape": okj}));
        }
        shape_check = json!({
            "checked": true,
            "shape_rule": SHAPE_RULE,
            "expected_shape": expected_shape,
            "sample_shapes": sample_shapes,
            "generated_shape": if gen_shape.is_empty() { Value::Null } else { json!(gen_shape) },
            "same_shape": same_shape,
            "same_text": false,
            "skeleton_markdown": rendered,
            "skeleton_ast": generated_ast.unwrap_or_default(),
            "placeholder_inputs": Value::Object(ph_map),
            "instance_checks": inst
        });
        if issues.is_empty() && same_shape {
            match build_artifacts(draft_in, &structs, &slots_acc, &cons_acc, &terms_acc, &shape_check, &used_tpl) {
                Ok(a) => artifacts_opt = Some(a),
                Err(e) => issues.push(issue("NF-IND-010", "$.draft", format!("生成新做法失败：{}", e.message), fix_of("NF-IND-010"))),
            }
        }
    }

    let mut updated = draft_in.clone();
    let state: String;
    if digest_mismatch {
        updated["state"] = json!("stale");
        state = "stale".to_string();
    } else {
        updated["shape_check"] = shape_check;
        if let Some(a) = &artifacts_opt {
            updated["draft"] = json!({
                "computed": true,
                "spec_digest": digest_value(&a.spec)?,
                "template_digest": digest_value(&a.template_doc)?,
                "recipe_digest": digest_value(&a.recipe)?,
                "graph_digest": digest_value(&a.graph)?,
                "template_sha256": a.template_sha256,
                "target": a.target
            });
        } else {
            updated["draft"] = empty_draft_state();
        }
        state = if stale {
            "stale".to_string()
        } else if issues.is_empty() && artifacts_opt.is_some() {
            "verified".to_string()
        } else {
            "draft".to_string()
        };
        updated["state"] = json!(state);
        let dg = compute_induction_digest(&updated)?;
        updated["induction_digest"] = json!(dg);
        if let Some(first) = validate(INDUCTION_SCHEMA, &updated).first() {
            return Err(err("NF-IND-012", format!("check 输出未过 nf-recipe-induction/1：{} @ {}", first.message, first.path), "$"));
        }
    }
    let derived = match &artifacts_opt {
        Some(a) => json!({
            "spec_digest": digest_value(&a.spec)?,
            "template_digest": digest_value(&a.template_doc)?,
            "recipe_digest": digest_value(&a.recipe)?,
            "graph_digest": digest_value(&a.graph)?,
            "template_sha256": a.template_sha256,
            "target": a.target
        }),
        None => json!({
            "spec_digest": Value::Null,
            "template_digest": Value::Null,
            "recipe_digest": Value::Null,
            "graph_digest": Value::Null,
            "template_sha256": Value::Null,
            "target": Value::Null
        }),
    };
    let ok = state == "verified";
    let verdict = if stale { "stale" } else if ok { "verified" } else { "blocked" };
    let report = json!({
        "schema": "nf-recipe-induction-check/1",
        "induction_id": s(&updated, "id"),
        "induction_digest": s(&updated, "induction_digest"),
        "state": state,
        "ok": ok,
        "verdict": verdict,
        "issues": issues,
        "summary": {
            "samples": samples.len() as u64,
            "candidates": candidates.len() as u64,
            "proposed": st_counts[0],
            "accepted": st_counts[1],
            "edited": st_counts[2],
            "rejected": st_counts[3],
            "accepted_structure": kind_acc[0],
            "accepted_slot": kind_acc[1],
            "accepted_constraint": kind_acc[2],
            "accepted_term": kind_acc[3],
            "consensus": samples.len() >= 2
        },
        "shape_check": updated["shape_check"].clone(),
        "derived": derived
    });
    if let Some(first) = validate(CHECK_SCHEMA, &report).first() {
        return Err(err("NF-IND-012", format!("induction-check 报告未过 nf-recipe-induction-check/1：{} @ {}", first.message, first.path), "$"));
    }
    Ok(CheckOutcome { report, draft: updated, artifacts: artifacts_opt })
}

// ============================================================ ops

pub fn induction_start(req: &Value) -> OpOutcome {
    let samples_in = req
        .get("samples")
        .and_then(Value::as_array)
        .cloned()
        .ok_or_else(|| err("NF-IND-001", "induction-start 需要 samples 数组（1–N 份样张：name/format/text/source_digest）", "$.samples"))?;
    if samples_in.is_empty() {
        return Err(err("NF-IND-001", "samples 不能为空：至少给一份样张", "$.samples"));
    }
    let samples = normalize_samples(&samples_in)?;
    let mut shapes: Vec<String> = Vec::new();
    for sm in &samples {
        shapes.push(shape_of_ast(&ast_of_sample(sm))?);
    }
    if shapes.windows(2).any(|w| w[0] != w[1]) {
        let detail: Vec<String> = samples
            .iter()
            .zip(shapes.iter())
            .map(|(x, sh)| format!("{}({})={}", s(x, "sid"), s(x, "name"), &sh[..12]))
            .collect();
        return Err(err(
            "NF-IND-004",
            format!("样例 AST 结构异构（shape_digest 不同：{}）：不能合成一个同形骨架；请拆成各自同形的草案或统一样例结构", detail.join(" ")),
            "$.samples",
        ));
    }
    let title = match req.get("title").and_then(Value::as_str) {
        Some(t) if !t.trim().is_empty() => t.trim().to_string(),
        _ => {
            let first = s(&samples[0], "name");
            let stem = first.rsplit_once('.').map(|x| x.0).unwrap_or(first);
            format!("{stem} · 样例反推做法")
        }
    };
    let candidates = generate_candidates(&samples)?;
    let expected = shapes.first().cloned().unwrap_or_default();
    let sample_shapes: Vec<Value> = samples
        .iter()
        .enumerate()
        .map(|(j, x)| json!({"sid": s(x, "sid"), "shape_digest": shapes[j]}))
        .collect();
    let id_seed = digest_value(&json!({
        "schema": "nf-recipe-induction-id/1",
        "samples": samples.iter().map(|x| json!({"sid": s(x, "sid"), "source_digest": s(x, "source_digest")})).collect::<Vec<_>>()
    }))?;
    let id = format!("rind_{}", &id_seed[..16]);
    let derived_from: Vec<Value> = samples
        .iter()
        .map(|x| json!({"sid": s(x, "sid"), "name": s(x, "name"), "format": s(x, "format"), "source_digest": s(x, "source_digest"), "ast_digest": s(x, "ast_digest")}))
        .collect();
    let mut d = json!({
        "schema": "nf-recipe-induction/1",
        "id": id,
        "state": "draft",
        "title": title,
        "samples": samples,
        "candidates": candidates,
        "draft": empty_draft_state(),
        "shape_check": {
            "checked": false,
            "shape_rule": SHAPE_RULE,
            "expected_shape": expected,
            "sample_shapes": sample_shapes,
            "generated_shape": Value::Null,
            "same_shape": false,
            "same_text": false,
            "skeleton_markdown": Value::Null,
            "skeleton_ast": [],
            "placeholder_inputs": {},
            "instance_checks": []
        },
        "derived_from": derived_from,
        "induction_digest": ""
    });
    let dg = compute_induction_digest(&d)?;
    d["induction_digest"] = json!(dg);
    if let Some(first) = validate(INDUCTION_SCHEMA, &d).first() {
        return Err(err("NF-IND-012", format!("induction-start 输出未过 nf-recipe-induction/1：{} @ {}", first.message, first.path), "$"));
    }
    Ok((0, d))
}

pub fn induction_decide(req: &Value) -> OpOutcome {
    let draft_in = need(req, "draft")?;
    if let Some(first) = validate(INDUCTION_SCHEMA, draft_in).first() {
        return Err(err("NF-IND-012", format!("induction 草案未过 nf-recipe-induction/1：{} @ {}", first.message, first.path), "$"));
    }
    let cid = req
        .get("cid")
        .and_then(Value::as_str)
        .filter(|x| !x.is_empty())
        .ok_or_else(|| err("NF-IND-001", "decide 需要候选 cid", "$.cid"))?
        .to_string();
    let action = req.get("action").and_then(Value::as_str).unwrap_or("accept");
    if !["accept", "reject", "edit", "propose"].contains(&action) {
        return Err(err("NF-IND-005", format!("未知候选动作 action={action:?}（accept/reject/edit/propose）"), "$.action"));
    }
    if s(draft_in, "state") == "stale" {
        return Err(err("NF-IND-008", "草案 state=stale：不能编辑；请重新 start 生成新草案", "$.state"));
    }
    let computed = compute_induction_digest(draft_in)?;
    if computed != s(draft_in, "induction_digest") {
        return Err(err(
            "NF-IND-008",
            format!("induction_digest 复算不符（存 {}，算 {computed}）：草案被手改，拒绝在其上编辑；请重新 start", s(draft_in, "induction_digest")),
            "$.induction_digest",
        ));
    }
    let mut cs: Vec<Value> = arr(draft_in, "candidates").to_vec();
    let idx = cs
        .iter()
        .position(|c| s(c, "cid") == cid)
        .ok_or_else(|| err("NF-IND-005", format!("候选不存在：{cid}（用 recipe induce show 看可用 cid）"), "$.cid"))?;
    let kind = s(&cs[idx], "kind").to_string();
    let old_prop = cs[idx].get("proposal").cloned().unwrap_or(Value::Null);
    match action {
        "accept" => {
            let is_edited = cs[idx]
                .get("original_proposal")
                .map(|o| o != &cs[idx]["proposal"])
                .unwrap_or(false);
            cs[idx]["status"] = json!(if is_edited { "edited" } else { "accepted" });
        }
        "reject" => {
            cs[idx]["status"] = json!("rejected");
        }
        "propose" => {
            cs[idx]["status"] = json!("proposed");
        }
        "edit" => {
            let newp = req
                .get("proposal")
                .filter(|x| x.is_object())
                .cloned()
                .ok_or_else(|| err("NF-IND-005", "edit 需要 proposal 对象（新值）", "$.proposal"))?;
            validate_proposal(&kind, &newp)
                .map_err(|m| err("NF-IND-005", format!("候选 {cid}（{kind}）的 edit proposal 不合法：{m}"), "$.proposal"))?;
            if kind == "slot" {
                let nm = s(&newp, "name").trim().to_string();
                let sidv = s(&newp, "slot_id").to_string();
                for (k, other) in cs.iter().enumerate() {
                    if k == idx || s(other, "kind") != "slot" || s(other, "status") == "rejected" {
                        continue;
                    }
                    let op = other.get("proposal").cloned().unwrap_or(Value::Null);
                    if s(&op, "name").trim() == nm {
                        return Err(err("NF-IND-005", format!("槽位名重复：{nm:?} 已被 {} 使用（slot 名必须唯一）", s(other, "cid")), "$.proposal.name"));
                    }
                    if s(&op, "slot_id") == sidv {
                        return Err(err("NF-IND-005", format!("slot_id 重复：{sidv} 已被 {} 使用", s(other, "cid")), "$.proposal.slot_id"));
                    }
                }
            }
            if cs[idx].get("original_proposal").is_none() {
                cs[idx]["original_proposal"] = old_prop.clone();
            }
            cs[idx]["proposal"] = newp.clone();
            let orig = cs[idx]["original_proposal"].clone();
            let mut diffs: Vec<Value> = Vec::new();
            diff_values(&orig, &newp, "", &mut diffs);
            cs[idx]["diff"] = json!(diffs);
            cs[idx]["status"] = json!(if diffs.is_empty() { "accepted" } else { "edited" });
        }
        _ => {}
    }
    let mut out = draft_in.clone();
    out["candidates"] = Value::Array(cs);
    out["state"] = json!("draft");
    out["draft"] = empty_draft_state();
    out["shape_check"] = reset_shape_check(&out);
    let dg = compute_induction_digest(&out)?;
    out["induction_digest"] = json!(dg);
    if let Some(first) = validate(INDUCTION_SCHEMA, &out).first() {
        return Err(err("NF-IND-012", format!("decide 输出未过 nf-recipe-induction/1：{} @ {}", first.message, first.path), "$"));
    }
    Ok((0, out))
}

pub fn induction_check_op(req: &Value) -> OpOutcome {
    let draft_in = need(req, "draft")?;
    let current = req.get("current_samples").and_then(Value::as_array).cloned();
    let template_override = req.get("template_text").and_then(Value::as_str);
    let outcome = check_internal(draft_in, current.as_ref(), template_override)?;
    Ok((0, json!({"report": outcome.report, "draft": outcome.draft})))
}

pub fn induction_show(req: &Value) -> OpOutcome {
    let root_s = req
        .get("root")
        .and_then(Value::as_str)
        .filter(|x| !x.is_empty())
        .ok_or_else(|| err("NF-IND-001", "induction-show 需要 root", "$.root"))?;
    let id = req.get("induction_id").and_then(Value::as_str).unwrap_or("");
    let ok_id = id.len() == 21 && id.starts_with("rind_") && id[5..].bytes().all(|b| b.is_ascii_hexdigit() && !b.is_ascii_uppercase());
    if !ok_id {
        return Err(err("NF-IND-011", format!("非法 induction_id：{id:?}（rind_<16 位小写 hex>）"), "$.induction_id"));
    }
    let root = PathBuf::from(root_s.replace('\\', "/"));
    let p = root.join("inductions").join(format!("{id}.json"));
    if !p.is_file() {
        return Err(err("NF-IND-011", format!("样例反推草案不存在：{id}（{}）", p.display()), "$.induction_id"));
    }
    let bytes = fs::read(&p).map_err(|e| err("NF-IND-011", format!("读取草案失败：{e}"), "$"))?;
    let v: Value = serde_json::from_slice(&bytes).map_err(|e| err("NF-IND-011", format!("草案不是合法 JSON：{e}"), "$"))?;
    if let Some(first) = validate(INDUCTION_SCHEMA, &v).first() {
        return Err(err("NF-IND-012", format!("草案未过 nf-recipe-induction/1：{} @ {}", first.message, first.path), "$"));
    }
    Ok((0, v))
}

fn path_of(root: &Path, rel: &str) -> PathBuf {
    root.join(rel.replace('/', std::path::MAIN_SEPARATOR_STR))
}

fn atomic_write_many(root: &Path, pending: &[(String, Vec<u8>)]) -> Result<(), CoreError> {
    let pid = std::process::id();
    let mut temps: Vec<(PathBuf, PathBuf)> = Vec::new();
    for (i, (rel, bytes)) in pending.iter().enumerate() {
        let target = path_of(root, rel);
        if let Some(parent) = target.parent() {
            fs::create_dir_all(parent).map_err(|e| err("NF-IND-010", format!("创建目录失败 {}：{e}", parent.display()), "$"))?;
        }
        let tmp = target.with_file_name(format!(".indtmp-{pid}-{i}"));
        if let Err(e) = fs::write(&tmp, bytes) {
            for (t, _) in &temps {
                let _ = fs::remove_file(t);
            }
            let _ = fs::remove_file(&tmp);
            return Err(err("NF-IND-010", format!("写临时文件失败 {}：{e}", tmp.display()), "$"));
        }
        temps.push((tmp, target));
    }
    let mut done: Vec<(PathBuf, Option<Vec<u8>>)> = Vec::new();
    for (tmp, target) in &temps {
        let prev = if target.exists() { Some(fs::read(target).unwrap_or_default()) } else { None };
        if let Err(e) = fs::rename(tmp, target) {
            for (t, _) in &temps {
                let _ = fs::remove_file(t);
            }
            for (t, p) in done.iter().rev() {
                match p {
                    Some(b) => {
                        let _ = fs::write(t, b);
                    }
                    None => {
                        let _ = fs::remove_file(t);
                    }
                }
            }
            return Err(err("NF-IND-010", format!("入库写盘失败，已回滚：{e}"), "$"));
        }
        done.push((target.clone(), prev));
    }
    Ok(())
}

pub fn induction_apply_op(req: &Value) -> OpOutcome {
    let root_s = req
        .get("root")
        .and_then(Value::as_str)
        .filter(|x| !x.is_empty())
        .ok_or_else(|| err("NF-IND-001", "induction-apply 需要 root", "$.root"))?;
    if req.get("confirm").and_then(Value::as_bool) != Some(true) {
        return Err(err(
            "NF-IND-009",
            "apply 需要显式 confirm（--confirm / params._meta.consent=true）才能写库；未确认不写任何文件",
            "$.confirm",
        ));
    }
    let draft_in = need(req, "draft")?;
    let current = req.get("current_samples").and_then(Value::as_array).cloned();
    let outcome = check_internal(draft_in, current.as_ref(), None)?;
    let report = &outcome.report;
    if report.get("ok").and_then(Value::as_bool) != Some(true) {
        let first = report["issues"].as_array().and_then(|a| a.first()).cloned().unwrap_or_else(|| json!({}));
        let c = s(&first, "code").to_string();
        let code = if c.starts_with("NF-IND-") {
            c
        } else if report["verdict"] == "stale" {
            "NF-IND-008".to_string()
        } else {
            "NF-IND-006".to_string()
        };
        return Err(CoreError::new(&code)
            .with_message(format!("样例反推校验未通过（verdict={}）：{}", s(report, "verdict"), s(&first, "message")))
            .at(s(&first, "path"))
            .with_fix(if s(&first, "fix").is_empty() { fix_of(&code) } else { s(&first, "fix").to_string() }));
    }
    let updated = outcome.draft.clone();
    let idig = s(&updated, "induction_digest").to_string();
    if let Some(exp) = req.get("expect_digest").and_then(Value::as_str) {
        if !exp.is_empty() && exp != idig {
            return Err(err(
                "NF-IND-009",
                format!("expect_digest={exp} 与当前 induction_digest={idig} 不符（草案已改或未重新 check）"),
                "$.expect_digest",
            ));
        }
    }
    let artifacts = outcome
        .artifacts
        .ok_or_else(|| err("NF-IND-010", "check 通过但没有生成产物（内部不一致）", "$"))?;
    let root = PathBuf::from(root_s.replace('\\', "/"));
    let md = fs::metadata(&root).map_err(|e| err("NF-IND-010", format!("root 不存在/不可读：{root_s}（{e}）"), "$.root"))?;
    if !md.is_dir() {
        return Err(err("NF-IND-010", format!("root 不是目录：{root_s}"), "$.root"));
    }
    let rind_id = s(&updated, "id").to_string();
    let mut applied = updated.clone();
    applied["state"] = json!("applied");
    if let Some(first) = validate(INDUCTION_SCHEMA, &applied).first() {
        return Err(err("NF-IND-012", format!("applied induction 未过 schema：{} @ {}", first.message, first.path), "$"));
    }
    let applied_bytes = canonical_bytes(&applied)?;
    let applied_rel = format!("inductions/applied/{}-{}.json", rind_id, &idig[..12]);
    let draft_rel = format!("inductions/{}.json", rind_id);
    let rid = s(&artifacts.recipe, "id").to_string();
    let sid = s(&artifacts.spec, "id").to_string();
    let gid = s(&artifacts.graph, "id").to_string();
    let tid = artifacts
        .template_doc
        .pointer("/manifest/id")
        .and_then(Value::as_str)
        .unwrap_or("")
        .to_string();
    let mut files: BTreeMap<String, Vec<u8>> = BTreeMap::new();
    files.insert(format!("recipes/{rid}.json"), canonical_bytes(&artifacts.recipe)?);
    files.insert(format!("specs/{sid}.json"), canonical_bytes(&artifacts.spec)?);
    files.insert(format!("graphs/{gid}.json"), canonical_bytes(&artifacts.graph)?);
    files.insert(format!("templates/{tid}.json"), canonical_bytes(&artifacts.template_doc)?);
    for (rel, bytes) in &artifacts.template_files {
        files.insert(format!("templates/{tid}/{rel}"), bytes.clone());
    }
    files.insert(applied_rel.clone(), applied_bytes.clone());
    files.insert(draft_rel.clone(), applied_bytes.clone());

    let mut pending: Vec<(String, Vec<u8>)> = Vec::new();
    let mut already_applied = false;
    for (rel, bytes) in &files {
        let p = path_of(&root, rel);
        if p.exists() {
            if p.is_dir() {
                return Err(err("NF-IND-009", format!("目标路径是目录，拒绝覆盖：{rel}"), "$.root"));
            }
            if rel == &draft_rel {
                if fs::read(&p).ok().as_deref() == Some(bytes.as_slice()) {
                    continue;
                }
                pending.push((rel.clone(), bytes.clone()));
                continue;
            }
            let cur = fs::read(&p).map_err(|e| err("NF-IND-010", format!("读取已有文件失败 {rel}：{e}"), "$.root"))?;
            if &cur != bytes {
                return Err(err("NF-IND-009", format!("目标库已存在不同内容，拒绝覆盖：{rel}（换候选选择/新草案得到新 id，不改旧对象）"), "$.root"));
            }
            if rel == &applied_rel {
                already_applied = true;
            }
        } else {
            pending.push((rel.clone(), bytes.clone()));
        }
    }
    atomic_write_many(&root, &pending)?;
    let template_tree = s(artifacts.template_doc.pointer("/hashes").unwrap_or(&Value::Null), "tree");
    let result = json!({
        "applied": true,
        "already_applied": already_applied,
        "induction_id": rind_id,
        "induction_digest": idig,
        "shape_check": applied["shape_check"].clone(),
        "recipe": {"id": rid, "version": "0.1.0", "digest": digest_value(&artifacts.recipe)?, "path": format!("recipes/{rid}.json")},
        "spec": {"id": sid, "version": "0.1.0", "digest": digest_value(&artifacts.spec)?, "path": format!("specs/{sid}.json")},
        "graph": {"id": gid, "version": "0.1.0", "digest": digest_value(&artifacts.graph)?, "path": format!("graphs/{gid}.json")},
        "template": {
            "id": tid, "version": "0.1.0", "digest": digest_value(&artifacts.template_doc)?,
            "path": format!("templates/{tid}.json"), "dir": format!("templates/{tid}"),
            "tree": template_tree, "count": artifacts.template_files.len(),
            "template_md": format!("templates/{tid}/template.md")
        },
        "paths": files.keys().cloned().collect::<Vec<_>>(),
        "induction_path": draft_rel,
        "applied_path": applied_rel,
        "root": root_s,
        "draft": applied
    });
    Ok((0, result))
}
