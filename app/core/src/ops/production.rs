//! 生产线 op：大纲建议、变体、系列计划、质量建议、阅读模型、三路合并。
//!
//! 全部确定性：不联网、不调模型、不读时钟；同输入同字节。AI 只经
//! `nf-suggestion/1` + `suggestion-apply` 落盘，这一层只做结构变换与规则检查。

use crate::canonical::digest_value;
use crate::error::{CoreError, OpOutcome};
use crate::ops::{ensure_out_dir, opt_str, req_str, req_value, usage};
use crate::schema::validate;
use serde_json::{json, Map, Value};
use std::collections::{BTreeMap, BTreeSet};

fn fail_schema(name: &str, label: &str, value: &Value) -> Option<CoreError> {
    validate(name, value).first().map(|issue| {
        CoreError::new("NF-E-002")
            .with_message(format!("{label} 不满足 {name}/1: {}", issue.message))
            .at(issue.path.clone())
    })
}

fn checked_draft(req: &Value, key: &str) -> Result<Value, CoreError> {
    let draft = req_value(req, key)?;
    if let Some(err) = fail_schema("nf-draft", "草稿", draft) {
        return Err(err);
    }
    Ok(draft.clone())
}

fn blocks_of(draft: &Value) -> Result<Vec<Value>, CoreError> {
    draft
        .get("blocks")
        .and_then(|v| v.as_array())
        .cloned()
        .ok_or_else(|| usage("draft.blocks 必须是数组"))
}

fn block_id(b: &Value) -> &str {
    b.get("id").and_then(|v| v.as_str()).unwrap_or("")
}

fn block_text(b: &Value) -> &str {
    b.get("text").and_then(|v| v.as_str()).unwrap_or("")
}

fn block_type(b: &Value) -> &str {
    b.get("type")
        .and_then(|v| v.as_str())
        .unwrap_or("paragraph")
}

fn block_level(b: &Value) -> usize {
    b.get("level")
        .and_then(|v| v.as_u64())
        .map(|v| (v as usize).clamp(1, 6))
        .unwrap_or_else(|| heading_level(block_text(b)))
}

fn chars(s: &str) -> usize {
    s.chars().count()
}

fn heading_level(text: &str) -> usize {
    let n = text.chars().take_while(|c| *c == '#').count();
    n.clamp(1, 6)
}

fn clean_heading(text: &str) -> String {
    let t = text.trim().trim_start_matches('#').trim();
    if t.is_empty() {
        "未命名章节".to_string()
    } else {
        t.to_string()
    }
}

fn clamp_chars(s: &str, max: usize) -> String {
    if chars(s) <= max {
        return s.to_string();
    }
    let mut out: String = s.chars().take(max).collect();
    out.push('…');
    out
}

fn split_sentences(text: &str) -> Vec<String> {
    let mut out = Vec::new();
    let mut cur = String::new();
    for ch in text.chars() {
        if ch == '\n' {
            let t = cur.trim();
            if !t.is_empty() {
                out.push(t.to_string());
            }
            cur.clear();
            continue;
        }
        cur.push(ch);
        if matches!(ch, '。' | '！' | '？' | '；' | '!' | '?') {
            let t = cur.trim();
            if !t.is_empty() {
                out.push(t.to_string());
            }
            cur.clear();
        }
    }
    let t = cur.trim();
    if !t.is_empty() {
        out.push(t.to_string());
    }
    out
}

fn first_sentence(text: &str, max: usize) -> String {
    split_sentences(text)
        .into_iter()
        .next()
        .map(|s| clamp_chars(&s, max))
        .unwrap_or_default()
}

fn normalize(text: &str) -> String {
    text.chars()
        .filter(|c| c.is_alphanumeric())
        .flat_map(|c| c.to_lowercase())
        .collect()
}

fn same(a: &Value, b: &Value) -> Result<bool, CoreError> {
    Ok(digest_value(a)? == digest_value(b)?)
}

fn redigest(obj: &mut Value) -> Result<(), CoreError> {
    if let Some(m) = obj.as_object_mut() {
        m.remove("digest");
    }
    let digest = digest_value(obj)?;
    obj["digest"] = json!(digest);
    Ok(())
}

fn digest12(seed: &Value) -> Result<String, CoreError> {
    let digest = digest_value(seed)?;
    Ok(digest[..12].to_string())
}

fn issue(code: &str, severity: &str, kind: &str, block_id: Option<&str>, message: String) -> Value {
    let mut obj = Map::new();
    obj.insert("code".into(), json!(code));
    obj.insert("severity".into(), json!(severity));
    obj.insert("kind".into(), json!(kind));
    if let Some(id) = block_id {
        obj.insert("block_id".into(), json!(id));
    }
    obj.insert("message".into(), json!(message));
    Value::Object(obj)
}

