//! D2 全文检索地基：无外部依赖的纯内存检索。
//!
//! 为什么自己写而不用 crate：D2 的第一块地基要能在离线/无网络、无新依赖的约束下进核心；
//! 先把「确定性、可测试的检索语义」钉住，倒排索引/持久化索引留给后续轮次。
//!
//! 语义（与 Android 侧 `FindReplace` 的 AND 语义对齐）：
//! - 归一：Unicode 字母数字切词 + ASCII 小写；中文/日文按**二元组（bigram）**切，避免引入分词库；
//! - 命中：**所有查询词都出现**才算（AND），得分按出现次数累计，title 权重 2；
//! - snippet：取正文中首个查询词前后各 30 个字符；
//! - 空 query / 空 documents → 空 hits（不是错误）；limit 截断时 `truncated=true`、`total` 仍是真实命中数。

use crate::error::{CoreError, OpOutcome};
use crate::ops::{opt_str, usage};
use crate::schema::validate;
use serde_json::{json, Value};

const SNIPPET_RADIUS: usize = 30;
const TITLE_WEIGHT: u32 = 2;

/// 中文/日文字符（CJK 统一表意、扩展 A、假名、兼容表意）。
fn is_cjk(c: char) -> bool {
    matches!(
        c as u32,
        0x3040..=0x30FF | 0x3400..=0x4DBF | 0x4E00..=0x9FFF | 0xF900..=0xFAFF
    )
}

/// 归一字符序列：ASCII 小写、非 ASCII 原样。长度与输入字符数 1:1，便于 snippet 以字符下标回切。
fn norm_chars(s: &str) -> Vec<char> {
    s.chars()
        .map(|c| {
            if c.is_ascii() {
                c.to_ascii_lowercase()
            } else {
                c
            }
        })
        .collect()
}

fn is_word_char(c: char) -> bool {
    c.is_alphanumeric()
}

/// 切词：字母数字连续段；CJK 段按二元组展开（单字保留单字）。
fn tokens(text: &str) -> Vec<Vec<char>> {
    let chars = norm_chars(text);
    let mut words: Vec<Vec<char>> = Vec::new();
    let mut cur: Vec<char> = Vec::new();
    for c in chars {
        if is_word_char(c) {
            cur.push(c);
        } else if !cur.is_empty() {
            words.push(std::mem::take(&mut cur));
        }
    }
    if !cur.is_empty() {
        words.push(cur);
    }

    let mut out: Vec<Vec<char>> = Vec::new();
    for word in words {
        if word.iter().any(|c| is_cjk(*c)) {
            if word.len() == 1 {
                out.push(word);
            } else {
                for i in 0..word.len() - 1 {
                    out.push(vec![word[i], word[i + 1]]);
                }
            }
        } else {
            out.push(word);
        }
    }
    // 去重（保序）：同一查询词重复出现不应重复计权。
    let mut dedup: Vec<Vec<char>> = Vec::new();
    for t in out {
        if !dedup.contains(&t) {
            dedup.push(t);
        }
    }
    dedup
}

fn count_seq(hay: &[char], needle: &[char]) -> u32 {
    if needle.is_empty() || hay.len() < needle.len() {
        return 0;
    }
    let mut n = 0u32;
    let mut i = 0usize;
    while i + needle.len() <= hay.len() {
        if hay[i..i + needle.len()] == *needle {
            n += 1;
            i += needle.len();
        } else {
            i += 1;
        }
    }
    n
}

fn find_seq(hay: &[char], needle: &[char]) -> Option<usize> {
    if needle.is_empty() || hay.len() < needle.len() {
        return None;
    }
    (0..=hay.len() - needle.len()).find(|&i| hay[i..i + needle.len()] == *needle)
}

fn doc_field<'a>(doc: &'a Value, key: &str) -> Option<&'a str> {
    doc.get(key).and_then(|v| v.as_str())
}

fn snippet(text: &str, needle: &[char]) -> String {
    let chars: Vec<char> = text.chars().collect();
    let norm = norm_chars(text);
    let Some(pos) = find_seq(&norm, needle) else {
        let head: String = chars.iter().take(SNIPPET_RADIUS * 2).collect();
        return head;
    };
    let start = pos.saturating_sub(SNIPPET_RADIUS);
    let end = (pos + needle.len() + SNIPPET_RADIUS).min(chars.len());
    let mut out = String::new();
    if start > 0 {
        out.push('…');
    }
    out.extend(chars[start..end].iter());
    if end < chars.len() {
        out.push('…');
    }
    out
}

struct Hit {
    id: String,
    score: u32,
    snippet: String,
}

pub fn fulltext_search(req: &Value) -> OpOutcome {
    let query = opt_str(req, "query")?.unwrap_or("").to_string();
    let limit = req
        .get("limit")
        .and_then(|v| v.as_u64())
        .unwrap_or(50)
        .clamp(1, 200) as usize;
    let documents = match req.get("documents") {
        None | Some(Value::Null) => Vec::new(),
        Some(Value::Array(arr)) => arr.clone(),
        Some(_) => return Err(usage("documents 必须是数组")),
    };

    let query_tokens = tokens(&query);
    let mut hits: Vec<Hit> = Vec::new();

    if !query_tokens.is_empty() {
        for (index, doc) in documents.iter().enumerate() {
            let Value::Object(map) = doc else {
                return Err(usage(format!("documents[{index}] 必须是 object")));
            };
            if let Some(text) = map.get("text") {
                if !text.is_string() && !text.is_null() {
                    return Err(usage(format!("documents[{index}].text 必须是 string")));
                }
            }
            let id = doc_field(doc, "id")
                .map(|s| s.trim().to_string())
                .filter(|s| !s.is_empty())
                .ok_or_else(|| usage(format!("documents[{index}] 缺 id")))?;
            let title = doc_field(doc, "title").unwrap_or("");
            let text = doc_field(doc, "text").unwrap_or("");
            let title_norm = norm_chars(title);
            let text_norm = norm_chars(text);

            let mut score = 0u32;
            let mut matched_all = true;
            for token in &query_tokens {
                let in_title = count_seq(&title_norm, token);
                let in_text = count_seq(&text_norm, token);
                if in_title == 0 && in_text == 0 {
                    matched_all = false;
                    break;
                }
                score += in_title * TITLE_WEIGHT + in_text;
            }
            if !matched_all {
                continue;
            }
            let anchor = query_tokens
                .iter()
                .find(|t| find_seq(&text_norm, t).is_some())
                .cloned()
                .unwrap_or_else(|| query_tokens[0].clone());
            let snip = if text.is_empty() {
                snippet(title, &anchor)
            } else {
                snippet(text, &anchor)
            };
            hits.push(Hit {
                id,
                score: score.max(1),
                snippet: snip,
            });
        }
    }

    hits.sort_by(|a, b| b.score.cmp(&a.score).then_with(|| a.id.cmp(&b.id)));
    let total = hits.len();
    let truncated = total > limit;
    let kept: Vec<Value> = hits
        .into_iter()
        .take(limit)
        .map(|h| json!({"id": h.id, "score": h.score, "snippet": h.snippet}))
        .collect();

    let result = json!({
        "schema": "nf-search/1",
        "query": query,
        "hits": kept,
        "total": total,
        "truncated": truncated,
    });
    if let Some(issue) = validate("nf-search", &result).first() {
        return Err(CoreError::new("NF-E-002")
            .with_message(format!("检索结果不满足 nf-search/1: {}", issue.message))
            .at(issue.path.clone()));
    }
    Ok((0, result))
}