/// 规则型大纲建议：有标题按标题分节，无标题按段落聚类。不调模型。
pub fn outline_suggest(req: &Value) -> OpOutcome {
    let draft = checked_draft(req, "draft")?;
    let max = req
        .get("max_sections")
        .and_then(|v| v.as_u64())
        .unwrap_or(8)
        .clamp(1, 20) as usize;
    let blocks = blocks_of(&draft)?;
    let mut items: Vec<Value> = Vec::new();

    let first_heading = blocks.iter().position(|b| block_type(b) == "heading");
    match first_heading {
        Some(h) => {
            let preamble_chars: usize = blocks[..h].iter().map(|b| chars(block_text(b))).sum();
            if preamble_chars > 0 {
                items.push(json!({
                    "id": "o_01".to_string(),
                    "title": "开篇",
                    "level": 1,
                    "block_ids": blocks[..h].iter().map(block_id).collect::<Vec<_>>(),
                    "words": preamble_chars as u64,
                }));
            }
            for (i, b) in blocks.iter().enumerate().skip(h) {
                if block_type(b) != "heading" {
                    continue;
                }
                let end = blocks[i + 1..]
                    .iter()
                    .position(|x| block_type(x) == "heading")
                    .map(|p| p + i + 1)
                    .unwrap_or(blocks.len());
                let segment = &blocks[i..end];
                let words: usize = segment.iter().map(|x| chars(block_text(x))).sum();
                items.push(json!({
                    "id": format!("o_{:02}", items.len() + 1),
                    "title": clamp_chars(&clean_heading(block_text(b)), 60),
                    "level": block_level(b).min(6) as u64,
                    "block_ids": segment.iter().map(block_id).collect::<Vec<_>>(),
                    "words": words as u64,
                }));
            }
        }
        None => {
            let total: usize = blocks.iter().map(|b| chars(block_text(b))).sum();
            let target = (total / max).max(120);
            let mut cur: Vec<&Value> = Vec::new();
            let mut cur_chars = 0usize;
            for b in &blocks {
                let c = chars(block_text(b));
                if !cur.is_empty() && cur_chars + c > target && items.len() + 1 < max {
                    push_cluster(&mut items, &mut cur, &mut cur_chars);
                }
                cur.push(b);
                cur_chars += c;
            }
            push_cluster(&mut items, &mut cur, &mut cur_chars);
            if items.is_empty() {
                items.push(json!({
                    "id": "o_01",
                    "title": clamp_chars(&clean_heading(&draft_title(&draft)), 60),
                    "level": 1,
                    "block_ids": blocks.iter().map(block_id).collect::<Vec<_>>(),
                    "words": total as u64,
                }));
            }
        }
    }

    // 超出上限的段落并进已有的节，保证覆盖率 100%。
    if items.len() > max && max >= 2 {
        let extra: Vec<Value> = items.split_off(max - 1);
        let mut ids: Vec<Value> = Vec::new();
        let mut words = 0u64;
        for it in &extra {
            if let Some(arr) = it.get("block_ids").and_then(|v| v.as_array()) {
                ids.extend(arr.iter().cloned());
            }
            words += it.get("words").and_then(|v| v.as_u64()).unwrap_or(0);
        }
        if let Some(last) = items.last_mut() {
            if let Some(arr) = last.get_mut("block_ids").and_then(|v| v.as_array_mut()) {
                arr.extend(ids);
            }
            last["words"] = json!(last.get("words").and_then(|v| v.as_u64()).unwrap_or(0) + words);
        }
    } else if items.len() > 1 && max == 1 {
        let mut all_ids: Vec<Value> = Vec::new();
        let mut words = 0u64;
        for it in &items {
            if let Some(arr) = it.get("block_ids").and_then(|v| v.as_array()) {
                all_ids.extend(arr.iter().cloned());
            }
            words += it.get("words").and_then(|v| v.as_u64()).unwrap_or(0);
        }
        let first = items.remove(0);
        let mut only = first;
        only["block_ids"] = Value::Array(all_ids);
        only["words"] = json!(words);
        items = vec![only];
    }

    let covered: usize = items
        .iter()
        .map(|it| {
            it.get("block_ids")
                .and_then(|v| v.as_array())
                .map(|a| a.len())
                .unwrap_or(0)
        })
        .sum();
    let total_blocks = blocks.len();
    let percent = if total_blocks == 0 {
        0
    } else {
        covered * 100 / total_blocks
    };
    Ok((
        0,
        json!({
            "schema": "nf-outline-suggest/1",
            "source": "rules",
            "outline": items,
            "coverage": {"blocks": total_blocks, "covered": covered, "percent": percent},
            "max_sections": max,
        }),
    ))
}

fn draft_title(draft: &Value) -> String {
    draft
        .get("title")
        .and_then(|v| v.as_str())
        .filter(|s| !s.trim().is_empty())
        .unwrap_or("草稿")
        .to_string()
}

fn push_cluster(items: &mut Vec<Value>, cur: &mut Vec<&Value>, cur_chars: &mut usize) {
    if cur.is_empty() {
        return;
    }
    let words = *cur_chars as u64;
    let title = first_sentence(block_text(cur[0]), 18);
    let title = if title.is_empty() {
        format!("第 {} 节", items.len() + 1)
    } else {
        title
    };
    items.push(json!({
        "id": format!("o_{:02}", items.len() + 1),
        "title": title,
        "level": 1,
        "block_ids": cur.iter().map(|b| block_id(b).to_string()).collect::<Vec<_>>(),
        "words": words,
    }));
    cur.clear();
    *cur_chars = 0;
}

const FORM_KINDS: [&str; 6] = ["summary", "qa", "cards", "report", "outline", "long"];

fn parse_forms(req: &Value) -> Result<Vec<String>, CoreError> {
    let mut forms: Vec<String> = Vec::new();
    match req.get("forms") {
        None | Some(Value::Null) => {
            forms.push("summary".into());
            forms.push("qa".into());
            forms.push("cards".into());
        }
        Some(Value::Array(arr)) => {
            for v in arr {
                let kind = match v {
                    Value::String(s) => s.clone(),
                    Value::Object(m) => m
                        .get("kind")
                        .and_then(|x| x.as_str())
                        .map(|s| s.to_string())
                        .ok_or_else(|| usage("forms[] 对象需要 kind"))?,
                    _ => return Err(usage("forms[] 只能是字符串或 {kind} 对象")),
                };
                if !FORM_KINDS.contains(&kind.as_str()) {
                    return Err(usage(format!(
                        "未知变体形态 {kind}（{}）",
                        FORM_KINDS.join("/")
                    )));
                }
                if !forms.contains(&kind) {
                    forms.push(kind);
                }
            }
        }
        Some(_) => return Err(usage("forms 必须是数组")),
    }
    if forms.is_empty() {
        return Err(usage("forms 不能为空"));
    }
    if forms.len() > FORM_KINDS.len() {
        return Err(usage("forms 超过 6 种"));
    }
    Ok(forms)
}

fn heading_blocks(blocks: &[Value]) -> Vec<Value> {
    blocks
        .iter()
        .filter(|b| block_type(b) == "heading")
        .cloned()
        .collect()
}

fn section_text(blocks: &[Value], heading_pos: usize) -> String {
    let end = blocks[heading_pos + 1..]
        .iter()
        .position(|x| block_type(x) == "heading")
        .map(|p| p + heading_pos + 1)
        .unwrap_or(blocks.len());
    blocks[heading_pos + 1..end]
        .iter()
        .map(block_text)
        .filter(|t| !t.trim().is_empty())
        .collect::<Vec<_>>()
        .join(" ")
}

fn form_blocks(kind: &str, blocks: &[Value], draft: &Value) -> Vec<Value> {
    let mut out: Vec<Value> = Vec::new();
    let mut n = 0usize;
    let mut push = |out: &mut Vec<Value>, ty: &str, text: String, level: Option<usize>| {
        n += 1;
        let mut m = Map::new();
        m.insert("id".into(), json!(format!("b_v{:02}", n)));
        m.insert("type".into(), json!(ty));
        m.insert("text".into(), json!(text));
        if let Some(lv) = level {
            m.insert("level".into(), json!(lv));
        }
        out.push(Value::Object(m));
    };

    match kind {
        "summary" => {
            push(&mut out, "heading", "摘要".into(), Some(2));
            let mut taken = 0usize;
            for b in blocks.iter() {
                if block_type(b) != "heading" && !block_text(b).trim().is_empty() {
                    let s = first_sentence(block_text(b), 80);
                    if !s.is_empty() {
                        push(&mut out, "paragraph", s, None);
                        taken += 1;
                        if taken >= 6 {
                            break;
                        }
                    }
                }
            }
        }
        "qa" => {
            push(&mut out, "heading", "问答".into(), Some(2));
            let heads: Vec<usize> = blocks
                .iter()
                .enumerate()
                .filter(|(_, b)| block_type(b) == "heading")
                .map(|(i, _)| i)
                .collect();
            let mut pairs = 0usize;
            if heads.is_empty() {
                for b in blocks {
                    if block_type(b) == "heading" || block_text(b).trim().is_empty() {
                        continue;
                    }
                    let s = first_sentence(block_text(b), 60);
                    if s.is_empty() {
                        continue;
                    }
                    push(&mut out, "paragraph", format!("Q：{s}"), None);
                    push(
                        &mut out,
                        "paragraph",
                        format!("A：{}", clamp_chars(block_text(b), 160)),
                        None,
                    );
                    pairs += 1;
                    if pairs >= 6 {
                        break;
                    }
                }
            } else {
                for h in heads {
                    let q = clean_heading(block_text(&blocks[h]));
                    let a = clamp_chars(&section_text(blocks, h), 160);
                    if a.trim().is_empty() {
                        continue;
                    }
                    push(&mut out, "paragraph", format!("Q：{q}"), None);
                    push(&mut out, "paragraph", format!("A：{a}"), None);
                    pairs += 1;
                    if pairs >= 8 {
                        break;
                    }
                }
            }
        }
        "cards" => {
            push(&mut out, "heading", "卡片".into(), Some(2));
            let mut count = 0usize;
            'outer: for b in blocks {
                if block_type(b) == "heading" || block_text(b).trim().is_empty() {
                    continue;
                }
                for s in split_sentences(block_text(b)) {
                    let card = clamp_chars(&s, 80);
                    if card.is_empty() {
                        continue;
                    }
                    push(&mut out, "paragraph", card, None);
                    count += 1;
                    if count >= 12 {
                        break 'outer;
                    }
                }
            }
            if count == 0 {
                push(
                    &mut out,
                    "paragraph",
                    clamp_chars(block_text(&blocks[0]), 80),
                    None,
                );
            }
        }
        "report" => {
            push(&mut out, "heading", "报告".into(), Some(1));
            push(&mut out, "heading", "摘要".into(), Some(2));
            let mut summary = Vec::new();
            for b in blocks {
                if block_type(b) == "heading" || block_text(b).trim().is_empty() {
                    continue;
                }
                summary.push(first_sentence(block_text(b), 80));
                if summary.len() >= 3 {
                    break;
                }
            }
            push(&mut out, "paragraph", summary.join(" "), None);
            push(&mut out, "heading", "要点".into(), Some(2));
            let mut bullets: Vec<String> = Vec::new();
            for b in blocks {
                if block_type(b) != "heading" && !block_text(b).trim().is_empty() {
                    let s = first_sentence(block_text(b), 60);
                    if !s.is_empty() {
                        bullets.push(format!("- {s}"));
                    }
                }
                if bullets.len() >= 6 {
                    break;
                }
            }
            push(&mut out, "list", bullets.join("\n"), None);
            push(&mut out, "heading", "详情".into(), Some(2));
            for b in heading_blocks(blocks) {
                push(&mut out, "heading", clean_heading(block_text(&b)), Some(3));
                let pos = blocks
                    .iter()
                    .position(|x| block_id(x) == block_id(&b))
                    .unwrap_or(0);
                let a = clamp_chars(&section_text(blocks, pos), 160);
                if !a.trim().is_empty() {
                    push(&mut out, "paragraph", a, None);
                }
            }
        }
        "outline" => {
            push(&mut out, "heading", "大纲".into(), Some(2));
            let heads = heading_blocks(blocks);
            let mut lines: Vec<String> = Vec::new();
            if heads.is_empty() {
                for (i, b) in blocks.iter().enumerate() {
                    let s = first_sentence(block_text(b), 24);
                    if !s.is_empty() {
                        lines.push(format!("- {}. {s}", i + 1));
                    }
                }
            } else {
                for (i, h) in heads.iter().enumerate() {
                    lines.push(format!(
                        "{}- {}",
                        "  ".repeat(block_level(h).saturating_sub(1)),
                        clean_heading(block_text(h))
                    ));
                    let _ = i;
                }
            }
            push(&mut out, "list", lines.join("\n"), None);
        }
        "long" => {
            for b in blocks {
                out.push(b.clone());
            }
        }
        other => {
            // parse_forms 已挡；防御性兜底保留原文，避免静默丢内容。
            push(&mut out, "paragraph", format!("未知形态 {other}"), None);
        }
    }
    let _ = draft;
    out
}

fn form_title(kind: &str, draft: &Value) -> String {
    let label = match kind {
        "summary" => "摘要",
        "qa" => "问答",
        "cards" => "卡片",
        "report" => "报告",
        "outline" => "大纲",
        "long" => "长文",
        other => other,
    };
    format!("{}·{}", draft_title(draft), label)
}

/// 一份底稿 → 多种结构形态；纯结构变换，不重复生成。
pub fn variant_build(req: &Value) -> OpOutcome {
    let draft = checked_draft(req, "draft")?;
    let forms = parse_forms(req)?;
    let blocks = blocks_of(&draft)?;
    let base_digest = draft
        .get("digest")
        .and_then(|v| v.as_str())
        .ok_or_else(|| usage("draft.digest 缺失"))?
        .to_string();

    let mut variants: Vec<Value> = Vec::new();
    for (i, kind) in forms.iter().enumerate() {
        let vblocks = form_blocks(kind, &blocks, &draft);
        if vblocks.is_empty() {
            return Err(usage(format!("形态 {kind} 生成了空块集")));
        }
        let vdigest = digest_value(&Value::Array(vblocks.clone()))?;
        let vchars: usize = vblocks.iter().map(|b| chars(block_text(b))).sum();
        variants.push(json!({
            "id": format!("var_{:02}", i + 1),
            "kind": kind,
            "title": form_title(kind, &draft),
            "blocks": vblocks,
            "digest": vdigest,
            "chars": vchars as u64,
        }));
    }
    let seed = json!({"base": base_digest, "forms": forms});
    let id = format!("v_{}", digest12(&seed)?);
    let mut out = json!({
        "schema": "nf-variant/1",
        "id": id,
        "base_draft": draft.get("id").cloned().unwrap_or(json!("d_00")),
        "base_digest": base_digest,
        "variants": variants,
    });
    redigest(&mut out)?;
    if let Some(err) = fail_schema("nf-variant", "变体集", &out) {
        return Err(err);
    }
    Ok((0, out))
}

/// 三路块级合并：改动可判定就自动合并，冲突显式列出（默认保留 ours）。
pub fn draft_merge(req: &Value) -> OpOutcome {
    let base = checked_draft(req, "base")?;
    let ours = checked_draft(req, "ours")?;
    let theirs = checked_draft(req, "theirs")?;

    let base_blocks = blocks_of(&base)?;
    let ours_blocks = blocks_of(&ours)?;
    let theirs_blocks = blocks_of(&theirs)?;

    let index = |blocks: &[Value]| -> BTreeMap<String, Value> {
        blocks
            .iter()
            .map(|b| (block_id(b).to_string(), b.clone()))
            .collect()
    };
    let bmap = index(&base_blocks);
    let omap = index(&ours_blocks);
    let tmap = index(&theirs_blocks);

    let mut conflicts: Vec<Value> = Vec::new();
    let mut out_blocks: Vec<Value> = Vec::new();
    let mut used: BTreeSet<String> = BTreeSet::new();
    let mut stats = Map::new();
    let mut from_theirs = 0u64;

    for ob in &ours_blocks {
        let id = block_id(ob).to_string();
        if !used.insert(id.clone()) {
            continue;
        }
        match (bmap.get(&id), tmap.get(&id)) {
            (Some(b), None) => {
                if same(ob, b)? {
                    // theirs 删除、ours 未动 → 接受删除
                    continue;
                }
                conflicts.push(json!({
                    "block_id": id, "kind": "modify-delete",
                    "ours": ob, "theirs": Value::Null,
                }));
                out_blocks.push(ob.clone());
            }
            (None, Some(t)) => {
                if same(ob, t)? {
                    out_blocks.push(ob.clone());
                } else {
                    conflicts.push(json!({
                        "block_id": id, "kind": "both-added",
                        "ours": ob, "theirs": t,
                    }));
                    out_blocks.push(ob.clone());
                }
            }
            (Some(b), Some(t)) => {
                if same(ob, b)? {
                    out_blocks.push(t.clone());
                    from_theirs += 1;
                } else if same(t, b)? || same(ob, t)? {
                    out_blocks.push(ob.clone());
                } else {
                    conflicts.push(json!({
                        "block_id": id, "kind": "both-changed",
                        "base": b, "ours": ob, "theirs": t,
                    }));
                    out_blocks.push(ob.clone());
                }
            }
            (None, None) => {
                out_blocks.push(ob.clone());
            }
        }
    }

    // theirs 独有：新增的插入（尽量跟随 theirs 顺序），ours 删掉的不复活。
    for tb in &theirs_blocks {
        let id = block_id(tb).to_string();
        if used.contains(&id) {
            continue;
        }
        if omap.contains_key(&id) {
            continue;
        }
        if let Some(b) = bmap.get(&id) {
            if !same(tb, b)? {
                conflicts.push(json!({
                    "block_id": id, "kind": "delete-modify",
                    "base": b, "ours": Value::Null, "theirs": tb,
                }));
            }
            // ours 的删除优先；不再插入。
            used.insert(id);
            continue;
        }
        // 真正的新块：插在前一个 theirs 块之后。
        let mut insert_at = out_blocks.len();
        if let Some(pos) = theirs_blocks.iter().position(|x| block_id(x) == id) {
            for prev in theirs_blocks[..pos].iter().rev() {
                if let Some(idx) = out_blocks
                    .iter()
                    .position(|x| block_id(x) == block_id(prev))
                {
                    insert_at = idx + 1;
                    break;
                }
            }
        }
        let insert_at = insert_at.min(out_blocks.len());
        out_blocks.insert(insert_at, tb.clone());
        used.insert(id);
        from_theirs += 1;
    }

    if out_blocks.is_empty() {
        return Err(usage("合并结果为空块集（三方都删光了）"));
    }

    stats.insert("blocks".into(), json!(out_blocks.len() as u64));
    stats.insert("conflicts".into(), json!(conflicts.len() as u64));
    stats.insert("adopted_from_theirs".into(), json!(from_theirs));
    stats.insert(
        "kept_from_ours".into(),
        json!(out_blocks.len() as u64 - from_theirs),
    );

    let mut merged = ours.clone();
    merged["blocks"] = Value::Array(out_blocks);
    let seed = json!({
        "ours": ours.get("digest").cloned().unwrap_or(Value::Null),
        "theirs": theirs.get("digest").cloned().unwrap_or(Value::Null),
        "blocks": merged["blocks"].clone(),
    });
    merged["id"] = json!(format!("d_{}", digest12(&seed)?));
    merged["versions"] = json!([]);
    merged.as_object_mut().map(|m| m.remove("digest"));
    let digest = digest_value(&merged)?;
    merged["digest"] = json!(digest);
    if let Some(err) = fail_schema("nf-draft", "合并草稿", &merged) {
        return Err(err);
    }

    Ok((
        0,
        json!({
            "schema": "nf-draft-merge/1",
            "draft": merged,
            "conflicts": conflicts,
            "stats": Value::Object(stats),
        }),
    ))
}

/// 规则型质量建议：可读性/重复/术语/结构；只提示，blocking 恒 false。
pub fn quality_lite(req: &Value) -> OpOutcome {
    let draft = checked_draft(req, "draft")?;
    let style = match req.get("style") {
        None | Some(Value::Null) => None,
        Some(v @ Value::Object(_)) => {
            if let Some(err) = fail_schema("nf-style", "风格档案", v) {
                return Err(err);
            }
            Some(v.clone())
        }
        Some(_) => return Err(usage("style 必须是 object")),
    };
    let blocks = blocks_of(&draft)?;
    let mut issues: Vec<Value> = Vec::new();
    let mut seen: BTreeMap<String, String> = BTreeMap::new();
    let mut prev_level = 0usize;
    let max_sentence = style
        .as_ref()
        .and_then(|s| s.get("sentence_length"))
        .and_then(|s| s.get("max"))
        .and_then(|v| v.as_u64())
        .unwrap_or(60)
        .clamp(10, 200) as usize;

    for b in &blocks {
        let t = block_text(b).trim();
        let id = block_id(b).to_string();
        if block_type(b) == "heading" {
            let lv = block_level(b);
            if prev_level > 0 && lv > prev_level + 1 {
                issues.push(issue(
                    "QL-005",
                    "warn",
                    "structure",
                    Some(id.as_str()),
                    format!("标题层级从 {prev_level} 跳到 {lv}，中间缺一级。"),
                ));
            }
            prev_level = lv;
            continue;
        }
        if t.is_empty() {
            continue;
        }
        for s in split_sentences(t) {
            let n = chars(&s);
            if n > max_sentence {
                issues.push(issue(
                    "QL-001",
                    "warn",
                    "readability",
                    Some(id.as_str()),
                    format!("句子偏长（{n} 字，上限 {max_sentence}），建议拆成两句。"),
                ));
            }
        }
        let norm = normalize(t);
        if chars(&norm) >= 20 {
            match seen.get(&norm) {
                Some(first) => issues.push(issue(
                    "QL-002",
                    "warn",
                    "duplicate",
                    Some(id.as_str()),
                    format!("与块 {first} 内容重复，建议删并或改写。"),
                )),
                None => {
                    seen.insert(norm, id.clone());
                }
            }
        }
        if let Some(style) = &style {
            if let Some(banned) = style.get("banned").and_then(|v| v.as_array()) {
                for w in banned.iter().filter_map(|v| v.as_str()) {
                    if !w.is_empty() && t.contains(w) {
                        issues.push(issue(
                            "QL-003",
                            "warn",
                            "style",
                            Some(id.as_str()),
                            format!("出现禁词「{w}」。"),
                        ));
                    }
                }
            }
            if let Some(glossary) = style.get("glossary").and_then(|v| v.as_array()) {
                for entry in glossary {
                    let term = entry.get("term").and_then(|v| v.as_str()).unwrap_or("");
                    if term.is_empty() {
                        continue;
                    }
                    if let Some(aliases) = entry.get("aliases").and_then(|v| v.as_array()) {
                        for alias in aliases.iter().filter_map(|v| v.as_str()) {
                            if !alias.is_empty() && t.contains(alias) {
                                issues.push(issue(
                                    "QL-004",
                                    "warn",
                                    "term",
                                    Some(id.as_str()),
                                    format!("术语不一致：出现「{alias}」，建议统一为「{term}」。"),
                                ));
                            }
                        }
                    }
                }
            }
        }
    }

    let mut counts = Map::new();
    let mut n_err = 0u64;
    let mut n_warn = 0u64;
    let mut n_info = 0u64;
    for i in &issues {
        match i.get("severity").and_then(|v| v.as_str()) {
            Some("error") => n_err += 1,
            Some("info") => n_info += 1,
            _ => n_warn += 1,
        }
    }
    counts.insert("error".into(), json!(n_err));
    counts.insert("warn".into(), json!(n_warn));
    counts.insert("info".into(), json!(n_info));

    let out = json!({
        "schema": "nf-quality-lite/1",
        "issues": issues,
        "counts": Value::Object(counts),
        "blocking": false,
    });
    if let Some(err) = fail_schema("nf-quality-lite", "质量建议", &out) {
        return Err(err);
    }
    Ok((0, out))
}

/// 草稿 → 只读阅读模型（目录 + 块 + 统计）。
pub fn reader_render(req: &Value) -> OpOutcome {
    let draft = checked_draft(req, "draft")?;
    let blocks = blocks_of(&draft)?;
    let mut toc: Vec<Value> = Vec::new();
    for (i, b) in blocks.iter().enumerate() {
        if block_type(b) != "heading" {
            continue;
        }
        toc.push(json!({
            "id": format!("t_{:02}", toc.len() + 1),
            "title": clamp_chars(&clean_heading(block_text(b)), 80),
            "level": block_level(b) as u64,
            "block_id": block_id(b),
            "index": i as u64,
        }));
    }
    let total_chars: usize = blocks.iter().map(|b| chars(block_text(b))).sum();
    let headings = toc.len();
    let reading_minutes = ((total_chars + 499) / 500).max(1);
    let out = json!({
        "schema": "nf-reader/1",
        "draft_id": draft.get("id").cloned().unwrap_or(json!("d_00")),
        "title": draft_title(&draft),
        "lang": draft.get("lang").cloned().unwrap_or(json!("zh")),
        "toc": toc,
        "blocks": blocks,
        "stats": {
            "blocks": blocks.len() as u64,
            "chars": total_chars as u64,
            "headings": headings as u64,
            "reading_minutes": reading_minutes as u64,
        },
    });
    if let Some(err) = fail_schema("nf-reader", "阅读模型", &out) {
        return Err(err);
    }
    Ok((0, out))
}

/// 配方 + 输入列表 → 系列与排队任务（不执行）。
pub fn series_plan(req: &Value) -> OpOutcome {
    let inputs = req_value(req, "inputs")?;
    let arr = inputs
        .as_array()
        .ok_or_else(|| usage("inputs 必须是数组"))?;
    if arr.is_empty() {
        return Err(usage("inputs 不能为空"));
    }
    if arr.len() > 1000 {
        return Err(usage("inputs 超过 1000 条"));
    }
    let title = opt_str(req, "title")?.unwrap_or("系列").to_string();
    let recipe_id = opt_str(req, "recipe_id")?.map(|s| s.to_string());
    let preset = opt_str(req, "output_preset")?
        .unwrap_or("longform")
        .to_string();

    let mut inputs_out: Vec<Value> = Vec::new();
    let mut jobs: Vec<Value> = Vec::new();
    for (i, raw) in arr.iter().enumerate() {
        let (label, values) = match raw {
            Value::String(s) => (s.trim().to_string(), None),
            Value::Object(m) => {
                let label = m
                    .get("label")
                    .and_then(|v| v.as_str())
                    .or_else(|| m.get("id").and_then(|v| v.as_str()))
                    .map(|s| s.trim().to_string())
                    .unwrap_or_else(|| format!("第 {} 项", i + 1));
                let values = match m.get("values") {
                    None | Some(Value::Null) => None,
                    Some(Value::Object(vm)) => {
                        for (_, v) in vm {
                            if !v.is_string() {
                                return Err(usage("inputs[].values 的值必须是字符串"));
                            }
                        }
                        Some(Value::Object(vm.clone()))
                    }
                    Some(_) => return Err(usage("inputs[].values 必须是 object")),
                };
                (label, values)
            }
            _ => return Err(usage("inputs[] 只能是字符串或对象")),
        };
        if label.is_empty() {
            return Err(usage(format!("inputs[{i}] 的 label 不能为空")));
        }
        let iid = format!("i_{:02}", i + 1);
        let jid = format!("j_{:02}", i + 1);
        let mut input = Map::new();
        input.insert("id".into(), json!(iid));
        input.insert("label".into(), json!(label));
        if let Some(values) = values {
            input.insert("values".into(), values);
        }
        inputs_out.push(Value::Object(input));
        jobs.push(json!({
            "id": jid,
            "kind": "series_item",
            "state": "queued",
            "progress": 0,
            "attempts": 0,
            "input_ref": iid,
            "artifacts": [],
        }));
    }

    let seed = json!({"title": title, "recipe_id": recipe_id, "inputs": inputs_out});
    let id = format!("s_{}", digest12(&seed)?);
    let mut out = json!({
        "schema": "nf-series/1",
        "id": id,
        "title": title,
        "output_preset": preset,
        "inputs": inputs_out,
        "jobs": jobs,
    });
    if let Some(rid) = recipe_id {
        out["recipe_id"] = json!(rid);
    }
    redigest(&mut out)?;
    if let Some(err) = fail_schema("nf-series", "系列", &out) {
        return Err(err);
    }
    Ok((0, out))
}

/// 应用大纲：按 outline 顺序重排块并把 outline 写进草稿；digest 重算。
/// 只引用块，不改块内容；块集合必须存在且不被重复引用。
pub fn outline_apply(req: &Value) -> OpOutcome {
    let mut draft = checked_draft(req, "draft")?;
    let outline = req_value(req, "outline")?
        .as_array()
        .ok_or_else(|| usage("outline 必须是数组"))?;
    if outline.is_empty() {
        return Err(usage("outline 不能为空"));
    }
    let reorder = match req.get("reorder") {
        None | Some(Value::Null) => true,
        Some(Value::Bool(b)) => *b,
        Some(_) => return Err(usage("reorder 必须是 bool")),
    };
    let blocks = blocks_of(&draft)?;
    let by_id: BTreeMap<String, Value> = blocks
        .iter()
        .map(|b| (block_id(b).to_string(), b.clone()))
        .collect();

    let mut seen: BTreeSet<String> = BTreeSet::new();
    let mut ordered: Vec<Value> = Vec::new();
    let mut items: Vec<Value> = Vec::new();
    for (i, item) in outline.iter().enumerate() {
        let title = item
            .get("title")
            .and_then(|v| v.as_str())
            .map(|s| s.trim().to_string())
            .filter(|s| !s.is_empty())
            .ok_or_else(|| usage(format!("outline[{i}].title 不能为空")))?;
        let level = item
            .get("level")
            .and_then(|v| v.as_u64())
            .unwrap_or(1)
            .clamp(1, 6);
        let arr = item
            .get("block_ids")
            .and_then(|v| v.as_array())
            .ok_or_else(|| usage(format!("outline[{i}].block_ids 必须是数组")))?;
        if arr.is_empty() {
            return Err(usage(format!("outline[{i}].block_ids 不能为空")));
        }
        let mut ids: Vec<String> = Vec::new();
        let mut words = 0usize;
        for v in arr {
            let id = v
                .as_str()
                .ok_or_else(|| usage(format!("outline[{i}].block_ids 只能是字符串")))?;
            let Some(block) = by_id.get(id) else {
                return Err(usage(format!("大纲引用了不存在的块 {id}")));
            };
            if !seen.insert(id.to_string()) {
                return Err(usage(format!("块 {id} 被多个大纲项引用")));
            }
            words += chars(block_text(block));
            ids.push(id.to_string());
            ordered.push(block.clone());
        }
        items.push(json!({
            "id": format!("o_{:02}", i + 1),
            "title": clamp_chars(&title, 80),
            "level": level,
            "block_ids": ids,
            "words": words as u64,
        }));
    }

    if reorder {
        for b in &blocks {
            if !seen.contains(block_id(b)) {
                ordered.push(b.clone());
            }
        }
        draft["blocks"] = Value::Array(ordered);
    }
    draft["outline"] = Value::Array(items);
    redigest(&mut draft)?;
    if let Some(err) = fail_schema("nf-draft", "草稿", &draft) {
        return Err(err);
    }
    Ok((0, draft))
}

/// 交付预设：草稿 → quick-assemble → 多格式导出 + preset.manifest.json。
/// 核心只产出 md/docx/json/zip；epub/html/pdf 记为 platform（端上导出器负责）。
pub fn export_preset(req: &Value) -> OpOutcome {
    let draft = checked_draft(req, "draft")?;
    let preset = opt_str(req, "preset")?.unwrap_or("longform").to_string();
    let out_dir = req_str(req, "out_dir")?;
    let (formats, platform): (Vec<&str>, Vec<&str>) = match preset.as_str() {
        "longform" => (
            vec!["md", "docx", "json", "zip"],
            vec!["epub", "html", "pdf"],
        ),
        "report" => (vec!["docx", "json", "md"], vec!["html", "pdf"]),
        "course" => (vec!["md", "zip", "json"], vec!["epub", "html", "pdf"]),
        other => {
            return Err(usage(format!(
                "未知交付预设 {other}（longform/report/course）"
            )))
        }
    };
    let title = draft_title(&draft);
    let (_, assembled) = crate::ops::quick::quick_assemble(&json!({"draft": draft}))?;
    let markdown = assembled
        .get("markdown")
        .and_then(|v| v.as_str())
        .unwrap_or("")
        .to_string();
    if markdown.trim().is_empty() {
        return Err(usage("装配结果为空，无法导出"));
    }
    let mut files: Vec<Value> = Vec::new();
    for fmt in &formats {
        let outcome = crate::ops::export::export(&json!({
            "markdown": markdown,
            "result": assembled,
            "format": fmt,
            "out_dir": out_dir,
            "title": title,
        }));
        match outcome {
            Ok((0, manifest)) => {
                let names: Vec<String> = manifest
                    .get("files")
                    .and_then(|v| v.as_array())
                    .map(|a| {
                        a.iter()
                            .filter_map(|f| f.get("name").and_then(|v| v.as_str()))
                            .map(|s| s.to_string())
                            .collect()
                    })
                    .unwrap_or_default();
                let hashes: serde_json::Map<String, Value> = names
                    .iter()
                    .filter_map(|name| {
                        std::fs::read(std::path::Path::new(out_dir).join(name))
                            .ok()
                            .map(|bytes| {
                                (name.clone(), json!(crate::canonical::sha256_hex(&bytes)))
                            })
                    })
                    .collect();
                files.push(json!({
                    "format": fmt, "status": "ok",
                    "files": names, "sha256": Value::Object(hashes),
                }));
            }
            Ok((4, _)) => {
                files.push(json!({"format": fmt, "status": "unsupported"}));
            }
            Ok((exit, _)) => {
                files.push(json!({"format": fmt, "status": "failed", "exit": exit}));
            }
            Err(err) => {
                files.push(json!({
                    "format": fmt, "status": "failed",
                    "code": err.code, "message": err.message,
                }));
            }
        }
    }
    let out = json!({
        "schema": "nf-export-preset/1",
        "preset": preset,
        "draft": draft.get("id").cloned().unwrap_or(Value::Null),
        "files": files,
        "platform": platform,
    });
    let dir = ensure_out_dir(out_dir)?;
    let bytes = crate::canonical::canonical_bytes(&out)?;
    let manifest_path = dir.join("preset.manifest.json");
    crate::fsutil::write_bytes(&manifest_path, &bytes)?;
    let mut result = out;
    result["manifest"] = json!(manifest_path.to_string_lossy().replace('\\', "/"));
    Ok((0, result))
}
